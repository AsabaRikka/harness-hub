"""Read-only adapters for Antigravity, Codex, and Cherry Studio (including Thinking/Reasoning)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import normalize_path, path_key


def _connect_ro(db_path: str) -> sqlite3.Connection | None:
    if not db_path or not os.path.exists(db_path):
        return None
    try:
        uri = f"file:{Path(db_path).as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5.0)
        con.row_factory = sqlite3.Row
        return con
    except Exception:
        try:
            uri = f"file:{Path(db_path).as_posix()}?mode=ro&immutable=1"
            con = sqlite3.connect(uri, uri=True, timeout=5.0)
            con.row_factory = sqlite3.Row
            return con
        except Exception:
            return None


def _parse_iso_to_ts(raw: Any) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val / 1000.0 if val > 1e12 else val
    s = str(raw).strip()
    if not s:
        return 0.0
    s = re.sub(r"\.(\d{6})\d+", r".\1", s)
    s = s.replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _ts_to_iso(ts: float) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
    except Exception:
        return ""


def _clean_title(text: str | None, fallback: str = "未命名对话", max_len: int = 100) -> str:
    if not text:
        return fallback
    first_line = " ".join(str(text).strip().splitlines()[:2]).strip()
    first_line = re.sub(r"\s+", " ", first_line)
    if not first_line:
        return fallback
    return first_line[:max_len] + ("…" if len(first_line) > max_len else "")


def _extract_user_request_block(text: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, flags=re.S)
    if m:
        return m.group(1).strip()
    return text.strip()


_IGNORED_TRACE_TOOLS = {
    "update_focus",
    "update_steps",
    "notify_user",
    "task_boundary",
    "manage_task",
    "manage_subagents",
}


def _strip_quotes(val: Any) -> str:
    s = str(val or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1].strip()
    return s


def _summarize_tool_call(name: str, args: Any) -> str:
    """Convert a raw tool call from Antigravity / Codex / Cherry into a concise action trace line."""
    tname = (name or "").strip()
    if not tname or tname in _IGNORED_TRACE_TOOLS:
        return ""
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
            if isinstance(parsed, dict):
                args = parsed
        except Exception:
            pass
    adict = args if isinstance(args, dict) else {}
    low = tname.lower()

    # File write / edit / patch / read
    path_val = _strip_quotes(
        adict.get("Path")
        or adict.get("path")
        or adict.get("TargetFile")
        or adict.get("file_path")
        or adict.get("file")
        or adict.get("AbsolutePath")
        or ""
    )
    if any(k in low for k in ("edit", "replace", "patch")):
        if path_val:
            return f"修改文件: {path_val}"
        if isinstance(args, str):
            m = re.findall(r"\*\*\* (?:Update|Add|Delete) File:\s*(.+)", args)
            if m:
                return f"修改文件: {', '.join(dict.fromkeys(x.strip() for x in m))[:180]}"
        return f"修改代码 ({tname})"
    if any(k in low for k in ("write", "create_file")):
        return f"写入文件: {path_val}" if path_val else f"写入文件 ({tname})"
    if any(k in low for k in ("read_file", "view_file", "open_file")):
        return f"读取文件: {path_val}" if path_val else ""

    # Shell / command execution
    if any(k in low for k in ("run_command", "exec_command", "shell", "terminal", "bash", "powershell")):
        summary = _strip_quotes(adict.get("toolSummary") or adict.get("description") or "")
        cmd = _strip_quotes(adict.get("CommandLine") or adict.get("cmd") or adict.get("command") or "")
        cmd_one = re.sub(r"\s+", " ", cmd).strip()
        if summary and cmd_one:
            return f"执行命令[{summary}]: {cmd_one[:140]}"
        if cmd_one:
            return f"执行命令: {cmd_one[:160]}"
        if summary:
            return f"执行命令: {summary}"
        return ""

    # Search / browser / subagent
    if "search" in low or "grep" in low or "find" in low:
        q = _strip_quotes(adict.get("query") or adict.get("Query") or adict.get("Pattern") or "")
        return f"检索({tname}): {q[:100]}" if q else ""
    if "invoke_subagent" in low:
        role = _strip_quotes(adict.get("Role") or adict.get("TypeName") or "")
        return f"调用子代理: {role}" if role else ""
    return ""


def _extract_cherry_parts_with_thinking(
    data_str: str | None, fallback_text: str | None
) -> tuple[str, str, list[str]]:
    """Return (main_text, thinking_text, tool_traces) from Cherry Studio message data JSON."""
    text_chunks: list[str] = []
    thinking_chunks: list[str] = []
    tool_traces: list[str] = []

    if data_str:
        try:
            obj = json.loads(data_str)
            parts = obj.get("parts") if isinstance(obj, dict) else None
            if isinstance(parts, list):
                for p in parts:
                    if not isinstance(p, dict):
                        continue
                    ptype = str(p.get("type", ""))
                    if ptype == "text" and p.get("text"):
                        text_chunks.append(str(p["text"]).strip())
                    elif ptype in ("reasoning", "thinking") and p.get("text"):
                        thinking_chunks.append(str(p["text"]).strip())
                    elif ptype == "data-error" and isinstance(p.get("data"), dict):
                        msg = p["data"].get("message") or p["data"].get("name")
                        if msg:
                            text_chunks.append(f"[Error] {msg}")
                    elif ptype.startswith("tool-") or ptype in ("dynamic-tool", "tool-invocation"):
                        tname = str(p.get("toolName") or ptype.replace("tool-", "", 1))
                        targs = p.get("input") or p.get("args") or {}
                        trace = _summarize_tool_call(tname, targs)
                        if trace and (not tool_traces or tool_traces[-1] != trace):
                            tool_traces.append(trace)
            elif isinstance(obj, dict) and isinstance(obj.get("content"), str):
                text_chunks.append(obj["content"].strip())
        except Exception:
            pass

    main_text = "\n\n".join(c for c in text_chunks if c)
    if not main_text and fallback_text and str(fallback_text).strip():
        main_text = str(fallback_text).strip()
    thinking_text = "\n\n".join(c for c in thinking_chunks if c)
    return main_text, thinking_text, tool_traces


# ---------------------------------------------------------------------------
# Antigravity Adapter
# ---------------------------------------------------------------------------

def load_antigravity(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    hcfg = cfg.get("harnesses", {}).get("antigravity", {})
    if not hcfg.get("enabled", True):
        return [], {}
    db_path = hcfg.get("summaries_db", "")
    brain_dir = hcfg.get("brain_dir", "")
    con = _connect_ro(db_path)
    if not con:
        return [], {}

    convs: list[dict[str, Any]] = []
    try:
        cols = {c[1] for c in con.execute("PRAGMA table_info(conversation_summaries)").fetchall()}
        where_parts: list[str] = []
        if "parent_conversation_id" in cols:
            where_parts.append("COALESCE(parent_conversation_id, '') = ''")
        if "nesting_depth" in cols:
            where_parts.append("COALESCE(nesting_depth, 0) = 0")
        if "agent_name" in cols:
            where_parts.append("COALESCE(agent_name, '') = ''")
        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        rows = con.execute(
            f"""
            SELECT conversation_id, title, preview, step_count, last_modified_time,
                   workspace_uris, status, project_id, group_id
            FROM conversation_summaries
            {where_sql}
            ORDER BY last_modified_time DESC
            """
        ).fetchall()
        for r in rows:
            cid = r["conversation_id"]
            ws_list: list[str] = []
            raw_uris = r["workspace_uris"] or ""
            if raw_uris:
                try:
                    parsed = json.loads(raw_uris)
                    if isinstance(parsed, list):
                        ws_list = [normalize_path(u) for u in parsed if u]
                except Exception:
                    pass
            workspace_path = ws_list[0] if ws_list else ""
            ts = _parse_iso_to_ts(r["last_modified_time"])
            transcript_path = os.path.join(brain_dir, cid, ".system_generated", "logs", "transcript.jsonl")
            ann_path = os.path.join(os.path.dirname(db_path), "annotations", f"{cid}.pbtxt")
            is_archived = False
            if os.path.isfile(ann_path):
                try:
                    if re.search(r"archived\s*:\s*true", Path(ann_path).read_text(encoding="utf-8", errors="ignore")):
                        is_archived = True
                except Exception:
                    pass
            convs.append(
                {
                    "uid": f"antigravity:{cid}",
                    "harness": "antigravity",
                    "harness_label": "Antigravity",
                    "native_id": cid,
                    "kind": "agent",
                    "title": _clean_title(r["title"] or r["preview"]),
                    "preview": _clean_title(r["preview"] or r["title"], fallback="", max_len=200),
                    "workspace_path": workspace_path,
                    "workspace_key": path_key(workspace_path),
                    "archived": is_archived,
                    "project_id": r["project_id"] or "",
                    "step_count": int(r["step_count"] or 0),
                    "updated_ts": ts,
                    "updated_at": _ts_to_iso(ts),
                    "created_ts": ts,
                    "created_at": _ts_to_iso(ts),
                    "source_path": transcript_path if os.path.exists(transcript_path) else db_path,
                    "has_transcript": os.path.exists(transcript_path),
                }
            )
    finally:
        con.close()

    # Also read native Antigravity project names from ~/.gemini/config/projects/*.json
    ag_name_hints: dict[str, str] = {}
    ag_pdir = Path.home() / ".gemini" / "config" / "projects"
    if ag_pdir.is_dir():
        for jp in ag_pdir.glob("*.json"):
            try:
                obj = json.loads(jp.read_text(encoding="utf-8"))
                pname = str(obj.get("name") or "").strip()
                res_list = (obj.get("projectResources") or {}).get("resources") or []
                if pname and isinstance(res_list, list):
                    for item in res_list:
                        if not isinstance(item, dict):
                            continue
                        furi = item.get("folderUri") or (item.get("gitFolder") or {}).get("folderUri")
                        if furi:
                            pk = path_key(normalize_path(str(furi)))
                            if pk:
                                ag_name_hints[pk] = pname
            except Exception:
                continue
    return convs, ag_name_hints


def read_antigravity_messages(cfg: dict[str, Any], native_id: str, max_messages: int = 160) -> list[dict[str, Any]]:
    hcfg = cfg.get("harnesses", {}).get("antigravity", {})
    brain_dir = hcfg.get("brain_dir", "")
    tp = os.path.join(brain_dir, native_id, ".system_generated", "logs", "transcript.jsonl")
    messages: list[dict[str, Any]] = []

    if os.path.exists(tp):
        pending_thinking: list[str] = []
        pending_tools: list[str] = []
        try:
            with open(tp, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    t = obj.get("type", "")
                    content = obj.get("content", "")
                    if not isinstance(content, str):
                        content = json.dumps(content, ensure_ascii=False)
                    if t == "USER_INPUT":
                        pending_thinking.clear()
                        pending_tools.clear()
                        text = _extract_user_request_block(content)
                        if text:
                            messages.append(
                                {
                                    "role": "user",
                                    "text": text,
                                    "thinking": "",
                                    "tools": [],
                                    "timestamp": obj.get("created_at", ""),
                                    "model": "",
                                }
                            )
                    elif t == "PLANNER_RESPONSE":
                        thought = str(obj.get("thinking") or "").strip()
                        text = content.strip()
                        if thought:
                            pending_thinking.append(thought)
                        raw_tcs = obj.get("tool_calls")
                        if isinstance(raw_tcs, list):
                            for tc in raw_tcs:
                                if isinstance(tc, dict):
                                    tr = _summarize_tool_call(str(tc.get("name") or ""), tc.get("args"))
                                    if tr and (not pending_tools or pending_tools[-1] != tr):
                                        pending_tools.append(tr)
                        if text:
                            combined_thought = "\n\n---\n\n".join(pending_thinking)
                            pending_thinking.clear()
                            tools_snapshot = list(pending_tools)
                            pending_tools.clear()
                            messages.append(
                                {
                                    "role": "assistant",
                                    "text": text,
                                    "thinking": combined_thought,
                                    "tools": tools_snapshot,
                                    "timestamp": obj.get("created_at", ""),
                                    "model": obj.get("model", ""),
                                }
                            )
            # If the final assistant steps only had thinking/tools (e.g. interrupted mid-turn), keep it visible
            if pending_thinking or pending_tools:
                messages.append(
                    {
                        "role": "assistant",
                        "text": "（仅包含思考或工具调用步骤）",
                        "thinking": "\n\n---\n\n".join(pending_thinking),
                        "tools": list(pending_tools),
                        "timestamp": "",
                        "model": "",
                    }
                )
        except Exception:
            pass

    if messages:
        return messages if max_messages <= 0 else messages[-max_messages:]

    # Fallback to conversations_fts chunks
    con = _connect_ro(hcfg.get("summaries_db", ""))
    if not con:
        return []
    try:
        rows = con.execute(
            """
            SELECT chunk_index, user_body, agent_body, last_step_created_at
            FROM conversations_fts
            WHERE conversation_id = ?
            ORDER BY chunk_index ASC
            """,
            (native_id,),
        ).fetchall()
        for r in rows:
            if r["user_body"] and str(r["user_body"]).strip():
                messages.append(
                    {
                        "role": "user",
                        "text": str(r["user_body"]).strip(),
                        "thinking": "",
                        "tools": [],
                        "timestamp": r["last_step_created_at"] or "",
                        "model": "",
                    }
                )
            if r["agent_body"] and str(r["agent_body"]).strip():
                messages.append(
                    {
                        "role": "assistant",
                        "text": str(r["agent_body"]).strip(),
                        "thinking": "",
                        "tools": [],
                        "timestamp": r["last_step_created_at"] or "",
                        "model": "",
                    }
                )
    finally:
        con.close()
    return messages if max_messages <= 0 else messages[-max_messages:]


# ---------------------------------------------------------------------------
# Codex Adapter
# ---------------------------------------------------------------------------

def _open_zstd_binary(path: str):
    """Open a .zst file as a binary stream using stdlib compression.zstd (Py 3.14+) or zstandard."""
    try:
        from compression import zstd  # Python 3.14+ stdlib
        return zstd.open(path, "rb")
    except ImportError:
        pass
    try:
        import zstandard  # optional third-party fallback
        fh = open(path, "rb")
        dctx = zstandard.ZstdDecompressor()
        return dctx.stream_reader(fh, closefd=True)
    except Exception as exc:
        raise RuntimeError(f"Cannot decompress zst rollout {path}: {exc}") from exc


def open_codex_rollout(path: str, text: bool = False):
    """Open either plain .jsonl or zstd-compressed .jsonl.zst rollout file."""
    import io
    if path.lower().endswith(".zst"):
        raw = _open_zstd_binary(path)
        if text:
            return io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
        return raw
    if text:
        return open(path, "r", encoding="utf-8", errors="replace")
    return open(path, "rb")


def build_codex_rollout_index(cfg: dict[str, Any] | None = None) -> dict[str, str]:
    """Scan ~/.codex/sessions and ~/.codex/archived_sessions for all .jsonl and .jsonl.zst rollouts by UUID."""
    codex_dir = ""
    if cfg:
        hcfg = cfg.get("harnesses", {}).get("codex", {})
        db_path = hcfg.get("state_db", "")
        if db_path:
            codex_dir = str(Path(db_path).parent)
    if not codex_dir:
        codex_dir = str(Path.home() / ".codex")

    by_uuid: dict[str, str] = {}
    for sub in ("sessions", "archived_sessions"):
        root_dir = os.path.join(codex_dir, sub)
        if not os.path.isdir(root_dir):
            continue
        for root, _, files in os.walk(root_dir):
            for fname in files:
                if not fname.startswith("rollout-"):
                    continue
                low = fname.lower()
                if low.endswith(".jsonl.zst"):
                    stem = fname[:-10]
                    is_plain = False
                elif low.endswith(".jsonl"):
                    stem = fname[:-6]
                    is_plain = True
                else:
                    continue
                if len(stem) >= 36:
                    uid = stem[-36:]
                    full = os.path.join(root, fname)
                    if uid not in by_uuid or is_plain:
                        by_uuid[uid] = full
    return by_uuid


def resolve_codex_rollout_path(
    rollout_path: str,
    thread_id: str = "",
    cfg: dict[str, Any] | None = None,
    rollout_index: dict[str, str] | None = None,
) -> str:
    """Resolve the actual on-disk .jsonl or .jsonl.zst path even if Codex compressed or archived it."""
    p = normalize_path(rollout_path) if rollout_path else ""
    if p and os.path.exists(p):
        return p
    if p and not p.lower().endswith(".zst") and os.path.exists(p + ".zst"):
        return p + ".zst"
    if thread_id:
        idx = rollout_index if rollout_index is not None else build_codex_rollout_index(cfg)
        hit = idx.get(thread_id)
        if hit and os.path.exists(hit):
            return hit
    return p


def load_codex(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    hcfg = cfg.get("harnesses", {}).get("codex", {})
    if not hcfg.get("enabled", True):
        return [], {}
    db_path = hcfg.get("state_db", "")
    con = _connect_ro(db_path)
    if not con:
        return [], {}

    rollout_index = build_codex_rollout_index(cfg)
    convs: list[dict[str, Any]] = []
    name_hints: dict[str, str] = {}
    try:
        try:
            for r in con.execute(
                """
                SELECT p.name, pr.path
                FROM projects p
                JOIN project_roots pr ON p.id = pr.project_id
                """
            ).fetchall():
                np = normalize_path(r["path"])
                pk = path_key(np)
                if pk and r["name"]:
                    name_hints[pk] = str(r["name"]).strip()
        except Exception:
            pass

        # Also merge project labels from Codex Desktop's .codex-global-state.json (local-projects & owner root labels)
        try:
            gs_path = Path(db_path).parent / ".codex-global-state.json"
            if gs_path.is_file():
                gs = json.loads(gs_path.read_text(encoding="utf-8", errors="ignore"))
                lp = gs.get("local-projects")
                if isinstance(lp, dict):
                    for pobj in lp.values():
                        if not isinstance(pobj, dict):
                            continue
                        pname = str(pobj.get("name") or "").strip()
                        if not pname:
                            continue
                        for rp in pobj.get("rootPaths") or []:
                            pk = path_key(normalize_path(str(rp)))
                            if pk and pk not in name_hints:
                                name_hints[pk] = pname
                for k, v in gs.items():
                    if k.startswith("electron-owner-value:electron-workspace-root-labels:") and isinstance(v, dict):
                        for rp, lbl in v.items():
                            pk = path_key(normalize_path(str(rp)))
                            if pk and lbl and pk not in name_hints:
                                name_hints[pk] = str(lbl).strip()
        except Exception:
            pass

        # Prefer clean `name` column when available & omit internal subagent / guardian review child threads
        cols = {c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()}
        name_sel = "name" if "name" in cols else "NULL AS name"
        arch_sel = "archived" if "archived" in cols else "0 AS archived"
        cx_where: list[str] = []
        if "source" in cols:
            cx_where.append("COALESCE(source, '') NOT LIKE '%\"subagent\"%'")
        if "thread_source" in cols:
            cx_where.append("COALESCE(thread_source, '') != 'guardian_review'")
        if "attached_thread_parent_id" in cols:
            cx_where.append("COALESCE(attached_thread_parent_id, '') = ''")
        cx_where_sql = f"WHERE {' AND '.join(cx_where)}" if cx_where else ""
        rows = con.execute(
            f"""
            SELECT id, rollout_path, created_at, updated_at, cwd, title, {name_sel}, {arch_sel}, tokens_used, model_provider
            FROM threads
            {cx_where_sql}
            ORDER BY updated_at DESC
            """
        ).fetchall()
        for r in rows:
            cid = r["id"]
            cwd = normalize_path(r["cwd"])
            rp = resolve_codex_rollout_path(r["rollout_path"], thread_id=cid, cfg=cfg, rollout_index=rollout_index)
            cts = _parse_iso_to_ts(r["created_at"])
            uts = _parse_iso_to_ts(r["updated_at"])
            display_title = (r["name"] or "").strip() or (r["title"] or "").strip()
            convs.append(
                {
                    "uid": f"codex:{cid}",
                    "harness": "codex",
                    "harness_label": "Codex",
                    "native_id": cid,
                    "kind": "agent",
                    "title": _clean_title(display_title),
                    "preview": _clean_title(r["title"] or display_title, fallback="", max_len=200),
                    "workspace_path": cwd,
                    "workspace_key": path_key(cwd),
                    "archived": bool(r["archived"]),
                    "tokens_used": int(r["tokens_used"] or 0),
                    "model_provider": r["model_provider"] or "",
                    "created_ts": cts,
                    "created_at": _ts_to_iso(cts),
                    "updated_ts": uts,
                    "updated_at": _ts_to_iso(uts),
                    "source_path": rp,
                    "has_transcript": bool(rp and os.path.exists(rp)),
                }
            )
    finally:
        con.close()
    return convs, name_hints


def _extract_codex_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                t = item.get("text") or item.get("input_text") or item.get("output_text")
                if t and isinstance(t, str):
                    parts.append(t.strip())
            elif isinstance(item, str):
                parts.append(item.strip())
        return "\n".join(p for p in parts if p)
    return ""


def _extract_codex_reasoning(payload: dict[str, Any]) -> str:
    chunks: list[str] = []
    summary = payload.get("summary")
    if isinstance(summary, list):
        for s in summary:
            if isinstance(s, dict) and s.get("text"):
                chunks.append(str(s["text"]).strip())
            elif isinstance(s, str) and s.strip():
                chunks.append(s.strip())
    elif isinstance(summary, str) and summary.strip():
        chunks.append(summary.strip())

    content = payload.get("content")
    if isinstance(content, list):
        for c in content:
            if isinstance(c, dict) and c.get("text"):
                chunks.append(str(c["text"]).strip())
    elif isinstance(content, str) and content.strip():
        chunks.append(content.strip())

    return "\n\n".join(c for c in chunks if c)


def _is_codex_system_noise(text: str) -> bool:
    stripped = text.lstrip()
    noise_prefixes = (
        "# AGENTS.md instructions",
        "<environment_context>",
        "<INSTRUCTIONS>",
        "<permissions instructions>",
        "<collaboration_mode>",
        "<app-context>",
        "<turn_aborted>",
    )
    return any(stripped.startswith(p) for p in noise_prefixes)


def read_codex_messages(cfg: dict[str, Any], native_id: str, max_messages: int = 160) -> list[dict[str, Any]]:
    hcfg = cfg.get("harnesses", {}).get("codex", {})
    con = _connect_ro(hcfg.get("state_db", ""))
    rollout_path = ""
    title_fallback = ""
    if con:
        try:
            row = con.execute(
                "SELECT rollout_path, title FROM threads WHERE id = ?", (native_id,)
            ).fetchone()
            if row:
                rollout_path = normalize_path(row["rollout_path"])
                title_fallback = row["title"] or ""
        finally:
            con.close()

    rollout_path = resolve_codex_rollout_path(rollout_path, thread_id=native_id, cfg=cfg)

    messages: list[dict[str, Any]] = []
    if rollout_path and os.path.exists(rollout_path):
        pending_reasoning: list[str] = []
        pending_tools: list[str] = []
        try:
            with open_codex_rollout(rollout_path, text=True) as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    otype = obj.get("type")
                    payload = obj.get("payload")
                    if not isinstance(payload, dict):
                        continue
                    ts = obj.get("timestamp", "")

                    if otype == "response_item":
                        ptype = payload.get("type")
                        if ptype == "reasoning":
                            rtxt = _extract_codex_reasoning(payload)
                            if rtxt and (not pending_reasoning or pending_reasoning[-1] != rtxt):
                                pending_reasoning.append(rtxt)
                        elif ptype in ("function_call", "custom_tool_call"):
                            tname = str(payload.get("name") or "")
                            targs = payload.get("arguments") or payload.get("input") or {}
                            tr = _summarize_tool_call(tname, targs)
                            if tr and (not pending_tools or pending_tools[-1] != tr):
                                pending_tools.append(tr)
                        elif ptype == "message":
                            role = payload.get("role", "")
                            if role not in ("user", "assistant"):
                                continue
                            text = _extract_codex_content(payload.get("content"))
                            if not text or _is_codex_system_noise(text):
                                continue
                            if role == "user":
                                pending_reasoning.clear()
                                pending_tools.clear()
                            if messages and messages[-1]["role"] == role and messages[-1]["text"] == text:
                                if role == "assistant" and pending_reasoning and not messages[-1]["thinking"]:
                                    messages[-1]["thinking"] = "\n\n".join(pending_reasoning)
                                    pending_reasoning.clear()
                                if role == "assistant" and pending_tools and not messages[-1].get("tools"):
                                    messages[-1]["tools"] = list(pending_tools)
                                    pending_tools.clear()
                                continue
                            thinking = ""
                            tools_snapshot: list[str] = []
                            if role == "assistant":
                                if pending_reasoning:
                                    thinking = "\n\n".join(pending_reasoning)
                                    pending_reasoning.clear()
                                if pending_tools:
                                    tools_snapshot = list(pending_tools)
                                    pending_tools.clear()
                            messages.append(
                                {
                                    "role": role,
                                    "text": text,
                                    "thinking": thinking,
                                    "tools": tools_snapshot,
                                    "timestamp": ts,
                                    "model": "",
                                }
                            )
                    elif otype == "event_msg":
                        etype = payload.get("type")
                        if etype in ("agent_reasoning", "agent_reasoning_raw_content"):
                            rtxt = str(payload.get("text") or payload.get("content") or "").strip()
                            if rtxt and (not pending_reasoning or pending_reasoning[-1] != rtxt):
                                pending_reasoning.append(rtxt)
                        elif etype == "user_message" and payload.get("message"):
                            pending_reasoning.clear()
                            pending_tools.clear()
                            text = str(payload["message"]).strip()
                            if text and not _is_codex_system_noise(text):
                                if not (messages and messages[-1]["role"] == "user" and messages[-1]["text"] == text):
                                    messages.append(
                                        {"role": "user", "text": text, "thinking": "", "tools": [], "timestamp": ts, "model": ""}
                                    )
                        elif etype == "agent_message" and payload.get("message"):
                            text = str(payload["message"]).strip()
                            if text:
                                if messages and messages[-1]["role"] == "assistant" and messages[-1]["text"] == text:
                                    if pending_reasoning and not messages[-1]["thinking"]:
                                        messages[-1]["thinking"] = "\n\n".join(pending_reasoning)
                                        pending_reasoning.clear()
                                    if pending_tools and not messages[-1].get("tools"):
                                        messages[-1]["tools"] = list(pending_tools)
                                        pending_tools.clear()
                                else:
                                    thinking = "\n\n".join(pending_reasoning)
                                    pending_reasoning.clear()
                                    tools_snapshot = list(pending_tools)
                                    pending_tools.clear()
                                    messages.append(
                                        {
                                            "role": "assistant",
                                            "text": text,
                                            "thinking": thinking,
                                            "tools": tools_snapshot,
                                            "timestamp": ts,
                                            "model": "",
                                        }
                                    )
        except Exception:
            pass

    if not messages and title_fallback:
        messages.append({"role": "user", "text": title_fallback, "thinking": "", "tools": [], "timestamp": "", "model": ""})
    return messages if max_messages <= 0 else messages[-max_messages:]


# ---------------------------------------------------------------------------
# Cherry Studio Adapter
# ---------------------------------------------------------------------------

def load_cherry_studio(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    hcfg = cfg.get("harnesses", {}).get("cherry_studio", {})
    if not hcfg.get("enabled", True):
        return [], {}
    db_path = hcfg.get("main_db", "")
    con = _connect_ro(db_path)
    if not con:
        return [], {}

    convs: list[dict[str, Any]] = []
    name_hints: dict[str, str] = {}
    try:
        ws_map: dict[str, tuple[str, str]] = {}
        try:
            for r in con.execute("SELECT id, name, path FROM agent_workspace").fetchall():
                np = normalize_path(r["path"])
                ws_map[r["id"]] = (r["name"] or "", np)
                pk = path_key(np)
                if pk and r["name"] and not re.match(r"^project\s*\d+$", str(r["name"]).strip(), re.I):
                    name_hints[pk] = str(r["name"]).strip()
        except Exception:
            pass

        msg_counts: dict[str, int] = {}
        try:
            for r in con.execute(
                "SELECT session_id, COUNT(*) AS cnt FROM agent_session_message WHERE role != 'root' GROUP BY session_id"
            ).fetchall():
                msg_counts[r["session_id"]] = int(r["cnt"])
        except Exception:
            pass

        try:
            for r in con.execute(
                """
                SELECT id, name, description, workspace_id, agent_id, created_at, updated_at
                FROM agent_session
                WHERE deleted_at IS NULL
                ORDER BY updated_at DESC
                """
            ).fetchall():
                sid = r["id"]
                _, wsp = ws_map.get(r["workspace_id"], ("", ""))
                cts = _parse_iso_to_ts(r["created_at"])
                uts = _parse_iso_to_ts(r["updated_at"])
                convs.append(
                    {
                        "uid": f"cherry_agent:{sid}",
                        "harness": "cherry_studio",
                        "harness_label": "Cherry Studio",
                        "native_id": sid,
                        "kind": "agent_session",
                        "title": _clean_title(r["name"] or r["description"]),
                        "preview": _clean_title(r["description"] or r["name"], fallback="", max_len=200),
                        "workspace_path": wsp,
                        "workspace_key": path_key(wsp),
                        "message_count": msg_counts.get(sid, 0),
                        "created_ts": cts,
                        "created_at": _ts_to_iso(cts),
                        "updated_ts": uts,
                        "updated_at": _ts_to_iso(uts),
                        "source_path": db_path,
                        "has_transcript": msg_counts.get(sid, 0) > 0,
                    }
                )
        except Exception:
            pass

        asst_map: dict[str, str] = {}
        try:
            for r in con.execute("SELECT id, name FROM assistant").fetchall():
                asst_map[r["id"]] = r["name"] or ""
        except Exception:
            pass

        topic_counts: dict[str, int] = {}
        try:
            for r in con.execute(
                "SELECT topic_id, COUNT(*) AS cnt FROM message WHERE role != 'root' GROUP BY topic_id"
            ).fetchall():
                topic_counts[r["topic_id"]] = int(r["cnt"])
        except Exception:
            pass

        try:
            for r in con.execute(
                """
                SELECT id, name, assistant_id, last_activity_at, created_at, updated_at
                FROM topic
                WHERE deleted_at IS NULL
                ORDER BY COALESCE(last_activity_at, updated_at) DESC
                """
            ).fetchall():
                tid = r["id"]
                cnt = topic_counts.get(tid, 0)
                if cnt == 0 and not (r["name"] or "").strip():
                    continue
                cts = _parse_iso_to_ts(r["created_at"])
                uts = _parse_iso_to_ts(r["last_activity_at"] or r["updated_at"])
                asst_name = asst_map.get(r["assistant_id"], "")
                convs.append(
                    {
                        "uid": f"cherry_topic:{tid}",
                        "harness": "cherry_studio",
                        "harness_label": "Cherry Studio",
                        "native_id": tid,
                        "kind": "chat_topic",
                        "assistant_name": asst_name,
                        "title": _clean_title(r["name"]),
                        "preview": f"助手: {asst_name}" if asst_name else "",
                        "workspace_path": "",
                        "workspace_key": "",
                        "message_count": cnt,
                        "created_ts": cts,
                        "created_at": _ts_to_iso(cts),
                        "updated_ts": uts,
                        "updated_at": _ts_to_iso(uts),
                        "source_path": db_path,
                        "has_transcript": cnt > 0,
                    }
                )
        except Exception:
            pass
    finally:
        con.close()
    return convs, name_hints


def read_cherry_messages(
    cfg: dict[str, Any], kind: str, native_id: str, max_messages: int = 160
) -> list[dict[str, Any]]:
    hcfg = cfg.get("harnesses", {}).get("cherry_studio", {})
    con = _connect_ro(hcfg.get("main_db", ""))
    if not con:
        return []
    messages: list[dict[str, Any]] = []
    try:
        if kind == "agent_session":
            rows = con.execute(
                """
                SELECT role, searchable_text, data, model_id, created_at
                FROM agent_session_message
                WHERE session_id = ? AND role IN ('user', 'assistant')
                ORDER BY created_at ASC
                """,
                (native_id,),
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT role, searchable_text, data, model_id, created_at
                FROM message
                WHERE topic_id = ? AND role IN ('user', 'assistant')
                ORDER BY created_at ASC
                """,
                (native_id,),
            ).fetchall()
        for r in rows:
            txt, thinking, tools = _extract_cherry_parts_with_thinking(r["data"], r["searchable_text"])
            if not txt and not thinking and not tools:
                continue
            messages.append(
                {
                    "role": r["role"],
                    "text": txt or "（仅包含思考内容）",
                    "thinking": thinking,
                    "tools": tools,
                    "timestamp": _ts_to_iso(_parse_iso_to_ts(r["created_at"])),
                    "model": r["model_id"] or "",
                }
            )
    finally:
        con.close()
    return messages if max_messages <= 0 else messages[-max_messages:]


