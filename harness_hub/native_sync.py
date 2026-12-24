"""Native cross-harness conversation sync: inject conversations (with Thinking) into Codex, Cherry Studio, or Antigravity."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .adapters import read_conversation_messages
from .ag_native_writer import ensure_antigravity_project, write_native_antigravity_conversation
from .config import DATA_DIR
from .handoff import (
    format_conversation_markdown,
    generate_handoff_markdown,
    sync_shared_memory_bridge,
    write_handoff_to_project,
)
from .paths import normalize_path, path_key


def _format_tool_trace_block(tools: list[str] | None) -> str:
    """Build a compact structured action trace so the target harness model knows what files/commands ran."""
    if not tools:
        return ""
    priority: list[str] = []
    reads: list[str] = []
    seen: set[str] = set()
    for t in tools:
        s = str(t or "").strip()
        if not s:
            continue
        k = s.lower()
        if k in seen:
            continue
        seen.add(k)
        if s.startswith("读取文件:"):
            reads.append(s)
        else:
            priority.append(s)
    chosen = priority[:24]
    if reads and len(chosen) < 24:
        chosen.extend(reads[: min(6, 24 - len(chosen))])
    if not chosen:
        return ""
    return "[工具与代码操作轨迹]\n" + "\n".join(f"- {x}" for x in chosen)


def _find_antigravity_project_id(cwd: str) -> str:
    """Match a local folder path against ~/.gemini/config/projects/*.json to get Antigravity's native projectId."""
    target_key = path_key(cwd)
    if not target_key:
        return ""
    pdir = Path.home() / ".gemini" / "config" / "projects"
    if not pdir.is_dir():
        return ""
    for jp in pdir.glob("*.json"):
        try:
            obj = json.loads(jp.read_text(encoding="utf-8"))
            pid = str(obj.get("id") or jp.stem).strip()
            resources = (obj.get("projectResources") or {}).get("resources") or []
            for item in resources:
                if not isinstance(item, dict):
                    continue
                furi = item.get("folderUri") or (item.get("gitFolder") or {}).get("folderUri")
                if furi and path_key(normalize_path(str(furi))) == target_key:
                    return pid
        except Exception:
            continue
    return ""


def backup_sqlite_before_write(db_path: str, tag: str = "sync") -> str:
    """Create a safe timestamped copy of a SQLite DB before mutating it (keeps latest 3 backups)."""
    src = Path(db_path)
    if not src.exists():
        return ""
    bak_dir = DATA_DIR / "db_backups"
    bak_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    dst = bak_dir / f"{src.name}.{tag}.{ts}.bak"
    shutil.copy2(src, dst)

    # Prune older backups for the same DB filename
    pattern = f"{src.name}.*.bak"
    existing = sorted(bak_dir.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in existing[3:]:
        try:
            old.unlink()
        except OSError:
            pass
    return str(dst)


def _safe_file_slug(text: str, max_len: int = 40) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:max_len] or "conversation"


def _win_extended_path(p: str) -> str:
    np = normalize_path(p)
    if os.name == "nt" and np and not np.startswith("\\\\?\\") and len(np) >= 2 and np[1] == ":":
        return "\\\\?\\" + np
    return np


_MIRROR_PREFIX_RE = re.compile(
    r"^(?:\[(?:Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS)\]\s*)+"
)


def _strip_mirror_prefix(title: str) -> str:
    return _MIRROR_PREFIX_RE.sub("", (title or "").strip()).strip()


def _parse_ts_sec(raw: Any, fallback: int) -> int:
    if isinstance(raw, (int, float)) and raw > 0:
        v = int(raw)
        return v // 1000 if v > 10**12 else v
    if isinstance(raw, str) and raw.strip():
        s = raw.strip().replace(" ", "T")
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except Exception:
            pass
    return fallback


def ensure_codex_config_trust(
    cwd_list: list[str],
    codex_dir: Path | None = None,
    backup_fn: Any = None,
) -> int:
    """Ensure every active project path has a [projects.'<path>'] trust_level = "trusted" entry in ~/.codex/config.toml."""
    cdir = codex_dir or (Path.home() / ".codex")
    ct_path = cdir / "config.toml"
    if not ct_path.is_file():
        return 0
    raw = ct_path.read_text(encoding="utf-8", errors="ignore")
    existing_pks: set[str] = set()
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("[projects.") and s.endswith("]"):
            inner = s[len("[projects."):-1].strip()
            if (inner.startswith("'") and inner.endswith("'")) or (inner.startswith('"') and inner.endswith('"')):
                inner = inner[1:-1]
            pk = path_key(normalize_path(inner))
            if pk:
                existing_pks.add(pk)

    to_add: list[str] = []
    seen_new: set[str] = set()
    for p in cwd_list:
        np = normalize_path(p)
        pk = path_key(np)
        if not np or not pk or pk in existing_pks or pk in seen_new:
            continue
        seen_new.add(pk)
        to_add.append(np)

    if not to_add:
        return 0

    if backup_fn:
        backup_fn(str(ct_path), tag="codex_config")
    else:
        backup_sqlite_before_write(str(ct_path), tag="codex_config")

    blocks: list[str] = []
    for np in to_add:
        # TOML literal string '...' avoids backslash escaping issues on Windows paths unless path contains '
        if "'" not in np:
            hdr = f"[projects.'{np}']"
        else:
            esc = np.replace("\\", "\\\\").replace('"', '\\"')
            hdr = f'[projects."{esc}"]'
        blocks.append(f'{hdr}\ntrust_level = "trusted"\n')

    sep = "\n" if raw.endswith("\n") else "\n\n"
    ct_path.write_text(raw + sep + "\n".join(blocks), encoding="utf-8")
    return len(to_add)


def _upsert_codex_session_index(idx_file: Path, thread_id: str, display_name: str, updated_iso: str) -> None:
    """Update or append a thread entry in ~/.codex/session_index.jsonl without leaving duplicate lines for thread_id."""
    new_line = json.dumps(
        {"id": thread_id, "thread_name": display_name, "updated_at": updated_iso},
        ensure_ascii=False,
    )
    if not idx_file.is_file():
        idx_file.write_text(new_line + "\n", encoding="utf-8")
        return
    kept: list[str] = []
    for raw in idx_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = raw.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if obj.get("id") == thread_id:
                continue
        except Exception:
            pass
        kept.append(s)
    kept.append(new_line)
    idx_file.write_text("\n".join(kept) + "\n", encoding="utf-8")


def register_codex_project_and_thread_in_global_state(
    codex_dir: Path,
    project_id: str,
    project_name: str,
    cwd: str,
    thread_id: str = "",
    backup_fn: Any = None,
) -> dict[str, int]:
    """Upsert a project and optional thread into Codex Desktop's .codex-global-state.json and .codex-global-state.sqlite.

    Preserves all existing owner hashes (electron-owner-value:*) and unrelated user settings.
    """
    now_ms = int(time.time() * 1000)
    cwd_norm = normalize_path(cwd)
    cwd_pk = path_key(cwd_norm)
    pname = (project_name or (Path(cwd_norm).name if cwd_norm else "") or cwd_norm).strip()
    gs_json = codex_dir / ".codex-global-state.json"
    gs_db = codex_dir / ".codex-global-state.sqlite"
    json_keys_updated = 0
    sqlite_keys_updated = 0

    def _mutate_dict(gs: dict[str, Any]) -> int:
        changed = 0
        if project_id and cwd_norm:
            lp = gs.get("local-projects")
            if not isinstance(lp, dict):
                lp = {}
            prev = lp.get(project_id) if isinstance(lp.get(project_id), dict) else {}
            lp[project_id] = {
                "id": project_id,
                "name": pname,
                "rootPaths": [cwd_norm],
                "createdAt": prev.get("createdAt") or now_ms,
                "updatedAt": now_ms,
            }
            gs["local-projects"] = lp
            changed += 1

            porder = gs.get("project-order")
            if not isinstance(porder, list):
                porder = []
            if project_id not in porder:
                porder.append(project_id)
                gs["project-order"] = porder
                changed += 1

            for k in list(gs.keys()):
                if k.startswith("electron-owner-value:electron-saved-workspace-roots:") and isinstance(gs[k], list):
                    if not any(path_key(normalize_path(str(x))) == cwd_pk for x in gs[k]):
                        gs[k].append(cwd_norm)
                        changed += 1
                elif k.startswith("electron-owner-value:electron-workspace-root-labels:") and isinstance(gs[k], dict):
                    if gs[k].get(cwd_norm) != pname:
                        gs[k][cwd_norm] = pname
                        changed += 1

        if thread_id and project_id:
            tpa = gs.get("thread-project-assignments")
            if not isinstance(tpa, dict):
                tpa = {}
            tpa[thread_id] = {"projectKind": "local", "projectId": project_id}
            gs["thread-project-assignments"] = tpa
            changed += 1

            tmh = gs.get("thread-project-membership-host-ids")
            if not isinstance(tmh, dict):
                tmh = {}
            tmh[thread_id] = "local"
            gs["thread-project-membership-host-ids"] = tmh
            changed += 1

            spto = gs.get("sidebar-project-thread-orders")
            if not isinstance(spto, dict):
                spto = {}
            entry = spto.get(project_id)
            if not isinstance(entry, dict):
                entry = {"sortKey": "updated_at", "threadIds": []}
            tids = [t for t in (entry.get("threadIds") or []) if t != thread_id]
            tids.insert(0, thread_id)
            entry["threadIds"] = tids
            entry.setdefault("sortKey", "updated_at")
            spto[project_id] = entry
            gs["sidebar-project-thread-orders"] = spto
            changed += 1

            pless = gs.get("projectless-thread-ids")
            if isinstance(pless, list) and thread_id in pless:
                gs["projectless-thread-ids"] = [t for t in pless if t != thread_id]
                changed += 1

            if cwd_norm:
                for k in list(gs.keys()):
                    if k.startswith("electron-owner-value:thread-workspace-root-hints:") and isinstance(gs[k], dict):
                        if gs[k].get(thread_id) != cwd_norm:
                            gs[k][thread_id] = cwd_norm
                            changed += 1
        return changed

    if gs_json.is_file():
        try:
            if backup_fn:
                backup_fn(str(gs_json), tag="codex_gs_json")
            else:
                backup_sqlite_before_write(str(gs_json), tag="codex_gs_json")
            gs = json.loads(gs_json.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(gs, dict):
                json_keys_updated = _mutate_dict(gs)
                if json_keys_updated:
                    gs_json.write_text(json.dumps(gs, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    if gs_db.is_file():
        try:
            gcon = sqlite3.connect(str(gs_db), timeout=10.0)
            try:
                rows = gcon.execute("SELECT scope, key, value FROM settings WHERE scope = 'global'").fetchall()
                gmap: dict[str, Any] = {}
                for _sc, k, v in rows:
                    try:
                        gmap[k] = json.loads(v)
                    except Exception:
                        pass
                before = {k: json.dumps(v, ensure_ascii=False, sort_keys=True) for k, v in gmap.items()}
                _mutate_dict(gmap)
                gcon.execute("BEGIN IMMEDIATE")
                for k, v in gmap.items():
                    ser = json.dumps(v, ensure_ascii=False, sort_keys=True)
                    if before.get(k) != ser:
                        gcon.execute(
                            "INSERT INTO settings (scope, key, value) VALUES ('global', ?, ?) "
                            "ON CONFLICT(scope, key) DO UPDATE SET value=excluded.value",
                            (k, json.dumps(v, ensure_ascii=False)),
                        )
                        sqlite_keys_updated += 1
                if project_id:
                    atom_rows = gcon.execute(
                        "SELECT scope, value FROM settings WHERE scope LIKE 'electron-owner-atoms:%' AND key = 'unified-sidebar-project-order-v1'"
                    ).fetchall()
                    tag = f"codex:project:{project_id}"
                    for asc, aval in atom_rows:
                        try:
                            arr = json.loads(aval)
                            if isinstance(arr, list) and tag not in arr:
                                arr.append(tag)
                                gcon.execute(
                                    "UPDATE settings SET value=? WHERE scope=? AND key='unified-sidebar-project-order-v1'",
                                    (json.dumps(arr, ensure_ascii=False), asc),
                                )
                                sqlite_keys_updated += 1
                        except Exception:
                            pass
                gcon.commit()
            finally:
                gcon.close()
        except Exception:
            pass

    return {"json_keys_updated": json_keys_updated, "sqlite_keys_updated": sqlite_keys_updated}


def sync_conversation_to_codex(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    target_cwd: str = "",
    existing_thread_id: str = "",
    project_name: str = "",
    update_global_state: bool = True,
) -> dict[str, Any]:
    """Natively write or in-place update a conversation (including thinking/reasoning) in Codex."""
    hcfg = cfg.get("harnesses", {}).get("codex", {})
    db_path = hcfg.get("state_db", "")
    sessions_dir = hcfg.get("sessions_dir", "")
    if not db_path or not os.path.exists(db_path):
        raise ValueError(f"未找到 Codex 数据库: {db_path}")

    msgs = messages if messages is not None else read_conversation_messages(cfg, conv["uid"], max_messages=0)
    if not msgs:
        raise ValueError("该对话没有可同步的消息内容")

    cwd = normalize_path(target_cwd or conv.get("workspace_path") or str(Path.home()))
    now_dt = datetime.now(timezone.utc)
    now_sec = int(now_dt.timestamp())
    src_created_sec = _parse_ts_sec(conv.get("created_ts") or conv.get("created_at"), now_sec)
    src_updated_sec = _parse_ts_sec(conv.get("updated_ts") or conv.get("updated_at"), now_sec)
    if src_created_sec > src_updated_sec:
        src_created_sec = src_updated_sec
    upd_dt = datetime.fromtimestamp(src_updated_sec, tz=timezone.utc)
    created_ms = src_created_sec * 1000
    updated_ms = src_updated_sec * 1000

    src_label = conv.get("harness_label") or conv.get("harness") or "External"
    clean_title = _strip_mirror_prefix(conv.get("title") or "未命名对话") or "未命名对话"
    display_name = f"[{src_label}] {clean_title}"[:120]
    proj_label = (project_name or conv.get("project_label") or (Path(cwd).name if cwd else "") or cwd).strip()

    # Check if we are updating an existing Codex thread in-place
    updated_in_place = False
    thread_id = str(uuid.uuid4())
    rollout_file: Path | None = None
    existing_created_sec = src_created_sec
    existing_created_ms = created_ms

    if existing_thread_id:
        rcon = sqlite3.connect(db_path, timeout=8.0)
        try:
            erow = rcon.execute(
                "SELECT id, rollout_path, created_at, created_at_ms FROM threads WHERE id = ?",
                (existing_thread_id,),
            ).fetchone()
            if erow:
                updated_in_place = True
                thread_id = str(erow[0])
                if erow[2] and int(erow[2]) > 0:
                    existing_created_sec = int(erow[2])
                    existing_created_ms = int(erow[3]) if erow[3] else existing_created_sec * 1000
                prev_rp = normalize_path(erow[1] or "")
                if prev_rp and prev_rp.lower().endswith(".jsonl"):
                    rollout_file = Path(prev_rp)
                    rollout_file.parent.mkdir(parents=True, exist_ok=True)
        finally:
            rcon.close()

    # 1. Write rollout JSONL in Codex sessions/YYYY/MM/DD/ (or overwrite existing plain .jsonl in-place)
    if rollout_file is None:
        day_dir = Path(sessions_dir) / upd_dt.strftime("%Y") / upd_dt.strftime("%m") / upd_dt.strftime("%d")
        day_dir.mkdir(parents=True, exist_ok=True)
        stamp = upd_dt.strftime("%Y-%m-%dT%H-%M-%S")
        rollout_file = day_dir / f"rollout-{stamp}-{thread_id}.jsonl"

    ordinal = 0
    lines: list[str] = []

    def emit(otype: str, payload: dict[str, Any], ts_iso: str) -> None:
        nonlocal ordinal
        lines.append(
            json.dumps(
                {
                    "timestamp": ts_iso,
                    "ordinal": ordinal,
                    "type": otype,
                    "payload": payload,
                },
                ensure_ascii=False,
            )
        )
        ordinal += 1

    base_iso = upd_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    emit(
        "session_meta",
        {
            "id": thread_id,
            "session_id": thread_id,
            "timestamp": base_iso,
            "cwd": cwd,
            "runtime_workspace_roots": [cwd] if cwd else [],
            "originator": "Codex Desktop",
            "cli_version": "0.171.0-alpha.13",
            "source": "vscode",
            "thread_source": "user",
            "model_provider": "custom",
            "history_mode": "legacy",
        },
        base_iso,
    )

    first_user_msg = ""
    tool_traces_synced = 0
    for m in msgs:
        role = m.get("role", "user")
        text = (m.get("text") or "").strip()
        thinking = (m.get("thinking") or "").strip()
        tools = m.get("tools") or []
        tool_traces_synced += len(tools)
        ts_iso = m.get("timestamp") or base_iso

        if role == "user":
            if not first_user_msg and text:
                first_user_msg = text
            emit("event_msg", {"type": "user_message", "message": text}, ts_iso)
            emit(
                "response_item",
                {
                    "type": "message",
                    "id": f"msg_{uuid.uuid4().hex[:16]}",
                    "role": "user",
                    "content": [{"type": "input_text", "text": text}],
                },
                ts_iso,
            )
        else:
            trace_block = _format_tool_trace_block(tools)
            enriched_text = f"{trace_block}\n\n{text}".strip() if trace_block else text
            if thinking:
                emit(
                    "response_item",
                    {
                        "type": "reasoning",
                        "id": f"rs_{uuid.uuid4().hex[:16]}",
                        "summary": [{"type": "summary_text", "text": thinking}],
                    },
                    ts_iso,
                )
            emit("event_msg", {"type": "agent_message", "message": enriched_text}, ts_iso)
            emit(
                "response_item",
                {
                    "type": "message",
                    "id": f"msg_{uuid.uuid4().hex[:16]}",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": enriched_text}],
                },
                ts_iso,
            )

    rollout_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 2. Insert or update in Codex state_5.sqlite
    bak = backup_sqlite_before_write(db_path, tag="codex_sync")
    con = sqlite3.connect(db_path, timeout=8.0)
    project_id = None
    created_project_id = ""
    try:
        con.execute("BEGIN IMMEDIATE")
        cols = {c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()}

        # Find or create matching project_id in Codex projects/project_roots
        try:
            for r in con.execute("SELECT project_id, path FROM project_roots").fetchall():
                if path_key(normalize_path(r[1])) == path_key(cwd):
                    project_id = r[0]
                    break
            if not project_id and cwd:
                project_id = str(uuid.uuid4())
                created_project_id = project_id
                con.execute(
                    "INSERT INTO projects (id, name, metadata, position, created_at_ms, updated_at_ms) VALUES (?, ?, '{}', 0, ?, ?)",
                    (project_id, proj_label, updated_ms, updated_ms),
                )
                con.execute(
                    "INSERT INTO project_roots (project_id, position, path) VALUES (?, 0, ?)",
                    (project_id, cwd),
                )
        except Exception:
            project_id = None
            created_project_id = ""

        if updated_in_place:
            upd_data: dict[str, Any] = {
                "rollout_path": _win_extended_path(str(rollout_file)),
                "updated_at": src_updated_sec,
                "updated_at_ms": updated_ms,
                "recency_at": src_updated_sec,
                "recency_at_ms": updated_ms,
                "cwd": _win_extended_path(cwd),
                "title": display_name,
                "name": display_name,
                "archived": 0,
                "first_user_message": first_user_msg[:1000] or display_name,
                "preview": first_user_msg[:300] or display_name,
                "project_id": project_id,
            }
            upd_cols = [k for k in upd_data.keys() if k in cols]
            set_sql = ", ".join(f"{k} = ?" for k in upd_cols)
            con.execute(
                f"UPDATE threads SET {set_sql} WHERE id = ?",
                [upd_data[k] for k in upd_cols] + [thread_id],
            )
        else:
            row_data: dict[str, Any] = {
                "id": thread_id,
                "rollout_path": _win_extended_path(str(rollout_file)),
                "created_at": existing_created_sec,
                "updated_at": src_updated_sec,
                "source": "vscode",
                "model_provider": "custom",
                "cwd": _win_extended_path(cwd),
                "title": display_name,
                "sandbox_policy": '{"type":"disabled"}',
                "approval_mode": "never",
                "tokens_used": 0,
                "has_user_event": 1,
                "archived": 0,
                "cli_version": "0.171.0-alpha.13",
                "first_user_message": first_user_msg[:1000] or display_name,
                "memory_mode": "enabled",
                "created_at_ms": existing_created_ms,
                "updated_at_ms": updated_ms,
                "thread_source": "user",
                "preview": first_user_msg[:300] or display_name,
                "recency_at": src_updated_sec,
                "recency_at_ms": updated_ms,
                "history_mode": "legacy",
                "name": display_name,
                "is_pinned": 0,
                "project_id": project_id,
                "originator": "Harness Hub",
            }
            insert_cols = [k for k in row_data.keys() if k in cols]
            placeholders = ", ".join("?" for _ in insert_cols)
            con.execute(
                f"INSERT INTO threads ({', '.join(insert_cols)}) VALUES ({placeholders})",
                [row_data[k] for k in insert_cols],
            )
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    # 3. Upsert clean title in ~/.codex/session_index.jsonl (no duplicate lines for same thread_id)
    codex_dir = Path(db_path).parent
    try:
        _upsert_codex_session_index(codex_dir / "session_index.jsonl", thread_id, display_name, base_iso)
    except Exception:
        pass

    # 4. Sync Codex Desktop global-state (.json + .sqlite) & config.toml trust_level
    gs_stat = {"json_keys_updated": 0, "sqlite_keys_updated": 0}
    if update_global_state and project_id:
        gs_stat = register_codex_project_and_thread_in_global_state(
            codex_dir=codex_dir,
            project_id=project_id,
            project_name=proj_label,
            cwd=cwd,
            thread_id=thread_id,
            backup_fn=backup_sqlite_before_write,
        )
        try:
            ensure_codex_config_trust([cwd], codex_dir=codex_dir, backup_fn=backup_sqlite_before_write)
        except Exception:
            pass

    return {
        "target": "codex",
        "native_id": thread_id,
        "updated_in_place": updated_in_place,
        "project_id": project_id or "",
        "created_project_id": created_project_id,
        "display_name": display_name,
        "cwd": cwd,
        "rollout_path": str(rollout_file),
        "messages_synced": len(msgs),
        "tool_traces_synced": tool_traces_synced,
        "global_state": gs_stat,
        "db_backup": bak,
        "note": (
            f"已{'原位增量更新' if updated_in_place else '全量无截断写入'} Codex（{len(msgs)} 条消息，含思考过程与 {tool_traces_synced} 步工具/文件轨迹）。"
            "刷新或重启 Codex 后在对应项目侧边栏点开即可直接继续对话。"
        ),
    }


def sync_conversation_to_cherry_studio(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    target_cwd: str = "",
) -> dict[str, Any]:
    """Natively write a conversation (including reasoning parts) into Cherry Studio cherrystudio.sqlite."""
    hcfg = cfg.get("harnesses", {}).get("cherry_studio", {})
    db_path = hcfg.get("main_db", "")
    if not db_path or not os.path.exists(db_path):
        raise ValueError(f"未找到 Cherry Studio 数据库: {db_path}")

    msgs = messages if messages is not None else read_conversation_messages(cfg, conv["uid"], max_messages=0)
    if not msgs:
        raise ValueError("该对话没有可同步的消息内容")

    cwd = normalize_path(target_cwd or conv.get("workspace_path") or "")
    now_ms = int(time.time() * 1000)
    src_label = conv.get("harness_label") or conv.get("harness") or "External"
    clean_title = (conv.get("title") or "未命名对话").strip()
    display_name = f"[{src_label}] {clean_title}"[:120]

    bak = backup_sqlite_before_write(db_path, tag="cherry_sync")
    con = sqlite3.connect(db_path, timeout=8.0)
    try:
        con.execute("BEGIN IMMEDIATE")

        # 1. If we have a workspace path, create/reuse agent_workspace and insert into agent_session
        if cwd:
            ws_id = None
            created_workspace_id = ""
            for r in con.execute("SELECT id, path FROM agent_workspace").fetchall():
                if path_key(r[1]) == path_key(cwd):
                    ws_id = r[0]
                    break
            if not ws_id:
                ws_id = str(uuid.uuid4())
                created_workspace_id = ws_id
                ws_name = Path(cwd).name or cwd
                con.execute(
                    """
                    INSERT INTO agent_workspace (id, name, path, type, order_key, created_at, updated_at)
                    VALUES (?, ?, ?, 'user', ?, ?, ?)
                    """,
                    (ws_id, ws_name, cwd, f"z{now_ms}", now_ms, now_ms),
                )

            agent_row = con.execute("SELECT id FROM agent LIMIT 1").fetchone()
            agent_id = agent_row[0] if agent_row else None

            session_id = str(uuid.uuid4())
            root_msg_id = str(uuid.uuid4())

            con.execute(
                """
                INSERT INTO agent_session (
                    id, type, agent_id, name, is_name_manually_edited, description,
                    workspace_id, is_task_reuse_target, trace_id, active_node_id,
                    order_key, last_activity_at, created_at, updated_at
                ) VALUES (?, 'conversation', ?, ?, 1, ?, ?, 0, ?, NULL, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    agent_id,
                    display_name,
                    f"由 Harness Hub 从 {src_label} 同步 ({conv.get('uid', '')})",
                    ws_id,
                    uuid.uuid4().hex,
                    f"a{now_ms}",
                    now_ms,
                    now_ms,
                    now_ms,
                ),
            )

            # Root node (required by agent_session_message_root_parent_check)
            con.execute(
                """
                INSERT INTO agent_session_message (
                    id, session_id, role, parent_id, data, searchable_text, status, created_at, updated_at
                ) VALUES (?, ?, 'root', NULL, '{"parts":[]}', '', 'success', ?, ?)
                """,
                (root_msg_id, session_id, now_ms, now_ms),
            )

            parent_id = root_msg_id
            tool_traces_synced = 0
            for idx, m in enumerate(msgs):
                role = "user" if m.get("role") == "user" else "assistant"
                text = (m.get("text") or "").strip()
                thinking = (m.get("thinking") or "").strip()
                tools = m.get("tools") or []
                tool_traces_synced += len(tools)
                trace_block = _format_tool_trace_block(tools) if role == "assistant" else ""
                enriched_text = f"{trace_block}\n\n{text}".strip() if trace_block else text
                parts: list[dict[str, Any]] = []
                if thinking and role == "assistant":
                    parts.append({"type": "reasoning", "text": thinking})
                if enriched_text:
                    parts.append({"type": "text", "text": enriched_text})
                if not parts:
                    continue
                mid = str(uuid.uuid4())
                t_ms = now_ms + idx + 1
                con.execute(
                    """
                    INSERT INTO agent_session_message (
                        id, session_id, role, parent_id, data, searchable_text, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'success', ?, ?)
                    """,
                    (
                        mid,
                        session_id,
                        role,
                        parent_id,
                        json.dumps({"parts": parts}, ensure_ascii=False),
                        enriched_text or thinking,
                        t_ms,
                        t_ms,
                    ),
                )
                parent_id = mid

            con.execute("UPDATE agent_session SET active_node_id = ? WHERE id = ?", (parent_id, session_id))
            con.commit()
            return {
                "target": "cherry_studio",
                "mode": "agent_session",
                "native_id": session_id,
                "created_workspace_id": created_workspace_id,
                "display_name": display_name,
                "workspace_path": cwd,
                "messages_synced": len(msgs),
                "tool_traces_synced": tool_traces_synced,
                "db_backup": bak,
                "note": f"已全量无截断写入 Cherry Studio Agent 会话（{len(msgs)} 条消息，含思考过程与 {tool_traces_synced} 步工具轨迹）。刷新或重启 Cherry Studio 即可直接接着聊。",
            }

        # 2. Standalone conversation without workspace -> insert as a Cherry Studio Chat Topic
        asst_row = con.execute("SELECT id FROM assistant WHERE deleted_at IS NULL LIMIT 1").fetchone()
        asst_id = asst_row[0] if asst_row else None
        topic_id = str(uuid.uuid4())
        root_msg_id = str(uuid.uuid4())

        con.execute(
            """
            INSERT INTO topic (
                id, name, is_name_manually_edited, assistant_id, active_node_id,
                trace_id, order_key, last_activity_at, created_at, updated_at
            ) VALUES (?, ?, 1, ?, NULL, ?, ?, ?, ?, ?)
            """,
            (topic_id, display_name, asst_id, uuid.uuid4().hex, f"a{now_ms}", now_ms, now_ms, now_ms),
        )
        con.execute(
            """
            INSERT INTO message (
                id, parent_id, topic_id, role, data, searchable_text, status, siblings_group_id, created_at, updated_at
            ) VALUES (?, NULL, ?, 'root', '{"parts":[]}', '', 'success', 0, ?, ?)
            """,
            (root_msg_id, topic_id, now_ms, now_ms),
        )
        parent_id = root_msg_id
        tool_traces_synced = 0
        for idx, m in enumerate(msgs):
            role = "user" if m.get("role") == "user" else "assistant"
            text = (m.get("text") or "").strip()
            thinking = (m.get("thinking") or "").strip()
            tools = m.get("tools") or []
            tool_traces_synced += len(tools)
            trace_block = _format_tool_trace_block(tools) if role == "assistant" else ""
            enriched_text = f"{trace_block}\n\n{text}".strip() if trace_block else text
            parts = []
            if thinking and role == "assistant":
                parts.append({"type": "reasoning", "text": thinking})
            if enriched_text:
                parts.append({"type": "text", "text": enriched_text})
            if not parts:
                continue
            mid = str(uuid.uuid4())
            t_ms = now_ms + idx + 1
            con.execute(
                """
                INSERT INTO message (
                    id, parent_id, topic_id, role, data, searchable_text, status, siblings_group_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'success', 0, ?, ?)
                """,
                (
                    mid,
                    parent_id,
                    topic_id,
                    role,
                    json.dumps({"parts": parts}, ensure_ascii=False),
                    enriched_text or thinking,
                    t_ms,
                    t_ms,
                ),
            )
            parent_id = mid

        con.execute("UPDATE topic SET active_node_id = ? WHERE id = ?", (parent_id, topic_id))
        con.commit()
        return {
            "target": "cherry_studio",
            "mode": "chat_topic",
            "native_id": topic_id,
            "display_name": display_name,
            "messages_synced": len(msgs),
            "tool_traces_synced": tool_traces_synced,
            "db_backup": bak,
            "note": f"已全量无截断写入 Cherry Studio 话题（{len(msgs)} 条消息，含思考过程与 {tool_traces_synced} 步工具轨迹）。刷新或重启 Cherry Studio 即可查看。",
        }
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def sync_conversation_to_antigravity(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    target_cwd: str = "",
    existing_cid: str = "",
) -> dict[str, Any]:
    """Natively write or in-place update a full multi-turn conversation in Antigravity."""
    msgs = messages if messages is not None else read_conversation_messages(cfg, conv["uid"], max_messages=0)
    if not msgs:
        raise ValueError("该对话没有可同步的消息内容")

    cwd = normalize_path(target_cwd or conv.get("workspace_path") or "")
    proj_name = conv.get("project_label") or (Path(cwd).name if cwd else "External")

    # 1. Ensure native Antigravity project JSON exists in ~/.gemini/config/projects/
    ag_project_id, ag_proj_json = ensure_antigravity_project(cwd, proj_name) if cwd else ("", None)

    # 2. Write REAL multi-turn native Antigravity DB (conversations/<cid>.db + conversation_summaries.db + agyhub_summaries_proto.pb + annotations + transcript)
    native_res = write_native_antigravity_conversation(
        cfg=cfg,
        conv=conv,
        msgs=msgs,
        cwd=cwd,
        ag_project_id=ag_project_id,
        proj_name=proj_name,
        format_trace_fn=_format_tool_trace_block,
        backup_fn=backup_sqlite_before_write,
        existing_cid=existing_cid,
    )

    # 3. Also archive full Markdown + HANDOFF.md + GEMINI.md bridge into project folder
    archive_file = ""
    handoff_file = ""
    bridge_files: dict[str, str] = {}
    if cwd and os.path.isdir(cwd):
        hist_dir = Path(cwd) / ".harness" / "history"
        hist_dir.mkdir(parents=True, exist_ok=True)
        short_id = re.sub(r"[^a-zA-Z0-9]+", "", str(conv.get("native_id") or conv.get("uid") or ""))[:8]
        fname = f"{conv.get('harness', 'ext')}_{_safe_file_slug(conv.get('title', 'chat'), 36)}_{short_id}.md"
        fp = hist_dir / fname
        fp.write_text(format_conversation_markdown(conv, msgs), encoding="utf-8")
        archive_file = str(fp)

        proj_stub = {
            "display_name": proj_name,
            "folder_name": Path(cwd).name,
            "path": cwd,
            "exists": True,
            "category": "",
            "tags": [],
            "summary": "",
        }
        distilled_md = generate_handoff_markdown(
            cfg=cfg,
            conv=conv,
            project=proj_stub,
            target_harness="antigravity",
            mode="distill",
            archive_file=archive_file,
        )
        handoff_file = write_handoff_to_project(cwd, distilled_md)
        try:
            bridge_files = sync_shared_memory_bridge(cwd, proj_stub, memory_content=None, wire_agent_files=True)
        except Exception:
            bridge_files = {}

    native_res["archive_file"] = archive_file
    native_res["handoff_file"] = handoff_file
    native_res["bridge_files"] = bridge_files
    native_res["ag_project_json"] = str(ag_proj_json) if ag_proj_json else ""
    if native_res.get("live_registered"):
        native_res["note"] = (
            f"已实时注册并全量写入 Antigravity（{native_res['messages_synced']} 条历史消息、含思考与 {native_res['tool_traces_synced']} 步工具轨迹）"
            + (f"并归入 Projects →「{proj_name}」" if ag_project_id else "")
            + "！左侧边栏已直接可见。"
        )
    else:
        native_res["note"] = (
            f"已离线原生写入 Antigravity 会话库（{native_res['messages_synced']} 条历史消息、含思考与 {native_res['tool_traces_synced']} 步工具轨迹）"
            + (f"并归入 Projects →「{proj_name}」" if ag_project_id else "")
            + "。请在 Antigravity 关闭状态下同步或在下次启动 Antigravity 后查看。"
        )
    return native_res


def sync_project_to_antigravity(
    cfg: dict[str, Any],
    proj: dict[str, Any],
    convs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Natively sync an entire project AND every single historical conversation into Antigravity's Projects sidebar & SQLite DBs."""
    cwd = normalize_path(proj.get("path") or "")
    if not cwd or not os.path.isdir(cwd):
        raise ValueError(f"项目目录不存在: {cwd}")
    if not convs:
        raise ValueError("该项目下没有需要同步到 Antigravity 的其他端对话")

    proj_name = proj.get("display_name") or proj.get("folder_name") or Path(cwd).name
    hist_dir = Path(cwd) / ".harness" / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)

    # 1. Ensure native Antigravity project JSON exists in ~/.gemini/config/projects/<uuid>.json
    ag_project_id, ag_proj_json = ensure_antigravity_project(cwd, proj_name)
    if not ag_project_id:
        raise ValueError("未能定位或创建 Antigravity 项目目录 (~/.gemini/config/projects)")

    # 2. Backup summaries DB & proto once before batch injection
    summaries_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    if summaries_db and os.path.exists(summaries_db):
        backup_sqlite_before_write(summaries_db, tag="ag_batch_sync")

    # 3. Write EVERY SINGLE conversation as a REAL multi-turn native Antigravity conversation inside `ag_project_id`
    # Create oldest -> newest so the most recent conversation lands at the top of Antigravity's sidebar!
    ordered_asc = sorted(convs, key=lambda c: c.get("updated_ts") or 0)
    synced_items: list[dict[str, Any]] = []
    errors: list[str] = []
    total_msgs = 0
    total_traces = 0

    for c in ordered_asc:
        try:
            msgs = read_conversation_messages(cfg, c["uid"], max_messages=0)
            if not msgs:
                continue
            item = write_native_antigravity_conversation(
                cfg=cfg,
                conv=c,
                msgs=msgs,
                cwd=cwd,
                ag_project_id=ag_project_id,
                proj_name=proj_name,
                format_trace_fn=_format_tool_trace_block,
                backup_fn=None,  # Already backed up once above
            )
            short_id = re.sub(r"[^a-zA-Z0-9]+", "", str(c.get("native_id") or c.get("uid") or ""))[:8]
            fname = f"{c.get('harness', 'ext')}_{_safe_file_slug(c.get('title', 'chat'), 36)}_{short_id}.md"
            fp = hist_dir / fname
            fp.write_text(format_conversation_markdown(c, msgs), encoding="utf-8")
            item["archive_file"] = str(fp)
            item["source_uid"] = c["uid"]
            item["harness_label"] = c.get("harness_label") or c.get("harness") or ""
            item["updated_at"] = c.get("updated_at") or ""
            synced_items.append(item)
            total_msgs += item["messages_synced"]
            total_traces += item["tool_traces_synced"]
        except Exception as e:
            errors.append(f"{c.get('title', c['uid'])[:24]}: {e}")

    if not synced_items:
        raise ValueError("该项目下待同步的对话均无可读消息内容" + (f"（错误: {errors[0]}）" if errors else ""))

    synced_items.reverse()  # newest first for report/UI
    live_cnt = sum(1 for x in synced_items if x.get("live_registered"))

    # 4. Also write unified project-level HANDOFF.md & bridge GEMINI.md / AGENTS.md
    latest_conv = next((c for c in convs if c["uid"] == synced_items[0]["source_uid"]), ordered_asc[-1])
    latest_distill = generate_handoff_markdown(
        cfg=cfg,
        conv=latest_conv,
        project=proj,
        target_harness="antigravity",
        mode="distill",
        archive_file=synced_items[0].get("archive_file", ""),
    )
    catalog_lines = [
        f"# 整项目同步至 Antigravity · {proj_name}",
        "",
        f"> 同步时间：{time.strftime('%Y-%m-%d %H:%M:%S')} | 已原生写入 **{len(synced_items)}** 条独立历史对话（共 {total_msgs} 条消息 / {total_traces} 步工具轨迹）",
        f"> Antigravity 项目 ID：`{ag_project_id}` | 工作目录：`{cwd}`",
        "",
        "## 本项目已同步的全部历史对话",
    ]
    for idx, e in enumerate(synced_items, 1):
        catalog_lines.append(
            f"{idx}. **{e['display_name']}**（{e['messages_synced']} 条消息 · {e['updated_at'] or '未知时间'}）→ `{e.get('archive_file', '')}`"
        )
    catalog_lines.extend(["", "---", "", latest_distill])
    handoff_file = write_handoff_to_project(cwd, "\n".join(catalog_lines))

    bridge_files: dict[str, str] = {}
    try:
        bridge_files = sync_shared_memory_bridge(cwd, proj, memory_content=None, wire_agent_files=True)
    except Exception:
        bridge_files = {}

    return {
        "target": "antigravity",
        "mode": "project_batch_native",
        "ag_project_id": ag_project_id,
        "ag_project_json": str(ag_proj_json) if ag_proj_json else "",
        "synced_count": len(synced_items),
        "messages_synced": total_msgs,
        "tool_traces_synced": total_traces,
        "handoff_file": handoff_file,
        "bridge_files": bridge_files,
        "synced_items": synced_items,
        "details": synced_items,
        "errors": errors,
        "note": (
            f"已将项目「{proj_name}」及全部 {len(synced_items)} 条历史对话（共 {total_msgs} 条消息，含思考与工具轨迹）实时注册并原生写入 Antigravity！"
            f"左侧 Projects →「{proj_name}」下已直接可见（如点开某个刚同步的会话历史尚未刷新，重启一次 Antigravity 即可完整载入所有历史轮次）。"
            if live_cnt == len(synced_items)
            else f"已将项目「{proj_name}」及全部 {len(synced_items)} 条历史对话（共 {total_msgs} 条消息，实时注册 {live_cnt} 条）原生写入 Antigravity！"
        ),
    }


def sync_conversation_native(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    target_harness: str,
    target_cwd: str = "",
) -> dict[str, Any]:
    if target_harness == "codex":
        return sync_conversation_to_codex(cfg, conv, target_cwd=target_cwd)
    if target_harness == "antigravity":
        return sync_conversation_to_antigravity(cfg, conv, target_cwd=target_cwd)
    if target_harness == "deepseek":
        from .cl_ds_native_writer import sync_conversation_to_deepseek
        return sync_conversation_to_deepseek(cfg, conv, target_cwd=target_cwd)
    if target_harness == "t3code":
        from .t3code_adapter import sync_conversation_to_t3code
        return sync_conversation_to_t3code(cfg, conv, target_cwd=target_cwd)
    raise ValueError(f"不支持的目标 Harness（当前支持 Antigravity / Codex / DeepSeek / T3 Code）: {target_harness}")
