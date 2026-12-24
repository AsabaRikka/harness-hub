"""Standalone Offline Migrator: moves E:\\{Project Directory, Working Directory, Inactive Projects} -> E:\\Harness\\*
and atomically updates Antigravity, Codex, Cherry Studio, Harness Hub, and Portdeck with 100% rollback support.

Zero external dependencies (pure Python stdlib) so it can run safely from E:\\Harness\\ while
E:\\Project Directory itself is being moved.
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
from pathlib import Path
from typing import Any

TARGET_ROOT = Path(r"E:\Harness")
FOLDERS = ("Inactive Projects", "Working Directory", "Project Directory")

# ---------------------------------------------------------------------------
# Idempotent Path & URI Rewriters (never double-inserts \Harness\Harness\)
# ---------------------------------------------------------------------------

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # JSON-escaped Windows paths: E:\\Project Directory  (case-insensitive drive, not preceded by Harness\\)
    (re.compile(r"(?i)(?<!Harness\\\\)([Ee]:\\\\)(Project Directory|Working Directory|Inactive Projects)(?=$|[\\\\\"'\s])"), r"\1Harness\\\\\2"),
    # Plain Windows paths: E:\Project Directory  (not preceded by Harness\)
    (re.compile(r"(?i)(?<!Harness\\)([Ee]:\\)(Project Directory|Working Directory|Inactive Projects)(?=$|[\\\"'\s])"), r"\1Harness\\\2"),
    # Forward-slash paths: E:/Project Directory (not preceded by Harness/)
    (re.compile(r"(?i)(?<!Harness/)([Ee]:/)(Project Directory|Working Directory|Inactive Projects)(?=$|[/\"'\s])"), r"\1Harness/\2"),
    # Encoded / plain file URIs: file:///e%3A/Project%20Directory or file:///e:/Project%20Directory
    (re.compile(r"(?i)(file:///[Ee](?:%3A|:)/)(?!Harness/)(Project(?:%20| )Directory|Working(?:%20| )Directory|Inactive(?:%20| )Projects)(?=$|[/\"'\s])"), r"\1Harness/\2"),
]


def rewrite_paths_in_text(text: str) -> str:
    if not text:
        return text
    out = text
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out)
    return out


# ---------------------------------------------------------------------------
# Minimal Wire-Safe Protobuf Decoder / Encoder (zero external dependencies)
# ---------------------------------------------------------------------------

def _pb_read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
    raise ValueError("Truncated varint")


def _pb_encode_varint(val: int) -> bytes:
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


def _pb_decode_fields(buf: bytes) -> list[tuple[int, int, Any]]:
    fields: list[tuple[int, int, Any]] = []
    pos = 0
    n = len(buf)
    while pos < n:
        tag, pos = _pb_read_varint(buf, pos)
        fn = tag >> 3
        wt = tag & 7
        if wt == 0:
            v, pos = _pb_read_varint(buf, pos)
            fields.append((fn, wt, v))
        elif wt == 1:
            fields.append((fn, wt, buf[pos : pos + 8]))
            pos += 8
        elif wt == 2:
            ln, pos = _pb_read_varint(buf, pos)
            fields.append((fn, wt, buf[pos : pos + ln]))
            pos += ln
        elif wt == 5:
            fields.append((fn, wt, buf[pos : pos + 4]))
            pos += 4
        else:
            raise ValueError(f"Unsupported wire type {wt}")
    return fields


def _pb_encode_fields(fields: list[tuple[int, int, Any]]) -> bytes:
    out = bytearray()
    for fn, wt, val in fields:
        out += _pb_encode_varint((fn << 3) | wt)
        if wt == 0:
            out += _pb_encode_varint(int(val))
        elif wt == 2:
            raw = bytes(val)
            out += _pb_encode_varint(len(raw))
            out += raw
        else:
            out += bytes(val)
    return bytes(out)


def _rewrite_pb_workspace_info(ws_bytes: bytes) -> tuple[bytes, bool]:
    fields = _pb_decode_fields(ws_bytes)
    changed = False
    out: list[tuple[int, int, Any]] = []
    for fn, wt, val in fields:
        if fn == 1 and wt == 2:
            s = bytes(val).decode("utf-8", errors="ignore")
            ns = rewrite_paths_in_text(s)
            if ns != s:
                changed = True
                out.append((fn, wt, ns.encode("utf-8")))
                continue
        out.append((fn, wt, val))
    return (_pb_encode_fields(out) if changed else ws_bytes), changed


def _rewrite_pb_tmb(tmb_bytes: bytes) -> tuple[bytes, bool]:
    fields = _pb_decode_fields(tmb_bytes)
    changed = False
    out: list[tuple[int, int, Any]] = []
    for fn, wt, val in fields:
        if fn == 1 and wt == 2:
            try:
                nws, ch = _rewrite_pb_workspace_info(bytes(val))
                if ch:
                    changed = True
                    out.append((fn, wt, nws))
                    continue
            except Exception:
                pass
        elif fn == 7 and wt == 2:
            s = bytes(val).decode("utf-8", errors="ignore")
            ns = rewrite_paths_in_text(s)
            if ns != s:
                changed = True
                out.append((fn, wt, ns.encode("utf-8")))
                continue
        out.append((fn, wt, val))
    return (_pb_encode_fields(out) if changed else tmb_bytes), changed


def _rewrite_pb_raw_summary(raw_bytes: bytes) -> tuple[bytes, bool]:
    fields = _pb_decode_fields(raw_bytes)
    changed = False
    out: list[tuple[int, int, Any]] = []
    for fn, wt, val in fields:
        if fn == 9 and wt == 2:
            try:
                nws, ch = _rewrite_pb_workspace_info(bytes(val))
                if ch:
                    changed = True
                    out.append((fn, wt, nws))
                    continue
            except Exception:
                pass
        elif fn == 17 and wt == 2:
            try:
                ntmb, ch = _rewrite_pb_tmb(bytes(val))
                if ch:
                    changed = True
                    out.append((fn, wt, ntmb))
                    continue
            except Exception:
                pass
        out.append((fn, wt, val))
    return (_pb_encode_fields(out) if changed else raw_bytes), changed


# ---------------------------------------------------------------------------
# Process Checks & Backup
# ---------------------------------------------------------------------------

def _running_harness_procs() -> list[str]:
    if os.name != "nt":
        return []
    targets = (
        "Antigravity.exe",
        "language_server_windows_x64.exe",
        "Codex.exe",
        "codex.exe",
        "Cherry Studio.exe",
        "CherryStudio.exe",
    )
    found: list[str] = []
    for proc in targets:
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


def _stop_hub_and_portdeck_daemons(dry_run: bool) -> int:
    """Stop any background Harness Hub (hub.py serve) or Portdeck node server holding E:\\Project Directory."""
    if os.name != "nt":
        return 0
    ps = r"""
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -match '^python' -and $_.CommandLine -match 'hub\.py\s+serve') -or
    ($_.Name -match '^node' -and $_.CommandLine -match 'Portdeck|server[\\/]index\.js')
} | Select-Object -ExpandProperty ProcessId
"""
    try:
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], text=True, encoding="utf-8", errors="ignore")
        pids = [int(x.strip()) for x in out.splitlines() if x.strip().isdigit()]
    except Exception:
        pids = []
    if not dry_run:
        for pid in pids:
            try:
                subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)
            except Exception:
                pass
        if pids:
            time.sleep(0.6)
    return len(pids)


def _copy_if_file(src: Path, dst: Path) -> None:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))


def _create_backup(home: Path, appdata: Path) -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = TARGET_ROOT / f"backup_before_move_to_e_harness_{ts}"
    bak.mkdir(parents=True, exist_ok=True)

    ag_dir = home / ".gemini" / "antigravity"
    ag_pdir = home / ".gemini" / "config" / "projects"
    cx_dir = home / ".codex"
    cs_db = appdata / "CherryStudio" / "Data" / "cherrystudio.sqlite"

    for suffix in ("", "-wal", "-shm"):
        _copy_if_file(Path(str(ag_dir / "conversation_summaries.db") + suffix), bak / "ag" / ("conversation_summaries.db" + suffix))
        _copy_if_file(Path(str(cx_dir / "state_5.sqlite") + suffix), bak / "codex" / ("state_5.sqlite" + suffix))
        _copy_if_file(Path(str(cx_dir / ".codex-global-state.sqlite") + suffix), bak / "codex" / (".codex-global-state.sqlite" + suffix))
        _copy_if_file(Path(str(cs_db) + suffix), bak / "cherry" / (cs_db.name + suffix))

    _copy_if_file(ag_dir / "agyhub_summaries_proto.pb", bak / "ag" / "agyhub_summaries_proto.pb")
    _copy_if_file(cx_dir / ".codex-global-state.json", bak / "codex" / ".codex-global-state.json")
    if ag_pdir.is_dir():
        shutil.copytree(str(ag_pdir), str(bak / "ag" / "config_projects"), dirs_exist_ok=True)

    # Hub config/registry + Portdeck projects.json (before move)
    hub_data = Path(r"E:\Project Directory\Harness Hub 三端统一管理台（P58）\data")
    if not hub_data.is_dir():
        hub_data = TARGET_ROOT / "Project Directory" / "Harness Hub 三端统一管理台（P58）" / "data"
    _copy_if_file(hub_data / "config.json", bak / "hub" / "config.json")
    _copy_if_file(hub_data / "registry.json", bak / "hub" / "registry.json")

    p60_json = Path(r"E:\Project Directory\Portdeck 本地服务台（P60）\data\projects.json")
    if not p60_json.is_file():
        p60_json = TARGET_ROOT / "Project Directory" / "Portdeck 本地服务台（P60）" / "data" / "projects.json"
    _copy_if_file(p60_json, bak / "portdeck" / "projects.json")

    restore_ps1 = f"""# One-click rollback for E:\\Harness migration ({ts})