# ---------------------------------------------------------------------------
# Unified Facade
# ---------------------------------------------------------------------------

def load_all_conversations(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    from .extra_harnesses import load_deepseek
    from .t3code_adapter import load_t3code

    all_convs: list[dict[str, Any]] = []
    all_hints: dict[str, str] = {}

    for loader in (load_antigravity, load_codex, load_deepseek, load_t3code):
        convs, hints = loader(cfg)
        all_convs.extend(convs)
        for k, v in hints.items():
            if k not in all_hints and v:
                all_hints[k] = v

    all_convs.sort(key=lambda c: c.get("updated_ts", 0.0), reverse=True)
    return all_convs, all_hints


def read_conversation_messages(cfg: dict[str, Any], uid: str, max_messages: int = 160) -> list[dict[str, Any]]:
    if ":" not in uid:
        return []
    prefix, native_id = uid.split(":", 1)
    if prefix == "antigravity":
        return read_antigravity_messages(cfg, native_id, max_messages=max_messages)
    if prefix == "codex":
        return read_codex_messages(cfg, native_id, max_messages=max_messages)
    if prefix == "deepseek":
        from .extra_harnesses import read_deepseek_messages
        return read_deepseek_messages(cfg, native_id, max_messages=max_messages)
    if prefix == "t3code":
        from .t3code_adapter import read_t3code_messages
        return read_t3code_messages(cfg, native_id, max_messages=max_messages)
    return []


def full_text_search(cfg: dict[str, Any], query: str, limit: int = 80) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    q_like = f"%{q}%"
    hits: list[dict[str, Any]] = []
    seen_uids: set[str] = set()

    # 1. Antigravity
    ag_db = cfg.get("harnesses", {}).get("antigravity", {}).get("summaries_db", "")
    con = _connect_ro(ag_db)
    if con:
        try:
            ag_cols = {c[1] for c in con.execute("PRAGMA table_info(conversation_summaries)").fetchall()}
            ag_guards: list[str] = []
            if "parent_conversation_id" in ag_cols:
                ag_guards.append("COALESCE(c.parent_conversation_id, '') = ''")
            if "nesting_depth" in ag_cols:
                ag_guards.append("COALESCE(c.nesting_depth, 0) = 0")
            if "agent_name" in ag_cols:
                ag_guards.append("COALESCE(c.agent_name, '') = ''")
            guard_sql = (" AND " + " AND ".join(ag_guards)) if ag_guards else ""
            rows = con.execute(
                f"""
                SELECT DISTINCT c.conversation_id, c.title, c.workspace_uris, c.last_modified_time,
                       substr(COALESCE(f.user_body, f.agent_body, c.preview), 1, 220) AS snippet
                FROM conversation_summaries c
                LEFT JOIN conversations_fts f ON c.conversation_id = f.conversation_id
                WHERE (c.title LIKE ? OR c.preview LIKE ? OR f.user_body LIKE ? OR f.agent_body LIKE ?){guard_sql}
                ORDER BY c.last_modified_time DESC
                LIMIT ?
                """,
                (q_like, q_like, q_like, q_like, limit),
            ).fetchall()
            for r in rows:
                uid = f"antigravity:{r['conversation_id']}"
                if uid in seen_uids:
                    continue
                seen_uids.add(uid)
                ts = _parse_iso_to_ts(r["last_modified_time"])
                hits.append(
                    {
                        "uid": uid,
                        "harness": "antigravity",
                        "harness_label": "Antigravity",
                        "title": _clean_title(r["title"]),
                        "snippet": _clean_title(r["snippet"], fallback="", max_len=180),
                        "updated_ts": ts,
                        "updated_at": _ts_to_iso(ts),
                    }
                )
        except Exception:
            pass
        finally:
            con.close()

    # 2. Codex
    cx_db = cfg.get("harnesses", {}).get("codex", {}).get("state_db", "")
    con = _connect_ro(cx_db)
    if con:
        try:
            cols = {c[1] for c in con.execute("PRAGMA table_info(threads)").fetchall()}
            if "name" in cols:
                rows = con.execute(
                    """
                    SELECT id, COALESCE(NULLIF(name, ''), title) AS dtitle, title, cwd, updated_at
                    FROM threads
                    WHERE title LIKE ? OR name LIKE ? OR cwd LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (q_like, q_like, q_like, limit),
                ).fetchall()
            else:
                rows = con.execute(
                    """
                    SELECT id, title AS dtitle, title, cwd, updated_at
                    FROM threads
                    WHERE title LIKE ? OR cwd LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (q_like, q_like, limit),
                ).fetchall()
            for r in rows:
                uid = f"codex:{r['id']}"
                if uid in seen_uids:
                    continue
                seen_uids.add(uid)
                uts = _parse_iso_to_ts(r["updated_at"])
                hits.append(
                    {
                        "uid": uid,
                        "harness": "codex",
                        "harness_label": "Codex",
                        "title": _clean_title(r["dtitle"]),
                        "snippet": _clean_title(r["title"], fallback="", max_len=180),
                        "updated_ts": uts,
                        "updated_at": _ts_to_iso(uts),
                    }
                )
        except Exception:
            pass
        finally:
            con.close()

    # 3. DeepSeek Harness
    try:
        from .extra_harnesses import search_deepseek_conversations
        for h in search_deepseek_conversations(cfg, q, limit=limit):
            uid = h.get("uid", "")
            if uid and uid not in seen_uids:
                seen_uids.add(uid)
                hits.append(h)
    except Exception:
        pass

    # 4. T3 Code
    try:
        from .t3code_adapter import search_t3code_conversations
        for h in search_t3code_conversations(cfg, q, limit=limit):
            uid = h.get("uid", "")
            if uid and uid not in seen_uids:
                seen_uids.add(uid)
                hits.append(h)
    except Exception:
        pass

    hits.sort(key=lambda x: x.get("updated_ts", 0.0), reverse=True)
    return hits[:limit]
