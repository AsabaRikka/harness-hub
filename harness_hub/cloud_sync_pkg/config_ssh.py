"""Cloud sync config persistence, SSH config discovery, and SFTP transport helpers."""

from __future__ import annotations

import json
import os
import posixpath
import re
import socket
import tempfile
import time
from pathlib import Path
from typing import Any

from ..config import DATA_DIR
from .helpers import CLOUD_SYNC_CONFIG_PATH, _now_str

def _default_cloud_config() -> dict[str, Any]:
    return {
        "host": "",
        "port": 22,
        "username": "",
        "auth_mode": "key",
        "key_path": "",
        "password": "",
        "remote_dir": "~/harness_cloud_sync",
        "last_connected_at": "",
        "last_push_at": "",
        "last_pull_at": "",
    }


def load_cloud_config() -> dict[str, Any]:
    base = _default_cloud_config()
    if CLOUD_SYNC_CONFIG_PATH.is_file():
        try:
            raw = json.loads(CLOUD_SYNC_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base.update(raw)
        except Exception:
            pass
    return base


def sanitize_cloud_config(cfg: dict[str, Any]) -> dict[str, Any]:
    out = dict(cfg)
    has_pw = bool(out.pop("password", ""))
    out["has_password"] = has_pw
    return out


def save_cloud_config(updates: dict[str, Any]) -> dict[str, Any]:
    cur = load_cloud_config()
    for k in ("host", "username", "auth_mode", "key_path", "remote_dir", "last_connected_at", "last_push_at", "last_pull_at"):
        if k in updates and updates[k] is not None:
            cur[k] = str(updates[k]).strip()
    if "port" in updates and updates["port"] is not None:
        try:
            cur["port"] = max(1, min(65535, int(updates["port"])))
        except (TypeError, ValueError):
            pass
    if updates.get("clear_password"):
        cur["password"] = ""
    elif "password" in updates and updates["password"]:
        cur["password"] = str(updates["password"])

    if not cur.get("remote_dir"):
        cur["remote_dir"] = "~/harness_cloud_sync"
    if cur.get("auth_mode") not in ("key", "password"):
        cur["auth_mode"] = "key"

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CLOUD_SYNC_CONFIG_PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return cur


def discover_ssh_config_hosts() -> list[dict[str, Any]]:
    ssh_cfg_file = Path.home() / ".ssh" / "config"
    if not ssh_cfg_file.is_file():
        return []
    try:
        import paramiko

        sc = paramiko.SSHConfig()
        with ssh_cfg_file.open("r", encoding="utf-8", errors="ignore") as f:
            sc.parse(f)
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for host in sc.get_hostnames():
            if not host or "*" in host or "?" in host or host in seen:
                continue
            seen.add(host)
            info = sc.lookup(host)
            id_files = info.get("identityfile") or []
            out.append(
                {
                    "alias": host,
                    "hostname": info.get("hostname") or host,
                    "user": info.get("user") or "",
                    "port": int(info.get("port") or 22),
                    "identity_file": str(id_files[0]) if id_files else "",
                }
            )
        return out
    except Exception:
        return []


def _sftp_makedirs(sftp: Any, posix_dir: str) -> None:
    parts = [p for p in posix_dir.split("/") if p]
    cur = "/" if posix_dir.startswith("/") else ""
    for part in parts:
        cur = posixpath.join(cur, part) if cur else part
        try:
            sftp.stat(cur)
        except OSError:
            sftp.mkdir(cur)


def _sftp_put_atomic(sftp: Any, local_path: Path, remote_path: str) -> None:
    _sftp_makedirs(sftp, posixpath.dirname(remote_path))
    tmp_remote = f"{remote_path}.tmp.{int(time.time() * 1000)}"
    sftp.put(str(local_path), tmp_remote)
    try:
        sftp.posix_rename(tmp_remote, remote_path)
    except Exception:
        try:
            sftp.remove(remote_path)
        except OSError:
            pass
        sftp.rename(tmp_remote, remote_path)


def _open_sftp(cloud_cfg: dict[str, Any] | None = None) -> tuple[Any, Any, str, dict[str, Any]]:
    import paramiko

    cc = dict(cloud_cfg or load_cloud_config())
    raw_host = str(cc.get("host") or "").strip()
    if not raw_host:
        raise ValueError("请先填写服务器 SSH 地址（或从 ~/.ssh/config 快捷选择主机）")

    resolved_host = raw_host
    resolved_port = int(cc.get("port") or 22)
    resolved_user = str(cc.get("username") or "").strip()
    resolved_keys: list[str] = []

    ssh_cfg_file = Path.home() / ".ssh" / "config"
    if ssh_cfg_file.is_file():
        try:
            sc = paramiko.SSHConfig()
            with ssh_cfg_file.open("r", encoding="utf-8", errors="ignore") as f:
                sc.parse(f)
            looked = sc.lookup(raw_host)
            if looked.get("hostname"):
                resolved_host = str(looked["hostname"])
            if not resolved_user and looked.get("user"):
                resolved_user = str(looked["user"])
            if (not cc.get("port") or int(cc.get("port")) == 22) and looked.get("port"):
                resolved_port = int(looked["port"])
            for kf in looked.get("identityfile") or []:
                resolved_keys.append(os.path.expanduser(str(kf)))
        except Exception:
            pass

    if not resolved_user:
        resolved_user = "root"

    explicit_key = str(cc.get("key_path") or "").strip()
    if explicit_key:
        resolved_keys.insert(0, os.path.expanduser(explicit_key))
    for def_key in (Path.home() / ".ssh" / "id_ed25519", Path.home() / ".ssh" / "id_rsa"):
        if def_key.is_file() and str(def_key) not in resolved_keys:
            resolved_keys.append(str(def_key))
    existing_keys = [k for k in resolved_keys if os.path.isfile(k)]

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    auth_mode = str(cc.get("auth_mode") or "key").lower()
    password = str(cc.get("password") or "") if auth_mode == "password" else None

    connect_kwargs: dict[str, Any] = {
        "hostname": resolved_host,
        "port": resolved_port,
        "username": resolved_user,
        "timeout": 15,
        "banner_timeout": 15,
        "auth_timeout": 15,
    }
    if auth_mode == "password":
        if not password:
            raise ValueError("当前为密码认证模式，请填写 SSH 登录密码")
        connect_kwargs["password"] = password
        connect_kwargs["allow_agent"] = False
        connect_kwargs["look_for_keys"] = False
    else:
        if existing_keys:
            connect_kwargs["key_filename"] = existing_keys
        connect_kwargs["allow_agent"] = True
        connect_kwargs["look_for_keys"] = True

    try:
        client.connect(**connect_kwargs)
    except Exception as exc:
        client.close()
        raise RuntimeError(f"SSH 连接失败 ({resolved_user}@{resolved_host}:{resolved_port}): {exc}") from exc

    sftp = client.open_sftp()
    home_posix = sftp.normalize(".")
    raw_remote_dir = str(cc.get("remote_dir") or "~/harness_cloud_sync").strip().rstrip("/") or "~/harness_cloud_sync"
    if raw_remote_dir == "~":
        remote_dir = home_posix
    elif raw_remote_dir.startswith("~/"):
        remote_dir = posixpath.join(home_posix, raw_remote_dir[2:])
    elif not raw_remote_dir.startswith("/"):
        remote_dir = posixpath.join(home_posix, raw_remote_dir)
    else:
        remote_dir = raw_remote_dir

    _sftp_makedirs(sftp, posixpath.join(remote_dir, "projects"))
    meta = {
        "resolved_host": resolved_host,
        "resolved_port": resolved_port,
        "resolved_user": resolved_user,
        "remote_dir": remote_dir,
    }
    return client, sftp, remote_dir, meta


def _read_remote_index(sftp: Any, remote_dir: str) -> dict[str, Any]:
    idx_remote = posixpath.join(remote_dir, "index.json")
    try:
        with sftp.open(idx_remote, "r") as rf:
            data = json.loads(rf.read().decode("utf-8"))
        if isinstance(data, dict) and isinstance(data.get("projects"), dict):
            return data
    except OSError:
        pass
    except Exception:
        pass
    return {"version": 1, "updated_at": "", "projects": {}}


def _write_remote_index(sftp: Any, remote_dir: str, idx_obj: dict[str, Any]) -> None:
    idx_obj["updated_at"] = _now_str()
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json", delete=False) as tf:
        json.dump(idx_obj, tf, ensure_ascii=False, indent=2)
        tmp_local = Path(tf.name)
    try:
        _sftp_put_atomic(sftp, tmp_local, posixpath.join(remote_dir, "index.json"))
    finally:
        tmp_local.unlink(missing_ok=True)


def test_cloud_connection(cloud_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    client, sftp, remote_dir, meta = _open_sftp(cloud_cfg)
    try:
        server_hostname = ""
        disk_free_mb = None
        try:
            _, stdout, _ = client.exec_command(f'hostname && df -Pm "{remote_dir}" | tail -n 1', timeout=10)
            lines = [ln.strip() for ln in stdout.read().decode("utf-8", errors="ignore").splitlines() if ln.strip()]
            if lines:
                server_hostname = lines[0]
            if len(lines) >= 2:
                cols = lines[-1].split()
                if len(cols) >= 4 and cols[3].isdigit():
                    disk_free_mb = int(cols[3])
        except Exception:
            pass

        idx_obj = _read_remote_index(sftp, remote_dir)
        save_cloud_config({"last_connected_at": _now_str()})
        return {
            "ok": True,
            **meta,
            "server_hostname": server_hostname or meta["resolved_host"],
            "disk_free_mb": disk_free_mb,
            "remote_project_count": len(idx_obj.get("projects") or {}),
        }
    finally:
        try:
            sftp.close()
        except Exception:
            pass
        client.close()
