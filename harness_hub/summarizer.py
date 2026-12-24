"""Executive human-readable session & project summaries + cross-harness handoff bundle generator.

Produces:
1. Single-session report:
   - Crisp 15-second Executive Summary for humans (one-liner, 3-5 core themes, 4-6 real highlights,
     3-5 titled reusable prompts, current status) + optional AI LLM polish
   - Detailed archive (timeline, files, commands, commits) kept secondary/collapsible
2. Whole-project summary bundle across all 3 harnesses (Antigravity / Codex / Cherry Studio):
   - Human-readable Project Summary (PROJECT_SUMMARY.md — 30-second executive overview!)
   - AI Handoff Document (HANDOFF.md)
   - Ready-to-paste Handoff Prompt (HANDOFF_PROMPT.md)
   - Shared Memory File (MEMORY.md, optional & toggleable)
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from .adapters import read_conversation_messages
from .handoff import SHARED_BLOCK_END, SHARED_BLOCK_START, extract_conversation_signals
from .llm_polish import (
    get_llm_summary_config,
    polish_project_summary_with_llm,
    polish_session_summary_with_llm,
)
from .paths import normalize_path

_TRIVIAL_PROMPTS = {
    "好的", "好", "行", "可以", "继续", "谢谢", "嗯", "ok", "yes", "y", "go",
    "done", "继续吧", "开始吧", "没问题", "同意", "确认", "对", "是的", "收到",
    "开始", "执行", "改吧", "下一步", "接着做", "不错", "很好", "完美",
}

_MIRROR_PREFIX_RE = re.compile(r"^\[(Antigravity|Codex|Cherry\s*Studio)\]\s*", re.I)
_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_STACK_NOISE_RE = re.compile(r"(Traceback \(most recent call last\)|^\s+at\s+\S+\(|^\s+File \")", re.M)
_SYSTEM_WRAPPER_RE = re.compile(r"<(CONTEXT_SUMMARY|SYSTEM_MESSAGE|USER_REQUEST|ADDITIONAL_METADATA)>", re.I)

# Boilerplate headings / empty phrases that MUST NEVER appear as "achievements"
_JUNK_ACHIEVEMENT_RE = re.compile(
    r"^(根因定位|已完成的?准备|已完成以下|主要改动|改动如下|验证结果|验证与提交|总结如下|"
    r"以下是|下面逐条|已完成全部|修改说明|核心改动|修复说明|下一步|注意事项|背景与问题|"
    r"PermissionError|Traceback|File \")",
    re.I,
)

_CONVENTIONAL_PREFIX_RE = re.compile(r"^(feat|fix|refactor|perf|chore|docs|style|test)(\([^)]+\))?:\s*", re.I)

_PROMPT_CATEGORIES: list[tuple[str, list[str]]] = [
    ("架构与规范", ["架构", "模块化", "拆分", "规范", "目录", "重构", "解耦", "接口", "schema", "design", "refactor", "modular"]),
    ("UI 与交互要求", ["界面", "前端", "风格", "统一", "按钮", "进度", "折叠", "收纳", "分类", "布局", "样式", "卡片", "侧边栏", "ui", "ux"]),
    ("功能与产品设计", ["增加功能", "新增", "实现", "做一个", "开发", "支持", "一键", "生成", "总结", "报告", "交接", "同步", "迁移", "导出", "瘦身"]),
    ("纠偏与质量把关", ["错的", "不对", "不应该", "为什么", "报错", "失败", "没有", "问题", "修复", "漏掉", "核对", "检查", "这么长", "bug", "error", "fix"]),
    ("自动化与脚本", ["脚本", "自动", "批量", "定时", "cli", "bat", "python", "git", "同步到", "合并"]),
]

_THEME_BUCKETS: list[tuple[str, list[str]]] = [
    ("界面重构与视觉统一", ["前端", "界面", "风格", "统一", "布局", "侧边栏", "卡片", "折叠", "收纳", "分类", "进度", "抽屉", "ui", "ux", "css", "tsx"]),
    ("跨端同步与多端互通", ["同步", "跨端", "三端", "antigravity", "codex", "cherry", "交接", "记忆", "memory", "handoff", "侧边栏"]),
    ("目录整理、迁移与瘦身", ["迁移", "目录", "文件夹", "合并", "休眠", "整理", "瘦身", "备份", "清理", "回收", "e:\\harness"]),
    ("新功能开发与能力扩展", ["新增", "增加功能", "支持", "一键", "总结", "报告", "提示词", "开关", "显隐", "git", "token", "插件", "skill"]),
    ("问题排查与缺陷修复", ["修复", "报错", "失败", "错的", "不对", "bug", "error", "permissionerror", "乱码", "回滚", "校验"]),
]

_DELIVERABLE_LINE_RE = re.compile(
    r"(已(?:完成|实现|新增|修复|更新|升级|重构|迁移|提交|验证|生成|清理|合并|写入|建立|补齐|优化)|"
    r"新增了|修复了|完成了|实现了|创建了|支持|提供|Built|Fixed|Added|Created)",
    re.I,
)

_DIR_ROLE_HINTS: dict[str, str] = {
    "studio": "前端 Web 控制台与交互界面",
    "frontend": "前端界面源码",
    "web": "Web 前端页面",
    "src": "核心源代码目录",
    "app": "应用主程序目录",
    "api": "后端 API 接口层",
    "server": "服务端程序",
    "backend": "后端服务逻辑",
    "harness_hub": "Python 核心引擎与三端同步模块",
    "scripts": "自动化与辅助脚本",
    "docs": "项目文档与设计资料",
    "assets": "静态图片与媒体资源",
    "tests": "自动化测试目录",
    "data": "本地索引、配置与回滚数据",
    "archive": "历史压缩包与归档文件",
    "logs": "运行日志目录",
    ".harness": "跨端共享记忆与交接文档目录",
}


def _strip_md_noise(text: str) -> str:
    """Turn messy markdown fragments into clean human-readable plain Chinese prose."""
    s = (text or "").strip()
    if not s:
        return ""
    s = re.sub(r"\[([^\]]+)\]\((?:file:///|https?://)[^)]+\)", r"\1", s)
    s = re.sub(r"^[#*\->\d.\s]+", "", s)
    s = s.replace("**", "").replace("__", "")
    # Remove unbalanced or noisy backticks around long paths
    s = re.sub(r"`([^`]{1,80})`", r"\1", s)
    s = s.replace("`", "")
    # Collapse spaces & trailing punctuation artifacts
    s = re.sub(r"\s+", " ", s).strip(" ·•-:：;；")
    return s


def _clean_prompt_text(raw: str) -> str:
    txt = (raw or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"</?(?:USER_REQUEST|ADDITIONAL_METADATA)[^>]*>", "", txt).strip()
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt


def _classify_prompt(text: str) -> str:
    low = text.lower()
    best_cat = "核心指令"
    best_hits = 0
    for cat, kws in _PROMPT_CATEGORIES:
        hits = sum(1 for kw in kws if kw in low)
        if hits > best_hits:
            best_hits = hits
            best_cat = cat
    return best_cat


def _make_short_prompt_title(raw: str, category: str) -> str:
    """Create a crisp 1-line title (<= 24 chars) so prompts are scannable at a glance."""
    lines = [
        _strip_md_noise(ln)
        for ln in raw.splitlines()
        if _strip_md_noise(ln) and not re.match(r"^[A-Za-z]:\\", ln.strip())
    ]
    if not lines:
        return category
    first = lines[0]
    if (len(first) <= 8 or first in ("增加功能", "我现在有一个问题", "暂时不做", "1.", "2.")) and len(lines) > 1:
        first = lines[1]
    first = re.sub(r"^(请帮我|帮我|给我|我要|我想|麻烦|能不能|需要)\s*", "", first)
    first = re.split(r"[。！？!?；;\n]", first)[0].strip()
    if len(first) > 26:
        first = first[:25].rstrip("，、 ") + "…"
    return first or category


def extract_useful_prompts(messages: list[dict[str, Any]], max_items: int = 10) -> list[dict[str, Any]]:
    """Score and extract reusable, high-signal user prompts with concise human titles."""
    candidates: list[dict[str, Any]] = []
    seen_norm: set[str] = set()
    turn_idx = 0

    for m in messages:
        if m.get("role") != "user":
            continue
        turn_idx += 1
        raw = _clean_prompt_text(m.get("text") or "")
        if not raw or _SYSTEM_WRAPPER_RE.search(raw):
            continue

        compact = re.sub(r"\s+", " ", raw).strip()
        norm = compact.lower().rstrip("。！？.!? ")
        if len(norm) < 8 or norm in _TRIVIAL_PROMPTS or norm in seen_norm:
            continue

        without_code = _CODE_BLOCK_RE.sub("", raw).strip()
        if bool(_STACK_NOISE_RE.search(raw)) and len(without_code) < 60:
            continue
        # Skip pure file path dumps
        non_empty_lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if non_empty_lines and all(re.match(r"^[A-Za-z]:\\", ln) for ln in non_empty_lines[:3]):
            continue

        score = 40
        reasons: list[str] = []
        if 14 <= len(compact) <= 320:
            score += 22
            reasons.append("凝练清晰")
        elif len(compact) > 320:
            score += 10
            reasons.append("含完整需求")
        if "\n" in raw and len(non_empty_lines) >= 2:
            score += 10
            reasons.append("结构分点")
        if re.search(r"(不要|必须|统一|保持|并且|同时|支持|可选择|一键|自动|确保|简洁|快速)", compact):
            score += 18
            reasons.append("明确约束")
        if turn_idx == 1:
            score += 12
            reasons.append("开场定调")
        if re.search(r"(不对|错的|为什么|不应该|这么长|体验)", compact):
            score += 8
            reasons.append("关键纠偏")

        if score < 48:
            continue

        seen_norm.add(norm)
        cat = _classify_prompt(compact)
        title = _make_short_prompt_title(raw, cat)
        excerpt = raw if len(raw) <= 220 else raw[:220].rstrip() + "…"
        candidates.append(
            {
                "turn": turn_idx,
                "title": title,
                "category": cat,
                "score": min(100, score),
                "prompt": excerpt,
                "full_prompt": raw[:1200],
                "reason": " · ".join(reasons[:2]) or "有效提示词",
                "timestamp": (m.get("timestamp") or "")[:19].replace("T", " "),
            }
        )

    top = sorted(candidates, key=lambda x: (-x["score"], x["turn"]))[:max_items]
    top.sort(key=lambda x: x["turn"])
    return top


def extract_task_timeline(messages: list[dict[str, Any]], max_steps: int = 20) -> list[dict[str, Any]]:
    """Pair user intents with assistant outcomes for the collapsible detail timeline."""
    steps: list[dict[str, Any]] = []
    turn_num = 0
    i = 0
    n = len(messages)

    while i < n:
        m = messages[i]
        if m.get("role") != "user":
            i += 1
            continue
        turn_num += 1
        req_text = _clean_prompt_text(m.get("text") or "")
        compact_req = re.sub(r"\s+", " ", req_text).strip()

        assistant_texts: list[str] = []
        touched_in_turn: list[str] = []
        tool_count = 0
        j = i + 1
        while j < n and messages[j].get("role") != "user":
            am = messages[j]
            atxt = (am.get("text") or "").strip()
            if atxt and atxt != "（仅包含思考或工具调用步骤）":
                assistant_texts.append(atxt)
            for tr in am.get("tools") or []:
                tool_count += 1
                if tr.startswith(("修改文件:", "写入文件:")):
                    fp = tr.split(":", 1)[1].strip()
                    if fp and fp not in touched_in_turn:
                        touched_in_turn.append(fp)
            j += 1

        if compact_req and compact_req.lower().rstrip("。！？.!? ") not in _TRIVIAL_PROMPTS:
            outcome = ""
            if assistant_texts:
                last_reply = assistant_texts[-1]
                lines = [
                    _strip_md_noise(ln)
                    for ln in last_reply.splitlines()
                    if ln.strip() and not ln.strip().startswith(("```", "|", "---", ">"))
                ]
                lines = [ln for ln in lines if len(ln) >= 8 and not _JUNK_ACHIEVEMENT_RE.match(ln)]
                deliv = [ln for ln in lines if _DELIVERABLE_LINE_RE.search(ln)][:2]
                chosen = deliv or lines[:2]
                outcome = "；".join(chosen)
                if len(outcome) > 150:
                    outcome = outcome[:150] + "…"
            if not outcome and tool_count > 0:
                outcome = f"执行了 {tool_count} 步工具/文件操作"

            steps.append(
                {
                    "turn": turn_num,
                    "request": compact_req[:120] + ("…" if len(compact_req) > 120 else ""),
                    "outcome": outcome or "已完成响应与处理",
                    "files": [Path(f).name for f in touched_in_turn[:4]],
                    "tool_steps": tool_count,
                    "timestamp": (m.get("timestamp") or "")[:19].replace("T", " "),
                }
            )
        i = j

    if len(steps) > max_steps:
        return steps[:5] + steps[-(max_steps - 5) :]
    return steps


def extract_deliverables(messages: list[dict[str, Any]], signals: dict[str, Any]) -> dict[str, Any]:
    """Extract clean concrete deliverables (strictly filtering boilerplate & broken markdown)."""
    achievements: list[str] = []
    seen_ach: set[str] = set()

    for m in messages:
        if m.get("role") != "assistant":
            continue
        text = (m.get("text") or "").strip()
        if not text:
            continue
        for raw_ln in text.splitlines():
            ln = raw_ln.strip()
            if not ln or ln.startswith(("```", "|", ">", "!", "http")):
                continue
            if not _DELIVERABLE_LINE_RE.search(ln):
                continue
            clean = _strip_md_noise(ln)
            if len(clean) < 12 or len(clean) > 130:
                continue
            if _JUNK_ACHIEVEMENT_RE.match(clean):
                continue
            # Skip lines that are just raw file paths or colon-ended headings
            if clean.endswith((":", "：")) or re.match(r"^[A-Za-z]:\\", clean):
                continue
            key = clean[:32].lower()
            if key not in seen_ach:
                seen_ach.add(key)
                achievements.append(clean)

    file_groups: dict[str, list[str]] = {
        "前端界面与组件": [],
        "后端逻辑与接口": [],
        "脚本与配置": [],
        "文档与报告": [],
        "其他文件": [],
    }
    for fp in signals.get("modified_files", [])[:60]:
        low = fp.lower()
        name = Path(fp).name or fp
        if any(low.endswith(ext) for ext in (".tsx", ".ts", ".jsx", ".js", ".css", ".scss", ".html", ".vue")):
            file_groups["前端界面与组件"].append(fp)
        elif any(low.endswith(ext) for ext in (".py", ".go", ".rs", ".java", ".cs", ".cpp", ".c", ".sql")):
            file_groups["后端逻辑与接口"].append(fp)
        elif any(low.endswith(ext) for ext in (".json", ".yaml", ".yml", ".toml", ".bat", ".ps1", ".sh", ".env", ".ini")):
            file_groups["脚本与配置"].append(fp)
        elif any(low.endswith(ext) for ext in (".md", ".txt", ".pdf", ".docx")):
            file_groups["文档与报告"].append(fp)
        elif "." in name:
            file_groups["其他文件"].append(fp)

    file_groups = {k: v for k, v in file_groups.items() if v}

    return {
        "achievements": achievements[-12:],
        "file_groups": file_groups,
        "files_total": len(signals.get("modified_files", [])),
        "commands": signals.get("commands", [])[-12:],
    }


def _read_recent_git_commits(folder_path: str, limit: int = 12) -> list[dict[str, str]]:
    if not folder_path or not os.path.isdir(os.path.join(folder_path, ".git")):
        return []
    try:
        out = subprocess.check_output(
            ["git", "-C", folder_path, "log", f"-n{limit}", "--pretty=format:%h|%ad|%s", "--date=short"],
            stderr=subprocess.DEVNULL,
            timeout=4,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        commits: list[dict[str, str]] = []
        for ln in out.splitlines():
            parts = ln.split("|", 2)
            if len(parts) == 3:
                commits.append({"hash": parts[0], "date": parts[1], "subject": parts[2]})
        return commits
    except Exception:
        return []


def _read_git_status_summary(folder_path: str) -> dict[str, Any]:
    if not folder_path or not os.path.isdir(os.path.join(folder_path, ".git")):
        return {"is_git": False, "branch": "", "dirty_files": []}
    try:
        branch = subprocess.check_output(
            ["git", "-C", folder_path, "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL,
            timeout=3,
            text=True,
            encoding="utf-8",
            errors="ignore",
        ).strip()
        status_out = subprocess.check_output(
            ["git", "-C", folder_path, "status", "--short"],
            stderr=subprocess.DEVNULL,
            timeout=3,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        dirty = [ln.strip() for ln in status_out.splitlines() if ln.strip()][:25]
        return {"is_git": True, "branch": branch, "dirty_files": dirty}
    except Exception:
        return {"is_git": True, "branch": "", "dirty_files": []}


def _clean_commit_subject(subj: str) -> str:
    return _CONVENTIONAL_PREFIX_RE.sub("", (subj or "").strip()).strip()


def _cluster_into_themes(
    commits: list[dict[str, str]],
    timeline: list[dict[str, Any]],
    max_themes: int = 4,
) -> list[dict[str, Any]]:
    """Cluster commits + timeline items into 3-4 crisp human themes instead of 24 raw turns."""
    buckets: dict[str, list[str]] = {name: [] for name, _ in _THEME_BUCKETS}

    # Prefer clean git commit subjects first (highest signal-to-noise!)
    source_items: list[str] = []
    for c in commits[:14]:
        s = _clean_commit_subject(c.get("subject", ""))
        if len(s) >= 6:
            source_items.append(s)
    for st in timeline:
        req = _make_short_prompt_title(st.get("request", ""), "")
        if len(req) >= 6:
            source_items.append(req)

    for text in source_items:
        low = text.lower()
        best_bucket = ""
        best_hits = 0
        for bname, kws in _THEME_BUCKETS:
            hits = sum(1 for kw in kws if kw in low)
            if hits > best_hits:
                best_hits = hits
                best_bucket = bname
        if best_bucket:
            if text not in buckets[best_bucket]:
                buckets[best_bucket].append(text)

    themes: list[dict[str, Any]] = []
    for bname, items in buckets.items():
        if not items:
            continue
        # Join top 2 clean items without ugly mid-word cuts
        concise = "；".join(it if len(it) <= 46 else it[:45] + "…" for it in items[:2])
        if len(items) > 2:
            concise += f" 等 {len(items)} 项"
        themes.append({"title": bname, "desc": concise, "count": len(items)})

    themes.sort(key=lambda x: -x["count"])
    if not themes and timeline:
        for st in timeline[:3]:
            themes.append(
                {
                    "title": _make_short_prompt_title(st["request"], "核心事项"),
                    "desc": st["outcome"][:65],
                    "count": 1,
                }
            )
    return themes[:max_themes]


def _detect_tech_stack(folder_path: str) -> list[str]:
    if not folder_path or not os.path.isdir(folder_path):
        return []
    root = Path(folder_path)
    stack: list[str] = []

    def _add(lbl: str) -> None:
        if lbl not in stack:
            stack.append(lbl)

    if any(root.glob("*.py")) or (root / "requirements.txt").exists() or (root / "pyproject.toml").exists():
        _add("Python")
    for pkg_path in (root / "package.json", root / "studio" / "package.json", root / "frontend" / "package.json"):
        if pkg_path.exists():
            txt = pkg_path.read_text(encoding="utf-8", errors="ignore").lower()
            if '"react"' in txt:
                _add("React")
            if '"vue"' in txt:
                _add("Vue")
            if '"typescript"' in txt:
                _add("TypeScript")
            if '"vite"' in txt:
                _add("Vite")
            if '"tailwindcss"' in txt:
                _add("Tailwind CSS")
            if '"electron"' in txt:
                _add("Electron")
            if not any(x in stack for x in ("React", "Vue", "Electron")):
                _add("Node.js")
    if (root / "Cargo.toml").exists():
        _add("Rust")
    if (root / "go.mod").exists():
        _add("Go")
    if (root / "Assets").is_dir() and (root / "ProjectSettings").is_dir():
        _add("Unity")
    if (root / "Dockerfile").exists() or (root / "docker-compose.yml").exists():
        _add("Docker")
    if any(root.glob("**/*.sqlite")) or any(root.glob("*.db")):
        _add("SQLite")
    return stack[:6]


def _read_readme_brief(folder_path: str) -> str:
    if not folder_path or not os.path.isdir(folder_path):
        return ""
    for fname in ("README.md", "readme.md", "README.txt"):
        rp = Path(folder_path) / fname
        if rp.exists():
            try:
                raw = rp.read_text(encoding="utf-8", errors="ignore")
                paras: list[str] = []
                for ln in raw.splitlines():
                    s = ln.strip()
                    if not s or s.startswith(("#", "![", "[![", "---", "```", "|", "<")):
                        continue
                    clean = _strip_md_noise(s)
                    if len(clean) >= 12:
                        paras.append(clean)
                    if len(" ".join(paras)) >= 140:
                        break
                return " ".join(paras)[:220]
            except Exception:
                return ""
    return ""


def _build_directory_map(folder_path: str, top_items: list[str]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for raw in top_items[:14]:
        name = raw.rstrip("/")
        if name.startswith(".") and name not in (".harness",):
            continue
        is_dir = raw.endswith("/")
        low = name.lower()
        role = _DIR_ROLE_HINTS.get(low)
        if not role:
            if low == "readme.md":
                role = "项目说明文档"
            elif low in ("package.json", "pyproject.toml", "requirements.txt"):
                role = "依赖与工程配置"
            elif low.endswith(".bat") or low.endswith(".ps1") or low.endswith(".sh"):
                role = "一键启动 / 运维脚本"
            elif low.endswith(".py"):
                role = "Python 启动或核心脚本"
            elif is_dir:
                role = "功能子目录"
            else:
                continue
        items.append({"name": raw, "role": role})
        if len(items) >= 7:
            break
    return items


def build_session_executive_summary(
    conv: dict[str, Any],
    proj_name: str,
    stats: dict[str, Any],
    timeline: list[dict[str, Any]],
    useful_prompts: list[dict[str, Any]],
    deliverables: dict[str, Any],
    git_commits: list[dict[str, str]],
    git_status: dict[str, Any],
) -> dict[str, Any]:
    """Synthesize a crisp, 15-second human-readable session summary (NOT a raw turn dump)."""
    themes = _cluster_into_themes(git_commits, timeline, max_themes=4)

    # Pick 4-6 cleanest, highest-signal concrete deliverables
    highlights: list[str] = []
    seen_h: set[str] = set()
    for c in git_commits[:6]:
        s = _clean_commit_subject(c["subject"])
        if len(s) >= 8 and s[:24].lower() not in seen_h:
            seen_h.add(s[:24].lower())
            highlights.append(s)
    for ach in deliverables.get("achievements", []):
        if len(highlights) >= 6:
            break
        if ach[:24].lower() not in seen_h:
            seen_h.add(ach[:24].lower())
            highlights.append(ach)

    # Synthesize a crisp 1-sentence TL;DR
    theme_names = "、".join(t["title"] for t in themes[:3])
    if theme_names:
        one_liner = (
            f"本次会话围绕「{proj_name}」开展了 {stats['user_turns']} 轮协作，重点推进了{theme_names}；"
            f"累计涉及 {stats['files_count']} 个文件"
            + (f"、产出 {len(git_commits)} 条近期 Git 提交。" if git_commits else "，已完成核心方案落地。")
        )
    else:
        one_liner = f"本次会话围绕「{conv.get('title', proj_name)}」进行了 {stats['user_turns']} 轮问答与探索。"

    # Crisp status / next step
    next_steps: list[str] = []
    if git_status.get("is_git"):
        dirty_n = len(git_status.get("dirty_files") or [])
        if dirty_n:
            next_steps.append(f"当前分支 {git_status.get('branch')} 尚有 {dirty_n} 处未提交改动，可前往「Git 管理」检查提交。")
        else:
            next_steps.append(f"当前分支 {git_status.get('branch')} 工作区干净，所有成果已安全落盘。")
    if git_commits:
        next_steps.append(f"最新里程碑：{git_commits[0]['hash']} {_clean_commit_subject(git_commits[0]['subject'])}")

    return {
        "one_liner": one_liner,
        "key_themes": themes,
        "highlights": highlights[:6],
        "top_prompts": useful_prompts[:5],
        "next_steps": next_steps[:2],
        "ai_polished": False,
        "ai_model": "",
    }


def generate_session_report(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    project: dict[str, Any] | None = None,
    use_ai: bool = False,
    llm_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Generate a crisp human-readable session summary + optional collapsible details."""
    messages = read_conversation_messages(cfg, conv["uid"], max_messages=0)
    signals = extract_conversation_signals(messages)
    timeline = extract_task_timeline(messages)
    useful_prompts = extract_useful_prompts(messages, max_items=10)
    deliverables = extract_deliverables(messages, signals)

    proj_name = (project.get("display_name") or project.get("folder_name")) if project else conv.get("project_label", "独立对话")
    proj_path = (project.get("path") if project else conv.get("workspace_path", "")) or ""
    models_used = sorted({m["model"] for m in messages if m.get("model")})
    git_commits = _read_recent_git_commits(proj_path, limit=10) if proj_path else []
    git_status = _read_git_status_summary(proj_path) if proj_path else {"is_git": False, "branch": "", "dirty_files": []}

    stats = {
        "total_messages": len(messages),
        "user_turns": len(signals["user_requests"]),
        "tool_steps": signals["total_tool_steps"],
        "total_chars": signals["total_chars"],
        "useful_prompts_count": len(useful_prompts),
        "files_count": deliverables["files_total"],
        "commands_count": len(deliverables["commands"]),
        "achievements_count": len(git_commits) or len(deliverables["achievements"]),
        "models": models_used,
    }

    executive = build_session_executive_summary(
        conv=conv,
        proj_name=proj_name,
        stats=stats,
        timeline=timeline,
        useful_prompts=useful_prompts,
        deliverables=deliverables,
        git_commits=git_commits,
        git_status=git_status,
    )

    if use_ai:
        llm_cfg = dict(get_llm_summary_config(cfg))
        if llm_override:
            for k in ("base_url", "api_key", "model"):
                if llm_override.get(k):
                    llm_cfg[k] = llm_override[k].strip()
        polished = polish_session_summary_with_llm(
            llm_cfg,
            title=conv.get("title", "未命名会话"),
            project_name=proj_name,
            timeline=timeline,
            commits=git_commits,
            prompts=useful_prompts,
        )
        if polished.get("one_liner"):
            executive["one_liner"] = polished["one_liner"]
        if polished.get("key_themes"):
            executive["key_themes"] = polished["key_themes"][:5]
        if polished.get("highlights"):
            executive["highlights"] = polished["highlights"][:6]
        if polished.get("next_steps"):
            executive["next_steps"] = polished["next_steps"][:3]
        executive["ai_polished"] = True
        executive["ai_model"] = polished.get("ai_model", "")

    # Concise, human-readable Markdown Report (readable in 20 seconds!)
    md: list[str] = [
        f"# 会话总结 · {conv.get('title', '未命名会话')}",
        "",
        f"> **一句话结论**：{executive['one_liner']}",
        "",
        f"- **所属项目**：{proj_name} | **来源端**：{conv.get('harness_label', '')} | **规模**：{stats['user_turns']} 轮提问 · {stats['files_count']} 个文件",
        "",
        "## 一、核心做了哪几件事",
    ]
    for idx, th in enumerate(executive["key_themes"], 1):
        md.append(f"{idx}. **{th.get('title', '')}**：{th.get('desc', '')}")

    md.extend(["", "## 二、关键产出成果"])
    for h in executive["highlights"]:
        md.append(f"- {h}")

    if executive["top_prompts"]:
        md.extend(["", f"## 三、最值得复用的提示词（精选 {len(executive['top_prompts'])} 条）"])
        for idx, p in enumerate(executive["top_prompts"], 1):
            md.append(f"{idx}. **[{p['category']}] {p['title']}**")
            prompt_excerpt = re.sub(r"\s+", " ", p["prompt"])[:160]
            md.append(f"   > {prompt_excerpt}")

    if executive["next_steps"]:
        md.extend(["", "## 四、当前状态与收口"])
        for ns in executive["next_steps"]:
            md.append(f"- {ns}")

    return {
        "conversation": conv,
        "stats": stats,
        "executive_summary": executive,
        "tasks_timeline": timeline,
        "useful_prompts": useful_prompts,
        "deliverables": deliverables,
        "git_commits": git_commits,
        "markdown": "\n".join(md),
    }


