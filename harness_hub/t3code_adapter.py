"""Full native adapter for T3 Code (~/.t3/userdata/statev2.sqlite).

Handles:
- Project & thread scanning (orchestration_v2_projection_threads + projection_projects)
- Transcript reading & full-text search
- Event-sourced native thread writer (messages, turn_items, positions, counts, runtime, events, metadata)
- Project/thread rename, workspace move, path remap, archive/sleep/wake/delete/purge with rollback records
- Fast batch & single-thread token/context telemetry (with Codex import double-count awareness)
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .native_sync import _format_tool_trace_block, backup_sqlite_before_write
from .paths import is_subpath, normalize_path, path_key


def resolve_t3code_paths(cfg: dict[str, Any] | None = None) -> tuple[Path, Path, Path, Path]:
    """Return (t3_home, userdata_dir, state_db, attachments_dir)."""
    hcfg = (cfg or {}).get("harnesses", {}).get("t3code", {})
    env_home = os.environ.get("T3CODE_HOME", "").strip()
    data_dir = str(hcfg.get("data_dir") or "").strip()
    if data_dir:
        t3_home = Path(data_dir)
    elif env_home:
        t3_home = Path(env_home).expanduser()
    else:
        t3_home = Path.home() / ".t3"

    userdata_dir = t3_home / "userdata"
    state_db = Path(str(hcfg.get("state_db") or (userdata_dir / "statev2.sqlite")))
    attachments_dir = Path(str(hcfg.get("attachments_dir") or (userdata_dir / "attachments")))
    return t3_home, userdata_dir, state_db, attachments_dir


def _connect_ro(db_path: str | Path) -> sqlite3.Connection | None:
    p = str(db_path or "").strip()
    if not p or not os.path.exists(p):
        return None
    try:
        uri = f"file:{Path(p).as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        return con
    except Exception:
        try:
            uri = f"file:{Path(p).as_posix()}?mode=ro&immutable=1"
            con = sqlite3.connect(uri, uri=True, timeout=5.0)
            con.row_factory = sqlite3.Row
            return con
        except Exception:
            return None


def _now_utc_iso_ms() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_iso_to_ts(raw: Any) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val / 1000.0 if val > 1e12 else val
    s = str(raw).strip()
    if not s:
        return 0.0
    s = re.sub(r"\.(\d{6})\d+", r".\1", s)
    s = s.replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _ts_to_iso(ts: float) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
    except Exception:
        return ""


def _ts_to_utc_iso_ms(ts: Any) -> str:
    parsed = _parse_iso_to_ts(ts)
    if parsed <= 0:
        return _now_utc_iso_ms()
    return datetime.fromtimestamp(parsed, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _clean_title(text: str | None, fallback: str = "未命名对话", max_len: int = 100) -> str:
    if not text:
        return fallback
    first_line = " ".join(str(text).strip().splitlines()[:2]).strip()
    first_line = re.sub(r"\s+", " ", first_line)
    if not first_line:
        return fallback
    return first_line[:max_len] + ("…" if len(first_line) > max_len else "")


def is_t3code_running(cfg: dict[str, Any] | None = None) -> bool:
    """Detect if T3 Code desktop or local server is currently running."""
    _, userdata_dir, _, _ = resolve_t3code_paths(cfg)
    rt_file = userdata_dir / "server-runtime.json"
    if rt_file.is_file():
        try:
            rt = json.loads(rt_file.read_text(encoding="utf-8", errors="ignore"))
            pid = int(rt.get("pid") or 0)
            if pid > 0:
                if os.name == "nt":
                    r = subprocess.run(
                        ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                        capture_output=True,
                        text=True,
                        timeout=3,
                    )
                    if str(pid) in (r.stdout or ""):
                        return True
                else:
                    try:
                        os.kill(pid, 0)
                        return True
                    except OSError:
                        pass
        except Exception:
            pass

    if os.name == "nt":
        try:
            r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=4)
            out = (r.stdout or "").lower()
            for pname in ("t3 code (beta).exe", "t3 code.exe", "t3code.exe"):
                if pname in out:
                    return True
        except Exception:
            pass
    return False


def init_t3code_state_db_if_needed(db_path: Path) -> None:
    """Create minimal T3 Code v2 SQLite tables when statev2.sqlite does not yet exist."""
    if db_path.is_file():
        return
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=10.0)
    try:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS projection_projects (
                project_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                workspace_root TEXT NOT NULL,
                scripts_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT,
                default_model_selection_json TEXT,
                default_thread_env_mode TEXT,
                favicon_path TEXT,
                auto_pull INTEGER NOT NULL DEFAULT 0,
                project_icon_json TEXT,
                pinned_at TEXT,
                archived_at TEXT,
                has_custom_title INTEGER NOT NULL DEFAULT 0,
                tracked_folders_json TEXT NOT NULL DEFAULT '[]'
            );
            CREATE TABLE IF NOT EXISTS orchestration_v2_projection_threads (
                thread_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                title TEXT NOT NULL,
                default_provider TEXT NOT NULL,
                runtime_mode TEXT NOT NULL,
                interaction_mode TEXT NOT NULL,
                active_provider_thread_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                archived_at TEXT,
                deleted_at TEXT,
                payload_json TEXT NOT NULL,
                provider_instance_id TEXT,
                fork_run_ids_json TEXT
            );
            CREATE TABLE IF NOT EXISTS orchestration_v2_projection_messages (
                message_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                run_id TEXT,
                node_id TEXT,
                role TEXT NOT NULL,
                streaming INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                search_text TEXT
            );
            CREATE TABLE IF NOT EXISTS orchestration_v2_projection_turn_items (
                turn_item_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                run_id TEXT,
                node_id TEXT,
                provider_thread_id TEXT,
                provider_turn_id TEXT,
                parent_item_id TEXT,
                ordinal INTEGER NOT NULL,
                type TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                inline_work_output INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS orchestration_v2_turn_item_positions (
                thread_id TEXT NOT NULL,
                turn_item_id TEXT NOT NULL,
                ordinal INTEGER NOT NULL,
                PRIMARY KEY (thread_id, turn_item_id),
                UNIQUE (thread_id, ordinal)
            );
            CREATE TABLE IF NOT EXISTS orchestration_v2_projection_thread_item_counts (
                thread_id TEXT PRIMARY KEY,
                item_count INTEGER NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS orchestration_v2_projection_turn_item_counts (
                thread_id TEXT NOT NULL,
                run_key TEXT NOT NULL,
                item_count INTEGER NOT NULL,
                PRIMARY KEY (thread_id, run_key)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS orchestration_v2_projection_provider_threads (
                provider_thread_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                owner_node_id TEXT,
                provider TEXT NOT NULL,
                provider_session_id TEXT,
                status TEXT NOT NULL,
                first_run_ordinal INTEGER,
                last_run_ordinal INTEGER,
                updated_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                driver TEXT,
                provider_instance_id TEXT
            );
            CREATE TABLE IF NOT EXISTS provider_session_runtime (
                thread_id TEXT PRIMARY KEY,
                provider_name TEXT NOT NULL,
                adapter_key TEXT NOT NULL,
                runtime_mode TEXT NOT NULL,
                status TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                resume_cursor_json TEXT,
                runtime_payload_json TEXT NOT NULL,
                provider_instance_id TEXT
            );
            CREATE TABLE IF NOT EXISTS orchestration_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                aggregate_kind TEXT NOT NULL,
                stream_id TEXT NOT NULL,
                stream_version INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                command_id TEXT,
                causation_event_id TEXT,
                correlation_id TEXT,
                actor_kind TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                application_event_version INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS orchestration_v2_projection_metadata (
                projection_name TEXT PRIMARY KEY,
                schema_version INTEGER NOT NULL,
                last_sequence INTEGER NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        now_iso = _now_utc_iso_ms()
        con.execute(
            """
            INSERT OR IGNORE INTO orchestration_v2_projection_metadata
                (projection_name, schema_version, last_sequence, updated_at)
            VALUES ('thread-projections', 2, 0, ?)
            """,
            (now_iso,),
        )
        con.commit()
    finally:
        con.close()


def _load_runtime_cwds(con: sqlite3.Connection) -> dict[str, str]:
    cwds: dict[str, str] = {}
    try:
        for r in con.execute("SELECT thread_id, runtime_payload_json FROM provider_session_runtime").fetchall():
            raw = r["runtime_payload_json"] or ""
            if not raw:
                continue
            try:
                obj = json.loads(raw)
                cwd = str(obj.get("cwd") or "").strip()
                if cwd:
                    cwds[str(r["thread_id"])] = normalize_path(cwd)
            except Exception:
                pass
    except Exception:
        pass
    return cwds


def load_t3code(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Load T3 Code projects and threads from statev2.sqlite."""
    hcfg = (cfg or {}).get("harnesses", {}).get("t3code", {})
    if hcfg.get("enabled") is False:
        return [], {}
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    con = _connect_ro(state_db)
    if not con:
        return [], {}

    convs: list[dict[str, Any]] = []
    project_hints: dict[str, str] = {}
    state_db_norm = normalize_path(str(state_db))

    try:
        tbls = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "orchestration_v2_projection_threads" not in tbls:
            return [], {}

        proj_by_id: dict[str, dict[str, Any]] = {}
        if "projection_projects" in tbls:
            for r in con.execute(
                "SELECT project_id, title, workspace_root, archived_at, deleted_at FROM projection_projects WHERE deleted_at IS NULL"
            ).fetchall():
                ws = normalize_path(str(r["workspace_root"] or "").strip())
                title = str(r["title"] or "").strip()
                proj_by_id[str(r["project_id"])] = {
                    "title": title,
                    "workspace_root": ws,
                    "archived": bool(r["archived_at"]),
                }
                if ws and title:
                    project_hints.setdefault(path_key(ws), title)

        runtime_cwds = _load_runtime_cwds(con) if "provider_session_runtime" in tbls else {}

        msg_counts: dict[str, int] = {}
        previews: dict[str, str] = {}
        if "orchestration_v2_projection_messages" in tbls:
            try:
                # Aggregate count & pick first user message (or first message) per thread
                first_rows: dict[str, int] = {}
                for r in con.execute(
                    """
                    SELECT thread_id, COUNT(*) AS cnt,
                           COALESCE(MIN(CASE WHEN role = 'user' THEN rowid END), MIN(rowid)) AS pick_rid
                    FROM orchestration_v2_projection_messages
                    GROUP BY thread_id
                    """
                ).fetchall():
                    tid = str(r["thread_id"])
                    msg_counts[tid] = int(r["cnt"] or 0)
                    if r["pick_rid"] is not None:
                        first_rows[tid] = int(r["pick_rid"])

                if first_rows:
                    rids = list(first_rows.values())
                    for i in range(0, len(rids), 400):
                        chunk = rids[i : i + 400]
                        ph = ",".join("?" for _ in chunk)
                        for mr in con.execute(
                            f"SELECT thread_id, payload_json FROM orchestration_v2_projection_messages WHERE rowid IN ({ph})",
                            chunk,
                        ).fetchall():
                            try:
                                pobj = json.loads(mr["payload_json"] or "{}")
                                txt = str(pobj.get("text") or "").strip()
                                if txt:
                                    previews[str(mr["thread_id"])] = _clean_title(txt, fallback="", max_len=140)
                            except Exception:
                                pass
            except Exception:
                pass

        for r in con.execute(
            """
            SELECT thread_id, project_id, title, default_provider, provider_instance_id,
                   created_at, updated_at, archived_at, deleted_at, payload_json
            FROM orchestration_v2_projection_threads
            WHERE deleted_at IS NULL
            ORDER BY updated_at DESC
            """
        ).fetchall():
            tid = str(r["thread_id"])
            pid = str(r["project_id"] or "")
            pinfo = proj_by_id.get(pid) or {}
            # Skip threads whose project was soft-deleted
            if "projection_projects" in tbls and pid and pid not in proj_by_id:
                continue

            ws = pinfo.get("workspace_root") or runtime_cwds.get(tid, "")
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except Exception:
                payload = {}
            ms = payload.get("modelSelection") if isinstance(payload.get("modelSelection"), dict) else {}
            model = str(ms.get("model") or "")
            provider = str(r["default_provider"] or r["provider_instance_id"] or ms.get("instanceId") or "")
            uts = _parse_iso_to_ts(r["updated_at"]) or _parse_iso_to_ts(r["created_at"])
            cts = _parse_iso_to_ts(r["created_at"]) or uts
            cnt = msg_counts.get(tid, 0)
            title = _clean_title(r["title"], fallback=f"T3 Code 会话 {tid[:8]}")
            preview = previews.get(tid) or (f"{provider} · {model}".strip(" ·") if (provider or model) else title)

            convs.append(
                {
                    "uid": f"t3code:{tid}",
                    "harness": "t3code",
                    "harness_label": "T3 Code",
                    "native_id": tid,
                    "kind": "agent",
                    "provider": provider,
                    "model": model,
                    "history_origin": str(payload.get("historyOrigin") or ""),
                    "title": title,
                    "preview": preview,
                    "workspace_path": ws,
                    "workspace_key": path_key(ws),
                    "archived": bool(r["archived_at"] or pinfo.get("archived")),
                    "project_id": "",
                    "message_count": cnt,
                    "step_count": cnt,
                    "updated_ts": uts,
                    "updated_at": _ts_to_iso(uts),
                    "created_ts": cts,
                    "created_at": _ts_to_iso(cts),
                    "source_path": state_db_norm,
                    "has_transcript": cnt > 0,
                }
            )
    finally:
        con.close()

    return convs, project_hints


