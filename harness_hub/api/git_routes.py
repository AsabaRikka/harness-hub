"""POST REST API routes for multi-repository Git management (/api/git/*)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..git_manager import (
    ensure_smart_gitignore,
    get_git_details,
    get_git_summary,
    git_commit_all,
    git_create_or_switch_branch,
    git_discard_safely,
    git_init_repo,
    git_pull,
    git_push,
    git_restore_to_commit,
    git_set_remote,
)
from ..git_publish import (
    build_git_auth_args,
    load_git_providers,
    publish_project_to_provider,
    sanitize_git_providers,
    save_git_providers,
    test_git_provider,
)
from ..journal import new_op_id, record_operation, snapshot_files
from .state import HubState


def handle_git_post(handler: Any, state: HubState, path: str, body: dict[str, Any]) -> bool:
    if path == "/api/git/init":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        gi_path = str(Path(proj["path"]) / ".gitignore")
        snaps = snapshot_files(op_id, [gi_path])
        res = git_init_repo(
            proj["path"],
            create_gitignore=bool(body.get("create_gitignore", True)),
            initial_commit=bool(body.get("initial_commit", True)),
            commit_message=body.get("message", "chore: initial commit via Harness Hub"),
        )
        record_operation(
            op_id,
            "git_init",
            f"初始化 Git 仓库：{proj.get('display_name') or proj['folder_name']}",
            {"repo_path": res["repo_path"], "file_snapshots": snaps},
            details="含防膨胀 .gitignore" + (" 与首次提交" if res["initial_commit"] else ""),
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"]), "index": idx})
        return True

    if path == "/api/git/gitignore":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        gi_path = str(Path(proj["path"]) / ".gitignore")
        snaps = snapshot_files(op_id, [gi_path])
        ensure_smart_gitignore(proj["path"], overwrite=bool(body.get("overwrite", True)))
        record_operation(
            op_id,
            "git_gitignore",
            f"生成防膨胀 .gitignore：{proj.get('display_name') or proj['folder_name']}",
            {"file_snapshots": snaps},
            details=gi_path,
        )
        handler._send_json({"ok": True, "op_id": op_id, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/commit":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        res = git_commit_all(proj["path"], message=body.get("message", ""))
        record_operation(
            op_id,
            "git_commit",
            f"Git 提交（{proj.get('display_name') or proj['folder_name']}）：{res['message'][:42]}",
            {"repo_path": res["repo_path"], "prev_head": res["prev_head"], "new_head": res["new_head"]},
            details=f"Commit {res['new_head'][:7]}",
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/branch":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        res = git_create_or_switch_branch(
            proj["path"],
            branch_name=body.get("branch", ""),
            create=bool(body.get("create", False)),
        )
        act = "新建并切换分支" if res["created"] else "切换分支"
        record_operation(
            op_id,
            "git_branch",
            f"{act}（{proj.get('display_name') or proj['folder_name']}）：{res['prev_branch']} → {res['branch']}",
            res,
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/remote":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        res = git_set_remote(proj["path"], url=body.get("url", ""), name=body.get("name", "origin"))
        record_operation(
            op_id,
            "git_remote",
            f"设置 Git 远程仓库：{proj.get('display_name') or proj['folder_name']}",
            res,
            details=res["new_url"] or "移除 origin",
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/push":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        st = get_git_summary(proj["path"])
        auth_args = build_git_auth_args(st.get("remote_url", ""), body.get("_provider_creds"))
        res = git_push(proj["path"], auth_args=auth_args)
        record_operation(
            op_id,
            "git_push",
            f"推送到远端（{proj.get('display_name') or proj['folder_name']} · {res['branch']}）",
            res,
            reversible=False,
            details=res.get("output", "")[:120],
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/pull":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        st = get_git_summary(proj["path"])
        auth_args = build_git_auth_args(st.get("remote_url", ""), body.get("_provider_creds"))
        res = git_pull(proj["path"], auth_args=auth_args)
        record_operation(
            op_id,
            "git_pull",
            f"从远端拉取（{proj.get('display_name') or proj['folder_name']}）",
            {"repo_path": res["repo_path"], "prev_head": res["prev_head"], "new_head": res["new_head"]},
            details=f"{res['prev_head'][:7]} → {res['new_head'][:7]}",
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/discard":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        res = git_discard_safely(proj["path"])
        record_operation(
            op_id,
            "git_discard",
            f"清空工作区修改（已自动暂存可回滚）：{proj.get('display_name') or proj['folder_name']}",
            res,
            details=res["stash_tag"],
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/restore":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        res = git_restore_to_commit(proj["path"], commit_hash=body.get("commit", ""))
        record_operation(
            op_id,
            "git_restore",
            f"回退 Git 版本（{proj.get('display_name') or proj['folder_name']} → {res['new_head'][:7]}）",
            res,
            details=f"原提交 {res['prev_head'][:7]}" + ("（已自动暂存未提交修改）" if res["stash_hash"] else ""),
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"])})
        return True

    if path == "/api/git/batch":
        action = body.get("action", "")
        existing_git = [p for p in state.index.get("projects", []) if p.get("exists") and p.get("is_git")]
        if action == "commit_all_dirty":
            msg = (body.get("message") or "").strip()
            op_id = new_op_id()
            commits = []
            errors = []
            for p in existing_git:
                st = get_git_summary(p["path"])
                if st["dirty_count"] > 0:
                    try:
                        r = git_commit_all(p["path"], message=msg)
                        commits.append(r)
                    except Exception as e:
                        errors.append(f"{p['folder_name']}: {e}")
            if commits:
                record_operation(
                    op_id,
                    "git_batch_commit",
                    f"批量 Git 提交（{len(commits)} 个有改动仓库）",
                    {"commits": commits},
                )
            handler._send_json({"ok": True, "op_id": op_id if commits else "", "count": len(commits), "errors": errors})
            return True

        if action in ("pull_all", "push_all"):
            done = []
            errors = []
            creds = body.get("_provider_creds")
            for p in existing_git:
                st = get_git_summary(p["path"])
                if not st["remote_url"]:
                    continue
                try:
                    auth_args = build_git_auth_args(st["remote_url"], creds)
                    if action == "pull_all":
                        git_pull(p["path"], auth_args=auth_args)
                    else:
                        if st["ahead"] > 0:
                            git_push(p["path"], auth_args=auth_args)
                        else:
                            continue
                    done.append(p["display_name"] or p["folder_name"])
                except Exception as e:
                    errors.append(f"{p['folder_name']}: {e}")
            handler._send_json({"ok": True, "count": len(done), "done": done, "errors": errors})
            return True

        handler._send_json({"error": f"未知批量 Git 操作: {action}"}, status=400)
        return True

    if path == "/api/git/providers":
        saved = save_git_providers(body)
        handler._send_json({"ok": True, "providers": sanitize_git_providers(saved)})
        return True

    if path == "/api/git/providers/test":
        provider = str(body.get("provider") or "github").strip().lower()
        token = str(body.get("token") or "").strip()
        if token or "default_private" in body or "username" in body:
            save_git_providers(
                {
                    provider: {
                        **({"token": token} if token else {}),
                        **({"default_private": bool(body["default_private"])} if "default_private" in body else {}),
                    }
                }
            )
        profile = test_git_provider(provider, token=token, persist_profile=True)
        handler._send_json({"ok": True, "profile": profile, "providers": sanitize_git_providers(load_git_providers())})
        return True

    if path == "/api/git/publish":
        proj = state.find_project(body.get("id", ""))
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        provider = str(body.get("provider") or "gitee").strip().lower()
        op_id = new_op_id()
        res = publish_project_to_provider(
            proj,
            provider,
            repo_slug=str(body.get("repo_slug") or ""),
            description=str(body.get("description") or ""),
            private=body.get("private"),
            commit_message=str(body.get("commit_message") or ""),
            commit_dirty=bool(body.get("commit_dirty", True)),
            injected_creds=body.get("_provider_creds"),
        )
        record_operation(
            op_id,
            "git_publish",
            f"一键发布到 {provider.upper()}：{proj.get('display_name') or proj['folder_name']}",
            {"repo_path": proj["path"], "repo_url": res["repo_url"], "provider": provider},
            reversible=False,
            details=res.get("web_url") or res.get("repo_url") or "",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "git": get_git_details(proj["path"]), "index": idx})
        return True

    if path == "/api/git/batch-publish":
        provider = str(body.get("provider") or "gitee").strip().lower()
        private = body.get("private")
        commit_dirty = bool(body.get("commit_dirty", True))
        commit_message = str(body.get("commit_message") or "")
        creds = body.get("_provider_creds")
        raw_items = body.get("items") or [{"id": pid} for pid in (body.get("project_ids") or [])]

        results = []
        errors = []
        for item in raw_items:
            if isinstance(item, str):
                pid, slug, desc = item, "", ""
            else:
                pid = str(item.get("id") or "")
                slug = str(item.get("repo_slug") or "")
                desc = str(item.get("description") or "")
            proj = state.find_project(pid)
            if not proj:
                errors.append(f"{pid}: 项目未找到")
                continue
            pname = proj.get("display_name") or proj.get("folder_name") or pid
            try:
                r = publish_project_to_provider(
                    proj,
                    provider,
                    repo_slug=slug,
                    description=desc,
                    private=private,
                    commit_message=commit_message,
                    commit_dirty=commit_dirty,
                    injected_creds=creds,
                )
                results.append({"id": proj["id"], "name": pname, **r})
            except Exception as exc:
                errors.append(f"{pname}: {exc}")

        idx = state.rescan()
        op_id = ""
        if results:
            op_id = new_op_id()
            record_operation(
                op_id,
                "git_batch_publish",
                f"批量发布 {len(results)} 个项目到 {provider.upper()}",
                {"count": len(results), "provider": provider},
                reversible=False,
                details="、".join(x["name"] for x in results[:8]),
            )
        handler._send_json(
            {
                "ok": True,
                "op_id": op_id,
                "succeeded_count": len(results),
                "failed_count": len(errors),
                "results": results,
                "errors": errors,
                "index": idx,
            }
        )
        return True

    return False
