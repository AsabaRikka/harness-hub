"""One-click GitHub & Gitee publishing engine (credentials, repo API, and full init->commit->push flow)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .git_manager import (
    _run_git,
    get_git_summary,
    git_commit_all,
    git_init_repo,
    git_push,
    git_set_remote,
    is_git_repo,
)
from .paths import normalize_path
from .registry import update_project_metadata

GIT_PROVIDERS_PATH = DATA_DIR / "git_providers.json"
_PROVIDERS_LOCK = threading.RLock()

SUPPORTED_PROVIDERS = ("github", "gitee")


def _default_providers() -> dict[str, Any]:
    return {
        "github": {
            "token": "",
            "username": "",
            "email": "",
            "default_private": True,
        },
        "gitee": {
            "token": "",
            "username": "",
            "email": "",
            "default_private": True,
        },
    }


def load_git_providers() -> dict[str, Any]:
    """Load saved GitHub / Gitee credentials from DATA_DIR/git_providers.json."""
    with _PROVIDERS_LOCK:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        base = _default_providers()
        if not GIT_PROVIDERS_PATH.is_file():
            return base
        try:
            raw = json.loads(GIT_PROVIDERS_PATH.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(raw, dict):
                for prov in SUPPORTED_PROVIDERS:
                    if isinstance(raw.get(prov), dict):
                        base[prov] = {**base[prov], **raw[prov]}
        except Exception:
            pass
        return base


def _mask_token(tok: str) -> str:
    s = (tok or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}••••{s[-4:]}"


def sanitize_git_providers(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    src = cfg if cfg is not None else load_git_providers()
    out: dict[str, Any] = {}
    for prov in SUPPORTED_PROVIDERS:
        p = src.get(prov) or {}
        tok = str(p.get("token") or "").strip()
        out[prov] = {
            "has_token": bool(tok),
            "token_masked": _mask_token(tok),
            "username": str(p.get("username") or "").strip(),
            "email": str(p.get("email") or "").strip(),
            "default_private": bool(p.get("default_private", True)),
        }
    return out


def save_git_providers(updates: dict[str, Any]) -> dict[str, Any]:
    """Merge provider updates into git_providers.json while preserving existing tokens unless cleared."""
    with _PROVIDERS_LOCK:
        cur = load_git_providers()
        for prov in SUPPORTED_PROVIDERS:
            u = updates.get(prov)
            if not isinstance(u, dict):
                continue
            item = cur[prov]
            if u.get("clear_token"):
                item["token"] = ""
            elif isinstance(u.get("token"), str) and u["token"].strip():
                item["token"] = u["token"].strip()
            if "username" in u:
                item["username"] = str(u.get("username") or "").strip()
            if "email" in u:
                item["email"] = str(u.get("email") or "").strip()
            if "default_private" in u:
                item["default_private"] = bool(u.get("default_private", True))

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        GIT_PROVIDERS_PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            if os.name != "nt":
                os.chmod(GIT_PROVIDERS_PATH, 0o600)
        except OSError:
            pass
        return cur


def resolve_provider_cred(
    provider: str,
    injected_creds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prov = (provider or "").strip().lower()
    if prov not in SUPPORTED_PROVIDERS:
        raise ValueError(f"不支持的托管平台: {provider}（仅支持 github / gitee）")
    if isinstance(injected_creds, dict) and isinstance(injected_creds.get(prov), dict):
        inj = injected_creds[prov]
        if str(inj.get("token") or "").strip():
            return dict(inj)
    return dict(load_git_providers()[prov])


def _parse_http_err(he: urllib.error.HTTPError) -> tuple[int, dict[str, Any]]:
    err_raw = he.read().decode("utf-8", errors="replace")
    try:
        obj = json.loads(err_raw) if err_raw.strip() else {}
    except Exception:
        obj = {"message": err_raw[:300]}
    return int(he.code), obj if isinstance(obj, dict) else {"message": str(obj)}


def _is_ssl_verify_error(exc: BaseException) -> bool:
    if isinstance(exc, ssl.SSLCertVerificationError):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, ssl.SSLCertVerificationError):
        return True
    msg = f"{exc} {reason or ''}".upper()
    return "CERTIFICATE_VERIFY_FAILED" in msg or "CERTIFICATE VERIFY FAILED" in msg


def _api_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 20.0,
) -> tuple[int, dict[str, Any]]:
    req_headers = {"User-Agent": "Harness-Hub/1.0", **(headers or {})}
    data_bytes = None
    if payload is not None:
        data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")

    contexts: list[ssl.SSLContext | None] = [None]
    try:
        import certifi
        contexts.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    contexts.append(ssl._create_unverified_context())

    last_err: Exception | None = None
    for idx, ctx in enumerate(contexts):
        req = urllib.request.Request(url, data=data_bytes, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                obj = json.loads(raw) if raw.strip() else {}
                return int(resp.status), obj if isinstance(obj, dict) else {"data": obj}
        except urllib.error.HTTPError as he:
            return _parse_http_err(he)
        except urllib.error.URLError as ue:
            last_err = ue
            if _is_ssl_verify_error(ue) and idx + 1 < len(contexts):
                continue
            raise
    assert last_err is not None
    raise last_err


def test_git_provider(
    provider: str,
    *,
    token: str = "",
    persist_profile: bool = True,
    injected_creds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate token against GitHub or Gitee API and return resolved account identity."""
    prov = (provider or "").strip().lower()
    cred = resolve_provider_cred(prov, injected_creds=injected_creds)
    tok = (token or cred.get("token") or "").strip()
    if not tok:
        raise ValueError(f"请先配置 {prov.upper()} Personal Access Token")

    if prov == "github":
        code, obj = _api_json(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {tok}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        if code != 200:
            msg = str(obj.get("message") or f"HTTP {code}")
            if code in (401, 403):
                raise ValueError(f"GitHub Token 鉴权失败（{msg}），请检查是否具备 repo 权限")
            raise RuntimeError(f"GitHub 接口请求失败 ({code}): {msg}")
        username = str(obj.get("login") or "").strip()
        email = str(obj.get("email") or "").strip()
        name = str(obj.get("name") or username).strip()
        html_url = str(obj.get("html_url") or f"https://github.com/{username}")
        if not username:
            raise RuntimeError("无法从 GitHub API 获取用户名")
    else:
        q = urllib.parse.urlencode({"access_token": tok})
        code, obj = _api_json(f"https://gitee.com/api/v5/user?{q}")
        if code != 200:
            msg = str(obj.get("message") or f"HTTP {code}")
            if code in (401, 403):
                raise ValueError(f"Gitee 私人令牌鉴权失败（{msg}），请检查是否勾选 projects 权限")
            raise RuntimeError(f"Gitee 接口请求失败 ({code}): {msg}")
        username = str(obj.get("login") or "").strip()
        email = str(obj.get("email") or "").strip()
        name = str(obj.get("name") or username).strip()
        html_url = str(obj.get("html_url") or f"https://gitee.com/{username}")
        if not username:
            raise RuntimeError("无法从 Gitee API 获取用户名")

    if persist_profile and not injected_creds:
        save_git_providers(
            {
                prov: {
                    **({"token": tok} if token.strip() else {}),
                    "username": username,
                    **({"email": email} if email else {}),
                }
            }
        )

    return {
        "ok": True,
        "provider": prov,
        "username": username,
        "name": name,
        "email": email,
        "html_url": html_url,
    }


def sanitize_repo_slug(folder_name: str, display_name: str = "") -> str:
    """Derive a clean, unique ASCII GitHub/Gitee repository slug from project/folder name."""
    raw = (folder_name or display_name or "project").strip()
    ascii_tokens = re.findall(r"[A-Za-z0-9]+", raw)
    had_non_ascii = any(ord(ch) > 127 for ch in raw)
    joined = "-".join(ascii_tokens)
    joined = re.sub(r"-{2,}", "-", joined).strip("-._")
    digest = hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:6]

    if not joined or len(joined) < 2:
        return f"harness-proj-{digest}"
    if had_non_ascii:
        # Append short deterministic hash when Chinese characters were stripped so distinct folders don't collide
        return f"{joined[:58]}-{digest}"
    return joined[:70]


