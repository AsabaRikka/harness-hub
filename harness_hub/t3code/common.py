"""Shared paths, SQLite helpers, timestamp parsers, and process checks for T3 Code."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..paths import normalize_path

def resolve_t3code_paths(cfg: dict[str, Any] | None = None) -> tuple[Path, Path, Path, Path]:
    """Return (t3_home, userdata_dir, state_db, attachments_dir)."""
    hcfg = (cfg or {}).get("harnesses", {}).get("t3code", {})
    env_home = os.environ.get("T3CODE_HOME", "").strip()
    data_dir = str(hcfg.get("data_dir") or "").strip()
    if data_dir:
        t3_home = Path(data_dir)
    elif env_home:
        t3_home = Path(env_home).expanduser()
    else:
        t3_home = Path.home() / ".t3"

    userdata_dir = t3_home / "userdata"
    state_db = Path(str(hcfg.get("state_db") or (userdata_dir / "statev2.sqlite")))
    attachments_dir = Path(str(hcfg.get("attachments_dir") or (userdata_dir / "attachments")))
    return t3_home, userdata_dir, state_db, attachments_dir


def _connect_ro(db_path: str | Path) -> sqlite3.Connection | None:
    p = str(db_path or "").strip()
    if not p or not os.path.exists(p):
        return None
    try:
        uri = f"file:{Path(p).as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        return con
    except Exception:
        try:
            uri = f"file:{Path(p).as_posix()}?mode=ro&immutable=1"
            con = sqlite3.connect(uri, uri=True, timeout=5.0)
            con.row_factory = sqlite3.Row
            return con
        except Exception:
            return None


def _now_utc_iso_ms() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_iso_to_ts(raw: Any) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val / 1000.0 if val > 1e12 else val
    s = str(raw).strip()
    if not s:
        return 0.0
    s = re.sub(r"\.(\d{6})\d+", r".\1", s)
    s = s.replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _ts_to_iso(ts: float) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
    except Exception:
        return ""


def _ts_to_utc_iso_ms(ts: Any) -> str:
    parsed = _parse_iso_to_ts(ts)
    if parsed <= 0:
        return _now_utc_iso_ms()
    return datetime.fromtimestamp(parsed, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _clean_title(text: str | None, fallback: str = "未命名对话", max_len: int = 100) -> str:
    if not text:
        return fallback
    first_line = " ".join(str(text).strip().splitlines()[:2]).strip()
    first_line = re.sub(r"\s+", " ", first_line)
    if not first_line:
        return fallback
    return first_line[:max_len] + ("…" if len(first_line) > max_len else "")


def is_t3code_running(cfg: dict[str, Any] | None = None) -> bool:
    """Detect if T3 Code desktop or local server is currently running."""
    _, userdata_dir, _, _ = resolve_t3code_paths(cfg)
    rt_file = userdata_dir / "server-runtime.json"
    if rt_file.is_file():
        try:
            rt = json.loads(rt_file.read_text(encoding="utf-8", errors="ignore"))
            pid = int(rt.get("pid") or 0)
            if pid > 0:
                if os.name == "nt":
                    r = subprocess.run(
                        ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                        capture_output=True,
                        text=True,
                        timeout=3,
                    )
                    if str(pid) in (r.stdout or ""):
                        return True
                else:
                    try:
                        os.kill(pid, 0)
                        return True
                    except OSError:
                        pass
        except Exception:
            pass

    if os.name == "nt":
        try:
            r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=4)
            out = (r.stdout or "").lower()
            for pname in ("t3 code (beta).exe", "t3 code.exe", "t3code.exe"):
                if pname in out:
                    return True
        except Exception:
            pass
    return False


