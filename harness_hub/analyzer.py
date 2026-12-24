"""Smart project auto-naming, categorization, and fast disk/bloat analysis."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .paths import normalize_path

GENERIC_FOLDER_RE = re.compile(r"^project\s*\d+$", re.I)
PARENS_HINT_RE = re.compile(r"^project\s*\d+\s*[（(]([^）)]+)[）)]$", re.I)

CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("文案与脚本", ["文案", "口播", "脚本", "剧本", "小说", "短剧", "爆量", "率土", "违禁词", "广告", "剧情", "大纲", "分镜", "copy", "script", "novel"]),
    ("视频与AE/剪映", ["ae", "after effects", "剪映", "jianying", "blender", "seedance", "视频", "拉片", "配音", "voice", "hypit", "video", "ffmpeg", "守桥", "买量"]),
    ("图像与ComfyUI", ["comfyui", "白膜", "生图", "出图", "九宫格", "lora", "flux", "sd", "image", "绘图", "画板", "海报", "midjourney", "qwen image"]),
    ("自动化与爬虫", ["playwright", "爬虫", "抓取", "扒取", "escrcpy", "自动", "selenium", "飞书", "lark", "bot", "微信", "公众号", "定时", "scrape"]),
    ("AI工具与开发", ["skill", "mcp", "harness", "plugin", "前端", "工具", "dashboard", "web", "app", "api", "react", "vite", "python", "cli", "codex", "antigravity", "cherry", "安装", "install", "打包"]),
    ("配置与研究", ["clash", "代理", "网络", "配置", "分析", "报告", "调研", "研究", "排查", "优化", "阵容", "游戏"]),
]

TAG_KEYWORDS: dict[str, list[str]] = {
    "AE": ["ae", "after effects", ".aep", "ae-mcp"],
    "Blender": ["blender", ".blend"],
    "剪映": ["剪映", "jianying"],
    "ComfyUI": ["comfyui", "workflow"],
    "Seedance": ["seedance"],
    "口播文案": ["口播", "文案", "爆量", "违禁词"],
    "剧本分镜": ["剧本", "分镜", "短剧", "小说", "大纲"],
    "前端/Web": ["前端", "html", "react", "vite", "index.html", "web"],
    "Python": [".py", "python", "pyproject.toml"],
    "Node.js": ["package.json", "node", "npm"],
    "Playwright": ["playwright", "扒取", "爬虫"],
    "Skill/MCP": ["skill", "mcp", "plugin"],
    "视频": ["视频", "ffmpeg", "拉片", "hypit", "voice"],
}


def _read_readme_title(folder_path: str) -> str:
    for name in ("README.md", "readme.md", "README.txt", "package.json"):
        p = Path(folder_path) / name
        if not p.exists() or not p.is_file():
            continue
        try:
            if name == "package.json":
                obj = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
                val = obj.get("description") or obj.get("name") or ""
                if val and not GENERIC_FOLDER_RE.match(val):
                    return str(val).strip()[:60]
            else:
                for line in p.read_text(encoding="utf-8", errors="ignore").splitlines()[:25]:
                    line = line.strip().lstrip("#").strip()
                    if not line:
                        continue
                    if line.startswith(("![", "<", "[!", "---", "```", "&nbsp;", "|")):
                        continue
                    cleaned = re.sub(r"&[a-zA-Z0-9#]+;", " ", line).strip()
                    cleaned = re.sub(r"<[^>]+>", "", cleaned).strip()
                    if len(cleaned) >= 3:
                        return cleaned[:50]
        except Exception:
            continue
    return ""


def _clean_conv_title_for_name(title: str) -> str:
    if not title:
        return ""
    t = title.strip()
    # Skip URLs, activation phrases, or trivial greetings
    if t.lower() in (
        "你好", "hello", "hi", "test", "测试", "冷咖啡", "未命名对话",
        "iced coffee recipe", "cold coffee", "new chat", "new conversation",
    ):
        return ""
    # Strip leading markdown links [url](url)
    t = re.sub(r"\[https?://[^\]]+\]\(https?://[^)]+\)", "", t).strip()
    t = re.sub(r"https?://\S+", "", t).strip()
    t = re.sub(r"^[：:，,。.\-\s]+", "", t)
    # Take first meaningful clause
    parts = re.split(r"[。！？\n\r]+", t)
    for p in parts:
        p = p.strip()
        if len(p) >= 4:
            # Remove filler prefixes
            p = re.sub(r"^(请帮我|帮我|我想做一个|我想做|我现在有一个问题|这个是|能不能|需要)\s*", "", p)
            if len(p) >= 3:
                return p[:44]
    return t[:44]


def infer_project_suggestion(
    project: dict[str, Any],
    project_convs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Suggest virtual display_name, category, tags, and summary for a project."""
    folder = project.get("folder_name", "")
    codex_hint = project.get("codex_hint", "")
    path = project.get("path", "")
    top_items = project.get("top_items", [])

    # Build corpus for classification
    conv_titles = [c.get("title", "") for c in project_convs[:10]]
    readme_title = _read_readme_title(path) if project.get("exists") else ""
    corpus = " ".join([folder, codex_hint, readme_title] + conv_titles + top_items).lower()

    # 1. Display name priority:
    # (a) Existing parenthetical suffix in folder name, e.g. project 41（文案撰写）
    suggested_name = ""
    m = PARENS_HINT_RE.match(folder)
    if m:
        suggested_name = m.group(1).strip()
    # (b) Codex project name if non-generic
    elif codex_hint and not GENERIC_FOLDER_RE.match(codex_hint):
        suggested_name = codex_hint.strip()
    # (c) Non-generic folder name itself
    elif folder and not GENERIC_FOLDER_RE.match(folder):
        suggested_name = folder.strip()
    # (d) Best conversation title
    if not suggested_name:
        for ct in conv_titles:
            cleaned = _clean_conv_title_for_name(ct)
            if cleaned:
                suggested_name = cleaned
                break
    # (e) README / package.json title
    if not suggested_name and readme_title:
        suggested_name = readme_title[:32]
    # (f) Fallback
    if not suggested_name:
        if not top_items and not project_convs:
            suggested_name = f"{folder}（空目录）"
        else:
            suggested_name = folder

    # 2. Category scoring
    best_cat = "未分类"
    best_score = 0
    for cat, kws in CATEGORY_RULES:
        score = sum(1 for kw in kws if kw in corpus)
        if score > best_score:
            best_score = score
            best_cat = cat

    if best_cat == "未分类" and not top_items and not project_convs:
        best_cat = "临时/归档"

    # 3. Tags
    tags: list[str] = []
    for tag, kws in TAG_KEYWORDS.items():
        if any(kw in corpus for kw in kws):
            tags.append(tag)
        if len(tags) >= 5:
            break

    # 4. One-line summary
    summary_parts: list[str] = []
    if conv_titles:
        clean_titles = []
        for t in conv_titles[:3]:
            c = _clean_conv_title_for_name(t)
            if c and c not in clean_titles:
                clean_titles.append(c)
        if clean_titles:
            summary_parts.append("相关对话: " + " / ".join(clean_titles[:2]))
    if readme_title and readme_title not in suggested_name:
        summary_parts.append(readme_title[:50])
    if not summary_parts:
        if top_items:
            summary_parts.append("文件: " + ", ".join(top_items[:5]))
        else:
            summary_parts.append("空文件夹或尚未生成主要文件")

    status = "temp" if (not top_items and not project_convs) else "active"

    return {
        "display_name": suggested_name,
        "category": best_cat,
        "tags": tags,
        "summary": " | ".join(summary_parts)[:140],
        "status": status,
    }


