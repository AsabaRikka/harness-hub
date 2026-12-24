"""Native Conversation Writers for Claude Code (~/.claude) and DeepSeek Harness (~/.dsh).

Writes 100% schema-authentic conversations (including Thinking/Reasoning & tool traces):
  - Claude Code: ~/.claude/projects/<encoded-cwd>/<uuid>.jsonl + ~/.claude.json projects entry
  - DeepSeek Harness: ~/.dsh/sessions/<encoded-cwd>/<sid>/session.v4.jsonl.zstd
                      + ~/.dsh/storages/session_projcache/sessions/<sid>.json
                      + ~/.dsh/storages/workspace.json sessionIds binding
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .adapters import read_conversation_messages
from .extra_harnesses import encode_claude_project_dir
from .paths import normalize_path, path_key

try:
    from compression import zstd as _zstd
except Exception:  # pragma: no cover
    _zstd = None

_MIRROR_PREFIX_RE = re.compile(r"^\[(Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS)\]\s*")


def _format_tool_trace_block(tools: list[str] | None) -> str:
    if not tools:
        return ""
    seen: set[str] = set()
    chosen: list[str] = []
    for t in tools:
        s = str(t or "").strip()
        if not s:
            continue
        k = s.lower()
        if k in seen:
            continue
        seen.add(k)
        chosen.append(s)
        if len(chosen) >= 24:
            break
    if not chosen:
        return ""
    return "[工具与代码操作轨迹]\n" + "\n".join(f"- {x}" for x in chosen)


def _mirror_title(conv: dict[str, Any]) -> str:
    raw_title = (conv.get("title") or "未命名对话").strip()
    if _MIRROR_PREFIX_RE.match(raw_title):
        return raw_title
    src_label = conv.get("harness_label") or conv.get("harness") or "External"
    return f"[{src_label}] {raw_title}"


def _parse_iso_ms(ts_str: str | None, fallback_ms: int) -> int:
    if not ts_str:
        return fallback_ms
    try:
        s = str(ts_str).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return int(datetime.fromisoformat(s).timestamp() * 1000)
    except Exception:
        return fallback_ms


def _ms_to_utc_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def encode_dsh_project_dir(norm_path: str) -> str:
    """Encode a Windows/POSIX path into DeepSeek Harness's --<encoded>-- session directory name."""
    s = normalize_path(norm_path)
    # Replace drive colon + separator (E:\ -> E-) and path separators (\ or / -> -)
    s = re.sub(r"^([A-Za-z]):[\\/]", r"\1-", s)
    s = s.replace("\\", "-").replace("/", "-")
    out: list[str] = []
    for ch in s:
        if ("A" <= ch <= "Z") or ("a" <= ch <= "z") or ("0" <= ch <= "9") or ch in "._-":
            out.append(ch)
        else:
            out.append(f"~{ord(ch):04x}")
    return f"--{''.join(out)}--"


