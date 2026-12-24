# 开源发布与社区分发指南（Open-Source Publishing Playbook）

本指南用于将 **Harness 大一统哲学（`harness-grand-unification` Skill）** 与 **Harness Hub 统一管理台前端框架** 安全、干净地公开发布到 GitHub、Skills.sh / ClawHub 等社区平台，让更多多端 AI Coding 用户 3 条命令即可上手。

---

## 一、发布前安全脱敏清单（MANDATORY — 发布前逐项核验）

在 `git push` 到公开仓库之前，**必须 100% 确认仓库中不包含以下任何个人隐私或敏感凭证**：

1. **禁止提交运行时数据目录与本地数据库**：
   确保 `.gitignore` 严格忽略：
   ```gitignore
   data/
   *.sqlite
   *.sqlite-wal
   *.sqlite-shm
   *.db
   *.db-wal
   *.db-shm
   *.pb
   remote_nodes.json
   pricing.json
   live_sync_state.json
   index_cache.json
   token_cache.json
   .env
   .env.*
   studio/node_modules/
   studio/dist/
   __pycache__/
   ```
2. **检查历史 Git Commit 是否误提交过敏感文件**：
   ```bash
   git log --stat -- data/ "*.sqlite" "*.db" "*token*" "*.env"
   ```
   如曾在私有开发期提交过 `data/remote_nodes.json`（含 Tailscale IP / Agent Token）或个人日志，发布开源仓时建议**新建干净的 public release 分支或 squash 初始提交**，避免历史层泄露。
3. **脱敏个人路径与私有代号**：
   - Skill 文档、README、示例截图与默认配置中不得硬编码真实用户名（如 `C:\Users\<realname>`）、内网/Tailscale IP、私有机名（如个人工作站名）、个人 API Key 或未公开的业务项目名。
   - 默认根目录使用占位符 `<HARNESS_ROOT>`，代码里通过 `default_harness_root()` 自动适配 Windows 盘符与 macOS `~/Harness`。
4. **验证开箱零依赖体验**：
   - 在一台全新（或临时新建用户目录）的 Windows / macOS 环境下测试：
     1. `git clone` → `cd studio && npm install && npm run build` → `python hub.py serve --port 8788`
     2. `python skills/harness-grand-unification/scripts/bootstrap_harness_unification.py --audit --json`
     3. 确认 0 报错、0 缺失依赖、0 个人残留数据。

---

## 二、推荐的开源仓库结构（Monorepo：管理台框架 + Skill 一体发布）

```text
harness-hub/
├── README.md                          # 中英双语总览：大一统哲学 + 截图/动图 + 3步安装 + 架构图
├── LICENSE                            # MIT License（最利于社区二次开发与传播）
├── .gitignore                         # 严格屏蔽 data/、*.db、*.sqlite、.env、node_modules/
├── hub.py                             # 零外部 Python 依赖 CLI & 本地服务入口
├── harness_hub/                       # 模块化 Python 后端（五端适配器 / 原生写库 / 实时同步 / Token 优化 / 一键接手）
├── studio/                            # React + Vite + Tailwind 统一前端控制台
├── skills/
│   └── harness-grand-unification/     # 符合 Agent Skills 规范，支持 npx skills add 直接安装
│       ├── SKILL.md
│       ├── references/
│       │   ├── philosophy-and-architecture.md
│       │   ├── migration-playbook.md
│       │   └── open-source-publishing.md
│       └── scripts/
│           └── bootstrap_harness_unification.py
└── docs/                              # 脱敏演示截图、架构图、FAQ
```

---

## 三、多渠道分发方式

1. **GitHub 开源主仓库**：
   - 添加清晰的 Topics 标签：`ai-agents`, `claude-code`, `codex`, `antigravity`, `deepseek`, `mcp`, `agent-skills`, `token-optimization`, `developer-tools`。
   - 发布 GitHub Release（附带预编译的 `studio/dist` 便携包，让不懂 Node 构建的用户下载即 `python hub.py serve` 启动）。
2. **Agent Skills 生态直装（`skills.sh` / `npx skills add`）**：
   - 因 `skills/harness-grand-unification/SKILL.md` 严格遵循标准 YAML frontmatter (`name`, `description`) 与 `references/` + `scripts/` 结构，社区用户可直接运行：
     ```bash
     npx skills add <your-github-username>/harness-hub --skill harness-grand-unification
     ```
   - 装入 `~/.agents/skills/` 后，Antigravity、Codex、Claude Code 均可原生自动识别触发。
3. **社区推广亮点（用户一眼就能看懂的价值）**：
   - **三区目录宪章**：终结满地 `project 1..99`，Win/Mac 一套规范通吃。
   - **五端真互通**：Antigravity / Codex / Claude Code / DeepSeek / Cherry Studio 原生互写，带思考过程，防死循环、防转圈、零锁安全。
   - **资产统一入口 (`~/.agents/`)**：Skill 和 MCP 装一次全端共享。
   - **Token 省流诊断 + 一键生成接手新对话**：精准预估续聊 10 轮/20 轮可省的 Token 与费用，一键浓缩上下文并跨端开启干净新会话。
   - **10 分钟跨电脑无损迁移**：Win ↔ Mac 便携打包、自动路径改写、自带 `--verify` 验收门禁与一键回滚。
