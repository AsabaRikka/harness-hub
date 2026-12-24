"""Remote Antigravity <-> Codex bidirectional full lossless sync over DeskCraft Remote Agent.

Packages the pure-stdlib `harness_hub` Python modules into a content-addressed zip bundle,
caches it once under the remote user's `~/.harness_hub_remote/bundles/bundle_<sha12>/`,
executes `run_ag_codex_sync` / `verify_ag_codex_sync` natively on the remote host (with
remote pre-sync backup + persistent ledger under `~/.harness_hub_remote/data/`), and
triggers `scan_remote_node()` afterward so the local mirror and UI update immediately.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from ..config import HUB_ROOT
from .agent_client import _agent_terminal_run
from .store import get_node_by_id
from .sync_engine import scan_remote_node

_JSON_BEGIN = "__HARNESS_REMOTE_JSON_BEGIN__"
_JSON_END = "__HARNESS_REMOTE_JSON_END__"
_SESSION_ID = "harness_hub_ag_codex_sync"
_B64_CHUNK_SIZE = 6000

_CORE_BUNDLE_REL_PATHS = (
    "harness_hub/__init__.py",
    "harness_hub/adapters.py",
    "harness_hub/ag_native_writer.py",
    "harness_hub/config.py",
    "harness_hub/extra_harnesses.py",
    "harness_hub/handoff.py",
    "harness_hub/journal.py",
    "harness_hub/native_sync.py",
    "harness_hub/paths.py",
    "harness_hub/registry.py",
    "harness_hub/three_way_sync.py",
)


def _build_harness_hub_bundle() -> tuple[bytes, str]:
    """Zip the minimal pure-stdlib `harness_hub` modules needed for AG <-> Codex sync."""
    buf = io.BytesIO()
    files: list[Path] = []
    for rel in _CORE_BUNDLE_REL_PATHS:
        p = HUB_ROOT / rel
        if p.is_file():
            files.append(p)
    native_ops_dir = HUB_ROOT / "harness_hub" / "native_ops"
    if native_ops_dir.is_dir():
        for py_file in sorted(native_ops_dir.glob("*.py")):
            files.append(py_file)

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for py_file in sorted(set(files), key=lambda x: x.as_posix()):
            rel = py_file.relative_to(HUB_ROOT).as_posix()
            zi = zipfile.ZipInfo(rel, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, py_file.read_bytes())
    raw = buf.getvalue()
    sha12 = hashlib.sha256(raw).hexdigest()[:12]
    return raw, sha12


def _extract_marked_json(stdout: str) -> dict[str, Any]:
    start = stdout.find(_JSON_BEGIN)
    end = stdout.find(_JSON_END, start + len(_JSON_BEGIN)) if start != -1 else -1
    if start == -1 or end == -1:
        snippet = stdout.strip()[-600:]
        raise RuntimeError(f"远程同步未返回有效 JSON 结果：{snippet or '(无输出)'}")
    payload = stdout[start + len(_JSON_BEGIN) : end].strip()
    return json.loads(payload)


def _probe_remote_python_and_bundle(
    host: str,
    port: int,
    token: str,
    sha12: str,
) -> tuple[str, list[str], bool, str]:
    """Locate a working Python 3 executable on the remote Windows host and check bundle cache."""
    ps = rf"""
$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'SilentlyContinue'
$cands = New-Object System.Collections.Generic.List[object]

$patterns = @(
  "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe",
  "C:\Python*\python.exe",
  "D:\Python*\python.exe",
  "C:\Program Files\Python*\python.exe",
  "$env:USERPROFILE\miniconda3\python.exe",
  "$env:USERPROFILE\anaconda3\python.exe",
  "D:\miniconda3\python.exe",
  "D:\anaconda3\python.exe",
  "C:\ProgramData\miniconda3\python.exe"
)
foreach ($pat in $patterns) {{
  Get-Item $pat | Sort-Object FullName -Descending | ForEach-Object {{
    $cands.Add(@{{ exe = $_.FullName; args = @() }})
  }}
}}
if (Test-Path "C:\Windows\py.exe") {{
  $cands.Add(@{{ exe = "C:\Windows\py.exe"; args = @("-3") }})
}}
foreach ($cmdName in @("python3", "python")) {{
  Get-Command $cmdName -All | ForEach-Object {{
    $src = $_.Source
    if ($src -and ($src -notmatch "WindowsApps")) {{
      $cands.Add(@{{ exe = $src; args = @() }})
    }}
  }}
}}

