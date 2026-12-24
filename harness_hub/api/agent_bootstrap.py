"""1-line remote PC agent bootstrapper (`/api/agent/bundle.tar.gz`, `install.ps1`, `install.sh`).

Lets any Windows / macOS / Linux PC on the user's Tailscale network install
a headless Harness Hub node agent (`~/.harness-node/app`) in a single command,
pre-configure its SFTP Cloud Sync target, open port 8788, and auto-register
itself back into the Cloud Console as a `harness_console (8788)` node.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from ..cloud_sync import load_cloud_config
from ..cloud_vault import get_cloud_vault_dir
from ..config import HUB_ROOT
from ..remote.discovery import _get_tailscale_info
from ..remote.store import _load_nodes_store
from .state import HubState

_BUNDLE_LOCK = threading.Lock()
_BUNDLE_CACHE: tuple[float, bytes] | None = None
_BUILD_ID_CACHE: str | None = None


def get_agent_build_id() -> str:
    """Return a deterministic 10-char SHA-1 fingerprint of hub.py + harness_hub source."""
    global _BUILD_ID_CACHE
    if _BUILD_ID_CACHE is not None:
        return _BUILD_ID_CACHE
    h = hashlib.sha1()
    files: list[Path] = []
    hub_py = HUB_ROOT / "hub.py"
    if hub_py.is_file():
        files.append(hub_py)
    pkg_dir = HUB_ROOT / "harness_hub"
    if pkg_dir.is_dir():
        for p in sorted(pkg_dir.rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            files.append(p)
    for p in files:
        try:
            rel = p.relative_to(HUB_ROOT).as_posix().encode("utf-8")
            h.update(rel)
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\0")
        except OSError:
            continue
    _BUILD_ID_CACHE = h.hexdigest()[:10]
    return _BUILD_ID_CACHE


def is_dev_git_checkout() -> bool:
    """True when running from a developer Git working tree rather than ~/.harness-node/app."""
    return (HUB_ROOT / ".git").exists()


def _build_agent_tar_gz() -> bytes:
    global _BUNDLE_CACHE
    now = time.time()
    with _BUNDLE_LOCK:
        if _BUNDLE_CACHE is not None and (now - _BUNDLE_CACHE[0]) < 30.0:
            return _BUNDLE_CACHE[1]

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            hub_py = HUB_ROOT / "hub.py"
            if hub_py.is_file():
                tf.add(str(hub_py), arcname="hub.py")
            pkg_dir = HUB_ROOT / "harness_hub"
            for p in sorted(pkg_dir.rglob("*")):
                if not p.is_file():
                    continue
                if "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
                    continue
                rel = p.relative_to(HUB_ROOT).as_posix()
                tf.add(str(p), arcname=rel)
        data = buf.getvalue()
        _BUNDLE_CACHE = (now, data)
        return data


def _detect_server_tailscale_ip() -> str:
    try:
        proc = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=2.5)
        if proc.returncode == 0:
            for ln in (proc.stdout or "").splitlines():
                ip = ln.strip()
                if ip.startswith("100."):
                    return ip
    except Exception:
        pass
    return ""


def _resolve_base_and_ssh_b64(handler: Any) -> tuple[str, str]:
    host_hdr = (handler.headers.get("Host") or "").strip()
    ts_ip = _detect_server_tailscale_ip()
    if not host_hdr:
        host_hdr = f"{ts_ip or '100.88.53.47'}:8788"
    scheme = "https" if (handler.headers.get("X-Forwarded-Proto") or "").lower() == "https" else "http"
    cloud_url = f"{scheme}://{host_hdr}"

    cs = load_cloud_config()
    ssh_host = str(cs.get("host") or "").strip()
    if not ssh_host or ssh_host in ("127.0.0.1", "localhost", "::1"):
        ssh_host = ts_ip or host_hdr.split(":", 1)[0]
    ssh_payload = {
        "host": ssh_host,
        "port": int(cs.get("port") or 22),
        "username": str(cs.get("username") or "root"),
        "auth_mode": str(cs.get("auth_mode") or "password"),
        "key_path": "",
        "password": str(cs.get("password") or ""),
        "remote_dir": str(cs.get("remote_dir") or "/root/harness_cloud_sync"),
        "last_connected_at": "",
        "last_push_at": "",
        "last_pull_at": "",
    }
    b64 = base64.b64encode(json.dumps(ssh_payload, ensure_ascii=False, indent=2).encode("utf-8")).decode("ascii")
    return cloud_url, b64


def _render_install_ps1(cloud_url: str, ssh_cfg_b64: str) -> str:
    py_worker = f"""
