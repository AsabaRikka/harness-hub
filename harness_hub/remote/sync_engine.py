"""One-click remote Harness retrieval (incremental parallel sync) and on-demand transcript hydration."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from ..registry import build_unified_index
from .agent_client import _agent_download, _agent_json, _agent_terminal_run, probe_node
from .store import (
    _DIRECT_OPENER,
    _empty_index,
    _now_iso,
    _public_node,
    _update_node_fields,
    build_node_hub_config,
    get_node_by_id,
    get_node_dir,
    get_node_profile_dir,
)

_REMOTE_MANIFEST_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$h = $env:USERPROFILE
$ad = $env:APPDATA
$files = New-Object System.Collections.Generic.List[object]

function Add-One([string]$full, [string]$rel) {
  if (Test-Path -LiteralPath $full -PathType Leaf) {
    $it = Get-Item -LiteralPath $full
    if ($it.Length -le 629145600) {
      $files.Add(@{ full = $it.FullName; rel = $rel; size = [long]$it.Length; mtimeMs = [long]([DateTimeOffset]$it.LastWriteTimeUtc).ToUnixTimeMilliseconds() })
    }
  }
}

function Add-DbWithWal([string]$full, [string]$rel) {
  Add-One $full $rel
  Add-One ($full + '-wal') ($rel + '-wal')
}

# 1. Antigravity
Add-DbWithWal (Join-Path $h '.gemini\antigravity\conversation_summaries.db') '.gemini/antigravity/conversation_summaries.db'
Add-One (Join-Path $h '.gemini\config\config.json') '.gemini/config/config.json'

$projDir = Join-Path $h '.gemini\config\projects'
if (Test-Path -LiteralPath $projDir -PathType Container) {
  Get-ChildItem -LiteralPath $projDir -Filter '*.json' -File | ForEach-Object {
    Add-One $_.FullName ('.gemini/config/projects/' + $_.Name)
  }
}

$annDir = Join-Path $h '.gemini\antigravity\annotations'
if (Test-Path -LiteralPath $annDir -PathType Container) {
  Get-ChildItem -LiteralPath $annDir -Filter '*.pbtxt' -File | ForEach-Object {
    Add-One $_.FullName ('.gemini/antigravity/annotations/' + $_.Name)
  }
}

# Recent Antigravity brain transcripts (latest 150 files <= 50MB for instant token/context analytics)
$agBrainRoot = Join-Path $h '.gemini\antigravity\brain'
if (Test-Path -LiteralPath $agBrainRoot -PathType Container) {
  $agLogs = New-Object System.Collections.Generic.List[object]
  Get-ChildItem -LiteralPath $agBrainRoot -Directory | ForEach-Object {
    $cid = $_.Name
    $tp = Join-Path $_.FullName '.system_generated\logs\transcript.jsonl'
    if (Test-Path -LiteralPath $tp -PathType Leaf) {
      $it = Get-Item -LiteralPath $tp
      if ($it.Length -gt 0 -and $it.Length -le 52428800) {
        $agLogs.Add(@{ item = $it; rel = ('.gemini/antigravity/brain/' + $cid + '/.system_generated/logs/transcript.jsonl') })
      }
    }
  }
  $agLogs | Sort-Object { $_.item.LastWriteTimeUtc } -Descending | Select-Object -First 150 | ForEach-Object {
    $it = $_.item
    $files.Add(@{ full = $it.FullName; rel = $_.rel; size = [long]$it.Length; mtimeMs = [long]([DateTimeOffset]$it.LastWriteTimeUtc).ToUnixTimeMilliseconds() })
  }
}

# 2. Codex
Add-DbWithWal (Join-Path $h '.codex\state_5.sqlite') '.codex/state_5.sqlite'
Add-One (Join-Path $h '.codex\config.toml') '.codex/config.toml'
Add-One (Join-Path $h '.codex\session_index.jsonl') '.codex/session_index.jsonl'
Add-One (Join-Path $h '.codex\.codex-global-state.json') '.codex/.codex-global-state.json'
Add-One (Join-Path $h '.codex\history.jsonl') '.codex/history.jsonl'

# Recent Codex rollouts (latest 100 files <= 20MB for instant token/context analytics)
$codexSessRoot = Join-Path $h '.codex\sessions'
if (Test-Path -LiteralPath $codexSessRoot -PathType Container) {
  $rollouts = Get-ChildItem -LiteralPath $codexSessRoot -Recurse -File |
    Where-Object { ($_.Name -like '*.jsonl' -or $_.Name -like '*.jsonl.zst') -and $_.Length -le 20971520 } |
    Sort-Object LastWriteTimeUtc -Descending |
    Select-Object -First 100
  foreach ($rf in $rollouts) {
    $sub = $rf.FullName.Substring($codexSessRoot.Length).TrimStart('\','/').Replace('\','/')
    Add-One $rf.FullName ('.codex/sessions/' + $sub)
  }
}

# 3. DeepSeek Harness
Add-One (Join-Path $h '.dsh\storages\workspace.json') '.dsh/storages/workspace.json'
$dshPcRoot = Join-Path $h '.dsh\storages\session_projcache\sessions'
if (Test-Path -LiteralPath $dshPcRoot -PathType Container) {
  Get-ChildItem -LiteralPath $dshPcRoot -Filter '*.json' -File | Select-Object -First 300 | ForEach-Object {
    Add-One $_.FullName ('.dsh/storages/session_projcache/sessions/' + $_.Name)
  }
}

# 4. T3 Code
Add-DbWithWal (Join-Path $h '.t3\userdata\statev2.sqlite') '.t3/userdata/statev2.sqlite'

$res = @{ home = $h; appdata = $ad; files = $files }
Write-Output '__HARNESS_MANIFEST_BEGIN__'
$res | ConvertTo-Json -Depth 4 -Compress
Write-Output '__HARNESS_MANIFEST_END__'
"""


