"""REST API routes for multi-machine / networked PC node management (/api/nodes/*)."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

from ..journal import new_op_id, record_operation, snapshot_files
from ..remote import (
    REMOTE_NODES_FILE,
    delete_node,
    discover_network_candidates,
    get_node_by_id,
    list_nodes,
    parse_connection_string,
    probe_node,
    scan_remote_node,
    upsert_node,
)
from .agent_bootstrap import _detect_server_tailscale_ip, _resolve_base_and_ssh_b64, get_agent_build_id
from .state import HubState, _DIRECT_OPENER


def handle_nodes_get(handler: Any, state: HubState, path: str) -> bool:
    if path == "/api/nodes":
        handler._send_json(list_nodes(state.index.get("stats")))
        return True
    if path == "/api/nodes/discover":
        handler._send_json(discover_network_candidates())
        return True
    return False


def handle_nodes_post(handler: Any, state: HubState, path: str) -> bool:
    if path == "/api/nodes":
        body = handler._read_json_body()
        op_id = new_op_id()
        snaps = snapshot_files(op_id, [str(REMOTE_NODES_FILE)])
        saved = upsert_node(body)
        record_operation(
            op_id,
            "remote_node_save",
            f"保存组网节点: {saved.get('name')}",
            {"file_snapshots": snaps},
            details=f"{saved.get('mode')} · {saved.get('host') or saved.get('mount_path')}",
        )
        handler._send_json({"ok": True, "op_id": op_id, "node": saved, "nodes": list_nodes(state.index.get("stats"))})
        return True

    if path == "/api/nodes/parse":
        body = handler._read_json_body()
        handler._send_json({"ok": True, "parsed": parse_connection_string(body.get("connection_string", ""))})
        return True

    if path == "/api/nodes/probe":
        body = handler._read_json_body()
        res = probe_node(body.get("id") if body.get("id") and len(body) == 1 else body)
        handler._send_json(res)
        return True

    if path == "/api/nodes/scan":
        body = handler._read_json_body()
        nid = str(body.get("id") or "").strip()
        if not nid:
            handler._send_json({"error": "缺少节点 id"}, status=400)
            return True
        res = scan_remote_node(nid)
        res["nodes"] = list_nodes(state.index.get("stats"))
        handler._send_json(res)
        return True

    if path == "/api/nodes/self-update":
        body = handler._read_json_body()
        nid = str(body.get("id") or "").strip()
        force = bool(body.get("force", False))
        if not nid:
            handler._send_json({"error": "缺少节点 id"}, status=400)
            return True
        node = get_node_by_id(nid)
        if not node:
            handler._send_json({"error": "未找到该远程节点"}, status=404)
            return True
        if str(node.get("mode") or "") != "harness_console":
            handler._send_json({"ok": False, "error": "仅「远程控制台 (8788)」模式节点支持一键远程自更新"})
            return True

        cloud_url, _ = _resolve_base_and_ssh_b64(handler)
        if any(x in cloud_url for x in ("127.0.0.1", "localhost", "::1")):
            ts_ip = _detect_server_tailscale_ip()
            if ts_ip:
                cloud_url = f"http://{ts_ip}:8788"
        bundle_url = f"{cloud_url.rstrip('/')}/api/agent/bundle.tar.gz"
        win_cmd = f'curl.exe --noproxy "*" -fsSL {cloud_url}/api/agent/install.ps1 | powershell -ExecutionPolicy Bypass -Command -'
        unix_cmd = f'curl --noproxy "*" -fsSL {cloud_url}/api/agent/install.sh | bash'

        host = re.sub(r"^https?://", "", str(node.get("host") or "").strip(), flags=re.I).rstrip("/")
        port = int(node.get("port") or 8788)
        base = f"http://{host}:{port}"

        req = urllib.request.Request(
            f"{base}/api/agent/self-update",
            data=json.dumps({"bundle_url": bundle_url, "force": force, "port": port}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with _DIRECT_OPENER.open(req, timeout=40.0) as resp:
                up_res = json.loads(resp.read().decode("utf-8", errors="ignore"))
        except urllib.error.HTTPError as he:
            err_txt = he.read().decode("utf-8", errors="ignore")
            try:
                err_obj = json.loads(err_txt)
            except Exception:
                err_obj = {}
            if he.code == 404:
                handler._send_json(
                    {
                        "ok": False,
                        "needs_bootstrap": True,
                        "node": node,
                        "message": "该电脑当前运行的是旧版节点代理（尚未内置远程自更新接口）。请在对方电脑运行一次下方升级命令，之后即可永久在网页端一键自更新！",
                        "win_cmd": win_cmd,
                        "unix_cmd": unix_cmd,
                    }
                )
                return True
            if he.code == 409 and err_obj.get("is_git_repo"):
                handler._send_json(
                    {
                        "ok": False,
                        "is_git_repo": True,
                        "node": node,
                        "message": err_obj.get("error") or "该节点运行在本地 Git 开发仓库中，已跳过覆盖更新",
                    }
                )
                return True
            handler._send_json(
                {"ok": False, "error": err_obj.get("error") or f"远端节点返回 HTTP {he.code}: {err_txt[:200]}"}
            )
            return True
        except Exception as exc:
            handler._send_json({"ok": False, "error": f"连接远端节点失败 ({host}:{port}): {exc}"})
            return True

        old_ver = str(up_res.get("old_version") or "")
        expected_ver = get_agent_build_id()
        new_ver = old_ver
        restarted = False

        # Wait briefly for old node process to swap files & respawn
        time.sleep(2.2)
        deadline = time.time() + 24.0
        while time.time() < deadline:
            try:
                with _DIRECT_OPENER.open(urllib.request.Request(f"{base}/api/health"), timeout=2.5) as hr:
                    hdata = json.loads(hr.read().decode("utf-8", errors="ignore"))
                if hdata.get("ok"):
                    restarted = True
                    new_ver = str(hdata.get("agent_version") or "")
                    if not old_ver or new_ver == expected_ver or new_ver != old_ver:
                        break
            except Exception:
                pass
            time.sleep(1.0)

        if not restarted:
            handler._send_json(
                {
                    "ok": False,
                    "error": f"远端节点 ({node.get('name')}) 已触发自更新重启，但等待 24 秒尚未重新上线，请稍后手动点击「一键检索」。",
                }
            )
            return True

        scan_res = scan_remote_node(nid)
        handler._send_json(
            {
                "ok": True,
                "old_version": old_ver,
                "new_version": new_ver or expected_ver,
                "node": scan_res.get("node"),
                "index": scan_res.get("index"),
                "nodes": list_nodes(state.index.get("stats")),
            }
        )
        return True

    return False


def handle_nodes_delete(handler: Any, state: HubState, path: str, qs: dict[str, list[str]]) -> bool:
    if path != "/api/nodes":
        return False
    try:
        nid = (qs.get("id") or [""])[0].strip()
        if not nid:
            handler._send_json({"error": "缺少节点 id"}, status=400)
            return True
        op_id = new_op_id()
        snaps = snapshot_files(op_id, [str(REMOTE_NODES_FILE)])
        removed = delete_node(nid, purge_cache=True)
        record_operation(
            op_id,
            "remote_node_delete",
            f"移除组网节点: {removed.get('name', nid)}",
            {"file_snapshots": snaps},
            details=str(removed.get("host") or removed.get("mount_path") or nid),
        )
        handler._send_json({"ok": True, "op_id": op_id, "removed": removed, "nodes": list_nodes(state.index.get("stats"))})
    except Exception as exc:
        handler._send_json({"error": str(exc)}, status=400)
    return True
