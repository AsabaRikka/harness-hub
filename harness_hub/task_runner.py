"""Node-local Codex CLI executor and Cloud Console auto-runner scheduler."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .cloud_vault import get_cloud_vault_dir
from .config import DATA_DIR
from .remote import get_node_by_id, load_node_cached_index
from .remote.store import _load_nodes_store
from .taskboard import (
    TaskValidationError,
    add_comment,
    claim_next_task,
    get_task,
    list_tasks,
    set_task_run_state,
    submit_for_review,
)

RUNNER_CONFIG_PATH = DATA_DIR / "task_runner.json"
_CONFIG_LOCK = threading.RLock()
_JOBS_LOCK = threading.RLock()
_LOCAL_EXEC_LOCK = threading.Lock()
_ACTIVE_LOCAL_TASK_ID: int | None = None

_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_CAP_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_VERSION_CACHE: tuple[float, str, str] | None = None  # (ts, path, ver)

_RUNNING_JOBS: dict[int, dict[str, Any]] = {}
_TASK_COOLDOWNS: dict[int, float] = {}
_LOOP_STARTED = False
_LOOP_LOCK = threading.Lock()

_QUOTA_RE = re.compile(
    r"(?:rate[_\s-]?limit|usage[_\s-]?limit|insufficient[_\s-]?quota|exceeded your current quota|\b429\b|too many requests|try again (?:in|at)|quota exceeded)",
    flags=re.I,
)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _default_runner_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "poll_interval_sec": 60,
        "max_concurrent": 1,
        "sandbox_mode": "workspace-write",
        "model": "",
        "timeout_sec": 900,
        "default_node_id": "",
        "paused_until": 0.0,
        "pause_reason": "",
        "last_tick_at": "",
        "last_error": "",
    }


def load_runner_config() -> dict[str, Any]:
    with _CONFIG_LOCK:
        cfg = _default_runner_config()
        if RUNNER_CONFIG_PATH.is_file():
            try:
                raw = json.loads(RUNNER_CONFIG_PATH.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(raw, dict):
                    cfg.update(raw)
            except Exception:
                pass
        cfg["poll_interval_sec"] = max(15, min(int(cfg.get("poll_interval_sec") or 60), 3600))
        cfg["max_concurrent"] = max(1, min(int(cfg.get("max_concurrent") or 1), 3))
        cfg["timeout_sec"] = max(60, min(int(cfg.get("timeout_sec") or 900), 3600))
        if cfg.get("sandbox_mode") not in ("read-only", "workspace-write", "danger-full-access"):
            cfg["sandbox_mode"] = "workspace-write"
        return cfg


def save_runner_config(patch: dict[str, Any]) -> dict[str, Any]:
    with _CONFIG_LOCK:
        cfg = load_runner_config()
        for key in (
            "enabled",
            "poll_interval_sec",
            "max_concurrent",
            "sandbox_mode",
            "model",
            "timeout_sec",
            "default_node_id",
            "paused_until",
            "pause_reason",
            "last_tick_at",
            "last_error",
        ):
            if key in patch:
                cfg[key] = patch[key]
        if patch.get("resume_pause"):
            cfg["paused_until"] = 0.0
            cfg["pause_reason"] = ""
            cfg["last_error"] = ""
        cfg["poll_interval_sec"] = max(15, min(int(cfg.get("poll_interval_sec") or 60), 3600))
        cfg["max_concurrent"] = max(1, min(int(cfg.get("max_concurrent") or 1), 3))
        cfg["timeout_sec"] = max(60, min(int(cfg.get("timeout_sec") or 900), 3600))
        if cfg.get("sandbox_mode") not in ("read-only", "workspace-write", "danger-full-access"):
            cfg["sandbox_mode"] = "workspace-write"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        RUNNER_CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return cfg


# ====================================================================
# Desktop Node-local Codex CLI detection & execution
# ====================================================================

def _find_codex_binary() -> str:
    found = shutil.which("codex")
    if found:
        return found
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            for cand in (Path(appdata) / "npm" / "codex.cmd", Path(appdata) / "npm" / "codex"):
                if cand.is_file():
                    return str(cand)
    else:
        for cand in (Path("/usr/local/bin/codex"), Path("/usr/bin/codex"), Path.home() / ".local" / "bin" / "codex"):
            if cand.is_file():
                return str(cand)
    return ""


def _build_codex_cmd(codex_bin: str, args: list[str]) -> list[str]:
    if os.name == "nt" and codex_bin.lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/d", "/c", codex_bin, *args]
    return [codex_bin, *args]


def _probe_codex_version(codex_bin: str) -> str:
    global _VERSION_CACHE
    now = time.time()
    if _VERSION_CACHE and _VERSION_CACHE[1] == codex_bin and (now - _VERSION_CACHE[0]) < 120:
        return _VERSION_CACHE[2]
    if not codex_bin:
        return ""
    try:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 5,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(_build_codex_cmd(codex_bin, ["--version"]), **kwargs)
        ver = (res.stdout or "").strip().splitlines()[0][:64] if res.stdout else ""
        _VERSION_CACHE = (now, codex_bin, ver)
        return ver
    except Exception:
        return ""


def get_local_runner_capabilities(state: Any = None) -> dict[str, Any]:
    codex_bin = _find_codex_binary()
    codex_ver = _probe_codex_version(codex_bin) if codex_bin else ""
    projects: list[dict[str, str]] = []
    if state and getattr(state, "index", None):
        for p in state.index.get("projects") or []:
            if not p.get("exists") or p.get("status") in ("archived", "quarantined"):
                continue
            projects.append(
                {
                    "id": str(p.get("id") or ""),
                    "folder_name": str(p.get("folder_name") or ""),
                    "display_name": str(p.get("display_name") or ""),
                    "path": str(p.get("path") or ""),
                }
            )
    return {
        "ok": True,
        "has_codex": bool(codex_bin),
        "codex_path": codex_bin,
        "codex_version": codex_ver,
        "busy": _ACTIVE_LOCAL_TASK_ID is not None,
        "active_task_id": _ACTIVE_LOCAL_TASK_ID,
        "platform": sys.platform,
        "projects": projects,
    }


def _resolve_local_project_dir(state: Any, payload: dict[str, Any]) -> str:
    explicit = str(payload.get("workspace_path") or "").strip()
    if explicit and os.path.isdir(explicit):
        return explicit

    candidates = [
        str(payload.get("project_id") or "").strip().lower(),
        str(payload.get("project_key") or "").strip().lower(),
    ]
    candidates = [c for c in candidates if c]

    def _search_in_index() -> str:
        if not state or not getattr(state, "index", None):
            return ""
        for p in state.index.get("projects") or []:
            if not p.get("exists") or p.get("status") in ("archived", "quarantined"):
                continue
            fields = [
                str(p.get("id") or "").strip().lower(),
                str(p.get("folder_name") or "").strip().lower(),
                str(p.get("display_name") or "").strip().lower(),
            ]
            for c in candidates:
                if c in fields and os.path.isdir(str(p.get("path") or "")):
                    return str(p["path"])
        return ""

    hit = _search_in_index()
    if not hit and state:
        try:
            state.rescan()
            hit = _search_in_index()
        except Exception:
            pass
    return hit


def _build_codex_prompt(task: dict[str, Any], comments: list[dict[str, Any]], proj_dir: str) -> str:
    parts = [
        f"你正在通过 Harness Hub 云端任务板自动执行任务 #{task.get('id')}。",
        f"- **项目目录**：`{proj_dir}`",
        f"- **任务标题**：{task.get('title')}",
        f"- **优先级**：{task.get('priority', 'P2')}",
    ]
    tags = task.get("tags") or []
    if tags:
        parts.append(f"- **标签**：{', '.join(str(t) for t in tags)}")
    desc = str(task.get("description") or "").strip()
    if desc:
        parts.extend(["", "## 任务说明与边界约束", desc])

    mem_file = Path(proj_dir) / ".harness" / "MEMORY.md"
    if mem_file.is_file():
        try:
            mem_lines = mem_file.read_text(encoding="utf-8", errors="ignore").splitlines()[:100]
            mem_text = "\n".join(mem_lines).strip()
            if mem_text:
                parts.extend(["", "## 项目共享记忆 (.harness/MEMORY.md)", mem_text])
        except Exception:
            pass

    if comments:
        parts.extend(["", "## 过往推进与人工反馈评论（请务必核对并响应最新打回意见）"])
        for c in comments[-8:]:
            who = str(c.get("author") or "user")
            ts = str(c.get("created_at") or "")
            body = str(c.get("body") or "").strip()
            if body:
                parts.append(f"- [{ts}] @{who}: {body}")

    parts.extend(
        [
            "",
            "## 执行与交接要求",
            "1. 在当前工作目录直接完成修改，并运行必要的编译或检查命令进行验证。",
            "2. **禁止自动执行 git commit / git push**，除非任务说明明确要求。",
            "3. 最终回复末尾**必须**附带如下 4 行结构化交接（每行严格保留英文前缀）：",
            "Done: <一句话说明本次完成了什么>",
            "Remaining: <还剩什么未完成；若无请写 无>",
            "Verified: <实际运行了什么检查命令及结果>",
            "Next step: <建议人工验收关注什么或下一步怎么做>",
        ]
    )
    return "\n".join(parts)


def _parse_handoff_lines(raw_text: str) -> dict[str, str]:
    parsed = {"done": "", "remaining": "", "verified": "", "next_step": ""}
    key_map = {
        "done": "done",
        "remaining": "remaining",
        "verified": "verified",
        "next step": "next_step",
        "next_step": "next_step",
    }
    for ln in (raw_text or "").splitlines():
        clean = ln.strip().lstrip("-* ").strip()
        if ":" not in clean and "：" not in clean:
            continue
        sep = ":" if ":" in clean else "："
        k, v = clean.split(sep, 1)
        mapped = key_map.get(k.strip().lower())
        if mapped and v.strip():
            parsed[mapped] = v.strip()[:400]

    if not parsed["done"]:
        lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
        summary = " ".join(lines[-4:])[:360] if lines else "Codex 执行完成"
        parsed["done"] = summary
    if not parsed["remaining"]:
        parsed["remaining"] = "无"
    if not parsed["verified"]:
        parsed["verified"] = "请结合控制台「查看对话」核验完整执行输出"
    if not parsed["next_step"]:
        parsed["next_step"] = "请在任务板点击「查看对话」或「通过验收」"
    return parsed


def execute_task_locally(state: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Run Codex CLI non-interactively on this machine for one cloud task."""
    global _ACTIVE_LOCAL_TASK_ID

    task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
    if not task:
        return {"ok": False, "error": "缺少 task 负载"}
    tid = int(task.get("id") or 0)

    proj_dir = _resolve_local_project_dir(state, {**task, **payload})
    if not proj_dir:
        return {
            "ok": False,
            "not_found_on_node": True,
            "error": f"本机未找到项目目录「{task.get('project_key') or task.get('project_id')}」",
        }

    codex_bin = _find_codex_binary()
    if not codex_bin:
        return {
            "ok": False,
            "no_codex": True,
            "error": "当前节点未检测到 codex CLI，请确认已全局安装 Codex CLI",
        }

    if not _LOCAL_EXEC_LOCK.acquire(blocking=False):
        return {
            "ok": False,
            "busy": True,
            "error": f"当前节点正在执行任务 #{_ACTIVE_LOCAL_TASK_ID}，请稍后再试",
        }

    _ACTIVE_LOCAL_TASK_ID = tid
    started = time.time()
    sandbox = str(payload.get("sandbox_mode") or "workspace-write")
    if sandbox not in ("read-only", "workspace-write", "danger-full-access"):
        sandbox = "workspace-write"
    model = str(payload.get("model") or "").strip()
    timeout_sec = max(60, min(int(payload.get("timeout_sec") or 900), 3600))
    comments = payload.get("comments") if isinstance(payload.get("comments"), list) else []
    prompt = _build_codex_prompt(task, comments, proj_dir)

    thread_id = ""
    raw_lines: list[str] = []
    last_message = ""
    timed_out = False
    quota_limited = False
    proc_err_msg = ""

    try:
        with tempfile.TemporaryDirectory(prefix=f"hh_codex_{tid}_") as td:
            out_msg_file = Path(td) / "last_message.txt"
            cli_args = [
                "exec",
                "--json",
                "--cd",
                proj_dir,
                "--skip-git-repo-check",
                "--sandbox",
                sandbox,
                "-o",
                str(out_msg_file),
            ]
            if model:
                cli_args.extend(["-m", model])
            cli_args.append("-")

            popen_kwargs: dict[str, Any] = {
                "stdin": subprocess.PIPE,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "cwd": proj_dir,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

            proc = subprocess.Popen(_build_codex_cmd(codex_bin, cli_args), **popen_kwargs)

            def _kill_on_timeout() -> None:
                nonlocal timed_out
                timed_out = True
                try:
                    proc.kill()
                except Exception:
                    pass

            timer = threading.Timer(timeout_sec, _kill_on_timeout)
            timer.daemon = True
            timer.start()

            def _feed_stdin() -> None:
                try:
                    if proc.stdin:
                        proc.stdin.write(prompt)
                        proc.stdin.close()
                except Exception:
                    pass

            feeder = threading.Thread(target=_feed_stdin, daemon=True)
            feeder.start()

            try:
                assert proc.stdout is not None
                for raw_ln in proc.stdout:
                    s = raw_ln.strip()
                    if not s:
                        continue
                    raw_lines.append(s)
                    if len(raw_lines) > 400:
                        raw_lines = raw_lines[-400:]
                    if _QUOTA_RE.search(s):
                        quota_limited = True
                    try:
                        ev = json.loads(s)
                        if isinstance(ev, dict):
                            if ev.get("thread_id"):
                                thread_id = str(ev["thread_id"])
                            elif isinstance(ev.get("thread"), dict) and ev["thread"].get("id"):
                                thread_id = str(ev["thread"]["id"])
                            if ev.get("type") in ("error", "turn.failed"):
                                err_obj = ev.get("error") or ev
                                if isinstance(err_obj, dict) and err_obj.get("message"):
                                    proc_err_msg = str(err_obj["message"])
                                elif ev.get("message"):
                                    proc_err_msg = str(ev["message"])
                    except Exception:
                        pass
                rc = proc.wait(timeout=15)
            finally:
                timer.cancel()

            if out_msg_file.is_file():
                last_message = out_msg_file.read_text(encoding="utf-8", errors="replace").strip()

        conv_uid = f"codex:{thread_id}" if thread_id else ""
        if conv_uid and state:
            try:
                state.rescan()
            except Exception:
                pass

        combined_err = " ".join([proc_err_msg, *raw_lines[-12:]])
        if _QUOTA_RE.search(combined_err):
            quota_limited = True

        duration = round(time.time() - started, 1)
        if timed_out:
            return {
                "ok": False,
                "conv_uid": conv_uid,
                "conv_title": f"[Task #{tid}] {task.get('title')}",
                "quota_limited": False,
                "duration_sec": duration,
                "error": f"Codex 执行超时（>{timeout_sec}s）",
            }
        if quota_limited and rc != 0:
            return {
                "ok": False,
                "conv_uid": conv_uid,
                "conv_title": f"[Task #{tid}] {task.get('title')}",
                "quota_limited": True,
                "duration_sec": duration,
                "error": proc_err_msg or "Codex 额度/速率限制触发，自动进入冷却等待",
            }
        if rc != 0 and not last_message:
            tail = " | ".join(raw_lines[-4:])[:360]
            return {
                "ok": False,
                "conv_uid": conv_uid,
                "conv_title": f"[Task #{tid}] {task.get('title')}",
                "quota_limited": quota_limited,
                "duration_sec": duration,
                "error": proc_err_msg or f"Codex 退出码 {rc}: {tail or '无详细输出'}",
            }

        handoff = _parse_handoff_lines(last_message)
        return {
            "ok": True,
            "conv_uid": conv_uid,
            "conv_title": f"[Task #{tid}] {task.get('title')}",
            "done": handoff["done"],
            "remaining": handoff["remaining"],
            "verified": handoff["verified"],
            "next_step": handoff["next_step"],
            "raw_last_message": last_message[:3000],
            "duration_sec": duration,
            "quota_limited": False,
        }
    except Exception as exc:
        return {
            "ok": False,
            "conv_uid": f"codex:{thread_id}" if thread_id else "",
            "quota_limited": quota_limited,
            "duration_sec": round(time.time() - started, 1),
            "error": str(exc),
        }
    finally:
        _ACTIVE_LOCAL_TASK_ID = None
        _LOCAL_EXEC_LOCK.release()


# ====================================================================
# Cloud Master Scheduler & Remote Node Dispatch
# ====================================================================

def _probe_node_capabilities(state: Any, node_id: str, node: dict[str, Any] | None, *, force: bool = False) -> dict[str, Any]:
    now = time.time()
    if not force and node_id in _CAP_CACHE and (now - _CAP_CACHE[node_id][0]) < 15:
        return _CAP_CACHE[node_id][1]

    if node_id == "local":
        caps = get_local_runner_capabilities(state)
        info = {
            "id": "local",
            "name": "服务器" if get_cloud_vault_dir() else "本机",
            "online": True,
            "has_codex": bool(caps.get("has_codex")),
            "codex_version": str(caps.get("codex_version") or ""),
            "busy": bool(caps.get("busy")),
            "active_task_id": caps.get("active_task_id"),
            "projects": caps.get("projects") or [],
        }
        _CAP_CACHE[node_id] = (now, info)
        return info

    if not node:
        return {"id": node_id, "name": node_id, "online": False, "has_codex": False, "codex_version": "", "busy": False}

    host = str(node.get("host") or "").strip().replace("http://", "").replace("https://", "").rstrip("/")
    port = int(node.get("port") or 8788)
    base_info = {
        "id": node_id,
        "name": str(node.get("name") or host),
        "host": host,
        "port": port,
        "online": False,
        "has_codex": False,
        "codex_version": "",
        "busy": False,
        "active_task_id": None,
        "projects": [],
    }
    if node.get("mode") != "harness_console" or not host:
        _CAP_CACHE[node_id] = (now, base_info)
        return base_info

    try:
        with _DIRECT_OPENER.open(f"http://{host}:{port}/api/runner/capabilities", timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            if isinstance(data, dict) and data.get("ok"):
                base_info["online"] = True
                base_info["has_codex"] = bool(data.get("has_codex"))
                base_info["codex_version"] = str(data.get("codex_version") or "")
                base_info["busy"] = bool(data.get("busy"))
                base_info["active_task_id"] = data.get("active_task_id")
                base_info["projects"] = data.get("projects") or []
    except Exception:
        pass
    _CAP_CACHE[node_id] = (now, base_info)
    return base_info


def _node_has_project(state: Any, node_cap: dict[str, Any], task: dict[str, Any]) -> bool:
    targets = {
        str(task.get("project_id") or "").strip().lower(),
        str(task.get("project_key") or "").strip().lower(),
    }
    targets.discard("")
    if not targets:
        return False

    projs = node_cap.get("projects") or []
    if not projs:
        if node_cap["id"] == "local" and state and getattr(state, "index", None):
            projs = state.index.get("projects") or []
        else:
            cached = load_node_cached_index(node_cap["id"]) or {}
            projs = cached.get("projects") or []

    for p in projs:
        if p.get("status") in ("archived", "quarantined") or not p.get("exists", True):
            continue
        fields = {
            str(p.get("id") or "").strip().lower(),
            str(p.get("folder_name") or "").strip().lower(),
            str(p.get("display_name") or "").strip().lower(),
        }
        if targets & fields:
            return True
    return False


def get_runner_status(state: Any, *, force_probe: bool = False) -> dict[str, Any]:
    cfg = load_runner_config()
    node_caps: list[dict[str, Any]] = []
    if get_cloud_vault_dir() is None:
        node_caps.append(_probe_node_capabilities(state, "local", None, force=force_probe))

    for n in _load_nodes_store().get("nodes") or []:
        if n.get("mode") == "harness_console":
            node_caps.append(_probe_node_capabilities(state, str(n["id"]), n, force=force_probe))

    with _JOBS_LOCK:
        running = list(_RUNNING_JOBS.values())

    now = time.time()
    paused_remaining = max(0, int((cfg.get("paused_until") or 0) - now))
    return {
        "ok": True,
        "config": {**cfg, "paused_remaining_sec": paused_remaining},
        "running_jobs": running,
        "nodes": [{k: v for k, v in nc.items() if k != "projects"} for nc in node_caps],
    }


def _pick_execution_node(state: Any, task: dict[str, Any], preferred_node_id: str = "") -> dict[str, Any]:
    cfg = load_runner_config()
    explicit_id = (preferred_node_id or task.get("target_node_id") or "").strip()
    default_id = str(cfg.get("default_node_id") or "").strip()

    candidates: list[dict[str, Any]] = []
    if get_cloud_vault_dir() is None:
        candidates.append(_probe_node_capabilities(state, "local", None, force=True))
    for n in _load_nodes_store().get("nodes") or []:
        if n.get("mode") == "harness_console":
            candidates.append(_probe_node_capabilities(state, str(n["id"]), n, force=True))

    if explicit_id:
        match = next((c for c in candidates if c["id"] == explicit_id), None)
        if not match or not match.get("online"):
            raise TaskValidationError(f"指定的执行节点「{explicit_id}」当前离线或不存在")
        if not match.get("has_codex"):
            raise TaskValidationError(f"执行节点「{match.get('name')}」未检测到 codex CLI")
        if match.get("busy"):
            raise TaskValidationError(f"执行节点「{match.get('name')}」正在执行其他任务，请稍候")
        return match

    scored: list[tuple[int, dict[str, Any]]] = []
    for c in candidates:
        if not c.get("online") or not c.get("has_codex") or c.get("busy"):
            continue
        score = 0
        if _node_has_project(state, c, task):
            score += 100
        if default_id and c["id"] == default_id:
            score += 20
        scored.append((score, c))

    if not scored:
        raise TaskValidationError("没有在线且安装了 Codex CLI 的空闲桌面节点可执行该任务")
    scored.sort(key=lambda x: -x[0])
    return scored[0][1]


def _run_remote_and_settle(state: Any, task: dict[str, Any], node_cap: dict[str, Any], cfg: dict[str, Any]) -> None:
    tid = int(task["id"])
    nid = str(node_cap["id"])
    nname = str(node_cap.get("name") or nid)
    assignee = f"codex@{nname}"

    try:
        full_task = get_task(tid)
        payload = {
            "task": full_task,
            "comments": full_task.get("comments") or [],
            "sandbox_mode": cfg.get("sandbox_mode", "workspace-write"),
            "model": cfg.get("model", ""),
            "timeout_sec": int(cfg.get("timeout_sec") or 900),
        }

        if nid == "local":
            res = execute_task_locally(state, payload)
        else:
            host = str(node_cap["host"])
            port = int(node_cap.get("port") or 8788)
            req = urllib.request.Request(
                f"http://{host}:{port}/api/runner/exec",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            timeout = int(cfg.get("timeout_sec") or 900) + 30
            with _DIRECT_OPENER.open(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode("utf-8", errors="ignore"))

        conv_uid = str((res or {}).get("conv_uid") or "")
        conv_title = str((res or {}).get("conv_title") or f"[Task #{tid}] {task.get('title')}")

        if res and res.get("ok"):
            submit_for_review(
                tid,
                done=str(res.get("done") or "Codex 执行完成"),
                remaining=str(res.get("remaining") or "无"),
                verified=str(res.get("verified") or "见执行日志"),
                next_step=str(res.get("next_step") or "等待人工验收"),
                assignee=assignee,
                conv_uid=conv_uid,
                node_id=nid,
                conv_title=conv_title,
            )
            _TASK_COOLDOWNS.pop(tid, None)
            save_runner_config({"last_error": ""})
            return

        err_msg = str((res or {}).get("error") or "未知执行失败")
        is_quota = bool((res or {}).get("quota_limited"))
        if is_quota:
            cooldown_sec = 900
            save_runner_config(
                {
                    "paused_until": time.time() + cooldown_sec,
                    "pause_reason": err_msg[:200],
                    "last_error": err_msg[:200],
                }
            )
            set_task_run_state(tid, "quota_paused", err_msg, reset_status="todo")
            add_comment(
                tid,
                f"检测到 Codex 额度/限流，任务已退回「待办」并进入 15 分钟自动冷却：{err_msg}",
                author=assignee,
                conv_uid=conv_uid,
                node_id=nid,
                conv_title=conv_title,
            )
        else:
            _TASK_COOLDOWNS[tid] = time.time() + 300
            save_runner_config({"last_error": err_msg[:200]})
            set_task_run_state(tid, "failed", err_msg, reset_status="todo")
            add_comment(
                tid,
                f"自动执行失败，任务已退回「待办」：{err_msg}",
                author=assignee,
                conv_uid=conv_uid,
                node_id=nid,
                conv_title=conv_title,
            )
    except Exception as exc:
        err_msg = str(exc)
        _TASK_COOLDOWNS[tid] = time.time() + 300
        save_runner_config({"last_error": err_msg[:200]})
        try:
            set_task_run_state(tid, "failed", err_msg, reset_status="todo")
            add_comment(tid, f"调度节点执行异常，任务已退回「待办」：{err_msg}", author=assignee)
        except Exception:
            pass
    finally:
        _CAP_CACHE.pop(nid, None)
        with _JOBS_LOCK:
            _RUNNING_JOBS.pop(tid, None)


def dispatch_task_async(
    state: Any,
    *,
    task_id: int | None = None,
    node_id: str = "",
    triggered_by: str = "manual",
) -> dict[str, Any]:
    """Claim one todo task (or specific backlog/todo task on manual click) and dispatch it to Codex."""
    cfg = load_runner_config()
    with _JOBS_LOCK:
        if len(_RUNNING_JOBS) >= int(cfg.get("max_concurrent") or 1):
            raise TaskValidationError("已有任务正在执行中（已达并发上限），请等待当前任务完成")

    if task_id is not None:
        t = get_task(int(task_id))
        if t["status"] == "backlog" and triggered_by == "manual":
            from .taskboard import update_task
            t = update_task(t["id"], {"status": "todo"}, expected_version=t["version"])
        elif t["status"] != "todo":
            raise TaskValidationError(f"任务 #{t['id']} 当前处于「{t['status']}」，仅待办/暂存任务可派发执行")
        if t.get("human_only") and triggered_by != "manual":
            raise TaskValidationError(f"任务 #{t['id']} 为人工保留任务")
        if t.get("is_blocked"):
            raise TaskValidationError(f"任务 #{t['id']} 正在等待前置任务 {t['blocking_ids']} 完成")
    else:
        tb = list_tasks(status="todo", include_closed=False, human_only=False, limit=100)
        now = time.time()
        eligible = [
            item
            for item in tb.get("tasks") or []
            if not item.get("is_blocked")
            and int(item["id"]) not in _RUNNING_JOBS
            and _TASK_COOLDOWNS.get(int(item["id"]), 0) <= now
        ]
        if not eligible:
            raise TaskValidationError("当前没有符合自动派发条件的待办任务")
        t = eligible[0]

    tid = int(t["id"])
    with _JOBS_LOCK:
        if tid in _RUNNING_JOBS:
            raise TaskValidationError(f"任务 #{tid} 正在执行中")

    node_cap = _pick_execution_node(state, t, preferred_node_id=node_id)
    nname = str(node_cap.get("name") or node_cap["id"])

    claimed = claim_next_task(task_id=tid, assignee=f"codex@{nname}")
    running_task = set_task_run_state(tid, "running", "")

    job_info = {
        "task_id": tid,
        "title": claimed["title"],
        "project_key": claimed["project_key"],
        "node_id": node_cap["id"],
        "node_name": nname,
        "triggered_by": triggered_by,
        "started_at": _now_iso(),
    }
    with _JOBS_LOCK:
        _RUNNING_JOBS[tid] = job_info

    th = threading.Thread(
        target=_run_remote_and_settle,
        args=(state, running_task, node_cap, cfg),
        daemon=True,
        name=f"hh-runner-{tid}",
    )
    th.start()
    return {"task": running_task, "job": job_info, "node": node_cap}


def start_runner_loop(state: Any) -> None:
    """Start the singleton background polling loop for automated Codex dispatch."""
    global _LOOP_STARTED
    with _LOOP_LOCK:
        if _LOOP_STARTED:
            return
        _LOOP_STARTED = True

    def _loop() -> None:
        last_attempt_ts = 0.0
        while True:
            time.sleep(10.0)
            try:
                cfg = load_runner_config()
                if not cfg.get("enabled"):
                    continue
                now = time.time()
                if float(cfg.get("paused_until") or 0) > now:
                    continue
                if (now - last_attempt_ts) < int(cfg.get("poll_interval_sec") or 60):
                    continue
                with _JOBS_LOCK:
                    if len(_RUNNING_JOBS) >= int(cfg.get("max_concurrent") or 1):
                        continue
                last_attempt_ts = now
                save_runner_config({"last_tick_at": _now_iso()})
                dispatch_task_async(state, task_id=None, triggered_by="auto_loop")
            except TaskValidationError:
                pass
            except Exception as exc:
                try:
                    save_runner_config({"last_error": str(exc)[:200]})
                except Exception:
                    pass

    th = threading.Thread(target=_loop, daemon=True, name="hh-cloud-task-runner")
    th.start()
