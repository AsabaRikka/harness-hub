"""REST API routes for SSH/SFTP Cloud Session Sync & Empty-Folder Gitee Bootstrap."""

from __future__ import annotations

from typing import Any

from ..cloud_sync import (
    delete_remote_cloud_projects,
    discover_ssh_config_hosts,
    git_clone_into_project,
    list_remote_cloud_projects,
    load_cloud_config,
    pull_projects_from_cloud,
    push_projects_to_cloud,
    sanitize_cloud_config,
    save_cloud_config,
    test_cloud_connection,
)
from ..journal import new_op_id, record_operation
from .state import HubState


def handle_cloud_sync_get(handler: Any, state: HubState, path: str) -> bool:
    if path == "/api/cloud-sync/config":
        handler._send_json(
            {
                "ok": True,
                "config": sanitize_cloud_config(load_cloud_config()),
                "ssh_hosts": discover_ssh_config_hosts(),
            }
        )
        return True

    if path == "/api/cloud-sync/remote-list":
        res = list_remote_cloud_projects(state.cfg, state.index)
        handler._send_json(res)
        return True

    return False


def handle_cloud_sync_post(handler: Any, state: HubState, path: str, body: dict[str, Any]) -> bool:
    if path == "/api/cloud-sync/config":
        saved = save_cloud_config(body)
        handler._send_json(
            {
                "ok": True,
                "config": sanitize_cloud_config(saved),
                "ssh_hosts": discover_ssh_config_hosts(),
            }
        )
        return True

    if path == "/api/cloud-sync/test":
        override = body.get("config")
        cfg_to_use = save_cloud_config(override) if isinstance(override, dict) else load_cloud_config()
        res = test_cloud_connection(cfg_to_use)
        handler._send_json(res)
        return True

    if path == "/api/cloud-sync/push":
        project_ids = [str(x) for x in (body.get("project_ids") or []) if x]
        res = push_projects_to_cloud(state.cfg, state.index, project_ids)
        handler._send_json(res)
        return True

    if path == "/api/cloud-sync/pull":
        slugs = [str(x) for x in (body.get("slugs") or []) if x]
        target_root = str(body.get("target_root") or "")
        target_harnesses = body.get("target_harnesses") or ["antigravity", "codex", "deepseek", "t3code"]
        create_empty_dir = bool(body.get("create_empty_dir", True))
        res = pull_projects_from_cloud(
            state.cfg,
            slugs,
            target_root=target_root,
            target_harnesses=target_harnesses,
            create_empty_dir=create_empty_dir,
        )
        idx = state.rescan()
        if res.get("pulled_count", 0) > 0:
            op_id = new_op_id()
            names = [p.get("display_name") or p.get("slug") for p in (res.get("pulled") or [])]
            record_operation(
                op_id,
                "cloud_sync_pull",
                f"从服务器拉取并加载 {res['pulled_count']} 个项目会话",
                {},
                reversible=False,
                details="、".join(names[:8]),
            )
            res["op_id"] = op_id
        res["index"] = idx
        handler._send_json(res)
        return True

    if path == "/api/cloud-sync/delete-remote":
        slugs = [str(x) for x in (body.get("slugs") or []) if x]
        res = delete_remote_cloud_projects(slugs)
        handler._send_json(res)
        return True

    if path == "/api/cloud-sync/git-clone":
        proj_id = str(body.get("project_id") or "")
        proj = state.find_project(proj_id) if proj_id else None
        proj_path = str(body.get("path") or (proj["path"] if proj else "") or "")
        provider = str(body.get("provider") or "").strip().lower()
        git_url = str(
            body.get("git_remote_url")
            or body.get("git_url")
            or (proj.get(f"{provider}_url") if proj and provider in ("github", "gitee") else "")
            or (proj.get("git_remote_url") if proj else "")
            or ""
        )
        branch = str(body.get("branch") or (proj.get("git_branch") if proj else "") or "")
        target_root = str(body.get("target_root") or "")
        root_group = str(body.get("root_group") or (proj.get("root_group") if proj else "") or "")
        folder_name = str(body.get("folder_name") or (proj.get("folder_name") if proj else "") or "")
        res = git_clone_into_project(
            proj_path,
            git_url,
            branch=branch,
            provider=provider,
            target_root=target_root,
            root_group=root_group,
            folder_name=folder_name,
            injected_creds=body.get("_provider_creds"),
        )
        idx = state.rescan()
        res["index"] = idx
        handler._send_json(res)
        return True

    return False
