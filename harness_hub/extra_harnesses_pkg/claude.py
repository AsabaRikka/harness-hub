"""Claude Code session scanner, transcript reader, search, and telemetry extractor."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ..paths import normalize_path, path_key
from .common import (
    _clean_title,
    _extract_claude_text_blocks,
    _format_tool_trace,
    _parse_ts,
    _ts_to_iso,
)

# ---------------------------------------------------------------------------
# Claude Code (~/.claude)
# ---------------------------------------------------------------------------

def _iter_claude_session_files(projects_dir: str) -> list[Path]:
    if not projects_dir or not os.path.isdir(projects_dir):
        return []
    files: list[Path] = []
    try:
        with os.scandir(projects_dir) as proj_it:
            for proj_entry in proj_it:
                if not proj_entry.is_dir():
                    continue
                try:
                    with os.scandir(proj_entry.path) as sess_it:
                        for entry in sess_it:
                            if not entry.is_file():
                                continue
                            name = entry.name
                            if not name.endswith(".jsonl") or name.startswith("agent-"):
                                continue
                            files.append(Path(entry.path))
                except OSError:
                    continue
    except OSError:
        return []
    return files


def _find_claude_session_file(cfg: dict[str, Any], native_id: str) -> Path | None:
    pdir = cfg.get("harnesses", {}).get("claude", {}).get("projects_dir", "")
    if not pdir or not os.path.isdir(pdir):
        return None
    target_name = f"{native_id}.jsonl"
    try:
        with os.scandir(pdir) as proj_it:
            for proj_entry in proj_it:
                if not proj_entry.is_dir():
                    continue
                cand = Path(proj_entry.path) / target_name
                if cand.is_file():
                    return cand
    except OSError:
        return None
    return None


def load_claude(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    hcfg = cfg.get("harnesses", {}).get("claude", {})
    if hcfg.get("enabled") is False:
        return [], {}
    pdir = hcfg.get("projects_dir", "") or str(Path.home() / ".claude" / "projects")
    files = _iter_claude_session_files(pdir)
    convs: list[dict[str, Any]] = []
    hints: dict[str, str] = {}

    for fp in files:
        sid = fp.stem
        cwd = ""
        title = ""
        custom_title = ""
        preview = ""
        created_ts = 0.0
        updated_ts = 0.0
        step_count = 0
        seen_msg_ids: set[str] = set()

        try:
            st = fp.stat()
            fallback_ts = st.st_mtime
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue

                    ts = _parse_ts(obj.get("timestamp"))
                    if ts > 0:
                        if created_ts == 0.0 or ts < created_ts:
                            created_ts = ts
                        if ts > updated_ts:
                            updated_ts = ts

                    if not cwd and obj.get("cwd"):
                        cwd = normalize_path(str(obj["cwd"]))

                    otype = obj.get("type", "")
                    if otype == "custom-title" and obj.get("customTitle"):
                        custom_title = str(obj["customTitle"]).strip()
                    elif otype == "summary" and obj.get("summary") and not custom_title:
                        custom_title = str(obj["summary"]).strip()
                    elif otype == "user":
                        if obj.get("isMeta"):
                            continue
                        msg = obj.get("message") or {}
                        txt, _, _ = _extract_claude_text_blocks(msg.get("content"))
                        cleaned = _clean_title(txt, fallback="", max_len=160)
                        if cleaned:
                            step_count += 1
                            if not title:
                                title = cleaned
                            if not preview:
                                preview = cleaned
                    elif otype == "assistant":
                        msg = obj.get("message") or {}
                        mid = str(msg.get("id") or "")
                        if mid:
                            if mid not in seen_msg_ids:
                                seen_msg_ids.add(mid)
                                step_count += 1
                        else:
                            step_count += 1
                        if not preview:
                            txt, _, _ = _extract_claude_text_blocks(msg.get("content"))
                            if txt:
                                preview = _clean_title(txt, fallback="", max_len=180)
        except Exception:
            continue

        if step_count == 0 and not title and not custom_title:
            continue
        if updated_ts <= 0:
            updated_ts = fallback_ts
        if created_ts <= 0:
            created_ts = updated_ts

        final_title = _clean_title(custom_title or title or preview, fallback=f"Claude 会话 {sid[:8]}")
        convs.append(
            {
                "uid": f"claude:{sid}",
                "harness": "claude",
                "harness_label": "Claude Code",
                "native_id": sid,
                "kind": "agent",
                "title": final_title,
                "preview": _clean_title(preview or final_title, fallback="", max_len=200),
                "workspace_path": cwd,
                "workspace_key": path_key(cwd),
                "archived": False,
                "project_id": "",
                "step_count": step_count,
                "updated_ts": updated_ts,
                "updated_at": _ts_to_iso(updated_ts),
                "created_ts": created_ts,
                "created_at": _ts_to_iso(created_ts),
                "source_path": normalize_path(str(fp)),
                "has_transcript": True,
            }
        )

    return convs, hints


def read_claude_messages(cfg: dict[str, Any], native_id: str, max_messages: int = 160) -> list[dict[str, Any]]:
    fp = _find_claude_session_file(cfg, native_id)
    if not fp or not fp.is_file():
        return []
    messages: list[dict[str, Any]] = []
    last_assistant_msg_id = ""

    try:
        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                otype = obj.get("type", "")
                if otype not in ("user", "assistant"):
                    continue
                if otype == "user" and obj.get("isMeta"):
                    continue

                msg = obj.get("message") or {}
                txt, thinking, tools = _extract_claude_text_blocks(msg.get("content"))
                if not txt and not thinking and not tools:
                    continue

                ts_iso = _ts_to_iso(_parse_ts(obj.get("timestamp")))
                model = str(msg.get("model") or "")

                if otype == "user":
                    last_assistant_msg_id = ""
                    # Skip pure tool_result user wrappers that have no visible user text
                    if not txt:
                        continue
                    messages.append(
                        {
                            "role": "user",
                            "text": txt,
                            "thinking": "",
                            "tools": [],
                            "timestamp": ts_iso,
                            "model": "",
                        }
                    )
                else:
                    mid = str(msg.get("id") or "")
                    if mid and mid == last_assistant_msg_id and messages and messages[-1]["role"] == "assistant":
                        prev = messages[-1]
                        if txt:
                            prev["text"] = (prev["text"] + "\n\n" + txt).strip() if prev["text"] != "（仅包含思考/工具调用）" else txt
                        if thinking:
                            prev["thinking"] = (prev["thinking"] + "\n\n" + thinking).strip() if prev["thinking"] else thinking
                        if tools:
                            prev["tools"].extend(tools)
                        if model and not prev["model"]:
                            prev["model"] = model
                    else:
                        last_assistant_msg_id = mid
                        messages.append(
                            {
                                "role": "assistant",
                                "text": txt or "（仅包含思考/工具调用）",
                                "thinking": thinking,
                                "tools": tools,
                                "timestamp": ts_iso,
                                "model": model,
                            }
                        )
    except Exception:
        return []

    return messages if max_messages <= 0 else messages[-max_messages:]


def search_claude_conversations(cfg: dict[str, Any], query: str, limit: int = 40) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    if not q:
        return []
    hcfg = cfg.get("harnesses", {}).get("claude", {})
    if hcfg.get("enabled") is False:
        return []
    pdir = hcfg.get("projects_dir", "") or str(Path.home() / ".claude" / "projects")
    files = sorted(_iter_claude_session_files(pdir), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    hits: list[dict[str, Any]] = []
    for fp in files:
        try:
            raw = fp.read_text(encoding="utf-8", errors="ignore")
            pos = raw.lower().find(q)
            if pos < 0:
                continue
            snippet_raw = raw[max(0, pos - 40) : pos + 160]
            ts = fp.stat().st_mtime
            title = fp.stem[:12]
            for line in raw.splitlines()[:60]:
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj.get("type") == "user" and not obj.get("isMeta"):
                    t, _, _ = _extract_claude_text_blocks((obj.get("message") or {}).get("content"))
                    cleaned = _clean_title(t, fallback="", max_len=100)
                    if cleaned:
                        title = cleaned
                        break
            hits.append(
                {
                    "uid": f"claude:{fp.stem}",
                    "harness": "claude",
                    "harness_label": "Claude Code",
                    "title": title,
                    "snippet": _clean_title(snippet_raw, fallback="", max_len=180),
                    "updated_ts": ts,
                    "updated_at": _ts_to_iso(ts),
                }
            )
            if len(hits) >= limit:
                break
        except Exception:
            continue
    return hits


def extract_claude_raw_telemetry(src_path: str, include_trajectory: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "model": "",
        "new_input_tokens": 0,
        "cache_read_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "api_calls": 0,
        "turns": 0,
        "tool_calls": 0,
        "start_context": 0,
        "peak_context": 0,
        "current_context": 0,
        "context_window": 200000,
        "recorded_cost_usd": 0.0,
        "trajectory": [],
    }
    if not src_path or not os.path.isfile(src_path):
        return out

    # Deduplicate streaming assistant chunks per message.id while preserving order
    msg_order: list[str] = []
    msg_usage: dict[str, dict[str, Any]] = {}
    anon_counter = 0

    try:
        with open(src_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                otype = obj.get("type", "")
                if otype == "user" and not obj.get("isMeta"):
                    txt, _, _ = _extract_claude_text_blocks((obj.get("message") or {}).get("content"))
                    if txt:
                        out["turns"] += 1
                    continue
                if otype != "assistant":
                    continue
                msg = obj.get("message") or {}
                if msg.get("model"):
                    out["model"] = str(msg["model"])
                content = msg.get("content")
                if isinstance(content, list):
                    for blk in content:
                        if isinstance(blk, dict) and blk.get("type") == "tool_use":
                            out["tool_calls"] += 1

                usage = msg.get("usage")
                if not isinstance(usage, dict):
                    continue
                in_t = int(usage.get("input_tokens") or 0)
                cc_t = int(usage.get("cache_creation_input_tokens") or 0)
                cr_t = int(usage.get("cache_read_input_tokens") or 0)
                out_t = int(usage.get("output_tokens") or 0)
                if in_t == 0 and cc_t == 0 and cr_t == 0 and out_t == 0:
                    continue
                out_details = usage.get("output_tokens_details") or {}
                think_t = int(out_details.get("thinking_tokens") or 0)

                mid = str(msg.get("id") or obj.get("requestId") or "")
                if not mid:
                    anon_counter += 1
                    mid = f"_anon_{anon_counter}"
                if mid not in msg_usage:
                    msg_order.append(mid)
                    msg_usage[mid] = {
                        "new_in": in_t + cc_t,
                        "cache_read": cr_t,
                        "output": out_t,
                        "reasoning": think_t,
                        "ts": _ts_to_iso(_parse_ts(obj.get("timestamp"))),
                    }
                else:
                    cur = msg_usage[mid]
                    cur["new_in"] = max(cur["new_in"], in_t + cc_t)
                    cur["cache_read"] = max(cur["cache_read"], cr_t)
                    cur["output"] = max(cur["output"], out_t)
                    cur["reasoning"] = max(cur["reasoning"], think_t)
    except Exception:
        return out

    for idx, mid in enumerate(msg_order, start=1):
        u = msg_usage[mid]
        out["api_calls"] += 1
        out["new_input_tokens"] += u["new_in"]
        out["cache_read_tokens"] += u["cache_read"]
        out["output_tokens"] += u["output"]
        out["reasoning_tokens"] += u["reasoning"]
        ctx = u["new_in"] + u["cache_read"]
        if out["start_context"] == 0 and ctx > 0:
            out["start_context"] = ctx
        if ctx > out["peak_context"]:
            out["peak_context"] = ctx
        if ctx > 0:
            out["current_context"] = ctx
        if include_trajectory:
            out["trajectory"].append(
                {
                    "step": idx,
                    "context_tokens": ctx,
                    "new_input": u["new_in"],
                    "cache_read": u["cache_read"],
                    "output": u["output"],
                    "timestamp": u["ts"],
                }
            )

    return out


