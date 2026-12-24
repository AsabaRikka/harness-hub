#!/usr/bin/env python3
"""One-click deploy / upgrade script for Harness Hub Cloud Console on Linux (systemd).

Deploys `hub.py`, `harness_hub/`, and `studio/dist/` over SSH/SFTP (reusing
`data/cloud_sync.json`), configures Cloud Vault mode (`HARNESS_CLOUD_VAULT_DIR`)
with HMAC-cookie password protection (`HARNESS_AUTH_PASSWORD`), pre-seeds
Tailscale `remote_nodes.json` if empty, and starts `harness-hub.service`.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import sys
import tarfile
import tempfile
import time
from pathlib import Path

HUB_ROOT = Path(__file__).resolve().parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from harness_hub.cloud_sync import _open_sftp, _sftp_makedirs, _sftp_put_atomic


def _build_release_tar(out_tar: Path) -> int:
    count = 0
    with tarfile.open(out_tar, "w:gz") as tf:
        hub_py = HUB_ROOT / "hub.py"
        if not hub_py.is_file():
            raise FileNotFoundError(f"Missing {hub_py}")
        tf.add(str(hub_py), arcname="hub.py")
        count += 1

        pkg_dir = HUB_ROOT / "harness_hub"
        for p in sorted(pkg_dir.rglob("*")):
            if not p.is_file():
                continue
            if "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
                continue
            rel = p.relative_to(HUB_ROOT).as_posix()
            tf.add(str(p), arcname=rel)
            count += 1

        dist_dir = HUB_ROOT / "studio" / "dist"
        if not (dist_dir / "index.html").is_file():
            raise FileNotFoundError("Missing studio/dist/index.html; run `npm run build` inside studio/ first.")
        for p in sorted(dist_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(HUB_ROOT).as_posix()
            tf.add(str(p), arcname=rel)
            count += 1
    return count


def _run_ssh_checked(client, cmd: str, timeout: int = 30) -> str:
    _, out, err = client.exec_command(cmd, timeout=timeout)
    exit_code = out.channel.recv_exit_status()
    stdout_s = out.read().decode("utf-8", errors="replace").strip()
    stderr_s = err.read().decode("utf-8", errors="replace").strip()
    if exit_code != 0:
        raise RuntimeError(f"Remote command failed ({exit_code}): {cmd}\n{stderr_s or stdout_s}")
    return stdout_s


def deploy(
    *,
    app_dir: str = "/opt/harness-hub",
    vault_dir: str = "/root/harness_cloud_sync",
    port: int = 8788,
    password: str = "",
) -> None:
    dist_index = HUB_ROOT / "studio" / "dist" / "index.html"
    if not dist_index.is_file():
        raise RuntimeError("studio/dist 尚未构建，请先在 studio 目录执行 npm run build")

    with tempfile.TemporaryDirectory(prefix="hh_deploy_") as td:
        tar_path = Path(td) / "harness_hub_release.tar.gz"
        file_count = _build_release_tar(tar_path)
        size_kb = tar_path.stat().st_size // 1024
        print(f"[1/5] Packaged {file_count} files ({size_kb} KB) -> {tar_path.name}")

        client, sftp, _rdir, meta = _open_sftp()
        try:
            host = meta["resolved_host"]
            print(f"[2/5] Connected via SSH/SFTP -> {meta['resolved_user']}@{host}:{meta['resolved_port']}")
            _sftp_makedirs(sftp, app_dir)
            _sftp_makedirs(sftp, posixpath.join(app_dir, "data"))
            remote_tar = "/tmp/harness_hub_release.tar.gz"
            _sftp_put_atomic(sftp, tar_path, remote_tar)

            # Extract release cleanly without touching .env or data/
            _run_ssh_checked(
                client,
                f"rm -rf {app_dir}/harness_hub {app_dir}/studio/dist && tar -xzf {remote_tar} -C {app_dir} && rm -f {remote_tar} && python3 -m compileall -q {app_dir}/hub.py {app_dir}/harness_hub && (python3 -c 'import paramiko' 2>/dev/null || pip3 install -q paramiko)",
            )
            print(f"[3/5] Extracted release into {app_dir}")

            # Write .env if missing or if --password was explicitly supplied
            env_path = posixpath.join(app_dir, ".env")
            env_exists = True
            try:
                sftp.stat(env_path)
            except OSError:
                env_exists = False

            if not env_exists or password:
                pw_val = password or os.environ.get("HARNESS_AUTH_PASSWORD", "").strip()
                if not pw_val:
                    raise RuntimeError("首次部署缺少云端访问密码：请通过 --password 或环境变量 HARNESS_AUTH_PASSWORD 传入")
                env_text = (
                    f"HARNESS_AUTH_PASSWORD={pw_val}\n"
                    f"HARNESS_CLOUD_VAULT_DIR={vault_dir}\n"
                    f"PYTHONUNBUFFERED=1\n"
                )
                with sftp.open(env_path, "w") as ef:
                    ef.write(env_text)
                sftp.chmod(env_path, 0o600)
                print(f"[3/5] Wrote {env_path} (chmod 600, Cloud Vault={vault_dir})")
            else:
                print(f"[3/5] Kept existing {env_path}")

            # Seed cloud_sync.json if missing or unconfigured so Cloud UI SSH panel is ready out of the box
            cs_path = posixpath.join(app_dir, "data", "cloud_sync.json")
            need_seed_cs = True
            try:
                with sftp.open(cs_path, "r") as cf:
                    cur_cs = json.loads(cf.read().decode("utf-8", errors="ignore"))
                    if isinstance(cur_cs, dict) and str(cur_cs.get("host") or "").strip():
                        need_seed_cs = False
            except Exception:
                pass
            if need_seed_cs:
                pw_cs = password or os.environ.get("HARNESS_AUTH_PASSWORD", "").strip()
                if not pw_cs:
                    raise RuntimeError("首次初始化云端 SSH 配置缺少密码：请通过 --password 或环境变量 HARNESS_AUTH_PASSWORD 传入")
                cs_obj = {
                    "host": "127.0.0.1",
                    "port": 22,
                    "username": "root",
                    "auth_mode": "password",
                    "key_path": "",
                    "password": pw_cs,
                    "remote_dir": vault_dir,
                    "last_connected_at": "",
                    "last_push_at": "",
                    "last_pull_at": "",
                }
                with sftp.open(cs_path, "w") as cf:
                    cf.write(json.dumps(cs_obj, ensure_ascii=False, indent=2) + "\n")
                sftp.chmod(cs_path, 0o600)
                print(f"[3/5] Configured {cs_path} (root@127.0.0.1:22 -> {vault_dir})")

            # Seed Tailscale remote_nodes.json only when missing or empty
            nodes_path = posixpath.join(app_dir, "data", "remote_nodes.json")
            need_seed_nodes = True
            try:
                with sftp.open(nodes_path, "r") as nf:
                    cur_nodes = json.loads(nf.read().decode("utf-8", errors="ignore"))
                    if isinstance(cur_nodes, dict) and cur_nodes.get("nodes"):
                        need_seed_nodes = False
            except Exception:
                pass

            if need_seed_nodes:
                now_s = time.strftime("%Y-%m-%d %H:%M:%S")
                seed_obj = {
                    "version": 1,
                    "nodes": [
                        {
                            "id": "desktop_3qllibl",
                            "name": "本机桌面 (DESKTOP-3QLLIBL)",
                            "mode": "harness_console",
                            "host": "100.73.249.47",
                            "port": 8788,
                            "token": "",
                            "mount_path": "",
                            "remote_home": "",
                            "created_at": now_s,
                            "updated_at": now_s,
                            "last_seen": "",
                            "last_scan_at": "",
                            "online": False,
                            "hostname": "DESKTOP-3QLLIBL",
                            "platform": "win32",
                            "stats": {},
                        },
                        {
                            "id": "rikka_node",
                            "name": "RIKKA 主机",
                            "mode": "harness_console",
                            "host": "100.102.198.8",
                            "port": 8788,
                            "token": "",
                            "mount_path": "",
                            "remote_home": "",
                            "created_at": now_s,
                            "updated_at": now_s,
                            "last_seen": "",
                            "last_scan_at": "",
                            "online": False,
                            "hostname": "rikka",
                            "platform": "win32",
                            "stats": {},
                        },
                    ],
                }
                with sftp.open(nodes_path, "w") as nf:
                    nf.write(json.dumps(seed_obj, ensure_ascii=False, indent=2) + "\n")
                print(f"[3/5] Pre-seeded Tailscale remote_nodes.json ({len(seed_obj['nodes'])} nodes)")

            # Install / update systemd service
            service_unit = f"""[Unit]
