# Harness 大一统哲学与跨平台架构指南

> 一台电脑装了 3～5 个 AI Coding Harness（Antigravity、Codex、Claude Code、DeepSeek Harness、Cherry Studio）之后，如果不做顶层治理，很快会出现五个通病：**目录满地 numbered 编号（`project 1..99`）**、**各端会话割裂无法接力**、**Skills/MCP 东装一个西装一个且大量重复**、**长会话上下文雪球式烧 Token**、**换新电脑（Win/Mac）时迁移成本极高**。
>
> **Harness 大一统**的目标是用一套极简、离线安全、可回滚的工程规范，把所有 Harness 变成「共享同一片磁盘、同一套记忆、同一份资产、实时互通对话、自带省 Token 接手闭环」的协作工作台。

---

## 一、三区目录宪章（3-Zone Workspace Charter）

无论 Windows 还是 macOS，整机只保留**唯一根目录 `<HARNESS_ROOT>`**：
- Windows 推荐：`E:\Harness` 或 `D:\Harness`（优先非系统盘）
- macOS 推荐：`~/Harness`（即 `/Users/<you>/Harness`）

其下严格划分为四大功能区：

```text
<HARNESS_ROOT>/
├── Project Directory/       # 【活跃工程区】每个独立代码/工具/应用一个清晰语义目录（含 .git 与 .harness/MEMORY.md）
├── Working Directory/       # 【活跃工作区】4~6 个稳定主题目录（调研、文案、视频、系统运维等），告别零散文件夹
├── Inactive Projects/       # 【休眠冷存区】历史项目与旧草稿，按 Project / Working 分层，不删数据但彻底移出活跃侧边栏
│   ├── Project Directory/
│   └── Working Directory/
└── Backups/                 # 【安全备份区】历次迁移/同步前的全量快照（含一键还原脚本）+ 跨电脑便携迁移包
```

### 核心约定
1. **语义命名**：严禁 `project 1`、`program 8`、`test` 等无意义目录名。
2. **真搬迁、真改库、不留脏引用**：搬迁目录时必须把真实文件全量迁走并深度改写五端原生库的路径绑定，确认旧目录 `realFiles == 0` 后彻底删除旧目录；**严禁用目录联接（Junction/Symlink）充数掩盖未改写的旧库路径**。
3. **跨平台休眠识别**：任何路径段包含 `Inactive Projects`（不限盘符、不限 Win/Mac、不限本机或远程节点）自动归入「休眠区」，避免污染活跃工作台。
4. **共享记忆锚点**：每个活跃项目根目录维护不超过 40 行的 `.harness/MEMORY.md`（并按需生成 `.harness/HANDOFF.md`），让 5 个客户端打开同一项目时天然共享背景、结构与当前进度，大幅降低冷启动探索 Token。

---

## 二、五端原生存储地图（Windows & macOS 对照表）

| Harness | 平台 | 核心会话 / 状态存储 | Skills 目录 | MCP 配置 | 全局规则文件 |
| --- | --- | --- | --- | --- | --- |
| **Antigravity** | Win / Mac | `~/.gemini/antigravity/conversation_summaries.db` + `agyhub_summaries_proto.pb` + `conversations/<cid>.db` + `annotations/<cid>.pbtxt` + `brain/<cid>/.system_generated/logs/transcript.jsonl` + `~/.gemini/config/projects/*.json` | `~/.agents/skills`（共享）+ `~/.gemini/config/skills` | `~/.gemini/config/mcp_config.json` & `~/.gemini/settings.json` | `~/.gemini/GEMINI.md` |
| **Codex** | Win / Mac | `~/.codex/state_5.sqlite` + `~/.codex/sessions/YYYY/MM/DD/*.jsonl` + `~/.codex/session_index.jsonl` + `~/.codex/.codex-global-state.{json,sqlite}` | `~/.agents/skills`（共享）+ `~/.codex/skills` | `~/.codex/config.toml` (`[mcp_servers.*]`) | `~/.codex/AGENTS.md` |
| **Claude Code** | Win / Mac | `~/.claude/projects/<encoded-cwd>/<uuid>.jsonl` + `~/.claude.json` | `~/.agents/skills`（共享）+ `~/.claude/skills` | `~/.claude.json` (`mcpServers`) | `~/.claude/CLAUDE.md` |
| **DeepSeek Harness** | Win / Mac | `~/.dsh/sessions/--<encoded>--/<sid>/session.v4.jsonl.zstd` + `~/.dsh/storages/session_projcache/sessions/<sid>.json` + `~/.dsh/storages/workspace.json` | `~/.dsh/skills` | `~/.dsh/cordis.patch.yml` (`@deepseek-ai/dsh-mcp-client`) | `~/.dsh/AGENTS.md` |
| **Cherry Studio** | Windows | `%APPDATA%\CherryStudio\Data\cherrystudio.sqlite` | `%APPDATA%\CherryStudio\Data\Skills` | `cherrystudio.sqlite` (`mcp_server` 表) | — |
| **Cherry Studio** | macOS | `~/Library/Application Support/CherryStudio/Data/cherrystudio.sqlite` | `~/Library/Application Support/CherryStudio/Data/Skills` | `cherrystudio.sqlite` (`mcp_server` 表) | — |

