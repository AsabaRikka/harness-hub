import { Check, CloudArrowDown, Copy, Plugs, WarningCircle, X } from '@phosphor-icons/react';
import type { HubProject, TaskMcpConfig, TaskPriority } from '@/lib/hubApi';

interface CreateModalProps {
  open: boolean;
  projectOptions: Array<{ key: string; label: string }>;
  newProj: string;
  newTitle: string;
  newStatus: 'todo' | 'backlog';
  newPriority: TaskPriority;
  newHumanOnly: boolean;
  newWaitsText: string;
  newTagsText: string;
  newDesc: string;
  submitting: boolean;
  setNewProj: (v: string) => void;
  setNewTitle: (v: string) => void;
  setNewStatus: (v: 'todo' | 'backlog') => void;
  setNewPriority: (v: TaskPriority) => void;
  setNewHumanOnly: (v: boolean) => void;
  setNewWaitsText: (v: string) => void;
  setNewTagsText: (v: string) => void;
  setNewDesc: (v: string) => void;
  onClose: () => void;
  onSubmit: (e: React.FormEvent) => void;
}

export function CreateTaskModal(p: CreateModalProps) {
  if (!p.open) return null;
  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
      <form
        onSubmit={p.onSubmit}
        className="w-full max-w-lg rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-2xl p-5 space-y-3.5"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold">新建云端任务</h3>
          <button type="button" onClick={p.onClose} className="p-1 rounded-lg text-[var(--ink-muted)] hover:text-[var(--ink-primary)]">
            <X size={16} />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">所属项目</label>
            <input
              list="taskboard-project-list"
              value={p.newProj}
              onChange={(e) => p.setNewProj(e.target.value)}
              placeholder="项目名或目录名"
              className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
            />
            <datalist id="taskboard-project-list">
              {p.projectOptions.map((o) => (
                <option key={o.key} value={o.key}>{o.label}</option>
              ))}
            </datalist>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">初始列</label>
              <select
                value={p.newStatus}
                onChange={(e) => p.setNewStatus(e.target.value as 'todo' | 'backlog')}
                className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
              >
                <option value="todo">待办 (todo)</option>
                <option value="backlog">暂存 (backlog)</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">优先级</label>
              <select
                value={p.newPriority}
                onChange={(e) => p.setNewPriority(e.target.value as TaskPriority)}
                className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
              >
                <option value="P0">P0 紧急</option>
                <option value="P1">P1 高</option>
                <option value="P2">P2 中</option>
                <option value="P3">P3 低</option>
              </select>
            </div>
          </div>
        </div>

        <div>
          <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">任务标题 *</label>
          <input
            required
            value={p.newTitle}
            onChange={(e) => p.setNewTitle(e.target.value)}
            placeholder="用一句话描述要做什么，以及验收标准"
            className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
          />
        </div>

        <div>
          <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">任务说明 / 边界约束</label>
          <textarea
            rows={3}
            value={p.newDesc}
            onChange={(e) => p.setNewDesc(e.target.value)}
            placeholder="可选：关键文件路径、预期行为或不要触碰的模块"
            className="w-full px-3 py-2 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none resize-y"
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">前置依赖（任务 ID，逗号分隔）</label>
            <input
              value={p.newWaitsText}
              onChange={(e) => p.setNewWaitsText(e.target.value)}
              placeholder="例如: 1, 3"
              className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">标签（逗号分隔）</label>
            <input
              value={p.newTagsText}
              onChange={(e) => p.setNewTagsText(e.target.value)}
              placeholder="例如: bug, ui, cloud"
              className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
            />
          </div>
        </div>

        <div className="flex items-center justify-between gap-3 pt-1">
          <label className="inline-flex items-center gap-2 text-xs cursor-pointer">
            <input type="checkbox" checked={p.newHumanOnly} onChange={(e) => p.setNewHumanOnly(e.target.checked)} className="accent-amber-500" />
            <span>标记为「人工保留」（AI 自动认领时跳过）</span>
          </label>

          <div className="flex items-center gap-2">
            <button type="button" onClick={p.onClose} className="h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] text-xs font-medium">
              取消
            </button>
            <button type="submit" disabled={p.submitting} className="h-9 px-4 rounded-xl btn-primary text-xs font-semibold disabled:opacity-60">
              {p.submitting ? '创建中…' : '创建任务'}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}

interface IssueModalProps {
  open: boolean;
  gitProjects: Array<{ p: HubProject; remote: string }>;
  repoUrl: string;
  projKey: string;
  importing: boolean;
  setRepoUrl: (v: string) => void;
  setProjKey: (v: string) => void;
  onClose: () => void;
  onSubmit: (e: React.FormEvent) => void;
}

