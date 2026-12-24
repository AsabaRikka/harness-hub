"""Safe project folder relocation/rename (with 3-harness DB path remapping) & Smart Consolidation."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

from .native_sync import backup_sqlite_before_write
from .paths import is_subpath, normalize_path, path_key
from .registry import load_registry, save_registry, write_local_project_meta


def _to_file_uri(norm_path: str) -> str:
    p = norm_path.replace("\\", "/")
    if len(p) >= 2 and p[1] == ":":
        drive = p[0].lower()
        rest = urllib.parse.quote(p[2:], safe="/")
        return f"file:///{drive}%3A{rest}"
    return "file://" + urllib.parse.quote(p, safe="/")


def _replace_prefix(raw_path: str, old_norm: str, new_norm: str) -> str | None:
    """If raw_path equals or is inside old_norm, return updated path preserving style (file:// or \\\\?\\)."""
    if not raw_path:
        return None
    is_uri = raw_path.strip().lower().startswith("file://")
    is_ext = raw_path.strip().startswith("\\\\?\\")
    cur_norm = normalize_path(raw_path)
    if not is_subpath(cur_norm, old_norm):
        return None
    if path_key(cur_norm) == path_key(old_norm):
        updated = new_norm
    else:
        rel = os.path.relpath(cur_norm, old_norm)
        updated = normalize_path(os.path.join(new_norm, rel))
    if is_uri:
        return _to_file_uri(updated)
    if is_ext and os.name == "nt":
        return "\\\\?\\" + updated
    return updated


def preview_relocate(cfg: dict[str, Any], old_path: str, new_path: str) -> dict[str, Any]:
    """Preview how many references across Codex, Cherry Studio, Antigravity, and Registry will be updated."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    counts = {
        "old_path": old_norm,
        "new_path": new_norm,
        "old_exists": os.path.isdir(old_norm),
        "new_exists": os.path.exists(new_norm),
        "codex_threads": 0,
        "codex_project_roots": 0,
        "cherry_workspaces": 0,
        "antigravity_summaries": 0,
        "warnings": [],
    }
    if not old_norm or not new_norm:
        counts["warnings"].append("源路径或目标路径不能为空")
        return counts
    if path_key(old_norm) == path_key(new_norm):
        counts["warnings"].append("目标路径与原路径相同")
        return counts
    if is_subpath(new_norm, old_norm):
        counts["warnings"].append("目标路径不能位于原目录内部")
        return counts

    # Codex
    cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
    if cx_db and os.path.exists(cx_db):
        try:
            con = sqlite3.connect(f"file:{Path(cx_db).as_posix()}?mode=ro", uri=True, timeout=5)
            for (p,) in con.execute("SELECT cwd FROM threads").fetchall():
                if _replace_prefix(p or "", old_norm, new_norm):
                    counts["codex_threads"] += 1
            for (p,) in con.execute("SELECT path FROM project_roots").fetchall():
                if _replace_prefix(p or "", old_norm, new_norm):
                    counts["codex_project_roots"] += 1
            con.close()
        except Exception:
            pass

    # Cherry Studio
    cs_db = cfg.get("harnesses", {}).get("cherry_studio", {}).get("main_db", "")
    if cs_db and os.path.exists(cs_db):
        try:
            con = sqlite3.connect(f"file:{Path(cs_db).as_posix()}?mode=ro", uri=True, timeout=5)
            for (p,) in con.execute("SELECT path FROM agent_workspace").fetchall():
                if _replace_prefix(p or "", old_norm, new_norm):
                    counts["cherry_workspaces"] += 1
            con.close()
        except Exception:
            pass

    # Antigravity
    ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if ag_db and os.path.exists(ag_db):
        try:
            con = sqlite3.connect(f"file:{Path(ag_db).as_posix()}?mode=ro", uri=True, timeout=5)
            for (uris,) in con.execute("SELECT workspace_uris FROM conversation_summaries").fetchall():
                if not uris:
                    continue
                try:
                    arr = json.loads(uris)
                    if any(_replace_prefix(u, old_norm, new_norm) for u in arr if u):
                        counts["antigravity_summaries"] += 1
                except Exception:
                    pass
            con.close()
        except Exception:
            pass

    if counts["antigravity_summaries"] > 0:
        counts["warnings"].append(
            "Antigravity 的索引库 (conversation_summaries.db) 会同步更新；如 Antigravity 当前正打开该目录，移动后请重新打开新目录。"
        )
    if counts["codex_threads"] > 0 or counts["cherry_workspaces"] > 0:
        counts["warnings"].append(
            "修改三端数据库前会自动在 data/db_backups/ 创建时间戳备份，若对应客户端正锁定数据库可先关闭客户端后重试。"
        )
    return counts


def execute_relocate(
    cfg: dict[str, Any],
    old_path: str,
    new_path: str,
    move_files: bool = True,
) -> dict[str, Any]:
    """Safely move/rename a project folder on disk and remap references across all 3 harnesses + registry."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    if not old_norm or not new_norm:
        raise ValueError("源路径和目标路径不能为空")
    if path_key(old_norm) == path_key(new_norm):
        raise ValueError("目标路径与原路径相同")
    if is_subpath(new_norm, old_norm):
        raise ValueError("不能将目录移动到自身内部")

    if move_files:
        if not os.path.isdir(old_norm):
            raise ValueError(f"原目录不存在: {old_norm}")
        if os.path.exists(new_norm):
            raise ValueError(f"目标路径已存在: {new_norm}")
        Path(new_norm).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(old_norm, new_norm)

    updated = {
        "old_path": old_norm,
        "new_path": new_norm,
        "moved_on_disk": move_files,
        "codex_threads": 0,
        "codex_project_roots": 0,
        "cherry_workspaces": 0,
        "antigravity_summaries": 0,
        "db_backups": [],
        "errors": [],
    }

    # 1. Codex state_5.sqlite
    cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
    if cx_db and os.path.exists(cx_db):
        try:
            con = sqlite3.connect(cx_db, timeout=8.0)
            thread_updates = []
            for tid, cwd in con.execute("SELECT id, cwd FROM threads").fetchall():
                np = _replace_prefix(cwd or "", old_norm, new_norm)
                if np:
                    thread_updates.append((np, tid))
            root_updates = []
            for pid, pos, p in con.execute("SELECT project_id, position, path FROM project_roots").fetchall():
                np = _replace_prefix(p or "", old_norm, new_norm)
                if np:
                    root_updates.append((np, pid, pos))
            if thread_updates or root_updates:
                bak = backup_sqlite_before_write(cx_db, tag="relocate")
                if bak:
                    updated["db_backups"].append(bak)
                con.execute("BEGIN IMMEDIATE")
                if thread_updates:
                    con.executemany("UPDATE threads SET cwd = ? WHERE id = ?", thread_updates)
                if root_updates:
                    con.executemany("UPDATE project_roots SET path = ? WHERE project_id = ? AND position = ?", root_updates)
                con.commit()
                updated["codex_threads"] = len(thread_updates)
                updated["codex_project_roots"] = len(root_updates)
            con.close()
        except Exception as e:
            updated["errors"].append(f"Codex 路径同步失败: {e}")

    # 2. Cherry Studio cherrystudio.sqlite
    cs_db = cfg.get("harnesses", {}).get("cherry_studio", {}).get("main_db", "")
    if cs_db and os.path.exists(cs_db):
        try:
            con = sqlite3.connect(cs_db, timeout=8.0)
            ws_updates = []
            for wid, p in con.execute("SELECT id, path FROM agent_workspace").fetchall():
                np = _replace_prefix(p or "", old_norm, new_norm)
                if np:
                    ws_updates.append((np, Path(new_norm).name, wid))
            if ws_updates:
                bak = backup_sqlite_before_write(cs_db, tag="relocate")
                if bak:
                    updated["db_backups"].append(bak)
                con.execute("BEGIN IMMEDIATE")
                con.executemany("UPDATE agent_workspace SET path = ?, name = ? WHERE id = ?", ws_updates)
                con.commit()
                updated["cherry_workspaces"] = len(ws_updates)
            con.close()
        except Exception as e:
            updated["errors"].append(f"Cherry Studio 路径同步失败: {e}")

    # 3. Antigravity conversation_summaries.db
    ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if ag_db and os.path.exists(ag_db):
        try:
            con = sqlite3.connect(ag_db, timeout=8.0)
            ag_updates = []
            for cid, uris in con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall():
                if not uris:
                    continue
                try:
                    arr = json.loads(uris)
                    changed = False
                    new_arr = []
                    for u in arr:
                        nu = _replace_prefix(u, old_norm, new_norm)
                        if nu:
                            new_arr.append(nu)
                            changed = True
                        else:
                            new_arr.append(u)
                    if changed:
                        ag_updates.append((json.dumps(new_arr, ensure_ascii=False), cid))
                except Exception:
                    pass
            if ag_updates:
                bak = backup_sqlite_before_write(ag_db, tag="relocate")
                if bak:
                    updated["db_backups"].append(bak)
                con.execute("BEGIN IMMEDIATE")
                con.executemany("UPDATE conversation_summaries SET workspace_uris = ? WHERE conversation_id = ?", ag_updates)
                con.commit()
                updated["antigravity_summaries"] = len(ag_updates)
            con.close()
        except Exception as e:
            updated["errors"].append(f"Antigravity 路径同步失败: {e}")

    # 3.5 DeepSeek Harness native path remapping
    try:
        from .extra_harnesses import remap_deepseek_paths
        updated["deepseek_sessions"] = remap_deepseek_paths(cfg, old_norm, new_norm)
    except Exception as e:
        updated["errors"].append(f"DeepSeek 路径同步失败: {e}")

    # 4. Update Harness Hub registry.json
    reg = load_registry()
    old_k = path_key(old_norm)
    new_k = path_key(new_norm)
    meta = reg["projects"].pop(old_k, None)
    if meta is not None:
        reg["projects"][new_k] = meta
        if os.path.isdir(new_norm):
            write_local_project_meta(new_norm, meta)
    for uid, linked_k in list(reg.get("conversation_links", {}).items()):
        if linked_k == old_k:
            reg["conversation_links"][uid] = new_k
    save_registry(reg)

    return updated


# ---------------------------------------------------------------------------
# Smart Classification & Consolidation Engine
# ---------------------------------------------------------------------------

TOPIC_CLUSTERS: list[tuple[str, str, list[str]]] = [
    ("AE_Video", "AE / 剪映 / Blender 视频制作", ["ae", "after effects", "剪映", "jianying", "blender", "seedance", "hypit", "视频", "拉片", "配音", "守桥", "voice"]),
    ("Copywriting", "爆量口播 / 脚本 / 短剧文案", ["文案", "口播", "脚本", "剧本", "短剧", "小说", "爆量", "率土", "违禁词", "仿写", "大纲", "分镜"]),
    ("Image_Gen", "ComfyUI / 白膜 / 生图工作流", ["comfyui", "白膜", "生图", "出图", "九宫格", "tencent_pic", "lora", "flux", "image", "绘图"]),
    ("Automation", "爬虫 / 自动化 / 飞书工具", ["playwright", "扒取", "爬虫", "adx", "escrcpy", "自动", "飞书", "lark", "bot", "flip5"]),
    ("Dev_Tools", "AI 工具 / 前端 / Skill 开发", ["harness", "skill", "mcp", "前端", "dashboard", "web", "plugin", "trendradar", "tool", "proxy", "index_box", "gameflow"]),
    ("Research_Ops", "系统优化 / 调研 / 投放分析", ["优化", "内存", "clash", "代理", "菜单", "投放", "分析", "调研", "配置"]),
]


def analyze_consolidation(index: dict[str, Any]) -> dict[str, Any]:
    """Build smart theme clusters, detect similar/duplicate project groups, and find empty/archivable folders."""
    projects = index.get("projects", [])

    # 1. Theme clusters
    clusters_map: dict[str, dict[str, Any]] = {
        cid: {"id": cid, "title": title, "projects": []}
        for cid, title, _ in TOPIC_CLUSTERS
    }
    clusters_map["Other"] = {"id": "Other", "title": "其他 / 待分类", "projects": []}

    empty_or_stale: list[dict[str, Any]] = []
    # Token buckets for duplicate/similar detection
    keyword_groups: dict[str, list[dict[str, Any]]] = {}

    for p in projects:
        if not p.get("exists"):
            continue
        text = " ".join([
            p.get("display_name", ""),
            p.get("folder_name", ""),
            p.get("category", ""),
            p.get("summary", ""),
            " ".join(p.get("tags", [])),
        ]).lower()

        # Check empty/stale
        if p.get("conversation_count", 0) == 0 and len(p.get("top_items", [])) == 0:
            empty_or_stale.append(p)
            continue

        # Assign to best cluster
        best_cid = "Other"
        best_score = 0
        for cid, _, kws in TOPIC_CLUSTERS:
            sc = sum(1 for kw in kws if kw in text)
            if sc > best_score:
                best_score = sc
                best_cid = cid
        clusters_map[best_cid]["projects"].append(p)

        # Detect shared specific sub-topic keywords for merge/group suggestions
        for token in ("白膜", "seedance", "ae", "blender", "剪映", "comfyui", "口播", "文案", "脚本", "hypit", "adx", "tencent", "flip5", "toonflow"):
            if token in text:
                keyword_groups.setdefault(token, []).append(p)

    # Build clusters list
    clusters = []
    for c in clusters_map.values():
        if c["projects"]:
            clusters.append(
                {
                    "id": c["id"],
                    "title": c["title"],
                    "count": len(c["projects"]),
                    "total_conversations": sum(x.get("conversation_count", 0) for x in c["projects"]),
                    "projects": [
                        {
                            "id": x["id"],
                            "display_name": x.get("display_name") or x["folder_name"],
                            "folder_name": x["folder_name"],
                            "root_group": x["root_group"],
                            "path": x["path"],
                            "category": x.get("category", "未分类"),
                            "status": x.get("status", "active"),
                            "conversation_count": x.get("conversation_count", 0),
                            "harnesses": x.get("harnesses", []),
                        }
                        for x in c["projects"]
                    ],
                }
            )
    clusters.sort(key=lambda x: x["count"], reverse=True)

    # Build similar groups (>= 2 projects sharing a specific keyword)
    similar_groups = []
    for kw, items in sorted(keyword_groups.items(), key=lambda kv: -len(kv[1])):
        if len(items) >= 2:
            similar_groups.append(
                {
                    "keyword": kw,
                    "count": len(items),
                    "suggestion": f"检测到 {len(items)} 个与「{kw}」相关的分散项目，可一键归入同一虚拟合集，或安全整理到统一父目录。",
                    "projects": [
                        {
                            "id": x["id"],
                            "display_name": x.get("display_name") or x["folder_name"],
                            "folder_name": x["folder_name"],
                            "root_group": x["root_group"],
                            "path": x["path"],
                            "conversation_count": x.get("conversation_count", 0),
                        }
                        for x in items
                    ],
                }
            )

    return {
        "clusters": clusters,
        "similar_groups": similar_groups[:12],
        "empty_projects": [
            {
                "id": x["id"],
                "display_name": x.get("display_name") or x["folder_name"],
                "folder_name": x["folder_name"],
                "root_group": x["root_group"],
                "path": x["path"],
                "status": x.get("status", "active"),
            }
            for x in empty_or_stale
        ],
        "summary": {
            "total_clusters": len(clusters),
            "similar_group_count": len(similar_groups),
            "empty_count": len(empty_or_stale),
        },
    }
