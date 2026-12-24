"""POST REST API routes for conversations (rename, move, lifecycle, batch, link), native sync, and handoff."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..adapters import read_conversation_messages
from ..config import REGISTRY_PATH
from ..handoff import generate_handoff_markdown, write_handoff_to_project
from ..summarizer import (
    generate_project_summary_bundle,
    generate_session_report,
    write_project_summary_bundle,
    write_session_report_to_project,
)
from ..journal import new_op_id, record_operation, rollback_operation, snapshot_files
from ..native_ops import (
    execute_move_conversation_native,
    rename_conversation_native,
    set_conversation_lifecycle,
)
from ..native_sync import sync_conversation_native, sync_project_to_antigravity
from ..registry import link_conversation_to_project
from .state import HubState


def handle_conversations_post(
    handler: Any,
    state: HubState,
    path: str,
    body: dict[str, Any],
    *,
    node_id: str = "local",
    node: dict[str, Any] | None = None,
) -> bool:
    if path == "/api/conversations/rename":
        uid = body.get("uid") or ""
        new_title = (body.get("new_title") or "").strip()
        conv = state.find_conversation(uid)
        if not conv:
            handler._send_json({"error": "会话未找到"}, status=404)
            return True
        op_id = new_op_id()
        out = rename_conversation_native(state.cfg, conv, new_title, op_id=op_id)
        res = out["result"]
        record_operation(
            op_id,
            "conversation_rename_native",
            f"无损重命名会话：{conv['title'][:28]} → {new_title[:28]}",
            out["rollback_payload"],
            details=" · ".join(res.get("notes") or []),
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx})
        return True

    if path == "/api/conversations/move":
        uid = body.get("uid") or ""
        target_proj_id = body.get("target_project_id") or body.get("project_id") or ""
        conv = state.find_conversation(uid)
        if not conv:
            handler._send_json({"error": "会话未找到"}, status=404)
            return True
        target_proj = state.find_project(target_proj_id)
        if not target_proj:
            handler._send_json({"error": "目标项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        out = execute_move_conversation_native(state.cfg, conv, target_proj, op_id=op_id)
        res = out["result"]
        record_operation(
            op_id,
            "conversation_move_native",
            f"无损移动会话：{conv['title'][:24]} → {res['target_name']}",
            out["rollback_payload"],
            details=" · ".join(res.get("notes") or []),
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx})
        return True


    if path == "/api/conversations/lifecycle":
        uid = body.get("uid") or ""
        action = str(body.get("action") or "").strip()
        conv = state.find_conversation(uid)
        if not conv:
            handler._send_json({"error": "会话未找到"}, status=404)
            return True

        if action == "restore" and conv.get("quarantine_op_id"):
            try:
                rb = rollback_operation(state.cfg, conv["quarantine_op_id"])
                idx = state.rescan()
                handler._send_json({"ok": True, "rollback": rb, "index": idx})
                return True
            except Exception:
                pass

        op_id = new_op_id()
        out = set_conversation_lifecycle(state.cfg, conv, action=action, op_id=op_id)
        res = out["result"]
        action_cn = {"archive": "归档", "unarchive": "取消归档", "quarantine": "安全隔离", "delete": "安全删除"}.get(action, action)
        record_operation(
            op_id,
            "conversation_lifecycle",
            f"{action_cn}会话：{conv['title'][:28]}",
            out["rollback_payload"],
            details=" · ".join(res.get("notes") or []),
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx})
        return True

    if path == "/api/conversations/batch":
        uids = [str(u).strip() for u in (body.get("uids") or []) if str(u).strip()]
        action = str(body.get("action") or "").strip()
        target_proj_id = str(body.get("target_project_id") or body.get("project_id") or "").strip()
        if not uids:
            handler._send_json({"error": "请先选择至少一条会话"}, status=400)
            return True

        target_proj = None
        if action == "move":
            target_proj = state.find_project(target_proj_id)
            if not target_proj:
                handler._send_json({"error": "目标项目未找到"}, status=404)
                return True

        op_id = new_op_id()
        merged_snaps: dict[str, dict[str, Any]] = {}
        succeeded = 0
        skipped = 0
        errors: list[str] = []

        for idx_i, uid in enumerate(uids):
            conv = state.find_conversation(uid)
            if not conv:
                errors.append(f"{uid}: 未找到")
                continue
            try:
                if action == "move":
                    assert target_proj is not None
                    if conv.get("project_id") == target_proj.get("id"):
                        skipped += 1
                        continue
                    out = execute_move_conversation_native(state.cfg, conv, target_proj, op_id=f"{op_id}_{idx_i}")
                    rb = out.get("rollback_payload") or {}
                    for sn in rb.get("file_snapshots") or []:
                        sp = str(sn.get("path") or "").lower()
                        if sp and sp not in merged_snaps:
                            merged_snaps[sp] = sn
                    succeeded += 1
                elif action == "restore" and conv.get("quarantine_op_id"):
                    restored_via_rb = False
                    try:
                        rollback_operation(state.cfg, conv["quarantine_op_id"])
                        restored_via_rb = True
                        succeeded += 1
                    except Exception:
                        restored_via_rb = False
                    if not restored_via_rb:
                        out = set_conversation_lifecycle(state.cfg, conv, action=action, op_id=f"{op_id}_{idx_i}")
                        rb = out.get("rollback_payload") or {}
                        for sn in rb.get("file_snapshots") or []:
                            sp = str(sn.get("path") or "").lower()
                            if sp and sp not in merged_snaps:
                                merged_snaps[sp] = sn
                        succeeded += 1
                elif action in ("archive", "unarchive", "quarantine", "restore", "delete"):
                    out = set_conversation_lifecycle(state.cfg, conv, action=action, op_id=f"{op_id}_{idx_i}")
                    rb = out.get("rollback_payload") or {}
                    for sn in rb.get("file_snapshots") or []:
                        sp = str(sn.get("path") or "").lower()
                        if sp and sp not in merged_snaps:
                            merged_snaps[sp] = sn
                    succeeded += 1
                else:
                    handler._send_json({"error": f"不支持的批量操作: {action}"}, status=400)
                    return True
            except Exception as exc:
                errors.append(f"{conv.get('title', uid)[:20]}: {exc}")

        recorded_op_id = ""
        if succeeded > 0 and merged_snaps:
            action_cn = {
                "move": f"批量无损移动 {succeeded} 条会话 → {(target_proj or {}).get('display_name') or (target_proj or {}).get('folder_name')}",
                "archive": f"批量归档 {succeeded} 条会话",
                "unarchive": f"批量取消归档 {succeeded} 条会话",
                "quarantine": f"批量安全隔离 {succeeded} 条会话",
                "restore": f"批量恢复 {succeeded} 条会话",
                "delete": f"批量安全删除 {succeeded} 条会话",
            }.get(action, f"批量操作 {succeeded} 条会话")
            record_operation(
                op_id,
                f"conversation_batch_{action}",
                action_cn,
                {"file_snapshots": list(merged_snaps.values())},
                details=f"成功 {succeeded} 条"
                + (f" · 跳过 {skipped} 条" if skipped else "")
                + (f" · 失败 {len(errors)} 条" if errors else ""),
            )
            recorded_op_id = op_id

        idx = state.rescan()
        handler._send_json(
            {
                "ok": True,
                "op_id": recorded_op_id,
                "succeeded": succeeded,
                "skipped": skipped,
                "errors": errors,
                "target_name": (target_proj.get("display_name") or target_proj.get("folder_name")) if target_proj else "",
                "index": idx,
            }
        )
        return True


    if path == "/api/sync/ag-codex":
        verify_only = bool(body.get("verify_only", False))
        dry_run = bool(body.get("dry_run", False))
        include_stale = bool(body.get("include_stale", True))

        if node and node_id != "local":
            from ..remote.ag_codex_remote import run_remote_ag_codex_sync

            res = run_remote_ag_codex_sync(
                node_id,
                verify_only=verify_only,
                dry_run=dry_run,
                include_stale=include_stale,
            )
            op_id = ""
            if not verify_only and not dry_run:
                op_id = new_op_id()
                summary = res.get("summary") or {}
                applied = summary.get("applied") or {}
                total_changed = sum(int(v or 0) for v in applied.values())
                node_name = str(node.get("name") or node_id)
                record_operation(
                    op_id,
                    "ag_codex_full_sync_remote",
                    f"[{node_name}] Antigravity ⇄ Codex 无损双向完整同步（变更 {total_changed} 条会话）",
                    {
                        "node_id": node_id,
                        "node_name": node_name,
                        "backup_dir": summary.get("backup_dir", ""),
                        "applied": applied,
                    },
                    details=summary.get("note") or f"远程备份目录: {summary.get('backup_dir', '')}",
                )
            res["op_id"] = op_id
            handler._send_json(res)
            return True

        from ..three_way_sync import run_ag_codex_sync, verify_ag_codex_sync

        if verify_only:
            verify = verify_ag_codex_sync(state.cfg)
            handler._send_json({"ok": True, "verify": verify})
            return True

        op_id = new_op_id()
        summary = run_ag_codex_sync(dry_run=dry_run, include_stale=include_stale)
        verify = verify_ag_codex_sync(state.cfg)
        idx = state.rescan() if not dry_run else state.index
        if not dry_run:
            applied = summary.get("applied") or {}
            total_changed = sum(int(v or 0) for v in applied.values())
            record_operation(
                op_id,
                "ag_codex_full_sync",
                f"Antigravity ⇄ Codex 无损双向完整同步（变更 {total_changed} 条会话）",
                {"backup_dir": summary.get("backup_dir", ""), "applied": applied},
                details=summary.get("note") or f"备份目录: {summary.get('backup_dir', '')}",
            )
        handler._send_json(
            {
                "ok": True,
                "op_id": op_id if not dry_run else "",
                "summary": summary,
                "verify": verify,
                "index": idx,
            }
        )
        return True

    if path == "/api/sync/native":
        target = body.get("target_harness", "")
        uid = body.get("uid", "")
        project_id = body.get("project_id", "")
        target_cwd = body.get("target_cwd", "")

        if uid:
            conv = state.find_conversation(uid)
            if not conv:
                handler._send_json({"error": "对话未找到"}, status=404)
                return True
            op_id = new_op_id()
            res = sync_conversation_native(state.cfg, conv, target, target_cwd=target_cwd)
            record_operation(
                op_id,
                "native_sync",
                f"原生同步对话到 {target}：{conv['title'][:36]}",
                {"synced_items": [res]},
                details=f"来源: {conv['harness_label']} · {res.get('messages_synced', 0)} 条消息",
            )
            idx = state.rescan()
            handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx})
            return True

        if project_id:
            proj = state.find_project(project_id)
            if not proj:
                handler._send_json({"error": "项目未找到"}, status=404)
                return True
            convs = [
                c for c in state.index.get("conversations", [])
                if c.get("project_id") == proj["id"] and c.get("harness") != target
            ]
            op_id = new_op_id()
            if target == "antigravity":
                res = sync_project_to_antigravity(state.cfg, proj, convs)
                record_operation(
                    op_id,
                    "batch_native_sync",
                    f"批量同步项目「{proj.get('display_name') or proj['folder_name']}」到 Antigravity（{res.get('synced_count', 0)} 条）",
                    {"synced_items": res.get("synced_items") or [res]},
                    details=res.get("note", ""),
                )
                idx = state.rescan()
                handler._send_json(
                    {
                        "ok": True,
                        "op_id": op_id,
                        "synced_count": res.get("synced_count", 0),
                        "result": res,
                        "errors": res.get("errors", []),
                        "details": res.get("details", []),
                        "index": idx,
                    }
                )
                return True

            synced = []
            errors = []
            for c in convs:
                try:
                    r = sync_conversation_native(state.cfg, c, target, target_cwd=proj["path"])
                    synced.append(r)
                except Exception as e:
                    errors.append(f"{c['title']}: {e}")
            if synced:
                record_operation(
                    op_id,
                    "batch_native_sync",
                    f"批量同步项目「{proj.get('display_name') or proj['folder_name']}」到 {target}（{len(synced)} 条）",
                    {"synced_items": synced},
                )
            idx = state.rescan()
            handler._send_json({"ok": True, "op_id": op_id, "synced_count": len(synced), "errors": errors, "details": synced, "index": idx})
            return True

        handler._send_json({"error": "请提供 uid 或 project_id"}, status=400)
        return True


    if path == "/api/conversations/link":
        uid = body.get("uid", "")
        proj_id = body.get("project_id", "")
        proj = state.find_project(proj_id) if proj_id else None
        op_id = new_op_id()
        snaps = snapshot_files(op_id, [str(REGISTRY_PATH)])
        link_conversation_to_project(uid, proj["path"] if proj else "")
        record_operation(
            op_id,
            "conversation_link",
            f"修改对话归属 → {proj['display_name'] if proj else '独立对话'}",
            {"file_snapshots": snaps},
            details=uid,
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "index": idx})
        return True

    if path == "/api/handoff/generate":
        uid = body.get("uid", "")
        conv = state.find_conversation(uid)
        if not conv:
            handler._send_json({"error": "对话未找到"}, status=404)
            return True
        proj = state.find_project(conv.get("project_id", "")) if conv.get("project_id") else None
        mode = str(body.get("mode") or "distill").strip().lower()
        if mode not in ("distill", "full"):
            mode = "distill"
        recent_turns = int(body.get("recent_turns", 0) or 0)
        md = generate_handoff_markdown(
            cfg=state.cfg,
            conv=conv,
            project=proj,
            target_harness=body.get("target_harness", "universal"),
            mode=mode,
            recent_turns=recent_turns,
            extra_note=body.get("extra_note", ""),
        )
        written_path = ""
        op_id = ""
        if body.get("write_to_project") and proj and proj.get("exists"):
            op_id = new_op_id()
            hf = str(Path(proj["path"]) / ".harness" / "HANDOFF.md")
            snaps = snapshot_files(op_id, [hf])
            written_path = write_handoff_to_project(proj["path"], md)
            record_operation(
                op_id,
                "handoff_write",
                f"写入全对话交接卡：{proj.get('display_name') or proj['folder_name']}",
                {"file_snapshots": snaps},
                details=written_path,
            )
            state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "mode": mode, "markdown": md, "written_path": written_path})
        return True

    if path == "/api/summary/session":
        uid = body.get("uid", "")
        conv = state.find_conversation(uid)
        if not conv:
            handler._send_json({"error": "对话未找到"}, status=404)
            return True
        proj = state.find_project(conv.get("project_id", "")) if conv.get("project_id") else None
        use_ai = bool(body.get("use_ai", False))
        llm_override = body.get("llm_config") if isinstance(body.get("llm_config"), dict) else None
        report = generate_session_report(
            cfg=state.cfg,
            conv=conv,
            project=proj,
            use_ai=use_ai,
            llm_override=llm_override,
        )
        written_path = ""
        op_id = ""
        if body.get("write_to_project"):
            if not proj or not proj.get("exists"):
                handler._send_json({"error": "该会话未绑定有效的本地项目目录，无法落盘保存报告"}, status=400)
                return True
            op_id = new_op_id()
            written_path = write_session_report_to_project(
                proj["path"],
                conv.get("title", "session"),
                report["markdown"],
            )
            record_operation(
                op_id,
                "session_report_write",
                f"写入会话复盘报告：{conv.get('title', '未命名会话')[:28]}",
                {"created_paths": [written_path]},
                details=written_path,
            )
        handler._send_json({"ok": True, "op_id": op_id, "written_path": written_path, **report})
        return True

    if path == "/api/summary/project":
        proj_id = body.get("project_id") or body.get("id") or ""
        proj = state.find_project(proj_id)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        include_memory = bool(body.get("include_memory", True))
        enable_memory_bridge = bool(body.get("enable_memory_bridge", include_memory))
        target_harness = str(body.get("target_harness") or "universal").strip()
        use_ai = bool(body.get("use_ai", False))
        llm_override = body.get("llm_config") if isinstance(body.get("llm_config"), dict) else None
        proj_convs = [c for c in state.index.get("conversations", []) if c.get("project_id") == proj["id"]]

        bundle = generate_project_summary_bundle(
            cfg=state.cfg,
            project=proj,
            project_convs=proj_convs,
            include_memory=include_memory,
            target_harness=target_harness,
            use_ai=use_ai,
            llm_override=llm_override,
        )

        # Allow caller to pass custom edited text when writing files
        project_summary_md = body.get("project_summary_md") if isinstance(body.get("project_summary_md"), str) and body.get("project_summary_md").strip() else bundle["project_summary_md"]
        handoff_doc = body.get("handoff_doc") if isinstance(body.get("handoff_doc"), str) and body.get("handoff_doc").strip() else bundle["handoff_doc"]
        handoff_prompt = body.get("handoff_prompt") if isinstance(body.get("handoff_prompt"), str) and body.get("handoff_prompt").strip() else bundle["handoff_prompt"]
        memory_md = body.get("memory_md") if isinstance(body.get("memory_md"), str) and body.get("memory_md").strip() else bundle["memory_md"]

        written_files: dict[str, Any] = {}
        op_id = ""
        idx = None
        if body.get("write_files"):
            if not proj.get("exists"):
                handler._send_json({"error": "项目本地目录不存在，无法写入文件"}, status=400)
                return True
            op_id = new_op_id()
            pdir = Path(proj["path"])
            snaps = snapshot_files(
                op_id,
                [
                    str(pdir / ".harness" / "PROJECT_SUMMARY.md"),
                    str(pdir / ".harness" / "HANDOFF.md"),
                    str(pdir / ".harness" / "HANDOFF_PROMPT.md"),
                    str(pdir / ".harness" / "MEMORY.md"),
                    str(pdir / ".harness" / "project.json"),
                    str(pdir / "AGENTS.md"),
                    str(pdir / "GEMINI.md"),
                ],
            )
            written_files = write_project_summary_bundle(
                proj["path"],
                proj,
                handoff_doc=handoff_doc,
                handoff_prompt=handoff_prompt,
                project_summary_md=project_summary_md,
                memory_md=memory_md,
                write_memory=include_memory,
                enable_memory_bridge=enable_memory_bridge,
            )
            record_operation(
                op_id,
                "project_summary_write",
                f"写入全项目交接包：{proj.get('display_name') or proj['folder_name']}",
                {"file_snapshots": snaps},
                details=f"HANDOFF + 交接提示词{' + MEMORY.md' if include_memory else '（未写入记忆文件）'}",
            )
            idx = state.rescan()
            bundle["memory_enabled"] = enable_memory_bridge if include_memory else bundle["memory_enabled"]

        payload: dict[str, Any] = {
            "ok": True,
            "op_id": op_id,
            "written_files": written_files,
            **bundle,
        }
        if idx is not None:
            payload["index"] = idx
        handler._send_json(payload)
        return True

    return False