import base64, io, json, os, pathlib, shutil, subprocess, sys, tarfile, urllib.request

cloud_url = {json.dumps(cloud_url)}
ssh_b64 = {json.dumps(ssh_cfg_b64)}
base_dir = pathlib.Path.home() / ".harness-node"
app_dir = base_dir / "app"
data_dir = app_dir / "data"
base_dir.mkdir(parents=True, exist_ok=True)
app_dir.mkdir(parents=True, exist_ok=True)
data_dir.mkdir(parents=True, exist_ok=True)

opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
print("[1/4] Downloading lightweight Harness Node bundle...")
raw = opener.open(cloud_url + "/api/agent/bundle.tar.gz", timeout=30).read()
for sub in ("harness_hub",):
    p = app_dir / sub
    if p.exists():
        shutil.rmtree(p, ignore_errors=True)
with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
    tf.extractall(app_dir)

cs_file = data_dir / "cloud_sync.json"
cs_file.write_bytes(base64.b64decode(ssh_b64))
print("[2/4] Extracted agent to", app_dir)

try:
    import paramiko  # noqa: F401
except Exception:
    print("[2/4] Installing paramiko for SFTP sync...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "paramiko"], check=False)
"""
    py_worker_b64 = base64.b64encode(py_worker.encode("utf-8")).decode("ascii")

    py_register = f"""
import json, os, socket, subprocess, sys, time, urllib.request

cloud_url = {json.dumps(cloud_url)}
opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))

ready = False
for _ in range(30):
    try:
        if opener.open("http://127.0.0.1:8788/api/health", timeout=2).status == 200:
            ready = True
            break
    except Exception:
        time.sleep(0.4)

if not ready:
    print("ERROR: Local node agent failed to listen on port 8788", file=sys.stderr)
    sys.exit(1)

ts_ip = ""
try:
    out = subprocess.check_output(["tailscale", "ip", "-4"], text=True, timeout=4)
    for ln in out.splitlines():
        if ln.strip().startswith("100."):
            ts_ip = ln.strip()
            break
except Exception:
    pass

if not ts_ip:
    try:
        ps_out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {{ $_.IPAddress -like '100.*' }} | Select-Object -First 1 -ExpandProperty IPAddress)"],
            text=True, timeout=4,
        ).strip()
        if ps_out.startswith("100."):
            ts_ip = ps_out
    except Exception:
        pass

if not ts_ip:
    ts_ip = os.environ.get("HARNESS_NODE_IP", "").strip()

if not ts_ip:
    print("WARN: Could not detect 100.x Tailscale IP. Please make sure Tailscale is signed in!", file=sys.stderr)
    sys.exit(1)

cname = os.environ.get("COMPUTERNAME") or socket.gethostname()
payload = {{
    "name": cname,
    "mode": "harness_console",
    "host": ts_ip,
    "port": 8788,
    "replace_host_modes": True,
}}
req = urllib.request.Request(
    cloud_url + "/api/nodes",
    data=json.dumps(payload).encode("utf-8"),
    headers={{"Content-Type": "application/json"}},
    method="POST",
)
res = json.loads(opener.open(req, timeout=12).read().decode("utf-8"))
node_id = (res.get("node") or {{}}).get("id", "")
print("[4/4] Registered node:", cname, f"({{ts_ip}}:8788) -> id={{node_id}}")
if node_id:
    try:
        sreq = urllib.request.Request(
            cloud_url + "/api/nodes/scan",
            data=json.dumps({{"id": node_id}}).encode("utf-8"),
            headers={{"Content-Type": "application/json"}},
            method="POST",
        )
        opener.open(sreq, timeout=25).read()
        print("[4/4] Cloud Console initial node check completed!")
    except Exception as ex:
        print("WARN: Initial scan note:", ex)
