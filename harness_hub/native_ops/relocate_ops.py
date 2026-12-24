"""Engine 3: Deep Path Relocate & Total Workspace Root Rename across all 3 harnesses."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import stat
from pathlib import Path
from typing import Any

from ..config import CONFIG_PATH, HUB_ROOT, REGISTRY_PATH, save_config
from ..journal import snapshot_files
from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path, path_key
from ..registry import load_registry, save_registry, write_local_project_meta
from .protobuf_utils import (
    _ag_conversations_dir,
    _ag_project_uris,
    _ag_projects_dir,
    _ag_summaries_proto_path,
    _codex_root,
    _iter_ag_project_jsons,
    _replace_path_prefix,
    _rewrite_agyhub_proto_file,
    _to_file_uri,
    _update_ag_conversation_db,
    pb_rewrite_bytes,
)

# ---------------------------------------------------------------------------
# Engine 3: Deep Path Relocate & Total Root Folder Rename
# ---------------------------------------------------------------------------

def preview_relocate_deep(cfg: dict[str, Any], old_path: str, new_path: str) -> dict[str, Any]:
    """Deep preview across ALL 3 harnesses (including AG project JSONs, conversation DBs, Codex global state, Cherry workspaces)."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    info: dict[str, Any] = {
        "old_path": old_norm,
        "new_path": new_norm,
        "old_exists": os.path.isdir(old_norm),
        "new_exists": os.path.exists(new_norm),
        "contains_running_hub": False,
        "child_projects_count": 0,
        "antigravity_projects": 0,
        "antigravity_summaries": 0,
        "antigravity_conv_dbs": 0,
        "codex_threads": 0,
        "codex_project_roots": 0,
        "codex_global_projects": 0,
        "deepseek_sessions": 0,
        "t3code_projects": 0,
        "t3code_threads": 0,
        "cherry_workspaces": 0,
        "registry_entries": 0,
        "warnings": [],
    }
    if not old_norm or not new_norm:
        info["warnings"].append("源路径和目标路径不能为空")
        return info
    if path_key(old_norm) == path_key(new_norm):
        info["warnings"].append("目标路径与原路径相同")
        return info
    if is_subpath(new_norm, old_norm):
        info["warnings"].append("目标路径不能位于原目录内部")
        return info

    if is_subpath(normalize_path(str(HUB_ROOT)), old_norm):
        info["contains_running_hub"] = True
        info["warnings"].append(
            f"当前正在运行的 Harness 控制台本身位于 {HUB_ROOT}（在源目录内）。Windows 不允许进程运行时直接重命名其所在父目录；"
            "可选择「仅改写三端数据库路径（配合手动改目录名）」或「逐子目录安全迁移（自动跳过当前运行目录并给出收尾指引）」。"
        )

    if os.path.isdir(old_norm):
        try:
            info["child_projects_count"] = sum(1 for e in os.scandir(old_norm) if e.is_dir() and not e.name.startswith("."))
        except OSError:
            pass

    # Antigravity project JSONs
    for _, obj in _iter_ag_project_jsons():
        if any(_replace_path_prefix(u, old_norm, new_norm) for u in _ag_project_uris(obj)):
            info["antigravity_projects"] += 1

    # Antigravity summaries & conv dbs
    ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if ag_db and os.path.exists(ag_db):
        try:
            con = sqlite3.connect(f"file:{Path(ag_db).as_posix()}?mode=ro", uri=True, timeout=5)
            conv_dir = _ag_conversations_dir(cfg)
            for cid, uris in con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall():
                if not uris:
                    continue
                try:
                    arr = json.loads(uris)
                    if any(_replace_path_prefix(u, old_norm, new_norm) for u in arr if u):
                        info["antigravity_summaries"] += 1
                        if (conv_dir / f"{cid}.db").is_file():
                            info["antigravity_conv_dbs"] += 1
                except Exception:
                    pass
            con.close()
        except Exception:
            pass

    # Codex SQLite + global state
    cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
    if cx_db and os.path.exists(cx_db):
        try:
            con = sqlite3.connect(f"file:{Path(cx_db).as_posix()}?mode=ro", uri=True, timeout=5)
            for (p,) in con.execute("SELECT cwd FROM threads").fetchall():
                if _replace_path_prefix(p or "", old_norm, new_norm):
                    info["codex_threads"] += 1
            for (p,) in con.execute("SELECT path FROM project_roots").fetchall():
                if _replace_path_prefix(p or "", old_norm, new_norm):
                    info["codex_project_roots"] += 1
            con.close()
        except Exception:
            pass

    gs_json = _codex_root(cfg) / ".codex-global-state.json"
    if gs_json.is_file():
        try:
            gs = json.loads(gs_json.read_text(encoding="utf-8", errors="replace"))
            for lp in (gs.get("local-projects") or {}).values():
                if isinstance(lp, dict) and any(_replace_path_prefix(r, old_norm, new_norm) for r in (lp.get("rootPaths") or []) if isinstance(r, str)):
                    info["codex_global_projects"] += 1
        except Exception:
            pass

    # DeepSeek Harness
    dsh_root = Path(cfg.get("harnesses", {}).get("deepseek", {}).get("data_dir", "") or (Path.home() / ".dsh"))
    pc_dir = dsh_root / "storages" / "session_projcache" / "sessions"
    if pc_dir.is_dir():
        for pf in pc_dir.glob("*.json"):
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cur_cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                if cur_cwd and _replace_path_prefix(cur_cwd, old_norm, new_norm):
                    info["deepseek_sessions"] += 1
            except Exception:
                pass

    # T3 Code
    try:
        from ..t3code_adapter import preview_remap_t3code_paths
        t3_p, t3_t = preview_remap_t3code_paths(cfg, old_norm, new_norm)
        info["t3code_projects"] = t3_p
        info["t3code_threads"] = t3_t
    except Exception:
        pass

    # Registry
    reg = load_registry()
    for pk in reg.get("projects", {}).keys():
        if is_subpath(pk, old_norm):
            info["registry_entries"] += 1

    info["warnings"].append("执行前会自动备份三端数据库与全部配置文件，支持在「回滚与设置」中一键无损撤回。")
    return info


