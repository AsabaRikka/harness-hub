"""Cross-harness interoperability: Full-conversation Handoff Distillation, Shared Memory (.harness/MEMORY.md), and New Project setup."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

from .adapters import read_conversation_messages
from .paths import normalize_path
from .registry import update_project_metadata, write_local_project_meta

SHARED_BLOCK_START = "<!-- HARNESS-HUB-SHARED:BEGIN -->"
SHARED_BLOCK_END = "<!-- HARNESS-HUB-SHARED:END -->"

_FILE_URI_RE = re.compile(r"file:///([^\s)\"'>#]+)")
_WIN_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s`\"'<>|*?\n]{3,140})")


def format_conversation_markdown(conv: dict[str, Any], messages: list[dict[str, Any]]) -> str:
    lines = [
        f"# {conv.get('title', '未命名对话')}",
        "",
        f"- **来源 Harness**: {conv.get('harness_label', conv.get('harness', ''))}",
        f"- **对话 ID**: `{conv.get('uid', '')}`",
        f"- **所属项目**: {conv.get('project_label', '')} (`{conv.get('workspace_path', '') or '无绑定路径'}`)",
        f"- **最后更新**: {conv.get('updated_at', '')}",
        f"- **消息条数**: {len(messages)}（全量无截断）",
        "",
        "---",
        "",
    ]
    for idx, m in enumerate(messages, 1):
        role_label = "用户" if m.get("role") == "user" else "助手"
        ts = f" ({m['timestamp']})" if m.get("timestamp") else ""
        model = f" · `{m['model']}`" if m.get("model") else ""
        lines.append(f"### {idx}. {role_label}{ts}{model}")
        lines.append("")
        thinking = (m.get("thinking") or "").strip()
        if thinking:
            lines.append("<details>")
            lines.append(f"<summary>思考过程（{len(thinking)} 字）</summary>")
            lines.append("")
            lines.append(thinking)
            lines.append("")
            lines.append("</details>")
            lines.append("")
        tools = m.get("tools") or []
        if tools:
            lines.append("<details>")
            lines.append(f"<summary>工具与文件操作轨迹（{len(tools)} 步）</summary>")
            lines.append("")
            for tr in tools:
                lines.append(f"- {tr}")
            lines.append("")
            lines.append("</details>")
            lines.append("")
        lines.append((m.get("text") or "").strip())
        lines.append("")
    return "\n".join(lines)


def extract_conversation_signals(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Scan 100% of conversation turns to distill user intents, touched files, commands, and milestones."""
    user_requests: list[str] = []
    modified_files: list[str] = []
    seen_files: set[str] = set()
    commands: list[str] = []
    seen_cmds: set[str] = set()
    milestones: list[str] = []
    total_tool_steps = 0
    total_chars = 0

    def _add_file(fp: str) -> None:
        clean = fp.strip().replace("%20", " ").rstrip(".,;:")
        if not clean or len(clean) < 3:
            return
        key = clean.lower().replace("/", "\\")
        if key not in seen_files:
            seen_files.add(key)
            modified_files.append(clean)

    for m in messages:
        role = m.get("role", "")
        text = (m.get("text") or "").strip()
        total_chars += len(text)
        tools = m.get("tools") or []
        total_tool_steps += len(tools)

        if role == "user":
            if text:
                compact = re.sub(r"\s+", " ", text).strip()
                user_requests.append(compact)
        else:
            # Extract structured tool traces
            for tr in tools:
                if tr.startswith(("修改文件:", "写入文件:")):
                    _add_file(tr.split(":", 1)[1])
                elif tr.startswith("执行命令"):
                    ck = tr.lower()
                    if ck not in seen_cmds:
                        seen_cmds.add(ck)
                        commands.append(tr)

            # Extract file references cited in assistant summaries
            for uri in _FILE_URI_RE.findall(text):
                _add_file(uri)
            for wp in _WIN_PATH_RE.findall(text):
                if "." in Path(wp).name:
                    _add_file(wp)

            # Extract concise milestone summary from each assistant turn
            if text and text != "（仅包含思考或工具调用步骤）":
                # Prefer headings or first meaningful non-empty lines
                lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("```")]
                key_lines = [ln for ln in lines if ln.startswith(("#", "- ", "* ", "1.", "2.", "3."))][:4]
                if not key_lines:
                    key_lines = lines[:2]
                snippet = " / ".join(re.sub(r"^#+\s*", "", ln) for ln in key_lines)
                snippet = re.sub(r"\s+", " ", snippet).strip()
                if snippet:
                    milestones.append(snippet[:260] + ("…" if len(snippet) > 260 else ""))

    return {
        "user_requests": user_requests,
        "modified_files": modified_files,
        "commands": commands,
        "milestones": milestones,
        "total_tool_steps": total_tool_steps,
        "total_chars": total_chars,
        "total_messages": len(messages),
    }


