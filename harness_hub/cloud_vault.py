"""Cloud Vault Indexer & Reader for Server Deployment (`HARNESS_CLOUD_VAULT_DIR`).

Allows Harness Hub running on a Linux server (with no local desktop Harnesses)
to browse all backed-up projects, portable conversations, `.harness/MEMORY.md`
& handoff notes stored in `/root/harness_cloud_sync` (`bundle.zip` archives).
"""

from __future__ import annotations

import json
import os
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

_HARNESS_LABELS = {
    "antigravity": "Antigravity",
    "codex": "Codex",
    "deepseek": "DeepSeek",
    "t3code": "T3 Code",
}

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

_VAULT_LOCK = threading.RLock()
# Per-slug bundle cache: slug -> (mtime_ns, size, parsed_dict)
_BUNDLE_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}


def get_cloud_vault_dir() -> Path | None:
    """Return configured `HARNESS_CLOUD_VAULT_DIR` Path if active & exists, else None."""
    raw = os.environ.get("HARNESS_CLOUD_VAULT_DIR", "").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    return p if p.is_dir() else None


def _parse_vault_uid(uid: str) -> tuple[str, str, str] | None:
    """Parse `vault:<slug>:<harness>:<native_id>` -> `(slug, harness, native_id)`."""
    if not uid or not uid.startswith("vault:"):
        return None
    parts = uid.split(":", 3)
    if len(parts) != 4:
        return None
    _, slug, harness, native_id = parts
    if not slug or not harness or not native_id:
        return None
    return slug, harness, native_id


def _load_bundle_snapshot(vault_dir: Path, slug: str, fallback_meta: dict[str, Any]) -> dict[str, Any]:
    """Read & cache lightweight index data from `<vault_dir>/projects/<slug>/bundle.zip`."""
    zpath = vault_dir / "projects" / slug / "bundle.zip"
    if not zpath.is_file():
        return {"manifest": dict(fallback_meta), "proj_meta": {}, "has_memory": bool(fallback_meta.get("has_memory")), "has_handoff": False, "convs": []}

    st = zpath.stat()
    sig = (int(st.st_mtime_ns), int(st.st_size))
    with _VAULT_LOCK:
        cached = _BUNDLE_CACHE.get(slug)
        if cached and cached[0] == sig[0] and cached[1] == sig[1]:
            return cached[2]

    manifest = dict(fallback_meta)
    proj_meta: dict[str, Any] = {}
    has_memory = bool(fallback_meta.get("has_memory", False))
    has_handoff = False
    convs: list[dict[str, Any]] = []

    try:
        with zipfile.ZipFile(zpath, "r") as zf:
            names = set(zf.namelist())
            if "manifest.json" in names:
                try:
                    manifest = json.loads(zf.read("manifest.json").decode("utf-8", errors="ignore"))
                except Exception:
                    pass
            if "project_meta/project.json" in names:
                try:
                    pm = json.loads(zf.read("project_meta/project.json").decode("utf-8", errors="ignore"))
                    if isinstance(pm, dict):
                        proj_meta = pm
                except Exception:
                    pass
            has_memory = "project_meta/MEMORY.md" in names
            has_handoff = "project_meta/HANDOFF.md" in names

            for name in sorted(names):
                if not name.startswith("portable/") or not name.endswith(".json"):
                    continue
                try:
                    pobj = json.loads(zf.read(name).decode("utf-8", errors="ignore"))
                except Exception:
                    continue
                harness = str(pobj.get("harness") or "").lower()
                native_id = str(pobj.get("native_id") or "")
                if not harness or not native_id:
                    continue
                msgs = pobj.get("messages") or []
                preview = ""
                for m in msgs:
                    txt = str((m or {}).get("text") or "").strip()
                    if txt:
                        preview = " ".join(txt.split())[:140]
                        break
                convs.append(
                    {
                        "uid": f"vault:{slug}:{harness}:{native_id}",
                        "harness": harness,
                        "harness_label": _HARNESS_LABELS.get(harness, harness.title()),
                        "native_id": native_id,
                        "kind": "agent",
                        "title": str(pobj.get("title") or native_id),
                        "preview": preview,
                        "updated_at": str(pobj.get("updated_at") or manifest.get("updated_at") or ""),
                        "updated_ts": float(pobj.get("updated_ts") or 0),
                        "message_count": len(msgs),
                        "step_count": len(msgs),
                        "cloud_vault_entry": name,
                    }
                )
    except Exception:
        pass

    snap = {
        "manifest": manifest,
        "proj_meta": proj_meta,
        "has_memory": has_memory,
        "has_handoff": has_handoff,
        "convs": convs,
        "bundle_mtime": float(st.st_mtime),
    }
    with _VAULT_LOCK:
        _BUNDLE_CACHE[slug] = (sig[0], sig[1], snap)
    return snap