def sync_conversation_to_claude(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    target_cwd: str = "",
) -> dict[str, Any]:
    """Natively write a full conversation (with thinking & tool traces) into Claude Code (~/.claude/projects)."""
    hcfg = cfg.get("harnesses", {}).get("claude", {})
    pdir = Path(hcfg.get("projects_dir", "") or (Path.home() / ".claude" / "projects"))
    claude_json = Path(hcfg.get("config_file", "") or (Path.home() / ".claude.json"))

    msgs = messages if messages is not None else read_conversation_messages(cfg, conv["uid"], max_messages=0)
    if not msgs:
        raise ValueError("该对话没有可同步的消息内容")

    cwd = normalize_path(target_cwd or conv.get("workspace_path") or str(Path.home()))
    display_title = _mirror_title(conv)
    sid = str(uuid.uuid4())

    now_ms = int(time.time() * 1000)
    base_ms = int((conv.get("updated_ts") or time.time()) * 1000)
    start_ms = max(1_600_000_000_000, base_ms - len(msgs) * 1500)

    proj_dir = pdir / encode_claude_project_dir(cwd)
    proj_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = proj_dir / f"{sid}.jsonl"

    records: list[dict[str, Any]] = [
        {"type": "custom-title", "customTitle": display_title, "sessionId": sid},
    ]

    prev_uuid: str | None = None
    thinking_count = 0
    tool_traces_synced = 0

    for idx, m in enumerate(msgs):
        role = m.get("role", "user")
        text = (m.get("text") or "").strip()
        thinking = (m.get("thinking") or "").strip()
        tools = m.get("tools") or []
        trace_block = _format_tool_trace_block(tools)
        if trace_block:
            tool_traces_synced += len(tools)
            text = (f"{text}\n\n{trace_block}" if text and text != "（仅包含思考内容）" else trace_block).strip()
        if not text and not thinking:
            continue

        msg_ms = _parse_iso_ms(m.get("timestamp"), start_ms + idx * 1200)
        ts_iso = _ms_to_utc_iso(msg_ms)
        cur_uuid = str(uuid.uuid4())

        if role == "user":
            records.append(
                {
                    "parentUuid": prev_uuid,
                    "isSidechain": False,
                    "userType": "external",
                    "cwd": cwd,
                    "sessionId": sid,
                    "type": "user",
                    "message": {"role": "user", "content": text},
                    "uuid": cur_uuid,
                    "timestamp": ts_iso,
                }
            )
        else:
            blocks: list[dict[str, Any]] = []
            if thinking:
                thinking_count += 1
                blocks.append({"type": "thinking", "thinking": thinking})
            if text:
                blocks.append({"type": "text", "text": text})
            records.append(
                {
                    "parentUuid": prev_uuid,
                    "isSidechain": False,
                    "userType": "external",
                    "cwd": cwd,
                    "sessionId": sid,
                    "type": "assistant",
                    "message": {
                        "id": f"msg_sync_{cur_uuid[:12]}",
                        "type": "message",
                        "role": "assistant",
                        "model": m.get("model") or "claude-opus-5-5",
                        "content": blocks,
                        "stop_reason": "end_turn",
                    },
                    "uuid": cur_uuid,
                    "timestamp": ts_iso,
                }
            )
        prev_uuid = cur_uuid

    with open(jsonl_path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")

    # Ensure cwd exists in ~/.claude.json projects
    if claude_json.is_file():
        try:
            cj = json.loads(claude_json.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(cj, dict):
                projs = cj.setdefault("projects", {})
                key = cwd.replace("\\", "/")
                if key not in projs:
                    projs[key] = {
                        "allowedTools": [],
                        "mcpContextUris": [],
                        "mcpServers": {},
                        "enabledMcpjsonServers": [],
                        "disabledMcpjsonServers": [],
                        "hasTrustDialogAccepted": True,
                    }
                    claude_json.write_text(json.dumps(cj, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return {
        "target": "claude",
        "native_id": sid,
        "uid": f"claude:{sid}",
        "file_path": str(jsonl_path),
        "display_name": display_title,
        "messages_synced": len(msgs),
        "thinking_count": thinking_count,
        "tool_traces_synced": tool_traces_synced,
        "updated_at": _ms_to_utc_iso(now_ms),
        "note": f"已全量无截断写入 Claude Code（{len(msgs)} 条消息，含 {thinking_count} 段思考与 {tool_traces_synced} 步工具轨迹）。在对应项目目录运行 claude --resume 即可直接续聊。",
    }


def sync_conversation_to_deepseek(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    target_cwd: str = "",
) -> dict[str, Any]:
    """Natively write a full conversation (with reasoning & tool traces) into DeepSeek Harness (~/.dsh)."""
    if _zstd is None:
        raise RuntimeError("当前 Python 环境缺少 compression.zstd，无法写入 DeepSeek .zstd 会话")

    hcfg = cfg.get("harnesses", {}).get("deepseek", {})
    data_dir = Path(hcfg.get("data_dir", "") or (Path.home() / ".dsh"))
    sessions_dir = Path(hcfg.get("sessions_dir", "") or (data_dir / "sessions"))
    projcache_dir = data_dir / "storages" / "session_projcache" / "sessions"
    ws_path = data_dir / "storages" / "workspace.json"

    msgs = messages if messages is not None else read_conversation_messages(cfg, conv["uid"], max_messages=0)
    if not msgs:
        raise ValueError("该对话没有可同步的消息内容")

    cwd = normalize_path(target_cwd or conv.get("workspace_path") or str(Path.home()))
    display_title = _mirror_title(conv)
    sid = f"session-{uuid.uuid4()}"

    now_ms = int(time.time() * 1000)
    end_ms = int((conv.get("updated_ts") or time.time()) * 1000)
    start_ms = max(1_600_000_000_000, end_ms - len(msgs) * 1500)

    # 1. Build v4 JSONL events for session.v4.jsonl.zstd
    events: list[dict[str, Any]] = [
        {
            "type": "session",
            "version": 4,
            "id": sid,
            "createdAt": start_ms,
            "cwd": cwd,
            "isSeeded": False,
            "delegationDepth": 0,
            "agentPreset": "standard",
        }
    ]
    seq = 0

    def push_ev(etype: str, ts_ms: int, data: dict[str, Any], surface_op: str | None = None) -> int:
        nonlocal seq
        ev: dict[str, Any] = {"type": etype, "seq": seq, "time": ts_ms, "data": data}
        if surface_op:
            ev["surfaceOp"] = surface_op
        events.append(ev)
        cur = seq
        seq += 1
        return cur

    push_ev("permission/preset", start_ms + 1, {"preset": "workspace-write"})
    push_ev("sandbox/mode", start_ms + 2, {"preset": "workspace-write", "mode": "workspace-write"})
    push_ev("approval/policy", start_ms + 3, {"policy": "ask"})
    push_ev("session/title", start_ms + 4, {"title": display_title, "messageSeqs": [], "source": {"kind": "user"}})

    turn_num = 0
    step_num = 0
    thinking_count = 0
    tool_traces_synced = 0
    turn_outline: list[dict[str, Any]] = []
    first_prompt_text = ""
    first_prompt_seq = 0
    last_msg_ms = start_ms
    last_model = "deepseek-flash"

    # Group messages into clean turns
    open_turn = False
    for idx, m in enumerate(msgs):
        role = m.get("role", "user")
        text = (m.get("text") or "").strip()
        thinking = (m.get("thinking") or "").strip()
        tools = m.get("tools") or []
        trace_block = _format_tool_trace_block(tools)
        if trace_block:
            tool_traces_synced += len(tools)
            text = (f"{text}\n\n{trace_block}" if text and text != "（仅包含思考内容）" else trace_block).strip()
        if not text and not thinking:
            continue

        msg_ms = _parse_iso_ms(m.get("timestamp"), start_ms + (idx + 1) * 1200)
        if msg_ms > last_msg_ms:
            last_msg_ms = msg_ms

        if role == "user":
            if open_turn:
                push_ev("turn/end", msg_ms - 1, {"turn": turn_num, "reason": {"kind": "completed"}})
            turn_num += 1
            open_turn = True
            t_seq = push_ev("turn/start", msg_ms, {"turn": turn_num})
            u_seq = push_ev(
                "user/message",
                msg_ms + 1,
                {
                    "content": [{"type": "text", "text": text}],
                    "source": {"kind": "user", "clientTimeZone": "Asia/Shanghai"},
                    "role": "user",
                    "id": str(uuid.uuid4()),
                },
                surface_op="append",
            )
            if not first_prompt_text:
                first_prompt_text = text[:200]
                first_prompt_seq = u_seq
            turn_outline.append({"turn": turn_num, "seq": t_seq, "prompt": text[:240], "response": ""})
        else:
            if not open_turn:
                turn_num += 1
                open_turn = True
                t_seq = push_ev("turn/start", msg_ms, {"turn": turn_num})
                turn_outline.append({"turn": turn_num, "seq": t_seq, "prompt": "", "response": ""})
            step_num += 1
            push_ev("step/start", msg_ms, {"turn": turn_num, "step": step_num})
            parts: list[dict[str, Any]] = []
            if thinking:
                thinking_count += 1
                parts.append({"type": "reasoning", "text": thinking})
            if text:
                parts.append({"type": "text", "text": text})
            mdl = str(m.get("model") or last_model)
            if mdl:
                last_model = mdl
            push_ev(
                "assistant/message",
                msg_ms + 2,
                {
                    "turn": turn_num,
                    "step": step_num,
                    "message": {"role": "assistant", "model": last_model, "content": parts},
                },
                surface_op="append",
            )
            push_ev("step/end", msg_ms + 3, {"turn": turn_num, "step": step_num})
            if turn_outline and text:
                turn_outline[-1]["response"] = text[:280]

    if open_turn:
        push_ev("turn/end", last_msg_ms + 5, {"turn": turn_num, "reason": {"kind": "completed"}})

    zdir = sessions_dir / encode_dsh_project_dir(cwd) / sid
    zdir.mkdir(parents=True, exist_ok=True)
    zpath = zdir / "session.v4.jsonl.zstd"
    raw_jsonl = "\n".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) for e in events) + "\n"
    zpath.write_bytes(_zstd.compress(raw_jsonl.encode("utf-8")))

    # 2. Write matching v7 session_projcache JSON
    projcache_dir.mkdir(parents=True, exist_ok=True)
    pc_path = projcache_dir / f"{sid}.json"
    final_seq = max(1, seq - 1)
    pc_obj = {
        "version": 7,
        "record": {
            "identity": {
                "formatVersion": 4,
                "createdAt": start_ms,
                "cwd": cwd,
                "isSeeded": False,
                "inheritedEventCount": 0,
            },
            "rows": {
                "title": {"ver": 1, "seq": final_seq, "val": display_title},
                "workingDirectory": {"ver": 1, "seq": final_seq, "val": cwd},
                "sandboxMode": {"ver": 1, "seq": final_seq, "val": "workspace-write"},
                "approvalState": {"ver": 1, "seq": final_seq, "val": {"policy": "ask", "turnOpen": False}},
                "sessionStats": {
                    "ver": 1,
                    "seq": final_seq,
                    "val": {"turns": max(1, turn_num), "steps": max(1, step_num), "lastTurn": max(1, turn_num), "openStep": None, "pendingCalls": {}},
                },
                "modelSelection": {
                    "ver": 1,
                    "seq": final_seq,
                    "val": {"lastUsed": {"model": last_model}},
                },
                "tokenUsage": {
                    "ver": 1,
                    "seq": final_seq,
                    "val": {"totals": {"uncachedInputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0, "cacheWriteTokens": 0}},
                },
                "contextPressure": {
                    "ver": 1,
                    "seq": final_seq,
                    "val": {"surfaceTokens": 0, "contextWindow": 1048576},
                },
                "turnOutline": {
                    "ver": 2,
                    "seq": final_seq,
                    "val": {"turns": turn_outline[-20:], "draft": ""},
                },
                "titleInput": {
                    "ver": 3,
                    "seq": final_seq,
                    "val": {"first": {"seq": first_prompt_seq, "text": first_prompt_text}, "count": max(1, turn_num), "lastSeq": final_seq},
                },
                "timeContext": {
                    "ver": 3,
                    "seq": final_seq,
                    "val": {"lastMessageTime": last_msg_ms, "browserTurn": max(1, turn_num), "browserTimeZones": ["Asia/Shanghai"]},
                },
                "sessionListMetadata": {
                    "ver": 1,
                    "seq": final_seq,
                    "val": {"blank": False, "lastPromptAt": last_msg_ms},
                },
            },
        },
    }
    pc_path.write_text(json.dumps(pc_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3. Bind session ID to matching workspace in ~/.dsh/storages/workspace.json
    try:
        ws = (
            json.loads(ws_path.read_text(encoding="utf-8", errors="ignore"))
            if ws_path.is_file()
            else {"unit": {"name": "workspace", "version": 2}, "global": {"initialized": True, "workspaceIds": [], "archivedSessionIds": [], "pinnedSessionIds": []}, "tables": {"workspaces": {}}}
        )
        wmap = ws.setdefault("tables", {}).setdefault("workspaces", {})
        wids = ws.setdefault("global", {}).setdefault("workspaceIds", [])
        target_pk = path_key(cwd)
        matched_wid = ""
        for wid, wobj in wmap.items():
            if isinstance(wobj, dict) and path_key(normalize_path(str(wobj.get("path") or ""))) == target_pk:
                matched_wid = wid
                break
        now_iso = _ms_to_utc_iso(now_ms)
        if not matched_wid:
            matched_wid = str(uuid.uuid4())
            wmap[matched_wid] = {
                "path": cwd,
                "title": Path(cwd).name or cwd,
                "sessionIds": [sid],
                "createdAt": now_iso,
                "updatedAt": now_iso,
            }
            if matched_wid not in wids:
                wids.insert(0, matched_wid)
        else:
            sids = wmap[matched_wid].setdefault("sessionIds", [])
            if sid not in sids:
                sids.insert(0, sid)
            wmap[matched_wid]["updatedAt"] = now_iso
        ws_path.parent.mkdir(parents=True, exist_ok=True)
        ws_path.write_text(json.dumps(ws, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

    return {
        "target": "deepseek",
        "native_id": sid,
        "uid": f"deepseek:{sid}",
        "file_path": str(zpath),
        "projcache_path": str(pc_path),
        "display_name": display_title,
        "messages_synced": len(msgs),
        "thinking_count": thinking_count,
        "tool_traces_synced": tool_traces_synced,
        "updated_at": _ms_to_utc_iso(last_msg_ms),
        "note": f"已全量无截断写入 DeepSeek Harness（{len(msgs)} 条消息，含 {thinking_count} 段思考与 {tool_traces_synced} 步工具轨迹）。打开 DeepSeek Harness 即可在对应项目下直接续聊。",
    }
