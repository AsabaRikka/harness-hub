"""Optional OpenAI-compatible LLM polisher for crisp human-readable session & project summaries.

Zero third-party dependencies (stdlib urllib only). Used only when the user explicitly
triggers AI polish with a configured endpoint/API key.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


def get_llm_summary_config(cfg: dict[str, Any]) -> dict[str, Any]:
    raw = (cfg or {}).get("llm_summary") or {}
    return {
        "base_url": str(raw.get("base_url") or "").strip(),
        "api_key": str(raw.get("api_key") or "").strip(),
        "model": str(raw.get("model") or "gpt-4o-mini").strip(),
    }


def _call_chat_json(llm_cfg: dict[str, str], system_prompt: str, user_prompt: str, timeout: int = 35) -> dict[str, Any]:
    base = (llm_cfg.get("base_url") or "").rstrip("/")
    api_key = (llm_cfg.get("api_key") or "").strip()
    model = (llm_cfg.get("model") or "gpt-4o-mini").strip()
    if not base or not api_key:
        raise ValueError("尚未配置 AI 总结接口（请先点击「AI 配置」填写 Base URL、API Key 与模型名）")

    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    body = {
        "model": model,
        "temperature": 0.25,
        "max_tokens": 1100,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except urllib.error.HTTPError as exc:
        err_txt = exc.read().decode("utf-8", errors="ignore")[:240]
        raise ValueError(f"AI 接口返回 HTTP {exc.code}: {err_txt}") from exc
    except Exception as exc:
        raise ValueError(f"连接 AI 接口失败: {exc}") from exc

    content = ""
    try:
        content = str(data["choices"][0]["message"]["content"] or "").strip()
    except Exception as exc:
        raise ValueError(f"AI 返回格式异常: {exc}") from exc

    # Extract JSON block if wrapped in ```json ... ```
    cleaned = content
    if "```" in cleaned:
        parts = cleaned.split("```")
        for p in parts:
            s = p.strip()
            if s.startswith("json"):
                s = s[4:].strip()
            if s.startswith("{") and s.endswith("}"):
                cleaned = s
                break
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return {"one_liner": content[:260]}


def polish_session_summary_with_llm(
    llm_cfg: dict[str, str],
    title: str,
    project_name: str,
    timeline: list[dict[str, Any]],
    commits: list[dict[str, str]],
    prompts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Ask an OpenAI-compatible LLM to distill a crisp 15-second human session summary."""
    sys_prompt = (
        "你是资深技术负责人，擅长写极简、说人话、让人15秒就能看懂的中文复盘总结。"
        "严格输出合法 JSON（不要输出多余解释），字段为：\n"
        '{\n'
        '  "one_liner": "一句话总结这次会话核心干了什么、达成了什么结果（40-80字）",\n'
        '  "key_themes": [{"title": "4-10字主题名", "desc": "一句话概括（20-50字）"}],\n'
        '  "highlights": ["3到6条具体产出成果，每条不超过40字，不写废话"],\n'
        '  "next_steps": ["1到3条简洁建议或当前收口状态"]\n'
        '}'
    )
    lines = [f"会话标题：{title}", f"所属项目：{project_name}", "", "核心过程摘录："]
    for st in timeline[:16]:
        lines.append(f"- 需求：{st.get('request', '')[:110]} → 结果：{st.get('outcome', '')[:110]}")
    if commits:
        lines.append("\n近期 Git 提交：")
        for c in commits[:10]:
            lines.append(f"- {c.get('hash')} {c.get('subject')}")
    if prompts:
        lines.append("\n代表性用户提示词：")
        for p in prompts[:6]:
            lines.append(f"- [{p.get('category')}] {p.get('prompt', '')[:120]}")

    res = _call_chat_json(llm_cfg, sys_prompt, "\n".join(lines)[:5500])
    return {
        "one_liner": str(res.get("one_liner") or "").strip(),
        "key_themes": res.get("key_themes") if isinstance(res.get("key_themes"), list) else [],
        "highlights": res.get("highlights") if isinstance(res.get("highlights"), list) else [],
        "next_steps": res.get("next_steps") if isinstance(res.get("next_steps"), list) else [],
        "ai_polished": True,
        "ai_model": llm_cfg.get("model", ""),
    }


def polish_project_summary_with_llm(
    llm_cfg: dict[str, str],
    project_name: str,
    tech_stack: list[str],
    readme_intro: str,
    sessions_overview: list[dict[str, Any]],
    commits: list[dict[str, str]],
) -> dict[str, Any]:
    """Ask an OpenAI-compatible LLM to distill a crisp 30-second human project overview."""
    sys_prompt = (
        "你是资深架构师，请写一份让人30秒就能快速看懂这个项目的极简中文项目总结。"
        "严格输出合法 JSON（不要输出多余解释），字段为：\n"
        '{\n'
        '  "one_liner": "一句话说明这个项目是做什么的、解决什么问题、当前状态（45-90字）",\n'
        '  "core_features": [{"title": "4-10字核心能力名", "desc": "一句话说明（20-45字）"}],\n'
        '  "milestones": ["3到5条项目关键演进里程碑，按时间顺叙，每条不超过45字"],\n'
        '  "status_note": "一句话概括当前阶段与下一步方向"\n'
        '}'
    )
    lines = [
        f"项目名称：{project_name}",
        f"技术栈：{', '.join(tech_stack) or '未知'}",
    ]
    if readme_intro:
        lines.append(f"README 简介：{readme_intro[:600]}")
    lines.append("\n历史会话概览：")
    for s in sessions_overview[:12]:
        lines.append(
            f"- [{s.get('harness_label')}] {s.get('title')}（{s.get('messages')}条消息）："
            f"目标={'; '.join(s.get('goals', [])[:2])[:120]} | 产出={'; '.join(s.get('outcomes', [])[:1])[:120]}"
        )
    if commits:
        lines.append("\n近期 Git 提交：")
        for c in commits[:15]:
            lines.append(f"- {c.get('hash')} ({c.get('date')}) {c.get('subject')}")

    res = _call_chat_json(llm_cfg, sys_prompt, "\n".join(lines)[:6000])
    return {
        "one_liner": str(res.get("one_liner") or "").strip(),
        "core_features": res.get("core_features") if isinstance(res.get("core_features"), list) else [],
        "milestones": res.get("milestones") if isinstance(res.get("milestones"), list) else [],
        "status_note": str(res.get("status_note") or "").strip(),
        "ai_polished": True,
        "ai_model": llm_cfg.get("model", ""),
    }
