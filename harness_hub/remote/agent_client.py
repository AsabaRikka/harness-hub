"""DeskCraft Remote Agent HTTP/Terminal client and remote node connectivity prober."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .discovery import _discover_deskcraft_peers
from .store import (
    _DIRECT_OPENER,
    _update_node_fields,
    get_node_by_id,
    parse_connection_string,
)

def _agent_base_url(host: str, port: int) -> str:
    clean = re.sub(r"^https?://", "", (host or "").strip(), flags=re.I).rstrip("/")
    return f"http://{clean}:{int(port or 3848)}"


def _agent_json(host: str, port: int, token: str, api_path: str, *, method: str = "GET", body: Any = None, timeout: float = 8.0) -> dict[str, Any]:
    url = _agent_base_url(host, port) + api_path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"X-Agent-Token": token or "", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _DIRECT_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        err_raw = e.read().decode("utf-8", errors="ignore")
        try:
            err_msg = json.loads(err_raw).get("error") or err_raw
        except Exception:
            err_msg = err_raw or str(e)
        raise RuntimeError(f"远程节点返回 HTTP {e.code}: {err_msg}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"无法连接到 {host}:{port}（请确认对方电脑开机、Tailscale 连通且 DeskCraft 远程节点已启动）: {e.reason}")
    except TimeoutError:
        raise RuntimeError(f"连接 {host}:{port} 超时（请确认对方电脑已启动远程节点且防火墙放行端口 {port}）")


def _agent_download(host: str, port: int, token: str, remote_path: str, dest_path: Path, timeout: float = 25.0) -> int:
    url = _agent_base_url(host, port) + "/agent/stream?path=" + urllib.parse.quote(remote_path, safe="")
    req = urllib.request.Request(url, headers={"X-Agent-Token": token or ""}, method="GET")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    total = 0
    try:
        with _DIRECT_OPENER.open(req, timeout=timeout) as resp:
            with open(tmp_path, "wb") as f:
                while True:
                    chunk = resp.read(131072)
                    if not chunk:
                        break
                    f.write(chunk)
                    total += len(chunk)
        os.replace(tmp_path, dest_path)
        return total
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass
        raise


def _agent_terminal_run(
    host: str,
    port: int,
    token: str,
    command: str,
    timeout: float = 25.0,
    session_id: str = "harness_hub_probe",
) -> tuple[str, str, int]:
    """Run a PowerShell command via DeskCraft Remote Agent's /agent/terminal/exec NDJSON stream."""
    url = _agent_base_url(host, port) + "/agent/terminal/exec"
    payload = json.dumps({"sessionId": session_id, "command": command}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "X-Agent-Token": token or "",
        },
        method="POST",
    )
    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    exit_code = 0
    with _DIRECT_OPENER.open(req, timeout=timeout) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="ignore").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            etype = ev.get("type")
            if etype == "stdout":
                stdout_parts.append(str(ev.get("data") or ""))
            elif etype == "stderr":
                stderr_parts.append(str(ev.get("data") or ""))
            elif etype == "exit":
                exit_code = int(ev.get("code") or 0)
    return "".join(stdout_parts), "".join(stderr_parts), exit_code


def _infer_remote_home_from_info(info: dict[str, Any]) -> str:
    sys_info = info.get("system") or {}
    for key in ("downloads", "documents", "desktop", "pictures"):
        val = str(sys_info.get(key) or "").strip()
        if not val:
            continue
        m = re.match(r"^([A-Za-z]:\\Users\\[^\\]+)", val, flags=re.I)
        if m:
            return m.group(1)
    # Linux / macOS fallback
    for key in ("downloads", "documents", "desktop"):
        val = str(sys_info.get(key) or "").strip()
        if val.startswith("/"):
            return str(Path(val).parent)
    return ""


# ---------------------------------------------------------------------------
# Node Config Builder (Points adapters/scanners at mirrored profile dir)
# ---------------------------------------------------------------------------