def _iter_vault_slugs(vault_dir: Path) -> list[tuple[str, dict[str, Any]]]:
    idx_file = vault_dir / "index.json"
    by_slug: dict[str, dict[str, Any]] = {}
    if idx_file.is_file():
        try:
            raw = json.loads(idx_file.read_text(encoding="utf-8", errors="ignore"))
            projs = raw.get("projects") or {}
            if isinstance(projs, dict):
                for s, m in projs.items():
                    if isinstance(m, dict):
                        by_slug[str(s)] = m
        except Exception:
            pass

    pdir = vault_dir / "projects"
    if pdir.is_dir():
        for d in sorted(pdir.iterdir()):
            if d.is_dir() and (d / "bundle.zip").is_file() and d.name not in by_slug:
                mfile = d / "manifest.json"
                meta: dict[str, Any] = {}
                if mfile.is_file():
                    try:
                        meta = json.loads(mfile.read_text(encoding="utf-8", errors="ignore"))
                    except Exception:
                        meta = {}
                by_slug[d.name] = meta if isinstance(meta, dict) else {}

    return list(by_slug.items())


def build_cloud_vault_index(vault_dir: Path) -> dict[str, Any]:
    """Build standard Harness Hub `index` object from `/root/harness_cloud_sync`."""
    projects: list[dict[str, Any]] = []
    conversations: list[dict[str, Any]] = []

    for slug, meta in _iter_vault_slugs(vault_dir):
        snap = _load_bundle_snapshot(vault_dir, slug, meta)
        man = snap.get("manifest") or {}
        pm = snap.get("proj_meta") or {}

        proj_id = f"vault_{slug}"
        vpath = f"cloud://{slug}"
        folder_name = str(man.get("folder_name") or pm.get("folder_name") or slug)
        display_name = str(man.get("display_name") or pm.get("display_name") or folder_name)
        root_group = str(man.get("root_group") or pm.get("root_group") or "Project Directory")
        git_url = str(man.get("git_remote_url") or pm.get("git_remote_url") or "")
        git_branch = str(man.get("git_branch") or pm.get("git_branch") or "")
        category = str(man.get("category") or pm.get("category") or "未分类")
        tags = list(man.get("tags") or pm.get("tags") or [])
        summary = str(man.get("summary") or pm.get("summary") or "")
        notes = str(pm.get("notes") or "")

        h_counts = {"antigravity": 0, "codex": 0, "deepseek": 0, "t3code": 0}
        harnesses: set[str] = set()
        conv_ids: list[str] = []
        max_conv_ts = 0.0

        for c in snap.get("convs") or []:
            h = c["harness"]
            cobj = {
                **c,
                "workspace_path": vpath,
                "workspace_key": vpath,
                "project_id": proj_id,
                "project_key": vpath,
                "project_label": display_name,
                "status": "active",
                "cloud_vault_slug": slug,
            }
            conversations.append(cobj)
            conv_ids.append(cobj["uid"])
            harnesses.add(h)
            if h in h_counts:
                h_counts[h] += 1
            if cobj["updated_ts"] > max_conv_ts:
                max_conv_ts = cobj["updated_ts"]

        mtime = float(snap.get("bundle_mtime") or time.time())
        top_items = [
            f"来源主机: {man.get('source_host') or 'unknown'}",
            f"原路径: {man.get('source_path') or ''}",
        ]
        if git_url:
            top_items.append(f"Gitee/Git: {git_url}")

        projects.append(
            {
                "id": proj_id,
                "path": vpath,
                "path_key": vpath,
                "folder_name": folder_name,
                "root_group": root_group,
                "exists": True,
                "display_name": display_name,
                "codex_hint": "",
                "category": category,
                "collection": str(pm.get("collection") or ""),
                "tags": tags,
                "summary": summary,
                "notes": notes,
                "status": "active",
                "quarantine_path": "",
                "quarantine_op_id": "",
                "pinned": bool(pm.get("pinned", False)),
                "auto_named": False,
                "has_memory": bool(snap.get("has_memory")),
                "memory_enabled": bool(snap.get("has_memory")),
                "has_handoff": bool(snap.get("has_handoff")),
                "is_git": bool(git_url),
                "git_remote_url": git_url,
                "git_branch": git_branch,
                "cloud_vault_slug": slug,
                "source_host": str(man.get("source_host") or ""),
                "source_path": str(man.get("source_path") or ""),
                "top_items": top_items,
                "folder_mtime": mtime,
                "last_activity_ts": max_conv_ts if max_conv_ts > 0 else mtime,
                "harnesses": sorted(harnesses),
                "conversation_ids": conv_ids,
                "conversation_count": len(conv_ids),
                "harness_counts": h_counts,
            }
        )

    projects.sort(key=lambda x: (1 if x["pinned"] else 0, x["last_activity_ts"]), reverse=True)
    conversations.sort(key=lambda x: float(x.get("updated_ts") or 0), reverse=True)

    stats = {
        "total_projects": len(projects),
        "named_projects": sum(1 for p in projects if p.get("display_name")),
        "multi_harness_projects": sum(1 for p in projects if len(p.get("harnesses") or []) >= 2),
        "total_conversations": len(conversations),
        "by_harness": {
            "antigravity": sum(1 for c in conversations if c["harness"] == "antigravity"),
            "codex": sum(1 for c in conversations if c["harness"] == "codex"),
            "deepseek": sum(1 for c in conversations if c["harness"] == "deepseek"),
            "t3code": sum(1 for c in conversations if c["harness"] == "t3code"),
        },
        "unassigned_conversations": 0,
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cloud_vault": True,
    }

    return {
        "stats": stats,
        "categories": DEFAULT_CATEGORIES,
        "projects": projects,
        "conversations": conversations,
    }