"""
    py_reg_b64 = base64.b64encode(py_register.encode("utf-8")).decode("ascii")

    ps_tpl = r'''$ErrorActionPreference = 'Stop'
$pyExe = $null
if (Get-Command python -ErrorAction SilentlyContinue) { $pyExe = 'python' } elseif (Get-Command py -ErrorAction SilentlyContinue) { $pyExe = 'py' }
if (-not $pyExe) {
  Write-Host '[ERROR] 未检测到 Python，请先运行: winget install Python.Python.3.12' -ForegroundColor Red
  exit 1
}

$pyArgsPrefix = @()
if ($pyExe -eq 'py') { $pyArgsPrefix = @('-3') }

Write-Host '=== Harness Hub Remote Node Installer ===' -ForegroundColor Cyan
& $pyExe @($pyArgsPrefix + @('-c', "import base64; exec(base64.b64decode('__PY_WORKER_B64__').decode('utf-8'))"))
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$appDir = Join-Path $env:USERPROFILE '.harness-node\app'
$logFile = Join-Path $env:USERPROFILE '.harness-node\node.log'
$pyResolved = (& $pyExe @($pyArgsPrefix + @('-c', 'import sys; print(sys.executable)'))).Trim()

$hubPy = Join-Path $appDir 'hub.py'
$oldPids = @()
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*hub.py*serve*' } | ForEach-Object { $oldPids += $_.ProcessId }
try { Get-NetTCPConnection -LocalPort 8788,8789,8790,8791,8792,8793,8794,8795 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -like 'python*') { $oldPids += $_.OwningProcess } } } catch {}
$oldPids | Select-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 700

try {
  $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
  if ($isAdmin) {
    netsh advfirewall firewall delete rule name='HarnessHubNode8788' *> $null
    netsh advfirewall firewall add rule name='HarnessHubNode8788' dir=in action=allow protocol=TCP localport=8788 remoteip=100.64.0.0/10,127.0.0.1 *> $null
  }
} catch {}

Write-Host '[3/4] Starting background Harness Node agent on 0.0.0.0:8788...' -ForegroundColor Cyan
Start-Process -FilePath $pyResolved -ArgumentList $hubPy,'serve','--host','0.0.0.0','--port','8788','--no-open' -WorkingDirectory $appDir -WindowStyle Hidden

try {
  $startupDir = [Environment]::GetFolderPath('Startup')
  $vbsPath = Join-Path $startupDir 'HarnessNodeAgent.vbs'
  $q = [char]34
  $cmdLine = "cmd /c cd /d $q$appDir$q && $q$pyResolved$q $q$hubPy$q serve --host 0.0.0.0 --port 8788 --no-open >> $q$logFile$q 2>&1"
  $vbsBody = "Set ws = CreateObject($q" + "WScript.Shell$q)`r`nws.Run $q" + $cmdLine.Replace($q, $q+$q) + "$q, 0, False`r`n"
  Set-Content -Path $vbsPath -Value $vbsBody -Encoding ASCII
} catch {}

& $pyExe @($pyArgsPrefix + @('-c', "import base64; exec(base64.b64decode('__PY_REG_B64__').decode('utf-8'))"))
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host 'Done! Refresh your Cloud Console at __CLOUD_URL__ to manage this PC.' -ForegroundColor Green
'''
    return (
        ps_tpl.replace("__PY_WORKER_B64__", py_worker_b64)
        .replace("__PY_REG_B64__", py_reg_b64)
        .replace("__CLOUD_URL__", cloud_url)
    )


def _render_install_sh(cloud_url: str, ssh_cfg_b64: str) -> str:
    py_setup = f"""
import base64, io, json, os, pathlib, shutil, socket, subprocess, sys, tarfile, time, urllib.request