def generate_handoff_markdown(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    project: dict[str, Any] | None = None,
    target_harness: str = "universal",
    mode: str = "distill",
    recent_turns: int = 0,
    extra_note: str = "",
    archive_file: str = "",
) -> str:
    """Build a full-conversation continuation prompt (distilled across 100% turns, or full verbatim)."""
    # Always read 100% of the conversation with zero artificial message cap
    messages = read_conversation_messages(cfg, conv["uid"], max_messages=0)
    signals = extract_conversation_signals(messages)

    target_labels = {
        "antigravity": "Antigravity",
        "codex": "Codex",
        "cherry_studio": "Cherry Studio",
        "universal": "任意 Harness（Codex / Antigravity / Cherry Studio）",
    }
    target_name = target_labels.get(target_harness, target_harness)

    proj_name = (project.get("display_name") or project.get("folder_name")) if project else conv.get("project_label", "")
    proj_path = (project.get("path") if project else conv.get("workspace_path", "")) or "（无本地目录）"
    proj_cat = project.get("category", "") if project else ""
    proj_tags = ", ".join(project.get("tags", [])) if project else ""
    proj_summary = project.get("summary", "") if project else ""
    top_items = project.get("top_items", []) if project else []

    shared_memory = ""
    if project and project.get("exists"):
        mem_path = Path(project["path"]) / ".harness" / "MEMORY.md"
        if mem_path.exists():
            try:
                shared_memory = mem_path.read_text(encoding="utf-8", errors="ignore").strip()[:3500]
            except Exception:
                pass

    # Mode 2: Full Verbatim (zero truncation across every turn, ideal for 1M context models)
    if mode == "full":
        header = [
            f"# 跨 Harness 全量无截断交接提示词（→ {target_name}）",
            "",
            f"> 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')} | 来源：{conv.get('harness_label')} (`{conv.get('uid')}`)",
            f"> 覆盖范围：**100% 全量对话**（共 {len(messages)} 条消息 / {len(signals['user_requests'])} 轮提问 / {signals['total_tool_steps']} 步工具轨迹 / {signals['total_chars']} 字）",
            "",
            "你现在正在无缝接力以下完整会话。请直接继承全部历史决策、代码改动与用户偏好，无需重复已完成工作；快速确认当前目录最新状态后即可继续执行我的下一条指令。",
            "",
            "## 项目上下文",
            f"- **项目名称**：{proj_name}",
            f"- **工作目录**：`{proj_path}`",
        ]
        if extra_note.strip():
            header.extend(["", "## 本次接力指令（重点）", extra_note.strip()])
        if shared_memory:
            header.extend(["", "## 项目共享记忆（`.harness/MEMORY.md`）", shared_memory])
        header.extend(["", "---", "", format_conversation_markdown(conv, messages)])
        return "\n".join(header)

    # Mode 1 (Default): Full-Conversation Distillation (covers 100% turns without blind tail slicing)
    def _clip(text: str, limit: int) -> str:
        t = text.strip()
        return t if len(t) <= limit else t[:limit] + "\n...（略，完整原文见归档）"

    lines = [
        f"# 跨 Harness 全对话无损接力交接卡（→ {target_name}）",
        "",
        f"> 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')} | 来源：{conv.get('harness_label')} (`{conv.get('uid')}`)",
        f"> 覆盖范围：**全对话 100% 提炼**（共 {len(messages)} 条消息 · {len(signals['user_requests'])} 轮用户需求 · {signals['total_tool_steps']} 步工具/文件操作）",
        "",
        "请直接以「换一个模型继续同一条会话」的方式接手本项目，**不要推翻已落地的设计与代码**，先核对工作目录当前状态，然后直接衔接推进。",
        "",
        "## 1. 项目概览",
        f"- **项目名称**：{proj_name}",
        f"- **工作目录**：`{proj_path}`",
    ]
    if proj_cat or proj_tags:
        lines.append(f"- **分类 / 标签**：{proj_cat or '未分类'} | {proj_tags or '无'}")
    if proj_summary:
        lines.append(f"- **项目摘要**：{proj_summary}")
    if top_items:
        lines.append(f"- **目录顶层文件**：`{'`, `'.join(top_items[:15])}`")
    if archive_file:
        lines.append(f"- **全量逐字对话归档**：`{archive_file}`（如需追溯任意细节可直接读取）")

    if extra_note.strip():
        lines.extend(["", "## 2. 本次交接的下一步指令（优先执行）", extra_note.strip()])

    if shared_memory:
        lines.extend(["", "## 3. 项目共享记忆（`.harness/MEMORY.md`）", shared_memory])

    # Section: 100% of all user requests chronologically so early constraints & corrections are never lost
    if signals["user_requests"]:
        lines.extend(["", f"## 4. 全对话用户需求与纠偏演进（共 {len(signals['user_requests'])} 轮，100% 覆盖）"])
        for idx, req_txt in enumerate(signals["user_requests"], 1):
            limit = 420 if idx == 1 or idx >= len(signals["user_requests"]) - 2 else 220
            lines.append(f"{idx}. {_clip(req_txt, limit)}")

    # Section: Modified files & executed commands across the entire session
    if signals["modified_files"] or signals["commands"]:
        lines.extend(["", "## 5. 已涉及/修改的文件与操作轨迹（全对话汇总）"])
        if signals["modified_files"]:
            lines.append("**关键文件 / 路径**：")
            for fp in signals["modified_files"][:40]:
                lines.append(f"- `{fp}`")
            if len(signals["modified_files"]) > 40:
                lines.append(f"- … 以及其余 {len(signals['modified_files']) - 40} 个路径")
        if signals["commands"]:
            lines.append("")
            lines.append("**关键执行命令**：")
            for cmd in signals["commands"][-20:]:
                lines.append(f"- {cmd}")

    # Section: Milestones across earlier turns
    if len(signals["milestones"]) > 2:
        earlier = signals["milestones"][:-2]
        lines.extend(["", f"## 6. 历史阶段进展摘要（前 {len(earlier)} 轮助手产出）"])
        for idx, ms in enumerate(earlier[-24:], max(1, len(earlier) - 23)):
            lines.append(f"- 第 {idx} 阶段：{ms}")

    # Section: High-fidelity recent tail (or all messages if conversation is short)
    tail_count = recent_turns if recent_turns > 0 else (len(messages) if len(messages) <= 10 else 6)
    tail = messages[-tail_count:] if messages else []
    if tail:
        title_note = "完整对话上下文" if len(tail) == len(messages) else f"最近 {len(tail)} 条高保真衔接上下文"
        lines.extend(["", f"## 7. {title_note}", ""])
        for m in tail:
            who = "用户" if m["role"] == "user" else "助手"
            lines.append(f"**[{who}]**")
            m_tools = m.get("tools") or []
            if m_tools:
                lines.append("> 工具轨迹：" + "；".join(m_tools[:8]) + ("…" if len(m_tools) > 8 else ""))
            lines.append(_clip(m.get("text", ""), 3000))
            lines.append("")

    lines.extend(
        [
            "---",
            "**接力约定**：完成阶段性工作后，请将关键结论、变更文件和下一步待办同步更新到项目目录的 `.harness/MEMORY.md`，以便下次在任意 Harness 无缝继续。",
        ]
    )
    return "\n".join(lines)


