"""Project cloud bundle builder and non-destructive native restore engine."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters import read_conversation_messages, resolve_codex_rollout_path
from ..ag_offline_reconcile import _pb_field_bytes, _pb_field_str, _rewrite_raw_summary, _rewrite_tmb_blob
from ..extra_harnesses import _index_deepseek_zstd_paths, remap_single_deepseek_session
from ..merge_bundle import _encode_row_values, _sqlite_backup_to_temp
from ..native_ops.protobuf_utils import (
    _ag_project_uris,
    _ag_projects_dir,
    _find_or_create_ag_project,
    _pb_decode_fields,
    _pb_encode_fields,
    _to_file_uri,
    pb_rewrite_bytes,
)
from ..native_sync import (
    backup_sqlite_before_write,
    ensure_codex_config_trust,
    register_codex_project_and_thread_in_global_state,
)
from ..paths import is_subpath, normalize_path, path_key
from ..registry import update_project_metadata
from ..three_way_sync import _check_running_procs
from .helpers import (
    _HEAVY_BRAIN_EXTS,
    _detect_git_remote,
    _detect_provider_urls,
    _now_str,
    _project_cloud_slug,
    _resolve_ag_dirs,
    _resolve_cx_dirs,
    _resolve_dsh_dirs,
    _rewrite_ag_conv_db_inplace,
    _zstd,
    decode_row_dict,
    norm_path,
    pkey,
    rewrite_any_path,
)

def build_project_cloud_bundle(
    cfg: dict[str, Any],
    idx: dict[str, Any],
    proj: dict[str, Any],
    out_zip: Path,
    *,
    max_brain_file_bytes: int = 10 * 1024 * 1024,
) -> dict[str, Any]:
    """Package one project's native + portable sessions, .harness/MEMORY.md, and Git remote into bundle.zip."""
    proj_path = normalize_path(proj.get("path") or "")
    folder_name = proj.get("folder_name") or (Path(proj_path).name if proj_path else proj.get("id", "project"))
    display_name = proj.get("display_name") or folder_name
    root_group = proj.get("root_group") or (
        "Working Directory" if "\\working directory\\" in proj_path.lower() else "Project Directory"
    )
    if root_group not in ("Project Directory", "Working Directory"):
        root_group = "Working Directory" if proj.get("category") not in ("AI工具与开发", "自动化与爬虫") else "Project Directory"

    slug = proj.get("cloud_slug") or _project_cloud_slug(folder_name, proj.get("id", ""))
    git_remote_url, git_branch = _detect_git_remote(proj_path)
    if not git_remote_url:
        git_remote_url = str(proj.get("git_remote_url") or "")
    if not git_branch:
        git_branch = str(proj.get("git_branch") or "")
    github_url, gitee_url = _detect_provider_urls(proj_path, {**proj, "git_remote_url": git_remote_url})

    convs = [
        c
        for c in (idx.get("conversations") or [])
        if c.get("project_id") == proj.get("id") and c.get("status") != "quarantined"
    ]
    ag_convs = [c for c in convs if c.get("harness") == "antigravity"]
    cx_convs = [c for c in convs if c.get("harness") == "codex"]
    ds_convs = [c for c in convs if c.get("harness") == "deepseek"]
    t3_convs = [c for c in convs if c.get("harness") == "t3code"]

    summaries_db, brain_dir, ann_dir, conv_dir, ag_pdir = _resolve_ag_dirs(cfg)
    _cx_dir, cx_db, _cx_sessions = _resolve_cx_dirs(cfg)
    _dsh_dir, ds_pc_dir, ds_sessions_dir, _ds_ws = _resolve_dsh_dirs(cfg)

    has_memory = False
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hh_cloud_pkg_") as td:
        td_path = Path(td)
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            # 1. Project metadata + MEMORY.md + HANDOFF.md
            proj_meta = {
                "slug": slug,
                "display_name": display_name,
                "folder_name": folder_name,
                "root_group": root_group,
                "category": proj.get("category") or "未分类",
                "tags": proj.get("tags") or [],
                "summary": proj.get("summary") or "",
                "git_remote_url": git_remote_url,
                "git_branch": git_branch,
                "github_url": github_url,
                "gitee_url": gitee_url,
                "cloud_slug": slug,
            }
            zf.writestr("project_meta/project.json", json.dumps(proj_meta, ensure_ascii=False, indent=2))

            if proj_path and os.path.isdir(proj_path):
                for fname in ("MEMORY.md", "HANDOFF.md", "HANDOFF_PROMPT.md"):
                    fp = Path(proj_path) / ".harness" / fname
                    if fp.is_file():
                        zf.write(str(fp), f"project_meta/{fname}")
                        if fname == "MEMORY.md":
                            has_memory = True

            # 2. Portable normalized transcripts
            for c in convs:
                try:
                    msgs = read_conversation_messages(cfg, c["uid"], max_messages=0)
                    portable_obj = {
                        "uid": c["uid"],
                        "harness": c["harness"],
                        "native_id": c["native_id"],
                        "title": c.get("title") or "",
                        "updated_at": c.get("updated_at") or "",
                        "updated_ts": c.get("updated_ts") or 0,
                        "messages": msgs,
                    }
                    zf.writestr(
                        f"portable/{c['harness']}_{c['native_id']}.json",
                        json.dumps(portable_obj, ensure_ascii=False),
                    )
                except Exception:
                    pass

            # 3. Native Antigravity payload
            ag_cids = [c["native_id"] for c in ag_convs if c.get("native_id")]
            if ag_pdir.is_dir() and proj_path:
                pk_target = path_key(proj_path)
                for idx_jp, jp in enumerate(sorted(ag_pdir.glob("*.json"))):
                    try:
                        obj = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                        if any(pkey(u) == pk_target for u in _ag_project_uris(obj)):
                            zf.writestr(f"native/antigravity/projects/{jp.name}", json.dumps(obj, ensure_ascii=False, indent=2))
                            if idx_jp >= 0:
                                break
                    except Exception:
                        pass

            if ag_cids and summaries_db.is_file():
                tmp_sdb = _sqlite_backup_to_temp(summaries_db, td_path, "ag_summaries.db")
                con = sqlite3.connect(str(tmp_sdb))
                try:
                    cols = [c[1] for c in con.execute("PRAGMA table_info(conversation_summaries)").fetchall()]
                    qmarks = ",".join("?" for _ in ag_cids)
                    raw_rows = con.execute(
                        f"SELECT {','.join(cols)} FROM conversation_summaries WHERE conversation_id IN ({qmarks})",
                        ag_cids,
                    ).fetchall()
                    encoded_rows = [_encode_row_values(cols, r) for r in raw_rows]
                    parents_rows = []
                    tbls = {t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "conversation_parents" in tbls:
                        for pr in con.execute(
                            f"SELECT conversation_id, parent_id FROM conversation_parents WHERE conversation_id IN ({qmarks})",
                            ag_cids,
                        ).fetchall():
                            parents_rows.append({"conversation_id": pr[0], "parent_id": pr[1]})
                    zf.writestr(
                        "native/antigravity/summaries.json",
                        json.dumps({"rows": encoded_rows, "parents": parents_rows}, ensure_ascii=False),
                    )
                finally:
                    con.close()

            for cid in ag_cids:
                ann = ann_dir / f"{cid}.pbtxt"
                if ann.is_file():
                    zf.write(str(ann), f"native/antigravity/annotations/{cid}.pbtxt")
                cdb = conv_dir / f"{cid}.db"
                if cdb.is_file():
                    tmp_cdb = _sqlite_backup_to_temp(cdb, td_path, f"conv_{cid}.db")
                    zf.write(str(tmp_cdb), f"native/antigravity/conv_dbs/{cid}.db")
                cpb = conv_dir / f"{cid}.pb"
                if cpb.is_file():
                    zf.write(str(cpb), f"native/antigravity/conv_pbs/{cid}.pb")
                bdir = brain_dir / cid
                if bdir.is_dir():
                    for bp in bdir.rglob("*"):
                        if not bp.is_file():
                            continue
                        try:
                            sz = bp.stat().st_size
                        except OSError:
                            continue
                        ext = bp.suffix.lower()
                        if ext in _HEAVY_BRAIN_EXTS and sz > 2 * 1024 * 1024:
                            continue
                        if sz > max_brain_file_bytes:
                            continue
                        rel_b = bp.relative_to(brain_dir).as_posix()
                        zf.write(str(bp), f"native/antigravity/brain/{rel_b}")

            # 4. Native Codex payload
            cx_tids = [c["native_id"] for c in cx_convs if c.get("native_id")]
            if cx_tids and cx_db.is_file():
                tmp_cxdb = _sqlite_backup_to_temp(cx_db, td_path, "codex_state.db")
                con = sqlite3.connect(str(tmp_cxdb))
                try:
                    cols = [c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()]
                    qmarks = ",".join("?" for _ in cx_tids)
                    raw_rows = con.execute(
                        f"SELECT {','.join(cols)} FROM threads WHERE id IN ({qmarks})",
                        cx_tids,
                    ).fetchall()
                    encoded_threads: list[dict[str, Any]] = []
                    for row in raw_rows:
                        d = _encode_row_values(cols, row)
                        tid = str(d.get("id") or "")
                        rp = resolve_codex_rollout_path(str(d.get("rollout_path") or ""), thread_id=tid, cfg=cfg)
                        if rp and os.path.isfile(rp):
                            raw_roll = Path(rp).read_bytes()
                            is_zst = rp.lower().endswith((".zst", ".zstd")) or raw_roll.startswith(b"\x28\xb5\x2f\xfd")
                            if is_zst and _zstd is not None:
                                try:
                                    raw_roll = _zstd.decompress(raw_roll)
                                    is_zst = False
                                except Exception:
                                    pass
                            arc = f"native/codex/sessions/{tid}.jsonl.zst" if is_zst else f"native/codex/sessions/{tid}.jsonl"
                            zf.writestr(arc, raw_roll)
                            d["_bundle_rollout_rel"] = arc
                        encoded_threads.append(d)
                    zf.writestr(
                        "native/codex/threads.json",
                        json.dumps({"rows": encoded_threads}, ensure_ascii=False),
                    )
                finally:
                    con.close()

            # 5. Native DeepSeek payload
            ds_sids = [c["native_id"] for c in ds_convs if c.get("native_id")]
            if ds_sids:
                zstd_map = _index_deepseek_zstd_paths(str(ds_sessions_dir))
                for sid in ds_sids:
                    pcf = ds_pc_dir / f"{sid}.json"
                    if pcf.is_file():
                        zf.write(str(pcf), f"native/deepseek/projcache/{sid}.json")
                    zp = zstd_map.get(sid)
                    if zp and zp.is_file():
                        zf.write(str(zp), f"native/deepseek/sessions/{sid}.json.zstd")

            # 6. Native T3 Code payload
            t3_tids = [c["native_id"] for c in t3_convs if c.get("native_id")]
            if t3_tids:
                from .t3code_adapter import export_t3code_project_bundle
                t3_bundle = export_t3code_project_bundle(cfg, t3_tids)
                if t3_bundle:
                    zf.writestr(
                        "native/t3code/project_threads.json",
                        json.dumps(t3_bundle, ensure_ascii=False),
                    )

            manifest = {
                "version": 1,
                "slug": slug,
                "display_name": display_name,
                "folder_name": folder_name,
                "root_group": root_group,
                "category": proj.get("category") or "未分类",
                "tags": proj.get("tags") or [],
                "summary": proj.get("summary") or "",
                "git_remote_url": git_remote_url,
                "git_branch": git_branch,
                "github_url": github_url,
                "gitee_url": gitee_url,
                "source_host": socket.gethostname(),
                "source_path": proj_path,
                "source_home": normalize_path(str(Path.home())),
                "updated_at": _now_str(),
                "has_memory": has_memory,
                "counts": {
                    "total": len(convs),
                    "antigravity": len(ag_convs),
                    "codex": len(cx_convs),
                    "deepseek": len(ds_convs),
                    "t3code": len(t3_convs),
                },
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    manifest["bundle_bytes"] = out_zip.stat().st_size if out_zip.is_file() else 0
    return manifest


def _resolve_target_base_root(cfg: dict[str, Any], explicit_target_root: str = "") -> str:
    if explicit_target_root and explicit_target_root.strip():
        return normalize_path(explicit_target_root.strip())
    for r in cfg.get("workspace_roots") or []:
        rn = normalize_path(str(r))
        low = rn.lower().replace("/", "\\")
        if low.endswith("\\project directory") or low.endswith("\\working directory"):
            return str(Path(rn).parent)
    if cfg.get("workspace_roots"):
        return str(Path(normalize_path(str(cfg["workspace_roots"][0]))).parent)
    return normalize_path(str(Path.home() / "Harness"))


def _init_ag_summaries_db_if_needed(db_path: Path) -> None:
    if db_path.is_file():
        return
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS conversation_summaries (
                conversation_id TEXT PRIMARY KEY,
                title TEXT,
                preview TEXT,
                step_count INTEGER,
                last_modified_time TEXT,
                workspace_uris TEXT,
                status TEXT,
                source TEXT,
                project_id TEXT,
                agent_name TEXT,
                parent_conversation_id TEXT,
                nesting_depth INTEGER,
                battle_id TEXT,
                winning_conversation_id TEXT,
                not_fully_idle INTEGER,
                killed INTEGER,
                last_user_input_time TEXT,
                last_user_input_step_index INTEGER,
                app_data_dir TEXT,
                raw_summary BLOB,
                group_id TEXT
            )
            """
        )
        con.commit()
    finally:
        con.close()


def _init_codex_state_db_if_needed(db_path: Path) -> None:
    if db_path.is_file():
        return
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT,
                created_at_ms INTEGER,
                updated_at_ms INTEGER
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS project_roots (
                project_id TEXT,
                position INTEGER,
                path TEXT,
                PRIMARY KEY (project_id, position)
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS threads (
                id TEXT PRIMARY KEY,
                rollout_path TEXT,
                created_at INTEGER,
                updated_at INTEGER,
                source TEXT,
                model_provider TEXT,
                cwd TEXT,
                title TEXT,
                sandbox_policy TEXT,
                approval_mode TEXT,
                tokens_used INTEGER,
                has_user_event INTEGER,
                archived INTEGER,
                archived_at INTEGER,
                git_sha TEXT,
                git_branch TEXT,
                git_origin_url TEXT,
                cli_version TEXT,
                first_user_message TEXT,
                agent_nickname TEXT,
                agent_role TEXT,
                memory_mode TEXT,
                model TEXT,
                reasoning_effort TEXT,
                project_id TEXT
            )
            """
        )
        con.commit()
    finally:
        con.close()


def restore_project_cloud_bundle(
    cfg: dict[str, Any],
    bundle_zip: Path,
    *,
    target_root: str = "",
    target_harnesses: list[str] | None = None,
    create_empty_dir: bool = True,
    skip_registry_save: bool = False,
) -> dict[str, Any]:
    """Restore a downloaded project bundle into an auto-created empty folder + local native Harnesses."""
    if not bundle_zip.is_file():
        raise FileNotFoundError(f"云端包文件不存在: {bundle_zip}")

    selected_h = {str(h).strip().lower() for h in (target_harnesses or ["antigravity", "codex", "deepseek", "t3code"])}
    warnings: list[str] = []
    restored = {"antigravity": 0, "codex": 0, "deepseek": 0, "t3code": 0}
    skipped = {"antigravity": 0, "codex": 0, "deepseek": 0, "t3code": 0}

    with zipfile.ZipFile(bundle_zip, "r") as zf:
        names = set(zf.namelist())
        if "manifest.json" not in names:
            raise ValueError("云端包缺少 manifest.json")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))

        folder_name = manifest.get("folder_name") or manifest.get("slug") or "restored_project"
        display_name = manifest.get("display_name") or folder_name
        root_group = manifest.get("root_group") or "Project Directory"
        if root_group not in ("Project Directory", "Working Directory"):
            root_group = "Project Directory"

        base_root = _resolve_target_base_root(cfg, target_root)
        target_path = normalize_path(str(Path(base_root) / root_group / folder_name))
        created_empty_dir = False
        if create_empty_dir and not os.path.isdir(target_path):
            Path(target_path).mkdir(parents=True, exist_ok=True)
            created_empty_dir = True

        # Ensure workspace_root parent is visible in cfg workspace_roots if user chose a custom root
        target_parent_root = normalize_path(str(Path(base_root) / root_group))
        if os.path.isdir(target_path):
            hdir = Path(target_path) / ".harness"
            hdir.mkdir(parents=True, exist_ok=True)
            for fname in ("MEMORY.md", "HANDOFF.md", "HANDOFF_PROMPT.md"):
                arc = f"project_meta/{fname}"
                dst_f = hdir / fname
                if arc in names and not dst_f.exists():
                    dst_f.write_bytes(zf.read(arc))

        meta_fields = {
            "display_name": display_name,
            "category": manifest.get("category") or "未分类",
            "tags": manifest.get("tags") or [],
            "summary": manifest.get("summary") or "",
            "git_remote_url": manifest.get("git_remote_url") or "",
            "git_branch": manifest.get("git_branch") or "",
            "cloud_slug": manifest.get("slug") or "",
            "status": "active",
        }
        if not skip_registry_save:
            update_project_metadata(target_path, meta_fields, sync_to_folder=os.path.isdir(target_path))
        elif os.path.isdir(target_path):
            pj = Path(target_path) / ".harness" / "project.json"
            pj.write_text(json.dumps(meta_fields, ensure_ascii=False, indent=2), encoding="utf-8")

        replacements: list[tuple[str, str]] = []
        src_path = normalize_path(str(manifest.get("source_path") or ""))
        if src_path and pkey(src_path) != pkey(target_path):
            replacements.append((src_path, target_path))
        src_home = normalize_path(str(manifest.get("source_home") or ""))
        dst_home = normalize_path(str(Path.home()))
        if src_home and pkey(src_home) != pkey(dst_home):
            replacements.append((src_home, dst_home))

        # ------------------------------------------------------------------
        # 1. Antigravity non-destructive restore
        # ------------------------------------------------------------------
        if "antigravity" in selected_h:
            summaries_db, brain_dir, ann_dir, conv_dir, ag_pdir = _resolve_ag_dirs(cfg)
            ag_pdir.mkdir(parents=True, exist_ok=True)
            ag_pid = ""
            if ag_pdir == Path.home() / ".gemini" / "config" / "projects":
                try:
                    ag_pid, _ = _find_or_create_ag_project(target_path, display_name, f"cloud_{int(time.time())}", [])
                except Exception:
                    ag_pid = ""
            else:
                pk_target = pkey(target_path)
                for jp in sorted(ag_pdir.glob("*.json")):
                    try:
                        obj = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                        if any(pkey(u) == pk_target for u in _ag_project_uris(obj)):
                            ag_pid = str(obj.get("id") or jp.stem)
                            break
                    except Exception:
                        pass
                if not ag_pid:
                    ag_pid = str(uuid.uuid4())
                    (ag_pdir / f"{ag_pid}.json").write_text(
                        json.dumps(
                            {
                                "id": ag_pid,
                                "name": display_name,
                                "projectResources": {"resources": [{"folderUri": _to_file_uri(target_path, encode_colon=True)}]},
                                "permissionGrants": {"v2Migrated": True},
                                "settings": {},
                                "isWorkspaceOnly": False,
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                        + "\n",
                        encoding="utf-8",
                    )

            for name in names:
                if name.startswith("native/antigravity/annotations/") and not name.endswith("/"):
                    dst_a = ann_dir / Path(name).name
                    if not dst_a.exists():
                        dst_a.parent.mkdir(parents=True, exist_ok=True)
                        dst_a.write_bytes(zf.read(name))
                elif name.startswith("native/antigravity/brain/") and not name.endswith("/"):
                    sub = name[len("native/antigravity/brain/") :]
                    dst_b = brain_dir / sub
                    if not dst_b.exists():
                        dst_b.parent.mkdir(parents=True, exist_ok=True)
                        dst_b.write_bytes(zf.read(name))
                elif name.startswith("native/antigravity/conv_dbs/") and not name.endswith("/"):
                    dst_db = conv_dir / Path(name).name
                    if not dst_db.exists():
                        dst_db.parent.mkdir(parents=True, exist_ok=True)
                        dst_db.write_bytes(zf.read(name))
                        _rewrite_ag_conv_db_inplace(
                            dst_db,
                            replacements,
                            target_path=target_path,
                            ag_pid=ag_pid,
                        )
                elif name.startswith("native/antigravity/conv_pbs/") and not name.endswith("/"):
                    dst_pb = conv_dir / Path(name).name
                    if not dst_pb.exists():
                        raw_pb = zf.read(name)
                        if replacements:
                            raw_pb, _ = pb_rewrite_bytes(
                                raw_pb,
                                lambda _fp, s: rewrite_any_path(s, replacements) if s.lower().startswith("file://") else None,
                            )
                        dst_pb.parent.mkdir(parents=True, exist_ok=True)
                        dst_pb.write_bytes(raw_pb)

            if "native/antigravity/summaries.json" in names:
                sum_data = json.loads(zf.read("native/antigravity/summaries.json").decode("utf-8"))
                rows = sum_data.get("rows") or []
                parents = sum_data.get("parents") or []
                is_real_ag_db = summaries_db.parent == Path.home() / ".gemini" / "antigravity"
                upserted_proto_entries: dict[str, bytes] = {}
                if rows:
                    _init_ag_summaries_db_if_needed(summaries_db)
                    if is_real_ag_db:
                        backup_sqlite_before_write(str(summaries_db), tag="cloud_pull")
                    con = sqlite3.connect(str(summaries_db), timeout=10.0)
                    try:
                        target_cols = [c[1] for c in con.execute("PRAGMA table_info(conversation_summaries)").fetchall()]
                        fts_cols = {c[1] for c in con.execute("PRAGMA table_info(conversations_fts)").fetchall()}
                        existing_ids = {r[0] for r in con.execute("SELECT conversation_id FROM conversation_summaries").fetchall()}
                        con.execute("BEGIN IMMEDIATE")
                        for raw_r in rows:
                            r = decode_row_dict(raw_r)
                            cid = str(r.get("conversation_id") or "")
                            if not cid or cid in existing_ids:
                                skipped["antigravity"] += 1
                                continue
                            r["workspace_uris"] = json.dumps([_to_file_uri(target_path, encode_colon=True)], ensure_ascii=False)
                            if ag_pid and "project_id" in target_cols:
                                r["project_id"] = ag_pid
                            rb = r.get("raw_summary")
                            if isinstance(rb, (bytes, bytearray)) and rb:
                                cur_rb = bytes(rb)
                                if replacements:
                                    cur_rb, _ = pb_rewrite_bytes(
                                        cur_rb,
                                        lambda _fp, s: rewrite_any_path(s, replacements) if s.lower().startswith("file://") else None,
                                    )
                                try:
                                    cur_rb = _rewrite_raw_summary(
                                        cur_rb,
                                        str(r.get("title") or ""),
                                        target_path,
                                        ag_pid,
                                        archived=False,
                                    )
                                except Exception:
                                    pass
                                r["raw_summary"] = cur_rb
                            if r.get("app_data_dir") not in ("antigravity", "antigravity-cli"):
                                r["app_data_dir"] = "antigravity"

                            insert_cols = [c for c in target_cols if c in r]
                            sql = (
                                f"INSERT OR IGNORE INTO conversation_summaries ({','.join(insert_cols)}) "
                                f"VALUES ({','.join('?' for _ in insert_cols)})"
                            )
                            cur = con.execute(sql, [r[c] for c in insert_cols])
                            if cur.rowcount > 0:
                                restored["antigravity"] += 1
                                existing_ids.add(cid)
                                if isinstance(r.get("raw_summary"), (bytes, bytearray)) and r["raw_summary"]:
                                    upserted_proto_entries[cid] = bytes(r["raw_summary"])
                                if fts_cols:
                                    try:
                                        con.execute("DELETE FROM conversations_fts WHERE conversation_id = ?", (cid,))
                                        title_s = str(r.get("title") or "")
                                        preview_s = str(r.get("preview") or title_s)
                                        if "chunk_index" in fts_cols:
                                            step_cnt = int(r.get("step_count") or 0)
                                            last_mod = str(r.get("last_modified_time") or "")
                                            con.execute(
                                                """
                                                INSERT INTO conversations_fts (
                                                    conversation_id, chunk_index, chunk_first_step, chunk_last_step,
                                                    last_modified_time, step_count, last_step_created_at, archived,
                                                    user_step_byte_offsets, agent_step_byte_offsets,
                                                    title, workspace, project, user_body, agent_body
                                                ) VALUES (?, 0, 0, ?, ?, ?, ?, 0, '[]', '[]', ?, ?, ?, ?, ?)
                                                """,
                                                (
                                                    cid,
                                                    max(0, step_cnt - 1),
                                                    last_mod,
                                                    step_cnt,
                                                    last_mod,
                                                    title_s,
                                                    target_path,
                                                    display_name,
                                                    title_s,
                                                    preview_s,
                                                ),
                                            )
                                        elif "preview" in fts_cols:
                                            con.execute(
                                                "INSERT INTO conversations_fts (conversation_id, title, preview) VALUES (?, ?, ?)",
                                                (cid, title_s, preview_s),
                                            )
                                    except Exception:
                                        pass
                            else:
                                skipped["antigravity"] += 1
                        if parents:
                            tbls = {t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                            if "conversation_parents" in tbls:
                                con.executemany(
                                    "INSERT OR IGNORE INTO conversation_parents (conversation_id, parent_id) VALUES (?, ?)",
                                    [(p["conversation_id"], p["parent_id"]) for p in parents if p.get("conversation_id") and p.get("parent_id")],
                                )
                        con.commit()
                    finally:
                        con.close()

                    proto_path = summaries_db.parent / "agyhub_summaries_proto.pb"
                    if upserted_proto_entries and (proto_path.is_file() or is_real_ag_db):
                        try:
                            if is_real_ag_db and proto_path.is_file():
                                backup_sqlite_before_write(str(proto_path), tag="cloud_pull_proto")
                            pb_fields = _pb_decode_fields(proto_path.read_bytes()) if proto_path.is_file() else []
                            out_pb_fields: list[tuple[int, int, Any]] = []
                            seen_pb_cids: set[str] = set()
                            for fn, wt, val in pb_fields:
                                if fn == 1 and wt == 2:
                                    ecid = ""
                                    try:
                                        for efn, ewt, eval_ in _pb_decode_fields(val):
                                            if efn == 1 and ewt == 2:
                                                ecid = eval_.decode("utf-8", errors="ignore")
                                    except Exception:
                                        pass
                                    if ecid in upserted_proto_entries:
                                        if ecid not in seen_pb_cids:
                                            out_pb_fields.append(
                                                (1, 2, _pb_field_str(1, ecid) + _pb_field_bytes(2, upserted_proto_entries[ecid]))
                                            )
                                            seen_pb_cids.add(ecid)
                                        continue
                                out_pb_fields.append((fn, wt, val))
                            for ecid, raw_pb in upserted_proto_entries.items():
                                if ecid not in seen_pb_cids:
                                    out_pb_fields.append((1, 2, _pb_field_str(1, ecid) + _pb_field_bytes(2, raw_pb)))
                                    seen_pb_cids.add(ecid)
                            proto_path.write_bytes(_pb_encode_fields(out_pb_fields))
                        except Exception:
                            pass

                    if is_real_ag_db and restored["antigravity"] > 0:
                        if _check_running_procs(("Antigravity.exe", "language_server.exe", "language_server_windows_x64.exe")):
                            warnings.append(
                                "Antigravity 正在运行，侧边栏仅读取启动时的内存索引。请彻底退出 Antigravity（含后台进程）后重新打开；若退出时被旧缓存覆盖，请关闭 Antigravity 后运行「同步到Antigravity侧边栏（请先关闭Antigravity）.bat」"
                            )

        # ------------------------------------------------------------------
        # 2. Codex non-destructive restore
        # ------------------------------------------------------------------
        if "codex" in selected_h and "native/codex/threads.json" in names:
            cx_dir, cx_db, cx_sessions = _resolve_cx_dirs(cfg)
            is_real_codex_db = cx_dir == Path.home() / ".codex"
            cx_locked = is_real_codex_db and bool(_check_running_procs(("Codex.exe", "codex.exe")))
            cx_data = json.loads(zf.read("native/codex/threads.json").decode("utf-8"))
            t_rows = cx_data.get("rows") or []

            if cx_locked and t_rows:
                skipped["codex"] += len(t_rows)
                warnings.append("Codex 客户端正在运行中，已跳过 Codex SQLite 写入以防锁冲突（关闭 Codex 后可重拉补充）")
            elif t_rows:
                rollout_dests: dict[str, str] = {}
                for raw_r in t_rows:
                    tid = str(raw_r.get("id") or "")
                    arc = str(raw_r.get("_bundle_rollout_rel") or f"native/codex/sessions/{tid}.jsonl")
                    if not tid or arc not in names:
                        continue
                    dst_roll = cx_sessions / "cloud_pulled" / f"rollout-{tid}.jsonl"
                    rollout_dests[tid] = normalize_path(str(dst_roll))
                    if dst_roll.exists():
                        continue
                    raw_bytes = zf.read(arc)
                    if (arc.lower().endswith((".zst", ".zstd")) or raw_bytes.startswith(b"\x28\xb5\x2f\xfd")) and _zstd is not None:
                        try:
                            raw_bytes = _zstd.decompress(raw_bytes)
                        except Exception:
                            pass
                    raw_txt = raw_bytes.decode("utf-8", errors="ignore")
                    out_lines: list[str] = []
                    for ln in raw_txt.splitlines():
                        if not ln.strip():
                            continue
                        try:
                            obj = json.loads(ln)
                            if obj.get("type") in ("session_meta", "turn_context") and isinstance(obj.get("payload"), dict):
                                obj["payload"]["cwd"] = target_path
                                out_lines.append(json.dumps(obj, ensure_ascii=False))
                                continue
                        except Exception:
                            pass
                        out_lines.append(ln)
                    dst_roll.parent.mkdir(parents=True, exist_ok=True)
                    dst_roll.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

                _init_codex_state_db_if_needed(cx_db)
                if is_real_codex_db:
                    backup_sqlite_before_write(str(cx_db), tag="cloud_pull")
                con = sqlite3.connect(str(cx_db), timeout=10.0)
                inserted_tids: list[str] = []
                cx_pid = ""
                try:
                    tbls = {t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    target_cols = [c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()]
                    existing_tids = {row[0] for row in con.execute("SELECT id FROM threads").fetchall()}
                    con.execute("BEGIN IMMEDIATE")
                    # Find or create project_id in state_5.sqlite
                    if "project_roots" in tbls and "projects" in tbls:
                        pk_target = path_key(target_path)
                        for pid_row, rpath in con.execute("SELECT project_id, path FROM project_roots").fetchall():
                            if path_key(normalize_path(rpath or "")) == pk_target:
                                cx_pid = pid_row
                                break
                        if not cx_pid:
                            cx_pid = str(uuid.uuid4())
                            now_ms = int(time.time() * 1000)
                            con.execute(
                                "INSERT OR IGNORE INTO projects (id, name, created_at_ms, updated_at_ms) VALUES (?, ?, ?, ?)",
                                (cx_pid, display_name, now_ms, now_ms),
                            )
                            con.execute(
                                "INSERT OR IGNORE INTO project_roots (project_id, position, path) VALUES (?, ?, ?)",
                                (cx_pid, 0, target_path),
                            )

                    for raw_r in t_rows:
                        r = decode_row_dict(raw_r)
                        tid = str(r.get("id") or "")
                        if not tid or tid in existing_tids:
                            skipped["codex"] += 1
                            continue
                        r["cwd"] = target_path
                        if tid in rollout_dests:
                            rp = rollout_dests[tid]
                            r["rollout_path"] = ("\\\\?\\" + rp) if (os.name == "nt" and len(rp) >= 2 and rp[1] == ":") else rp
                        if "project_id" in target_cols and cx_pid:
                            r["project_id"] = cx_pid
                        insert_cols = [c for c in target_cols if c in r]
                        sql = (
                            f"INSERT OR IGNORE INTO threads ({','.join(insert_cols)}) "
                            f"VALUES ({','.join('?' for _ in insert_cols)})"
                        )
                        cur = con.execute(sql, [r[c] for c in insert_cols])
                        if cur.rowcount > 0:
                            restored["codex"] += 1
                            existing_tids.add(tid)
                            inserted_tids.append(tid)
                        else:
                            skipped["codex"] += 1
                    con.commit()
                finally:
                    con.close()

                if cx_pid:
                    try:
                        register_codex_project_and_thread_in_global_state(
                            codex_dir=cx_dir,
                            project_id=cx_pid,
                            project_name=display_name,
                            cwd=target_path,
                            thread_id=inserted_tids[-1] if inserted_tids else "",
                        )
                        ensure_codex_config_trust([target_path], codex_dir=cx_dir)
                    except Exception:
                        pass

        # ------------------------------------------------------------------
        # 3. DeepSeek non-destructive restore
        # ------------------------------------------------------------------
        if "deepseek" in selected_h:
            dsh_dir, ds_pc_dir, ds_sessions_dir, ds_ws_path = _resolve_dsh_dirs(cfg)
            pc_entries = [n for n in names if n.startswith("native/deepseek/projcache/") and n.endswith(".json")]
            zstd_entries = {
                Path(n).name.replace(".json.zstd", ""): n
                for n in names
                if n.startswith("native/deepseek/sessions/") and n.endswith(".json.zstd")
            }
            existing_zstd = _index_deepseek_zstd_paths(str(ds_sessions_dir))
            restored_sids: list[str] = []

            for arc_pc in pc_entries:
                sid = Path(arc_pc).stem
                dst_pc = ds_pc_dir / f"{sid}.json"
                if dst_pc.exists():
                    skipped["deepseek"] += 1
                    continue
                dst_pc.parent.mkdir(parents=True, exist_ok=True)
                dst_pc.write_bytes(zf.read(arc_pc))
                if sid in zstd_entries and sid not in existing_zstd:
                    dst_z = ds_sessions_dir / "cloud_pulled" / f"{sid}.json.zstd"
                    dst_z.parent.mkdir(parents=True, exist_ok=True)
                    dst_z.write_bytes(zf.read(zstd_entries[sid]))
                remap_single_deepseek_session(cfg, sid, target_path)
                restored["deepseek"] += 1
                restored_sids.append(sid)

            # Fallback for .zstd-only DeepSeek sessions
            seen_pc_sids = {Path(n).stem for n in pc_entries}
            for sid, arc_z in zstd_entries.items():
                if sid in seen_pc_sids or sid in existing_zstd:
                    continue
                dst_z = ds_sessions_dir / "cloud_pulled" / f"{sid}.json.zstd"
                dst_z.parent.mkdir(parents=True, exist_ok=True)
                dst_z.write_bytes(zf.read(arc_z))
                remap_single_deepseek_session(cfg, sid, target_path)
                restored["deepseek"] += 1
                restored_sids.append(sid)

            if restored_sids:
                try:
                    ws = (
                        json.loads(ds_ws_path.read_text(encoding="utf-8", errors="ignore"))
                        if ds_ws_path.is_file()
                        else {
                            "unit": {"name": "workspace", "version": 2},
                            "global": {"initialized": True, "workspaceIds": [], "archivedSessionIds": [], "pinnedSessionIds": []},
                            "tables": {"workspaces": {}},
                        }
                    )
                    g = ws.setdefault("global", {})
                    ws_ids = list(g.get("workspaceIds") or [])
                    wmap = ws.setdefault("tables", {}).setdefault("workspaces", {})
                    pk_target = path_key(target_path)
                    found_wid = ""
                    for wid, wobj in wmap.items():
                        if isinstance(wobj, dict) and path_key(normalize_path(str(wobj.get("path") or ""))) == pk_target:
                            found_wid = wid
                            break
                    now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
                    if not found_wid:
                        found_wid = str(uuid.uuid4())
                        wmap[found_wid] = {
                            "path": target_path,
                            "title": display_name,
                            "sessionIds": list(restored_sids),
                            "createdAt": now_iso,
                            "updatedAt": now_iso,
                        }
                    else:
                        cur_sids = list(wmap[found_wid].get("sessionIds") or [])
                        for sid in restored_sids:
                            if sid not in cur_sids:
                                cur_sids.append(sid)
                        wmap[found_wid]["sessionIds"] = cur_sids
                        wmap[found_wid]["updatedAt"] = now_iso
                    if found_wid not in ws_ids:
                        ws_ids.append(found_wid)
                    g["workspaceIds"] = ws_ids
                    ds_ws_path.parent.mkdir(parents=True, exist_ok=True)
                    ds_ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass

        # ------------------------------------------------------------------
        # 4. T3 Code non-destructive restore
        # ------------------------------------------------------------------
        if "t3code" in selected_h and "native/t3code/project_threads.json" in names:
            try:
                from .t3code_adapter import restore_t3code_project_bundle
                t3_bundle = json.loads(zf.read("native/t3code/project_threads.json").decode("utf-8"))
                t3_res, t3_skip, t3_warns = restore_t3code_project_bundle(
                    cfg,
                    t3_bundle,
                    target_path=target_path,
                    display_name=display_name,
                )
                restored["t3code"] += t3_res
                skipped["t3code"] += t3_skip
                warnings.extend(t3_warns)
            except Exception as exc:
                warnings.append(f"T3 Code 还原跳过: {exc}")

    return {
        "ok": True,
        "slug": manifest.get("slug") or "",
        "display_name": display_name,
        "folder_name": folder_name,
        "root_group": root_group,
        "target_path": target_path,
        "target_parent_root": target_parent_root,
        "created_empty_dir": created_empty_dir,
        "git_remote_url": meta_fields["git_remote_url"],
        "git_branch": meta_fields["git_branch"],
        "restored": restored,
        "skipped": skipped,
        "warnings": warnings,
    }
