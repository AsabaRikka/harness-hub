"""Codex Desktop sidebar store pruning helpers (state_5.sqlite + .codex-global-state.*)."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from ..journal import snapshot_files
from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path, path_key
from .protobuf_utils import _codex_root


def _is_inactive_codex_path(raw_path: str) -> bool:
    low = normalize_path(str(raw_path or "")).replace("/", "\\").lower()
    return "\\inactive projects\\" in low or low.endswith("\\inactive projects")


def prune_codex_sidebar_projects(
    cfg: dict[str, Any],
    target_paths: list[str] | None = None,
    *,
    remove_all_inactive: bool = False,
    op_id: str = "",
    snaps: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    """Remove slept/inactive project entries from Codex Desktop sidebar stores.

    Cleans all three Codex Desktop stores:
      1. `state_5.sqlite` (`project_roots` & `projects`)
      2. `.codex-global-state.sqlite` (`settings` where scope='global')
      3. `.codex-global-state.json`
    """
    norm_targets = [normalize_path(p) for p in (target_paths or []) if p]

    def _match_path(p: str) -> bool:
        if not p:
            return False
        np = normalize_path(p)
        if remove_all_inactive and _is_inactive_codex_path(np):
            return True
        return any(is_subpath(np, tp) for tp in norm_targets)

    cx_dir = _codex_root(cfg)
    cx_db = Path(cfg.get("harnesses", {}).get("codex", {}).get("state_db", "") or (cx_dir / "state_5.sqlite"))
    gs_json = cx_dir / ".codex-global-state.json"
    gs_db = cx_dir / ".codex-global-state.sqlite"

    removed_ids: set[str] = set()
    db_removed = 0
    json_changes = 0
    gs_db_changes = 0

    # 1. state_5.sqlite (project_roots & projects)
    if cx_db.is_file():
        con = sqlite3.connect(str(cx_db), timeout=10.0)
        try:
            tables = {str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "project_roots" in tables and "projects" in tables:
                root_rows = con.execute("SELECT project_id, path FROM project_roots").fetchall()
                keep_ids: set[str] = set()
                drop_ids: set[str] = set()
                for pid, rpath in root_rows:
                    spid = str(pid or "")
                    if _match_path(str(rpath or "")):
                        drop_ids.add(spid)
                    else:
                        keep_ids.add(spid)
                drop_ids -= keep_ids
                if drop_ids:
                    backup_sqlite_before_write(str(cx_db), tag="prune_codex_proj")
                    con.execute("BEGIN IMMEDIATE")
                    for pid in drop_ids:
                        con.execute("DELETE FROM project_roots WHERE project_id = ?", (pid,))
                        con.execute("DELETE FROM projects WHERE id = ?", (pid,))
                    con.commit()
                    removed_ids.update(drop_ids)
                    db_removed = len(drop_ids)
        finally:
            con.close()

    def _mutate_gs_dict(gs: dict[str, Any]) -> int:
        changed = 0
        lp = gs.get("local-projects")
        if isinstance(lp, dict):
            for pid in list(lp.keys()):
                obj = lp.get(pid) if isinstance(lp.get(pid), dict) else {}
                roots = obj.get("rootPaths") or []
                if pid in removed_ids or (roots and all(_match_path(str(r)) for r in roots)):
                    removed_ids.add(str(pid))
                    lp.pop(pid, None)
                    changed += 1
            if changed:
                gs["local-projects"] = lp

        porder = gs.get("project-order")
        if isinstance(porder, list) and removed_ids:
            new_order = [pid for pid in porder if str(pid) not in removed_ids]
            if len(new_order) != len(porder):
                gs["project-order"] = new_order
                changed += len(porder) - len(new_order)

        spto = gs.get("sidebar-project-thread-orders")
        if isinstance(spto, dict) and removed_ids:
            for pid in list(spto.keys()):
                if str(pid) in removed_ids:
                    spto.pop(pid, None)
                    changed += 1
            gs["sidebar-project-thread-orders"] = spto

        for k in list(gs.keys()):
            val = gs.get(k)
            if (
                k in ("electron-saved-workspace-roots", "active-workspace-roots")
                or k.startswith("electron-owner-value:electron-saved-workspace-roots:")
            ) and isinstance(val, list):
                new_list = [x for x in val if not _match_path(str(x))]
                if len(new_list) != len(val):
                    gs[k] = new_list
                    changed += len(val) - len(new_list)
            elif (
                k == "electron-workspace-root-labels"
                or k.startswith("electron-owner-value:electron-workspace-root-labels:")
            ) and isinstance(val, dict):
                drop_keys = [rk for rk in val.keys() if _match_path(str(rk))]
                if drop_keys:
                    for rk in drop_keys:
                        val.pop(rk, None)
                    gs[k] = val
                    changed += len(drop_keys)
        return changed

    # 2. .codex-global-state.sqlite (primary store for Codex Desktop 26.x)
    if gs_db.is_file():
        con = sqlite3.connect(str(gs_db), timeout=10.0)
        try:
            tables = {str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "settings" in tables:
                rows = con.execute("SELECT key, value FROM settings WHERE scope = 'global'").fetchall()
                gs_view: dict[str, Any] = {}
                raw_keys: set[str] = set()
                for k, v_raw in rows:
                    ks = str(k)
                    if (
                        ks in ("local-projects", "project-order", "sidebar-project-thread-orders", "electron-saved-workspace-roots", "active-workspace-roots", "electron-workspace-root-labels")
                        or ks.startswith("electron-owner-value:electron-saved-workspace-roots:")
                        or ks.startswith("electron-owner-value:electron-workspace-root-labels:")
                    ):
                        raw_keys.add(ks)
                        try:
                            gs_view[ks] = json.loads(v_raw) if isinstance(v_raw, str) else v_raw
                        except Exception:
                            pass
                before_copy = {k: json.dumps(v, ensure_ascii=False, sort_keys=True) for k, v in gs_view.items()}
                gs_db_changes = _mutate_gs_dict(gs_view)
                if gs_db_changes:
                    backup_sqlite_before_write(str(gs_db), tag="prune_codex_gs")
                    con.execute("BEGIN IMMEDIATE")
                    for ks in raw_keys:
                        new_ser = json.dumps(gs_view[ks], ensure_ascii=False, sort_keys=True)
                        if new_ser != before_copy.get(ks):
                            con.execute(
                                "UPDATE settings SET value = ? WHERE scope = 'global' AND key = ?",
                                (json.dumps(gs_view[ks], ensure_ascii=False), ks),
                            )
                    con.commit()
        finally:
            con.close()

    # 3. .codex-global-state.json mirror
    if gs_json.is_file():
        try:
            if op_id and snaps is not None:
                snaps.extend(snapshot_files(op_id, [str(gs_json)]))
            gs_data = json.loads(gs_json.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(gs_data, dict):
                json_changes = _mutate_gs_dict(gs_data)
                if json_changes:
                    gs_json.write_text(json.dumps(gs_data, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    return {
        "db_projects_removed": db_removed,
        "global_sqlite_changes": gs_db_changes,
        "global_json_changes": json_changes,
        "total_project_ids": len(removed_ids),
    }


def ensure_codex_sidebar_project(
    cfg: dict[str, Any],
    project_path: str,
    project_name: str = "",
    *,
    thread_ids: list[str] | None = None,
    op_id: str = "",
    snaps: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Ensure a woke/active project is registered in all 3 Codex Desktop sidebar stores.

    Restores:
      1. `state_5.sqlite` (`projects` & `project_roots`)
      2. `.codex-global-state.sqlite` (`local-projects`, `project-order`, `thread-project-assignments`, `projectless-thread-ids`)
      3. `.codex-global-state.json` mirror
    """
    norm_p = normalize_path(project_path)
    if not norm_p:
        return {"ok": False, "project_id": ""}
    pk = path_key(norm_p)
    label = (project_name or Path(norm_p).name).strip() or Path(norm_p).name
    now_ms = int(time.time() * 1000)

    cx_dir = _codex_root(cfg)
    cx_db = Path(cfg.get("harnesses", {}).get("codex", {}).get("state_db", "") or (cx_dir / "state_5.sqlite"))
    gs_json = cx_dir / ".codex-global-state.json"
    gs_db = cx_dir / ".codex-global-state.sqlite"

    pid = ""
    matched_tids: list[str] = list(thread_ids or [])
    db_added = False

    # 1. state_5.sqlite (projects & project_roots + discover threads under norm_p)
    if cx_db.is_file():
        con = sqlite3.connect(str(cx_db), timeout=10.0)
        try:
            tables = {str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if not matched_tids and "threads" in tables:
                for tid, cwd_val in con.execute("SELECT id, cwd FROM threads").fetchall():
                    if cwd_val and is_subpath(normalize_path(str(cwd_val)), norm_p):
                        matched_tids.append(str(tid))
            if "project_roots" in tables and "projects" in tables:
                for exist_pid, rpath in con.execute("SELECT project_id, path FROM project_roots").fetchall():
                    if rpath and path_key(normalize_path(str(rpath))) == pk:
                        pid = str(exist_pid)
                        break
                if not pid:
                    pid = str(uuid.uuid4())
                    max_pos_row = con.execute("SELECT COALESCE(MAX(position), -1) FROM projects").fetchone()
                    next_pos = int(max_pos_row[0]) + 1 if max_pos_row else 0
                    backup_sqlite_before_write(str(cx_db), tag="wake_codex_proj")
                    con.execute("BEGIN IMMEDIATE")
                    con.execute(
                        "INSERT OR IGNORE INTO projects (id, name, metadata, position, created_at_ms, updated_at_ms) VALUES (?, ?, '{}', ?, ?, ?)",
                        (pid, label, next_pos, now_ms, now_ms),
                    )
                    con.execute(
                        "INSERT OR IGNORE INTO project_roots (project_id, position, path) VALUES (?, 0, ?)",
                        (pid, norm_p),
                    )
                    con.commit()
                    db_added = True
        finally:
            con.close()

    if not pid:
        pid = str(uuid.uuid4())

    def _upsert_gs_dict(gs: dict[str, Any]) -> int:
        changed = 0
        lp = gs.get("local-projects")
        if not isinstance(lp, dict):
            lp = {}
        # Reuse existing pid if already present in local-projects for this path
        existing_pid = ""
        for k_pid, obj in lp.items():
            if isinstance(obj, dict):
                roots = obj.get("rootPaths") or []
                if any(isinstance(r, str) and path_key(normalize_path(r)) == pk for r in roots):
                    existing_pid = str(k_pid)
                    break
        use_pid = existing_pid or pid
        if use_pid not in lp:
            lp[use_pid] = {
                "id": use_pid,
                "name": label,
                "rootPaths": [norm_p],
                "createdAt": now_ms,
                "updatedAt": now_ms,
            }
            gs["local-projects"] = lp
            changed += 1

        porder = gs.get("project-order")
        if not isinstance(porder, list):
            porder = []
        if use_pid not in porder:
            porder.insert(0, use_pid)
            gs["project-order"] = porder
            changed += 1

        if matched_tids:
            tpa = gs.get("thread-project-assignments")
            if not isinstance(tpa, dict):
                tpa = {}
            tpa_changed = False
            for tid in matched_tids:
                cur = tpa.get(tid)
                if not isinstance(cur, dict) or cur.get("projectId") != use_pid:
                    tpa[tid] = {"projectId": use_pid, "projectKind": "local"}
                    tpa_changed = True
            if tpa_changed:
                gs["thread-project-assignments"] = tpa
                changed += 1

            pl = gs.get("projectless-thread-ids")
            if isinstance(pl, list):
                tid_set = set(matched_tids)
                new_pl = [x for x in pl if str(x) not in tid_set]
                if len(new_pl) != len(pl):
                    gs["projectless-thread-ids"] = new_pl
                    changed += 1
        return changed

    gs_db_changes = 0
    gs_json_changes = 0

    # 2. .codex-global-state.sqlite
    if gs_db.is_file():
        con = sqlite3.connect(str(gs_db), timeout=10.0)
        try:
            tables = {str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "settings" in tables:
                target_keys = ("local-projects", "project-order", "thread-project-assignments", "projectless-thread-ids")
                rows = con.execute(
                    "SELECT key, value FROM settings WHERE scope = 'global' AND key IN (?, ?, ?, ?)",
                    target_keys,
                ).fetchall()
                gs_view: dict[str, Any] = {}
                existing_keys: set[str] = set()
                for k, v_raw in rows:
                    ks = str(k)
                    existing_keys.add(ks)
                    try:
                        gs_view[ks] = json.loads(v_raw) if isinstance(v_raw, str) else v_raw
                    except Exception:
                        pass
                before_copy = {k: json.dumps(v, ensure_ascii=False, sort_keys=True) for k, v in gs_view.items()}
                gs_db_changes = _upsert_gs_dict(gs_view)
                if gs_db_changes:
                    backup_sqlite_before_write(str(gs_db), tag="wake_codex_gs")
                    con.execute("BEGIN IMMEDIATE")
                    for ks in target_keys:
                        if ks not in gs_view:
                            continue
                        new_ser = json.dumps(gs_view[ks], ensure_ascii=False, sort_keys=True)
                        if new_ser != before_copy.get(ks):
                            val_str = json.dumps(gs_view[ks], ensure_ascii=False)
                            if ks in existing_keys:
                                con.execute(
                                    "UPDATE settings SET value = ? WHERE scope = 'global' AND key = ?",
                                    (val_str, ks),
                                )
                            else:
                                con.execute(
                                    "INSERT INTO settings (scope, key, value) VALUES ('global', ?, ?)",
                                    (ks, val_str),
                                )
                    con.commit()
        finally:
            con.close()

    # 3. .codex-global-state.json mirror
    if gs_json.is_file():
        try:
            if op_id and snaps is not None:
                snaps.extend(snapshot_files(op_id, [str(gs_json)]))
            gs_data = json.loads(gs_json.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(gs_data, dict):
                gs_json_changes = _upsert_gs_dict(gs_data)
                if gs_json_changes:
                    gs_json.write_text(json.dumps(gs_data, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    return {
        "ok": True,
        "project_id": pid,
        "db_added": db_added,
        "threads_assigned": len(matched_tids),
        "global_sqlite_changes": gs_db_changes,
        "global_json_changes": gs_json_changes,
    }
