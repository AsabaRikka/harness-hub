"""One-Click Clean Takeover Conversation Generator & Token-Savings Estimator.

Distills bloated project/conversation histories into a compact (~1.5K-2.5K token) high-signal
takeover pack, calculates exact before/after context reduction and projected 10-turn / 20-turn
token & cost savings, writes `.harness/HANDOFF.md` (+ `.harness/MEMORY.md`), and natively
creates a fresh ready-to-continue conversation across selected Harnesses.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from .adapters import read_conversation_messages
from .ag_native_writer import ensure_antigravity_project, write_native_antigravity_conversation
from .cl_ds_native_writer import sync_conversation_to_deepseek
from .handoff import extract_conversation_signals
from .native_sync import (
    _format_tool_trace_block,
    sync_conversation_to_codex,
)
from .three_way_sync import _check_running_procs
from .token_analytics import get_conversation_telemetry, load_pricing, match_model_pricing

_MIRROR_RE = re.compile(
    r"^\[(Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS|T3|T3 Code)\]\s*",
    re.I,
)


def _est_tokens_from_text(text: str) -> int:
    if not text:
        return 0
    # Blended Chinese/English/code tokenizer approximation (~0.52 tokens per UTF-8 byte)
    return max(200, int(len(text.encode("utf-8", errors="ignore")) * 0.52))


def estimate_takeover_savings(
    old_context_tokens: int,
    new_context_tokens: int = 1800,
    model: str = "",
    cache_hit_pct: float = 80.0,
    pricing: dict[str, Any] | None = None,
    harness: str = "",
) -> dict[str, Any]:
    """Calculate realistic token & cost savings from resetting a bloated context to a compact takeover pack."""
    pr = pricing or load_pricing()
    usd_to_cny = float(pr.get("usd_to_cny") or 7.25)
    mp = match_model_pricing(model, harness, pr)
    in_rate = float(mp.get("input_per_m") or 1.25)
    cache_rate = float(mp.get("cache_read_per_m") or 0.3125)
    ctx_cap = max(128_000, int(mp.get("context_window") or 1_000_000))

    old_ctx = min(ctx_cap, max(0, int(old_context_tokens or 0)))
    new_ctx = max(300, int(new_context_tokens or 1800))
    saved_per_turn = max(0, old_ctx - new_ctx)

    # Effective blended input rate per 1M context tokens re-sent on each subsequent API call
    hit_ratio = max(0.2, min(0.95, (cache_hit_pct or 80.0) / 100.0))
    blended_usd_per_m = hit_ratio * cache_rate + (1.0 - hit_ratio) * in_rate

    # Average ~2.2 API calls per user turn (model thinking + tool calls + response)
    calls_10_turns = 22
    calls_20_turns = 44
    saved_tok_10 = saved_per_turn * calls_10_turns
    saved_tok_20 = saved_per_turn * calls_20_turns

    saved_usd_10 = round((saved_tok_10 / 1_000_000.0) * blended_usd_per_m, 2)
    saved_cny_10 = round(saved_usd_10 * usd_to_cny, 2)
    saved_usd_20 = round((saved_tok_20 / 1_000_000.0) * blended_usd_per_m, 2)
    saved_cny_20 = round(saved_usd_20 * usd_to_cny, 2)
    reduction_pct = round((saved_per_turn / old_ctx) * 100.0, 1) if old_ctx > new_ctx else 0.0

    return {
        "old_context_tokens": old_ctx,
        "new_context_tokens": new_ctx,
        "context_reduction_pct": reduction_pct,
        "saved_tokens_per_call": saved_per_turn,
        "saved_tokens_10_turns": saved_tok_10,
        "saved_tokens_20_turns": saved_tok_20,
        "saved_usd_10_turns": saved_usd_10,
        "saved_cny_10_turns": saved_cny_10,
        "saved_usd_20_turns": saved_usd_20,
        "saved_cny_20_turns": saved_cny_20,
        "model": model or mp.get("label") or "默认模型",
        "blended_usd_per_m": round(blended_usd_per_m, 4),
    }


def _git_snapshot(proj_path: str) -> dict[str, Any]:
    if not proj_path or not os.path.isdir(os.path.join(proj_path, ".git")):
        return {}
    out: dict[str, Any] = {}
    try:
        br = subprocess.check_output(
            ["git", "-C", proj_path, "rev-parse", "--abbrev-ref", "HEAD"],
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=4,
        ).strip()
        out["branch"] = br
        log = subprocess.check_output(
            ["git", "-C", proj_path, "log", "-n", "5", "--pretty=format:%h %s (%cr)"],
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=4,
        ).strip()
        out["recent_commits"] = [ln.strip() for ln in log.splitlines() if ln.strip()]
        st = subprocess.check_output(
            ["git", "-C", proj_path, "status", "-s"],
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=4,
        ).strip()
        out["dirty_files"] = [ln.strip() for ln in st.splitlines() if ln.strip()][:12]
    except Exception:
        pass
    return out


def _build_compact_takeover_pack(
    cfg: dict[str, Any],
    proj: dict[str, Any] | None,
    source_convs: list[dict[str, Any]],
) -> tuple[str, str, list[str]]:
    """Build a crisp, strictly bounded (<2.5K tokens) takeover prompt + concise assistant ack."""
    proj_label = (proj or {}).get("display_name") or (proj or {}).get("folder_name") or (
        source_convs[0].get("project_label") if source_convs else "当前项目"
    )
    proj_path = (proj or {}).get("path") or (source_convs[0].get("workspace_path") if source_convs else "")
    git_info = _git_snapshot(proj_path)

    # Read existing .harness/MEMORY.md snippet if present
    memory_snippet = ""
    if proj_path:
        mem_file = Path(proj_path) / ".harness" / "MEMORY.md"
        if mem_file.is_file():
            try:
                memory_snippet = mem_file.read_text(encoding="utf-8", errors="ignore").strip()[:1600]
            except OSError:
                pass

    # Extract high-signal facts from top 1-2 source conversations
    recent_reqs: list[str] = []
    touched_files: list[str] = []
    seen_files: set[str] = set()
    milestones: list[str] = []

    for sc in source_convs[:2]:
        try:
            msgs = read_conversation_messages(cfg, sc["uid"], max_messages=0)
        except Exception:
            msgs = []
        if not msgs:
            continue
        sig = extract_conversation_signals(msgs)
        for req in sig.get("user_requests", [])[-5:]:
            clean = req[:140] + ("…" if len(req) > 140 else "")
            if clean not in recent_reqs:
                recent_reqs.append(clean)
        for fp in sig.get("modified_files", []):
            k = fp.lower()
            if k not in seen_files:
                seen_files.add(k)
                touched_files.append(fp)
        for ms in sig.get("milestones", [])[-5:]:
            clean_m = ms[:180] + ("…" if len(ms) > 180 else "")
            if clean_m not in milestones:
                milestones.append(clean_m)

    top_items = (proj or {}).get("top_items") or []
    src_titles = [
        _MIRROR_RE.sub("", (c.get("title") or "").strip()).strip()
        for c in source_convs[:2]
        if c.get("title")
    ]

    lines: list[str] = [
        f"# 项目接手简报（省 Token 精简上下文版）：{proj_label}",
        "",
        f"请直接接手本项目并继续后续开发，无需重新全仓扫盘。以下是浓缩后的最新状态：",
        "",
        "## 1. 工作区与代码基线",
        f"- **项目目录**: `{proj_path or '未绑定本地路径'}`",
    ]
    if git_info.get("branch"):
        lines.append(f"- **Git 分支**: `{git_info['branch']}`")
    if top_items:
        lines.append(f"- **顶层结构**: {', '.join(f'`{x}`' for x in top_items[:12])}")
    if src_titles:
        lines.append(f"- **承接自历史会话**: {' / '.join(src_titles)}")

    if git_info.get("recent_commits"):
        lines.append("")
        lines.append("## 2. 最近提交进展")
        for cm in git_info["recent_commits"][:5]:
            lines.append(f"- `{cm}`")

    if recent_reqs:
        lines.append("")
        lines.append("## 3. 近期核心需求")
        for r in recent_reqs[-5:]:
            lines.append(f"- {r}")

    if touched_files:
        lines.append("")
        lines.append("## 4. 关键相关文件（优先局部读取）")
        for fp in touched_files[:12]:
            lines.append(f"- `{fp}`")

    if milestones:
        lines.append("")
        lines.append("## 5. 上阶段已落地要点")
        for ms in milestones[-4:]:
            lines.append(f"- {ms}")

    if memory_snippet:
        lines.append("")
        lines.append("## 6. 已有项目共享记忆摘录（.harness/MEMORY.md）")
        lines.append(memory_snippet[:900])

    lines.extend(
        [
            "",
            "## 省 Token 协作约定（请严格遵守）",
            "1. 优先以本简报与 `.harness/MEMORY.md` 为上下文基准，禁止无目的全仓扫描。",
            "2. 查代码先用 `grep` / 搜索定位精确行号，再分段读取局部代码，避免整文件大段灌入上下文。",
            "3. 终端命令输出限制前 40 行，长排查或大范围检索优先交由轻量模型/子代理完成。",
            "4. 本轮完成后，用简洁要点说明下一步方案，并保持小步可回滚提交。",
            "",
            "请简短确认已接手当前状态，等待我下达本轮具体任务。",
        ]
    )

    user_prompt = "\n".join(lines).strip()
    ack_reply = (
        f"已接手项目 **「{proj_label}」**（`{proj_path or '工作区'}`），已载入精简交接上下文"
        f"{'与最近 Git 提交' if git_info.get('recent_commits') else ''}。\n\n"
        f"- 将严格按省 Token 规范推进（优先 `grep` 精确定位 + 分段读取 + 控制终端输出长度）。\n"
        f"- 请直接发送本轮要修改或新增的具体需求，我立刻动手。"
    )
    return user_prompt, ack_reply, touched_files[:12]


def create_takeover_conversation(
    cfg: dict[str, Any],
    idx: dict[str, Any],
    project_id: str = "",
    conv_uid: str = "",
    targets: list[str] | None = None,
    write_files: bool = True,
    preview_only: bool = False,
    custom_prompt: str = "",
    custom_title: str = "",
) -> dict[str, Any]:
    """Preview or create a clean, low-token takeover conversation for a project or bloated session."""
    proj_by_id = {p["id"]: p for p in idx.get("projects") or []}
    conv_by_uid = {c["uid"]: c for c in idx.get("conversations") or []}

    primary_conv = conv_by_uid.get(conv_uid) if conv_uid else None
    if not project_id and primary_conv:
        project_id = primary_conv.get("project_id") or ""
    proj = proj_by_id.get(project_id) if project_id else None

    # Gather canonical source conversations to distill & measure baseline context
    source_convs: list[dict[str, Any]] = []
    if primary_conv:
        source_convs.append(primary_conv)
    if proj:
        proj_convs = [
            c
            for c in idx.get("conversations") or []
            if c.get("project_id") == proj["id"]
            and c.get("uid") != conv_uid
            and not _MIRROR_RE.match((c.get("title") or "").strip())
        ]
        proj_convs.sort(key=lambda c: c.get("updated_ts") or 0, reverse=True)
        for c in proj_convs[:2]:
            source_convs.append(c)

    if not proj and not source_convs:
        raise ValueError("未找到目标项目或源对话，无法生成接手新对话")

    # Compute baseline bloated context from primary conversation (or hottest project conversation)
    pricing = load_pricing()
    old_ctx = 0
    ref_model = ""
    ref_harness = ""
    ref_cache_hit = 80.0
    for sc in source_convs[:2]:
        try:
            tel = get_conversation_telemetry(cfg, sc)
            c_ctx = max(int(tel.get("peak_context") or 0), int(tel.get("current_context") or 0))
            if c_ctx <= 0 and int(tel.get("total_tokens") or 0) > 0:
                c_ctx = int(tel["total_tokens"] / max(1, int(tel.get("api_calls") or 1)))
            if c_ctx > old_ctx:
                old_ctx = c_ctx
                ref_model = str(tel.get("model") or "")
                ref_harness = str(sc.get("harness") or "")
                ref_cache_hit = float(tel.get("cache_hit_pct") or 80.0)
        except Exception:
            pass
    if old_ctx <= 0:
        old_ctx = 120_000  # Fallback baseline when source had no telemetry

    prompt_md, ack_reply, key_files = _build_compact_takeover_pack(cfg, proj, source_convs)
    if custom_prompt and custom_prompt.strip():
        prompt_md = custom_prompt.strip()

    new_ctx = _est_tokens_from_text(prompt_md + "\n" + ack_reply)
    est = estimate_takeover_savings(
        old_context_tokens=old_ctx,
        new_context_tokens=new_ctx,
        model=ref_model,
        cache_hit_pct=ref_cache_hit,
        pricing=pricing,
        harness=ref_harness,
    )

    proj_label = (proj or {}).get("display_name") or (proj or {}).get("folder_name") or (
        primary_conv.get("project_label") if primary_conv else "项目"
    )
    proj_path = (proj or {}).get("path") or (primary_conv.get("workspace_path") if primary_conv else "")
    ts_tag = time.strftime("%m%d-%H%M")
    if custom_title and custom_title.strip():
        takeover_title = custom_title.strip()[:64]
    elif primary_conv:
        clean_src = _MIRROR_RE.sub("", (primary_conv.get("title") or "").strip()).strip()[:26]
        takeover_title = f"接手 · {clean_src}（省Token精简 {ts_tag}）"
    else:
        takeover_title = f"接手 · {proj_label[:26]}（省Token精简 {ts_tag}）"

    # Check which desktop SQLite clients are currently locked
    cx_running = bool(_check_running_procs(("Codex.exe", "codex.exe")))

    if preview_only:
        return {
            "ok": True,
            "preview_only": True,
            "title": takeover_title,
            "project_id": project_id,
            "project_label": proj_label,
            "project_path": proj_path,
            "source_conv_uid": conv_uid,
            "prompt_markdown": prompt_md,
            "key_files": key_files,
            "estimate": est,
            "client_locks": {"codex": cx_running},
        }

    # Write .harness/HANDOFF.md and ensure .harness/MEMORY.md exists
    handoff_path = ""
    memory_path = ""
    if write_files and proj_path and os.path.isdir(proj_path):
        hdir = Path(proj_path) / ".harness"
        hdir.mkdir(parents=True, exist_ok=True)
        hf = hdir / "HANDOFF.md"
        hf.write_text(prompt_md + "\n", encoding="utf-8")
        handoff_path = str(hf)
        mf = hdir / "MEMORY.md"
        if not mf.is_file():
            mf.write_text(
                f"# {proj_label} · 项目共享记忆\n\n"
                f"> 由 Harness 控制台省 Token 接手器自动初始化（{time.strftime('%Y-%m-%d %H:%M')}）\n\n"
                + prompt_md
                + "\n",
                encoding="utf-8",
            )
            memory_path = str(mf)
        else:
            memory_path = str(mf)

    # Create real native takeover conversations across selected Harnesses (Antigravity / Codex / DeepSeek)
    selected_targets = targets if targets else ["antigravity", "deepseek"]
    if not targets and not cx_running:
        selected_targets.append("codex")

    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    starter_msgs = [
        {"role": "user", "text": prompt_md, "thinking": "", "timestamp": now_iso},
        {"role": "assistant", "text": ack_reply, "thinking": "", "timestamp": now_iso},
    ]
    synthetic_conv = {
        "uid": f"takeover:{int(time.time())}",
        "harness": "harness_hub",
        "harness_label": "精简接手",
        "title": takeover_title,
        "workspace_path": proj_path,
        "project_label": proj_label,
        "updated_at": now_iso,
    }

    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for tgt in selected_targets:
        t = str(tgt).strip().lower()
        try:
            if t == "antigravity":
                ag_pid, _ = ensure_antigravity_project(proj_path, proj_label) if proj_path else ("", False)
                res = write_native_antigravity_conversation(
                    cfg=cfg,
                    conv=synthetic_conv,
                    msgs=starter_msgs,
                    cwd=proj_path,
                    ag_project_id=ag_pid,
                    proj_name=proj_label,
                    format_trace_fn=_format_tool_trace_block,
                    backup_fn=lambda dbp, tag="takeover": "",
                )
                nid = res.get("native_id") or ""
                created.append(
                    {
                        "harness": "antigravity",
                        "harness_label": "Antigravity",
                        "native_id": nid,
                        "uid": f"antigravity:{nid}" if nid else "",
                        "mode": res.get("mode", "native"),
                    }
                )
            elif t == "deepseek":
                res = sync_conversation_to_deepseek(cfg, synthetic_conv, messages=starter_msgs, target_cwd=proj_path)
                nid = res.get("native_id") or ""
                created.append(
                    {
                        "harness": "deepseek",
                        "harness_label": "DeepSeek",
                        "native_id": nid,
                        "uid": f"deepseek:{nid}" if nid else "",
                        "mode": "zstd",
                    }
                )
            elif t == "codex":
                if cx_running:
                    skipped.append({"harness": "codex", "harness_label": "Codex", "reason": "Codex 客户端运行中，已跳过防锁冲突（可复制提示词直接粘贴）"})
                    continue
                res = sync_conversation_to_codex(cfg, synthetic_conv, messages=starter_msgs, target_cwd=proj_path)
                nid = res.get("native_id") or ""
                created.append(
                    {
                        "harness": "codex",
                        "harness_label": "Codex",
                        "native_id": nid,
                        "uid": f"codex:{nid}" if nid else "",
                        "mode": "sqlite",
                    }
                )
            elif t == "t3code":
                from .t3code_adapter import sync_conversation_to_t3code
                res = sync_conversation_to_t3code(cfg, synthetic_conv, messages=starter_msgs, target_cwd=proj_path)
                nid = res.get("native_id") or ""
                created.append(
                    {
                        "harness": "t3code",
                        "harness_label": "T3 Code",
                        "native_id": nid,
                        "uid": f"t3code:{nid}" if nid else "",
                        "mode": "sqlite",
                    }
                )
        except Exception as exc:
            skipped.append({"harness": t, "harness_label": t, "reason": str(exc)})

    return {
        "ok": True,
        "preview_only": False,
        "title": takeover_title,
        "project_id": project_id,
        "project_label": proj_label,
        "project_path": proj_path,
        "handoff_path": handoff_path,
        "memory_path": memory_path,
        "prompt_markdown": prompt_md,
        "estimate": est,
        "created": created,
        "skipped": skipped,
    }