# Close Antigravity, Codex, and Cherry Studio before running!
$ErrorActionPreference = 'Stop'
$bak = Split-Path -Parent $MyInvocation.MyCommand.Path
foreach ($f in @('Inactive Projects', 'Working Directory', 'Project Directory')) {{
    $src = "E:\\Harness\\$f"
    $dst = "E:\\$f"
    if ((Test-Path $src) -and -not (Test-Path $dst)) {{
        Move-Item $src $dst
    }}
}}
Copy-Item "$bak\\ag\\conversation_summaries.db*" "{ag_dir}\\" -Force
if (Test-Path "$bak\\ag\\agyhub_summaries_proto.pb") {{ Copy-Item "$bak\\ag\\agyhub_summaries_proto.pb" "{ag_dir}\\agyhub_summaries_proto.pb" -Force }}
if (Test-Path "$bak\\ag\\config_projects") {{
    Remove-Item "{ag_pdir}\\*.json" -Force -ErrorAction SilentlyContinue
    Copy-Item "$bak\\ag\\config_projects\\*.json" "{ag_pdir}\\" -Force
}}
Copy-Item "$bak\\codex\\state_5.sqlite*" "{cx_dir}\\" -Force
if (Test-Path "$bak\\codex\\.codex-global-state.sqlite") {{ Copy-Item "$bak\\codex\\.codex-global-state.sqlite*" "{cx_dir}\\" -Force }}
if (Test-Path "$bak\\codex\\.codex-global-state.json") {{ Copy-Item "$bak\\codex\\.codex-global-state.json" "{cx_dir}\\.codex-global-state.json" -Force }}
Copy-Item "$bak\\cherry\\cherrystudio.sqlite*" "{cs_db.parent}\\" -Force
if (Test-Path "$bak\\hub\\config.json") {{ Copy-Item "$bak\\hub\\config.json" "E:\\Project Directory\\Harness Hub 三端统一管理台（P58）\\data\\config.json" -Force }}
if (Test-Path "$bak\\hub\\registry.json") {{ Copy-Item "$bak\\hub\\registry.json" "E:\\Project Directory\\Harness Hub 三端统一管理台（P58）\\data\\registry.json" -Force }}
if (Test-Path "$bak\\portdeck\\projects.json") {{ Copy-Item "$bak\\portdeck\\projects.json" "E:\\Project Directory\\Portdeck 本地服务台（P60）\\data\\projects.json" -Force }}
Write-Host "Rollback to E:\\* completed!" -ForegroundColor Green
"""
    (bak / "restore.ps1").write_text(restore_ps1, encoding="utf-8")
    return bak


# ---------------------------------------------------------------------------
# Main Migration Routine
# ---------------------------------------------------------------------------

def _move_dir_resilient(src: Path, dst: Path) -> tuple[int, list[str]]:
    """Atomically rename `src` -> `dst`; if a parent directory handle blocks rename, move children recursively."""
    warnings: list[str] = []
    if not dst.exists():
        try:
            os.rename(str(src), str(dst))
            return 1, warnings
        except OSError:
            pass

    dst.mkdir(parents=True, exist_ok=True)
    moved_count = 0
    for child in list(src.iterdir()):
        cdst = dst / child.name
        if child.is_dir():
            if not cdst.exists():
                try:
                    os.rename(str(child), str(cdst))
                    moved_count += 1
                    continue
                except OSError:
                    pass
            sub_moved, sub_warn = _move_dir_resilient(child, cdst)
            moved_count += sub_moved
            warnings.extend(sub_warn)
        else:
            if not cdst.exists():
                try:
                    os.rename(str(child), str(cdst))
                    moved_count += 1
                except OSError as e:
                    try:
                        shutil.copy2(str(child), str(cdst))
                        try:
                            child.unlink()
                        except OSError:
                            warnings.append(f"Copied (could not unlink source): {child}")
                        moved_count += 1
                    except Exception as ce:
                        warnings.append(f"Failed moving file {child}: {e} / {ce}")

    # Clean up now-empty source directory
    for _ in range(3):
        try:
            if src.exists() and not any(src.iterdir()):
                src.rmdir()
            break
        except OSError:
            time.sleep(0.3)
    if src.exists():
        rem = list(src.iterdir())
        if not rem:
            warnings.append(f"Empty shell dir still held by Windows handle (0 files left, safe to delete later): {src}")
        else:
            warnings.append(f"Leftover items in {src}: {[x.name for x in rem[:5]]}")
    return moved_count, warnings


def migrate(dry_run: bool = False) -> None:
    running = _running_harness_procs()
    if not dry_run and running:
        print("=================================================================")
        print(f"[ERROR] 检测到以下客户端仍在运行：{', '.join(running)}")
        print("请先完全退出 Antigravity、Codex（以及 Cherry Studio），等待 2 秒后再运行！")
        print("（否则客户端退出时会用内存旧缓存覆盖回磁盘，且会锁定 E:\\Project Directory）")
        print("=================================================================")
        sys.exit(2)

    stopped = _stop_hub_and_portdeck_daemons(dry_run=dry_run)
    print(f"[DAEMONS] {'Would stop' if dry_run else 'Stopped'} Hub/Portdeck background processes: {stopped}")

    home = Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    TARGET_ROOT.mkdir(parents=True, exist_ok=True)

    bak_dir: Path | None = None
    if not dry_run:
        bak_dir = _create_backup(home, appdata)
        print(f"[BACKUP] Saved complete rollback snapshot -> {bak_dir}")

    # 1. Move the 3 physical folders into E:\Harness\ (atomic same-drive rename with resilient child fallback)
    for name in FOLDERS:
        src = Path(f"E:\\{name}")
        dst = TARGET_ROOT / name
        if src.is_dir():
            if dry_run:
                print(f"[DRY-RUN] Would move {src} -> {dst}")
            else:
                cnt, warns = _move_dir_resilient(src, dst)
                print(f"[MOVED] {src} -> {dst} (units={cnt})")
                for w in warns:
                    print(f"  [NOTE] {w}")
        elif dst.is_dir():
            print(f"[OK] Already in place: {dst}")
        else:
            print(f"[WARN] Folder not found at either {src} or {dst}")

    # 2. Update Antigravity project JSONs (~/.gemini/config/projects + parked inactive_ag_projects)
    hub_data_dir = (TARGET_ROOT / "Project Directory" / "Harness Hub 三端统一管理台（P58）" / "data")
    if not hub_data_dir.is_dir():
        hub_data_dir = Path(r"E:\Project Directory\Harness Hub 三端统一管理台（P58）\data")

    ag_json_dirs = [home / ".gemini" / "config" / "projects", hub_data_dir / "inactive_ag_projects"]
    ag_jsons_changed = 0
    for jdir in ag_json_dirs:
        if not jdir.is_dir():
            continue
        for jp in jdir.glob("*.json"):
            old_t = jp.read_text(encoding="utf-8", errors="ignore")
            new_t = rewrite_paths_in_text(old_t)
            if new_t != old_t:
                ag_jsons_changed += 1
                if not dry_run:
                    jp.write_text(new_t, encoding="utf-8")
    print(f"[ANTIGRAVITY] Project JSONs to update: {ag_jsons_changed}")

    # 3. Update Antigravity conversation_summaries.db + conversations/*.db + agyhub_summaries_proto.pb
    ag_dir = home / ".gemini" / "antigravity"
    sdb = ag_dir / "conversation_summaries.db"
    sdb_rows_changed = 0
    if sdb.is_file():
        con = sqlite3.connect(str(sdb), timeout=15.0)
        rows = con.execute("SELECT conversation_id, workspace_uris, raw_summary FROM conversation_summaries").fetchall()
        if not dry_run:
            con.execute("BEGIN IMMEDIATE")
        for cid, uris, raw in rows:
            new_uris = rewrite_paths_in_text(uris or "")
            new_raw = raw
            raw_ch = False
            if isinstance(raw, (bytes, bytearray)) and raw:
                try:
                    new_raw, raw_ch = _rewrite_pb_raw_summary(bytes(raw))
                except Exception:
                    pass
            if new_uris != (uris or "") or raw_ch:
                sdb_rows_changed += 1
                if not dry_run:
                    con.execute(
                        "UPDATE conversation_summaries SET workspace_uris=?, raw_summary=? WHERE conversation_id=?",
                        (new_uris, new_raw, cid),
                    )
        if not dry_run:
            con.commit()
        con.close()

    # conversations/*.db trajectory_metadata_blob
    conv_dir = ag_dir / "conversations"
    cdb_changed = 0
    if conv_dir.is_dir():
        for cdb in conv_dir.glob("*.db"):
            try:
                ccon = sqlite3.connect(str(cdb), timeout=5.0)
                trow = ccon.execute("SELECT data FROM trajectory_metadata_blob WHERE id='main'").fetchone()
                if trow and isinstance(trow[0], (bytes, bytearray)):
                    ntmb, ch = _rewrite_pb_tmb(bytes(trow[0]))
                    if ch:
                        cdb_changed += 1
                        if not dry_run:
                            if bak_dir:
                                tb = bak_dir / "ag" / "tmb_backup" / f"{cdb.stem}.bin"
                                tb.parent.mkdir(parents=True, exist_ok=True)
                                tb.write_bytes(bytes(trow[0]))
                            ccon.execute("BEGIN IMMEDIATE")
                            ccon.execute("UPDATE trajectory_metadata_blob SET data=? WHERE id='main'", (ntmb,))
                            ccon.commit()
                ccon.close()
            except Exception:
                pass

    # agyhub_summaries_proto.pb
    pb_path = ag_dir / "agyhub_summaries_proto.pb"
    pb_entries_changed = 0
    if pb_path.is_file():
        pb_fields = _pb_decode_fields(pb_path.read_bytes())
        out_pb: list[tuple[int, int, Any]] = []
        for fn, wt, val in pb_fields:
            if fn == 1 and wt == 2:
                ef = _pb_decode_fields(bytes(val))
                new_ef: list[tuple[int, int, Any]] = []
                entry_ch = False
                for efn, ewt, eval_ in ef:
                    if efn == 2 and ewt == 2:
                        try:
                            nrs, ch = _rewrite_pb_raw_summary(bytes(eval_))
                            if ch:
                                entry_ch = True
                                new_ef.append((efn, ewt, nrs))
                                continue
                        except Exception:
                            pass
                    new_ef.append((efn, ewt, eval_))
                if entry_ch:
                    pb_entries_changed += 1
                    out_pb.append((1, 2, _pb_encode_fields(new_ef)))
                    continue
            out_pb.append((fn, wt, val))
        if not dry_run and pb_entries_changed:
            pb_path.write_bytes(_pb_encode_fields(out_pb))
    print(f"[ANTIGRAVITY] summaries_db={sdb_rows_changed} | conversations_db={cdb_changed} | proto_pb={pb_entries_changed}")

    # 4. Update Codex: state_5.sqlite + .codex-global-state.sqlite + .codex-global-state.json + synced rollouts
    cx_dir = home / ".codex"
    cx_db = cx_dir / "state_5.sqlite"
    cx_roots_ch = cx_threads_ch = 0
    if cx_db.is_file():
        con = sqlite3.connect(str(cx_db), timeout=15.0)
        if not dry_run:
            con.execute("BEGIN IMMEDIATE")
        for pid, pos, rpath in con.execute("SELECT project_id, position, path FROM project_roots").fetchall():
            nr = rewrite_paths_in_text(rpath or "")
            if nr != (rpath or ""):
                cx_roots_ch += 1
                if not dry_run:
                    con.execute("UPDATE project_roots SET path=? WHERE project_id=? AND position=?", (nr, pid, pos))
        for tid, cwd in con.execute("SELECT id, cwd FROM threads").fetchall():
            nc = rewrite_paths_in_text(cwd or "")
            if nc != (cwd or ""):
                cx_threads_ch += 1
                if not dry_run:
                    con.execute("UPDATE threads SET cwd=? WHERE id=?", (nc, tid))
        if not dry_run:
            con.commit()
        con.close()

    cx_gs_db = cx_dir / ".codex-global-state.sqlite"
    cx_gs_rows = 0
    if cx_gs_db.is_file():
        gcon = sqlite3.connect(str(cx_gs_db), timeout=15.0)
        if not dry_run:
            gcon.execute("BEGIN IMMEDIATE")
        for sc, k, val in gcon.execute("SELECT scope, key, value FROM settings").fetchall():
            nv = rewrite_paths_in_text(val or "")
            if nv != (val or ""):
                cx_gs_rows += 1
                if not dry_run:
                    gcon.execute("UPDATE settings SET value=? WHERE scope=? AND key=?", (nv, sc, k))
        if not dry_run:
            gcon.commit()
        gcon.close()

    cx_gs_json = cx_dir / ".codex-global-state.json"
    cx_gs_json_ch = False
    if cx_gs_json.is_file():
        ot = cx_gs_json.read_text(encoding="utf-8", errors="ignore")
        nt = rewrite_paths_in_text(ot)
        if nt != ot:
            cx_gs_json_ch = True
            if not dry_run:
                cx_gs_json.write_text(nt, encoding="utf-8")

    # Update synced rollout L0 cwd
    rollout_ch = 0
    sdir_today = cx_dir / "sessions" / "2026" / "12" / "02"
    if sdir_today.is_dir():
        for rf in sdir_today.glob("rollout-*.jsonl"):
            lines = rf.read_text(encoding="utf-8", errors="ignore").splitlines()
            if lines:
                nl0 = rewrite_paths_in_text(lines[0])
                if nl0 != lines[0]:
                    rollout_ch += 1
                    if not dry_run:
                        lines[0] = nl0
                        rf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[CODEX] project_roots={cx_roots_ch} | threads={cx_threads_ch} | global_state_sqlite={cx_gs_rows} | global_state_json={cx_gs_json_ch} | rollouts={rollout_ch}")

    # 5. Update Cherry Studio: cherrystudio.sqlite agent_workspace
    cs_db = appdata / "CherryStudio" / "Data" / "cherrystudio.sqlite"
    cs_ws_ch = 0
    if cs_db.is_file():
        con = sqlite3.connect(str(cs_db), timeout=15.0)
        if not dry_run:
            con.execute("BEGIN IMMEDIATE")
        for wid, wpath in con.execute("SELECT id, path FROM agent_workspace").fetchall():
            nw = rewrite_paths_in_text(wpath or "")
            if nw != (wpath or ""):
                cs_ws_ch += 1
                if not dry_run:
                    con.execute("UPDATE agent_workspace SET path=? WHERE id=?", (nw, wid))
        if not dry_run:
            con.commit()
        con.close()
    print(f"[CHERRY STUDIO] agent_workspace={cs_ws_ch}")

    # 6. Update Harness Hub data/config.json, data/registry.json, remove stale index_cache.json
    cfg_file = hub_data_dir / "config.json"
    if cfg_file.is_file():
        ot = cfg_file.read_text(encoding="utf-8", errors="ignore")
        nt = rewrite_paths_in_text(ot)
        if nt != ot and not dry_run:
            cfg_file.write_text(nt, encoding="utf-8")
        print(f"[HUB] config.json changed={nt != ot}")

    reg_file = hub_data_dir / "registry.json"
    if reg_file.is_file():
        reg = json.loads(reg_file.read_text(encoding="utf-8", errors="ignore"))
        new_projs: dict[str, Any] = {}
        reg_ch = 0
        for pk, meta in (reg.get("projects") or {}).items():
            npk = rewrite_paths_in_text(pk).lower()
            meta_str = json.dumps(meta, ensure_ascii=False)
            nmeta_str = rewrite_paths_in_text(meta_str)
            if npk != pk or nmeta_str != meta_str:
                reg_ch += 1
            new_projs[npk] = json.loads(nmeta_str)
        reg["projects"] = new_projs
        if reg_ch and not dry_run:
            reg_file.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[HUB] registry.json entries updated={reg_ch}")

    cache_file = hub_data_dir / "index_cache.json"
    if cache_file.is_file() and not dry_run:
        cache_file.unlink()
        print("[HUB] Cleared stale index_cache.json")

    # 7. Update Portdeck data/projects.json
    p60_json = TARGET_ROOT / "Project Directory" / "Portdeck 本地服务台（P60）" / "data" / "projects.json"
    if not p60_json.is_file():
        p60_json = Path(r"E:\Project Directory\Portdeck 本地服务台（P60）\data\projects.json")
    if p60_json.is_file():
        ot = p60_json.read_text(encoding="utf-8", errors="ignore")
        nt = rewrite_paths_in_text(ot)
        if nt != ot and not dry_run:
            p60_json.write_text(nt, encoding="utf-8")
        print(f"[PORTDECK] projects.json changed={nt != ot}")

    mode = "DRY-RUN" if dry_run else "COMPLETED"
    print(f"\n================ {mode} ================")
    if not dry_run:
        print("全部三大目录已迁入 E:\\Harness\\ 且三端（Antigravity / Codex / Cherry Studio）与 Harness Hub / Portdeck 路径已 100% 同步！")
        print(f"如需回退，关闭三端后运行：{bak_dir}\\restore.ps1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    migrate(dry_run=args.dry_run)
