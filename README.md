# Harness 控制台 & 五端大一统框架（Unified Harness Console）

> **一台电脑装了 Antigravity、Codex、Claude Code、DeepSeek Harness、Cherry Studio？**
> 用一套「**三区目录宪章 + `~/.agents/` 唯一资产源 + 五端实时原生互通 + 统一 Web 控制台**」，把多端 AI Coding 工具彻底整合为一个井然有序、随时可跨电脑（Windows ↔ macOS）迁移的超级工作台。

---

## 核心特性

1. **五端大一统（Antigravity · Codex · Claude Code · DeepSeek Harness · Cherry Studio）**
   - 统一项目目录树（`工程目录 / 工作目录 / 休眠冷存`），支持批量框选、手柄拖拽、五端同步改名/改路径与操作级一键回滚。
   - **五端实时原生互通守护**（`python hub.py watch` / 随服务自动启动）：在任意一个 Harness 新建工程或发起对话，自动同步到其余端（含完整思考过程与工具操作轨迹，内置防环防锁库保护）。
   - **一键会话总结 & 整项目交接包**：提炼 15 秒速览总结、精选复用提示词、产出成果与跨端共享 `.harness/MEMORY.md`。
2. **统一资产中枢（`~/.agents/`）**
   - Skills 一键去重归口至 `~/.agents/skills/`；MCP 统一登记在 `~/.agents/mcp-registry.json` 并一键分发至 Antigravity / Codex / Claude Code / DeepSeek。
   - 一键写入五端全局规则守卫（`GEMINI.md`、`~/.codex/AGENTS.md`、`~/.claude/CLAUDE.md`、`~/.dsh/AGENTS.md`、`~/.agents/AGENTS.md`），约束所有 Agent 今后新建项目与安装资产都自动走统一规范。
3. **Token、费用与上下文分析**
   - 聚合五端真实 Token 消耗、缓存命中率与节省金额（`¥ CNY` / `$ USD` + 自定义单价），原生支持 Codex `.jsonl.zst` 与 DeepSeek `.v4.jsonl.zstd`。
4. **原地项目瘦身整理 & 跨电脑（Win / Mac）无缝迁移**
   - 一键清理缓存与整理根目录散落文件（100% 可回滚）；一键导出瘦身便携迁移包（`.zip` + 自带 `restore.py`），10 分钟还原到新电脑。
5. **多机 Tailscale 组网协同**
   - 直连 Tailscale 组网电脑（Remote Agent 或远程控制台），支持跨机查看项目/对话/Skills/MCP，并可将大一统 Skill 直接下发到远端主机执行整理。

---

## 快速上手（Windows & macOS 通用）

### 方式一：仅安装「大一统 Skill」（推荐发给任意 Agent 自动执行）

本仓库内置符合开放 Agent Skills 标准的跨平台 Skill：[`skills/harness-grand-unification/`](skills/harness-grand-unification/)。

发布到 GitHub 后，任何 Windows / macOS 用户均可一行安装：
```bash
npx skills add <your-github-user>/<your-repo> --skill harness-grand-unification
```
或在本地直接安装到唯一通用入口 `~/.agents/skills/`：
```bash
python hub.py asset install-skill "./skills/harness-grand-unification"
```
安装后直接对你的 Agent 说：「**按 `harness-grand-unification` 规范整理并大一统我这台电脑的 Harness 项目、会话和资产**」即可全自动执行。

### 方式二：运行完整 Harness 统一管理台（Web UI + 实时同步守护）

环境要求：Python 3.12+（推荐 3.14+ 内置 `compression.zstd`）、Node.js 20+。

```bash
# 1. 构建统一前端
cd studio && npm install && npm run build && cd ..

# 2. 启动唯一前端与后端入口（自动拉起内部 Skills/MCP Worker 与五端实时互通守护）
python hub.py serve --port 8788
```
打开 `http://127.0.0.1:8788/` 即可使用（Windows 也可直接双击 [`start.bat`](start.bat)）。

---

## 常用 CLI 命令

```bash
# 跨平台环境诊断、初始化三区目录与写入五端全局规范守卫
python skills/harness-grand-unification/scripts/bootstrap_harness_unification.py --audit --scaffold --wire-rules

# 手动执行一次五端全量原生会话同步与侧边栏对齐（需先关闭 Codex 与 Cherry Studio）
python harness_hub/three_way_sync.py

# 独立运行五端实时互通监听守护
python hub.py watch --interval 15

# 统一资产中枢（Skills 归口 / MCP 全端对齐 / 全局规范守卫）
python hub.py asset status
python hub.py asset sync-mcp
python hub.py asset wire-rules

# 导出跨电脑瘦身便携迁移包
python hub.py backup --mode zip --dest "<HARNESS_ROOT>/Backups" --native-snapshot
```

---

## 目录结构

```text
├── hub.py                                  # CLI 与统一服务入口
├── start.bat                               # Windows 一键启动
├── skills/
│   └── harness-grand-unification/          # 可独立发布/分发的跨平台大一统 Skill (Win/Mac)
│       ├── SKILL.md
│       ├── references/
│       │   ├── philosophy-and-architecture.md
│       │   └── migration-playbook.md
│       └── scripts/
│           └── bootstrap_harness_unification.py
├── harness_hub/                            # Python 后端（五端适配 / 实时同步 / 资产中枢 / 迁移备份）
└── studio/                                 # React 统一前端 + 内部 TS Skills/MCP Worker
```