def _build_manifest_via_http_scan(host: str, port: int, token: str, remote_home: str) -> list[dict[str, Any]]:
    """Fallback manifest builder using pure /agent/scan when remote terminal is disabled."""
    files: list[dict[str, Any]] = []
    if not remote_home:
        return files
    sep = "\\" if "\\" in remote_home or ":" in remote_home else "/"

    def _scan_dir(rel_dir: str, exts: set[str] | None = None, names: set[str] | None = None) -> None:
        rpath = remote_home.rstrip("\\/") + sep + rel_dir.replace("/", sep)
        try:
            data = _agent_json(host, port, token, "/agent/scan?root=" + urllib.parse.quote(rpath, safe=""), timeout=8.0)
        except Exception:
            return
        for it in data.get("items") or []:
            if it.get("isDirectory"):
                continue
            nm = str(it.get("name") or "")
            if names and nm.lower() not in names:
                continue
            if exts and Path(nm).suffix.lower() not in exts:
                continue
            files.append(
                {
                    "full": str(it.get("path") or (rpath + sep + nm)),
                    "rel": f"{rel_dir}/{nm}",
                    "size": int(it.get("size") or 0),
                    "mtimeMs": int(it.get("mtimeMs") or 0),
                }
            )

    _scan_dir(".gemini/antigravity", names={"conversation_summaries.db", "conversation_summaries.db-wal", "conversation_summaries.db-shm"})
    _scan_dir(".gemini/config", names={"config.json"})
    _scan_dir(".gemini/config/projects", exts={".json"})
    _scan_dir(".gemini/antigravity/annotations", exts={".pbtxt"})
    _scan_dir(".codex", names={"state_5.sqlite", "state_5.sqlite-wal", "state_5.sqlite-shm", "config.toml", "session_index.jsonl", ".codex-global-state.json", "history.jsonl"})
    return files