def read_t3code_messages(cfg: dict[str, Any], thread_id: str, max_messages: int = 160) -> list[dict[str, Any]]:
    """Read normalized transcript messages for a T3 Code thread."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    con = _connect_ro(state_db)
    if not con:
        return []

    messages: list[dict[str, Any]] = []
    try:
        thread_model = ""
        try:
            tr = con.execute(
                "SELECT payload_json FROM orchestration_v2_projection_threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if tr and tr["payload_json"]:
                tp = json.loads(tr["payload_json"])
                thread_model = str(((tp.get("modelSelection") or {}).get("model")) or "")
        except Exception:
            pass

        rows = con.execute(
            """
            SELECT role, created_at, payload_json
            FROM orchestration_v2_projection_messages
            WHERE thread_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (thread_id,),
        ).fetchall()

        for r in rows:
            try:
                pobj = json.loads(r["payload_json"] or "{}")
            except Exception:
                pobj = {}
            role = str(pobj.get("role") or r["role"] or "assistant").lower()
            if role not in ("user", "assistant", "system"):
                role = "assistant"
            text = str(pobj.get("text") or "").strip()
            thinking = str(pobj.get("thinking") or pobj.get("reasoning") or "").strip()
            attachments = pobj.get("attachments") or []
            if isinstance(attachments, list) and attachments:
                att_notes = []
                for att in attachments:
                    if isinstance(att, dict):
                        nm = att.get("name") or att.get("fileName") or att.get("id") or "attachment"
                        att_notes.append(f"[附件: {nm}]")
                if att_notes:
                    text = (text + "\n" + " ".join(att_notes)).strip()
            if not text and not thinking:
                continue
            ts_iso = _ts_to_iso(_parse_iso_to_ts(pobj.get("createdAt") or r["created_at"]))
            messages.append(
                {
                    "role": role,
                    "text": text,
                    "thinking": thinking,
                    "tools": [],
                    "timestamp": ts_iso,
                    "model": thread_model if role == "assistant" else "",
                }
            )
    finally:
        con.close()

    return messages if max_messages <= 0 else messages[-max_messages:]


def search_t3code_conversations(cfg: dict[str, Any], query: str, limit: int = 80) -> list[dict[str, Any]]:
    """Full-text search across T3 Code thread titles, project paths, and message bodies."""
    hcfg = (cfg or {}).get("harnesses", {}).get("t3code", {})
    if hcfg.get("enabled") is False:
        return []
    q = (query or "").strip()
    if not q:
        return []
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    con = _connect_ro(state_db)
    if not con:
        return []

    q_like = f"%{q}%"
    hits: list[dict[str, Any]] = []
    seen: set[str] = set()
    try:
        rows = con.execute(
            """
            SELECT DISTINCT t.thread_id, t.title, t.updated_at, p.workspace_root, p.title AS proj_title
            FROM orchestration_v2_projection_threads t
            LEFT JOIN projection_projects p ON t.project_id = p.project_id
            WHERE t.deleted_at IS NULL
              AND (p.deleted_at IS NULL OR p.project_id IS NULL)
              AND (
                t.title LIKE ?
                OR p.title LIKE ?
                OR p.workspace_root LIKE ?
                OR EXISTS (
                    SELECT 1 FROM orchestration_v2_projection_messages m
                    WHERE m.thread_id = t.thread_id AND m.payload_json LIKE ?
                )
              )
            ORDER BY t.updated_at DESC
            LIMIT ?
            """,
            (q_like, q_like, q_like, q_like, limit),
        ).fetchall()

        for r in rows:
            tid = str(r["thread_id"])
            uid = f"t3code:{tid}"
            if uid in seen:
                continue
            seen.add(uid)
            uts = _parse_iso_to_ts(r["updated_at"])
            snip = ""
            try:
                mr = con.execute(
                    "SELECT payload_json FROM orchestration_v2_projection_messages WHERE thread_id = ? AND payload_json LIKE ? LIMIT 1",
                    (tid, q_like),
                ).fetchone()
                if mr and mr["payload_json"]:
                    snip = _clean_title(json.loads(mr["payload_json"]).get("text"), fallback="", max_len=180)
            except Exception:
                pass
            if not snip:
                snip = _clean_title(r["workspace_root"] or r["proj_title"] or r["title"], fallback="", max_len=180)
            hits.append(
                {
                    "uid": uid,
                    "harness": "t3code",
                    "harness_label": "T3 Code",
                    "title": _clean_title(r["title"]),
                    "snippet": snip,
                    "updated_ts": uts,
                    "updated_at": _ts_to_iso(uts),
                }
            )
    except Exception:
        pass
    finally:
        con.close()
    return hits


