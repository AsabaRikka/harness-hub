"""Universal Transaction Journal & Surgical Rollback Engine for Harness Hub.

Every mutating operation in Harness Hub records a structured journal entry with
before-state snapshots or exact created primary keys so it can be cleanly rolled
back with 1 click (Web UI) or 1 command (CLI), without clobbering subsequent work.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .config import CONFIG_PATH, DATA_DIR, REGISTRY_PATH
from .native_sync import backup_sqlite_before_write
from .paths import normalize_path

JOURNAL_DIR = DATA_DIR / "journal"
JOURNAL_FILE = JOURNAL_DIR / "operations.json"
SNAPSHOTS_DIR = JOURNAL_DIR / "snapshots"
TRASH_DIR = DATA_DIR / "rollback_trash"
MAX_JOURNAL_ENTRIES = 200


def _ensure_dirs() -> None:
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    TRASH_DIR.mkdir(parents=True, exist_ok=True)


def load_journal() -> list[dict[str, Any]]:
    _ensure_dirs()
    if not JOURNAL_FILE.exists():
        return []
    try:
        data = json.loads(JOURNAL_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_journal(entries: list[dict[str, Any]]) -> None:
    _ensure_dirs()
    JOURNAL_FILE.write_text(
        json.dumps(entries[:MAX_JOURNAL_ENTRIES], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def new_op_id() -> str:
    return f"op_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"


def snapshot_files(op_id: str, file_paths: list[str]) -> list[dict[str, Any]]:
    """Snapshot a list of files before modification so they can be restored byte-for-byte."""
    _ensure_dirs()
    op_dir = SNAPSHOTS_DIR / op_id
    op_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for idx, raw in enumerate(file_paths):
        p = Path(normalize_path(raw))
        if p.exists() and p.is_file():
            snap_name = f"f{idx}_{p.name}"
            snap_path = op_dir / snap_name
            shutil.copy2(p, snap_path)
            records.append(
                {
                    "path": str(p),
                    "existed": True,
                    "snapshot": str(snap_path),
                }
            )
        else:
            records.append(
                {
                    "path": str(p),
                    "existed": False,
                    "snapshot": "",
                }
            )
    return records


def _restore_file_snapshots(records: list[dict[str, Any]]) -> list[str]:
    notes: list[str] = []
    for rec in records:
        target = Path(rec["path"])
        if rec.get("existed"):
            snap = Path(rec.get("snapshot", ""))
            if snap.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(snap, target)
                notes.append(f"已恢复文件: {target.name}")
        else:
            if target.exists() and target.is_file():
                try:
                    target.unlink()
                    notes.append(f"已移除新建文件: {target.name}")
                except OSError:
                    pass
    return notes


def record_operation(
    op_id: str,
    op_type: str,
    label: str,
    payload: dict[str, Any],
    reversible: bool = True,
    details: str = "",
) -> dict[str, Any]:
    entries = load_journal()
    entry = {
        "id": op_id,
        "type": op_type,
        "label": label,
        "details": details,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "status": "applied",
        "rolled_back_at": "",
        "reversible": reversible,
        "payload": payload,
    }
    entries.insert(0, entry)
    save_journal(entries)
    return entry


def _rmtree_readonly(path: Path) -> None:
    import stat

    def _onexc(func, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            func(p)
        except Exception:
            pass

    shutil.rmtree(str(path), onexc=_onexc)


def _move_to_trash(path_str: str, op_id: str) -> str:
    p = Path(normalize_path(path_str))
    if not p.exists():
        return ""
    _ensure_dirs()
    dst = TRASH_DIR / f"{op_id}_{p.name}"
    if dst.exists():
        dst = TRASH_DIR / f"{op_id}_{uuid.uuid4().hex[:4]}_{p.name}"
    try:
        os.rename(str(p), str(dst))
    except OSError:
        if p.is_dir():
            shutil.copytree(str(p), str(dst), dirs_exist_ok=True)
            _rmtree_readonly(p)
        else:
            shutil.copy2(str(p), str(dst))
            try:
                p.unlink()
            except PermissionError:
                import stat
                os.chmod(str(p), stat.S_IWRITE | stat.S_IREAD)
                p.unlink()
    return str(dst)


def _rollback_native_sync_item(cfg: dict[str, Any], item: dict[str, Any], op_id: str) -> str:
    target = item.get("target")
    native_id = item.get("native_id", "")

    if target == "codex":
        db_path = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
        if db_path and os.path.exists(db_path) and native_id:
            backup_sqlite_before_write(db_path, tag="rollback")
            con = sqlite3.connect(db_path, timeout=8.0)
            try:
                con.execute("BEGIN IMMEDIATE")
                con.execute("DELETE FROM threads WHERE id = ?", (native_id,))
                created_pid = item.get("created_project_id")
                if created_pid:
                    cnt = con.execute("SELECT COUNT(*) FROM threads WHERE project_id = ?", (created_pid,)).fetchone()[0]
                    if cnt == 0:
                        con.execute("DELETE FROM project_roots WHERE project_id = ?", (created_pid,))
                        con.execute("DELETE FROM projects WHERE id = ?", (created_pid,))
                con.commit()
            except Exception:
                con.rollback()
                raise
            finally:
                con.close()
        rp = item.get("rollout_path", "")
        if rp and os.path.exists(rp):
            _move_to_trash(rp, op_id)
        return f"已从 Codex 删除同步会话 {native_id[:8]} 并移走 rollout 文件"

    if target == "cherry_studio":
        db_path = cfg.get("harnesses", {}).get("cherry_studio", {}).get("main_db", "")
        if db_path and os.path.exists(db_path) and native_id:
            backup_sqlite_before_write(db_path, tag="rollback")
            con = sqlite3.connect(db_path, timeout=8.0)
            try:
                con.execute("PRAGMA foreign_keys = OFF")
                con.execute("BEGIN IMMEDIATE")
                if item.get("mode") == "chat_topic":
                    con.execute("UPDATE topic SET active_node_id = NULL WHERE id = ?", (native_id,))
                    con.execute("DELETE FROM message WHERE topic_id = ?", (native_id,))
                    con.execute("DELETE FROM topic WHERE id = ?", (native_id,))
                else:
                    con.execute("UPDATE agent_session SET active_node_id = NULL WHERE id = ?", (native_id,))
                    con.execute("DELETE FROM agent_session_message WHERE session_id = ?", (native_id,))
                    con.execute("DELETE FROM agent_session WHERE id = ?", (native_id,))
                    created_wid = item.get("created_workspace_id")
                    if created_wid:
                        cnt = con.execute("SELECT COUNT(*) FROM agent_session WHERE workspace_id = ?", (created_wid,)).fetchone()[0]
                        if cnt == 0:
                            con.execute("DELETE FROM agent_workspace WHERE id = ?", (created_wid,))
                con.commit()
            except Exception:
                con.rollback()
                raise
            finally:
                con.close()
        return f"已从 Cherry Studio 删除同步会话 {native_id[:8]}"

    if target == "antigravity":
        notes = []
        af = item.get("archive_file", "")
        if af and os.path.exists(af):
            _move_to_trash(af, op_id)
            notes.append("已移走 .harness/history 归档文件")
        cdb = item.get("conv_db_path", "")
        if cdb and os.path.exists(cdb):
            _move_to_trash(cdb, op_id)
            notes.append("已移走 Antigravity 会话库")
        ann = item.get("ann_path", "")
        if ann and os.path.exists(ann):
            _move_to_trash(ann, op_id)
        if native_id:
            brain_dir = cfg.get("harnesses", {}).get("antigravity", {}).get("brain_dir", "")
            if brain_dir:
                bpath = os.path.join(brain_dir, native_id)
                if os.path.isdir(bpath):
                    _move_to_trash(bpath, op_id)
            sdb = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
            if sdb and os.path.exists(sdb):
                try:
                    scon = sqlite3.connect(sdb, timeout=8.0)
                    scon.execute("BEGIN IMMEDIATE")
                    scon.execute("DELETE FROM conversation_summaries WHERE conversation_id = ?", (native_id,))
                    try:
                        scon.execute("DELETE FROM conversations_fts WHERE conversation_id = ?", (native_id,))
                    except Exception:
                        pass
                    scon.commit()
                    scon.close()
                    notes.append(f"已从 Antigravity 索引移除 {native_id[:8]}")
                except Exception:
                    pass
            try:
                from .native_ops.protobuf_utils import (
                    _ag_summaries_proto_path,
                    _pb_contains_ascii,
                    _pb_decode_fields,
                    _pb_encode_fields,
                )
                pb_path = _ag_summaries_proto_path(cfg)
                if pb_path.is_file():
                    raw = pb_path.read_bytes()
                    if _pb_contains_ascii(raw, native_id):
                        fields = _pb_decode_fields(raw)
                        kept = [
                            (fn, wt, val)
                            for fn, wt, val in fields
                            if not (wt == 2 and _pb_contains_ascii(val, native_id))
                        ]
                        if len(kept) != len(fields):
                            pb_path.write_bytes(_pb_encode_fields(kept))
            except Exception:
                pass
            addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")
            csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
            if addr and csrf:
                try:
                    req = urllib.request.Request(
                        f"http://{addr}/product.v1.ConversationService/DeleteConversation",
                        data=json.dumps({"conversationId": native_id}).encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "Connect-Protocol-Version": "1",
                            "x-antigravity-csrf-token": csrf,
                        },
                        method="POST",
                    )
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open(req, timeout=4):
                        notes.append("已通知 Antigravity 删除原生会话")
                except Exception:
                    pass
        return "；".join(notes) or "已回滚 Antigravity 同步"

    return "无变更"


def rollback_operation(cfg: dict[str, Any], op_id: str) -> dict[str, Any]:
    """Execute deterministic surgical rollback for a recorded journal operation."""
    entries = load_journal()
    target_entry = next((e for e in entries if e["id"] == op_id), None)
    if not target_entry:
        raise ValueError(f"未找到操作记录: {op_id}")
    if target_entry.get("status") == "rolled_back":
        raise ValueError("该操作已经回滚过了")
    if not target_entry.get("reversible", True):
        raise ValueError("该操作为只读或不可自动回滚记录")

    op_type = target_entry["type"]
    payload = target_entry.get("payload") or {}
    notes: list[str] = []

    # 0. Native 3-harness lossless ops rollback (rename_project, rename_conv, move_conv, relocate_deep, merge_projects, lifecycle)
    if op_type in (
        "project_rename_native",
        "conversation_rename_native",
        "conversation_move_native",
        "relocate_deep",
        "projects_merge",
        "project_lifecycle",
        "conversation_lifecycle",
    ):
        from .native_ops import rollback_native_ops_payload
        notes.extend(rollback_native_ops_payload(cfg, payload, op_id))
        target_entry["status"] = "rolled_back"
        target_entry["rolled_back_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        target_entry["rollback_notes"] = notes
        save_journal(entries)
        return {
            "op_id": op_id,
            "type": op_type,
            "label": target_entry["label"],
            "notes": notes,
        }

    # 1. File snapshots (registry.json, config.json, .harness/*, AGENTS.md, GEMINI.md)
    if payload.get("file_snapshots"):
        notes.extend(_restore_file_snapshots(payload["file_snapshots"]))

    # 2. Project creation rollback (safe move to rollback_trash)
    if op_type == "project_create" and payload.get("created_dir"):
        trashed = _move_to_trash(payload["created_dir"], op_id)
        if trashed:
            notes.append(f"新建目录已安全移入回收区: {trashed}")

    # 3. Native cross-harness sync rollback (surgical DB row delete)
    if op_type in ("native_sync", "batch_native_sync"):
        items = payload.get("synced_items") or []
        for item in reversed(items):
            notes.append(_rollback_native_sync_item(cfg, item, op_id))

    # 4. Relocation / batch relocation rollback (inverse move + inverse DB path remap)
    if op_type in ("relocate", "batch_relocate"):
        from .relocate import execute_relocate

        moves = payload.get("moves") or []
        for mv in reversed(moves):
            old_p = mv["old_path"]
            new_p = mv["new_path"]
            moved_on_disk = bool(mv.get("move_files", True))
            execute_relocate(cfg, new_p, old_p, move_files=moved_on_disk)
            notes.append(f"路径已还原: {Path(new_p).name} → {old_p}")
        # Re-restore registry/config snapshots if present so metadata matches pre-move exactly
        if payload.get("file_snapshots"):
            _restore_file_snapshots(payload["file_snapshots"])

    # 5. Backup ZIP rollback
    if op_type == "backup_run" and payload.get("mode") == "zip" and payload.get("output_path"):
        trashed = _move_to_trash(payload["output_path"], op_id)
        if trashed:
            notes.append(f"备份压缩包已移入回收区: {trashed}")

    # 5b. Project in-place slim & tidy rollback
    if op_type == "project_slim_tidy":
        from .project_tidy import rollback_slim_tidy_payload

        notes.extend(rollback_slim_tidy_payload(payload))

    # 5c. Unified asset hub (Skills consolidate / install) rollback
    if op_type in ("unified_skills_consolidate", "unified_skill_install"):
        from .unified_assets import rollback_unified_skills_payload

        notes.extend(rollback_unified_skills_payload(payload))

    # 6. Git operations rollback
    if op_type.startswith("git_"):
        from .git_manager import _run_git

        repo = payload.get("repo_path", "")
        if op_type == "git_init" and repo:
            git_dir = os.path.join(repo, ".git")
            if os.path.isdir(git_dir):
                trashed = _move_to_trash(git_dir, op_id)
                notes.append(f"已撤销 Git 初始化（.git 已移入回收区: {trashed}）")

        elif op_type == "git_commit" and repo:
            prev_head = payload.get("prev_head", "")
            if prev_head:
                _run_git(repo, ["reset", "--soft", prev_head], check=True)
                notes.append(f"已撤销提交（soft reset 到 {prev_head[:7]}，所有工作区文件完整保留）")
            else:
                _run_git(repo, ["update-ref", "-d", "HEAD"], check=True)
                notes.append("已撤销首次提交（工作区文件完整保留）")

        elif op_type == "git_batch_commit":
            for item in reversed(payload.get("commits") or []):
                r = item["repo_path"]
                ph = item.get("prev_head", "")
                if ph:
                    _run_git(r, ["reset", "--soft", ph], check=True)
                else:
                    _run_git(r, ["update-ref", "-d", "HEAD"], check=True)
                notes.append(f"已撤销 {Path(r).name} 的提交")

        elif op_type == "git_branch" and repo:
            prev_b = payload.get("prev_branch", "")
            created_b = payload.get("branch", "") if payload.get("created") else ""
            if prev_b and prev_b != "HEAD (detached)":
                _run_git(repo, ["checkout", prev_b], check=True)
                notes.append(f"已切回原分支 {prev_b}")
            if created_b:
                _run_git(repo, ["branch", "-D", created_b])
                notes.append(f"已移除新建分支 {created_b}")

        elif op_type == "git_remote" and repo:
            rname = payload.get("remote_name", "origin")
            prev_url = payload.get("prev_url", "")
            if prev_url:
                _run_git(repo, ["remote", "set-url", rname, prev_url], check=True)
                notes.append(f"已恢复 {rname} 为 {prev_url}")
            else:
                _run_git(repo, ["remote", "remove", rname])
                notes.append(f"已移除远程仓库 {rname}")

        elif op_type == "git_discard" and repo:
            sh = payload.get("stash_hash", "")
            if sh:
                _run_git(repo, ["stash", "apply", sh], check=True)
                notes.append("已从安全暂存区恢复被清空的工作区修改")

        elif op_type in ("git_restore", "git_pull") and repo:
            prev_head = payload.get("prev_head", "")
            if prev_head:
                _run_git(repo, ["reset", "--hard", prev_head], check=True)
                notes.append(f"已恢复到原提交 {prev_head[:7]}")
            sh = payload.get("stash_hash", "")
            if sh:
                _run_git(repo, ["stash", "apply", sh])
                notes.append("已恢复回退前自动保存的未提交修改")

    target_entry["status"] = "rolled_back"
    target_entry["rolled_back_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    target_entry["rollback_notes"] = notes
    save_journal(entries)

    return {
        "op_id": op_id,
        "type": op_type,
        "label": target_entry["label"],
        "notes": notes,
    }


def list_journal_public(limit: int = 80) -> list[dict[str, Any]]:
    entries = load_journal()[:limit]
    return [
        {
            "id": e["id"],
            "type": e["type"],
            "label": e["label"],
            "details": e.get("details", ""),
            "created_at": e.get("created_at", ""),
            "status": e.get("status", "applied"),
            "rolled_back_at": e.get("rolled_back_at", ""),
            "reversible": bool(e.get("reversible", True)),
            "rollback_notes": e.get("rollback_notes", []),
        }
        for e in entries
    ]
