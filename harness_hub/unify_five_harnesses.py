"""Five-Harness Project & Conversation Unification Pipeline.

Brings Claude Code (~/.claude) and DeepSeek Harness (~/.dsh) completely into the unified
E:\\Harness\\{Project Directory, Working Directory, Inactive Projects} layout alongside
Antigravity, Codex, and Cherry Studio:
  1. Creates a full timestamped pre-unification backup with a 1-click PowerShell restore script.
  2. Promotes recently active engineering projects (CL11 / CL13 / CL14) from Inactive Projects
     to E:\\Harness\\Project Directory and updates broken MCP paths (ae-mcp.mjs).
  3. Re-homes & renames all historical Claude Code and DeepSeek Harness sessions from legacy
     numbered paths (E:\\claude project\\project 1..14, E:\\claude program\\program 1..9,
     ~/.dsh/profiles/desktop, C:\\Users\\tanyu) into clean unified E:\\Harness\\ folders.
  4. Aligns DeepSeek workspace.json sidebar & Claude ~/.claude.json, and natively syncs newly
     unified active Claude/DeepSeek conversations into Codex & Cherry Studio (while closed).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

HUB_ROOT = Path(__file__).resolve().parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from harness_hub.config import DATA_DIR, load_config
from harness_hub.extra_harnesses import (
    reconcile_deepseek_workspace_sidebar,
    remap_claude_paths,
    remap_deepseek_paths,
    remap_single_claude_session,
)
from harness_hub.journal import new_op_id, record_operation
from harness_hub.native_sync import sync_conversation_to_cherry_studio, sync_conversation_to_codex
from harness_hub.paths import normalize_path, path_key
from harness_hub.registry import build_unified_index, load_registry, save_registry, update_project_metadata
from harness_hub.relocate import execute_relocate
from harness_hub.three_way_sync import _build_sync_plan, _check_running_procs, _reconcile_codex_sidebar

# 1. Recently active CL projects to promote from Inactive Projects -> Active Project Directory
PROMOTE_TO_ACTIVE: list[tuple[str, str, dict[str, Any]]] = [
    (
        r"E:\Harness\Inactive Projects\Project Directory\Webtor-Lite 磁力流播服务（CL14）",
        r"E:\Harness\Project Directory\Webtor-Lite 磁力流播服务（CL14）",
        {
            "display_name": "Webtor-Lite 磁力流播服务（CL14）",
            "category": "AI工具与开发",
            "status": "active",
            "summary": "DeepSeek Harness 开发的磁力流播与流媒体播放工具，含抖音小游戏逆向研究会话",
        },
    ),
    (
        r"E:\Harness\Inactive Projects\Project Directory\AE-MCP After Effects 桥接服务（CL13）",
        r"E:\Harness\Project Directory\AE-MCP After Effects 桥接服务（CL13）",
        {
            "display_name": "AE-MCP After Effects 桥接服务（CL13）",
            "category": "视频与AE/剪映",
            "status": "active",
            "summary": "After Effects 自动化逆向与 MCP 桥接服务（ae-mcp）",
        },
    ),
    (
        r"E:\Harness\Inactive Projects\Project Directory\脚本去重与 DSH 工作流工具（CL11）",
        r"E:\Harness\Project Directory\脚本去重与 DSH 工作流工具（CL11）",
        {
            "display_name": "脚本去重与 DSH 工作流工具（CL11）",
            "category": "AI工具与开发",
            "status": "active",
            "summary": "脚本查重/风格检查与 DeepSeek Harness 工作流插件工具工程",
        },
    ),
]

# 2. Per-session overrides where one old numbered folder contained mixed topics
CLAUDE_SESSION_OVERRIDES: dict[str, str] = {
    # project 9 split: Feishu Bitable auth -> AdXray/Feishu workspace; 401 hello test -> Daily archive
    "2b875ccf-8bf4-4573-9bc7-d627ff6d2448": r"E:\Harness\Working Directory\AdXray 与飞书素材调研工作区",
    "112c9b99-f235-422b-9aa4-b59a43d3a077": r"E:\Harness\Inactive Projects\Working Directory\日常通用问答存档",
}

# 3. Folder-level legacy path -> unified E:\Harness target path mapping
LEGACY_PATH_MAP: list[tuple[str, str]] = [
    # Promoted active engineering projects (CL11 / CL13 / CL14)
    (r"E:\claude project\project 14", r"E:\Harness\Project Directory\Webtor-Lite 磁力流播服务（CL14）"),
    (r"E:\claude project\project 13", r"E:\Harness\Project Directory\AE-MCP After Effects 桥接服务（CL13）"),
    (r"E:\claude project\project 11", r"E:\Harness\Project Directory\脚本去重与 DSH 工作流工具（CL11）"),
    # Active thematic Working Directories
    (r"E:\claude project\project 12", r"E:\Harness\Working Directory\系统设备与网络配置研究"),
    (r"C:\Users\tanyu\.dsh\profiles\desktop", r"E:\Harness\Working Directory\系统设备与网络配置研究"),
    (r"E:\claude program\program 8", r"E:\Harness\Working Directory\AI 视频与短剧创作工作区"),
    (r"E:\claude project\project 10", r"E:\Harness\Working Directory\AdXray 与飞书素材调研工作区"),
    (r"E:\claude program\program 9", r"E:\Harness\Working Directory\AdXray 与飞书素材调研工作区"),
    (r"E:\claude program\program 1", r"E:\Harness\Working Directory\买量文案与守桥脚本工作区"),
    (r"E:\claude program\program 3", r"E:\Harness\Working Directory\买量文案与守桥脚本工作区"),
    (r"E:\claude program\program 6", r"E:\Harness\Working Directory\买量文案与守桥脚本工作区"),
    # Dormant / historical Inactive Projects (matching renamed CL1..CL8)
    (r"E:\claude project\project 6", r"E:\Harness\Inactive Projects\Project Directory\团结引擎买量灰盒复刻 AdReplica（CL6）"),
    (r"E:\claude project\project 5", r"E:\Harness\Inactive Projects\Project Directory\守桥 Three.js 复刻（CL5）"),
    (r"E:\claude project\project 4", r"E:\Harness\Inactive Projects\Project Directory\守桥 Three.js 复刻（CL5）"),
    (r"E:\claude project\project 1", r"E:\Harness\Inactive Projects\Working Directory\脚本标点与字段批处理（CL1）"),
    (r"E:\claude project\project 2", r"E:\Harness\Inactive Projects\Working Directory\飞书仿写与改写脚本（CL2）"),
    (r"E:\claude project\project 3", r"E:\Harness\Inactive Projects\Working Directory\竞对语料分析与脚本润色（CL3）"),
    (r"E:\claude project\project 7", r"E:\Harness\Inactive Projects\Working Directory\提示词体系与去AI味指南（CL7）"),
    (r"E:\claude project\project 8", r"E:\Harness\Inactive Projects\Working Directory\旧工作草稿（CL8）"),
    (r"E:\claude project\project 9", r"E:\Harness\Inactive Projects\Working Directory\日常通用问答存档"),
    (r"E:\claude program\program 7", r"E:\Harness\Inactive Projects\Working Directory\日常通用问答存档"),
    (r"C:\Users\tanyu", r"E:\Harness\Inactive Projects\Working Directory\日常通用问答存档"),
]


def _copy_if_file(src: Path, dst: Path) -> None:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))


def create_five_way_backup(cfg: dict[str, Any]) -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    bak_dir = DATA_DIR / "backups" / f"pre_5way_unify_{ts}"
    bak_dir.mkdir(parents=True, exist_ok=True)
    home = Path.home()

    # Claude
    _copy_if_file(home / ".claude.json", bak_dir / "claude" / ".claude.json")
    cl_projs = home / ".claude" / "projects"
    if cl_projs.is_dir():
        shutil.copytree(str(cl_projs), str(bak_dir / "claude" / "projects"), dirs_exist_ok=True)

    # DeepSeek
    dsh_root = home / ".dsh"
    _copy_if_file(dsh_root / "cordis.patch.yml", bak_dir / "deepseek" / "cordis.patch.yml")
    _copy_if_file(dsh_root / "storages" / "workspace.json", bak_dir / "deepseek" / "workspace.json")
    dsh_pc = dsh_root / "storages" / "session_projcache" / "sessions"
    if dsh_pc.is_dir():
        shutil.copytree(str(dsh_pc), str(bak_dir / "deepseek" / "session_projcache"), dirs_exist_ok=True)

    # Codex & Cherry & Hub Registry
    cx_db = Path(cfg["harnesses"]["codex"]["state_db"])
    cs_db = Path(cfg["harnesses"]["cherry_studio"]["main_db"])
    for suffix in ("", "-wal", "-shm"):
        _copy_if_file(Path(str(cx_db) + suffix), bak_dir / "codex" / (cx_db.name + suffix))
        _copy_if_file(Path(str(cs_db) + suffix), bak_dir / "cherry" / (cs_db.name + suffix))
    _copy_if_file(home / ".codex" / ".codex-global-state.json", bak_dir / "codex" / ".codex-global-state.json")
    _copy_if_file(home / ".codex" / ".codex-global-state.sqlite", bak_dir / "codex" / ".codex-global-state.sqlite")
    _copy_if_file(DATA_DIR / "registry.json", bak_dir / "hub" / "registry.json")

    restore_ps1 = f"""# One-click rollback for pre_5way_unify_{ts}