def _collect_mounted_manifest(mount_root: str) -> list[dict[str, Any]]:
    """Collect Harness files from a locally mounted remote user profile directory (WebDAV/SMB)."""
    root = Path(mount_root)
    files: list[dict[str, Any]] = []

    def _add_file(rel: str, max_bytes: int = 262144000) -> None:
        fp = root / Path(rel)
        try:
            if fp.is_file():
                st = fp.stat()
                if st.st_size <= max_bytes:
                    files.append(
                        {
                            "full": str(fp),
                            "rel": rel.replace("\\", "/"),
                            "size": int(st.st_size),
                            "mtimeMs": int(st.st_mtime * 1000),
                        }
                    )
        except Exception:
            pass

    def _add_db(rel: str) -> None:
        _add_file(rel)
        _add_file(rel + "-wal")

    def _add_skills(rel_dir: str) -> None:
        d = root / Path(rel_dir)
        if not d.is_dir():
            return
        try:
            for child in d.iterdir():
                if not child.is_dir():
                    continue
                for fn in ("SKILL.md", "skill.md"):
                    if (child / fn).is_file():
                        _add_file(f"{rel_dir}/{child.name}/{fn}")
                        break
        except Exception:
            pass

    _add_db(".gemini/antigravity/conversation_summaries.db")
    _add_file(".gemini/config/config.json")
    for sub, ext in ((".gemini/config/projects", ".json"), (".gemini/antigravity/annotations", ".pbtxt")):
        d = root / Path(sub)
        if d.is_dir():
            try:
                for f in d.iterdir():
                    if f.is_file() and f.suffix.lower() == ext:
                        _add_file(f"{sub}/{f.name}")
            except Exception:
                pass

    # Recent Antigravity brain transcripts (latest 150 files <= 50MB for instant token/context analytics)
    ag_brain = root / ".gemini" / "antigravity" / "brain"
    if ag_brain.is_dir():
        ag_logs: list[tuple[float, Path]] = []
        try:
            for child in ag_brain.iterdir():
                if not child.is_dir():
                    continue
                tp = child / ".system_generated" / "logs" / "transcript.jsonl"
                try:
                    if tp.is_file():
                        st = tp.stat()
                        if 0 < st.st_size <= 50 * 1024 * 1024:
                            ag_logs.append((st.st_mtime, tp))
                except Exception:
                    pass
        except Exception:
            pass
        ag_logs.sort(key=lambda x: x[0], reverse=True)
        for _, tp in ag_logs[:150]:
            rel = tp.relative_to(root).as_posix()
            _add_file(rel)

    _add_db(".codex/state_5.sqlite")
    _add_file(".codex/config.toml")
    _add_file(".codex/session_index.jsonl")
    _add_file(".codex/.codex-global-state.json")
    _add_file(".codex/history.jsonl")

    # Recent Codex rollouts
    csess = root / ".codex" / "sessions"
    if csess.is_dir():
        rollouts: list[tuple[float, Path]] = []
        try:
            for r_dir, _, fnames in os.walk(csess):
                for fn in fnames:
                    if fn.endswith(".jsonl") or fn.endswith(".jsonl.zst"):
                        fp = Path(r_dir) / fn
                        try:
                            st = fp.stat()
                            if st.st_size <= 20 * 1024 * 1024:
                                rollouts.append((st.st_mtime, fp))
                        except Exception:
                            pass
        except Exception:
            pass
        rollouts.sort(key=lambda x: x[0], reverse=True)
        for _, fp in rollouts[:100]:
            rel = fp.relative_to(root).as_posix()
            _add_file(rel)

    _add_file(".dsh/storages/workspace.json")
    return files


def _verify_and_consolidate_sqlite(db_path: Path) -> bool:
    """Verify a staged SQLite DB (+ optional -wal) and checkpoint it into a clean single-file DB."""
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return False
    # Always delete any stale -shm so SQLite rebuilds cleanly from -wal if present
    shm_path = Path(str(db_path) + "-shm")
    try:
        if shm_path.exists():
            shm_path.unlink()
    except OSError:
        pass
    con: sqlite3.Connection | None = None
    try:
        con = sqlite3.connect(str(db_path), timeout=5.0)
        res = con.execute("PRAGMA quick_check").fetchall()
        if not res or len(res) != 1 or str(res[0][0]).lower() != "ok":
            return False
        try:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.execute("PRAGMA journal_mode=DELETE")
        except Exception:
            pass
        return True
    except Exception:
        return False
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
        for suffix in ("-wal", "-shm"):
            side = Path(str(db_path) + suffix)
            if side.exists():
                try:
                    side.unlink()
                except OSError:
                    pass


