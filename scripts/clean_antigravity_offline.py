"""Offline Antigravity Zombie-Duplicate Cleaner.

Why offline?
Antigravity's running Hub / Language Server keeps `conversation_summaries.db` and
`agyhub_summaries_proto.pb` cached in RAM and flushes them back to disk on shutdown.
Running this script AFTER Antigravity & language_server_windows_x64.exe have exited
permanently removes all duplicate mirror summaries and orphan FTS/protobuf entries.
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HUB_ROOT = Path(__file__).resolve().parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from harness_hub.config import DATA_DIR, load_config
from harness_hub.native_ops.protobuf_utils import _pb_decode_fields, _pb_encode_fields
from harness_hub.registry import build_unified_index

MIRROR_RE = re.compile(r"^\[(Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS)\]\s*", re.I)
UUID_RE = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
KEEP_SURVIVORS = {
    "6fb7038b-986a-49e9-828f-0fc7bed3eebb",
    "e0169e25-fa6b-4020-89cc-7c7851720855",
}


AG_PROCS = ("Antigravity.exe", "language_server.exe", "language_server_windows_x64.exe")


def _running_ag_procs() -> list[str]:
    found = []
    for proc in AG_PROCS:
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


def _stop_antigravity() -> None:
    print("[1/5] 正在关闭 Antigravity 与后台语言服务 (language_server.exe)，释放内存缓存...", flush=True)
    for proc in AG_PROCS:
        subprocess.run(["taskkill", "/F", "/IM", proc], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        if not _running_ag_procs():
            break
        time.sleep(0.4)
    time.sleep(1.2)
    still = _running_ag_procs()
    if still:
        print(f"[ERROR] 仍有进程未退出: {still}，请手动关闭后再试。", flush=True)
        sys.exit(1)
    print("      已确认 Antigravity 与 language_server.exe 完全离线。", flush=True)


def _prefix_key(title: str) -> str:
    s = MIRROR_RE.sub("", (title or "").strip()).strip()
    s = re.sub(r"\s+", " ", s).rstrip("…. ").lower()
    return s[:32]


def main() -> None:
    if "--kill" in sys.argv:
        _stop_antigravity()
    else:
        still = _running_ag_procs()
        if still:
            print(f"[ERROR] 检测到正在运行: {', '.join(still)}。请加 --kill 参数或先手动退出 Antigravity。")
            sys.exit(2)

    ag = Path.home() / ".gemini" / "antigravity"
    db_path = ag / "conversation_summaries.db"
    pb_path = ag / "agyhub_summaries_proto.pb"

    # 2. Backup
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = DATA_DIR / "backups" / f"pre_ag_offline_clean_{ts}"
    bak.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db_path) + suffix)
        if p.is_file():
            shutil.copy2(p, bak / p.name)
    if pb_path.is_file():
        shutil.copy2(pb_path, bak / pb_path.name)
    print(f"[2/5] 已备份数据库与 Protobuf -> {bak}")

    # 3. Clean conversation_summaries.db (including conversations_fts + WAL flush)
    con = sqlite3.connect(str(db_path), timeout=15.0)
    rows = con.execute(
        "SELECT conversation_id, workspace_uris, title, last_modified_time "
        "FROM conversation_summaries ORDER BY last_modified_time ASC"
    ).fetchall()

    seen_mirrors: dict[tuple[str, str], str] = {}
    spam_ids: set[str] = set()
    for cid, uris, title, _ in rows:
        t = (title or "").strip()
        if cid in KEEP_SURVIVORS:
            continue
        low = t.lower()
        if ("0729" in t or "tafang_batch" in low or "codex project" in low) and cid not in KEEP_SURVIVORS:
            spam_ids.add(cid)
            continue
        if MIRROR_RE.match(t):
            k = ((uris or "").lower(), _prefix_key(t))
            if k in seen_mirrors:
                spam_ids.add(cid)
                continue
            seen_mirrors[k] = cid

    print(f"[3/5] 识别到待永久清除的重复/僵尸会话: {len(spam_ids)} 条")
    if spam_ids:
        id_params = [(cid,) for cid in spam_ids]
        con.executemany("DELETE FROM conversation_summaries WHERE conversation_id = ?", id_params)
        for tbl in ("conversations_fts", "conversation_parents"):
            try:
                con.executemany(f"DELETE FROM {tbl} WHERE conversation_id = ?", id_params)
            except Exception:
                pass
        con.commit()
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    # Offline remove empty -wal / -shm so fresh cold boot reads only the cleaned main DB
    for suffix in ("-wal", "-shm"):
        wp = Path(str(db_path) + suffix)
        if wp.is_file():
            try:
                wp.unlink()
            except OSError:
                pass

    # Remove leftover files for spam IDs
    for cid in spam_ids:
        for p in (
            ag / "conversations" / f"{cid}.db",
            ag / "conversations" / f"{cid}.pb",
            ag / "annotations" / f"{cid}.pbtxt",
        ):
            if p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass
        bdir = ag / "brain" / cid
        if bdir.is_dir():
            shutil.rmtree(bdir, ignore_errors=True)

    # 4. Wire-safely prune agyhub_summaries_proto.pb
    dropped_pb = 0
    if pb_path.is_file():
        raw = pb_path.read_bytes()
        fields = _pb_decode_fields(raw)
        kept = []
        for fnum, wtype, val in fields:
            if wtype == 2 and isinstance(val, (bytes, bytearray)):
                uuids = {m.group(0).decode("ascii").lower() for m in UUID_RE.finditer(val)}
                if uuids & spam_ids:
                    dropped_pb += 1
                    continue
                if (b"0729" in val or b"tafang_batch" in val or b"019facb2" in val or b"codex project" in val) and not (uuids & KEEP_SURVIVORS):
                    dropped_pb += 1
                    continue
            kept.append((fnum, wtype, val))
        new_raw = _pb_encode_fields(kept)
        pb_path.write_bytes(new_raw)
        print(f"[4/5] 已同步裁剪 agyhub_summaries_proto.pb: 删除 {dropped_pb} 条 ({len(raw)} -> {len(new_raw)} 字节)")

    # 5. Refresh Hub cache & verify
    con = sqlite3.connect(str(db_path), timeout=5.0)
    rem = con.execute(
        "SELECT conversation_id, title FROM conversation_summaries "
        "WHERE title LIKE '%0729%' OR title LIKE '%tafang_batch%' OR title LIKE '%codex project%' OR title LIKE '%塔防买量%'"
    ).fetchall()
    con.close()
    print(f"[5/5] 复核通过！DB 剩余相关会话仅 {len(rem)} 条:")
    for r in rem:
        print("      -", r[1])
    try:
        build_unified_index(load_config(), save_cache=True)
    except Exception:
        pass

    if "--relaunch" in sys.argv:
        ag_exe = Path.home() / "AppData" / "Local" / "Programs" / "Antigravity" / "Antigravity.exe"
        if ag_exe.is_file():
            print("正在重新启动 Antigravity...")
            subprocess.Popen([str(ag_exe)], creationflags=0x00000008)


if __name__ == "__main__":
    main()
