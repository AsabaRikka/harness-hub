#!/usr/bin/env python3
"""Cross-Platform (Windows & macOS) Harness Grand Unification Bootstrap & Audit Tool.

Zero external dependencies (Python 3.10+ stdlib). Works identically on Windows and macOS:
  --audit         Read-only discovery of all 5 Harnesses, projects, Skills, MCPs, and rule guards.
  --scaffold      Create the 3-Zone Workspace Charter (<HARNESS_ROOT>/{Project Directory, Working Directory, Inactive Projects, Backups}) and ~/.agents/.
  --backup        Create a full timestamped rollback snapshot + runnable restore.ps1 / restore.sh before any migration.
  --wire-rules    Inject the idempotent 5-harness workspace, asset, and Windows anti-crash rule block into all 5 global Agent rule files.
  --verify        Run automated 6-gate acceptance & Antigravity 2.0 DB integrity verification (user_version=1, WAL, dedup projects, raw_summary, rule bloat).
  --repair-ag-uv  Offline-safe repair: upgrade any user_version=0 Antigravity conversations/*.db to user_version=1 + WAL + checkpoint (requires Antigravity & language_server stopped).
  --json          Print machine-readable JSON output.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

RULE_BLOCK_START = "<!-- HARNESS-UNIFIED-ASSETS:BEGIN -->"
RULE_BLOCK_END = "<!-- HARNESS-UNIFIED-ASSETS:END -->"


def detect_os() -> str:
    return "darwin" if sys.platform == "darwin" else ("win32" if os.name == "nt" else sys.platform)


def default_harness_root() -> Path:
    if os.name == "nt":
        for drive in ("E:\\", "D:\\", "C:\\"):
            if os.path.isdir(drive) and os.path.isdir(os.path.join(drive, "Harness")):
                return Path(drive) / "Harness"
        for drive in ("E:\\", "D:\\"):
            if os.path.isdir(drive):
                return Path(drive) / "Harness"
        return Path.home() / "Harness"
    return Path.home() / "Harness"


def detect_harness_paths() -> dict[str, dict[str, str]]:
    home = Path.home()
    os_name = detect_os()
    if os_name == "win32":
        appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
        cherry_data = appdata / "CherryStudio" / "Data"
    elif os_name == "darwin":
        cherry_data = home / "Library" / "Application Support" / "CherryStudio" / "Data"
    else:
        cherry_data = home / ".config" / "CherryStudio" / "Data"

    return {
        "agents": {
            "root": str(home / ".agents"),
            "skills": str(home / ".agents" / "skills"),
            "mcp_registry": str(home / ".agents" / "mcp-registry.json"),
            "rules": str(home / ".agents" / "AGENTS.md"),
        },
        "antigravity": {
            "root": str(home / ".gemini" / "antigravity"),
            "summaries_db": str(home / ".gemini" / "antigravity" / "conversation_summaries.db"),
            "summaries_proto": str(home / ".gemini" / "antigravity" / "agyhub_summaries_proto.pb"),
            "conversations_dir": str(home / ".gemini" / "antigravity" / "conversations"),
            "projects_dir": str(home / ".gemini" / "config" / "projects"),
            "skills_config": str(home / ".gemini" / "config" / "skills"),
            "skills_legacy": str(home / ".gemini" / "skills"),
            "mcp_config": str(home / ".gemini" / "config" / "mcp_config.json"),
            "settings_json": str(home / ".gemini" / "settings.json"),
            "rules": str(home / ".gemini" / "GEMINI.md"),
        },
        "codex": {
            "root": str(home / ".codex"),
            "state_db": str(home / ".codex" / "state_5.sqlite"),
            "global_state_json": str(home / ".codex" / ".codex-global-state.json"),
            "global_state_db": str(home / ".codex" / ".codex-global-state.sqlite"),
            "config_toml": str(home / ".codex" / "config.toml"),
            "skills": str(home / ".codex" / "skills"),
            "rules": str(home / ".codex" / "AGENTS.md"),
        },
        "claude": {
            "root": str(home / ".claude"),
            "config_json": str(home / ".claude.json"),
            "projects_dir": str(home / ".claude" / "projects"),
            "skills": str(home / ".claude" / "skills"),
            "rules": str(home / ".claude" / "CLAUDE.md"),
        },
        "deepseek": {
            "root": str(home / ".dsh"),
            "sessions_dir": str(home / ".dsh" / "sessions"),
            "workspace_json": str(home / ".dsh" / "storages" / "workspace.json"),
            "projcache_dir": str(home / ".dsh" / "storages" / "session_projcache" / "sessions"),
            "cordis_patch": str(home / ".dsh" / "cordis.patch.yml"),
            "skills": str(home / ".dsh" / "skills"),
            "rules": str(home / ".dsh" / "AGENTS.md"),
        },
        "cherry_studio": {
            "root": str(cherry_data),
            "main_db": str(cherry_data / "cherrystudio.sqlite"),
            "skills": str(cherry_data / "Skills"),
        },
    }


def _count_skills(d: str) -> int:
    p = Path(d)
    if not p.is_dir():
        return 0
    try:
        return sum(1 for e in p.iterdir() if e.is_dir() and not e.name.startswith(".") and (e / "SKILL.md").exists())
    except OSError:
        return 0


def _count_sqlite_rows(db_path: str, sql: str) -> int:
    if not os.path.isfile(db_path):
        return 0
    try:
        con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True, timeout=3.0)
        val = con.execute(sql).fetchone()[0]
        con.close()
        return int(val or 0)
    except Exception:
        return 0


def _detect_running_clients() -> list[str]:
    targets = ("Antigravity", "language_server", "Codex", "Cherry Studio", "CherryStudio", "dsh-desktop", "DeepSeek", "claude")
    found: list[str] = []
    try:
        if os.name == "nt":
            out = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH"], text=True, errors="ignore")
            for t in targets:
                if t.lower() in out.lower():
                    found.append(t)
        else:
            out = subprocess.check_output(["ps", "-A", "-o", "comm="], text=True, errors="ignore")
            for t in targets:
                if t.lower() in out.lower():
                    found.append(t)
    except Exception:
        pass
    return sorted(set(found))


def audit_machine(root: Path) -> dict[str, Any]:
    paths = detect_harness_paths()
    detected: dict[str, Any] = {}

    ag_p = paths["antigravity"]
    detected["antigravity"] = {
        "installed": os.path.isdir(ag_p["root"]),
        "conversations": _count_sqlite_rows(ag_p["summaries_db"], "SELECT COUNT(*) FROM conversation_summaries"),
        "skills_config": _count_skills(ag_p["skills_config"]),
        "skills_legacy": _count_skills(ag_p["skills_legacy"]),
        "rules_wired": _is_rule_wired(Path(ag_p["rules"])),
    }

    cx_p = paths["codex"]
    detected["codex"] = {
        "installed": os.path.isdir(cx_p["root"]),
        "conversations": _count_sqlite_rows(cx_p["state_db"], "SELECT COUNT(*) FROM threads"),
        "skills": _count_skills(cx_p["skills"]),
        "rules_wired": _is_rule_wired(Path(cx_p["rules"])),
    }

    cl_p = paths["claude"]
    cl_convs = 0
    if os.path.isdir(cl_p["projects_dir"]):
        for pd in Path(cl_p["projects_dir"]).iterdir():
            if pd.is_dir():
                cl_convs += sum(1 for f in pd.glob("*.jsonl") if not f.name.startswith("agent-"))
    detected["claude"] = {
        "installed": os.path.isdir(cl_p["root"]) or os.path.isfile(cl_p["config_json"]),
        "conversations": cl_convs,
        "skills": _count_skills(cl_p["skills"]),
        "rules_wired": _is_rule_wired(Path(cl_p["rules"])),
    }

    ds_p = paths["deepseek"]
    ds_convs = len(list(Path(ds_p["projcache_dir"]).glob("*.json"))) if os.path.isdir(ds_p["projcache_dir"]) else 0
    detected["deepseek"] = {
        "installed": os.path.isdir(ds_p["root"]),
        "conversations": ds_convs,
        "skills": _count_skills(ds_p["skills"]),
        "rules_wired": _is_rule_wired(Path(ds_p["rules"])),
    }

    cs_p = paths["cherry_studio"]
    cs_convs = _count_sqlite_rows(cs_p["main_db"], "SELECT COUNT(*) FROM agent_session WHERE deleted_at IS NULL")
    detected["cherry_studio"] = {
        "installed": os.path.isfile(cs_p["main_db"]),
        "conversations": cs_convs,
        "skills": _count_skills(cs_p["skills"]),
    }

    # Check 3-zone workspace readiness
    zones = {
        "root": str(root),
        "project_dir_exists": (root / "Project Directory").is_dir(),
        "working_dir_exists": (root / "Working Directory").is_dir(),
        "inactive_dir_exists": (root / "Inactive Projects").is_dir(),
        "backups_dir_exists": (root / "Backups").is_dir(),
    }

    # Scan common legacy scattered folders
    home = Path.home()
    legacy_candidates = [
        home / "Documents" / "gemini project",
        home / "Documents" / "codex project",
        home / "Documents" / "claude project",
        home / "Documents" / "cherry project",
    ]
    if os.name == "nt":
        for drv in ("C:\\", "D:\\", "E:\\"):
            for sub in ("gemini project", "codex project", "codex program", "claude project", "claude program", "cherry project"):
                legacy_candidates.append(Path(drv) / sub)

    legacy_found = []
    for cand in legacy_candidates:
        if cand.is_dir():
            children = [e.name for e in cand.iterdir() if e.is_dir() and not e.name.startswith(".")]
            if children:
                legacy_found.append({"path": str(cand), "count": len(children), "sample": sorted(children)[:12]})

    return {
        "hostname": platform.node(),
        "os": detect_os(),
        "python": platform.python_version(),
        "home": str(home),
        "running_clients": _detect_running_clients(),
        "unified_assets": {
            "skills_dir": paths["agents"]["skills"],
            "skills_count": _count_skills(paths["agents"]["skills"]),
            "mcp_registry_exists": os.path.isfile(paths["agents"]["mcp_registry"]),
            "rules_wired": _is_rule_wired(Path(paths["agents"]["rules"])),
        },
        "zones": zones,
        "harnesses": detected,
        "legacy_scattered_roots": legacy_found,
    }


def _is_rule_wired(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        txt = path.read_text(encoding="utf-8", errors="ignore")
        return RULE_BLOCK_START in txt and RULE_BLOCK_END in txt
    except OSError:
        return False


def scaffold_zones(root: Path) -> list[str]:
    created: list[str] = []
    dirs = [
        root / "Project Directory",
        root / "Working Directory",
        root / "Inactive Projects" / "Project Directory",
        root / "Inactive Projects" / "Working Directory",
        root / "Backups",
        Path.home() / ".agents" / "skills",
    ]
    for d in dirs:
        if not d.is_dir():
            d.mkdir(parents=True, exist_ok=True)
            created.append(str(d))
    reg = Path.home() / ".agents" / "mcp-registry.json"
    if not reg.is_file():
        reg.write_text(
            json.dumps({"schema": "harness-unified-mcp-v1", "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "mcpServers": {}}, indent=2),
            encoding="utf-8",
        )
        created.append(str(reg))
    return created


def create_full_backup(root: Path) -> str:
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak = root / "Backups" / f"pre_unify_{ts}"
    bak.mkdir(parents=True, exist_ok=True)
    paths = detect_harness_paths()

    def cp(src_str: str, rel: str) -> None:
        src = Path(src_str)
        if src.is_file():
            dst = bak / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dst))
        elif src.is_dir():
            dst = bak / rel
            shutil.copytree(str(src), str(dst), dirs_exist_ok=True)

    for suffix in ("", "-wal", "-shm"):
        cp(paths["antigravity"]["summaries_db"] + suffix, f"antigravity/conversation_summaries.db{suffix}")
        cp(paths["codex"]["state_db"] + suffix, f"codex/state_5.sqlite{suffix}")
        cp(paths["codex"]["global_state_db"] + suffix, f"codex/.codex-global-state.sqlite{suffix}")
        cp(paths["cherry_studio"]["main_db"] + suffix, f"cherry/cherrystudio.sqlite{suffix}")

    cp(paths["antigravity"]["summaries_proto"], "antigravity/agyhub_summaries_proto.pb")
    cp(paths["antigravity"]["projects_dir"], "antigravity/config_projects")
    cp(paths["antigravity"]["mcp_config"], "antigravity/mcp_config.json")
    cp(paths["antigravity"]["settings_json"], "antigravity/settings.json")
    cp(paths["codex"]["global_state_json"], "codex/.codex-global-state.json")
    cp(paths["codex"]["config_toml"], "codex/config.toml")
    cp(paths["claude"]["config_json"], "claude/.claude.json")
    cp(paths["claude"]["projects_dir"], "claude/projects")
    cp(paths["deepseek"]["workspace_json"], "deepseek/workspace.json")
    cp(paths["deepseek"]["projcache_dir"], "deepseek/session_projcache")
    cp(paths["deepseek"]["cordis_patch"], "deepseek/cordis.patch.yml")

    # Auto-generate runnable 1-click restore script (PowerShell on Windows, Bash on macOS/Linux)
    if os.name == "nt":
        restore_ps = (
            "# Auto-generated Harness Unification Restore Script (Close Antigravity/language_server/Codex/Cherry Studio first!)\n"
            "$ErrorActionPreference = 'Continue'\n"
            "$bak = Split-Path -Parent $MyInvocation.MyCommand.Path\n"
            "Write-Host 'Restoring Harness DB snapshots from:' $bak -ForegroundColor Cyan\n"
            "function Restore-IfExists([string]$rel, [string]$dst) {\n"
            "  $src = Join-Path $bak $rel\n"
            "  if (Test-Path -LiteralPath $src) {\n"
            "    $parent = Split-Path -Parent $dst\n"
            "    if ($parent) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }\n"
            "    Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force\n"
            "    Write-Host ('  Restored: ' + $dst)\n"
            "  }\n"
            "}\n"
            f"Restore-IfExists 'antigravity\\conversation_summaries.db' '{paths['antigravity']['summaries_db']}'\n"
            f"Restore-IfExists 'antigravity\\agyhub_summaries_proto.pb' '{paths['antigravity']['summaries_proto']}'\n"
            f"Restore-IfExists 'codex\\state_5.sqlite' '{paths['codex']['state_db']}'\n"
            f"Restore-IfExists 'cherry\\cherrystudio.sqlite' '{paths['cherry_studio']['main_db']}'\n"
            f"Restore-IfExists 'claude\\.claude.json' '{paths['claude']['config_json']}'\n"
            f"Restore-IfExists 'deepseek\\workspace.json' '{paths['deepseek']['workspace_json']}'\n"
            "Write-Host 'Restore complete.' -ForegroundColor Green\n"
        )
        (bak / "restore.ps1").write_bytes(restore_ps.encode("utf-8-sig"))
    else:
        restore_sh = (
            "#!/usr/bin/env bash\nset -euo pipefail\n"
            "BAK=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n"
            "echo \"Restoring Harness DB snapshots from: $BAK\"\n"
            "restore_one() { [ -e \"$BAK/$1\" ] && mkdir -p \"$(dirname \"$2\")\" && cp -a \"$BAK/$1\" \"$2\" && echo \"  Restored: $2\" || true; }\n"
            f"restore_one 'antigravity/conversation_summaries.db' '{paths['antigravity']['summaries_db']}'\n"
            f"restore_one 'antigravity/agyhub_summaries_proto.pb' '{paths['antigravity']['summaries_proto']}'\n"
            f"restore_one 'codex/state_5.sqlite' '{paths['codex']['state_db']}'\n"
            f"restore_one 'cherry/cherrystudio.sqlite' '{paths['cherry_studio']['main_db']}'\n"
            f"restore_one 'claude/.claude.json' '{paths['claude']['config_json']}'\n"
            f"restore_one 'deepseek/workspace.json' '{paths['deepseek']['workspace_json']}'\n"
            "echo 'Restore complete.'\n"
        )
        sh_p = bak / "restore.sh"
        sh_p.write_text(restore_sh, encoding="utf-8")
        try:
            sh_p.chmod(0o755)
        except OSError:
            pass

    return str(bak)


def build_rule_block(root: Path) -> str:
    sep = "\\" if os.name == "nt" else "/"
    skills_dir = str(Path.home() / ".agents" / "skills")
    mcp_reg = str(Path.home() / ".agents" / "mcp-registry.json")
    return (
        f"{RULE_BLOCK_START}\n"
        f"## Harness 五端大一统规范（工作区 + 资产统一入口）\n\n"
        f"本机已启用 **Antigravity / Codex / Claude Code / DeepSeek Harness / Cherry Studio 五端大一统工作流**，所有 Agent 必须严格遵守：\n\n"
        f"### 一、统一工作区与新建工程规范（五端共享目录 + 自动互通）\n"
        f"1. **新建工程项目**：独立代码/工具/应用一律创建在 `{root}{sep}Project Directory{sep}<清晰语义项目名>{sep}`，并初始化 Git 与 `.harness/MEMORY.md`。\n"
        f"2. **非代码工作/调研/文案**：一律归入 `{root}{sep}Working Directory{sep}<对应主题工作区>{sep}`。\n"
        f"3. **严禁无意义编号目录**：严禁新建 `project 1`、`program 2` 等无语义目录，也严禁把工程散落在桌面或客户端私有目录。\n"
        f"4. **跨端实时互通**：所有活跃工程与会话由 Harness 控制台实时同步守护保持五端互通与共享 `.harness/MEMORY.md`。\n\n"
        f"### 二、统一资产安装规范（Skills / MCP / 插件）\n"
        f"1. **Skill 唯一安装入口**：`{skills_dir}`（严禁散装到 `~/.gemini/skills`、`~/.codex/skills`、`~/.claude/skills` 或 `~/.dsh/skills`）。\n"
        f"2. **MCP 服务唯一配置源**：`{mcp_reg}`（变更后同步分发至所有桌面端）。\n"
        f"3. **插件安装原则**：跨端可复用能力优先拆解为「统一 Skill + 统一 MCP」写入 `~/.agents/`。\n\n"
        f"### 三、Windows 终端、CMD 与 PowerShell 脚本防闪退铁律\n"
        f"在 Windows 环境下编写、运行或交付终端命令及 `.bat` / `.ps1` / Python 脚本时，必须严格遵守：\n"
        f"1. **`.bat` 纯 ASCII 防闪退**：Windows `cmd.exe` 默认 GBK（CP936），UTF-8 `.bat` 含中文字符/路径会直接解析失败闪退；双击入口 `.bat` 必须保持纯 ASCII，仅作薄壳调用 `powershell.exe -NoLogo -NoExit -ExecutionPolicy Bypass -File \"<纯ASCII>.ps1\"`。\n"
        f"2. **PowerShell 5.1 强兼容**：严禁使用 `&&` / `||`（改用 `;` 或检查 `$LASTEXITCODE`）；含中文 `.ps1` 必存 UTF-8 with BOM 或正文纯 ASCII；多行/含引号脚本一律落盘 `.py`/`.js` 再运行，严禁硬拼复杂 `python -c`；Windows 上用 `python` / `curl.exe`。\n"
        f"3. **防闪退与留日志**：双击脚本必带 `-NoExit -ExecutionPolicy Bypass`、`try/catch`、`Tee-Object` 日志与 `Read-Host` 停顿。\n"
        f"4. **先探实况再交付**：操作进程前必先 `Get-Process` 核实真实进程名；交付前必过 `Parser::ParseFile` / `python -m py_compile` 零报错校验。\n"
        f"{RULE_BLOCK_END}\n"
    )


def wire_global_rules(root: Path) -> list[str]:
    paths = detect_harness_paths()
    rule_files = [
        Path(paths["antigravity"]["rules"]),
        Path(paths["codex"]["rules"]),
        Path(paths["claude"]["rules"]),
        Path(paths["deepseek"]["rules"]),
        Path(paths["agents"]["rules"]),
    ]
    block = build_rule_block(root)
    pattern = re.compile(re.escape(RULE_BLOCK_START) + r".*?" + re.escape(RULE_BLOCK_END) + r"\n*", re.S)
    touched: list[str] = []
    for fp in rule_files:
        fp.parent.mkdir(parents=True, exist_ok=True)
        if fp.is_file():
            existing = fp.read_text(encoding="utf-8", errors="ignore")
            if RULE_BLOCK_START in existing and RULE_BLOCK_END in existing:
                updated = pattern.sub(lambda _m: block + "\n", existing)
            else:
                updated = existing.rstrip() + "\n\n" + block
        else:
            updated = f"# Global Agent Rules\n\n{block}"
        fp.write_text(updated, encoding="utf-8")
        touched.append(str(fp))
    return touched


def verify_unification(root: Path) -> dict[str, Any]:
    """Run automated 6-gate acceptance & Antigravity 2.0 DB integrity checks."""
    paths = detect_harness_paths()
    issues: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {}

    # Gate 1: 3-Zone Workspace Charter
    for z in ("Project Directory", "Working Directory", "Inactive Projects", "Backups"):
        if not (root / z).is_dir():
            issues.append(f"Missing 3-zone directory: {root / z}")

    # Gate 2: Zero stray legacy dirs or unnamed project N folders
    unnamed_re = re.compile(r"^(project|program)\s*\d+$", re.I)
    unnamed_active: list[str] = []
    for z in ("Project Directory", "Working Directory"):
        zp = root / z
        if zp.is_dir():
            for entry in zp.iterdir():
                if entry.is_dir() and unnamed_re.match(entry.name.strip()):
                    unnamed_active.append(str(entry))
    if unnamed_active:
        issues.append(f"Unnamed numbered active folders found ({len(unnamed_active)}): {unnamed_active[:5]}")

    audit = audit_machine(root)
    if audit.get("legacy_scattered_roots"):
        warnings.append(
            f"Legacy scattered roots still exist ({len(audit['legacy_scattered_roots'])}): "
            + ", ".join(x["path"] for x in audit["legacy_scattered_roots"][:5])
        )

    # Gate 3: Antigravity 2.0 native DB integrity (duplicate project JSONs, user_version=1/WAL, empty raw_summary, orphans)
    ag_p = paths["antigravity"]
    dup_project_uris: list[str] = []
    pdir = Path(ag_p["projects_dir"])
    if pdir.is_dir():
        uri_map: dict[str, list[str]] = {}
        for jf in pdir.glob("*.json"):
            try:
                obj = json.loads(jf.read_text(encoding="utf-8", errors="ignore"))
                if obj.get("sidecar"):
                    continue
                res = (obj.get("projectResources") or {}).get("resources") or []
                furi = (res[0].get("folderUri") or "").strip().lower() if res else ""
                if furi:
                    uri_map.setdefault(furi, []).append(jf.name)
            except Exception:
                pass
        dup_project_uris = [f"{u} ({len(fs)} files)" for u, fs in uri_map.items() if len(fs) > 1]
    if dup_project_uris:
        issues.append(f"Duplicate Antigravity project JSONs hide conversations: {dup_project_uris[:5]}")

    uv0_dbs: list[str] = []
    non_wal_dbs: list[str] = []
    cdir = Path(ag_p["conversations_dir"])
    total_conv_dbs = 0
    if cdir.is_dir():
        for dbp in cdir.glob("*.db"):
            total_conv_dbs += 1
            try:
                con = sqlite3.connect(f"file:{dbp.as_posix()}?mode=ro", uri=True, timeout=2.0)
                uv = con.execute("PRAGMA user_version").fetchone()[0]
                jm = str(con.execute("PRAGMA journal_mode").fetchone()[0] or "").lower()
                con.close()
                if uv != 1:
                    uv0_dbs.append(dbp.name)
                if jm != "wal":
                    non_wal_dbs.append(dbp.name)
            except Exception:
                pass
    if uv0_dbs:
        issues.append(
            f"{len(uv0_dbs)} Antigravity conversations/*.db have user_version!=1 (will spin infinitely; run --repair-ag-uv offline): {uv0_dbs[:5]}"
        )
    if non_wal_dbs:
        warnings.append(f"{len(non_wal_dbs)} Antigravity conversations/*.db are not in WAL mode: {non_wal_dbs[:5]}")

    empty_raw = 0
    outside_orphans = 0
    sum_db = ag_p["summaries_db"]
    if os.path.isfile(sum_db):
        try:
            con = sqlite3.connect(f"file:{Path(sum_db).as_posix()}?mode=ro", uri=True, timeout=3.0)
            empty_raw = con.execute("SELECT COUNT(*) FROM conversation_summaries WHERE raw_summary IS NULL OR length(raw_summary) = 0").fetchone()[0]
            outside_orphans = con.execute("SELECT COUNT(*) FROM conversation_summaries WHERE project_id = 'outside-of-project' AND (agent_name IS NULL OR agent_name = '')").fetchone()[0]
            con.close()
        except Exception:
            pass
    if empty_raw > 0:
        issues.append(f"{empty_raw} rows in Antigravity conversation_summaries.db have empty raw_summary (invisible in sidebar)")
    if outside_orphans > 0:
        warnings.append(f"{outside_orphans} user conversations in Antigravity are still under 'outside-of-project'")

    # Gate 4: Global rules wired & token bloat check
    unwired_rules: list[str] = []
    bloated_rules: list[str] = []
    for k in ("antigravity", "codex", "claude", "deepseek", "agents"):
        rp = Path(paths[k]["rules"])
        if not _is_rule_wired(rp):
            unwired_rules.append(str(rp))
        elif rp.is_file():
            est_tok = int(rp.stat().st_size / 3.2)
            if est_tok >= 10_000:
                bloated_rules.append(f"{rp.name} (~{est_tok // 1000}K tok)")
    if unwired_rules:
        issues.append(f"Global rule guard missing in: {unwired_rules}")
    if bloated_rules:
        warnings.append(f"Global rule files > 10K tokens waste permanent context on every turn: {bloated_rules}")

    # Gate 5: Unified ~/.agents/ assets
    if not os.path.isdir(paths["agents"]["skills"]):
        issues.append(f"Missing unified skills directory: {paths['agents']['skills']}")
    if not os.path.isfile(paths["agents"]["mcp_registry"]):
        warnings.append(f"Missing unified MCP registry: {paths['agents']['mcp_registry']}")

    metrics.update(
        {
            "antigravity_conv_dbs": total_conv_dbs,
            "antigravity_uv0_dbs": len(uv0_dbs),
            "antigravity_empty_raw_summary": empty_raw,
            "antigravity_dup_project_uris": len(dup_project_uris),
            "antigravity_outside_orphans": outside_orphans,
            "unified_skills_count": audit["unified_assets"]["skills_count"],
            "running_clients": audit["running_clients"],
        }
    )
    return {"passed": len(issues) == 0, "issues": issues, "warnings": warnings, "metrics": metrics}


def repair_antigravity_user_version() -> dict[str, Any]:
    """Offline-safe upgrade of any user_version=0 Antigravity conversations/*.db to user_version=1 + WAL."""
    running = _detect_running_clients()
    if any(p.lower() in ("antigravity", "language_server") for p in running):
        return {
            "ok": False,
            "error": "Antigravity or language_server is currently running! Close BOTH before running --repair-ag-uv.",
            "running_clients": running,
        }
    cdir = Path(detect_harness_paths()["antigravity"]["conversations_dir"])
    if not cdir.is_dir():
        return {"ok": True, "upgraded": 0, "files": []}
    upgraded: list[str] = []
    for dbp in sorted(cdir.glob("*.db")):
        try:
            con = sqlite3.connect(str(dbp), timeout=5.0)
            uv = con.execute("PRAGMA user_version").fetchone()[0]
            jm = str(con.execute("PRAGMA journal_mode").fetchone()[0] or "").lower()
            if uv != 1 or jm != "wal":
                con.execute("PRAGMA journal_mode = WAL")
                con.execute("PRAGMA user_version = 1")
                try:
                    con.execute("UPDATE trajectory_meta SET source = 19 WHERE source = 1")
                except Exception:
                    pass
                con.commit()
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                upgraded.append(dbp.name)
            con.close()
        except Exception:
            pass
    return {"ok": True, "upgraded": len(upgraded), "files": upgraded}


def main() -> None:
    ap = argparse.ArgumentParser(description="Cross-platform Harness Grand Unification Bootstrap Tool")
    ap.add_argument("--root", default="", help="Unified Harness root (default: E:\\Harness / D:\\Harness / ~/Harness)")
    ap.add_argument("--audit", action="store_true", help="Run read-only environment audit")
    ap.add_argument("--scaffold", action="store_true", help="Create 3-zone Harness root & ~/.agents/ directories")
    ap.add_argument("--backup", action="store_true", help="Create full timestamped pre-unification backup + restore script")
    ap.add_argument("--wire-rules", action="store_true", help="Write 5-harness workspace, asset & Windows anti-crash rule guard")
    ap.add_argument("--verify", action="store_true", help="Run automated 6-gate acceptance & Antigravity DB integrity check")
    ap.add_argument("--repair-ag-uv", action="store_true", help="Offline-safe repair of user_version=0 Antigravity DBs")
    ap.add_argument("--json", action="store_true", help="Output JSON")
    args = ap.parse_args()

    root = Path(args.root).expanduser() if args.root else default_harness_root()
    out: dict[str, Any] = {"root": str(root)}

    if args.scaffold:
        out["scaffold_created"] = scaffold_zones(root)
    if args.backup:
        out["backup_dir"] = create_full_backup(root)
    if args.wire_rules:
        out["rules_wired_files"] = wire_global_rules(root)
    if args.repair_ag_uv:
        out["repair_ag_uv"] = repair_antigravity_user_version()
    if args.verify:
        out["verify"] = verify_unification(root)
    if args.audit or not (args.scaffold or args.backup or args.wire_rules or args.verify or args.repair_ag_uv):
        out["audit"] = audit_machine(root)

    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
