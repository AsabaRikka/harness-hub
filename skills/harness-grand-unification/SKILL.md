---
name: harness-grand-unification
description: >
  Cross-platform (Windows & macOS) Agent Harness Grand Unification skill. Use when the user wants
  to organize scattered AI coding projects and conversations across Antigravity, Codex, Claude Code,
  DeepSeek Harness, and Cherry Studio into one clean 3-zone workspace, rename unnamed numbered folders
  (project 1 / program 2) and truly rewrite native client DBs without leaving legacy folders/junctions,
  unify Skills/MCPs/Rules under ~/.agents/, enable loop-safe real-time 5-harness conversation sync,
  optimize Token usage with one-click clean takeover sessions, migrate projects & Harness Console
  to a new Windows/Mac computer, apply the workflow to a remote machine over Tailscale/SSH, or
  package and publish this unification framework openly.
---

# Harness Grand Unification (五端大一统工作流)

Turn fragmented multi-agent chaos (`project 1..99`, scattered Skills/MCPs, isolated client histories, runaway context token burn) into **one unified workspace, one shared memory, one asset entry (`~/.agents/`), loop-safe 5-harness conversation continuity, and token-aware takeover workflows** across **Antigravity, Codex, Claude Code, DeepSeek Harness, and Cherry Studio** on **Windows & macOS**.

> - Deep architecture, Win/macOS native storage map, Antigravity 2.0 protobuf invariants & anti-loop design: read `references/philosophy-and-architecture.md`.
> - Old-PC → New-PC (Win ↔ Mac) full migration & Harness Console deployment: read `references/migration-playbook.md`.
> - Open-source sanitization, packaging & publishing to GitHub / Skills registries: read `references/open-source-publishing.md`.

---

## Core Philosophy (大一统五原则)

1. **三区目录宪章 (3-Zone Workspace Charter)** — Choose ONE dedicated root (`E:\Harness` / `D:\Harness` on Windows, `~/Harness` on macOS):
   - `<HARNESS_ROOT>/Project Directory/<清晰语义项目名>/` — Active standalone code/app/tool engineering projects (each with `.git` + `.harness/MEMORY.md`).
   - `<HARNESS_ROOT>/Working Directory/<主题工作区>/` — Active non-code workstreams (research, copywriting, media workflows, ops) grouped into 4–6 stable thematic folders.
   - `<HARNESS_ROOT>/Inactive Projects/{Project Directory, Working Directory}/` — Dormant/archived projects moved out of active sidebars without deleting a single file or conversation (detected drive- and OS-agnostically by `Inactive Projects` path segment).
   - `<HARNESS_ROOT>/Backups/` — Timestamped pre-migration backups + runnable `restore.ps1` / `restore.sh` + portable cross-PC bundles.
2. **真搬迁、真改库、不留脏引用 (True Relocation, Zero Stray Junctions)** — When moving/renaming a project, physically move ALL files to `<HARNESS_ROOT>/...`, deeply rewrite EVERY client's native DB/protobuf/JSONL path binding (including Antigravity's `conversations/<cid>.db` `trajectory_metadata_blob`), and **delete the empty legacy folders completely** (`gemini project`, `codex project`, `claude project`, `cherry project`). Never cheat by leaving directory junctions/symlinks behind in old user folders.
3. **先快照、离线写库、100% 无损可回滚 (Backup-First & Offline-Safe DB Writes)** — Always create a timestamped backup + restore script before mutations. Never mutate `state_5.sqlite` (Codex), `cherrystudio.sqlite` (Cherry Studio), or `conversation_summaries.db` / `agyhub_summaries_proto.pb` / `conversations/*.db` (Antigravity) while the owning desktop process (`Codex`, `Cherry Studio`, or BOTH `Antigravity` AND `language_server`) is running.
4. **资产唯一真理源 (`~/.agents/`) + 平台脚本防闪退守卫** — Converge all Skills into `~/.agents/skills/` and MCPs into `~/.agents/mcp-registry.json`; inject the idempotent `<!-- HARNESS-UNIFIED-ASSETS:BEGIN -->` guard (covering 3-Zone Workspace, `~/.agents/` Assets, and Windows CMD/PowerShell 5.1 Anti-Crash Iron Rules) into all 5 global instruction files.
5. **新建即互通 + Token 精益治理 (Create-Once Sync-Everywhere + Token Governance)** — New projects and sessions propagate across all installed Harnesses with strict anti-loop deduplication; synced mirrors never double-count Token spend; bloated sessions (>35% context) are distilled into ~2K-token clean takeover conversations (`.harness/HANDOFF.md` + `.harness/MEMORY.md`) with pre-calculated 10-turn/20-turn token savings.

