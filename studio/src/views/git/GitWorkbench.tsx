import {
  ArrowDown,
  ArrowUp,
  Check,
  CircleNotch,
  ClockCounterClockwise,
  CloudArrowUp,
  Code,
  Folder,
  FolderOpen,
  GitBranch,
  LinkSimple,
  Moon,
  Trash,
} from '@phosphor-icons/react';
import { hubApi, type GitDetails, type GitProviderId, type HubProject } from '@/lib/hubApi';
import { classifyGitSpace } from './GitRepoSidebar';

interface Props {
  details: { project: HubProject; git: GitDetails } | null;
  loadingDetails: boolean;
  busy: boolean;
  commitMsg: string;
  onCommitMsgChange: (v: string) => void;
  onRunAction: (fn: () => Promise<any>, okMsg: string) => void;
  onOpenDiff: (file?: string, commit?: string) => void;
  onOpenBranchModal: () => void;
  onOpenRemoteModal: () => void;
  onOpenPublish?: (provider: GitProviderId) => void;
  onOpenProviderSettings?: () => void;
  onNotify: (msg: string) => void;
}

export function GitWorkbench({
  details,
  loadingDetails,
  busy,
  commitMsg,
  onCommitMsgChange,
  onRunAction,
  onOpenDiff,
  onOpenRemoteModal,
  onOpenBranchModal,
  onOpenPublish,
  onNotify,
}: Props) {
  if (loadingDetails && !details) {
    return (
      <div className="surface-card rounded-2xl p-12 flex items-center justify-center gap-2 text-xs text-[var(--ink-muted)]">
        <CircleNotch size={16} className="animate-spin text-[var(--accent)]" />
        <span>正在读取仓库状态与提交历史…</span>
      </div>
    );
  }

  if (!details) {
    return (
      <div className="surface-card rounded-2xl p-10 text-center text-sm text-[var(--ink-muted)]">
        在左侧选择一个项目查看 Git 工作台
      </div>
    );
  }

  const space = classifyGitSpace({
    ...details.git,
    status: details.project.status || details.git.status,
    root_group: details.project.root_group || details.git.root_group,
    path: details.project.path || details.git.path,
    category: details.project.category || details.git.category,
  });
  const spaceBadge =
    space === 'project' ? (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10.5px] font-medium bg-sky-500/10 text-sky-700 dark:text-sky-300">
        <Code size={11} weight="bold" /> 工程目录
      </span>
    ) : space === 'working' ? (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10.5px] font-medium bg-amber-500/12 text-amber-700 dark:text-amber-300">
        <Folder size={11} weight="bold" /> 工作目录
      </span>
    ) : (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10.5px] font-medium bg-indigo-500/12 text-indigo-700 dark:text-indigo-300">
        <Moon size={10} weight="fill" /> 休眠冷库
      </span>
    );

  const openLocalFolder = () => {
    hubApi
      .openFolder(details.project.id)
      .then((res) => {
        if (res.headless_desktop && res.opened) {
          navigator.clipboard?.writeText(res.opened).catch(() => {});
          onNotify(res.hint || `已复制目录路径：${res.opened}`);
        } else {
          onNotify(`已打开本地目录：${res.opened || details.project.path}`);
        }
      })
      .catch((e) => onNotify(e?.message || '打开目录失败'));
  };

  if (!details.git.is_git) {
    return (
      <div className="surface-card rounded-2xl p-6 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              {spaceBadge}
              <span className="px-2 py-0.5 rounded-md text-[10.5px] bg-[var(--bg-subtle)] text-[var(--ink-muted)]">
                尚未初始化 Git
              </span>
            </div>
            <h3 className="text-base font-bold text-[var(--ink-primary)] break-words">
              {details.project.display_name || details.project.folder_name}
            </h3>
            <div className="text-xs font-mono text-[var(--ink-muted)] break-all">{details.project.path}</div>
          </div>
          <button
            type="button"
            onClick={openLocalFolder}
            className="btn-secondary h-8 px-2.5 rounded-xl text-xs inline-flex items-center gap-1 shrink-0"
          >
            <FolderOpen size={13} /> 打开目录
          </button>
        </div>

        <p className="text-xs text-[var(--ink-secondary)] leading-relaxed">
          一键初始化 Git 仓库并自动生成防膨胀 <code className="px-1 py-0.5 rounded bg-[var(--bg-subtle)]">.gitignore</code>
          （自动屏蔽 node_modules、.venv、模型权重与大体积视频），并完成首次存档提交。所有操作支持在「回滚与设置」一键撤销。
        </p>

        <div className="flex flex-wrap items-center gap-2">
          <button
            disabled={busy}
            onClick={() =>
              onRunAction(
                () => hubApi.gitInit(details.project.id, true, true),
                '已初始化 Git 仓库并生成防膨胀 .gitignore'
              )
            }
            className="btn-secondary h-9 px-4 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-60"
          >
            {busy ? <CircleNotch size={14} className="animate-spin" /> : <GitBranch size={14} />}
            仅本地初始化 Git + .gitignore + 首次提交
          </button>
          {onOpenPublish && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => onOpenPublish('github')}
                className="h-9 px-4 rounded-xl text-xs font-semibold bg-slate-900 hover:bg-slate-800 dark:bg-slate-100 dark:hover:bg-white dark:text-slate-900 text-white inline-flex items-center gap-1.5 disabled:opacity-60 transition"
              >
                <CloudArrowUp size={15} weight="bold" /> 初始化并推送 GitHub
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onOpenPublish('gitee')}
                className="h-9 px-4 rounded-xl text-xs font-semibold bg-rose-600 hover:bg-rose-700 text-white inline-flex items-center gap-1.5 disabled:opacity-60 transition"
              >
                <CloudArrowUp size={15} weight="bold" /> 初始化并推送 Gitee
              </button>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {/* Branch & Remote Header Card */}
      <div className="surface-card rounded-2xl p-4 space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              {spaceBadge}
              <span className="px-2 py-0.5 rounded-md text-[10.5px] font-mono bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                Git 已接入
              </span>
              {details.git.dirty_count > 0 ? (
                <span className="px-2 py-0.5 rounded-md text-[10.5px] font-medium bg-amber-500/14 text-amber-700 dark:text-amber-300">
                  {details.git.dirty_count} 处未提交改动
                </span>
              ) : (
                <span className="px-2 py-0.5 rounded-md text-[10.5px] bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                  工作区干净
                </span>
              )}
              {details.git.ahead > 0 && (
                <span className="px-2 py-0.5 rounded-md text-[10.5px] font-mono bg-sky-500/12 text-sky-600 dark:text-sky-400">
                  待推送 ↑{details.git.ahead}
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-baseline gap-2">
              <h3 className="text-[15px] font-bold tracking-tight text-[var(--ink-primary)] break-words">
                {details.project.display_name || details.project.folder_name}
              </h3>
              <span className="text-[11px] font-mono text-[var(--ink-muted)] break-all">{details.project.path}</span>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={openLocalFolder}
              className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] inline-flex items-center gap-1"
            >
              <FolderOpen size={12} /> 打开目录
            </button>
            {!details.git.has_gitignore && (
              <button
                type="button"
                disabled={busy}
                onClick={() => onRunAction(() => hubApi.gitGitignore(details.project.id), '已生成防膨胀 .gitignore')}
                className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] disabled:opacity-60"
              >
                补齐 .gitignore
              </button>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={details.git.branch}
            disabled={busy}
            onChange={(e) =>
              onRunAction(() => hubApi.gitBranch(details.project.id, e.target.value, false), `已切换到分支 ${e.target.value}`)
            }
            className="h-8 px-2.5 rounded-xl text-xs font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
          >
            {(details.git.branches.length ? details.git.branches : [{ name: details.git.branch, current: true }]).map((b) => (
              <option key={b.name} value={b.name}>
                {b.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={busy}
            onClick={onOpenBranchModal}
            className="btn-secondary h-8 px-2.5 rounded-xl text-xs inline-flex items-center gap-1"
          >
            <GitBranch size={13} /> 新建分支
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onOpenRemoteModal}
            className="btn-secondary h-8 px-2.5 rounded-xl text-xs inline-flex items-center gap-1"
          >
            <LinkSimple size={13} /> {details.git.remote_url ? '改远端' : '绑定远端'}
          </button>
          <button
            type="button"
            disabled={busy || !details.git.remote_url}
            onClick={() => onRunAction(() => hubApi.gitPull(details.project.id), '已拉取远端更新')}
            className="btn-secondary h-8 px-2.5 rounded-xl text-xs inline-flex items-center gap-1 disabled:opacity-40"
          >
            <ArrowDown size={13} /> Pull
          </button>
          <button
            type="button"
            disabled={busy || !details.git.remote_url}
            onClick={() => onRunAction(() => hubApi.gitPush(details.project.id), '已推送到远端')}
            className="btn-primary h-8 px-3 rounded-xl text-xs font-medium inline-flex items-center gap-1 disabled:opacity-40"
          >
            <ArrowUp size={13} /> Push
          </button>
          {onOpenPublish && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => onOpenPublish('github')}
                className="h-8 px-3 rounded-xl text-xs font-medium bg-slate-900 hover:bg-slate-800 dark:bg-slate-100 dark:hover:bg-white dark:text-slate-900 text-white inline-flex items-center gap-1 disabled:opacity-60 transition"
                title="自动提交改动并在 GitHub 创建或绑定远程仓库后直接推送"
              >
                <CloudArrowUp size={13} weight="bold" /> 推送到 GitHub
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onOpenPublish('gitee')}
                className="h-8 px-3 rounded-xl text-xs font-medium bg-rose-600 hover:bg-rose-700 text-white inline-flex items-center gap-1 disabled:opacity-60 transition"
                title="自动提交改动并在 Gitee 创建或绑定远程仓库后直接推送"
              >
                <CloudArrowUp size={13} weight="bold" /> 推送到 Gitee
              </button>
            </>
          )}
        </div>

        <div className="text-[11px] font-mono text-[var(--ink-muted)] truncate">
          origin: {details.git.remote_url || '未绑定远程仓库'}
        </div>
      </div>

      {/* Working Tree Changes */}
      <div className="surface-card rounded-2xl p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-semibold text-[var(--ink-secondary)]">
            工作区改动（{details.git.dirty_count}）
          </span>
          {details.git.dirty_count > 0 && (
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                onRunAction(
                  () => hubApi.gitDiscard(details.project.id),
                  '已安全清空工作区（改动已暂存，可一键撤销）'
                )
              }
              className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] inline-flex items-center gap-1 disabled:opacity-60"
            >
              <Trash size={12} /> 安全清空改动
            </button>
          )}
        </div>

        {details.git.dirty_count > 0 && (
          <div className="flex gap-2">
            <input
              value={commitMsg}
              onChange={(e) => onCommitMsgChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !busy) {
                  onRunAction(async () => {
                    const r = await hubApi.gitCommit(details.project.id, commitMsg);
                    onCommitMsgChange('');
                    return r;
                  }, 'Git 提交成功（支持一键撤销）');
                }
              }}
              placeholder="输入提交说明（留空自动生成时间戳存档，回车提交）"
              className="flex-1 h-8 px-3 rounded-xl text-xs bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                onRunAction(async () => {
                  const r = await hubApi.gitCommit(details.project.id, commitMsg);
                  onCommitMsgChange('');
                  return r;
                }, 'Git 提交成功（支持一键撤销）')
              }
              className="btn-primary h-8 px-3.5 rounded-xl text-xs font-medium inline-flex items-center gap-1 disabled:opacity-60"
            >
              {busy ? <CircleNotch size={13} className="animate-spin" /> : <Check size={13} weight="bold" />} 提交
            </button>
          </div>
        )}

        <div className="max-h-[220px] overflow-y-auto space-y-1">
          {details.git.changes.length === 0 ? (
            <div className="text-xs text-[var(--ink-muted)] py-2">工作区干净，暂无未提交文件</div>
          ) : (
            details.git.changes.map((ch) => (
              <button
                key={ch.path}
                type="button"
                onClick={() => onOpenDiff(ch.path, '')}
                className="w-full px-2.5 py-1.5 rounded-lg hover:bg-[var(--bg-subtle)] flex items-center gap-2 text-left text-xs transition"
              >
                <span
                  className={`px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0 ${
                    ch.untracked
                      ? 'bg-emerald-500/12 text-emerald-600 dark:text-emerald-400'
                      : 'bg-amber-500/12 text-amber-600 dark:text-amber-400'
                  }`}
                >
                  {ch.label}
                </span>
                <span className="font-mono truncate">{ch.path}</span>
              </button>
            ))
          )}
        </div>
      </div>

      {/* Commit History */}
      <div className="surface-card rounded-2xl p-4 space-y-2">
        <div className="text-xs font-semibold text-[var(--ink-secondary)]">
          提交历史（{details.git.commits.length} 条 · 点击查看 Diff）
        </div>
        <div className="max-h-[300px] overflow-y-auto space-y-1">
          {details.git.commits.map((c) => (
            <div
              key={c.hash}
              className="px-2.5 py-2 rounded-xl hover:bg-[var(--bg-subtle)] flex items-center justify-between gap-2 transition"
            >
              <div className="min-w-0 flex-1 cursor-pointer" onClick={() => onOpenDiff('', c.hash)}>
                <div className="text-xs font-medium truncate">{c.subject}</div>
                <div className="text-[11px] text-[var(--ink-muted)] font-mono mt-0.5">
                  {c.short_hash} · {c.rel_date} · {c.author}
                </div>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  onRunAction(
                    () => hubApi.gitRestore(details.project.id, c.hash),
                    `已安全回退到 ${c.short_hash}（可一键撤销）`
                  )
                }
                className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] inline-flex items-center gap-1 shrink-0 disabled:opacity-60"
              >
                <ClockCounterClockwise size={12} /> 回退
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
