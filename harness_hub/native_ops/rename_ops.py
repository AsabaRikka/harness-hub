"""Engines 1 & 2: Lossless Project Rename and Conversation Rename across all 3 harnesses."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..config import HUB_ROOT, REGISTRY_PATH
from ..journal import snapshot_files
from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path, path_key
from ..registry import load_registry, save_registry, write_local_project_meta
from .protobuf_utils import (
    _ag_annotations_dir,
    _ag_project_uris,
    _ag_summaries_proto_path,
    _codex_root,
    _iter_ag_project_jsons,
    _rewrite_agyhub_proto_file,
    _try_ag_live_rename,
    _update_ag_conversation_db,
    _update_pbtxt_title,
    pb_rewrite_bytes,
)
from .relocate_ops import execute_relocate_deep

# ---------------------------------------------------------------------------
# Engine 1: Lossless Project Rename (Hub + Antigravity + Codex + Cherry Studio)
# ---------------------------------------------------------------------------

def rename_project_native(
    cfg: dict[str, Any],
    project_path: str,
    new_name: str,
    op_id: str,
    sync_native: bool = True,
    rename_folder: bool = False,
) -> dict[str, Any]:
    """Losslessly rename a project's display name across Hub + all 3 harnesses, optionally renaming its disk folder."""
    new_name = (new_name or "").strip()
    if not new_name:
        raise ValueError("新项目名不能为空")
    norm_p = normalize_path(project_path)
    pk = path_key(norm_p)
    if not pk:
        raise ValueError("无效的项目路径")

    snaps: list[dict[str, Any]] = []
    db_reverts: list[dict[str, Any]] = []
    updated = {
        "old_path": norm_p,
        "new_path": norm_p,
        "new_name": new_name,
        "antigravity_projects": 0,
        "codex_projects": 0,
        "codex_global_state": 0,
        "t3code_projects": 0,
        "cherry_workspaces": 0,
        "folder_renamed": False,
        "errors": [],
    }

    # 1. Update Harness Hub registry + local .harness/project.json
    local_meta_file = str(Path(norm_p) / ".harness" / "project.json")
    snaps.extend(snapshot_files(op_id, [str(REGISTRY_PATH), local_meta_file]))
    update_project_metadata_fields = {"display_name": new_name, "auto_named": False}
    from ..registry import update_project_metadata
    update_project_metadata(norm_p, update_project_metadata_fields, sync_to_folder=os.path.isdir(norm_p))

    if sync_native:
        # 2. Antigravity: ~/.gemini/config/projects/<pid>.json
        for jp, obj in _iter_ag_project_jsons():
            if any(path_key(normalize_path(u)) == pk for u in _ag_project_uris(obj)):
                snaps.extend(snapshot_files(op_id, [str(jp)]))
                obj["name"] = new_name
                jp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                updated["antigravity_projects"] += 1

        # 3. Codex: state_5.sqlite (projects.name) + .codex-global-state.json (local-projects)
        cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        if cx_db and os.path.exists(cx_db):
            try:
                con = sqlite3.connect(cx_db, timeout=8.0)
                pids = set()
                for pid, rpath in con.execute("SELECT project_id, path FROM project_roots").fetchall():
                    if path_key(normalize_path(rpath or "")) == pk:
                        pids.add(pid)
                if pids:
                    backup_sqlite_before_write(cx_db, tag="rename_proj")
                    con.execute("BEGIN IMMEDIATE")
                    now_ms = int(time.time() * 1000)
                    for pid in pids:
                        row = con.execute("SELECT name FROM projects WHERE id = ?", (pid,)).fetchone()
                        if row:
                            db_reverts.append({
                                "db": cx_db, "table": "projects", "pk_col": "id", "pk_val": pid,
                                "before": {"name": row[0]},
                            })
                            con.execute("UPDATE projects SET name = ?, updated_at_ms = ? WHERE id = ?", (new_name, now_ms, pid))
                            updated["codex_projects"] += 1
                    con.commit()
                con.close()
            except Exception as e:
                updated["errors"].append(f"Codex 项目改名失败: {e}")

        gs_json = _codex_root(cfg) / ".codex-global-state.json"
        if gs_json.is_file():
            try:
                gs = json.loads(gs_json.read_text(encoding="utf-8", errors="replace"))
                lps = gs.get("local-projects")
                changed = False
                if isinstance(lps, dict):
                    for lp in lps.values():
                        if isinstance(lp, dict):
                            roots = lp.get("rootPaths") or []
                            if any(path_key(normalize_path(r)) == pk for r in roots if isinstance(r, str)):
                                lp["name"] = new_name
                                lp["updatedAt"] = int(time.time() * 1000)
                                changed = True
                                updated["codex_global_state"] += 1
                if changed:
                    snaps.extend(snapshot_files(op_id, [str(gs_json)]))
                    gs_json.write_text(json.dumps(gs, ensure_ascii=False), encoding="utf-8")
            except Exception as e:
                updated["errors"].append(f"Codex 全局状态改名失败: {e}")

        # 4. T3 Code (projection_projects.title)
        try:
            from ..t3code_adapter import rename_t3code_project
            updated["t3code_projects"] = rename_t3code_project(cfg, norm_p, new_name, op_id, db_reverts)
        except Exception as e:
            updated["errors"].append(f"T3 Code 项目改名失败: {e}")

        # 5. Optional disk folder rename (safe sanitize + deep relocate)
    relocate_payload: dict[str, Any] = {}
    if rename_folder and os.path.isdir(norm_p):
        safe_folder = re.sub(r'[<>:"/\\|?*]+', "_", new_name).strip(". ")
        if not safe_folder:
            raise ValueError("新名称无法作为合法 Windows 文件夹名")
        target_p = str(Path(norm_p).parent / safe_folder)
        if path_key(target_p) != pk:
            if os.path.exists(target_p):
                updated["folder_rename_warning"] = f"同级已存在同名文件夹「{safe_folder}」，仅更新了显示名"
            else:
                try:
                    rel_res, rel_rb = execute_relocate_deep(
                        cfg, norm_p, target_p, op_id=op_id, move_files=True, preserve_workspace_names=True
                    )
                    updated["new_path"] = rel_res["new_path"]
                    updated["folder_renamed"] = True
                    updated["relocate"] = rel_res
                    relocate_payload = rel_rb
                except OSError as e:
                    updated["folder_rename_warning"] = f"本地文件夹正被占用未能重命名（{e}），三端显示名已更新"

    rollback_payload = {
        "file_snapshots": snaps + relocate_payload.get("file_snapshots", []),
        "db_reverts": db_reverts + relocate_payload.get("db_reverts", []),
        "moves": relocate_payload.get("moves", []),
        "blob_reverts": relocate_payload.get("blob_reverts", []),
    }
    return {"result": updated, "rollback_payload": rollback_payload}