def _remote_sqlite_backup_snapshot(
    host: str,
    port: int,
    token: str,
    remote_db_path: str,
    dest_stage: Path,
) -> bool:
    """Create a transactionally consistent SQLite backup on the remote host and download it."""
    snap_name = f"harness_snap_{uuid.uuid4().hex[:12]}.db"
    py_code = (
        "import os, sqlite3, tempfile; "
        f"src = {json.dumps(remote_db_path)}; "
        f"dst = os.path.join(tempfile.gettempdir(), {json.dumps(snap_name)}); "
        "sc = sqlite3.connect(f'file:{src}?mode=ro', uri=True, timeout=5.0); "
        "dc = sqlite3.connect(dst); "
        "sc.backup(dc); dc.close(); sc.close(); "
        "print('__SNAP_PATH__' + dst)"
    )
    ps = (
        f"$p = python -c {json.dumps(py_code)} 2>&1; "
        "Write-Output $p"
    )
    remote_snap = ""
    try:
        out_txt, _, _ = _agent_terminal_run(host, port, token, ps, timeout=25.0)
        m = re.search(r"__SNAP_PATH__(.+)", out_txt)
        if not m:
            return False
        remote_snap = m.group(1).strip().strip("\r\n")
        if not remote_snap:
            return False
        _agent_download(host, port, token, remote_snap, dest_stage, timeout=30.0)
        return _verify_and_consolidate_sqlite(dest_stage)
    except Exception:
        return False
    finally:
        if remote_snap:
            try:
                _agent_terminal_run(
                    host,
                    port,
                    token,
                    f"Remove-Item -LiteralPath {json.dumps(remote_snap)} -Force -ErrorAction SilentlyContinue",
                    timeout=8.0,
                )
            except Exception:
                pass


