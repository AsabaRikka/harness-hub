"""Ultra-thin Streamable HTTP + stdio MCP server for Harness Hub Taskboard & L0/L1/L2 context."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .adapters import full_text_search
from .cloud_vault import (
    build_cloud_vault_index,
    get_cloud_vault_dir,
    read_cloud_vault_memory,
    search_cloud_vault,
)
from .remote import load_node_cached_index
from .remote.store import _load_nodes_store
from .taskboard import (
    TaskNotFoundError,
    TaskValidationError,
    VersionConflictError,
    claim_next_task,
    create_task,
    get_task_summary_counts,
    list_tasks,
    submit_for_review,
)

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "harness-hub", "version": "1.0.0"}
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_tasks",
        "description": "List cloud Kanban tasks filtered by project, status (backlog/todo/doing/review/done/closed/active), or human_only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Optional project key or folder name"},
                "status": {"type": "string", "description": "Optional status filter or 'active'"},
                "include_human": {"type": "boolean", "description": "Include human_only tasks (default true)"},
                "limit": {"type": "integer", "description": "Max items to return (default 50)"},
            },
        },
    },
    {
        "name": "create_task",
        "description": "Create a new task on the cloud Kanban board (status restricted to backlog or todo).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project key or name"},
                "title": {"type": "string", "description": "Concise task title"},
                "description": {"type": "string", "description": "Optional details / acceptance notes"},
                "status": {"type": "string", "enum": ["backlog", "todo"], "description": "Initial column (default todo)"},
                "priority": {"type": "string", "enum": ["P0", "P1", "P2", "P3"], "description": "Priority (default P2)"},
                "human_only": {"type": "boolean", "description": "Mark true if only human can do it"},
                "waits_on": {"type": "array", "items": {"type": "integer"}, "description": "Prerequisite task IDs"},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Optional short tags"},
            },
            "required": ["project", "title"],
        },
    },
    {
        "name": "claim_next_task",
        "description": "Atomically claim the highest-priority unblocked non-human todo task into doing, also returning the project's L1 MEMORY.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Optional project filter"},
                "task_id": {"type": "integer", "description": "Optional specific todo task ID to claim"},
                "assignee": {"type": "string", "description": "Agent name (e.g. antigravity, codex, deepseek, t3code)"},
            },
        },
    },
    {
        "name": "submit_for_review",
        "description": "Move a task to review (AI cannot mark tasks done) with a structured 4-line handoff report.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "Task ID"},
                "done": {"type": "string", "description": "What was completed"},
                "remaining": {"type": "string", "description": "What remains (if any)"},
                "verified": {"type": "string", "description": "Commands/checks verified and results"},
                "next_step": {"type": "string", "description": "Next step for human reviewer"},
                "assignee": {"type": "string", "description": "Submitting agent identifier"},
                "expected_version": {"type": "integer", "description": "Optional optimistic lock version"},
                "conv_uid": {"type": "string", "description": "Optional conversation UID (e.g. codex:<id>) to bind onto card & comment"},
                "node_id": {"type": "string", "description": "Optional node ID where the conversation lives"},
            },
            "required": ["task_id", "done"],
        },
    },
    {
        "name": "get_project_context",
        "description": "L0/L1 progressive context: omit project for L0 global project directory; provide project for L1 MEMORY.md (<=120 lines) + active tasks.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Optional project key, display_name, or folder name"},
            },
        },
    },
    {
        "name": "search_sessions",
        "description": "L2 full-text search across cloud vault and online node conversations (zero vector DB, <=240 char snippets).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keyword"},
                "project": {"type": "string", "description": "Optional project filter"},
                "limit": {"type": "integer", "description": "Max snippets to return (default 10, max 30)"},
            },
            "required": ["query"],
        },
    },
]


def _collect_all_indexes(state: Any) -> tuple[dict[str, Any], list[dict[str, Any]], list[tuple[str, dict[str, Any]]]]:
    """Gather (primary_index, merged_projects, online_console_nodes) across Cloud Vault, local state, and nodes."""
    vdir = get_cloud_vault_dir()
    if vdir is not None:
        primary_index = build_cloud_vault_index(vdir)
    else:
        primary_index = state.index if state and getattr(state, "index", None) else {"projects": [], "conversations": []}

    merged: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _proj_key(p: dict[str, Any]) -> str:
        return str(p.get("folder_name") or p.get("display_name") or p.get("id") or "").strip().lower()

    for p in primary_index.get("projects") or []:
        k = _proj_key(p)
        if k and k not in seen_keys:
            seen_keys.add(k)
            merged.append({**p, "_source": "cloud_vault" if vdir else "local"})

    nodes = _load_nodes_store().get("nodes") or []
    online_consoles: list[tuple[str, dict[str, Any]]] = []
    for n in nodes:
        nid = str(n.get("id") or "")
        if not nid:
            continue
        if n.get("mode") == "harness_console" and n.get("online", True) and n.get("host"):
            online_consoles.append((nid, n))
        nidx = load_node_cached_index(nid)
        if not nidx:
            continue
        for p in nidx.get("projects") or []:
            if p.get("status") in ("archived", "quarantined") or not p.get("exists", True):
                continue
            k = _proj_key(p)
            if k and k not in seen_keys:
                seen_keys.add(k)
                merged.append({**p, "_source": f"node:{n.get('name') or nid}", "_node": n})

    return primary_index, merged, online_consoles


def _match_project(projects: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    q = (query or "").strip().lower()
    if not q:
        return None
    for p in projects:
        for field in ("id", "folder_name", "display_name", "path"):
            if str(p.get(field) or "").strip().lower() == q:
                return p
    for p in projects:
        hay = " ".join(str(p.get(f) or "") for f in ("display_name", "folder_name", "id")).lower()
        if q in hay:
            return p
    return None


def _clip_memory(text: str, max_lines: int = 120) -> str:
    lines = (text or "").splitlines()
    if len(lines) <= max_lines:
        return "\n".join(lines).strip()
    return "\n".join(lines[:max_lines]).strip() + "\n...(truncated to 120 lines)"


def _fetch_remote_console_json(node: dict[str, Any], rel_url: str, timeout: float = 4.0) -> dict[str, Any] | None:
    host = str(node.get("host") or "").strip().replace("http://", "").replace("https://", "").rstrip("/")
    port = int(node.get("port") or 8788)
    if not host:
        return None
    url = f"http://{host}:{port}{rel_url}"
    try:
        with _DIRECT_OPENER.open(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def _resolve_project_memory(state: Any, proj_query: str) -> tuple[dict[str, Any] | None, str]:
    primary_index, merged, online_consoles = _collect_all_indexes(state)
    vdir = get_cloud_vault_dir()
    matched = _match_project(merged, proj_query)

    mem_text = ""
    if matched and vdir is not None and matched.get("cloud_vault_slug"):
        mem_info = read_cloud_vault_memory(vdir, matched)
        mem_text = str(mem_info.get("memory_content") or "")

    if not mem_text and matched and matched.get("path") and not str(matched["path"]).startswith("cloud://"):
        p_local = Path(matched["path"]) / ".harness" / "MEMORY.md"
        if p_local.is_file():
            mem_text = p_local.read_text(encoding="utf-8", errors="ignore")

    if not mem_text and matched and matched.get("_node"):
        rem = _fetch_remote_console_json(
            matched["_node"],
            f"/api/projects/memory?id={urllib.parse.quote(str(matched.get('id') or ''))}",
            timeout=4.0,
        )
        if rem and rem.get("memory_content"):
            mem_text = str(rem["memory_content"])

    if not mem_text:
        for _nid, node in online_consoles:
            nidx = load_node_cached_index(_nid) or {}
            cand = _match_project(nidx.get("projects") or [], proj_query)
            if not cand:
                continue
            rem = _fetch_remote_console_json(
                node,
                f"/api/projects/memory?id={urllib.parse.quote(str(cand.get('id') or ''))}",
                timeout=4.0,
            )
            if rem and rem.get("memory_content"):
                mem_text = str(rem["memory_content"])
                if not matched:
                    matched = cand
                break

    return matched, _clip_memory(mem_text, 120) if mem_text else ""


def _tool_get_project_context(state: Any, args: dict[str, Any], *, db_path: Path | str | None = None) -> dict[str, Any]:
    proj_query = str(args.get("project") or "").strip()
    if not proj_query:
        # L0: compact project directory + active task counts
        _, merged, _ = _collect_all_indexes(state)
        all_tasks = list_tasks(include_closed=False, limit=500, db_path=db_path)
        task_counts_by_proj: dict[str, int] = {}
        for t in all_tasks["tasks"]:
            if t["status"] in ("backlog", "todo", "doing", "review"):
                k = t["project_key"].lower()
                task_counts_by_proj[k] = task_counts_by_proj.get(k, 0) + 1

        directory: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        for p in merged:
            if p.get("status") in ("archived", "quarantined"):
                continue
            name = str(p.get("display_name") or p.get("folder_name") or p.get("id") or "")
            folder = str(p.get("folder_name") or name)
            k = folder.lower()
            if k in seen_names:
                continue
            seen_names.add(k)
            active_t = task_counts_by_proj.get(k, 0) or task_counts_by_proj.get(name.lower(), 0)
            directory.append(
                {
                    "project_key": folder,
                    "display_name": name,
                    "has_memory": bool(p.get("has_memory")),
                    "active_tasks": active_t,
                    "harnesses": p.get("harnesses") or [],
                }
            )
        # Also include taskboard-only projects
        for pk in all_tasks["projects"]:
            if pk.lower() not in seen_names:
                directory.append(
                    {
                        "project_key": pk,
                        "display_name": pk,
                        "has_memory": False,
                        "active_tasks": task_counts_by_proj.get(pk.lower(), 0),
                        "harnesses": [],
                    }
                )
        return {
            "level": "L0",
            "taskboard_counts": all_tasks["counts"],
            "projects": directory[:80],
        }

    # L1: single-project MEMORY.md + active tasks
    matched, memory_md = _resolve_project_memory(state, proj_query)
    task_proj = str((matched or {}).get("folder_name") or proj_query)
    tb = list_tasks(project=task_proj, status="active", limit=50, db_path=db_path)
    if not tb["tasks"] and matched and matched.get("display_name"):
        tb = list_tasks(project=str(matched["display_name"]), status="active", limit=50, db_path=db_path)

    return {
        "level": "L1",
        "project": {
            "project_key": task_proj,
            "display_name": str((matched or {}).get("display_name") or task_proj),
            "path": str((matched or {}).get("path") or ""),
            "has_memory": bool(memory_md),
        },
        "memory_md": memory_md or "(该项目尚未配置 .harness/MEMORY.md)",
        "active_tasks": tb["tasks"],
        "task_counts": tb["counts"],
    }


def _tool_search_sessions(state: Any, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    if not query:
        raise TaskValidationError("query 不能为空")
    proj_filter = str(args.get("project") or "").strip().lower()
    cap = max(1, min(int(args.get("limit") or 10), 30))

    hits: list[dict[str, Any]] = []
    seen_uids: set[str] = set()

    def _append_hit(h: dict[str, Any], source_label: str) -> None:
        uid = str(h.get("uid") or "")
        if not uid or uid in seen_uids:
            return
        plabel = str(h.get("project_label") or "").lower()
        wpath = str(h.get("workspace_path") or "").lower()
        pid = str(h.get("project_id") or "").lower()
        if proj_filter and proj_filter not in plabel and proj_filter not in wpath and proj_filter not in pid:
            return
        seen_uids.add(uid)
        snippet = " ".join(str(h.get("snippet") or h.get("title") or "").split())[:240]
        hits.append(
            {
                "uid": uid,
                "harness": h.get("harness_label") or h.get("harness") or "",
                "project": h.get("project_label") or "",
                "title": str(h.get("title") or "")[:120],
                "snippet": snippet,
                "updated_at": str(h.get("updated_at") or "")[:19],
                "source": source_label,
            }
        )

    vdir = get_cloud_vault_dir()
    if vdir is not None:
        for h in search_cloud_vault(vdir, query, limit=max(cap * 3, 40)):
            _append_hit(h, "cloud_vault")
    elif state and getattr(state, "cfg", None):
        for h in full_text_search(state.cfg, query, limit=max(cap * 3, 40)):
            _append_hit(h, "local")

    if len(hits) < cap:
        _, _, online_consoles = _collect_all_indexes(state)
        for _nid, node in online_consoles:
            if len(hits) >= cap:
                break
            rem = _fetch_remote_console_json(
                node,
                f"/api/search?q={urllib.parse.quote(query)}",
                timeout=5.0,
            )
            for h in (rem or {}).get("hits") or []:
                _append_hit(h, str(node.get("name") or _nid))
                if len(hits) >= cap:
                    break

    return {
        "level": "L2",
        "query": query,
        "count": len(hits[:cap]),
        "hits": hits[:cap],
    }


def execute_mcp_tool(
    name: str,
    arguments: dict[str, Any] | None,
    state: Any = None,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}

    if name == "list_tasks":
        include_human = args.get("include_human", True)
        human_filter = None if include_human else False
        return list_tasks(
            project=str(args.get("project") or ""),
            status=str(args.get("status") or ""),
            include_closed=False,
            human_only=human_filter,
            limit=int(args.get("limit") or 50),
            db_path=db_path,
        )

    if name == "create_task":
        raw_st = str(args.get("status") or "todo").strip().lower()
        if raw_st not in ("backlog", "todo"):
            raise TaskValidationError("MCP create_task 仅允许创建为 backlog 或 todo 状态")
        return create_task(
            project_key=str(args.get("project") or ""),
            title=str(args.get("title") or ""),
            description=str(args.get("description") or ""),
            status=raw_st,
            priority=str(args.get("priority") or "P2"),
            human_only=bool(args.get("human_only", False)),
            tags=args.get("tags"),
            waits_on=args.get("waits_on"),
            db_path=db_path,
        )

    if name == "claim_next_task":
        raw_tid = args.get("task_id")
        tid = int(raw_tid) if raw_tid is not None and str(raw_tid).strip() != "" else None
        task = claim_next_task(
            project=str(args.get("project") or ""),
            task_id=tid,
            assignee=str(args.get("assignee") or "ai"),
            db_path=db_path,
        )
        _, mem_md = _resolve_project_memory(state, task["project_key"])
        return {
            "task": task,
            "project_memory_l1": mem_md or "(暂无 .harness/MEMORY.md)",
        }

    if name == "submit_for_review":
        if "task_id" not in args:
            raise TaskValidationError("缺少 task_id")
        exp = args.get("expected_version")
        return submit_for_review(
            int(args["task_id"]),
            done=str(args.get("done") or ""),
            remaining=str(args.get("remaining") or ""),
            verified=str(args.get("verified") or ""),
            next_step=str(args.get("next_step") or ""),
            assignee=str(args.get("assignee") or ""),
            expected_version=int(exp) if exp is not None else None,
            conv_uid=str(args.get("conv_uid") or ""),
            node_id=str(args.get("node_id") or ""),
            db_path=db_path,
        )

    if name == "get_project_context":
        return _tool_get_project_context(state, args, db_path=db_path)

    if name == "search_sessions":
        return _tool_search_sessions(state, args)

    raise KeyError(f"Unknown MCP tool: {name}")


def process_jsonrpc_message(
    msg: dict[str, Any],
    state: Any = None,
    *,
    db_path: Path | str | None = None,
) -> tuple[dict[str, Any] | None, int]:
    """Process one JSON-RPC 2.0 MCP message and return (response_dict_or_None, http_status)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return (
            {
                "jsonrpc": "2.0",
                "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"},
            },
            400,
        )

    req_id = msg.get("id")
    method = str(msg.get("method") or "")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    is_notification = req_id is None

    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None, 202

    if method == "initialize":
        result = {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }
        return (None, 202) if is_notification else ({"jsonrpc": "2.0", "id": req_id, "result": result}, 200)

    if method == "ping":
        return (None, 202) if is_notification else ({"jsonrpc": "2.0", "id": req_id, "result": {}}, 200)

    if method == "tools/list":
        return (
            None if is_notification else {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}},
            202 if is_notification else 200,
        )

    if method == "tools/call":
        tname = str(params.get("name") or "")
        targs = params.get("arguments") or {}
        try:
            out = execute_mcp_tool(tname, targs, state=state, db_path=db_path)
            result = {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                "isError": False,
            }
        except KeyError as ke:
            return (
                {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(ke)}},
                200,
            )
        except (TaskNotFoundError, VersionConflictError, TaskValidationError, ValueError) as ve:
            result = {
                "content": [{"type": "text", "text": f"Error: {ve}"}],
                "isError": True,
            }
        except Exception as exc:
            result = {
                "content": [{"type": "text", "text": f"Internal error: {exc}"}],
                "isError": True,
            }
        return (None, 202) if is_notification else ({"jsonrpc": "2.0", "id": req_id, "result": result}, 200)

    if is_notification:
        return None, 202
    return (
        {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}},
        200,
    )