$foundExe = ""
$foundArgs = @()
foreach ($c in $cands) {{
  try {{
    $out = & $c.exe @($c.args) -c "import sys; print(f'{{sys.version_info.major}}.{{sys.version_info.minor}}')" 2>$null
    if ($LASTEXITCODE -eq 0 -and ($out -match "^3\.")) {{
      $foundExe = [string]$c.exe
      $foundArgs = @($c.args)
      break
    }}
  }} catch {{}}
}}

$base = Join-Path $env:USERPROFILE ".harness_hub_remote"
$bundleDir = Join-Path $base "bundles\bundle_{sha12}"
$hasBundle = Test-Path (Join-Path $bundleDir "harness_hub\three_way_sync.py")
$res = @{{
  py_exe = $foundExe
  py_args = $foundArgs
  has_bundle = [bool]$hasBundle
  base_dir = $base
}}
Write-Output "{_JSON_BEGIN}"
Write-Output ($res | ConvertTo-Json -Compress -Depth 4)
Write-Output "{_JSON_END}"
"""
    out, err, rc = _agent_terminal_run(host, port, token, ps, timeout=30.0, session_id=_SESSION_ID)
    data = _extract_marked_json(out)
    py_exe = str(data.get("py_exe") or "").strip()
    py_args = [str(a) for a in (data.get("py_args") or [])]
    has_bundle = bool(data.get("has_bundle"))
    base_dir = str(data.get("base_dir") or "").strip()
    return py_exe, py_args, has_bundle, base_dir


def _stage_remote_bundle(
    host: str,
    port: int,
    token: str,
    zip_bytes: bytes,
    sha12: str,
    py_exe: str,
    py_args: list[str],
) -> None:
    """Upload the zipped `harness_hub` bundle in safe base64 chunks and unpack on remote host."""
    b64_text = base64.b64encode(zip_bytes).decode("ascii")
    chunks = [b64_text[i : i + _B64_CHUNK_SIZE] for i in range(0, len(b64_text), _B64_CHUNK_SIZE)]

    init_ps = rf"""
