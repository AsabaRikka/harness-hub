"""T3 Code project bundle export and non-destructive restore."""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path, path_key
from .common import _connect_ro, _now_utc_iso_ms, is_t3code_running, resolve_t3code_paths
from .ops import _replace_prefix
from .reader import init_t3code_state_db_if_needed
from .writer import _append_t3_event, _ensure_t3_project, _sync_t3_projection_sequence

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