# ---------------------------------------------------------------------------
# Event-Sourced Native Writer Helpers
# ---------------------------------------------------------------------------

def _sync_t3_projection_sequence(con: sqlite3.Connection) -> None:
    max_seq = con.execute("SELECT COALESCE(MAX(sequence), 0) FROM orchestration_events").fetchone()[0]
    now_iso = _now_utc_iso_ms()
    con.execute(
        """
        INSERT INTO orchestration_v2_projection_metadata (projection_name, schema_version, last_sequence, updated_at)
        VALUES ('thread-projections', 2, ?, ?)
        ON CONFLICT(projection_name) DO UPDATE SET last_sequence = excluded.last_sequence, updated_at = excluded.updated_at
        """,
        (int(max_seq or 0), now_iso),
    )


def _append_t3_event(
    con: sqlite3.Connection,
    *,
    aggregate_kind: str,
    stream_id: str,
    stream_version: int,
    event_type: str,
    occurred_at: str,
    actor_kind: str,
    payload: dict[str, Any],
    metadata: dict[str, Any] | None = None,
    command_id: str | None = None,
    application_event_version: int = 2,
) -> None:
    ev_id = f"event:harness-hub:{uuid.uuid4()}"
    con.execute(
        """
        INSERT INTO orchestration_events (
            event_id, aggregate_kind, stream_id, stream_version, event_type,
            occurred_at, command_id, causation_event_id, correlation_id,
            actor_kind, payload_json, metadata_json, application_event_version
        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)
        """,
        (
            ev_id,
            aggregate_kind,
            stream_id,
            stream_version,
            event_type,
            occurred_at,
            command_id,
            command_id,
            actor_kind,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            json.dumps(metadata or {}, ensure_ascii=False, separators=(",", ":")),
            application_event_version,
        ),
    )


def _ensure_t3_project(
    con: sqlite3.Connection,
    workspace_root: str,
    title: str = "",
) -> str:
    ws_norm = normalize_path(workspace_root)
    ws_key = path_key(ws_norm)
    for r in con.execute(
        "SELECT project_id, workspace_root FROM projection_projects WHERE deleted_at IS NULL"
    ).fetchall():
        if path_key(normalize_path(str(r[1] or ""))) == ws_key:
            return str(r[0])

    pid = str(uuid.uuid4())
    now_iso = _now_utc_iso_ms()
    proj_title = (title or Path(ws_norm).name or "Workspace").strip()
    con.execute(
        """
        INSERT INTO projection_projects (
            project_id, title, workspace_root, scripts_json, created_at, updated_at,
            deleted_at, default_model_selection_json, default_thread_env_mode,
            favicon_path, auto_pull, project_icon_json, pinned_at, archived_at,
            has_custom_title, tracked_folders_json
        ) VALUES (?, ?, ?, '[]', ?, ?, NULL, NULL, NULL, NULL, 0, NULL, NULL, NULL, 0, '[]')
        """,
        (pid, proj_title, ws_norm, now_iso, now_iso),
    )
    cmd_id = f"harness-hub:project:create:{pid}"
    _append_t3_event(
        con,
        aggregate_kind="project",
        stream_id=pid,
        stream_version=0,
        event_type="project.created",
        occurred_at=now_iso,
        actor_kind="client",
        command_id=cmd_id,
        payload={
            "projectId": pid,
            "title": proj_title,
            "workspaceRoot": ws_norm,
            "defaultModelSelection": None,
            "faviconPath": None,
            "projectIcon": None,
            "scripts": [],
            "createdAt": now_iso,
            "updatedAt": now_iso,
        },
    )
    return pid