def _safe_move_dir(src: str, dst: str) -> None:
    """Atomically rename on same Windows drive (never leave half-copied duplicates if locked); chmod-safe cross-drive move."""
    same_drive = os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dst)[0].lower()
    if os.name == "nt" and same_drive:
        try:
            os.rename(src, dst)
            return
        except OSError as e:
            raise OSError(f"文件夹正被运行中的程序占用，无法移动（{e.strerror or e}）") from e
    from ..journal import _rmtree_readonly
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=False)
    _rmtree_readonly(Path(src))


def execute_relocate_deep(
    cfg: dict[str, Any],
    old_path: str,
    new_path: str,
    op_id: str,
    move_files: bool = True,
    preserve_workspace_names: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Deeply relocate/rename a single project OR an entire workspace root (e.g. E:\\cherry project -> E:\\gemini project)."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    if not old_norm or not new_norm:
        raise ValueError("源路径和目标路径不能为空")
    if path_key(old_norm) == path_key(new_norm):
        raise ValueError("目标路径与原路径相同")
    if is_subpath(new_norm, old_norm):
        raise ValueError("目标路径不能位于原目录内部")

    snaps: list[dict[str, Any]] = []
    db_reverts: list[dict[str, Any]] = []
    blob_reverts: list[dict[str, Any]] = []
    moves_recorded: list[dict[str, Any]] = []
    skipped_locked: list[str] = []

    is_hub_inside = is_subpath(normalize_path(str(HUB_ROOT)), old_norm)

    if move_files:
        if not os.path.isdir(old_norm):
            raise ValueError(f"原目录不存在: {old_norm}")
        if not is_hub_inside:
            if os.path.exists(new_norm):
                raise ValueError(f"目标路径已存在: {new_norm}")
            Path(new_norm).parent.mkdir(parents=True, exist_ok=True)
            _safe_move_dir(old_norm, new_norm)
            moves_recorded.append({"old_path": old_norm, "new_path": new_norm, "move_files": True})
        else:
            # Root folder contains the running Harness Console itself:
            # safely create new_norm and move every unlocked sibling child folder/file!
            Path(new_norm).mkdir(parents=True, exist_ok=True)
            hub_key = path_key(str(HUB_ROOT))
            for entry in sorted(os.scandir(old_norm), key=lambda e: e.name.lower()):
                ep = normalize_path(entry.path)
                if path_key(ep) == hub_key or is_subpath(normalize_path(str(HUB_ROOT)), ep):
                    skipped_locked.append(entry.name)
                    continue
                dst = os.path.join(new_norm, entry.name)
                if os.path.exists(dst):
                    skipped_locked.append(f"{entry.name} (目标已存在)")
                    continue
                try:
                    _safe_move_dir(ep, dst)
                    moves_recorded.append({"old_path": ep, "new_path": normalize_path(dst), "move_files": True})
                except OSError as e:
                    skipped_locked.append(f"{entry.name} (被占用: {e.strerror or e})")

    updated: dict[str, Any] = {
        "old_path": old_norm,
        "new_path": new_norm,
        "moved_on_disk": move_files,
        "skipped_locked": skipped_locked,
        "antigravity_projects": 0,
        "antigravity_summaries": 0,
        "antigravity_conv_dbs": 0,
        "codex_threads": 0,
        "codex_project_roots": 0,
        "codex_global_projects": 0,
        "deepseek_sessions": 0,
        "t3code_projects": 0,
        "t3code_threads": 0,
        "cherry_workspaces": 0,
        "registry_entries": 0,
        "errors": [],
    }

    # Helper: skip paths belonging to any skipped locked subfolder so we never break references to folders that stayed put!
    skipped_keys = {path_key(os.path.join(old_norm, name.split(" (")[0])) for name in skipped_locked}

    def _safe_replace(raw_val: str) -> str | None:
        if not raw_val:
            return None
        cur = normalize_path(raw_val)
        for sk in skipped_keys:
            if is_subpath(cur, sk):
                return None
        return _replace_path_prefix(raw_val, old_norm, new_norm)

    # 1. Antigravity: ~/.gemini/config/projects/*.json
    for jp, obj in _iter_ag_project_jsons():
        res_list = (obj.get("projectResources") or {}).get("resources")
        if not isinstance(res_list, list):
            continue
        changed = False
        for item in res_list:
            if isinstance(item, dict) and item.get("folderUri"):
                nu = _safe_replace(str(item["folderUri"]))
                if nu:
                    item["folderUri"] = nu
                    changed = True
        if changed:
            snaps.extend(snapshot_files(op_id, [str(jp)]))
            jp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            updated["antigravity_projects"] += 1

    # 2. Antigravity: conversation_summaries.db + conversations/<cid>.db + agyhub_summaries_proto.pb
    ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if ag_db and os.path.exists(ag_db):
        try:
            con = sqlite3.connect(ag_db, timeout=8.0)
            ag_updates = []
            affected_cids: list[str] = []
            for cid, uris, raw_blob in con.execute(
                "SELECT conversation_id, workspace_uris, raw_summary FROM conversation_summaries"
            ).fetchall():
                if not uris:
                    continue
                try:
                    arr = json.loads(uris)
                except Exception:
                    continue
                changed = False
                new_arr = []
                for u in arr:
                    nu = _safe_replace(u) if isinstance(u, str) else None
                    if nu:
                        new_arr.append(nu)
                        changed = True
                    else:
                        new_arr.append(u)
                if changed:
                    affected_cids.append(cid)
                    new_raw = raw_blob
                    if isinstance(raw_blob, (bytes, bytearray)):
                        nb, rch = pb_rewrite_bytes(bytes(raw_blob), lambda _fp, s: _safe_replace(s) if s.lower().startswith("file://") else None)
                        if rch:
                            new_raw = nb
                            rsnap = Path(HUB_ROOT) / "data" / "journal" / "snapshots" / op_id / f"rel_raw_{cid[:8]}.bin"
                            rsnap.parent.mkdir(parents=True, exist_ok=True)
                            rsnap.write_bytes(bytes(raw_blob))
                            blob_reverts.append({
                                "db": ag_db, "table": "conversation_summaries",
                                "pk_col": "conversation_id", "pk_val": cid,
                                "col": "raw_summary", "snap_file": str(rsnap),
                            })
                    db_reverts.append({
                        "db": ag_db, "table": "conversation_summaries",
                        "pk_col": "conversation_id", "pk_val": cid,
                        "before": {"workspace_uris": uris},
                    })
                    ag_updates.append((json.dumps(new_arr, ensure_ascii=False), new_raw, cid))
            if ag_updates:
                backup_sqlite_before_write(ag_db, tag="relocate_deep")
                con.execute("BEGIN IMMEDIATE")
                con.executemany(
                    "UPDATE conversation_summaries SET workspace_uris = ?, raw_summary = ? WHERE conversation_id = ?",
                    ag_updates,
                )
                con.commit()
                updated["antigravity_summaries"] = len(ag_updates)
            con.close()

            # Also update trajectory_metadata_blob inside each affected conversations/<cid>.db!
            for cid in affected_cids:
                if _update_ag_conversation_db(
                    cfg, cid, op_id, blob_reverts,
                    lambda _fp, s: _safe_replace(s) if s.lower().startswith("file://") else None,
                ):
                    updated["antigravity_conv_dbs"] += 1
        except Exception as e:
            updated["errors"].append(f"Antigravity 路径同步失败: {e}")

    _rewrite_agyhub_proto_file(
        cfg, op_id, snaps,
        lambda _fp, s: _safe_replace(s) if s.lower().startswith("file://") else None,
    )

    # 3. Codex: state_5.sqlite + .codex-global-state.json + .codex-global-state.sqlite
    cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
    if cx_db and os.path.exists(cx_db):
        try:
            con = sqlite3.connect(cx_db, timeout=8.0)
            t_updates = []
            for tid, cwd in con.execute("SELECT id, cwd FROM threads").fetchall():
                np = _safe_replace(cwd or "")
                if np:
                    db_reverts.append({"db": cx_db, "table": "threads", "pk_col": "id", "pk_val": tid, "before": {"cwd": cwd}})
                    t_updates.append((np, tid))
            r_updates = []
            for pid, pos, p in con.execute("SELECT project_id, position, path FROM project_roots").fetchall():
                np = _safe_replace(p or "")
                if np:
                    db_reverts.append({
                        "db": cx_db, "table": "project_roots",
                        "pk_where": {"project_id": pid, "position": pos},
                        "before": {"path": p},
                    })
                    r_updates.append((np, pid, pos))
            if t_updates or r_updates:
                backup_sqlite_before_write(cx_db, tag="relocate_deep")
                con.execute("BEGIN IMMEDIATE")
                if t_updates:
                    con.executemany("UPDATE threads SET cwd = ? WHERE id = ?", t_updates)
                if r_updates:
                    con.executemany("UPDATE project_roots SET path = ? WHERE project_id = ? AND position = ?", r_updates)
                con.commit()
                updated["codex_threads"] = len(t_updates)
                updated["codex_project_roots"] = len(r_updates)
            con.close()
        except Exception as e:
            updated["errors"].append(f"Codex SQLite 路径同步失败: {e}")

    gs_json = _codex_root(cfg) / ".codex-global-state.json"
    if gs_json.is_file():
        try:
            gs = json.loads(gs_json.read_text(encoding="utf-8", errors="replace"))
            gs_changed = False
            for lp in (gs.get("local-projects") or {}).values():
                if isinstance(lp, dict) and isinstance(lp.get("rootPaths"), list):
                    nr = []
                    lp_ch = False
                    for r in lp["rootPaths"]:
                        np = _safe_replace(r) if isinstance(r, str) else None
                        if np:
                            nr.append(np)
                            lp_ch = True
                        else:
                            nr.append(r)
                    if lp_ch:
                        lp["rootPaths"] = nr
                        gs_changed = True
                        updated["codex_global_projects"] += 1
            for list_key in ("electron-saved-workspace-roots", "active-workspace-roots"):
                if isinstance(gs.get(list_key), list):
                    nl = []
                    for r in gs[list_key]:
                        np = _safe_replace(r) if isinstance(r, str) else None
                        if np:
                            nl.append(np)
                            gs_changed = True
                        else:
                            nl.append(r)
                    gs[list_key] = nl
            if gs_changed:
                snaps.extend(snapshot_files(op_id, [str(gs_json)]))
                gs_json.write_text(json.dumps(gs, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            updated["errors"].append(f"Codex 全局 JSON 路径同步失败: {e}")

    # 4. DeepSeek Harness (.dsh/storages/session_projcache + .zstd + workspace.json)
    try:
        from ..extra_harnesses import remap_deepseek_paths
        updated["deepseek_sessions"] = remap_deepseek_paths(
            cfg,
            old_norm,
            new_norm,
            preserve_workspace_names=preserve_workspace_names,
            op_id=op_id,
            snaps=snaps,
            skipped_keys=skipped_keys,
        )
    except Exception as e:
        updated["errors"].append(f"DeepSeek 路径同步失败: {e}")

    # 4b. T3 Code (projection_projects.workspace_root + provider_session_runtime cwd)
    try:
        from ..t3code_adapter import remap_t3code_paths
        t3_p, t3_t = remap_t3code_paths(
            cfg,
            old_norm,
            new_norm,
            op_id,
            db_reverts,
            preserve_workspace_names=preserve_workspace_names,
            skipped_keys=skipped_keys,
        )
        updated["t3code_projects"] = t3_p
        updated["t3code_threads"] = t3_t
    except Exception as e:
        updated["errors"].append(f"T3 Code 路径同步失败: {e}")

    # 5. Harness Hub registry.json + config.json (workspace_roots!)
    snaps.extend(snapshot_files(op_id, [str(REGISTRY_PATH), str(CONFIG_PATH)]))
    reg = load_registry()
    new_projects: dict[str, Any] = {}
    for pk, meta in list(reg.get("projects", {}).items()):
        np = _safe_replace(pk)
        if np:
            nk = path_key(np)
            new_projects[nk] = meta
            updated["registry_entries"] += 1
            if os.path.isdir(np):
                write_local_project_meta(np, meta)
        else:
            new_projects[pk] = meta
    reg["projects"] = new_projects

    for uid, linked_k in list(reg.get("conversation_links", {}).items()):
        np = _safe_replace(linked_k)
        if np:
            reg["conversation_links"][uid] = path_key(np)
    save_registry(reg)

    # Update workspace_roots in config.json (keep old_norm too if locked subfolders stayed behind!)
    roots = list(cfg.get("workspace_roots") or [])
    new_roots: list[str] = []
    cfg_changed = False
    for r in roots:
        if path_key(r) == path_key(old_norm):
            if skipped_locked:
                new_roots.append(r)
            if all(path_key(x) != path_key(new_norm) for x in new_roots):
                new_roots.append(new_norm)
            cfg_changed = True
        else:
            np = _safe_replace(r)
            if np:
                new_roots.append(np)
                cfg_changed = True
            else:
                new_roots.append(r)
    if cfg_changed:
        cfg["workspace_roots"] = new_roots
        save_config(cfg)

    rollback_payload = {
        "file_snapshots": snaps,
        "db_reverts": db_reverts,
        "blob_reverts": blob_reverts,
        "moves": moves_recorded,
    }
    return updated, rollback_payload


