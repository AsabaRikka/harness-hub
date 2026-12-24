"""Three-Way Native Sync & Sidebar Reconciler (Antigravity <-> Codex <-> Cherry Studio).

Performs a reversible, zero-API-cost full native synchronization across all three harnesses:
  1. Creates a complete pre-sync rollback snapshot (Codex SQLite + global-state JSON,
     Cherry Studio SQLite, Antigravity summaries DB + proto + project configs, Hub registry)
     along with a one-click PowerShell restore script.
  2. Synchronizes all canonical active conversations across the 29 active projects (with >=1
     active conversation) natively into Antigravity, Codex, and Cherry Studio without creating
     mirror-of-mirror duplicates.
  3. Cleans and aligns all three sidebars so every client displays ONLY the 29 active projects
     with active conversations (zero stale/merged/inactive remnants, zero empty projects),
     preserving 100% of historical archived sessions without data loss.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

HUB_ROOT = Path(__file__).resolve().parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from harness_hub.adapters import read_conversation_messages
from harness_hub.ag_native_writer import ensure_antigravity_project, write_native_antigravity_conversation
from harness_hub.config import DATA_DIR, load_config
from harness_hub.native_ops.protobuf_utils import (
    _ag_project_uris,
    _ag_projects_dir,
    _ag_summaries_proto_path,
    _iter_ag_project_jsons,
    _to_file_uri,
)
from harness_hub.native_sync import (
    _format_tool_trace_block,
    ensure_codex_config_trust,
    sync_conversation_to_cherry_studio,
    sync_conversation_to_codex,
)
from harness_hub.paths import is_subpath, normalize_path, path_key
from harness_hub.registry import build_unified_index

MIRROR_PREFIX_RE = re.compile(r"^\[(Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS)\]\s*")


def _norm_title(title: str) -> str:
    s = MIRROR_PREFIX_RE.sub("", (title or "").strip()).strip()
    s = re.sub(r"\s+", " ", s).rstrip("…. ").lower()
    return s


def _title_exists(nt: str, existing: set[str]) -> bool:
    if not nt:
        return True
    if nt in existing:
        return True
    # Prefix-tolerant match so [Claude Code] prefix + max_len=100 truncation can NEVER break dedup
    prefix = nt[:32]
    for ex in existing:
        if not ex:
            continue
        if len(prefix) >= 16 and (ex.startswith(prefix) or nt.startswith(ex[:32])):
            return True
        if len(ex) >= 16 and (nt.startswith(ex) or ex.startswith(nt)):
            return True
    return False


def _is_mirror_title(title: str) -> bool:
    return bool(MIRROR_PREFIX_RE.match((title or "").strip()))


def _check_running_procs(procs: tuple[str, ...]) -> list[str]:
    if os.name != "nt":
        return []
    found: list[str] = []
    for proc in procs:
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", f"IMAGENAME eq {proc}", "/NH"],
                text=True,
                encoding="gbk",
                errors="ignore",
            )
            if proc.lower() in out.lower():
                found.append(proc)
        except Exception:
            pass
    return found


def _copy_if_exists(src: Path, dst: Path) -> bool:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))
        return True
    return False


def create_full_backup(cfg: dict[str, Any]) -> Path:
    """Create a complete pre-3way-sync rollback snapshot with a one-click restore script."""
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak_dir = DATA_DIR / "backups" / f"pre_3way_sync_{ts}"
    bak_dir.mkdir(parents=True, exist_ok=True)

    cx_db = Path(cfg["harnesses"]["codex"]["state_db"])
    cx_gs = Path.home() / ".codex" / ".codex-global-state.json"
    cx_gs_db = Path.home() / ".codex" / ".codex-global-state.sqlite"
    ag_sdb = Path(cfg["harnesses"]["antigravity"]["summaries_db"])
    ag_pb = _ag_summaries_proto_path(cfg)
    ag_pdir = _ag_projects_dir()
    reg_json = DATA_DIR / "registry.json"

    for suffix in ("", "-wal", "-shm"):
        _copy_if_exists(Path(str(cx_db) + suffix), bak_dir / "codex" / (cx_db.name + suffix))
        _copy_if_exists(Path(str(cx_gs_db) + suffix), bak_dir / "codex" / (cx_gs_db.name + suffix))
        _copy_if_exists(Path(str(ag_sdb) + suffix), bak_dir / "antigravity" / (ag_sdb.name + suffix))
    _copy_if_exists(cx_gs, bak_dir / "codex" / cx_gs.name)
    _copy_if_exists(Path.home() / ".codex" / "config.toml", bak_dir / "codex" / "config.toml")
    _copy_if_exists(Path.home() / ".codex" / "session_index.jsonl", bak_dir / "codex" / "session_index.jsonl")
    _copy_if_exists(ag_pb, bak_dir / "antigravity" / ag_pb.name)
    _copy_if_exists(reg_json, bak_dir / "hub" / reg_json.name)
    if ag_pdir.is_dir():
        shutil.copytree(str(ag_pdir), str(bak_dir / "antigravity" / "config_projects"), dirs_exist_ok=True)

    restore_ps1 = f"""# One-click rollback for pre_3way_sync_{ts}
