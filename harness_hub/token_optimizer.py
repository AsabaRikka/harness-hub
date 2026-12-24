"""Quantitative Token Consumption Analyzer & Cost-Saving Advisor (Project + Conversation levels).

Computes realistic, non-double-counted token waste diagnostics and actionable optimization advice
from real multi-harness telemetry (context growth curves, cache hit rates, model pricing tiers,
tool-call intensity, static rules/skills/MCP overhead, and project memory coverage).
"""

from __future__ import annotations

import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from .takeover_generator import estimate_takeover_savings
from .token_analytics import get_all_conversations_telemetry, load_pricing

_MIRROR_RE = re.compile(
    r"^\[(Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS|T3|T3 Code)\]\s*",
    re.I,
)
_EXPENSIVE_MODEL_RE = re.compile(r"(opus|gpt-6|gpt-5|pro|neon|o3|o4|codex)", re.I)
_CHEAP_MODEL_RE = re.compile(r"(flash|haiku|mini|deepseek|hydrogen|nano)", re.I)


def _fmt_tok_short(n: float | int) -> str:
    v = float(n or 0)
    if v >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"{v / 1_000:.1f}K"
    return str(int(v))


def _is_expensive_model(model: str, pricing_label: str = "") -> bool:
    hay = f"{model} {pricing_label}"
    if _CHEAP_MODEL_RE.search(hay):
        return False
    return bool(_EXPENSIVE_MODEL_RE.search(hay))


def _estimate_local_static_overhead(cfg: dict[str, Any]) -> dict[str, Any]:
    """Measure real static instruction file sizes (GEMINI.md / AGENTS.md)."""
    if cfg.get("node_id"):
        return {}
    home = Path.home()
    rule_files = [
        ("Antigravity GEMINI.md", home / ".gemini" / "GEMINI.md"),
        ("Codex AGENTS.md", home / ".codex" / "AGENTS.md"),
        ("DeepSeek AGENTS.md", home / ".dsh" / "AGENTS.md"),
    ]
    heavy_rules: list[dict[str, Any]] = []
    for label, p in rule_files:
        if p.is_file():
            try:
                size = p.stat().st_size
                # Rough Chinese+ASCII token estimate (~0.55 tokens per UTF-8 byte)
                est_tokens = int(size * 0.55)
                if est_tokens >= 3000:
                    heavy_rules.append({"label": label, "path": str(p), "bytes": size, "est_tokens": est_tokens})
            except OSError:
                pass

    return {
        "heavy_rules": heavy_rules,
        "unified_skills_count": 0,
    }


