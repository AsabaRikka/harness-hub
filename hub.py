#!/usr/bin/env python3
"""Harness Hub CLI & Local Dashboard Launcher.

Usage:
  python hub.py serve [--port 8765] [--no-open]
  python hub.py scan
  python hub.py auto-name [--apply] [--all]
  python hub.py search <keyword>
  python hub.py sync-native <conversation_uid> --to codex|cherry_studio|antigravity [--cwd <path>]
  python hub.py relocate <old_path> <new_path> [--no-move] [--execute]
  python hub.py handoff <conversation_uid> [--target codex|antigravity|cherry_studio|universal] [--write]
  python hub.py backup --mode zip|sync --dest <path> [--native-snapshot] [--no-conversations] [--no-skills]
  python hub.py restore <bundle_or_sync_dir> --target-root <path> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys

from harness_hub.adapters import full_text_search
from harness_hub.analyzer import infer_project_suggestion
from harness_hub.backup import restore_backup, run_backup
from harness_hub.config import load_config
from harness_hub.git_manager import get_git_summary, git_commit_all, git_init_repo
from harness_hub.handoff import generate_handoff_markdown, write_handoff_to_project
from harness_hub.journal import list_journal_public, rollback_operation
from harness_hub.native_sync import sync_conversation_native
from harness_hub.registry import build_unified_index, update_project_metadata
from harness_hub.relocate import execute_relocate, preview_relocate
from harness_hub.server import run_server


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n:.1f} GB"


def cmd_serve(args: argparse.Namespace) -> None:
    run_server(
        host=args.host,
        port=args.port,
        open_browser=not args.no_open,
    )


def cmd_scan(args: argparse.Namespace) -> None:
    cfg = load_config()
    idx = build_unified_index(cfg, save_cache=True)
    st = idx["stats"]
    print(f"扫描完成 ({st['scanned_at']})")
    print(f"  项目总数: {st['total_projects']}（已命名: {st['named_projects']}，多 Harness 协作: {st['multi_harness_projects']}）")
    print(
        f"  对话总数: {st['total_conversations']} "
        f"(Antigravity={st['by_harness']['antigravity']}, "
        f"Codex={st['by_harness']['codex']}, "
        f"Cherry Studio={st['by_harness']['cherry_studio']})"
    )


def cmd_auto_name(args: argparse.Namespace) -> None:
    cfg = load_config()
    idx = build_unified_index(cfg, save_cache=False)
    convs_by_pk: dict[str, list] = {}
    for c in idx["conversations"]:
        pk = c.get("project_key", "")
        if pk:
            convs_by_pk.setdefault(pk, []).append(c)

    count = 0
    for p in idx["projects"]:
        if not args.all and p.get("display_name") and not p.get("auto_named"):
            continue
        sug = infer_project_suggestion(p, convs_by_pk.get(p["path_key"], []))
        count += 1
        print(f"[{p['root_group']}] {p['folder_name']}  ==>  {sug['display_name']}  ({sug['category']})")
        if args.apply:
            update_project_metadata(p["path"], {**sug, "auto_named": True}, sync_to_folder=False)

    if args.apply:
        build_unified_index(cfg, save_cache=True)
        print(f"\n已写入 {count} 个项目的虚拟别名与标签到 data/registry.json（磁盘原目录名保持不变）。")
    else:
        print(f"\n预览共 {count} 个项目。加 --apply 参数即可生效。")


def cmd_search(args: argparse.Namespace) -> None:
    cfg = load_config()
    hits = full_text_search(cfg, args.query, limit=args.limit)
    print(f"搜索 \"{args.query}\" 命中 {len(hits)} 条对话：\n")
    for h in hits:
        print(f"[{h['harness_label']}] {h['title']}")
        print(f"  UID: {h['uid']} | 更新: {h['updated_at']}")
        if h.get("snippet"):
            print(f"  摘要: {h['snippet']}")
        print()


def cmd_sync_native(args: argparse.Namespace) -> None:
    cfg = load_config()
    idx = build_unified_index(cfg, save_cache=False)
    conv = next((c for c in idx["conversations"] if c["uid"] == args.uid), None)
    if not conv:
        print(f"未找到对话: {args.uid}", file=sys.stderr)
        sys.exit(1)
    res = sync_conversation_native(cfg, conv, args.to, target_cwd=args.cwd or "")
    build_unified_index(cfg, save_cache=True)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_relocate(args: argparse.Namespace) -> None:
    cfg = load_config()
    if not args.execute:
        res = preview_relocate(cfg, args.old_path, args.new_path)
        print("预览（加 --execute 才会实际移动并改写三端路径）：")
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        res = execute_relocate(cfg, args.old_path, args.new_path, move_files=not args.no_move)
        build_unified_index(cfg, save_cache=True)
        print("路径迁移完成：")
        print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_handoff(args: argparse.Namespace) -> None:
    cfg = load_config()
    idx = build_unified_index(cfg, save_cache=False)
    conv = next((c for c in idx["conversations"] if c["uid"] == args.uid), None)
    if not conv:
        print(f"未找到对话: {args.uid}", file=sys.stderr)
        sys.exit(1)
    proj = next((p for p in idx["projects"] if p["id"] == conv.get("project_id")), None)
    md = generate_handoff_markdown(
        cfg, conv, proj, target_harness=args.target, recent_turns=args.turns, extra_note=args.note or ""
    )
    if args.write and proj and proj.get("exists"):
        out = write_handoff_to_project(proj["path"], md)
        print(f"已写入交接卡: {out}\n")
    print(md)


def cmd_backup(args: argparse.Namespace) -> None:
    cfg = load_config()
    idx = build_unified_index(cfg, save_cache=True)
    res = run_backup(
        cfg=cfg,
        index=idx,
        dest_path=args.dest,
        mode=args.mode,
        project_ids=args.projects or None,
        include_conversations=not args.no_conversations,
        include_skills=not args.no_skills,
        include_native_state=args.native_snapshot,
    )
    print("备份完成：")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if "archive_bytes" in res:
        print(f"瘦身打包体积: {_fmt_bytes(res['archive_bytes'])}")


def cmd_restore(args: argparse.Namespace) -> None:
    res = restore_backup(args.source, args.target_root, dry_run=args.dry_run)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_history(args: argparse.Namespace) -> None:
    ops = list_journal_public(args.limit)
    if not ops:
        print("暂无操作历史。")
        return
    for op in ops:
        st = "已回滚" if op["status"] == "rolled_back" else ("可回滚" if op["reversible"] else "记录")
        print(f"[{op['created_at']}] {op['id']}  ({st})  {op['label']}")
        if op.get("details"):
            print(f"   {op['details']}")


def cmd_rollback(args: argparse.Namespace) -> None:
    cfg = load_config()
    res = rollback_operation(cfg, args.op_id)
    build_unified_index(cfg, save_cache=True)
    print("回滚成功：")
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_git_status(args: argparse.Namespace) -> None:
    cfg = load_config()
    idx = build_unified_index(cfg, save_cache=False)
    for p in idx["projects"]:
        if not p.get("exists"):
            continue
        st = get_git_summary(p["path"])
        if not st["is_git"] and not args.all:
            continue
        if st["is_git"]:
            flag = f"dirty:{st['dirty_count']}" if st["dirty_count"] else "clean"
            sync = f" ↑{st['ahead']} ↓{st['behind']}" if (st["ahead"] or st["behind"]) else ""
            print(f"[GIT] {(p.get('display_name') or p['folder_name']):28s} ({st['branch']}) {flag}{sync}")
        else:
            print(f"[ - ] {(p.get('display_name') or p['folder_name']):28s} 未初始化")


def cmd_handoff(args: argparse.Namespace) -> None:
    cfg = load_config()
    if args.write:
        res = write_handoff_to_project(cfg, args.uid, target=args.target, turns=args.turns, note=args.note)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        md = generate_handoff_markdown(cfg, args.uid, target=args.target, turns=args.turns, note=args.note)
        print(md)


def cmd_sync_ag_codex(args: argparse.Namespace) -> None:
    from harness_hub.three_way_sync import run_ag_codex_sync, verify_ag_codex_sync

    if args.verify_only:
        res = verify_ag_codex_sync()
    else:
        res = run_ag_codex_sync(dry_run=args.dry_run)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_export_merge_bundle(args: argparse.Namespace) -> None:
    from harness_hub.merge_bundle import export_merge_bundle

    res = export_merge_bundle(output_zip=args.output or None, include_media=args.include_media)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_mcp(args: argparse.Namespace) -> None:
    from harness_hub.mcp_server import run_stdio_mcp_bridge

    run_stdio_mcp_bridge(server_url=args.url, bearer_token=args.token)


def main() -> None:
    parser = argparse.ArgumentParser(description="Harness Hub - 统一管理 Antigravity / Codex / DeepSeek")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="启动 Harness 控制台（唯一前端与后端入口）")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8788)
    p_serve.add_argument("--no-open", action="store_true")
    p_serve.set_defaults(func=cmd_serve)

    p_scan = sub.add_parser("scan", help="扫描并刷新三端项目与对话索引")
    p_scan.set_defaults(func=cmd_scan)

    p_name = sub.add_parser("auto-name", help="智能推断并批量设置项目虚拟别名（不改磁盘目录名）")
    p_name.add_argument("--apply", action="store_true")
    p_name.add_argument("--all", action="store_true")
    p_name.set_defaults(func=cmd_auto_name)

    p_search = sub.add_parser("search", help="跨三端全文搜索对话")
    p_search.add_argument("query")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.set_defaults(func=cmd_search)

    p_sync = sub.add_parser("sync-native", help="将某条对话原生同步到另一个 Harness 列表中")
    p_sync.add_argument("uid", help="源对话 UID")
    p_sync.add_argument("--to", required=True, choices=["codex", "antigravity", "deepseek"])
    p_sync.add_argument("--cwd", default="", help="可选：指定目标工作目录")
    p_sync.set_defaults(func=cmd_sync_native)

    p_rel = sub.add_parser("relocate", help="安全修改/移动项目文件夹路径并同步三端数据库")
    p_rel.add_argument("old_path")
    p_rel.add_argument("new_path")
    p_rel.add_argument("--no-move", action="store_true", help="仅修正三端路径映射，不移动磁盘文件夹")
    p_rel.add_argument("--execute", action="store_true", help="实际执行（默认仅预览）")
    p_rel.set_defaults(func=cmd_relocate)

    p_handoff = sub.add_parser("handoff", help="生成跨 Harness 交接卡 Markdown")
    p_handoff.add_argument("uid")
    p_handoff.add_argument(
        "--target",
        default="universal",
        choices=["universal", "antigravity", "codex", "deepseek"],
    )
    p_handoff.add_argument("--turns", type=int, default=8)
    p_handoff.add_argument("--note", default="")
    p_handoff.add_argument("--write", action="store_true")
    p_handoff.set_defaults(func=cmd_handoff)

    p_bak = sub.add_parser("backup", help="执行瘦身打包或增量同步目录备份")
    p_bak.add_argument("--mode", choices=["zip", "sync"], default="zip")
    p_bak.add_argument("--dest", required=True)
    p_bak.add_argument("--projects", nargs="*")
    p_bak.add_argument("--native-snapshot", action="store_true", help="附加三端原始底层数据库/会话文件以供原生还原")
    p_bak.add_argument("--no-conversations", action="store_true")
    p_bak.add_argument("--no-skills", action="store_true")
    p_bak.set_defaults(func=cmd_backup)

    p_res = sub.add_parser("restore", help="在新电脑恢复备份包")
    p_res.add_argument("source")
    p_res.add_argument("--target-root", required=True)
    p_res.add_argument("--dry-run", action="store_true")
    p_res.set_defaults(func=cmd_restore)

    p_hist = sub.add_parser("history", help="查看所有可回滚操作历史")
    p_hist.add_argument("--limit", type=int, default=30)
    p_hist.set_defaults(func=cmd_history)

    p_rb = sub.add_parser("rollback", help="按操作 ID 一键回滚")
    p_rb.add_argument("op_id")
    p_rb.set_defaults(func=cmd_rollback)

    p_gs = sub.add_parser("git-status", help="汇总查看所有项目的 Git 仓库状态")
    p_gs.add_argument("--all", action="store_true", help="包含未初始化 Git 的项目")
    p_gs.set_defaults(func=cmd_git_status)

    p_agcx = sub.add_parser("sync-ag-codex", help="Antigravity ⇄ Codex 项目目录与会话双向全量+原位增量同步及对账校验")
    p_agcx.add_argument("--dry-run", action="store_true", help="仅预演同步计划，不修改本地文件")
    p_agcx.add_argument("--verify-only", action="store_true", help="仅执行只读完整度与对齐校验报告")
    p_agcx.set_defaults(func=cmd_sync_ag_codex)

    p_merge = sub.add_parser("export-merge-bundle", help="导出用于跨电脑增量合并的瘦身项目+原生会话压缩包")
    p_merge.add_argument("--output", default="", help="输出 .zip 路径（默认写入 E:\\Harness\\Backups\\）")
    p_merge.add_argument("--include-media", action="store_true", help="是否保留 png/jpg/webp 等媒体图片（默认瘦身排除）")
    p_merge.set_defaults(func=cmd_export_merge_bundle)

    p_mcp = sub.add_parser("mcp", help="启动 stdio -> HTTP /mcp 桥接器供仅支持 stdio 的客户端使用")
    p_mcp.add_argument("--url", default="http://100.88.53.47:8788/mcp", help="云端或本地 /mcp 地址")
    p_mcp.add_argument("--token", default="", help="可选 Bearer Token（公网访问时使用）")
    p_mcp.set_defaults(func=cmd_mcp)

    args = parser.parse_args()
    if not getattr(args, "command", None):
        run_server(host="127.0.0.1", port=8788, open_browser=True)
    else:
        args.func(args)


if __name__ == "__main__":
    main()