Description=Harness Hub Cloud Console
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory={app_dir}
EnvironmentFile={env_path}
ExecStart=/usr/bin/python3 {app_dir}/hub.py serve --host 0.0.0.0 --port {int(port)} --no-open
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""
            with sftp.open("/etc/systemd/system/harness-hub.service", "w") as sf:
                sf.write(service_unit)

            print("[4/5] Reloading & restarting systemd service `harness-hub.service`...")
            _run_ssh_checked(
                client,
                "systemctl daemon-reload && systemctl enable harness-hub.service && systemctl restart harness-hub.service",
            )
            time.sleep(1.5)
            active_state = _run_ssh_checked(client, "systemctl is-active harness-hub.service")
            health_out = _run_ssh_checked(
                client,
                f"python3 -c \"import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:{int(port)}/api/health', timeout=5).read().decode())\"",
            )
            cs_test_out = _run_ssh_checked(
                client,
                f"python3 -c \"import urllib.request; req=urllib.request.Request('http://127.0.0.1:{int(port)}/api/cloud-sync/test', data=b'{{}}', headers={{'Content-Type':'application/json'}}, method='POST'); print(urllib.request.urlopen(req, timeout=10).read().decode())\"",
            )
            ts_ip = ""
            try:
                ts_ip = _run_ssh_checked(client, "tailscale ip -4 2>/dev/null | head -n 1 || true")
            except Exception:
                pass
            print(f"[5/5] Service state: {active_state}")
            print(f"[5/5] Server loopback health: {health_out}")
            print(f"[5/5] Server SSH/SFTP test: {cs_test_out}")
            if ts_ip:
                print(f"[5/5] Tailscale URL: http://{ts_ip}:{int(port)}/")
            print(f"[5/5] Public IP URL: http://{host}:{int(port)}/ (requires port {int(port)} open in cloud firewall)")
        finally:
            sftp.close()
            client.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Deploy Harness Hub Cloud Console to remote Linux server.")
    ap.add_argument("--app-dir", default="/opt/harness-hub")
    ap.add_argument("--vault-dir", default="/root/harness_cloud_sync")
    ap.add_argument("--port", type=int, default=8788)
    ap.add_argument("--password", default="", help="Set/overwrite HARNESS_AUTH_PASSWORD in remote .env")
    args = ap.parse_args()
    deploy(app_dir=args.app_dir, vault_dir=args.vault_dir, port=args.port, password=args.password)


if __name__ == "__main__":
    main()