def read_cloud_vault_messages(vault_dir: Path, uid: str, max_messages: int = 200) -> list[dict[str, Any]]:
    parsed = _parse_vault_uid(uid)
    if not parsed:
        return []
    slug, harness, native_id = parsed
    zpath = vault_dir / "projects" / slug / "bundle.zip"
    if not zpath.is_file():
        return []
    arc = f"portable/{harness}_{native_id}.json"
    try:
        with zipfile.ZipFile(zpath, "r") as zf:
            if arc not in zf.namelist():
                return []
            pobj = json.loads(zf.read(arc).decode("utf-8", errors="ignore"))
            msgs = pobj.get("messages") or []
            if max_messages > 0 and len(msgs) > max_messages:
                return msgs[-max_messages:]
            return msgs
    except Exception:
        return []


def read_cloud_vault_memory(vault_dir: Path, proj: dict[str, Any]) -> dict[str, Any]:
    slug = str(proj.get("cloud_vault_slug") or "")
    zpath = vault_dir / "projects" / slug / "bundle.zip"
    mem_txt = ""
    handoff_txt = ""
    prompt_txt = ""
    if slug and zpath.is_file():
        try:
            with zipfile.ZipFile(zpath, "r") as zf:
                names = set(zf.namelist())
                if "project_meta/MEMORY.md" in names:
                    mem_txt = zf.read("project_meta/MEMORY.md").decode("utf-8", errors="ignore")
                if "project_meta/HANDOFF.md" in names:
                    handoff_txt = zf.read("project_meta/HANDOFF.md").decode("utf-8", errors="ignore")
                if "project_meta/HANDOFF_PROMPT.md" in names:
                    prompt_txt = zf.read("project_meta/HANDOFF_PROMPT.md").decode("utf-8", errors="ignore")
        except Exception:
            pass
    return {
        "project": proj,
        "memory_exists": bool(mem_txt),
        "memory_enabled": bool(mem_txt),
        "memory_content": mem_txt,
        "handoff_exists": bool(handoff_txt),
        "handoff_content": handoff_txt,
        "handoff_prompt_exists": bool(prompt_txt),
        "handoff_prompt_content": prompt_txt,
        "reports": [],
    }


def search_cloud_vault(vault_dir: Path, query: str, limit: int = 80) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    if not q:
        return []
    hits: list[dict[str, Any]] = []
    for slug, meta in _iter_vault_slugs(vault_dir):
        zpath = vault_dir / "projects" / slug / "bundle.zip"
        if not zpath.is_file():
            continue
        snap = _load_bundle_snapshot(vault_dir, slug, meta)
        man = snap.get("manifest") or {}
        display_name = str(man.get("display_name") or man.get("folder_name") or slug)
        proj_id = f"vault_{slug}"
        vpath = f"cloud://{slug}"
        try:
            with zipfile.ZipFile(zpath, "r") as zf:
                for c in snap.get("convs") or []:
                    if len(hits) >= limit:
                        return hits
                    title = c.get("title") or ""
                    arc = c.get("cloud_vault_entry") or ""
                    snippet = ""
                    matched = q in title.lower()
                    if arc and arc in zf.namelist():
                        try:
                            pobj = json.loads(zf.read(arc).decode("utf-8", errors="ignore"))
                            for m in pobj.get("messages") or []:
                                txt = str((m or {}).get("text") or "")
                                pos = txt.lower().find(q)
                                if pos >= 0:
                                    matched = True
                                    start = max(0, pos - 40)
                                    snippet = " ".join(txt[start : pos + 120].split())
                                    break
                        except Exception:
                            pass
                    if matched:
                        hits.append(
                            {
                                "uid": c["uid"],
                                "harness": c["harness"],
                                "harness_label": c["harness_label"],
                                "title": title,
                                "snippet": snippet or c.get("preview") or title,
                                "updated_at": c.get("updated_at", ""),
                                "updated_ts": c.get("updated_ts", 0),
                                "project_id": proj_id,
                                "project_label": display_name,
                                "workspace_path": vpath,
                            }
                        )
        except Exception:
            continue
    return hits