def write_session_report_to_project(folder_path: str, title: str, content: str) -> str:
    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        raise ValueError(f"项目目录不存在: {folder_path}")
    rdir = Path(norm_p) / ".harness" / "reports"
    rdir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r'[<>:"/\\|?*\s]+', "_", (title or "session").strip())[:40].strip("_") or "session"
    fname = f"{time.strftime('%Y%m%d_%H%M')}_{slug}.md"
    target = rdir / fname
    target.write_text(content, encoding="utf-8")
    return str(target)


def is_project_memory_enabled(folder_path: str) -> bool:
    """Return True if shared memory bridge is active in AGENTS.md / GEMINI.md or MEMORY.md exists without explicit disable."""
    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        return False
    pdir = Path(norm_p)
    meta_file = pdir / ".harness" / "project.json"
    if meta_file.exists():
        try:
            import json
            data = json.loads(meta_file.read_text(encoding="utf-8", errors="ignore"))
            if "memory_enabled" in data:
                return bool(data["memory_enabled"])
        except Exception:
            pass
    for fname in ("AGENTS.md", "GEMINI.md"):
        fpath = pdir / fname
        if fpath.exists():
            try:
                if SHARED_BLOCK_START in fpath.read_text(encoding="utf-8", errors="ignore"):
                    return True
            except Exception:
                pass
    return (pdir / ".harness" / "MEMORY.md").exists()


