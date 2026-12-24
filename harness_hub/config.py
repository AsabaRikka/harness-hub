"""Configuration management for Harness Hub."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .paths import normalize_path

HUB_ROOT = Path(__file__).resolve().parent.parent
_env_data_dir = os.environ.get("HARNESS_HUB_DATA_DIR", "").strip()
DATA_DIR = Path(_env_data_dir).expanduser() if _env_data_dir else (HUB_ROOT / "data")
CONFIG_PATH = DATA_DIR / "config.json"
REGISTRY_PATH = DATA_DIR / "registry.json"
CACHE_PATH = DATA_DIR / "index_cache.json"

DEFAULT_EXCLUDE_DIRS = [
    "node_modules",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".svelte-kit",
    "target",
    "out",
    "coverage",
    ".cache",
    "cache",
    "Cache",
    "GPUCache",
    "Code Cache",
    "tmp",
    "temp",
    ".tmp",
    "logs",
    ".tox",
    ".eggs",
    "site-packages",
    "Lib",
    "Models",
    "models",
    "checkpoints",
    "weights",
]

DEFAULT_EXCLUDE_EXTS = [
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".webm",
    ".wav",
    ".flac",
    ".mp3",
    ".psd",
    ".aep",
    ".prproj",
    ".blend1",
    ".ckpt",
    ".safetensors",
    ".pt",
    ".pth",
    ".onnx",
    ".gguf",
    ".bin",
    ".iso",
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".gz",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".msi",
    ".whl",
    ".pyc",
    ".pyo",
    ".sqlite-wal",
    ".sqlite-shm",
    ".log",
]


def detect_default_config() -> dict[str, Any]:
    home = Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))

    unified_roots: list[str] = []
    if os.name == "nt":
        for drive in ("E", "D", "C", "F", "G", "H"):
            for sub in ("Project Directory", "Working Directory"):
                p = f"{drive}:\\Harness\\{sub}"
                if os.path.isdir(p):
                    unified_roots.append(normalize_path(p))
        if not unified_roots:
            for code in range(ord("C"), ord("Z") + 1):
                drive = chr(code)
                if drive in ("E", "D", "C", "F", "G", "H"):
                    continue
                for sub in ("Project Directory", "Working Directory"):
                    p = f"{drive}:\\Harness\\{sub}"
                    if os.path.isdir(p):
                        unified_roots.append(normalize_path(p))
    else:
        for base in (home / "Harness", Path("/Harness")):
            for sub in ("Project Directory", "Working Directory"):
                p = base / sub
                if p.is_dir():
                    unified_roots.append(normalize_path(str(p)))

    if unified_roots:
        roots = unified_roots
    else:
        candidate_roots = [
            r"E:\Project Directory",
            r"E:\Working Directory",
            r"D:\Project Directory",
            r"D:\Working Directory",
            r"E:\cherry project",
            r"E:\codex project",
        ]
        roots = [normalize_path(p) for p in candidate_roots if os.path.isdir(p)]

    return {
        "version": 1,
        "workspace_roots": roots,
        "harnesses": {
            "antigravity": {
                "enabled": True,
                "data_dir": normalize_path(str(home / ".gemini" / "antigravity")),
                "summaries_db": normalize_path(str(home / ".gemini" / "antigravity" / "conversation_summaries.db")),
                "brain_dir": normalize_path(str(home / ".gemini" / "antigravity" / "brain")),
                "skills_dir": normalize_path(str(home / ".gemini" / "config" / "skills")),
            },
            "codex": {
                "enabled": True,
                "data_dir": normalize_path(str(home / ".codex")),
                "state_db": normalize_path(str(home / ".codex" / "state_5.sqlite")),
                "sessions_dir": normalize_path(str(home / ".codex" / "sessions")),
                "skills_dir": normalize_path(str(home / ".agents" / "skills")),
            },
            "deepseek": {
                "enabled": True,
                "data_dir": normalize_path(str(home / ".dsh")),
                "sessions_dir": normalize_path(str(home / ".dsh" / "sessions")),
                "skills_dir": normalize_path(str(home / ".dsh" / "skills")),
                "cordis_patch": normalize_path(str(home / ".dsh" / "cordis.patch.yml")),
            },
            "t3code": {
                "enabled": True,
                "data_dir": normalize_path(str(home / ".t3")),
                "state_db": normalize_path(str(home / ".t3" / "userdata" / "statev2.sqlite")),
                "attachments_dir": normalize_path(str(home / ".t3" / "userdata" / "attachments")),
                "skills_dir": "",
            },
        },
        "backup": {
            "exclude_dirs": list(DEFAULT_EXCLUDE_DIRS),
            "exclude_exts": list(DEFAULT_EXCLUDE_EXTS),
            "max_file_mb": 15,
            "default_sync_dir": "",
            "include_conversations": True,
            "include_skills": True,
        },
    }


def load_config() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    default = detect_default_config()
    if not CONFIG_PATH.exists():
        save_config(default)
        return default
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        # Merge top-level missing keys
        merged = {**default, **user_cfg}
        merged["backup"] = {**default["backup"], **user_cfg.get("backup", {})}
        merged_harnesses = {**default["harnesses"], **user_cfg.get("harnesses", {})}
        merged_harnesses.pop("cherry_studio", None)
        merged_harnesses.pop("claude", None)
        merged["harnesses"] = merged_harnesses
        return merged
    except Exception:
        return default


def save_config(cfg: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
