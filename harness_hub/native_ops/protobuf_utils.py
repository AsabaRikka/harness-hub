"""Wire-safe Protobuf rewriter, URI/path helpers, and Antigravity/Codex metadata utilities."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

from ..config import HUB_ROOT
from ..journal import snapshot_files
from ..paths import is_subpath, normalize_path, path_key

# ---------------------------------------------------------------------------
# URI & Path Helpers
# ---------------------------------------------------------------------------

def _to_file_uri(norm_path: str, encode_colon: bool = True) -> str:
    p = norm_path.replace("\\", "/")
    if len(p) >= 2 and p[1] == ":":
        drive = p[0].lower()
        rest = urllib.parse.quote(p[2:], safe="/")
        sep = "%3A" if encode_colon else ":"
        return f"file:///{drive}{sep}{rest}"
    return "file://" + urllib.parse.quote(p, safe="/")


def _replace_path_prefix(raw: str, old_norm: str, new_norm: str) -> str | None:
    """Replace path prefix preserving URI encoding (%3A vs :), \\\\?\\ prefix, and slash style."""
    if not raw or not isinstance(raw, str):
        return None
    stripped = raw.strip()
    is_uri = stripped.lower().startswith("file://")
    is_ext = stripped.startswith("\\\\?\\")
    encode_colon = ("%3a" in stripped.lower()) if is_uri else True
    cur_norm = normalize_path(stripped)
    if not cur_norm or not is_subpath(cur_norm, old_norm):
        return None
    if path_key(cur_norm) == path_key(old_norm):
        updated = new_norm
    else:
        rel = os.path.relpath(cur_norm, old_norm)
        updated = normalize_path(os.path.join(new_norm, rel))
    if is_uri:
        return _to_file_uri(updated, encode_colon=encode_colon)
    if is_ext and os.name == "nt":
        return "\\\\?\\" + updated
    return updated


def _ag_projects_dir() -> Path:
    return Path.home() / ".gemini" / "config" / "projects"


def _ag_annotations_dir(cfg: dict[str, Any]) -> Path:
    db_path = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if db_path:
        return Path(db_path).parent / "annotations"
    return Path.home() / ".gemini" / "antigravity" / "annotations"


def _ag_conversations_dir(cfg: dict[str, Any]) -> Path:
    db_path = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if db_path:
        return Path(db_path).parent / "conversations"
    return Path.home() / ".gemini" / "antigravity" / "conversations"


def _ag_summaries_proto_path(cfg: dict[str, Any]) -> Path:
    db_path = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if db_path:
        return Path(db_path).parent / "agyhub_summaries_proto.pb"
    return Path.home() / ".gemini" / "antigravity" / "agyhub_summaries_proto.pb"


def _codex_root(cfg: dict[str, Any]) -> Path:
    db_path = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
    if db_path:
        return Path(db_path).parent
    return Path.home() / ".codex"


# ---------------------------------------------------------------------------
# Wire-Safe Protobuf Rewriter (exact varint + length-delimited preservation)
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
    """Wire-safely rewrite matching UTF-8 string fields inside a protobuf blob, updating all enclosing lengths."""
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
            # Try descending as nested protobuf message (only if not plain ASCII URL/UUID/title)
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


def _pb_contains_ascii(buf: bytes, needle: str) -> bool:
    return bool(buf and needle and needle.encode("utf-8") in buf)


def _rewrite_agyhub_proto_file(
    cfg: dict[str, Any],
    op_id: str,
    file_snapshots: list[dict[str, Any]],
    str_fn: Callable[[tuple[int, ...], str], str | None],
    target_cid: str = "",
) -> bool:
    pb_path = _ag_summaries_proto_path(cfg)
    if not pb_path.is_file():
        return False
    try:
        raw = pb_path.read_bytes()
        if target_cid and not _pb_contains_ascii(raw, target_cid):
            return False
        if target_cid:
            # Rewrite only inside top-level entry containing target_cid
            fields = _pb_decode_fields(raw)
            changed = False
            out_fields = []
            for fnum, wtype, val in fields:
                if wtype == 2 and _pb_contains_ascii(val, target_cid):
                    nv, ch = pb_rewrite_bytes(val, str_fn, (fnum,))
                    if ch:
                        changed = True
                        out_fields.append((fnum, wtype, nv))
                        continue
                out_fields.append((fnum, wtype, val))
            if not changed:
                return False
            updated = _pb_encode_fields(out_fields)
        else:
            updated, changed = pb_rewrite_bytes(raw, str_fn)
            if not changed:
                return False
        file_snapshots.extend(snapshot_files(op_id, [str(pb_path)]))
        pb_path.write_bytes(updated)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Antigravity Helpers (pbtxt & project JSONs)
# ---------------------------------------------------------------------------

def _escape_pbtxt_str(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")


def _update_pbtxt_title(pbtxt_path: Path, new_title: str) -> None:
    escaped = _escape_pbtxt_str(new_title)
    if pbtxt_path.is_file():
        content = pbtxt_path.read_text(encoding="utf-8", errors="replace")
        # Match title:"..." respecting escaped quotes
        pat = re.compile(r'title\s*:\s*"(?:[^"\\]|\\.)*"')
        if pat.search(content):
            updated = pat.sub(f'title:"{escaped}"', content, count=1)
        else:
            updated = f'title:"{escaped}"  {content.lstrip()}'
    else:
        pbtxt_path.parent.mkdir(parents=True, exist_ok=True)
        now_s = int(time.time())
        updated = f'title:"{escaped}"  last_user_view_time:{{seconds:{now_s}  nanos:0}}\n'
    pbtxt_path.write_text(updated, encoding="utf-8")


def _try_ag_live_rename(cid: str, new_title: str) -> bool:
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "")
    csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "")
    if not addr or not csrf:
        return False
    try:
        req = urllib.request.Request(
            f"http://{addr}/product.v1.ConversationService/UpdateConversation",
            data=json.dumps({"conversationId": cid, "annotations": {"title": new_title}}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": csrf,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3):
            return True
    except Exception:
        return False


def _iter_ag_project_jsons() -> list[tuple[Path, dict[str, Any]]]:
    pdir = _ag_projects_dir()
    if not pdir.is_dir():
        return []
    out: list[tuple[Path, dict[str, Any]]] = []
    for p in sorted(pdir.glob("*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                out.append((p, obj))
        except Exception:
            continue
    return out


def _ag_project_uris(obj: dict[str, Any]) -> list[str]:
    res = (obj.get("projectResources") or {}).get("resources") or []
    out: list[str] = []
    for r in res:
        if not isinstance(r, dict):
            continue
        furi = r.get("folderUri") or (r.get("gitFolder") or {}).get("folderUri")
        if furi:
            out.append(str(furi))
    return out


def _find_or_create_ag_project(
    target_path: str,
    display_name: str,
    op_id: str,
    file_snapshots: list[dict[str, Any]],
) -> tuple[str, Path | None]:
    """Find Antigravity project JSON matching target_path, or create one cleanly."""
    tk = path_key(target_path)
    for jp, obj in _iter_ag_project_jsons():
        for u in _ag_project_uris(obj):
            if path_key(normalize_path(u)) == tk:
                return str(obj.get("id") or jp.stem), jp

    pdir = _ag_projects_dir()
    if not pdir.exists():
        return "", None
    new_pid = str(uuid.uuid4())
    jp = pdir / f"{new_pid}.json"
    file_snapshots.extend(snapshot_files(op_id, [str(jp)]))
    payload = {
        "id": new_pid,
        "name": display_name or Path(target_path).name,
        "projectResources": {
            "resources": [{"folderUri": _to_file_uri(normalize_path(target_path), encode_colon=True)}]
        },
        "permissionGrants": {"v2Migrated": True},
        "settings": {},
        "isWorkspaceOnly": False,
    }
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return new_pid, jp


def _update_ag_conversation_db(
    cfg: dict[str, Any],
    cid: str,
    op_id: str,
    blob_reverts: list[dict[str, Any]],
    str_fn: Callable[[tuple[int, ...], str], str | None],
) -> bool:
    """Wire-safely update trajectory_metadata_blob inside conversations/<cid>.db with full blob rollback."""
    cdb = _ag_conversations_dir(cfg) / f"{cid}.db"
    if not cdb.is_file():
        return False
    try:
        con = sqlite3.connect(str(cdb), timeout=6.0)
        rows = con.execute("SELECT id, data FROM trajectory_metadata_blob").fetchall()
        updates = []
        for rid, blob in rows:
            if isinstance(blob, (bytes, bytearray)):
                nb, ch = pb_rewrite_bytes(bytes(blob), str_fn)
                if ch:
                    rsnap = Path(HUB_ROOT) / "data" / "journal" / "snapshots" / op_id / f"ag_tmeta_{cid[:8]}_{rid}.bin"
                    rsnap.parent.mkdir(parents=True, exist_ok=True)
                    rsnap.write_bytes(bytes(blob))
                    blob_reverts.append({
                        "db": str(cdb), "table": "trajectory_metadata_blob",
                        "pk_col": "id", "pk_val": rid,
                        "col": "data", "snap_file": str(rsnap),
                    })
                    updates.append((nb, rid))
        if updates:
            con.execute("BEGIN IMMEDIATE")
            con.executemany("UPDATE trajectory_metadata_blob SET data = ? WHERE id = ?", updates)
            con.commit()
            con.close()
            return True
        con.close()
    except Exception:
        pass
    return False


