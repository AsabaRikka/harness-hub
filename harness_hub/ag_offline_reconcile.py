"""Offline Antigravity Reconciler: syncs Harness Hub's clean project & conversation layout into Antigravity's native files.

Why offline?
Antigravity's running Language Server keeps `agyhub_summaries_proto.pb` and `conversation_summaries.db`
cached in memory and overwrites them on shutdown. Running this reconciler while Antigravity is closed
guarantees 100% persistent, zero-overwrite native synchronization of:
  1. Moving any remaining locked folder (e.g. project 63 -> E:\\Project Directory\\DeskCraft ...)
  2. Ensuring `~/.gemini/config/projects/<pid>.json` exists for every active Project & Working hub
  3. Rewriting `conversation_summaries.db`, `conversations/<cid>.db`, `annotations/<cid>.pbtxt`,
     and `agyhub_summaries_proto.pb` so every Antigravity conversation sits under its exact organized
     project with its clean title and archived state.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

HUB_ROOT = Path(__file__).resolve().parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from harness_hub.config import load_config
from harness_hub.native_ops.protobuf_utils import (
    _ag_annotations_dir,
    _ag_conversations_dir,
    _ag_project_uris,
    _ag_projects_dir,
    _ag_summaries_proto_path,
    _escape_pbtxt_str,
    _iter_ag_project_jsons,
    _pb_decode_fields,
    _pb_encode_fields,
    _to_file_uri,
)
from harness_hub.paths import is_subpath, normalize_path, path_key
from harness_hub.registry import build_unified_index, load_registry


def _is_antigravity_running() -> list[str]:
    if os.name != "nt":
        return []
    running: list[str] = []
    for proc in ("Antigravity.exe", "language_server.exe", "language_server_windows_x64.exe"):
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", f"IMAGENAME eq {proc}", "/NH"],
                text=True,
                encoding="gbk",
                errors="ignore",
            )
            if proc.lower() in out.lower():
                running.append(proc)
        except Exception:
            pass
    return running


def _pb_varint(val: int) -> bytes:
    if val < 0:
        val &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _pb_field_bytes(field_no: int, raw: bytes) -> bytes:
    return _pb_varint((field_no << 3) | 2) + _pb_varint(len(raw)) + raw


def _pb_field_str(field_no: int, text: str) -> bytes:
    return _pb_field_bytes(field_no, (text or "").encode("utf-8"))


def _rewrite_tmb_blob(tmb_pb: bytes, target_cwd: str, target_pid: str) -> bytes:
    """Wire-safely update f1 (WorkspaceInfo), f7 (encoded URI), and f18 (project_id) inside trajectory_metadata_blob."""
    fields = _pb_decode_fields(tmb_pb)
    uri_plain = _to_file_uri(target_cwd, encode_colon=False) if target_cwd else ""
    uri_enc = _to_file_uri(target_cwd, encode_colon=True) if target_cwd else ""
    ws_msg = _pb_field_str(1, uri_plain) + _pb_field_bytes(3, b"") if uri_plain else b""

    out_fields: list[tuple[int, int, Any]] = []
    seen_f1 = seen_f7 = seen_f18 = False
    for fn, wt, val in fields:
        if fn == 1 and wt == 2 and ws_msg:
            if not seen_f1:
                out_fields.append((1, 2, ws_msg))
                seen_f1 = True
            continue
        if fn == 7 and wt == 2 and uri_enc:
            if not seen_f7:
                out_fields.append((7, 2, uri_enc.encode("utf-8")))
                seen_f7 = True
            continue
        if fn == 18 and wt == 2 and target_pid:
            if not seen_f18:
                out_fields.append((18, 2, target_pid.encode("utf-8")))
                seen_f18 = True
            continue
        out_fields.append((fn, wt, val))

    if ws_msg and not seen_f1:
        out_fields.insert(0, (1, 2, ws_msg))
    if uri_enc and not seen_f7:
        out_fields.append((7, 2, uri_enc.encode("utf-8")))
    if target_pid and not seen_f18:
        out_fields.append((18, 2, target_pid.encode("utf-8")))
    return _pb_encode_fields(out_fields)


def _rewrite_raw_summary(
    raw_summary: bytes,
    new_title: str,
    target_cwd: str,
    target_pid: str,
    archived: bool,
) -> bytes:
    """Wire-safely update title (f1, f15.f1), archived (f15.f4), WorkspaceInfo (f9), and embedded trajectory_metadata_blob (f17)."""
    fields = _pb_decode_fields(raw_summary)
    uri_plain = _to_file_uri(target_cwd, encode_colon=False) if target_cwd else ""
    ws_msg = _pb_field_str(1, uri_plain) + _pb_field_bytes(3, b"") if uri_plain else b""

    out_fields: list[tuple[int, int, Any]] = []
    seen_f1 = seen_f9 = seen_f15 = False
    for fn, wt, val in fields:
        if fn == 1 and wt == 2 and new_title:
            out_fields.append((1, 2, new_title.encode("utf-8")))
            seen_f1 = True
        elif fn == 9 and wt == 2 and ws_msg:
            if not seen_f9:
                out_fields.append((9, 2, ws_msg))
                seen_f9 = True
        elif fn == 15 and wt == 2:
            seen_f15 = True
            try:
                af = _pb_decode_fields(val)
                new_af = []
                got_t = False
                for afn, awt, aval in af:
                    if afn == 1 and awt == 2 and new_title:
                        new_af.append((1, 2, new_title.encode("utf-8")))
                        got_t = True
                    elif afn == 4 and awt == 0:
                        continue  # re-emit below based on archived flag
                    else:
                        new_af.append((afn, awt, aval))
                if new_title and not got_t:
                    new_af.insert(0, (1, 2, new_title.encode("utf-8")))
                if archived:
                    new_af.append((4, 0, 1))
                out_fields.append((15, 2, _pb_encode_fields(new_af)))
            except Exception:
                out_fields.append((fn, wt, val))
        elif fn == 17 and wt == 2:
            try:
                out_fields.append((17, 2, _rewrite_tmb_blob(val, target_cwd, target_pid)))
            except Exception:
                out_fields.append((fn, wt, val))
        else:
            out_fields.append((fn, wt, val))

    if new_title and not seen_f1:
        out_fields.insert(0, (1, 2, new_title.encode("utf-8")))
    if ws_msg and not seen_f9:
        out_fields.append((9, 2, ws_msg))
    if not seen_f15 and (new_title or archived):
        new_af = []
        if new_title:
            new_af.append((1, 2, new_title.encode("utf-8")))
        if archived:
            new_af.append((4, 0, 1))
        out_fields.append((15, 2, _pb_encode_fields(new_af)))
    return _pb_encode_fields(out_fields)


def _ag_app_storage_path() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Antigravity" / "app_storage.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Antigravity" / "app_storage.json"
    return Path.home() / ".config" / "Antigravity" / "app_storage.json"


def prune_ag_app_storage_projects(
    *,
    keep_pids: set[str] | None = None,
    remove_pids: set[str] | None = None,
    dry_run: bool = False,
) -> int:
    """Remove parked/deleted Antigravity project UUIDs from app_storage.json projectsOrder & pinnedProjectIds."""
    st_path = _ag_app_storage_path()
    if not st_path.is_file():
        return 0
    try:
        data = json.loads(st_path.read_text(encoding="utf-8", errors="ignore"))
        if not isinstance(data, dict):
            return 0
    except Exception:
        return 0

    removed = 0
    changed = False
    for key in ("projectsOrder", "pinnedProjectIds"):
        raw_val = data.get(key)
        if not isinstance(raw_val, str) or not raw_val.strip():
            continue
        try:
            arr = json.loads(raw_val)
            if not isinstance(arr, list):
                continue
        except Exception:
            continue
        new_arr = []
        for pid in arr:
            spid = str(pid)
            drop = False
            if remove_pids is not None and spid in remove_pids:
                drop = True
            if keep_pids is not None and spid not in keep_pids:
                drop = True
            if drop:
                removed += 1
            else:
                new_arr.append(pid)
        if len(new_arr) != len(arr):
            data[key] = json.dumps(new_arr, ensure_ascii=False, separators=(",", ":"))
            changed = True

    if changed and not dry_run:
        st_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return removed


def _update_pbtxt(pbtxt_path: Path, new_title: str, archived: bool) -> None:
    import re
    content = pbtxt_path.read_text(encoding="utf-8", errors="replace") if pbtxt_path.is_file() else ""
    escaped = _escape_pbtxt_str(new_title)
    if new_title:
        pat = re.compile(r'title\s*:\s*"(?:[^"\\]|\\.)*"')
        if pat.search(content):
            content = pat.sub(f'title:"{escaped}"', content, count=1)
        else:
            content = f'title:"{escaped}"  {content.lstrip()}'
    content = re.sub(r"\barchived\s*:\s*(?:true|false)\s*", "", content)
    if archived:
        content = content.rstrip() + "  archived:true\n"
    else:
        content = content.rstrip() + "\n"
    pbtxt_path.parent.mkdir(parents=True, exist_ok=True)
    pbtxt_path.write_text(content, encoding="utf-8")


def _try_finish_p63_move(cfg: dict[str, Any], dry_run: bool) -> None:
    old_p = r"E:\cherry project\project 63"
    new_p = r"E:\Project Directory\DeskCraft 效率工作台（P63）"
    if os.path.isdir(old_p) and not os.path.exists(new_p):
        if dry_run:
            print(f"[DRY-RUN] Would relocate {old_p} -> {new_p}")
            return
        from harness_hub.native_ops.relocate_ops import execute_relocate_deep
        try:
            execute_relocate_deep(cfg, old_p, new_p, op_id=f"op_offline_p63_{int(time.time())}", move_files=True, preserve_workspace_names=True)
            print(f"[OK] Relocated {old_p} -> {new_p}")
            # Update Portdeck projects.json too
            p60_json = Path(r"E:\Project Directory\Portdeck 本地服务台（P60）\data\projects.json")
            if p60_json.is_file():
                t = p60_json.read_text(encoding="utf-8", errors="ignore")
                t2 = t.replace(r"E:\\cherry project\\project 63", r"E:\\Project Directory\\DeskCraft 效率工作台（P63）").replace("E:/cherry project/project 63", "E:/Project Directory/DeskCraft 效率工作台（P63）")
                if t2 != t:
                    p60_json.write_text(t2, encoding="utf-8")
        except Exception as e:
            print(f"[WARN] Could not move P63 (still locked?): {e}")


def reconcile(dry_run: bool = False, force: bool = False, include_empty: bool = False) -> None:
    running_procs = _is_antigravity_running()
    if not dry_run and not force and running_procs:
        print("=================================================================")
        print(f"[ERROR] 检测到 Antigravity 进程仍在运行：{', '.join(running_procs)}")
        print("请先完全退出 Antigravity（托盘图标也退出，等待 2 秒）后再重新运行本脚本，")
        print("否则 Antigravity 后台进程退出时会用内存旧缓存覆盖回磁盘文件！")
        print("=================================================================")
        sys.exit(2)

    cfg = load_config()
    _try_finish_p63_move(cfg, dry_run=dry_run)

    # 1. Backup Antigravity files before touching anything
    ag_root = Path.home() / ".gemini" / "antigravity"
    sdb_path = Path(cfg["harnesses"]["antigravity"]["summaries_db"])
    pb_path = _ag_summaries_proto_path(cfg)
    pdir = _ag_projects_dir()
    ann_dir = _ag_annotations_dir(cfg)
    conv_dir = _ag_conversations_dir(cfg)

    if not dry_run:
        bak = HUB_ROOT / "data" / "backups" / f"pre_ag_reconcile_{time.strftime('%Y%m%d_%H%M%S')}"
        bak.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(sdb_path), str(bak / "conversation_summaries.db"))
        if pb_path.is_file():
            shutil.copy2(str(pb_path), str(bak / "agyhub_summaries_proto.pb"))
        st_path = _ag_app_storage_path()
        if st_path.is_file():
            shutil.copy2(str(st_path), str(bak / "app_storage.json"))
        shutil.copytree(str(pdir), str(bak / "config_projects"), dirs_exist_ok=True)
        print(f"[BACKUP] Saved pre-reconcile snapshot -> {bak}")

    # 2. Build fresh unified index from Harness Hub (reflects ALL clean projects, names, links, archives!)
    idx = build_unified_index(cfg)
    projects = idx["projects"]
    convs = idx["conversations"]
    active_projects = [p for p in projects if p.get("status") not in ("archived", "quarantined", "inactive", "deleted") and p.get("exists")]
    proj_by_id = {p["id"]: p for p in projects}
    active_by_pk = {path_key(p["path"]): p for p in active_projects}

    # Stale pre-relocation paths that Antigravity's running LS might have reverted back into SQLite
    base_root = r"E:\Harness" if Path(r"E:\Harness\Project Directory").is_dir() else "E:"
    stale_remap_targets: dict[str, str] = {
        path_key(r"E:\codex project\project 27"): path_key(rf"{base_root}\Project Directory\守桥脚本工作室 Script Studio（C27）"),
        path_key(r"E:\cherry project\project 65"): path_key(rf"{base_root}\Project Directory\TailDeck 远控对话端（P65）"),
        path_key(r"E:\cherry project\project 63"): path_key(rf"{base_root}\Project Directory\DeskCraft 效率工作台（P63）"),
        path_key(r"E:\cherry project\project 60"): path_key(rf"{base_root}\Project Directory\Portdeck 本地服务台（P60）"),
        path_key(r"E:\cherry project\project 58"): path_key(rf"{base_root}\Project Directory\Harness Hub 三端统一管理台（P58）"),
        path_key(r"E:\cherry project\project 57"): path_key(rf"{base_root}\Project Directory\沉浸式文案改编对照台（P57）"),
        path_key(r"E:\cherry project\project 47"): path_key(rf"{base_root}\Project Directory\Escrcpy 手游自动化与分析（P47）"),
        path_key(r"E:\cherry project\project 17"): path_key(rf"{base_root}\Project Directory\ADX 脚本采集整理（P17）"),
        path_key(r"E:\cherry project\project 41（文案撰写）"): path_key(rf"{base_root}\Working Directory\买量文案与守桥脚本工作区"),
    }

    # Determine which active projects actually have active Antigravity conversations (avoid cluttering AG sidebar with empty projects)
    active_ag_hub_ids: set[str] = set()
    for c in convs:
        if c.get("harness") != "antigravity" or c.get("status") in ("archived", "quarantined"):
            continue
        p = proj_by_id.get(c.get("project_id") or "")
        if p and p["id"] not in {ap["id"] for ap in active_projects}:
            rk = stale_remap_targets.get(path_key(p["path"]))
            if rk and rk in active_by_pk:
                p = active_by_pk[rk]
        if p and p.get("status") not in ("archived", "quarantined", "inactive", "deleted") and p.get("exists"):
            active_ag_hub_ids.add(p["id"])

    sidebar_projects = active_projects if include_empty else [p for p in active_projects if p["id"] in active_ag_hub_ids]

    # 3. Sync ~/.gemini/config/projects/*.json with sidebar_projects
    existing_by_pk: dict[str, tuple[str, Path, dict[str, Any]]] = {}
    for jp, obj in _iter_ag_project_jsons():
        uris = _ag_project_uris(obj)
        if not uris:
            continue  # Built-in sidecar/plugin/CLI projects — NEVER touch!
        for u in uris:
            existing_by_pk[path_key(normalize_path(u))] = (str(obj.get("id") or jp.stem), jp, obj)

    active_pks = {path_key(p["path"]) for p in sidebar_projects}
    ag_pid_by_hub_id: dict[str, str] = {}
    created_jsons = 0
    updated_jsons = 0
    parked_stale = 0

    for p in sidebar_projects:
        pk = path_key(p["path"])
        name = p.get("display_name") or p["folder_name"]
        uri_enc = _to_file_uri(p["path"], encode_colon=True)
        if pk in existing_by_pk:
            pid, jp, obj = existing_by_pk[pk]
            ag_pid_by_hub_id[p["id"]] = pid
            if obj.get("name") != name:
                updated_jsons += 1
                if not dry_run:
                    obj["name"] = name
                    jp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            new_pid = str(uuid.uuid4())
            ag_pid_by_hub_id[p["id"]] = new_pid
            created_jsons += 1
            if not dry_run:
                jp = pdir / f"{new_pid}.json"
                payload = {
                    "id": new_pid,
                    "name": name,
                    "projectResources": {"resources": [{"folderUri": uri_enc}]},
                    "permissionGrants": {"v2Migrated": True},
                    "settings": {},
                    "isWorkspaceOnly": False,
                }
                jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Park any stale/dead folder-based project JSON not in active_projects
    park_dir = HUB_ROOT / "data" / "inactive_ag_projects"
    park_dir.mkdir(parents=True, exist_ok=True)
    for pk, (pid, jp, obj) in existing_by_pk.items():
        if pk not in active_pks:
            parked_stale += 1
            if not dry_run and jp.is_file():
                shutil.move(str(jp), str(park_dir / jp.name))

    remaining_pids = {str(obj.get("id") or jp.stem) for jp, obj in _iter_ag_project_jsons()}
    pruned_order = prune_ag_app_storage_projects(keep_pids=remaining_pids, dry_run=dry_run)
    print(f"[PROJECTS] Sidebar={len(sidebar_projects)} (total_active={len(active_projects)}) | created_ag_jsons={created_jsons} | updated_names={updated_jsons} | parked_stale={parked_stale} | pruned_app_storage={pruned_order}")

    # 4. Build desired state for every Antigravity top-level conversation
    ag_desired: dict[str, dict[str, Any]] = {}
    for c in convs:
        if c.get("harness") != "antigravity":
            continue
        cid = c["native_id"]
        pid_hub = c.get("project_id") or ""
        p = proj_by_id.get(pid_hub)
        # If p points to a stale pre-relocation path, follow the remap to the real active project!
        if p and p["id"] not in ag_pid_by_hub_id:
            remapped_pk = stale_remap_targets.get(path_key(p["path"]))
            if remapped_pk and remapped_pk in active_by_pk:
                p = active_by_pk[remapped_pk]
        if p and p["id"] in ag_pid_by_hub_id:
            target_ag_pid = ag_pid_by_hub_id[p["id"]]
            target_cwd = p["path"]
        else:
            target_ag_pid = "outside-of-project"
            target_cwd = ""
        is_archived = c.get("status") in ("archived", "quarantined") or (p is not None and p.get("status") in ("archived", "inactive", "quarantined"))
        ag_desired[cid] = {
            "title": c.get("title") or "",
            "ag_pid": target_ag_pid,
            "cwd": target_cwd,
            "archived": is_archived,
            "proj_name": (p.get("display_name") or p["folder_name"]) if p else "",
        }

    # Count how many conversations will be rebound
    con = sqlite3.connect(str(sdb_path), timeout=15.0)
    rows = con.execute(
        "SELECT conversation_id, title, project_id, workspace_uris, raw_summary FROM conversation_summaries"
    ).fetchall()

    rebound_cnt = 0
    archived_cnt = 0
    updated_raw_by_cid: dict[str, bytes] = {}

    if not dry_run:
        con.execute("BEGIN IMMEDIATE")

    for cid, cur_title, cur_pid, cur_uris, cur_raw in rows:
        des = ag_desired.get(cid)
        if not des:
            continue
        new_pid = des["ag_pid"]
        new_cwd = des["cwd"]
        new_title = des["title"] or cur_title
        new_uris_json = json.dumps([_to_file_uri(new_cwd, encode_colon=True)] if new_cwd else [], ensure_ascii=False)

        changed = (cur_pid != new_pid) or (cur_uris != new_uris_json) or (cur_title != new_title)
        if changed:
            rebound_cnt += 1
        if des["archived"]:
            archived_cnt += 1

        new_raw = cur_raw
        if isinstance(cur_raw, (bytes, bytearray)) and cur_raw:
            try:
                new_raw = _rewrite_raw_summary(bytes(cur_raw), new_title, new_cwd, new_pid, des["archived"])
            except Exception:
                new_raw = bytes(cur_raw)
        updated_raw_by_cid[cid] = new_raw if isinstance(new_raw, bytes) else b""
        raw_changed = isinstance(new_raw, bytes) and (not isinstance(cur_raw, (bytes, bytearray)) or new_raw != bytes(cur_raw))

        if not dry_run:
            if changed or raw_changed:
                con.execute(
                    "UPDATE conversation_summaries SET title=?, preview=?, project_id=?, workspace_uris=?, raw_summary=? WHERE conversation_id=?",
                    (new_title, new_title, new_pid, new_uris_json, new_raw, cid),
                )
            try:
                con.execute(
                    "UPDATE conversations_fts SET archived=? WHERE conversation_id=?",
                    (1 if des["archived"] else 0, cid),
                )
            except Exception:
                pass
            # Update per-conversation DB trajectory_metadata_blob
            cdb = conv_dir / f"{cid}.db"
            if (changed or raw_changed) and cdb.is_file():
                try:
                    ccon = sqlite3.connect(str(cdb), timeout=8.0)
                    trow = ccon.execute("SELECT data FROM trajectory_metadata_blob WHERE id='main'").fetchone()
                    if trow and isinstance(trow[0], (bytes, bytearray)):
                        ntmb = _rewrite_tmb_blob(bytes(trow[0]), new_cwd, new_pid)
                        ccon.execute("BEGIN IMMEDIATE")
                        ccon.execute("UPDATE trajectory_metadata_blob SET data=? WHERE id='main'", (ntmb,))
                        ccon.commit()
                    ccon.close()
                except Exception:
                    pass
            # Update annotations/<cid>.pbtxt (title + archived)
            _update_pbtxt(ann_dir / f"{cid}.pbtxt", new_title, des["archived"])

    if not dry_run:
        con.commit()
    con.close()

    # 5. Wire-safely update agyhub_summaries_proto.pb so Antigravity reads the exact updated map on next launch!
    pb_updated = 0
    if pb_path.is_file():
        pb_fields = _pb_decode_fields(pb_path.read_bytes())
        new_pb_fields = []
        seen_pb_cids: set[str] = set()
        for fn, wt, val in pb_fields:
            if fn == 1 and wt == 2:
                entry_fields = _pb_decode_fields(val)
                ecid = ""
                for efn, ewt, eval_ in entry_fields:
                    if efn == 1 and ewt == 2:
                        ecid = eval_.decode("utf-8", errors="ignore")
                if ecid:
                    seen_pb_cids.add(ecid)
                if ecid in updated_raw_by_cid and updated_raw_by_cid[ecid]:
                    new_entry = _pb_field_str(1, ecid) + _pb_field_bytes(2, updated_raw_by_cid[ecid])
                    new_pb_fields.append((1, 2, new_entry))
                    pb_updated += 1
                    continue
            new_pb_fields.append((fn, wt, val))
        for ecid, raw_pb in updated_raw_by_cid.items():
            if raw_pb and ecid not in seen_pb_cids:
                new_pb_fields.append((1, 2, _pb_field_str(1, ecid) + _pb_field_bytes(2, raw_pb)))
                seen_pb_cids.add(ecid)
                pb_updated += 1
        if not dry_run:
            pb_path.write_bytes(_pb_encode_fields(new_pb_fields))

    mode = "DRY-RUN" if dry_run else "APPLIED"
    print(f"[{mode}] Antigravity conversations reconciled: total={len(ag_desired)} | rebound/renamed={rebound_cnt} | archived={archived_cnt} | pb_entries_updated={pb_updated}")
    if not dry_run:
        print("\n完成！现在可以重新打开 Antigravity，左侧 Projects 将与 Harness 控制台 100% 同步一致！")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--include-empty", action="store_true", help="Also create AG sidebar entries for projects with 0 active AG conversations")
    args = parser.parse_args()
    reconcile(dry_run=args.dry_run, force=args.force, include_empty=args.include_empty)
