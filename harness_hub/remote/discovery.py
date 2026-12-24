"""Network peer auto-discovery (DeskCraft Remote Agent + Tailscale) and node CRUD."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from ..config import HUB_ROOT, load_config
from .store import (
    _DIRECT_OPENER,
    _NODE_LOCK,
    _load_nodes_store,
    _mask_token,
    _now_iso,
    _public_node,
    _save_nodes_store,
    _slug_node_id,
    get_node_dir,
    parse_connection_string,
)

def _get_tailscale_info() -> tuple[str, list[dict[str, Any]]]:
    """Return (local_tailscale_ip, peers_list) via `tailscale status --json`."""
    local_ip = ""
    peers: list[dict[str, Any]] = []
    try:
        kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 3.5}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(["tailscale", "status", "--json"], **kwargs)
        if proc.returncode != 0 or not proc.stdout:
            return local_ip, peers
        data = json.loads(proc.stdout)
        self_info = data.get("Self") or {}
        self_ips = self_info.get("TailscaleIPs") or []
        if self_ips:
            local_ip = str(self_ips[0])
        for p in (data.get("Peer") or {}).values():
            if not isinstance(p, dict):
                continue
            ips = p.get("TailscaleIPs") or []
            ip = str(ips[0]) if ips else ""
            if not ip:
                continue
            os_name = str(p.get("OS") or "").lower()
            if os_name in ("ios", "android"):
                continue
            peers.append(
                {
                    "name": str(p.get("HostName") or ip),
                    "host": ip,
                    "os": str(p.get("OS") or ""),
                    "online": bool(p.get("Online", False)),
                    "active": bool(p.get("Active", False)),
                    "source": "tailscale",
                }
            )
    except Exception:
        pass
    return local_ip, peers


def _discover_deskcraft_peers() -> list[dict[str, Any]]:
    """Auto-discover already paired DeskCraft remote-agent peers from sibling project 63 / local 3848 agent."""
    found: dict[str, dict[str, Any]] = {}

    def _add(entry: dict[str, Any], source: str) -> None:
        host = str(entry.get("host") or "").strip()
        if not host:
            return
        port = int(entry.get("port") or 3848)
        key = f"{host.lower()}:{port}"
        cur = found.get(key) or {}
        found[key] = {
            "name": str(entry.get("name") or cur.get("name") or host),
            "host": host,
            "port": port,
            "token": str(entry.get("token") or cur.get("token") or ""),
            "install_dir": str(entry.get("installDir") or cur.get("install_dir") or ""),
            "mode": "remote_agent",
            "source": source,
        }

    # 1. Local running DeskCraft Remote Agent (http://127.0.0.1:3848/panel-api/status)
    try:
        req = urllib.request.Request("http://127.0.0.1:3848/panel-api/status", method="GET")
        with _DIRECT_OPENER.open(req, timeout=1.2) as r:
            st = json.loads(r.read().decode("utf-8", errors="ignore"))
            cfg = st.get("config") or {}
            for p in cfg.get("peers") or []:
                if isinstance(p, dict):
                    _add(p, "deskcraft_agent")
    except Exception:
        pass

    # 2. Scan sibling project folders for remote-agent/agent-config.json & .deskcraft-data/state.json
    candidate_bases: list[Path] = []
    parent_root = HUB_ROOT.parent
    if parent_root.is_dir():
        candidate_bases.append(parent_root / "project 63")
        try:
            for d in parent_root.iterdir():
                if d.is_dir() and (d / "remote-agent" / "agent-config.json").is_file():
                    candidate_bases.append(d)
        except Exception:
            pass
    try:
        cfg = load_config()
        for r in cfg.get("workspace_roots") or []:
            rp = Path(r)
            if rp.is_dir():
                for d in rp.iterdir():
                    if d.is_dir() and (d / "remote-agent" / "agent-config.json").is_file():
                        candidate_bases.append(d)
    except Exception:
        pass

    seen_bases: set[str] = set()
    for base in candidate_bases:
        bkey = str(base).lower()
        if bkey in seen_bases or not base.is_dir():
            continue
        seen_bases.add(bkey)
        acfg = base / "remote-agent" / "agent-config.json"
        if acfg.is_file():
            try:
                data = json.loads(acfg.read_text(encoding="utf-8"))
                for p in data.get("peers") or []:
                    if isinstance(p, dict):
                        _add(p, "deskcraft_config")
            except Exception:
                pass
        dstate = base / ".deskcraft-data" / "state.json"
        if dstate.is_file():
            try:
                data = json.loads(dstate.read_text(encoding="utf-8"))
                for p in data.get("remoteHosts") or []:
                    if isinstance(p, dict):
                        _add(p, "deskcraft_state")
            except Exception:
                pass

    return list(found.values())


def discover_network_candidates() -> dict[str, Any]:
    """Return local Tailscale IP + merged candidates from DeskCraft Remote Agent & Tailscale."""
    local_ip, ts_peers = _get_tailscale_info()
    dc_peers = _discover_deskcraft_peers()

    existing_hosts: set[str] = set()
    with _NODE_LOCK:
        for n in _load_nodes_store().get("nodes", []):
            h = str(n.get("host") or "").strip().lower()
            if h:
                existing_hosts.add(h)

    ts_by_ip = {p["host"].lower(): p for p in ts_peers}
    merged: list[dict[str, Any]] = []
    seen_ips: set[str] = set()

    for dc in dc_peers:
        ip_low = dc["host"].lower()
        seen_ips.add(ip_low)
        ts = ts_by_ip.get(ip_low)
        merged.append(
            {
                "name": dc["name"],
                "host": dc["host"],
                "port": dc["port"],
                "mode": "remote_agent",
                "has_token": bool(dc.get("token")),
                "token": dc.get("token", ""),
                "token_masked": _mask_token(dc.get("token", "")),
                "source": "deskcraft",
                "source_label": "DeskCraft 已配对节点",
                "os": (ts or {}).get("os", "windows"),
                "tailscale_online": bool((ts or {}).get("online", False)),
                "tailscale_active": bool((ts or {}).get("active", False)),
                "already_added": ip_low in existing_hosts,
            }
        )

    for ts in ts_peers:
        ip_low = ts["host"].lower()
        if ip_low in seen_ips:
            continue
        merged.append(
            {
                "name": ts["name"],
                "host": ts["host"],
                "port": 8788,
                "mode": "harness_console",
                "has_token": False,
                "token": "",
                "token_masked": "",
                "source": "tailscale",
                "source_label": "Tailscale 组网设备",
                "os": ts.get("os", ""),
                "tailscale_online": bool(ts.get("online", False)),
                "tailscale_active": bool(ts.get("active", False)),
                "already_added": ip_low in existing_hosts,
            }
        )

    return {
        "local_hostname": socket.gethostname(),
        "local_tailscale_ip": local_ip,
        "candidates": merged,
    }


def list_nodes(local_stats: dict[str, Any] | None = None) -> dict[str, Any]:
    from ..api.agent_bootstrap import get_agent_build_id, is_dev_git_checkout
    from ..cloud_vault import get_cloud_vault_dir

    disc = discover_network_candidates()
    with _NODE_LOCK:
        store = _load_nodes_store()
        nodes = [_public_node(n) for n in store.get("nodes", [])]
    return {
        "local": {
            "id": "local",
            "name": "服务器" if get_cloud_vault_dir() else "本机",
            "hostname": disc["local_hostname"],
            "host": disc["local_tailscale_ip"] or "127.0.0.1",
            "mode": "local",
            "online": True,
            "agent_version": get_agent_build_id(),
            "is_git_repo": is_dev_git_checkout(),
            "stats": local_stats or {},
        },
        "nodes": nodes,
        "discovered": [
            {k: v for k, v in c.items() if k != "token"}
            for c in disc["candidates"]
        ],
    }


def upsert_node(payload: dict[str, Any]) -> dict[str, Any]:
    """Create or update a remote node config. Supports DeskCraft connection string auto-parse & token reuse."""
    raw_conn = str(payload.get("connection_string") or "").strip()
    parsed = parse_connection_string(raw_conn) if raw_conn else {}

    mode = str(payload.get("mode") or "remote_agent").strip()
    if mode not in ("remote_agent", "mounted_dir", "harness_console"):
        mode = "remote_agent"

    host = str(payload.get("host") or parsed.get("host") or "").strip()
    host = re.sub(r"^https?://", "", host, flags=re.I).rstrip("/")
    default_port = 8788 if mode == "harness_console" else 3848
    port = int(payload.get("port") or parsed.get("port") or default_port)
    token = str(payload.get("token") or parsed.get("token") or "").strip()
    mount_path = str(payload.get("mount_path") or "").strip()
    remote_home = str(payload.get("remote_home") or "").strip()
    name = str(payload.get("name") or parsed.get("name") or host or Path(mount_path).name or "远程电脑").strip()

    if mode in ("remote_agent", "harness_console") and not host:
        raise ValueError("请填写远程主机 IP 或地址（如 100.102.198.8）")
    if mode == "mounted_dir" and not mount_path:
        raise ValueError("请填写已挂载的远程用户目录路径（如 Y:\\C\\Users\\shin）")

    # Auto-fill token from DeskCraft config if user imported a discovered peer without pasting token
    if mode == "remote_agent" and not token:
        for dc in _discover_deskcraft_peers():
            if dc["host"].lower() == host.lower() and dc.get("token"):
                token = dc["token"]
                break

    with _NODE_LOCK:
        store = _load_nodes_store()
        nodes: list[dict[str, Any]] = store.get("nodes", [])
        if payload.get("replace_host_modes") and host:
            nodes = [
                n
                for n in nodes
                if not (str(n.get("host") or "").lower() == host.lower() and n.get("mode") != mode)
            ]
        node_id = str(payload.get("id") or "").strip()
        existing = None
        if node_id:
            for n in nodes:
                if n.get("id") == node_id:
                    existing = n
                    break
        elif host:
            for n in nodes:
                if str(n.get("host") or "").lower() == host.lower() and int(n.get("port") or 0) == port and n.get("mode") == mode:
                    existing = n
                    node_id = str(n.get("id"))
                    break

        if existing:
            existing["name"] = name
            existing["mode"] = mode
            existing["host"] = host
            existing["port"] = port
            if token:
                existing["token"] = token
            existing["mount_path"] = mount_path
            if remote_home:
                existing["remote_home"] = remote_home
            existing["updated_at"] = _now_iso()
            saved = dict(existing)
        else:
            node_id = _slug_node_id(name, host, mount_path)
            saved = {
                "id": node_id,
                "name": name,
                "mode": mode,
                "host": host,
                "port": port,
                "token": token,
                "mount_path": mount_path,
                "remote_home": remote_home,
                "hostname": "",
                "platform": "",
                "online": False,
                "allow_terminal": False,
                "allow_write": False,
                "harnesses_detected": [],
                "stats": {},
                "last_synced_at": "",
                "last_error": "",
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
            }
            nodes.append(saved)

        store["nodes"] = nodes
        _save_nodes_store(store)
        return _public_node(saved)


def delete_node(node_id: str, purge_cache: bool = True) -> dict[str, Any]:
    with _NODE_LOCK:
        store = _load_nodes_store()
        before = len(store.get("nodes", []))
        removed = None
        kept = []
        for n in store.get("nodes", []):
            if n.get("id") == node_id:
                removed = n
            else:
                kept.append(n)
        if len(kept) == before:
            raise ValueError("未找到该远程节点")
        store["nodes"] = kept
        _save_nodes_store(store)

    if purge_cache:
        ndir = get_node_dir(node_id)
        if ndir.is_dir():
            shutil.rmtree(ndir, ignore_errors=True)
    return _public_node(removed) if removed else {"id": node_id}


