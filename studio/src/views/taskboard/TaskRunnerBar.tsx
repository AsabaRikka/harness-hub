import { ArrowsClockwise, Pause, Play, Robot } from '@phosphor-icons/react';
import type { TaskBoardCounts, TaskRunnerStatus } from '@/lib/hubApi';

interface Props {
  runnerStatus: TaskRunnerStatus | null;
  counts: TaskBoardCounts;
  hasRunningJobs: boolean;
  updatingRunner: boolean;
  dispatchingId: number | 'next' | null;
  onUpdateRunner: (patch: Record<string, any>, toastMsg?: string) => void;
  onDispatchNext: () => void;
}

export function TaskRunnerBar({
  runnerStatus,
  counts,
  hasRunningJobs,
  updatingRunner,
  dispatchingId,
  onUpdateRunner,
  onDispatchNext,
}: Props) {
  const runnerCfg = runnerStatus?.config;
  const pausedSec = runnerCfg?.paused_remaining_sec || 0;
  const codexNodes = (runnerStatus?.nodes || []).filter((n) => n.online && n.has_codex);

  return (
    <div className="surface-card rounded-2xl px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap items-center gap-2.5 text-xs">
        <button
          type="button"
          disabled={updatingRunner}
          onClick={() =>
            onUpdateRunner(
              { enabled: !runnerCfg?.enabled },
              !runnerCfg?.enabled ? '已开启 Codex 后台自动巡回接单' : '已暂停 Codex 自动巡回'
            )
          }
          className={`h-8 px-3 rounded-xl font-semibold inline-flex items-center gap-1.5 border transition ${
            runnerCfg?.enabled
              ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/35'
              : 'bg-[var(--bg-subtle)] text-[var(--ink-secondary)] border-[var(--border-subtle)]'
          }`}
        >
          <Robot size={15} weight="duotone" />
          <span
            className={`w-2 h-2 rounded-full ${
              pausedSec > 0
                ? 'bg-amber-500 animate-pulse'
                : runnerCfg?.enabled
                ? 'bg-emerald-500 animate-pulse'
                : 'bg-slate-400'
            }`}
          />
          <span>{runnerCfg?.enabled ? '自动巡回开启' : '自动巡回关闭'}</span>
          {runnerCfg?.enabled ? <Pause size={12} /> : <Play size={12} />}
        </button>

        {pausedSec > 0 && (
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-xl bg-amber-500/15 text-amber-700 dark:text-amber-300 text-[11px]">
            <span>额度冷却中（剩余 {Math.ceil(pausedSec / 60)} 分钟）</span>
            <button
              type="button"
              onClick={() => onUpdateRunner({ resume_pause: true }, '已解除额度冷却')}
              className="underline font-semibold"
            >
              立即恢复
            </button>
          </div>
        )}

        {hasRunningJobs && (
          <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-amber-500/15 text-amber-700 dark:text-amber-300 text-[11px] font-medium">
            <ArrowsClockwise size={12} className="animate-spin" />
            <span>
              {(runnerStatus?.running_jobs || [])
                .map((j) => `#${j.task_id} 正在 @${j.node_name} 执行…`)
                .join(' · ') || 'Codex 执行中…'}
            </span>
          </div>
        )}

        {!hasRunningJobs && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-[var(--ink-muted)]">
            <span>执行节点：</span>
            {codexNodes.length === 0 ? (
              <span className="text-amber-600 dark:text-amber-400">暂无在线 Codex 节点</span>
            ) : (
              codexNodes.map((n) => (
                <span
                  key={n.id}
                  className="px-2 py-0.5 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[var(--ink-secondary)] font-mono"
                >
                  {n.name} ({n.codex_version || 'codex'})
                </span>
              ))
            )}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <select
          value={runnerCfg?.default_node_id || ''}
          onChange={(e) => onUpdateRunner({ default_node_id: e.target.value })}
          title="首选执行节点"
          className="h-8 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[11px] outline-none"
        >
          <option value="">节点：按项目自动匹配</option>
          {(runnerStatus?.nodes || []).map((n) => (
            <option key={n.id} value={n.id}>
              {n.name} {n.online ? (n.has_codex ? '✓' : '(无codex)') : '(离线)'}
            </option>
          ))}
        </select>

        <select
          value={runnerCfg?.poll_interval_sec || 60}
          onChange={(e) => onUpdateRunner({ poll_interval_sec: Number(e.target.value) })}
          title="巡回间隔"
          className="h-8 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[11px] outline-none"
        >
          <option value={30}>每 30 秒巡回</option>
          <option value={60}>每 1 分钟巡回</option>
          <option value={180}>每 3 分钟巡回</option>
          <option value={300}>每 5 分钟巡回</option>
        </select>

        <select
          value={runnerCfg?.sandbox_mode || 'workspace-write'}
          onChange={(e) => onUpdateRunner({ sandbox_mode: e.target.value })}
          title="Codex 沙箱权限"
          className="h-8 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[11px] outline-none"
        >
          <option value="workspace-write">工作区读写</option>
          <option value="read-only">只读调研</option>
          <option value="danger-full-access">完全权限</option>
        </select>

        <button
          type="button"
          disabled={dispatchingId !== null || counts.todo === 0}
          onClick={onDispatchNext}
          className="h-8 px-3 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-semibold inline-flex items-center gap-1 disabled:opacity-45 transition"
        >
          <Play size={12} weight="fill" />
          <span>{dispatchingId === 'next' ? '派发中…' : '立即捞下一条跑'}</span>
        </button>
      </div>
    </div>
  );
}
