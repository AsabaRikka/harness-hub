"""Compatibility facade for the modularized T3 Code adapter (`harness_hub.t3code`)."""

from __future__ import annotations

from .t3code.common import (
    resolve_t3code_paths,
    _connect_ro,
    _now_utc_iso_ms,
    _parse_iso_to_ts,
    _ts_to_iso,
    _ts_to_utc_iso_ms,
    _clean_title,
    is_t3code_running,
)
from .t3code.reader import (
    init_t3code_state_db_if_needed,
    _load_runtime_cwds,
    load_t3code,
    read_t3code_messages,
    search_t3code_conversations,
)
from .t3code.writer import (
    _sync_t3_projection_sequence,
    _append_t3_event,
    _ensure_t3_project,
    write_native_t3code_thread,
    sync_conversation_to_t3code,
)
from .t3code.ops import (
    rename_t3code_project,
    rename_t3code_thread,
    move_t3code_thread_workspace,
    set_t3code_thread_lifecycle,
    set_t3code_project_archived,
    purge_t3code_project,
    _replace_prefix,
    preview_remap_t3code_paths,
    remap_t3code_paths,
)
from .t3code.bundle import (
    export_t3code_project_bundle,
    restore_t3code_project_bundle,
)
from .t3code.telemetry import (
    extract_t3code_batch_telemetry,
    extract_t3code_raw_telemetry,
)

__all__ = [
    "resolve_t3code_paths",
    "_connect_ro",
    "_now_utc_iso_ms",
    "_parse_iso_to_ts",
    "_ts_to_iso",
    "_ts_to_utc_iso_ms",
    "_clean_title",
    "is_t3code_running",
    "init_t3code_state_db_if_needed",
    "_load_runtime_cwds",
    "load_t3code",
    "read_t3code_messages",
    "search_t3code_conversations",
    "_sync_t3_projection_sequence",
    "_append_t3_event",
    "_ensure_t3_project",
    "write_native_t3code_thread",
    "sync_conversation_to_t3code",
    "rename_t3code_project",
    "rename_t3code_thread",
    "move_t3code_thread_workspace",
    "set_t3code_thread_lifecycle",
    "set_t3code_project_archived",
    "purge_t3code_project",
    "_replace_prefix",
    "preview_remap_t3code_paths",
    "remap_t3code_paths",
    "export_t3code_project_bundle",
    "restore_t3code_project_bundle",
    "extract_t3code_batch_telemetry",
    "extract_t3code_raw_telemetry",
]
