"""Backward-compatible facade re-exporting harness_hub.remote."""

from .remote import (
    REMOTE_NODES_DIR,
    REMOTE_NODES_FILE,
    _empty_index,
    build_node_hub_config,
    delete_node,
    discover_network_candidates,
    get_node_by_id,
    get_node_dir,
    get_node_profile_dir,
    hydrate_remote_conversation,
    list_nodes,
    load_node_cached_index,
    parse_connection_string,
    probe_node,
    scan_remote_node,
    upsert_node,
)
