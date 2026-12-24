# 跨电脑无缝迁移手册（Windows ↔ Windows / Windows ↔ macOS / macOS ↔ macOS）

本手册帮助你把**旧电脑的全部项目、五端对话历史、统一 Skills/MCP 资产，以及 Harness 统一管理台前端框架本身**，在 10 分钟内完整无损地迁移到一台全新的 Windows 或 macOS 电脑上，并确保所有原生会话秒开、终端 CWD 直达新路径、零报错零残留。

---

## 第一步：在旧电脑做一次健康体检 + 导出「瘦身便携迁移包」

1. **先跑一次体检**，确认没有未清理的重复项目 JSON 或 `user_version = 0` 异常库：
   ```bash
   python skills/harness-grand-unification/scripts/bootstrap_harness_unification.py --verify --json
   ```
2. 打开旧电脑 Harness 控制台（`http://127.0.0.1:8788/`）→ **瘦身备份 & 迁移**，或直接执行 CLI 导出便携包：
   ```bash
   python hub.py backup --mode zip --dest "<HARNESS_ROOT>/Backups" --native-snapshot
   ```
3. 迁移包会自动完成：
   - **智能瘦身**：自动剔除 `node_modules`、`.venv`、`dist`、`build`、`__pycache__`、大模型权重与缓存（体积通常缩小 90%+）；
   - **全量对话导出**：导出五端全部对话（Markdown + 结构化 JSON，含思考过程与工具轨迹）；
   - **统一资产打包**：打包 `~/.agents/skills/`、`~/.agents/mcp-registry.json` 与全局规范；
   - **自带还原脚本**：压缩包内自带零依赖 `restore.py`。
4. 如使用 Git 管理代码项目，顺手在「Git 管理」页一键 `Push` 同步远端仓库。

---

## 第二步：在新电脑部署大一统框架（Windows / macOS 通用）

### 1. 环境准备（仅需 Python 3.12+ 与 Node.js 20+）
- **Windows**：安装 Python 3.14+（内置 `compression.zstd`，免装第三方包即可读写 DeepSeek `.zstd` 会话）与 Node.js 20+、Git。
- **macOS**：
  ```bash
  brew install python@3.14 node git
  ```

### 2. 一键拉取 Harness 统一管理台与大一统 Skill
- **Windows（PowerShell 5.1+）**：
  ```powershell
  New-Item -ItemType Directory -Path "E:\Harness\Project Directory" -Force | Out-Null
  git clone <HARNESS_HUB_REPO_URL> "E:\Harness\Project Directory\Harness Hub"
  cd "E:\Harness\Project Directory\Harness Hub"
  cd studio; npm install; npm run build; cd ..
  python hub.py asset install-skill ".\skills\harness-grand-unification"
  ```
- **macOS（zsh / bash）**：
  ```bash
  mkdir -p "$HOME/Harness/Project Directory"
  git clone <HARNESS_HUB_REPO_URL> "$HOME/Harness/Project Directory/Harness Hub"
  cd "$HOME/Harness/Project Directory/Harness Hub"
  (cd studio && npm install && npm run build)
  python3 hub.py asset install-skill "./skills/harness-grand-unification"
  ```

> **仅安装大一统 Skill（不装前端也能让任意 Agent 自动遵循大一统哲学）**：
> ```bash
> npx skills add <OWNER>/<REPO> --skill harness-grand-unification
> # 或直接拷贝 skills/harness-grand-unification 到 ~/.agents/skills/harness-grand-unification
> ```

---

## 第三步：在新电脑初始化三区骨架 + 还原旧电脑项目与五端会话

### 1. 初始化三区骨架并注入五端全局规则守卫
```bash
# Windows
python skills/harness-grand-unification/scripts/bootstrap_harness_unification.py --scaffold --wire-rules --root "E:\Harness"

# macOS
python3 skills/harness-grand-unification/scripts/bootstrap_harness_unification.py --scaffold --wire-rules --root "$HOME/Harness"
```

### 2. 关闭目标桌面端后还原旧电脑迁移包（自动改写跨系统路径！）
> **注意**：导入原生会话前，务必确认新电脑上的 **`Antigravity` + `language_server`、`Codex`、`Cherry Studio`** 均处于关闭状态，避免 SQLite 锁冲突或内存旧态覆盖磁盘。

- **Windows 新电脑**：
  ```powershell
  python restore.py --target-root "E:\Harness" --import-native antigravity,codex,cherry,claude,deepseek
  ```
- **macOS 新电脑**：
  ```bash
  python3 restore.py --target-root "$HOME/Harness" --import-native antigravity,codex,cherry,claude,deepseek
  ```
- 若迁移后旧电脑盘符（如 `D:\Harness`）变为新电脑盘符（如 `E:\Harness`）或 macOS 路径（`~/Harness`），必须确保：
  - Antigravity：`~/.gemini/config/projects/*.json`、`conversation_summaries.db`、`agyhub_summaries_proto.pb` 以及每个 `conversations/<cid>.db` 的 **`trajectory_metadata_blob`** 均已改写为新路径，且所有 `conversations/<cid>.db` 均为 **`PRAGMA user_version = 1` + `WAL`**；
  - Codex：`state_5.sqlite`（`threads.cwd` + `project_roots.path`）与 `.codex-global-state.{json,sqlite}` 已改写；
  - Claude Code：`~/.claude/projects/<新编码路径>/` 与 `~/.claude.json` 已改写；
  - DeepSeek Harness：`~/.dsh/sessions/--<新编码>--/`、`session_projcache` 与 `workspace.json` 已改写。

### 3. 恢复统一 Skills 与 MCP 注册表并对齐全端
```bash
# 拷贝旧电脑 ~/.agents/skills/ 与 ~/.agents/mcp-registry.json 到新电脑 ~/.agents/ 后执行：
python hub.py asset sync-mcp
python hub.py asset wire-rules
```

### 4. 运行验收门禁 + 启动控制台与五端实时同步守护
```bash
# 1. 运行自动化验收门禁（确认 0 异常）
python skills/harness-grand-unification/scripts/bootstrap_harness_unification.py --verify --root "<HARNESS_ROOT>" --json

# 2. 启动统一管理台（含五端实时同步 + Token 省流分析 + 一键生成接手新对话）
python hub.py serve --port 8788
```
打开 `http://127.0.0.1:8788/`，所有迁移过来的项目、五端对话、Skills、MCP、Token 省流诊断与一键接手按钮即刻就绪！

---

## 第四步：多台电脑 Tailscale / SSH 组网协同

1. 在所有电脑安装并登录同一 Tailscale 账号（建议开启 OpenSSH Server 方便高效文件同步与无转义脚本执行）。
2. 在副机上启动轻量化 Harness 控制台或 Remote Agent，在主机控制台左上角「**主机与组网环境 → + 添加电脑**」中一键发现并接入。
3. 把 `~/.agents/skills/harness-grand-unification/` 同步到副机后，按同样流程执行 `--audit` → `--scaffold --backup` → 三区整理 + 深度改库 → 五端原生同步 → `--verify`，即可让每台电脑拥有完全一致的大一统工作台体验。
