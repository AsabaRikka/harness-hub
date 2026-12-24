"""Event-sourced native T3 Code thread writer and cross-harness sync."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from ..native_sync import _format_tool_trace_block, backup_sqlite_before_write
from ..paths import normalize_path, path_key
from .common import (
    _clean_title,
    _now_utc_iso_ms,
    _parse_iso_to_ts,
    _ts_to_utc_iso_ms,
    is_t3code_running,
    resolve_t3code_paths,
)
from .reader import init_t3code_state_db_if_needed

# ---------------------------------------------------------------------------
# Event-Sourced Native Writer Helpers
# ---------------------------------------------------------------------------

def _sync_t3_projection_sequence(con: sqlite3.Connection) -> None:
    max_seq = con.execute("SELECT COALESCE(MAX(sequence), 0) FROM orchestration_events").fetchone()[0]
    now_iso = _now_utc_iso_ms()
    con.execute(
        """
        INSERT INTO orchestration_v2_projection_metadata (projection_name, schema_version, last_sequence, updated_at)
        VALUES ('thread-projections', 2, ?, ?)
        ON CONFLICT(projection_name) DO UPDATE SET last_sequence = excluded.last_sequence, updated_at = excluded.updated_at
        """,
        (int(max_seq or 0), now_iso),
    )


def _append_t3_event(
    con: sqlite3.Connection,
    *,
    aggregate_kind: str,
    stream_id: str,
    stream_version: int,
    event_type: str,
    occurred_at: str,
    actor_kind: str,
    payload: dict[str, Any],
    metadata: dict[str, Any] | None = None,
    command_id: str | None = None,
    application_event_version: int = 2,
) -> None:
    ev_id = f"event:harness-hub:{uuid.uuid4()}"
    con.execute(
        """
        INSERT INTO orchestration_events (
            event_id, aggregate_kind, stream_id, stream_version, event_type,
            occurred_at, command_id, causation_event_id, correlation_id,
            actor_kind, payload_json, metadata_json, application_event_version
        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)
        """,
        (
            ev_id,
            aggregate_kind,
            stream_id,
            stream_version,
            event_type,
            occurred_at,
            command_id,
            command_id,
            actor_kind,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            json.dumps(metadata or {}, ensure_ascii=False, separators=(",", ":")),
            application_event_version,
        ),
    )


def _ensure_t3_project(
    con: sqlite3.Connection,
    workspace_root: str,
    title: str = "",
) -> str:
    ws_norm = normalize_path(workspace_root)
    ws_key = path_key(ws_norm)
    for r in con.execute(
        "SELECT project_id, workspace_root FROM projection_projects WHERE deleted_at IS NULL"
    ).fetchall():
        if path_key(normalize_path(str(r[1] or ""))) == ws_key:
            return str(r[0])

    pid = str(uuid.uuid4())
    now_iso = _now_utc_iso_ms()
    proj_title = (title or Path(ws_norm).name or "Workspace").strip()
    con.execute(
        """
        INSERT INTO projection_projects (
            project_id, title, workspace_root, scripts_json, created_at, updated_at,
            deleted_at, default_model_selection_json, default_thread_env_mode,
            favicon_path, auto_pull, project_icon_json, pinned_at, archived_at,
            has_custom_title, tracked_folders_json
        ) VALUES (?, ?, ?, '[]', ?, ?, NULL, NULL, NULL, NULL, 0, NULL, NULL, NULL, 0, '[]')
        """,
        (pid, proj_title, ws_norm, now_iso, now_iso),
    )
    cmd_id = f"harness-hub:project:create:{pid}"
    _append_t3_event(
        con,
        aggregate_kind="project",
        stream_id=pid,
        stream_version=0,
        event_type="project.created",
        occurred_at=now_iso,
        actor_kind="client",
        command_id=cmd_id,
        payload={
            "projectId": pid,
            "title": proj_title,
            "workspaceRoot": ws_norm,
            "defaultModelSelection": None,
            "faviconPath": None,
            "projectIcon": None,
            "scripts": [],
            "createdAt": now_iso,
            "updatedAt": now_iso,
        },
    )
    return pid


def write_native_t3code_thread(
    cfg: dict[str, Any],
    *,
    thread_id: str,
    title: str,
    workspace_root: str,
    project_title: str = "",
    messages: list[dict[str, Any]],
    default_provider: str = "codex",
    model_name: str = "gpt-5",
    created_at: str = "",
    updated_at: str = "",
    archived_at: str | None = None,
    skip_if_exists: bool = False,
) -> dict[str, Any]:
    """Write a complete conversation cleanly into T3 Code statev2.sqlite (event log + projections)."""
    t3_home, _, state_db, _ = resolve_t3code_paths(cfg)
    is_real_db = normalize_path(str(t3_home)) == normalize_path(str(Path.home() / ".t3"))
    init_t3code_state_db_if_needed(state_db)
    if is_real_db:
        backup_sqlite_before_write(str(state_db), tag="t3_write")

    ws_norm = normalize_path(workspace_root or str(Path.home()))
    c_iso = _ts_to_utc_iso_ms(created_at) if created_at else _now_utc_iso_ms()
    u_iso = _ts_to_utc_iso_ms(updated_at) if updated_at else c_iso
    provider = (default_provider or "codex").strip() or "codex"
    model = (model_name or ("gpt-5" if provider == "codex" else "claude-sonnet-4-5")).strip()
    prov_thread_id = f"provider-thread:provider:{provider}:provider-instance:{provider}:native-thread:{thread_id}"

    con = sqlite3.connect(str(state_db), timeout=10.0)
    try:
        exists = con.execute(
            "SELECT 1 FROM orchestration_v2_projection_threads WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        if exists:
            if skip_if_exists:
                return {"skipped": True, "thread_id": thread_id, "messages_synced": 0}
            # Replace existing harness-synced thread cleanly inside transaction
        triggers_present = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
        }

        con.execute("BEGIN IMMEDIATE")
        if exists:
            con.execute("DELETE FROM orchestration_v2_turn_item_positions WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_turn_items WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_messages WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_provider_threads WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM provider_session_runtime WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_turn_item_counts WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_thread_item_counts WHERE thread_id = ?", (thread_id,))
            con.execute("DELETE FROM orchestration_v2_projection_threads WHERE thread_id = ?", (thread_id,))

        project_id = _ensure_t3_project(con, ws_norm, title=project_title or Path(ws_norm).name)

        max_sv_row = con.execute(
            "SELECT COALESCE(MAX(stream_version), -1) FROM orchestration_events WHERE aggregate_kind = 'thread' AND stream_id = ?",
            (thread_id,),
        ).fetchone()
        sv = int(max_sv_row[0]) + 1

        thread_payload = {
            "createdBy": "system",
            "creationSource": "server",
            "id": thread_id,
            "projectId": project_id,
            "title": title,
            "providerInstanceId": provider,
            "modelSelection": {"instanceId": provider, "model": model},
            "runtimeMode": "full-access",
            "interactionMode": "default",
            "branch": None,
            "worktreePath": None,
            "linkedPullRequest": None,
            "branchPullRequest": None,
            "activeProviderThreadId": prov_thread_id,
            "historyOrigin": "harness_hub_sync",
            "lineage": {
                "parentThreadId": None,
                "relationshipToParent": None,
                "rootThreadId": thread_id,
            },
            "forkedFrom": None,
            "createdAt": c_iso,
            "updatedAt": u_iso,
            "archivedAt": archived_at,
            "settledOverride": "settled",
            "settledAt": u_iso,
            "unsettledAt": None,
            "snoozedUntil": None,
            "snoozedAt": None,
            "pinnedAt": None,
            "pinOrderKey": None,
            "activeOrderKey": None,
            "lastVisitedAt": None,
            "deletedAt": None,
        }
        con.execute(
            """
            INSERT INTO orchestration_v2_projection_threads (
                thread_id, project_id, title, default_provider, runtime_mode,
                interaction_mode, active_provider_thread_id, created_at, updated_at,
                archived_at, deleted_at, payload_json, provider_instance_id, fork_run_ids_json
            ) VALUES (?, ?, ?, ?, 'full-access', 'default', ?, ?, ?, ?, NULL, ?, ?, NULL)
            """,
            (
                thread_id,
                project_id,
                title,
                provider,
                prov_thread_id,
                c_iso,
                u_iso,
                archived_at,
                json.dumps(thread_payload, ensure_ascii=False, separators=(",", ":")),
                provider,
            ),
        )
        _append_t3_event(
            con,
            aggregate_kind="thread",
            stream_id=thread_id,
            stream_version=sv,
            event_type="thread.created",
            occurred_at=c_iso,
            actor_kind="server",
            payload=thread_payload,
            metadata={"providerInstanceId": provider},
        )
        sv += 1

        written_msgs = 0
        base_ts = _parse_iso_to_ts(c_iso) or time.time()
        for idx, m in enumerate(messages):
            role = str(m.get("role") or "user").lower()
            if role not in ("user", "assistant"):
                role = "assistant"
            text = str(m.get("text") or "").strip()
            thinking = str(m.get("thinking") or "").strip()
            tools = m.get("tools") or []
            trace_block = _format_tool_trace_block(tools) if tools else ""
            parts: list[str] = []
            if thinking:
                parts.append(f"[思考过程]\n{thinking}")
            if text and text != "（仅包含思考内容）":
                parts.append(text)
            if trace_block:
                parts.append(trace_block)
            full_text = "\n\n".join(parts).strip()
            if not full_text:
                continue

            m_iso = _ts_to_utc_iso_ms(m.get("timestamp") or (base_ts + idx * 1.0))
            msg_id = f"{thread_id}:{written_msgs:06d}"
            item_id = f"harness-sync:turn-item:{msg_id}"
            ordinal = written_msgs + 1
            created_by = "user" if role == "user" else "agent"

            msg_payload = {
                "createdBy": created_by,
                "creationSource": "server",
                "id": msg_id,
                "threadId": thread_id,
                "runId": None,
                "nodeId": None,
                "role": role,
                "text": full_text,
                "attachments": [],
                "streaming": False,
                "createdAt": m_iso,
                "updatedAt": m_iso,
            }
            con.execute(
                """
                INSERT INTO orchestration_v2_projection_messages (
                    message_id, thread_id, run_id, node_id, role, streaming,
                    created_at, updated_at, payload_json, search_text
                ) VALUES (?, ?, NULL, NULL, ?, 0, ?, ?, ?, '')
                """,
                (msg_id, thread_id, role, m_iso, m_iso, json.dumps(msg_payload, ensure_ascii=False, separators=(",", ":"))),
            )
            _append_t3_event(
                con,
                aggregate_kind="thread",
                stream_id=thread_id,
                stream_version=sv,
                event_type="message.updated",
                occurred_at=m_iso,
                actor_kind="server",
                payload=msg_payload,
            )
            sv += 1

            ti_type = "user_message" if role == "user" else "assistant_message"
            ti_payload: dict[str, Any] = {
                "id": item_id,
                "threadId": thread_id,
                "runId": None,
                "nodeId": None,
                "providerThreadId": None,
                "providerTurnId": None,
                "nativeItemRef": None,
                "parentItemId": None,
                "ordinal": ordinal,
                "status": "completed",
                "title": None,
                "startedAt": m_iso,
                "completedAt": m_iso,
                "updatedAt": m_iso,
                "createdBy": created_by,
                "creationSource": "server",
                "type": ti_type,
                "messageId": msg_id,
                "text": full_text,
                "attachments": [],
            }
            if role == "user":
                ti_payload["inputIntent"] = "turn_start"

            con.execute(
                """
                INSERT INTO orchestration_v2_projection_turn_items (
                    turn_item_id, thread_id, run_id, node_id, provider_thread_id,
                    provider_turn_id, parent_item_id, ordinal, type, status,
                    updated_at, payload_json, inline_work_output
                ) VALUES (?, ?, NULL, NULL, NULL, NULL, NULL, ?, ?, 'completed', ?, ?, 0)
                """,
                (item_id, thread_id, ordinal, ti_type, m_iso, json.dumps(ti_payload, ensure_ascii=False, separators=(",", ":"))),
            )
            con.execute(
                "INSERT INTO orchestration_v2_turn_item_positions (thread_id, turn_item_id, ordinal) VALUES (?, ?, ?)",
                (thread_id, item_id, ordinal),
            )
            _append_t3_event(
                con,
                aggregate_kind="thread",
                stream_id=thread_id,
                stream_version=sv,
                event_type="turn-item.updated",
                occurred_at=m_iso,
                actor_kind="server",
                payload=ti_payload,
            )
            sv += 1
            written_msgs += 1

        if "orchestration_v2_turn_item_counts_insert" not in triggers_present:
            con.execute(
                "INSERT OR REPLACE INTO orchestration_v2_projection_turn_item_counts (thread_id, run_key, item_count) VALUES (?, '', ?)",
                (thread_id, written_msgs),
            )
        if "orchestration_v2_thread_item_counts_count_insert" not in triggers_present:
            con.execute(
                "INSERT OR REPLACE INTO orchestration_v2_projection_thread_item_counts (thread_id, item_count) VALUES (?, ?)",
                (thread_id, written_msgs),
            )

        pt_payload = {
            "id": prov_thread_id,
            "driver": provider,
            "providerInstanceId": provider,
            "providerSessionId": None,
            "appThreadId": thread_id,
            "ownerNodeId": None,
            "nativeThreadRef": {"driver": provider, "nativeId": thread_id, "strength": "weak"},
            "nativeConversationHeadRef": None,
            "status": "idle",
            "firstRunOrdinal": None,
            "lastRunOrdinal": None,
            "handoffIds": [],
            "forkedFrom": None,
            "pendingBackgroundTasks": [],
            "contextUsage": None,
            "nativeMetadata": None,
            "goal": None,
            "createdAt": c_iso,
            "updatedAt": u_iso,
        }
        con.execute(
            """
            INSERT OR REPLACE INTO orchestration_v2_projection_provider_threads (
                provider_thread_id, thread_id, owner_node_id, provider, provider_session_id,
                status, first_run_ordinal, last_run_ordinal, updated_at, payload_json,
                driver, provider_instance_id
            ) VALUES (?, ?, NULL, ?, NULL, 'idle', NULL, NULL, ?, ?, ?, ?)
            """,
            (
                prov_thread_id,
                thread_id,
                provider,
                u_iso,
                json.dumps(pt_payload, ensure_ascii=False, separators=(",", ":")),
                provider,
                provider,
            ),
        )
        _append_t3_event(
            con,
            aggregate_kind="thread",
            stream_id=thread_id,
            stream_version=sv,
            event_type="provider-thread.updated",
            occurred_at=u_iso,
            actor_kind="server",
            payload=pt_payload,
            metadata={"driver": provider, "providerInstanceId": provider},
        )

        con.execute(
            """
            INSERT OR REPLACE INTO provider_session_runtime (
                thread_id, provider_name, adapter_key, runtime_mode, status,
                last_seen_at, resume_cursor_json, runtime_payload_json, provider_instance_id
            ) VALUES (?, ?, ?, 'full-access', 'stopped', ?, ?, ?, ?)
            """,
            (
                thread_id,
                provider,
                provider,
                u_iso,
                json.dumps({"threadId": thread_id}),
                json.dumps({"cwd": ws_norm}, ensure_ascii=False),
                provider,
            ),
        )
        _sync_t3_projection_sequence(con)
        con.commit()
    finally:
        con.close()

    return {
        "skipped": False,
        "thread_id": thread_id,
        "project_id": project_id,
        "messages_synced": written_msgs,
        "updated_at": u_iso,
    }


def sync_conversation_to_t3code(
    cfg: dict[str, Any],
    conv: dict[str, Any],
    messages: list[dict[str, Any]] | None = None,
    target_cwd: str = "",
) -> dict[str, Any]:
    """Natively write any conversation (Antigravity / Codex / DeepSeek / synthetic) into T3 Code."""
    from .adapters import read_conversation_messages

    msgs = messages if messages is not None else read_conversation_messages(cfg, conv["uid"], max_messages=0)
    if not msgs:
        raise ValueError("该对话没有可同步的消息内容")

    src_harness = str(conv.get("harness") or "hub").lower()
    src_nid = str(conv.get("native_id") or uuid.uuid4())
    label_map = {
        "antigravity": "Antigravity",
        "codex": "Codex",
        "deepseek": "DeepSeek",
        "t3code": "T3 Code",
    }
    src_tag = label_map.get(src_harness, src_harness.title())
    raw_title = (conv.get("title") or "同步会话").strip()
    display_title = raw_title if raw_title.startswith(f"[{src_tag}]") else f"[{src_tag}] {raw_title}"

    cwd = normalize_path(target_cwd or conv.get("workspace_path") or str(Path.home()))
    thread_id = f"harness-sync:{src_harness}:{src_nid}"
    provider = "codex" if src_harness == "codex" else ("antigravity" if src_harness == "antigravity" else "codex")
    model = str(conv.get("model") or ("gpt-5" if provider == "codex" else "gemini-4-neon"))

    wres = write_native_t3code_thread(
        cfg,
        thread_id=thread_id,
        title=display_title,
        workspace_root=cwd,
        project_title=str(conv.get("project_label") or Path(cwd).name),
        messages=msgs,
        default_provider=provider,
        model_name=model,
        created_at=str(conv.get("created_at") or conv.get("updated_at") or ""),
        updated_at=str(conv.get("updated_at") or ""),
        skip_if_exists=False,
    )
    warn = "T3 Code 正在运行，若左侧未立即出现新线程，请重启 T3 Code 桌面端即可完整加载。" if is_t3code_running(cfg) else ""
    return {
        "target": "t3code",
        "native_id": thread_id,
        "thread_id": thread_id,
        "uid": f"t3code:{thread_id}",
        "display_name": display_title,
        "messages_synced": int(wres.get("messages_synced") or len(msgs)),
        "updated_at": wres.get("updated_at") or "",
        "warning": warn,
        "note": f"已全量原生写入 T3 Code（{wres.get('messages_synced', len(msgs))} 条消息，含完整事件流与项目绑定）。"
        + (f" {warn}" if warn else ""),
    }


