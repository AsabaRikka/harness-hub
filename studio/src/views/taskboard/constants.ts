import type { TaskPriority, TaskStatus } from '@/lib/hubApi';

export const BASE_COLUMNS: Array<{
  id: TaskStatus;
  label: string;
  hint: string;
  dotClass: string;
  headerBg: string;
}> = [
  { id: 'backlog', label: '暂存', hint: 'AI 不主动领取', dotClass: 'bg-slate-400', headerBg: 'bg-slate-500/5' },
  { id: 'todo', label: '待办', hint: '可被自动巡回认领', dotClass: 'bg-sky-500', headerBg: 'bg-sky-500/8' },
  { id: 'doing', label: '进行中', hint: 'Codex 施工中', dotClass: 'bg-amber-500', headerBg: 'bg-amber-500/8' },
  { id: 'review', label: '待验收', hint: '等待人工点头', dotClass: 'bg-violet-500', headerBg: 'bg-violet-500/10' },
  { id: 'done', label: '已完成', hint: '已通过验收', dotClass: 'bg-emerald-500', headerBg: 'bg-emerald-500/8' },
];

export const CLOSED_COLUMN = {
  id: 'closed' as TaskStatus,
  label: '已关闭',
  hint: '归档不执行',
  dotClass: 'bg-zinc-400',
  headerBg: 'bg-zinc-500/5',
};

export const PRIO_STYLE: Record<TaskPriority, string> = {
  P0: 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30',
  P1: 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30',
  P2: 'bg-sky-500/12 text-sky-700 dark:text-sky-400 border-sky-500/25',
  P3: 'bg-slate-500/10 text-slate-500 dark:text-slate-400 border-slate-500/20',
};