def handle_mcp_get(handler: Any, state: Any, path: str) -> bool:
    if path != "/mcp":
        return False
    counts = get_task_summary_counts()
    handler._send_json(
        {
            "ok": True,
            "server": SERVER_INFO,
            "protocol": MCP_PROTOCOL_VERSION,
            "transport": "streamable-http",
            "tools": [t["name"] for t in MCP_TOOLS],
            "taskboard": counts,
        }
    )
    return True


def handle_mcp_post(handler: Any, state: Any, path: str) -> bool:
    if path != "/mcp":
        return False
    try:
        raw_body = handler._read_json_body()
    except Exception as exc:
        handler._send_json(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
            status=400,
        )
        return True

    if isinstance(raw_body, list):
        replies: list[dict[str, Any]] = []
        for item in raw_body:
            res, _ = process_jsonrpc_message(item, state=state)
            if res is not None:
                replies.append(res)
        if not replies:
            handler.send_response(202)
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return True
        handler._send_json(replies, status=200)
        return True

    res, status = process_jsonrpc_message(raw_body, state=state)
    if res is None:
        handler.send_response(status)
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return True
    handler._send_json(res, status=status)
    return True


def run_stdio_mcp_bridge(server_url: str, bearer_token: str = "") -> None:
    """Read newline-delimited JSON-RPC from stdin and forward directly (no proxy) to HTTP /mcp."""
    target = (server_url or "http://100.88.53.47:8788/mcp").strip()
    tok = (bearer_token or os.environ.get("HARNESS_MCP_TOKEN", "")).strip()

    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        headers = {"Content-Type": "application/json"}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        req = urllib.request.Request(target, data=raw.encode("utf-8"), headers=headers, method="POST")
        try:
            with _DIRECT_OPENER.open(req, timeout=30) as resp:
                body = resp.read().decode("utf-8", errors="replace").strip()
                if body:
                    sys.stdout.write(body + "\n")
                    sys.stdout.flush()
        except urllib.error.HTTPError as he:
            err_text = he.read().decode("utf-8", errors="replace")
            try:
                req_id = json.loads(raw).get("id")
            except Exception:
                req_id = None
            if req_id is not None:
                out = json.dumps(
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": f"HTTP {he.code}: {err_text}"}},
                    ensure_ascii=False,
                )
                sys.stdout.write(out + "\n")
                sys.stdout.flush()
        except Exception as exc:
            try:
                req_id = json.loads(raw).get("id")
            except Exception:
                req_id = None
            if req_id is not None:
                out = json.dumps(
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}},
                    ensure_ascii=False,
                )
                sys.stdout.write(out + "\n")
                sys.stdout.flush()