def is_excluded_file(
    rel_path: str,
    file_size: int,
    exclude_dirs_lower: set[str],
    exclude_exts_lower: set[str],
    max_file_bytes: int,
) -> tuple[bool, str]:
    """Check whether a file should be excluded from slim export/backup."""
    parts = Path(rel_path).parts
    for part in parts[:-1]:
        if part.lower() in exclude_dirs_lower:
            return True, f"excluded_dir:{part}"
    ext = Path(rel_path).suffix.lower()
    if ext and ext in exclude_exts_lower:
        return True, f"excluded_ext:{ext}"
    if max_file_bytes > 0 and file_size > max_file_bytes:
        return True, f"oversize:>{max_file_bytes // (1024 * 1024)}MB"
    return False, ""


def _quick_dir_size(path: str, max_files: int = 8000) -> tuple[int, int, bool]:
    """Quickly sum size of a directory with a safety file cap so huge node_modules never hangs."""
    total = 0
    count = 0
    capped = False
    stack = [path]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                            count += 1
                            if count >= max_files:
                                capped = True
                                return total, count, capped
                    except OSError:
                        continue
        except OSError:
            continue
    return total, count, capped


def analyze_project_storage(
    folder_path: str,
    backup_cfg: dict[str, Any],
) -> dict[str, Any]:
    """Analyze a project folder into slim exportable size vs excluded bloat (fast & safe)."""
    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        return {
            "exists": False,
            "slim_bytes": 0,
            "slim_files": 0,
            "bloat_bytes": 0,
            "bloat_capped": False,
            "total_bytes": 0,
            "bloat_items": [],
        }

    exclude_dirs_lower = {d.lower() for d in backup_cfg.get("exclude_dirs", [])}
    exclude_exts_lower = {e.lower() for e in backup_cfg.get("exclude_exts", [])}
    max_file_bytes = int(backup_cfg.get("max_file_mb", 15)) * 1024 * 1024

    slim_bytes = 0
    slim_files = 0
    bloat_bytes = 0
    bloat_capped = False
    bloat_items: list[dict[str, Any]] = []

    stack = [norm_p]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        rel = os.path.relpath(entry.path, norm_p)
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() in exclude_dirs_lower:
                                sz, cnt, capped = _quick_dir_size(entry.path)
                                bloat_bytes += sz
                                if capped:
                                    bloat_capped = True
                                bloat_items.append(
                                    {
                                        "path": rel + "/",
                                        "bytes": sz,
                                        "reason": f"依赖/缓存目录 ({cnt}{'+' if capped else ''} 文件)",
                                        "capped": capped,
                                    }
                                )
                            else:
                                stack.append(entry.path)
                        else:
                            sz = entry.stat(follow_symlinks=False).st_size
                            excluded, reason = is_excluded_file(
                                rel, sz, exclude_dirs_lower, exclude_exts_lower, max_file_bytes
                            )
                            if excluded:
                                bloat_bytes += sz
                                if sz >= 1024 * 1024:  # track notable files >= 1MB
                                    bloat_items.append(
                                        {
                                            "path": rel,
                                            "bytes": sz,
                                            "reason": reason,
                                            "capped": False,
                                        }
                                    )
                            else:
                                slim_bytes += sz
                                slim_files += 1
                    except OSError:
                        continue
        except OSError:
            continue

    bloat_items.sort(key=lambda x: x["bytes"], reverse=True)
    return {
        "exists": True,
        "slim_bytes": slim_bytes,
        "slim_files": slim_files,
        "bloat_bytes": bloat_bytes,
        "bloat_capped": bloat_capped,
        "total_bytes": slim_bytes + bloat_bytes,
        "bloat_items": bloat_items[:15],
    }