cloud_url = {json.dumps(cloud_url)}
ssh_b64 = {json.dumps(ssh_cfg_b64)}
base_dir = pathlib.Path.home() / ".harness-node"
app_dir = base_dir / "app"
data_dir = app_dir / "data"
base_dir.mkdir(parents=True, exist_ok=True)
app_dir.mkdir(parents=True, exist_ok=True)
data_dir.mkdir(parents=True, exist_ok=True)

opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
print("[1/4] Downloading Harness Node bundle...")
raw = opener.open(cloud_url + "/api/agent/bundle.tar.gz", timeout=30).read()
if (app_dir / "harness_hub").exists():
    shutil.rmtree(app_dir / "harness_hub", ignore_errors=True)
with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
    tf.extractall(app_dir)
(data_dir / "cloud_sync.json").write_bytes(base64.b64decode(ssh_b64))
(data_dir / "cloud_sync.json").chmod(0o600)
try:
    import paramiko  # noqa: F401
except Exception:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "paramiko"], check=False)
"""
    py_setup_b64 = base64.b64encode(py_setup.encode("utf-8")).decode("ascii")

    py_reg = f"""
import json, socket, subprocess, sys, time, urllib.request

cloud_url = {json.dumps(cloud_url)}
opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
for _ in range(30):
    try:
        if opener.open("http://127.0.0.1:8788/api/health", timeout=2).status == 200:
            break
    except Exception:
        time.sleep(0.4)
else:
    sys.exit("Harness Node failed to bind port 8788")

ts_ip = ""
for cmd in (["tailscale", "ip", "-4"], ["/Applications/Tailscale.app/Contents/MacOS/Tailscale", "ip", "-4"]):
    try:
        out = subprocess.check_output(cmd, text=True, timeout=3)
        for ln in out.splitlines():
            if ln.strip().startswith("100."):
                ts_ip = ln.strip()
                break
        if ts_ip:
            break
    except Exception:
        pass
if not ts_ip:
    sys.exit("Could not detect 100.x Tailscale IP")

cname = socket.gethostname()
req = urllib.request.Request(
    cloud_url + "/api/nodes",
    data=json.dumps({{"name": cname, "mode": "harness_console", "host": ts_ip, "port": 8788, "replace_host_modes": True}}).encode("utf-8"),
    headers={{"Content-Type": "application/json"}},
    method="POST",
)
res = json.loads(opener.open(req, timeout=12).read().decode("utf-8"))
nid = (res.get("node") or {{}}).get("id", "")
if nid:
    try:
        opener.open(urllib.request.Request(cloud_url + "/api/nodes/scan", data=json.dumps({{"id": nid}}).encode("utf-8"), headers={{"Content-Type": "application/json"}}, method="POST"), timeout=25).read()
    except Exception:
        pass
