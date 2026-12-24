"""Local HTTP server providing REST API routing, multi-machine proxy, and unified SPA serving."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .api import (
    HubState,
    STUDIO_DIST_DIR,
    _DIRECT_OPENER,
    handle_agent_bootstrap_get,
    handle_agent_bootstrap_post,
    handle_cloud_sync_get,
    handle_cloud_sync_post,
    handle_conversations_post,
    handle_git_post,
    handle_hub_get,
    handle_nodes_delete,
    handle_nodes_get,
    handle_nodes_post,
    handle_projects_post,
    handle_runner_get,
    handle_runner_post,
    handle_tasks_get,
    handle_tasks_post,
)
from .cloud_vault import build_cloud_vault_index, get_cloud_vault_dir
from .config import DATA_DIR
from .git_publish import load_git_providers, sanitize_git_providers
from .mcp_server import handle_mcp_get, handle_mcp_post
from .task_runner import start_runner_loop
from .paths import path_key
from .remote import (
    _empty_index,
    build_node_hub_config,
    get_node_by_id,
    get_node_dir,
    load_node_cached_index,
    scan_remote_node,
)


_AUTH_LOCK = threading.Lock()
_AUTH_SECRET_CACHE: bytes | None = None
_LOGIN_FAILS: dict[str, list[float]] = {}
_TAILSCALE_V4_NET = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6_NET = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def _is_trusted_tailscale_client(ip_str: str) -> bool:
    """Return True if the raw TCP peer IP is loopback or inside Tailscale's CGNAT/ULA space."""
    if os.environ.get("HARNESS_AUTH_TRUST_TAILSCALE", "1").strip().lower() in ("0", "false", "no"):
        return False
    raw = (ip_str or "").split("%", 1)[0].strip()
    if not raw:
        return False
    try:
        ip = ipaddress.ip_address(raw)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return ip.is_loopback or (
            isinstance(ip, ipaddress.IPv4Address) and ip in _TAILSCALE_V4_NET
        ) or (
            isinstance(ip, ipaddress.IPv6Address) and ip in _TAILSCALE_V6_NET
        )
    except ValueError:
        return False


def _get_auth_password() -> str:
    return os.environ.get("HARNESS_AUTH_PASSWORD", "").strip()


def _get_auth_secret() -> bytes:
    global _AUTH_SECRET_CACHE
    with _AUTH_LOCK:
        if _AUTH_SECRET_CACHE is not None:
            return _AUTH_SECRET_CACHE
        sec_file = DATA_DIR / ".auth_secret"
        try:
            if sec_file.is_file():
                raw = sec_file.read_text(encoding="utf-8").strip()
                if len(raw) >= 32:
                    _AUTH_SECRET_CACHE = raw.encode("utf-8")
                    return _AUTH_SECRET_CACHE
        except Exception:
            pass
        new_sec = secrets.token_hex(32)
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            sec_file.write_text(new_sec, encoding="utf-8")
            if os.name != "nt":
                os.chmod(sec_file, 0o600)
        except Exception:
            pass
        _AUTH_SECRET_CACHE = new_sec.encode("utf-8")
        return _AUTH_SECRET_CACHE


def _sign_session_cookie(ttl_sec: int = 30 * 86400) -> str:
    exp = int(time.time()) + ttl_sec
    sig = hmac.new(_get_auth_secret(), f"hh_v1:{exp}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def _verify_session_cookie(token: str) -> bool:
    if not token or "." not in token:
        return False
    exp_str, sig = token.split(".", 1)
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp <= int(time.time()):
        return False
    expected = hmac.new(_get_auth_secret(), f"hh_v1:{exp}".encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def _is_rate_limited(ip: str) -> bool:
    now = time.time()
    with _AUTH_LOCK:
        recent = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < 60.0]
        _LOGIN_FAILS[ip] = recent
        return len(recent) >= 8


def _record_login_failure(ip: str) -> None:
    now = time.time()
    with _AUTH_LOCK:
        recent = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < 60.0]
        recent.append(now)
        _LOGIN_FAILS[ip] = recent


def _clear_login_failures(ip: str) -> None:
    with _AUTH_LOCK:
        _LOGIN_FAILS.pop(ip, None)


