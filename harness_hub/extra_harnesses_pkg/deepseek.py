"""DeepSeek Harness (zstd JSONL) scanner, transcript reader, search, and telemetry."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ..paths import normalize_path, path_key
from .common import _clean_title, _format_tool_trace, _parse_ts, _ts_to_iso

try:
    from compression import zstd as _zstd
except Exception:  # pragma: no cover
    _zstd = None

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