def analyze_single_conversation(
    tel: dict[str, Any],
    conv: dict[str, Any] | None = None,
    usd_to_cny: float = 7.25,
) -> dict[str, Any]:
    """Produce structured token-saving diagnostics for a single conversation."""
    title = (conv or {}).get("title") or tel.get("title") or ""
    is_mirror = bool(tel.get("is_mirror") or _MIRROR_RE.match(title.strip()))
    total_tokens = int(tel.get("total_tokens") or 0)
    cost_cny = float(tel.get("cost_cny") or 0.0)
    cost_usd = float(tel.get("cost_usd") or 0.0)
    api_calls = int(tel.get("api_calls") or 0)
    turns = int(tel.get("turns") or 0)
    tool_calls = int(tel.get("tool_calls") or 0)
    new_in = int(tel.get("new_input_tokens") or 0)
    cache_read = int(tel.get("cache_read_tokens") or 0)
    out_tok = int(tel.get("output_tokens") or 0)
    cache_hit = float(tel.get("cache_hit_pct") or 0.0)
    ctx_pct = float(tel.get("context_used_pct") or 0.0)
    peak_ctx = int(tel.get("peak_context") or tel.get("current_context") or 0)
    model = str(tel.get("model") or "")
    pricing_label = str(tel.get("pricing_label") or "")

    if is_mirror and total_tokens <= 0:
        ref_cny = float(tel.get("ref_cost_cny") or 0.0)
        ref_tok = int(tel.get("ref_total_tokens") or 0)
        return {
            "is_mirror": True,
            "health_score": 100,
            "severity": "info",
            "est_savings_cny": 0.0,
            "est_savings_usd": 0.0,
            "est_savings_pct": 0.0,
            "badges": ["同步镜像"],
            "findings": [
                {
                    "code": "mirror_copy",
                    "severity": "info",
                    "title": "跨端同步镜像（无独立扣费）",
                    "detail": (
                        f"本条为离线同步副本（源自 {tel.get('mirror_source_label') or '原端'}，"
                        f"原会话消耗 {_fmt_tok_short(ref_tok)} / ¥{ref_cny:.2f}），不计入独立 API 消耗；如需优化请查看对应原生会话。"
                        if ref_tok > 0
                        else "本条为跨端同步镜像，未产生独立 API 扣费。"
                    ),
                    "action": "在原生源会话中执行精简或压缩优化即可。",
                    "est_savings_cny": 0.0,
                }
            ],
            "quick_prompt": "",
        }

    if total_tokens <= 0 and cost_cny <= 0:
        return {
            "is_mirror": False,
            "health_score": 100,
            "severity": "low",
            "est_savings_cny": 0.0,
            "est_savings_usd": 0.0,
            "est_savings_pct": 0.0,
            "badges": [],
            "findings": [],
            "quick_prompt": "",
        }

    findings: list[dict[str, Any]] = []
    badges: list[str] = []
    penalty = 0
    raw_save_cny = 0.0

    # 1. Context Snowball (long context repeated across many calls)
    tok_per_turn = total_tokens / max(1, turns) if turns > 0 else total_tokens
    if ctx_pct >= 40.0 or peak_ctx >= 160_000 or (api_calls >= 30 and tok_per_turn >= 900_000):
        sev = "high" if (ctx_pct >= 65.0 or peak_ctx >= 300_000 or cost_cny >= 80.0) else "medium"
        frac = 0.42 if sev == "high" else 0.28
        save = round(cost_cny * frac, 2)
        raw_save_cny += save
        penalty += 28 if sev == "high" else 16
        badges.append("上下文雪球")
        findings.append(
            {
                "code": "context_snowball",
                "severity": sev,
                "title": f"上下文滚雪球偏长（峰值 {_fmt_tok_short(peak_ctx)} / {ctx_pct:.0f}%）",
                "detail": (
                    f"共 {api_calls} 次调用累计吞吐 {_fmt_tok_short(total_tokens)}，每新增一步都要把历史上下文整包重传一次（成本呈 O(N²) 增长）。"
                ),
                "action": "建议上下文超过 30%~35% 或完成一个子阶段时，立即运行 `/compact` 压缩，或将关键结论写入 `.harness/MEMORY.md` 后开新会话继续。",
                "est_savings_cny": save,
            }
        )

    # 2. Expensive Model Tier on Heavy/Routine Workload
    if _is_expensive_model(model, pricing_label) and (cost_cny >= 12.0 or api_calls >= 15):
        # Conservative estimate: routing 55% of routine edits/lookups to Flash/DeepSeek (~75% cheaper) saves ~38%
        sev = "high" if cost_cny >= 60.0 else "medium"
        save = round(cost_cny * 0.36, 2)
        raw_save_cny += save
        penalty += 18 if sev == "high" else 10
        badges.append("模型分级可省")
        findings.append(
            {
                "code": "model_tier_overkill",
                "severity": sev,
                "title": f"全程使用高单价模型（{model or pricing_label}）",
                "detail": f"当前会话费用 ¥{cost_cny:.2f}（{api_calls} 次调用）。如果全程用顶级模型做文件检索、日志排查和常规改代码，单价会比轻量模型高 4~10 倍。",
                "action": "采用「重规划 + 轻执行」：架构设计与疑难定位用 Pro/Opus，代码增删、样式微调、批量脚本和日志排查切 Flash / DeepSeek / Haiku。",
                "est_savings_cny": save,
            }
        )

    # 3. Low Prompt Cache Hit Rate
    prompt_total = new_in + cache_read
    if api_calls >= 6 and prompt_total >= 100_000 and cache_hit < 68.0:
        sev = "high" if cache_hit < 40.0 and cost_cny >= 10.0 else "medium"
        # Counterfactual: raising cache hit from cache_hit% to 82% saves ~80% of the newly cached input cost
        delta_tokens = prompt_total * max(0.0, (0.82 - cache_hit / 100.0))
        # Estimate uncached vs cached delta ~$1.2 / 1M tokens conservatively
        save = round(min(cost_cny * 0.45, (delta_tokens / 1_000_000.0) * 1.15 * usd_to_cny), 2)
        raw_save_cny += save
        penalty += 20 if sev == "high" else 12
        badges.append(f"缓存偏低 {cache_hit:.0f}%")
        findings.append(
            {
                "code": "low_cache_hit",
                "severity": sev,
                "title": f"Prompt 缓存命中率偏低（{cache_hit:.1f}%，健康线 ≥80%）",
                "detail": f"新输入 {_fmt_tok_short(new_in)} vs 缓存读取 {_fmt_tok_short(cache_read)}。缓存未命中意味着前缀频繁失效，每次都在按全价重新计费。",
                "action": "避免在单次长会话中途频繁切换模型、编辑全局规则或反复增删 MCP；把大段参考文档固定放前部或改为按需读取局部行号。",
                "est_savings_cny": save,
            }
        )

    # 4. Tool-Call Intensity / Output Bloat
    tools_per_turn = (tool_calls / turns) if turns > 0 else float(tool_calls)
    if tool_calls >= 30 or (turns >= 2 and tools_per_turn >= 8.0):
        sev = "high" if (tool_calls >= 120 or tools_per_turn >= 16.0) else "medium"
        save = round(cost_cny * (0.22 if sev == "high" else 0.14), 2)
        raw_save_cny += save
        penalty += 15 if sev == "high" else 8
        badges.append("工具输出偏重")
        findings.append(
            {
                "code": "tool_output_bloat",
                "severity": sev,
                "title": f"高频工具调用导致上下文膨胀（{tool_calls} 次，均 {tools_per_turn:.1f} 次/轮）",
                "detail": "大量整文件读取、宽泛搜索和未截断的终端日志会永久留在对话历史中，在后续每一轮被反复计费。",
                "action": "提示 Agent 先 `grep` 定位行号再分段读文件；终端命令加 `| Select-Object -First 40` 或定向过滤，并把独立排查任务交给 Flash 子代理执行。",
                "est_savings_cny": save,
            }
        )

    # 5. Static Context Overhead (from detailed context_breakdown when available)
    breakdown = tel.get("context_breakdown") or []
    if breakdown:
        static_tok = sum(
            int(b.get("tokens") or 0)
            for b in breakdown
            if b.get("key") in ("rules", "skills", "mcp", "system_tools")
        )
        rules_tok = next((int(b.get("tokens") or 0) for b in breakdown if b.get("key") == "rules"), 0)
        skills_tok = next((int(b.get("tokens") or 0) for b in breakdown if b.get("key") == "skills"), 0)
        mcp_tok = next((int(b.get("tokens") or 0) for b in breakdown if b.get("key") == "mcp"), 0)
        if static_tok >= 32_000 and api_calls >= 5:
            cum_static = static_tok * api_calls
            # Cutting 40% of static overhead saves at cache-read rate (~$0.25/M)
            save = round(min(cost_cny * 0.25, (cum_static * 0.40 / 1_000_000.0) * 0.30 * usd_to_cny), 2)
            raw_save_cny += save
            penalty += 10
            badges.append("常驻规则偏重")
            findings.append(
                {
                    "code": "static_overhead",
                    "severity": "medium",
                    "title": f"每轮固定底座偏重（约 {_fmt_tok_short(static_tok)} / 次）",
                    "detail": f"规则 {_fmt_tok_short(rules_tok)} + 技能索引 {_fmt_tok_short(skills_tok)} + MCP {_fmt_tok_short(mcp_tok)}，乘以 {api_calls} 次调用累计搬运 {_fmt_tok_short(cum_static)}。",
                    "action": "精简全局 `GEMINI.md` / `AGENTS.md` 中的超长模板与低频说明，将不常用的 Skill 归档或改由按需加载，关闭闲置 MCP 服务。",
                    "est_savings_cny": save,
                }
            )

    # 6. Single-session cost outlier
    if cost_cny >= 100.0 and not any(f["code"] == "context_snowball" for f in findings):
        save = round(cost_cny * 0.30, 2)
        raw_save_cny += save
        penalty += 18
        badges.append("高耗会话")
        findings.append(
            {
                "code": "cost_outlier",
                "severity": "high",
                "title": f"单条会话费用偏高（¥{cost_cny:.2f}）",
                "detail": f"本会话累计输出 {_fmt_tok_short(out_tok)}、总吞吐 {_fmt_tok_short(total_tokens)}，属于项目内高耗热点。",
                "action": "建议按功能里程碑拆分会话，每完成一个可验证交付点即更新 `.harness/MEMORY.md` 并新开会话。",
                "est_savings_cny": save,
            }
        )

    # Cap combined realistic savings at <= 62% of actual cost (overlap discount)
    est_savings_cny = round(min(cost_cny * 0.62, raw_save_cny * 0.78 if len(findings) > 1 else raw_save_cny), 2)
    est_savings_usd = round(est_savings_cny / max(0.1, usd_to_cny), 2)
    est_savings_pct = round((est_savings_cny / cost_cny) * 100.0, 1) if cost_cny > 0 else 0.0
    health_score = max(18, min(100, 100 - penalty))
    severity = "high" if health_score < 55 else ("medium" if health_score < 80 else "low")

    findings.sort(key=lambda x: (0 if x["severity"] == "high" else (1 if x["severity"] == "medium" else 2), -x["est_savings_cny"]))

    quick_prompt = ""
    if findings:
        quick_prompt = (
            f"请把当前会话「{title[:36]}」的关键结论、已改文件清单、踩坑点与下一步待办压缩成 300 字以内摘要，"
            f"更新到本项目的 `.harness/MEMORY.md`，然后我将新开一个干净会话继续，以大幅节省上下文 Token 消耗。"
        )

    ctx_win = max(128_000, int(tel.get("context_window") or 200_000))
    old_ctx_ref = max(peak_ctx, int(tel.get("current_context") or 0))
    if old_ctx_ref <= 0 and total_tokens > 0:
        old_ctx_ref = min(ctx_win, int(total_tokens / max(1, api_calls)))
    else:
        old_ctx_ref = min(ctx_win, old_ctx_ref)
    takeover_est = estimate_takeover_savings(
        old_context_tokens=old_ctx_ref,
        new_context_tokens=1800,
        model=model,
        cache_hit_pct=cache_hit if cache_hit > 0 else 80.0,
        harness=str((conv or {}).get("harness") or tel.get("harness") or ""),
    )

    return {
        "is_mirror": False,
        "health_score": health_score,
        "severity": severity,
        "est_savings_cny": est_savings_cny,
        "est_savings_usd": est_savings_usd,
        "est_savings_pct": est_savings_pct,
        "badges": badges[:3],
        "findings": findings,
        "quick_prompt": quick_prompt,
        "takeover_estimate": takeover_est,
    }