def set_project_memory_enabled(
    folder_path: str,
    project_meta: dict[str, Any],
    enabled: bool,
) -> dict[str, Any]:
    """Enable or disable shared memory injection cleanly without deleting MEMORY.md content."""
    import json
    from .handoff import sync_shared_memory_bridge

    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        raise ValueError(f"项目目录不存在: {folder_path}")
    pdir = Path(norm_p)
    hdir = pdir / ".harness"
    hdir.mkdir(parents=True, exist_ok=True)

    meta_file = hdir / "project.json"
    meta_data: dict[str, Any] = {}
    if meta_file.exists():
        try:
            meta_data = json.loads(meta_file.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            meta_data = {}
    meta_data["memory_enabled"] = bool(enabled)
    meta_file.write_text(json.dumps(meta_data, ensure_ascii=False, indent=2), encoding="utf-8")

    touched: list[str] = [str(meta_file)]
    if enabled:
        res = sync_shared_memory_bridge(norm_p, project_meta, memory_content=None, wire_agent_files=True)
        touched.extend(res.values())
        return {"memory_enabled": True, "touched": touched, "bridge": res}

    pattern = re.compile(
        re.escape(SHARED_BLOCK_START) + r".*?" + re.escape(SHARED_BLOCK_END) + r"\n*",
        re.S,
    )
    for fname in ("AGENTS.md", "GEMINI.md"):
        fpath = pdir / fname
        if not fpath.exists():
            continue
        existing = fpath.read_text(encoding="utf-8", errors="ignore")
        if SHARED_BLOCK_START in existing and SHARED_BLOCK_END in existing:
            cleaned = pattern.sub("", existing).lstrip("\n")
            if cleaned.strip():
                fpath.write_text(cleaned, encoding="utf-8")
            else:
                fpath.unlink()
            touched.append(str(fpath))
    return {"memory_enabled": False, "touched": touched}


def _dedupe_project_conversations(convs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Deduplicate cross-synced mirror copies like '[Antigravity] Foo' when original 'Foo' is present."""
    def _is_mirror(c: dict[str, Any]) -> bool:
        return bool(_MIRROR_PREFIX_RE.match((c.get("title") or "").strip()))

    ordered = sorted(
        convs,
        key=lambda c: (1 if _is_mirror(c) else 0, -(c.get("updated_ts") or 0)),
    )
    unique: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    skipped_mirrors = 0

    for c in ordered:
        raw_title = (c.get("title") or "").strip()
        base = _MIRROR_PREFIX_RE.sub("", raw_title).strip().lower()
        if _is_mirror(c) and base and base in seen_titles:
            skipped_mirrors += 1
            continue
        if base:
            seen_titles.add(base)
        unique.append(c)

    unique.sort(key=lambda c: c.get("updated_ts") or 0)
    return unique, skipped_mirrors


def _extract_existing_memory_pitfalls(folder_path: str) -> list[str]:
    """Preserve valid dated pitfalls already recorded in .harness/MEMORY.md."""
    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        return []
    mem_path = Path(norm_p) / ".harness" / "MEMORY.md"
    if not mem_path.exists():
        return []
    try:
        text = mem_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []

    items: list[str] = []
    in_section = False
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if ln.startswith("## "):
            if in_section:
                break
            if ln.startswith("## 3.") or "踩坑与经验" in ln:
                in_section = True
            continue
        if not in_section or not ln.startswith("- "):
            continue
        body = ln[2:].strip()
        if not body or body.startswith(("（格式", "（完成排障后")):
            continue
        items.append(ln)
    return items


def generate_project_summary_bundle(
    cfg: dict[str, Any],
    project: dict[str, Any],
    project_convs: list[dict[str, Any]],
    include_memory: bool = True,
    target_harness: str = "universal",
    use_ai: bool = False,
    llm_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Aggregate ALL conversations of a project into:
    0) Human-readable Executive Project Summary (project_brief + PROJECT_SUMMARY.md)
    1) AI Handoff Document (HANDOFF.md)
    2) Ready-to-paste Handoff Prompt (HANDOFF_PROMPT.md)
    3) Shared Memory File (MEMORY.md, optional)
    """
    active_convs = [c for c in project_convs if (c.get("status") or "active") != "quarantined"]
    unique_convs, skipped_mirrors = _dedupe_project_conversations(active_convs)

    proj_name = project.get("display_name") or project.get("folder_name") or "未命名项目"
    proj_path = project.get("path") or ""
    top_items = project.get("top_items") or []
    git_commits = _read_recent_git_commits(proj_path, limit=15)
    git_status = _read_git_status_summary(proj_path)
    tech_stack = _detect_tech_stack(proj_path)
    readme_brief = _read_readme_brief(proj_path)
    directory_map = _build_directory_map(proj_path, top_items)

    sessions_overview: list[dict[str, Any]] = []
    all_prompts: list[dict[str, Any]] = []
    all_achievements: list[str] = []
    seen_ach: set[str] = set()
    all_files: list[str] = []
    seen_files: set[str] = set()
    all_commands: list[str] = []
    seen_cmds: set[str] = set()
    all_constraints: list[str] = []
    all_timeline_steps: list[dict[str, Any]] = []
    total_messages = 0
    total_turns = 0
    total_tools = 0
    harnesses_seen: set[str] = set()

    for c in unique_convs:
        harnesses_seen.add(c.get("harness_label") or c.get("harness") or "")
        msgs = read_conversation_messages(cfg, c["uid"], max_messages=0)
        sig = extract_conversation_signals(msgs)
        tl = extract_task_timeline(msgs, max_steps=10)
        prompts = extract_useful_prompts(msgs, max_items=6)
        deliv = extract_deliverables(msgs, sig)

        all_timeline_steps.extend(tl)
        total_messages += len(msgs)
        total_turns += len(sig["user_requests"])
        total_tools += sig["total_tool_steps"]

        for p in prompts:
            p_copy = dict(p)
            p_copy["session_title"] = c.get("title", "")
            p_copy["harness"] = c.get("harness_label", c.get("harness", ""))
            all_prompts.append(p_copy)
            if p["category"] in ("架构与规范", "纠偏与质量把关", "UI 与交互要求"):
                short_rule = _strip_md_noise(p["prompt"])[:120]
                if short_rule and short_rule not in all_constraints:
                    all_constraints.append(short_rule)

        for ach in deliv["achievements"]:
            k = ach[:32].lower()
            if k not in seen_ach:
                seen_ach.add(k)
                all_achievements.append(ach)

        for fp in sig["modified_files"]:
            k = fp.lower().replace("/", "\\")
            if k not in seen_files:
                seen_files.add(k)
                all_files.append(fp)

        for cmd in sig["commands"]:
            k = cmd.lower()
            if k not in seen_cmds:
                seen_cmds.add(k)
                all_commands.append(cmd)

        key_goals = [_make_short_prompt_title(step["request"], "") for step in tl[:2] if step.get("request")]
        key_done = deliv["achievements"][-2:] if deliv["achievements"] else ([tl[-1]["outcome"][:100]] if tl else [])
        sessions_overview.append(
            {
                "uid": c["uid"],
                "title": c.get("title", "未命名会话"),
                "harness": c.get("harness", ""),
                "harness_label": c.get("harness_label", ""),
                "updated_at": c.get("updated_at", ""),
                "messages": len(msgs),
                "turns": len(sig["user_requests"]),
                "tool_steps": sig["total_tool_steps"],
                "goals": [g for g in key_goals if g],
                "outcomes": key_done,
            }
        )

    dedup_prompts: list[dict[str, Any]] = []
    seen_p: set[str] = set()
    for p in sorted(all_prompts, key=lambda x: -x["score"]):
        pk = re.sub(r"\s+", " ", p["prompt"]).strip().lower()[:70]
        if pk in seen_p:
            continue
        seen_p.add(pk)
        dedup_prompts.append(p)
        if len(dedup_prompts) >= 10:
            break

    proj_path_low = proj_path.lower().replace("/", "\\")
    proj_files = [
        f for f in all_files
        if not proj_path_low or proj_path_low in f.lower().replace("/", "\\") or not re.match(r"^[a-z]:\\", f.lower())
    ]
    if not proj_files:
        proj_files = all_files

    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    mem_enabled = is_project_memory_enabled(proj_path) if proj_path else False

    # ================================================================
    # 0. HUMAN-READABLE EXECUTIVE PROJECT SUMMARY (30-second read!)
    # ================================================================
    core_features = _cluster_into_themes(git_commits, all_timeline_steps, max_themes=5)
    milestones: list[str] = []
    if git_commits:
        for c in reversed(git_commits[:6]):
            milestones.append(f"{c['date']} · {_clean_commit_subject(c['subject'])}")
    else:
        for s in sessions_overview[-5:]:
            milestones.append(f"{(s['updated_at'] or '')[:10]} · {s['title']}")

    stack_str = f"基于 {' / '.join(tech_stack[:4])} 构建" if tech_stack else (project.get("category") or "软件工程项目")
    if readme_brief:
        one_liner = f"「{proj_name}」{stack_str}：{readme_brief[:110]}"
    elif core_features:
        one_liner = (
            f"「{proj_name}」是一个{stack_str}的项目，核心覆盖"
            f"{'、'.join(f['title'] for f in core_features[:3])}等能力；"
            f"累计沉淀 {len(unique_convs)} 条独立会话与 {len(git_commits)} 次近期提交。"
        )
    else:
        one_liner = f"「{proj_name}」（{stack_str}），当前共有 {len(unique_convs)} 条历史开发会话。"

    if git_status.get("is_git"):
        dirty_n = len(git_status.get("dirty_files") or [])
        status_note = (
            f"当前位于 Git 分支 {git_status.get('branch') or '-'}，"
            + (f"工作区有 {dirty_n} 处待提交改动" if dirty_n else "工作区干净稳定")
            + (f"；最新进展：{_clean_commit_subject(git_commits[0]['subject'])}" if git_commits else "")
        )
    else:
        status_note = f"当前共记录 {len(unique_convs)} 条会话（{total_turns} 轮迭代），尚未初始化 Git 仓库。"

    project_brief: dict[str, Any] = {
        "one_liner": one_liner,
        "tech_stack": tech_stack,
        "core_features": core_features,
        "milestones": milestones[-5:],
        "directory_map": directory_map,
        "status_note": status_note,
        "ai_polished": False,
        "ai_model": "",
    }

    if use_ai:
        llm_cfg = dict(get_llm_summary_config(cfg))
        if llm_override:
            for k in ("base_url", "api_key", "model"):
                if llm_override.get(k):
                    llm_cfg[k] = llm_override[k].strip()
        polished = polish_project_summary_with_llm(
            llm_cfg,
            project_name=proj_name,
            tech_stack=tech_stack,
            readme_intro=readme_brief,
            sessions_overview=sessions_overview,
            commits=git_commits,
        )
        if polished.get("one_liner"):
            project_brief["one_liner"] = polished["one_liner"]
        if polished.get("core_features"):
            project_brief["core_features"] = polished["core_features"][:6]
        if polished.get("milestones"):
            project_brief["milestones"] = polished["milestones"][:5]
        if polished.get("status_note"):
            project_brief["status_note"] = polished["status_note"]
        project_brief["ai_polished"] = True
        project_brief["ai_model"] = polished.get("ai_model", "")

    # Concise Human Markdown (PROJECT_SUMMARY.md)
    ps_md: list[str] = [
        f"# {proj_name} · 项目速览总结",
        "",
        f"> **一句话看懂**：{project_brief['one_liner']}",
        "",
        f"- **技术栈**：{', '.join(tech_stack) or '未识别'} | **状态**：{project_brief['status_note']}",
        "",
        "## 一、核心功能与已落地成果",
    ]
    for idx, cf in enumerate(project_brief["core_features"], 1):
        ps_md.append(f"{idx}. **{cf.get('title', '')}**：{cf.get('desc', '')}")
    if project_brief["milestones"]:
        ps_md.extend(["", "## 二、关键演进里程碑"])
        for ms in project_brief["milestones"]:
            ps_md.append(f"- {ms}")
    if directory_map:
        ps_md.extend(["", "## 三、核心目录结构"])
        for dm in directory_map:
            ps_md.append(f"- `{dm['name']}`：{dm['role']}")
    project_summary_md = "\n".join(ps_md)

    # ================================================================
    # 1. CLEAN AI HANDOFF DOCUMENT (.harness/HANDOFF.md)
    # ================================================================
    target_map = {
        "antigravity": "Antigravity",
        "codex": "Codex",
        "deepseek": "DeepSeek",
        "t3code": "T3 Code",
        "universal": "任意端（Antigravity / Codex / DeepSeek / T3 Code）",
    }
    target_label = target_map.get(target_harness, target_harness)

    hdoc: list[str] = [
        f"# {proj_name} · 项目交接文档（HANDOFF）",
        "",
        f"> 生成时间：{now_str} | 目标端：{target_label} | 汇总范围：{len(unique_convs)} 条独立会话（{total_turns} 轮迭代）",
        "",
        "## 1. 一句话项目概览",
        project_brief["one_liner"],
        "",
        f"- **工作目录**：`{proj_path or '（未绑定）'}`",
        f"- **技术栈**：{', '.join(tech_stack) or '见目录文件'}",
        f"- **当前状态**：{project_brief['status_note']}",
        "",
        "## 2. 已落地核心模块与成果",
    ]
    for cf in project_brief["core_features"]:
        hdoc.append(f"- **{cf.get('title', '')}**：{cf.get('desc', '')}")

    if git_commits:
        hdoc.extend(["", "## 3. 近期 Git 提交记录"])
        for c in git_commits[:10]:
            hdoc.append(f"- `{c['hash']}` ({c['date']}) {c['subject']}")

    if directory_map:
        hdoc.extend(["", "## 4. 核心目录与关键文件"])
        for dm in directory_map:
            hdoc.append(f"- `{dm['name']}` — {dm['role']}")
        for fp in proj_files[:15]:
            hdoc.append(f"- `{fp}`")

    if all_constraints:
        hdoc.extend(["", "## 5. 架构约束与用户偏好"])
        for rule in all_constraints[:8]:
            hdoc.append(f"- {rule}")

    if sessions_overview:
        hdoc.extend(["", "## 6. 历史会话索引"])
        for s in sessions_overview[-8:]:
            hdoc.append(f"- [{s['harness_label']}] **{s['title']}**（{s['updated_at'][:10] if s['updated_at'] else '-'} · {s['turns']} 轮）")

    hdoc.extend(
        [
            "",
            "## 7. 交接确认清单",
            "- [ ] 先核对工作目录与 `git status` 状态，勿推翻已验证模块",
            "- [ ] 遵循上述工程约束与统一风格继续迭代",
            "- [ ] 重要里程碑完成后同步更新 `.harness/MEMORY.md` 并执行 Git 提交",
        ]
    )
    handoff_doc = "\n".join(hdoc)

    # ================================================================
    # 2. READY-TO-PASTE HANDOFF PROMPT (.harness/HANDOFF_PROMPT.md)
    # ================================================================
    hprompt: list[str] = [
        f"你现在正在接手项目「{proj_name}」（目录：`{proj_path or '当前目录'}`），请直接继承当前架构与进度，**不要推翻已落地代码**。",
        "",
        "### 项目现状",
        f"- **简介**：{project_brief['one_liner']}",
        f"- **状态**：{project_brief['status_note']}",
        "",
        "### 已完成的核心能力",
    ]
    for cf in project_brief["core_features"][:5]:
        hprompt.append(f"- **{cf.get('title', '')}**：{cf.get('desc', '')}")
    if all_constraints:
        hprompt.extend(["", "### 必须遵守的偏好与约束"])
        for rule in all_constraints[:6]:
            hprompt.append(f"- {rule}")
    hprompt.extend(
        [
            "",
            "### 接手指令",
            "如需细节请直接读取项目内 `.harness/HANDOFF.md`"
            + (" 与 `.harness/MEMORY.md`。" if include_memory else "。")
            + "确认现状后请直接执行我的下一条任务：",
            "",
            "**【在此填写你的下一步指令】**",
        ]
    )
    handoff_prompt = "\n".join(hprompt)

    # ================================================================
    # 3. SHARED MEMORY FILE (.harness/MEMORY.md) — Compact ≤100 Lines
    # ================================================================
    memory_md = ""
    if include_memory:
        mem: list[str] = [
            f"# {proj_name} · 跨 Harness 共享记忆",
            "",
            "> 精简规范：全文控制在 **100 行以内**，只留高密度事实与踩坑结论，避免冷启动浪费 Token。",
            "",
            f"- **定位**：{project_brief['one_liner']}",
            f"- **路径**：`{proj_path}` | **技术栈**：{', '.join(tech_stack) or '-'} | **更新**：{now_str}",
            "",
            "## 1. 核心架构与硬约束",
        ]
        for cf in project_brief["core_features"][:5]:
            mem.append(f"- **{cf.get('title', '')}**：{cf.get('desc', '')}")
        for rule in all_constraints[:5]:
            mem.append(f"- **约束**：{rule}")

        mem.extend(["", "## 2. 下步行动", f"- [ ] 基于当前状态继续推进：{project_brief['status_note']}"])
        for ms in reversed(project_brief["milestones"][-3:]):
            mem.append(f"- [x] {ms}")

        mem.extend(["", "## 3. AI 踩坑与经验记录（只追加）"])
        pitfalls: list[str] = []
        seen_pitfall_keys: set[str] = set()

        def _add_pitfall(line_item: str, key_hint: str = "") -> None:
            key = re.sub(r"\s+", " ", (key_hint or line_item)).strip().lower()[:60]
            if not key or key in seen_pitfall_keys:
                return
            seen_pitfall_keys.add(key)
            pitfalls.append(line_item)

        for existing_item in _extract_existing_memory_pitfalls(proj_path):
            _add_pitfall(existing_item)

        for c in git_commits:
            subj = (c.get("subject") or "").strip()
            low_subj = subj.lower()
            if not (low_subj.startswith("fix") or "修复" in subj or "fix" in low_subj or "防坑" in subj):
                continue
            cleaned_subj = _clean_commit_subject(subj)
            if not cleaned_subj:
                continue
            commit_hash = c.get("hash") or ""
            if any(commit_hash and commit_hash in p for p in pitfalls):
                continue
            _add_pitfall(
                f"- {c.get('date') or now_str[:10]}：{cleaned_subj} (`{commit_hash}`)",
                key_hint=cleaned_subj,
            )

        if pitfalls:
            mem.extend(pitfalls[:8])
        else:
            mem.append("- （完成排障后按 `YYYY-MM-DD：现象 -> 根因与规避` 追加单行结论）")
        mem.append("")
        memory_md = "\n".join(mem)

    return {
        "project": project,
        "stats": {
            "total_conversations": len(active_convs),
            "unique_conversations": len(unique_convs),
            "skipped_mirrors": skipped_mirrors,
            "total_messages": total_messages,
            "total_turns": total_turns,
            "total_tools": total_tools,
            "files_count": len(proj_files),
            "prompts_count": len(dedup_prompts),
            "git_commits_count": len(git_commits),
        },
        "project_brief": project_brief,
        "project_summary_md": project_summary_md,
        "sessions_overview": sessions_overview,
        "useful_prompts": dedup_prompts,
        "git_commits": git_commits,
        "handoff_doc": handoff_doc,
        "handoff_prompt": handoff_prompt,
        "memory_md": memory_md,
        "include_memory": include_memory,
        "memory_enabled": mem_enabled,
    }


def write_project_summary_bundle(
    folder_path: str,
    project_meta: dict[str, Any],
    handoff_doc: str,
    handoff_prompt: str,
    project_summary_md: str = "",
    memory_md: str = "",
    write_memory: bool = True,
    enable_memory_bridge: bool = True,
) -> dict[str, Any]:
    """Write PROJECT_SUMMARY.md, HANDOFF.md, HANDOFF_PROMPT.md, and optionally MEMORY.md."""
    from .handoff import sync_shared_memory_bridge

    norm_p = normalize_path(folder_path)
    if not norm_p or not os.path.isdir(norm_p):
        raise ValueError(f"项目目录不存在: {folder_path}")

    hdir = Path(norm_p) / ".harness"
    hdir.mkdir(parents=True, exist_ok=True)

    written: dict[str, Any] = {}
    if project_summary_md.strip():
        ps_path = hdir / "PROJECT_SUMMARY.md"
        ps_path.write_text(project_summary_md, encoding="utf-8")
        written["project_summary"] = str(ps_path)

    hf_path = hdir / "HANDOFF.md"
    hf_path.write_text(handoff_doc, encoding="utf-8")
    written["handoff"] = str(hf_path)

    hp_path = hdir / "HANDOFF_PROMPT.md"
    hp_path.write_text(handoff_prompt, encoding="utf-8")
    written["prompt"] = str(hp_path)

    if write_memory and memory_md.strip():
        res = sync_shared_memory_bridge(
            norm_p,
            project_meta,
            memory_content=memory_md,
            wire_agent_files=bool(enable_memory_bridge),
        )
        written["memory"] = res.get("memory_file", "")
        if enable_memory_bridge:
            set_project_memory_enabled(norm_p, project_meta, True)
            written["bridges"] = [v for k, v in res.items() if k in ("AGENTS.md", "GEMINI.md")]
        else:
            set_project_memory_enabled(norm_p, project_meta, False)
            written["bridges"] = []

    return written