$ErrorActionPreference = 'Stop'
$bak = Split-Path -Parent $MyInvocation.MyCommand.Path
if (Test-Path "$bak\\claude\\.claude.json") {{ Copy-Item "$bak\\claude\\.claude.json" "$env:USERPROFILE\\.claude.json" -Force }}
if (Test-Path "$bak\\claude\\projects") {{
  Remove-Item "$env:USERPROFILE\\.claude\\projects" -Recurse -Force -ErrorAction SilentlyContinue
  Copy-Item "$bak\\claude\\projects" "$env:USERPROFILE\\.claude\\projects" -Recurse -Force
}}
if (Test-Path "$bak\\deepseek\\cordis.patch.yml") {{ Copy-Item "$bak\\deepseek\\cordis.patch.yml" "$env:USERPROFILE\\.dsh\\cordis.patch.yml" -Force }}
if (Test-Path "$bak\\deepseek\\workspace.json") {{ Copy-Item "$bak\\deepseek\\workspace.json" "$env:USERPROFILE\\.dsh\\storages\\workspace.json" -Force }}
if (Test-Path "$bak\\deepseek\\session_projcache") {{
  Copy-Item "$bak\\deepseek\\session_projcache\\*" "$env:USERPROFILE\\.dsh\\storages\\session_projcache\\sessions\\" -Force
}}
if (Test-Path "$bak\\hub\\registry.json") {{ Copy-Item "$bak\\hub\\registry.json" "{DATA_DIR / 'registry.json'}" -Force }}
Write-Host "Restored 5-way unification backup from $bak" -ForegroundColor Green
"""
    (bak_dir / "restore.ps1").write_text(restore_ps1, encoding="utf-8")
    return bak_dir


def _fix_dsh_ae_mcp_path(dry_run: bool) -> bool:
    cordis = Path.home() / ".dsh" / "cordis.patch.yml"
    if not cordis.is_file():
        return False
    txt = cordis.read_text(encoding="utf-8", errors="ignore")
    old_ref = r"E:\claude project\project 13\bin\ae-mcp.mjs"
    new_ref = r"E:\Harness\Project Directory\AE-MCP After Effects 桥接服务（CL13）\bin\ae-mcp.mjs"
    if old_ref not in txt:
        return False
    if not dry_run:
        cordis.write_text(txt.replace(old_ref, new_ref), encoding="utf-8")
    return True


def _clean_stale_claude_json_keys(active_projects: list[dict[str, Any]], dry_run: bool) -> int:
    cj = Path.home() / ".claude.json"
    if not cj.is_file():
        return 0
    try:
        data = json.loads(cj.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return 0
    projs = data.get("projects")
    if not isinstance(projs, dict):
        return 0

    removed = 0
    for k in list(projs.keys()):
        nk = normalize_path(k)
        low = nk.lower()
        if any(seg in low for seg in (r"\claude project\\", r"\claude program\\", r"\zcode program\\", r"\playwright cli\\")) or not os.path.isdir(nk):
            if not dry_run:
                projs.pop(k, None)
            removed += 1

    # Ensure active E:\Harness project roots exist cleanly in ~/.claude.json
    if not dry_run:
        for p in active_projects:
            key = normalize_path(p["path"]).replace("\\", "/")
            if key not in projs:
                projs[key] = {
                    "allowedTools": [],
                    "mcpContextUris": [],
                    "mcpServers": {},
                    "enabledMcpjsonServers": [],
                    "disabledMcpjsonServers": [],
                    "hasTrustDialogAccepted": True,
                }
        cj.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return removed


def run_unify_five_harnesses(dry_run: bool = False, sync_codex_cherry: bool = True) -> dict[str, Any]:
    cfg = load_config()
    report: dict[str, Any] = {
        "dry_run": dry_run,
        "backup_dir": "",
        "promoted_projects": [],
        "claude_overrides_moved": 0,
        "claude_remapped": 0,
        "deepseek_remapped": 0,
        "ae_mcp_path_fixed": False,
        "claude_json_stale_cleaned": 0,
        "dsh_sidebar": {},
        "codex_synced": 0,
        "cherry_synced": 0,
        "codex_sidebar": {},
        "errors": [],
    }

    if not dry_run:
        bak = create_five_way_backup(cfg)
        report["backup_dir"] = str(bak)

    # 1. Promote CL11, CL13, CL14 from Inactive Projects -> Active Project Directory
    for src, dst, meta in PROMOTE_TO_ACTIVE:
        if os.path.isdir(src) and not os.path.exists(dst):
            report["promoted_projects"].append({"from": src, "to": dst})
            if not dry_run:
                try:
                    execute_relocate(cfg, src, dst, move_files=True)
                    update_project_metadata(dst, meta, sync_to_folder=True)
                except Exception as exc:
                    report["errors"].append(f"提升项目 {Path(src).name} 失败: {exc}")
        elif os.path.isdir(dst):
            if not dry_run:
                update_project_metadata(dst, meta, sync_to_folder=True)

    # 2. Repair ae-mcp.mjs path inside ~/.dsh/cordis.patch.yml
    report["ae_mcp_path_fixed"] = _fix_dsh_ae_mcp_path(dry_run=dry_run)

    # 3. Apply per-session Claude overrides first (before folder-level project 9 sweep)
    for sid, target_dir in CLAUDE_SESSION_OVERRIDES.items():
        if dry_run:
            report["claude_overrides_moved"] += 1
        else:
            if remap_single_claude_session(cfg, sid, target_dir):
                report["claude_overrides_moved"] += 1

    # 4. Remap all legacy numbered/profile paths for Claude Code & DeepSeek Harness
    for old_p, new_p in LEGACY_PATH_MAP:
        if not os.path.isdir(new_p) and not dry_run:
            os.makedirs(new_p, exist_ok=True)
        if dry_run:
            continue
        report["claude_remapped"] += remap_claude_paths(cfg, old_p, new_p)
        report["deepseek_remapped"] += remap_deepseek_paths(cfg, old_p, new_p)

    # 5. Clean any stale legacy paths in data/registry.json
    if not dry_run:
        reg = load_registry()
        legacy_keys = {path_key(normalize_path(old_p)) for old_p, _ in LEGACY_PATH_MAP}
        for lk in legacy_keys:
            reg.get("projects", {}).pop(lk, None)
        save_registry(reg)

    # 6. Rebuild unified index & compute active projects (Project Directory + Working Directory)
    idx = build_unified_index(cfg, save_cache=not dry_run)
    active_projects = [
        p
        for p in idx["projects"]
        if p.get("exists")
        and p.get("status") not in ("inactive", "archived", "quarantined", "deleted")
        and p.get("root_group") in ("Project Directory", "Working Directory")
    ]
    active_projects.sort(key=lambda x: (0 if x.get("root_group") == "Project Directory" else 1, x.get("display_name") or x["folder_name"]))

    # 7. Align DeepSeek workspace.json sidebar & clean ~/.claude.json
    if not dry_run:
        report["dsh_sidebar"] = reconcile_deepseek_workspace_sidebar(cfg, active_projects)
    report["claude_json_stale_cleaned"] = _clean_stale_claude_json_keys(active_projects, dry_run=dry_run)

    # 8. Optionally sync newly-unified active Claude & DeepSeek conversations into Codex & Cherry Studio (if closed)
    if sync_codex_cherry and not dry_run:
        plan = _build_sync_plan(cfg)
        running_cx = _check_running_procs(("Codex.exe",))
        running_cs = _check_running_procs(("Cherry Studio.exe", "CherryStudio.exe"))

        if not running_cx:
            for p, c in plan["to_cx"]:
                try:
                    sync_conversation_to_codex(cfg, c, target_cwd=p["path"])
                    report["codex_synced"] += 1
                except Exception as exc:
                    report["errors"].append(f"Codex 同步 {c['title'][:25]} 失败: {exc}")
            try:
                report["codex_sidebar"] = _reconcile_codex_sidebar(cfg, plan["target_projects"], dry_run=False)
            except Exception as exc:
                report["errors"].append(f"Codex 侧边栏对齐失败: {exc}")
        else:
            report["errors"].append("Codex 客户端正在运行，已跳过 Codex 写入")

        if not running_cs:
            for p, c in plan["to_cs"]:
                try:
                    sync_conversation_to_cherry_studio(cfg, c, target_cwd=p["path"])
                    report["cherry_synced"] += 1
                except Exception as exc:
                    report["errors"].append(f"Cherry Studio 同步 {c['title'][:25]} 失败: {exc}")
        else:
            report["errors"].append("Cherry Studio 正在运行，已跳过 Cherry 写入")

        # Final index rebuild after native sync
        idx = build_unified_index(cfg, save_cache=True)

    # 9. Record in Hub Journal
    if not dry_run:
        op_id = new_op_id()
        record_operation(
            op_id,
            "five_way_unify",
            f"五端项目目录与会话统一整理（提升 {len(report['promoted_projects'])} 项 · 迁移 CL {report['claude_remapped'] + report['claude_overrides_moved']} / DSH {report['deepseek_remapped']} 话）",
            {"backup_dir": report["backup_dir"]},
            reversible=True,
            details=f"已同步至 Codex (+{report['codex_synced']}) / Cherry (+{report['cherry_synced']}) / DeepSeek 侧边栏 ({report['dsh_sidebar'].get('workspaces', 0)} 项目)，备份：{report['backup_dir']}",
        )
        report["op_id"] = op_id

    report["final_stats"] = idx["stats"]
    report["ghost_projects_remaining"] = [
        {"path": p["path"], "harnesses": p["harnesses"], "count": p["conversation_count"]}
        for p in idx["projects"]
        if not p.get("exists") and p.get("conversation_count", 0) > 0
    ]
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="Unify Claude Code & DeepSeek Harness into E:\\Harness 5-way structure")
    ap.add_argument("--dry-run", action="store_true", help="Preview without writing")
    ap.add_argument("--no-sync", action="store_true", help="Skip Codex/Cherry native conversation sync")
    args = ap.parse_args()
    res = run_unify_five_harnesses(dry_run=args.dry_run, sync_codex_cherry=not args.no_sync)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