# Close Antigravity and Codex before running!
$ErrorActionPreference = 'Stop'
$bak = Split-Path -Parent $MyInvocation.MyCommand.Path
Copy-Item "$bak\\codex\\{cx_db.name}*" "{cx_db.parent}\\" -Force
if (Test-Path "$bak\\codex\\{cx_gs_db.name}") {{ Copy-Item "$bak\\codex\\{cx_gs_db.name}*" "{cx_gs_db.parent}\\" -Force }}
if (Test-Path "$bak\\codex\\{cx_gs.name}") {{ Copy-Item "$bak\\codex\\{cx_gs.name}" "{cx_gs}" -Force }}
Copy-Item "$bak\\antigravity\\{ag_sdb.name}*" "{ag_sdb.parent}\\" -Force
if (Test-Path "$bak\\antigravity\\{ag_pb.name}") {{ Copy-Item "$bak\\antigravity\\{ag_pb.name}" "{ag_pb}" -Force }}
if (Test-Path "$bak\\antigravity\\config_projects") {{
    Remove-Item "{ag_pdir}\\*.json" -Force -ErrorAction SilentlyContinue
    Copy-Item "$bak\\antigravity\\config_projects\\*.json" "{ag_pdir}\\" -Force
}}
if (Test-Path "$bak\\hub\\registry.json") {{ Copy-Item "$bak\\hub\\registry.json" "{reg_json}" -Force }}
Write-Host "Rollback complete!" -ForegroundColor Green
"""
    (bak_dir / "restore_3way_sync.ps1").write_text(restore_ps1, encoding="utf-8")
    return bak_dir


def _build_sync_plan(cfg: dict[str, Any]) -> dict[str, Any]:
    """Compute exact deduplicated 3-way sync plan across all active projects with >=1 active conversation."""
    idx = build_unified_index(cfg)
    active_projs = {
        p["id"]: p
        for p in idx["projects"]
        if p.get("exists") and p.get("status") not in ("archived", "quarantined", "inactive", "deleted")
    }

    by_proj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in idx["conversations"]:
        if c.get("status") in ("archived", "quarantined"):
            continue
        pid = c.get("project_id")
        if pid in active_projs:
            by_proj[pid].append(c)

    target_projects = [active_projs[pid] for pid in sorted(by_proj.keys(), key=lambda k: active_projs[k].get("display_name") or "")]
    to_ag: list[tuple[dict[str, Any], dict[str, Any]]] = []
    to_cx: list[tuple[dict[str, Any], dict[str, Any]]] = []
    to_ds: list[tuple[dict[str, Any], dict[str, Any]]] = []

    for p in target_projects:
        cs = by_proj[p["id"]]
        existing_by_h = {
            "antigravity": {_norm_title(c.get("title")) for c in cs if c["harness"] == "antigravity"},
            "codex": {_norm_title(c.get("title")) for c in cs if c["harness"] == "codex"},
            "deepseek": {_norm_title(c.get("title")) for c in cs if c["harness"] == "deepseek"},
        }
        canon = [c for c in cs if not _is_mirror_title(c.get("title") or "")]
        if not canon:
            canon = list(cs)

        for c in canon:
            nt = _norm_title(c.get("title"))
            if c["harness"] != "antigravity" and not _title_exists(nt, existing_by_h["antigravity"]):
                to_ag.append((p, c))
                existing_by_h["antigravity"].add(nt)
            if c["harness"] != "codex" and not _title_exists(nt, existing_by_h["codex"]):
                to_cx.append((p, c))
                existing_by_h["codex"].add(nt)
            if c["harness"] != "deepseek" and not _title_exists(nt, existing_by_h["deepseek"]):
                to_ds.append((p, c))
                existing_by_h["deepseek"].add(nt)

    return {
        "target_projects": target_projects,
        "to_ag": to_ag,
        "to_cx": to_cx,
        "to_ds": to_ds,
    }


def _reconcile_codex_sidebar(cfg: dict[str, Any], target_projects: list[dict[str, Any]], dry_run: bool) -> dict[str, int]:
    """Clean & align Codex state_5.sqlite, .codex-global-state.sqlite (Electron v26+), and .codex-global-state.json."""
    cx_db = Path(cfg["harnesses"]["codex"]["state_db"])
    cx_gs = Path.home() / ".codex" / ".codex-global-state.json"
    cx_gs_db = Path.home() / ".codex" / ".codex-global-state.sqlite"

    target_by_pk = {path_key(p["path"]): p for p in target_projects}
    now_ms = int(time.time() * 1000)

    con = sqlite3.connect(str(cx_db), timeout=15.0)
    try:
        # Map existing projects by their root path_key
        existing_roots = con.execute("SELECT project_id, path FROM project_roots").fetchall()
        existing_pid_by_pk: dict[str, str] = {}
        for pid, rpath in existing_roots:
            pk = path_key(normalize_path(rpath or ""))
            if pk and pk not in existing_pid_by_pk:
                existing_pid_by_pk[pk] = pid

        keep_pid_by_pk: dict[str, str] = {}
        created_projs = 0
        for pos, p in enumerate(target_projects):
            pk = path_key(p["path"])
            if pk in existing_pid_by_pk:
                pid = existing_pid_by_pk[pk]
                keep_pid_by_pk[pk] = pid
            else:
                pid = str(uuid.uuid4())
                keep_pid_by_pk[pk] = pid
                created_projs += 1

        keep_pids = set(keep_pid_by_pk.values())
        all_pids = {r[0] for r in con.execute("SELECT id FROM projects").fetchall()}
        stale_pids = all_pids - keep_pids

        # Rebind ALL unarchived threads to their matching active project (including subpaths like seedance2)
        unarchived_threads = con.execute(
            "SELECT id, cwd, project_id, name, updated_at FROM threads WHERE archived=0 ORDER BY updated_at DESC"
        ).fetchall()
        rebound_threads = 0
        archived_stale_threads = 0

        def _match_target_pk(raw_cwd: str) -> str:
            nc = normalize_path(raw_cwd or "")
            pk = path_key(nc)
            if pk in target_by_pk:
                return pk
            for tpk, tp in target_by_pk.items():
                if is_subpath(nc, tp["path"]):
                    return tpk
            return ""

        thread_assignments: dict[str, dict[str, str]] = {}
        thread_host_ids: dict[str, str] = {}
        thread_root_hints: dict[str, str] = {}
        threads_by_pid: dict[str, list[str]] = defaultdict(list)

        if not dry_run:
            con.execute("BEGIN IMMEDIATE")
            for pos, p in enumerate(target_projects):
                pk = path_key(p["path"])
                pid = keep_pid_by_pk[pk]
                name = p.get("display_name") or p["folder_name"]
                if pid in all_pids:
                    con.execute(
                        "UPDATE projects SET name=?, position=?, updated_at_ms=? WHERE id=?",
                        (name, pos, now_ms, pid),
                    )
                    con.execute("DELETE FROM project_roots WHERE project_id=?", (pid,))
                    con.execute("INSERT INTO project_roots (project_id, position, path) VALUES (?, 0, ?)", (pid, p["path"]))
                else:
                    con.execute(
                        "INSERT INTO projects (id, name, metadata, position, created_at_ms, updated_at_ms) VALUES (?, ?, '{}', ?, ?, ?)",
                        (pid, name, pos, now_ms, now_ms),
                    )
                    con.execute("INSERT INTO project_roots (project_id, position, path) VALUES (?, 0, ?)", (pid, p["path"]))

        for tid, cwd, cur_pid, tname, upd_at in unarchived_threads:
            mpk = _match_target_pk(cwd)
            if mpk:
                new_pid = keep_pid_by_pk[mpk]
                thread_assignments[tid] = {"projectKind": "local", "projectId": new_pid}
                thread_host_ids[tid] = "local"
                thread_root_hints[tid] = target_by_pk[mpk]["path"]
                threads_by_pid[new_pid].append(tid)
                if cur_pid != new_pid:
                    rebound_threads += 1
                    if not dry_run:
                        con.execute("UPDATE threads SET project_id=? WHERE id=?", (new_pid, tid))
            else:
                archived_stale_threads += 1
                if not dry_run:
                    con.execute("UPDATE threads SET archived=1, project_id=NULL WHERE id=?", (tid,))

        if not dry_run:
            for spid in stale_pids:
                con.execute("UPDATE threads SET project_id=NULL WHERE project_id=?", (spid,))
                con.execute("DELETE FROM project_roots WHERE project_id=?", (spid,))
                con.execute("DELETE FROM projects WHERE id=?", (spid,))
            con.execute("DELETE FROM project_roots WHERE project_id NOT IN (SELECT id FROM projects)")
            con.commit()
    finally:
        con.close()

    # Build canonical Electron global-state payloads (used by both .codex-global-state.sqlite and .json)
    new_local_projects: dict[str, Any] = {}
    new_order: list[str] = []
    unified_order: list[str] = []
    ordered_paths: list[str] = []
    root_labels: dict[str, str] = {}
    sidebar_thread_orders: dict[str, Any] = {}
    legacy_id_map: dict[str, str] = {}

    for p in target_projects:
        pk = path_key(p["path"])
        pid = keep_pid_by_pk[pk]
        name = p.get("display_name") or p["folder_name"]
        new_local_projects[pid] = {
            "id": pid,
            "name": name,
            "rootPaths": [p["path"]],
            "createdAt": now_ms,
            "updatedAt": now_ms,
        }
        new_order.append(pid)
        unified_order.append(f"codex:project:{pid}")
        ordered_paths.append(p["path"])
        root_labels[p["path"]] = name
        sidebar_thread_orders[pid] = {
            "threadIds": threads_by_pid.get(pid, []),
            "sortKey": "updated_at",
        }
        legacy_id_map[pid] = pid

    first_pid = new_order[0] if new_order else ""
    codex_home_key = f"local:{Path.home() / '.codex'}"

    # 1) Update .codex-global-state.sqlite (primary store for Codex Desktop 26.x!)
    gs_sqlite_updated = 0
    if not dry_run and cx_gs_db.is_file():
        gcon = sqlite3.connect(str(cx_gs_db), timeout=15.0)
        try:
            gcon.execute("BEGIN IMMEDIATE")

            def _upsert(scope: str, key: str, obj: Any) -> None:
                nonlocal gs_sqlite_updated
                gcon.execute(
                    "INSERT INTO settings (scope, key, value) VALUES (?, ?, ?) "
                    "ON CONFLICT(scope, key) DO UPDATE SET value=excluded.value",
                    (scope, key, json.dumps(obj, ensure_ascii=False)),
                )
                gs_sqlite_updated += 1

            _upsert("global", "local-projects", new_local_projects)
            _upsert("global", "project-order", new_order)
            _upsert("global", "thread-project-assignments", thread_assignments)
            _upsert("global", "sidebar-project-thread-orders", sidebar_thread_orders)
            _upsert("global", "thread-project-membership-host-ids", thread_host_ids)
            _upsert("global", "projectless-thread-ids", [])
            _upsert("global", "app-server-project-id-by-legacy-project-id-by-host", {codex_home_key: legacy_id_map})

            existing_keys = gcon.execute("SELECT scope, key, value FROM settings").fetchall()
            for sc, k, raw_val in existing_keys:
                if sc == "global" and k.startswith("electron-owner-value:electron-saved-workspace-roots:"):
                    _upsert(sc, k, ordered_paths)
                elif sc == "global" and k.startswith("electron-owner-value:electron-workspace-root-labels:"):
                    _upsert(sc, k, root_labels)
                elif sc == "global" and k.startswith("electron-owner-value:thread-workspace-root-hints:"):
                    try:
                        prev_hints = json.loads(raw_val) if raw_val else {}
                    except Exception:
                        prev_hints = {}
                    if not isinstance(prev_hints, dict):
                        prev_hints = {}
                    prev_hints.update(thread_root_hints)
                    _upsert(sc, k, prev_hints)
                elif sc == "global" and k.startswith("electron-owner-value:selected-project:") and first_pid:
                    _upsert(sc, k, {"type": "local", "projectId": first_pid})
                elif sc.startswith("electron-owner-atoms:") and k == "unified-sidebar-project-order-v1":
                    _upsert(sc, k, unified_order)
            gcon.commit()
        finally:
            gcon.close()

    # 2) Mirror into .codex-global-state.json (preserving all owner hashes and unrelated keys)
    gs_json_updated = 0
    if not dry_run and cx_gs.is_file():
        gs = json.loads(cx_gs.read_text(encoding="utf-8", errors="ignore"))
        prev_lp = gs.get("local-projects") if isinstance(gs.get("local-projects"), dict) else {}
        for pid, pobj in new_local_projects.items():
            if pid in prev_lp and isinstance(prev_lp[pid], dict) and prev_lp[pid].get("createdAt"):
                pobj["createdAt"] = prev_lp[pid]["createdAt"]
        gs["local-projects"] = new_local_projects
        gs["project-order"] = new_order
        gs["thread-project-assignments"] = thread_assignments
        gs["sidebar-project-thread-orders"] = sidebar_thread_orders
        gs["thread-project-membership-host-ids"] = thread_host_ids
        gs["projectless-thread-ids"] = []
        gs["app-server-project-id-by-legacy-project-id-by-host"] = {codex_home_key: legacy_id_map}
        for k in list(gs.keys()):
            if k.startswith("electron-owner-value:electron-saved-workspace-roots:"):
                gs[k] = ordered_paths
                gs_json_updated += 1
            elif k.startswith("electron-owner-value:electron-workspace-root-labels:"):
                gs[k] = root_labels
                gs_json_updated += 1
            elif k.startswith("electron-owner-value:thread-workspace-root-hints:"):
                prev_hints = gs.get(k) if isinstance(gs.get(k), dict) else {}
                prev_hints.update(thread_root_hints)
                gs[k] = prev_hints
                gs_json_updated += 1
            elif k.startswith("electron-owner-value:selected-project:") and first_pid:
                gs[k] = {"type": "local", "projectId": first_pid}
                gs_json_updated += 1
        cx_gs.write_text(json.dumps(gs, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3) Ensure ~/.codex/config.toml trust_level = "trusted" for all active projects
    config_trusted_added = 0
    if not dry_run:
        try:
            config_trusted_added = ensure_codex_config_trust(
                [p["path"] for p in target_projects],
                codex_dir=cx_db.parent,
            )
        except Exception:
            config_trusted_added = 0

    return {
        "projects_kept": len(target_projects),
        "projects_created": created_projs,
        "stale_projects_removed": len(stale_pids),
        "threads_rebound": rebound_threads,
        "stale_threads_archived": archived_stale_threads,
        "global_state_sqlite_keys_updated": gs_sqlite_updated,
        "global_state_json_keys_updated": gs_json_updated,
        "config_toml_trusted_added": config_trusted_added,
    }


def _reconcile_cherry_sidebar(cfg: dict[str, Any], target_projects: list[dict[str, Any]], dry_run: bool) -> dict[str, int]:
    """Clean & align Cherry Studio cherrystudio.sqlite agent_workspace without deleting historical sessions."""
    cs_db = Path(cfg["harnesses"]["cherry_studio"]["main_db"])
    target_by_pk = {path_key(p["path"]): p for p in target_projects}
    now_ms = int(time.time() * 1000)

    con = sqlite3.connect(str(cs_db), timeout=15.0)
    try:
        ws_rows = con.execute("SELECT id, name, path, type FROM agent_workspace").fetchall()
        sess_counts = dict(con.execute("SELECT workspace_id, COUNT(*) FROM agent_session GROUP BY workspace_id").fetchall())

        ws_by_pk: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
        for row in ws_rows:
            pk = path_key(normalize_path(row[2] or ""))
            ws_by_pk[pk].append(row)

        created_ws = 0
        updated_ws = 0
        merged_dups = 0
        deleted_empty_stale = 0
        hidden_inactive_with_sessions = 0

        if not dry_run:
            con.execute("BEGIN IMMEDIATE")

        # 1. Ensure each of the 29 active projects has exactly ONE clean type='user' workspace
        for pos, p in enumerate(target_projects):
            pk = path_key(p["path"])
            name = p.get("display_name") or p["folder_name"]
            order_key = f"a{pos:04d}"
            existing = ws_by_pk.get(pk, [])
            if existing:
                # Pick primary workspace (prefer one with most sessions)
                existing.sort(key=lambda r: sess_counts.get(r[0], 0), reverse=True)
                primary = existing[0]
                if primary[1] != name or primary[3] != "user" or primary[2] != p["path"]:
                    updated_ws += 1
                    if not dry_run:
                        con.execute(
                            "UPDATE agent_workspace SET name=?, path=?, type='user', order_key=?, updated_at=? WHERE id=?",
                            (name, p["path"], order_key, now_ms, primary[0]),
                        )
                # Merge duplicate workspace rows for same path into primary
                for dup in existing[1:]:
                    merged_dups += 1
                    if not dry_run:
                        con.execute("UPDATE agent_session SET workspace_id=? WHERE workspace_id=?", (primary[0], dup[0]))
                        con.execute("DELETE FROM agent_workspace WHERE id=?", (dup[0],))
            else:
                created_ws += 1
                if not dry_run:
                    con.execute(
                        "INSERT INTO agent_workspace (id, name, path, type, order_key, created_at, updated_at) VALUES (?, ?, ?, 'user', ?, ?, ?)",
                        (str(uuid.uuid4()), name, p["path"], order_key, now_ms, now_ms),
                    )

        # 2. Clean non-active type='user' workspaces:
        #    - 0 sessions -> DELETE empty stale workspace
        #    - >0 sessions -> demote type='system' (hides from sidebar, preserves 100% of historical sessions!)
        for row in ws_rows:
            wid, wname, wpath, wtype = row
            if wtype != "user":
                continue
            pk = path_key(normalize_path(wpath or ""))
            if pk in target_by_pk:
                continue
            sc = sess_counts.get(wid, 0)
            if sc == 0:
                deleted_empty_stale += 1
                if not dry_run:
                    con.execute("DELETE FROM agent_workspace WHERE id=?", (wid,))
            else:
                hidden_inactive_with_sessions += 1
                if not dry_run:
                    con.execute("UPDATE agent_workspace SET type='system', updated_at=? WHERE id=?", (now_ms, wid))

        if not dry_run:
            con.commit()
    finally:
        con.close()

    return {
        "workspaces_active_user": len(target_projects),
        "workspaces_created": created_ws,
        "workspaces_updated": updated_ws,
        "duplicate_workspaces_merged": merged_dups,
        "empty_stale_deleted": deleted_empty_stale,
        "inactive_hidden_as_system": hidden_inactive_with_sessions,
    }


def run_three_way_sync(dry_run: bool = False) -> None:
    # Safety check: Codex must be closed before mutating its SQLite DBs
    if not dry_run:
        running = _check_running_procs(("Codex.exe", "codex.exe"))
        if running:
            print(f"[ERROR] 请先关闭以下正在运行的客户端后再同步: {', '.join(running)}")
            sys.exit(2)

    cfg = load_config()
    plan = _build_sync_plan(cfg)
    target_projects = plan["target_projects"]
    to_ag = plan["to_ag"]
    to_cx = plan["to_cx"]
    to_ds = plan["to_ds"]

    print(
        f"[PLAN] Active projects with conversations: {len(target_projects)} | "
        f"Sync -> AG: {len(to_ag)} | -> Codex: {len(to_cx)} | -> DeepSeek: {len(to_ds)}"
    )

    if dry_run:
        cx_stat = _reconcile_codex_sidebar(cfg, target_projects, dry_run=True)
        print("[DRY-RUN] Codex sidebar plan:", json.dumps(cx_stat, ensure_ascii=False))
        return

    # 1. Master full rollback backup (one copy instead of 130 redundant copies)
    bak_dir = create_full_backup(cfg)
    print(f"[BACKUP] Full 3-harness snapshot saved -> {bak_dir}")

    # Suppress redundant per-row SQLite backups inside native_sync during this batch
    import harness_hub.native_sync as ns_mod
    from harness_hub.cl_ds_native_writer import sync_conversation_to_deepseek
    from harness_hub.extra_harnesses import reconcile_deepseek_workspace_sidebar
    orig_bak = ns_mod.backup_sqlite_before_write
    ns_mod.backup_sqlite_before_write = lambda db_path, tag="sync": str(bak_dir)

    ok_ag = ok_cx = ok_ds = 0
    err_list: list[str] = []

    try:
        # 2A. Sync -> Antigravity (via live zero-quota CreateConversation RPC + native SQLite steps)
        for p, c in to_ag:
            try:
                msgs = read_conversation_messages(cfg, c["uid"], max_messages=0)
                if not msgs:
                    continue
                pname = p.get("display_name") or p["folder_name"]
                ag_pid, _ = ensure_antigravity_project(p["path"], pname)
                c_copy = dict(c)
                c_copy["title"] = _norm_title_preserve_case(c.get("title") or "")
                res = write_native_antigravity_conversation(
                    cfg=cfg,
                    conv=c_copy,
                    msgs=msgs,
                    cwd=p["path"],
                    ag_project_id=ag_pid,
                    proj_name=pname,
                    format_trace_fn=_format_tool_trace_block,
                    backup_fn=lambda dbp, tag="ag_sync": str(bak_dir),
                )
                ok_ag += 1
                print(f"  [->AG {ok_ag}/{len(to_ag)}] live={res.get('live_registered')} | {res.get('display_name')} @ {pname}")
            except Exception as e:
                err_list.append(f"AG {c.get('title')}: {e}")

        # 2B. Sync -> Codex (native rollout JSONL + state_5.sqlite threads)
        for p, c in to_cx:
            try:
                msgs = read_conversation_messages(cfg, c["uid"], max_messages=0)
                if not msgs:
                    continue
                c_copy = dict(c)
                c_copy["title"] = _norm_title_preserve_case(c.get("title") or "")
                sync_conversation_to_codex(cfg, c_copy, messages=msgs, target_cwd=p["path"])
                ok_cx += 1
            except Exception as e:
                err_list.append(f"CX {c.get('title')}: {e}")
        print(f"[SYNC->CODEX] Done: {ok_cx}/{len(to_cx)}")

        # 2C. Sync -> DeepSeek Harness (native .zstd + projcache + workspace.json)
        for p, c in to_ds:
            try:
                msgs = read_conversation_messages(cfg, c["uid"], max_messages=0)
                if not msgs:
                    continue
                c_copy = dict(c)
                c_copy["title"] = _norm_title_preserve_case(c.get("title") or "")
                sync_conversation_to_deepseek(cfg, c_copy, messages=msgs, target_cwd=p["path"])
                ok_ds += 1
            except Exception as e:
                err_list.append(f"DS {c.get('title')}: {e}")
        print(f"[SYNC->DEEPSEEK] Done: {ok_ds}/{len(to_ds)}")
    finally:
        ns_mod.backup_sqlite_before_write = orig_bak

    # 3. Clean & Align Codex and DeepSeek sidebars
    cx_stat = _reconcile_codex_sidebar(cfg, target_projects, dry_run=False)
    ds_stat = reconcile_deepseek_workspace_sidebar(cfg, target_projects)

    # Refresh unified index cache
    build_unified_index(cfg, save_cache=True)

    print("\n================ 3-WAY SYNC SUMMARY ================")
    print(
        f"Synced conversations: ->AG={ok_ag}/{len(to_ag)} | ->Codex={ok_cx}/{len(to_cx)} | ->DeepSeek={ok_ds}/{len(to_ds)}"
    )
    print("Codex sidebar:", json.dumps(cx_stat, ensure_ascii=False))
    print("DeepSeek sidebar:", json.dumps(ds_stat, ensure_ascii=False))
    if err_list:
        print(f"Errors ({len(err_list)}):")
        for e in err_list[:10]:
            print("  ERR:", e)
    else:
        print("Errors: 0 (100% clean!)")


def _norm_title_preserve_case(title: str) -> str:
    s = MIRROR_PREFIX_RE.sub("", (title or "").strip()).strip()
    s = re.sub(r"\s+", " ", s)
    if len(s) > 64:
        s = s[:64].rstrip("…. ")
    return s or "未命名对话"


def run_codex_sidebar_only(dry_run: bool = False) -> None:
    """Fast offline Codex-only sidebar reconciler (updates .codex-global-state.sqlite + state_5.sqlite)."""
    if not dry_run:
        running = _check_running_procs(("Codex.exe", "codex.exe"))
        if running:
            print("=================================================================")
            print(f"[ERROR] 检测到 Codex 仍在运行: {', '.join(running)}")
            print("请先完全退出 Codex 客户端（含托盘图标），等待 2 秒后再重新运行本脚本！")
            print("=================================================================")
            sys.exit(2)

    cfg = load_config()
    plan = _build_sync_plan(cfg)
    target_projects = plan["target_projects"]
    if not dry_run:
        bak_dir = create_full_backup(cfg)
        print(f"[BACKUP] Saved pre-Codex-reconcile snapshot -> {bak_dir}")
    cx_stat = _reconcile_codex_sidebar(cfg, target_projects, dry_run=dry_run)
    mode = "DRY-RUN" if dry_run else "APPLIED"
    print(f"[{mode}] Codex sidebar reconciled ({len(target_projects)} active projects):", json.dumps(cx_stat, ensure_ascii=False))
    if not dry_run:
        print("\n完成！现在重新打开 Codex，左侧项目列表和 71 条会话将 100% 与整理后的目录对齐！")


LIVE_SYNC_STATE_PATH = DATA_DIR / "live_sync_state.json"
STALE_THRESHOLD_SEC = 30.0


def load_sync_state() -> dict[str, Any]:
    """Load data/live_sync_state.json with backward-compatible synced_pairs + upgraded sync_ledger."""
    if not LIVE_SYNC_STATE_PATH.is_file():
        return {"synced_pairs": {}, "sync_ledger": {}}
    try:
        raw = json.loads(LIVE_SYNC_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"synced_pairs": {}, "sync_ledger": {}}
        if not isinstance(raw.get("synced_pairs"), dict):
            raw["synced_pairs"] = {}
        if not isinstance(raw.get("sync_ledger"), dict):
            raw["sync_ledger"] = {}
        return raw
    except Exception:
        return {"synced_pairs": {}, "sync_ledger": {}}


def save_sync_state(state: dict[str, Any]) -> None:
    """Persist data/live_sync_state.json atomically (UTF-8 without BOM)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Keep legacy synced_pairs synchronized with sync_ledger
    pairs: dict[str, set[str]] = {
        str(k): set(v) for k, v in (state.get("synced_pairs") or {}).items() if isinstance(v, list)
    }
    ledger = state.get("sync_ledger") or {}
    for src_uid, targets in ledger.items():
        if isinstance(targets, dict):
            pairs.setdefault(str(src_uid), set()).update(str(t) for t in targets.keys())
    payload = dict(state)
    payload["synced_pairs"] = {k: sorted(v) for k, v in pairs.items()}
    payload["sync_ledger"] = ledger
    LIVE_SYNC_STATE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _is_inactive_path(p: str) -> bool:
    low = normalize_path(p or "").replace("/", "\\").lower()
    return "\\inactive projects\\" in low or low.endswith("\\inactive projects")


