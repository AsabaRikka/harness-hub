"""POST REST API routes for projects, config, pricing, journal rollback, consolidation, and backups."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..analyzer import analyze_project_storage, infer_project_suggestion
from ..backup import restore_backup, run_backup
from ..config import CONFIG_PATH, REGISTRY_PATH, load_config, save_config
from ..handoff import create_standardized_project, sync_shared_memory_bridge
from ..summarizer import set_project_memory_enabled
from ..project_tidy import execute_projects_slim_tidy, preview_projects_slim_tidy
from ..journal import list_journal_public, new_op_id, record_operation, rollback_operation, snapshot_files
from ..native_ops import (
    execute_merge_projects,
    execute_relocate_deep,
    preview_merge_projects,
    preview_relocate_deep,
    rename_project_native,
    set_project_lifecycle,
)
from ..paths import normalize_path, path_key
from ..registry import update_project_metadata
from ..relocate import analyze_consolidation, execute_relocate
from ..token_analytics import PRICING_PATH, load_pricing, save_pricing
from .state import HubState


def handle_projects_post(handler: Any, state: HubState, path: str, body: dict[str, Any]) -> bool:
    if path == "/api/journal/rollback":
        op_id = body.get("op_id", "")
        res = rollback_operation(state.cfg, op_id)
        idx = state.rescan()
        handler._send_json(
            {
                "ok": True,
                "rollback": res,
                "index": idx,
                "operations": list_journal_public(100),
            }
        )
        return True

    if path == "/api/tokens/pricing":
        op_id = new_op_id()
        snaps = snapshot_files(op_id, [str(PRICING_PATH)])
        cur = load_pricing()
        if "usd_to_cny" in body:
            cur["usd_to_cny"] = float(body["usd_to_cny"])
        if "default_currency" in body:
            cur["default_currency"] = str(body["default_currency"])
        if isinstance(body.get("models"), list):
            cur["models"] = body["models"]
        save_pricing(cur)
        record_operation(
            op_id,
            "pricing_update",
            "更新模型 Token 单价与汇率配置",
            {"file_snapshots": snaps},
            details=f"汇率 1 USD = {cur['usd_to_cny']} CNY",
        )
        handler._send_json({"ok": True, "op_id": op_id, "pricing": cur})
        return True

    if path == "/api/tokens/create-takeover":
        from ..takeover_generator import create_takeover_conversation

        preview_only = bool(body.get("preview_only", False))
        res = create_takeover_conversation(
            cfg=state.cfg,
            idx=state.index,
            project_id=str(body.get("project_id") or ""),
            conv_uid=str(body.get("conv_uid") or ""),
            targets=body.get("targets") if isinstance(body.get("targets"), list) else None,
            write_files=bool(body.get("write_files", True)),
            preview_only=preview_only,
            custom_prompt=str(body.get("custom_prompt") or ""),
            custom_title=str(body.get("custom_title") or ""),
        )
        if not preview_only:
            idx = state.rescan()
            res["index"] = idx
        handler._send_json(res)
        return True

    if path == "/api/config":
        op_id = new_op_id()
        snaps = snapshot_files(op_id, [str(CONFIG_PATH)])
        new_cfg = dict(state.cfg)
        if "workspace_roots" in body and isinstance(body["workspace_roots"], list):
            new_cfg["workspace_roots"] = [normalize_path(r) for r in body["workspace_roots"] if str(r).strip()]
        if "backup" in body and isinstance(body["backup"], dict):
            new_cfg["backup"] = {**new_cfg.get("backup", {}), **body["backup"]}
        save_config(new_cfg)
        record_operation(
            op_id,
            "config_update",
            "更新监控目录与瘦身排除规则",
            {"file_snapshots": snaps},
            details=f"根目录数: {len(new_cfg.get('workspace_roots', []))}",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "config": state.cfg, "index": idx})
        return True

    if path == "/api/projects/update":
        proj_id = body.get("id") or body.get("path") or ""
        proj = state.find_project(proj_id)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        local_meta_file = str(Path(proj["path"]) / ".harness" / "project.json")
        snaps = snapshot_files(op_id, [str(REGISTRY_PATH), local_meta_file])
        updates = {}
        for k in ("display_name", "category", "collection", "tags", "summary", "notes", "status", "pinned"):
            if k in body:
                updates[k] = body[k]
        if "display_name" in updates:
            updates["auto_named"] = False
        update_project_metadata(proj["path"], updates, sync_to_folder=True)
        new_label = updates.get("display_name") or proj.get("display_name") or proj["folder_name"]
        record_operation(
            op_id,
            "project_update",
            f"编辑项目信息：{new_label}",
            {"file_snapshots": snaps},
            details=f"目录: {proj['folder_name']} · 分类: {updates.get('category', proj.get('category', ''))}",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "index": idx})
        return True

    if path == "/api/projects/auto-name":
        only_unnamed = bool(body.get("only_unnamed", True))
        apply_now = bool(body.get("apply", False))
        convs_by_pk: dict[str, list[dict[str, Any]]] = {}
        for c in state.index.get("conversations", []):
            pk = c.get("project_key", "")
            if pk:
                convs_by_pk.setdefault(pk, []).append(c)

        suggestions = []
        op_id = ""
        snaps = []
        if apply_now:
            op_id = new_op_id()
            snaps = snapshot_files(op_id, [str(REGISTRY_PATH)])

        applied_count = 0
        for p in state.index.get("projects", []):
            if only_unnamed and p.get("display_name") and not p.get("auto_named"):
                continue
            sug = infer_project_suggestion(p, convs_by_pk.get(p["path_key"], []))
            suggestions.append(
                {
                    "id": p["id"],
                    "path": p["path"],
                    "folder_name": p["folder_name"],
                    "current_name": p.get("display_name", ""),
                    **sug,
                }
            )
            if apply_now:
                update_project_metadata(p["path"], {**sug, "auto_named": True}, sync_to_folder=False)
                applied_count += 1

        if apply_now and applied_count > 0:
            record_operation(
                op_id,
                "auto_name",
                f"批量智能虚拟命名（{applied_count} 个项目）",
                {"file_snapshots": snaps},
                details="仅修改虚拟别名表，未改动磁盘原目录名",
            )

        idx = state.rescan() if apply_now else state.index
        handler._send_json(
            {
                "ok": True,
                "op_id": op_id,
                "applied": apply_now,
                "applied_count": applied_count,
                "suggestions": suggestions,
                "index": idx if apply_now else None,
            }
        )
        return True

    if path == "/api/projects/create":
        root_dir = body.get("root_dir") or (state.cfg.get("workspace_roots") or [""])[0]
        op_id = new_op_id()
        snaps = snapshot_files(op_id, [str(REGISTRY_PATH)])
        res = create_standardized_project(
            root_dir=root_dir,
            name=body.get("name", ""),
            category=body.get("category", "未分类"),
            tags=body.get("tags", []),
            summary=body.get("summary", ""),
            use_date_prefix=bool(body.get("use_date_prefix", True)),
        )
        record_operation(
            op_id,
            "project_create",
            f"新建规范项目：{res['folder_name']}",
            {"file_snapshots": snaps, "created_dir": res["path"]},
            details=res["path"],
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "created": res, "index": idx})
        return True

    if path == "/api/projects/rename":
        proj_id = body.get("id") or body.get("path") or ""
        proj = state.find_project(proj_id)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        new_name = (body.get("new_name") or "").strip()
        sync_native = bool(body.get("sync_native", True))
        rename_folder = bool(body.get("rename_folder", False))
        op_id = new_op_id()
        out = rename_project_native(
            state.cfg,
            proj["path"],
            new_name=new_name,
            op_id=op_id,
            sync_native=sync_native,
            rename_folder=rename_folder,
        )
        res = out["result"]
        record_operation(
            op_id,
            "project_rename_native",
            f"无损重命名项目：{proj.get('display_name') or proj['folder_name']} → {new_name}",
            out["rollback_payload"],
            details=f"AG {res['antigravity_projects']} / Codex {res['codex_projects'] + res['codex_global_state']}"
            + ("（含文件夹重命名）" if res.get("folder_renamed") else ""),
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx})
        return True


    if path == "/api/projects/relocate/preview":
        proj_id = body.get("id") or ""
        proj = state.find_project(proj_id) if proj_id else None
        old_path = proj["path"] if proj else body.get("old_path", "")
        new_path = body.get("new_path", "")
        res = preview_relocate_deep(state.cfg, old_path, new_path)
        handler._send_json({"ok": True, "preview": res})
        return True

    if path == "/api/projects/relocate/execute":
        proj_id = body.get("id") or ""
        proj = state.find_project(proj_id) if proj_id else None
        old_path = proj["path"] if proj else body.get("old_path", "")
        new_path = body.get("new_path", "")
        move_files = bool(body.get("move_files", True))
        op_id = new_op_id()
        res, rb_payload = execute_relocate_deep(
            state.cfg,
            old_path,
            new_path,
            op_id=op_id,
            move_files=move_files,
            preserve_workspace_names=True,
        )
        record_operation(
            op_id,
            "relocate_deep",
            f"无损修改路径：{Path(old_path).name} → {Path(new_path).name}",
            rb_payload,
            details=f"{res['old_path']} → {res['new_path']}（AG {res['antigravity_projects']}项目/{res['antigravity_summaries']}会话 · Codex {res['codex_threads']} · DeepSeek {res.get('deepseek_sessions', 0)} · T3 {res.get('t3code_threads', 0)}）",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx, "config": state.cfg})
        return True

    if path == "/api/projects/lifecycle":
        proj_id = body.get("id") or body.get("path") or ""
        action = str(body.get("action") or "").strip()
        move_disk = bool(body.get("move_disk", False))
        proj = state.find_project(proj_id)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True

        # Restoring a quarantined project delegates cleanly to its exact journal rollback!
        if action == "restore" and proj.get("quarantine_op_id"):
            try:
                rb = rollback_operation(state.cfg, proj["quarantine_op_id"])
                idx = state.rescan()
                handler._send_json({"ok": True, "rollback": rb, "index": idx})
                return True
            except Exception:
                pass

        op_id = new_op_id()
        out = set_project_lifecycle(state.cfg, proj, action=action, op_id=op_id, move_disk=move_disk)
        res = out["result"]
        action_cn = {
            "archive": "归档",
            "unarchive": "恢复活跃",
            "sleep": "转入休眠冷库",
            "wake": "从休眠冷库唤醒",
            "quarantine": "安全隔离",
            "delete": "安全删除",
            "purge": "彻底删除",
        }.get(action, action)
        record_operation(
            op_id,
            "project_lifecycle",
            f"{action_cn}项目：{res['label']}",
            out["rollback_payload"],
            reversible=(action != "purge"),
            details=" · ".join(res.get("notes") or []),
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx})
        return True

    if path == "/api/projects/batch-lifecycle":
        ids = body.get("ids") or []
        action = str(body.get("action") or "").strip()
        move_disk = bool(body.get("move_disk", False))
        allowed = ("archive", "unarchive", "sleep", "wake", "quarantine", "restore", "delete", "purge")
        if action not in allowed:
            handler._send_json({"error": f"不支持的批量项目操作: {action}"}, status=400)
            return True
        if not isinstance(ids, list) or not ids:
            handler._send_json({"error": "请先选择至少一个项目"}, status=400)
            return True

        unique_ids = list(dict.fromkeys(str(x) for x in ids if x))
        batch_op_id = new_op_id()
        merged_payload: dict[str, Any] = {
            "file_snapshots": [],
            "db_reverts": [],
            "db_row_restores": [],
            "trashed_dirs": [],
            "moves": [],
            "blob_reverts": [],
        }
        succeeded = 0
        failed = 0
        errors: list[str] = []
        labels: list[str] = []

        for pid in unique_ids:
            proj = state.find_project(pid)
            if not proj:
                failed += 1
                errors.append(f"项目未找到: {pid}")
                continue
            pname = proj.get("display_name") or proj.get("folder_name") or pid
            try:
                restored_via_rb = False
                if action == "restore" and proj.get("quarantine_op_id"):
                    try:
                        rollback_operation(state.cfg, proj["quarantine_op_id"])
                        restored_via_rb = True
                    except Exception:
                        restored_via_rb = False
                if not restored_via_rb:
                    out = set_project_lifecycle(
                        state.cfg, proj, action=action, op_id=batch_op_id, move_disk=move_disk
                    )
                    rb = out.get("rollback_payload") or {}
                    for k in merged_payload:
                        if rb.get(k):
                            merged_payload[k].extend(rb[k])
                succeeded += 1
                labels.append(pname)
            except Exception as e:
                failed += 1
                errors.append(f"{pname}: {e}")

        action_cn = {
            "archive": "批量归档",
            "unarchive": "批量取消归档",
            "sleep": "批量休眠",
            "wake": "批量唤醒",
            "quarantine": "批量安全隔离",
            "restore": "批量恢复",
            "delete": "批量安全删除",
            "purge": "批量彻底删除",
        }.get(action, action)

        if succeeded > 0:
            non_empty_payload = {k: v for k, v in merged_payload.items() if v}
            record_operation(
                batch_op_id,
                "project_batch_lifecycle",
                f"{action_cn} {succeeded} 个项目",
                {} if action == "purge" else non_empty_payload,
                reversible=(action != "purge" and bool(non_empty_payload)),
                details="、".join(labels[:8]) + (f" 等 {len(labels)} 项" if len(labels) > 8 else ""),
            )

        idx = state.rescan()
        handler._send_json(
            {
                "ok": True,
                "op_id": batch_op_id if succeeded > 0 else "",
                "action": action,
                "succeeded": succeeded,
                "failed": failed,
                "errors": errors,
                "index": idx,
            }
        )
        return True


    if path == "/api/projects/merge/preview":
        src_proj = state.find_project(body.get("source_id") or "")
        dst_proj = state.find_project(body.get("target_id") or "")
        if not src_proj or not dst_proj:
            handler._send_json({"error": "请选择有效的源项目和目标项目"}, status=400)
            return True
        res = preview_merge_projects(state.cfg, state.index, src_proj, dst_proj)
        handler._send_json({"ok": True, "preview": res})
        return True

    if path == "/api/projects/merge/execute":
        src_proj = state.find_project(body.get("source_id") or "")
        dst_proj = state.find_project(body.get("target_id") or "")
        if not src_proj or not dst_proj:
            handler._send_json({"error": "请选择有效的源项目和目标项目"}, status=400)
            return True
        op_id = new_op_id()
        out = execute_merge_projects(
            state.cfg,
            state.index,
            src_proj,
            dst_proj,
            op_id=op_id,
            conflict_strategy=str(body.get("conflict_strategy") or "subdir_on_conflict"),
            merge_folders=bool(body.get("merge_folders", True)),
            remove_empty_source=bool(body.get("remove_empty_source", True)),
            new_target_name=str(body.get("new_target_name") or ""),
        )
        res = out["result"]
        record_operation(
            op_id,
            "projects_merge",
            f"无损合并项目：{src_proj.get('display_name') or src_proj['folder_name']} → {dst_proj.get('display_name') or dst_proj['folder_name']}",
            out["rollback_payload"],
            details=f"合并 {res['moved_files_count']} 项磁盘内容 + {res['moved_sessions_count']} 条三端会话",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "result": res, "index": idx})
        return True

    if path == "/api/consolidate/apply":
        action = body.get("action", "")
        if action == "apply_collections":
            op_id = new_op_id()
            snaps = snapshot_files(op_id, [str(REGISTRY_PATH)])
            analysis = analyze_consolidation(state.index)
            count = 0
            for cl in analysis["clusters"]:
                for item in cl["projects"]:
                    update_project_metadata(item["path"], {"collection": cl["title"]}, sync_to_folder=False)
                    count += 1
            record_operation(
                op_id,
                "consolidate_collections",
                f"一键按主题归入虚拟合集（{count} 个项目）",
                {"file_snapshots": snaps},
                details=f"共分为 {len(analysis['clusters'])} 个主题合集",
            )
            idx = state.rescan()
            handler._send_json({"ok": True, "op_id": op_id, "updated_count": count, "index": idx})
            return True

        if action == "assign_collection":
            coll = (body.get("collection") or "").strip()
            ids = body.get("project_ids") or []
            op_id = new_op_id()
            snaps = snapshot_files(op_id, [str(REGISTRY_PATH)])
            count = 0
            for pid in ids:
                p = state.find_project(pid)
                if p:
                    update_project_metadata(p["path"], {"collection": coll}, sync_to_folder=False)
                    count += 1
            record_operation(
                op_id,
                "consolidate_collections",
                f"归入合集「{coll}」（{count} 个项目）",
                {"file_snapshots": snaps},
            )
            idx = state.rescan()
            handler._send_json({"ok": True, "op_id": op_id, "updated_count": count, "index": idx})
            return True

        if action == "archive_empty":
            ids = body.get("project_ids") or []
            op_id = new_op_id()
            snaps = snapshot_files(op_id, [str(REGISTRY_PATH)])
            count = 0
            for pid in ids:
                p = state.find_project(pid)
                if p:
                    update_project_metadata(p["path"], {"status": "archived"}, sync_to_folder=False)
                    count += 1
            record_operation(
                op_id,
                "archive_empty",
                f"批量归档空目录（{count} 个项目）",
                {"file_snapshots": snaps},
            )
            idx = state.rescan()
            handler._send_json({"ok": True, "op_id": op_id, "archived_count": count, "index": idx})
            return True

        if action == "batch_relocate":
            target_parent = normalize_path(body.get("target_parent", ""))
            ids = body.get("project_ids") or []
            if not target_parent:
                handler._send_json({"error": "请填写目标父目录"}, status=400)
                return True
            op_id = new_op_id()
            snaps = snapshot_files(op_id, [str(REGISTRY_PATH), str(CONFIG_PATH)])
            Path(target_parent).mkdir(parents=True, exist_ok=True)
            moved_records = []
            errors = []
            for pid in ids:
                p = state.find_project(pid)
                if not p or not p.get("exists"):
                    continue
                new_p = str(Path(target_parent) / p["folder_name"])
                try:
                    r = execute_relocate(state.cfg, p["path"], new_p, move_files=True)
                    moved_records.append({"old_path": r["old_path"], "new_path": r["new_path"], "move_files": True})
                except Exception as e:
                    errors.append(f"{p['folder_name']}: {e}")
            roots = state.cfg.get("workspace_roots", [])
            if all(path_key(r) != path_key(target_parent) for r in roots):
                roots.append(target_parent)
                state.cfg["workspace_roots"] = roots
                save_config(state.cfg)
            if moved_records:
                record_operation(
                    op_id,
                    "batch_relocate",
                    f"批量移动 {len(moved_records)} 个项目到 {Path(target_parent).name}",
                    {"file_snapshots": snaps, "moves": moved_records},
                    details=f"目标父目录: {target_parent}",
                )
            idx = state.rescan()
            handler._send_json({"ok": True, "op_id": op_id, "moved_count": len(moved_records), "errors": errors, "index": idx})
            return True

        handler._send_json({"error": f"未知整合操作: {action}"}, status=400)
        return True


    if path == "/api/projects/open-folder":
        proj_id = body.get("id") or body.get("path") or ""
        proj = state.find_project(proj_id)
        target = proj["path"] if proj else normalize_path(proj_id)
        if not target or not os.path.exists(target):
            handler._send_json({"error": "目录不存在"}, status=404)
            return True
        if os.name == "nt":
            desktop_name = ""
            try:
                import ctypes
                import ctypes.wintypes as wt
                u32 = ctypes.windll.user32
                k32 = ctypes.windll.kernel32
                hdt = u32.GetThreadDesktop(k32.GetCurrentThreadId())
                buf = ctypes.create_unicode_buffer(256)
                needed = wt.DWORD()
                if hdt and u32.GetUserObjectInformationW(hdt, 2, buf, 512, ctypes.byref(needed)):
                    desktop_name = buf.value or ""
            except Exception:
                desktop_name = ""

            if desktop_name and desktop_name.lower() != "default":
                handler._send_json(
                    {
                        "ok": True,
                        "opened": target,
                        "headless_desktop": True,
                        "desktop": desktop_name,
                        "hint": f"已复制路径：{target}（当前服务由 Antigravity 隔离后台启动，无法直接弹出资源管理器；双击 start.bat 启动控制台即可直接弹窗）",
                    }
                )
                return True

            norm_target = os.path.normpath(target)
            try:
                subprocess.Popen(["explorer.exe", norm_target], close_fds=True)
            except Exception:
                os.startfile(norm_target)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        handler._send_json({"ok": True, "opened": target, "headless_desktop": False})
        return True

    if path == "/api/projects/storage":
        ids = body.get("project_ids")
        if ids is None and body.get("id"):
            ids = [body["id"]]
        results = {}
        total_slim = 0
        total_bloat = 0
        targets = (
            [state.find_project(i) for i in ids]
            if ids
            else [p for p in state.index.get("projects", []) if p.get("exists") and p.get("status") != "archived"]
        )
        for p in targets:
            if not p:
                continue
            info = analyze_project_storage(p["path"], state.cfg.get("backup", {}))
            results[p["id"]] = info
            total_slim += info["slim_bytes"]
            total_bloat += info["bloat_bytes"]
        handler._send_json(
            {
                "ok": True,
                "results": results,
                "summary": {
                    "projects_analyzed": len(results),
                    "total_slim_bytes": total_slim,
                    "total_bloat_bytes": total_bloat,
                    "total_bytes": total_slim + total_bloat,
                },
            }
        )
        return True

    if path == "/api/projects/memory-bridge":
        proj_id = body.get("id") or ""
        proj = state.find_project(proj_id)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        op_id = new_op_id()
        pdir = Path(proj["path"])
        snaps = snapshot_files(
            op_id,
            [
                str(pdir / ".harness" / "MEMORY.md"),
                str(pdir / ".harness" / "project.json"),
                str(pdir / "AGENTS.md"),
                str(pdir / "GEMINI.md"),
            ],
        )
        wire = bool(body.get("wire_agent_files", True))
        res = sync_shared_memory_bridge(
            proj["path"],
            proj,
            memory_content=body.get("memory_content"),
            wire_agent_files=wire,
        )
        set_project_memory_enabled(proj["path"], proj, wire)
        record_operation(
            op_id,
            "memory_bridge",
            f"保存共享记忆并桥接：{proj.get('display_name') or proj['folder_name']}",
            {"file_snapshots": snaps},
            details="涉及 .harness/MEMORY.md、AGENTS.md、GEMINI.md",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "bridge": res, "memory_enabled": wire, "index": idx})
        return True

    if path == "/api/projects/memory-toggle":
        proj_id = body.get("id") or ""
        enabled = bool(body.get("enabled", True))
        proj = state.find_project(proj_id)
        if not proj:
            handler._send_json({"error": "项目未找到"}, status=404)
            return True
        if not proj.get("exists"):
            handler._send_json({"error": "项目本地目录不存在"}, status=400)
            return True
        op_id = new_op_id()
        pdir = Path(proj["path"])
        snaps = snapshot_files(
            op_id,
            [
                str(pdir / ".harness" / "MEMORY.md"),
                str(pdir / ".harness" / "project.json"),
                str(pdir / "AGENTS.md"),
                str(pdir / "GEMINI.md"),
            ],
        )
        res = set_project_memory_enabled(proj["path"], proj, enabled)
        record_operation(
            op_id,
            "memory_toggle",
            f"{'开启' if enabled else '关闭'}项目共享记忆：{proj.get('display_name') or proj['folder_name']}",
            {"file_snapshots": snaps},
            details=f"memory_enabled={enabled}",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "memory_enabled": enabled, "result": res, "index": idx})
        return True


    if path == "/api/projects/slim-tidy/preview":
        pids = body.get("project_ids") or []
        if not pids:
            handler._send_json({"error": "请先选择至少一个项目"}, status=400)
            return True
        proj_set = set(pids)
        targets = [p for p in state.index.get("projects", []) if p.get("id") in proj_set and p.get("exists")]
        res = preview_projects_slim_tidy(
            targets,
            clean_caches=bool(body.get("clean_caches", True)),
            clean_heavy_deps=bool(body.get("clean_heavy_deps", False)),
            tidy_root_files=bool(body.get("tidy_root_files", True)),
            remove_empty_dirs=bool(body.get("remove_empty_dirs", True)),
            ensure_gitignore=bool(body.get("ensure_gitignore", True)),
        )
        handler._send_json({"ok": True, **res})
        return True

    if path == "/api/projects/slim-tidy/execute":
        pids = body.get("project_ids") or []
        if not pids:
            handler._send_json({"error": "请先选择至少一个项目"}, status=400)
            return True
        proj_set = set(pids)
        targets = [p for p in state.index.get("projects", []) if p.get("id") in proj_set and p.get("exists")]
        delete_mode = "permanent" if str(body.get("delete_mode") or "trash").lower() == "permanent" else "trash"
        op_id = new_op_id()
        res = execute_projects_slim_tidy(
            targets,
            op_id,
            clean_caches=bool(body.get("clean_caches", True)),
            clean_heavy_deps=bool(body.get("clean_heavy_deps", False)),
            tidy_root_files=bool(body.get("tidy_root_files", True)),
            remove_empty_dirs=bool(body.get("remove_empty_dirs", True)),
            ensure_gitignore=bool(body.get("ensure_gitignore", True)),
            delete_mode=delete_mode,
        )
        sm = res["summary"]
        record_operation(
            op_id,
            "project_slim_tidy",
            f"一键瘦身与文件整理（{sm['projects_processed']} 个项目 · 清理 {sm['cleaned_count']} 项 · 整理 {sm['moved_count']} 文件）",
            res["journal_payload"],
            reversible=bool(res["reversible"]),
            details=f"释放约 {sm['reclaimed_bytes'] / (1024 * 1024):.1f} MB · 模式={delete_mode}",
        )
        idx = state.rescan()
        handler._send_json({"ok": True, "op_id": op_id, "summary": sm, "index": idx})
        return True

    if path == "/api/backup/run":
        dest = body.get("dest_path", "").strip()
        mode = body.get("mode", "zip")
        if not dest:
            handler._send_json({"error": "请填写备份目标路径"}, status=400)
            return True
        op_id = new_op_id()
        res = run_backup(
            cfg=state.cfg,
            index=state.index,
            dest_path=dest,
            mode=mode,
            project_ids=body.get("project_ids") or None,
            include_conversations=bool(body.get("include_conversations", True)),
            include_skills=bool(body.get("include_skills", True)),
            include_native_state=bool(body.get("include_native_state", False)),
        )
        if mode == "sync":
            state.cfg.setdefault("backup", {})["default_sync_dir"] = normalize_path(dest)
            save_config(state.cfg)
        record_operation(
            op_id,
            "backup_run",
            f"执行瘦身备份（{mode.upper()} · {res['projects_backed_up']} 个项目）",
            {"mode": mode, "output_path": res["output_path"]},
            reversible=(mode == "zip"),
            details=res["output_path"],
        )
        handler._send_json({"ok": True, "op_id": op_id, "result": res})
        return True

    if path == "/api/backup/restore":
        res = restore_backup(
            source_path=body.get("source_path", ""),
            target_root=body.get("target_root", ""),
            dry_run=bool(body.get("dry_run", True)),
        )
        handler._send_json({"ok": True, "result": res})
        return True


    return False