$ErrorActionPreference = 'Stop'
$bundles = Join-Path $env:USERPROFILE ".harness_hub_remote\bundles"
New-Item -ItemType Directory -Force -Path $bundles | Out-Null
$b64Path = Join-Path $bundles "bundle_{sha12}.zip.b64"
Set-Content -LiteralPath $b64Path -Value "" -NoNewline -Encoding Ascii
Write-Output "INIT_OK"
"""
    out, err, rc = _agent_terminal_run(host, port, token, init_ps, timeout=20.0, session_id=_SESSION_ID)
    if rc != 0 or "INIT_OK" not in out:
        raise RuntimeError(f"初始化远程同步缓存目录失败 (rc={rc}): {(err or out)[-300:]}")

    for idx, chunk in enumerate(chunks):
        chunk_ps = (
            f"$p = Join-Path $env:USERPROFILE '.harness_hub_remote\\bundles\\bundle_{sha12}.zip.b64'; "
            f"[System.IO.File]::AppendAllText($p, '{chunk}', [System.Text.Encoding]::ASCII)"
        )
        out, err, rc = _agent_terminal_run(host, port, token, chunk_ps, timeout=25.0, session_id=_SESSION_ID)
        if rc != 0:
            raise RuntimeError(f"上传远程同步模块第 {idx + 1}/{len(chunks)} 片失败 (rc={rc}): {(err or out)[-300:]}")

    # Decode base64 -> zip and unpack cleanly via remote Python's zipfile module (base64-encoded script avoids PS quoting)
    py_arg_ps = " ".join(f"'{a}'" for a in py_args)
    py_invoke = f"& '{py_exe}' {py_arg_ps}" if py_arg_ps else f"& '{py_exe}'"
    unpack_py_src = "\n".join(
        [
            "import base64, pathlib, shutil, sys, zipfile",
            "bundles = pathlib.Path(sys.argv[1])",
            "sha = sys.argv[2]",
            "b64p = bundles / f'bundle_{sha}.zip.b64'",
            "zp = bundles / f'bundle_{sha}.zip'",
            "dst = bundles / f'bundle_{sha}'",
            "tmp = bundles / f'bundle_{sha}.tmp'",
            "raw = base64.b64decode(b64p.read_text(encoding='ascii'))",
            "zp.write_bytes(raw)",
            "shutil.rmtree(tmp, ignore_errors=True)",
            "with zipfile.ZipFile(zp, 'r') as zf:",
            "    zf.extractall(tmp)",
            "shutil.rmtree(dst, ignore_errors=True)",
            "tmp.rename(dst)",
            "b64p.unlink(missing_ok=True)",
            "zp.unlink(missing_ok=True)",
            "old = sorted([d for d in bundles.glob('bundle_*') if d.is_dir()], key=lambda x: x.stat().st_mtime, reverse=True)",
            "for d in old[2:]:",
            "    shutil.rmtree(d, ignore_errors=True)",
            "print('UNPACK_OK')",
        ]
    )
    unpack_b64 = base64.b64encode(unpack_py_src.encode("utf-8")).decode("ascii")
    unpack_ps = rf"""
$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'Stop'
$bundles = Join-Path $env:USERPROFILE ".harness_hub_remote\bundles"
$unpackPy = Join-Path $bundles "_unpack_{sha12}.py"
[System.IO.File]::WriteAllBytes($unpackPy, [System.Convert]::FromBase64String('{unpack_b64}'))
{py_invoke} $unpackPy $bundles "{sha12}"
Remove-Item -LiteralPath $unpackPy -Force -ErrorAction SilentlyContinue
"""
    out, err, rc = _agent_terminal_run(host, port, token, unpack_ps, timeout=35.0, session_id=_SESSION_ID)
    if rc != 0 or "UNPACK_OK" not in out:
        raise RuntimeError(f"解压远程同步模块失败 (rc={rc}): stdout={out[-300:]} stderr={err[-300:]}")


def run_remote_ag_codex_sync(
    node_id: str,
    *,
    verify_only: bool = False,
    dry_run: bool = False,
    include_stale: bool = True,
) -> dict[str, Any]:
    """Execute Antigravity <-> Codex bidirectional sync or audit on a remote DeskCraft agent node."""
    node = get_node_by_id(node_id)
    if not node:
        raise ValueError(f"远程节点不存在: {node_id}")

    mode = str(node.get("mode") or "remote_agent")
    name = str(node.get("name") or node_id)
    if mode == "mounted_dir":
        raise RuntimeError(
            f"远程节点「{name}」当前为「共享目录挂载」模式，无法在对方主机安全执行备份与进程锁检测；"
            "请改用「远程代理 (DeskCraft Agent)」并开启远程终端，或使用「远程控制台 (8788)」模式。"
        )
    if mode != "remote_agent":
        raise RuntimeError(f"远程节点「{name}」模式 ({mode}) 应直接代理至对方控制台处理。")
    if not node.get("allow_terminal", True):
        raise RuntimeError(
            f"远程节点「{name}」未开启远程终端执行权限（allow_terminal=false），无法在对方主机执行 AG ⇄ Codex 原地同步。"
        )

    host = str(node.get("host") or "").strip()
    port = int(node.get("port") or 3848)
    token = str(node.get("token") or "")
    if not host:
        raise RuntimeError(f"远程节点「{name}」未配置主机地址")

    zip_bytes, sha12 = _build_harness_hub_bundle()
    py_exe, py_args, has_bundle, _base_dir = _probe_remote_python_and_bundle(host, port, token, sha12)
    if not py_exe:
        raise RuntimeError(
            f"远程主机「{name}」未检测到可用的 Python 3 环境；请先在该主机安装 Python 3，或启动其 Harness 控制台 (8788) 接入。"
        )

    if not has_bundle:
        _stage_remote_bundle(host, port, token, zip_bytes, sha12, py_exe, py_args)

    # Execute sync / verify natively on the remote host
    runner_code = "\n".join(
        [
            "import json, os, sys",
            "sys.path.insert(0, os.environ['HARNESS_HUB_BUNDLE_DIR'])",
            "from harness_hub.config import load_config",
            "from harness_hub.three_way_sync import run_ag_codex_sync, verify_ag_codex_sync",
            "verify_only = os.environ.get('HARNESS_VERIFY_ONLY') == '1'",
            "dry_run = os.environ.get('HARNESS_DRY_RUN') == '1'",
            "include_stale = os.environ.get('HARNESS_INCLUDE_STALE', '1') == '1'",
            "cfg = load_config()",
            "if verify_only:",
            "    payload = {'ok': True, 'verify': verify_ag_codex_sync(cfg), 'workspace_roots': cfg.get('workspace_roots', [])}",
            "else:",
            "    summary = run_ag_codex_sync(dry_run=dry_run, include_stale=include_stale)",
            "    verify = verify_ag_codex_sync(cfg)",
            "    payload = {'ok': True, 'summary': summary, 'verify': verify, 'workspace_roots': cfg.get('workspace_roots', [])}",
            f"print('{_JSON_BEGIN}')",
            "print(json.dumps(payload, ensure_ascii=False))",
            f"print('{_JSON_END}')",
        ]
    )
    runner_b64 = base64.b64encode(runner_code.encode("utf-8")).decode("ascii")
    py_arg_ps = " ".join(f"'{a}'" for a in py_args)
    py_invoke = f"& '{py_exe}' {py_arg_ps}" if py_arg_ps else f"& '{py_exe}'"

    exec_ps = rf"""
