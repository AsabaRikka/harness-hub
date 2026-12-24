"""Shared path/row helpers, git remote detection, and harness directory resolvers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

from ..ag_offline_reconcile import _pb_field_bytes, _pb_field_str, _rewrite_tmb_blob
from ..config import DATA_DIR
from ..native_ops.protobuf_utils import (
    _ag_project_uris,
    _pb_decode_fields,
    _pb_encode_fields,
    _replace_path_prefix,
    pb_rewrite_bytes,
)
from ..paths import is_subpath, normalize_path, path_key

norm_path = normalize_path
pkey = path_key

try:
    from compression import zstd as _zstd
except Exception:  # pragma: no cover
    _zstd = None

CLOUD_SYNC_CONFIG_PATH = DATA_DIR / "cloud_sync.json"

_HEAVY_BRAIN_EXTS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".webm",
        ".zip",
        ".7z",
        ".tar",
        ".gz",
    }
)

def decode_row_dict(row: dict[str, Any]) -> dict[str, Any]:
    """Decode base64-wrapped SQLite column values produced by `_encode_row_values`."""
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, dict) and "__b64__" in v:
            out[k] = base64.b64decode(v["__b64__"])
        else:
            out[k] = v
    return out


def rewrite_any_path(raw: str, replacements: list[tuple[str, str]]) -> str | None:
    """Rewrite `raw` (file:// URI or filesystem path) using the first matching `(old_norm, new_norm)` pair."""
    if not raw or not isinstance(raw, str):
        return None
    for old_norm, new_norm in replacements:
        if not old_norm or not new_norm:
            continue
        res = _replace_path_prefix(raw, old_norm, new_norm)
        if res is not None:
            return res
    return None


def _rewrite_ag_conv_db_inplace(
    db_path: Path,
    replacements: list[tuple[str, str]],
    target_path: str = "",
    ag_pid: str = "",
) -> bool:
    """Wire-safely rewrite workspace URIs & project_id inside `conversations/<cid>.db`, enforcing user_version=1."""
    if not db_path.is_file():
        return False
    changed_any = False
    try:
        con = sqlite3.connect(str(db_path), timeout=8.0)
        try:
            uv_row = con.execute("PRAGMA user_version").fetchone()
            need_uv = bool(uv_row and int(uv_row[0] or 0) == 0)
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            updates: list[tuple[bytes, Any]] = []
            if "trajectory_metadata_blob" in tables:
                rows = con.execute("SELECT id, data FROM trajectory_metadata_blob").fetchall()
                for rid, blob in rows:
                    if not isinstance(blob, (bytes, bytearray)):
                        continue
                    orig_b = bytes(blob)
                    cur_b = orig_b
                    if replacements:
                        nb, _ = pb_rewrite_bytes(
                            cur_b,
                            lambda _fp, s: rewrite_any_path(s, replacements)
                            if (s.lower().startswith("file://") or ":/" in s or ":\\" in s or s.startswith("/"))
                            else None,
                        )
                        cur_b = nb
                    if (target_path or ag_pid) and str(rid) == "main":
                        try:
                            cur_b = _rewrite_tmb_blob(cur_b, target_path, ag_pid)
                        except Exception:
                            pass
                    if cur_b != orig_b:
                        updates.append((cur_b, rid))
            if updates or need_uv:
                con.execute("BEGIN IMMEDIATE")
                if need_uv:
                    con.execute("PRAGMA user_version = 1")
                if updates:
                    con.executemany("UPDATE trajectory_metadata_blob SET data = ? WHERE id = ?", updates)
                con.commit()
                changed_any = True
            try:
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
        finally:
            con.close()
    except Exception:
        pass
    return changed_any


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _detect_git_remote(proj_path: str) -> tuple[str, str]:
    if not proj_path or not os.path.isdir(os.path.join(proj_path, ".git")):
        return "", ""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": 4,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    remote_url = ""
    branch = ""
    try:
        r = subprocess.run(["git", "-C", proj_path, "remote", "get-url", "origin"], **kwargs)
        if r.returncode == 0:
            remote_url = (r.stdout or "").strip()
    except Exception:
        pass
    try:
        r2 = subprocess.run(["git", "-C", proj_path, "rev-parse", "--abbrev-ref", "HEAD"], **kwargs)
        if r2.returncode == 0:
            br = (r2.stdout or "").strip()
            if br and br != "HEAD":
                branch = br
    except Exception:
        pass
    return remote_url, branch


def _detect_provider_urls(proj_path: str, proj: dict[str, Any]) -> tuple[str, str]:
    gh_url = str(proj.get("github_url") or "").strip()
    gt_url = str(proj.get("gitee_url") or "").strip()
    fallback = str(proj.get("git_remote_url") or "").strip()
    if fallback:
        if "github.com" in fallback.lower() and not gh_url:
            gh_url = fallback
        elif "gitee.com" in fallback.lower() and not gt_url:
            gt_url = fallback
    if proj_path and os.path.isdir(os.path.join(proj_path, ".git")):
        kwargs: dict[str, Any] = {
            "capture_output": True,
            "text": True,
            "timeout": 4,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            r = subprocess.run(["git", "-C", proj_path, "remote", "-v"], **kwargs)
            if r.returncode == 0:
                for ln in (r.stdout or "").splitlines():
                    parts = ln.split()
                    if len(parts) < 2:
                        continue
                    rurl = parts[1].strip()
                    low = rurl.lower()
                    if "github.com" in low and (not gh_url or parts[0] == "origin"):
                        gh_url = rurl
                    elif "gitee.com" in low and (not gt_url or parts[0] == "origin"):
                        gt_url = rurl
        except Exception:
            pass
    return gh_url, gt_url


def _project_cloud_slug(folder_name: str, fallback_id: str = "") -> str:
    raw = (folder_name or fallback_id or "project").strip()
    digest = hashlib.sha1(raw.lower().encode("utf-8", errors="ignore")).hexdigest()[:6]
    ascii_part = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_")
    if not ascii_part:
        ascii_part = "proj"
    return f"{ascii_part[:40]}_{digest}"


def _resolve_ag_dirs(cfg: dict[str, Any]) -> tuple[Path, Path, Path, Path, Path]:
    ag_cfg = cfg.get("harnesses", {}).get("antigravity", {})
    ag_dir = Path(ag_cfg.get("data_dir") or (Path.home() / ".gemini" / "antigravity"))
    summaries_db = Path(ag_cfg.get("summaries_db") or (ag_dir / "conversation_summaries.db"))
    brain_dir = Path(ag_cfg.get("brain_dir") or (ag_dir / "brain"))
    ann_dir = ag_dir / "annotations"
    conv_dir = ag_dir / "conversations"
    pdir = Path(ag_cfg.get("projects_dir") or (Path.home() / ".gemini" / "config" / "projects"))
    return summaries_db, brain_dir, ann_dir, conv_dir, pdir


def _resolve_cx_dirs(cfg: dict[str, Any]) -> tuple[Path, Path, Path]:
    cx_cfg = cfg.get("harnesses", {}).get("codex", {})
    cx_dir = Path(cx_cfg.get("data_dir") or (Path.home() / ".codex"))
    state_db = Path(cx_cfg.get("state_db") or (cx_dir / "state_5.sqlite"))
    sessions_dir = Path(cx_cfg.get("sessions_dir") or (cx_dir / "sessions"))
    return cx_dir, state_db, sessions_dir


def _resolve_dsh_dirs(cfg: dict[str, Any]) -> tuple[Path, Path, Path, Path]:
    ds_cfg = cfg.get("harnesses", {}).get("deepseek", {})
    dsh_dir = Path(ds_cfg.get("data_dir") or (Path.home() / ".dsh"))
    pc_dir = dsh_dir / "storages" / "session_projcache" / "sessions"
    sessions_dir = Path(ds_cfg.get("sessions_dir") or (dsh_dir / "sessions"))
    ws_path = dsh_dir / "storages" / "workspace.json"
    return dsh_dir, pc_dir, sessions_dir, ws_path