---

## 6-Phase Execution SOP

### Phase 1 — Cross-Platform Audit (Read-Only)
Run the zero-dependency auditor first on the target machine (Windows or macOS; over SSH/Tailscale if operating on a remote PC):

```bash
python scripts/bootstrap_harness_unification.py --audit --json
```

Inspect:
- Detected OS (`win32` / `darwin`), available runtimes (`python`, `node`, `sqlite3`), and installed Harnesses.
- Running desktop processes (`Antigravity`, `language_server`, `Codex`, `Cherry Studio`, `DeepSeek`) — **flag every locked DB before any write**.
- Scattered legacy folders (`gemini project`, `codex project`, `claude project`, `cherry project`, Desktop/Temp clutter) and unnamed `project N` / `program N` directories.
- Duplicate Antigravity project JSONs (`~/.gemini/config/projects/*.json` sharing the same `folderUri`), `user_version = 0` broken Antigravity `.db` files, and Skills/MCP duplication.

### Phase 2 — Backup & 3-Zone Scaffold
1. Pick ONE high-capacity root (`E:\Harness` or `D:\Harness` on Windows; `~/Harness` on macOS).
2. Run scaffold + backup (automatically writes a runnable `restore.ps1` / `restore.sh` inside the backup folder):
   ```bash
   python scripts/bootstrap_harness_unification.py --scaffold --root "<HARNESS_ROOT>" --backup
   ```
3. Verify `<HARNESS_ROOT>/Backups/pre_unify_<ts>/` contains every detected DB/config (`conversation_summaries.db`, `agyhub_summaries_proto.pb`, `config/projects`, `state_5.sqlite`, `cherrystudio.sqlite`, `~/.claude.json`, `~/.claude/projects`, `~/.dsh/storages`, `~/.dsh/cordis.patch.yml`) plus the restore script.

### Phase 3 — Semantic Classification, Physical Relocation & Deep Native Path Rewrite
For every discovered project folder (inspecting folder contents + conversation titles/first turns):
1. **Classify** into `Project Directory` (active engineering/code), `Working Directory` (4–6 stable thematic folders), or `Inactive Projects/{Project Directory, Working Directory}` (dormant/archived — never delete user files).
2. **Rename** every `project N` / `program N` into a concise, clear semantic name. Check EVERY old folder for leftover real files (e.g., APKs, assets, scripts) and move them cleanly BEFORE removing the empty legacy folder.
3. **Atomically Rewrite Paths Across ALL 5 Harnesses** (with owning clients closed!):
   - **Antigravity (CRITICAL — 4-File Complete Rewrite)**:
     1. Stop **BOTH** `Antigravity` AND `language_server` (verify `0` remaining processes), and delete stale `conversation_summaries.db-wal` / `-shm`.
     2. **Deduplicate `~/.gemini/config/projects/*.json`**: strictly **1 canonical JSON per `folderUri`** (keep full native fields: `permissionGrants: {"v2Migrated": true}, settings: {}, isWorkspaceOnly: false`; delete duplicate JSONs that share the same `folderUri`).
     3. **Rewrite EVERY native `conversations/<cid>.db`** whose `trajectory_metadata_blob` (`id = 'main'`) still holds an old URI: wire-safely rewrite `f1` (plain `file:///...`), `f7` (colon-encoded `file:///d%3A/...`), `f18` (canonical `project_id`), and any nested `file://` URIs, then run `PRAGMA wal_checkpoint(TRUNCATE)`. **Never skip this step — this is what prevents old sessions from failing with `no such directory`!**
     4. **Update `conversation_summaries.db`** (`workspace_uris`, canonical `project_id` — eliminate `outside-of-project` orphans — and wire-safely update `raw_summary` `f1`, `f9`, `f15.f1`, `f17.f1`, `f17.f7`, `f17.f18`), update `annotations/<cid>.pbtxt`, and rebuild **`agyhub_summaries_proto.pb`** from all valid rows.
   - **Codex**: Update `threads.cwd` (both active AND archived rows), `project_roots.path` in `state_5.sqlite`, `session_meta.cwd` in `sessions/` & `archived_sessions/*.jsonl`, and `electron-saved-workspace-roots` in `.codex-global-state.{json,sqlite}`. Re-home date-stamped `Documents/Codex/YYYY-MM-DD/*` and `Temp/*probe*` folders into `Working Directory`.
   - **Cherry Studio**: Update `agent_workspace.path` & `name` in `cherrystudio.sqlite` (demote dormant workspaces to `type='system'`; register active 3-zone workspaces as `type='user'`).
   - **Claude Code**: Rewrite `cwd` inside `~/.claude/projects/<encoded>/<uuid>.jsonl`, move to the new encoded directory, and update `~/.claude.json` `projects`.
   - **DeepSeek Harness**: Rewrite `record.identity.cwd` & `workingDirectory` in `~/.dsh/storages/session_projcache/sessions/*.json`, move `~/.dsh/sessions/--*--` (including `default-workspace`), update `~/.dsh/storages/workspace.json`, and fix any moved local MCP paths in `~/.dsh/cordis.patch.yml`.
