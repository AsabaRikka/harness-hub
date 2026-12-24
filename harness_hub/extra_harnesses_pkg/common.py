"""Shared timestamp, title, and message formatting helpers for extra harnesses."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

def _parse_ts(raw: Any) -> float:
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


def _clean_title(text: str | None, fallback: str = "未命名对话", max_len: int = 100) -> str:
    if not text:
        return fallback
    # Strip Claude/DSH XML wrapper tags from preview titles
    cleaned = re.sub(r"<(?:system-reminder|ide_opened_file|ide_selection|local-command-caveat|command-name|command-message|command-args)[^>]*>.*?</(?:system-reminder|ide_opened_file|ide_selection|local-command-caveat|command-name|command-message|command-args)>", " ", str(text), flags=re.S)
    cleaned = re.sub(r"<[^>]{1,80}>", " ", cleaned)
    first_line = " ".join(cleaned.strip().splitlines()[:2]).strip()
    first_line = re.sub(r"\s+", " ", first_line)
    if not first_line:
        return fallback
    return first_line[:max_len] + ("…" if len(first_line) > max_len else "")


def _format_tool_trace(name: str, args: Any) -> str:
    label = (name or "tool").strip()
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            preview = args.strip().replace("\n", " ")[:90]
            return f"{label}({preview})" if preview else label
    if isinstance(args, dict):
        for key in ("file_path", "path", "command", "pattern", "query", "url", "skill", "description"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                preview = val.strip().replace("\n", " ")[:90]
                return f"{label}({preview})"
    return label


def _extract_claude_text_blocks(content: Any) -> tuple[str, str, list[str]]:
    """Return (text, thinking, tools) from Claude message.content."""
    if isinstance(content, str):
        return content.strip(), "", []
    if not isinstance(content, list):
        return "", "", []
    texts: list[str] = []
    thinkings: list[str] = []
    tools: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type", "")
        if btype == "text":
            t = str(block.get("text") or "").strip()
            if t:
                texts.append(t)
        elif btype == "thinking":
            th = str(block.get("thinking") or block.get("text") or "").strip()
            if th:
                thinkings.append(th)
        elif btype == "tool_use":
            tools.append(_format_tool_trace(str(block.get("name") or "tool"), block.get("input")))
    return "\n\n".join(texts).strip(), "\n\n".join(thinkings).strip(), tools