def write_native_t3code_thread(
    cfg: dict[str, Any],
    *,
    thread_id: str,
    title: str,
    workspace_root: str,
    project_title: str = "",
    messages: list[dict[str, Any]],
    default_provider: str = "codex",
    model_name: str = "gpt-5",
    created_at: str = "",
    updated_at: str = "",
    archived_at: str | None = None,
    skip_if_exists: bool = False,
) -> dict[str, Any]:
    """Write a complete conversation cleanly into T3 Code statev2.sqlite (event log + projections)."""
    t3_home, _, state_db, _ = resolve_t3code_paths(cfg)
    is_real_db = normalize_path(str(t3_home)) == normalize_path(str(Path.home() / ".t3"))
    init_t3code_state_db_if_needed(state_db)
    if is_real_db:
        backup_sqlite_before_write(str(state_db), tag="t3_write")

    ws_norm = normalize_path(workspace_root or str(Path.home()))
    c_iso = _ts_to_utc_iso_ms(created_at) if created_at else _now_utc_iso_ms()
    u_iso = _ts_to_utc_iso_ms(updated_at) if updated_at else c_iso
    provider = (default_provider or "codex").strip() or "codex"
    model = (model_name or ("gpt-5" if provider == "codex" else "claude-sonnet-4-5")).strip()
    prov_thread_id = f"provider-thread:provider:{provider}:provider-instance:{provider}:native-thread:{thread_id}"

    con = sqlite3.connect(str(state_db), timeout=10.0)
    try:
        exists = con.execute(
            "SELECT 1 FROM orchestration_v2_projection_threads WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        if exists:
            if skip_if_exists:
                return {"skipped": True, "thread_id": thread_id, "messages_synced": 0}
            # Replace existing harness-synced thread cleanly inside transaction
        triggers_present = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
        }

        con.execute("BEGIN IMMEDIATE")
        if exists:
            con.execute("DELETE FROM orchestration_v2_turn_item_positions WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_turn_items WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_messages WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_provider_threads WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM provider_session_runtime WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_turn_item_counts WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_thread_item_counts WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_threads WHERE thread_id = ?", (thread_id,))

        project_id = _ensure_t3_project(con, ws_norm, title=project_title or Path(ws_norm).name)

        max_sv_row = con.execute(
            "SELECT COALESCE(MAX(stream_version), -1) FROM orchestration_events WHERE aggregate_kind = 'thread' AND stream_id = ?",
            (thread_id,),
        ).fetchone()
        sv = int(max_sv_row[0]) + 1

        thread_payload = {
            "createdBy": "system",
            "creationSource": "server",
            "id": thread_id,
            "projectId": project_id,
            "title": title,
            "providerInstanceId": provider,
            "modelSelection": {"instanceId": provider, "model": model},
            "runtimeMode": "full-access",
            "interactionMode": "default",
            "branch": None,
            "worktreePath": None,
            "linkedPullRequest": None,
            "branchPullRequest": None,
            "activeProviderThreadId": prov_thread_id,
            "historyOrigin": "harness_hub_sync",
            "lineage": {
                "parentThreadId": None,
                "relationshipToParent": None,
                "rootThreadId": thread_id,
            },
            "forkedFrom": None,
            "createdAt": c_iso,
            "updatedAt": u_iso,
            "archivedAt": archived_at,
            "settledOverride": "settled",
            "settledAt": u_iso,
            "unsettledAt": None,
            "snoozedUntil": None,
            "snoozedAt": None,
            "pinnedAt": None,
            "pinOrderKey": None,
            "activeOrderKey": None,
            "lastVisitedAt": None,
            "deletedAt": None,
        }
        con.execute(
            """
            INSERT INTO orchestration_v2_projection_threads (
                thread_id, project_id, title, default_provider, runtime_mode,
                interaction_mode, active_provider_thread_id, created_at, updated_at,
                archived_at, deleted_at, payload_json, provider_instance_id, fork_run_ids_json
            ) VALUES (?, ?, ?, ?, 'full-access', 'default', ?, ?, ?, ?, NULL, ?, ?, NULL)
            """,
            (
                thread_id,
                project_id,
                title,
                provider,
                prov_thread_id,
                c_iso,
                u_iso,
                archived_at,
                json.dumps(thread_payload, ensure_ascii=False, separators=(",", ":")),
                provider,
            ),
        )
        _append_t3_event(
            con,
            aggregate_kind="thread",
            stream_id=thread_id,
            stream_version=sv,
            event_type="thread.created",
            occurred_at=c_iso,
            actor_kind="server",
            payload=thread_payload,
            metadata={"providerInstanceId": provider},
        )
        sv += 1

        written_msgs = 0
        base_ts = _parse_iso_to_ts(c_iso) or time.time()
        for idx, m in enumerate(messages):
            role = str(m.get("role") or "user").lower()
            if role not in ("user", "assistant"):
                role = "assistant"
            text = str(m.get("text") or "").strip()
            thinking = str(m.get("thinking") or "").strip()
            tools = m.get("tools") or []
            trace_block = _format_tool_trace_block(tools) if tools else ""
            parts: list[str] = []
            if thinking:
                parts.append(f"[思考过程]\n{thinking}")
            if text and text != "（仅包含思考内容）":
                parts.append(text)
            if trace_block:
                parts.append(trace_block)
            full_text = "\n\n".join(parts).strip()
            if not full_text:
                continue

            m_iso = _ts_to_utc_iso_ms(m.get("timestamp") or (base_ts + idx * 1.0))
            msg_id = f"{thread_id}:{written_msgs:06d}"
            item_id = f"harness-sync:turn-item:{msg_id}"
            ordinal = written_msgs + 1
            created_by = "user" if role == "user" else "agent"

            msg_payload = {
                "createdBy": created_by,
                "creationSource": "server",
                "id": msg_id,
                "threadId": thread_id,
                "runId": None,
                "nodeId": None,
                "role": role,
                "text": full_text,
                "attachments": [],
                "streaming": False,
                "createdAt": m_iso,
                "updatedAt": m_iso,
            }
            con.execute(
                """
                INSERT INTO orchestration_v2_projection_messages (
                    message_id, thread_id, run_id, node_id, role, streaming,
                    created_at, updated_at, payload_json, search_text
                ) VALUES (?, ?, NULL, NULL, ?, 0, ?, ?, ?, '')
                """,
                (msg_id, thread_id, role, m_iso, m_iso, json.dumps(msg_payload, ensure_ascii=False, separators=(",", ":"))),
            )
            _append_t3_event(
                con,
                aggregate_kind="thread",
                stream_id=thread_id,
                stream_version=sv,
                event_type="message.updated",
                occurred_at=m_iso,
                actor_kind="server",
                payload=msg_payload,
            )
            sv += 1

            ti_type = "user_message" if role == "user" else "assistant_message"
            ti_payload: dict[str, Any] = {
                "id": item_id,
                "threadId": thread_id,
                "runId": None,
                "nodeId": None,
                "providerThreadId": None,
                "providerTurnId": None,
                "nativeItemRef": None,
                "parentItemId": None,
                "ordinal": ordinal,
                "status": "completed",
                "title": None,
                "startedAt": m_iso,
                "completedAt": m_iso,
                "updatedAt": m_iso,
                "createdBy": created_by,
                "creationSource": "server",
                "type": ti_type,
                "messageId": msg_id,
                "text": full_text,
                "attachments": [],
            }
            if role == "user":
                ti_payload["inputIntent"] = "turn_start"

            con.execute(
                """
                INSERT INTO orchestration_v2_projection_turn_items (
                    turn_item_id, thread_id, run_id, node_id, provider_thread_id,
                    provider_turn_id, parent_item_id, ordinal, type, status,
                    updated_at, payload_json, inline_work_output
                ) VALUES (?, ?, NULL, NULL, NULL, NULL, NULL, ?, ?, 'completed', ?, ?, 0)
                """,
                (item_id, thread_id, ordinal, ti_type, m_iso, json.dumps(ti_payload, ensure_ascii=False, separators=(",", ":"))),
            )
            con.execute(
                "INSERT INTO orchestration_v2_turn_item_positions (thread_id, turn_item_id, ordinal) VALUES (?, ?, ?)",
                (thread_id, item_id, ordinal),
            )
            _append_t3_event(
                con,
                aggregate_kind="thread",
                stream_id=thread_id,
                stream_version=sv,
                event_type="turn-item.updated",
                occurred_at=m_iso,
                actor_kind="server",
                payload=ti_payload,
            )
            sv += 1
            written_msgs += 1

        if "orchestration_v2_turn_item_counts_insert" not in triggers_present:
            con.execute(
                "INSERT OR REPLACE INTO orchestration_v2_projection_turn_item_counts (thread_id, run_key, item_count) VALUES (?, '', ?)",
                (thread_id, written_msgs),
            )
        if "orchestration_v2_thread_item_counts_count_insert" not in triggers_present:
            con.execute(
                "INSERT OR REPLACE INTO orchestration_v2_projection_thread_item_counts (thread_id, item_count) VALUES (?, ?)",
                (thread_id, written_msgs),
            )

        pt_payload = {
            "id": prov_thread_id,
            "driver": provider,
            "providerInstanceId": provider,
            "providerSessionId": None,
            "appThreadId": thread_id,
            "ownerNodeId": None,
            "nativeThreadRef": {"driver": provider, "nativeId": thread_id, "strength": "weak"},
            "nativeConversationHeadRef": None,
            "status": "idle",
            "firstRunOrdinal": None,
            "lastRunOrdinal": None,
            "handoffIds": [],
            "forkedFrom": None,
            "pendingBackgroundTasks": [],
            "contextUsage": None,
            "nativeMetadata": None,
            "goal": None,
            "createdAt": c_iso,
            "updatedAt": u_iso,
        }
        con.execute(
            """
            INSERT OR REPLACE INTO orchestration_v2_projection_provider_threads (
                provider_thread_id, thread_id, owner_node_id, provider, provider_session_id,
                status, first_run_ordinal, last_run_ordinal, updated_at, payload_json,
                driver, provider_instance_id
            ) VALUES (?, ?, NULL, ?, NULL, 'idle', NULL, NULL, ?, ?, ?, ?)
            """,
            (
                prov_thread_id,
                thread_id,
                provider,
                u_iso,
                json.dumps(pt_payload, ensure_ascii=False, separators=(",", ":")),
                provider,
                provider,
            ),
        )
        _append_t3_event(
            con,
            aggregate_kind="thread",
            stream_id=thread_id,
            stream_version=sv,
            event_type="provider-thread.updated",
            occurred_at=u_iso,
            actor_kind="server",
            payload=pt_payload,
            metadata={"driver": provider, "providerInstanceId": provider},
        )

        con.execute(
            """
            INSERT OR REPLACE INTO provider_session_runtime (
                thread_id, provider_name, adapter_key, runtime_mode, status,
                last_seen_at, resume_cursor_json, runtime_payload_json, provider_instance_id
            ) VALUES (?, ?, ?, 'full-access', 'stopped', ?, ?, ?, ?)
            """,
            (
                thread_id,
                provider,
                provider,
                u_iso,
                json.dumps({"threadId": thread_id}),
                json.dumps({"cwd": ws_norm}, ensure_ascii=False),
                provider,
            ),
        )
        _sync_t3_projection_sequence(con)
        con.commit()
    finally:
        con.close()

    return {
        "skipped": False,
        "thread_id": thread_id,
        "project_id": project_id,
        "messages_synced": written_msgs,
        "updated_at": u_iso,
    }


def sync_conversation_to_t3code(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    target_cwd: str = "",
) -> dict[str, Any]:
    """Natively write any conversation (Antigravity / Codex / DeepSeek / synthetic) into T3 Code."""
    from .adapters import read_conversation_messages

    msgs = messages if messages is not None else read_conversation_messages(cfg, conv["uid"], max_messages=0)
    if not msgs:
        raise ValueError("该对话没有可同步的消息内容")

    src_harness = str(conv.get("harness") or "hub").lower()
    src_nid = str(conv.get("native_id") or uuid.uuid4())
    label_map = {
        "antigravity": "Antigravity",
        "codex": "Codex",
        "deepseek": "DeepSeek",
        "t3code": "T3 Code",
    }
    src_tag = label_map.get(src_harness, src_harness.title())
    raw_title = (conv.get("title") or "同步会话").strip()
    display_title = raw_title if raw_title.startswith(f"[{src_tag}]") else f"[{src_tag}] {raw_title}"

    cwd = normalize_path(target_cwd or conv.get("workspace_path") or str(Path.home()))
    thread_id = f"harness-sync:{src_harness}:{src_nid}"
    provider = "codex" if src_harness == "codex" else ("antigravity" if src_harness == "antigravity" else "codex")
    model = str(conv.get("model") or ("gpt-5" if provider == "codex" else "gemini-4-neon"))

    wres = write_native_t3code_thread(
        cfg,
        thread_id=thread_id,
        title=display_title,
        workspace_root=cwd,
        project_title=str(conv.get("project_label") or Path(cwd).name),
        messages=msgs,
        default_provider=provider,
        model_name=model,
        created_at=str(conv.get("created_at") or conv.get("updated_at") or ""),
        updated_at=str(conv.get("updated_at") or ""),
        skip_if_exists=False,
    )
    warn = "T3 Code 正在运行，若左侧未立即出现新线程，请重启 T3 Code 桌面端即可完整加载。" if is_t3code_running(cfg) else ""
    return {
        "target": "t3code",
        "native_id": thread_id,
        "thread_id": thread_id,
        "uid": f"t3code:{thread_id}",
        "display_name": display_title,
        "messages_synced": int(wres.get("messages_synced") or len(msgs)),
        "updated_at": wres.get("updated_at") or "",
        "warning": warn,
        "note": f"已全量原生写入 T3 Code（{wres.get('messages_synced', len(msgs))} 条消息，含完整事件流与项目绑定）。"
        + (f" {warn}" if warn else ""),
    }


