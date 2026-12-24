"""Fast batch and single-thread token/context telemetry for T3 Code."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .common import _connect_ro, _parse_iso_to_ts, resolve_t3code_paths
from .reader import read_t3code_messages

# ---------------------------------------------------------------------------
# Fast Batch & Single-Thread Token / Context Telemetry
# ---------------------------------------------------------------------------

def extract_t3code_batch_telemetry(cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Fast single-pass token/context estimation for all T3 Code threads."""
    _, _, state_db, _ = resolve_t3code_paths(cfg)
    con = _connect_ro(state_db)
    if not con:
        return {}

    result: dict[str, dict[str, Any]] = {}
    try:
        tbls = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "orchestration_v2_projection_threads" not in tbls:
            return {}

        ctx_usage_map: dict[str, dict[str, Any]] = {}
        if "orchestration_v2_projection_provider_threads" in tbls:
            for r in con.execute("SELECT thread_id, payload_json FROM orchestration_v2_projection_provider_threads").fetchall():
                try:
                    p = json.loads(r["payload_json"] or "{}")
                    cu = p.get("contextUsage")
                    if isinstance(cu, dict):
                        ctx_usage_map[str(r["thread_id"])] = cu
                except Exception:
                    pass

        for r in con.execute(
            "SELECT thread_id, default_provider, payload_json FROM orchestration_v2_projection_threads WHERE deleted_at IS NULL"
        ).fetchall():
            tid = str(r["thread_id"])
            try:
                tp = json.loads(r["payload_json"] or "{}")
            except Exception:
                tp = {}
            model = str(((tp.get("modelSelection") or {}).get("model")) or "")
            if not model:
                prov = str(r["default_provider"] or "").lower()
                model = "claude-sonnet" if "claude" in prov else ("gemini-pro" if "antigravity" in prov else "codex")
            result[f"t3code:{tid}"] = {
                "model": model,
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
            }

        if "orchestration_v2_projection_messages" in tbls:
            for r in con.execute(
                "SELECT thread_id, role, length(payload_json) AS plen FROM orchestration_v2_projection_messages"
            ).fetchall():
                uid = f"t3code:{r['thread_id']}"
                acc = result.get(uid)
                if not acc:
                    continue
                role = str(r["role"] or "").lower()
                # Subtract JSON envelope overhead (~240 bytes) before conservative char/token estimate
                content_est = max(0, int((int(r["plen"] or 0) - 220) / 3.2))
                if role == "user":
                    acc["turns"] += 1
                    acc["new_input_tokens"] += max(20, content_est)
                else:
                    acc["api_calls"] += 1
                    acc["output_tokens"] += max(20, content_est)
                    cur_ctx = acc["new_input_tokens"] + acc["output_tokens"]
                    if acc["start_context"] == 0 and cur_ctx > 0:
                        acc["start_context"] = cur_ctx
                    if cur_ctx > acc["peak_context"]:
                        acc["peak_context"] = cur_ctx
                    acc["current_context"] = cur_ctx

        for tid, cu in ctx_usage_map.items():
            acc = result.get(f"t3code:{tid}")
            if not acc:
                continue
            used = int(cu.get("usedTokens") or cu.get("totalTokens") or 0)
            win = int(cu.get("contextWindow") or cu.get("maxTokens") or 0)
            if used > 0:
                acc["current_context"] = used
                if used > acc["peak_context"]:
                    acc["peak_context"] = used
            if win > 0:
                acc["context_window"] = win
    finally:
        con.close()
    return result


def extract_t3code_raw_telemetry(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    include_trajectory: bool = False,
) -> dict[str, Any]:
    """Single-thread token/context/trajectory telemetry for /api/tokens/detail."""
    tid = str(conv.get("native_id") or "")
    msgs = read_t3code_messages(cfg, tid, max_messages=0)
    new_in = 0
    out_tok = 0
    turns = 0
    api_calls = 0
    start_ctx = 0
    peak_ctx = 0
    current_ctx = 0
    model = str(conv.get("model") or "")
    trajectory: list[dict[str, Any]] = []

    running_ctx = 0
    for m in msgs:
        role = m.get("role", "user")
        txt = m.get("text") or ""
        tok = max(12, int(len(txt) / 3.0))
        if m.get("model") and not model:
            model = str(m["model"])
        if role == "user":
            turns += 1
            new_in += tok
            running_ctx += tok
        else:
            api_calls += 1
            out_tok += tok
            running_ctx += tok
            if start_ctx == 0:
                start_ctx = running_ctx
            if running_ctx > peak_ctx:
                peak_ctx = running_ctx
            current_ctx = running_ctx
            if include_trajectory:
                trajectory.append(
                    {
                        "step": len(trajectory) + 1,
                        "context": running_ctx,
                        "new_input": tok,
                        "cache_read": 0,
                        "output": tok,
                        "ts": str(m.get("timestamp") or ""),
                    }
                )

    if len(trajectory) > 80:
        step = len(trajectory) / 80.0
        trajectory = [trajectory[int(i * step)] for i in range(79)] + [trajectory[-1]]

    return {
        "model": model or "codex",
        "new_input_tokens": new_in,
        "cache_read_tokens": 0,
        "output_tokens": out_tok,
        "reasoning_tokens": 0,
        "api_calls": api_calls,
        "turns": turns,
        "tool_calls": 0,
        "start_context": start_ctx,
        "peak_context": peak_ctx,
        "current_context": current_ctx,
        "context_window": 0,
        "recorded_cost_usd": 0.0,
        "trajectory": trajectory,
    }