def probe_node(payload_or_id: dict[str, Any] | str) -> dict[str, Any]:
    """Test connectivity and detect Harness environments on a remote node (saved or unsaved draft)."""
    node_id = ""
    if isinstance(payload_or_id, str):
        node = get_node_by_id(payload_or_id)
        if not node:
            raise ValueError("未找到该远程节点")
        node_id = payload_or_id
    else:
        node_id = str(payload_or_id.get("id") or "").strip()
        saved = get_node_by_id(node_id) if node_id else None
        raw_conn = str(payload_or_id.get("connection_string") or "").strip()
        parsed = parse_connection_string(raw_conn) if raw_conn else {}
        node = {
            **(saved or {}),
            **{k: v for k, v in payload_or_id.items() if v not in ("", None)},
            **{k: v for k, v in parsed.items() if v not in ("", None) and not payload_or_id.get(k)},
        }
        if not node.get("token") and node.get("host"):
            for dc in _discover_deskcraft_peers():
                if dc["host"].lower() == str(node["host"]).lower() and dc.get("token"):
                    node["token"] = dc["token"]
                    break

    mode = str(node.get("mode") or "remote_agent")

    if mode == "mounted_dir":
        mp = str(node.get("mount_path") or "").strip()
        if not mp:
            raise ValueError("请先填写已挂载的远程用户目录路径")
        exists = os.path.isdir(mp)
        harnesses: list[str] = []
        if exists:
            if os.path.exists(os.path.join(mp, ".gemini", "antigravity", "conversation_summaries.db")) or os.path.isdir(os.path.join(mp, ".gemini")):
                harnesses.append("antigravity")
            if os.path.exists(os.path.join(mp, ".codex", "state_5.sqlite")) or os.path.isdir(os.path.join(mp, ".codex")):
                harnesses.append("codex")
            if os.path.isdir(os.path.join(mp, ".dsh")):
                harnesses.append("deepseek")
            if os.path.exists(os.path.join(mp, ".t3", "userdata", "statev2.sqlite")) or os.path.isdir(os.path.join(mp, ".t3")):
                harnesses.append("t3code")
        res = {
            "ok": exists,
            "online": exists,
            "mode": mode,
            "remote_home": mp,
            "harnesses_detected": harnesses,
            "error": "" if exists else f"挂载目录不可访问: {mp}",
        }
        if node_id:
            _update_node_fields(node_id, {"online": exists, "harnesses_detected": harnesses, "last_error": res["error"]})
        return res

    if mode == "harness_console":
        host = str(node.get("host") or "").strip()
        port = int(node.get("port") or 8788)
        url = f"http://{re.sub(r'^https?://', '', host, flags=re.I).rstrip('/')}:{port}/api/health"
        try:
            with _DIRECT_OPENER.open(urllib.request.Request(url), timeout=5.0) as r:
                data = json.loads(r.read().decode("utf-8", errors="ignore"))
            stats = data.get("stats") or {}
            harnesses = [k for k, v in (stats.get("by_harness") or {}).items() if v]
            ver = str(data.get("agent_version") or "")
            su_ok = bool(data.get("self_update_supported", False))
            is_git = bool(data.get("is_git_repo", False))
            if node_id:
                _update_node_fields(
                    node_id,
                    {
                        "online": True,
                        "stats": stats,
                        "harnesses_detected": harnesses,
                        "agent_version": ver,
                        "self_update_supported": su_ok,
                        "is_git_repo": is_git,
                        "last_error": "",
                    },
                )
            return {
                "ok": True,
                "online": True,
                "mode": mode,
                "stats": stats,
                "harnesses_detected": harnesses,
                "agent_version": ver,
                "self_update_supported": su_ok,
                "is_git_repo": is_git,
            }
        except Exception as e:
            err = f"无法连接远程 Harness 控制台 {host}:{port}: {e}"
            if node_id:
                _update_node_fields(node_id, {"online": False, "last_error": err})
            return {"ok": False, "online": False, "mode": mode, "error": err}

    # Default: remote_agent (DeskCraft Remote Agent on port 3848)
    host = str(node.get("host") or "").strip()
    port = int(node.get("port") or 3848)
    token = str(node.get("token") or "").strip()
    if not host:
        raise ValueError("请填写远程主机 IP 或地址")

    try:
        info = _agent_json(host, port, token, "/agent/info", timeout=5.0)
    except Exception as e:
        err = str(e)
        if node_id:
            _update_node_fields(node_id, {"online": False, "last_error": err})
        return {"ok": False, "online": False, "mode": mode, "error": err}

    remote_home = str(node.get("remote_home") or "").strip() or _infer_remote_home_from_info(info)
    allow_terminal = bool(info.get("allowTerminal", False))
    harnesses: list[str] = []

    if allow_terminal:
        ps = (
            "$h = $env:USERPROFILE; "
            "$ad = $env:APPDATA; "
            "$out = @{ "
            "  home = $h; appdata = $ad; "
            "  antigravity = (Test-Path (Join-Path $h '.gemini\\antigravity\\conversation_summaries.db')) -or (Test-Path (Join-Path $h '.gemini')); "
            "  codex = (Test-Path (Join-Path $h '.codex\\state_5.sqlite')) -or (Test-Path (Join-Path $h '.codex')); "
            "  deepseek = (Test-Path (Join-Path $h '.dsh')); "
            "  t3code = (Test-Path (Join-Path $h '.t3\\userdata\\statev2.sqlite')) -or (Test-Path (Join-Path $h '.t3')) "
            "}; "
            "$out | ConvertTo-Json -Compress"
        )
        try:
            out_txt, _, _ = _agent_terminal_run(host, port, token, ps, timeout=8.0)
            m = re.search(r"\{.*\}", out_txt, flags=re.S)
            if m:
                det = json.loads(m.group(0))
                if det.get("home"):
                    remote_home = str(det["home"])
                for hk in ("antigravity", "codex", "deepseek", "t3code"):
                    if det.get(hk):
                        harnesses.append(hk)
        except Exception:
            pass
    elif remote_home:
        # Pure HTTP browse check (no terminal needed)
        for hk, subpath in (
            ("antigravity", ".gemini\\antigravity"),
            ("codex", ".codex"),
            ("deepseek", ".dsh"),
            ("t3code", ".t3\\userdata"),
        ):
            try:
                target = f"{remote_home}\\{subpath}"
                _agent_json(host, port, token, "/agent/browse?path=" + urllib.parse.quote(target, safe=""), timeout=4.0)
                harnesses.append(hk)
            except Exception:
                pass

    patch = {
        "online": True,
        "hostname": str(info.get("hostname") or info.get("nodeName") or ""),
        "platform": str(info.get("platform") or ""),
        "allow_terminal": allow_terminal,
        "allow_write": bool(info.get("allowWrite", False)),
        "remote_home": remote_home,
        "harnesses_detected": harnesses,
        "last_error": "",
    }
    if node_id:
        _update_node_fields(node_id, patch)
    return {
        "ok": True,
        "mode": mode,
        "node_name": str(info.get("nodeName") or info.get("hostname") or ""),
        "drives": (info.get("system") or {}).get("drives") or [],
        **patch,
    }


# ---------------------------------------------------------------------------
# One-Click Remote Harness Retrieval (Sync & Build Unified Index)
# ---------------------------------------------------------------------------