# ---------------------------------------------------------------------------
# Rename, Move, Relocate, Archive, Sleep, Wake, Delete, Purge
# ---------------------------------------------------------------------------

def rename_t3code_project(
    cfg: dict[str, Any],
    proj_path: str,
    new_name: str,
    op_id: str,
    db_reverts: list[dict[str, Any]],
) -> int:
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    if not state_db.is_file():
        return 0
    pk = path_key(normalize_path(proj_path))
    con = sqlite3.connect(str(state_db), timeout=8.0)
    updated = 0
    try:
        rows = con.execute(
            "SELECT project_id, workspace_root, title, has_custom_title FROM projection_projects WHERE deleted_at IS NULL"
        ).fetchall()
        hits = [r for r in rows if path_key(normalize_path(r[1] or "")) == pk]
        if hits:
            backup_sqlite_before_write(str(state_db), tag=f"t3_rproj_{op_id[-6:]}")
            now_iso = _now_utc_iso_ms()
            con.execute("BEGIN IMMEDIATE")
            for pid, _ws, old_title, old_hct in hits:
                db_reverts.append(
                    {
                        "db": str(state_db),
                        "table": "projection_projects",
                        "pk_col": "project_id",
                        "pk_val": pid,
                        "before": {"title": old_title, "has_custom_title": old_hct},
                    }
                )
                con.execute(
                    "UPDATE projection_projects SET title = ?, has_custom_title = 1, updated_at = ? WHERE project_id = ?",
                    (new_name, now_iso, pid),
                )
                updated += 1
            con.commit()
    finally:
        con.close()
    return updated


def rename_t3code_thread(
    cfg: dict[str, Any],
    thread_id: str,
    new_title: str,
    op_id: str,
    db_reverts: list[dict[str, Any]],
) -> bool:
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    if not state_db.is_file():
        return False
    con = sqlite3.connect(str(state_db), timeout=8.0)
    try:
        row = con.execute(
            "SELECT title, payload_json, updated_at FROM orchestration_v2_projection_threads WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        if not row:
            return False
        backup_sqlite_before_write(str(state_db), tag=f"t3_rthr_{op_id[-6:]}")
        old_title, old_payload, old_upd = row[0], row[1], row[2]
        try:
            pobj = json.loads(old_payload or "{}")
        except Exception:
            pobj = {"id": thread_id}
        now_iso = _now_utc_iso_ms()
        pobj["title"] = new_title
        pobj["updatedAt"] = now_iso
        db_reverts.append(
            {
                "db": str(state_db),
                "table": "orchestration_v2_projection_threads",
                "pk_col": "thread_id",
                "pk_val": thread_id,
                "before": {"title": old_title, "payload_json": old_payload, "updated_at": old_upd},
            }
        )
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "UPDATE orchestration_v2_projection_threads SET title = ?, payload_json = ?, updated_at = ? WHERE thread_id = ?",
            (new_title, json.dumps(pobj, ensure_ascii=False, separators=(",", ":")), now_iso, thread_id),
        )
        con.commit()
        return True
    finally:
        con.close()