print(f"Registered {{cname}} ({{ts_ip}}:8788) -> {{nid}}")
"""
    py_reg_b64 = base64.b64encode(py_reg.encode("utf-8")).decode("ascii")

    sh_tpl = r'''#!/usr/bin/env bash
set -euo pipefail
PY_BIN="$(command -v python3 || command -v python || true)"
if [ -z "$PY_BIN" ]; then
  echo "ERROR: python3 is required." >&2
  exit 1
fi
"$PY_BIN" -c "import base64; exec(base64.b64decode('__PY_SETUP_B64__').decode('utf-8'))"
pkill -f "$HOME/.harness-node/app/hub.py serve" >/dev/null 2>&1 || true
cd "$HOME/.harness-node/app"
nohup "$PY_BIN" hub.py serve --host 0.0.0.0 --port 8788 --no-open >"$HOME/.harness-node/node.log" 2>&1 </dev/null &
"$PY_BIN" -c "import base64; exec(base64.b64decode('__PY_REG_B64__').decode('utf-8'))"
echo "Done! Refresh __CLOUD_URL__ in your browser."
'''
    return (
        sh_tpl.replace("__PY_SETUP_B64__", py_setup_b64)
        .replace("__PY_REG_B64__", py_reg_b64)
        .replace("__CLOUD_URL__", cloud_url)
    )


def _unwrap_peer_ip(raw_ip: str) -> str:
    ip = (raw_ip or "").split("%", 1)[0].strip()
    if ip.lower().startswith("::ffff:"):
        ip = ip[7:]
    return ip


def _guess_ua_os(ua: str) -> str:
    low = (ua or "").lower()
    if "iphone" in low or "ipad" in low:
        return "ios"
    if "android" in low:
        return "android"
    if "windows" in low:
        return "windows"
    if "mac os x" in low or "macintosh" in low:
        return "macos"
    if "linux" in low:
        return "linux"
    return ""


def _probe_tcp_open(host: str, port: int, timeout_s: float = 1.0) -> bool:
    if not host:
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout_s)
    try:
        sock.connect((host, port))
        return True
    except Exception:
        return False
    finally:
        try:
            sock.close()
        except Exception:
            pass


def _build_whoami_payload(handler: Any) -> dict[str, Any]:
    cloud_url, _ = _resolve_base_and_ssh_b64(handler)
    is_cloud = get_cloud_vault_dir() is not None
    if not is_cloud:
        return {"ok": True, "is_cloud_console": False, "is_desktop": False, "agent_online": True}

    peer_ip = _unwrap_peer_ip(handler.client_address[0] if getattr(handler, "client_address", None) else "")
    ua_os = _guess_ua_os(handler.headers.get("User-Agent") or "")
    server_ts_ip, peers = _get_tailscale_info()
    matched = next((p for p in peers if p.get("host") == peer_ip), None)

    client_name = str((matched or {}).get("name") or peer_ip or "当前电脑")
    client_os = str((matched or {}).get("os") or ua_os or "windows").lower()
    is_desktop = client_os not in ("ios", "android")

    if peer_ip in ("127.0.0.1", "::1", server_ts_ip):
        agent_online = True
    elif is_desktop and peer_ip.startswith("100."):
        agent_online = _probe_tcp_open(peer_ip, 8788, timeout_s=1.0)
    else:
        agent_online = False

    node_id = ""
    store = _load_nodes_store()
    for n in store.get("nodes") or []:
        if str(n.get("host") or "").lower() == peer_ip.lower() and n.get("mode") == "harness_console":
            node_id = str(n.get("id") or "")
            if not matched and n.get("name"):
                client_name = str(n.get("name"))
            break

    win_cmd = f'curl.exe --noproxy "*" -fsSL {cloud_url}/api/agent/install.ps1 | powershell -ExecutionPolicy Bypass -Command -'
    unix_cmd = f'curl --noproxy "*" -fsSL {cloud_url}/api/agent/install.sh | bash'

    return {
        "ok": True,
        "is_cloud_console": True,
        "is_desktop": is_desktop,
        "client_ip": peer_ip,
        "client_name": client_name,
        "client_os": client_os,
        "agent_online": agent_online,
        "node_id": node_id,
        "cloud_url": cloud_url,
        "download_bat_url": f"{cloud_url}/api/agent/HarnessNodeSetup.bat",
        "download_sh_url": f"{cloud_url}/api/agent/HarnessNodeSetup.command",
        "win_cmd": win_cmd,
        "unix_cmd": unix_cmd,
    }


def _render_setup_bat(cloud_url: str) -> bytes:
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "echo ======================================================",
        "echo   Harness Hub - 新电脑一键接入服务 (端口 8788)",
        "echo ======================================================",
        "echo.",
        f'curl.exe --noproxy "*" -fsSL "{cloud_url}/api/agent/install.ps1" | powershell -NoProfile -ExecutionPolicy Bypass -Command -',
        "if %ERRORLEVEL% NEQ 0 (",
        "  echo.",
        "  echo [提示] 接入未完成，请检查网络或确认已安装 Python 3。",
        "  pause",
        "  exit /b %ERRORLEVEL%",
        ")",
        "echo.",
        "echo [完成] 本机已接入云端总控台，可关闭此窗口并回到浏览器刷新。",
        "pause",
        "",
    ]
    return "\r\n".join(lines).encode("utf-8")


def handle_agent_bootstrap_get(handler: Any, state: HubState, path: str) -> bool:
    if path == "/api/agent/whoami":
        handler._send_json(_build_whoami_payload(handler))
        return True

    if path == "/api/agent/HarnessNodeSetup.bat":
        cloud_url, _ = _resolve_base_and_ssh_b64(handler)
        body = _render_setup_bat(cloud_url)
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.send_header("Content-Disposition", 'attachment; filename="HarnessNodeSetup.bat"')
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(body)
        return True

    if path == "/api/agent/HarnessNodeSetup.command":
        cloud_url, ssh_b64 = _resolve_base_and_ssh_b64(handler)
        body = _render_install_sh(cloud_url, ssh_b64).encode("utf-8")
        handler.send_response(200)
        handler.send_header("Content-Type", "application/octet-stream")
        handler.send_header("Content-Disposition", 'attachment; filename="HarnessNodeSetup.command"')
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(body)
        return True

    if path == "/api/agent/bundle.tar.gz":
        data = _build_agent_tar_gz()
        handler.send_response(200)
        handler.send_header("Content-Type", "application/gzip")
        handler.send_header("Content-Length", str(len(data)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(data)
        return True

    if path == "/api/agent/install.ps1":
        cloud_url, ssh_b64 = _resolve_base_and_ssh_b64(handler)
        body = _render_install_ps1(cloud_url, ssh_b64).encode("utf-8")
        handler.send_response(200)
        handler.send_header("Content-Type", "text/plain; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(body)
        return True

    if path == "/api/agent/install.sh":
        cloud_url, ssh_b64 = _resolve_base_and_ssh_b64(handler)
        body = _render_install_sh(cloud_url, ssh_b64).encode("utf-8")
        handler.send_response(200)
        handler.send_header("Content-Type", "text/plain; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(body)
        return True

    return False


def execute_local_self_update(
    bundle_url: str,
    *,
    listen_host: str = "0.0.0.0",
    listen_port: int = 8788,
    force: bool = False,
) -> dict[str, Any]:
    """Download bundle.tar.gz from Cloud Console, swap code preserving data/, and respawn node."""
    url = (bundle_url or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        return {"ok": False, "error": "无效的更新包下载地址 (bundle_url)"}

    if is_dev_git_checkout() and not force:
        return {
            "ok": False,
            "is_git_repo": True,
            "error": "该节点直接运行在本地 Git 开发仓库目录中，已拦截覆盖写入以保护源码；开发机请直接重启本地服务。",
        }

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        raw = opener.open(urllib.request.Request(url), timeout=35.0).read()
    except Exception as exc:
        return {"ok": False, "error": f"下载更新包失败 ({url}): {exc}"}

    if len(raw) < 1024:
        return {"ok": False, "error": f"更新包体积异常 ({len(raw)} bytes)"}

    staging_dir = HUB_ROOT / ".update_staging"
    shutil.rmtree(staging_dir, ignore_errors=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
            members = tf.getmembers()
            names = {m.name.lstrip("./") for m in members}
            for m in members:
                clean = m.name.replace("\\", "/")
                if clean.startswith("/") or ".." in Path(clean).parts:
                    raise ValueError(f"更新包包含非法路径: {m.name}")
            if "hub.py" not in names or "harness_hub/__init__.py" not in names or "harness_hub/server.py" not in names:
                raise ValueError("更新包结构不完整（缺少 hub.py 或 harness_hub 核心文件）")
            tf.extractall(staging_dir)
    except Exception as exc:
        shutil.rmtree(staging_dir, ignore_errors=True)
        return {"ok": False, "error": f"校验/解压更新包失败: {exc}"}

    old_pid = os.getpid()
    log_path = HUB_ROOT.parent / "node.log"
    helper_script = Path(tempfile.gettempdir()) / f"hh_self_update_{old_pid}_{int(time.time())}.py"

    helper_code = f"""