def build_token_savings_report(
    cfg: dict[str, Any],
    idx: dict[str, Any],
    overview: dict[str, Any] | None = None,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Build full Global + Project + Conversation token-saving diagnostic report."""
    if overview is None:
        overview = get_all_conversations_telemetry(cfg, idx, force_refresh=False, cache_path=cache_path)

    pricing = overview.get("pricing") or load_pricing()
    usd_to_cny = float(pricing.get("usd_to_cny") or 7.25)

    proj_meta_by_id = {p["id"]: p for p in idx.get("projects") or []}
    conv_meta_by_uid = {c["uid"]: c for c in idx.get("conversations") or []}
    all_items = overview.get("conversations") or []

    # Group canonical (non-mirror) conversations by project
    conv_reports: dict[str, dict[str, Any]] = {}
    proj_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

    total_cost_cny = 0.0
    total_cost_usd = 0.0
    total_tokens = 0
    total_est_save_cny = 0.0
    issue_counter: dict[str, dict[str, Any]] = {}

    for it in all_items:
        uid = it["uid"]
        cmeta = conv_meta_by_uid.get(uid) or {}
        if it.get("is_mirror") or _MIRROR_RE.match((it.get("title") or "").strip()):
            continue
        if (it.get("total_tokens") or 0) <= 0 and (it.get("cost_cny") or 0) <= 0:
            continue

        diag = analyze_single_conversation(it, cmeta, usd_to_cny=usd_to_cny)
        conv_reports[uid] = {
            "uid": uid,
            "title": it.get("title") or "",
            "harness": it.get("harness") or "",
            "harness_label": it.get("harness_label") or "",
            "project_id": it.get("project_id") or "",
            "project_label": it.get("project_label") or "独立对话",
            "model": it.get("model") or "",
            "cost_cny": round(float(it.get("cost_cny") or 0.0), 2),
            "cost_usd": round(float(it.get("cost_usd") or 0.0), 2),
            "total_tokens": int(it.get("total_tokens") or 0),
            "context_used_pct": float(it.get("context_used_pct") or 0.0),
            "cache_hit_pct": float(it.get("cache_hit_pct") or 0.0),
            "api_calls": int(it.get("api_calls") or 0),
            **diag,
        }

        total_cost_cny += float(it.get("cost_cny") or 0.0)
        total_cost_usd += float(it.get("cost_usd") or 0.0)
        total_tokens += int(it.get("total_tokens") or 0)
        total_est_save_cny += diag["est_savings_cny"]

        for f in diag["findings"]:
            code = f["code"]
            slot = issue_counter.setdefault(
                code,
                {"code": code, "count": 0, "est_savings_cny": 0.0, "sample_title": f["title"]},
            )
            slot["count"] += 1
            slot["est_savings_cny"] += float(f.get("est_savings_cny") or 0.0)

        pid = it.get("project_id") or "__unassigned__"
        proj_buckets[pid].append(conv_reports[uid])

    # Build Project-level reports
    project_reports: list[dict[str, Any]] = []
    for pid, clist in proj_buckets.items():
        pmeta = proj_meta_by_id.get(pid) or {}
        plabel = pmeta.get("display_name") or pmeta.get("folder_name") or clist[0].get("project_label") or "独立对话"
        p_cost = round(sum(c["cost_cny"] for c in clist), 2)
        p_cost_usd = round(sum(c["cost_usd"] for c in clist), 2)
        p_tokens = sum(c["total_tokens"] for c in clist)
        p_calls = sum(c["api_calls"] for c in clist)
        p_max_ctx = round(max((c["context_used_pct"] for c in clist), default=0.0), 1)
        has_memory = bool(pmeta.get("has_memory", False))
        p_status = pmeta.get("status") or "active"
        root_group = pmeta.get("root_group") or ""
        p_path = pmeta.get("path") or ""

        # Weighted health score (weighted by conversation cost)
        if p_cost > 0:
            w_health = sum(c["health_score"] * max(0.5, c["cost_cny"]) for c in clist) / sum(
                max(0.5, c["cost_cny"]) for c in clist
            )
        else:
            w_health = sum(c["health_score"] for c in clist) / max(1, len(clist))

        p_save = sum(c["est_savings_cny"] for c in clist)
        proj_recs: list[dict[str, Any]] = []

        # Structural check 1: Missing .harness/MEMORY.md on multi-session projects
        if pid != "__unassigned__" and not has_memory and len(clist) >= 2 and p_cost >= 15.0:
            mem_save = round(p_cost * 0.15, 2)
            p_save = min(p_cost * 0.65, p_save + mem_save * 0.5)
            w_health -= 8
            proj_recs.append(
                {
                    "code": "missing_memory",
                    "severity": "medium",
                    "title": f"缺少共享记忆 `.harness/MEMORY.md`（{len(clist)} 条会话重复冷启动）",
                    "detail": f"本项目已有 {len(clist)} 条历史会话，但未建立 `.harness/MEMORY.md`，每次新开会话 Agent 都要重新扫描目录和读核心代码。",
                    "action": "在项目根目录建立 1 页以内的 `.harness/MEMORY.md`（记录目录结构、核心入口、约定与当前进度），新会话冷启动探索 Token 直降 20%~35%。",
                    "est_savings_cny": mem_save,
                }
            )

        # Structural check 2: Monolithic single giant session dominates project cost
        top_conv = max(clist, key=lambda c: c["cost_cny"])
        if p_cost >= 50.0 and top_conv["cost_cny"] / max(0.01, p_cost) >= 0.72 and top_conv["context_used_pct"] >= 35.0:
            proj_recs.append(
                {
                    "code": "monolithic_session",
                    "severity": "high",
                    "title": f"单条巨型会话占项目 {round(top_conv['cost_cny'] / p_cost * 100)}% 费用",
                    "detail": f"「{top_conv['title'][:36]}」独耗 ¥{top_conv['cost_cny']:.2f}（峰值上下文 {top_conv['context_used_pct']:.0f}%）。",
                    "action": "把大项目按「需求规划 → 模块开发 → 联调验证」拆成 3~5 个短会话，单会话控制在 30% 上下文内，费用通常能砍掉近一半。",
                    "est_savings_cny": top_conv["est_savings_cny"],
                }
            )

        # Structural check 3: Expensive model concentration across the whole project
        exp_cost = sum(c["cost_cny"] for c in clist if _is_expensive_model(c["model"]))
        if p_cost >= 25.0 and exp_cost / max(0.01, p_cost) >= 0.80:
            proj_recs.append(
                {
                    "code": "project_model_mix",
                    "severity": "medium",
                    "title": f"高单价模型费用占比高达 {round(exp_cost / p_cost * 100)}%",
                    "detail": f"项目中 ¥{exp_cost:.2f} / ¥{p_cost:.2f} 消耗在顶级模型上，缺乏「规划用强模型 + 执行用轻量模型」的分层路由。",
                    "action": "保留 Pro/Opus 做架构和疑难定位，把常规改代码、补测试、批量脚本与文档整理交给 Flash / DeepSeek / Haiku。",
                    "est_savings_cny": round(exp_cost * 0.35, 2),
                }
            )

        # Merge top conversation-level findings into project recommendations if fewer than 3
        seen_codes = {r["code"] for r in proj_recs}
        for c in sorted(clist, key=lambda x: -x["est_savings_cny"]):
            for f in c["findings"]:
                if f["code"] not in seen_codes and len(proj_recs) < 4:
                    seen_codes.add(f["code"])
                    proj_recs.append(f)

        p_save = round(min(p_cost * 0.65, p_save), 2)
        p_save_usd = round(p_save / max(0.1, usd_to_cny), 2)
        p_save_pct = round((p_save / p_cost) * 100.0, 1) if p_cost > 0 else 0.0
        health_score = max(15, min(100, int(round(w_health))))
        severity = "high" if (health_score < 55 or p_save >= 120.0) else ("medium" if (health_score < 80 or p_save >= 25.0) else "low")

        # Tailored one-click prompt for this project
        if not has_memory:
            p_prompt = (
                f"请扫描本项目「{plabel}」的核心目录结构、技术栈、启动命令与关键文件，"
                f"在 `.harness/MEMORY.md` 中生成一份不超过 40 行的精简项目速览卡片。"
                f"以后每次新会话优先只读 `.harness/MEMORY.md`，不要全仓库盲搜，以最大化节省 Token。"
            )
        else:
            p_prompt = (
                f"请将本项目「{plabel}」最近一轮改动浓缩成 5 条要点更新到 `.harness/MEMORY.md`，"
                f"并在后续开发中遵守：1) 先 grep 定位行号再局部读取；2) 终端输出限制前 40 行；3) 上下文超过 35% 时提醒我 `/compact` 或开新会话。"
            )

        hot_convs = sorted(clist, key=lambda x: (-x["est_savings_cny"], -x["cost_cny"]))[:5]
        best_takeover = max(
            (c.get("takeover_estimate") or {} for c in clist),
            key=lambda e: e.get("saved_tokens_10_turns", 0),
            default={},
        )
        project_reports.append(
            {
                "project_id": pid,
                "project_label": plabel,
                "path": p_path,
                "root_group": root_group,
                "status": p_status,
                "has_memory": has_memory,
                "conv_count": len(clist),
                "api_calls": p_calls,
                "total_tokens": p_tokens,
                "cost_cny": p_cost,
                "cost_usd": p_cost_usd,
                "max_context_pct": p_max_ctx,
                "est_savings_cny": p_save,
                "est_savings_usd": p_save_usd,
                "est_savings_pct": p_save_pct,
                "health_score": health_score,
                "severity": severity,
                "recommendations": proj_recs,
                "hot_conversations": hot_convs,
                "quick_prompt": p_prompt,
                "takeover_estimate": best_takeover,
            }
        )

    project_reports.sort(key=lambda x: (-x["est_savings_cny"], -x["cost_cny"]))

    # Global machine-level recommendations (including static rules/skills overhead!)
    static_env = _estimate_local_static_overhead(cfg)
    global_recs: list[dict[str, Any]] = []

    heavy_rules = static_env.get("heavy_rules") or []
    if heavy_rules:
        biggest = max(heavy_rules, key=lambda r: r["est_tokens"])
        global_recs.append(
            {
                "code": "global_rules_bloat",
                "severity": "high" if biggest["est_tokens"] >= 12_000 else "medium",
                "title": f"全局规则文件偏大：{biggest['label']} 约 {_fmt_tok_short(biggest['est_tokens'])} tokens",
                "detail": (
                    f"检测到 {len(heavy_rules)} 份全局规则文件体积较大（最大 {biggest['bytes'] // 1024} KB），"
                    f"每次对话启动都会作为系统提示词常驻注入。将其拆分为「简短核心规则 + 按需触发 Skill」可显著降低基础上下文占用。"
                ),
                "action": "精简全局规则中的超长示例和低频路由表，把长内容挪进对应 Skill 的 `references/` 目录按需读取。",
                "est_savings_cny": round(min(total_cost_cny * 0.10, 120.0), 2),
            }
        )

    skills_cnt = int(static_env.get("unified_skills_count") or 0)
    if skills_cnt >= 60:
        global_recs.append(
            {
                "code": "skills_index_bloat",
                "severity": "medium",
                "title": f"已安装 {skills_cnt} 个全局 Skills，每次启动索引开销偏高",
                "detail": f"每个 Skill 的 name + description 都会进入系统提示词索引，{skills_cnt} 个 Skill 约占 {skills_cnt * 65 // 1000}K 静态上下文。",
                "action": "在「Skills 资产库」中将低频/重复 Skill 归档停用，常驻保留 20~40 个高频核心 Skill，可将每轮固定输入再压低 10%~20%。",
                "est_savings_cny": round(min(total_cost_cny * 0.06, 80.0), 2),
            }
        )

    # Top recurring waste categories across all conversations
    code_labels = {
        "context_snowball": ("控制单会话长度（防 O(N²) 上下文雪球）", "上下文达 30%~35% 时主动 `/compact` 或更新 `.harness/MEMORY.md` 开新会话。"),
        "model_tier_overkill": ("推行「强模型规划 + 轻模型执行」分级路由", "架构与疑难定位用 Pro/Opus，日常改代码、脚本和日志排查切 Flash / DeepSeek。"),
        "low_cache_hit": ("保护 Prompt 缓存前缀稳定性", "避免会话中途切换模型或修改全局规则，让缓存命中率稳定在 80%~95%。"),
        "tool_output_bloat": ("收敛工具与终端输出体积", "先 grep 定位行号再局部读文件，终端输出限制行数，长排查交给轻量 subagent。"),
        "static_overhead": ("瘦身常驻规则与闲置 MCP 声明", "关闭不用的 MCP Server，把大段规则拆分到按需 Skill 中。"),
    }
    for code, info in sorted(issue_counter.items(), key=lambda kv: -kv[1]["est_savings_cny"])[:4]:
        if code not in code_labels:
            continue
        lbl, act = code_labels[code]
        global_recs.append(
            {
                "code": code,
                "severity": "high" if info["est_savings_cny"] >= 100.0 else "medium",
                "title": f"{lbl}（命中 {info['count']} 条会话）",
                "detail": f"在全端历史会话中累计识别到 {info['count']} 处此类消耗热点，综合可节省约 ¥{info['est_savings_cny']:.2f}。",
                "action": act,
                "est_savings_cny": round(info["est_savings_cny"], 2),
            }
        )

    capped_total_save = round(min(total_cost_cny * 0.58, total_est_save_cny), 2)
    capped_total_save_usd = round(capped_total_save / max(0.1, usd_to_cny), 2)
    overall_save_pct = round((capped_total_save / total_cost_cny) * 100.0, 1) if total_cost_cny > 0 else 0.0

    if total_cost_cny > 0:
        overall_health = int(
            round(
                sum(c["health_score"] * max(0.5, c["cost_cny"]) for c in conv_reports.values())
                / max(0.5, sum(max(0.5, c["cost_cny"]) for c in conv_reports.values()))
            )
        )
    else:
        overall_health = 100

    top_waste_convs = sorted(
        [c for c in conv_reports.values() if c["est_savings_cny"] > 0],
        key=lambda x: (-x["est_savings_cny"], -x["cost_cny"]),
    )[:30]

    return {
        "computed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "total_cost_cny": round(total_cost_cny, 2),
            "total_cost_usd": round(total_cost_usd, 2),
            "total_tokens": total_tokens,
            "est_savings_cny": capped_total_save,
            "est_savings_usd": capped_total_save_usd,
            "est_savings_pct": overall_save_pct,
            "health_score": max(15, min(100, overall_health)),
            "analyzed_projects": len(project_reports),
            "analyzed_conversations": len(conv_reports),
            "high_risk_projects": sum(1 for p in project_reports if p["severity"] == "high"),
            "high_risk_conversations": sum(1 for c in conv_reports.values() if c["severity"] == "high"),
        },
        "global_recommendations": global_recs,
        "projects": project_reports,
        "top_conversations": top_waste_convs,
    }