def create_or_get_remote_repo(
    provider: str,
    *,
    token: str,
    owner: str,
    repo_slug: str,
    display_name: str = "",
    description: str = "",
    private: bool = True,
) -> dict[str, Any]:
    """Create a remote repository on GitHub/Gitee or fetch existing one cleanly if already present."""
    prov = (provider or "").strip().lower()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", (repo_slug or "").strip()).strip("-._")
    if not slug or len(slug) < 2:
        raise ValueError("仓库英文标识 (slug) 至少需要 2 个英文/数字字符")

    desc = (description or display_name or slug).strip()[:200]

    if prov == "github":
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        code, obj = _api_json(
            "https://api.github.com/user/repos",
            method="POST",
            headers=headers,
            payload={
                "name": slug,
                "description": desc,
                "private": bool(private),
                "auto_init": False,
            },
        )
        if code in (200, 201):
            return {
                "created": True,
                "existed": False,
                "repo_slug": str(obj.get("name") or slug),
                "clone_url": str(obj.get("clone_url") or f"https://github.com/{owner}/{slug}.git"),
                "html_url": str(obj.get("html_url") or f"https://github.com/{owner}/{slug}"),
            }
        # Handle already-exists (422)
        if code == 422:
            g_code, g_obj = _api_json(
                f"https://api.github.com/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(slug)}",
                headers=headers,
            )
            if g_code == 200 and g_obj.get("clone_url"):
                return {
                    "created": False,
                    "existed": True,
                    "repo_slug": str(g_obj.get("name") or slug),
                    "clone_url": str(g_obj["clone_url"]),
                    "html_url": str(g_obj.get("html_url") or f"https://github.com/{owner}/{slug}"),
                }
        errs = obj.get("errors")
        detail = str(obj.get("message") or "")
        if isinstance(errs, list) and errs:
            detail = f"{detail}: {errs[0]}"
        raise RuntimeError(f"GitHub 创建仓库失败 ({code}): {detail}")

    # Gitee API v5
    code, obj = _api_json(
        "https://gitee.com/api/v5/user/repos",
        method="POST",
        payload={
            "access_token": token,
            "name": (display_name or slug)[:100],
            "path": slug,
            "description": desc,
            "private": bool(private),
            "auto_init": False,
        },
    )
    if code in (200, 201):
        hurl = str(obj.get("html_url") or f"https://gitee.com/{owner}/{slug}").rstrip("/")
        return {
            "created": True,
            "existed": False,
            "repo_slug": str(obj.get("path") or slug),
            "clone_url": hurl if hurl.endswith(".git") else f"{hurl}.git",
            "html_url": hurl.removesuffix(".git"),
        }
    if code in (422, 400):
        q = urllib.parse.urlencode({"access_token": token})
        g_code, g_obj = _api_json(
            f"https://gitee.com/api/v5/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(slug)}?{q}",
        )
        if g_code == 200 and (g_obj.get("html_url") or g_obj.get("path")):
            hurl = str(g_obj.get("html_url") or f"https://gitee.com/{owner}/{slug}")
            return {
                "created": False,
                "existed": True,
                "repo_slug": str(g_obj.get("path") or slug),
                "clone_url": hurl.rstrip("/") if hurl.endswith(".git") else f"{hurl.rstrip('/')}.git",
                "html_url": hurl.removesuffix(".git"),
            }
    raise RuntimeError(f"Gitee 创建仓库失败 ({code}): {obj.get('message') or obj}")