> **关键路径编码规则**：
> - **Claude Code**：将路径中所有非 `[A-Za-z0-9]` 字符替换为 `-`（如 `E:\Harness\Demo` → `E--Harness-Demo`；`/Users/alex/Harness/Demo` → `-Users-alex-Harness-Demo`）。
> - **DeepSeek Harness**：`--` + 盘符冒号与路径分隔符替换为 `-` + 非 `[A-Za-z0-9._-]` 字符转 `~{ord:04x}` + `--`（如空格 → `~0020`）。

---

## 三、Antigravity 2.0 原生存储铁律（血泪实战沉淀）

修改或跨端同步 Antigravity 2.0 会话时，**以下 5 条铁律缺一不可**，违背任意一条都会出现「侧边栏看不到对话」「点开一直转圈」「旧对话运行命令报 `no such directory`」或「重启后修改被冲掉」：

1. **离线改库必须同时停掉两个进程**：不仅要关闭 `Antigravity` 主进程，还必须同时终止后台常驻的 **`language_server`**（确认 `0` 残留进程），并删除旧的 `conversation_summaries.db-wal` / `-shm`，否则 `language_server` 会在内存中用旧状态回写覆盖磁盘修改。
2. **项目 JSON 必须严格去重（1 `folderUri` = 1 `project_id`）**：`~/.gemini/config/projects/*.json` 中如果存在多份指向同一 `folderUri` 的重复 JSON，Antigravity 侧边栏只会挂载其中一个 `project_id`，其余 ID 下的会话会被静默隐藏。每个项目 JSON 必须带完整原生字段：`permissionGrants: {"v2Migrated": true}`、`settings: {}`、`isWorkspaceOnly: false`。
3. **绝不允许只写 SQL 裸行（四件套必须齐全）**：Antigravity 2.0 侧边栏与点击加载同时强依赖：
   - `conversations/<cid>.db`（原生 SQLite 轨迹库）；
   - `annotations/<cid>.pbtxt`；
   - `conversation_summaries.db` 中带完整 **`raw_summary` Protobuf**（含 `f1` 标题、`f9` 工作区、`f15.f1` 注释标题、`f17` TrajectoryMetadataBlob 及 `f17.f18` 规范 `project_id`）、`status = 'CASCADE_RUN_STATUS_IDLE'`、`source = ''`、`app_data_dir = 'antigravity'`；
   - **`agyhub_summaries_proto.pb`** 中对应的 `{ f1: cid, f2: raw_summary_pb }` 条目。
4. **`conversations/<cid>.db` 必须设为 `user_version = 1` + `WAL`**：
   - Antigravity 2.0 的 Go 轨迹加载器在打开 `conversations/<cid>.db` 时会校验 `PRAGMA user_version`；如果为 `0`，会直接报错 **`trajectory db is not initialized`**，前端表现为点击对话**无限转圈加载不出来**！
   - 离线建库或原地修复时必须执行：
     ```sql
     PRAGMA journal_mode = WAL;
     -- 建表与写入 trajectory_meta (source=19)、trajectory_metadata_blob (含 f10 默认配置与 f18 project_id)、steps (含 f26/f35/f6)
     PRAGMA user_version = 1;
     PRAGMA wal_checkpoint(TRUNCATE);
     ```