def move_t3code_thread_workspace(
    cfg: dict[str, Any],
    thread_id: str,
    target_path: str,
    target_name: str,
    op_id: str,
    db_reverts: list[dict[str, Any]],
) -> bool:
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    if not state_db.is_file():
        return False
    ws_norm = normalize_path(target_path)
    con = sqlite3.connect(str(state_db), timeout=8.0)
    try:
        row = con.execute(
            "SELECT project_id, payload_json, updated_at FROM orchestration_v2_projection_threads WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        if not row:
            return False
        backup_sqlite_before_write(str(state_db), tag=f"t3_move_{op_id[-6:]}")
        now_iso = _now_utc_iso_ms()
        con.execute("BEGIN IMMEDIATE")
        target_pid = _ensure_t3_project(con, ws_norm, title=target_name)
        old_pid, old_payload, old_upd = row[0], row[1], row[2]
        try:
            pobj = json.loads(old_payload or "{}")
        except Exception:
            pobj = {"id": thread_id}
        pobj["projectId"] = target_pid
        pobj["updatedAt"] = now_iso
        db_reverts.append(
            {
                "db": str(state_db),
                "table": "orchestration_v2_projection_threads",
                "pk_col": "thread_id",
                "pk_val": thread_id,
                "before": {"project_id": old_pid, "payload_json": old_payload, "updated_at": old_upd},
            }
        )
        con.execute(
            "UPDATE orchestration_v2_projection_threads SET project_id = ?, payload_json = ?, updated_at = ? WHERE thread_id = ?",
            (target_pid, json.dumps(pobj, ensure_ascii=False, separators=(",", ":")), now_iso, thread_id),
        )
        rt = con.execute(
            "SELECT runtime_payload_json FROM provider_session_runtime WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        if rt:
            try:
                robj = json.loads(rt[0] or "{}")
            except Exception:
                robj = {}
            robj["cwd"] = ws_norm
            db_reverts.append(
                {
                    "db": str(state_db),
                    "table": "provider_session_runtime",
                    "pk_col": "thread_id",
                    "pk_val": thread_id,
                    "before": {"runtime_payload_json": rt[0]},
                }
            )
            con.execute(
                "UPDATE provider_session_runtime SET runtime_payload_json = ? WHERE thread_id = ?",
                (json.dumps(robj, ensure_ascii=False, separators=(",", ":")), thread_id),
            )
        _sync_t3_projection_sequence(con)
        con.commit()
        return True
    finally:
        con.close()


def set_t3code_thread_lifecycle(
    cfg: dict[str, Any],
    thread_id: str,
    action: str,
    op_id: str,
    db_reverts: list[dict[str, Any]],
) -> str:
    """Archive, unarchive, quarantine, or soft-delete a T3 Code thread with full rollback support."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    if not state_db.is_file():
        return ""
    con = sqlite3.connect(str(state_db), timeout=8.0)
    try:
        row = con.execute(
            "SELECT archived_at, deleted_at, payload_json, updated_at FROM orchestration_v2_projection_threads WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        if not row:
            return ""
        backup_sqlite_before_write(str(state_db), tag=f"t3_life_{op_id[-6:]}")
        old_arch, old_del, old_payload, old_upd = row[0], row[1], row[2], row[3]
        try:
            pobj = json.loads(old_payload or "{}")
        except Exception:
            pobj = {"id": thread_id}
        now_iso = _now_utc_iso_ms()

        new_arch = old_arch
        new_del = old_del
        if action == "archive":
            new_arch = now_iso
            pobj["archivedAt"] = now_iso
            msg = "已更新 T3 Code 归档状态 (archivedAt)"
        elif action == "unarchive":
            new_arch = None
            pobj["archivedAt"] = None
            msg = "已取消 T3 Code 会话归档"
        elif action in ("quarantine", "delete"):
            new_del = now_iso
            pobj["deletedAt"] = now_iso
            msg = "已在 T3 Code 中安全移除该会话 (deleted_at，可完整回滚)"
        else:
            return ""

        pobj["updatedAt"] = now_iso
        db_reverts.append(
            {
                "db": str(state_db),
                "table": "orchestration_v2_projection_threads",
                "pk_col": "thread_id",
                "pk_val": thread_id,
                "before": {
                    "archived_at": old_arch,
                    "deleted_at": old_del,
                    "payload_json": old_payload,
                    "updated_at": old_upd,
                },
            }
        )
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            """
            UPDATE orchestration_v2_projection_threads
            SET archived_at = ?, deleted_at = ?, payload_json = ?, updated_at = ?
            WHERE thread_id = ?
            """,
            (new_arch, new_del, json.dumps(pobj, ensure_ascii=False, separators=(",", ":")), now_iso, thread_id),
        )
        con.commit()
        return msg
    finally:
        con.close()


def set_t3code_project_archived(
    cfg: dict[str, Any],
    paths: list[str],
    archived: bool,
    op_id: str,
    db_reverts: list[dict[str, Any]],
) -> int:
    """Archive or unarchive T3 Code projects and their threads for sleep/wake."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    if not state_db.is_file():
        return 0
    cand_norms = [normalize_path(p) for p in paths if p]
    if not cand_norms:
        return 0

    con = sqlite3.connect(str(state_db), timeout=8.0)
    count = 0
    try:
        projs = con.execute(
            "SELECT project_id, workspace_root, archived_at FROM projection_projects WHERE deleted_at IS NULL"
        ).fetchall()
        hit_pids = [
            r[0]
            for r in projs
            if r[1] and any(is_subpath(normalize_path(r[1]), cp) for cp in cand_norms)
        ]
        if not hit_pids:
            return 0
        backup_sqlite_before_write(str(state_db), tag=f"t3_parch_{op_id[-6:]}")
        now_iso = _now_utc_iso_ms()
        new_arch = now_iso if archived else None
        con.execute("BEGIN IMMEDIATE")
        for pid, _ws, old_arch in projs:
            if pid not in hit_pids:
                continue
            db_reverts.append(
                {
                    "db": str(state_db),
                    "table": "projection_projects",
                    "pk_col": "project_id",
                    "pk_val": pid,
                    "before": {"archived_at": old_arch},
                }
            )
            con.execute(
                "UPDATE projection_projects SET archived_at = ?, updated_at = ? WHERE project_id = ?",
                (new_arch, now_iso, pid),
            )
        ph = ",".join("?" for _ in hit_pids)
        for tid, old_tarch, old_payload in con.execute(
            f"SELECT thread_id, archived_at, payload_json FROM orchestration_v2_projection_threads WHERE deleted_at IS NULL AND project_id IN ({ph})",
            hit_pids,
        ).fetchall():
            try:
                pobj = json.loads(old_payload or "{}")
            except Exception:
                pobj = {"id": tid}
            pobj["archivedAt"] = new_arch
            db_reverts.append(
                {
                    "db": str(state_db),
                    "table": "orchestration_v2_projection_threads",
                    "pk_col": "thread_id",
                    "pk_val": tid,
                    "before": {"archived_at": old_tarch, "payload_json": old_payload},
                }
            )
            con.execute(
                "UPDATE orchestration_v2_projection_threads SET archived_at = ?, payload_json = ?, updated_at = ? WHERE thread_id = ?",
                (new_arch, json.dumps(pobj, ensure_ascii=False, separators=(",", ":")), now_iso, tid),
            )
            count += 1
        con.commit()
    finally:
        con.close()
    return count


def purge_t3code_project(cfg: dict[str, Any], proj_path: str) -> int:
    """Permanently purge a project's T3 Code rows from statev2.sqlite."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    if not state_db.is_file():
        return 0
    norm_p = normalize_path(proj_path)
    con = sqlite3.connect(str(state_db), timeout=10.0)
    removed_threads = 0
    try:
        pids = [
            r[0]
            for r in con.execute("SELECT project_id, workspace_root FROM projection_projects").fetchall()
            if r[1] and is_subpath(normalize_path(r[1]), norm_p)
        ]
        if not pids:
            return 0
        backup_sqlite_before_write(str(state_db), tag="purge_proj")
        ph_p = ",".join("?" for _ in pids)
        tids = [
            r[0]
            for r in con.execute(
                f"SELECT thread_id FROM orchestration_v2_projection_threads WHERE project_id IN ({ph_p})",
                pids,
            ).fetchall()
        ]
        con.execute("BEGIN IMMEDIATE")
        if tids:
            ph_t = ",".join("?" for _ in tids)
            for tbl in (
                "orchestration_v2_turn_item_positions",
                "orchestration_v2_projection_turn_items",
                "orchestration_v2_projection_messages",
                "orchestration_v2_projection_provider_threads",
                "provider_session_runtime",
                "orchestration_v2_projection_turn_item_counts",
                "orchestration_v2_projection_thread_item_counts",
                "orchestration_v2_projection_threads",
            ):
                con.execute(f'DELETE FROM "{tbl}" WHERE thread_id IN ({ph_t})', tids)
            removed_threads = len(tids)
        con.execute(f"DELETE FROM projection_projects WHERE project_id IN ({ph_p})", pids)
        con.commit()
    finally:
        con.close()
    return removed_threads


def _replace_prefix(val: str, old_norm: str, new_norm: str) -> str | None:
    if not val:
        return None
    cur = normalize_path(val)
    if not is_subpath(cur, old_norm):
        return None
    if path_key(cur) == path_key(old_norm):
        return new_norm
    rel = os.path.relpath(cur, old_norm)
    return normalize_path(os.path.join(new_norm, rel))


def preview_remap_t3code_paths(cfg: dict[str, Any], old_norm: str, new_norm: str) -> tuple[int, int]:
    """Return (affected_projects, affected_threads) for relocate preview."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    con = _connect_ro(state_db)
    if not con:
        return 0, 0
    proj_cnt = 0
    thr_cnt = 0
    try:
        hit_pids: set[str] = set()
        for r in con.execute("SELECT project_id, workspace_root FROM projection_projects WHERE deleted_at IS NULL").fetchall():
            if _replace_prefix(str(r["workspace_root"] or ""), old_norm, new_norm):
                hit_pids.add(str(r["project_id"]))
        proj_cnt = len(hit_pids)
        if hit_pids:
            ph = ",".join("?" for _ in hit_pids)
            thr_cnt = int(
                con.execute(
                    f"SELECT COUNT(*) FROM orchestration_v2_projection_threads WHERE deleted_at IS NULL AND project_id IN ({ph})",
                    list(hit_pids),
                ).fetchone()[0]
                or 0
            )
    except Exception:
        pass
    finally:
        con.close()
    return proj_cnt, thr_cnt


def remap_t3code_paths(
    cfg: dict[str, Any],
    old_norm: str,
    new_norm: str,
    op_id: str,
    db_reverts: list[dict[str, Any]],
    *,
    preserve_workspace_names: bool = True,
    skipped_keys: set[str] | None = None,
) -> tuple[int, int]:
    """Update projection_projects.workspace_root and provider_session_runtime cwd during relocate."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    if not state_db.is_file():
        return 0, 0

    sk_set = skipped_keys or set()

    def _safe_rep(raw: str) -> str | None:
        if not raw:
            return None
        cur = normalize_path(raw)
        for sk in sk_set:
            if is_subpath(cur, sk):
                return None
        return _replace_prefix(raw, old_norm, new_norm)

    con = sqlite3.connect(str(state_db), timeout=8.0)
    proj_cnt = 0
    thr_cnt = 0
    try:
        projs = con.execute(
            "SELECT project_id, title, workspace_root, has_custom_title FROM projection_projects WHERE deleted_at IS NULL"
        ).fetchall()
        proj_hits = []
        for pid, ptitle, ws, hct in projs:
            nw = _safe_rep(ws or "")
            if nw:
                proj_hits.append((pid, ptitle, ws, hct, nw))

        rts = con.execute("SELECT thread_id, runtime_payload_json FROM provider_session_runtime").fetchall()
        rt_hits = []
        for tid, rjson in rts:
            try:
                robj = json.loads(rjson or "{}")
            except Exception:
                continue
            nw = _safe_rep(str(robj.get("cwd") or ""))
            if nw:
                rt_hits.append((tid, rjson, robj, nw))

        if proj_hits or rt_hits:
            backup_sqlite_before_write(str(state_db), tag=f"t3_reloc_{op_id[-6:]}")
            now_iso = _now_utc_iso_ms()
            con.execute("BEGIN IMMEDIATE")
            for pid, ptitle, old_ws, hct, new_ws in proj_hits:
                new_title = ptitle
                if not preserve_workspace_names and not hct and path_key(old_ws) == path_key(old_norm):
                    new_title = Path(new_ws).name
                db_reverts.append(
                    {
                        "db": str(state_db),
                        "table": "projection_projects",
                        "pk_col": "project_id",
                        "pk_val": pid,
                        "before": {"workspace_root": old_ws, "title": ptitle},
                    }
                )
                con.execute(
                    "UPDATE projection_projects SET workspace_root = ?, title = ?, updated_at = ? WHERE project_id = ?",
                    (new_ws, new_title, now_iso, pid),
                )
                _append_t3_event(
                    con,
                    aggregate_kind="project",
                    stream_id=pid,
                    stream_version=1,
                    event_type="project.meta-updated",
                    occurred_at=now_iso,
                    actor_kind="client",
                    payload={"projectId": pid, "workspaceRoot": new_ws, "title": new_title, "updatedAt": now_iso},
                )
                proj_cnt += 1

            for tid, old_rjson, robj, new_ws in rt_hits:
                robj["cwd"] = new_ws
                db_reverts.append(
                    {
                        "db": str(state_db),
                        "table": "provider_session_runtime",
                        "pk_col": "thread_id",
                        "pk_val": tid,
                        "before": {"runtime_payload_json": old_rjson},
                    }
                )
                con.execute(
                    "UPDATE provider_session_runtime SET runtime_payload_json = ? WHERE thread_id = ?",
                    (json.dumps(robj, ensure_ascii=False, separators=(",", ":")), tid),
                )
                thr_cnt += 1

            _sync_t3_projection_sequence(con)
            con.commit()
    finally:
        con.close()
    return proj_cnt, thr_cnt


# ---------------------------------------------------------------------------
# Cloud Sync Export & Non-Destructive Restore
# ---------------------------------------------------------------------------

def export_t3code_project_bundle(cfg: dict[str, Any], thread_ids: list[str]) -> dict[str, Any] | None:
    """Export complete raw T3 Code rows for selected threads for bundle.zip."""
    if not thread_ids:
        return None
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    con = _connect_ro(state_db)
    if not con:
        return None
    try:
        ph = ",".join("?" for _ in thread_ids)
        threads = [
            dict(r)
            for r in con.execute(
                f"SELECT * FROM orchestration_v2_projection_threads WHERE thread_id IN ({ph})",
                thread_ids,
            ).fetchall()
        ]
        if not threads:
            return None
        pids = sorted({str(t.get("project_id") or "") for t in threads if t.get("project_id")})
        projects = []
        if pids:
            ph_p = ",".join("?" for _ in pids)
            projects = [dict(r) for r in con.execute(f"SELECT * FROM projection_projects WHERE project_id IN ({ph_p})", pids).fetchall()]
        messages = [
            dict(r)
            for r in con.execute(
                f"SELECT * FROM orchestration_v2_projection_messages WHERE thread_id IN ({ph}) ORDER BY created_at ASC, rowid ASC",
                thread_ids,
            ).fetchall()
        ]
        turn_items = [
            dict(r)
            for r in con.execute(
                f"SELECT * FROM orchestration_v2_projection_turn_items WHERE thread_id IN ({ph}) ORDER BY ordinal ASC",
                thread_ids,
            ).fetchall()
        ]
        positions = [
            dict(r)
            for r in con.execute(
                f"SELECT * FROM orchestration_v2_turn_item_positions WHERE thread_id IN ({ph}) ORDER BY ordinal ASC",
                thread_ids,
            ).fetchall()
        ]
        provider_threads = [
            dict(r)
            for r in con.execute(
                f"SELECT * FROM orchestration_v2_projection_provider_threads WHERE thread_id IN ({ph})",
                thread_ids,
            ).fetchall()
        ]
        session_runtime = [
            dict(r)
            for r in con.execute(
                f"SELECT * FROM provider_session_runtime WHERE thread_id IN ({ph})",
                thread_ids,
            ).fetchall()
        ]
        return {
            "version": 2,
            "projects": projects,
            "threads": threads,
            "messages": messages,
            "turn_items": turn_items,
            "positions": positions,
            "provider_threads": provider_threads,
            "session_runtime": session_runtime,
        }
    finally:
        con.close()


def restore_t3code_project_bundle(
    cfg: dict[str, Any],
    bundle_data: dict[str, Any],
    *,
    target_path: str,
    display_name: str,
) -> tuple[int, int, list[str]]:
    """Non-destructively restore exported T3 Code rows into target PC's statev2.sqlite."""
    threads = bundle_data.get("threads") or []
    if not threads:
        return 0, 0, []

    t3_home, _, state_db, _ = resolve_t3code_paths(cfg)
    is_real_db = normalize_path(str(t3_home)) == normalize_path(str(Path.home() / ".t3"))
    init_t3code_state_db_if_needed(state_db)
    if is_real_db:
        backup_sqlite_before_write(str(state_db), tag="cloud_pull")

    ws_norm = normalize_path(target_path)
    msgs_by_tid: dict[str, list[dict[str, Any]]] = {}
    for m in bundle_data.get("messages") or []:
        msgs_by_tid.setdefault(str(m.get("thread_id") or ""), []).append(m)
    ti_by_tid: dict[str, list[dict[str, Any]]] = {}
    for ti in bundle_data.get("turn_items") or []:
        ti_by_tid.setdefault(str(ti.get("thread_id") or ""), []).append(ti)
    pos_by_tid: dict[str, list[dict[str, Any]]] = {}
    for pos in bundle_data.get("positions") or []:
        pos_by_tid.setdefault(str(pos.get("thread_id") or ""), []).append(pos)
    pt_by_tid: dict[str, list[dict[str, Any]]] = {}
    for pt in bundle_data.get("provider_threads") or []:
        pt_by_tid.setdefault(str(pt.get("thread_id") or ""), []).append(pt)
    rt_by_tid: dict[str, list[dict[str, Any]]] = {}
    for rt in bundle_data.get("session_runtime") or []:
        rt_by_tid.setdefault(str(rt.get("thread_id") or ""), []).append(rt)

    restored = 0
    skipped = 0
    warnings: list[str] = []

    con = sqlite3.connect(str(state_db), timeout=10.0)
    try:
        triggers_present = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
        }
        existing_tids = {
            r[0] for r in con.execute("SELECT thread_id FROM orchestration_v2_projection_threads").fetchall()
        }
        con.execute("BEGIN IMMEDIATE")
        target_pid = _ensure_t3_project(con, ws_norm, title=display_name)
        now_iso = _now_utc_iso_ms()

        for t in threads:
            tid = str(t.get("thread_id") or "")
            if not tid or tid in existing_tids:
                skipped += 1
                continue
            try:
                tp = json.loads(t.get("payload_json") or "{}")
            except Exception:
                tp = {}
            tp["projectId"] = target_pid
            tp["worktreePath"] = None
            t_payload_str = json.dumps(tp, ensure_ascii=False, separators=(",", ":"))
            c_iso = str(t.get("created_at") or now_iso)
            u_iso = str(t.get("updated_at") or c_iso)

            con.execute(
                """
                INSERT INTO orchestration_v2_projection_threads (
                    thread_id, project_id, title, default_provider, runtime_mode,
                    interaction_mode, active_provider_thread_id, created_at, updated_at,
                    archived_at, deleted_at, payload_json, provider_instance_id, fork_run_ids_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    target_pid,
                    str(t.get("title") or tid),
                    str(t.get("default_provider") or "codex"),
                    str(t.get("runtime_mode") or "full-access"),
                    str(t.get("interaction_mode") or "default"),
                    t.get("active_provider_thread_id"),
                    c_iso,
                    u_iso,
                    t.get("archived_at"),
                    t.get("deleted_at"),
                    t_payload_str,
                    t.get("provider_instance_id") or t.get("default_provider") or "codex",
                    t.get("fork_run_ids_json"),
                ),
            )
            sv = 0
            _append_t3_event(
                con,
                aggregate_kind="thread",
                stream_id=tid,
                stream_version=sv,
                event_type="thread.created",
                occurred_at=c_iso,
                actor_kind="server",
                payload=tp,
            )
            sv += 1

            for m in msgs_by_tid.get(tid, []):
                con.execute(
                    """
                    INSERT OR IGNORE INTO orchestration_v2_projection_messages (
                        message_id, thread_id, run_id, node_id, role, streaming,
                        created_at, updated_at, payload_json, search_text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        m["message_id"],
                        tid,
                        m.get("run_id"),
                        m.get("node_id"),
                        m.get("role") or "assistant",
                        int(m.get("streaming") or 0),
                        m.get("created_at") or c_iso,
                        m.get("updated_at") or u_iso,
                        m.get("payload_json") or "{}",
                        m.get("search_text") or "",
                    ),
                )
                try:
                    mp = json.loads(m.get("payload_json") or "{}")
                    _append_t3_event(
                        con,
                        aggregate_kind="thread",
                        stream_id=tid,
                        stream_version=sv,
                        event_type="message.updated",
                        occurred_at=str(m.get("updated_at") or u_iso),
                        actor_kind="server",
                        payload=mp,
                    )
                    sv += 1
                except Exception:
                    pass

            t_items = ti_by_tid.get(tid, [])
            for ti in t_items:
                con.execute(
                    """
                    INSERT OR IGNORE INTO orchestration_v2_projection_turn_items (
                        turn_item_id, thread_id, run_id, node_id, provider_thread_id,
                        provider_turn_id, parent_item_id, ordinal, type, status,
                        updated_at, payload_json, inline_work_output
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ti["turn_item_id"],
                        tid,
                        ti.get("run_id"),
                        ti.get("node_id"),
                        ti.get("provider_thread_id"),
                        ti.get("provider_turn_id"),
                        ti.get("parent_item_id"),
                        int(ti.get("ordinal") or 1),
                        ti.get("type") or "assistant_message",
                        ti.get("status") or "completed",
                        ti.get("updated_at") or u_iso,
                        ti.get("payload_json") or "{}",
                        int(ti.get("inline_work_output") or 0),
                    ),
                )
            for pos in pos_by_tid.get(tid, []):
                con.execute(
                    "INSERT OR IGNORE INTO orchestration_v2_turn_item_positions (thread_id, turn_item_id, ordinal) VALUES (?, ?, ?)",
                    (tid, pos["turn_item_id"], int(pos.get("ordinal") or 1)),
                )
            if "orchestration_v2_turn_item_counts_insert" not in triggers_present:
                con.execute(
                    "INSERT OR REPLACE INTO orchestration_v2_projection_turn_item_counts (thread_id, run_key, item_count) VALUES (?, '', ?)",
                    (tid, len(t_items)),
                )
            if "orchestration_v2_thread_item_counts_count_insert" not in triggers_present:
                con.execute(
                    "INSERT OR REPLACE INTO orchestration_v2_projection_thread_item_counts (thread_id, item_count) VALUES (?, ?)",
                    (tid, len(t_items)),
                )

            for pt in pt_by_tid.get(tid, []):
                con.execute(
                    """
                    INSERT OR REPLACE INTO orchestration_v2_projection_provider_threads (
                        provider_thread_id, thread_id, owner_node_id, provider, provider_session_id,
                        status, first_run_ordinal, last_run_ordinal, updated_at, payload_json,
                        driver, provider_instance_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pt["provider_thread_id"],
                        tid,
                        pt.get("owner_node_id"),
                        pt.get("provider") or "codex",
                        pt.get("provider_session_id"),
                        pt.get("status") or "idle",
                        pt.get("first_run_ordinal"),
                        pt.get("last_run_ordinal"),
                        pt.get("updated_at") or u_iso,
                        pt.get("payload_json") or "{}",
                        pt.get("driver") or pt.get("provider") or "codex",
                        pt.get("provider_instance_id") or pt.get("provider") or "codex",
                    ),
                )

            for rt in rt_by_tid.get(tid, []):
                try:
                    robj = json.loads(rt.get("runtime_payload_json") or "{}")
                except Exception:
                    robj = {}
                robj["cwd"] = ws_norm
                con.execute(
                    """
                    INSERT OR REPLACE INTO provider_session_runtime (
                        thread_id, provider_name, adapter_key, runtime_mode, status,
                        last_seen_at, resume_cursor_json, runtime_payload_json, provider_instance_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        tid,
                        rt.get("provider_name") or "codex",
                        rt.get("adapter_key") or "codex",
                        rt.get("runtime_mode") or "full-access",
                        rt.get("status") or "stopped",
                        rt.get("last_seen_at") or u_iso,
                        rt.get("resume_cursor_json"),
                        json.dumps(robj, ensure_ascii=False, separators=(",", ":")),
                        rt.get("provider_instance_id") or "codex",
                    ),
                )

            existing_tids.add(tid)
            restored += 1

        _sync_t3_projection_sequence(con)
        con.commit()
    finally:
        con.close()

    if is_real_db and restored > 0 and is_t3code_running(cfg):
        warnings.append("T3 Code 客户端正在运行，侧边栏已缓存旧状态；重启一次 T3 Code 即可显示刚拉取的新线程。")
    return restored, skipped, warnings


# ---------------------------------------------------------------------------
# Fast Batch & Single-Thread Token / Context Telemetry
# ---------------------------------------------------------------------------

def extract_t3code_batch_telemetry(cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Fast single-pass token/context estimation for all T3 Code threads."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    con = _connect_ro(state_db)
    if not con:
        return {}

    result: dict[str, dict[str, Any]] = {}
    try:
        tbls = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "orchestration_v2_projection_threads" not in tbls:
            return {}

        ctx_usage_map: dict[str, dict[str, Any]] = {}
        if "orchestration_v2_projection_provider_threads" in tbls:
            for r in con.execute("SELECT thread_id, payload_json FROM orchestration_v2_projection_provider_threads").fetchall():
                try:
                    p = json.loads(r["payload_json"] or "{}")
                    cu = p.get("contextUsage")
                    if isinstance(cu, dict):
                        ctx_usage_map[str(r["thread_id"])] = cu
                except Exception:
                    pass

        for r in con.execute(
            "SELECT thread_id, default_provider, payload_json FROM orchestration_v2_projection_threads WHERE deleted_at IS NULL"
        ).fetchall():
            tid = str(r["thread_id"])
            try:
                tp = json.loads(r["payload_json"] or "{}")
            except Exception:
                tp = {}
            model = str(((tp.get("modelSelection") or {}).get("model")) or "")
            if not model:
                prov = str(r["default_provider"] or "").lower()
                model = "claude-sonnet" if "claude" in prov else ("gemini-pro" if "antigravity" in prov else "codex")
            result[f"t3code:{tid}"] = {
                "model": model,
                "new_input_tokens": 0,
                "cache_read_tokens": 0,
                "output_tokens": 0,
                "reasoning_tokens": 0,
                "api_calls": 0,
                "turns": 0,
                "tool_calls": 0,
                "start_context": 0,
                "peak_context": 0,
                "current_context": 0,
                "context_window": 0,
                "recorded_cost_usd": 0.0,
                "trajectory": [],
            }

        if "orchestration_v2_projection_messages" in tbls:
            for r in con.execute(
                "SELECT thread_id, role, length(payload_json) AS plen FROM orchestration_v2_projection_messages"
            ).fetchall():
                uid = f"t3code:{r['thread_id']}"
                acc = result.get(uid)
                if not acc:
                    continue
                role = str(r["role"] or "").lower()
                # Subtract JSON envelope overhead (~240 bytes) before conservative char/token estimate
                content_est = max(0, int((int(r["plen"] or 0) - 220) / 3.2))
                if role == "user":
                    acc["turns"] += 1
                    acc["new_input_tokens"] += max(20, content_est)
                else:
                    acc["api_calls"] += 1
                    acc["output_tokens"] += max(20, content_est)
                    cur_ctx = acc["new_input_tokens"] + acc["output_tokens"]
                    if acc["start_context"] == 0 and cur_ctx > 0:
                        acc["start_context"] = cur_ctx
                    if cur_ctx > acc["peak_context"]:
                        acc["peak_context"] = cur_ctx
                    acc["current_context"] = cur_ctx

        for tid, cu in ctx_usage_map.items():
            acc = result.get(f"t3code:{tid}")
            if not acc:
                continue
            used = int(cu.get("usedTokens") or cu.get("totalTokens") or 0)
            win = int(cu.get("contextWindow") or cu.get("maxTokens") or 0)
            if used > 0:
                acc["current_context"] = used
                if used > acc["peak_context"]:
                    acc["peak_context"] = used
            if win > 0:
                acc["context_window"] = win
    finally:
        con.close()
    return result


def extract_t3code_raw_telemetry(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    include_trajectory: bool = False,
) -> dict[str, Any]:
    """Single-thread token/context/trajectory telemetry for /api/tokens/detail."""
    tid = str(conv.get("native_id") or "")
    msgs = read_t3code_messages(cfg, tid, max_messages=0)
    new_in = 0
    out_tok = 0
    turns = 0
    api_calls = 0
    start_ctx = 0
    peak_ctx = 0
    current_ctx = 0
    model = str(conv.get("model") or "")
    trajectory: list[dict[str, Any]] = []

    running_ctx = 0
    for m in msgs:
        role = m.get("role", "user")
        txt = m.get("text") or ""
        tok = max(12, int(len(txt) / 3.0))
        if m.get("model") and not model:
            model = str(m["model"])
        if role == "user":
            turns += 1
            new_in += tok
            running_ctx += tok
        else:
            api_calls += 1
            out_tok += tok
            running_ctx += tok
            if start_ctx == 0:
                start_ctx = running_ctx
            if running_ctx > peak_ctx:
                peak_ctx = running_ctx
            current_ctx = running_ctx
            if include_trajectory:
                trajectory.append(
                    {
                        "step": len(trajectory) + 1,
                        "context": running_ctx,
                        "new_input": tok,
                        "cache_read": 0,
                        "output": tok,
                        "ts": str(m.get("timestamp") or ""),
                    }
                )

    if len(trajectory) > 80:
        step = len(trajectory) / 80.0
        trajectory = [trajectory[int(i * step)] for i in range(79)] + [trajectory[-1]]

    return {
        "model": model or "codex",
        "new_input_tokens": new_in,
        "cache_read_tokens": 0,
        "output_tokens": out_tok,
        "reasoning_tokens": 0,
        "api_calls": api_calls,
        "turns": turns,
        "tool_calls": 0,
        "start_context": start_ctx,
        "peak_context": peak_ctx,
        "current_context": current_ctx,
        "context_window": 0,
        "recorded_cost_usd": 0.0,
        "trajectory": trajectory,
    }
