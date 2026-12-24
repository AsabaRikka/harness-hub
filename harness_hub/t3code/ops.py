"""T3 Code rename, workspace move, lifecycle, archive, purge, and path remap ops."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path, path_key
from .common import _connect_ro, _now_utc_iso_ms, resolve_t3code_paths
from .writer import _append_t3_event, _ensure_t3_project, _sync_t3_projection_sequence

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


