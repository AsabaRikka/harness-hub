"""Remote node configuration store, connection string parser, and node profile path helpers."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from ..config import DATA_DIR
from ..paths import normalize_path

REMOTE_NODES_FILE = DATA_DIR / "remote_nodes.json"
REMOTE_NODES_DIR = DATA_DIR / "remote_nodes"
_NODE_LOCK = threading.RLock()
# Always bypass Windows system proxy (e.g. Clash/V2Ray) when talking to LAN / Tailscale / loopback peers!
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def _now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _slug_node_id(name: str, host: str, mount_path: str = "") -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (name or host or "node").lower()).strip("_")[:20] or "node"
    h = hashlib.sha1(f"{host}|{mount_path}|{time.time()}".encode("utf-8", errors="ignore")).hexdigest()[:6]
    return f"node_{base}_{h}"


def parse_connection_string(raw: str) -> dict[str, Any]:
    """Parse DeskCraft Remote Agent connection strings like `RIKKA@100.102.198.8:3848|TOKEN`."""
    s = (raw or "").strip()
    if not s:
        return {}
    token = ""
    if "|" in s:
        s, token = s.split("|", 1)
        s = s.strip()
        token = token.strip()
    elif "#" in s:
        s, token = s.split("#", 1)
        s = s.strip()
        token = token.strip()

    s = re.sub(r"^https?://", "", s, flags=re.I).rstrip("/")
    name = ""
    if "@" in s:
        name, s = s.split("@", 1)
        name = name.strip()
        s = s.strip()

    host = s
    port = 3848
    if ":" in s:
        h_part, p_part = s.rsplit(":", 1)
        if p_part.isdigit():
            host = h_part.strip()
            port = int(p_part)

    out: dict[str, Any] = {"host": host, "port": port}
    if name:
        out["name"] = name
    if token:
        out["token"] = token
    return out


def _mask_token(tok: str) -> str:
    if not tok:
        return ""
    if len(tok) <= 8:
        return "••••"
    return f"{tok[:4]}••••{tok[-4:]}"


def _load_nodes_store() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not REMOTE_NODES_FILE.exists():
        return {"version": 1, "nodes": []}
    try:
        with open(REMOTE_NODES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data.get("nodes"), list):
            data["nodes"] = []
        return data
    except Exception:
        return {"version": 1, "nodes": []}


def _save_nodes_store(store: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(REMOTE_NODES_FILE, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=2)


def get_node_dir(node_id: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9_\-]", "_", node_id)
    return REMOTE_NODES_DIR / safe


def get_node_profile_dir(node_id: str) -> Path:
    return get_node_dir(node_id) / "profile"


def get_node_by_id(node_id: str) -> dict[str, Any] | None:
    if not node_id or node_id == "local":
        return None
    with _NODE_LOCK:
        store = _load_nodes_store()
        for n in store.get("nodes", []):
            if n.get("id") == node_id:
                return dict(n)
    return None


def _public_node(node: dict[str, Any]) -> dict[str, Any]:
    out = dict(node)
    tok = str(out.get("token") or "")
    out["has_token"] = bool(tok)
    out["token_masked"] = _mask_token(tok)
    out.pop("token", None)
    return out



def _update_node_fields(node_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    with _NODE_LOCK:
        store = _load_nodes_store()
        for n in store.get("nodes", []):
            if n.get("id") == node_id:
                n.update(patch)
                n["updated_at"] = _now_iso()
                _save_nodes_store(store)
                return dict(n)
    return None


# ---------------------------------------------------------------------------
# DeskCraft Remote Agent HTTP Client
# ---------------------------------------------------------------------------


def build_node_hub_config(node_id: str, node: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a Harness Hub config dict targeting a remote node's cached profile directory."""
    prof = get_node_profile_dir(node_id)
    ag_dir = prof / ".gemini" / "antigravity"
    codex_dir = prof / ".codex"
    dsh_dir = prof / ".dsh"
    t3_dir = prof / ".t3"
    return {
        "version": 1,
        "node_id": node_id,
        "node_name": (node or {}).get("name", node_id),
        "remote_home": (node or {}).get("remote_home", ""),
        "workspace_roots": [],
        "harnesses": {
            "antigravity": {
                "enabled": True,
                "data_dir": normalize_path(str(ag_dir)),
                "summaries_db": normalize_path(str(ag_dir / "conversation_summaries.db")),
                "brain_dir": normalize_path(str(ag_dir / "brain")),
                "skills_dir": "",
            },
            "codex": {
                "enabled": True,
                "data_dir": normalize_path(str(codex_dir)),
                "state_db": normalize_path(str(codex_dir / "state_5.sqlite")),
                "sessions_dir": normalize_path(str(codex_dir / "sessions")),
                "skills_dir": "",
            },
            "deepseek": {
                "enabled": True,
                "data_dir": normalize_path(str(dsh_dir)),
                "sessions_dir": normalize_path(str(dsh_dir / "sessions")),
                "skills_dir": "",
                "cordis_patch": "",
            },
            "t3code": {
                "enabled": True,
                "data_dir": normalize_path(str(t3_dir)),
                "state_db": normalize_path(str(t3_dir / "userdata" / "statev2.sqlite")),
                "attachments_dir": normalize_path(str(t3_dir / "userdata" / "attachments")),
                "skills_dir": "",
            },
        },
        "backup": {},
    }


def load_node_cached_index(node_id: str) -> dict[str, Any] | None:
    cache_file = get_node_dir(node_id) / "index_cache.json"
    if not cache_file.is_file():
        return None
    try:
        return json.loads(cache_file.read_text(encoding="utf-8"))
    except Exception:
        return None


def _empty_index() -> dict[str, Any]:
    return {
        "stats": {
            "total_projects": 0,
            "named_projects": 0,
            "multi_harness_projects": 0,
            "total_conversations": 0,
            "by_harness": {"antigravity": 0, "codex": 0, "deepseek": 0, "t3code": 0},
            "unassigned_conversations": 0,
            "scanned_at": "",
        },
        "categories": ["文案与脚本", "视频与AE/剪映", "AI工具与开发", "图像与ComfyUI", "自动化与爬虫", "配置与研究", "临时/归档", "未分类"],
        "projects": [],
        "conversations": [],
    }


# ---------------------------------------------------------------------------
# Probe Node Connectivity & Environment
# ---------------------------------------------------------------------------