def _render_login_html() -> bytes:
    html = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Harness Hub · 云端控制台登录</title>
  <link rel="icon" type="image/svg+xml" href="/favicon.svg?v=2" />
  <style>
    :root { color-scheme: dark; }
    * { box-sizing: border-box; }
    body {
      margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
      background: radial-gradient(circle at top, #182338 0%, #0b0f17 65%);
      color: #e5e7eb; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 16px;
    }
    .card {
      width: 100%; max-width: 390px; background: rgba(20, 26, 38, 0.92);
      border: 1px solid rgba(148, 163, 184, 0.18); border-radius: 16px;
      padding: 28px 24px; box-shadow: 0 24px 60px rgba(0,0,0,0.45);
    }
    .badge {
      display: inline-block; font-size: 11px; padding: 3px 9px; border-radius: 999px;
      background: rgba(16, 185, 129, 0.14); color: #34d399; border: 1px solid rgba(16,185,129,0.28);
      margin-bottom: 12px;
    }
    h1 { margin: 0 0 6px; font-size: 20px; font-weight: 650; }
    p { margin: 0 0 20px; font-size: 13px; color: #94a3b8; line-height: 1.5; }
    label { display: block; font-size: 12px; color: #cbd5e1; margin-bottom: 6px; }
    input {
      width: 100%; padding: 10px 12px; border-radius: 10px; font-size: 14px;
      background: #0f1623; color: #f8fafc; border: 1px solid rgba(148,163,184,0.28); outline: none;
    }
    input:focus { border-color: #34d399; }
    button {
      margin-top: 14px; width: 100%; padding: 10px 14px; border: 0; border-radius: 10px;
      background: #10b981; color: #052e16; font-weight: 650; font-size: 14px; cursor: pointer;
    }
    button:disabled { opacity: 0.6; cursor: wait; }
    .err { margin-top: 12px; font-size: 12px; color: #f87171; min-height: 18px; }
  </style>
</head>
<body>
  <form class="card" id="f">
    <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">
      <svg width="34" height="34" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" style="flex-shrink:0;">
        <defs>
          <linearGradient id="lb" x1="6" y1="4" x2="58" y2="60" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#0F172A"/><stop offset="100%" stop-color="#13223E"/></linearGradient>
          <linearGradient id="ll" x1="18" y1="14" x2="18" y2="50" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#34D399"/><stop offset="100%" stop-color="#38BDF8"/></linearGradient>
          <linearGradient id="lr" x1="46" y1="14" x2="46" y2="50" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#38BDF8"/><stop offset="100%" stop-color="#818CF8"/></linearGradient>
          <linearGradient id="lm" x1="18" y1="32" x2="46" y2="32" gradientUnits="userSpaceOnUse"><stop offset="0%" stop-color="#34D399"/><stop offset="50%" stop-color="#38BDF8"/><stop offset="100%" stop-color="#818CF8"/></linearGradient>
        </defs>
        <rect x="2" y="2" width="60" height="60" rx="15" fill="url(#lb)" stroke="#38BDF8" stroke-opacity="0.35" stroke-width="1.5"/>
        <rect x="15" y="14" width="7" height="36" rx="3.5" fill="url(#ll)"/>
        <rect x="42" y="14" width="7" height="36" rx="3.5" fill="url(#lr)"/>
        <rect x="19" y="28.5" width="26" height="7" rx="3.5" fill="url(#lm)"/>
        <circle cx="32" cy="32" r="5.5" fill="#0F172A" stroke="#F8FAFC" stroke-width="2.4"/>
        <circle cx="32" cy="32" r="2" fill="#34D399"/>
      </svg>
      <span class="badge" style="margin-bottom:0;">Harness Hub Cloud Console</span>
    </div>
    <h1>云端总控台登录</h1>
    <p>已启用访问保护，请输入访问密码以查看云端会话库、项目记忆与 Tailscale 远程节点。</p>
    <label for="pw">访问密码</label>
    <input id="pw" type="password" placeholder="请输入控制台密码" autocomplete="current-password" autofocus required />
    <button id="btn" type="submit">进入控制台</button>
    <div class="err" id="err"></div>
  </form>
  <script>
    const f = document.getElementById('f');
    const pw = document.getElementById('pw');
    const btn = document.getElementById('btn');
    const err = document.getElementById('err');
    f.addEventListener('submit', async (e) => {
      e.preventDefault();
      err.textContent = '';
      btn.disabled = true;
      try {
        const res = await fetch('/api/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ password: pw.value }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          err.textContent = data.error || '密码错误或请求被拒绝';
          btn.disabled = false;
          pw.select();
          return;
        }
        window.location.reload();
      } catch (ex) {
        err.textContent = '网络异常，请重试';
        btn.disabled = false;
      }
    });
  </script>
</body>
</html>"""
    return html.encode("utf-8")


def make_handler(state: HubState):

    class HubRequestHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def _active_node(self, qs: dict[str, list[str]]) -> tuple[str, dict[str, Any] | None]:
            nid = (self.headers.get("X-Harness-Node") or (qs.get("node") or [""])[0] or "local").strip()
            if not nid or nid == "local":
                return "local", None
            return nid, get_node_by_id(nid)

        def _proxy_to_remote_console(self, node: dict[str, Any], method: str) -> None:
            host = str(node.get("host") or "").strip().replace("http://", "").replace("https://", "").rstrip("/")
            port = int(node.get("port") or 8788)
            parsed_fwd = urllib.parse.urlparse(self.path)
            fwd_params = [
                (k, v)
                for k, v in urllib.parse.parse_qsl(parsed_fwd.query, keep_blank_values=True)
                if k != "node"
            ]
            fwd_query = urllib.parse.urlencode(fwd_params)
            fwd_path = f"{parsed_fwd.path}?{fwd_query}" if fwd_query else parsed_fwd.path
            target_url = f"http://{host}:{port}{fwd_path}"
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length) if length > 0 else None
            if method == "POST" and parsed_fwd.path in (
                "/api/git/publish",
                "/api/git/batch-publish",
                "/api/git/push",
                "/api/git/pull",
                "/api/git/batch",
                "/api/cloud-sync/git-clone",
            ):
                try:
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    if isinstance(payload, dict):
                        creds = load_git_providers()
                        if any(str((creds.get(k) or {}).get("token") or "").strip() for k in ("github", "gitee")):
                            payload["_provider_creds"] = creds
                            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                except Exception:
                    pass
            headers: dict[str, str] = {}
            if self.headers.get("Content-Type"):
                headers["Content-Type"] = self.headers["Content-Type"]
            req = urllib.request.Request(target_url, data=body, headers=headers, method=method)
            try:
                with _DIRECT_OPENER.open(req, timeout=60) as resp:
                    resp_body = resp.read()
                    self.send_response(resp.status)
                    self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json; charset=utf-8"))
                    self.send_header("Content-Length", str(len(resp_body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(resp_body)
            except urllib.error.HTTPError as he:
                err_body = he.read()
                self.send_response(he.code)
                self.send_header("Content-Type", he.headers.get("Content-Type", "application/json; charset=utf-8"))
                self.send_header("Content-Length", str(len(err_body)))
                self.end_headers()
                self.wfile.write(err_body)
            except Exception as e:
                self._send_json(
                    {"error": f"远程 Harness 控制台 ({node.get('name', host)}) 连接失败: {e}"},
                    status=502,
                )

        def _active_context(self, node_id: str, node: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any], Path | None]:
            if node_id == "local" or not node:
                vdir = get_cloud_vault_dir()
                if vdir is not None:
                    state.index = build_cloud_vault_index(vdir)
                return state.cfg, state.index, None
            ncfg = build_node_hub_config(node_id, node)
            nidx = load_node_cached_index(node_id) or _empty_index()
            return ncfg, nidx, get_node_dir(node_id) / "token_cache.json"

        def _find_in_index(self, idx: dict[str, Any], kind: str, key_or_id: str) -> dict[str, Any] | None:
            if kind == "conv":
                for c in idx.get("conversations", []):
                    if c.get("uid") == key_or_id:
                        return c
                return None
            pk = path_key(key_or_id)
            for p in idx.get("projects", []):
                if p.get("id") == key_or_id or p.get("path_key") == pk or p.get("path") == key_or_id:
                    return p
            return None

        def _serve_from_dir(self, base_dir: Path, rel_path: str, spa_fallback: bool = False) -> None:
            rel_path = rel_path.lstrip("/") or "index.html"
            if ".." in rel_path:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            fp = (base_dir / rel_path).resolve()
            if not str(fp).startswith(str(base_dir.resolve())) or not fp.is_file():
                if spa_fallback and (base_dir / "index.html").is_file():
                    fp = (base_dir / "index.html").resolve()
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
            ctype, _ = mimetypes.guess_type(str(fp))
            ctype = ctype or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            data = fp.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, obj: Any, status: int = 200, set_cookies: list[str] | None = None) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for ck in set_cookies or []:
                self.send_header("Set-Cookie", ck)
            self.end_headers()
            self.wfile.write(data)

        def _is_authenticated(self) -> bool:
            pw = _get_auth_password()
            if not pw:
                return True
            if self.client_address and _is_trusted_tailscale_client(self.client_address[0]):
                return True
            auth_hdr = (self.headers.get("Authorization") or "").strip()
            if auth_hdr.lower().startswith("bearer "):
                token = auth_hdr[7:].strip()
                if token and hmac.compare_digest(token, pw):
                    return True
            raw_cookie = self.headers.get("Cookie") or ""
            if raw_cookie:
                try:
                    c = SimpleCookie()
                    c.load(raw_cookie)
                    if "hh_session" in c and _verify_session_cookie(c["hh_session"].value):
                        return True
                except Exception:
                    pass
            return False

        def _handle_auth_or_block(self, path: str, method: str) -> bool:
            pw = _get_auth_password()
            if path == "/api/auth/status" and method == "GET":
                self._send_json({"ok": True, "auth_required": bool(pw), "authenticated": self._is_authenticated()})
                return True
            if path == "/api/auth/login" and method == "POST":
                if not pw:
                    self._send_json({"ok": True, "auth_required": False})
                    return True
                ip = self.client_address[0] if self.client_address else "unknown"
                if _is_rate_limited(ip):
                    self._send_json({"ok": False, "error": "尝试次数过多，请 60 秒后重试"}, status=429)
                    return True
                body = self._read_json_body()
                cand = str(body.get("password") or "")
                if cand and hmac.compare_digest(cand, pw):
                    _clear_login_failures(ip)
                    tok = _sign_session_cookie()
                    ck = f"hh_session={tok}; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000"
                    self._send_json({"ok": True}, set_cookies=[ck])
                else:
                    _record_login_failure(ip)
                    self._send_json({"ok": False, "error": "密码错误"}, status=401)
                return True
            if path == "/api/auth/logout" and method == "POST":
                self._send_json({"ok": True}, set_cookies=["hh_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"])
                return True

            if not pw or self._is_authenticated():
                return False

            if path == "/api/health" and method == "GET":
                self._send_json({"ok": True, "auth_required": True})
                return True
            if path.startswith("/api/") or path == "/mcp":
                self._send_json({"error": "请先登录验证", "auth_required": True}, status=401)
                return True
            body = _render_login_html()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return True

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_OPTIONS(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/mcp" or parsed.path.startswith("/api/"):
                self.send_response(HTTPStatus.NO_CONTENT)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Harness-Node")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_PUT(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if self._handle_auth_or_block(parsed.path, "PUT"):
                return
            qs = urllib.parse.parse_qs(parsed.query)
            _, node = self._active_node(qs)
            if node and node.get("mode") == "harness_console" and not parsed.path.startswith("/api/nodes"):
                self._proxy_to_remote_console(node, "PUT")
                return
            self._send_json({"error": f"Unknown PUT endpoint: {parsed.path}"}, status=404)

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if self._handle_auth_or_block(parsed.path, "DELETE"):
                return
            qs = urllib.parse.parse_qs(parsed.query)
            if handle_nodes_delete(self, state, parsed.path, qs):
                return
            _, node = self._active_node(qs)
            if node and node.get("mode") == "harness_console" and not parsed.path.startswith("/api/nodes"):
                self._proxy_to_remote_console(node, "DELETE")
                return
            self._send_json({"error": f"Unknown DELETE endpoint: {parsed.path}"}, status=404)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                if self._handle_auth_or_block(path, "GET"):
                    return
                if handle_agent_bootstrap_get(self, state, path):
                    return
                if handle_nodes_get(self, state, path):
                    return
                if path == "/api/git/providers":
                    self._send_json({"ok": True, "providers": sanitize_git_providers(load_git_providers())})
                    return
                if handle_mcp_get(self, state, path):
                    return
                if handle_tasks_get(self, state, path, qs):
                    return

                node_id, node = self._active_node(qs)
                if node_id != "local" and not node:
                    self._send_json({"error": f"远程节点不存在: {node_id}"}, status=404)
                    return
                if node and node.get("mode") == "harness_console" and path.startswith("/api/"):
                    self._proxy_to_remote_console(node, "GET")
                    return
                if handle_runner_get(self, state, path):
                    return
                if handle_cloud_sync_get(self, state, path):
                    return

                active_cfg, active_index, token_cache_path = self._active_context(node_id, node)
                if handle_hub_get(
                    self,
                    state,
                    path,
                    qs,
                    node_id=node_id,
                    node=node,
                    active_cfg=active_cfg,
                    active_index=active_index,
                    token_cache_path=token_cache_path,
                ):
                    return

                if path.startswith("/api/"):
                    self._send_json({"error": f"Unknown API endpoint: {path}"}, status=404)
                    return
                if (STUDIO_DIST_DIR / "index.html").is_file():
                    self._serve_from_dir(STUDIO_DIST_DIR, path, spa_fallback=True)
                    return
                self._send_json({"error": "统一前端尚未构建，请在 studio/ 目录运行 npm run build"}, status=503)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                if self._handle_auth_or_block(path, "POST"):
                    return
                if handle_agent_bootstrap_post(self, state, path):
                    return
                if handle_nodes_post(self, state, path):
                    return
                if path in ("/api/git/providers", "/api/git/providers/test"):
                    if handle_git_post(self, state, path, self._read_json_body()):
                        return
                if handle_mcp_post(self, state, path):
                    return
                if path == "/api/tasks" or path.startswith("/api/tasks/"):
                    if handle_tasks_post(self, state, path, self._read_json_body()):
                        return

                node_id, node = self._active_node(qs)
                if node_id != "local" and not node:
                    self._send_json({"error": f"远程节点不存在: {node_id}"}, status=404)
                    return
                if node and node.get("mode") == "harness_console":
                    self._proxy_to_remote_console(node, "POST")
                    return

                body = self._read_json_body()
                if path == "/api/scan":
                    if node:
                        res = scan_remote_node(node_id)
                        self._send_json({"ok": True, "index": res["index"], "node": res["node"], "sync": res["sync"]})
                        return
                    self._send_json({"ok": True, "index": state.rescan()})
                    return

                if node and path not in ("/api/tokens/pricing", "/api/journal/rollback", "/api/sync/ag-codex"):
                    self._send_json(
                        {"error": f"远程节点「{node.get('name')}」当前通过远程代理同步快照浏览（只读安全保护）；如需原地修改对方项目/对话，请在对方电脑运行 Harness 控制台并用「远程控制台 (8788)」模式连接"},
                        status=400,
                    )
                    return

                if handle_projects_post(self, state, path, body):
                    return
                if handle_runner_post(self, state, path, body):
                    return
                if handle_conversations_post(self, state, path, body, node_id=node_id, node=node):
                    return
                if handle_git_post(self, state, path, body):
                    return
                if handle_cloud_sync_post(self, state, path, body):
                    return

                self._send_json({"error": f"Unknown API endpoint: {path}"}, status=404)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)

    return HubRequestHandler


class _ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"


def run_server(
    host: str = "127.0.0.1",
    port: int = 8788,
    open_browser: bool = True,
) -> None:
    state = HubState()
    start_runner_loop(state)
    handler_cls = make_handler(state)

    httpd = None
    bound_port = port
    for candidate in range(port, port + 20):
        try:
            httpd = _ExclusiveThreadingHTTPServer((host, candidate), handler_cls)
            bound_port = candidate
            break
        except OSError:
            continue
    if httpd is None:
        raise RuntimeError(f"无法绑定端口 {port}~{port + 19}")

    url = f"http://{host}:{bound_port}/"
    print(f"Harness Console : {url}  (唯一前端与后端入口)")

    if open_browser:
        import threading
        import webbrowser
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Harness Console...")
    finally:
        httpd.server_close()
