"""Native Antigravity conversation & project writer (SQLite conversations/<cid>.db + Wire-safe Protobuf + summaries)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import normalize_path


def _to_file_uri(norm_path: str, encode_colon: bool = True) -> str:
    p = norm_path.replace("\\", "/")
    if len(p) >= 2 and p[1] == ":":
        drive = p[0].lower()
        rest = urllib.parse.quote(p[2:], safe="/")
        sep = "%3A" if encode_colon else ":"
        return f"file:///{drive}{sep}{rest}"
    return "file://" + urllib.parse.quote(p, safe="/")


def _escape_pbtxt_str(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")


# ---------------------------------------------------------------------------
# Minimal Wire-Safe Protobuf Encoder (zero external dependencies)
# ---------------------------------------------------------------------------

def _pb_varint(val: int) -> bytes:
    if val < 0:
        val &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _pb_tag(field_no: int, wire_type: int) -> bytes:
    return _pb_varint((field_no << 3) | wire_type)


def _pb_field_varint(field_no: int, val: int) -> bytes:
    return _pb_tag(field_no, 0) + _pb_varint(val)


def _pb_field_bytes(field_no: int, raw: bytes) -> bytes:
    return _pb_tag(field_no, 2) + _pb_varint(len(raw)) + raw


def _pb_field_str(field_no: int, text: str) -> bytes:
    return _pb_field_bytes(field_no, (text or "").encode("utf-8"))


def _pb_timestamp(sec: int, nanos: int = 0) -> bytes:
    out = _pb_field_varint(1, int(sec))
    if nanos:
        out += _pb_field_varint(2, int(nanos))
    return out


def _parse_ts_sec(raw: Any, fallback: int) -> int:
    if isinstance(raw, (int, float)) and raw > 0:
        v = int(raw)
        return v // 1000 if v > 10**12 else v
    if isinstance(raw, str) and raw.strip():
        s = raw.strip().replace(" ", "T")
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except Exception:
            pass
    return fallback


def _fmt_ag_dt(sec: int) -> str:
    return datetime.fromtimestamp(sec, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S+00:00")


def _fmt_iso_z(sec: int) -> str:
    return datetime.fromtimestamp(sec, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Antigravity Protobuf Builders (verified against real Antigravity DBs)
# ---------------------------------------------------------------------------

def _build_trajectory_metadata_blob(
    cid: str,
    cwd: str,
    ag_project_id: str,
    created_sec: int,
) -> bytes:
    out = bytearray()
    if cwd:
        uri_plain = _to_file_uri(cwd, encode_colon=False)
        uri_enc = _to_file_uri(cwd, encode_colon=True)
        # f1: WorkspaceInfo { f1: workspace_folder_absolute_uri, f3: "" }
        ws_msg = _pb_field_str(1, uri_plain) + _pb_field_bytes(3, b"")
        out += _pb_field_bytes(1, ws_msg)
    out += _pb_field_bytes(2, _pb_timestamp(created_sec))
    out += _pb_field_str(3, str(uuid.uuid4()))
    out += _pb_field_str(6, cid)
    if cwd:
        out += _pb_field_str(7, _to_file_uri(cwd, encode_colon=True))
    # f10: default model/execution config expected by Antigravity 2.0 trajectory loader
    out += _pb_field_bytes(10, bytes.fromhex("1a0910fa0b0a0408001801"))
    if ag_project_id:
        out += _pb_field_str(18, ag_project_id)
    out += _pb_field_varint(25, 1)
    return bytes(out)


def _build_step_metadata(
    traj_id: str,
    cid: str,
    idx: int,
    step_sec: int,
    source_enum: int,
    turn_uuid: str,
) -> bytes:
    out = bytearray()
    ts_pb = _pb_timestamp(step_sec)
    out += _pb_field_bytes(1, ts_pb)  # created_at
    out += _pb_field_varint(3, source_enum)  # 4 = USER_EXPLICIT, 2 = MODEL
    if source_enum == 2:
        out += _pb_field_bytes(6, ts_pb)  # completed_at
        out += _pb_field_bytes(7, ts_pb)
        out += _pb_field_bytes(8, ts_pb)
    out += _pb_field_str(12, turn_uuid)
    # f20: TrajectoryRef { f1: traj_id, f2: idx, f4: cid }
    ref_pb = _pb_field_str(1, traj_id)
    if idx > 0:
        ref_pb += _pb_field_varint(2, idx)
    ref_pb += _pb_field_str(4, cid)
    out += _pb_field_bytes(20, ref_pb)
    # f26: status transition DONE (3)
    out += _pb_field_bytes(26, _pb_field_bytes(1, _pb_field_varint(1, 3) + _pb_field_bytes(2, ts_pb)))
    if source_enum == 2:
        out += _pb_field_bytes(32, ts_pb)
    # f35: 32-hex step unique id
    out += _pb_field_str(35, uuid.uuid4().hex)
    return bytes(out)


def _build_user_step(
    traj_id: str,
    cid: str,
    idx: int,
    step_sec: int,
    text: str,
    turn_uuid: str,
) -> tuple[bytes, bytes]:
    meta_pb = _build_step_metadata(traj_id, cid, idx, step_sec, source_enum=4, turn_uuid=turn_uuid)
    # f19: CortexStepUserInput { f2: user_response, f3: items[{f1: text}], f19: msg_uuid }
    item_pb = _pb_field_str(1, text)
    user_input_pb = (
        _pb_field_str(2, text)
        + _pb_field_bytes(3, item_pb)
        + _pb_field_str(19, str(uuid.uuid4()))
    )
    payload_pb = (
        _pb_field_varint(1, 14)  # CORTEX_STEP_TYPE_USER_INPUT
        + _pb_field_varint(4, 3)  # CORTEX_STEP_STATUS_DONE
        + _pb_field_bytes(5, meta_pb)
        + _pb_field_bytes(19, user_input_pb)
    )
    return meta_pb, payload_pb


def _build_assistant_step(
    traj_id: str,
    cid: str,
    idx: int,
    step_sec: int,
    response_text: str,
    thinking_text: str,
    turn_uuid: str,
) -> tuple[bytes, bytes]:
    meta_pb = _build_step_metadata(traj_id, cid, idx, step_sec, source_enum=2, turn_uuid=turn_uuid)
    # f20: CortexStepPlannerResponse { f1: response, f3: thinking, f6: bot_msg_id, f8: modified_response, f12: 2 }
    planner_pb = bytearray()
    if response_text:
        planner_pb += _pb_field_str(1, response_text)
    if thinking_text:
        planner_pb += _pb_field_str(3, thinking_text)
    planner_pb += _pb_field_str(6, f"bot-{uuid.uuid4()}")
    if response_text:
        planner_pb += _pb_field_str(8, response_text)
    planner_pb += _pb_field_varint(12, 2)
    payload_pb = (
        _pb_field_varint(1, 15)  # CORTEX_STEP_TYPE_PLANNER_RESPONSE
        + _pb_field_varint(4, 3)  # CORTEX_STEP_STATUS_DONE
        + _pb_field_bytes(5, meta_pb)
        + _pb_field_bytes(20, bytes(planner_pb))
    )
    return meta_pb, payload_pb


def _build_raw_summary(
    title: str,
    step_count: int,
    created_sec: int,
    last_mod_sec: int,
    last_user_sec: int,
    last_user_idx: int,
    traj_id: str,
    cwd: str,
    tmb_pb: bytes,
) -> bytes:
    out = bytearray()
    out += _pb_field_str(1, title)
    out += _pb_field_varint(2, step_count)
    out += _pb_field_bytes(3, _pb_timestamp(last_mod_sec))
    out += _pb_field_str(4, traj_id)
    out += _pb_field_varint(5, 1)  # status IDLE
    out += _pb_field_bytes(7, _pb_timestamp(created_sec))
    if cwd:
        uri_plain = _to_file_uri(cwd, encode_colon=False)
        ws_msg = _pb_field_str(1, uri_plain) + _pb_field_bytes(3, b"")
        out += _pb_field_bytes(9, ws_msg)
    out += _pb_field_bytes(10, _pb_timestamp(last_user_sec))
    # f15: Annotations { f1: title, f7: last_user_view_time }
    ann_pb = _pb_field_str(1, title) + _pb_field_bytes(7, _pb_timestamp(last_mod_sec))
    out += _pb_field_bytes(15, ann_pb)
    if last_user_idx >= 0:
        out += _pb_field_varint(16, last_user_idx)
    out += _pb_field_bytes(17, tmb_pb)
    out += _pb_field_varint(22, 4)
    out += _pb_field_varint(28, 4)
    return bytes(out)


# ---------------------------------------------------------------------------
# Public Native Antigravity Writer
# ---------------------------------------------------------------------------

def ensure_antigravity_project(cwd: str, proj_name: str, op_id: str = "") -> tuple[str, Path | None]:
    """Ensure a native Antigravity project JSON exists in ~/.gemini/config/projects/ for `cwd`."""
    if not cwd:
        return "", None
    from .native_ops.protobuf_utils import _find_or_create_ag_project
    snaps: list[dict[str, Any]] = []
    return _find_or_create_ag_project(cwd, proj_name, op_id or f"ag_proj_{int(time.time())}", snaps)


def _try_create_live_ag_conversation(ag_project_id: str, title: str) -> str:
    """Register an empty idle conversation via Antigravity's live ConversationService (zero LLM calls)."""
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr or not csrf:
        return ""
    body: dict[str, Any] = {"title": title}
    if ag_project_id:
        body["projectId"] = ag_project_id
    try:
        req = urllib.request.Request(
            f"http://{addr}/product.v1.ConversationService/CreateConversation",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": csrf,
            },
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=15) as r:
            resp = json.loads(r.read().decode("utf-8", errors="replace"))
        return str((resp.get("conversation") or {}).get("id") or "")
    except Exception:
        return ""


