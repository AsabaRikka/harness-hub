"""Smart slim backup, incremental sync directory, native snapshot & cross-PC restore engine."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

from .adapters import read_conversation_messages
from .analyzer import is_excluded_file
from .config import CONFIG_PATH, REGISTRY_PATH
from .handoff import format_conversation_markdown
from .paths import normalize_path, path_key, safe_folder_id
from .registry import load_registry, save_registry

RESTORE_SCRIPT_TEMPLATE = r'''#!/usr/bin/env python3
"""Standalone Harness Hub Cross-PC Restore Tool (zero third-party dependencies).

Modes:
  1) Basic slim restore (projects + readable Markdown/JSON conversations w/ Thinking + registry):
       python restore.py --target-root D:\AIProjects

  2) Native Harness Import on new PC (injects portable JSON conversations directly into Codex & Cherry Studio!):
       python restore.py --target-root D:\AIProjects --import-native codex,cherry

  3) Full Native Snapshot Restore (when backup was created with native_snapshot=True):
       python restore.py --target-root D:\AIProjects --restore-native
"""

import argparse
import json
import os
import shutil
import sqlite3
import sys
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path


def norm_path(p: str) -> str:
    if not p:
        return ""
    s = str(p).strip()
    if s.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        s = urllib.parse.unquote(parsed.path or "")
        if len(s) >= 3 and s[0] == "/" and s[2] == ":":
            s = s[1:]
    if s.startswith("\\\\?\\"):
        s = s[4:]
    s = os.path.normpath(s)
    if os.name == "nt" and len(s) >= 2 and s[1] == ":":
        s = s[0].upper() + s[1:]
    return s


def pkey(p: str) -> str:
    n = norm_path(p)
    return n.lower() if os.name == "nt" else n


def to_file_uri(p: str) -> str:
    s = norm_path(p).replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        return f"file:///{s[0].lower()}%3A{urllib.parse.quote(s[2:], safe='/')}"
    return "file://" + urllib.parse.quote(s, safe="/")


def remap_path(raw: str, mapping: dict) -> str | None:
    if not raw:
        return None
    is_uri = raw.strip().lower().startswith("file://")
    is_ext = raw.strip().startswith("\\\\?\\")
    cur = norm_path(raw)
    ck = pkey(cur)
    for old_k, new_p in mapping.items():
        if ck == old_k:
            out = new_p
        elif ck.startswith(old_k.rstrip("\\/") + ("\\" if os.name == "nt" else "/")):
            rel = os.path.relpath(cur, old_k)
            out = norm_path(os.path.join(new_p, rel))
        else:
            continue
        if is_uri:
            return to_file_uri(out)
        if is_ext and os.name == "nt":
            return "\\\\?\\" + out
        return out
    return None


def import_portable_to_codex(structured_files: list[Path], path_map: dict, dry_run: bool) -> int:
    home = Path.home()
    db_path = home / ".codex" / "state_5.sqlite"
    sessions_dir = home / ".codex" / "sessions"
    if not db_path.exists():
        print("  [SKIP] Codex state_5.sqlite not found on this PC (install/launch Codex once first).")
        return 0
    if dry_run:
        print(f"  [DRY-RUN] Would natively import {len(structured_files)} conversations into Codex")
        return len(structured_files)

    shutil.copy2(db_path, db_path.with_suffix(".sqlite.pre-restore.bak"))
    con = sqlite3.connect(str(db_path), timeout=8.0)
    cols = {c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()}
    imported = 0
    now_dt = datetime.now(timezone.utc)
    day_dir = sessions_dir / now_dt.strftime("%Y") / now_dt.strftime("%m") / now_dt.strftime("%d")
    day_dir.mkdir(parents=True, exist_ok=True)

    try:
        con.execute("BEGIN IMMEDIATE")
        for sf in structured_files:
            obj = json.loads(sf.read_text(encoding="utf-8"))
            conv = obj.get("conversation", {})
            msgs = obj.get("messages", [])
            if not msgs:
                continue
            orig_cwd = conv.get("workspace_path") or ""
            cwd = remap_path(orig_cwd, path_map) or norm_path(orig_cwd) or str(home)
            tid = str(uuid.uuid4())
            stamp = now_dt.strftime("%Y-%m-%dT%H-%M-%S")
            rfile = day_dir / f"rollout-{stamp}-{tid}.jsonl"

            lines = []
            ordinal = 0
            base_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")
            lines.append(json.dumps({"timestamp": base_iso, "ordinal": ordinal, "type": "session_meta", "payload": {"id": tid, "cwd": cwd, "originator": "Harness Hub Restore"}}, ensure_ascii=False))
            ordinal += 1
            first_user = ""
            for m in msgs:
                role = m.get("role", "user")
                text = (m.get("text") or "").strip()
                thinking = (m.get("thinking") or "").strip()
                ts_iso = m.get("timestamp") or base_iso
                if role == "user":
                    if not first_user and text:
                        first_user = text
                    lines.append(json.dumps({"timestamp": ts_iso, "ordinal": ordinal, "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}, ensure_ascii=False))
                    ordinal += 1
                else:
                    if thinking:
                        lines.append(json.dumps({"timestamp": ts_iso, "ordinal": ordinal, "type": "response_item", "payload": {"type": "reasoning", "summary": [{"type": "summary_text", "text": thinking}]}}, ensure_ascii=False))
                        ordinal += 1
                    lines.append(json.dumps({"timestamp": ts_iso, "ordinal": ordinal, "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}}, ensure_ascii=False))
                    ordinal += 1
            rfile.write_text("\n".join(lines) + "\n", encoding="utf-8")

            now_s = int(time.time())
            now_ms = now_s * 1000
            title = f"[{conv.get('harness_label', 'Import')}] {conv.get('title', '未命名')}"[:120]
            ext_cwd = ("\\\\?\\" + cwd) if (os.name == "nt" and len(cwd) >= 2 and cwd[1] == ":") else cwd
            ext_rp = ("\\\\?\\" + str(rfile)) if (os.name == "nt" and len(str(rfile)) >= 2 and str(rfile)[1] == ":") else str(rfile)
            row = {
                "id": tid, "rollout_path": ext_rp, "created_at": now_s, "updated_at": now_s,
                "source": "vscode", "model_provider": "custom", "cwd": ext_cwd,
                "title": first_user[:400] or title, "sandbox_policy": '{"type":"disabled"}',
                "approval_mode": "never", "tokens_used": 0, "has_user_event": 1, "archived": 0,
                "cli_version": "0.167.0", "first_user_message": first_user[:1000] or title,
                "memory_mode": "enabled", "created_at_ms": now_ms, "updated_at_ms": now_ms,
                "thread_source": "user", "preview": first_user[:300] or title,
                "recency_at": now_s, "recency_at_ms": now_ms, "history_mode": "legacy",
                "name": title, "is_pinned": 0, "originator": "Harness Hub Restore",
            }
            icols = [k for k in row if k in cols]
            con.execute(f"INSERT INTO threads ({','.join(icols)}) VALUES ({','.join('?' for _ in icols)})", [row[k] for k in icols])
            imported += 1
        con.commit()
    finally:
        con.close()
    print(f"  [CODEX] Natively imported {imported} conversations (with Thinking).")
    return imported


def import_portable_to_cherry(structured_files: list[Path], path_map: dict, dry_run: bool) -> int:
    appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    db_path = appdata / "CherryStudio" / "Data" / "cherrystudio.sqlite"
    if not db_path.exists():
        print("  [SKIP] Cherry Studio cherrystudio.sqlite not found on this PC.")
        return 0
    if dry_run:
        print(f"  [DRY-RUN] Would natively import {len(structured_files)} conversations into Cherry Studio")
        return len(structured_files)

    shutil.copy2(db_path, db_path.with_suffix(".sqlite.pre-restore.bak"))
    con = sqlite3.connect(str(db_path), timeout=8.0)
    imported = 0
    try:
        con.execute("BEGIN IMMEDIATE")
        agent_row = con.execute("SELECT id FROM agent LIMIT 1").fetchone()
        agent_id = agent_row[0] if agent_row else None
        asst_row = con.execute("SELECT id FROM assistant WHERE deleted_at IS NULL LIMIT 1").fetchone()
        asst_id = asst_row[0] if asst_row else None

        ws_cache = {pkey(r[1]): r[0] for r in con.execute("SELECT id, path FROM agent_workspace").fetchall()}

        for sf in structured_files:
            obj = json.loads(sf.read_text(encoding="utf-8"))
            conv = obj.get("conversation", {})
            msgs = obj.get("messages", [])
            if not msgs:
                continue
            now_ms = int(time.time() * 1000) + imported * 100
            title = f"[{conv.get('harness_label', 'Import')}] {conv.get('title', '未命名')}"[:120]
            orig_cwd = conv.get("workspace_path") or ""
            cwd = remap_path(orig_cwd, path_map) or norm_path(orig_cwd)

            if cwd:
                wk = pkey(cwd)
                ws_id = ws_cache.get(wk)
                if not ws_id:
                    ws_id = str(uuid.uuid4())
                    con.execute("INSERT INTO agent_workspace (id, name, path, type, order_key, created_at, updated_at) VALUES (?, ?, ?, 'user', ?, ?, ?)", (ws_id, Path(cwd).name or cwd, cwd, f"z{now_ms}", now_ms, now_ms))
                    ws_cache[wk] = ws_id
                sid = str(uuid.uuid4())
                root_id = str(uuid.uuid4())
                con.execute("INSERT INTO agent_session (id, type, agent_id, name, is_name_manually_edited, description, workspace_id, is_task_reuse_target, trace_id, active_node_id, order_key, last_activity_at, created_at, updated_at) VALUES (?, 'conversation', ?, ?, 1, 'Harness Hub Restore', ?, 0, ?, NULL, ?, ?, ?, ?)", (sid, agent_id, title, ws_id, uuid.uuid4().hex, f"a{now_ms}", now_ms, now_ms, now_ms))
                con.execute("INSERT INTO agent_session_message (id, session_id, role, parent_id, data, searchable_text, status, created_at, updated_at) VALUES (?, ?, 'root', NULL, '{\"parts\":[]}', '', 'success', ?, ?)", (root_id, sid, now_ms, now_ms))
                pid = root_id
                for idx, m in enumerate(msgs):
                    role = "user" if m.get("role") == "user" else "assistant"
                    parts = []
                    if m.get("thinking") and role == "assistant":
                        parts.append({"type": "reasoning", "text": m["thinking"]})
                    if m.get("text"):
                        parts.append({"type": "text", "text": m["text"]})
                    if not parts:
                        continue
                    mid = str(uuid.uuid4())
                    con.execute("INSERT INTO agent_session_message (id, session_id, role, parent_id, data, searchable_text, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'success', ?, ?)", (mid, sid, role, pid, json.dumps({"parts": parts}, ensure_ascii=False), m.get("text", ""), now_ms + idx + 1, now_ms + idx + 1))
                    pid = mid
                con.execute("UPDATE agent_session SET active_node_id = ? WHERE id = ?", (pid, sid))
            else:
                tid = str(uuid.uuid4())
                root_id = str(uuid.uuid4())
                con.execute("INSERT INTO topic (id, name, is_name_manually_edited, assistant_id, active_node_id, trace_id, order_key, last_activity_at, created_at, updated_at) VALUES (?, ?, 1, ?, NULL, ?, ?, ?, ?, ?)", (tid, title, asst_id, uuid.uuid4().hex, f"a{now_ms}", now_ms, now_ms, now_ms))
                con.execute("INSERT INTO message (id, parent_id, topic_id, role, data, searchable_text, status, siblings_group_id, created_at, updated_at) VALUES (?, NULL, ?, 'root', '{\"parts\":[]}', '', 'success', 0, ?, ?)", (root_id, tid, now_ms, now_ms))
                pid = root_id
                for idx, m in enumerate(msgs):
                    role = "user" if m.get("role") == "user" else "assistant"
                    parts = []
                    if m.get("thinking") and role == "assistant":
                        parts.append({"type": "reasoning", "text": m["thinking"]})
                    if m.get("text"):
                        parts.append({"type": "text", "text": m["text"]})
                    if not parts:
                        continue
                    mid = str(uuid.uuid4())
                    con.execute("INSERT INTO message (id, parent_id, topic_id, role, data, searchable_text, status, siblings_group_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'success', 0, ?, ?)", (mid, pid, tid, role, json.dumps({"parts": parts}, ensure_ascii=False), m.get("text", ""), now_ms + idx + 1, now_ms + idx + 1))
                    pid = mid
                con.execute("UPDATE topic SET active_node_id = ? WHERE id = ?", (pid, tid))
            imported += 1
        con.commit()
    finally:
        con.close()
    print(f"  [CHERRY STUDIO] Natively imported {imported} conversations (with Thinking).")
    return imported


def restore_native_snapshots(bundle_dir: Path, path_map: dict, dry_run: bool) -> None:
    ns_dir = bundle_dir / "native_state"
    if not ns_dir.exists():
        print("  [NOTE] This backup does not contain full native_state snapshots. Use --import-native codex,cherry instead.")
        return

    home = Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))

    # 1. Codex native snapshot + path remapping
    cx_src = ns_dir / "codex"
    if cx_src.exists():
        cx_dst = home / ".codex"
        print(f"  [NATIVE CODEX] Restoring to {cx_dst} with path remapping")
        if not dry_run:
            cx_dst.mkdir(parents=True, exist_ok=True)
            if (cx_src / "sessions").exists():
                shutil.copytree(cx_src / "sessions", cx_dst / "sessions", dirs_exist_ok=True)
            if (cx_src / "state_5.sqlite").exists():
                dst_db = cx_dst / "state_5.sqlite"
                if dst_db.exists():
                    shutil.copy2(dst_db, dst_db.with_suffix(".sqlite.pre-restore.bak"))
                shutil.copy2(cx_src / "state_5.sqlite", dst_db)
                con = sqlite3.connect(str(dst_db), timeout=8.0)
                con.execute("BEGIN IMMEDIATE")
                for tid, cwd, rp in con.execute("SELECT id, cwd, rollout_path FROM threads").fetchall():
                    new_cwd = remap_path(cwd or "", path_map)
                    new_rp = rp
                    if rp and "\\.codex\\sessions\\" in rp.lower():
                        idx = rp.lower().index("\\.codex\\sessions\\")
                        rel_s = rp[idx + len("\\.codex\\"):]
                        cand = str(cx_dst / rel_s)
                        new_rp = ("\\\\?\\" + cand) if os.name == "nt" else cand
                    if new_cwd or new_rp != rp:
                        con.execute("UPDATE threads SET cwd = ?, rollout_path = ? WHERE id = ?", (new_cwd or cwd, new_rp, tid))
                for pid, pos, p in con.execute("SELECT project_id, position, path FROM project_roots").fetchall():
                    np = remap_path(p or "", path_map)
                    if np:
                        con.execute("UPDATE project_roots SET path = ? WHERE project_id = ? AND position = ?", (np, pid, pos))
                con.commit()
                con.close()

    # 2. Cherry Studio native snapshot + path remapping
    cs_src = ns_dir / "cherry_studio" / "cherrystudio.sqlite"
    if cs_src.exists():
        cs_dst = appdata / "CherryStudio" / "Data" / "cherrystudio.sqlite"
        print(f"  [NATIVE CHERRY] Restoring to {cs_dst} with workspace path remapping")
        if not dry_run:
            cs_dst.parent.mkdir(parents=True, exist_ok=True)
            if cs_dst.exists():
                shutil.copy2(cs_dst, cs_dst.with_suffix(".sqlite.pre-restore.bak"))
            shutil.copy2(cs_src, cs_dst)
            con = sqlite3.connect(str(cs_dst), timeout=8.0)
            con.execute("BEGIN IMMEDIATE")
            for wid, p in con.execute("SELECT id, path FROM agent_workspace").fetchall():
                np = remap_path(p or "", path_map)
                if np:
                    con.execute("UPDATE agent_workspace SET path = ? WHERE id = ?", (np, wid))
            con.commit()
            con.close()

    # 3. Antigravity native snapshot
    ag_src = ns_dir / "antigravity"
    if ag_src.exists():
        ag_dst = home / ".gemini" / "antigravity"
        print(f"  [NATIVE ANTIGRAVITY] Restoring to {ag_dst}")
        if not dry_run:
            ag_dst.mkdir(parents=True, exist_ok=True)
            for sub in ("conversations", "brain"):
                if (ag_src / sub).exists():
                    shutil.copytree(ag_src / sub, ag_dst / sub, dirs_exist_ok=True)
            if (ag_src / "conversation_summaries.db").exists():
                dst_db = ag_dst / "conversation_summaries.db"
                if dst_db.exists():
                    shutil.copy2(dst_db, dst_db.with_suffix(".db.pre-restore.bak"))
                shutil.copy2(ag_src / "conversation_summaries.db", dst_db)
                con = sqlite3.connect(str(dst_db), timeout=8.0)
                con.execute("BEGIN IMMEDIATE")
                for cid, uris in con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall():
                    if not uris:
                        continue
                    try:
                        arr = json.loads(uris)
                        new_arr = [remap_path(u, path_map) or u for u in arr]
                        con.execute("UPDATE conversation_summaries SET workspace_uris = ? WHERE conversation_id = ?", (json.dumps(new_arr, ensure_ascii=False), cid))
                    except Exception:
                        pass
                con.commit()
                con.close()


def main():
    parser = argparse.ArgumentParser(description="Restore Harness Hub backup on a new PC.")
    parser.add_argument("--target-root", required=True, help="Target directory for restored projects")
    parser.add_argument("--import-native", default="", help="Comma-separated harnesses to natively inject portable conversations into: codex,cherry")
    parser.add_argument("--restore-native", action="store_true", help="Restore full native harness DB snapshots (if included in bundle)")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing files")
    args = parser.parse_args()

    bundle_dir = Path(__file__).resolve().parent
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.exists():
        print("Error: manifest.json not found", file=sys.stderr)
        sys.exit(1)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target_root = Path(args.target_root).resolve()
    print(f"Bundle: {manifest.get('created_at')} | Projects: {len(manifest.get('projects', []))} | Conversations: {manifest.get('conversations_exported', 0)}")

    old_reg_path = bundle_dir / "hub_data" / "registry.json"
    old_reg = json.loads(old_reg_path.read_text(encoding="utf-8")) if old_reg_path.exists() else {"projects": {}}
    new_registry = {"version": 1, "projects": {}, "conversation_links": {}}
    path_map = {}

    for item in manifest.get("projects", []):
        src_dir = bundle_dir / item["bundle_rel_dir"]
        dest_dir = target_root / (item.get("root_group") or "projects") / (item.get("folder_name") or Path(item["bundle_rel_dir"]).name)
        old_pk = item.get("path_key") or pkey(item.get("path", ""))
        if old_pk:
            path_map[old_pk] = norm_path(str(dest_dir))
        print(f"  [PROJECT] {item.get('display_name') or item.get('folder_name')} -> {dest_dir}")
        if not args.dry_run and src_dir.exists():
            dest_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src_dir, dest_dir, dirs_exist_ok=True)
        meta = old_reg.get("projects", {}).get(old_pk, {}) or {
            "display_name": item.get("display_name", ""),
            "category": item.get("category", "未分类"),
            "collection": item.get("collection", ""),
            "tags": item.get("tags", []),
            "summary": item.get("summary", ""),
            "status": item.get("status", "active"),
        }
        new_registry["projects"][pkey(str(dest_dir))] = meta

    if (bundle_dir / "conversations").exists():
        c_dest = target_root / "_harness_conversations_archive"
        print(f"  [CONVERSATIONS] -> {c_dest}")
        if not args.dry_run:
            shutil.copytree(bundle_dir / "conversations", c_dest, dirs_exist_ok=True)

    if (bundle_dir / "skills").exists():
        s_dest = target_root / "_harness_skills_backup"
        print(f"  [SKILLS] -> {s_dest}")
        if not args.dry_run:
            shutil.copytree(bundle_dir / "skills", s_dest, dirs_exist_ok=True)

    if not args.dry_run:
        target_root.mkdir(parents=True, exist_ok=True)
        (target_root / "_harness_hub_restored_registry.json").write_text(json.dumps(new_registry, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.restore_native:
        restore_native_snapshots(bundle_dir, path_map, args.dry_run)

    if args.import_native:
        targets = {x.strip().lower() for x in args.import_native.split(",") if x.strip()}
        structured_dir = bundle_dir / "conversations" / "structured"
        sfiles = sorted(structured_dir.glob("*.json")) if structured_dir.exists() else []
        if "codex" in targets:
            import_portable_to_codex(sfiles, path_map, args.dry_run)
        if "cherry" in targets or "cherry_studio" in targets:
            import_portable_to_cherry(sfiles, path_map, args.dry_run)

    print("\nDone!")


if __name__ == "__main__":
    main()
'''


def _safe_filename(text: str, max_len: int = 48) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:max_len] or "untitled"


def _iter_slim_files(folder_path: str, backup_cfg: dict[str, Any]):
    norm_p = normalize_path(folder_path)
    exclude_dirs_lower = {d.lower() for d in backup_cfg.get("exclude_dirs", [])}
    exclude_exts_lower = {e.lower() for e in backup_cfg.get("exclude_exts", [])}
    max_file_bytes = int(backup_cfg.get("max_file_mb", 15)) * 1024 * 1024

    stack = [norm_p]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() in exclude_dirs_lower:
                                continue
                            stack.append(entry.path)
                        else:
                            sz = entry.stat(follow_symlinks=False).st_size
                            rel = os.path.relpath(entry.path, norm_p)
                            excluded, _ = is_excluded_file(
                                rel, sz, exclude_dirs_lower, exclude_exts_lower, max_file_bytes
                            )
                            if not excluded:
                                yield entry.path, Path(rel).as_posix(), sz
                    except OSError:
                        continue
        except OSError:
            continue


def _collect_skills_files(cfg: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    skill_sources = [
        ("antigravity_skills", cfg.get("harnesses", {}).get("antigravity", {}).get("skills_dir", "")),
        ("agents_skills", cfg.get("harnesses", {}).get("codex", {}).get("skills_dir", "")),
    ]
    exclude_dirs_lower = {"node_modules", ".venv", "__pycache__", ".git"}
    for label, sdir in skill_sources:
        if not sdir or not os.path.isdir(sdir):
            continue
        for root, dirs, files in os.walk(sdir):
            dirs[:] = [d for d in dirs if d.lower() not in exclude_dirs_lower]
            for f in files:
                fp = os.path.join(root, f)
                try:
                    if os.path.getsize(fp) > 10 * 1024 * 1024:
                        continue
                except OSError:
                    continue
                rel = Path(os.path.relpath(fp, sdir)).as_posix()
                out.append((fp, f"skills/{label}/{rel}"))
    return out


def _collect_native_snapshot_files(
    cfg: dict[str, Any], selected_convs: list[dict[str, Any]], include_cherry_db: bool = False
) -> list[tuple[str, str]]:
    """Collect native DB/session files for full native PC migration (skipping browser caches/huge temp media)."""
    out: list[tuple[str, str]] = []
    harnesses = cfg.get("harnesses", {})

    # 1. Codex state_5.sqlite + matching rollout files
    cx = harnesses.get("codex", {})
    cx_db = cx.get("state_db", "")
    cx_sessions = cx.get("sessions_dir", "")
    if cx_db and os.path.exists(cx_db):
        out.append((cx_db, "native_state/codex/state_5.sqlite"))
    if cx_sessions and os.path.isdir(cx_sessions):
        for c in selected_convs:
            if c.get("harness") == "codex":
                sp = c.get("source_path", "")
                if sp and os.path.exists(sp):
                    try:
                        rel = Path(os.path.relpath(sp, cx_sessions)).as_posix()
                        if not rel.startswith(".."):
                            out.append((sp, f"native_state/codex/sessions/{rel}"))
                    except ValueError:
                        pass

    # 2. Antigravity summaries DB + matching conversations/*.pb + slim brain/<id>
    ag = harnesses.get("antigravity", {})
    ag_db = ag.get("summaries_db", "")
    ag_dir = ag.get("data_dir", "")
    ag_brain = ag.get("brain_dir", "")
    if ag_db and os.path.exists(ag_db):
        out.append((ag_db, "native_state/antigravity/conversation_summaries.db"))
    for c in selected_convs:
        if c.get("harness") != "antigravity":
            continue
        cid = c.get("native_id", "")
        if not cid:
            continue
        pb = os.path.join(ag_dir, "conversations", f"{cid}.pb")
        if os.path.exists(pb):
            out.append((pb, f"native_state/antigravity/conversations/{cid}.pb"))
        bdir = os.path.join(ag_brain, cid)
        if os.path.isdir(bdir):
            for root, dirs, files in os.walk(bdir):
                dirs[:] = [d for d in dirs if d.lower() not in ("browser_sandbox", "recordings", "cache")]
                for f in files:
                    fp = os.path.join(root, f)
                    try:
                        if os.path.getsize(fp) > 15 * 1024 * 1024:
                            continue
                    except OSError:
                        continue
                    rel = Path(os.path.relpath(fp, ag_brain)).as_posix()
                    out.append((fp, f"native_state/antigravity/brain/{rel}"))

    # 3. Cherry Studio DB (optional because it can be ~1.2GB)
    if include_cherry_db:
        cs_db = harnesses.get("cherry_studio", {}).get("main_db", "")
        if cs_db and os.path.exists(cs_db):
            out.append((cs_db, "native_state/cherry_studio/cherrystudio.sqlite"))

    return out


def run_backup(
    cfg: dict[str, Any],
    index: dict[str, Any],
    dest_path: str,
    mode: str = "zip",
    project_ids: list[str] | None = None,
    include_conversations: bool = True,
    include_skills: bool = True,
    include_native_state: bool = False,
) -> dict[str, Any]:
    """Create a slim portable ZIP archive or incrementally mirror to a sync directory."""
    backup_cfg = cfg.get("backup", {})
    all_projects = index.get("projects", [])
    if project_ids:
        id_set = set(project_ids)
        selected_projects = [p for p in all_projects if p["id"] in id_set or p["path_key"] in id_set]
    else:
        selected_projects = [p for p in all_projects if p.get("exists") and p.get("status") != "archived"]

    selected_keys = {p["path_key"] for p in selected_projects}
    all_convs = index.get("conversations", [])
    selected_convs = [c for c in all_convs if c.get("project_key") in selected_keys] if project_ids else list(all_convs)

    t0 = time.time()
    files_written = 0
    files_skipped_unchanged = 0
    bytes_written = 0
    convs_exported = 0
    native_files_count = 0
    manifest_projects: list[dict[str, Any]] = []
    conv_index_rows: list[dict[str, Any]] = []

    norm_dest = normalize_path(dest_path)
    if not norm_dest:
        raise ValueError("目标路径不能为空")

    native_pairs = _collect_native_snapshot_files(cfg, selected_convs) if include_native_state else []

    if mode == "zip":
        dest_p = Path(norm_dest)
        if dest_p.is_dir() or dest_p.suffix.lower() != ".zip":
            dest_p.mkdir(parents=True, exist_ok=True)
            dest_p = dest_p / f"harness-hub-backup-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        else:
            dest_p.parent.mkdir(parents=True, exist_ok=True)

        with zipfile.ZipFile(dest_p, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for p in selected_projects:
                if not p.get("exists"):
                    continue
                bundle_rel = f"projects/{_safe_filename(p['root_group'])}/{_safe_filename(p['folder_name'])}"
                p_files = 0
                p_bytes = 0
                for abs_fp, rel_posix, sz in _iter_slim_files(p["path"], backup_cfg):
                    try:
                        zf.write(abs_fp, f"{bundle_rel}/{rel_posix}")
                        files_written += 1
                        p_files += 1
                        bytes_written += sz
                        p_bytes += sz
                    except OSError:
                        continue
                manifest_projects.append(
                    {
                        "id": p["id"],
                        "path": p["path"],
                        "path_key": p["path_key"],
                        "folder_name": p["folder_name"],
                        "root_group": p["root_group"],
                        "display_name": p.get("display_name", ""),
                        "category": p.get("category", "未分类"),
                        "collection": p.get("collection", ""),
                        "tags": p.get("tags", []),
                        "summary": p.get("summary", ""),
                        "status": p.get("status", "active"),
                        "bundle_rel_dir": bundle_rel,
                        "files": p_files,
                        "bytes": p_bytes,
                    }
                )

            if include_conversations:
                for c in selected_convs:
                    msgs = read_conversation_messages(cfg, c["uid"], max_messages=300)
                    if not msgs:
                        continue
                    md = format_conversation_markdown(c, msgs)
                    date_tag = (c.get("updated_at") or "unknown")[:10]
                    group_dir = _safe_filename(c.get("project_label") or "standalone", 36)
                    stem = f"{date_tag}_{c['harness']}_{_safe_filename(c['title'], 36)}_{safe_folder_id(c['uid'])[-6:]}"
                    md_arc = f"conversations/markdown/{group_dir}/{stem}.md"
                    json_arc = f"conversations/structured/{stem}.json"
                    md_bytes = md.encode("utf-8")
                    json_bytes = json.dumps({"conversation": c, "messages": msgs}, ensure_ascii=False).encode("utf-8")
                    zf.writestr(md_arc, md_bytes)
                    zf.writestr(json_arc, json_bytes)
                    convs_exported += 1
                    bytes_written += len(md_bytes) + len(json_bytes)
                    conv_index_rows.append(
                        {
                            "uid": c["uid"],
                            "harness": c["harness"],
                            "title": c["title"],
                            "project_label": c.get("project_label", ""),
                            "workspace_path": c.get("workspace_path", ""),
                            "updated_at": c.get("updated_at", ""),
                            "message_count": len(msgs),
                            "has_thinking": any(bool(m.get("thinking")) for m in msgs),
                            "markdown_file": md_arc,
                            "json_file": json_arc,
                        }
                    )
                zf.writestr("conversations/index.json", json.dumps(conv_index_rows, ensure_ascii=False, indent=2).encode("utf-8"))

            skills_count = 0
            if include_skills:
                for abs_fp, arc in _collect_skills_files(cfg):
                    try:
                        zf.write(abs_fp, arc)
                        skills_count += 1
                    except OSError:
                        continue

            for abs_fp, arc in native_pairs:
                try:
                    zf.write(abs_fp, arc)
                    native_files_count += 1
                except OSError:
                    continue

            if REGISTRY_PATH.exists():
                zf.write(REGISTRY_PATH, "hub_data/registry.json")
            if CONFIG_PATH.exists():
                zf.write(CONFIG_PATH, "hub_data/config.json")

            manifest = {
                "version": 2,
                "mode": "zip",
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "projects": manifest_projects,
                "conversations_exported": convs_exported,
                "skills_files": skills_count,
                "native_snapshot_included": include_native_state,
                "native_files_count": native_files_count,
                "source_bytes": bytes_written,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
            zf.writestr("restore.py", RESTORE_SCRIPT_TEMPLATE.encode("utf-8"))

        final_zip_bytes = dest_p.stat().st_size if dest_p.exists() else 0
        return {
            "mode": "zip",
            "output_path": str(dest_p),
            "projects_backed_up": len(manifest_projects),
            "files_written": files_written,
            "conversations_exported": convs_exported,
            "native_files_count": native_files_count,
            "source_bytes": bytes_written,
            "archive_bytes": final_zip_bytes,
            "elapsed_sec": round(time.time() - t0, 2),
        }

    elif mode == "sync":
        dest_root = Path(norm_dest)
        dest_root.mkdir(parents=True, exist_ok=True)

        for p in selected_projects:
            if not p.get("exists"):
                continue
            bundle_rel = f"projects/{_safe_filename(p['root_group'])}/{_safe_filename(p['folder_name'])}"
            p_files = 0
            p_bytes = 0
            for abs_fp, rel_posix, sz in _iter_slim_files(p["path"], backup_cfg):
                dst_fp = dest_root / bundle_rel / rel_posix
                try:
                    src_st = os.stat(abs_fp)
                    if dst_fp.exists():
                        dst_st = dst_fp.stat()
                        if dst_st.st_size == src_st.st_size and abs(dst_st.st_mtime - src_st.st_mtime) < 2.0:
                            files_skipped_unchanged += 1
                            p_files += 1
                            p_bytes += sz
                            continue
                    dst_fp.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(abs_fp, dst_fp)
                    files_written += 1
                    p_files += 1
                    bytes_written += sz
                    p_bytes += sz
                except OSError:
                    continue
            manifest_projects.append(
                {
                    "id": p["id"],
                    "path": p["path"],
                    "path_key": p["path_key"],
                    "folder_name": p["folder_name"],
                    "root_group": p["root_group"],
                    "display_name": p.get("display_name", ""),
                    "category": p.get("category", "未分类"),
                    "collection": p.get("collection", ""),
                    "tags": p.get("tags", []),
                    "summary": p.get("summary", ""),
                    "status": p.get("status", "active"),
                    "bundle_rel_dir": bundle_rel,
                    "files": p_files,
                    "bytes": p_bytes,
                }
            )

        if include_conversations:
            for c in selected_convs:
                msgs = read_conversation_messages(cfg, c["uid"], max_messages=300)
                if not msgs:
                    continue
                md = format_conversation_markdown(c, msgs)
                date_tag = (c.get("updated_at") or "unknown")[:10]
                group_dir = _safe_filename(c.get("project_label") or "standalone", 36)
                stem = f"{date_tag}_{c['harness']}_{_safe_filename(c['title'], 36)}_{safe_folder_id(c['uid'])[-6:]}"
                md_arc = f"conversations/markdown/{group_dir}/{stem}.md"
                json_arc = f"conversations/structured/{stem}.json"
                for arc, content_bytes in (
                    (md_arc, md.encode("utf-8")),
                    (json_arc, json.dumps({"conversation": c, "messages": msgs}, ensure_ascii=False).encode("utf-8")),
                ):
                    dst_fp = dest_root / arc
                    dst_fp.parent.mkdir(parents=True, exist_ok=True)
                    if not (dst_fp.exists() and dst_fp.stat().st_size == len(content_bytes)):
                        dst_fp.write_bytes(content_bytes)
                        bytes_written += len(content_bytes)
                convs_exported += 1
                conv_index_rows.append(
                    {
                        "uid": c["uid"],
                        "harness": c["harness"],
                        "title": c["title"],
                        "project_label": c.get("project_label", ""),
                        "workspace_path": c.get("workspace_path", ""),
                        "updated_at": c.get("updated_at", ""),
                        "message_count": len(msgs),
                        "has_thinking": any(bool(m.get("thinking")) for m in msgs),
                        "markdown_file": md_arc,
                        "json_file": json_arc,
                    }
                )
            idx_fp = dest_root / "conversations" / "index.json"
            idx_fp.parent.mkdir(parents=True, exist_ok=True)
            idx_fp.write_text(json.dumps(conv_index_rows, ensure_ascii=False, indent=2), encoding="utf-8")

        skills_count = 0
        if include_skills:
            for abs_fp, arc in _collect_skills_files(cfg):
                dst_fp = dest_root / arc
                try:
                    src_st = os.stat(abs_fp)
                    if dst_fp.exists() and dst_fp.stat().st_size == src_st.st_size and abs(dst_fp.stat().st_mtime - src_st.st_mtime) < 2.0:
                        skills_count += 1
                        continue
                    dst_fp.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(abs_fp, dst_fp)
                    skills_count += 1
                except OSError:
                    continue

        for abs_fp, arc in native_pairs:
            dst_fp = dest_root / arc
            try:
                src_st = os.stat(abs_fp)
                if dst_fp.exists() and dst_fp.stat().st_size == src_st.st_size and abs(dst_fp.stat().st_mtime - src_st.st_mtime) < 2.0:
                    native_files_count += 1
                    continue
                dst_fp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(abs_fp, dst_fp)
                native_files_count += 1
                bytes_written += src_st.st_size
            except OSError:
                continue

        hub_data = dest_root / "hub_data"
        hub_data.mkdir(parents=True, exist_ok=True)
        if REGISTRY_PATH.exists():
            shutil.copy2(REGISTRY_PATH, hub_data / "registry.json")
        if CONFIG_PATH.exists():
            shutil.copy2(CONFIG_PATH, hub_data / "config.json")

        manifest = {
            "version": 2,
            "mode": "sync",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "projects": manifest_projects,
            "conversations_exported": convs_exported,
            "skills_files": skills_count,
            "native_snapshot_included": include_native_state,
            "native_files_count": native_files_count,
        }
        (dest_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (dest_root / "restore.py").write_text(RESTORE_SCRIPT_TEMPLATE, encoding="utf-8")

        return {
            "mode": "sync",
            "output_path": str(dest_root),
            "projects_backed_up": len(manifest_projects),
            "files_written": files_written,
            "files_skipped_unchanged": files_skipped_unchanged,
            "conversations_exported": convs_exported,
            "native_files_count": native_files_count,
            "bytes_written": bytes_written,
            "elapsed_sec": round(time.time() - t0, 2),
        }

    raise ValueError(f"不支持的备份模式: {mode}")


def restore_backup(source_path: str, target_root: str, dry_run: bool = False) -> dict[str, Any]:
    src = Path(normalize_path(source_path))
    dest = Path(normalize_path(target_root))
    if not src.exists():
        raise ValueError(f"备份源不存在: {source_path}")

    import tempfile

    tmp_ctx = None
    try:
        if src.is_file() and src.suffix.lower() == ".zip":
            tmp_ctx = tempfile.TemporaryDirectory(prefix="harness_restore_")
            with zipfile.ZipFile(src, "r") as zf:
                zf.extractall(tmp_ctx.name)
            bundle_dir = Path(tmp_ctx.name)
        else:
            bundle_dir = src

        manifest_file = bundle_dir / "manifest.json"
        if not manifest_file.exists():
            raise ValueError("无效的备份包：缺少 manifest.json")
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))

        old_reg_path = bundle_dir / "hub_data" / "registry.json"
        old_reg = json.loads(old_reg_path.read_text(encoding="utf-8")) if old_reg_path.exists() else {"projects": {}}
        cur_reg = load_registry()

        restored_projects: list[dict[str, str]] = []
        for item in manifest.get("projects", []):
            src_proj = bundle_dir / item["bundle_rel_dir"]
            dest_proj = dest / (item.get("root_group") or "projects") / (item.get("folder_name") or item["id"])
            restored_projects.append(
                {
                    "display_name": item.get("display_name") or item.get("folder_name", ""),
                    "from": item.get("path", ""),
                    "to": str(dest_proj),
                }
            )
            if not dry_run and src_proj.exists():
                dest_proj.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src_proj, dest_proj, dirs_exist_ok=True)
                meta = old_reg.get("projects", {}).get(item.get("path_key", ""), {}) or {
                    "display_name": item.get("display_name", ""),
                    "category": item.get("category", "未分类"),
                    "collection": item.get("collection", ""),
                    "tags": item.get("tags", []),
                    "summary": item.get("summary", ""),
                    "status": item.get("status", "active"),
                }
                cur_reg["projects"][path_key(str(dest_proj))] = meta

        conv_src = bundle_dir / "conversations"
        conv_dest = dest / "_harness_conversations_archive"
        if not dry_run and conv_src.exists():
            shutil.copytree(conv_src, conv_dest, dirs_exist_ok=True)

        if not dry_run:
            save_registry(cur_reg)

        return {
            "dry_run": dry_run,
            "target_root": str(dest),
            "projects_restored": len(restored_projects),
            "conversations_archive": str(conv_dest) if conv_src.exists() else "",
            "details": restored_projects,
        }
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