def build_git_auth_args(
    remote_url: str,
    injected_creds: dict[str, Any] | None = None,
) -> list[str]:
    """Return ephemeral `-c http.<base>.extraHeader=Authorization: Basic ...` args without modifying .git/config."""
    url = (remote_url or "").strip()
    low = url.lower()
    if low.startswith("https://github.com/"):
        cred = resolve_provider_cred("github", injected_creds=injected_creds)
        tok = str(cred.get("token") or "").strip()
        if not tok:
            return []
        b64 = base64.b64encode(f"x-access-token:{tok}".encode("utf-8")).decode("ascii")
        return [
            "-c",
            "credential.helper=",
            "-c",
            f"http.https://github.com/.extraHeader=Authorization: Basic {b64}",
        ]
    if low.startswith("https://gitee.com/"):
        cred = resolve_provider_cred("gitee", injected_creds=injected_creds)
        tok = str(cred.get("token") or "").strip()
        user = str(cred.get("username") or "").strip() or "oauth2"
        if not tok:
            return []
        b64 = base64.b64encode(f"{user}:{tok}".encode("utf-8")).decode("ascii")
        return [
            "-c",
            "credential.helper=",
            "-c",
            f"http.https://gitee.com/.extraHeader=Authorization: Basic {b64}",
        ]
    return []


def _ensure_local_git_identity(proj_path: str, username: str, email: str, provider: str) -> None:
    rc_n, out_n, _ = _run_git(proj_path, ["config", "--get", "user.name"], timeout=4)
    if rc_n != 0 or not out_n.strip():
        _run_git(proj_path, ["config", "user.name", username or "HarnessUser"], timeout=4)
    rc_e, out_e, _ = _run_git(proj_path, ["config", "--get", "user.email"], timeout=4)
    if rc_e != 0 or not out_e.strip():
        fallback_email = email or (
            f"{username or 'user'}@users.noreply.github.com"
            if provider == "github"
            else f"{username or 'user'}@users.noreply.gitee.com"
        )
        _run_git(proj_path, ["config", "user.email", fallback_email], timeout=4)