4. **Delete Empty Legacy Folders Completely**: Once verified `realFiles == 0`, remove `gemini project`, `codex project`, `claude project`, `cherry project` cleanly — zero junctions, zero empty shells.
5. **Normalize All Conversation Titles**: Replace raw IPs, `未命名对话`, English auto-titles (if user prefers Chinese), or giant pasted prompts with concise 8–22 char semantic titles across SQL columns, `raw_summary` protobuf, `annotations/*.pbtxt`, `agyhub_summaries_proto.pb`, Codex `session_index.jsonl`, Claude `custom-title`, DeepSeek `projcache`, and Cherry Studio `agent_session.name`.

### Phase 4 — 5-Way Native Conversation Sync (Zero-Spinner & Anti-Loop)
With `Codex`, `Cherry Studio`, and (for offline writes) `Antigravity` + `language_server` closed:
1. Run 5-way deduplicated native sync (`python harness_hub/three_way_sync.py`):
   - **Anti-Loop Invariants**: Only sync canonical (non-mirror-prefixed) conversations; normalize & prefix-match titles (capped at 64 chars) so truncated titles NEVER re-trigger sync loops; persist `synced_pairs` (`source_uid|target_harness`) with a per-cycle circuit breaker (`MAX_SYNC_PER_CYCLE = 20`).
   - **Antigravity 2.0 Zero-Spinner Native DB Contract (MANDATORY)**:
     Every synced conversation written into Antigravity offline MUST create ALL 4 artifacts:
     - `conversations/<cid>.db` initialized with **`PRAGMA journal_mode = WAL;`**, **`PRAGMA user_version = 1;`**, `trajectory_meta (source = 19)`, `trajectory_metadata_blob` (with `f10` default config + `f18` canonical `project_id`), wire-safe `steps` (with `f26` status transition, `f35` step UUID, `f6` bot message ID), finalized with **`PRAGMA wal_checkpoint(TRUNCATE);`**! *(Missing `PRAGMA user_version = 1` triggers `trajectory db is not initialized` and an infinite loading spinner!)*
     - `annotations/<cid>.pbtxt`
     - `conversation_summaries.db` row with valid `raw_summary` protobuf blob, `status = 'CASCADE_RUN_STATUS_IDLE'`, `source = ''`, `app_data_dir = 'antigravity'`
     - Entry appended/rebuilt in `agyhub_summaries_proto.pb`
   - **NEVER write bare SQL-only rows into `conversation_summaries.db`** (Antigravity 2.0 ignores them and shows `No conversations yet`).
2. Align every client's sidebar so all 5 clients display the exact same clean list of active `Project Directory` + `Working Directory` workspaces.

