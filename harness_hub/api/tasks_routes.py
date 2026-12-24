"""REST API routes for the unified cloud Kanban taskboard & MCP configuration."""

from __future__ import annotations

import json
import os
from typing import Any

from ..git_publish import fetch_open_issues, parse_git_remote_repo
from ..mcp_server import MCP_TOOLS
from ..task_runner import (
    dispatch_task_async,
    execute_task_locally,
    get_local_runner_capabilities,
    get_runner_status,
    save_runner_config,
)
from ..taskboard import (
    TaskNotFoundError,
    TaskValidationError,
    VersionConflictError,
    add_comment,
    claim_next_task,
    create_task,
    delete_task,
    get_task,
    get_task_summary_counts,
    link_conversation_to_task,
    list_tasks,
    submit_for_review,
    unlink_conversation_from_task,
    update_task,
    upsert_issue_task,
)


def _send_task_error(handler: Any, exc: Exception) -> None:
    if isinstance(exc, TaskNotFoundError):
        handler._send_json({"error": str(exc)}, status=404)
    elif isinstance(exc, VersionConflictError):
        handler._send_json({"error": str(exc), "conflict": True}, status=409)
    elif isinstance(exc, (TaskValidationError, ValueError, TypeError)):
        handler._send_json({"error": str(exc)}, status=400)
    else:
        handler._send_json({"error": str(exc)}, status=500)


def handle_tasks_get(handler: Any, state: Any, path: str, qs: dict[str, list[str]]) -> bool:
    if path == "/api/tasks":
        project = (qs.get("project") or [""])[0]
        status = (qs.get("status") or [""])[0]
        include_closed = (qs.get("include_closed") or ["0"])[0] in ("1", "true", "yes")
        raw_human = (qs.get("human_only") or [""])[0].strip().lower()
        human_only = True if raw_human in ("1", "true") else (False if raw_human in ("0", "false") else None)
        query = (qs.get("q") or [""])[0]
        try:
            limit = int((qs.get("limit") or ["200"])[0] or "200")
        except ValueError:
            limit = 200
        data = list_tasks(
            project=project,
            status=status,
            include_closed=include_closed,
            human_only=human_only,
            query=query,
            limit=limit,
        )
        handler._send_json({"ok": True, **data})
        return True

    if path == "/api/tasks/detail":
        raw_id = (qs.get("id") or [""])[0]
        try:
            task = get_task(int(raw_id))
            handler._send_json({"ok": True, "task": task})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/summary":
        handler._send_json({"ok": True, "counts": get_task_summary_counts()})
        return True

    if path == "/api/tasks/runner":
        force = (qs.get("refresh") or ["0"])[0] in ("1", "true")
        handler._send_json(get_runner_status(state, force_probe=force))
        return True

    if path == "/api/tasks/mcp-config":
        req_host = (handler.headers.get("Host") or "100.88.53.47:8788").strip()
        scheme = "https" if (handler.headers.get("X-Forwarded-Proto") or "").lower() == "https" else "http"
        mcp_url = f"{scheme}://{req_host}/mcp"
        auth_enabled = bool(os.environ.get("HARNESS_AUTH_PASSWORD", "").strip())

        http_snippet = json.dumps(
            {
                "mcpServers": {
                    "harness-hub": {
                        "url": mcp_url,
                        **(
                            {"headers": {"Authorization": "Bearer <你的云端访问密码>"}}
                            if auth_enabled
                            else {}
                        ),
                    }
                }
            },
            ensure_ascii=False,
            indent=2,
        )
        stdio_snippet = json.dumps(
            {
                "mcpServers": {
                    "harness-hub": {
                        "command": "python",
                        "args": [
                            "E:\\Harness\\Project Directory\\Harness Hub 三端统一管理台（P58）\\hub.py",
                            "mcp",
                            "--url",
                            mcp_url,
                        ],
                    }
                }
            },
            ensure_ascii=False,
            indent=2,
        )
        codex_toml = (
            "[mcp_servers.harness_hub]\n"
            f'url = "{mcp_url}"\n'
            + ('bearer_token_env_var = "HARNESS_MCP_TOKEN"\n' if auth_enabled else "")
        )
        handler._send_json(
            {
                "ok": True,
                "mcp_url": mcp_url,
                "auth_required_public": auth_enabled,
                "tools": [{"name": t["name"], "description": t["description"]} for t in MCP_TOOLS],
                "http_config_json": http_snippet,
                "stdio_config_json": stdio_snippet,
                "codex_toml": codex_toml,
            }
        )
        return True

    return False


