"""Compatibility facade for modularized extra harnesses (`harness_hub.extra_harnesses_pkg`)."""

from __future__ import annotations

from .extra_harnesses_pkg.common import (
    _parse_ts,
    _ts_to_iso,
    _clean_title,
    _format_tool_trace,
    _extract_claude_text_blocks,
)
from .extra_harnesses_pkg.claude import (
    _iter_claude_session_files,
    _find_claude_session_file,
    load_claude,
    read_claude_messages,
    search_claude_conversations,
    extract_claude_raw_telemetry,
)
from .extra_harnesses_pkg.deepseek import (
    _index_deepseek_zstd_paths,
    _read_dsh_zstd_lines,
    _load_dsh_archived_ids,
    load_deepseek,
    _extract_dsh_content_parts,
    read_deepseek_messages,
    search_deepseek_conversations,
    extract_deepseek_raw_telemetry,
)
from .extra_harnesses_pkg.cordis_mcp import (
    _unquote_yaml_scalar,
    _split_top_level_commas,
    _parse_cordis_blocks,
    parse_dsh_cordis_mcps,
    _format_dsh_mcp_block,
    upsert_dsh_cordis_mcp,
)
from .extra_harnesses_pkg.ops import (
    encode_claude_project_dir,
    _rewrite_claude_jsonl_cwd,
    remap_single_claude_session,
    remap_claude_paths,
    _remap_prefix,
    remap_single_deepseek_session,
    remap_deepseek_paths,
    set_deepseek_project_archived,
    purge_deepseek_project,
    reconcile_deepseek_workspace_sidebar,
)

__all__ = [
    "_parse_ts",
    "_ts_to_iso",
    "_clean_title",
    "_format_tool_trace",
    "_extract_claude_text_blocks",
    "_iter_claude_session_files",
    "_find_claude_session_file",
    "load_claude",
    "read_claude_messages",
    "search_claude_conversations",
    "extract_claude_raw_telemetry",
    "_index_deepseek_zstd_paths",
    "_read_dsh_zstd_lines",
    "_load_dsh_archived_ids",
    "load_deepseek",
    "_extract_dsh_content_parts",
    "read_deepseek_messages",
    "search_deepseek_conversations",
    "extract_deepseek_raw_telemetry",
    "_unquote_yaml_scalar",
    "_split_top_level_commas",
    "_parse_cordis_blocks",
    "parse_dsh_cordis_mcps",
    "_format_dsh_mcp_block",
    "upsert_dsh_cordis_mcp",
    "encode_claude_project_dir",
    "_rewrite_claude_jsonl_cwd",
    "remap_single_claude_session",
    "remap_claude_paths",
    "_remap_prefix",
    "remap_single_deepseek_session",
    "remap_deepseek_paths",
    "set_deepseek_project_archived",
    "purge_deepseek_project",
    "reconcile_deepseek_workspace_sidebar",
]