def scan_remote_node(node_id: str) -> dict[str, Any]:
    """One-click retrieve & index all Harness projects, conversations, tokens, and Skills/MCP metadata from a remote node."""
    t0 = time.time()
    node = get_node_by_id(node_id)
    if not node:
        raise ValueError("未找到该远程节点")

    mode = str(node.get("mode") or "remote_agent")

    # Mode C: Direct remote Harness Console
    if mode == "harness_console":
        host = str(node.get("host") or "").strip()
        port = int(node.get("port") or 8788)
        base = f"http://{re.sub(r'^https?://', '', host, flags=re.I).rstrip('/')}:{port}"
        req = urllib.request.Request(
            f"{base}/api/scan",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _DIRECT_OPENER.open(req, timeout=30.0) as r:
                res = json.loads(r.read().decode("utf-8", errors="ignore"))
            idx = res.get("index") or _empty_index()
            stats = idx.get("stats") or {}
            harnesses = [k for k, v in (stats.get("by_harness") or {}).items() if v]
            ver = ""
            su_ok = False
            is_git = False
            try:
                with _DIRECT_OPENER.open(urllib.request.Request(f"{base}/api/health"), timeout=4.0) as hr:
                    hdata = json.loads(hr.read().decode("utf-8", errors="ignore"))
                ver = str(hdata.get("agent_version") or "")
                su_ok = bool(hdata.get("self_update_supported", False))
                is_git = bool(hdata.get("is_git_repo", False))
            except Exception:
                pass
            _update_node_fields(
                node_id,
                {
                    "online": True,
                    "stats": stats,
                    "harnesses_detected": harnesses,
                    "agent_version": ver,
                    "self_update_supported": su_ok,
                    "is_git_repo": is_git,
                    "last_synced_at": _now_iso(),
                    "last_error": "",
                },
            )
            return {
                "ok": True,
                "node": _public_node(get_node_by_id(node_id) or node),
                "index": idx,
                "sync": {"mode": mode, "duration_ms": int((time.time() - t0) * 1000)},
            }
        except Exception as e:
            err = f"远程 Harness 控制台扫描失败: {e}"
            _update_node_fields(node_id, {"online": False, "last_error": err})
            raise RuntimeError(err)

    ndir = get_node_dir(node_id)
    prof_dir = get_node_profile_dir(node_id)
    prof_dir.mkdir(parents=True, exist_ok=True)
    manifest_cache_path = ndir / "sync_manifest.json"
    prev_manifest: dict[str, dict[str, Any]] = {}
    if manifest_cache_path.is_file():
        try:
            prev_manifest = json.loads(manifest_cache_path.read_text(encoding="utf-8"))
        except Exception:
            prev_manifest = {}

    manifest_files: list[dict[str, Any]] = []
    remote_home = str(node.get("remote_home") or "")
    allow_terminal = False

    if mode == "mounted_dir":
        mp = str(node.get("mount_path") or "").strip()
        if not mp or not os.path.isdir(mp):
            err = f"已挂载目录不可访问: {mp}"
            _update_node_fields(node_id, {"online": False, "last_error": err})
            raise RuntimeError(err)
        remote_home = mp
        manifest_files = _collect_mounted_manifest(mp)
    else:
        # Mode A: DeskCraft Remote Agent
        probe = probe_node(node_id)
        if not probe.get("online"):
            raise RuntimeError(probe.get("error") or "无法连接远程 DeskCraft 节点")
        remote_home = str(probe.get("remote_home") or remote_home)
        allow_terminal = bool(probe.get("allow_terminal"))
        host = str(node.get("host") or "")
        port = int(node.get("port") or 3848)
        token = str(node.get("token") or "")

        if allow_terminal:
            try:
                out_txt, _, _ = _agent_terminal_run(host, port, token, _REMOTE_MANIFEST_PS, timeout=30.0)
                m = re.search(r"__HARNESS_MANIFEST_BEGIN__\s*(\{.*?\})\s*__HARNESS_MANIFEST_END__", out_txt, flags=re.S)
                if m:
                    parsed = json.loads(m.group(1))
                    if parsed.get("home"):
                        remote_home = str(parsed["home"])
                    raw_files = parsed.get("files") or []
                    if isinstance(raw_files, dict):
                        raw_files = [raw_files]
                    manifest_files = [f for f in raw_files if isinstance(f, dict) and f.get("rel")]
            except Exception:
                manifest_files = []

        if not manifest_files:
            manifest_files = _build_manifest_via_http_scan(host, port, token, remote_home)

    # Incremental parallel sync into data/remote_nodes/<node_id>/profile/
    downloaded = 0
    skipped = 0
    failed = 0
    next_manifest: dict[str, dict[str, Any]] = {}
    to_fetch: list[dict[str, Any]] = []
    db_items: dict[str, dict[str, Any]] = {}
    wal_items: dict[str, dict[str, Any]] = {}

    for f in manifest_files:
        rel = str(f.get("rel") or "").lstrip("/").replace("\\", "/")
        if not rel or ".." in rel.split("/"):
            continue
        # Never sync machine-local SQLite -shm files across hosts
        if rel.endswith("-shm"):
            continue
        if rel.endswith("-wal"):
            wal_items[rel[:-4]] = {**f, "rel": rel}
            continue
        if rel.endswith((".db", ".sqlite")):
            db_items[rel] = {**f, "rel": rel, "dest": prof_dir / Path(rel)}
            continue
        dest = prof_dir / Path(rel)
        prev = prev_manifest.get(rel)
        unchanged = (
            dest.is_file()
            and prev
            and int(prev.get("size", -1)) == int(f.get("size", -2))
            and int(prev.get("mtimeMs", -1)) == int(f.get("mtimeMs", -2))
        )
        if unchanged:
            skipped += 1
            next_manifest[rel] = prev
        else:
            to_fetch.append({**f, "rel": rel, "dest": dest})

    def _download_raw(remote_full: str, dest: Path, timeout: float = 25.0) -> None:
        if mode == "mounted_dir":
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(remote_full, dest)
        else:
            _agent_download(
                str(node.get("host") or ""),
                int(node.get("port") or 3848),
                str(node.get("token") or ""),
                remote_full,
                dest,
                timeout=timeout,
            )

    def _sync_sqlite_group(rel: str, db_item: dict[str, Any], wal_item: dict[str, Any] | None) -> tuple[bool, bool]:
        """Atomically sync a SQLite DB + optional -wal into a clean, verified single-file local mirror."""
        dest: Path = db_item["dest"]
        prev_db = prev_manifest.get(rel)
        wal_rel = f"{rel}-wal"
        prev_wal = prev_manifest.get(wal_rel)

        # Clean up any leftover local -wal / -shm from older sync versions
        leftover_sidecar = any(Path(str(dest) + s).exists() for s in ("-wal", "-shm"))
        db_same = (
            dest.is_file()
            and prev_db
            and int(prev_db.get("size", -1)) == int(db_item.get("size", -2))
            and int(prev_db.get("mtimeMs", -1)) == int(db_item.get("mtimeMs", -2))
        )
        if wal_item:
            wal_same = (
                prev_wal
                and int(prev_wal.get("size", -1)) == int(wal_item.get("size", -2))
                and int(prev_wal.get("mtimeMs", -1)) == int(wal_item.get("mtimeMs", -2))
            )
        else:
            wal_same = prev_wal is None or int(prev_wal.get("size", 0)) == 0

        if db_same and wal_same:
            if not leftover_sidecar or _verify_and_consolidate_sqlite(dest):
                next_manifest[rel] = prev_db
                if prev_wal:
                    next_manifest[wal_rel] = prev_wal
                return False, True  # skipped, ok

        dest.parent.mkdir(parents=True, exist_ok=True)
        stage_db = dest.with_name(f".{dest.name}.stage_{uuid.uuid4().hex[:8]}")
        stage_wal = Path(str(stage_db) + "-wal")
        ok = False
        try:
            # Attempt 1 & 2: sequential download of DB + WAL, then local quick_check + WAL checkpoint
            for attempt in range(2):
                for p_clean in (stage_db, stage_wal, Path(str(stage_db) + "-shm")):
                    if p_clean.exists():
                        try:
                            p_clean.unlink()
                        except OSError:
                            pass
                try:
                    _download_raw(str(db_item["full"]), stage_db, timeout=60.0)
                    if wal_item and int(wal_item.get("size") or 0) > 0:
                        try:
                            _download_raw(str(wal_item["full"]), stage_wal, timeout=20.0)
                        except Exception:
                            pass
                    if _verify_and_consolidate_sqlite(stage_db):
                        ok = True
                        break
                except Exception:
                    pass
                if attempt == 0:
                    time.sleep(0.35)

            # Attempt 3: Consistent server-side sqlite3.backup() snapshot via remote agent terminal
            if not ok and mode == "remote_agent" and allow_terminal:
                for p_clean in (stage_db, stage_wal, Path(str(stage_db) + "-shm")):
                    if p_clean.exists():
                        try:
                            p_clean.unlink()
                        except OSError:
                            pass
                if _remote_sqlite_backup_snapshot(
                    str(node.get("host") or ""),
                    int(node.get("port") or 3848),
                    str(node.get("token") or ""),
                    str(db_item["full"]),
                    stage_db,
                ):
                    ok = True

            # Attempt 4 (last-resort safe fallback): DB main file alone (drop torn WAL rather than corrupting)
            if not ok:
                for p_clean in (stage_db, stage_wal, Path(str(stage_db) + "-shm")):
                    if p_clean.exists():
                        try:
                            p_clean.unlink()
                        except OSError:
                            pass
                try:
                    _download_raw(str(db_item["full"]), stage_db, timeout=60.0)
                    if _verify_and_consolidate_sqlite(stage_db):
                        ok = True
                except Exception:
                    pass

            if ok:
                os.replace(stage_db, dest)
                for s in ("-wal", "-shm"):
                    side = Path(str(dest) + s)
                    if side.exists():
                        try:
                            side.unlink()
                        except OSError:
                            pass
                next_manifest[rel] = {
                    "full": db_item["full"],
                    "size": int(db_item.get("size") or 0),
                    "mtimeMs": int(db_item.get("mtimeMs") or 0),
                }
                if wal_item:
                    next_manifest[wal_rel] = {
                        "full": wal_item["full"],
                        "size": int(wal_item.get("size") or 0),
                        "mtimeMs": int(wal_item.get("mtimeMs") or 0),
                    }
                return True, True
            return True, False
        finally:
            for p_clean in (stage_db, stage_wal, Path(str(stage_db) + "-shm")):
                if p_clean.exists():
                    try:
                        p_clean.unlink()
                    except OSError:
                        pass

    def _sync_one(item: dict[str, Any]) -> tuple[str, bool, dict[str, Any]]:
        rel = item["rel"]
        dest: Path = item["dest"]
        try:
            _download_raw(str(item["full"]), dest, timeout=25.0)
            return rel, True, {"full": item["full"], "size": int(item.get("size") or 0), "mtimeMs": int(item.get("mtimeMs") or 0)}
        except Exception:
            return rel, False, {}

    # 1. Sync SQLite DBs atomically (sequential DB+WAL + quick_check + WAL consolidation)
    for rel, db_item in db_items.items():
        did_dl, ok = _sync_sqlite_group(rel, db_item, wal_items.get(rel))
        if not did_dl:
            skipped += 1
        elif ok:
            downloaded += 1
        else:
            failed += 1

    # 2. Sync all non-SQLite files in parallel
    if to_fetch:
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_sync_one, item) for item in to_fetch]
            for fut in as_completed(futs):
                rel, ok, meta = fut.result()
                if ok:
                    downloaded += 1
                    next_manifest[rel] = meta
                else:
                    failed += 1

    manifest_cache_path.write_text(json.dumps(next_manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Build unified index for this remote node!
    node_cfg = build_node_hub_config(node_id, {**node, "remote_home": remote_home})
    idx = build_unified_index(
        node_cfg,
        save_cache=True,
        registry_path=ndir / "registry.json",
        cache_path=ndir / "index_cache.json",
        remote_mode=True,
    )
    stats = idx.get("stats") or {}
    harnesses = [k for k, v in (stats.get("by_harness") or {}).items() if v]
    if not harnesses:
        for hk, check_p in (
            ("antigravity", prof_dir / ".gemini"),
            ("codex", prof_dir / ".codex"),
            ("deepseek", prof_dir / ".dsh"),
            ("t3code", prof_dir / ".t3"),
        ):
            if check_p.exists():
                harnesses.append(hk)

    _update_node_fields(
        node_id,
        {
            "online": True,
            "remote_home": remote_home,
            "stats": stats,
            "harnesses_detected": harnesses,
            "last_synced_at": _now_iso(),
            "last_error": "",
        },
    )

    return {
        "ok": True,
        "node": _public_node(get_node_by_id(node_id) or node),
        "index": idx,
        "sync": {
            "mode": mode,
            "total_manifest": len(manifest_files),
            "downloaded": downloaded,
            "skipped": skipped,
            "failed": failed,
            "duration_ms": int((time.time() - t0) * 1000),
        },
    }


def hydrate_remote_conversation(node_id: str, conv: dict[str, Any]) -> bool:
    """On-demand fetch of a single Antigravity transcript.jsonl or Codex rollout when opened by the user."""
    node = get_node_by_id(node_id)
    if not node:
        return False
    mode = str(node.get("mode") or "remote_agent")
    if mode == "harness_console":
        return False

    remote_home = str(node.get("remote_home") or "").strip()
    if not remote_home:
        return False
    prof_dir = get_node_profile_dir(node_id)
    harness = str(conv.get("harness") or "")
    native_id = str(conv.get("native_id") or "")
    if not native_id:
        return False

    sep = "\\" if "\\" in remote_home or ":" in remote_home else "/"

    def _fetch(rel_path: str, remote_full: str) -> bool:
        dest = prof_dir / Path(rel_path)
        if dest.is_file() and dest.stat().st_size > 0:
            return True
        try:
            if mode == "mounted_dir":
                src = Path(remote_full)
                if not src.is_file():
                    return False
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                return True
            else:
                _agent_download(
                    str(node.get("host") or ""),
                    int(node.get("port") or 3848),
                    str(node.get("token") or ""),
                    remote_full,
                    dest,
                    timeout=18.0,
                )
                return True
        except Exception:
            return False

    if harness == "antigravity":
        rel = f".gemini/antigravity/brain/{native_id}/.system_generated/logs/transcript.jsonl"
        remote_full = remote_home.rstrip("\\/") + sep + rel.replace("/", sep)
        return _fetch(rel, remote_full)

    if harness == "codex":
        # Check if rollout_path is stored in state_5.sqlite
        rpath = str(conv.get("rollout_path") or "").strip()
        if not rpath:
            # Look up rollout_path from cached state_5.sqlite
            import sqlite3
            db = prof_dir / ".codex" / "state_5.sqlite"
            if db.is_file():
                try:
                    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=3.0)
                    row = con.execute("SELECT rollout_path FROM threads WHERE id = ?", (native_id,)).fetchone()
                    con.close()
                    if row and row[0]:
                        rpath = str(row[0])
                except Exception:
                    pass
        if rpath:
            low = rpath.replace("\\", "/")
            idx = low.lower().find("/.codex/")
            if idx >= 0:
                rel = low[idx + 1 :]
                return _fetch(rel, rpath)
    return False
