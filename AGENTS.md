# AGENTS.md — Harness Hub (P58)

## 构建与校验命令
- 后端语法检查：`python -m py_compile hub.py harness_hub\server.py`
- 前端类型检查：`cd studio; npx tsc --noEmit`
- 前端构建：`cd studio; npm run build`
- 阿里云发布：`python scripts/deploy_cloud_hub.py`（首次部署通过 `--password` 或 `HARNESS_AUTH_PASSWORD` 传入密码）
- 离线侧边栏同步（需先退出对应客户端）：`同步到Antigravity侧边栏（请先关闭Antigravity）.bat` / `同步到Codex侧边栏（请先关闭Codex）.bat`

## 目录职责
- `hub.py`：CLI 与 HTTP 服务入口（含 `serve` / `mcp` 子命令）。
- `harness_hub/`：后端核心（`api/` 路由、`native_ops/` 原生数据库操作、`remote/` 多机节点、`taskboard.py` / `task_runner.py` / `mcp_server.py`）。
- `studio/`：React + Vite + Tailwind 前端（`src/views/`、`src/components/`、`src/lib/`）。
- `scripts/`：部署与双击启动器脚本。
- `data/`、`.harness/`：运行态数据与项目记忆（`.harness/MEMORY.md` 保持 ≤100 行）。

## 项目禁区
- 严禁提交 `.env`、`data/`、`*.sqlite*`、`*.db*`、`.harness/project.json` 及任何明文 Token/密码。
- 访问 `127.0.0.1` 或 Tailscale `100.*` 接口必须显式绕过系统代理（`ProxyHandler({})` / `curl --noproxy "*"`）。
- Windows 休眠/移动项目优先同盘操作，跨盘删除 `.git` 只读对象必须使用 `_rmtree_readonly`。
- 跨端会话同步保持手动触发，不启用后台自动同步守护。