$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'Stop'
$base = Join-Path $env:USERPROFILE ".harness_hub_remote"
$bundleDir = Join-Path $base "bundles\bundle_{sha12}"
$dataDir = Join-Path $base "data"
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
$env:HARNESS_HUB_DATA_DIR = $dataDir
$env:HARNESS_HUB_BUNDLE_DIR = $bundleDir
$env:HARNESS_VERIFY_ONLY = '{"1" if verify_only else "0"}'
$env:HARNESS_DRY_RUN = '{"1" if dry_run else "0"}'
$env:HARNESS_INCLUDE_STALE = '{"1" if include_stale else "0"}'
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$runnerFile = Join-Path $bundleDir "_run_ag_codex.py"
[System.IO.File]::WriteAllBytes($runnerFile, [System.Convert]::FromBase64String('{runner_b64}'))
{py_invoke} $runnerFile
"""
    timeout_sec = 60.0 if (verify_only or dry_run) else 240.0
    out, err, rc = _agent_terminal_run(host, port, token, exec_ps, timeout=timeout_sec, session_id=_SESSION_ID)
    if rc != 0 and _JSON_BEGIN not in out:
        raise RuntimeError(f"远程主机「{name}」执行 AG ⇄ Codex 同步失败 (rc={rc}): {(err or out)[-600:]}")

    result = _extract_marked_json(out)
    result["remote_node"] = {"id": node_id, "name": name, "mode": mode, "bundle": sha12}

    # Refresh local mirror immediately after real writes so UI reflects RIKKA's new state
    if not verify_only and not dry_run:
        scan_res = scan_remote_node(node_id)
        result["index"] = scan_res["index"]
        result["node"] = scan_res["node"]
        result["sync"] = scan_res["sync"]

    return result
