"""Engines 4 & 5: Lossless Move Conversation and Merge Two Projects across all 3 harnesses."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import HUB_ROOT, REGISTRY_PATH
from ..journal import _move_to_trash, snapshot_files
from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path, path_key
from ..registry import load_registry, save_registry
from .protobuf_utils import (
    _ag_conversations_dir,
    _ag_project_uris,
    _ag_summaries_proto_path,
    _codex_root,
    _find_or_create_ag_project,
    _iter_ag_project_jsons,
    _replace_path_prefix,
    _rewrite_agyhub_proto_file,
    _to_file_uri,
    _update_ag_conversation_db,
    pb_rewrite_bytes,
)
from .relocate_ops import execute_relocate_deep
from .rename_ops import rename_project_native

# ---------------------------------------------------------------------------
# Engine 4: Lossless Move Conversation to Another Project (Native 3-Harness)
# ---------------------------------------------------------------------------

def execute_move_conversation_native(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    target_project: dict[str, Any],
    op_id: str,
) -> dict[str, Any]:
    """Losslessly move a conversation into target_project inside its native harness DB/protobuf + Hub registry."""
    harness = conv.get("harness", "")
    cid = conv.get("native_id", "")
    target_path = normalize_path(target_project["path"])
    target_name = target_project.get("display_name") or target_project.get("folder_name") or Path(target_path).name
    target_pk = path_key(target_path)

    snaps: list[dict[str, Any]] = []
    db_reverts: list[dict[str, Any]] = []
    db_inserts: list[dict[str, Any]] = []
    blob_reverts: list[dict[str, Any]] = []
    notes: list[str] = []

    if harness == "antigravity":
        target_pid, _ = _find_or_create_ag_project(target_path, target_name, op_id, snaps)
        target_uri_enc = _to_file_uri(target_path, encode_colon=True)
        target_uri_raw = _to_file_uri(target_path, encode_colon=False)

        ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
        if ag_db and os.path.exists(ag_db):
            backup_sqlite_before_write(ag_db, tag="move_conv")
            con = sqlite3.connect(ag_db, timeout=8.0)
            try:
                row = con.execute(
                    "SELECT workspace_uris, project_id, raw_summary FROM conversation_summaries WHERE conversation_id = ?",
                    (cid,),
                ).fetchone()
                if row:
                    prev_uris, prev_pid, prev_raw = row[0], row[1], row[2]

                    def _ag_move_str(fpath: tuple[int, ...], s: str) -> str | None:
                        if s.lower().startswith("file://"):
                            return target_uri_enc if "%3a" in s.lower() else target_uri_raw
                        if prev_pid and s == prev_pid and target_pid:
                            return target_pid
                        if fpath in ((17, 18), (18,)) and target_pid:
                            return target_pid
                        return None

                    new_raw = prev_raw
                    if isinstance(prev_raw, (bytes, bytearray)):
                        nb, ch = pb_rewrite_bytes(bytes(prev_raw), _ag_move_str)
                        if ch:
                            new_raw = nb
                            rsnap = Path(HUB_ROOT) / "data" / "journal" / "snapshots" / op_id / f"mv_raw_{cid[:8]}.bin"
                            rsnap.parent.mkdir(parents=True, exist_ok=True)
                            rsnap.write_bytes(bytes(prev_raw))
                            blob_reverts.append({
                                "db": ag_db, "table": "conversation_summaries",
                                "pk_col": "conversation_id", "pk_val": cid,
                                "col": "raw_summary", "snap_file": str(rsnap),
                            })

                    db_reverts.append({
                        "db": ag_db, "table": "conversation_summaries",
                        "pk_col": "conversation_id", "pk_val": cid,
                        "before": {"workspace_uris": prev_uris, "project_id": prev_pid},
                    })
                    con.execute("BEGIN IMMEDIATE")
                    con.execute(
                        "UPDATE conversation_summaries SET workspace_uris = ?, project_id = ?, raw_summary = ? WHERE conversation_id = ?",
                        (json.dumps([target_uri_enc], ensure_ascii=False), target_pid or prev_pid, new_raw, cid),
                    )
                    con.commit()
                    notes.append(f"已更新 Antigravity 会话归属到 {target_name}")

                    # Update conversations/<cid>.db trajectory_metadata_blob
                    if _update_ag_conversation_db(cfg, cid, op_id, blob_reverts, _ag_move_str):
                        notes.append("已同步更新 conversations/<id>.db 元数据")

                    _rewrite_agyhub_proto_file(cfg, op_id, snaps, _ag_move_str, target_cid=cid)
            finally:
                con.close()

    elif harness == "codex":
        cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        if cx_db and os.path.exists(cx_db):
            backup_sqlite_before_write(cx_db, tag="move_conv")
            con = sqlite3.connect(cx_db, timeout=8.0)
            try:
                cols = {c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()}
                target_cx_pid = None
                for pid, rpath in con.execute("SELECT project_id, path FROM project_roots").fetchall():
                    if path_key(normalize_path(rpath or "")) == target_pk:
                        target_cx_pid = pid
                        break

                if "project_id" in cols:
                    row = con.execute("SELECT cwd, project_id FROM threads WHERE id = ?", (cid,)).fetchone()
                    if row:
                        db_reverts.append({
                            "db": cx_db, "table": "threads", "pk_col": "id", "pk_val": cid,
                            "before": {"cwd": row[0], "project_id": row[1]},
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute(
                            "UPDATE threads SET cwd = ?, project_id = ? WHERE id = ?",
                            (target_path, target_cx_pid, cid),
                        )
                        con.commit()
                else:
                    row = con.execute("SELECT cwd FROM threads WHERE id = ?", (cid,)).fetchone()
                    if row:
                        db_reverts.append({
                            "db": cx_db, "table": "threads", "pk_col": "id", "pk_val": cid,
                            "before": {"cwd": row[0]},
                        })
                        con.execute("BEGIN IMMEDIATE")
                        con.execute("UPDATE threads SET cwd = ? WHERE id = ?", (target_path, cid))
                        con.commit()
                notes.append(f"已更新 Codex threads.cwd → {target_path}")
            finally:
                con.close()

    elif harness == "t3code":
        from ..t3code_adapter import move_t3code_thread_workspace
        if move_t3code_thread_workspace(cfg, cid, target_path, target_name, op_id, db_reverts):
            notes.append(f"已更新 T3 Code 线程项目归属 → {target_name}")

    # Always sync Hub registry link
    snaps.extend(snapshot_files(op_id, [str(REGISTRY_PATH)]))
    reg = load_registry()
    reg.setdefault("conversation_links", {})[conv["uid"]] = target_pk
    save_registry(reg)

    return {
        "result": {
            "uid": conv["uid"],
            "harness": harness,
            "target_project_id": target_project["id"],
            "target_path": target_path,
            "target_name": target_name,
            "notes": notes,
        },
        "rollback_payload": {
            "file_snapshots": snaps,
            "db_reverts": db_reverts,
            "db_inserts": db_inserts,
            "blob_reverts": blob_reverts,
        },
    }


# ---------------------------------------------------------------------------
# Engine 5: Lossless Merge Two Projects (Disk Folders + All 3-Harness Sessions)
# ---------------------------------------------------------------------------

def preview_merge_projects(
    cfg: dict[str, Any],
    index: dict[str, Any],
    source_proj: dict[str, Any],
    target_proj: dict[str, Any],
) -> dict[str, Any]:
    """Preview disk entries, file conflicts, and 3-harness sessions affected by merging source -> target."""
    src_p = normalize_path(source_proj["path"])
    dst_p = normalize_path(target_proj["path"])
    if path_key(src_p) == path_key(dst_p):
        raise ValueError("源项目与目标项目不能是同一个项目")
    if is_subpath(dst_p, src_p) or is_subpath(src_p, dst_p):
        raise ValueError("源项目与目标项目存在父子嵌套关系，无法直接合并")

    src_convs = [c for c in index.get("conversations", []) if c.get("project_id") == source_proj["id"]]
    by_h = {"antigravity": 0, "codex": 0, "deepseek": 0, "t3code": 0}
    for c in src_convs:
        if c["harness"] in by_h:
            by_h[c["harness"]] += 1

    src_entries: list[dict[str, Any]] = []
    conflicts: list[str] = []
    warnings: list[str] = []

    dst_names = set()
    if os.path.isdir(dst_p):
        try:
            dst_names = {e.name.lower() for e in os.scandir(dst_p)}
        except OSError:
            pass

    if os.path.isdir(src_p):
        try:
            for e in sorted(os.scandir(src_p), key=lambda x: (not x.is_dir(), x.name.lower())):
                if e.name == ".harness":
                    continue
                is_conflict = e.name.lower() in dst_names
                if is_conflict:
                    conflicts.append(e.name)
                src_entries.append({"name": e.name, "is_dir": e.is_dir(), "conflict": is_conflict})
        except OSError:
            pass

    if ".git" in [c.lower() for c in conflicts]:
        warnings.append("两个项目都包含 .git 仓库：目标项目的 .git 将保持不变，源项目的 .git 会被安全隔离到 _merged_from_* 子目录中，不会破坏目标仓库历史。")
    if is_subpath(normalize_path(str(HUB_ROOT)), src_p):
        warnings.append("源项目是当前正在运行的 Harness 控制台自身，建议将另一个项目合并进本项目，或先取消勾选「合并磁盘文件夹」。")
    if conflicts:
        warnings.append(f"检测到 {len(conflicts)} 个同名文件/目录冲突（{', '.join(conflicts[:6])}），默认模式会自动将冲突项移入 _merged_from_{source_proj['folder_name']}/，绝不覆盖任何文件。")

    return {
        "source": {
            "id": source_proj["id"],
            "name": source_proj.get("display_name") or source_proj["folder_name"],
            "folder_name": source_proj["folder_name"],
            "path": src_p,
            "exists": os.path.isdir(src_p),
            "conversation_count": len(src_convs),
            "by_harness": by_h,
        },
        "target": {
            "id": target_proj["id"],
            "name": target_proj.get("display_name") or target_proj["folder_name"],
            "folder_name": target_proj["folder_name"],
            "path": dst_p,
            "exists": os.path.isdir(dst_p),
            "conversation_count": target_proj.get("conversation_count", 0),
        },
        "entries": src_entries,
        "conflicts": conflicts,
        "warnings": warnings,
    }


def execute_merge_projects(
    cfg: dict[str, Any],
    index: dict[str, Any],
    source_proj: dict[str, Any],
    target_proj: dict[str, Any],
    op_id: str,
    conflict_strategy: str = "subdir_on_conflict",
    merge_folders: bool = True,
    remove_empty_source: bool = True,
    new_target_name: str = "",
) -> dict[str, Any]:
    """Losslessly merge source_proj into target_proj: disk files + all 3-harness sessions + metadata + full rollback."""
    src_p = normalize_path(source_proj["path"])
    dst_p = normalize_path(target_proj["path"])
    if path_key(src_p) == path_key(dst_p):
        raise ValueError("源项目与目标项目不能相同")
    if is_subpath(dst_p, src_p) or is_subpath(src_p, dst_p):
        raise ValueError("父子目录不能直接合并")

    snaps: list[dict[str, Any]] = []
    db_reverts: list[dict[str, Any]] = []
    db_inserts: list[dict[str, Any]] = []
    blob_reverts: list[dict[str, Any]] = []
    merge_file_moves: list[dict[str, str]] = []
    trashed_dirs: list[dict[str, str]] = []
    notes: list[str] = []

    # 1. Merge Disk Folders (Zero Overwrite, Full Move Manifest)
    moved_files_count = 0
    if merge_folders and os.path.isdir(src_p):
        if is_subpath(normalize_path(str(HUB_ROOT)), src_p):
            raise ValueError("不能合并移动当前正在运行的控制台自身目录，请调换源/目标方向或取消勾选「合并磁盘文件夹」")
        Path(dst_p).mkdir(parents=True, exist_ok=True)
        safe_src_tag = re.sub(r'[<>:"/\\|?*]+', "_", source_proj["folder_name"]).strip(". ") or "merged"
        conflict_subdir = Path(dst_p) / f"_merged_from_{safe_src_tag}"

        dst_names = {e.name.lower() for e in os.scandir(dst_p)}
        for entry in sorted(os.scandir(src_p), key=lambda x: x.name.lower()):
            if entry.name == ".harness":
                continue
            src_item = normalize_path(entry.path)
            has_conflict = entry.name.lower() in dst_names

            if conflict_strategy == "all_into_subdir":
                conflict_subdir.mkdir(parents=True, exist_ok=True)
                dst_item = normalize_path(str(conflict_subdir / entry.name))
            elif has_conflict:
                if conflict_strategy == "skip_existing":
                    continue
                conflict_subdir.mkdir(parents=True, exist_ok=True)
                dst_item = normalize_path(str(conflict_subdir / entry.name))
            else:
                dst_item = normalize_path(str(Path(dst_p) / entry.name))

            # Ensure unique target path even inside conflict_subdir
            if os.path.exists(dst_item):
                dst_item = normalize_path(f"{dst_item}_{op_id[-4:]}")

            shutil.move(src_item, dst_item)
            merge_file_moves.append({"src": src_item, "dst": dst_item})
            moved_files_count += 1

        # Merge .harness/MEMORY.md if source had one
        src_mem = Path(src_p) / ".harness" / "MEMORY.md"
        dst_mem = Path(dst_p) / ".harness" / "MEMORY.md"
        if src_mem.is_file():
            snaps.extend(snapshot_files(op_id, [str(dst_mem)]))
            src_txt = src_mem.read_text(encoding="utf-8", errors="ignore").strip()
            if src_txt:
                dst_mem.parent.mkdir(parents=True, exist_ok=True)
                existing_txt = dst_mem.read_text(encoding="utf-8", errors="ignore").strip() if dst_mem.is_file() else ""
                merged_txt = (
                    (existing_txt + "\n\n---\n\n" if existing_txt else "")
                    + f"## 合并自项目：{source_proj.get('display_name') or source_proj['folder_name']}\n\n"
                    + src_txt
                    + "\n"
                )
                dst_mem.write_text(merged_txt, encoding="utf-8")
                notes.append("已合并 .harness/MEMORY.md 共享记忆")

        # Safely move leftover empty/metadata-only source folder to rollback_trash
        if remove_empty_source and os.path.isdir(src_p):
            leftovers = [e.name for e in os.scandir(src_p) if e.name != ".harness"]
            if not leftovers:
                trashed = _move_to_trash(src_p, op_id)
                if trashed:
                    trashed_dirs.append({"original": src_p, "trashed": trashed})
                    notes.append(f"原空目录已安全归档至回滚回收区（支持一键还原）")

    # 2. Move EVERY session of source_proj across all 3 harnesses -> target_proj
    src_convs = [c for c in index.get("conversations", []) if c.get("project_id") == source_proj["id"]]
    moved_sessions = 0
    for c in src_convs:
        mv = execute_move_conversation_native(cfg, c, target_proj, op_id=op_id)
        rb = mv["rollback_payload"]
        snaps.extend(rb.get("file_snapshots", []))
        db_reverts.extend(rb.get("db_reverts", []))
        db_inserts.extend(rb.get("db_inserts", []))
        blob_reverts.extend(rb.get("blob_reverts", []))
        moved_sessions += 1

    # 3. Clean up redundant source project records in Antigravity JSON & Codex global state (snapshotted!)
    src_pk = path_key(src_p)
    for jp, obj in _iter_ag_project_jsons():
        if any(path_key(normalize_path(u)) == src_pk for u in _ag_project_uris(obj)):
            snaps.extend(snapshot_files(op_id, [str(jp)]))
            try:
                jp.unlink()
                notes.append(f"已清理合并后冗余的 Antigravity 项目配置 {jp.name}")
            except OSError:
                pass

    # Merge Hub registry metadata (tags, notes, links)
    snaps.extend(snapshot_files(op_id, [str(REGISTRY_PATH)]))
    reg = load_registry()
    src_meta = reg.get("projects", {}).pop(src_pk, None) or {}
    dst_pk = path_key(dst_p)
    dst_meta = reg.setdefault("projects", {}).setdefault(dst_pk, {})
    merged_tags = sorted(set((dst_meta.get("tags") or []) + (src_meta.get("tags") or [])))
    if merged_tags:
        dst_meta["tags"] = merged_tags
    for uid, lk in list(reg.get("conversation_links", {}).items()):
        if lk == src_pk:
            reg["conversation_links"][uid] = dst_pk
    save_registry(reg)

    # 4. Optional rename of the merged target project
    if (new_target_name or "").strip():
        rn = rename_project_native(cfg, dst_p, new_target_name.strip(), op_id=op_id, sync_native=True, rename_folder=False)
        rb = rn["rollback_payload"]
        snaps.extend(rb.get("file_snapshots", []))
        db_reverts.extend(rb.get("db_reverts", []))
        notes.append(f"已同步将合并后项目命名为「{new_target_name.strip()}」")

    return {
        "result": {
            "source_id": source_proj["id"],
            "target_id": target_proj["id"],
            "source_path": src_p,
            "target_path": dst_p,
            "moved_files_count": moved_files_count,
            "moved_sessions_count": moved_sessions,
            "notes": notes,
        },
        "rollback_payload": {
            "file_snapshots": snaps,
            "db_reverts": db_reverts,
            "db_inserts": db_inserts,
            "blob_reverts": blob_reverts,
            "merge_file_moves": merge_file_moves,
            "trashed_dirs": trashed_dirs,
        },
    }