import os, shutil, signal, subprocess, sys, time
from pathlib import Path

hub_root = Path({json.dumps(str(HUB_ROOT))})
staging = Path({json.dumps(str(staging_dir))})
old_pid = {old_pid}
py_exe = {json.dumps(sys.executable)}
listen_host = {json.dumps(listen_host)}
listen_port = {int(listen_port)}
log_file = Path({json.dumps(str(log_path))})

time.sleep(0.9)

if os.name == "nt":
    subprocess.run(["taskkill", "/F", "/PID", str(old_pid)], capture_output=True)
    ps_kill = (
        "$pids = @(); "
        "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {{ $_.CommandLine -like '*hub.py*serve*' }} | ForEach-Object {{ $pids += $_.ProcessId }}; "
        "try {{ Get-NetTCPConnection -LocalPort 8788,8789,8790,8791,8792,8793,8794,8795 -State Listen -ErrorAction SilentlyContinue | ForEach-Object {{ $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -like 'python*') {{ $pids += $_.OwningProcess }} }} }} catch {{}}; "
        "$pids | Select-Object -Unique | ForEach-Object {{ Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }}"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_kill], capture_output=True)
else:
    try:
        os.kill(old_pid, signal.SIGTERM)
    except OSError:
        pass
    time.sleep(1.0)
    try:
        os.kill(old_pid, signal.SIGKILL)
    except OSError:
        pass

