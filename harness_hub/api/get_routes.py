"""Read-only GET REST API routes for index, tokens, git, messages, search, and project memory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..adapters import full_text_search, read_conversation_messages
from ..cloud_vault import (
    get_cloud_vault_dir,
    read_cloud_vault_memory,
    read_cloud_vault_messages,
    search_cloud_vault,
)
from ..git_manager import get_git_details, get_git_diff, get_git_summary
from ..git_publish import load_git_providers, sanitize_git_providers
from ..handoff import format_conversation_markdown
from ..summarizer import is_project_memory_enabled
from ..journal import list_journal_public
from ..relocate import analyze_consolidation
from ..remote import hydrate_remote_conversation
from ..token_analytics import get_all_conversations_telemetry, get_conversation_telemetry, load_pricing
from .agent_bootstrap import get_agent_build_id, is_dev_git_checkout
from .state import HubState


def handle_hub_get(
    handler: Any,
    state: HubState,
    path: str,
    qs: dict[str, list[str]],
    *,
    node_id: str,
    node: dict[str, Any] | None,
    active_cfg: dict[str, Any],
    active_index: dict[str, Any],
    token_cache_path: Path | None,
) -> bool:
    if path == "/api/health":
        handler._send_json(
            {
                "ok": True,
                "stats": active_index.get("stats", {}),
                "harnesses": ["codex", "antigravity", "deepseek", "t3code"],
                "agent_version": get_agent_build_id(),
                "self_update_supported": True,
                "is_git_repo": is_dev_git_checkout(),
                "node_id": node_id,
                "cloud_vault": bool(get_cloud_vault_dir()),
            }
        )
        return True

    if path == "/api/index":
        handler._send_json(active_index)
        return True

    if path == "/api/config":
        handler._send_json(active_cfg)
        return True

    if path == "/api/consolidate":
        handler._send_json(analyze_consolidation(active_index))
        return True

    if path == "/api/journal":
        handler._send_json({"operations": list_journal_public(100)})
        return True

    if path == "/api/tokens/overview":
        force = (qs.get("refresh") or ["0"])[0] in ("1", "true")
        handler._send_json(
            get_all_conversations_telemetry(
                active_cfg,
                active_index,
                force_refresh=force,
                cache_path=token_cache_path,
            )
        )
        return True

    if path == "/api/tokens/detail":
        uid = (qs.get("uid") or [""])[0]
        conv = handler._find_in_index(active_index, "conv", uid)
        if not conv:
            handler._send_json({"error": "对话未找到"}, status=404)
            return True
        if node:
            hydrate_remote_conversation(node_id, conv)
        tel = get_conversation_telemetry(active_cfg, conv)
        from ..token_optimizer import analyze_single_conversation

        opt = analyze_single_conversation(tel, conv)
        handler._send_json({"conversation": conv, "telemetry": tel, "optimization": opt})
        return True

    if path == "/api/tokens/optimize":
        force = (qs.get("refresh") or ["0"])[0] in ("1", "true")
        from ..token_optimizer import build_token_savings_report

        ov = get_all_conversations_telemetry(
            active_cfg,
            active_index,
            force_refresh=force,
            cache_path=token_cache_path,
        )
        handler._send_json(build_token_savings_report(active_cfg, active_index, overview=ov, cache_path=token_cache_path))
        return True

    if path == "/api/tokens/pricing":
        handler._send_json(load_pricing())
        return True

    if path == "/api/git/overview":
        if node:
            handler._send_json(
                {
                    "summary": {
                        "total_projects": len(active_index.get("projects", [])),
                        "git_repos": 0,
                        "non_git": len(active_index.get("projects", [])),
                        "dirty_repos": 0,
                        "ahead_repos": 0,
                        "behind_repos": 0,
                        "remote_repos": 0,
                    },
                    "repos": [],
                    "remote_readonly_note": f"远程节点「{node.get('name')}」当前通过远程代理快照浏览；如需远程 Git 提交/Diff，请在对方运行 Harness 控制台并使用「远程控制台」模式连接。",
                }
            )
            return True
        from concurrent.futures import ThreadPoolExecutor

        existing = [p for p in state.index.get("projects", []) if p.get("exists")]

        def _inspect(p: dict[str, Any]) -> dict[str, Any]:
            st = get_git_summary(p["path"])
            return {
                "id": p["id"],
                "display_name": p.get("display_name") or p["folder_name"],
                "folder_name": p["folder_name"],
                "root_group": p["root_group"],
                "path": p["path"],
                "category": p.get("category", "未分类"),
                "status": p.get("status", "active"),
                **st,
            }

        with ThreadPoolExecutor(max_workers=8) as ex:
            repos = list(ex.map(_inspect, existing))

        git_count = sum(1 for r in repos if r["is_git"])
        dirty_repos = sum(1 for r in repos if r["is_git"] and r["dirty_count"] > 0)
        ahead_repos = sum(1 for r in repos if r["is_git"] and r["ahead"] > 0)
        behind_repos = sum(1 for r in repos if r["is_git"] and r["behind"] > 0)
        remote_repos = sum(1 for r in repos if r["is_git"] and r["remote_url"])
        handler._send_json(
            {
                "summary": {
                    "total_projects": len(repos),
                    "git_repos": git_count,
                    "non_git": len(repos) - git_count,
                    "dirty_repos": dirty_repos,
                    "ahead_repos": ahead_repos,
                    "behind_repos": behind_repos,
                    "remote_repos": remote_repos,
                },
                "repos": repos,
            }
        )
        return True

    if path == "/api/git/providers":
        handler._send_json({"ok": True, "providers": sanitize_git_providers(load_git_providers())})
        return True

    if path == "/api/git/details":
        pid = (qs.get("id") or [""])[0]
        proj = state.find_project(pid)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        handler._send_json({"project": proj, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/diff":
        pid = (qs.get("id") or [""])[0]
        proj = state.find_project(pid)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        fpath = (qs.get("file") or [""])[0]
        chash = (qs.get("commit") or [""])[0]
        handler._send_json({"diff": get_git_diff(proj["path"], file_path=fpath, commit_hash=chash)})
        return True

    if path == "/api/conversations/messages":
        uid = (qs.get("uid") or [""])[0]
        conv = handler._find_in_index(active_index, "conv", uid)
        if not conv:
            handler._send_json({"error": "对话未找到"}, status=404)
            return True
        if node:
            hydrate_remote_conversation(node_id, conv)
        vdir = None if node else get_cloud_vault_dir()
        if vdir is not None and uid.startswith("vault:"):
            msgs = read_cloud_vault_messages(vdir, uid, max_messages=200)
        else:
            msgs = read_conversation_messages(active_cfg, uid, max_messages=200)
        md = format_conversation_markdown(conv, msgs)
        thinking_count = sum(1 for m in msgs if (m.get("thinking") or "").strip())
        handler._send_json(
            {
                "conversation": conv,
                "messages": msgs,
                "thinking_count": thinking_count,
                "markdown": md,
            }
        )
        return True

    if path == "/api/search":
        q = (qs.get("q") or [""])[0].strip()
        vdir = None if node else get_cloud_vault_dir()
        if vdir is not None:
            hits = search_cloud_vault(vdir, q, limit=80)
        else:
            hits = full_text_search(active_cfg, q, limit=80)
        conv_map = {c["uid"]: c for c in active_index.get("conversations", [])}
        for h in hits:
            c = conv_map.get(h["uid"])
            if c:
                h["project_label"] = c.get("project_label", "")
                h["project_id"] = c.get("project_id", "")
                h["workspace_path"] = c.get("workspace_path", "")
        handler._send_json({"query": q, "hits": hits})
        return True

    if path == "/api/projects/memory":
        pid = (qs.get("id") or [""])[0]
        proj = handler._find_in_index(active_index, "proj", pid)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        if node:
            handler._send_json(
                {
                    "project": proj,
                    "memory_exists": False,
                    "memory_enabled": False,
                    "memory_content": "",
                    "handoff_exists": False,
                    "handoff_content": "",
                    "handoff_prompt_exists": False,
                    "handoff_prompt_content": "",
                    "reports": [],
                }
            )
            return True
        vdir = get_cloud_vault_dir()
        if vdir is not None and proj.get("cloud_vault_slug"):
            handler._send_json(read_cloud_vault_memory(vdir, proj))
            return True
        pdir = Path(proj["path"])
        mem_file = pdir / ".harness" / "MEMORY.md"
        handoff_file = pdir / ".harness" / "HANDOFF.md"
        prompt_file = pdir / ".harness" / "HANDOFF_PROMPT.md"
        reports_dir = pdir / ".harness" / "reports"
        reports: list[dict[str, Any]] = []
        if reports_dir.is_dir():
            for rf in sorted(reports_dir.glob("*.md"), key=lambda x: x.stat().st_mtime, reverse=True)[:20]:
                reports.append(
                    {
                        "name": rf.name,
                        "path": str(rf),
                        "updated_ts": int(rf.stat().st_mtime),
                    }
                )
        handler._send_json(
            {
                "project": proj,
                "memory_exists": mem_file.exists(),
                "memory_enabled": is_project_memory_enabled(proj["path"]),
                "memory_content": mem_file.read_text(encoding="utf-8", errors="ignore") if mem_file.exists() else "",
                "handoff_exists": handoff_file.exists(),
                "handoff_content": handoff_file.read_text(encoding="utf-8", errors="ignore") if handoff_file.exists() else "",
                "handoff_prompt_exists": prompt_file.exists(),
                "handoff_prompt_content": prompt_file.read_text(encoding="utf-8", errors="ignore") if prompt_file.exists() else "",
                "reports": reports,
            }
        )
        return True


    return False
