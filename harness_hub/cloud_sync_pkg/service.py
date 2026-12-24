"""High-level SSH/SFTP cloud sync operations and Git clone helper."""

from __future__ import annotations

import json
import os
import posixpath
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from ..config import load_config
from ..paths import normalize_path
from .bundle import build_project_cloud_bundle, restore_project_cloud_bundle
from .config_ssh import (
    _open_sftp,
    _read_remote_index,
    _sftp_makedirs,
    _sftp_put_atomic,
    _write_remote_index,
    load_cloud_config,
    save_cloud_config,
)
from .helpers import (
    _detect_git_remote,
    _detect_provider_urls,
    _now_str,
    _project_cloud_slug,
    norm_path,
    pkey,
)

def list_remote_cloud_projects(
    cfg: dict[str, Any],
    local_idx: dict[str, Any],
    cloud_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    client, sftp, remote_dir, meta = _open_sftp(cloud_cfg)
    try:
        idx_obj = _read_remote_index(sftp, remote_dir)
        by_folder_lower: dict[str, dict[str, Any]] = {}
        by_slug: dict[str, dict[str, Any]] = {}
        for p in local_idx.get("projects") or []:
            ppath = str(p.get("path") or "")
            if not ppath or ppath.startswith("cloud://"):
                continue
            fn = (p.get("folder_name") or "").lower()
            if fn and fn not in by_folder_lower:
                by_folder_lower[fn] = p
            slug_k = _project_cloud_slug(p.get("folder_name") or "", p.get("id") or "")
            by_slug[slug_k] = p

        projects_list: list[dict[str, Any]] = []
        for slug, item in (idx_obj.get("projects") or {}).items():
            if not isinstance(item, dict):
                continue
            lp = by_slug.get(slug) or by_folder_lower.get(str(item.get("folder_name") or "").lower())
            local_exists = bool(lp and lp.get("exists"))
            local_path = str(lp.get("path") or "") if lp else ""
            local_has_git = bool(
                local_path
                and (
                    os.path.isfile(os.path.join(local_path, ".git", "HEAD"))
                    or os.path.isfile(os.path.join(local_path, ".git"))
                )
            )
            r_url = str(item.get("git_remote_url") or (lp.get("git_remote_url") if lp else "") or "")
            gh_url = str(item.get("github_url") or (lp.get("github_url") if lp else "") or "")
            gt_url = str(item.get("gitee_url") or (lp.get("gitee_url") if lp else "") or "")
            if r_url:
                if "github.com" in r_url.lower() and not gh_url:
                    gh_url = r_url
                elif "gitee.com" in r_url.lower() and not gt_url:
                    gt_url = r_url
            projects_list.append(
                {
                    **item,
                    "slug": slug,
                    "github_url": gh_url,
                    "gitee_url": gt_url,
                    "local_exists": local_exists,
                    "local_path": local_path,
                    "local_has_git": local_has_git,
                    "local_conv_count": int(lp.get("conversation_count") or 0) if lp else 0,
                    "local_project_id": str(lp.get("id") or "") if lp else "",
                }
            )
        projects_list.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        return {
            "ok": True,
            **meta,
            "updated_at": idx_obj.get("updated_at") or "",
            "projects": projects_list,
        }
    finally:
        try:
            sftp.close()
        except Exception:
            pass
        client.close()


def push_projects_to_cloud(
    cfg: dict[str, Any],
    local_idx: dict[str, Any],
    project_ids: list[str],
    cloud_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    proj_by_id = {p["id"]: p for p in (local_idx.get("projects") or [])}
    selected = [proj_by_id[pid] for pid in dict.fromkeys(project_ids) if pid in proj_by_id]
    if not selected:
        raise ValueError("请先选择至少一个有效的本地项目")

    client, sftp, remote_dir, meta = _open_sftp(cloud_cfg)
    try:
        idx_obj = _read_remote_index(sftp, remote_dir)
        remote_projs = idx_obj.setdefault("projects", {})
        pushed: list[dict[str, Any]] = []
        errors: list[str] = []

        with tempfile.TemporaryDirectory(prefix="hh_cloud_push_") as td:
            td_path = Path(td)
            for p in selected:
                pname = p.get("display_name") or p.get("folder_name") or p["id"]
                try:
                    zip_path = td_path / f"{p['id']}.zip"
                    manifest = build_project_cloud_bundle(cfg, local_idx, p, zip_path)
                    slug = manifest["slug"]
                    rem_proj_dir = posixpath.join(remote_dir, "projects", slug)
                    _sftp_makedirs(sftp, rem_proj_dir)

                    man_file = td_path / f"{slug}_manifest.json"
                    man_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                    _sftp_put_atomic(sftp, man_file, posixpath.join(rem_proj_dir, "manifest.json"))
                    _sftp_put_atomic(sftp, zip_path, posixpath.join(rem_proj_dir, "bundle.zip"))

                    remote_projs[slug] = manifest
                    pushed.append(manifest)
                except Exception as exc:
                    errors.append(f"{pname}: {exc}")

        if pushed:
            _write_remote_index(sftp, remote_dir, idx_obj)
            save_cloud_config({"last_push_at": _now_str()})

        return {
            "ok": True,
            **meta,
            "pushed_count": len(pushed),
            "failed_count": len(errors),
            "pushed": pushed,
            "errors": errors,
        }
    finally:
        try:
            sftp.close()
        except Exception:
            pass
        client.close()


def pull_projects_from_cloud(
    cfg: dict[str, Any],
    slugs: list[str],
    *,
    target_root: str = "",
    target_harnesses: list[str] | None = None,
    create_empty_dir: bool = True,
    cloud_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    unique_slugs = [str(s).strip() for s in dict.fromkeys(slugs) if str(s).strip()]
    if not unique_slugs:
        raise ValueError("请先选择至少一个云端项目")

    client, sftp, remote_dir, meta = _open_sftp(cloud_cfg)
    try:
        pulled: list[dict[str, Any]] = []
        errors: list[str] = []
        with tempfile.TemporaryDirectory(prefix="hh_cloud_pull_") as td:
            td_path = Path(td)
            for slug in unique_slugs:
                rem_zip = posixpath.join(remote_dir, "projects", slug, "bundle.zip")
                local_zip = td_path / f"{slug}.zip"
                try:
                    sftp.get(rem_zip, str(local_zip))
                    res = restore_project_cloud_bundle(
                        cfg,
                        local_zip,
                        target_root=target_root,
                        target_harnesses=target_harnesses,
                        create_empty_dir=create_empty_dir,
                    )
                    pulled.append(res)
                except Exception as exc:
                    errors.append(f"{slug}: {exc}")

        if pulled:
            save_cloud_config({"last_pull_at": _now_str()})

        return {
            "ok": True,
            **meta,
            "pulled_count": len(pulled),
            "failed_count": len(errors),
            "pulled": pulled,
            "errors": errors,
        }
    finally:
        try:
            sftp.close()
        except Exception:
            pass
        client.close()


def delete_remote_cloud_projects(
    slugs: list[str],
    cloud_cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    unique_slugs = [str(s).strip() for s in dict.fromkeys(slugs) if str(s).strip()]
    if not unique_slugs:
        raise ValueError("请先选择至少一个云端项目")

    client, sftp, remote_dir, meta = _open_sftp(cloud_cfg)
    try:
        idx_obj = _read_remote_index(sftp, remote_dir)
        remote_projs = idx_obj.setdefault("projects", {})
        deleted = 0
        for slug in unique_slugs:
            rem_proj_dir = posixpath.join(remote_dir, "projects", slug)
            for fn in ("manifest.json", "bundle.zip"):
                try:
                    sftp.remove(posixpath.join(rem_proj_dir, fn))
                except OSError:
                    pass
            try:
                sftp.rmdir(rem_proj_dir)
            except OSError:
                pass
            if remote_projs.pop(slug, None) is not None:
                deleted += 1
        _write_remote_index(sftp, remote_dir, idx_obj)
        return {"ok": True, **meta, "deleted_count": deleted}
    finally:
        try:
            sftp.close()
        except Exception:
            pass
        client.close()


def git_clone_into_project(
    proj_path: str,
    git_url: str,
    branch: str = "",
    *,
    provider: str = "",
    target_root: str = "",
    root_group: str = "",
    folder_name: str = "",
    injected_creds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Initialize & pull a GitHub/Gitee repo cleanly into a local folder (auto-creating missing dirs & injecting auth)."""
    raw_path = (proj_path or "").strip()
    if raw_path.startswith("cloud://"):
        raise ValueError("当前选中节点为「服务器」云库，请先在左上角切换到目标电脑（如 DESKTOP-3QLLIBL）后再拉取代码")
    if not raw_path and target_root.strip() and folder_name.strip():
        rg = root_group.strip() if root_group.strip() in ("Project Directory", "Working Directory") else "Project Directory"
        raw_path = str(Path(normalize_path(target_root.strip())) / rg / folder_name.strip())

    norm_p = normalize_path(raw_path)
    if not norm_p or norm_p.startswith("cloud://"):
        raise ValueError("请先选择具体的本机/远程电脑并确认项目目录有效")

    url = (git_url or "").strip()
    if not url or url.startswith("-") or any(ch in url for ch in ("\n", "\r", "\x00")):
        raise ValueError("无效的 GitHub / Gitee 仓库地址")

    from .git_publish import build_git_auth_args
    from .journal import _rmtree_readonly
    from .registry import update_project_metadata

    Path(norm_p).mkdir(parents=True, exist_ok=True)
    git_dir = Path(norm_p) / ".git"
    had_git = (git_dir / "HEAD").is_file() or git_dir.is_file()
    if not had_git and git_dir.is_dir():
        _rmtree_readonly(git_dir)

    auth_args = build_git_auth_args(url, injected_creds=injected_creds)
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"

    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": 120,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def _run_git(args: list[str], with_auth: bool = False) -> subprocess.CompletedProcess[str]:
        cmd = ["git", "-C", norm_p, *(auth_args if with_auth else []), *args]
        res = subprocess.run(cmd, **kwargs)
        if res.returncode != 0 and with_auth and os.name == "nt":
            err_low = f"{res.stderr}\n{res.stdout}".lower()
            if "unable to get local issuer certificate" in err_low or "ssl certificate problem" in err_low:
                res = subprocess.run(
                    ["git", "-C", norm_p, "-c", "http.sslBackend=schannel", *auth_args, *args],
                    **kwargs,
                )
        return res

    if not had_git:
        r_init = _run_git(["init"])
        if r_init.returncode != 0:
            raise RuntimeError(f"git init 失败: {(r_init.stderr or r_init.stdout).strip()}")

    try:
        fetch_remote = "origin"
        if not had_git:
            r_rem = _run_git(["remote", "add", "origin", url])
            if r_rem.returncode != 0:
                raise RuntimeError(f"git remote add 失败: {(r_rem.stderr or r_rem.stdout).strip()}")
        else:
            r_get = _run_git(["remote", "get-url", "origin"])
            if r_get.returncode != 0:
                _run_git(["remote", "add", "origin", url])
            elif (r_get.stdout or "").strip().lower() != url.lower():
                prov_rem = (
                    provider.strip().lower()
                    if provider.strip().lower() in ("github", "gitee")
                    else ("github" if "github.com" in url.lower() else "gitee" if "gitee.com" in url.lower() else "upstream")
                )
                if _run_git(["remote", "get-url", prov_rem]).returncode == 0:
                    _run_git(["remote", "set-url", prov_rem, url])
                else:
                    _run_git(["remote", "add", prov_rem, url])
                fetch_remote = prov_rem

        r_fetch = _run_git(["fetch", fetch_remote], with_auth=True)
        if r_fetch.returncode != 0:
            raise RuntimeError(f"git fetch 失败（请检查仓库地址或账号 Token 权限）: {(r_fetch.stderr or r_fetch.stdout).strip()}")

        # Determine remote branch to checkout / merge
        chosen_branch = (branch or "").strip()
        prefix = f"{fetch_remote}/"
        r_refs = _run_git(["for-each-ref", "--format=%(refname:short)", f"refs/remotes/{fetch_remote}"])
        remote_branches = [
            b[len(prefix) :]
            for b in (r_refs.stdout or "").splitlines()
            if b.startswith(prefix) and b != f"{fetch_remote}/HEAD"
        ]
        if chosen_branch and chosen_branch not in remote_branches:
            chosen_branch = ""
        if not chosen_branch:
            r_sym = _run_git(["symbolic-ref", f"refs/remotes/{fetch_remote}/HEAD"])
            if r_sym.returncode == 0 and "/" in (r_sym.stdout or ""):
                cand = (r_sym.stdout or "").strip().rsplit("/", 1)[-1]
                if cand in remote_branches:
                    chosen_branch = cand
        if not chosen_branch:
            for pref in ("main", "master"):
                if pref in remote_branches:
                    chosen_branch = pref
                    break
        if not chosen_branch and remote_branches:
            chosen_branch = remote_branches[0]

        if not chosen_branch:
            raise RuntimeError("远程仓库为空（尚无任何分支提交）")

        if not had_git:
            r_co = _run_git(["checkout", "-B", chosen_branch, "--track", f"{fetch_remote}/{chosen_branch}"])
            if r_co.returncode != 0 and "would be overwritten by checkout" in (r_co.stderr or ""):
                # Remote repo tracks files created during cloud session bootstrap (e.g. .harness/project.json, MEMORY.md).
                # Temporarily move local .harness/ (or conflicting untracked files) aside, checkout cleanly, then merge back.
                h_local = Path(norm_p) / ".harness"
                with tempfile.TemporaryDirectory(prefix="hh_co_bak_") as bak_td:
                    bak_harness = Path(bak_td) / ".harness"
                    had_bak_harness = False
                    if h_local.is_dir():
                        shutil.move(str(h_local), str(bak_harness))
                        had_bak_harness = True
                    r_co = _run_git(["checkout", "-B", chosen_branch, "--track", f"{fetch_remote}/{chosen_branch}"])
                    if r_co.returncode == 0 and had_bak_harness:
                        h_local.mkdir(parents=True, exist_ok=True)
                        for src_f in bak_harness.iterdir():
                            dst_f = h_local / src_f.name
                            if not dst_f.exists():
                                shutil.move(str(src_f), str(dst_f))
                            elif src_f.name == "MEMORY.md" and src_f.is_file() and dst_f.is_file():
                                if src_f.stat().st_size > dst_f.stat().st_size:
                                    shutil.copy2(str(src_f), str(dst_f))
                    elif r_co.returncode != 0 and had_bak_harness and not h_local.exists():
                        shutil.move(str(bak_harness), str(h_local))
            if r_co.returncode != 0:
                raise RuntimeError(f"git checkout 失败: {(r_co.stderr or r_co.stdout).strip()}")
        else:
            r_cur = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
            cur_branch = (r_cur.stdout or "").strip() if r_cur.returncode == 0 else ""
            if cur_branch != chosen_branch:
                r_sw = _run_git(["checkout", chosen_branch])
                if r_sw.returncode != 0:
                    r_sw2 = _run_git(["checkout", "-B", chosen_branch, "--track", f"{fetch_remote}/{chosen_branch}"])
                    if r_sw2.returncode != 0:
                        raise RuntimeError(f"切换分支失败: {(r_sw2.stderr or r_sw2.stdout).strip()}")
            r_ff = _run_git(["merge", "--ff-only", f"{fetch_remote}/{chosen_branch}"])
            if r_ff.returncode != 0:
                raise RuntimeError(f"本地分支与远端存在分歧或未提交改动，请到「Git 管理」手动合并/提交后再拉取: {(r_ff.stderr or r_ff.stdout).strip()}")

        # Exclude .harness/ locally so pulled memories don't dirty git status
        excl = Path(norm_p) / ".git" / "info" / "exclude"
        excl.parent.mkdir(parents=True, exist_ok=True)
        existing_excl = excl.read_text(encoding="utf-8", errors="ignore") if excl.is_file() else ""
        if ".harness/" not in existing_excl:
            sep = "" if (not existing_excl or existing_excl.endswith("\n")) else "\n"
            excl.write_text(existing_excl + sep + ".harness/\n", encoding="utf-8")

        inferred_prov = (
            provider.strip().lower()
            if provider.strip().lower() in ("github", "gitee")
            else ("github" if "github.com" in url.lower() else "gitee" if "gitee.com" in url.lower() else "")
        )
        try:
            meta_upd: dict[str, Any] = {"git_remote_url": url, "git_branch": chosen_branch}
            if inferred_prov == "github":
                meta_upd["github_url"] = url
            elif inferred_prov == "gitee":
                meta_upd["gitee_url"] = url
            update_project_metadata(norm_p, meta_upd, sync_to_folder=True)
        except Exception:
            pass

        return {
            "ok": True,
            "path": norm_p,
            "git_remote_url": url,
            "branch": chosen_branch,
            "provider": inferred_prov,
        }
    except Exception:
        if not had_git and git_dir.exists():
            try:
                _rmtree_readonly(git_dir)
            except Exception:
                shutil.rmtree(str(git_dir), ignore_errors=True)
        raise
