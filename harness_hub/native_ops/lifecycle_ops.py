"""Engine 6 & Rollback: Project/Conversation Archive, Quarantine, Delete, and Surgical Rollback."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
import urllib.request
from pathlib import Path
from typing import Any

from ..config import CONFIG_PATH, HUB_ROOT, REGISTRY_PATH, save_config
from ..journal import _move_to_trash, _restore_file_snapshots, _rmtree_readonly, snapshot_files
from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path, path_key
from ..registry import load_registry, save_registry, write_local_project_meta
from .protobuf_utils import (
    _ag_annotations_dir,
    _ag_conversations_dir,
    _ag_project_uris,
    _codex_root,
    _escape_pbtxt_str,
    _iter_ag_project_jsons,
)

# ---------------------------------------------------------------------------
# Engine 6: Project & Conversation Lifecycle (Archive / Quarantine / Delete)
# ---------------------------------------------------------------------------

def _update_pbtxt_archived(pbtxt_path: Path, archived: bool) -> None:
    if pbtxt_path.is_file():
        content = pbtxt_path.read_text(encoding="utf-8", errors="replace")
        content = re.sub(r'\barchived\s*:\s*(?:true|false)\s*', '', content)
        if archived:
            content = content.rstrip() + "  archived:true\n"
        pbtxt_path.write_text(content, encoding="utf-8")
    elif archived:
        pbtxt_path.parent.mkdir(parents=True, exist_ok=True)
        pbtxt_path.write_text("archived:true\n", encoding="utf-8")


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
                # Only remove projects that have no remaining non-matching roots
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


def _try_ag_live_archive(cid: str, archived: bool) -> bool:
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
    if not addr or not csrf:
        return False
    try:
        req = urllib.request.Request(
            f"http://{addr}/product.v1.ConversationService/UpdateConversation",
            data=json.dumps({"conversationId": cid, "annotations": {"archived": archived}}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": csrf,
            },
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=3):
            return True
    except Exception:
        return False


def _serialize_sqlite_row(op_id: str, tag: str, row: sqlite3.Row) -> dict[str, Any]:
    """Serialize a full SQLite row (including BLOBs saved as binary snapshot files) for lossless INSERT OR REPLACE rollback."""
    data: dict[str, Any] = {}
    blob_files: dict[str, str] = {}
    snap_dir = Path(HUB_ROOT) / "data" / "journal" / "snapshots" / op_id
    for k in row.keys():
        v = row[k]
        if isinstance(v, (bytes, bytearray)):
            snap_dir.mkdir(parents=True, exist_ok=True)
            bf = snap_dir / f"row_{tag}_{k}.bin"
            bf.write_bytes(bytes(v))
            blob_files[k] = str(bf)
        else:
            data[k] = v
    return {"data": data, "blob_files": blob_files}


def set_project_lifecycle(
    cfg: dict[str, Any],
    proj: dict[str, Any],
    action: str,
    op_id: str,
    move_disk: bool = False,
) -> dict[str, Any]:
    """Archive, unarchive, quarantine, restore, or safely delete a project with 100% rollback support."""
    norm_p = normalize_path(proj["path"])
    pk = path_key(norm_p)
    label = proj.get("display_name") or proj.get("folder_name") or Path(norm_p).name

    snaps: list[dict[str, Any]] = []
    db_reverts: list[dict[str, Any]] = []
    db_row_restores: list[dict[str, Any]] = []
    trashed_dirs: list[dict[str, str]] = []
    notes: list[str] = []

    snaps.extend(snapshot_files(op_id, [str(REGISTRY_PATH)]))

    if action in ("archive", "unarchive"):
        new_status = "archived" if action == "archive" else "active"
        from ..registry import update_project_metadata
        local_meta = str(Path(norm_p) / ".harness" / "project.json")
        if os.path.isdir(norm_p):
            snaps.extend(snapshot_files(op_id, [local_meta]))
        update_project_metadata(norm_p, {"status": new_status}, sync_to_folder=os.path.isdir(norm_p))
        try:
            from ..t3code_adapter import set_t3code_project_archived
            t3_arch = set_t3code_project_archived(cfg, [norm_p], archived=(action == "archive"), op_id=op_id, db_reverts=db_reverts)
            if t3_arch:
                notes.append(f"已更新 {t3_arch} 条 T3 Code 会话归档状态")
        except Exception as e:
            notes.append(f"T3 Code 归档跳过: {e}")
        notes.append(f"项目状态已切换为 {new_status}")

    elif action == "sleep":
        if is_subpath(normalize_path(str(HUB_ROOT)), norm_p):
            raise ValueError("不能休眠当前正在运行的控制台自身目录")
        from ..extra_harnesses import set_deepseek_project_archived
        from ..registry import update_project_metadata
        from .relocate_ops import execute_relocate_deep

        # Prefer same-drive <drive>:\Harness so sleep is an instant atomic rename (no cross-drive .git read-only copy errors)
        src_drive = os.path.splitdrive(norm_p)[0]
        same_drive_harness = Path(f"{src_drive}\\Harness") if src_drive else None
        if same_drive_harness and (
            (same_drive_harness / "Project Directory").is_dir()
            or (same_drive_harness / "Working Directory").is_dir()
            or (same_drive_harness / "Inactive Projects").is_dir()
        ):
            harness_base = same_drive_harness
        elif Path(r"E:\Harness\Project Directory").is_dir() or Path(r"E:\Harness\Inactive Projects").is_dir():
            harness_base = Path(r"E:\Harness")
        else:
            harness_base = same_drive_harness if same_drive_harness else Path(r"E:\\")
        inactive_root = harness_base / "Inactive Projects"
        low = norm_p.lower().replace("/", "\\")
        if "\\project directory\\" in low:
            bucket = "Project Directory"
            wake_root = str(harness_base / "Project Directory")
        elif "\\working directory\\" in low:
            bucket = "Working Directory"
            wake_root = str(harness_base / "Working Directory")
        else:
            bucket = "Project Directory" if proj.get("category") in ("AI工具与开发", "自动化与爬虫") else "Working Directory"
            wake_root = str(harness_base / bucket)

        is_already_inactive = "\\inactive projects\\" in low or low.endswith("\\inactive projects")
        existing_inactive: Path | None = None
        if not os.path.isdir(norm_p) and not is_already_inactive:
            alt_bucket = "Working Directory" if bucket == "Project Directory" else "Project Directory"
            for b in (bucket, alt_bucket):
                cand = inactive_root / b / Path(norm_p).name
                if cand.is_dir():
                    existing_inactive = cand
                    wake_root = str(harness_base / b)
                    break

        target_p = norm_p
        rel_res: dict[str, Any] = {}
        rel_rb: dict[str, Any] = {}

        # Archive Antigravity pbtxt annotations (skip live UpdateConversation RPC so LS doesn't flush stale workspace_uris back)
        ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
        pre_ag_cids: set[str] = set()
        if ag_db and os.path.exists(ag_db):
            try:
                con = sqlite3.connect(f"file:{Path(ag_db).as_posix()}?mode=ro", uri=True, timeout=8.0)
                rows = con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall()
                con.close()
                cand_roots = [norm_p] + ([normalize_path(str(existing_inactive))] if existing_inactive else [])
                for cid, uris_json in rows:
                    try:
                        uris = json.loads(uris_json or "[]")
                    except Exception:
                        uris = []
                    if any(u and any(is_subpath(normalize_path(u), r) for r in cand_roots) for u in uris):
                        pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
                        snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
                        _update_pbtxt_archived(pbtxt, True)
                        pre_ag_cids.add(cid)
                if pre_ag_cids:
                    notes.append(f"已归档 {len(pre_ag_cids)} 条 Antigravity 会话")
            except Exception as e:
                notes.append(f"Antigravity 归档跳过: {e}")

        if os.path.isdir(norm_p) and not is_already_inactive:
            dst_dir = inactive_root / bucket / Path(norm_p).name
            if dst_dir.exists():
                dst_dir = inactive_root / bucket / f"{Path(norm_p).name}_{int(time.time()) % 10000}"
            dst_dir.parent.mkdir(parents=True, exist_ok=True)
            rel_res, rel_rb = execute_relocate_deep(
                cfg, norm_p, str(dst_dir), op_id=op_id, move_files=True, preserve_workspace_names=True
            )
            target_p = rel_res["new_path"]
            snaps.extend(rel_rb.get("file_snapshots", []))
            db_reverts.extend(rel_rb.get("db_reverts", []))
            notes.append(f"物理目录已移入休眠冷库 {target_p}")
        elif existing_inactive is not None:
            rel_res, rel_rb = execute_relocate_deep(
                cfg, norm_p, normalize_path(str(existing_inactive)), op_id=op_id, move_files=False, preserve_workspace_names=True
            )
            target_p = rel_res["new_path"]
            snaps.extend(rel_rb.get("file_snapshots", []))
            db_reverts.extend(rel_rb.get("db_reverts", []))
            notes.append(f"残留会话已并入休眠冷库 {target_p}")

        target_pk = path_key(target_p)
        # Hide from Antigravity Projects sidebar by parking its project JSON into data/inactive_ag_projects
        ag_park_dir = Path(HUB_ROOT) / "data" / "inactive_ag_projects"
        ag_park_dir.mkdir(parents=True, exist_ok=True)
        parked_ag = []
        parked_ag_pids: set[str] = set()
        for jp, obj in _iter_ag_project_jsons():
            if any(is_subpath(normalize_path(u), norm_p) or is_subpath(normalize_path(u), target_p) for u in _ag_project_uris(obj) if u):
                snaps.extend(snapshot_files(op_id, [str(jp)]))
                park_dst = ag_park_dir / jp.name
                shutil.move(str(jp), str(park_dst))
                parked_ag.append(jp.name)
                parked_ag_pids.add(str(obj.get("id") or jp.stem))
        if parked_ag:
            notes.append(f"已从 Antigravity 侧边栏隐藏 ({len(parked_ag)} 个项目配置)")

        # Prune parked project UUIDs from Antigravity app_storage.json (projectsOrder & pinnedProjectIds)
        try:
            from ..ag_offline_reconcile import _ag_app_storage_path, _is_antigravity_running, _rewrite_raw_summary, prune_ag_app_storage_projects
            from .protobuf_utils import _ag_summaries_proto_path, _pb_decode_fields, _pb_encode_fields

            if parked_ag_pids:
                st_path = _ag_app_storage_path()
                if st_path.is_file():
                    snaps.extend(snapshot_files(op_id, [str(st_path)]))
                    pruned_n = prune_ag_app_storage_projects(remove_pids=parked_ag_pids)
                    if pruned_n:
                        notes.append(f"已从 Antigravity 侧边栏排序缓存移除 {pruned_n} 条项目引用")

            # Also mark project conversations archived + detach project_id in conversation_summaries.db & agyhub_summaries_proto.pb
            if ag_db and os.path.exists(ag_db):
                con = sqlite3.connect(ag_db, timeout=10.0)
                rows = con.execute(
                    "SELECT conversation_id, title, project_id, workspace_uris, raw_summary FROM conversation_summaries"
                ).fetchall()
                hit_ag: list[tuple[str, str, bytes]] = []
                for cid, cur_title, cur_pid, uris_json, cur_raw in rows:
                    try:
                        uris = json.loads(uris_json or "[]")
                    except Exception:
                        uris = []
                    matched_pid = bool(cur_pid and str(cur_pid) in parked_ag_pids)
                    matched_uri = any(u and (is_subpath(normalize_path(u), norm_p) or is_subpath(normalize_path(u), target_p)) for u in uris)
                    if matched_pid or matched_uri or cid in pre_ag_cids:
                        new_raw = bytes(cur_raw) if isinstance(cur_raw, (bytes, bytearray)) else b""
                        if new_raw:
                            try:
                                new_raw = _rewrite_raw_summary(new_raw, cur_title or "", "", "outside-of-project", True)
                            except Exception:
                                pass
                        hit_ag.append((cid, cur_title or "", new_raw))
                        pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
                        if cid not in pre_ag_cids:
                            snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
                            _update_pbtxt_archived(pbtxt, True)
                            pre_ag_cids.add(cid)

                if hit_ag:
                    backup_sqlite_before_write(ag_db, tag="sleep_proj_ag")
                    con.execute("BEGIN IMMEDIATE")
                    updated_raw_map: dict[str, bytes] = {}
                    for cid, _t, new_raw in hit_ag:
                        con.execute(
                            "UPDATE conversation_summaries SET project_id=?, raw_summary=? WHERE conversation_id=?",
                            ("outside-of-project", new_raw, cid),
                        )
                        try:
                            con.execute("UPDATE conversations_fts SET archived=1 WHERE conversation_id=?", (cid,))
                        except Exception:
                            pass
                        if new_raw:
                            updated_raw_map[cid] = new_raw
                    con.commit()

                    pb_path = _ag_summaries_proto_path(cfg)
                    if pb_path.is_file() and updated_raw_map:
                        snaps.extend(snapshot_files(op_id, [str(pb_path)]))
                        pb_fields = _pb_decode_fields(pb_path.read_bytes())
                        new_pb_fields = []
                        for fn, wt, val in pb_fields:
                            if fn == 1 and wt == 2:
                                ecid = ""
                                for efn, ewt, eval_ in _pb_decode_fields(val):
                                    if efn == 1 and ewt == 2:
                                        ecid = eval_.decode("utf-8", errors="ignore")
                                if ecid in updated_raw_map:
                                    from ..ag_offline_reconcile import _pb_field_bytes, _pb_field_str
                                    new_pb_fields.append((1, 2, _pb_field_str(1, ecid) + _pb_field_bytes(2, updated_raw_map[ecid])))
                                    continue
                            new_pb_fields.append((fn, wt, val))
                        pb_path.write_bytes(_pb_encode_fields(new_pb_fields))
                con.close()

            if _is_antigravity_running():
                notes.append("提示：Antigravity 正在运行会缓存旧侧边栏，关闭 Antigravity 后双击「同步到Antigravity侧边栏（请先关闭Antigravity）.bat」即可彻底隐藏")
        except Exception as e:
            notes.append(f"Antigravity 侧边栏深层清理跳过: {e}")

        # Archive project's conversations in Codex & remove project entry from Codex sidebar
        cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        if cx_db and os.path.exists(cx_db):
            try:
                con = sqlite3.connect(cx_db, timeout=8.0)
                trows = con.execute("SELECT id, cwd, archived FROM threads").fetchall()
                hit_ids = [
                    tid
                    for tid, cwd_val, arch in trows
                    if not arch and cwd_val and (is_subpath(normalize_path(cwd_val), norm_p) or is_subpath(normalize_path(cwd_val), target_p))
                ]
                if hit_ids:
                    backup_sqlite_before_write(cx_db, tag="sleep_proj")
                    con.execute("BEGIN IMMEDIATE")
                    for tid in hit_ids:
                        db_reverts.append({"db": cx_db, "table": "threads", "pk_col": "id", "pk_val": tid, "before": {"archived": 0}})
                        con.execute("UPDATE threads SET archived = 1 WHERE id = ?", (tid,))
                    con.commit()
                    notes.append(f"已归档 {len(hit_ids)} 条 Codex 会话")
                con.close()
            except Exception as e:
                notes.append(f"Codex 归档跳过: {e}")

        try:
            cx_prune = prune_codex_sidebar_projects(cfg, [norm_p, target_p], op_id=op_id, snaps=snaps)
            if cx_prune.get("db_projects_removed") or cx_prune.get("global_sqlite_changes") or cx_prune.get("global_json_changes"):
                notes.append(f"已从 Codex 侧边栏移除项目 ({cx_prune.get('total_project_ids', 0)} 个 ID)")
        except Exception as e:
            notes.append(f"Codex 侧边栏清理跳过: {e}")

        # Ensure any remaining Antigravity conversations on target_p not seen pre-relocate also have archived pbtxt
        if ag_db and os.path.exists(ag_db):
            try:
                con = sqlite3.connect(f"file:{Path(ag_db).as_posix()}?mode=ro", uri=True, timeout=8.0)
                rows = con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall()
                con.close()
                extra_ag = 0
                for cid, uris_json in rows:
                    if cid in pre_ag_cids:
                        continue
                    try:
                        uris = json.loads(uris_json or "[]")
                    except Exception:
                        uris = []
                    if any(u and (is_subpath(normalize_path(u), norm_p) or is_subpath(normalize_path(u), target_p)) for u in uris):
                        pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
                        snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
                        _update_pbtxt_archived(pbtxt, True)
                        extra_ag += 1
                if extra_ag:
                    notes.append(f"已补充归档 {extra_ag} 条 Antigravity 会话")
            except Exception:
                pass

        # Archive DeepSeek sessions & remove sleeping workspace from DeepSeek sidebar
        try:
            ds_arch = set_deepseek_project_archived(
                cfg, [norm_p, target_p], archived=True, op_id=op_id, snaps=snaps, remove_workspace_on_sleep=True
            )
            ds_moved = int(rel_res.get("deepseek_sessions") or 0)
            if ds_moved or ds_arch:
                notes.append(f"已转移/归档 {max(ds_moved, ds_arch)} 条 DeepSeek 会话")
        except Exception as e:
            notes.append(f"DeepSeek 归档跳过: {e}")

        # Archive T3 Code project & threads on sleep
        try:
            from ..t3code_adapter import set_t3code_project_archived
            t3_arch = set_t3code_project_archived(cfg, [norm_p, target_p], archived=True, op_id=op_id, db_reverts=db_reverts)
            if t3_arch:
                notes.append(f"已归档 {t3_arch} 条 T3 Code 会话")
        except Exception as e:
            notes.append(f"T3 Code 归档跳过: {e}")

        # Clean old ghost key from registry if moved to a different path
        if pk != target_pk:
            reg_now = load_registry()
            old_meta = (reg_now.get("projects") or {}).pop(pk, None)
            links = reg_now.get("conversation_links") or {}
            for uid, lk in list(links.items()):
                if lk == pk:
                    links[uid] = target_pk
            if old_meta is not None:
                cur_t = reg_now.setdefault("projects", {}).setdefault(target_pk, {})
                for k_m, v_m in old_meta.items():
                    if k_m not in cur_t or not cur_t.get(k_m):
                        cur_t[k_m] = v_m
            save_registry(reg_now)

        update_project_metadata(
            target_p,
            {"status": "inactive", "wake_root": wake_root, "parked_ag_jsons": parked_ag},
            sync_to_folder=os.path.isdir(target_p),
        )
        return {
            "result": {"id": proj["id"], "label": label, "action": "sleep", "new_path": target_p, "notes": notes},
            "rollback_payload": {
                "file_snapshots": snaps,
                "db_reverts": db_reverts,
                "db_row_restores": db_row_restores,
                "trashed_dirs": trashed_dirs,
                "moves": rel_rb.get("moves", []),
                "blob_reverts": rel_rb.get("blob_reverts", []),
            },
        }

    elif action == "wake":
        from ..extra_harnesses import set_deepseek_project_archived
        from ..registry import update_project_metadata
        from .relocate_ops import execute_relocate_deep

        harness_base = Path(r"E:\Harness") if Path(r"E:\Harness\Project Directory").is_dir() or Path(r"E:\Harness\Working Directory").is_dir() else Path(r"E:\\")
        reg = load_registry()
        rmeta = (reg.get("projects") or {}).get(pk) or {}
        wake_root = rmeta.get("wake_root") or ""
        if wake_root and str(harness_base).lower() == r"e:\harness":
            wlow = wake_root.lower()
            if wlow == r"e:\project directory":
                wake_root = r"E:\Harness\Project Directory"
            elif wlow == r"e:\working directory":
                wake_root = r"E:\Harness\Working Directory"
        if not wake_root:
            parent_name = Path(norm_p).parent.name.lower()
            wake_root = str(harness_base / ("Project Directory" if parent_name == "project directory" else "Working Directory"))

        # Unarchive Antigravity pbtxt annotations (skip live UpdateConversation RPC so LS doesn't overwrite wake URIs)
        ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
        if ag_db and os.path.exists(ag_db):
            try:
                con = sqlite3.connect(f"file:{Path(ag_db).as_posix()}?mode=ro", uri=True, timeout=8.0)
                rows = con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall()
                con.close()
                for cid, uris_json in rows:
                    try:
                        uris = json.loads(uris_json or "[]")
                    except Exception:
                        uris = []
                    if any(u and is_subpath(normalize_path(u), norm_p) for u in uris):
                        pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
                        snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
                        _update_pbtxt_archived(pbtxt, False)
            except Exception:
                pass

        target_p = norm_p
        rel_res: dict[str, Any] = {}
        rel_rb = {}
        in_inactive = norm_p.lower().startswith("e:\\harness\\inactive projects\\") or norm_p.lower().startswith("e:\\inactive projects\\")
        if os.path.isdir(norm_p) and in_inactive:
            dst_dir = Path(wake_root) / Path(norm_p).name
            if dst_dir.exists():
                dst_dir = Path(wake_root) / f"{Path(norm_p).name}_woke"
            dst_dir.parent.mkdir(parents=True, exist_ok=True)
            rel_res, rel_rb = execute_relocate_deep(
                cfg, norm_p, str(dst_dir), op_id=op_id, move_files=True, preserve_workspace_names=True
            )
            target_p = rel_res["new_path"]
            snaps.extend(rel_rb.get("file_snapshots", []))
            db_reverts.extend(rel_rb.get("db_reverts", []))
            notes.append(f"物理目录已唤醒调回 {target_p}")

        target_pk = path_key(target_p)
        # Restore parked Antigravity project JSON(s) and update their folderUri
        ag_park_dir = Path(HUB_ROOT) / "data" / "inactive_ag_projects"
        ag_proj_dir = Path.home() / ".gemini" / "config" / "projects"
        restored_ag = 0
        from .protobuf_utils import _to_file_uri
        for fname in (rmeta.get("parked_ag_jsons") or []):
            pfile = ag_park_dir / fname
            if pfile.is_file():
                try:
                    obj = json.loads(pfile.read_text(encoding="utf-8"))
                    obj["projectResources"] = {"resources": [{"folderUri": _to_file_uri(target_p, encode_colon=True)}]}
                    ag_proj_dir.mkdir(parents=True, exist_ok=True)
                    (ag_proj_dir / fname).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    pfile.unlink(missing_ok=True)
                    restored_ag += 1
                except Exception:
                    pass
        if restored_ag:
            notes.append(f"已恢复 Antigravity 侧边栏项目配置 ({restored_ag})")

        # Unarchive Codex conversations
        cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        if cx_db and os.path.exists(cx_db):
            try:
                con = sqlite3.connect(cx_db, timeout=8.0)
                trows = con.execute("SELECT id, cwd, archived FROM threads").fetchall()
                hit_ids = [
                    tid
                    for tid, cwd_val, arch in trows
                    if arch and cwd_val and (is_subpath(normalize_path(cwd_val), norm_p) or is_subpath(normalize_path(cwd_val), target_p))
                ]
                if hit_ids:
                    backup_sqlite_before_write(cx_db, tag="wake_proj")
                    con.execute("BEGIN IMMEDIATE")
                    for tid in hit_ids:
                        db_reverts.append({"db": cx_db, "table": "threads", "pk_col": "id", "pk_val": tid, "before": {"archived": 1}})
                        con.execute("UPDATE threads SET archived = 0 WHERE id = ?", (tid,))
                    con.commit()
                    notes.append(f"已恢复 {len(hit_ids)} 条 Codex 会话")
                con.close()
            except Exception:
                pass

        # Unarchive DeepSeek sessions & restore workspace in ~/.dsh/storages/workspace.json
        try:
            ds_unarch = set_deepseek_project_archived(
                cfg,
                [norm_p, target_p],
                archived=False,
                op_id=op_id,
                snaps=snaps,
                restore_workspace_meta={"path": target_p, "title": label},
            )
            ds_moved = int(rel_res.get("deepseek_sessions") or 0)
            if ds_moved or ds_unarch:
                notes.append(f"已唤醒 {max(ds_moved, ds_unarch)} 条 DeepSeek 会话")
        except Exception as e:
            notes.append(f"DeepSeek 唤醒跳过: {e}")

        # Unarchive T3 Code project & threads on wake
        try:
            from ..t3code_adapter import set_t3code_project_archived
            t3_unarch = set_t3code_project_archived(cfg, [norm_p, target_p], archived=False, op_id=op_id, db_reverts=db_reverts)
            if t3_unarch:
                notes.append(f"已唤醒 {t3_unarch} 条 T3 Code 会话")
        except Exception as e:
            notes.append(f"T3 Code 唤醒跳过: {e}")

        if pk != target_pk:
            reg_now = load_registry()
            old_meta = (reg_now.get("projects") or {}).pop(pk, None)
            links = reg_now.get("conversation_links") or {}
            for uid, lk in list(links.items()):
                if lk == pk:
                    links[uid] = target_pk
            if old_meta is not None:
                cur_t = reg_now.setdefault("projects", {}).setdefault(target_pk, {})
                for k_m, v_m in old_meta.items():
                    if k_m not in cur_t or not cur_t.get(k_m):
                        cur_t[k_m] = v_m
            save_registry(reg_now)

        update_project_metadata(target_p, {"status": "active", "parked_ag_jsons": []}, sync_to_folder=os.path.isdir(target_p))
        return {
            "result": {"id": proj["id"], "label": label, "action": "wake", "new_path": target_p, "notes": notes},
            "rollback_payload": {
                "file_snapshots": snaps,
                "db_reverts": db_reverts,
                "db_row_restores": db_row_restores,
                "trashed_dirs": trashed_dirs,
                "moves": rel_rb.get("moves", []),
                "blob_reverts": rel_rb.get("blob_reverts", []),
            },
        }

    elif action == "quarantine":
        if move_disk and is_subpath(normalize_path(str(HUB_ROOT)), norm_p):
            raise ValueError("不能隔离移走当前正在运行的控制台自身目录，请取消勾选「同时移走磁盘文件夹」")

        q_dir_path = ""
        if move_disk and os.path.isdir(norm_p):
            q_root = Path(HUB_ROOT) / "data" / "quarantine" / "projects"
            q_root.mkdir(parents=True, exist_ok=True)
            dst = q_root / f"{op_id}_{Path(norm_p).name}"
            shutil.move(norm_p, str(dst))
            q_dir_path = str(dst)
            trashed_dirs.append({"original": norm_p, "trashed": q_dir_path})
            notes.append(f"项目文件夹已安全移入隔离区: {q_dir_path}")

        # Hide from Antigravity project list (snapshotted so restore/rollback restores byte-for-byte!)
        for jp, obj in _iter_ag_project_jsons():
            if any(path_key(normalize_path(u)) == pk for u in _ag_project_uris(obj)):
                snaps.extend(snapshot_files(op_id, [str(jp)]))
                try:
                    jp.unlink()
                    notes.append(f"已从 Antigravity 侧边栏隔离项目配置 {jp.name}")
                except OSError:
                    pass

        reg = load_registry()
        cur = reg.setdefault("projects", {}).setdefault(pk, {})
        cur["status"] = "quarantined"
        cur["original_path"] = norm_p
        cur["quarantine_path"] = q_dir_path
        cur["quarantine_op_id"] = op_id
        save_registry(reg)
        notes.append("项目已进入安全隔离状态（随时可在「隔离箱」或回滚中心一键恢复）")

    elif action == "restore":
        from ..registry import update_project_metadata

        reg = load_registry()
        cur = reg.setdefault("projects", {}).setdefault(pk, {})
        orig_p = cur.get("original_path") or norm_p
        q_dir = cur.get("quarantine_path") or ""
        if q_dir and orig_p and os.path.exists(q_dir) and not os.path.exists(orig_p):
            Path(orig_p).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(q_dir, orig_p)
            trashed_dirs.append({"original": q_dir, "trashed": orig_p})
            notes.append(f"已从隔离区还原目录: {orig_p}")
        cur["status"] = "active"
        cur.pop("quarantine_path", None)
        cur.pop("quarantine_op_id", None)
        save_registry(reg)
        if os.path.isdir(orig_p):
            update_project_metadata(orig_p, {"status": "active", "quarantine_path": "", "quarantine_op_id": ""}, sync_to_folder=True)
        notes.append("项目已从安全隔离状态恢复")

    elif action == "delete":
        if move_disk and is_subpath(normalize_path(str(HUB_ROOT)), norm_p):
            raise ValueError("不能删除当前正在运行的控制台自身目录")

        if move_disk and os.path.isdir(norm_p):
            trashed = _move_to_trash(norm_p, op_id)
            if trashed:
                trashed_dirs.append({"original": norm_p, "trashed": trashed})
                notes.append(f"项目文件夹已安全移入回滚回收区: {trashed}")

        # 1. Remove Antigravity project JSON (snapshotted)
        for jp, obj in _iter_ag_project_jsons():
            if any(path_key(normalize_path(u)) == pk for u in _ag_project_uris(obj)):
                snaps.extend(snapshot_files(op_id, [str(jp)]))
                try:
                    jp.unlink()
                    notes.append("已移除 Antigravity 项目条目")
                except OSError:
                    pass

        # 2. Remove Codex project_roots & projects (saving full rows for 100% rollback!)
        cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        if cx_db and os.path.exists(cx_db):
            try:
                con = sqlite3.connect(cx_db, timeout=8.0)
                con.row_factory = sqlite3.Row
                pids = set()
                root_rows = con.execute("SELECT * FROM project_roots").fetchall()
                matched_roots = [r for r in root_rows if path_key(normalize_path(r["path"] or "")) == pk]
                if matched_roots:
                    backup_sqlite_before_write(cx_db, tag="del_proj")
                    con.execute("BEGIN IMMEDIATE")
                    for idx_r, rr in enumerate(matched_roots):
                        pids.add(rr["project_id"])
                        db_row_restores.append({"db": cx_db, "table": "project_roots", **_serialize_sqlite_row(op_id, f"cxr{idx_r}", rr)})
                        con.execute("DELETE FROM project_roots WHERE project_id = ? AND position = ?", (rr["project_id"], rr["position"]))
                    for idx_p, pid in enumerate(pids):
                        rem = con.execute("SELECT COUNT(*) FROM project_roots WHERE project_id = ?", (pid,)).fetchone()[0]
                        if rem == 0:
                            pr = con.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
                            if pr:
                                db_row_restores.append({"db": cx_db, "table": "projects", **_serialize_sqlite_row(op_id, f"cxp{idx_p}", pr)})
                                con.execute("DELETE FROM projects WHERE id = ?", (pid,))
                    con.commit()
                    notes.append("已移除 Codex 项目条目")
                con.close()
            except Exception as e:
                notes.append(f"Codex 清理跳过: {e}")

        # 3. Remove Cherry Studio agent_workspace (saving full row!)
        cs_db = cfg.get("harnesses", {}).get("cherry_studio", {}).get("main_db", "")
        if cs_db and os.path.exists(cs_db):
            try:
                con = sqlite3.connect(cs_db, timeout=8.0)
                con.row_factory = sqlite3.Row
                wrows = con.execute("SELECT * FROM agent_workspace").fetchall()
                matched_ws = [r for r in wrows if path_key(normalize_path(r["path"] or "")) == pk]
                if matched_ws:
                    backup_sqlite_before_write(cs_db, tag="del_proj")
                    con.execute("PRAGMA foreign_keys = OFF")
                    con.execute("BEGIN IMMEDIATE")
                    for idx_w, wr in enumerate(matched_ws):
                        db_row_restores.append({"db": cs_db, "table": "agent_workspace", **_serialize_sqlite_row(op_id, f"csw{idx_w}", wr)})
                        con.execute("DELETE FROM agent_workspace WHERE id = ?", (wr["id"],))
                    con.commit()
                    notes.append("已移除 Cherry Studio 工作区条目")
                con.close()
            except Exception as e:
                notes.append(f"Cherry Studio 清理跳过: {e}")

        # Mark deleted in registry (hides immediately, 100% restorable via rollback)
        reg = load_registry()
        cur = reg.setdefault("projects", {}).setdefault(pk, {})
        cur["status"] = "deleted"
        save_registry(reg)

    elif action == "purge":
        from ..extra_harnesses import purge_deepseek_project

        # Safety guards: refuse drive/home/workspace/container roots and running Hub itself
        if is_subpath(normalize_path(str(HUB_ROOT)), norm_p):
            raise ValueError("不能彻底删除当前正在运行的控制台自身目录")
        protected_keys = {
            path_key(str(Path.home())),
            path_key(r"E:\Harness"),
            path_key(r"E:\Harness\Project Directory"),
            path_key(r"E:\Harness\Working Directory"),
            path_key(r"E:\Harness\Inactive Projects"),
            path_key(r"E:\Harness\Inactive Projects\Project Directory"),
            path_key(r"E:\Harness\Inactive Projects\Working Directory"),
        }
        for wr in cfg.get("workspace_roots") or []:
            if wr:
                protected_keys.add(path_key(normalize_path(str(wr))))
        if len(Path(norm_p).parts) < 3 or pk in protected_keys:
            raise ValueError(f"安全拦截：禁止彻底删除系统根目录或工作区根目录 ({norm_p})")

        reg_before = load_registry()
        rmeta = (reg_before.get("projects") or {}).get(pk) or {}

        # 1. Antigravity permanent cleanup (project JSONs, parked JSONs, summaries DB, annotations, conversations, brain)
        ag_cfg_removed = 0
        for jp, obj in _iter_ag_project_jsons():
            if any(u and is_subpath(normalize_path(u), norm_p) for u in _ag_project_uris(obj)):
                try:
                    jp.unlink()
                    ag_cfg_removed += 1
                except OSError:
                    pass

        ag_park_dir = Path(HUB_ROOT) / "data" / "inactive_ag_projects"
        if ag_park_dir.is_dir():
            parked_names = set(rmeta.get("parked_ag_jsons") or [])
            for pfile in list(ag_park_dir.glob("*.json")):
                hit = pfile.name in parked_names
                if not hit:
                    try:
                        obj = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
                        hit = any(u and is_subpath(normalize_path(u), norm_p) for u in _ag_project_uris(obj))
                    except Exception:
                        hit = False
                if hit:
                    try:
                        pfile.unlink()
                        ag_cfg_removed += 1
                    except OSError:
                        pass

        ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
        ag_cids: list[str] = []
        if ag_db and os.path.exists(ag_db):
            try:
                con = sqlite3.connect(ag_db, timeout=10.0)
                rows = con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall()
                for cid, uris_json in rows:
                    try:
                        uris = json.loads(uris_json or "[]")
                    except Exception:
                        uris = []
                    if any(u and is_subpath(normalize_path(u), norm_p) for u in uris):
                        ag_cids.append(cid)
                if ag_cids:
                    backup_sqlite_before_write(ag_db, tag="purge_proj")
                    con.execute("BEGIN IMMEDIATE")
                    for cid in ag_cids:
                        con.execute("DELETE FROM conversation_summaries WHERE conversation_id = ?", (cid,))
                        try:
                            con.execute("DELETE FROM conversations_fts WHERE conversation_id = ?", (cid,))
                        except Exception:
                            pass
                    con.commit()
                con.close()
            except Exception as e:
                notes.append(f"Antigravity 清理跳过: {e}")

        ann_dir = _ag_annotations_dir(cfg)
        conv_dir = _ag_conversations_dir(cfg)
        brain_dir = cfg.get("harnesses", {}).get("antigravity", {}).get("brain_dir", "")
        for cid in ag_cids:
            for fp in (ann_dir / f"{cid}.pbtxt", conv_dir / f"{cid}.db", conv_dir / f"{cid}.pb"):
                if fp.is_file():
                    try:
                        fp.unlink()
                    except OSError:
                        pass
            if brain_dir:
                bsub = Path(brain_dir) / cid
                if bsub.is_dir():
                    try:
                        _rmtree_readonly(bsub)
                    except OSError:
                        pass
        if ag_cfg_removed or ag_cids:
            notes.append(f"已清理 Antigravity ({ag_cids and len(ag_cids) or 0} 条会话 / {ag_cfg_removed} 项配置)")

        # 2. Codex permanent cleanup (state_5.sqlite threads + project_roots + orphaned projects + sessions + global-state)
        cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        cx_removed_threads = 0
        if cx_db and os.path.exists(cx_db):
            try:
                con = sqlite3.connect(cx_db, timeout=10.0)
                con.row_factory = sqlite3.Row
                matched_threads = [
                    r
                    for r in con.execute("SELECT id, cwd, rollout_path FROM threads").fetchall()
                    if r["cwd"] and is_subpath(normalize_path(r["cwd"]), norm_p)
                ]
                matched_roots = [
                    r
                    for r in con.execute("SELECT project_id, position, path FROM project_roots").fetchall()
                    if r["path"] and is_subpath(normalize_path(r["path"]), norm_p)
                ]
                if matched_threads or matched_roots:
                    backup_sqlite_before_write(cx_db, tag="purge_proj")
                    con.execute("BEGIN IMMEDIATE")
                    for tr in matched_threads:
                        con.execute("DELETE FROM threads WHERE id = ?", (tr["id"],))
                        cx_removed_threads += 1
                    pids: set[str] = set()
                    for rr in matched_roots:
                        pids.add(rr["project_id"])
                        con.execute("DELETE FROM project_roots WHERE project_id = ? AND position = ?", (rr["project_id"], rr["position"]))
                    for pid in pids:
                        rem = con.execute("SELECT COUNT(*) FROM project_roots WHERE project_id = ?", (pid,)).fetchone()[0]
                        if rem == 0:
                            con.execute("DELETE FROM projects WHERE id = ?", (pid,))
                    con.commit()
                con.close()

                # Remove rollout JSONLs strictly inside ~/.codex/sessions
                cx_sessions_dir = normalize_path(str(_codex_root(cfg) / "sessions"))
                for tr in matched_threads:
                    rp = normalize_path(str(tr["rollout_path"] or ""))
                    if rp and is_subpath(rp, cx_sessions_dir) and os.path.isfile(rp):
                        try:
                            os.unlink(rp)
                        except OSError:
                            pass
            except Exception as e:
                notes.append(f"Codex 清理跳过: {e}")

        gs_json = _codex_root(cfg) / ".codex-global-state.json"
        if gs_json.is_file():
            try:
                gs = json.loads(gs_json.read_text(encoding="utf-8", errors="ignore"))
                gs_changed = False
                lps = gs.get("local-projects")
                if isinstance(lps, dict):
                    for k_lp in list(lps.keys()):
                        lp = lps.get(k_lp)
                        if isinstance(lp, dict) and any(
                            isinstance(r, str) and is_subpath(normalize_path(r), norm_p) for r in (lp.get("rootPaths") or [])
                        ):
                            lps.pop(k_lp, None)
                            gs_changed = True
                for list_key in ("electron-saved-workspace-roots", "active-workspace-roots"):
                    if isinstance(gs.get(list_key), list):
                        nl = [r for r in gs[list_key] if not (isinstance(r, str) and is_subpath(normalize_path(r), norm_p))]
                        if len(nl) != len(gs[list_key]):
                            gs[list_key] = nl
                            gs_changed = True
                if gs_changed:
                    gs_json.write_text(json.dumps(gs, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
        if cx_removed_threads:
            notes.append(f"已清理 Codex ({cx_removed_threads} 条会话)")

        # 3. DeepSeek permanent cleanup
        try:
            ds_cnt = purge_deepseek_project(cfg, norm_p)
            if ds_cnt:
                notes.append(f"已清理 DeepSeek ({ds_cnt} 条会话)")
        except Exception as e:
            notes.append(f"DeepSeek 清理跳过: {e}")

        # 3b. T3 Code permanent cleanup
        try:
            from ..t3code_adapter import purge_t3code_project
            t3_cnt = purge_t3code_project(cfg, norm_p)
            if t3_cnt:
                notes.append(f"已清理 T3 Code ({t3_cnt} 条线程)")
        except Exception as e:
            notes.append(f"T3 Code 清理跳过: {e}")

        # 4. Permanent disk folder removal
        if move_disk and os.path.isdir(norm_p):
            _rmtree_readonly(Path(norm_p))
            if os.path.exists(norm_p):
                raise OSError(f"磁盘目录未能完全删除（可能被文件句柄占用）: {norm_p}")
            notes.append(f"已彻底删除磁盘文件夹 {norm_p}")

        # 5. Purge from Harness Hub registry.json
        reg = load_registry()
        (reg.get("projects") or {}).pop(pk, None)
        links = reg.get("conversation_links") or {}
        for uid, lk in list(links.items()):
            if lk == pk:
                links.pop(uid, None)
        save_registry(reg)

        return {
            "result": {"id": proj["id"], "label": label, "action": "purge", "notes": notes},
            "rollback_payload": {},
        }
    else:
        raise ValueError(f"不支持的项目生命周期操作: {action}")

    return {
        "result": {"id": proj["id"], "label": label, "action": action, "notes": notes},
        "rollback_payload": {
            "file_snapshots": snaps,
            "db_reverts": db_reverts,
            "db_row_restores": db_row_restores,
            "trashed_dirs": trashed_dirs,
        },
    }


def _update_deepseek_session_archived(
    cfg: dict[str, Any], sid: str, archived: bool, op_id: str, snaps: list[dict[str, Any]]
) -> bool:
    """Update DeepSeek archivedSessionIds inside ~/.dsh/storages/workspace.json with snapshot rollback."""
    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = hcfg.get("data_dir", "") or str(Path.home() / ".dsh")
    ws_path = Path(data_dir) / "storages" / "workspace.json"
    if not ws_path.is_file():
        return False
    try:
        obj = json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return False
    g = obj.setdefault("global", {})
    arch_ids: list[str] = [str(x) for x in (g.get("archivedSessionIds") or []) if x]
    changed = False
    if archived:
        if sid not in arch_ids:
            arch_ids.append(sid)
            changed = True
    else:
        new_arch = [x for x in arch_ids if x != sid]
        if len(new_arch) != len(arch_ids):
            arch_ids = new_arch
            changed = True
    if changed:
        snaps.extend(snapshot_files(op_id, [str(ws_path)]))
        g["archivedSessionIds"] = arch_ids
        ws_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return changed


def set_conversation_lifecycle(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    action: str,
    op_id: str,
) -> dict[str, Any]:
    """Archive, unarchive, quarantine, or safely delete a conversation across all 3 harnesses with 100% rollback."""
    harness = conv.get("harness", "")
    cid = conv.get("native_id", "")
    uid = conv.get("uid", "")

    snaps: list[dict[str, Any]] = []
    db_reverts: list[dict[str, Any]] = []
    db_row_restores: list[dict[str, Any]] = []
    trashed_dirs: list[dict[str, str]] = []
    notes: list[str] = []

    snaps.extend(snapshot_files(op_id, [str(REGISTRY_PATH)]))

    if action in ("archive", "unarchive"):
        is_arch = action == "archive"
        if harness == "antigravity":
            pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
            snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
            _update_pbtxt_archived(pbtxt, is_arch)
            _try_ag_live_archive(cid, is_arch)
            notes.append(f"已更新 Antigravity 归档状态 ({'归档' if is_arch else '取消归档'})")
        elif harness == "codex":
            cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
            if cx_db and os.path.exists(cx_db):
                backup_sqlite_before_write(cx_db, tag="arch_conv")
                con = sqlite3.connect(cx_db, timeout=8.0)
                try:
                    row = con.execute("SELECT archived, archived_at FROM threads WHERE id = ?", (cid,)).fetchone()
                    if row:
                        db_reverts.append({
                            "db": cx_db, "table": "threads", "pk_col": "id", "pk_val": cid,
                            "before": {"archived": row[0], "archived_at": row[1]},
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute(
                            "UPDATE threads SET archived = ?, archived_at = ? WHERE id = ?",
                            (1 if is_arch else 0, int(time.time()) if is_arch else None, cid),
                        )
                        con.commit()
                        notes.append(f"已更新 Codex state_5.sqlite (archived={1 if is_arch else 0})")
                finally:
                    con.close()
        elif harness == "t3code":
            from ..t3code_adapter import set_t3code_thread_lifecycle
            t3_msg = set_t3code_thread_lifecycle(cfg, cid, action, op_id, db_reverts)
            if t3_msg:
                notes.append(t3_msg)
        elif harness == "deepseek":
            if _update_deepseek_session_archived(cfg, cid, is_arch, op_id, snaps):
                notes.append(f"已更新 DeepSeek workspace.json ({'归档' if is_arch else '取消归档'})")
            else:
                notes.append(f"已更新会话归档状态 ({'归档' if is_arch else '取消归档'})")
        else:
            notes.append(f"已更新会话归档状态 ({'归档' if is_arch else '取消归档'})")

        reg = load_registry()
        states = reg.setdefault("conversation_states", {})
        if is_arch:
            states[uid] = "archived"
        else:
            states[uid] = "active"
        save_registry(reg)

    elif action in ("quarantine", "delete"):
        is_q = action == "quarantine"
        if harness == "antigravity":
            pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
            snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
            _update_pbtxt_archived(pbtxt, True)
            _try_ag_live_archive(cid, True)

            ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
            if ag_db and os.path.exists(ag_db):
                backup_sqlite_before_write(ag_db, tag=f"{action}_conv")
                con = sqlite3.connect(ag_db, timeout=8.0)
                con.row_factory = sqlite3.Row
                try:
                    row = con.execute("SELECT * FROM conversation_summaries WHERE conversation_id = ?", (cid,)).fetchone()
                    if row:
                        db_row_restores.append({
                            "db": ag_db, "table": "conversation_summaries",
                            **_serialize_sqlite_row(op_id, f"ag_{cid[:8]}", row),
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute("DELETE FROM conversation_summaries WHERE conversation_id = ?", (cid,))
                        con.commit()
                        notes.append("已从 Antigravity 会话索引移出（已留存完整恢复快照）")
                finally:
                    con.close()

            if not is_q:
                # Delete mode: also move conversations/<cid>.db and brain/<cid> to rollback_trash (still 100% rollbackable!)
                cdb = _ag_conversations_dir(cfg) / f"{cid}.db"
                if cdb.is_file():
                    tr = _move_to_trash(str(cdb), op_id)
                    if tr:
                        trashed_dirs.append({"original": str(cdb), "trashed": tr})
                brain_dir = cfg.get("harnesses", {}).get("antigravity", {}).get("brain_dir", "")
                if brain_dir:
                    bsub = Path(brain_dir) / cid
                    if bsub.is_dir():
                        tr2 = _move_to_trash(str(bsub), op_id)
                        if tr2:
                            trashed_dirs.append({"original": str(bsub), "trashed": tr2})
                notes.append("原轨迹文件已安全移入回滚回收区")

        elif harness == "codex":
            cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
            if cx_db and os.path.exists(cx_db):
                backup_sqlite_before_write(cx_db, tag=f"{action}_conv")
                con = sqlite3.connect(cx_db, timeout=8.0)
                con.row_factory = sqlite3.Row
                try:
                    row = con.execute("SELECT * FROM threads WHERE id = ?", (cid,)).fetchone()
                    if row:
                        db_row_restores.append({
                            "db": cx_db, "table": "threads",
                            **_serialize_sqlite_row(op_id, f"cx_{cid[:8]}", row),
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute("DELETE FROM threads WHERE id = ?", (cid,))
                        con.commit()
                        notes.append("已从 Codex 会话列表移出（已留存完整行快照）")
                finally:
                    con.close()

            if not is_q:
                from ..adapters import resolve_codex_rollout_path
                rp = resolve_codex_rollout_path(conv.get("source_path", ""), thread_id=cid, cfg=cfg)
                if rp and os.path.isfile(rp):
                    tr = _move_to_trash(rp, op_id)
                    if tr:
                        trashed_dirs.append({"original": rp, "trashed": tr})
                        notes.append("Codex rollout 文件已安全移入回滚回收区")

        elif harness == "t3code":
            from ..t3code_adapter import set_t3code_thread_lifecycle
            t3_msg = set_t3code_thread_lifecycle(cfg, cid, action, op_id, db_reverts)
            if t3_msg:
                notes.append(t3_msg)

        elif harness == "deepseek":
            if _update_deepseek_session_archived(cfg, cid, True, op_id, snaps):
                notes.append("已从 DeepSeek 活跃列表隐藏")

        elif harness == "cherry_studio":
            cs_db = cfg.get("harnesses", {}).get("cherry_studio", {}).get("main_db", "")
            kind = conv.get("kind", "agent_session")
            tbl = "agent_session" if kind == "agent_session" else "topic"
            if cs_db and os.path.exists(cs_db):
                backup_sqlite_before_write(cs_db, tag=f"{action}_conv")
                con = sqlite3.connect(cs_db, timeout=8.0)
                try:
                    row = con.execute(f'SELECT deleted_at FROM "{tbl}" WHERE id = ?', (cid,)).fetchone()
                    if row:
                        db_reverts.append({
                            "db": cs_db, "table": tbl, "pk_col": "id", "pk_val": cid,
                            "before": {"deleted_at": row[0]},
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute(f'UPDATE "{tbl}" SET deleted_at = ? WHERE id = ?', (int(time.time() * 1000), cid))
                        con.commit()
                        notes.append(f"已在 Cherry Studio 软隐藏该会话 ({tbl}.deleted_at)")
                finally:
                    con.close()

        reg = load_registry()
        qmap = reg.setdefault("quarantined_conversations", {})
        if is_q:
            qmap[uid] = {
                "uid": uid,
                "harness": harness,
                "harness_label": conv.get("harness_label", harness),
                "native_id": cid,
                "kind": conv.get("kind", "agent"),
                "title": conv.get("title", ""),
                "workspace_path": conv.get("workspace_path", ""),
                "project_id": conv.get("project_id", ""),
                "project_label": conv.get("project_label", ""),
                "updated_ts": conv.get("updated_ts", 0),
                "updated_at": conv.get("updated_at", ""),
                "op_id": op_id,
                "reason": "手动安全隔离",
            }
        else:
            qmap.pop(uid, None)
            reg.get("conversation_states", {}).pop(uid, None)
        save_registry(reg)
    elif action == "restore":
        if harness == "antigravity":
            pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
            snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
            _update_pbtxt_archived(pbtxt, False)
            _try_ag_live_archive(cid, False)
        elif harness == "codex":
            cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
            if cx_db and os.path.exists(cx_db):
                backup_sqlite_before_write(cx_db, tag="restore_conv")
                con = sqlite3.connect(cx_db, timeout=8.0)
                try:
                    row = con.execute("SELECT archived, archived_at FROM threads WHERE id = ?", (cid,)).fetchone()
                    if row and row[0]:
                        db_reverts.append({
                            "db": cx_db, "table": "threads", "pk_col": "id", "pk_val": cid,
                            "before": {"archived": row[0], "archived_at": row[1]},
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute("UPDATE threads SET archived = 0, archived_at = NULL WHERE id = ?", (cid,))
                        con.commit()
                finally:
                    con.close()
        elif harness == "t3code":
            from ..t3code_adapter import set_t3code_thread_lifecycle
            set_t3code_thread_lifecycle(cfg, cid, "unarchive", op_id, db_reverts)
        elif harness == "deepseek":
            _update_deepseek_session_archived(cfg, cid, False, op_id, snaps)

        reg = load_registry()
        (reg.get("quarantined_conversations") or {}).pop(uid, None)
        reg.setdefault("conversation_states", {})[uid] = "active"
        save_registry(reg)
        notes.append("会话已从安全隔离状态恢复")
    else:
        raise ValueError(f"不支持的会话生命周期操作: {action}")

    return {
        "result": {"uid": uid, "action": action, "notes": notes},
        "rollback_payload": {
            "file_snapshots": snaps,
            "db_reverts": db_reverts,
            "db_row_restores": db_row_restores,
            "trashed_dirs": trashed_dirs,
        },
    }


# ---------------------------------------------------------------------------
# Universal Surgical Rollback Handler for All Native Ops
# ---------------------------------------------------------------------------

def rollback_native_ops_payload(cfg: dict[str, Any], payload: dict[str, Any], op_id: str) -> list[str]:
    """Deterministically undo any native_ops mutation (disk moves, trashed dirs, SQLite rows, blobs, file snapshots)."""
    notes: list[str] = []

    # 1. Restore trashed source directories / files first
    for td in reversed(payload.get("trashed_dirs") or []):
        orig = td.get("original", "")
        trashed = td.get("trashed", "")
        if orig and trashed and os.path.exists(trashed) and not os.path.exists(orig):
            Path(orig).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(trashed, orig)
            notes.append(f"已还原原路径: {orig}")

    # 1b. Restore full deleted SQLite rows (with binary blobs!)
    for rr in reversed(payload.get("db_row_restores") or []):
        db_path = rr.get("db", "")
        tbl = rr.get("table", "")
        data = dict(rr.get("data") or {})
        for col, bf in (rr.get("blob_files") or {}).items():
            if bf and os.path.exists(bf):
                data[col] = Path(bf).read_bytes()
        if db_path and os.path.exists(db_path) and tbl and data:
            con = sqlite3.connect(db_path, timeout=8.0)
            try:
                con.execute("PRAGMA foreign_keys = OFF")
                con.execute("BEGIN IMMEDIATE")
                cols = list(data.keys())
                col_sql = ", ".join(f'"{c}"' for c in cols)
                ph_sql = ", ".join("?" for _ in cols)
                con.execute(f'INSERT OR REPLACE INTO "{tbl}" ({col_sql}) VALUES ({ph_sql})', [data[c] for c in cols])
                con.commit()
                notes.append(f"已从快照恢复数据库表 {tbl} 原记录")
            finally:
                con.close()

    # 2. Inverse merge file moves
    for mv in reversed(payload.get("merge_file_moves") or []):
        src = mv.get("src", "")
        dst = mv.get("dst", "")
        if dst and os.path.exists(dst):
            Path(src).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(dst, src)
    if payload.get("merge_file_moves"):
        notes.append(f"已将 {len(payload['merge_file_moves'])} 项合并文件/目录原样移回源项目")

    # 3. Inverse relocate directory moves
    for mv in reversed(payload.get("moves") or []):
        if mv.get("move_files"):
            old_p = mv["old_path"]
            new_p = mv["new_path"]
            # Cleanly detach compatibility junction/symlink left at old_p before moving back
            if mv.get("junction_created") or os.path.islink(old_p) or getattr(os.path, "isjunction", lambda _: False)(old_p):
                try:
                    if os.path.islink(old_p):
                        os.unlink(old_p)
                    elif getattr(os.path, "isjunction", lambda _: False)(old_p):
                        os.rmdir(old_p)
                except OSError:
                    pass
            if os.path.exists(new_p) and not os.path.exists(old_p):
                Path(old_p).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(new_p, old_p)
                notes.append(f"已将目录移回原位置: {old_p}")

    # 4. Restore SQLite column before-values (grouped by DB for speed & safety)
    by_db: dict[str, list[dict[str, Any]]] = {}
    for rev in reversed(payload.get("db_reverts") or []):
        by_db.setdefault(rev["db"], []).append(rev)
    for db_path, revs in by_db.items():
        if not os.path.exists(db_path):
            continue
        con = sqlite3.connect(db_path, timeout=8.0)
        try:
            con.execute("PRAGMA foreign_keys = OFF")
            con.execute("BEGIN IMMEDIATE")
            for rev in revs:
                tbl = rev["table"]
                before = rev.get("before") or {}
                if not before:
                    continue
                set_sql = ", ".join(f'"{k}" = ?' for k in before.keys())
                vals = list(before.values())
                if "pk_where" in rev:
                    where_sql = " AND ".join(f'"{k}" = ?' for k in rev["pk_where"].keys())
                    vals.extend(rev["pk_where"].values())
                else:
                    where_sql = f'"{rev["pk_col"]}" = ?'
                    vals.append(rev["pk_val"])
                con.execute(f'UPDATE "{tbl}" SET {set_sql} WHERE {where_sql}', vals)
            con.commit()
            notes.append(f"已还原数据库 {Path(db_path).name} 中的 {len(revs)} 条记录")
        finally:
            con.close()

    # 5. Restore SQLite raw binary blobs (protobuf raw_summary)
    for br in reversed(payload.get("blob_reverts") or []):
        db_path = br.get("db", "")
        sf = br.get("snap_file", "")
        if db_path and os.path.exists(db_path) and sf and os.path.exists(sf):
            con = sqlite3.connect(db_path, timeout=8.0)
            try:
                con.execute("BEGIN IMMEDIATE")
                con.execute(
                    f'UPDATE "{br["table"]}" SET "{br["col"]}" = ? WHERE "{br["pk_col"]}" = ?',
                    (Path(sf).read_bytes(), br["pk_val"]),
                )
                con.commit()
            finally:
                con.close()
    if payload.get("blob_reverts"):
        notes.append(f"已还原 {len(payload['blob_reverts'])} 条 Antigravity Protobuf 元数据")

    # 6. Delete newly inserted SQLite rows (e.g. newly created agent_workspace)
    for ins in reversed(payload.get("db_inserts") or []):
        db_path = ins.get("db", "")
        if db_path and os.path.exists(db_path):
            con = sqlite3.connect(db_path, timeout=8.0)
            try:
                con.execute("PRAGMA foreign_keys = OFF")
                con.execute("BEGIN IMMEDIATE")
                con.execute(f'DELETE FROM "{ins["table"]}" WHERE "{ins["pk_col"]}" = ?', (ins["pk_val"],))
                con.commit()
            finally:
                con.close()

    # 7. Restore file snapshots (registry.json, config.json, pbtxt, AG project JSONs, Codex global state)
    if payload.get("file_snapshots"):
        notes.extend(_restore_file_snapshots(payload["file_snapshots"]))

    return notes
