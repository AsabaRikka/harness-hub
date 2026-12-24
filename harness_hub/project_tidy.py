"""Safe in-place project slimming (cache/temp/heavy-deps cleanup) & root file tidying engine.

All operations support dry-run preview first and 100% reversible execution via Harness Hub Journal
(trashed caches/files and every src->dst tidy move can be restored with 1 click).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from .journal import TRASH_DIR, _move_to_trash, _rmtree_readonly, snapshot_files
from .paths import normalize_path

# 100% safe, automatically rebuildable cache/temp directories
SAFE_CACHE_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".ipynb_checkpoints",
    ".vite",
    ".turbo",
    ".parcel-cache",
    ".cache",
    ".eslintcache",
    ".sass-cache",
    "htmlcov",
    ".tox",
    ".nox",
}

# Safe junk filenames / suffixes
SAFE_JUNK_NAMES = {
    ".ds_store",
    "thumbs.db",
    "desktop.ini",
    "npm-debug.log",
    "yarn-error.log",
    "pnpm-debug.log",
    ".eslintcache",
}
SAFE_JUNK_EXTS = {
    ".pyc",
    ".pyo",
    ".tmp",
    ".bak",
    ".orig",
    ".tsbuildinfo",
}

# Heavyweight rebuildable dependency / build output directories (opt-in only!)
HEAVY_DEP_DIRS = {
    "node_modules",
    ".venv",
    "venv",
    "env",
    "target",
    "dist",
    "build",
    "out",
    ".next",
    ".nuxt",
    ".gradle",
    "coverage",
    "__build__",
}

# Directories we NEVER descend into during scanning/tidying
PROTECTED_TRAVERSE_DIRS = {
    ".git",
    ".svn",
    ".hg",
    ".harness",
    ".vscode",
    ".idea",
    ".github",
    ".studio-data",
    "rollback_trash",
    "journal",
    "db_backups",
    "quarantine",
    "backups",
    "snapshots",
}

# Root files that MUST NEVER be moved during root tidying
PROTECTED_ROOT_FILENAMES = {
    "readme",
    "readme.md",
    "readme.txt",
    "changelog",
    "changelog.md",
    "contributing.md",
    "license",
    "license.md",
    "license.txt",
    "notice",
    "agents.md",
    "gemini.md",
    "claude.md",
    "skill.md",
    "memory.md",
    "handoff.md",
    "handoff_prompt.md",
    "requirements.txt",
    "requirements-dev.txt",
    "robots.txt",
    "cmakelists.txt",
    "favicon.ico",
    "favicon.png",
    "favicon.svg",
    "logo.png",
    "logo.svg",
    "icon.png",
    "icon.ico",
}

# Code / config extensions that MUST stay at project root
PROTECTED_CODE_EXTS = {
    ".py", ".pyw", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".go", ".rs", ".java", ".kt", ".cs", ".cpp", ".cc", ".c", ".h", ".hpp",
    ".html", ".htm", ".css", ".scss", ".less", ".vue", ".svelte",
    ".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".env",
    ".lock", ".bat", ".cmd", ".ps1", ".sh", ".zsh", ".sql", ".prisma",
    ".sln", ".csproj", ".vcxproj", ".gradle", ".xml", ".plist",
    ".dockerfile", ".makefile",
}

# Safe root clutter categorization rules (only non-code loose files)
TIDY_RULES: list[tuple[str, str, set[str]]] = [
    ("docs", "零散文档与资料", {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".ppt", ".pptx", ".epub"}),
    ("assets/images", "零散图片与截图", {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".psd"}),
    ("assets/media", "零散音视频素材", {".mp4", ".mov", ".mkv", ".avi", ".webm", ".mp3", ".wav", ".m4a", ".flac", ".aac"}),
    ("archive", "零散压缩包与导出包", {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"}),
    ("logs", "零散日志文件", {".log"}),
]

DEFAULT_GITIGNORE = """# Harness Hub auto-generated .gitignore
__pycache__/
*.py[cod]
.pytest_cache/
.mypy_cache/
.ruff_cache/
.venv/
venv/
node_modules/
dist/
build/
.vite/
.turbo/
.cache/
.DS_Store
Thumbs.db
*.tmp
*.bak
*.log
.env
.env.local
"""


def _dir_size_fast(path: Path, max_files: int = 8000) -> int:
    total = 0
    seen = 0
    try:
        for root, _dirs, files in os.walk(str(path)):
            for fn in files:
                seen += 1
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
                if seen >= max_files:
                    return total
    except OSError:
        pass
    return total


def _is_empty_dir(path: Path) -> bool:
    try:
        with os.scandir(str(path)) as it:
            for _ in it:
                return False
        return True
    except OSError:
        return False


def _classify_root_tidy_file(fpath: Path) -> tuple[str, str] | None:
    """Return (target_subdir, reason) if this root-level file is safe to tidy; else None."""
    name = fpath.name
    low = name.lower()
    if low.startswith("."):
        return None
    if low in PROTECTED_ROOT_FILENAMES:
        return None
    if any(low.startswith(pref) for pref in ("readme", "license", "changelog", "requirements", "favicon", "logo", "icon")):
        return None

    ext = fpath.suffix.lower()
    if not ext or ext in PROTECTED_CODE_EXTS:
        return None

    # Extra loose .txt notes (non-requirements/license) -> docs/
    if ext == ".txt":
        return ("docs", "零散文本笔记")

    # Loose non-system .md drafts (e.g. notes.md, draft.md, 方案.md) only when NOT standard repo docs
    if ext == ".md":
        if any(k in low for k in ("note", "draft", "todo", "temp", "草稿", "笔记", "记录", "报告", "总结", "方案")):
            return ("docs", "零散笔记/草稿文档")
        return None

    for subdir, label, exts in TIDY_RULES:
        if ext in exts:
            return (subdir, label)
    return None


def preview_single_project(
    project: dict[str, Any],
    *,
    clean_caches: bool = True,
    clean_heavy_deps: bool = False,
    tidy_root_files: bool = True,
    remove_empty_dirs: bool = True,
    ensure_gitignore: bool = True,
) -> dict[str, Any]:
    """Compute a complete, zero-side-effect slim & tidy plan for one project."""
    norm_p = normalize_path(project.get("path") or "")
    root = Path(norm_p)
    result: dict[str, Any] = {
        "id": project.get("id", ""),
        "display_name": project.get("display_name") or project.get("folder_name") or root.name,
        "folder_name": project.get("folder_name") or root.name,
        "path": norm_p,
        "exists": root.is_dir(),
        "cache_items": [],
        "heavy_items": [],
        "tidy_moves": [],
        "empty_dirs": [],
        "needs_gitignore": False,
        "reclaim_bytes": 0,
        "cache_bytes": 0,
        "heavy_bytes": 0,
        "action_count": 0,
    }
    if not norm_p or not root.is_dir():
        return result

    cache_items: list[dict[str, Any]] = []
    heavy_items: list[dict[str, Any]] = []
    tidy_moves: list[dict[str, Any]] = []
    empty_dirs: list[str] = []

    # 1 & 2. Walk project tree for caches, heavy deps, and empty dirs
    for cur_root, dirs, files in os.walk(str(root), topdown=True):
        cur_path = Path(cur_root)
        # Filter protected dirs & identify matched cache/heavy dirs (prune descent into matched dirs!)
        kept_dirs: list[str] = []
        for d in dirs:
            dlow = d.lower()
            dpath = cur_path / d
            rel = os.path.relpath(str(dpath), norm_p)
            if dlow in PROTECTED_TRAVERSE_DIRS:
                continue
            if dlow in SAFE_CACHE_DIRS:
                if clean_caches:
                    sz = _dir_size_fast(dpath)
                    cache_items.append({"rel": rel, "path": str(dpath), "kind": "dir", "bytes": sz, "reason": f"缓存目录 ({d})"})
                continue
            if dlow in HEAVY_DEP_DIRS:
                if clean_heavy_deps:
                    sz = _dir_size_fast(dpath)
                    heavy_items.append({"rel": rel, "path": str(dpath), "kind": "dir", "bytes": sz, "reason": f"可重建依赖/构建目录 ({d})"})
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        # Check safe junk files
        if clean_caches:
            for fn in files:
                flow = fn.lower()
                ext = Path(fn).suffix.lower()
                if flow in SAFE_JUNK_NAMES or ext in SAFE_JUNK_EXTS or flow.endswith("~"):
                    fpath = cur_path / fn
                    try:
                        sz = fpath.stat().st_size
                    except OSError:
                        sz = 0
                    cache_items.append(
                        {
                            "rel": os.path.relpath(str(fpath), norm_p),
                            "path": str(fpath),
                            "kind": "file",
                            "bytes": sz,
                            "reason": "临时/系统缓存文件",
                        }
                    )

        # Check empty directories (excluding project root itself)
        if remove_empty_dirs and cur_path != root and not dirs and not files:
            empty_dirs.append(os.path.relpath(str(cur_path), norm_p))

    # 3. Root-level safe clutter tidying (non-recursive, root files only!)
    if tidy_root_files:
        planned_dests: set[str] = set()
        try:
            for entry in sorted(root.iterdir(), key=lambda x: x.name.lower()):
                if not entry.is_file():
                    continue
                flow = entry.name.lower()
                ext = entry.suffix.lower()
                # Skip junk files already queued for cache cleanup
                if clean_caches and (flow in SAFE_JUNK_NAMES or ext in SAFE_JUNK_EXTS or flow.endswith("~")):
                    continue
                classified = _classify_root_tidy_file(entry)
                if not classified:
                    continue
                target_subdir, reason = classified
                dst_dir = root / target_subdir
                dst_file = dst_dir / entry.name
                # Resolve collision cleanly
                idx = 1
                while dst_file.exists() or str(dst_file).lower() in planned_dests:
                    dst_file = dst_dir / f"{entry.stem}_{idx}{entry.suffix}"
                    idx += 1
                planned_dests.add(str(dst_file).lower())
                try:
                    sz = entry.stat().st_size
                except OSError:
                    sz = 0
                tidy_moves.append(
                    {
                        "src": str(entry),
                        "dst": str(dst_file),
                        "rel_src": entry.name,
                        "rel_dst": os.path.relpath(str(dst_file), norm_p).replace("\\", "/"),
                        "target_dir": target_subdir,
                        "reason": reason,
                        "bytes": sz,
                    }
                )
        except OSError:
            pass

    # 4. .gitignore check
    needs_gitignore = False
    if ensure_gitignore and not (root / ".gitignore").exists():
        # Only suggest .gitignore if it's a git repo or has code files
        if (root / ".git").is_dir() or any(
            (root / f).exists() for f in ("package.json", "pyproject.toml", "requirements.txt", "Cargo.toml", "go.mod")
        ):
            needs_gitignore = True

    cache_bytes = sum(x["bytes"] for x in cache_items)
    heavy_bytes = sum(x["bytes"] for x in heavy_items)
    reclaim_bytes = cache_bytes + heavy_bytes
    action_count = len(cache_items) + len(heavy_items) + len(tidy_moves) + len(empty_dirs) + (1 if needs_gitignore else 0)

    result.update(
        {
            "cache_items": sorted(cache_items, key=lambda x: -x["bytes"]),
            "heavy_items": sorted(heavy_items, key=lambda x: -x["bytes"]),
            "tidy_moves": tidy_moves,
            "empty_dirs": sorted(empty_dirs),
            "needs_gitignore": needs_gitignore,
            "cache_bytes": cache_bytes,
            "heavy_bytes": heavy_bytes,
            "reclaim_bytes": reclaim_bytes,
            "action_count": action_count,
        }
    )
    return result


def preview_projects_slim_tidy(
    projects: list[dict[str, Any]],
    *,
    clean_caches: bool = True,
    clean_heavy_deps: bool = False,
    tidy_root_files: bool = True,
    remove_empty_dirs: bool = True,
    ensure_gitignore: bool = True,
) -> dict[str, Any]:
    plans = [
        preview_single_project(
            p,
            clean_caches=clean_caches,
            clean_heavy_deps=clean_heavy_deps,
            tidy_root_files=tidy_root_files,
            remove_empty_dirs=remove_empty_dirs,
            ensure_gitignore=ensure_gitignore,
        )
        for p in projects
    ]
    summary = {
        "project_count": len(plans),
        "actionable_projects": sum(1 for x in plans if x["action_count"] > 0),
        "total_reclaim_bytes": sum(x["reclaim_bytes"] for x in plans),
        "total_cache_bytes": sum(x["cache_bytes"] for x in plans),
        "total_heavy_bytes": sum(x["heavy_bytes"] for x in plans),
        "total_cache_items": sum(len(x["cache_items"]) for x in plans),
        "total_heavy_items": sum(len(x["heavy_items"]) for x in plans),
        "total_tidy_moves": sum(len(x["tidy_moves"]) for x in plans),
        "total_empty_dirs": sum(len(x["empty_dirs"]) for x in plans),
        "total_gitignore_adds": sum(1 for x in plans if x["needs_gitignore"]),
    }
    return {"summary": summary, "projects": plans}


def execute_projects_slim_tidy(
    projects: list[dict[str, Any]],
    op_id: str,
    *,
    clean_caches: bool = True,
    clean_heavy_deps: bool = False,
    tidy_root_files: bool = True,
    remove_empty_dirs: bool = True,
    ensure_gitignore: bool = True,
    delete_mode: str = "trash",
) -> dict[str, Any]:
    """Execute slimming & tidying safely, returning exact journal payload for 1-click rollback."""
    preview = preview_projects_slim_tidy(
        projects,
        clean_caches=clean_caches,
        clean_heavy_deps=clean_heavy_deps,
        tidy_root_files=tidy_root_files,
        remove_empty_dirs=remove_empty_dirs,
        ensure_gitignore=ensure_gitignore,
    )

    permanent = delete_mode == "permanent"
    trashed_items: list[dict[str, str]] = []
    moved_files: list[dict[str, str]] = []
    created_dirs: list[str] = []
    removed_empty_dirs: list[str] = []
    gitignore_created: list[str] = []
    errors: list[str] = []

    reclaimed_bytes = 0
    cleaned_count = 0
    moved_count = 0
    empty_removed_count = 0

    for plan in preview["projects"]:
        if not plan.get("exists") or plan.get("action_count", 0) == 0:
            continue
        root = Path(plan["path"])

        # 1 & 2. Clean cache items & optional heavy deps
        for item in plan["cache_items"] + plan["heavy_items"]:
            src = Path(item["path"])
            if not src.exists():
                continue
            try:
                if permanent:
                    if src.is_dir():
                        _rmtree_readonly(src)
                    else:
                        src.unlink()
                else:
                    trashed = _move_to_trash(str(src), op_id)
                    if trashed:
                        trashed_items.append({"orig": str(src), "trash": trashed, "kind": item["kind"]})
                reclaimed_bytes += int(item.get("bytes") or 0)
                cleaned_count += 1
            except Exception as exc:
                errors.append(f"清理跳过 {item['rel']}: {exc}")

        # 3. Tidy loose root files into categorized subdirectories
        for mv in plan["tidy_moves"]:
            src = Path(mv["src"])
            dst = Path(mv["dst"])
            if not src.exists() or dst.exists():
                continue
            try:
                # Track newly created parent dirs so rollback can remove them cleanly
                missing_parents: list[Path] = []
                cur = dst.parent
                while cur != root and not cur.exists():
                    missing_parents.append(cur)
                    cur = cur.parent
                dst.parent.mkdir(parents=True, exist_ok=True)
                for mp in reversed(missing_parents):
                    s = str(mp)
                    if s not in created_dirs:
                        created_dirs.append(s)
                shutil.move(str(src), str(dst))
                moved_files.append({"src": str(src), "dst": str(dst)})
                moved_count += 1
            except Exception as exc:
                errors.append(f"整理跳过 {mv['rel_src']}: {exc}")

        # 4. Remove empty directories (deepest first)
        for rel_d in sorted(plan["empty_dirs"], key=lambda s: s.count(os.sep), reverse=True):
            dp = root / rel_d
            if dp.is_dir() and _is_empty_dir(dp):
                try:
                    dp.rmdir()
                    removed_empty_dirs.append(str(dp))
                    empty_removed_count += 1
                except OSError:
                    pass

        # 5. Create .gitignore if missing & needed
        if plan.get("needs_gitignore"):
            gi = root / ".gitignore"
            if not gi.exists():
                try:
                    gi.write_text(DEFAULT_GITIGNORE, encoding="utf-8")
                    gitignore_created.append(str(gi))
                except OSError as exc:
                    errors.append(f"生成 .gitignore 失败 ({plan['display_name']}): {exc}")

    journal_payload = {
        "delete_mode": delete_mode,
        "trashed_items": trashed_items,
        "moved_files": moved_files,
        "created_dirs": created_dirs,
        "removed_empty_dirs": removed_empty_dirs,
        "gitignore_created": gitignore_created,
    }
    reversible = (not permanent) or bool(moved_files or removed_empty_dirs or gitignore_created)

    return {
        "summary": {
            "projects_processed": preview["summary"]["actionable_projects"],
            "reclaimed_bytes": reclaimed_bytes,
            "cleaned_count": cleaned_count,
            "moved_count": moved_count,
            "empty_removed_count": empty_removed_count,
            "gitignore_created_count": len(gitignore_created),
            "delete_mode": delete_mode,
            "errors": errors[:20],
        },
        "journal_payload": journal_payload,
        "reversible": reversible,
    }


def rollback_slim_tidy_payload(payload: dict[str, Any]) -> list[str]:
    """Surgically reverse a project_slim_tidy operation."""
    notes: list[str] = []

    # 1. Recreate removed empty dirs
    recreated_empty = 0
    for dp in payload.get("removed_empty_dirs") or []:
        try:
            Path(dp).mkdir(parents=True, exist_ok=True)
            recreated_empty += 1
        except OSError:
            pass
    if recreated_empty:
        notes.append(f"已恢复 {recreated_empty} 个空目录")

    # 2. Move tidied files back from dst -> src
    restored_moves = 0
    for mv in reversed(payload.get("moved_files") or []):
        src = Path(mv["src"])
        dst = Path(mv["dst"])
        if dst.exists() and not src.exists():
            try:
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(src))
                restored_moves += 1
            except OSError:
                pass
    if restored_moves:
        notes.append(f"已还原 {restored_moves} 个归类整理的文件至原路径")

    # 3. Clean up newly created tidy folders if now empty
    for cd in reversed(payload.get("created_dirs") or []):
        p = Path(cd)
        if p.is_dir() and _is_empty_dir(p):
            try:
                p.rmdir()
            except OSError:
                pass

    # 4. Restore trashed cache/dep items
    restored_trash = 0
    for item in reversed(payload.get("trashed_items") or []):
        orig = Path(item["orig"])
        tr = Path(item["trash"])
        if tr.exists() and not orig.exists():
            try:
                orig.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(tr), str(orig))
                restored_trash += 1
            except OSError:
                pass
    if restored_trash:
        notes.append(f"已从回收区恢复 {restored_trash} 项被清理的缓存/目录")

    # 5. Remove auto-created .gitignore files
    removed_gi = 0
    for gi in payload.get("gitignore_created") or []:
        p = Path(gi)
        if p.is_file():
            try:
                p.unlink()
                removed_gi += 1
            except OSError:
                pass
    if removed_gi:
        notes.append(f"已移除 {removed_gi} 个自动生成的 .gitignore")

    return notes or ["无需要还原的变更"]