time.sleep(0.8)

src_hub = staging / "hub.py"
dst_hub = hub_root / "hub.py"
if src_hub.is_file():
    shutil.copy2(src_hub, dst_hub)

src_pkg = staging / "harness_hub"
dst_pkg = hub_root / "harness_hub"
if src_pkg.is_dir():
    for _ in range(8):
        try:
            if dst_pkg.exists():
                shutil.rmtree(dst_pkg)
            shutil.copytree(src_pkg, dst_pkg)
            break
        except OSError:
            time.sleep(0.4)

shutil.rmtree(staging, ignore_errors=True)

try:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    lf = open(log_file, "ab")
except Exception:
    lf = subprocess.DEVNULL

kwargs = {{"cwd": str(hub_root), "stdout": lf, "stderr": lf}}
if os.name == "nt":
    kwargs["creationflags"] = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
        | getattr(subprocess, "DETACHED_PROCESS", 0x08)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
else:
    kwargs["start_new_session"] = True

subprocess.Popen(
    [py_exe, str(hub_root / "hub.py"), "serve", "--host", listen_host, "--port", str(listen_port), "--no-open"],
    **kwargs,
)

try:
    Path(__file__).unlink(missing_ok=True)
except Exception:
    pass
"""
    helper_script.write_text(helper_code.lstrip(), encoding="utf-8")

    spawn_kwargs: dict[str, Any] = {
        "cwd": str(HUB_ROOT),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        spawn_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
            | getattr(subprocess, "DETACHED_PROCESS", 0x08)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        spawn_kwargs["start_new_session"] = True

    subprocess.Popen([sys.executable, str(helper_script)], **spawn_kwargs)

    return {
        "ok": True,
        "restarting": True,
        "old_version": get_agent_build_id(),
        "pid": old_pid,
    }


def handle_agent_bootstrap_post(handler: Any, state: HubState, path: str) -> bool:
    if path != "/api/agent/self-update":
        return False
    body = handler._read_json_body()
    bundle_url = str(body.get("bundle_url") or "").strip()
    force = bool(body.get("force", False))
    try:
        bound_port = int(handler.server.server_address[1])
    except Exception:
        bound_port = 8788
    listen_port = int(body.get("port") or bound_port or 8788)
    listen_host = str(body.get("host") or "0.0.0.0").strip() or "0.0.0.0"

    res = execute_local_self_update(
        bundle_url,
        listen_host=listen_host,
        listen_port=listen_port,
        force=force,
    )
    status = 200 if res.get("ok") else (409 if res.get("is_git_repo") else 400)
    handler._send_json(res, status=status)
    return True
