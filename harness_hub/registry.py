"""Virtual project registry & unified index builder (keeps disk folder names intact)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .adapters import load_all_conversations
from .cloud_vault import build_cloud_vault_index, get_cloud_vault_dir
from .config import CACHE_PATH, DATA_DIR, REGISTRY_PATH
from .paths import is_subpath, normalize_path, path_key, safe_folder_id

DEFAULT_CATEGORIES = [
    "文案与脚本",
    "视频与AE/剪映",
    "AI工具与开发",
    "图像与ComfyUI",
    "自动化与爬虫",
    "配置与研究",
    "临时/归档",
    "未分类",
]


def load_registry(registry_path: Path | None = None) -> dict[str, Any]:
    target = registry_path or REGISTRY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        return {"version": 1, "projects": {}, "conversation_links": {}}
    try:
        with open(target, "r", encoding="utf-8") as f:
            data = json.load(f)
        if "projects" not in data:
            data["projects"] = {}
        if "conversation_links" not in data:
            data["conversation_links"] = {}
        return data
    except Exception:
        return {"version": 1, "projects": {}, "conversation_links": {}}


def save_registry(reg: dict[str, Any], registry_path: Path | None = None) -> None:
    target = registry_path or REGISTRY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)


def _read_local_project_meta(folder_path: str) -> dict[str, Any]:
    meta_file = Path(folder_path) / ".harness" / "project.json"
    if not meta_file.exists():
        return {}
    try:
        with open(meta_file, "r", encoding="utf-8") as f:
            obj = json.load(f)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def write_local_project_meta(folder_path: str, meta: dict[str, Any]) -> bool:
    if not folder_path or not os.path.isdir(folder_path):
        return False
    hdir = Path(folder_path) / ".harness"
    hdir.mkdir(parents=True, exist_ok=True)
    out = {
        "display_name": meta.get("display_name", ""),
        "category": meta.get("category", "未分类"),
        "collection": meta.get("collection", ""),
        "tags": meta.get("tags", []),
        "summary": meta.get("summary", ""),
        "status": meta.get("status", "active"),
        "pinned": bool(meta.get("pinned", False)),
        "notes": meta.get("notes", ""),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    for extra_k in ("git_remote_url", "git_branch", "github_url", "gitee_url"):
        if meta.get(extra_k):
            out[extra_k] = meta[extra_k]
    with open(hdir / "project.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return True


def _is_junction_or_symlink(path_str: str) -> bool:
    try:
        if os.path.islink(path_str):
            return True
        is_junc = getattr(os.path, "isjunction", None)
        if callable(is_junc) and is_junc(path_str):
            return True
    except OSError:
        pass
    return False


def _is_ignored_system_workspace(norm_path: str) -> bool:
    low = norm_path.lower()
    if "\\appdata\\roaming\\cherrystudio\\data\\agents\\system\\" in low:
        return True
    if "\\.codex\\.chatgpt-projects" in low:
        return True
    if "\\documents\\codex\\" in low:
        return True
    if "\\.dsh\\profiles\\" in low or low.endswith("\\.dsh\\profiles\\desktop"):
        return True
    return False


def build_unified_index(
    cfg: dict[str, Any],
    save_cache: bool = True,
    *,
    registry_path: Path | None = None,
    cache_path: Path | None = None,
    remote_mode: bool = False,
    remote_folders: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Scan workspace roots + all 3 harnesses and build unified projects + conversations index."""
    if not remote_mode and not remote_folders:
        vault_dir = get_cloud_vault_dir()
        if vault_dir is not None:
            index = build_cloud_vault_index(vault_dir)
            if save_cache:
                target_cache = cache_path or CACHE_PATH
                target_cache.parent.mkdir(parents=True, exist_ok=True)
                with open(target_cache, "w", encoding="utf-8") as f:
                    json.dump(index, f, ensure_ascii=False)
            return index

    reg = load_registry(registry_path)
    reg_projects: dict[str, Any] = reg.get("projects", {})
    conv_links: dict[str, str] = reg.get("conversation_links", {})

    convs, name_hints = load_all_conversations(cfg)
    workspace_roots = [normalize_path(r) for r in cfg.get("workspace_roots", []) if r]
    remote_folder_map = {path_key(k): v for k, v in (remote_folders or {}).items()}

    # Map path_key -> project record
    proj_map: dict[str, dict[str, Any]] = {}

    def ensure_project(norm_p: str, root_label: str = "") -> dict[str, Any]:
        pk = path_key(norm_p)
        if pk in proj_map:
            return proj_map[pk]
        rinfo = remote_folder_map.get(pk) or {}
        exists = bool(rinfo.get("exists", True)) if remote_mode else os.path.isdir(norm_p)
        folder_name = Path(norm_p).name or norm_p
        saved = reg_projects.get(pk, {})
        local_meta = {} if remote_mode else (_read_local_project_meta(norm_p) if exists else {})
        merged_meta = {**local_meta, **saved}

        # Determine root group & detect Inactive Projects zone across any OS/drive/remote node
        norm_parts_low = [seg.lower() for seg in Path(norm_p.replace("\\", "/")).parts]
        in_inactive_zone = "inactive projects" in norm_parts_low
        if in_inactive_zone:
            root_label = "Inactive Projects"
        elif not root_label:
            for r in workspace_roots:
                if is_subpath(norm_p, r) and path_key(norm_p) != path_key(r):
                    root_label = Path(r).name
                    break
            if not root_label and remote_mode:
                parent_name = Path(norm_p).parent.name
                root_label = parent_name or "远程目录"
            if not root_label:
                root_label = "其他路径"

        # Quick top-level file count & modified time (non-recursive -> instant!)
        top_items: list[str] = list((rinfo or {}).get("top_items") or [])
        mtime = float((rinfo or {}).get("mtime") or 0.0)
        has_memory = bool((rinfo or {}).get("has_memory", False))
        has_handoff = bool((rinfo or {}).get("has_handoff", False))
        is_git = bool((rinfo or {}).get("is_git", False))
        if exists and not remote_mode:
            try:
                mtime = os.path.getmtime(norm_p)
                with os.scandir(norm_p) as it:
                    for entry in it:
                        if entry.name.startswith(".") and entry.name not in (".harness",):
                            continue
                        top_items.append(entry.name + ("/" if entry.is_dir() else ""))
                        if len(top_items) >= 20:
                            break
                has_memory = os.path.exists(os.path.join(norm_p, ".harness", "MEMORY.md"))
                has_handoff = os.path.exists(os.path.join(norm_p, ".harness", "HANDOFF.md"))
                is_git = os.path.isfile(os.path.join(norm_p, ".git", "HEAD")) or os.path.isfile(
                    os.path.join(norm_p, ".git")
                )
            except Exception:
                pass

        resolved_status = merged_meta.get("status", "inactive" if in_inactive_zone else "active")
        if in_inactive_zone and resolved_status not in ("deleted", "quarantined"):
            resolved_status = "inactive"

        proj_map[pk] = {
            "id": safe_folder_id(norm_p),
            "path": norm_p,
            "path_key": pk,
            "folder_name": folder_name,
            "root_group": root_label,
            "exists": exists,
            "display_name": merged_meta.get("display_name", ""),
            "codex_hint": name_hints.get(pk, ""),
            "category": merged_meta.get("category", "未分类"),
            "collection": merged_meta.get("collection", ""),
            "tags": merged_meta.get("tags", []),
            "summary": merged_meta.get("summary", ""),
            "notes": merged_meta.get("notes", ""),
            "status": resolved_status,  # active | inactive | archived | temp | quarantined | deleted
            "quarantine_path": merged_meta.get("quarantine_path", ""),
            "quarantine_op_id": merged_meta.get("quarantine_op_id", ""),
            "pinned": bool(merged_meta.get("pinned", False)),
            "auto_named": bool(merged_meta.get("auto_named", False)),
            "has_memory": has_memory,
            "memory_enabled": bool(merged_meta.get("memory_enabled", has_memory)),
            "has_handoff": has_handoff,
            "is_git": is_git,
            "git_remote_url": merged_meta.get("git_remote_url", ""),
            "git_branch": merged_meta.get("git_branch", ""),
            "github_url": merged_meta.get("github_url", ""),
            "gitee_url": merged_meta.get("gitee_url", ""),
            "top_items": top_items,
            "folder_mtime": mtime,
            "last_activity_ts": mtime,
            "_conv_last_ts": 0,
            "_active_conv_count": 0,
            "harnesses": set(),
            "conversation_ids": [],
            "conversation_count": 0,
            "harness_counts": {
                "antigravity": 0,
                "codex": 0,
                "deepseek": 0,
                "t3code": 0,
            },
        }
        return proj_map[pk]

    # 1. Discover direct child folders of configured workspace_roots (local mode only)
    if not remote_mode:
        for root in workspace_roots:
            if not os.path.isdir(root):
                continue
            rname = Path(root).name
            try:
                with os.scandir(root) as it:
                    for entry in it:
                        if entry.is_dir(follow_symlinks=False) and not entry.name.startswith(".") and not _is_junction_or_symlink(entry.path):
                            ensure_project(normalize_path(entry.path), root_label=rname)
            except Exception:
                pass
        # Also discover cold-storage sleeping projects in sibling Inactive Projects (cross-platform & drive-agnostic)
        inactive_candidates: list[Path] = []
        for root in workspace_roots:
            rp = Path(root)
            if rp.parent.is_dir():
                cand = rp.parent / "Inactive Projects"
                if cand.is_dir() and cand not in inactive_candidates:
                    inactive_candidates.append(cand)
        if not workspace_roots or any(path_key(r).startswith("e:") for r in workspace_roots):
            for fallback_p in (Path(r"E:\Harness\Inactive Projects"), Path(r"E:\Inactive Projects")):
                if fallback_p.is_dir() and fallback_p not in inactive_candidates:
                    inactive_candidates.append(fallback_p)
        for inactive_base in inactive_candidates:
            for bucket in ("Project Directory", "Working Directory"):
                bdir = inactive_base / bucket
                if not bdir.is_dir():
                    continue
                try:
                    with os.scandir(bdir) as it:
                        for entry in it:
                            if entry.is_dir(follow_symlinks=False) and not entry.name.startswith(".") and not _is_junction_or_symlink(entry.path):
                                p_obj = ensure_project(normalize_path(entry.path), root_label="Inactive Projects")
                                if p_obj.get("status") not in ("deleted", "quarantined"):
                                    p_obj["status"] = "inactive"
                                p_obj["inactive_bucket"] = bucket
                except Exception:
                    pass
    else:
        for rf_path, rf_info in (remote_folders or {}).items():
            if rf_path and not _is_ignored_system_workspace(normalize_path(rf_path)):
                ensure_project(normalize_path(rf_path), root_label=str(rf_info.get("root_group") or ""))

    # Build lookup maps of physical Inactive Projects so stale pre-sleep paths (e.g. T3 Code / archived AG)
    # map back to their sleeping cold-storage project instead of spawning ghost "active" projects.
    inactive_by_bucket_name: dict[tuple[str, str], str] = {}
    inactive_by_name: dict[str, str] = {}
    for pk_i, p_i in proj_map.items():
        if p_i.get("status") == "inactive" and p_i.get("exists"):
            fname_low = str(p_i.get("folder_name") or "").lower()
            bucket_low = str(p_i.get("inactive_bucket") or "").lower()
            if not bucket_low:
                parts_low = [seg.lower() for seg in Path(p_i["path"].replace("\\", "/")).parts]
                if "project directory" in parts_low:
                    bucket_low = "project directory"
                elif "working directory" in parts_low:
                    bucket_low = "working directory"
            if fname_low and bucket_low:
                inactive_by_bucket_name[(bucket_low, fname_low)] = pk_i
            if fname_low and fname_low not in inactive_by_name:
                inactive_by_name[fname_low] = pk_i

    # Helper: resolve a conversation workspace_path to either a known root child project or exact path
    def resolve_project_for_path(ws_path: str) -> str:
        if not ws_path:
            return ""
        np = normalize_path(ws_path)
        pk = path_key(np)
        if pk in proj_map:
            return pk
        # If ws_path is a deeper subfolder inside one of the known root child projects, roll it up!
        for known_pk, proj in proj_map.items():
            if is_subpath(np, proj["path"]):
                return known_pk
        # If the folder does not exist on disk anymore, check if it was moved to Inactive Projects
        path_exists = bool((remote_folder_map.get(pk) or {}).get("exists", False)) if remote_mode else os.path.isdir(np)
        if not path_exists:
            parts = list(Path(np.replace("\\", "/")).parts)
            parts_low = [seg.lower() for seg in parts]
            for b_low in ("project directory", "working directory"):
                if b_low in parts_low:
                    b_idx = parts_low.index(b_low)
                    if b_idx + 1 < len(parts):
                        hit_pk = inactive_by_bucket_name.get((b_low, parts[b_idx + 1].lower()))
                        if hit_pk:
                            return hit_pk
            leaf_hit = inactive_by_name.get(Path(np).name.lower())
            if leaf_hit:
                return leaf_hit
        # Otherwise, if not ignored system temp folder and looks like a real user project, register it
        if not _is_ignored_system_workspace(np):
            ensure_project(np)
            return pk
        return ""

    # Include quarantined projects even if their folder was moved into data/quarantine/projects
    for pk, meta in reg_projects.items():
        if isinstance(meta, dict) and meta.get("status") == "quarantined" and pk not in proj_map:
            ensure_project(meta.get("original_path") or pk)

    # 2. Attach conversations to projects & resolve archived/quarantined status
    conv_states: dict[str, str] = reg.get("conversation_states") or {}
    quarantined_convs: dict[str, dict[str, Any]] = reg.get("quarantined_conversations") or {}
    unassigned_convs: list[str] = []
    seen_uids: set[str] = set()
    for c in convs:
        uid = c["uid"]
        seen_uids.add(uid)
        if uid in quarantined_convs:
            c["status"] = "quarantined"
            c["quarantine_op_id"] = quarantined_convs[uid].get("op_id", "")
        elif conv_states.get(uid) in ("archived", "active"):
            c["status"] = conv_states[uid]
        elif c.get("archived"):
            c["status"] = "archived"
        else:
            c["status"] = "active"

        # Manual override link?
        linked_pk = conv_links.get(uid, "")
        if linked_pk and linked_pk in proj_map:
            pk = linked_pk
        else:
            pk = resolve_project_for_path(c.get("workspace_path", ""))

        c["project_key"] = pk
        if pk and pk in proj_map and proj_map[pk].get("status") != "deleted":
            p = proj_map[pk]
            c["project_id"] = p["id"]
            c["project_label"] = p["display_name"] or p["folder_name"]
            p["conversation_ids"].append(uid)
            p["conversation_count"] += 1
            if c["status"] == "active":
                p["_active_conv_count"] += 1
            h = c["harness"]
            p["harnesses"].add(h)
            p["harness_counts"][h] = p["harness_counts"].get(h, 0) + 1
            if c.get("updated_ts", 0) > p["_conv_last_ts"]:
                p["_conv_last_ts"] = c["updated_ts"]
        else:
            c["project_id"] = ""
            c["project_label"] = "独立对话 / 未关联项目"
            unassigned_convs.append(uid)

    # Append quarantined conversations whose native rows were removed so user can restore them in UI
    for uid, qmeta in quarantined_convs.items():
        if uid in seen_uids or not isinstance(qmeta, dict):
            continue
        convs.append(
            {
                "uid": uid,
                "harness": qmeta.get("harness", "antigravity"),
                "harness_label": qmeta.get("harness_label", "已隔离"),
                "native_id": qmeta.get("native_id", ""),
                "kind": qmeta.get("kind", "agent"),
                "title": qmeta.get("title", uid),
                "preview": qmeta.get("reason", "已安全隔离"),
                "workspace_path": qmeta.get("workspace_path", ""),
                "workspace_key": path_key(qmeta.get("workspace_path", "")),
                "project_id": qmeta.get("project_id", ""),
                "project_label": qmeta.get("project_label", "已隔离"),
                "updated_ts": qmeta.get("updated_ts", 0),
                "updated_at": qmeta.get("updated_at", ""),
                "status": "quarantined",
                "quarantine_op_id": qmeta.get("op_id", ""),
            }
        )

    # Finalize project list (exclude soft-deleted projects)
    projects: list[dict[str, Any]] = []
    for p in proj_map.values():
        if p.get("status") == "deleted":
            continue
        conv_ts = p.pop("_conv_last_ts", 0)
        active_conv_cnt = p.pop("_active_conv_count", 0)
        if (
            not p.get("exists")
            and p.get("status") == "active"
            and p.get("conversation_count", 0) > 0
            and active_conv_cnt == 0
            and reg_projects.get(p["path_key"], {}).get("status") != "active"
        ):
            p["status"] = "archived"
        p["last_activity_ts"] = conv_ts if conv_ts > 0 else p["folder_mtime"]
        p["harnesses"] = sorted(p["harnesses"])
        projects.append(p)

    projects.sort(key=lambda x: (1 if x["pinned"] else 0, x["last_activity_ts"]), reverse=True)

    active_proj_ids = {
        p["id"]
        for p in projects
        if p.get("exists") and p.get("status") not in ("inactive", "archived", "quarantined", "deleted")
    }
    active_conv_total = sum(
        1
        for c in convs
        if c.get("status", "active") == "active" and (not c.get("project_id") or c["project_id"] in active_proj_ids)
    )

    stats = {
        "total_projects": len(projects),
        "active_projects": len(active_proj_ids),
        "named_projects": sum(1 for p in projects if p["display_name"]),
        "multi_harness_projects": sum(1 for p in projects if len(p["harnesses"]) >= 2),
        "total_conversations": len(convs),
        "active_conversations": active_conv_total,
        "by_harness": {
            "antigravity": sum(1 for c in convs if c["harness"] == "antigravity"),
            "codex": sum(1 for c in convs if c["harness"] == "codex"),
            "deepseek": sum(1 for c in convs if c["harness"] == "deepseek"),
            "t3code": sum(1 for c in convs if c["harness"] == "t3code"),
        },
        "unassigned_conversations": len(unassigned_convs),
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    index = {
        "stats": stats,
        "categories": DEFAULT_CATEGORIES,
        "projects": projects,
        "conversations": convs,
    }

    if save_cache:
        target_cache = cache_path or CACHE_PATH
        target_cache.parent.mkdir(parents=True, exist_ok=True)
        with open(target_cache, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False)

    return index


def update_project_metadata(
    path_k: str,
    updates: dict[str, Any],
    sync_to_folder: bool = True,
) -> dict[str, Any]:
    reg = load_registry()
    pk = path_key(path_k)
    cur = reg["projects"].get(pk, {})
    allowed = (
        "display_name",
        "category",
        "collection",
        "tags",
        "summary",
        "notes",
        "status",
        "pinned",
        "auto_named",
        "git_remote_url",
        "git_branch",
        "github_url",
        "gitee_url",
    )
    for k in allowed:
        if k in updates:
            cur[k] = updates[k]
    reg["projects"][pk] = cur
    save_registry(reg)
    if sync_to_folder and os.path.isdir(path_k):
        write_local_project_meta(path_k, cur)
    return cur


def link_conversation_to_project(uid: str, project_path_or_key: str) -> None:
    reg = load_registry()
    if not project_path_or_key:
        reg["conversation_links"].pop(uid, None)
    else:
        reg["conversation_links"][uid] = path_key(project_path_or_key)
    save_registry(reg)