5. **搬迁项目必须真改 `trajectory_metadata_blob`**：旧原生对话运行终端命令时的默认工作目录读取自 `conversations/<cid>.db` 中 `trajectory_metadata_blob`（`id='main'`）的 `f1`（plain `file:///`）与 `f7`（encoded `file:///d%3A/...`）。搬迁目录后必须用 wire-safe Protobuf 改写所有受影响原生 `.db` 的 `trajectory_metadata_blob` 并做 `wal_checkpoint(TRUNCATE)`，才能在不留联接的前提下让旧会话直接在新目录运行命令。

---

## 四、资产统一中枢（`~/.agents/`）与 Windows 防闪退规范

```text
~/.agents/
├── skills/                  # 唯一通用 Skill 安装库（Antigravity / Codex / Claude 原生直读）
├── mcp-registry.json        # 唯一 MCP 注册表（由 Harness Console 一键分发对齐到 4 大桌面端）
└── AGENTS.md                # 全局规范标准源（与 GEMINI.md / .codex/AGENTS.md / CLAUDE.md / .dsh/AGENTS.md 联动）
```

- **去重原则**：原生共享 `~/.agents/skills` 的客户端散落副本（`~/.codex/skills`、`~/.gemini/skills`、`~/.gemini/config/skills`）归口后移入可回滚回收区；不原生扫 `~/.agents/skills` 的客户端目录（如 `~/.dsh/skills`）保留本地可读副本并向上归口共享。
- **规则守卫与体积控制**：用 `<!-- HARNESS-UNIFIED-ASSETS:BEGIN --> ... <!-- HARNESS-UNIFIED-ASSETS:END -->` 幂等块写入全部 5 份全局规则。同时控制全局规则总长度（建议 `< 8K tokens`），避免长篇路由表/模板常驻消耗每轮系统提示词 Token。
- **Windows 终端 / CMD / PowerShell 5.1 防闪退铁律**：
  1. 双击 `.bat` 必须纯 ASCII，仅作薄壳拉起 `powershell.exe -NoLogo -NoExit -ExecutionPolicy Bypass -File "<ASCII>.ps1"`（防止 GBK/CP936 解析 UTF-8 中文路径闪退）。
  2. PowerShell 5.1 严禁 `&&` / `||`（用 `;` 与 `$LASTEXITCODE`）；含中文 `.ps1` 必存 UTF-8 with BOM；多行/含引号脚本一律落盘 `.py`/`.ps1` 再执行，严禁经 SSH/终端硬拼多层转义。
  3. 杀进程前必先 `Get-Process` 确认真实进程名（如 `Antigravity` + `language_server`）；交付前必过语法校验（`python -m py_compile` / `Parser::ParseFile`）。

---

## 五、五端实时互通、防环与 Token 精益治理

1. **防套娃规则（Anti-Loop）**：
   - 所有跨端镜像标题统一带源端前缀（`[Antigravity]` / `[Codex]` / `[Claude Code]` / `[DeepSeek]` / `[Cherry Studio]`），增量同步器仅把**无镜像前缀的原生会话**作为规范源。
   - 标题去重采用**前缀容错匹配 + 64 字符上限**，防止截断标题导致重复触发；同步守护持久化 `synced_pairs`（`source_uid|target_harness`）台账并设单轮熔断上限（`MAX_SYNC_PER_CYCLE = 20`）。
2. **零锁安全策略（Zero-Lock）**：
   - Claude Code、DeepSeek Harness（单文件存储）与 Antigravity（运行中走零额度本地 RPC）支持热写入；
   - Codex 与 Cherry Studio 检测到客户端运行时自动挂起队列，退出释放 SQLite 锁后自动补齐。
3. **Token 统计不重复计费 + 一键精简接手**：
   - 跨端同步镜像本身产生 0 独立 API 扣费，控制台对其展示「`镜像 · 原 X tok · ¥Y`」参考徽章但不计入项目/全局总花费，且列表默认原生优先排序。
   - 诊断引擎自动识别上下文雪球（`O(N²)`）、低缓存命中、高价模型过配、全局规则臃肿与缺少 `.harness/MEMORY.md`。
   - 当会话上下文超过 35% 时，通过 **「一键生成省 Token 接手新对话」** 自动提炼 ~2K tokens 接手简报（含 Git 分支/提交、修改文件、近期需求与 `.harness/MEMORY.md`），提前测算续聊 10 轮 / 20 轮可省的 Token 与费用，一键在多端原生创建干净新会话并更新 `.harness/HANDOFF.md`。