### Phase 5 — Unified Asset Hub (`~/.agents/`), Global Rules Guard & Token Governance
1. **Skills**: Promote unique/newer user Skills into `~/.agents/skills/`. Remove redundant duplicates from natively-shared dirs (`~/.codex/skills`, `~/.gemini/skills`, `~/.gemini/config/skills` → rollback trash), while preserving client-isolated dirs (`~/.claude/skills`, `~/.dsh/skills`).
2. **MCPs**: Converge all MCP declarations into `~/.agents/mcp-registry.json` and distribute cleanly (`python hub.py asset sync-mcp`).
3. **Global Rules Guard (5 Files + Windows Anti-Crash Iron Rules)**:
   ```bash
   python scripts/bootstrap_harness_unification.py --wire-rules --root "<HARNESS_ROOT>"
   ```
   Monitor global rule file size (`GEMINI.md` / `CLAUDE.md` > 10K tokens wastes permanent context on every turn — offload long tables into on-demand Skill `references/`).
4. **Shared Memory & Token-Saving Takeover**:
   - Ensure active projects have a concise (<40 lines) `.harness/MEMORY.md` to eliminate repetitive cold-start exploration.
   - Use Harness Console's **Token Savings Advisor** & **One-Click Clean Takeover (`生成接手新对话`)** whenever a session exceeds 35% context window to cut subsequent 10-turn/20-turn token costs by 70–99%.

### Phase 6 — Real-Time Sync Daemon, Harness Console & Mandatory Acceptance Gates
1. Start the unified Harness Console (`python hub.py serve --port 8788`), which serves the full web UI (Projects & 5-Harness Conversations, Token Analytics & Savings Advisor + One-Click Takeover, Git Manager, Unified Assets, Multi-Machine Tailscale Nodes) and runs the background real-time watcher (`harness_hub/live_sync_daemon.py`).
2. **Mandatory Automated Verification Gate** — run BEFORE claiming completion:
   ```bash
   python scripts/bootstrap_harness_unification.py --verify --root "<HARNESS_ROOT>" --json
   ```
   Do NOT report done until **ALL 6 gates pass**:
   - **Zero stray dirs & zero junctions**: No leftover `gemini project` / `codex project` / `claude project` / `project N` / `program N` folders or compatibility junctions.
   - **Antigravity DB integrity = 100%**: `0` duplicate project JSONs per `folderUri`, `0` `conversations/*.db` with `user_version != 1`, `0` empty `raw_summary` rows, `agyhub_summaries_proto.pb` count matches `conversation_summaries.db`, and **after restarting Antigravity**, `language_server.log` has `0` `trajectory db is not initialized` errors and `dropped 0`.
   - **Zero orphans & zero mirror storms**: `unassigned_conversations == 0`, no duplicate mirror-of-mirror rows, and inactive projects cleanly separated under `Inactive Projects`.
   - **Readable titles**: Every visible active conversation has a concise semantic title.
   - **Full cross-harness coverage**: Every active project has synced conversations across all installed Harnesses, and clicking a synced conversation in Antigravity renders immediately (no spinner).
   - **Zero UI/API errors**: 0 browser console errors and 0 failed HTTP requests on `http://127.0.0.1:8788/`.

---

## Remote Machine Unification Over Tailscale / SSH
When unifying a second Windows/Mac PC over Tailscale:
- Prefer **SSH + SCP** (when port 22 is open) or DeskCraft Remote Agent for bulk transfers; never inline huge multi-KB PowerShell strings with nested quotes over SSH — always write a UTF-8-with-BOM `.ps1` (Windows) or `.sh` (macOS) file locally, `scp` it over, and execute `-File`.
- On Windows remote hosts without Python installed, use native `node.exe` / `sqlite3.exe` (or `scp` small metadata dumps to the local Python workstation, process wire-safely locally, and `scp` back).
- **Never overwrite an active remote `conversation_summaries.db` with a stale snapshot** — patch individual `conversations/<cid>.db` files in-place when upgrading PRAGMAs or `trajectory_metadata_blob` so recent user chats are 100% preserved.

---

## Safety Boundaries (NEVER Violate)
- **Never permanently delete** user project files, Skill directories, or native DBs — move dormant projects to `Inactive Projects` and snapshot every DB before writes. Only delete legacy parent folders (`gemini project`, etc.) AFTER confirming `realFiles == 0`.
- **Never mutate SQLite DBs while their desktop app is running** — stop `Antigravity` + `language_server` (for offline AG writes), `Codex`, or `Cherry Studio` first, verify `0` running processes, and clean stale `-wal`/`-shm` when swapping DBs.
- **Never commit secrets, API tokens, Tailscale tokens, personal DBs, or private paths** when publishing this Skill or Harness Console publicly (follow `references/open-source-publishing.md`).