def write_handoff_to_project(folder_path: str, content: str) -> str:
    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        raise ValueError(f"项目目录不存在: {folder_path}")
    hdir = Path(norm_p) / ".harness"
    hdir.mkdir(parents=True, exist_ok=True)
    target = hdir / "HANDOFF.md"
    target.write_text(content, encoding="utf-8")
    return str(target)


def sync_shared_memory_bridge(
    folder_path: str,
    project_meta: dict[str, Any],
    memory_content: str | None = None,
    wire_agent_files: bool = True,
) -> dict[str, str]:
    """Create/update .harness/MEMORY.md and wire non-destructive pointers into AGENTS.md & GEMINI.md."""
    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        raise ValueError(f"项目目录不存在: {folder_path}")

    hdir = Path(norm_p) / ".harness"
    hdir.mkdir(parents=True, exist_ok=True)
    write_local_project_meta(norm_p, project_meta)

    mem_file = hdir / "MEMORY.md"
    if memory_content is not None:
        mem_file.write_text(memory_content, encoding="utf-8")
    elif not mem_file.exists():
        display = project_meta.get("display_name") or Path(norm_p).name
        cat = project_meta.get("category", "未分类")
        summary = project_meta.get("summary", "")
        default_mem = (
            f"# {display} · 跨 Harness 共享记忆\n\n"
            f"> 精简规范：全文控制在 **100 行以内**，只留高密度事实与踩坑结论，避免冷启动浪费 Token。\n\n"
            f"- **目录名**：`{Path(norm_p).name}` | **分类**：{cat}\n"
            f"- **定位**：{summary or '（一句话说明项目目标与运行方式）'}\n\n"
            f"## 1. 核心架构与硬约束\n"
            f"- （记录核心入口、构建/部署命令与不可违背的工程规范）\n\n"
            f"## 2. 下步行动\n"
            f"- [ ] （填写当前待办，完成后改为 `- [x]`）\n\n"
            f"## 3. AI 踩坑与经验记录（只追加）\n"
            f"- （格式：`- YYYY-MM-DD：问题现象 -> 根因与规避方法`，防止后续 AI 重复踩坑）\n"
        )
        mem_file.write_text(default_mem, encoding="utf-8")

    result = {"memory_file": str(mem_file)}

    if wire_agent_files:
        display = project_meta.get("display_name") or Path(norm_p).name
        bridge_block = (
            f"{SHARED_BLOCK_START}\n"
            f"## 跨 Harness 共享记忆（由 Harness Hub 维护）\n"
            f"- **项目名称**：{display}\n"
            f"- **开工必读**：先读 `.harness/MEMORY.md`（重点看「下步行动」与「AI 踩坑与经验记录」），禁止无目的全仓扫盘；若存在 `.harness/HANDOFF.md` 按需查阅。\n"
            f"- **完工追加**：完成重要改动或踩坑后，更新 `.harness/MEMORY.md` 中的待办勾选，并在「AI 踩坑与经验记录」追加 1 行带日期（`YYYY-MM-DD`）的结论，**严格控制全文 ≤ 100 行**。\n"
            f"{SHARED_BLOCK_END}\n"
        )
        for fname in ("AGENTS.md", "GEMINI.md"):
            fpath = Path(norm_p) / fname
            if fpath.exists():
                existing = fpath.read_text(encoding="utf-8", errors="ignore")
                if SHARED_BLOCK_START in existing and SHARED_BLOCK_END in existing:
                    updated = re.sub(
                        re.escape(SHARED_BLOCK_START) + r".*?" + re.escape(SHARED_BLOCK_END) + r"\n?",
                        bridge_block,
                        existing,
                        flags=re.S,
                    )
                else:
                    updated = bridge_block + "\n" + existing
                fpath.write_text(updated, encoding="utf-8")
            else:
                fpath.write_text(bridge_block, encoding="utf-8")
            result[fname] = str(fpath)

    return result


def create_standardized_project(
    root_dir: str,
    name: str,
    category: str = "未分类",
    tags: list[str] | None = None,
    summary: str = "",
    use_date_prefix: bool = True,
) -> dict[str, Any]:
    """Create a cleanly named new project folder pre-wired for all 3 harnesses."""
    root = Path(normalize_path(root_dir))
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)
    clean_name = re.sub(r'[<>:"/\\|?*]+', "_", name.strip()).strip(" .")
    if not clean_name:
        raise ValueError("项目名称不能为空")
    folder_name = f"{time.strftime('%Y-%m-%d')}_{clean_name}" if use_date_prefix else clean_name
    target = root / folder_name
    target.mkdir(parents=True, exist_ok=True)

    meta = {
        "display_name": name.strip(),
        "category": category or "未分类",
        "tags": tags or [],
        "summary": summary.strip(),
        "status": "active",
        "pinned": False,
        "notes": "",
    }
    update_project_metadata(str(target), meta, sync_to_folder=True)
    bridge = sync_shared_memory_bridge(str(target), meta, wire_agent_files=True)
    return {
        "path": str(target),
        "folder_name": folder_name,
        "meta": meta,
        "bridge": bridge,
    }
