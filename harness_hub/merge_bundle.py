"""Cross-PC Slim Merge Bundle Exporter & Standalone Target Importer.

Unlike a full wipe-and-restore backup, `export_merge_bundle` packages:
  1. All active local projects with aggressive slim filtering (excluding caches, build artifacts,
     node_modules/.venv/.git, local backup/mirror blobs, >15 MB binaries, and heavy images/videos).
  2. Native Antigravity conversation state (project configs, conversation_summaries rows,
     consolidated conversations/<cid>.db files, annotations, and slimmed brain logs/artifacts).
  3. Native Codex conversation state (threads rows + rollout-*.jsonl files).
  4. `manifest.json` + standalone zero-dependency `merge_into_target.py` + `README_合并导入说明.txt`.

Running `merge_into_target.py` on the target PC (e.g. RIKKA):
  - Never overwrites existing target projects or target conversations (`INSERT OR IGNORE`).
  - Takes a full pre-merge rollback snapshot on the target PC before touching any DB/config.
  - Remaps all paths/URIs/Protobuf blobs from source root (`E:\\Harness`, `C:\\Users\\tanyu`)
    to target root (`D:\\Harness`, `C:\\Users\\shin`) wire-safely.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import DEFAULT_EXCLUDE_DIRS, DEFAULT_EXCLUDE_EXTS, load_config
from .native_ops.protobuf_utils import _ag_project_uris, _ag_projects_dir, _iter_ag_project_jsons
from .paths import is_subpath, normalize_path, path_key
from .registry import build_unified_index

MAX_FILE_BYTES = 15 * 1024 * 1024  # 15 MB

MERGE_EXCLUDE_DIRS: frozenset[str] = frozenset(
    {d.lower() for d in DEFAULT_EXCLUDE_DIRS}
    | {
        ".svn",
        ".hg",
        "bower_components",
        "pods",
        "deriveddata",
        "backups",
        "db_backups",
        "remote_nodes",
        "rollback_trash",
        "quarantine",
        "inactive_ag_projects",
    }
)

HEAVY_MEDIA_EXTS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".tga",
        ".tif",
        ".tiff",
        ".heic",
        ".avif",
        ".ico",
        ".apk",
        ".pak",
        ".pyd",
        ".pma",
        ".bhc",
        ".bsp",
        ".dds",
        ".exr",
        ".hdr",
        ".fbx",
        ".obj",
        ".blend",
        ".unitypackage",
    }
)

MERGE_EXCLUDE_EXTS: frozenset[str] = frozenset({e.lower() for e in DEFAULT_EXCLUDE_EXTS} | HEAVY_MEDIA_EXTS)

UI_IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp"})
UI_IMAGE_MAX_BYTES: int = 2 * 1024 * 1024  # 2 MB
CODE_ASSET_DIRS: frozenset[str] = frozenset(
    {
        "src",
        "public",
        "assets",
        "static",
        "icons",
        "icon",
        "images",
        "img",
        "res",
        "resources",
        "studio",
        "frontend",
        "web",
        "client",
        "app",
        "ui",
        "electron",
        "build-resources",
        "components",
        "extension",
    }
)
GENERATED_MEDIA_DIRS: frozenset[str] = frozenset(
    {
        "output",
        "outputs",
        "generated",
        "renders",
        "frames",
        "shots",
        "storyboard",
        "datasets",
        "dataset",
        "downloads",
        "captures",
        "screenshots",
        "export",
        "exports",
    }
)


def _should_keep_ui_image(rel_proj: str, rel_file: str, ext: str, size: int) -> bool:
    """Keep UI icons/code assets (<=2 MB) inside engineering projects so frontend/Electron builds succeed."""
    if ext not in UI_IMAGE_EXTS or size > UI_IMAGE_MAX_BYTES:
        return False
    if not rel_proj.replace("\\", "/").lower().startswith("project directory/"):
        return False
    parts = [p.lower() for p in Path(rel_file.replace("\\", "/")).parts[:-1]]
    if any(part in GENERATED_MEDIA_DIRS for part in parts):
        return False
    return (not parts) or any(part in CODE_ASSET_DIRS for part in parts)

BRAIN_MEDIA_EXTS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".mp4",
        ".mov",
        ".mkv",
        ".avi",
        ".wav",
        ".mp3",
        ".zip",
        ".7z",
        ".rar",
        ".pdf",
    }
)


def _is_inactive_path(p: str) -> bool:
    low = normalize_path(p or "").replace("/", "\\").lower()
    return "\\inactive projects\\" in low or low.endswith("\\inactive projects")


def _sqlite_backup_to_temp(src_db: Path, tmp_dir: Path, name_hint: str = "") -> Path:
    """Safely consolidate WAL + DB into a standalone temp SQLite file."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    dst = tmp_dir / (name_hint or src_db.name)
    if dst.exists():
        dst.unlink()
    try:
        scon = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True, timeout=8.0)
    except sqlite3.OperationalError:
        scon = sqlite3.connect(str(src_db), timeout=8.0)
    try:
        dcon = sqlite3.connect(str(dst))
        try:
            scon.backup(dcon)
        finally:
            dcon.close()
    finally:
        scon.close()
    return dst


