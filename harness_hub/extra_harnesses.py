"""Read-only adapters, telemetry extractors, and cordis MCP helpers for Claude Code and DeepSeek Harness."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import is_subpath, normalize_path, path_key

try:
    from compression import zstd as _zstd
except Exception:  # pragma: no cover
    _zstd = None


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


# ---------------------------------------------------------------------------
# DeepSeek Harness (~/.dsh)
# ---------------------------------------------------------------------------

def _index_deepseek_zstd_paths(sessions_dir: str) -> dict[str, Path]:
    """Map session_id -> session.v4.jsonl.zstd path (2-level scan)."""
    mapping: dict[str, Path] = {}
    if not sessions_dir or not os.path.isdir(sessions_dir):
        return mapping
    try:
        with os.scandir(sessions_dir) as proj_it:
            for proj_entry in proj_it:
                if not proj_entry.is_dir():
                    continue
                try:
                    with os.scandir(proj_entry.path) as sess_it:
                        for sess_entry in sess_it:
                            if not sess_entry.is_dir():
                                continue
                            cand = Path(sess_entry.path) / "session.v4.jsonl.zstd"
                            if cand.is_file():
                                mapping[sess_entry.name] = cand
                except OSError:
                    continue
    except OSError:
        return mapping
    return mapping


def _read_dsh_zstd_lines(zstd_path: Path) -> list[str]:
    if not zstd_path or not zstd_path.is_file() or _zstd is None:
        return []
    try:
        raw = _zstd.decompress(zstd_path.read_bytes())
        return raw.decode("utf-8", errors="ignore").splitlines()
    except Exception:
        return []


def _load_dsh_archived_ids(data_dir: str) -> set[str]:
    ws_path = Path(data_dir) / "storages" / "workspace.json"
    if not ws_path.is_file():
        return set()
    try:
        obj = json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
        ids = (obj.get("global") or {}).get("archivedSessionIds") or []
        return {str(x) for x in ids if x}
    except Exception:
        return set()


def load_deepseek(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    if hcfg.get("enabled") is False:
        return [], {}
    data_dir = hcfg.get("data_dir", "") or str(Path.home() / ".dsh")
    if not os.path.isdir(data_dir):
        return [], {}

    sessions_dir = hcfg.get("sessions_dir", "") or str(Path(data_dir) / "sessions")
    projcache_dir = Path(data_dir) / "storages" / "session_projcache" / "sessions"
    archived_ids = _load_dsh_archived_ids(data_dir)
    zstd_map = _index_deepseek_zstd_paths(sessions_dir)

    convs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    # 1. Fast path via session_projcache/sessions/*.json
    if projcache_dir.is_dir():
        try:
            with os.scandir(projcache_dir) as it:
                for entry in it:
                    if not entry.is_file() or not entry.name.endswith(".json"):
                        continue
                    sid = entry.name[:-5]
                    seen_ids.add(sid)
                    try:
                        obj = json.loads(Path(entry.path).read_text(encoding="utf-8", errors="ignore"))
                    except Exception:
                        continue
                    rec = obj.get("record") or {}
                    ident = rec.get("identity") or {}
                    rows = rec.get("rows") or {}

                    title = str(((rows.get("title") or {}).get("val")) or "").strip()
                    cwd_raw = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "").strip()
                    cwd = normalize_path(cwd_raw) if cwd_raw else ""

                    created_ts = _parse_ts(ident.get("createdAt"))
                    time_ctx = (rows.get("timeContext") or {}).get("val") or {}
                    updated_ts = _parse_ts(time_ctx.get("lastMessageTime")) or created_ts
                    if updated_ts <= 0:
                        try:
                            updated_ts = os.path.getmtime(entry.path)
                        except OSError:
                            updated_ts = 0.0
                    if created_ts <= 0:
                        created_ts = updated_ts

                    stats = (rows.get("sessionStats") or {}).get("val") or {}
                    step_count = int(stats.get("steps") or stats.get("turns") or 0)
                    model = str((((rows.get("modelSelection") or {}).get("val") or {}).get("lastUsed") or {}).get("model") or "")
                    zpath = zstd_map.get(sid)
                    src_path = normalize_path(str(zpath)) if zpath else normalize_path(entry.path)

                    final_title = _clean_title(title, fallback=f"DeepSeek 会话 {sid[:8]}")
                    convs.append(
                        {
                            "uid": f"deepseek:{sid}",
                            "harness": "deepseek",
                            "harness_label": "DeepSeek",
                            "native_id": sid,
                            "kind": "agent",
                            "title": final_title,
                            "preview": f"模型: {model} · {stats.get('turns', 0)} 轮" if model else final_title,
                            "workspace_path": cwd,
                            "workspace_key": path_key(cwd),
                            "archived": sid in archived_ids,
                            "project_id": "",
                            "step_count": step_count,
                            "updated_ts": updated_ts,
                            "updated_at": _ts_to_iso(updated_ts),
                            "created_ts": created_ts,
                            "created_at": _ts_to_iso(created_ts),
                            "source_path": src_path,
                            "projcache_path": normalize_path(entry.path),
                            "has_transcript": bool(zpath and zpath.is_file()),
                        }
                    )
        except OSError:
            pass

    # 2. Fallback for any .zstd session missing from projcache
    for sid, zpath in zstd_map.items():
        if sid in seen_ids:
            continue
        lines = _read_dsh_zstd_lines(zpath)
        title = ""
        cwd = ""
        created_ts = 0.0
        updated_ts = 0.0
        steps = 0
        for line in lines[:200]:
            try:
                ev = json.loads(line)
            except Exception:
                continue
            et = ev.get("type", "")
            ts = _parse_ts(ev.get("time") or ev.get("createdAt"))
            if ts > 0:
                if created_ts == 0.0 or ts < created_ts:
                    created_ts = ts
                if ts > updated_ts:
                    updated_ts = ts
            if et == "session":
                if not cwd and ev.get("cwd"):
                    cwd = normalize_path(str(ev["cwd"]))
            elif et == "session/title":
                t = str((ev.get("data") or {}).get("title") or "").strip()
                if t:
                    title = t
            elif et in ("user/message", "assistant/message"):
                steps += 1
                if et == "user/message" and not title:
                    parts = (ev.get("data") or {}).get("content") or []
                    if isinstance(parts, list):
                        for p in parts:
                            if isinstance(p, dict) and p.get("text"):
                                title = str(p["text"])
                                break
        if updated_ts <= 0:
            try:
                updated_ts = zpath.stat().st_mtime
            except OSError:
                updated_ts = 0.0
        if created_ts <= 0:
            created_ts = updated_ts
        final_title = _clean_title(title, fallback=f"DeepSeek 会话 {sid[:8]}")
        convs.append(
            {
                "uid": f"deepseek:{sid}",
                "harness": "deepseek",
                "harness_label": "DeepSeek",
                "native_id": sid,
                "kind": "agent",
                "title": final_title,
                "preview": final_title,
                "workspace_path": cwd,
                "workspace_key": path_key(cwd),
                "archived": sid in archived_ids,
                "project_id": "",
                "step_count": steps,
                "updated_ts": updated_ts,
                "updated_at": _ts_to_iso(updated_ts),
                "created_ts": created_ts,
                "created_at": _ts_to_iso(created_ts),
                "source_path": normalize_path(str(zpath)),
                "projcache_path": "",
                "has_transcript": True,
            }
        )

    return convs, {}


def _extract_dsh_content_parts(content: Any) -> tuple[str, str, list[str]]:
    if isinstance(content, str):
        return content.strip(), "", []
    if not isinstance(content, list):
        return "", "", []
    texts: list[str] = []
    thinkings: list[str] = []
    tools: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            continue
        itype = str(item.get("type") or "")
        if itype == "text":
            t = str(item.get("text") or "").strip()
            if t:
                texts.append(t)
        elif itype in ("reasoning", "thinking"):
            th = str(item.get("text") or item.get("thinking") or item.get("reasoning") or "").strip()
            if th:
                thinkings.append(th)
        elif itype in ("tool-call", "tool_use"):
            tools.append(_format_tool_trace(str(item.get("toolName") or item.get("name") or "tool"), item.get("args") or item.get("input")))
    return "\n\n".join(texts).strip(), "\n\n".join(thinkings).strip(), tools


def read_deepseek_messages(cfg: dict[str, Any], native_id: str, max_messages: int = 160) -> list[dict[str, Any]]:
    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = hcfg.get("data_dir", "") or str(Path.home() / ".dsh")
    sessions_dir = hcfg.get("sessions_dir", "") or str(Path(data_dir) / "sessions")
    zpath = _index_deepseek_zstd_paths(sessions_dir).get(native_id)
    if not zpath:
        return []

    lines = _read_dsh_zstd_lines(zpath)
    messages: list[dict[str, Any]] = []
    cur_model = ""

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        et = ev.get("type", "")
        data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        ts_iso = _ts_to_iso(_parse_ts(ev.get("time")))

        if et == "model/select" or et == "session/model":
            m = data.get("model") or (data.get("lastUsed") or {}).get("model")
            if m:
                cur_model = str(m)
        elif et == "user/message":
            txt, thinking, tools = _extract_dsh_content_parts(data.get("content"))
            if not txt:
                continue
            messages.append(
                {
                    "role": "user",
                    "text": txt,
                    "thinking": thinking,
                    "tools": tools,
                    "timestamp": ts_iso,
                    "model": "",
                }
            )
        elif et == "assistant/message":
            msg_obj = data.get("message") if isinstance(data.get("message"), dict) else data
            model = str(msg_obj.get("model") or data.get("model") or cur_model)
            txt, thinking, tools = _extract_dsh_content_parts(msg_obj.get("content"))
            if not txt and not thinking and not tools:
                continue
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
        elif et == "tool/call":
            trace = _format_tool_trace(str(data.get("name") or data.get("toolName") or "tool"), data.get("arguments") or data.get("args"))
            if messages and messages[-1]["role"] == "assistant":
                messages[-1]["tools"].append(trace)
            else:
                messages.append(
                    {
                        "role": "assistant",
                        "text": "（工具调用）",
                        "thinking": "",
                        "tools": [trace],
                        "timestamp": ts_iso,
                        "model": cur_model,
                    }
                )

    return messages if max_messages <= 0 else messages[-max_messages:]


def search_deepseek_conversations(cfg: dict[str, Any], query: str, limit: int = 40) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    if not q:
        return []
    convs, _ = load_deepseek(cfg)
    hits: list[dict[str, Any]] = []
    # 1. Fast match against title / workspace / preview first
    for c in convs:
        hay = f"{c.get('title', '')}\n{c.get('workspace_path', '')}\n{c.get('preview', '')}".lower()
        if q in hay:
            hits.append(
                {
                    "uid": c["uid"],
                    "harness": "deepseek",
                    "harness_label": "DeepSeek",
                    "title": c["title"],
                    "snippet": c.get("preview") or c.get("workspace_path") or "",
                    "updated_ts": c.get("updated_ts", 0.0),
                    "updated_at": c.get("updated_at", ""),
                }
            )
            if len(hits) >= limit:
                return hits

    # 2. If still room, scan recent zstd transcripts
    seen = {h["uid"] for h in hits}
    for c in convs[:60]:
        if c["uid"] in seen:
            continue
        sp = c.get("source_path", "")
        if not sp or not sp.endswith(".zstd"):
            continue
        lines = _read_dsh_zstd_lines(Path(sp))
        joined = "\n".join(lines)
        pos = joined.lower().find(q)
        if pos >= 0:
            hits.append(
                {
                    "uid": c["uid"],
                    "harness": "deepseek",
                    "harness_label": "DeepSeek",
                    "title": c["title"],
                    "snippet": _clean_title(joined[max(0, pos - 40) : pos + 160], fallback="", max_len=180),
                    "updated_ts": c.get("updated_ts", 0.0),
                    "updated_at": c.get("updated_at", ""),
                }
            )
            if len(hits) >= limit:
                break
    return hits


def extract_deepseek_raw_telemetry(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    include_trajectory: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "model": "deepseek",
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
        "context_window": 128000,
        "recorded_cost_usd": 0.0,
        "trajectory": [],
    }
    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = hcfg.get("data_dir", "") or str(Path.home() / ".dsh")
    sid = conv.get("native_id", "")
    pc_path = conv.get("projcache_path") or str(Path(data_dir) / "storages" / "session_projcache" / "sessions" / f"{sid}.json")

    if pc_path and os.path.isfile(pc_path):
        try:
            obj = json.loads(Path(pc_path).read_text(encoding="utf-8", errors="ignore"))
            rows = (obj.get("record") or {}).get("rows") or {}
            model = str((((rows.get("modelSelection") or {}).get("val") or {}).get("lastUsed") or {}).get("model") or "")
            if model:
                out["model"] = model
            stats = (rows.get("sessionStats") or {}).get("val") or {}
            out["turns"] = int(stats.get("turns") or 0)
            out["api_calls"] = max(int(stats.get("steps") or 0), out["turns"])

            tu = ((rows.get("tokenUsage") or {}).get("val") or {}).get("totals") or {}
            uncached = int(tu.get("uncachedInputTokens") or 0)
            cache_write = int(tu.get("cacheWriteTokens") or 0)
            cache_read = int(tu.get("cacheReadTokens") or 0)
            output_tok = int(tu.get("outputTokens") or 0)
            out["new_input_tokens"] = uncached + cache_write
            out["cache_read_tokens"] = cache_read
            out["output_tokens"] = output_tok

            cp = (rows.get("contextPressure") or {}).get("val") or {}
            surface = int(cp.get("surfaceTokens") or 0)
            ctx_win = int(cp.get("contextWindow") or 0)
            if ctx_win > 0:
                out["context_window"] = ctx_win
            if surface > 0:
                out["current_context"] = surface
                out["peak_context"] = surface
                out["start_context"] = min(surface, max(12000, int(surface * 0.25)))
        except Exception:
            pass

    if include_trajectory:
        src = conv.get("source_path", "")
        if src and src.endswith(".zstd") and os.path.isfile(src):
            lines = _read_dsh_zstd_lines(Path(src))
            step_idx = 0
            tool_cnt = 0
            for line in lines:
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                et = ev.get("type", "")
                data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
                if et == "tool/call":
                    tool_cnt += 1
                elif et in ("assistant/message", "usage", "step/finish"):
                    usage = data.get("usage") or (data.get("message") or {}).get("usage") or {}
                    if isinstance(usage, dict) and (usage.get("inputTokens") or usage.get("promptTokens") or usage.get("uncachedInputTokens")):
                        step_idx += 1
                        ni = int(usage.get("uncachedInputTokens") or usage.get("inputTokens") or usage.get("promptTokens") or 0)
                        cr = int(usage.get("cacheReadTokens") or 0)
                        ot = int(usage.get("outputTokens") or usage.get("completionTokens") or 0)
                        ctx = ni + cr
                        if ctx > out["peak_context"]:
                            out["peak_context"] = ctx
                        if out["start_context"] == 0 and ctx > 0:
                            out["start_context"] = ctx
                        out["trajectory"].append(
                            {
                                "step": step_idx,
                                "context_tokens": ctx,
                                "new_input": ni,
                                "cache_read": cr,
                                "output": ot,
                                "timestamp": _ts_to_iso(_parse_ts(ev.get("time"))),
                            }
                        )
            out["tool_calls"] = tool_cnt

        # Ensure at least a 2-point summary trajectory when projcache has surfaceTokens
        if not out["trajectory"] and out["current_context"] > 0:
            out["trajectory"] = [
                {
                    "step": 1,
                    "context_tokens": out["start_context"] or out["current_context"],
                    "new_input": out["new_input_tokens"],
                    "cache_read": 0,
                    "output": 0,
                    "timestamp": conv.get("created_at", ""),
                },
                {
                    "step": max(2, out["api_calls"]),
                    "context_tokens": out["current_context"],
                    "new_input": out["new_input_tokens"],
                    "cache_read": out["cache_read_tokens"],
                    "output": out["output_tokens"],
                    "timestamp": conv.get("updated_at", ""),
                },
            ]

    return out


# ---------------------------------------------------------------------------
# DeepSeek cordis.patch.yml MCP Parser & Safe Upserter
# ---------------------------------------------------------------------------

def _unquote_yaml_scalar(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        if s[0] == '"':
            try:
                return json.loads(s)
            except Exception:
                return s[1:-1]
        return s[1:-1]
    return s


def _split_top_level_commas(s: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    escaped = False
    for ch in s:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if quote:
            buf.append(ch)
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
        elif ch in "{[":
            depth += 1
            buf.append(ch)
        elif ch in "}]":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_cordis_blocks(text: str) -> list[tuple[int, int, str]]:
    """Return list of (start, end, raw_block) for top-level `{ ... }` objects inside root `[ ... ]`."""
    blocks: list[tuple[int, int, str]] = []
    depth = 0
    in_root = False
    quote: str | None = None
    escaped = False
    obj_start = -1
    for i, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if quote:
            if ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            continue
        if not in_root:
            if ch == "[":
                in_root = True
            continue
        if ch == "{":
            if depth == 0:
                obj_start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and obj_start >= 0:
                blocks.append((obj_start, i + 1, text[obj_start : i + 1]))
                obj_start = -1
        elif ch == "]" and depth == 0:
            break
    return blocks


def parse_dsh_cordis_mcps(cordis_path: Path | str) -> dict[str, dict[str, Any]]:
    """Extract all `@deepseek-ai/dsh-mcp-client` servers from ~/.dsh/cordis.patch.yml."""
    p = Path(cordis_path)
    if not p.is_file():
        return {}
    text = p.read_text(encoding="utf-8", errors="ignore")
    servers: dict[str, dict[str, Any]] = {}

    for _, _, blk in _parse_cordis_blocks(text):
        if "dsh-mcp-client" not in blk:
            continue
        m_name = re.search(r"serverName\s*:\s*([^,\n\}]+)", blk)
        if not m_name:
            continue
        srv_name = _unquote_yaml_scalar(m_name.group(1))
        if not srv_name:
            continue

        m_transport = re.search(r"transport\s*:\s*([^,\n\}]+)", blk)
        m_cmd = re.search(r"command\s*:\s*([^,\n\}]+)", blk)
        m_url = re.search(r"url\s*:\s*([^,\n\}]+)", blk)
        m_args = re.search(r"args\s*:\s*\[([^\]]*)\]", blk, flags=re.S)

        transport = _unquote_yaml_scalar(m_transport.group(1)) if m_transport else "stdio"
        cfg: dict[str, Any] = {}
        if m_url:
            cfg["url"] = _unquote_yaml_scalar(m_url.group(1))
        if m_cmd:
            cfg["command"] = _unquote_yaml_scalar(m_cmd.group(1))
        if m_args:
            cfg["args"] = [_unquote_yaml_scalar(a) for a in _split_top_level_commas(m_args.group(1))]
        if transport and not cfg.get("url") and not cfg.get("command"):
            cfg["transport"] = transport
        servers[srv_name] = cfg
    return servers


def _format_dsh_mcp_block(server_name: str, cfg: dict[str, Any]) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", server_name).strip("-") or "mcp-server"
    if not safe_id.endswith("-mcp"):
        safe_id = f"{safe_id}-mcp"
    url = str(cfg.get("url") or cfg.get("serverUrl") or "").strip()
    cmd = str(cfg.get("command") or "").strip()
    args = [str(a) for a in (cfg.get("args") or []) if str(a)]
    lines = [
        "  {",
        "      insert:",
        "        [",
        "          {",
        f"              id: {json.dumps(safe_id, ensure_ascii=False)},",
        '              name: "@deepseek-ai/dsh-mcp-client",',
        "              config:",
        "                {",
        f"                  serverName: {json.dumps(server_name, ensure_ascii=False)},",
    ]
    if url:
        transport = "sse" if "/sse" in url.lower() else "streamable-http"
        lines.append(f"                  transport: {json.dumps(transport)},")
        headers = cfg.get("headers") if isinstance(cfg.get("headers"), dict) else {}
        if headers:
            lines.append(f"                  url: {json.dumps(url, ensure_ascii=False)},")
            hdr_pairs = ", ".join(
                f"{json.dumps(str(hk), ensure_ascii=False)}: {json.dumps(str(hv), ensure_ascii=False)}"
                for hk, hv in headers.items()
            )
            lines.append(f"                  headers: {{ {hdr_pairs} }}")
        else:
            lines.append(f"                  url: {json.dumps(url, ensure_ascii=False)}")
    else:
        lines.append('                  transport: "stdio",')
        lines.append(f"                  command: {json.dumps(cmd, ensure_ascii=False)},")
        args_json = ", ".join(json.dumps(a, ensure_ascii=False) for a in args)
        lines.append(f"                  args: [ {args_json} ]")
    lines.extend(
        [
            "                }",
            "            }",
            "        ]",
            "    }",
        ]
    )
    return "\n".join(lines)


def upsert_dsh_cordis_mcp(cordis_path: Path | str, server_name: str, cfg: dict[str, Any]) -> None:
    """Safely insert or update a single MCP server block in ~/.dsh/cordis.patch.yml without touching other plugins."""
    p = Path(cordis_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    new_block = _format_dsh_mcp_block(server_name, cfg)

    if not p.is_file() or not p.read_text(encoding="utf-8", errors="ignore").strip():
        p.write_text("[\n" + new_block + "\n]\n", encoding="utf-8")
        return

    text = p.read_text(encoding="utf-8", errors="ignore")
    blocks = _parse_cordis_blocks(text)

    # Replace existing matching MCP block if found
    for start, end, blk in blocks:
        if "dsh-mcp-client" not in blk:
            continue
        m_name = re.search(r"serverName\s*:\s*([^,\n\}]+)", blk)
        if m_name and _unquote_yaml_scalar(m_name.group(1)) == server_name:
            updated = text[:start] + new_block.lstrip() + text[end:]
            p.write_text(updated, encoding="utf-8")
            return

    # Append before closing ']'
    close_idx = text.rfind("]")
    if close_idx < 0:
        p.write_text("[\n" + new_block + "\n]\n", encoding="utf-8")
        return
    before = text[:close_idx].rstrip()
    sep = ",\n\n" if blocks else "\n"
    updated = before + sep + new_block + "\n]\n"
    p.write_text(updated, encoding="utf-8")


# ---------------------------------------------------------------------------
# Native Path Remapping & Sidebar Alignment (Claude Code & DeepSeek Harness)
# ---------------------------------------------------------------------------

def encode_claude_project_dir(norm_path: str) -> str:
    """Encode a Windows/POSIX path into Claude Code's ~/.claude/projects/<encoded> directory name."""
    s = normalize_path(norm_path)
    return re.sub(r"[^A-Za-z0-9]", "-", s)


