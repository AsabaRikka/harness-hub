"""Claude Code & DeepSeek path remapping, archive, purge, and sidebar reconciler."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..paths import is_subpath, normalize_path, path_key
from .claude import _find_claude_session_file, _iter_claude_session_files
from .common import _parse_ts
from .deepseek import _index_deepseek_zstd_paths, _load_dsh_archived_ids, _read_dsh_zstd_lines

try:
    from compression import zstd as _zstd
except Exception:  # pragma: no cover
    _zstd = None

# ---------------------------------------------------------------------------
# Native Path Remapping & Sidebar Alignment (Claude Code & DeepSeek Harness)
# ---------------------------------------------------------------------------

def encode_claude_project_dir(norm_path: str) -> str:
    """Encode a Windows/POSIX path into Claude Code's ~/.claude/projects/<encoded> directory name."""
    s = normalize_path(norm_path)
    return re.sub(r"[^A-Za-z0-9]", "-", s)


def _rewrite_claude_jsonl_cwd(src_file: Path, new_cwd: str) -> bool:
    """Rewrite all 'cwd' fields in a Claude Code session JSONL file safely."""
    if not src_file.is_file():
        return False
    changed = False
    out_lines: list[str] = []
    with open(src_file, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            raw = line.rstrip("\r\n")
            if not raw:
                out_lines.append("")
                continue
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict) and "cwd" in obj and path_key(str(obj.get("cwd") or "")) != path_key(new_cwd):
                    obj["cwd"] = new_cwd
                    out_lines.append(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
                    changed = True
                    continue
            except Exception:
                pass
            out_lines.append(raw)
    if changed:
        src_file.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return changed


def remap_single_claude_session(cfg: dict[str, Any], native_id: str, new_path: str) -> bool:
    """Move a single Claude Code session JSONL (and its subagents dir if any) to the encoded folder for new_path and rewrite cwd."""
    import shutil

    hcfg = cfg.get("harnesses", {}).get("claude", {})
    pdir = Path(hcfg.get("projects_dir", "") or (Path.home() / ".claude" / "projects"))
    src = _find_claude_session_file(cfg, native_id)
    if not src or not src.is_file():
        return False

    new_norm = normalize_path(new_path)
    _rewrite_claude_jsonl_cwd(src, new_norm)

    dst_proj_dir = pdir / encode_claude_project_dir(new_norm)
    dst_proj_dir.mkdir(parents=True, exist_ok=True)
    dst_file = dst_proj_dir / src.name
    old_parent = src.parent
    if old_parent.resolve() != dst_proj_dir.resolve():
        if dst_file.exists():
            dst_file.unlink()
        shutil.move(str(src), str(dst_file))
        # Also move matching session subdir (e.g. <uuid>/subagents) if present
        old_sub = old_parent / native_id
        if old_sub.is_dir():
            dst_sub = dst_proj_dir / native_id
            if not dst_sub.exists():
                shutil.move(str(old_sub), str(dst_sub))
        # Clean empty old project dir
        try:
            if not any(old_parent.iterdir()):
                old_parent.rmdir()
        except OSError:
            pass
    return True


def remap_claude_paths(cfg: dict[str, Any], old_path: str, new_path: str) -> int:
    """Remap all Claude Code sessions and ~/.claude.json project keys from old_path -> new_path."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    old_k = path_key(old_norm)
    if not old_k or old_k == path_key(new_norm):
        return 0

    hcfg = cfg.get("harnesses", {}).get("claude", {})
    pdir = hcfg.get("projects_dir", "") or str(Path.home() / ".claude" / "projects")
    moved = 0

    for fp in list(_iter_claude_session_files(pdir)):
        # Quick check if session belongs to old_path
        matched = False
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                for _ in range(40):
                    line = f.readline()
                    if not line:
                        break
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict) and obj.get("cwd"):
                        if path_key(normalize_path(str(obj["cwd"]))) == old_k:
                            matched = True
                        break
        except Exception:
            continue
        if matched:
            if remap_single_claude_session(cfg, fp.stem, new_norm):
                moved += 1

    # Also update ~/.claude.json projects keys
    claude_json = Path(hcfg.get("config_file", "") or (Path.home() / ".claude.json"))
    if claude_json.is_file():
        try:
            data = json.loads(claude_json.read_text(encoding="utf-8", errors="ignore"))
            projs = data.get("projects")
            if isinstance(projs, dict):
                changed_cj = False
                for k in list(projs.keys()):
                    if path_key(normalize_path(k)) == old_k:
                        val = projs.pop(k)
                        new_key = new_norm.replace("\\", "/")
                        if new_key not in projs:
                            projs[new_key] = val
                        changed_cj = True
                if changed_cj:
                    claude_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return moved


def _remap_prefix(raw_path: str, old_norm: str, new_norm: str) -> str | None:
    cur = normalize_path(raw_path)
    if not cur or not is_subpath(cur, old_norm):
        return None
    if path_key(cur) == path_key(old_norm):
        return new_norm
    rel = os.path.relpath(cur, old_norm)
    return normalize_path(os.path.join(new_norm, rel))


def remap_single_deepseek_session(
    cfg: dict[str, Any],
    native_id: str,
    new_path: str,
    op_id: str | None = None,
    snaps: list[dict[str, Any]] | None = None,
) -> bool:
    """Update cwd/workingDirectory of a single DeepSeek Harness session in projcache and zstd header."""
    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    new_norm = normalize_path(new_path)
    touched = False

    def _snap(p: Path) -> None:
        if op_id and snaps is not None and p.is_file():
            from .journal import snapshot_files
            snaps.extend(snapshot_files(op_id, [str(p)]))

    # 1. Update session_projcache/sessions/<sid>.json
    pc_file = data_dir / "storages" / "session_projcache" / "sessions" / f"{native_id}.json"
    if pc_file.is_file():
        try:
            obj = json.loads(pc_file.read_text(encoding="utf-8", errors="ignore"))
            _snap(pc_file)
            rec = obj.setdefault("record", {})
            ident = rec.setdefault("identity", {})
            ident["cwd"] = new_norm
            rows = rec.setdefault("rows", {})
            wd = rows.setdefault("workingDirectory", {})
            wd["val"] = new_norm
            pc_file.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            touched = True
        except Exception:
            pass

    # 2. Update 'cwd' on the first session event inside session.v4.jsonl.zstd (keeping file location valid!)
    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    zpath = _index_deepseek_zstd_paths(sessions_dir).get(native_id)
    if zpath and zpath.is_file() and _zstd is not None:
        try:
            lines = _read_dsh_zstd_lines(zpath)
            z_changed = False
            out_lines: list[str] = []
            for line in lines:
                if not z_changed and ('"type":"session"' in line or '"type": "session"' in line):
                    try:
                        ev = json.loads(line)
                        if isinstance(ev, dict) and ev.get("type") == "session":
                            ev["cwd"] = new_norm
                            out_lines.append(json.dumps(ev, ensure_ascii=False, separators=(",", ":")))
                            z_changed = True
                            continue
                    except Exception:
                        pass
                out_lines.append(line)
            if z_changed:
                _snap(zpath)
                zpath.write_bytes(_zstd.compress(("\n".join(out_lines) + "\n").encode("utf-8")))
                touched = True
        except Exception:
            pass

    return touched


def remap_deepseek_paths(
    cfg: dict[str, Any],
    old_path: str,
    new_path: str,
    preserve_workspace_names: bool = True,
    op_id: str | None = None,
    snaps: list[dict[str, Any]] | None = None,
    skipped_keys: set[str] | None = None,
) -> int:
    """Remap all DeepSeek Harness sessions (exact & subpaths) & workspace.json entries from old_path -> new_path."""
    old_norm = normalize_path(old_path)
    new_norm = normalize_path(new_path)
    old_k = path_key(old_norm)
    if not old_k or old_k == path_key(new_norm):
        return 0

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    updated_count = 0
    seen_sids: set[str] = set()

    def _safe_target(raw_cwd: str) -> str | None:
        cur = normalize_path(raw_cwd)
        if not cur:
            return None
        if skipped_keys and any(is_subpath(cur, sk) for sk in skipped_keys):
            return None
        return _remap_prefix(cur, old_norm, new_norm)

    if pc_dir.is_dir():
        for pf in pc_dir.glob("*.json"):
            seen_sids.add(pf.stem)
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cur_cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                mapped = _safe_target(cur_cwd)
                if mapped:
                    if remap_single_deepseek_session(cfg, pf.stem, mapped, op_id=op_id, snaps=snaps):
                        updated_count += 1
            except Exception:
                continue

    # Fallback for any .zstd session missing from session_projcache
    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    for sid, zpath in _index_deepseek_zstd_paths(sessions_dir).items():
        if sid in seen_sids or not zpath.is_file():
            continue
        try:
            for line in _read_dsh_zstd_lines(zpath)[:30]:
                if '"type":"session"' not in line and '"type": "session"' not in line:
                    continue
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("type") == "session" and ev.get("cwd"):
                    mapped = _safe_target(str(ev["cwd"]))
                    if mapped and remap_single_deepseek_session(cfg, sid, mapped, op_id=op_id, snaps=snaps):
                        updated_count += 1
                    break
        except Exception:
            continue

    # Also update ~/.dsh/storages/workspace.json
    ws_path = data_dir / "storages" / "workspace.json"
    if ws_path.is_file():
        try:
            ws = json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
            tables = ws.get("tables") or {}
            wmap = tables.get("workspaces") or {}
            ws_changed = False
            for _wid, wobj in wmap.items():
                if not isinstance(wobj, dict):
                    continue
                old_wpath = str(wobj.get("path") or "")
                mapped = _safe_target(old_wpath)
                if mapped:
                    old_folder_name = Path(normalize_path(old_wpath)).name
                    wobj["path"] = mapped
                    if not preserve_workspace_names or not wobj.get("title") or wobj.get("title") == old_folder_name:
                        wobj["title"] = Path(mapped).name
                    ws_changed = True
            if ws_changed:
                if op_id and snaps is not None:
                    from .journal import snapshot_files
                    snaps.extend(snapshot_files(op_id, [str(ws_path)]))
                ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return updated_count


def set_deepseek_project_archived(
    cfg: dict[str, Any],
    project_paths: list[str],
    archived: bool,
    op_id: str | None = None,
    snaps: list[dict[str, Any]] | None = None,
    remove_workspace_on_sleep: bool = True,
    restore_workspace_meta: dict[str, str] | None = None,
) -> int:
    """Archive/unarchive all DeepSeek sessions matching project_paths in ~/.dsh/storages/workspace.json."""
    import uuid as _uuid

    norm_targets = [normalize_path(p) for p in project_paths if p and normalize_path(p)]
    if not norm_targets:
        return 0

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    ws_path = data_dir / "storages" / "workspace.json"
    if not data_dir.is_dir():
        return 0

    matched_sids: list[str] = []
    seen_sids: set[str] = set()

    def _matches_any(raw_cwd: str) -> bool:
        cur = normalize_path(raw_cwd)
        return bool(cur and any(is_subpath(cur, t) for t in norm_targets))

    if pc_dir.is_dir():
        for pf in sorted(pc_dir.glob("*.json")):
            seen_sids.add(pf.stem)
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cur_cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                if _matches_any(cur_cwd):
                    matched_sids.append(pf.stem)
            except Exception:
                continue

    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    for sid, zpath in _index_deepseek_zstd_paths(sessions_dir).items():
        if sid in seen_sids or not zpath.is_file():
            continue
        try:
            for line in _read_dsh_zstd_lines(zpath)[:30]:
                if '"type":"session"' not in line and '"type": "session"' not in line:
                    continue
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("type") == "session" and _matches_any(str(ev.get("cwd") or "")):
                    matched_sids.append(sid)
                    break
        except Exception:
            continue

    if not ws_path.is_file() and not (not archived and restore_workspace_meta and matched_sids):
        return 0

    ws = (
        json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
        if ws_path.is_file()
        else {
            "unit": {"name": "workspace", "version": 2},
            "global": {"initialized": True, "workspaceIds": [], "archivedSessionIds": [], "pinnedSessionIds": []},
            "tables": {"workspaces": {}},
        }
    )
    g = ws.setdefault("global", {})
    arch_ids: list[str] = [str(x) for x in (g.get("archivedSessionIds") or []) if x]
    pinned_ids: list[str] = [str(x) for x in (g.get("pinnedSessionIds") or []) if x]
    ws_ids: list[str] = [str(x) for x in (g.get("workspaceIds") or []) if x]
    wmap: dict[str, Any] = ws.setdefault("tables", {}).setdefault("workspaces", {})

    matched_set = set(matched_sids)
    changed_count = 0
    ws_dirty = False

    if archived:
        arch_set = set(arch_ids)
        for sid in matched_sids:
            if sid not in arch_set:
                arch_ids.append(sid)
                arch_set.add(sid)
                changed_count += 1
                ws_dirty = True
        new_pinned = [x for x in pinned_ids if x not in matched_set]
        if len(new_pinned) != len(pinned_ids):
            g["pinnedSessionIds"] = new_pinned
            ws_dirty = True
        g["archivedSessionIds"] = arch_ids

        if remove_workspace_on_sleep:
            removed_wids: set[str] = set()
            for wid in list(wmap.keys()):
                wobj = wmap.get(wid)
                if isinstance(wobj, dict) and _matches_any(str(wobj.get("path") or "")):
                    wmap.pop(wid, None)
                    removed_wids.add(wid)
                    ws_dirty = True
            if removed_wids:
                g["workspaceIds"] = [wid for wid in ws_ids if wid not in removed_wids]
    else:
        new_arch = [x for x in arch_ids if x not in matched_set]
        changed_count = len(arch_ids) - len(new_arch)
        if changed_count > 0:
            g["archivedSessionIds"] = new_arch
            ws_dirty = True
        if restore_workspace_meta and restore_workspace_meta.get("path"):
            rpath = normalize_path(restore_workspace_meta["path"])
            rpk = path_key(rpath)
            rtitle = restore_workspace_meta.get("title") or Path(rpath).name
            found_wid = ""
            for wid, wobj in wmap.items():
                if isinstance(wobj, dict) and path_key(normalize_path(str(wobj.get("path") or ""))) == rpk:
                    found_wid = wid
                    break
            now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            if found_wid:
                cur_sids = list(wmap[found_wid].get("sessionIds") or [])
                for sid in matched_sids:
                    if sid not in cur_sids:
                        cur_sids.append(sid)
                        ws_dirty = True
                wmap[found_wid]["sessionIds"] = cur_sids
                wmap[found_wid]["updatedAt"] = now_iso
                if found_wid not in ws_ids:
                    ws_ids.append(found_wid)
                    g["workspaceIds"] = ws_ids
                    ws_dirty = True
            else:
                new_wid = str(_uuid.uuid4())
                wmap[new_wid] = {
                    "path": rpath,
                    "title": rtitle,
                    "sessionIds": matched_sids,
                    "createdAt": now_iso,
                    "updatedAt": now_iso,
                }
                ws_ids.append(new_wid)
                g["workspaceIds"] = ws_ids
                ws_dirty = True

    if ws_dirty:
        if op_id and snaps is not None and ws_path.is_file():
            from .journal import snapshot_files
            snaps.extend(snapshot_files(op_id, [str(ws_path)]))
        ws_path.parent.mkdir(parents=True, exist_ok=True)
        ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")

    return changed_count


def purge_deepseek_project(cfg: dict[str, Any], project_path: str) -> int:
    """Permanently delete DeepSeek sessions (projcache + zstd) and workspace entries matching project_path."""
    norm_p = normalize_path(project_path)
    if not norm_p:
        return 0

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    sessions_dir = hcfg.get("sessions_dir", "") or str(data_dir / "sessions")
    ws_path = data_dir / "storages" / "workspace.json"
    if not data_dir.is_dir():
        return 0

    zstd_map = _index_deepseek_zstd_paths(sessions_dir)
    matched_sids: list[str] = []
    seen_sids: set[str] = set()

    if pc_dir.is_dir():
        for pf in list(pc_dir.glob("*.json")):
            seen_sids.add(pf.stem)
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cur_cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                cur = normalize_path(cur_cwd)
                if cur and is_subpath(cur, norm_p):
                    matched_sids.append(pf.stem)
                    try:
                        pf.unlink()
                    except OSError:
                        pass
            except Exception:
                continue

    for sid, zpath in list(zstd_map.items()):
        if sid in seen_sids or not zpath.is_file():
            continue
        try:
            for line in _read_dsh_zstd_lines(zpath)[:30]:
                if '"type":"session"' not in line and '"type": "session"' not in line:
                    continue
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("type") == "session" and ev.get("cwd"):
                    cur = normalize_path(str(ev["cwd"]))
                    if cur and is_subpath(cur, norm_p):
                        matched_sids.append(sid)
                    break
        except Exception:
            continue

    for sid in matched_sids:
        zp = zstd_map.get(sid)
        if zp and zp.is_file():
            try:
                zp.unlink()
            except OSError:
                pass

    matched_set = set(matched_sids)
    if ws_path.is_file():
        try:
            ws = json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
            g = ws.setdefault("global", {})
            wmap = ws.setdefault("tables", {}).setdefault("workspaces", {})
            ws_dirty = False

            if matched_set:
                for list_key in ("archivedSessionIds", "pinnedSessionIds"):
                    cur_list = g.get(list_key)
                    if isinstance(cur_list, list):
                        filtered = [x for x in cur_list if x not in matched_set]
                        if len(filtered) != len(cur_list):
                            g[list_key] = filtered
                            ws_dirty = True

            removed_wids: set[str] = set()
            for wid in list(wmap.keys()):
                wobj = wmap.get(wid)
                if not isinstance(wobj, dict):
                    continue
                wp = normalize_path(str(wobj.get("path") or ""))
                if wp and is_subpath(wp, norm_p):
                    wmap.pop(wid, None)
                    removed_wids.add(wid)
                    ws_dirty = True
                elif matched_set and isinstance(wobj.get("sessionIds"), list):
                    s_filtered = [x for x in wobj["sessionIds"] if x not in matched_set]
                    if len(s_filtered) != len(wobj["sessionIds"]):
                        wobj["sessionIds"] = s_filtered
                        ws_dirty = True

            if removed_wids and isinstance(g.get("workspaceIds"), list):
                g["workspaceIds"] = [wid for wid in g["workspaceIds"] if wid not in removed_wids]
                ws_dirty = True

            if ws_dirty:
                ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return len(matched_set)


def reconcile_deepseek_workspace_sidebar(
    cfg: dict[str, Any],
    active_projects: list[dict[str, Any]],
) -> dict[str, int]:
    """Align ~/.dsh/storages/workspace.json so DeepSeek Desktop sidebar shows clean renamed unified projects."""
    import uuid as _uuid

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    ws_path = data_dir / "storages" / "workspace.json"
    if not data_dir.is_dir():
        return {"workspaces": 0, "sessions_bound": 0}

    ws = (
        json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
        if ws_path.is_file()
        else {"unit": {"name": "workspace", "version": 2}, "global": {"initialized": True, "workspaceIds": [], "archivedSessionIds": [], "pinnedSessionIds": []}, "tables": {"workspaces": {}}}
    )
    old_wmap = (ws.get("tables") or {}).get("workspaces") or {}
    existing_id_by_pk: dict[str, str] = {}
    existing_created_by_pk: dict[str, str] = {}
    for wid, wobj in old_wmap.items():
        if isinstance(wobj, dict) and wobj.get("path"):
            pk = path_key(normalize_path(str(wobj["path"])))
            if pk and pk not in existing_id_by_pk:
                existing_id_by_pk[pk] = wid
                existing_created_by_pk[pk] = str(wobj.get("createdAt") or "")

    # Gather every DeepSeek session's current cwd from projcache
    sessions_by_pk: dict[str, list[tuple[float, str]]] = {}
    pc_dir = data_dir / "storages" / "session_projcache" / "sessions"
    if pc_dir.is_dir():
        for pf in pc_dir.glob("*.json"):
            try:
                obj = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
                rec = obj.get("record") or {}
                ident = rec.get("identity") or {}
                rows = rec.get("rows") or {}
                cwd = str(((rows.get("workingDirectory") or {}).get("val")) or ident.get("cwd") or "")
                ts = _parse_ts(((rows.get("timeContext") or {}).get("val") or {}).get("lastMessageTime") or ident.get("createdAt"))
                pk = path_key(normalize_path(cwd))
                if pk:
                    sessions_by_pk.setdefault(pk, []).append((ts, pf.stem))
            except Exception:
                continue

    now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    new_wmap: dict[str, Any] = {}
    new_wids: list[str] = []
    bound = 0

    for p in active_projects:
        np = normalize_path(p["path"])
        pk = path_key(np)
        wid = existing_id_by_pk.get(pk) or str(_uuid.uuid4())
        s_list = [sid for _, sid in sorted(sessions_by_pk.get(pk, []), key=lambda x: x[0], reverse=True)]
        bound += len(s_list)
        new_wmap[wid] = {
            "path": np,
            "title": p.get("display_name") or p.get("folder_name") or Path(np).name,
            "sessionIds": s_list,
            "createdAt": existing_created_by_pk.get(pk) or now_iso,
            "updatedAt": now_iso,
        }
        new_wids.append(wid)

    ws.setdefault("global", {})["workspaceIds"] = new_wids
    ws.setdefault("tables", {})["workspaces"] = new_wmap
    ws_path.parent.mkdir(parents=True, exist_ok=True)
    ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"workspaces": len(new_wids), "sessions_bound": bound}