def _encode_row_values(cols: list[str], row: tuple[Any, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col, val in zip(cols, row):
        if isinstance(val, (bytes, bytearray, memoryview)):
            out[col] = {"__b64__": base64.b64encode(bytes(val)).decode("ascii")}
        else:
            out[col] = val
    return out


def _infer_source_harness_root(cfg: dict[str, Any], active_projs: list[dict[str, Any]]) -> str:
    roots = [normalize_path(r) for r in (cfg.get("workspace_roots") or []) if r]
    for r in roots:
        low = r.lower().replace("/", "\\")
        if low.endswith("\\project directory") or low.endswith("\\working directory"):
            return str(Path(r).parent)
    if active_projs:
        p0 = normalize_path(active_projs[0]["path"])
        return str(Path(p0).parent.parent)
    return str(Path.home() / "Harness")


def _build_readme_text(manifest: dict[str, Any]) -> str:
    counts = manifest.get("counts") or {}
    return f"""Harness Hub 跨电脑增量合并迁移包
====================================
生成时间：{manifest.get('created_at')}
源电脑根目录：{manifest.get('source_harness_root')}
包含内容：
  - 瘦身活跃项目：{counts.get('projects', 0)} 个（{counts.get('slim_files', 0)} 个文件，保留工程项目 UI 图标/前端资源图片 {counts.get('ui_images_kept', 0)} 个，自动跳过缓存/构建/生成媒体大图/大二进制及本地镜像备份）
  - Antigravity 原生会话：{counts.get('ag_conversations', 0)} 条（含 {counts.get('ag_conv_dbs', 0)} 个对话库、summaries 记录与精简 brain 日志）
  - Codex 原生会话：{counts.get('codex_threads', 0)} 条（含 {counts.get('codex_rollouts', 0)} 个 rollout JSONL 轨迹）

【安全原则】
1. 绝对不覆盖 RIKKA 现有项目文件夹或已有历史会话（所有数据库合并严格使用 INSERT OR IGNORE）。
2. 导入前会在目标电脑 <目标根目录>\\Backups\\pre_merge_import_<时间戳>\\ 自动完整备份并生成一键恢复脚本 restore.ps1。

【在 RIKKA 电脑上的使用步骤（2 步完成）】
1. **先关闭 RIKKA 上的 Codex 客户端**（避免退出时内存旧缓存覆盖数据库）。
2. 将本压缩包直接解压（或无需解压直接用脚本读取 `.zip`）：
   - 先预演检查（不修改任何文件）：
     python merge_into_target.py --bundle Harness_Merge_to_RIKKA_xxx.zip --dry-run
   - 确认无误后正式合并导入：
     python merge_into_target.py --bundle Harness_Merge_to_RIKKA_xxx.zip
   （注：如果已经解压到文件夹，在解压目录里直接运行 `python merge_into_target.py` 即可，会自动识别 D:\\Harness）
3. 导入完成后，回到主控电脑打开 Harness 控制台 → 切到 **RIKKA** → 点击顶栏绿色按钮 **「RIKKA · AG ⇄ Codex」**。
   它会自动把合并后的全部活跃项目写入 Codex 侧边栏与 config.toml trusted 配置。
4. 最后重新打开 RIKKA 上的 Codex，并重启一次 Antigravity 即可无缝续聊所有会话。
"""


STANDALONE_IMPORTER_SCRIPT = r'''#!/usr/bin/env python3
r"""Standalone Harness Hub Cross-PC Non-Destructive Merge Importer (Python 3 stdlib only).

Merges exported slimmed projects + native Antigravity & Codex conversations into a target PC
(e.g. RIKKA) WITHOUT overwriting existing target projects or existing conversation history.

Usage:
  1. Dry-run preview directly from zip (safe, makes 0 changes):
       python merge_into_target.py --bundle Harness_Merge_to_RIKKA_xxx.zip --dry-run

  2. Merge directly from zip into auto-detected D:\Harness (or explicit --target-harness-root):
       python merge_into_target.py --bundle Harness_Merge_to_RIKKA_xxx.zip

  3. Or run inside an extracted bundle directory:
       python merge_into_target.py --dry-run
       python merge_into_target.py
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable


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


def is_subpath(child: str, parent: str) -> bool:
    ck = pkey(child).rstrip("\\/")
    pk = pkey(parent).rstrip("\\/")
    if not ck or not pk:
        return False
    if ck == pk:
        return True
    sep = "\\" if os.name == "nt" else "/"
    return ck.startswith(pk + sep)


def to_file_uri(p: str, encode_colon: bool = True) -> str:
    s = norm_path(p).replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        rest = urllib.parse.quote(s[2:], safe="/")
        sep = "%3A" if encode_colon else ":"
        return f"file:///{drive}{sep}{rest}"
    return "file://" + urllib.parse.quote(s, safe="/")


def replace_path_prefix(raw: str, old_norm: str, new_norm: str) -> str | None:
    if not raw or not isinstance(raw, str) or not old_norm or not new_norm:
        return None
    stripped = raw.strip()
    is_uri = stripped.lower().startswith("file://")
    is_ext = stripped.startswith("\\\\?\\")
    encode_colon = ("%3a" in stripped.lower()) if is_uri else True
    cur = norm_path(stripped)
    if not cur or not is_subpath(cur, old_norm):
        return None
    if pkey(cur) == pkey(old_norm):
        updated = new_norm
    else:
        rel = os.path.relpath(cur, old_norm)
        updated = norm_path(os.path.join(new_norm, rel))
    if is_uri:
        return to_file_uri(updated, encode_colon=encode_colon)
    if is_ext and os.name == "nt":
        return "\\\\?\\" + updated
    return updated


def rewrite_any_path(raw: str, replacements: list[tuple[str, str]]) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    for old_p, new_p in replacements:
        if not old_p or not new_p:
            continue
        if pkey(old_p) == pkey(new_p):
            continue
        res = replace_path_prefix(raw, old_p, new_p)
        if res is not None:
            return res
    return None


# ---------------------------------------------------------------------------
# Wire-safe Protobuf Rewriter (exact varint + length-delimited preservation)
# ---------------------------------------------------------------------------

def _pb_read_varint(buf: bytes, i: int) -> tuple[int, int]:
    val = 0
    shift = 0
    n = len(buf)
    while i < n:
        b = buf[i]
        i += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, i
        shift += 7
        if shift > 70:
            raise ValueError("varint overflow")
    raise ValueError("truncated varint")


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
    i = 0
    n = len(buf)
    fields: list[tuple[int, int, Any]] = []
    while i < n:
        tag, i = _pb_read_varint(buf, i)
        fnum = tag >> 3
        wtype = tag & 7
        if fnum <= 0:
            raise ValueError("invalid field number")
        if wtype == 0:
            val, i = _pb_read_varint(buf, i)
            fields.append((fnum, wtype, val))
        elif wtype == 1:
            if i + 8 > n:
                raise ValueError("truncated 64-bit")
            fields.append((fnum, wtype, buf[i : i + 8]))
            i += 8
        elif wtype == 2:
            ln, i = _pb_read_varint(buf, i)
            if i + ln > n:
                raise ValueError("truncated length-delimited")
            fields.append((fnum, wtype, buf[i : i + ln]))
            i += ln
        elif wtype == 5:
            if i + 4 > n:
                raise ValueError("truncated 32-bit")
            fields.append((fnum, wtype, buf[i : i + 4]))
            i += 4
        else:
            raise ValueError(f"unsupported wire type {wtype}")
    return fields


def _pb_encode_fields(fields: list[tuple[int, int, Any]]) -> bytes:
    out = bytearray()
    for fnum, wtype, val in fields:
        out.extend(_pb_encode_varint((fnum << 3) | wtype))
        if wtype == 0:
            out.extend(_pb_encode_varint(int(val)))
        elif wtype in (1, 5):
            out.extend(val)
        elif wtype == 2:
            out.extend(_pb_encode_varint(len(val)))
            out.extend(val)
    return bytes(out)


def _is_clean_utf8_text(b: bytes) -> str | None:
    if not b:
        return None
    try:
        s = b.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if any(ord(c) < 32 and c not in "\n\r\t" for c in s):
        return None
    return s


def pb_rewrite_bytes(
    buf: bytes,
    str_fn: Callable[[tuple[int, ...], str], str | None],
    path: tuple[int, ...] = (),
    max_depth: int = 8,
) -> tuple[bytes, bool]:
    if not buf or len(path) > max_depth:
        return buf, False
    try:
        fields = _pb_decode_fields(buf)
    except Exception:
        return buf, False

    changed = False
    new_fields: list[tuple[int, int, Any]] = []
    for fnum, wtype, val in fields:
        if wtype == 2 and val:
            fpath = path + (fnum,)
            txt = _is_clean_utf8_text(val)
            if txt is not None:
                replaced = str_fn(fpath, txt)
                if replaced is not None and replaced != txt:
                    new_fields.append((fnum, wtype, replaced.encode("utf-8")))
                    changed = True
                    continue
            if txt is None or not txt.startswith(("http://", "https://", "file://")):
                sub_bytes, sub_changed = pb_rewrite_bytes(val, str_fn, fpath, max_depth=max_depth)
                if sub_changed:
                    new_fields.append((fnum, wtype, sub_bytes))
                    changed = True
                    continue
        new_fields.append((fnum, wtype, val))

    if not changed:
        return buf, False
    return _pb_encode_fields(new_fields), True


def decode_row_dict(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, dict) and set(v.keys()) == {"__b64__"}:
            out[k] = base64.b64decode(v["__b64__"])
        else:
            out[k] = v
    return out


class BundleSource:
    """Unified reader over either an extracted directory or a .zip archive."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.is_zip = path.is_file() and path.suffix.lower() == ".zip"
        self.zf = zipfile.ZipFile(path, "r") if self.is_zip else None
        self._names = self.zf.namelist() if self.zf else []

    def close(self) -> None:
        if self.zf is not None:
            self.zf.close()

    def exists(self, rel: str) -> bool:
        rel_posix = rel.replace("\\", "/").lstrip("/")
        if self.zf is not None:
            return rel_posix in set(self._names)
        return (self.path / rel_posix).is_file()

    def read_bytes(self, rel: str) -> bytes:
        rel_posix = rel.replace("\\", "/").lstrip("/")
        if self.zf is not None:
            return self.zf.read(rel_posix)
        return (self.path / rel_posix).read_bytes()

    def read_json(self, rel: str) -> Any:
        return json.loads(self.read_bytes(rel).decode("utf-8"))

    def list_prefix(self, prefix: str) -> list[str]:
        pref = prefix.replace("\\", "/").lstrip("/")
        if pref and not pref.endswith("/"):
            pref += "/"
        if self.zf is not None:
            return [n for n in self._names if n.startswith(pref) and not n.endswith("/")]
        base = self.path / pref
        if not base.is_dir():
            return []
        return [
            p.relative_to(self.path).as_posix()
            for p in sorted(base.rglob("*"))
            if p.is_file()
        ]

    def copy_to(self, rel: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        rel_posix = rel.replace("\\", "/").lstrip("/")
        if self.zf is not None:
            with self.zf.open(rel_posix, "r") as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
        else:
            shutil.copy2(str(self.path / rel_posix), str(dest))


def detect_target_harness_root() -> str:
    if os.name == "nt":
        for drive in ("D", "E", "C", "F", "G"):
            cand = f"{drive}:\\Harness"
            if os.path.isdir(os.path.join(cand, "Project Directory")) or os.path.isdir(cand):
                return cand
    for cand_p in (Path.home() / "Harness", Path("/Harness")):
        if cand_p.is_dir():
            return str(cand_p)
    return "D:\\Harness" if os.name == "nt" else str(Path.home() / "Harness")


def check_codex_running() -> list[str]:
    if os.name != "nt":
        return []
    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "$ErrorActionPreference='SilentlyContinue'; "
                "Get-Process | Where-Object { $_.ProcessName -match '^codex$' -or ($_.Path -match 'OpenAI\\.Codex') } | "
                "Select-Object -ExpandProperty ProcessName -Unique",
            ],
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=10,
        )
        return [ln.strip() for ln in out.splitlines() if ln.strip()]
    except Exception:
        return []


def backup_target_state(target_harness_root: Path) -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak_dir = target_harness_root / "Backups" / f"pre_merge_import_{ts}"
    bak_dir.mkdir(parents=True, exist_ok=True)
    home = Path.home()

    def _bak_sqlite(src: Path, rel: str) -> None:
        if not src.is_file():
            return
        dst = bak_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            sc = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=5.0)
        except sqlite3.OperationalError:
            sc = sqlite3.connect(str(src), timeout=5.0)
        try:
            dc = sqlite3.connect(str(dst))
            try:
                sc.backup(dc)
            finally:
                dc.close()
        finally:
            sc.close()

    def _bak_file(src: Path, rel: str) -> None:
        if src.is_file():
            dst = bak_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dst))

    cx_dir = home / ".codex"
    _bak_sqlite(cx_dir / "state_5.sqlite", "codex/state_5.sqlite")
    _bak_sqlite(cx_dir / ".codex-global-state.sqlite", "codex/.codex-global-state.sqlite")
    _bak_file(cx_dir / ".codex-global-state.json", "codex/.codex-global-state.json")
    _bak_file(cx_dir / "config.toml", "codex/config.toml")

    ag_dir = home / ".gemini" / "antigravity"
    _bak_sqlite(ag_dir / "conversation_summaries.db", "antigravity/conversation_summaries.db")
    ag_pdir = home / ".gemini" / "config" / "projects"
    if ag_pdir.is_dir():
        for jp in ag_pdir.glob("*.json"):
            _bak_file(jp, f"antigravity/projects/{jp.name}")

    restore_ps1 = f"""# One-click rollback for merge_into_target ({ts})
$ErrorActionPreference = 'Stop'
$bak = "{bak_dir}"
$cx = Join-Path $env:USERPROFILE ".codex"
$ag = Join-Path $env:USERPROFILE ".gemini\\antigravity"
$agP = Join-Path $env:USERPROFILE ".gemini\\config\\projects"
if (Test-Path "$bak\\codex\\state_5.sqlite") {{ Copy-Item "$bak\\codex\\state_5.sqlite" "$cx\\state_5.sqlite" -Force }}
if (Test-Path "$bak\\codex\\.codex-global-state.sqlite") {{ Copy-Item "$bak\\codex\\.codex-global-state.sqlite" "$cx\\.codex-global-state.sqlite" -Force }}
if (Test-Path "$bak\\codex\\.codex-global-state.json") {{ Copy-Item "$bak\\codex\\.codex-global-state.json" "$cx\\.codex-global-state.json" -Force }}
if (Test-Path "$bak\\codex\\config.toml") {{ Copy-Item "$bak\\codex\\config.toml" "$cx\\config.toml" -Force }}
if (Test-Path "$bak\\antigravity\\conversation_summaries.db") {{ Copy-Item "$bak\\antigravity\\conversation_summaries.db" "$ag\\conversation_summaries.db" -Force }}
if (Test-Path "$bak\\antigravity\\projects") {{ Copy-Item "$bak\\antigravity\\projects\\*.json" "$agP\\" -Force }}
Write-Host "Rollback complete!" -ForegroundColor Green
"""
    (bak_dir / "restore.ps1").write_text(restore_ps1, encoding="utf-8")
    return bak_dir


def _rewrite_ag_conv_db_inplace(db_path: Path, replacements: list[tuple[str, str]]) -> bool:
    changed_any = False
    con = sqlite3.connect(str(db_path), timeout=8.0)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "trajectory_metadata_blob" in tables:
            rows = con.execute("SELECT id, data FROM trajectory_metadata_blob").fetchall()
            for row_id, raw_blob in rows:
                if not isinstance(raw_blob, (bytes, bytearray)):
                    continue
                nb, ch = pb_rewrite_bytes(
                    bytes(raw_blob),
                    lambda _fp, s: rewrite_any_path(s, replacements) if s.lower().startswith("file://") else None,
                )
                if ch:
                    con.execute("UPDATE trajectory_metadata_blob SET data = ? WHERE id = ?", (nb, row_id))
                    changed_any = True
        if changed_any:
            con.commit()
    finally:
        con.close()
    return changed_any


def _ag_project_uris(obj: dict[str, Any]) -> list[str]:
    uris: list[str] = []
    for res in (obj.get("projectResources") or {}).get("resources") or []:
        if not isinstance(res, dict):
            continue
        fu = res.get("folderUri")
        if isinstance(fu, str) and fu:
            uris.append(fu)
        gf = res.get("gitFolder")
        if isinstance(gf, dict):
            gfu = gf.get("folderUri")
            if isinstance(gfu, str) and gfu:
                uris.append(gfu)
    return uris


def _sqlite_integrity_ok(db_path: Path) -> str:
    if not db_path.is_file():
        return "missing"
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        return str(con.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        con.close()


def run_merge_import(
    source_path: Path,
    *,
    target_harness_root: str | None = None,
    dry_run: bool = False,
    overwrite_projects: bool = False,
    skip_projects: bool = False,
    skip_codex: bool = False,
    skip_antigravity: bool = False,
    allow_codex_running: bool = False,
) -> dict[str, Any]:
    src = BundleSource(source_path)
    try:
        if not src.exists("manifest.json"):
            raise RuntimeError(f"在 {source_path} 中未找到 manifest.json")
        manifest = src.read_json("manifest.json")

        target_root = norm_path(target_harness_root or detect_target_harness_root())
        target_home = norm_path(str(Path.home()))
        source_root = norm_path(manifest.get("source_harness_root") or "E:\\Harness")
        source_home = norm_path(manifest.get("source_home") or "")

        # Ordered path replacements: explicit per-project overrides, then harness root, then user home
        replacements: list[tuple[str, str]] = []
        for pm in manifest.get("project_path_mappings") or []:
            old_p = norm_path(pm.get("old_path") or "")
            rel_p = str(pm.get("rel_path") or "").replace("/", os.sep).strip("\\/")
            if old_p and rel_p:
                replacements.append((old_p, norm_path(os.path.join(target_root, rel_p))))
        if source_root:
            replacements.append((source_root, target_root))
        if source_home:
            replacements.append((source_home, target_home))

        if not dry_run and not skip_codex and not allow_codex_running:
            running = check_codex_running()
            if running:
                raise RuntimeError(
                    f"检测到目标电脑 Codex 正在运行 ({', '.join(running)})！\n"
                    "请先完全关闭 Codex 客户端后再运行本脚本（避免退出时内存旧缓存覆盖写入数据库）。"
                )

        bak_dir = ""
        if not dry_run:
            bak_dir = str(backup_target_state(Path(target_root)))

        stats: dict[str, Any] = {
            "dry_run": dry_run,
            "source_root": source_root,
            "target_root": target_root,
            "target_home": target_home,
            "backup_dir": bak_dir,
            "projects": {"extracted": 0, "skipped_existing": 0, "files_copied": 0},
            "antigravity": {
                "project_jsons_added": 0,
                "project_jsons_skipped": 0,
                "summaries_inserted": 0,
                "summaries_skipped_existing": 0,
                "conv_dbs_copied": 0,
                "conv_dbs_rewritten": 0,
                "annotations_copied": 0,
                "brain_files_copied": 0,
            },
            "codex": {
                "threads_inserted": 0,
                "threads_skipped_existing": 0,
                "rollouts_copied": 0,
                "rollouts_rewritten": 0,
            },
            "integrity": {},
        }

        # ------------------------------------------------------------------
        # Step 1: Extract slimmed project files (never overwrite existing folders by default)
        # ------------------------------------------------------------------
        if not skip_projects:
            projects_meta = manifest.get("projects") or []
            existing_proj_rels: set[str] = set()
            for pm in projects_meta:
                rel_p = str(pm.get("rel_path") or "").replace("\\", "/").strip("/")
                if not rel_p:
                    continue
                dst_dir = Path(target_root) / rel_p
                if dst_dir.exists() and not overwrite_projects:
                    existing_proj_rels.add(rel_p)
                    stats["projects"]["skipped_existing"] += 1
                else:
                    stats["projects"]["extracted"] += 1

            proj_entries = src.list_prefix("projects")
            for entry in proj_entries:
                sub = entry[len("projects/") :]
                # Match against project rel_path (2 segments like Project Directory/<name>)
                parts = sub.split("/")
                rel_proj = "/".join(parts[:2]) if len(parts) >= 2 else parts[0]
                if rel_proj in existing_proj_rels:
                    continue
                stats["projects"]["files_copied"] += 1
                if not dry_run:
                    dst_file = Path(target_root) / sub
                    src.copy_to(entry, dst_file)

        # ------------------------------------------------------------------
        # Step 2: Merge Antigravity (projects, conv_dbs, annotations, brain, summaries)
        # ------------------------------------------------------------------
        if not skip_antigravity:
            home = Path.home()
            ag_pdir = home / ".gemini" / "config" / "projects"
            ag_dir = home / ".gemini" / "antigravity"
            ag_conv_dir = ag_dir / "conversations"
            ag_ann_dir = ag_dir / "annotations"
            ag_brain_dir = ag_dir / "brain"

            # Existing AG project URI keys on target so we don't duplicate project configs
            existing_ag_pks: set[str] = set()
            if ag_pdir.is_dir():
                for jp in ag_pdir.glob("*.json"):
                    try:
                        obj = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                        for u in _ag_project_uris(obj):
                            existing_ag_pks.add(pkey(u))
                    except Exception:
                        pass

            for entry in src.list_prefix("conversations/antigravity/projects"):
                if not entry.endswith(".json"):
                    continue
                obj = src.read_json(entry)
                new_pks: list[str] = []
                for res in (obj.get("projectResources") or {}).get("resources") or []:
                    if not isinstance(res, dict):
                        continue
                    for key in ("folderUri",):
                        u = res.get(key)
                        if isinstance(u, str) and u:
                            nu = rewrite_any_path(u, replacements) or u
                            res[key] = nu
                            new_pks.append(pkey(nu))
                    gf = res.get("gitFolder")
                    if isinstance(gf, dict) and isinstance(gf.get("folderUri"), str):
                        nu = rewrite_any_path(gf["folderUri"], replacements) or gf["folderUri"]
                        gf["folderUri"] = nu
                        new_pks.append(pkey(nu))

                if new_pks and any(k in existing_ag_pks for k in new_pks):
                    stats["antigravity"]["project_jsons_skipped"] += 1
                    continue
                dst_jp = ag_pdir / Path(entry).name
                if dst_jp.exists():
                    dst_jp = ag_pdir / f"{uuid.uuid4()}.json"
                stats["antigravity"]["project_jsons_added"] += 1
                existing_ag_pks.update(new_pks)
                if not dry_run:
                    dst_jp.parent.mkdir(parents=True, exist_ok=True)
                    dst_jp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            # Annotations & brain
            for entry in src.list_prefix("conversations/antigravity/annotations"):
                dst_a = ag_ann_dir / Path(entry).name
                if not dst_a.exists():
                    stats["antigravity"]["annotations_copied"] += 1
                    if not dry_run:
                        src.copy_to(entry, dst_a)

            for entry in src.list_prefix("conversations/antigravity/brain"):
                sub = entry[len("conversations/antigravity/brain/") :]
                dst_b = ag_brain_dir / sub
                if not dst_b.exists():
                    stats["antigravity"]["brain_files_copied"] += 1
                    if not dry_run:
                        src.copy_to(entry, dst_b)

            # Conversation SQLite DBs (<cid>.db) with wire-safe Protobuf rewrite
            for entry in src.list_prefix("conversations/antigravity/conv_dbs"):
                dst_db = ag_conv_dir / Path(entry).name
                if dst_db.exists():
                    continue
                stats["antigravity"]["conv_dbs_copied"] += 1
                if not dry_run:
                    src.copy_to(entry, dst_db)
                    if _rewrite_ag_conv_db_inplace(dst_db, replacements):
                        stats["antigravity"]["conv_dbs_rewritten"] += 1

            # conversation_summaries.db merge (INSERT OR IGNORE)
            if src.exists("conversations/antigravity/summaries.json"):
                sum_data = src.read_json("conversations/antigravity/summaries.json")
                rows = sum_data.get("rows") or []
                parents = sum_data.get("parents") or []
                ag_sdb = ag_dir / "conversation_summaries.db"
                if dry_run:
                    if ag_sdb.is_file():
                        con = sqlite3.connect(f"file:{ag_sdb}?mode=ro", uri=True, timeout=5.0)
                        try:
                            existing_ids = {r[0] for r in con.execute("SELECT conversation_id FROM conversation_summaries").fetchall()}
                        finally:
                            con.close()
                    else:
                        existing_ids = set()
                    for r in rows:
                        if r.get("conversation_id") in existing_ids:
                            stats["antigravity"]["summaries_skipped_existing"] += 1
                        else:
                            stats["antigravity"]["summaries_inserted"] += 1
                elif ag_sdb.is_file() and rows:
                    con = sqlite3.connect(str(ag_sdb), timeout=10.0)
                    try:
                        target_cols = [c[1] for c in con.execute("PRAGMA table_info(conversation_summaries)").fetchall()]
                        existing_ids = {r[0] for r in con.execute("SELECT conversation_id FROM conversation_summaries").fetchall()}
                        con.execute("BEGIN IMMEDIATE")
                        for raw_r in rows:
                            r = decode_row_dict(raw_r)
                            cid = str(r.get("conversation_id") or "")
                            if not cid or cid in existing_ids:
                                stats["antigravity"]["summaries_skipped_existing"] += 1
                                continue
                            # Rewrite workspace_uris
                            w_raw = r.get("workspace_uris")
                            if isinstance(w_raw, str) and w_raw.strip():
                                try:
                                    w_arr = json.loads(w_raw)
                                    if isinstance(w_arr, list):
                                        r["workspace_uris"] = json.dumps(
                                            [(rewrite_any_path(u, replacements) or u) if isinstance(u, str) else u for u in w_arr],
                                            ensure_ascii=False,
                                        )
                                except Exception:
                                    pass
                            # Rewrite raw_summary protobuf blob
                            rb = r.get("raw_summary")
                            if isinstance(rb, (bytes, bytearray)):
                                nb, _ = pb_rewrite_bytes(
                                    bytes(rb),
                                    lambda _fp, s: rewrite_any_path(s, replacements) if s.lower().startswith("file://") else None,
                                )
                                r["raw_summary"] = nb
                            if isinstance(r.get("app_data_dir"), str) and r["app_data_dir"]:
                                r["app_data_dir"] = norm_path(str(ag_dir))

                            insert_cols = [c for c in target_cols if c in r]
                            sql = (
                                f"INSERT OR IGNORE INTO conversation_summaries ({','.join(insert_cols)}) "
                                f"VALUES ({','.join('?' for _ in insert_cols)})"
                            )
                            cur = con.execute(sql, [r[c] for c in insert_cols])
                            if cur.rowcount > 0:
                                stats["antigravity"]["summaries_inserted"] += 1
                                existing_ids.add(cid)
                            else:
                                stats["antigravity"]["summaries_skipped_existing"] += 1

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

        # ------------------------------------------------------------------
        # Step 3: Merge Codex (rollouts + state_5.sqlite threads via INSERT OR IGNORE)
        # ------------------------------------------------------------------
        if not skip_codex and src.exists("conversations/codex/threads.json"):
            cx_dir = Path.home() / ".codex"
            cx_sessions = cx_dir / "sessions"
            cx_db = cx_dir / "state_5.sqlite"
            cx_data = src.read_json("conversations/codex/threads.json")
            t_rows = cx_data.get("rows") or []

            # Copy and rewrite rollout JSONL files (both session_meta.cwd and turn_context.cwd)
            for r in t_rows:
                bundle_rel = str(r.get("_bundle_rollout_rel") or "")
                session_rel = str(r.get("_session_rel") or "")
                if not bundle_rel or not src.exists(bundle_rel):
                    continue
                if not session_rel:
                    session_rel = f"imported/{Path(bundle_rel).name}"
                dst_roll = cx_sessions / session_rel
                if dst_roll.exists():
                    continue
                stats["codex"]["rollouts_copied"] += 1
                raw_thread_cwd = str(r.get("cwd") or "")
                fallback_target_cwd = rewrite_any_path(raw_thread_cwd, replacements) or norm_path(raw_thread_cwd)
                if not dry_run:
                    raw_txt = src.read_bytes(bundle_rel).decode("utf-8", errors="ignore")
                    out_lines: list[str] = []
                    rewrote_meta = False
                    for ln in raw_txt.splitlines():
                        if not ln.strip():
                            continue
                        try:
                            obj = json.loads(ln)
                            otype = obj.get("type")
                            if otype in ("session_meta", "turn_context") and isinstance(obj.get("payload"), dict):
                                old_cwd = obj["payload"].get("cwd") or ""
                                new_cwd = rewrite_any_path(old_cwd, replacements)
                                if not new_cwd and fallback_target_cwd and pkey(old_cwd) != pkey(fallback_target_cwd):
                                    new_cwd = fallback_target_cwd
                                if new_cwd:
                                    obj["payload"]["cwd"] = new_cwd
                                    rewrote_meta = True
                                out_lines.append(json.dumps(obj, ensure_ascii=False))
                                continue
                        except Exception:
                            pass
                        out_lines.append(ln)
                    dst_roll.parent.mkdir(parents=True, exist_ok=True)
                    dst_roll.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
                    if rewrote_meta:
                        stats["codex"]["rollouts_rewritten"] += 1

            # Merge threads into target state_5.sqlite (INSERT OR IGNORE)
            if dry_run:
                if cx_db.is_file():
                    con = sqlite3.connect(f"file:{cx_db}?mode=ro", uri=True, timeout=5.0)
                    try:
                        existing_tids = {row[0] for row in con.execute("SELECT id FROM threads").fetchall()}
                    finally:
                        con.close()
                else:
                    existing_tids = set()
                for r in t_rows:
                    if r.get("id") in existing_tids:
                        stats["codex"]["threads_skipped_existing"] += 1
                    else:
                        stats["codex"]["threads_inserted"] += 1
            elif cx_db.is_file() and t_rows:
                con = sqlite3.connect(str(cx_db), timeout=10.0)
                try:
                    target_cols = [c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()]
                    existing_tids = {row[0] for row in con.execute("SELECT id FROM threads").fetchall()}
                    con.execute("BEGIN IMMEDIATE")
                    for raw_r in t_rows:
                        r = decode_row_dict(raw_r)
                        tid = str(r.get("id") or "")
                        if not tid or tid in existing_tids:
                            stats["codex"]["threads_skipped_existing"] += 1
                            continue
                        session_rel = str(raw_r.get("_session_rel") or "")
                        if isinstance(r.get("cwd"), str) and r["cwd"]:
                            nc = rewrite_any_path(r["cwd"], replacements)
                            if nc:
                                r["cwd"] = nc
                        if session_rel:
                            target_rp = norm_path(str(cx_sessions / session_rel))
                            if os.name == "nt" and len(target_rp) >= 2 and target_rp[1] == ":":
                                r["rollout_path"] = "\\\\?\\" + target_rp
                            else:
                                r["rollout_path"] = target_rp
                        elif isinstance(r.get("rollout_path"), str) and r["rollout_path"]:
                            nrp = rewrite_any_path(r["rollout_path"], replacements)
                            if nrp:
                                r["rollout_path"] = nrp
                        # Let AG <-> Codex aligner bind clean target project_id
                        if "project_id" in r:
                            r["project_id"] = None

                        insert_cols = [c for c in target_cols if c in r]
                        sql = (
                            f"INSERT OR IGNORE INTO threads ({','.join(insert_cols)}) "
                            f"VALUES ({','.join('?' for _ in insert_cols)})"
                        )
                        cur = con.execute(sql, [r[c] for c in insert_cols])
                        if cur.rowcount > 0:
                            stats["codex"]["threads_inserted"] += 1
                            existing_tids.add(tid)
                        else:
                            stats["codex"]["threads_skipped_existing"] += 1
                    con.commit()
                finally:
                    con.close()

        # Integrity checks
        stats["integrity"] = {
            "codex_state_5": _sqlite_integrity_ok(Path.home() / ".codex" / "state_5.sqlite"),
            "ag_summaries_db": _sqlite_integrity_ok(Path.home() / ".gemini" / "antigravity" / "conversation_summaries.db"),
        }
        return stats
    finally:
        src.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Harness Hub Cross-PC Non-Destructive Merge Importer")
    ap.add_argument("--bundle", default="", help="Optional .zip bundle path (defaults to directory of this script)")
    ap.add_argument("--target-harness-root", default="", help="Target Harness root (auto-detects D:\\Harness)")
    ap.add_argument("--dry-run", action="store_true", help="Preview plan without writing any files or DBs")
    ap.add_argument("--overwrite-projects", action="store_true", help="Overwrite existing project directories (default: skip)")
    ap.add_argument("--skip-projects", action="store_true")
    ap.add_argument("--skip-codex", action="store_true")
    ap.add_argument("--skip-antigravity", action="store_true")
    ap.add_argument("--allow-codex-running", action="store_true")
    args = ap.parse_args()

    src_path = Path(args.bundle).resolve() if args.bundle else Path(__file__).resolve().parent
    res = run_merge_import(
        src_path,
        target_harness_root=args.target_harness_root or None,
        dry_run=args.dry_run,
        overwrite_projects=args.overwrite_projects,
        skip_projects=args.skip_projects,
        skip_codex=args.skip_codex,
        skip_antigravity=args.skip_antigravity,
        allow_codex_running=args.allow_codex_running,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not args.dry_run:
        print("\n[下一步] 请在主控电脑打开 Harness 控制台 → 切换到该主机 → 点击「AG ⇄ Codex 同步」对齐侧边栏与 trusted 配置，随后重开 Codex 并重启 Antigravity。")


if __name__ == "__main__":
    main()
'''


def export_merge_bundle(
    output_zip: str | Path | None = None,
    *,
    include_media: bool = False,
) -> dict[str, Any]:
    """Export all active projects (slimmed) + native AG & Codex conversations into a merge-ready zip."""
    cfg = load_config()
    idx = build_unified_index(cfg, save_cache=False)

    active_projs = [
        p
        for p in idx.get("projects", [])
        if p.get("exists")
        and p.get("status") not in ("archived", "quarantined", "inactive", "deleted")
        and not _is_inactive_path(p.get("path") or "")
    ]
    active_projs.sort(key=lambda p: (p.get("display_name") or p.get("folder_name") or "").lower())
    active_ids = {p["id"] for p in active_projs}
    active_pks = {path_key(p["path"]) for p in active_projs}

    source_harness_root = normalize_path(_infer_source_harness_root(cfg, active_projs))
    source_home = normalize_path(str(Path.home()))

    if output_zip:
        out_path = Path(output_zip)
    else:
        ts = time.strftime("%Y%m%d_%H%M%S")
        out_path = Path(source_harness_root) / "Backups" / f"Harness_Merge_to_RIKKA_{ts}.zip"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    active_convs = [
        c
        for c in idx.get("conversations", [])
        if c.get("status") not in ("archived", "quarantined") and c.get("project_id") in active_ids
    ]
    ag_cids = sorted({c["native_id"] for c in active_convs if c["harness"] == "antigravity" and c.get("native_id")})
    cx_nids = sorted({c["native_id"] for c in active_convs if c["harness"] == "codex" and c.get("native_id")})

    project_manifest_items: list[dict[str, Any]] = []
    project_path_mappings: list[dict[str, str]] = []
    total_slim_files = 0
    total_slim_bytes = 0
    ui_images_kept = 0
    ui_images_bytes = 0
    ag_conv_dbs_added = 0
    ag_proj_jsons_added = 0
    ag_annotations_added = 0
    ag_brain_files_added = 0
    cx_rollouts_added = 0
    ag_summaries_count = 0
    cx_threads_count = 0

    excl_dirs = MERGE_EXCLUDE_DIRS
    excl_exts = {e.lower() for e in DEFAULT_EXCLUDE_EXTS} if include_media else MERGE_EXCLUDE_EXTS

    tmp_root = Path(tempfile.mkdtemp(prefix="harness_merge_export_"))
    try:
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as zf:
            # 1. Slimmed active project folders
            for p in active_projs:
                norm_p = normalize_path(p["path"])
                if is_subpath(norm_p, source_harness_root):
                    rel_proj = os.path.relpath(norm_p, source_harness_root).replace("\\", "/")
                else:
                    group = "Working Directory" if p.get("root_group") == "working" else "Project Directory"
                    rel_proj = f"{group}/{p['folder_name']}"

                project_path_mappings.append({"old_path": norm_p, "rel_path": rel_proj})
                p_files = 0
                p_bytes = 0
                is_hub_self = "harness hub" in p["folder_name"].lower()

                for dp, dns, fns in os.walk(norm_p):
                    rel_dir = os.path.relpath(dp, norm_p).replace("\\", "/")
                    kept_dirs: list[str] = []
                    for d in dns:
                        dl = d.lower()
                        if dl in excl_dirs:
                            continue
                        if is_hub_self and rel_dir in (".", "") and dl == "data":
                            # Skip P58 runtime backups/mirrors/journal caches completely
                            continue
                        kept_dirs.append(d)
                    dns[:] = kept_dirs

                    for fn in fns:
                        ext = Path(fn).suffix.lower()
                        fp = os.path.join(dp, fn)
                        try:
                            sz = os.path.getsize(fp)
                        except OSError:
                            continue
                        if sz > MAX_FILE_BYTES:
                            continue
                        rel_file = os.path.relpath(fp, norm_p).replace("\\", "/")
                        is_kept_ui_img = False
                        if ext in excl_exts:
                            if not include_media and _should_keep_ui_image(rel_proj, rel_file, ext, sz):
                                is_kept_ui_img = True
                            else:
                                continue
                        arcname = f"projects/{rel_proj}/{rel_file}"
                        try:
                            zf.write(fp, arcname)
                            p_files += 1
                            p_bytes += sz
                            if is_kept_ui_img:
                                ui_images_kept += 1
                                ui_images_bytes += sz
                        except OSError:
                            continue

                total_slim_files += p_files
                total_slim_bytes += p_bytes
                project_manifest_items.append(
                    {
                        "id": p["id"],
                        "folder_name": p["folder_name"],
                        "display_name": p.get("display_name") or p["folder_name"],
                        "rel_path": rel_proj,
                        "slim_files": p_files,
                        "slim_bytes": p_bytes,
                    }
                )

            # 2. Antigravity config/projects/*.json
            for jp, obj in _iter_ag_project_jsons():
                uris = _ag_project_uris(obj)
                if any(path_key(u) in active_pks for u in uris):
                    zf.write(jp, f"conversations/antigravity/projects/{jp.name}")
                    ag_proj_jsons_added += 1

            # 3. Antigravity conversation_summaries.db rows
            ag_dir = Path(cfg["harnesses"]["antigravity"]["data_dir"])
            ag_sdb = Path(cfg["harnesses"]["antigravity"]["summaries_db"])
            if ag_sdb.is_file() and ag_cids:
                snap_sdb = _sqlite_backup_to_temp(ag_sdb, tmp_root, "conversation_summaries.db")
                con = sqlite3.connect(f"file:{snap_sdb}?mode=ro", uri=True)
                try:
                    cols = [c[1] for c in con.execute("PRAGMA table_info(conversation_summaries)").fetchall()]
                    cid_set = set(ag_cids)
                    serialized_rows: list[dict[str, Any]] = []
                    for row in con.execute(f"SELECT {','.join(cols)} FROM conversation_summaries"):
                        rd = _encode_row_values(cols, row)
                        if str(rd.get("conversation_id") or "") in cid_set:
                            serialized_rows.append(rd)
                    parent_rows: list[dict[str, str]] = []
                    tbls = {t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "conversation_parents" in tbls:
                        for c_id, p_id in con.execute("SELECT conversation_id, parent_id FROM conversation_parents"):
                            if str(c_id) in cid_set:
                                parent_rows.append({"conversation_id": str(c_id), "parent_id": str(p_id)})
                finally:
                    con.close()
                snap_sdb.unlink(missing_ok=True)
                ag_summaries_count = len(serialized_rows)
                zf.writestr(
                    "conversations/antigravity/summaries.json",
                    json.dumps({"columns": cols, "rows": serialized_rows, "parents": parent_rows}, ensure_ascii=False),
                )

            # 4. Antigravity conversations/<cid>.db, annotations, and slimmed brain/<cid>/
            ag_brain_dir = Path(cfg["harnesses"]["antigravity"]["brain_dir"])
            for cid in ag_cids:
                conv_db = ag_dir / "conversations" / f"{cid}.db"
                if conv_db.is_file():
                    tmp_cdb = _sqlite_backup_to_temp(conv_db, tmp_root, f"{cid}.db")
                    zf.write(tmp_cdb, f"conversations/antigravity/conv_dbs/{cid}.db")
                    tmp_cdb.unlink(missing_ok=True)
                    ag_conv_dbs_added += 1

                ann = ag_dir / "annotations" / f"{cid}.pbtxt"
                if ann.is_file():
                    zf.write(ann, f"conversations/antigravity/annotations/{cid}.pbtxt")
                    ag_annotations_added += 1

                bdir = ag_brain_dir / cid
                if bdir.is_dir():
                    for dp, dns, fns in os.walk(bdir):
                        dns[:] = [d for d in dns if d.lower() not in (".browser_sandbox", "browser_sandbox")]
                        for fn in fns:
                            ext = Path(fn).suffix.lower()
                            if not include_media and ext in BRAIN_MEDIA_EXTS:
                                continue
                            fp = os.path.join(dp, fn)
                            try:
                                sz = os.path.getsize(fp)
                            except OSError:
                                continue
                            if sz > MAX_FILE_BYTES:
                                continue
                            rel_b = os.path.relpath(fp, bdir).replace("\\", "/")
                            zf.write(fp, f"conversations/antigravity/brain/{cid}/{rel_b}")
                            ag_brain_files_added += 1

            # 5. Codex state_5.sqlite threads + rollout-*.jsonl
            cx_db = Path(cfg["harnesses"]["codex"]["state_db"])
            cx_sessions = normalize_path(cfg["harnesses"]["codex"]["sessions_dir"])
            if cx_db.is_file() and cx_nids:
                snap_cx = _sqlite_backup_to_temp(cx_db, tmp_root, "state_5.sqlite")
                con = sqlite3.connect(f"file:{snap_cx}?mode=ro", uri=True)
                try:
                    cols = [c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()]
                    nid_set = set(cx_nids)
                    cx_rows_out: list[dict[str, Any]] = []
                    for row in con.execute(f"SELECT {','.join(cols)} FROM threads"):
                        rd = _encode_row_values(cols, row)
                        if str(rd.get("id") or "") not in nid_set:
                            continue
                        rp = normalize_path(str(rd.get("rollout_path") or ""))
                        if rp and os.path.isfile(rp):
                            if cx_sessions and is_subpath(rp, cx_sessions):
                                sess_rel = os.path.relpath(rp, cx_sessions).replace("\\", "/")
                            else:
                                sess_rel = f"imported/{Path(rp).name}"
                            bundle_rel = f"conversations/codex/rollouts/{sess_rel}"
                            zf.write(rp, bundle_rel)
                            rd["_session_rel"] = sess_rel
                            rd["_bundle_rollout_rel"] = bundle_rel
                            cx_rollouts_added += 1
                        cx_rows_out.append(rd)
                finally:
                    con.close()
                snap_cx.unlink(missing_ok=True)
                cx_threads_count = len(cx_rows_out)
                zf.writestr(
                    "conversations/codex/threads.json",
                    json.dumps({"columns": cols, "rows": cx_rows_out}, ensure_ascii=False),
                )

            manifest = {
                "version": 1,
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "source_harness_root": source_harness_root,
                "source_home": source_home,
                "slim_excluded_media": not include_media,
                "project_path_mappings": project_path_mappings,
                "projects": project_manifest_items,
                "counts": {
                    "projects": len(project_manifest_items),
                    "slim_files": total_slim_files,
                    "slim_bytes": total_slim_bytes,
                    "ui_images_kept": ui_images_kept,
                    "ui_images_bytes": ui_images_bytes,
                    "ag_conversations": len(ag_cids),
                    "ag_summaries_exported": ag_summaries_count,
                    "ag_project_jsons": ag_proj_jsons_added,
                    "ag_conv_dbs": ag_conv_dbs_added,
                    "ag_annotations": ag_annotations_added,
                    "ag_brain_files": ag_brain_files_added,
                    "codex_threads": cx_threads_count,
                    "codex_rollouts": cx_rollouts_added,
                },
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.writestr("merge_into_target.py", STANDALONE_IMPORTER_SCRIPT)
            zf.writestr("README_合并导入说明.txt", _build_readme_text(manifest))
    finally:
        import shutil

        shutil.rmtree(tmp_root, ignore_errors=True)

    archive_bytes = out_path.stat().st_size if out_path.is_file() else 0
    return {
        "ok": True,
        "output_zip": str(out_path),
        "archive_bytes": archive_bytes,
        "archive_mb": round(archive_bytes / (1024 * 1024), 2),
        "archive_gb": round(archive_bytes / (1024**3), 3),
        "counts": manifest["counts"],
    }
