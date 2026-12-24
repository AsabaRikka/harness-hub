import {
  ArrowsClockwise,
  ArrowUUpLeft,
  ChatCircleText,
  CheckCircle,
  Lock,
  Play,
  User,
} from '@phosphor-icons/react';
import type { HubTask, TaskStatus } from '@/lib/hubApi';
import { PRIO_STYLE } from './constants';

interface Props {
  task: HubTask;
  dispatchingId: number | 'next' | null;
  onDragStart: (id: number) => void;
  onDragEnd: () => void;
  onOpen: (task: HubTask) => void;
  onDispatch: (taskId: number, nodeId?: string) => void;
  onMoveStatus: (task: HubTask, status: TaskStatus, msg?: string) => void;
}

export function TaskCard({
  task: t,
  dispatchingId,
  onDragStart,
  onDragEnd,
  onOpen,
  onDispatch,
  onMoveStatus,
}: Props) {
  return (
    <div
      draggable
      onDragStart={() => onDragStart(t.id)}
      onDragEnd={onDragEnd}
      onClick={() => onOpen(t)}
      className={`group rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/55 hover:bg-[var(--bg-subtle)] hover:border-[var(--border-strong)] p-3 cursor-pointer transition space-y-2 ${
        t.is_blocked ? 'opacity-65' : ''
      }`}
    >
      <div className="flex items-center justify-between gap-1.5">
        <div className="flex items-center gap-1.5 min-w-0">
          <span className="font-mono text-[10.5px] text-[var(--ink-muted)] shrink-0">#{t.id}</span>
          <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded border shrink-0 ${PRIO_STYLE[t.priority]}`}>
            {t.priority}
          </span>
          <span className="text-[10.5px] px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--ink-secondary)] truncate">
            {t.project_key}
          </span>
        </div>
        {t.human_only && (
          <span
            title="人工保留：AI 自动认领跳过"
            className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-600 dark:text-amber-400 shrink-0"
          >
            <User size={10} weight="fill" /> 人工
          </span>
        )}
      </div>

      <div className="text-xs font-medium leading-snug text-[var(--ink-primary)] line-clamp-2">
        {t.title}
      </div>

      {t.run_state === 'running' && (
        <div className="inline-flex items-center gap-1 text-[10.5px] px-2 py-0.5 rounded-md bg-amber-500/15 text-amber-700 dark:text-amber-300 font-medium">
          <ArrowsClockwise size={11} className="animate-spin" /> Codex 正在施工…
        </div>
      )}
      {t.run_state === 'quota_paused' && (
        <div className="text-[10.5px] px-2 py-0.5 rounded-md bg-amber-500/10 text-amber-600 dark:text-amber-400">
          额度受限已暂挂待重试
        </div>
      )}
      {t.run_state === 'failed' && (
        <div className="text-[10.5px] px-2 py-0.5 rounded-md bg-rose-500/10 text-rose-600 dark:text-rose-400 truncate" title={t.last_run_error}>
          上次执行失败（点开看原因）
        </div>
      )}

      {t.is_blocked && (
        <div className="flex items-center gap-1 text-[10.5px] text-amber-600 dark:text-amber-400">
          <Lock size={11} />
          <span>等待 {t.blocking_ids.map((b) => `#${b}`).join(', ')}</span>
        </div>
      )}

      <div className="flex items-center justify-between gap-2 pt-0.5 text-[10.5px] text-[var(--ink-muted)]">
        <div className="flex items-center gap-1.5 min-w-0">
          {t.assignee && (
            <span className="px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono truncate max-w-[100px]">
              @{t.assignee}
            </span>
          )}
          {(t.linked_convs?.length || 0) > 0 && (
            <span className="px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 font-medium shrink-0">
              {t.linked_convs!.length} 对话
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {t.comment_count > 0 && (
            <span className="inline-flex items-center gap-0.5 tabular-nums">
              <ChatCircleText size={11} /> {t.comment_count}
            </span>
          )}
        </div>
      </div>

      {(t.status === 'todo' || t.status === 'backlog') && !t.human_only && !t.is_blocked && t.run_state !== 'running' && (
        <div className="pt-1.5 border-t border-[var(--border-subtle)] flex items-center justify-end" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            disabled={dispatchingId !== null}
            onClick={() => onDispatch(t.id, t.target_node_id)}
            className="py-1 px-2.5 rounded-lg bg-indigo-600/12 hover:bg-indigo-600 hover:text-white text-indigo-600 dark:text-indigo-400 text-[11px] font-semibold inline-flex items-center gap-1 transition disabled:opacity-50"
          >
            <Play size={11} weight="fill" />
            <span>{dispatchingId === t.id ? '启动中…' : '派给 Codex 跑'}</span>
          </button>
        </div>
      )}

      {t.status === 'review' && (
        <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => onMoveStatus(t, 'done', `任务 #${t.id} 已验收通过`)}
            className="flex-1 py-1 px-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-semibold inline-flex items-center justify-center gap-1 transition"
          >
            <CheckCircle size={12} weight="fill" /> 通过验收
          </button>
          <button
            type="button"
            onClick={() => onMoveStatus(t, 'todo', `任务 #${t.id} 已打回待办`)}
            className="py-1 px-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:bg-[var(--bg-subtle)] text-[11px] font-medium inline-flex items-center gap-1 transition"
          >
            <ArrowUUpLeft size={11} /> 打回
          </button>
        </div>
      )}
    </div>
  );
}