def publish_project_to_provider(
    proj: dict[str, Any],
    provider: str,
    *,
    repo_slug: str = "",
    description: str = "",
    private: bool | None = None,
    commit_message: str = "",
    commit_dirty: bool = True,
    injected_creds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Full end-to-end pipeline: init -> .gitignore -> commit -> create remote repo -> bind origin -> push."""
    prov = (provider or "").strip().lower()
    if prov not in SUPPORTED_PROVIDERS:
        raise ValueError(f"不支持的平台: {provider}")

    proj_path = normalize_path(proj.get("path") or "")
    if not proj_path or not os.path.isdir(proj_path):
        raise ValueError(f"项目目录不存在: {proj_path}")

    display_name = str(proj.get("display_name") or proj.get("folder_name") or Path(proj_path).name).strip()
    cred = resolve_provider_cred(prov, injected_creds=injected_creds)
    token = str(cred.get("token") or "").strip()
    if not token:
        raise ValueError(f"尚未配置 {prov.upper()} Token，请先点击「GitHub / Gitee 账号」保存并验证令牌")

    owner = str(cred.get("username") or "").strip()
    email = str(cred.get("email") or "").strip()
    if not owner:
        prof = test_git_provider(prov, token=token, persist_profile=True, injected_creds=injected_creds)
        owner = prof["username"]
        email = email or prof.get("email", "")

    use_private = bool(cred.get("default_private", True) if private is None else private)
    slug = (repo_slug or "").strip() or sanitize_repo_slug(proj.get("folder_name") or Path(proj_path).name, display_name)
    steps: list[str] = []

    # 1. Init git repository & smart .gitignore if needed
    initialized = False
    if not is_git_repo(proj_path):
        git_init_repo(proj_path, create_gitignore=True, initial_commit=False)
        initialized = True
        steps.append("已初始化 Git 仓库 (main) 并生成防膨胀 .gitignore")

    _ensure_local_git_identity(proj_path, owner, email, prov)

    # 2. Check HEAD & dirty status; commit cleanly so push always has a branch & ref
    rc_head, _, _ = _run_git(proj_path, ["rev-parse", "--verify", "HEAD"], timeout=5)
    has_head = rc_head == 0
    summary = get_git_summary(proj_path)

    if not has_head and summary["dirty_count"] == 0:
        readme_p = Path(proj_path) / "README.md"
        if not readme_p.exists():
            readme_p.write_text(f"# {display_name}\n\nInitialized & published via Harness Hub.\n", encoding="utf-8")
            steps.append("目录为空，已自动创建初始 README.md")
        summary = get_git_summary(proj_path)

    committed = False
    if (not has_head) or (commit_dirty and summary["dirty_count"] > 0):
        msg = (commit_message or "").strip() or (
            "chore: initial commit via Harness Hub" if not has_head else f"chore: sync snapshot {time.strftime('%Y-%m-%d %H:%M')}"
        )
        git_commit_all(proj_path, message=msg)
        committed = True
        steps.append(f"已完成本地提交 ({msg[:36]})")

    # 3. Create or reuse remote repository via GitHub / Gitee API
    repo_info = create_or_get_remote_repo(
        prov,
        token=token,
        owner=owner,
        repo_slug=slug,
        display_name=display_name,
        description=description or str(proj.get("summary") or display_name),
        private=use_private,
    )
    clone_url = repo_info["clone_url"]
    html_url = repo_info["html_url"]
    if repo_info["created"]:
        steps.append(f"已在 {prov.upper()} 创建{'私有' if use_private else '公开'}仓库 {owner}/{repo_info['repo_slug']}")
    else:
        steps.append(f"复用 {prov.upper()} 已有仓库 {owner}/{repo_info['repo_slug']}")

    # 4. Bind clean origin (no token embedded) & save metadata
    git_set_remote(proj_path, clone_url, name="origin")
    steps.append(f"已绑定远程仓库 origin → {clone_url}")

    summary_after = get_git_summary(proj_path)
    branch = summary_after.get("branch") or "main"
    try:
        meta_upd = {
            "git_remote_url": clone_url,
            "git_branch": branch,
            ("github_url" if prov == "github" else "gitee_url"): clone_url,
        }
        update_project_metadata(
            proj_path,
            meta_upd,
            sync_to_folder=os.path.isdir(proj_path),
        )
    except Exception:
        pass

    # 5. Push using ephemeral Basic Auth header
    auth_args = build_git_auth_args(clone_url, injected_creds=injected_creds)
    push_res = git_push(proj_path, remote="origin", auth_args=auth_args)
    steps.append(f"已推送分支 {push_res['branch']} 至 {prov.upper()}")

    return {
        "ok": True,
        "provider": prov,
        "owner": owner,
        "repo_slug": repo_info["repo_slug"],
        "repo_url": clone_url,
        "web_url": html_url,
        "branch": push_res["branch"],
        "private": use_private,
        "initialized": initialized,
        "committed": committed,
        "repo_created": bool(repo_info["created"]),
        "repo_existed": bool(repo_info["existed"]),
        "pushed": True,
        "steps": steps,
    }


def parse_git_remote_repo(remote_url: str) -> tuple[str, str, str] | None:
    """Parse GitHub/Gitee HTTPS or SSH remote URL into (provider, owner, repo)."""
    raw = (remote_url or "").strip().rstrip("/")
    if not raw:
        return None
    m = re.match(r"^(?:https?://)?([^/]+)/([^/]+)/([^/]+)$", raw, flags=re.I)
    if not m:
        m = re.match(r"^git@([^:]+):([^/]+)/([^/]+)$", raw, flags=re.I)
    if not m:
        return None
    host = m.group(1).lower()
    owner = m.group(2).strip()
    repo = m.group(3).strip()
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if "github.com" in host:
        return "github", owner, repo
    if "gitee.com" in host:
        return "gitee", owner, repo
    return None


def fetch_open_issues(
    provider: str,
    owner: str,
    repo: str,
    *,
    limit: int = 30,
    injected_creds: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Fetch open issues from GitHub or Gitee using saved provider credentials (read-only)."""
    prov = (provider or "").strip().lower()
    if prov not in SUPPORTED_PROVIDERS:
        raise ValueError(f"不支持的平台: {provider}（仅支持 github / gitee）")
    clean_owner = (owner or "").strip()
    clean_repo = (repo or "").strip()
    if clean_repo.lower().endswith(".git"):
        clean_repo = clean_repo[:-4]
    if not clean_owner or not clean_repo:
        raise ValueError("缺少仓库 owner / repo 名称")

    cred = resolve_provider_cred(prov, injected_creds=injected_creds)
    tok = str(cred.get("token") or "").strip()
    cap = max(1, min(int(limit or 30), 100))

    if prov == "github":
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        url = (
            f"https://api.github.com/repos/{urllib.parse.quote(clean_owner)}/"
            f"{urllib.parse.quote(clean_repo)}/issues?state=open&per_page={cap}"
        )
        code, obj = _api_json(url, headers=headers)
        if code != 200:
            raise RuntimeError(f"GitHub Issues 获取失败 ({code}): {obj.get('message') or '请检查仓库地址或 Token 权限'}")
        items = obj.get("data") if isinstance(obj.get("data"), list) else []
        issues: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict) or "pull_request" in it:
                continue
            labels = [
                str(lb.get("name") or "").strip()
                for lb in (it.get("labels") or [])
                if isinstance(lb, dict) and lb.get("name")
            ]
            issues.append(
                {
                    "number": int(it.get("number") or 0),
                    "title": str(it.get("title") or "").strip(),
                    "body": str(it.get("body") or "").strip(),
                    "html_url": str(it.get("html_url") or "").strip(),
                    "labels": labels,
                    "created_at": str(it.get("created_at") or "").strip(),
                }
            )
        return issues

    qs: dict[str, Any] = {"state": "open", "per_page": cap}
    if tok:
        qs["access_token"] = tok
    url = (
        f"https://gitee.com/api/v5/repos/{urllib.parse.quote(clean_owner)}/"
        f"{urllib.parse.quote(clean_repo)}/issues?{urllib.parse.urlencode(qs)}"
    )
    code, obj = _api_json(url)
    if code != 200:
        raise RuntimeError(f"Gitee Issues 获取失败 ({code}): {obj.get('message') or '请检查仓库地址或 Token 权限'}")
    items = obj.get("data") if isinstance(obj.get("data"), list) else []
    issues = []
    for it in items:
        if not isinstance(it, dict):
            continue
        labels = [
            str(lb.get("name") or "").strip()
            for lb in (it.get("labels") or [])
            if isinstance(lb, dict) and lb.get("name")
        ]
        issues.append(
            {
                "number": str(it.get("number") or ""),
                "title": str(it.get("title") or "").strip(),
                "body": str(it.get("body") or "").strip(),
                "html_url": str(it.get("html_url") or "").strip(),
                "labels": labels,
                "created_at": str(it.get("created_at") or "").strip(),
            }
        )
    return issues