_AG_MIRROR_PREFIX_RE = re.compile(
    r"^(?:\[(?:Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS)\]\s*)+"
)


def _strip_mirror_prefix(title: str) -> str:
    return _AG_MIRROR_PREFIX_RE.sub("", (title or "").strip()).strip()


def write_native_antigravity_conversation(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    msgs: list[dict[str, Any]],
    cwd: str,
    ag_project_id: str,
    proj_name: str,
    format_trace_fn: Any = None,
    backup_fn: Any = None,
    existing_cid: str = "",
) -> dict[str, Any]:
    """Natively write or in-place update a full multi-turn conversation in Antigravity.

    When `existing_cid` is provided and its conversation DB exists, performs an in-place
    incremental update (reusing `cid` and `trajectory_id`, updating steps, transcript,
    annotations, `conversation_summaries.db`, and `agyhub_summaries_proto.pb`) so no
    duplicate conversation is created.
    """
    from .native_ops.protobuf_utils import (
        _ag_annotations_dir,
        _ag_conversations_dir,
        _ag_summaries_proto_path,
        _pb_decode_fields,
        _pb_encode_fields,
    )
    hcfg = cfg.get("harnesses", {}).get("antigravity", {})
    summaries_db = hcfg.get("summaries_db", "")
    brain_dir = hcfg.get("brain_dir", "")
    conv_dir = _ag_conversations_dir(cfg)
    ann_dir = _ag_annotations_dir(cfg)
    proto_path = _ag_summaries_proto_path(cfg)

    conv_dir.mkdir(parents=True, exist_ok=True)
    ann_dir.mkdir(parents=True, exist_ok=True)

    now_sec = int(time.time())
    created_sec = _parse_ts_sec(conv.get("created_ts") or conv.get("created_at"), now_sec)
    updated_sec = _parse_ts_sec(conv.get("updated_ts") or conv.get("updated_at"), now_sec)
    if created_sec > updated_sec:
        created_sec = updated_sec

    src_label = conv.get("harness_label") or conv.get("harness") or "External"
    clean_title = _strip_mirror_prefix(conv.get("title") or "未命名对话") or "未命名对话"
    display_title = f"[{src_label}] {clean_title}"[:120]

    # Check if we are doing an in-place incremental update on an existing AG mirror conversation
    updated_in_place = False
    live_registered = False
    cid = str(uuid.uuid4())
    traj_id = str(uuid.uuid4())
    cdb_path = conv_dir / f"{cid}.db"

    if existing_cid:
        cand_db = conv_dir / f"{existing_cid}.db"
        if cand_db.is_file():
            cid = existing_cid
            cdb_path = cand_db
            updated_in_place = True
            try:
                rcon = sqlite3.connect(str(cand_db), timeout=8.0)
                trow = rcon.execute("SELECT trajectory_id FROM trajectory_meta LIMIT 1").fetchone()
                rcon.close()
                if trow and trow[0]:
                    traj_id = str(trow[0])
            except Exception:
                pass

    # Prefer live CreateConversation registration when creating a brand-new conversation
    if not updated_in_place:
        live_cid = _try_create_live_ag_conversation(ag_project_id, display_title)
        if live_cid:
            cand_db = conv_dir / f"{live_cid}.db"
            for _ in range(20):
                if cand_db.is_file():
                    break
                time.sleep(0.1)
            if cand_db.is_file():
                try:
                    rcon = sqlite3.connect(str(cand_db), timeout=8.0)
                    trow = rcon.execute("SELECT trajectory_id FROM trajectory_meta LIMIT 1").fetchone()
                    rcon.close()
                    if trow and trow[0]:
                        cid = live_cid
                        traj_id = str(trow[0])
                        cdb_path = cand_db
                        live_registered = True
                except Exception:
                    pass

    # Build step sequence (user=14, assistant=15)
    step_rows: list[tuple[int, int, int, bytes, bytes]] = []
    transcript_lines: list[str] = []
    user_bodies: list[str] = []
    agent_bodies: list[str] = []
    last_user_idx = -1
    last_user_sec = created_sec
    tool_traces_synced = 0
    current_turn_uuid = str(uuid.uuid4())

    total_n = max(1, len(msgs))
    span = max(0, updated_sec - created_sec)

    for i, m in enumerate(msgs):
        role = m.get("role", "user")
        text = (m.get("text") or "").strip()
        thinking = (m.get("thinking") or "").strip()
        tools = m.get("tools") or []
        tool_traces_synced += len(tools)

        default_sec = created_sec + int(span * (i / total_n))
        step_sec = _parse_ts_sec(m.get("timestamp"), default_sec)
        idx = len(step_rows)

        if role == "user":
            if not text:
                continue
            current_turn_uuid = str(uuid.uuid4())
            meta_pb, payload_pb = _build_user_step(traj_id, cid, idx, step_sec, text, current_turn_uuid)
            step_rows.append((idx, 14, 3, meta_pb, payload_pb))
            last_user_idx = idx
            last_user_sec = step_sec
            user_bodies.append(text)
            transcript_lines.append(
                json.dumps(
                    {
                        "step_index": idx,
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "status": "DONE",
                        "created_at": _fmt_iso_z(step_sec),
                        "content": f"<USER_REQUEST>\n{text}\n</USER_REQUEST>",
                    },
                    ensure_ascii=False,
                )
            )
        else:
            trace_block = format_trace_fn(tools) if format_trace_fn else ""
            enriched_text = f"{trace_block}\n\n{text}".strip() if trace_block else text
            if not enriched_text and not thinking:
                continue
            if not enriched_text:
                enriched_text = "（思考过程）"
            meta_pb, payload_pb = _build_assistant_step(
                traj_id, cid, idx, step_sec, enriched_text, thinking, current_turn_uuid
            )
            step_rows.append((idx, 15, 3, meta_pb, payload_pb))
            agent_bodies.append(enriched_text)
            transcript_lines.append(
                json.dumps(
                    {
                        "step_index": idx,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": _fmt_iso_z(step_sec),
                        "thinking": thinking,
                        "content": enriched_text,
                    },
                    ensure_ascii=False,
                )
            )

    if not step_rows:
        raise ValueError("该对话没有可写入 Antigravity 的有效消息")

    # 1. Populate ~/.gemini/antigravity/conversations/<cid>.db
    ann_path = ann_dir / f"{cid}.pbtxt"
    db_backup = ""
    tmb_pb = _build_trajectory_metadata_blob(cid, cwd, ag_project_id, created_sec)
    raw_summary_pb = _build_raw_summary(
        title=display_title,
        step_count=len(step_rows),
        created_sec=created_sec,
        last_mod_sec=updated_sec,
        last_user_sec=last_user_sec,
        last_user_idx=last_user_idx,
        traj_id=traj_id,
        cwd=cwd,
        tmb_pb=tmb_pb,
    )

    if live_registered or updated_in_place:
        con = sqlite3.connect(str(cdb_path), timeout=10.0)
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute("DELETE FROM steps")
            con.executemany(
                "INSERT INTO steps (idx, step_type, status, has_subtrajectory, metadata, step_payload, step_format) VALUES (?, ?, ?, 0, ?, ?, 0)",
                step_rows,
            )
            if updated_in_place:
                con.execute(
                    "INSERT OR REPLACE INTO trajectory_metadata_blob (id, data) VALUES ('main', ?)",
                    (tmb_pb,),
                )
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()
        if updated_in_place:
            ann_path.write_text(
                f'title:"{_escape_pbtxt_str(display_title)}"  last_user_view_time:{{seconds:{updated_sec}  nanos:0}}\n',
                encoding="utf-8",
            )
    else:
        con = sqlite3.connect(str(cdb_path), timeout=8.0)
        try:
            con.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE `trajectory_meta` (`trajectory_id` text,`cascade_id` text,`trajectory_type` integer,`source` integer,PRIMARY KEY (`trajectory_id`));
                CREATE TABLE `steps` (`idx` integer,`step_type` integer NOT NULL DEFAULT 0,`status` integer NOT NULL DEFAULT 0,`has_subtrajectory` numeric NOT NULL DEFAULT false,`metadata` blob,`error_details` blob,`permissions` blob,`task_details` blob,`render_info` blob,`step_payload` blob,`step_format` integer NOT NULL DEFAULT 0,PRIMARY KEY (`idx`));
                CREATE TABLE `gen_metadata` (`idx` integer,`data` blob,`size` integer NOT NULL DEFAULT 0,PRIMARY KEY (`idx`));
                CREATE TABLE `executor_metadata` (`idx` integer,`data` blob,PRIMARY KEY (`idx`));
                CREATE TABLE `parent_references` (`idx` integer,`data` blob,PRIMARY KEY (`idx`));
                CREATE TABLE `trajectory_metadata_blob` (`id` text DEFAULT "main",`data` blob,PRIMARY KEY (`id`));
                CREATE TABLE `battle_mode_infos` (`idx` integer,`data` blob,PRIMARY KEY (`idx`));
                PRAGMA user_version = 1;
                """
            )
            con.execute(
                "INSERT INTO trajectory_meta (trajectory_id, cascade_id, trajectory_type, source) VALUES (?, ?, 4, 19)",
                (traj_id, cid),
            )
            con.execute(
                "INSERT INTO trajectory_metadata_blob (id, data) VALUES ('main', ?)",
                (tmb_pb,),
            )
            con.executemany(
                "INSERT INTO steps (idx, step_type, status, has_subtrajectory, metadata, step_payload, step_format) VALUES (?, ?, ?, 0, ?, ?, 0)",
                step_rows,
            )
            con.commit()
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            con.close()

        # Offline annotations/<cid>.pbtxt
        ann_path.write_text(
            f'title:"{_escape_pbtxt_str(display_title)}"  last_user_view_time:{{seconds:{updated_sec}  nanos:0}}\n',
            encoding="utf-8",
        )

    # 2. Write brain/<cid>/.system_generated/logs/transcript.jsonl
    if brain_dir:
        log_dir = Path(brain_dir) / cid / ".system_generated" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "transcript.jsonl").write_text("\n".join(transcript_lines) + "\n", encoding="utf-8")

    # 3. Sync conversation_summaries.db (+ conversations_fts)
    if summaries_db and os.path.exists(summaries_db):
        if backup_fn:
            db_backup = backup_fn(summaries_db, tag="ag_sync")
        uri_enc = _to_file_uri(cwd, encode_colon=True) if cwd else ""
        ws_uris_json = json.dumps([uri_enc] if uri_enc else [], ensure_ascii=False)
        last_mod_str = _fmt_ag_dt(updated_sec)
        last_user_str = _fmt_ag_dt(last_user_sec)

        scon = sqlite3.connect(summaries_db, timeout=10.0)
        try:
            scon.execute("BEGIN IMMEDIATE")
            if live_registered:
                scon.execute(
                    """
                    UPDATE conversation_summaries
                    SET step_count = ?, last_user_input_step_index = ?, preview = ?
                    WHERE conversation_id = ?
                    """,
                    (len(step_rows), last_user_idx, display_title, cid),
                )
            else:
                scon.execute(
                    """
                    INSERT OR REPLACE INTO conversation_summaries (
                        conversation_id, title, preview, step_count, last_modified_time,
                        workspace_uris, status, source, project_id, agent_name,
                        parent_conversation_id, nesting_depth, battle_id, winning_conversation_id,
                        not_fully_idle, killed, last_user_input_time, last_user_input_step_index,
                        app_data_dir, raw_summary, group_id
                    ) VALUES (?, ?, ?, ?, ?, ?, 'CASCADE_RUN_STATUS_IDLE', '', ?, '', '', 0, '', '', 0, 0, ?, ?, 'antigravity', ?, '')
                    """,
                    (
                        cid,
                        display_title,
                        display_title,
                        len(step_rows),
                        last_mod_str,
                        ws_uris_json,
                        ag_project_id,
                        last_user_str,
                        last_user_idx,
                        raw_summary_pb,
                    ),
                )
            try:
                scon.execute("DELETE FROM conversations_fts WHERE conversation_id = ?", (cid,))
                scon.execute(
                    """
                    INSERT INTO conversations_fts (
                        conversation_id, chunk_index, chunk_first_step, chunk_last_step,
                        last_modified_time, step_count, last_step_created_at, archived,
                        user_step_byte_offsets, agent_step_byte_offsets,
                        title, workspace, project, user_body, agent_body
                    ) VALUES (?, 0, 0, ?, ?, ?, ?, 0, '[]', '[]', ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        len(step_rows) - 1,
                        last_mod_str,
                        len(step_rows),
                        last_mod_str,
                        display_title,
                        cwd,
                        proj_name,
                        "\n\n".join(user_bodies)[:50000],
                        "\n\n".join(agent_bodies)[:50000],
                    ),
                )
            except Exception:
                pass
            scon.commit()
        except Exception:
            scon.rollback()
            raise
        finally:
            scon.close()

    # 4. Offline-only / in-place update: upsert map entry in agyhub_summaries_proto.pb (no duplicate entries)
    if not live_registered and proto_path.is_file():
        if backup_fn:
            backup_fn(str(proto_path), tag="ag_proto_sync")
        new_entry_inner = _pb_field_str(1, cid) + _pb_field_bytes(2, raw_summary_pb)
        if updated_in_place:
            try:
                pb_fields = _pb_decode_fields(proto_path.read_bytes())
                out_pb_fields: list[tuple[int, int, Any]] = []
                replaced = False
                for fn, wt, val in pb_fields:
                    if fn == 1 and wt == 2:
                        ef = _pb_decode_fields(val)
                        ecid = ""
                        for efn, ewt, eval_ in ef:
                            if efn == 1 and ewt == 2:
                                ecid = eval_.decode("utf-8", errors="ignore")
                        if ecid == cid:
                            if not replaced:
                                out_pb_fields.append((1, 2, new_entry_inner))
                                replaced = True
                            continue
                    out_pb_fields.append((fn, wt, val))
                if not replaced:
                    out_pb_fields.append((1, 2, new_entry_inner))
                proto_path.write_bytes(_pb_encode_fields(out_pb_fields))
            except Exception:
                with proto_path.open("ab") as pf:
                    pf.write(_pb_field_bytes(1, new_entry_inner))
        else:
            with proto_path.open("ab") as pf:
                pf.write(_pb_field_bytes(1, new_entry_inner))

    return {
        "target": "antigravity",
        "mode": "in_place_update" if updated_in_place else ("live_native_db" if live_registered else "offline_native_db"),
        "live_registered": live_registered,
        "updated_in_place": updated_in_place,
        "native_id": cid,
        "trajectory_id": traj_id,
        "ag_project_id": ag_project_id,
        "display_name": display_title,
        "cwd": cwd,
        "conv_db_path": str(cdb_path),
        "ann_path": str(ann_path),
        "db_backup": db_backup,
        "messages_synced": len(step_rows),
        "tool_traces_synced": tool_traces_synced,
    }
