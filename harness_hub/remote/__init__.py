"""Multi-machine / Remote Harness Node package."""

from .agent_client import probe_node
from .discovery import delete_node, discover_network_candidates, list_nodes, upsert_node
from .store import (
    REMOTE_NODES_DIR,
    REMOTE_NODES_FILE,
    _empty_index,
    build_node_hub_config,
    get_node_by_id,
    get_node_dir,
    get_node_profile_dir,
    load_node_cached_index,
    parse_connection_string,
)
from .sync_engine import hydrate_remote_conversation, scan_remote_node

__all__ = [
    'REMOTE_NODES_DIR',
    'REMOTE_NODES_FILE',
    '_empty_index',
    'build_node_hub_config',
    'delete_node',
    'discover_network_candidates',
    'get_node_by_id',
    'get_node_dir',
    'get_node_profile_dir',
    'hydrate_remote_conversation',
    'list_nodes',
    'load_node_cached_index',
    'parse_connection_string',
    'probe_node',
    'scan_remote_node',
    'upsert_node',
]