# ---------------------------------------------------------------------------
# Engine 2: Lossless Conversation Rename (Antigravity / Codex / Cherry Studio)
# ---------------------------------------------------------------------------

def rename_conversation_native(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    new_title: str,
    op_id: str,
) -> dict[str, Any]:
    """Losslessly rename a conversation title directly in its native harness storage."""
    new_title = (new_title or "").strip()
    if not new_title:
        raise ValueError("新会话名不能为空")

    harness = conv.get("harness", "")
    cid = conv.get("native_id", "")
    old_title = conv.get("title", "")
    snaps: list[dict[str, Any]] = []
    db_reverts: list[dict[str, Any]] = []
    blob_reverts: list[dict[str, Any]] = []
    notes: list[str] = []

    if harness == "antigravity":
        # 1. annotations/<cid>.pbtxt
        pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
        snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
        _update_pbtxt_title(pbtxt, new_title)
        notes.append("已更新 Antigravity annotations/*.pbtxt")

        # 2. conversation_summaries.db (title + wire-safe raw_summary f1 & f15.f1)
        ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
        if ag_db and os.path.exists(ag_db):
            backup_sqlite_before_write(ag_db, tag="rename_conv")
            con = sqlite3.connect(ag_db, timeout=8.0)
            try:
                row = con.execute(
                    "SELECT title, raw_summary FROM conversation_summaries WHERE conversation_id = ?",
                    (cid,),
                ).fetchone()
                if row:
                    prev_title, prev_raw = row[0], row[1]
                    new_raw = prev_raw
                    if isinstance(prev_raw, (bytes, bytearray)):
                        # Update f1 (top-level title) and f15.f1 (annotation title)
                        def _title_fn(fpath: tuple[int, ...], txt: str) -> str | None:
                            if fpath in ((1,), (15, 1)):
                                return new_title
                            return None

                        nb, ch = pb_rewrite_bytes(bytes(prev_raw), _title_fn)
                        if ch:
                            new_raw = nb
                            # Snapshot original raw_summary binary to op snapshot dir for surgical restore
                            raw_snap = Path(HUB_ROOT) / "data" / "journal" / "snapshots" / op_id / f"ag_raw_{cid[:8]}.bin"
                            raw_snap.parent.mkdir(parents=True, exist_ok=True)
                            raw_snap.write_bytes(bytes(prev_raw))
                            blob_reverts.append({
                                "db": ag_db, "table": "conversation_summaries",
                                "pk_col": "conversation_id", "pk_val": cid,
                                "col": "raw_summary", "snap_file": str(raw_snap),
                            })

                    db_reverts.append({
                        "db": ag_db, "table": "conversation_summaries",
                        "pk_col": "conversation_id", "pk_val": cid,
                        "before": {"title": prev_title},
                    })
                    con.execute("BEGIN IMMEDIATE")
                    con.execute(
                        "UPDATE conversation_summaries SET title = ?, raw_summary = ? WHERE conversation_id = ?",
                        (new_title, new_raw, cid),
                    )
                    try:
                        con.execute("UPDATE conversations_fts SET title = ? WHERE conversation_id = ?", (new_title, cid))
                    except Exception:
                        pass
                    con.commit()
                    notes.append("已更新 Antigravity conversation_summaries.db")
            finally:
                con.close()

        # 3. agyhub_summaries_proto.pb (optional)
        _rewrite_agyhub_proto_file(
            cfg, op_id, snaps,
            lambda fpath, txt: new_title if (txt == old_title and fpath[-1] == 1) else None,
            target_cid=cid,
        )

        # 4. Live RPC notify if language server env is active
        if _try_ag_live_rename(cid, new_title):
            notes.append("已实时同步到运行中的 Antigravity")

    elif harness == "codex":
        cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        if cx_db and os.path.exists(cx_db):
            backup_sqlite_before_write(cx_db, tag="rename_conv")
            con = sqlite3.connect(cx_db, timeout=8.0)
            try:
                cols = {c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()}
                if "name" in cols:
                    row = con.execute("SELECT name, title FROM threads WHERE id = ?", (cid,)).fetchone()
                    if row:
                        db_reverts.append({
                            "db": cx_db, "table": "threads", "pk_col": "id", "pk_val": cid,
                            "before": {"name": row[0], "title": row[1]},
                        })
                        con.execute("BEGIN IMMEDIATE")
                        new_t = row[1] if (row[1] and str(row[1]).strip()) else new_title
                        con.execute("UPDATE threads SET name = ?, title = ? WHERE id = ?", (new_title, new_t, cid))
                        con.commit()
                        notes.append("已更新 Codex state_5.sqlite (threads.name)")
                else:
                    row = con.execute("SELECT title FROM threads WHERE id = ?", (cid,)).fetchone()
                    if row:
                        db_reverts.append({
                            "db": cx_db, "table": "threads", "pk_col": "id", "pk_val": cid,
                            "before": {"title": row[0]},
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute("UPDATE threads SET title = ? WHERE id = ?", (new_title, cid))
                        con.commit()
            finally:
                con.close()

        # Also sync ~/.codex/session_index.jsonl
        si_path = _codex_root(cfg) / "session_index.jsonl"
        if si_path.is_file():
            snaps.extend(snapshot_files(op_id, [str(si_path)]))
            lines = si_path.read_text(encoding="utf-8", errors="replace").splitlines()
            out_lines = []
            found = False
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            for ln in lines:
                if not ln.strip():
                    continue
                try:
                    obj = json.loads(ln)
                    if obj.get("id") == cid:
                        obj["thread_name"] = new_title
                        obj["updated_at"] = now_iso
                        found = True
                        out_lines.append(json.dumps(obj, ensure_ascii=False))
                        continue
                except Exception:
                    pass
                out_lines.append(ln)
            if not found:
                out_lines.append(json.dumps({"id": cid, "thread_name": new_title, "updated_at": now_iso}, ensure_ascii=False))
            si_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            notes.append("已同步 Codex session_index.jsonl")

    elif harness == "t3code":
        from ..t3code_adapter import rename_t3code_thread
        if rename_t3code_thread(cfg, cid, new_title, op_id, db_reverts):
            notes.append("已更新 T3 Code statev2.sqlite 会话标题")
    else:
        raise ValueError(f"不支持的 Harness 类型: {harness}")

    return {
        "result": {
            "uid": conv["uid"],
            "harness": harness,
            "old_title": old_title,
            "new_title": new_title,
            "notes": notes,
        },
        "rollback_payload": {
            "file_snapshots": snaps,
            "db_reverts": db_reverts,
            "blob_reverts": blob_reverts,
        },
    }