def _rewrite_claude_jsonl_cwd(src_file: Path, new_cwd: str) -> bool:
    """Rewrite all 'cwd' fields in a Claude Code session JSONL file safely."""
    if not src_file.is_file():
        return False
    changed = False
    out_lines: list[str] = []
    with open(src_file, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            raw = line.rstrip("\r\n")
            if not raw:
                out_lines.append("")
                continue
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict) and "cwd" in obj and path_key(str(obj.get("cwd") or "")) != path_key(new_cwd):
                    obj["cwd"] = new_cwd
                    out_lines.append(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
                    changed = True
                    continue
            except Exception:
                pass
            out_lines.append(raw)
    if changed:
        src_file.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return changed


def remap_single_claude_session(cfg: dict[str, Any], native_id: str, new_path: str) -> bool:
    """Move a single Claude Code session JSONL (and its subagents dir if any) to the encoded folder for new_path and rewrite cwd."""
    import shutil

    hcfg = cfg.get("harnesses", {}).get("claude", {})
    pdir = Path(hcfg.get("projects_dir", "") or (Path.home() / ".claude" / "projects"))
    src = _find_claude_session_file(cfg, native_id)
    if not src or not src.is_file():
        return False

    new_norm = normalize_path(new_path)
    _rewrite_claude_jsonl_cwd(src, new_norm)

    dst_proj_dir = pdir / encode_claude_project_dir(new_norm)
    dst_proj_dir.mkdir(parents=True, exist_ok=True)
    dst_file = dst_proj_dir / src.name
    old_parent = src.parent
    if old_parent.resolve() != dst_proj_dir.resolve():
        if dst_file.exists():
            dst_file.unlink()
        shutil.move(str(src), str(dst_file))
        # Also move matching session subdir (e.g. <uuid>/subagents) if present
        old_sub = old_parent / native_id
        if old_sub.is_dir():
            dst_sub = dst_proj_dir / native_id
            if not dst_sub.exists():
                shutil.move(str(old_sub), str(dst_sub))
        # Clean empty old project dir
        try:
            if not any(old_parent.iterdir()):
                old_parent.rmdir()
        except OSError:
            pass
    return True


def remap_claude_paths(cfg: dict[str, Any], old_path: str, new_path: str) -> int:
    """Remap all Claude Code sessions and ~/.claude.json project keys from old_path -> new_path."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    old_k = path_key(old_norm)
    if not old_k or old_k == path_key(new_norm):
        return 0

    hcfg = cfg.get("harnesses", {}).get("claude", {})
    pdir = hcfg.get("projects_dir", "") or str(Path.home() / ".claude" / "projects")
    moved = 0

    for fp in list(_iter_claude_session_files(pdir)):
        # Quick check if session belongs to old_path
        matched = False
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                for _ in range(40):
                    line = f.readline()
                    if not line:
                        break
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict) and obj.get("cwd"):
                        if path_key(normalize_path(str(obj["cwd"]))) == old_k:
                            matched = True
                        break
        except Exception:
            continue
        if matched:
            if remap_single_claude_session(cfg, fp.stem, new_norm):
                moved += 1

    # Also update ~/.claude.json projects keys
    claude_json = Path(hcfg.get("config_file", "") or (Path.home() / ".claude.json"))
    if claude_json.is_file():
        try:
            data = json.loads(claude_json.read_text(encoding="utf-8", errors="ignore"))
            projs = data.get("projects")
            if isinstance(projs, dict):
                changed_cj = False
                for k in list(projs.keys()):
                    if path_key(normalize_path(k)) == old_k:
                        val = projs.pop(k)
                        new_key = new_norm.replace("\\", "/")
                        if new_key not in projs:
                            projs[new_key] = val
                        changed_cj = True
                if changed_cj:
                    claude_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return moved


def _remap_prefix(raw_path: str, old_norm: str, new_norm: str) -> str | None:
    cur = normalize_path(raw_path)
    if not cur or not is_subpath(cur, old_norm):
        return None
    if path_key(cur) == path_key(old_norm):
        return new_norm
    rel = os.path.relpath(cur, old_norm)
    return normalize_path(os.path.join(new_norm, rel))


def remap_single_deepseek_session(
    cfg: dict[str, Any],
    native_id: str,
    new_path: str,
    op_id: str | None = None,
    snaps: list[dict[str, Any]] | None = None,
) -> bool:
    """Update cwd/workingDirectory of a single DeepSeek Harness session in projcache and zstd header."""
    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    new_norm = normalize_path(new_path)
    touched = False

    def _snap(p: Path) -> None:
        if op_id and snaps is not None and p.is_file():
            from .journal import snapshot_files
            snaps.extend(snapshot_files(op_id, [str(p)]))

    # 1. Update session_projcache/sessions/<sid>.json
    pc_file = data_dir / "storages" / "session_projcache" / "sessions" / f"{native_id}.json"
    if pc_file.is_file():
        try:
            obj = json.loads(pc_file.read_text(encoding="utf-8", errors="ignore"))
            _snap(pc_file)
            rec = obj.setdefault("record", {})
            ident = rec.setdefault("identity", {})
            ident["cwd"] = new_norm
            rows = rec.setdefault("rows", {})
            wd = rows.setdefault("workingDirectory", {})
            wd["val"] = new_norm
            pc_file.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            touched = True
        except Exception:
            pass

    # 2. Update 'cwd' on the first session event inside session.v4.jsonl.zstd (keeping file location valid!)
    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    zpath = _index_deepseek_zstd_paths(sessions_dir).get(native_id)
    if zpath and zpath.is_file() and _zstd is not None:
        try:
            lines = _read_dsh_zstd_lines(zpath)
            z_changed = False
            out_lines: list[str] = []
            for line in lines:
                if not z_changed and ('"type":"session"' in line or '"type": "session"' in line):
                    try:
                        ev = json.loads(line)
                        if isinstance(ev, dict) and ev.get("type") == "session":
                            ev["cwd"] = new_norm
                            out_lines.append(json.dumps(ev, ensure_ascii=False, separators=(",", ":")))
                            z_changed = True
                            continue
                    except Exception:
                        pass
                out_lines.append(line)
            if z_changed:
                _snap(zpath)
                zpath.write_bytes(_zstd.compress(("\n".join(out_lines) + "\n").encode("utf-8")))
                touched = True
        except Exception:
            pass

    return touched


def remap_deepseek_paths(
    cfg: dict[str, Any],
    old_path: str,
    new_path: str,
    preserve_workspace_names: bool = True,
    op_id: str | None = None,
    snaps: list[dict[str, Any]] | None = None,
    skipped_keys: set[str] | None = None,
) -> int:
    """Remap all DeepSeek Harness sessions (exact & subpaths) & workspace.json entries from old_path -> new_path."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    old_k = path_key(old_norm)
    if not old_k or old_k == path_key(new_norm):
        return 0

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    updated_count = 0
    seen_sids: set[str] = set()

    def _safe_target(raw_cwd: str) -> str | None:
        cur = normalize_path(raw_cwd)
        if not cur:
            return None
        if skipped_keys and any(is_subpath(cur, sk) for sk in skipped_keys):
            return None
        return _remap_prefix(cur, old_norm, new_norm)

    if pc_dir.is_dir():
        for pf in pc_dir.glob("*.json"):
            seen_sids.add(pf.stem)
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cur_cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                mapped = _safe_target(cur_cwd)
                if mapped:
                    if remap_single_deepseek_session(cfg, pf.stem, mapped, op_id=op_id, snaps=snaps):
                        updated_count += 1
            except Exception:
                continue

    # Fallback for any .zstd session missing from session_projcache
    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    for sid, zpath in _index_deepseek_zstd_paths(sessions_dir).items():
        if sid in seen_sids or not zpath.is_file():
            continue
        try:
            for line in _read_dsh_zstd_lines(zpath)[:30]:
                if '"type":"session"' not in line and '"type": "session"' not in line:
                    continue
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("type") == "session" and ev.get("cwd"):
                    mapped = _safe_target(str(ev["cwd"]))
                    if mapped and remap_single_deepseek_session(cfg, sid, mapped, op_id=op_id, snaps=snaps):
                        updated_count += 1
                    break
        except Exception:
            continue

    # Also update ~/.dsh/storages/workspace.json
    ws_path = data_dir / "storages" / "workspace.json"
    if ws_path.is_file():
        try:
            ws = json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
            tables = ws.get("tables") or {}
            wmap = tables.get("workspaces") or {}
            ws_changed = False
            for _wid, wobj in wmap.items():
                if not isinstance(wobj, dict):
                    continue
                old_wpath = str(wobj.get("path") or "")
                mapped = _safe_target(old_wpath)
                if mapped:
                    old_folder_name = Path(normalize_path(old_wpath)).name
                    wobj["path"] = mapped
                    if not preserve_workspace_names or not wobj.get("title") or wobj.get("title") == old_folder_name:
                        wobj["title"] = Path(mapped).name
                    ws_changed = True
            if ws_changed:
                if op_id and snaps is not None:
                    from .journal import snapshot_files
                    snaps.extend(snapshot_files(op_id, [str(ws_path)]))
                ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return updated_count


def set_deepseek_project_archived(
    cfg: dict[str, Any],
    project_paths: list[str],
    archived: bool,
    op_id: str | None = None,
    snaps: list[dict[str, Any]] | None = None,
    remove_workspace_on_sleep: bool = True,
    restore_workspace_meta: dict[str, str] | None = None,
) -> int:
    """Archive/unarchive all DeepSeek sessions matching project_paths in ~/.dsh/storages/workspace.json."""
    import uuid as _uuid

    norm_targets = [normalize_path(p) for p in project_paths if p and normalize_path(p)]
    if not norm_targets:
        return 0

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    ws_path = data_dir / "storages" / "workspace.json"
    if not data_dir.is_dir():
        return 0

    matched_sids: list[str] = []
    seen_sids: set[str] = set()

    def _matches_any(raw_cwd: str) -> bool:
        cur = normalize_path(raw_cwd)
        return bool(cur and any(is_subpath(cur, t) for t in norm_targets))

    if pc_dir.is_dir():
        for pf in sorted(pc_dir.glob("*.json")):
            seen_sids.add(pf.stem)
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cur_cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                if _matches_any(cur_cwd):
                    matched_sids.append(pf.stem)
            except Exception:
                continue

    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    for sid, zpath in _index_deepseek_zstd_paths(sessions_dir).items():
        if sid in seen_sids or not zpath.is_file():
            continue
        try:
            for line in _read_dsh_zstd_lines(zpath)[:30]:
                if '"type":"session"' not in line and '"type": "session"' not in line:
                    continue
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("type") == "session" and _matches_any(str(ev.get("cwd") or "")):
                    matched_sids.append(sid)
                    break
        except Exception:
            continue

    if not ws_path.is_file() and not (not archived and restore_workspace_meta and matched_sids):
        return 0

    ws = (
        json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
        if ws_path.is_file()
        else {
            "unit": {"name": "workspace", "version": 2},
            "global": {"initialized": True, "workspaceIds": [], "archivedSessionIds": [], "pinnedSessionIds": []},
            "tables": {"workspaces": {}},
        }
    )
    g = ws.setdefault("global", {})
    arch_ids: list[str] = [str(x) for x in (g.get("archivedSessionIds") or []) if x]
    pinned_ids: list[str] = [str(x) for x in (g.get("pinnedSessionIds") or []) if x]
    ws_ids: list[str] = [str(x) for x in (g.get("workspaceIds") or []) if x]
    wmap: dict[str, Any] = ws.setdefault("tables", {}).setdefault("workspaces", {})

    matched_set = set(matched_sids)
    changed_count = 0
    ws_dirty = False

    if archived:
        arch_set = set(arch_ids)
        for sid in matched_sids:
            if sid not in arch_set:
                arch_ids.append(sid)
                arch_set.add(sid)
                changed_count += 1
                ws_dirty = True
        new_pinned = [x for x in pinned_ids if x not in matched_set]
        if len(new_pinned) != len(pinned_ids):
            g["pinnedSessionIds"] = new_pinned
            ws_dirty = True
        g["archivedSessionIds"] = arch_ids

        if remove_workspace_on_sleep:
            removed_wids: set[str] = set()
            for wid in list(wmap.keys()):
                wobj = wmap.get(wid)
                if isinstance(wobj, dict) and _matches_any(str(wobj.get("path") or "")):
                    wmap.pop(wid, None)
                    removed_wids.add(wid)
                    ws_dirty = True
            if removed_wids:
                g["workspaceIds"] = [wid for wid in ws_ids if wid not in removed_wids]
    else:
        new_arch = [x for x in arch_ids if x not in matched_set]
        changed_count = len(arch_ids) - len(new_arch)
        if changed_count > 0:
            g["archivedSessionIds"] = new_arch
            ws_dirty = True
        if restore_workspace_meta and restore_workspace_meta.get("path"):
            rpath = normalize_path(restore_workspace_meta["path"])
            rpk = path_key(rpath)
            rtitle = restore_workspace_meta.get("title") or Path(rpath).name
            found_wid = ""
            for wid, wobj in wmap.items():
                if isinstance(wobj, dict) and path_key(normalize_path(str(wobj.get("path") or ""))) == rpk:
                    found_wid = wid
                    break
            now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            if found_wid:
                cur_sids = list(wmap[found_wid].get("sessionIds") or [])
                for sid in matched_sids:
                    if sid not in cur_sids:
                        cur_sids.append(sid)
                        ws_dirty = True
                wmap[found_wid]["sessionIds"] = cur_sids
                wmap[found_wid]["updatedAt"] = now_iso
                if found_wid not in ws_ids:
                    ws_ids.append(found_wid)
                    g["workspaceIds"] = ws_ids
                    ws_dirty = True
            else:
                new_wid = str(_uuid.uuid4())
                wmap[new_wid] = {
                    "path": rpath,
                    "title": rtitle,
                    "sessionIds": matched_sids,
                    "createdAt": now_iso,
                    "updatedAt": now_iso,
                }
                ws_ids.append(new_wid)
                g["workspaceIds"] = ws_ids
                ws_dirty = True

    if ws_dirty:
        if op_id and snaps is not None and ws_path.is_file():
            from .journal import snapshot_files
            snaps.extend(snapshot_files(op_id, [str(ws_path)]))
        ws_path.parent.mkdir(parents=True, exist_ok=True)
        ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")

    return changed_count


def purge_deepseek_project(cfg: dict[str, Any], project_path: str) -> int:
    """Permanently delete DeepSeek sessions (projcache + zstd) and workspace entries matching project_path."""
    norm_p = normalize_path(project_path)
    if not norm_p:
        return 0

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    ws_path = data_dir / "storages" / "workspace.json"
    if not data_dir.is_dir():
        return 0

    zstd_map = _index_deepseek_zstd_paths(sessions_dir)
    matched_sids: list[str] = []
    seen_sids: set[str] = set()

    if pc_dir.is_dir():
        for pf in list(pc_dir.glob("*.json")):
            seen_sids.add(pf.stem)
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cur_cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                cur = normalize_path(cur_cwd)
                if cur and is_subpath(cur, norm_p):
                    matched_sids.append(pf.stem)
                    try:
                        pf.unlink()
                    except OSError:
                        pass
            except Exception:
                continue

    for sid, zpath in list(zstd_map.items()):
        if sid in seen_sids or not zpath.is_file():
            continue
        try:
            for line in _read_dsh_zstd_lines(zpath)[:30]:
                if '"type":"session"' not in line and '"type": "session"' not in line:
                    continue
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("type") == "session" and ev.get("cwd"):
                    cur = normalize_path(str(ev["cwd"]))
                    if cur and is_subpath(cur, norm_p):
                        matched_sids.append(sid)
                    break
        except Exception:
            continue

    for sid in matched_sids:
        zp = zstd_map.get(sid)
        if zp and zp.is_file():
            try:
                zp.unlink()
            except OSError:
                pass

    matched_set = set(matched_sids)
    if ws_path.is_file():
        try:
            ws = json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
            g = ws.setdefault("global", {})
            wmap = ws.setdefault("tables", {}).setdefault("workspaces", {})
            ws_dirty = False

            if matched_set:
                for list_key in ("archivedSessionIds", "pinnedSessionIds"):
                    cur_list = g.get(list_key)
                    if isinstance(cur_list, list):
                        filtered = [x for x in cur_list if x not in matched_set]
                        if len(filtered) != len(cur_list):
                            g[list_key] = filtered
                            ws_dirty = True

            removed_wids: set[str] = set()
            for wid in list(wmap.keys()):
                wobj = wmap.get(wid)
                if not isinstance(wobj, dict):
                    continue
                wp = normalize_path(str(wobj.get("path") or ""))
                if wp and is_subpath(wp, norm_p):
                    wmap.pop(wid, None)
                    removed_wids.add(wid)
                    ws_dirty = True
                elif matched_set and isinstance(wobj.get("sessionIds"), list):
                    s_filtered = [x for x in wobj["sessionIds"] if x not in matched_set]
                    if len(s_filtered) != len(wobj["sessionIds"]):
                        wobj["sessionIds"] = s_filtered
                        ws_dirty = True

            if removed_wids and isinstance(g.get("workspaceIds"), list):
                g["workspaceIds"] = [wid for wid in g["workspaceIds"] if wid not in removed_wids]
                ws_dirty = True

            if ws_dirty:
                ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return len(matched_set)


def reconcile_deepseek_workspace_sidebar(
    cfg: dict[str, Any],
    active_projects: list[dict[str, Any]],
) -> dict[str, int]:
    """Align ~/.dsh/storages/workspace.json so DeepSeek Desktop sidebar shows clean renamed unified projects."""
    import uuid as _uuid

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    ws_path = data_dir / "storages" / "workspace.json"
    if not data_dir.is_dir():
        return {"workspaces": 0, "sessions_bound": 0}

    ws = (
        json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
        if ws_path.is_file()
        else {"unit": {"name": "workspace", "version": 2}, "global": {"initialized": True, "workspaceIds": [], "archivedSessionIds": [], "pinnedSessionIds": []}, "tables": {"workspaces": {}}}
    )
    old_wmap = (ws.get("tables") or {}).get("workspaces") or {}
    existing_id_by_pk: dict[str, str] = {}
    existing_created_by_pk: dict[str, str] = {}
    for wid, wobj in old_wmap.items():
        if isinstance(wobj, dict) and wobj.get("path"):
            pk = path_key(normalize_path(str(wobj["path"])))
            if pk and pk not in existing_id_by_pk:
                existing_id_by_pk[pk] = wid
                existing_created_by_pk[pk] = str(wobj.get("createdAt") or "")

    # Gather every DeepSeek session's current cwd from projcache
    sessions_by_pk: dict[str, list[tuple[float, str]]] = {}
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    if pc_dir.is_dir():
        for pf in pc_dir.glob("*.json"):
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                ts = _parse_ts(((rows.get("timeContext") or {}).get("val") or {}).get("lastMessageTime") or ident.get("createdAt"))
                pk = path_key(normalize_path(cwd))
                if pk:
                    sessions_by_pk.setdefault(pk, []).append((ts, pf.stem))
            except Exception:
                continue

    now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    new_wmap: dict[str, Any] = {}
    new_wids: list[str] = []
    bound = 0

    for p in active_projects:
        np = normalize_path(p["path"])
        pk = path_key(np)
        wid = existing_id_by_pk.get(pk) or str(_uuid.uuid4())
        s_list = [sid for _, sid in sorted(sessions_by_pk.get(pk, []), key=lambda x: x[0], reverse=True)]
        bound += len(s_list)
        new_wmap[wid] = {
            "path": np,
            "title": p.get("display_name") or p.get("folder_name") or Path(np).name,
            "sessionIds": s_list,
            "createdAt": existing_created_by_pk.get(pk) or now_iso,
            "updatedAt": now_iso,
        }
        new_wids.append(wid)

    ws.setdefault("global", {})["workspaceIds"] = new_wids
    ws.setdefault("tables", {})["workspaces"] = new_wmap
    ws_path.parent.mkdir(parents=True, exist_ok=True)
    ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"workspaces": len(new_wids), "sessions_bound": bound}

