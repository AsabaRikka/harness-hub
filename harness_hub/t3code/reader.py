"""T3 Code DB bootstrap, project/thread scanning, transcript reading, and search."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from ..native_sync import _format_tool_trace_block
from ..paths import normalize_path, path_key
from .common import (
    _clean_title,
    _connect_ro,
    _now_utc_iso_ms,
    _parse_iso_to_ts,
    _ts_to_iso,
    is_t3code_running,
    resolve_t3code_paths,
)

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