def handle_tasks_post(handler: Any, state: Any, path: str, body: dict[str, Any]) -> bool:
    if path == "/api/tasks":
        try:
            task = create_task(
                project_key=str(body.get("project_key") or body.get("project") or ""),
                project_id=str(body.get("project_id") or ""),
                title=str(body.get("title") or ""),
                description=str(body.get("description") or ""),
                status=str(body.get("status") or "todo"),
                priority=str(body.get("priority") or "P2"),
                human_only=bool(body.get("human_only", False)),
                tags=body.get("tags"),
                waits_on=body.get("waits_on"),
                assignee=str(body.get("assignee") or ""),
                url=str(body.get("url") or ""),
            )
            handler._send_json({"ok": True, "task": task, "counts": get_task_summary_counts()})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/update":
        try:
            tid = int(body.get("id"))
            exp = body.get("expected_version")
            fields = {
                k: v
                for k, v in body.items()
                if k not in ("id", "expected_version", "allow_done")
            }
            task = update_task(
                tid,
                fields,
                expected_version=int(exp) if exp is not None else None,
                allow_done=True,
            )
            handler._send_json({"ok": True, "task": task, "counts": get_task_summary_counts()})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/claim":
        try:
            raw_id = body.get("id") or body.get("task_id")
            tid = int(raw_id) if raw_id is not None and str(raw_id).strip() != "" else None
            task = claim_next_task(
                project=str(body.get("project") or body.get("project_key") or ""),
                task_id=tid,
                assignee=str(body.get("assignee") or "ai"),
            )
            handler._send_json({"ok": True, "task": task, "counts": get_task_summary_counts()})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/review":
        try:
            tid = int(body.get("id") or body.get("task_id"))
            exp = body.get("expected_version")
            task = submit_for_review(
                tid,
                done=str(body.get("done") or ""),
                remaining=str(body.get("remaining") or ""),
                verified=str(body.get("verified") or ""),
                next_step=str(body.get("next_step") or ""),
                assignee=str(body.get("assignee") or ""),
                expected_version=int(exp) if exp is not None else None,
            )
            handler._send_json({"ok": True, "task": task, "counts": get_task_summary_counts()})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/comment":
        try:
            tid = int(body.get("id") or body.get("task_id"))
            task = add_comment(
                tid,
                body=str(body.get("body") or ""),
                author=str(body.get("author") or "human"),
                conv_uid=str(body.get("conv_uid") or ""),
                node_id=str(body.get("node_id") or ""),
                conv_title=str(body.get("conv_title") or ""),
            )
            handler._send_json({"ok": True, "task": task})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/runner":
        try:
            save_runner_config(body)
            handler._send_json(get_runner_status(state, force_probe=False))
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/dispatch":
        try:
            raw_id = body.get("id") or body.get("task_id")
            tid = int(raw_id) if raw_id is not None and str(raw_id).strip() != "" else None
            res = dispatch_task_async(
                state,
                task_id=tid,
                node_id=str(body.get("node_id") or ""),
                triggered_by="manual",
            )
            handler._send_json({"ok": True, **res, "counts": get_task_summary_counts()})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/link-conv":
        try:
            tid = int(body.get("id") or body.get("task_id"))
            uid = str(body.get("conv_uid") or body.get("uid") or "").strip()
            action = str(body.get("action") or "link").strip().lower()
            if action == "unlink":
                task = unlink_conversation_from_task(tid, uid)
            else:
                task = link_conversation_to_task(
                    tid,
                    uid,
                    node_id=str(body.get("node_id") or "local"),
                    title=str(body.get("title") or ""),
                    harness=str(body.get("harness") or ""),
                )
            handler._send_json({"ok": True, "task": task})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/import-issues":
        try:
            repo_url = str(body.get("repo_url") or "").strip()
            prov = str(body.get("provider") or "").strip().lower()
            owner = str(body.get("owner") or "").strip()
            repo = str(body.get("repo") or "").strip()
            if repo_url:
                parsed = parse_git_remote_repo(repo_url)
                if parsed:
                    prov, owner, repo = parsed
                elif "/" in repo_url and prov in ("github", "gitee"):
                    parts = [s.strip() for s in repo_url.strip("/").split("/") if s.strip()]
                    if len(parts) >= 2:
                        owner, repo = parts[-2], parts[-1]
            if not prov or not owner or not repo:
                raise TaskValidationError("请提供有效的 GitHub / Gitee 仓库地址（如 https://github.com/owner/repo）")

            issues = fetch_open_issues(
                prov,
                owner,
                repo,
                limit=int(body.get("limit") or 30),
                injected_creds=body.get("_provider_creds"),
            )
            proj_key = str(body.get("project_key") or repo).strip()
            proj_id = str(body.get("project_id") or "").strip()
            imported = 0
            skipped = 0
            created_tasks: list[dict[str, Any]] = []
            for it in issues:
                skey = f"{prov}:{owner}/{repo}#{it['number']}"
                issue_title = f"[{prov.upper()} #{it['number']}] {it['title']}"
                issue_desc = str(it.get("body") or "")[:2000]
                labels = [str(lb) for lb in (it.get("labels") or []) if lb]
                if prov not in labels:
                    labels.insert(0, prov)
                t_obj, is_new = upsert_issue_task(
                    project_key=proj_key,
                    source_key=skey,
                    title=issue_title,
                    project_id=proj_id,
                    description=issue_desc,
                    url=str(it.get("html_url") or ""),
                    tags=labels[:8],
                    status="backlog",
                    priority="P2",
                )
                if is_new:
                    imported += 1
                    created_tasks.append(t_obj)
                else:
                    skipped += 1
            handler._send_json(
                {
                    "ok": True,
                    "provider": prov,
                    "owner": owner,
                    "repo": repo,
                    "total_open": len(issues),
                    "imported_count": imported,
                    "skipped_count": skipped,
                    "imported_tasks": created_tasks,
                    "counts": get_task_summary_counts(),
                }
            )
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    if path == "/api/tasks/delete":
        try:
            tid = int(body.get("id") or body.get("task_id"))
            deleted = delete_task(tid)
            handler._send_json({"ok": True, "deleted": deleted, "counts": get_task_summary_counts()})
        except Exception as exc:
            _send_task_error(handler, exc)
        return True

    return False


def handle_runner_get(handler: Any, state: Any, path: str) -> bool:
    if path == "/api/runner/capabilities":
        handler._send_json(get_local_runner_capabilities(state))
        return True
    return False


def handle_runner_post(handler: Any, state: Any, path: str, body: dict[str, Any]) -> bool:
    if path == "/api/runner/exec":
        res = execute_task_locally(state, body)
        handler._send_json(res, status=200 if res.get("ok") or res.get("quota_limited") else 200)
        return True
    return False