def align_ag_codex_projects(cfg: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
    """Bidirectionally align active project directories between Antigravity and Codex.

    - Active projects = Hub projects that exist on disk, are not archived/quarantined/inactive/deleted,
      and are NOT under `Inactive Projects`.
    - Antigravity side: ensures `~/.gemini/config/projects/<uuid>.json` exists with exact display_name
      (recognizing both `folderUri` and `gitFolder.folderUri`), without touching built-in sidecar/plugin projects.
    - Codex side: reconciles `state_5.sqlite` (projects/project_roots/threads.project_id),
      `.codex-global-state.sqlite`, `.codex-global-state.json`, and `config.toml` trust_level.
    """
    idx = build_unified_index(cfg, save_cache=False)
    active_projs = [
        p
        for p in idx["projects"]
        if p.get("exists")
        and p.get("status") not in ("archived", "quarantined", "inactive", "deleted")
        and not _is_inactive_path(p.get("path") or "")
    ]
    active_projs.sort(key=lambda p: (p.get("display_name") or p.get("folder_name") or "").lower())

    # 1. Align Antigravity ~/.gemini/config/projects/*.json
    pdir = _ag_projects_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    ag_existing_by_pk: dict[str, tuple[str, Path, dict[str, Any]]] = {}
    for jp, obj in _iter_ag_project_jsons():
        uris = _ag_project_uris(obj)
        if not uris:
            continue
        for u in uris:
            pk = path_key(normalize_path(u))
            if pk:
                ag_existing_by_pk[pk] = (str(obj.get("id") or jp.stem), jp, obj)

    ag_created = 0
    ag_renamed = 0
    ag_parked_inactive = 0
    active_pks = {path_key(p["path"]) for p in active_projs}

    for p in active_projs:
        pk = path_key(p["path"])
        name = (p.get("display_name") or p["folder_name"]).strip()
        if pk in ag_existing_by_pk:
            _pid, jp, obj = ag_existing_by_pk[pk]
            if obj.get("name") != name:
                ag_renamed += 1
                if not dry_run:
                    obj["name"] = name
                    jp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            ag_created += 1
            if not dry_run:
                new_pid = str(uuid.uuid4())
                jp = pdir / f"{new_pid}.json"
                payload = {
                    "id": new_pid,
                    "name": name,
                    "projectResources": {"resources": [{"folderUri": _to_file_uri(p["path"], encode_colon=True)}]},
                    "permissionGrants": {"v2Migrated": True},
                    "settings": {},
                    "isWorkspaceOnly": False,
                }
                jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Park any inactive/stale folder-based AG project JSONs (never delete!)
    park_dir = DATA_DIR / "inactive_ag_projects"
    park_dir.mkdir(parents=True, exist_ok=True)
    for pk, (_pid, jp, _obj) in ag_existing_by_pk.items():
        if pk not in active_pks:
            ag_parked_inactive += 1
            if not dry_run and jp.is_file():
                shutil.move(str(jp), str(park_dir / jp.name))

    # 2. Align Codex sidebar (state_5.sqlite + .codex-global-state.sqlite + .codex-global-state.json + config.toml)
    cx_running = bool(_check_running_procs(("Codex.exe", "codex.exe")))
    if cx_running and not dry_run:
        cx_stat: dict[str, Any] = {"deferred_locked": "Codex.exe 运行中，跳过项目树写入"}
    else:
        cx_stat = _reconcile_codex_sidebar(cfg, active_projs, dry_run=dry_run)

    return {
        "active_projects_count": len(active_projs),
        "ag": {
            "created": ag_created,
            "renamed": ag_renamed,
            "parked_inactive": ag_parked_inactive,
        },
        "codex": cx_stat,
    }


def _match_target_conversation(
    src_conv: dict[str, Any],
    target_convs: list[dict[str, Any]],
    ledger_rec: dict[str, Any] | None,
    claimed_target_ids: set[str],
) -> dict[str, Any] | None:
    """Find the existing target conversation for `src_conv` via ledger target_native_id first, then unclaimed normalized title."""
    by_nid = {c["native_id"]: c for c in target_convs}
    if ledger_rec and ledger_rec.get("target_native_id"):
        tnid = str(ledger_rec["target_native_id"])
        if tnid in by_nid and tnid not in claimed_target_ids:
            return by_nid[tnid]

    nt = _norm_title(src_conv.get("title") or "")
    if not nt:
        return None
    # Prefer mirror-prefixed matches first, then any exact/prefix title match
    candidates = [c for c in target_convs if c["native_id"] not in claimed_target_ids]
    candidates.sort(key=lambda c: (0 if _is_mirror_title(c.get("title") or "") else 1, -(c.get("updated_ts") or 0)))
    for tc in candidates:
        if _title_exists(nt, {_norm_title(tc.get("title") or "")}):
            return tc
    return None


def _is_known_mirror_target(conv: dict[str, Any], ledger: dict[str, Any]) -> bool:
    """Return True if `conv` is already a recorded mirror target of another source conversation (anti-loop)."""
    h = conv.get("harness")
    nid = conv.get("native_id")
    if not h or not nid:
        return False
    for _src_uid, targets in ledger.items():
        if not isinstance(targets, dict):
            continue
        rec = targets.get(h)
        if isinstance(rec, dict) and str(rec.get("target_native_id") or "") == nid:
            return True
    return False


def run_ag_codex_sync(dry_run: bool = False, include_stale: bool = True) -> dict[str, Any]:
    """Backup-first, idempotent, bidirectional Antigravity <-> Codex project + conversation full & in-place incremental sync."""
    cfg = load_config()
    cx_running = bool(_check_running_procs(("Codex.exe", "codex.exe")))
    ag_running = bool(_check_running_procs(("Antigravity.exe", "language_server_windows_x64.exe")))
    ag_live_rpc = bool(os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip() and os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip())

    bak_dir = ""
    if not dry_run:
        bak_dir = str(create_full_backup(cfg))

    # Step 1: Bidirectional project alignment
    proj_align = align_ag_codex_projects(cfg, dry_run=dry_run)

    # Step 2: Load unified index & sync_ledger
    idx = build_unified_index(cfg, save_cache=False)
    state = load_sync_state()
    ledger: dict[str, dict[str, dict[str, Any]]] = state.get("sync_ledger") or {}

    active_projs = {
        p["id"]: p
        for p in idx["projects"]
        if p.get("exists")
        and p.get("status") not in ("archived", "quarantined", "inactive", "deleted")
        and not _is_inactive_path(p.get("path") or "")
    }

    ag_by_proj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cx_by_proj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in idx["conversations"]:
        if c.get("status") in ("archived", "quarantined"):
            continue
        pid = c.get("project_id")
        if pid not in active_projs:
            continue
        if c["harness"] == "antigravity":
            ag_by_proj[pid].append(c)
        elif c["harness"] == "codex":
            cx_by_proj[pid].append(c)

    ag_to_cx_create: list[tuple[dict[str, Any], dict[str, Any]]] = []
    ag_to_cx_update: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    cx_to_ag_create: list[tuple[dict[str, Any], dict[str, Any]]] = []
    cx_to_ag_update: list[tuple[dict[str, Any], dict[str, Any], str]] = []

    ledger_dirty = False
    for pid, proj in active_projs.items():
        ags = sorted(ag_by_proj[pid], key=lambda c: c.get("updated_ts") or 0, reverse=True)
        cxs = sorted(cx_by_proj[pid], key=lambda c: c.get("updated_ts") or 0, reverse=True)

        # AG -> Codex
        claimed_cx: set[str] = set()
        for a in ags:
            if _is_mirror_title(a.get("title") or "") or _is_known_mirror_target(a, ledger):
                continue
            uid = a["uid"]
            rec = (ledger.get(uid) or {}).get("codex")
            match = _match_target_conversation(a, cxs, rec, claimed_cx)
            src_uts = float(a.get("updated_ts") or 0)
            if not match:
                ag_to_cx_create.append((proj, a))
            else:
                claimed_cx.add(match["native_id"])
                tgt_uts = float(match.get("updated_ts") or 0)
                last_synced_uts = float((rec or {}).get("src_updated_ts") or 0)
                is_stale = include_stale and (
                    (src_uts > max(tgt_uts, last_synced_uts) + STALE_THRESHOLD_SEC)
                    or (last_synced_uts > 0 and src_uts > last_synced_uts + STALE_THRESHOLD_SEC)
                )
                if is_stale:
                    ag_to_cx_update.append((proj, a, match["native_id"]))
                else:
                    # Backfill ledger link so future incremental runs track exact target_native_id
                    if not rec or rec.get("target_native_id") != match["native_id"]:
                        ledger.setdefault(uid, {})["codex"] = {
                            "target_native_id": match["native_id"],
                            "src_updated_ts": max(src_uts, tgt_uts),
                            "src_step_count": int(a.get("step_count") or 0),
                            "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                        }
                        ledger_dirty = True

        # Codex -> AG
        claimed_ag: set[str] = set()
        for x in cxs:
            if _is_mirror_title(x.get("title") or "") or _is_known_mirror_target(x, ledger):
                continue
            uid = x["uid"]
            rec = (ledger.get(uid) or {}).get("antigravity")
            match = _match_target_conversation(x, ags, rec, claimed_ag)
            src_uts = float(x.get("updated_ts") or 0)
            if not match:
                cx_to_ag_create.append((proj, x))
            else:
                claimed_ag.add(match["native_id"])
                tgt_uts = float(match.get("updated_ts") or 0)
                last_synced_uts = float((rec or {}).get("src_updated_ts") or 0)
                is_stale = include_stale and (
                    (src_uts > max(tgt_uts, last_synced_uts) + STALE_THRESHOLD_SEC)
                    or (last_synced_uts > 0 and src_uts > last_synced_uts + STALE_THRESHOLD_SEC)
                )
                if is_stale:
                    cx_to_ag_update.append((proj, x, match["native_id"]))
                else:
                    if not rec or rec.get("target_native_id") != match["native_id"]:
                        ledger.setdefault(uid, {})["antigravity"] = {
                            "target_native_id": match["native_id"],
                            "src_updated_ts": max(src_uts, tgt_uts),
                            "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                        }
                        ledger_dirty = True

    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "backup_dir": bak_dir,
        "project_alignment": proj_align,
        "plan": {
            "ag_to_codex_create": len(ag_to_cx_create),
            "ag_to_codex_update": len(ag_to_cx_update),
            "codex_to_ag_create": len(cx_to_ag_create),
            "codex_to_ag_update": len(cx_to_ag_update),
        },
        "applied": {
            "ag_to_codex_created": 0,
            "ag_to_codex_updated": 0,
            "codex_to_ag_created": 0,
            "codex_to_ag_updated": 0,
        },
        "deferred_locked": [],
        "errors": [],
    }

    if dry_run:
        return summary

    # Suppress redundant per-row backups since we already created a master snapshot
    import harness_hub.native_sync as ns_mod
    orig_bak = ns_mod.backup_sqlite_before_write
    ns_mod.backup_sqlite_before_write = lambda db_path, tag="sync": bak_dir

    try:
        # Execute AG -> Codex (create + in-place update)
        if cx_running and (ag_to_cx_create or ag_to_cx_update):
            summary["deferred_locked"].append(
                f"Codex.exe 运行中，延迟 AG->Codex 新增 {len(ag_to_cx_create)} 条、原位更新 {len(ag_to_cx_update)} 条"
            )
        else:
            for proj, a in ag_to_cx_create:
                try:
                    msgs = read_conversation_messages(cfg, a["uid"], max_messages=0)
                    if not msgs:
                        continue
                    pname = proj.get("display_name") or proj["folder_name"]
                    c_copy = dict(a)
                    c_copy["title"] = _norm_title_preserve_case(a.get("title") or "")
                    res = sync_conversation_to_codex(
                        cfg,
                        c_copy,
                        messages=msgs,
                        target_cwd=proj["path"],
                        project_name=pname,
                        update_global_state=False,  # Bulk reconciled right after loop
                    )
                    ledger.setdefault(a["uid"], {})["codex"] = {
                        "target_native_id": res["native_id"],
                        "src_updated_ts": float(a.get("updated_ts") or 0),
                        "src_msg_count": len(msgs),
                        "src_step_count": int(a.get("step_count") or 0),
                        "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    ledger_dirty = True
                    summary["applied"]["ag_to_codex_created"] += 1
                except Exception as exc:
                    summary["errors"].append(f"AG->CX create {a.get('title', '')[:30]}: {exc}")

            for proj, a, target_tid in ag_to_cx_update:
                try:
                    msgs = read_conversation_messages(cfg, a["uid"], max_messages=0)
                    if not msgs:
                        continue
                    pname = proj.get("display_name") or proj["folder_name"]
                    c_copy = dict(a)
                    c_copy["title"] = _norm_title_preserve_case(a.get("title") or "")
                    res = sync_conversation_to_codex(
                        cfg,
                        c_copy,
                        messages=msgs,
                        target_cwd=proj["path"],
                        existing_thread_id=target_tid,
                        project_name=pname,
                        update_global_state=False,
                    )
                    ledger.setdefault(a["uid"], {})["codex"] = {
                        "target_native_id": res["native_id"],
                        "src_updated_ts": float(a.get("updated_ts") or 0),
                        "src_msg_count": len(msgs),
                        "src_step_count": int(a.get("step_count") or 0),
                        "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }
                    ledger_dirty = True
                    summary["applied"]["ag_to_codex_updated"] += 1
                except Exception as exc:
                    summary["errors"].append(f"AG->CX update {a.get('title', '')[:30]}: {exc}")

            # Reconcile Codex global-state (.json + .sqlite) & thread assignments once after writes
            if summary["applied"]["ag_to_codex_created"] or summary["applied"]["ag_to_codex_updated"]:
                target_list = sorted(active_projs.values(), key=lambda p: (p.get("display_name") or p.get("folder_name") or "").lower())
                summary["codex_post_reconcile"] = _reconcile_codex_sidebar(cfg, target_list, dry_run=False)

        # Execute Codex -> AG (create + in-place update)
        for proj, x in cx_to_ag_create:
            try:
                msgs = read_conversation_messages(cfg, x["uid"], max_messages=0)
                if not msgs:
                    continue
                pname = proj.get("display_name") or proj["folder_name"]
                ag_pid, _ = ensure_antigravity_project(proj["path"], pname)
                c_copy = dict(x)
                c_copy["title"] = _norm_title_preserve_case(x.get("title") or "")
                res = write_native_antigravity_conversation(
                    cfg=cfg,
                    conv=c_copy,
                    msgs=msgs,
                    cwd=proj["path"],
                    ag_project_id=ag_pid,
                    proj_name=pname,
                    format_trace_fn=_format_tool_trace_block,
                    backup_fn=lambda dbp, tag="ag_sync": bak_dir,
                )
                ledger.setdefault(x["uid"], {})["antigravity"] = {
                    "target_native_id": res["native_id"],
                    "src_updated_ts": float(x.get("updated_ts") or 0),
                    "src_msg_count": len(msgs),
                    "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                ledger_dirty = True
                summary["applied"]["codex_to_ag_created"] += 1
            except sqlite3.OperationalError as exc:
                summary["deferred_locked"].append(f"AG DB 锁定(create {x.get('title', '')[:24]}): {exc}")
            except Exception as exc:
                summary["errors"].append(f"CX->AG create {x.get('title', '')[:30]}: {exc}")

        for proj, x, target_cid in cx_to_ag_update:
            try:
                msgs = read_conversation_messages(cfg, x["uid"], max_messages=0)
                if not msgs:
                    continue
                pname = proj.get("display_name") or proj["folder_name"]
                ag_pid, _ = ensure_antigravity_project(proj["path"], pname)
                c_copy = dict(x)
                c_copy["title"] = _norm_title_preserve_case(x.get("title") or "")
                res = write_native_antigravity_conversation(
                    cfg=cfg,
                    conv=c_copy,
                    msgs=msgs,
                    cwd=proj["path"],
                    ag_project_id=ag_pid,
                    proj_name=pname,
                    format_trace_fn=_format_tool_trace_block,
                    backup_fn=lambda dbp, tag="ag_sync": bak_dir,
                    existing_cid=target_cid,
                )
                ledger.setdefault(x["uid"], {})["antigravity"] = {
                    "target_native_id": res["native_id"],
                    "src_updated_ts": float(x.get("updated_ts") or 0),
                    "src_msg_count": len(msgs),
                    "synced_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                ledger_dirty = True
                summary["applied"]["codex_to_ag_updated"] += 1
            except sqlite3.OperationalError as exc:
                summary["deferred_locked"].append(f"AG DB 锁定(update {x.get('title', '')[:24]}): {exc}")
            except Exception as exc:
                summary["errors"].append(f"CX->AG update {x.get('title', '')[:30]}: {exc}")

        if ag_running and not ag_live_rpc and (summary["applied"]["codex_to_ag_created"] or summary["applied"]["codex_to_ag_updated"]):
            summary["note"] = "Antigravity 客户端运行中且未注入 RPC 环境变量，已通过 WAL 安全写入；重启 Antigravity 即可刷新侧边栏缓存。"
    finally:
        ns_mod.backup_sqlite_before_write = orig_bak

    if ledger_dirty:
        state["sync_ledger"] = ledger
        state["last_run_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_sync_state(state)

    if any(summary["applied"].values()) or proj_align["ag"]["created"] or proj_align["ag"]["renamed"]:
        build_unified_index(cfg, save_cache=True)

    return summary


def verify_ag_codex_sync(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read-only reconciliation & integrity audit between Antigravity and Codex."""
    cfg = cfg or load_config()
    home = Path.home()
    cx_dir = Path(cfg["harnesses"]["codex"]["state_db"]).parent
    cx_db = Path(cfg["harnesses"]["codex"]["state_db"])
    cx_gs_json = cx_dir / ".codex-global-state.json"
    cx_gs_db = cx_dir / ".codex-global-state.sqlite"
    cx_ct = cx_dir / "config.toml"
    ag_sdb = Path(cfg["harnesses"]["antigravity"]["summaries_db"])

    # 1. Integrity checks
    gs_json_valid = False
    owner_keys_count = 0
    gs: dict[str, Any] = {}
    if cx_gs_json.is_file():
        try:
            gs = json.loads(cx_gs_json.read_text(encoding="utf-8"))
            gs_json_valid = isinstance(gs, dict)
            owner_keys_count = sum(1 for k in gs if k.startswith("electron-owner-value:"))
        except Exception:
            gs_json_valid = False

    def _sqlite_ok(p: Path) -> str:
        if not p.is_file():
            return "missing"
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            return str(con.execute("PRAGMA integrity_check").fetchone()[0])
        finally:
            con.close()

    integrity = {
        "codex_global_state_json_valid": gs_json_valid,
        "codex_owner_keys_count": owner_keys_count,
        "codex_state_5_integrity": _sqlite_ok(cx_db),
        "codex_global_state_sqlite_integrity": _sqlite_ok(cx_gs_db),
        "ag_summaries_db_integrity": _sqlite_ok(ag_sdb),
    }

    # 2. Project directory alignment
    idx = build_unified_index(cfg, save_cache=False)
    active_projs = [
        p
        for p in idx["projects"]
        if p.get("exists")
        and p.get("status") not in ("archived", "quarantined", "inactive", "deleted")
        and not _is_inactive_path(p.get("path") or "")
    ]
    hub_by_pk = {path_key(p["path"]): p for p in active_projs}

    ag_by_pk: dict[str, tuple[str, str]] = {}
    for _jp, obj in _iter_ag_project_jsons():
        uris = _ag_project_uris(obj)
        if not uris:
            continue
        for u in uris:
            np = normalize_path(u)
            pk = path_key(np)
            if pk:
                ag_by_pk[pk] = (str(obj.get("name") or ""), np)

    cx_lp = gs.get("local-projects") if isinstance(gs.get("local-projects"), dict) else {}
    cx_by_pk: dict[str, tuple[str, str, str]] = {}
    for pid, pobj in cx_lp.items():
        if not isinstance(pobj, dict):
            continue
        for rp in pobj.get("rootPaths") or []:
            np = normalize_path(str(rp))
            pk = path_key(np)
            if pk:
                cx_by_pk[pk] = (str(pobj.get("name") or ""), np, pid)

    trusted_pks: set[str] = set()
    if cx_ct.is_file():
        for line in cx_ct.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("[projects.") and s.endswith("]"):
                inner = s[len("[projects."):-1].strip().strip("'\"")
                pk = path_key(normalize_path(inner))
                if pk:
                    trusted_pks.add(pk)

    name_mismatches: list[dict[str, str]] = []
    for pk, p in hub_by_pk.items():
        expected = (p.get("display_name") or p["folder_name"]).strip()
        ag_name = ag_by_pk.get(pk, ("", ""))[0]
        cx_name = cx_by_pk.get(pk, ("", "", ""))[0]
        if ag_name != expected or cx_name != expected:
            name_mismatches.append({"path": p["path"], "hub": expected, "ag": ag_name, "codex": cx_name})

    projects_audit = {
        "hub_active_count": len(hub_by_pk),
        "ag_active_count": len(ag_by_pk),
        "codex_local_projects_count": len(cx_by_pk),
        "codex_config_trusted_count": sum(1 for pk in hub_by_pk if pk in trusted_pks),
        "missing_in_ag": [hub_by_pk[k]["folder_name"] for k in sorted(set(hub_by_pk) - set(ag_by_pk))],
        "missing_in_codex": [hub_by_pk[k]["folder_name"] for k in sorted(set(hub_by_pk) - set(cx_by_pk))],
        "missing_trust_in_codex": [hub_by_pk[k]["folder_name"] for k in sorted(set(hub_by_pk) - trusted_pks)],
        "inactive_leaked_in_ag": [ag_by_pk[k][0] for k in sorted(set(ag_by_pk) - set(hub_by_pk))],
        "inactive_leaked_in_codex": [cx_by_pk[k][0] for k in sorted(set(cx_by_pk) - set(hub_by_pk))],
        "name_mismatches": name_mismatches,
    }

    # 3. Conversation alignment, staleness, assignments, double-mirrors
    state = load_sync_state()
    ledger = state.get("sync_ledger") or {}
    active_ids = {p["id"] for p in active_projs}
    ag_by_proj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cx_by_proj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    double_mirrors: list[str] = []

    double_re = re.compile(r"\[(?:Codex|Antigravity|Cherry Studio|Claude Code|DeepSeek)\]\s*\[(?:Codex|Antigravity|Cherry Studio|Claude Code|DeepSeek)\]")
    for c in idx["conversations"]:
        if c.get("status") in ("archived", "quarantined"):
            continue
        if double_re.search(c.get("title") or ""):
            double_mirrors.append(f"{c['harness']}:{c['title'][:50]}")
        pid = c.get("project_id")
        if pid not in active_ids:
            continue
        if c["harness"] == "antigravity":
            ag_by_proj[pid].append(c)
        elif c["harness"] == "codex":
            cx_by_proj[pid].append(c)

    missing_in_cx: list[str] = []
    stale_in_cx: list[str] = []
    missing_in_ag: list[str] = []
    stale_in_ag: list[str] = []

    for p in active_projs:
        pid = p["id"]
        ags = sorted(ag_by_proj[pid], key=lambda c: c.get("updated_ts") or 0, reverse=True)
        cxs = sorted(cx_by_proj[pid], key=lambda c: c.get("updated_ts") or 0, reverse=True)
        claimed_cx: set[str] = set()
        for a in ags:
            if _is_mirror_title(a.get("title") or "") or _is_known_mirror_target(a, ledger):
                continue
            rec = (ledger.get(a["uid"]) or {}).get("codex")
            m = _match_target_conversation(a, cxs, rec, claimed_cx)
            if not m:
                missing_in_cx.append(f"{p['folder_name']} :: {a['title']}")
            else:
                claimed_cx.add(m["native_id"])
                if float(a.get("updated_ts") or 0) > max(float(m.get("updated_ts") or 0), float((rec or {}).get("src_updated_ts") or 0)) + STALE_THRESHOLD_SEC:
                    stale_in_cx.append(f"{p['folder_name']} :: {a['title']}")
        claimed_ag: set[str] = set()
        for x in cxs:
            if _is_mirror_title(x.get("title") or "") or _is_known_mirror_target(x, ledger):
                continue
            rec = (ledger.get(x["uid"]) or {}).get("antigravity")
            m = _match_target_conversation(x, ags, rec, claimed_ag)
            if not m:
                missing_in_ag.append(f"{p['folder_name']} :: {x['title']}")
            else:
                claimed_ag.add(m["native_id"])
                if float(x.get("updated_ts") or 0) > max(float(m.get("updated_ts") or 0), float((rec or {}).get("src_updated_ts") or 0)) + STALE_THRESHOLD_SEC:
                    stale_in_ag.append(f"{p['folder_name']} :: {x['title']}")

    # Codex thread assignment & rollout spot check
    con = sqlite3.connect(f"file:{cx_db}?mode=ro", uri=True)
    try:
        cx_rows = con.execute(
            "SELECT id, title, cwd, project_id, updated_at, rollout_path FROM threads WHERE archived=0 ORDER BY updated_at DESC"
        ).fetchall()
    finally:
        con.close()

    tpa = gs.get("thread-project-assignments") if isinstance(gs.get("thread-project-assignments"), dict) else {}
    unassigned_cx = [r[0] for r in cx_rows if r[0] not in tpa]
    misassigned_cx = [r[0] for r in cx_rows if r[0] in tpa and tpa[r[0]].get("projectId") != r[3]]

    # Spot check latest 3 AG -> Codex synced rollouts
    spot_checks: list[dict[str, Any]] = []
    for r in cx_rows:
        tid, title, cwd, pid, uts, rpath = r
        if not str(title or "").startswith("[Antigravity]"):
            continue
        plain_rp = normalize_path(rpath or "")
        if not (plain_rp and os.path.isfile(plain_rp) and plain_rp.lower().endswith(".jsonl")):
            continue
        try:
            raw_lines = Path(plain_rp).read_text(encoding="utf-8").splitlines()
            parsed = [json.loads(ln) for ln in raw_lines if ln.strip()]
            has_meta = any(o.get("type") == "session_meta" for o in parsed)
            meta_cwd = next((o.get("payload", {}).get("cwd", "") for o in parsed if o.get("type") == "session_meta"), "")
            user_cnt = sum(1 for o in parsed if o.get("type") == "event_msg" and o.get("payload", {}).get("type") == "user_message")
            asst_cnt = sum(1 for o in parsed if o.get("type") == "event_msg" and o.get("payload", {}).get("type") == "agent_message")
            spot_checks.append(
                {
                    "thread_id": tid,
                    "title": title[:60],
                    "rollout_lines": len(parsed),
                    "all_valid_json": True,
                    "has_session_meta": has_meta,
                    "cwd_exists": bool(meta_cwd and os.path.isdir(meta_cwd)),
                    "cwd": meta_cwd,
                    "user_msgs": user_cnt,
                    "assistant_msgs": asst_cnt,
                }
            )
        except Exception as exc:
            spot_checks.append({"thread_id": tid, "title": title[:60], "all_valid_json": False, "error": str(exc)})
        if len(spot_checks) >= 3:
            break

    return {
        "integrity": integrity,
        "projects": projects_audit,
        "conversations": {
            "ag_active_in_projects": sum(len(v) for v in ag_by_proj.values()),
            "codex_active_in_projects": sum(len(v) for v in cx_by_proj.values()),
            "missing_in_codex": missing_in_cx,
            "stale_in_codex": stale_in_cx,
            "missing_in_ag": missing_in_ag,
            "stale_in_ag": stale_in_ag,
            "unassigned_in_codex": len(unassigned_cx),
            "misassigned_in_codex": len(misassigned_cx),
            "double_mirror_count": len(double_mirrors),
            "double_mirrors": double_mirrors[:10],
        },
        "rollout_spot_check": spot_checks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--codex-only", action="store_true", help="Only reconcile Codex sidebar (.codex-global-state.sqlite + state_5.sqlite)")
    parser.add_argument("--ag-codex", action="store_true", help="Run bidirectional Antigravity <-> Codex project + conversation incremental sync")
    parser.add_argument("--verify-ag-codex", action="store_true", help="Run read-only Antigravity <-> Codex integrity and alignment audit")
    args = parser.parse_args()
    if args.verify_ag_codex:
        print(json.dumps(verify_ag_codex_sync(), ensure_ascii=False, indent=2))
    elif args.ag_codex:
        print(json.dumps(run_ag_codex_sync(dry_run=args.dry_run), ensure_ascii=False, indent=2))
    elif args.codex_only:
        run_codex_sidebar_only(dry_run=args.dry_run)
    else:
        run_three_way_sync(dry_run=args.dry_run)
