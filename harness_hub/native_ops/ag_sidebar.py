"""Antigravity Desktop sidebar restore helpers (projects JSON + app_storage.json + summaries DB/pb)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from ..config import HUB_ROOT
from ..journal import snapshot_files
from ..native_sync import backup_sqlite_before_write
from ..paths import is_subpath, normalize_path
from .protobuf_utils import (
    _ag_annotations_dir,
    _ag_project_uris,
    _ag_projects_dir,
    _ag_summaries_proto_path,
    _find_or_create_ag_project,
    _pb_decode_fields,
    _pb_encode_fields,
    _to_file_uri,
)


def _unarchive_pbtxt(pbtxt_path: Path) -> None:
    if pbtxt_path.is_file():
        content = pbtxt_path.read_text(encoding="utf-8", errors="replace")
        new_content = re.sub(r"\barchived\s*:\s*(?:true|false)\s*", "", content)
        if new_content != content:
            pbtxt_path.write_text(new_content, encoding="utf-8")


def restore_ag_sidebar_project(
    cfg: dict[str, Any],
    target_path: str,
    label: str,
    *,
    old_path: str = "",
    parked_jsons: list[str] | None = None,
    op_id: str = "",
    snaps: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Restore a woke/active project into Antigravity's sidebar, app_storage.json, and summaries DB/pb."""
    norm_target = normalize_path(target_path)
    norm_old = normalize_path(old_path) if old_path else ""
    if not norm_target:
        return {"ok": False, "project_id": "", "restored_jsons": 0, "unarchived_convs": 0, "app_storage_added": False}

    ag_park_dir = Path(HUB_ROOT) / "data" / "inactive_ag_projects"
    ag_proj_dir = _ag_projects_dir()
    ag_proj_dir.mkdir(parents=True, exist_ok=True)
    target_uri = _to_file_uri(norm_target, encode_colon=True)
    folder_low = Path(norm_target).name.lower()

    restored_pids: list[str] = []
    restored_jsons = 0

    # 1. Restore explicitly recorded parked JSONs + scan inactive_ag_projects for any matching JSON
    candidate_files: list[Path] = []
    seen_names: set[str] = set()
    for fname in (parked_jsons or []):
        pfile = ag_park_dir / fname
        if pfile.is_file() and pfile.name not in seen_names:
            candidate_files.append(pfile)
            seen_names.add(pfile.name)

    if ag_park_dir.is_dir():
        for pfile in ag_park_dir.glob("*.json"):
            if pfile.name in seen_names:
                continue
            try:
                obj = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
                uris = _ag_project_uris(obj)
                matched = False
                for u in uris:
                    nu = normalize_path(u)
                    if (norm_old and is_subpath(nu, norm_old)) or is_subpath(nu, norm_target) or Path(nu).name.lower() == folder_low:
                        matched = True
                        break
                if matched:
                    candidate_files.append(pfile)
                    seen_names.add(pfile.name)
            except Exception:
                pass

    # Prefer keeping one canonical project JSON in ~/.gemini/config/projects and cleaning duplicate parked copies
    for idx, pfile in enumerate(candidate_files):
        try:
            obj = json.loads(pfile.read_text(encoding="utf-8", errors="ignore"))
            pid = str(obj.get("id") or pfile.stem)
            if idx == 0:
                obj["projectResources"] = {"resources": [{"folderUri": target_uri}]}
                if label and not obj.get("name"):
                    obj["name"] = label
                (ag_proj_dir / pfile.name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                restored_pids.append(pid)
                restored_jsons += 1
            pfile.unlink(missing_ok=True)
        except Exception:
            pass

    # Ensure a canonical Antigravity project JSON exists even if none was parked locally
    ag_pid = restored_pids[0] if restored_pids else _find_or_create_ag_project(norm_target, label)

    # 2. Add ag_pid to Antigravity app_storage.json (projectsOrder)
    app_storage_added = False
    try:
        from ..ag_offline_reconcile import _ag_app_storage_path, _pb_field_bytes, _pb_field_str, _rewrite_raw_summary

        st_path = _ag_app_storage_path()
        if st_path.is_file() and ag_pid:
            st_data = json.loads(st_path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(st_data, dict):
                order = st_data.get("projectsOrder")
                if not isinstance(order, list):
                    order = []
                if ag_pid not in order:
                    if op_id and snaps is not None:
                        snaps.extend(snapshot_files(op_id, [str(st_path)]))
                    order.insert(0, ag_pid)
                    st_data["projectsOrder"] = order
                    st_path.write_text(json.dumps(st_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    app_storage_added = True
    except Exception:
        _pb_field_bytes = None
        _pb_field_str = None
        _rewrite_raw_summary = None

    # 3. Re-attach conversations in conversation_summaries.db + conversations_fts + agyhub_summaries_proto.pb + pbtxt
    unarchived_convs = 0
    ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if ag_db and os.path.exists(ag_db) and ag_pid:
        try:
            con = sqlite3.connect(ag_db, timeout=10.0)
            rows = con.execute(
                "SELECT conversation_id, title, project_id, workspace_uris, raw_summary FROM conversation_summaries"
            ).fetchall()
            hit_ag: list[tuple[str, bytes]] = []
            for cid, cur_title, cur_pid, uris_json, cur_raw in rows:
                try:
                    uris = json.loads(uris_json or "[]")
                except Exception:
                    uris = []
                matched_uri = any(
                    u and (is_subpath(normalize_path(u), norm_target) or (norm_old and is_subpath(normalize_path(u), norm_old)))
                    for u in uris
                )
                if matched_uri:
                    new_raw = bytes(cur_raw) if isinstance(cur_raw, (bytes, bytearray)) else b""
                    if new_raw and _rewrite_raw_summary is not None:
                        try:
                            new_raw = _rewrite_raw_summary(new_raw, cur_title or "", "", ag_pid, False)
                        except Exception:
                            pass
                    hit_ag.append((str(cid), new_raw))
                    pbtxt = _ag_annotations_dir(cfg) / f"{cid}.pbtxt"
                    if op_id and snaps is not None and pbtxt.is_file():
                        snaps.extend(snapshot_files(op_id, [str(pbtxt)]))
                    _unarchive_pbtxt(pbtxt)

            if hit_ag:
                backup_sqlite_before_write(ag_db, tag="wake_proj_ag")
                con.execute("BEGIN IMMEDIATE")
                updated_raw_map: dict[str, bytes] = {}
                for cid, new_raw in hit_ag:
                    con.execute(
                        "UPDATE conversation_summaries SET project_id=?, raw_summary=? WHERE conversation_id=?",
                        (ag_pid, new_raw, cid),
                    )
                    try:
                        con.execute("UPDATE conversations_fts SET archived=0 WHERE conversation_id=?", (cid,))
                    except Exception:
                        pass
                    if new_raw:
                        updated_raw_map[cid] = new_raw
                con.commit()
                unarchived_convs = len(hit_ag)

                pb_path = _ag_summaries_proto_path(cfg)
                if pb_path.is_file() and updated_raw_map and _pb_field_str and _pb_field_bytes:
                    if op_id and snaps is not None:
                        snaps.extend(snapshot_files(op_id, [str(pb_path)]))
                    pb_fields = _pb_decode_fields(pb_path.read_bytes())
                    new_pb_fields = []
                    for fn, wt, val in pb_fields:
                        if fn == 1 and wt == 2:
                            ecid = ""
                            for efn, ewt, eval_ in _pb_decode_fields(val):
                                if efn == 1 and ewt == 2:
                                    ecid = eval_.decode("utf-8", errors="ignore")
                            if ecid in updated_raw_map:
                                new_pb_fields.append((1, 2, _pb_field_str(1, ecid) + _pb_field_bytes(2, updated_raw_map[ecid])))
                                continue
                        new_pb_fields.append((fn, wt, val))
                    pb_path.write_bytes(_pb_encode_fields(new_pb_fields))
            con.close()
        except Exception:
            pass

    return {
        "ok": True,
        "project_id": ag_pid,
        "restored_jsons": restored_jsons,
        "app_storage_added": app_storage_added,
        "unarchived_convs": unarchived_convs,
    }
