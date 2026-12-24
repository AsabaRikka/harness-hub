"""Path normalization and matching helpers across Windows, file:// URIs, and extended paths."""

from __future__ import annotations

import os
import re
import urllib.parse
from pathlib import Path


def normalize_path(raw: str | None) -> str:
    """Normalize a local path from Antigravity file:// URI, Codex \\\\?\\ path, or normal path."""
    if not raw:
        return ""
    s = str(raw).strip().strip('"').strip("'")
    if not s:
        return ""

    if s.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        path_part = urllib.parse.unquote(parsed.path or "")
        # On Windows, file:///e%3A/foo -> /e:/foo -> e:/foo
        if re.match(r"^/[a-zA-Z]:", path_part):
            path_part = path_part[1:]
        s = path_part

    if s.startswith("\\\\?\\UNC\\"):
        s = "\\\\" + s[8:]
    elif s.startswith("\\\\?\\"):
        s = s[4:]

    # Normalize separators for OS
    s = os.path.normpath(s)
    if os.name == "nt" and len(s) >= 2 and s[1] == ":":
        s = s[0].upper() + s[1:]
    # Strip trailing backslash unless drive root like E:\
    if len(s) > 3 and s.endswith(("\\", "/")):
        s = s.rstrip("\\/")
    return s


def path_key(raw: str | None) -> str:
    """Canonical comparison key for paths (case-insensitive on Windows)."""
    norm = normalize_path(raw)
    if not norm:
        return ""
    return norm.lower() if os.name == "nt" else norm


def is_subpath(child: str, parent: str) -> bool:
    """Return True if child is inside parent (or equal)."""
    ck = path_key(child)
    pk = path_key(parent)
    if not ck or not pk:
        return False
    if ck == pk:
        return True
    sep = "\\" if os.name == "nt" else "/"
    return ck.startswith(pk.rstrip(sep) + sep)


def safe_folder_id(norm_path: str) -> str:
    """Generate a stable, URL-safe ID from a normalized path."""
    import hashlib
    key = path_key(norm_path)
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    base = Path(norm_path).name if norm_path else "root"
    slug = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "_", base).strip("_")[:24]
    return f"{slug}_{digest}" if slug else digest
