"""Unified Token, Context Window, and Cost Analytics Engine for Antigravity, Codex, and DeepSeek."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .paths import normalize_path

PRICING_PATH = DATA_DIR / "pricing.json"
TOKEN_CACHE_PATH = DATA_DIR / "token_cache.json"

DEFAULT_PRICING: dict[str, Any] = {
    "usd_to_cny": 7.25,
    "default_currency": "CNY",
    "models": [
        {
            "id": "deepseek",
            "label": "DeepSeek 参考价",
            "match": ["deepseek"],
            "input_per_m": 0.28,
            "cache_read_per_m": 0.028,
            "output_per_m": 0.42,
            "context_window": 128000,
        },
        {
            "id": "gemini-pro",
            "label": "Gemini Pro / Neon 参考价",
            "match": ["gemini-4-neon", "gemini-3-pro", "gemini-2.5-pro", "gemini-pro", "neon"],
            "input_per_m": 1.25,
            "cache_read_per_m": 0.3125,
            "output_per_m": 10.0,
            "context_window": 1000000,
        },
        {
            "id": "gemini-flash",
            "label": "Gemini Flash / Hydrogen 参考价",
            "match": ["gemini-4-hydrogen", "gemini-3-flash", "gemini-2.5-flash", "gemini-flash", "hydrogen", "flash"],
            "input_per_m": 0.30,
            "cache_read_per_m": 0.075,
            "output_per_m": 2.50,
            "context_window": 1000000,
        },
        {
            "id": "codex-gpt",
            "label": "Codex / GPT-5/6 参考价",
            "match": ["gpt-6", "gpt-5", "codex", "o3", "o4"],
            "input_per_m": 1.75,
            "cache_read_per_m": 0.175,
            "output_per_m": 14.0,
            "context_window": 400000,
        },
        {
            "id": "claude-opus",
            "label": "Claude Opus 参考价",
            "match": ["opus"],
            "input_per_m": 5.0,
            "cache_read_per_m": 0.50,
            "output_per_m": 25.0,
            "context_window": 200000,
        },
        {
            "id": "claude-sonnet",
            "label": "Claude Sonnet 参考价",
            "match": ["claude", "sonnet", "haiku"],
            "input_per_m": 3.0,
            "cache_read_per_m": 0.30,
            "output_per_m": 15.0,
            "context_window": 200000,
        },
        {
            "id": "default",
            "label": "通用默认参考价",
            "match": [],
            "input_per_m": 1.25,
            "cache_read_per_m": 0.3125,
            "output_per_m": 10.0,
            "context_window": 200000,
        },
    ],
}


def load_pricing() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not PRICING_PATH.exists():
        save_pricing(DEFAULT_PRICING)
        return json.loads(json.dumps(DEFAULT_PRICING))
    try:
        user_p = json.loads(PRICING_PATH.read_text(encoding="utf-8"))
        if not isinstance(user_p.get("models"), list) or not user_p["models"]:
            user_p["models"] = DEFAULT_PRICING["models"]
        if "usd_to_cny" not in user_p:
            user_p["usd_to_cny"] = DEFAULT_PRICING["usd_to_cny"]
        return user_p
    except Exception:
        return json.loads(json.dumps(DEFAULT_PRICING))


def save_pricing(pricing: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PRICING_PATH.write_text(json.dumps(pricing, ensure_ascii=False, indent=2), encoding="utf-8")


def match_model_pricing(model_name: str, harness: str, pricing: dict[str, Any]) -> dict[str, Any]:
    low = (model_name or "").lower()
    models = pricing.get("models", DEFAULT_PRICING["models"])
    # Guard explicit provider prefixes so e.g. 'deepseek-flash' never matches bare 'flash' in Gemini
    if "deepseek" in low:
        ds = next((m for m in models if m.get("id") == "deepseek"), None)
        if ds:
            return ds
    for m in models:
        for kw in m.get("match", []):
            if kw and kw.lower() in low:
                return m
    # Harness-level sensible defaults when model name is blank
    if harness == "antigravity":
        return next((m for m in models if m["id"] == "gemini-pro"), models[-1])
    if harness == "codex":
        return next((m for m in models if m["id"] == "codex-gpt"), models[-1])
    if harness == "deepseek":
        return next((m for m in models if m["id"] == "deepseek"), models[-1])
    return models[-1]


def _estimate_tokens_from_file(path: str) -> int:
    try:
        if path and os.path.isfile(path):
            sz = os.path.getsize(path)
            return max(0, int(sz / 3.2))
    except OSError:
        pass
    return 0


def _measure_harness_overhead(cfg: dict[str, Any], harness: str) -> dict[str, int]:
    """Measure local static prompt overhead (user rules, skills index, MCP) to build accurate context breakdown."""
    home = Path.home()
    rules_tok = 0
    skills_tok = 0
    skills_count = 0
    mcp_tools_tok = 0
    mcp_servers_count = 0

    if harness == "antigravity":
        rules_tok = _estimate_tokens_from_file(str(home / ".gemini" / "GEMINI.md"))
        for sdir in (
            cfg.get("harnesses", {}).get("antigravity", {}).get("skills_dir", ""),
            str(home / ".agents" / "skills"),
            str(home / ".gemini" / "antigravity" / "builtin" / "skills"),
        ):
            if sdir and os.path.isdir(sdir):
                try:
                    cnt = sum(1 for e in os.scandir(sdir) if e.is_dir())
                    skills_count += cnt
                except OSError:
                    pass
        skills_tok = skills_count * 135
        mcp_cfg = home / ".gemini" / "config" / "mcp_config.json"
        if mcp_cfg.exists():
            try:
                obj = json.loads(mcp_cfg.read_text(encoding="utf-8", errors="ignore"))
                mcp_servers_count = len((obj.get("mcpServers") or {}).keys())
            except Exception:
                pass
        return {
            "rules_tokens": rules_tok,
            "skills_tokens": skills_tok,
            "skills_count": skills_count,
            "system_tools_tokens": 5600,
            "system_prompt_tokens": 3400,
            "mcp_instructions_tokens": mcp_servers_count * 250,
            "mcp_tools_tokens": mcp_tools_tok,
            "mcp_servers_count": mcp_servers_count,
            "compaction_reserve": 33000,
        }

    if harness == "codex":
        rules_tok = _estimate_tokens_from_file(str(home / ".codex" / "AGENTS.md"))
        for sdir in (str(home / ".codex" / "skills"), str(home / ".agents" / "skills")):
            if os.path.isdir(sdir):
                try:
                    skills_count += sum(1 for e in os.scandir(sdir) if e.is_dir())
                except OSError:
                    pass
        skills_tok = skills_count * 110
        return {
            "rules_tokens": rules_tok,
            "skills_tokens": skills_tok,
            "skills_count": skills_count,
            "system_tools_tokens": 4200,
            "system_prompt_tokens": 3000,
            "mcp_instructions_tokens": 0,
            "mcp_tools_tokens": 0,
            "mcp_servers_count": 0,
            "compaction_reserve": 24000,
        }

    if harness == "t3code":
        return {
            "rules_tokens": 0,
            "skills_tokens": 0,
            "skills_count": 0,
            "system_tools_tokens": 4200,
            "system_prompt_tokens": 3000,
            "mcp_instructions_tokens": 0,
            "mcp_tools_tokens": 0,
            "mcp_servers_count": 0,
            "compaction_reserve": 24000,
        }

    # DeepSeek Harness
    rules_tok = _estimate_tokens_from_file(str(home / ".dsh" / "AGENTS.md"))
    dsh_skills = home / ".dsh" / "skills"
    if dsh_skills.is_dir():
        try:
            skills_count = sum(1 for e in os.scandir(dsh_skills) if e.is_dir())
        except OSError:
            pass
    skills_tok = skills_count * 95
    try:
        from .extra_harnesses import parse_dsh_cordis_mcps
        mcp_servers_count = len(parse_dsh_cordis_mcps(home / ".dsh" / "cordis.patch.yml"))
    except Exception:
        mcp_servers_count = 0
    return {
        "rules_tokens": rules_tok,
        "skills_tokens": skills_tok,
        "skills_count": skills_count,
        "system_tools_tokens": 3800,
        "system_prompt_tokens": 2800,
        "mcp_instructions_tokens": mcp_servers_count * 220,
        "mcp_tools_tokens": mcp_tools_tok,
        "mcp_servers_count": mcp_servers_count,
        "compaction_reserve": 20000,
    }


def _compute_cost_and_breakdown(
    raw: dict[str, Any],
    harness: str,
    pricing: dict[str, Any],
    overhead: dict[str, int],
) -> dict[str, Any]:
    """Enrich raw token telemetry with cost, cache savings, context breakdown, and next-turn estimates."""
    model_name = raw.get("model", "")
    p = match_model_pricing(model_name, harness, pricing)
    rate_cny = float(pricing.get("usd_to_cny", 7.25))

    new_in = int(raw.get("new_input_tokens", 0))
    cache_read = int(raw.get("cache_read_tokens", 0))
    output_tok = int(raw.get("output_tokens", 0))
    reasoning_tok = int(raw.get("reasoning_tokens", 0))
    total_prompt = new_in + cache_read
    total_tokens = total_prompt + output_tok

    p_in = float(p.get("input_per_m", 1.25))
    p_cache = float(p.get("cache_read_per_m", 0.3125))
    p_out = float(p.get("output_per_m", 10.0))

    new_input_cost_usd = (new_in * p_in) / 1_000_000.0
    cache_read_cost_usd = (cache_read * p_cache) / 1_000_000.0
    output_cost_usd = (output_tok * p_out) / 1_000_000.0
    computed_total_usd = new_input_cost_usd + cache_read_cost_usd + output_cost_usd

    recorded_usd = float(raw.get("recorded_cost_usd", 0.0) or 0.0)
    # Prefer computed breakdown so sub-items always add up cleanly; record native cost too
    cost_usd = computed_total_usd if computed_total_usd > 0 else recorded_usd
    cache_saved_usd = max(0.0, (cache_read * max(0.0, p_in - p_cache)) / 1_000_000.0)
    cache_hit_pct = round((cache_read / total_prompt) * 100.0, 1) if total_prompt > 0 else 0.0

    api_calls = int(raw.get("api_calls", 0))
    turns = int(raw.get("turns", 0))
    avg_step_usd = (cost_usd / api_calls) if api_calls > 0 else 0.0

    ctx_win = int(raw.get("context_window") or p.get("context_window") or 200000)
    current_ctx = int(raw.get("current_context", 0))
    peak_ctx = int(raw.get("peak_context", current_ctx))
    start_ctx = int(raw.get("start_context", 0))
    ctx_used_pct = round(min(100.0, (current_ctx / ctx_win) * 100.0), 1) if ctx_win > 0 else 0.0
    ctx_remaining = max(0, ctx_win - current_ctx)

    # Estimate cost of 1 additional turn at current context size (assuming typical 90% cache hit + 1K new + 1K output)
    est_next_cache = current_ctx * 0.90
    est_next_new = current_ctx * 0.10 + 1500
    est_next_out = 1500
    est_next_turn_usd = (est_next_new * p_in + est_next_cache * p_cache + est_next_out * p_out) / 1_000_000.0

    # Context Composition Breakdown (clamped so static parts never exceed current_ctx!)
    if current_ctx > 0:
        sys_prompt = min(overhead["system_prompt_tokens"], int(current_ctx * 0.15))
        sys_tools = min(overhead["system_tools_tokens"], int(current_ctx * 0.18))
        rules_t = min(overhead["rules_tokens"], int(current_ctx * 0.18))
        skills_t = min(overhead["skills_tokens"], int(current_ctx * 0.25))
        mcp_inst = min(overhead["mcp_instructions_tokens"], int(current_ctx * 0.05))
        mcp_tools = min(overhead["mcp_tools_tokens"], int(current_ctx * 0.08))
        static_sum = sys_prompt + sys_tools + rules_t + skills_t + mcp_inst + mcp_tools
        if static_sum > current_ctx:
            scale = (current_ctx * 0.65) / max(1, static_sum)
            sys_prompt = int(sys_prompt * scale)
            sys_tools = int(sys_tools * scale)
            rules_t = int(rules_t * scale)
            skills_t = int(skills_t * scale)
            mcp_inst = int(mcp_inst * scale)
            mcp_tools = int(mcp_tools * scale)
            static_sum = sys_prompt + sys_tools + rules_t + skills_t + mcp_inst + mcp_tools
        messages_t = max(0, current_ctx - static_sum)
    else:
        sys_prompt = sys_tools = rules_t = skills_t = mcp_inst = mcp_tools = messages_t = 0

    reserve_t = min(overhead["compaction_reserve"], ctx_win)
    context_breakdown = [
        {"key": "messages", "label": "消息与工具输出", "color": "#f97316", "tokens": messages_t, "pct": round((messages_t / ctx_win) * 100, 1) if ctx_win else 0},
        {"key": "skills", "label": "技能索引", "color": "#06b6d4", "tokens": skills_t, "pct": round((skills_t / ctx_win) * 100, 1) if ctx_win else 0},
        {"key": "rules", "label": "用户规则", "color": "#ec4899", "tokens": rules_t, "pct": round((rules_t / ctx_win) * 100, 1) if ctx_win else 0},
        {"key": "sys_tools", "label": "系统工具", "color": "#eab308", "tokens": sys_tools, "pct": round((sys_tools / ctx_win) * 100, 1) if ctx_win else 0},
        {"key": "sys_prompt", "label": "系统提示词", "color": "#8b5cf6", "tokens": sys_prompt, "pct": round((sys_prompt / ctx_win) * 100, 1) if ctx_win else 0},
        {"key": "mcp_inst", "label": "MCP 服务器指令", "color": "#3b82f6", "tokens": mcp_inst, "pct": round((mcp_inst / ctx_win) * 100, 1) if ctx_win else 0},
        {"key": "mcp_tools", "label": "MCP 工具", "color": "#22c55e", "tokens": mcp_tools, "pct": round((mcp_tools / ctx_win) * 100, 1) if ctx_win else 0},
        {"key": "reserve", "label": "压缩预留", "color": "#94a3b8", "tokens": reserve_t, "pct": round((reserve_t / ctx_win) * 100, 1) if ctx_win else 0, "is_reserve": True},
    ]

    return {
        "model": model_name or p["label"],
        "pricing_label": p["label"],
        "pricing_id": p["id"],
        "usd_to_cny": rate_cny,
        "api_calls": api_calls,
        "turns": turns,
        "tool_calls": int(raw.get("tool_calls", 0)),
        "new_input_tokens": new_in,
        "cache_read_tokens": cache_read,
        "total_prompt_tokens": total_prompt,
        "output_tokens": output_tok,
        "reasoning_tokens": reasoning_tok,
        "total_tokens": total_tokens,
        "cache_hit_pct": cache_hit_pct,
        "current_context": current_ctx,
        "peak_context": peak_ctx,
        "start_context": start_ctx,
        "context_window": ctx_win,
        "context_used_pct": ctx_used_pct,
        "context_remaining": ctx_remaining,
        "cost_usd": round(cost_usd, 6),
        "cost_cny": round(cost_usd * rate_cny, 4),
        "recorded_cost_usd": round(recorded_usd, 6),
        "new_input_cost_usd": round(new_input_cost_usd, 6),
        "new_input_cost_cny": round(new_input_cost_usd * rate_cny, 4),
        "cache_read_cost_usd": round(cache_read_cost_usd, 6),
        "cache_read_cost_cny": round(cache_read_cost_usd * rate_cny, 4),
        "output_cost_usd": round(output_cost_usd, 6),
        "output_cost_cny": round(output_cost_usd * rate_cny, 4),
        "cache_saved_usd": round(cache_saved_usd, 6),
        "cache_saved_cny": round(cache_saved_usd * rate_cny, 4),
        "avg_step_cost_usd": round(avg_step_usd, 6),
        "avg_step_cost_cny": round(avg_step_usd * rate_cny, 4),
        "est_next_turn_usd": round(est_next_turn_usd, 6),
        "est_next_turn_cny": round(est_next_turn_usd * rate_cny, 4),
        "context_breakdown": context_breakdown,
        "trajectory": raw.get("trajectory", []),
        "meta_counts": {
            "skills": overhead["skills_count"],
            "mcp_servers": overhead["mcp_servers_count"],
            "rules": 1 if overhead["rules_tokens"] > 0 else 0,
        },
    }


# ---------------------------------------------------------------------------
# Per-Harness Raw Telemetry Extractors
# ---------------------------------------------------------------------------

def _extract_antigravity_raw(transcript_path: str, include_trajectory: bool = True) -> dict[str, Any]:
    new_in = 0
    cache_read = 0
    output_tok = 0
    api_calls = 0
    turns = 0
    turn_ctx_count = 0
    tool_calls = 0
    model = ""
    start_ctx = 0
    peak_ctx = 0
    current_ctx = 0
    trajectory: list[dict[str, Any]] = []

    if transcript_path and os.path.exists(transcript_path):
        try:
            with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    t = obj.get("type", "")
                    if t == "USER_INPUT":
                        turns += 1
                    elif t == "PLANNER_RESPONSE":
                        in_t = int(obj.get("input_tokens") or 0)
                        cr_t = int(obj.get("cache_read_tokens") or 0)
                        out_t = int(obj.get("output_tokens") or 0)
                        if obj.get("model"):
                            model = str(obj["model"])
                        if in_t > 0 or cr_t > 0 or out_t > 0:
                            api_calls += 1
                            new_in += in_t
                            cache_read += cr_t
                            output_tok += out_t
                            ctx = in_t + cr_t
                            if start_ctx == 0 and ctx > 0:
                                start_ctx = ctx
                            if ctx > peak_ctx:
                                peak_ctx = ctx
                            if ctx > 0:
                                current_ctx = ctx
                            if include_trajectory:
                                trajectory.append(
                                    {
                                        "step": api_calls,
                                        "context": ctx,
                                        "new_input": in_t,
                                        "cache_read": cr_t,
                                        "output": out_t,
                                        "ts": obj.get("created_at", ""),
                                    }
                                )
                    elif t not in ("CHECKPOINT", "EPHEMERAL_MESSAGE", ""):
                        tool_calls += 1
        except Exception:
            pass

    # Downsample trajectory if huge (> 80 points)
    if len(trajectory) > 80:
        step = len(trajectory) / 80.0
        trajectory = [trajectory[int(i * step)] for i in range(79)] + [trajectory[-1]]

    return {
        "model": model,
        "new_input_tokens": new_in,
        "cache_read_tokens": cache_read,
        "output_tokens": output_tok,
        "reasoning_tokens": 0,
        "api_calls": api_calls,
        "turns": turns,
        "tool_calls": tool_calls,
        "start_context": start_ctx,
        "peak_context": peak_ctx,
        "current_context": current_ctx,
        "context_window": 0,
        "recorded_cost_usd": 0.0,
        "trajectory": trajectory,
    }


def _extract_codex_raw(rollout_path: str, fallback_tokens: int = 0, fallback_model: str = "", include_trajectory: bool = True) -> dict[str, Any]:
    new_in = 0
    cache_read = 0
    output_tok = 0
    reasoning_tok = 0
    api_calls = 0
    turns = 0
    turn_ctx_count = 0
    tool_calls = 0
    model = fallback_model or ""
    ctx_win = 0
    start_ctx = 0
    peak_ctx = 0
    current_ctx = 0
    trajectory: list[dict[str, Any]] = []
    last_total_seen = -1

    if rollout_path and os.path.exists(rollout_path):
        from .adapters import open_codex_rollout

        is_zst = rollout_path.lower().endswith(".zst")
        try:
            fsize = os.path.getsize(rollout_path)
            # Ultra-fast tail seek for overview mode on large (>2MB) UNCOMPRESSED Codex rollout files:
            # The last token_count event already stores exact cumulative total_token_usage + current context!
            if not include_trajectory and not is_zst and fsize > 2 * 1024 * 1024:
                with open(rollout_path, "rb") as f:
                    for tail_bytes in (524288, 4 * 1024 * 1024, 16 * 1024 * 1024):
                        tail_offset = max(0, fsize - tail_bytes)
                        f.seek(tail_offset)
                        chunk = f.read()
                        found_any = False
                        for raw_line in chunk.splitlines():
                            if b'"token_count"' not in raw_line:
                                continue
                            try:
                                obj = json.loads(raw_line.decode("utf-8", errors="replace"))
                            except Exception:
                                continue
                            p = obj.get("payload")
                            if not isinstance(p, dict) or p.get("type") != "token_count":
                                continue
                            info = p.get("info")
                            if not isinstance(info, dict):
                                continue
                            if info.get("model_context_window"):
                                ctx_win = int(info["model_context_window"])
                            tot = info.get("total_token_usage") or {}
                            last = info.get("last_token_usage") or {}
                            tot_in = int(tot.get("input_tokens") or 0)
                            tot_cached = int(tot.get("cached_input_tokens") or 0)
                            if tot_in > 0 or int(tot.get("output_tokens") or 0) > 0:
                                found_any = True
                                new_in = max(0, tot_in - tot_cached)
                                cache_read = tot_cached
                                output_tok = int(tot.get("output_tokens") or 0)
                                reasoning_tok = int(tot.get("reasoning_output_tokens") or 0)
                                ctx = int(last.get("input_tokens") or 0)
                                if ctx > 0:
                                    current_ctx = ctx
                                    if ctx > peak_ctx:
                                        peak_ctx = ctx
                                    api_calls += 1
                        if found_any or tail_offset == 0:
                            break
            else:
                with open_codex_rollout(rollout_path, text=False) as f:
                    for raw_line in f:
                        if (
                            b'"token_count"' not in raw_line
                            and b'"user_message"' not in raw_line
                            and b'"function_call"' not in raw_line
                            and b'"custom_tool_call"' not in raw_line
                            and b'"turn_context"' not in raw_line
                        ):
                            continue
                        try:
                            obj = json.loads(raw_line.decode("utf-8", errors="replace"))
                        except Exception:
                            continue
                        otype = obj.get("type", "")
                        p = obj.get("payload")
                        if not isinstance(p, dict):
                            continue
                        if otype == "turn_context":
                            turn_ctx_count += 1
                            if p.get("model"):
                                model = str(p["model"])
                        elif otype == "response_item" and p.get("type") in ("function_call", "custom_tool_call"):
                            tool_calls += 1
                        elif otype == "event_msg":
                            pt = p.get("type")
                            if pt == "user_message":
                                turns += 1
                            elif pt == "token_count":
                                info = p.get("info")
                                if not isinstance(info, dict):
                                    continue
                                if info.get("model_context_window"):
                                    ctx_win = int(info["model_context_window"])
                                tot = info.get("total_token_usage") or {}
                                last = info.get("last_token_usage") or {}
                                tot_sum = int(tot.get("total_tokens") or 0)
                                if tot_sum == last_total_seen:
                                    continue
                                last_total_seen = tot_sum

                                tot_in = int(tot.get("input_tokens") or 0)
                                tot_cached = int(tot.get("cached_input_tokens") or 0)
                                new_in = max(0, tot_in - tot_cached)
                                cache_read = tot_cached
                                output_tok = int(tot.get("output_tokens") or 0)
                                reasoning_tok = int(tot.get("reasoning_output_tokens") or 0)

                                ctx = int(last.get("input_tokens") or 0)
                                if ctx > 0:
                                    api_calls += 1
                                    if start_ctx == 0:
                                        start_ctx = ctx
                                    if ctx > peak_ctx:
                                        peak_ctx = ctx
                                    current_ctx = ctx
                                    if include_trajectory:
                                        l_cached = int(last.get("cached_input_tokens") or 0)
                                        trajectory.append(
                                            {
                                                "step": api_calls,
                                                "context": ctx,
                                                "new_input": max(0, ctx - l_cached),
                                                "cache_read": l_cached,
                                                "output": int(last.get("output_tokens") or 0),
                                                "ts": obj.get("timestamp", ""),
                                            }
                                        )
        except Exception:
            pass

    if turns == 0 and turn_ctx_count > 0:
        turns = turn_ctx_count

    if new_in == 0 and cache_read == 0 and output_tok == 0 and fallback_tokens > 0:
        new_in = int(fallback_tokens * 0.2)
        cache_read = int(fallback_tokens * 0.75)
        output_tok = int(fallback_tokens * 0.05)

    if len(trajectory) > 80:
        step = len(trajectory) / 80.0
        trajectory = [trajectory[int(i * step)] for i in range(79)] + [trajectory[-1]]

    return {
        "model": model,
        "new_input_tokens": new_in,
        "cache_read_tokens": cache_read,
        "output_tokens": output_tok,
        "reasoning_tokens": reasoning_tok,
        "api_calls": api_calls,
        "turns": turns,
        "tool_calls": tool_calls,
        "start_context": start_ctx,
        "peak_context": peak_ctx,
        "current_context": current_ctx,
        "context_window": ctx_win,
        "recorded_cost_usd": 0.0,
        "trajectory": trajectory,
    }


def _extract_cherry_raw(db_path: str, kind: str, native_id: str, include_trajectory: bool = True) -> dict[str, Any]:
    new_in = 0
    cache_read = 0
    output_tok = 0
    reasoning_tok = 0
    recorded_usd = 0.0
    api_calls = 0
    turns = 0
    turn_ctx_count = 0
    tool_calls = 0
    model = ""
    start_ctx = 0
    peak_ctx = 0
    current_ctx = 0
    trajectory: list[dict[str, Any]] = []

    if db_path and os.path.exists(db_path):
        try:
            con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True, timeout=5.0)
            con.row_factory = sqlite3.Row
            tbl = "agent_session_message" if kind == "agent_session" else "message"
            id_col = "session_id" if kind == "agent_session" else "topic_id"
            rows = con.execute(
                f'SELECT role, model_id, stats, created_at FROM "{tbl}" WHERE "{id_col}" = ? AND role IN (\'user\', \'assistant\') ORDER BY created_at ASC',
                (native_id,),
            ).fetchall()
            con.close()
            for r in rows:
                if r["role"] == "user":
                    turns += 1
                    continue
                if r["model_id"]:
                    model = str(r["model_id"])
                st_str = r["stats"]
                if not st_str:
                    continue
                try:
                    st = json.loads(st_str)
                except Exception:
                    continue
                in_tot = int(st.get("inputTokens") or 0)
                out_t = int(st.get("outputTokens") or 0)
                ind = st.get("inputTokenDetails") or {}
                outd = st.get("outputTokenDetails") or {}
                cr_t = int(ind.get("cacheReadTokens") or 0)
                nc_t = int(ind.get("noCacheTokens") if ind.get("noCacheTokens") is not None else max(0, in_tot - cr_t))
                rs_t = int(outd.get("reasoningTokens") or 0)
                req_cnt = int(st.get("requestCount") or (1 if (in_tot or out_t) else 0))

                if in_tot > 0 or out_t > 0:
                    api_calls += max(1, req_cnt)
                    new_in += nc_t
                    cache_read += cr_t
                    output_tok += out_t
                    reasoning_tok += rs_t
                    ctx = int(st.get("contextTokens") or in_tot)
                    if start_ctx == 0 and ctx > 0:
                        start_ctx = ctx
                    if ctx > peak_ctx:
                        peak_ctx = ctx
                    if ctx > 0:
                        current_ctx = ctx
                    for citem in st.get("costs") or []:
                        if isinstance(citem, dict) and citem.get("amount"):
                            amt = float(citem["amount"])
                            if str(citem.get("currency", "USD")).upper() == "CNY":
                                amt /= 7.25
                            recorded_usd += amt
                    if include_trajectory:
                        trajectory.append(
                            {
                                "step": len(trajectory) + 1,
                                "context": ctx,
                                "new_input": nc_t,
                                "cache_read": cr_t,
                                "output": out_t,
                                "ts": str(r["created_at"] or ""),
                            }
                        )
        except Exception:
            pass

    if len(trajectory) > 80:
        step = len(trajectory) / 80.0
        trajectory = [trajectory[int(i * step)] for i in range(79)] + [trajectory[-1]]

    return {
        "model": model,
        "new_input_tokens": new_in,
        "cache_read_tokens": cache_read,
        "output_tokens": output_tok,
        "reasoning_tokens": reasoning_tok,
        "api_calls": api_calls,
        "turns": turns,
        "tool_calls": tool_calls,
        "start_context": start_ctx,
        "peak_context": peak_ctx,
        "current_context": current_ctx,
        "context_window": 0,
        "recorded_cost_usd": recorded_usd,
        "trajectory": trajectory,
    }


def _load_cherry_batch_stats(db_path: str) -> dict[str, dict[str, Any]]:
    """Fast single-query batch extractor for ALL Cherry Studio sessions & topics (instant!)."""
    result: dict[str, dict[str, Any]] = {}
    if not db_path or not os.path.exists(db_path):
        return result
    try:
        con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        for prefix, tbl, id_col in (
            ("cherry_agent", "agent_session_message", "session_id"),
            ("cherry_topic", "message", "topic_id"),
        ):
            rows = con.execute(
                f'SELECT "{id_col}" AS sid, role, model_id, stats FROM "{tbl}" WHERE role IN (\'user\', \'assistant\') ORDER BY created_at ASC'
            ).fetchall()
            for r in rows:
                uid = f"{prefix}:{r['sid']}"
                acc = result.setdefault(
                    uid,
                    {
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
                        "context_window": 0,
                        "recorded_cost_usd": 0.0,
                        "trajectory": [],
                    },
                )
                if r["role"] == "user":
                    acc["turns"] += 1
                    continue
                if r["model_id"]:
                    acc["model"] = str(r["model_id"])
                st_str = r["stats"]
                if not st_str:
                    continue
                try:
                    st = json.loads(st_str)
                except Exception:
                    continue
                in_tot = int(st.get("inputTokens") or 0)
                out_t = int(st.get("outputTokens") or 0)
                if in_tot == 0 and out_t == 0:
                    continue
                ind = st.get("inputTokenDetails") or {}
                outd = st.get("outputTokenDetails") or {}
                cr_t = int(ind.get("cacheReadTokens") or 0)
                nc_t = int(ind.get("noCacheTokens") if ind.get("noCacheTokens") is not None else max(0, in_tot - cr_t))
                acc["api_calls"] += max(1, int(st.get("requestCount") or 1))
                acc["new_input_tokens"] += nc_t
                acc["cache_read_tokens"] += cr_t
                acc["output_tokens"] += out_t
                acc["reasoning_tokens"] += int(outd.get("reasoningTokens") or 0)
                ctx = int(st.get("contextTokens") or in_tot)
                if acc["start_context"] == 0 and ctx > 0:
                    acc["start_context"] = ctx
                if ctx > acc["peak_context"]:
                    acc["peak_context"] = ctx
                if ctx > 0:
                    acc["current_context"] = ctx
                for citem in st.get("costs") or []:
                    if isinstance(citem, dict) and citem.get("amount"):
                        amt = float(citem["amount"])
                        if str(citem.get("currency", "USD")).upper() == "CNY":
                            amt /= 7.25
                        acc["recorded_cost_usd"] += amt
        con.close()
    except Exception:
        pass
    return result


# ---------------------------------------------------------------------------
# Public APIs
# ---------------------------------------------------------------------------

def get_conversation_telemetry(cfg: dict[str, Any], conv: dict[str, Any]) -> dict[str, Any]:
    """Get full, live token/context/cost/trajectory telemetry for ONE conversation."""
    pricing = load_pricing()
    harness = conv.get("harness", "")
    overhead = _measure_harness_overhead(cfg, harness)

    if harness == "antigravity":
        tp = conv.get("source_path", "")
        if not tp or not tp.endswith(".jsonl"):
            brain = cfg.get("harnesses", {}).get("antigravity", {}).get("brain_dir", "")
            tp = os.path.join(brain, conv.get("native_id", ""), ".system_generated", "logs", "transcript.jsonl")
        raw = _extract_antigravity_raw(tp, include_trajectory=True)
    elif harness == "codex":
        from .adapters import resolve_codex_rollout_path
        rp = resolve_codex_rollout_path(conv.get("source_path", ""), thread_id=conv.get("native_id", ""), cfg=cfg)
        raw = _extract_codex_raw(
            rp,
            fallback_tokens=int(conv.get("tokens_used") or 0),
            include_trajectory=True,
        )
    elif harness == "deepseek":
        from .extra_harnesses import extract_deepseek_raw_telemetry
        raw = extract_deepseek_raw_telemetry(cfg, conv, include_trajectory=True)
    elif harness == "t3code":
        from .t3code_adapter import extract_t3code_raw_telemetry
        raw = extract_t3code_raw_telemetry(cfg, conv, include_trajectory=True)
    else:
        return {}

    return _compute_cost_and_breakdown(raw, harness, pricing, overhead)


def _load_token_cache(cache_path: Path | None = None) -> dict[str, Any]:
    target = cache_path or TOKEN_CACHE_PATH
    if not target.exists():
        return {}
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_token_cache(cache: dict[str, Any], cache_path: Path | None = None) -> None:
    target = cache_path or TOKEN_CACHE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def get_all_conversations_telemetry(
    cfg: dict[str, Any],
    index: dict[str, Any],
    force_refresh: bool = False,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Compute/cache token, context, and cost telemetry across ALL conversations in all 3 harnesses."""
    pricing = load_pricing()
    cache = {} if force_refresh else _load_token_cache(cache_path)
    overheads = {
        h: _measure_harness_overhead(cfg, h)
        for h in ("antigravity", "codex", "deepseek", "t3code")
    }

    # Also read Codex models & rollout UUID index quickly
    from .adapters import build_codex_rollout_index, resolve_codex_rollout_path
    codex_rollout_index = build_codex_rollout_index(cfg)
    codex_models: dict[str, str] = {}
    cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
    if cx_db and os.path.exists(cx_db):
        try:
            con = sqlite3.connect(f"file:{Path(cx_db).as_posix()}?mode=ro", uri=True, timeout=5.0)
            cols = {c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()}
            if "model" in cols:
                for tid, mdl in con.execute("SELECT id, model FROM threads WHERE model IS NOT NULL").fetchall():
                    codex_models[tid] = str(mdl)
            con.close()
        except Exception:
            pass

    cache_dirty = False
    items: list[dict[str, Any]] = []
    totals = {
        "cost_usd": 0.0,
        "cost_cny": 0.0,
        "cache_saved_usd": 0.0,
        "cache_saved_cny": 0.0,
        "new_input_tokens": 0,
        "cache_read_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "api_calls": 0,
        "conversations_with_data": 0,
    }
    by_harness: dict[str, dict[str, Any]] = {
        h: {"count": 0, "cost_usd": 0.0, "cost_cny": 0.0, "cache_saved_cny": 0.0, "total_tokens": 0}
        for h in ("antigravity", "codex", "deepseek", "t3code")
    }
    by_project: dict[str, dict[str, Any]] = {}

    codex_uid_set = {c["uid"] for c in index.get("conversations", []) if c.get("harness") == "codex"}
    has_t3 = any(c.get("harness") == "t3code" for c in index.get("conversations", []))
    t3_batch: dict[str, dict[str, Any]] = {}
    if has_t3:
        from .t3code_adapter import extract_t3code_batch_telemetry
        t3_batch = extract_t3code_batch_telemetry(cfg)

    for c in index.get("conversations", []):
        uid = c["uid"]
        harness = c["harness"]
        if harness not in by_harness:
            continue

        explicit_mirror_src_uid = ""
        if harness == "t3code":
            nid = str(c.get("native_id") or "")
            if nid.startswith("import:codex:"):
                cand_cx = f"codex:{nid.split(':', 2)[2]}"
                if cand_cx in codex_uid_set:
                    explicit_mirror_src_uid = cand_cx
            if explicit_mirror_src_uid:
                raw = {"model": c.get("model") or "codex"}
            else:
                raw = t3_batch.get(uid) or {"model": c.get("model") or "codex"}
        elif harness == "deepseek":
            from .extra_harnesses import extract_deepseek_raw_telemetry
            pc_path = c.get("projcache_path") or c.get("source_path", "")
            sig = ""
            if pc_path and os.path.exists(pc_path):
                try:
                    st = os.stat(pc_path)
                    sig = f"v2:{int(st.st_mtime)}:{st.st_size}"
                except OSError:
                    sig = ""
            cached_entry = cache.get(uid)
            if cached_entry and cached_entry.get("sig") == sig:
                raw = cached_entry["raw"]
            else:
                raw = extract_deepseek_raw_telemetry(cfg, c, include_trajectory=False)
                cache[uid] = {"sig": sig, "raw": raw}
                cache_dirty = True
        else:
            src_path = c.get("source_path", "")
            if harness == "antigravity" and (not src_path or not src_path.endswith(".jsonl")):
                brain = cfg.get("harnesses", {}).get("antigravity", {}).get("brain_dir", "")
                src_path = os.path.join(brain, c.get("native_id", ""), ".system_generated", "logs", "transcript.jsonl")
            elif harness == "codex":
                src_path = resolve_codex_rollout_path(
                    src_path,
                    thread_id=c.get("native_id", ""),
                    cfg=cfg,
                    rollout_index=codex_rollout_index,
                )
            sig = ""
            if src_path and os.path.exists(src_path):
                try:
                    st = os.stat(src_path)
                    sig = f"v2:{int(st.st_mtime)}:{st.st_size}"
                except OSError:
                    sig = ""

            cached_entry = cache.get(uid)
            if cached_entry and cached_entry.get("sig") == sig:
                raw = cached_entry["raw"]
            else:
                if harness == "antigravity":
                    raw = _extract_antigravity_raw(src_path, include_trajectory=False)
                else:
                    raw = _extract_codex_raw(
                        src_path,
                        fallback_tokens=int(c.get("tokens_used") or 0),
                        fallback_model=codex_models.get(c.get("native_id", ""), ""),
                        include_trajectory=False,
                    )
                cache[uid] = {"sig": sig, "raw": raw}
                cache_dirty = True

        tel = _compute_cost_and_breakdown(raw, harness, pricing, overheads.get(harness) or overheads["deepseek"])
        if tel["total_tokens"] > 0:
            totals["conversations_with_data"] += 1
        totals["cost_usd"] += tel["cost_usd"]
        totals["cost_cny"] += tel["cost_cny"]
        totals["cache_saved_usd"] += tel["cache_saved_usd"]
        totals["cache_saved_cny"] += tel["cache_saved_cny"]
        totals["new_input_tokens"] += tel["new_input_tokens"]
        totals["cache_read_tokens"] += tel["cache_read_tokens"]
        totals["output_tokens"] += tel["output_tokens"]
        totals["total_tokens"] += tel["total_tokens"]
        totals["api_calls"] += tel["api_calls"]

        bh = by_harness[harness]
        bh["count"] += 1
        bh["cost_usd"] += tel["cost_usd"]
        bh["cost_cny"] += tel["cost_cny"]
        bh["cache_saved_cny"] += tel["cache_saved_cny"]
        bh["total_tokens"] += tel["total_tokens"]

        pkey = c.get("project_id") or "__unassigned__"
        plabel = c.get("project_label") or "独立对话"
        bp = by_project.setdefault(pkey, {"project_id": pkey, "project_label": plabel, "count": 0, "cost_cny": 0.0, "cost_usd": 0.0, "total_tokens": 0})
        bp["count"] += 1
        bp["cost_cny"] += tel["cost_cny"]
        bp["cost_usd"] += tel["cost_usd"]
        bp["total_tokens"] += tel["total_tokens"]

        item_dict = {
                "uid": uid,
                "harness": harness,
                "harness_label": c.get("harness_label", harness),
                "title": c.get("title", ""),
                "project_id": c.get("project_id", ""),
                "project_label": plabel,
                "updated_ts": c.get("updated_ts", 0),
                "updated_at": c.get("updated_at", ""),
                "model": tel["model"],
                "pricing_label": tel["pricing_label"],
                "api_calls": tel["api_calls"],
                "turns": tel["turns"],
                "tool_calls": tel["tool_calls"],
                "new_input_tokens": tel["new_input_tokens"],
                "cache_read_tokens": tel["cache_read_tokens"],
                "output_tokens": tel["output_tokens"],
                "total_tokens": tel["total_tokens"],
                "cache_hit_pct": tel["cache_hit_pct"],
                "current_context": tel["current_context"],
                "peak_context": tel["peak_context"],
                "context_window": tel["context_window"],
                "context_used_pct": tel["context_used_pct"],
                "cost_usd": tel["cost_usd"],
                "cost_cny": tel["cost_cny"],
                "cache_saved_usd": tel["cache_saved_usd"],
                "cache_saved_cny": tel["cache_saved_cny"],
        }
        if explicit_mirror_src_uid:
            item_dict["is_mirror"] = True
            item_dict["mirror_source_uid"] = explicit_mirror_src_uid
            item_dict["mirror_source_label"] = "Codex"
        items.append(item_dict)

    if cache_dirty:
        _save_token_cache(cache, cache_path)

    # Link synced mirror conversations (e.g. "[Codex] ...", "[Antigravity] ...") to their canonical
    # source conversation's telemetry as read-only display reference (NEVER double-counted in totals!).
    import re as _re

    _mirror_re = _re.compile(r"^\[(Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS|T3|T3 Code)\]\s*", _re.I)

    def _norm_pfx(title: str) -> str:
        s = _mirror_re.sub("", (title or "").strip()).strip()
        s = _re.sub(r"\s+", " ", s).rstrip("…. ").lower()
        return s[:32]

    orig_by_proj_pfx: dict[tuple[str, str], dict[str, Any]] = {}
    orig_by_pfx: dict[str, dict[str, Any]] = {}
    for it in items:
        t = (it.get("title") or "").strip()
        if it.get("total_tokens", 0) <= 0 or _mirror_re.match(t):
            continue
        pfx = _norm_pfx(t)
        if not pfx:
            continue
        pk = (it.get("project_id") or "", pfx)
        prev = orig_by_proj_pfx.get(pk)
        if prev is None or it["total_tokens"] > prev["total_tokens"]:
            orig_by_proj_pfx[pk] = it
        prev_g = orig_by_pfx.get(pfx)
        if prev_g is None or it["total_tokens"] > prev_g["total_tokens"]:
            orig_by_pfx[pfx] = it

    by_uid_map = {it["uid"]: it for it in items}
    for it in items:
        explicit_uid = it.get("mirror_source_uid")
        if explicit_uid and it.get("total_tokens", 0) == 0:
            src = by_uid_map.get(explicit_uid)
            if src and src.get("total_tokens", 0) > 0:
                it["ref_total_tokens"] = src["total_tokens"]
                it["ref_cache_read_tokens"] = src["cache_read_tokens"]
                it["ref_cache_hit_pct"] = src["cache_hit_pct"]
                it["ref_context_used_pct"] = src["context_used_pct"]
                it["ref_cost_cny"] = src["cost_cny"]
                it["ref_cost_usd"] = src["cost_usd"]
                continue
        t = (it.get("title") or "").strip()
        m = _mirror_re.match(t)
        if not m:
            continue
        it["is_mirror"] = True
        it["mirror_source_label"] = m.group(1)
        if it.get("total_tokens", 0) > 0:
            continue
        pfx = _norm_pfx(t)
        src = orig_by_proj_pfx.get((it.get("project_id") or "", pfx)) or orig_by_pfx.get(pfx)
        if src:
            it["mirror_source_uid"] = src["uid"]
            it["mirror_source_label"] = src.get("harness_label") or m.group(1)
            it["ref_total_tokens"] = src["total_tokens"]
            it["ref_cache_read_tokens"] = src["cache_read_tokens"]
            it["ref_cache_hit_pct"] = src["cache_hit_pct"]
            it["ref_context_used_pct"] = src["context_used_pct"]
            it["ref_cost_cny"] = src["cost_cny"]
            it["ref_cost_usd"] = src["cost_usd"]

    total_prompt = totals["new_input_tokens"] + totals["cache_read_tokens"]
    totals["cache_hit_pct"] = round((totals["cache_read_tokens"] / total_prompt) * 100.0, 1) if total_prompt > 0 else 0.0
    totals["cost_usd"] = round(totals["cost_usd"], 2)
    totals["cost_cny"] = round(totals["cost_cny"], 2)
    totals["cache_saved_usd"] = round(totals["cache_saved_usd"], 2)
    totals["cache_saved_cny"] = round(totals["cache_saved_cny"], 2)

    for h in by_harness.values():
        h["cost_usd"] = round(h["cost_usd"], 2)
        h["cost_cny"] = round(h["cost_cny"], 2)
        h["cache_saved_cny"] = round(h["cache_saved_cny"], 2)

    top_projects = sorted(by_project.values(), key=lambda x: x["cost_cny"], reverse=True)[:12]
    for tp in top_projects:
        tp["cost_cny"] = round(tp["cost_cny"], 2)
        tp["cost_usd"] = round(tp["cost_usd"], 2)

    return {
        "pricing": pricing,
        "totals": totals,
        "by_harness": by_harness,
        "top_projects": top_projects,
        "conversations": items,
        "computed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