export function ImportIssuesModal({
  open,
  gitProjects,
  repoUrl,
  projKey,
  importing,
  setRepoUrl,
  setProjKey,
  onClose,
  onSubmit,
}: IssueModalProps) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
      <form
        onSubmit={onSubmit}
        className="w-full max-w-lg rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-2xl p-5 space-y-3.5"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <CloudArrowDown size={16} className="text-indigo-500" />
            从 GitHub / Gitee 导入 Open Issues 到「暂存」
          </h3>
          <button type="button" onClick={onClose} className="p-1 rounded-lg text-[var(--ink-muted)] hover:text-[var(--ink-primary)]">
            <X size={16} />
          </button>
        </div>

        <p className="text-[11px] text-[var(--ink-muted)]">
          只拉取 Open 状态 Issue，并按 Issue 编号自动去重导入到「暂存」列，确认要做了再拖进「待办」让 Codex 执行。
        </p>

        {gitProjects.length > 0 && (
          <div>
            <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">快捷选择已有 Git 项目</label>
            <select
              value={repoUrl}
              onChange={(e) => {
                const url = e.target.value;
                setRepoUrl(url);
                const matched = gitProjects.find((x) => x.remote === url);
                if (matched) setProjKey(matched.p.folder_name);
              }}
              className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
            >
              {gitProjects.map(({ p, remote }) => (
                <option key={p.id} value={remote}>
                  {p.display_name || p.folder_name} — {remote}
                </option>
              ))}
            </select>
          </div>
        )}

        <div>
          <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">仓库地址 *</label>
          <input
            required
            value={repoUrl}
            onChange={(e) => setRepoUrl(e.target.value)}
            placeholder="https://github.com/owner/repo 或 https://gitee.com/owner/repo"
            className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs font-mono outline-none"
          />
        </div>

        <div>
          <label className="block text-[11px] font-medium text-[var(--ink-muted)] mb-1">归属任务板项目名</label>
          <input
            list="taskboard-project-list"
            value={projKey}
            onChange={(e) => setProjKey(e.target.value)}
            placeholder="留空自动使用仓库名"
            className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
          />
        </div>

        <div className="flex items-center justify-end gap-2 pt-1">
          <button type="button" onClick={onClose} className="h-9 px-3.5 rounded-xl border border-[var(--border-subtle)] text-xs font-medium">
            取消
          </button>
          <button type="submit" disabled={importing} className="h-9 px-4 rounded-xl btn-primary text-xs font-semibold disabled:opacity-60">
            {importing ? '导入中…' : '一键导入到暂存'}
          </button>
        </div>
      </form>
    </div>
  );
}

interface McpModalProps {
  open: boolean;
  loading: boolean;
  config: TaskMcpConfig | null;
  copiedKey: string | null;
  onCopy: (key: string, text: string) => void;
  onClose: () => void;
}

export function McpConnectModal({ open, loading, config, copiedKey, onCopy, onClose }: McpModalProps) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
      <div role="dialog" className="w-full max-w-2xl max-h-[88vh] overflow-y-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-2xl p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Plugs size={18} className="text-indigo-500" weight="duotone" />
            <h3 className="text-sm font-semibold">一键接入 P58 极薄云端 MCP（任务板 + L0/L1/L2）</h3>
          </div>
          <button type="button" onClick={onClose} className="p-1 rounded-lg text-[var(--ink-muted)] hover:text-[var(--ink-primary)]">
            <X size={16} />
          </button>
        </div>

        {loading || !config ? (
          <div className="py-10 text-center text-xs text-[var(--ink-muted)]">正在生成 MCP 接入配置…</div>
        ) : (
          <>
            <div className="rounded-xl border border-indigo-500/25 bg-indigo-500/5 p-3 text-xs space-y-1.5">
              <div className="font-semibold text-[var(--ink-primary)] flex items-center gap-1.5">
                <WarningCircle size={14} className="text-indigo-500" />
                <span>铁律：零向量库 / 零 Embedding 费 / AI 只能推进到「待验收 (review)」</span>
              </div>
              <p className="text-[11px] text-[var(--ink-muted)]">
                除了直接使用上方的「Codex 自动巡回」由云端自动调度执行外，你也可以把下面地址配进 Antigravity / Codex / T3 Code，实现对话内按需查记忆与手动领单。
              </p>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold">Streamable HTTP MCP Endpoint</span>
                <button type="button" onClick={() => onCopy('url', config.mcp_url)} className="inline-flex items-center gap-1 text-[11px] text-indigo-600 dark:text-indigo-400 font-medium">
                  {copiedKey === 'url' ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedKey === 'url' ? '已复制' : '复制地址'}</span>
                </button>
              </div>
              <code className="block px-3 py-2 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs font-mono">
                {config.mcp_url}
              </code>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold">通用 JSON 配置（Antigravity / T3 Code / Claude）</span>
                <button type="button" onClick={() => onCopy('http', config.http_config_json)} className="inline-flex items-center gap-1 text-[11px] text-indigo-600 dark:text-indigo-400 font-medium">
                  {copiedKey === 'http' ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedKey === 'http' ? '已复制' : '复制 JSON'}</span>
                </button>
              </div>
              <pre className="p-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[11px] font-mono overflow-x-auto">
                {config.http_config_json}
              </pre>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold">Codex CLI 配置（~/.codex/config.toml）</span>
                <button type="button" onClick={() => onCopy('toml', config.codex_toml)} className="inline-flex items-center gap-1 text-[11px] text-indigo-600 dark:text-indigo-400 font-medium">
                  {copiedKey === 'toml' ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedKey === 'toml' ? '已复制' : '复制 TOML'}</span>
                </button>
              </div>
              <pre className="p-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[11px] font-mono overflow-x-auto">
                {config.codex_toml}
              </pre>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold">Stdio 桥接兜底（仅支持本地 stdio 的客户端）</span>
                <button type="button" onClick={() => onCopy('stdio', config.stdio_config_json)} className="inline-flex items-center gap-1 text-[11px] text-indigo-600 dark:text-indigo-400 font-medium">
                  {copiedKey === 'stdio' ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedKey === 'stdio' ? '已复制' : '复制 stdio 配置'}</span>
                </button>
              </div>
              <pre className="p-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[11px] font-mono overflow-x-auto">
                {config.stdio_config_json}
              </pre>
            </div>

            <div className="space-y-1.5 pt-1">
              <div className="text-xs font-semibold">暴露的 6 个极薄工具</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {config.tools.map((tool) => (
                  <div key={tool.name} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 p-2.5">
                    <div className="font-mono text-[11px] font-semibold text-indigo-600 dark:text-indigo-400">{tool.name}</div>
                    <div className="text-[11px] text-[var(--ink-muted)] mt-0.5 leading-snug">{tool.description}</div>
                  </div>
                ))}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
