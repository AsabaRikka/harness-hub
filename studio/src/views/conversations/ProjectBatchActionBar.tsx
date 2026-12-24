import { Archive, ArrowCounterClockwise, CheckSquare, FolderMinus, Moon, Trash, X } from '@phosphor-icons/react';
import type { HubProject } from '@/lib/hubApi';

interface Props {
  selectedProjects: HubProject[];
  totalSelectableCount: number;
  saving: boolean;
  onSelectAll: () => void;
  onBatchAction: (action: 'wake' | 'sleep' | 'archive' | 'restore') => void;
  onOpenLifecycleModal: (mode: 'quarantine' | 'delete' | 'purge', projects: HubProject[]) => void;
  onClear: () => void;
}

export function ProjectBatchActionBar({
  selectedProjects,
  totalSelectableCount,
  saving,
  onSelectAll,
  onBatchAction,
  onOpenLifecycleModal,
  onClear,
}: Props) {
  if (selectedProjects.length === 0) return null;
  return (
    <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-40 px-4 py-2.5 rounded-2xl bg-[var(--ink-primary)] text-[var(--bg-surface)] shadow-2xl border border-white/15 flex flex-wrap items-center gap-2 text-xs">
      <span className="font-semibold inline-flex items-center gap-1.5 pr-2 border-r border-white/20">
        <CheckSquare size={15} weight="fill" className="text-indigo-400" />
        已选 <strong className="tabular-nums">{selectedProjects.length}</strong> 个项目
        <span className="text-[10.5px] opacity-75 font-mono">
          ({selectedProjects.reduce((acc, p) => acc + (p.conversation_count || 0), 0)} 话)
        </span>
      </span>

      <button
        type="button"
        disabled={saving}
        onClick={onSelectAll}
        className="px-2 py-1 rounded-lg bg-white/10 hover:bg-white/20 transition"
      >
        全选({totalSelectableCount})
      </button>

      {selectedProjects.some((p) => p.status === 'inactive') && (
        <button
          type="button"
          disabled={saving}
          onClick={() => onBatchAction('wake')}
          className="px-2.5 py-1 rounded-lg bg-emerald-500 hover:bg-emerald-600 text-white font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
        >
          <ArrowCounterClockwise size={13} /> 批量唤醒
        </button>
      )}

      {selectedProjects.some((p) => p.status !== 'inactive' && p.status !== 'quarantined') && (
        <button
          type="button"
          disabled={saving}
          onClick={() => onBatchAction('sleep')}
          className="px-2.5 py-1 rounded-lg bg-indigo-500 hover:bg-indigo-600 text-white font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
        >
          <Moon size={13} /> 批量休眠
        </button>
      )}

      {selectedProjects.some((p) => p.status !== 'archived' && p.status !== 'inactive') && (
        <button
          type="button"
          disabled={saving}
          onClick={() => onBatchAction('archive')}
          className="px-2.5 py-1 rounded-lg bg-white/15 hover:bg-white/25 inline-flex items-center gap-1 transition disabled:opacity-50"
        >
          <FolderMinus size={13} /> 归档
        </button>
      )}

      {selectedProjects.some((p) => p.status === 'quarantined') && (
        <button
          type="button"
          disabled={saving}
          onClick={() => onBatchAction('restore')}
          className="px-2.5 py-1 rounded-lg bg-emerald-500 hover:bg-emerald-600 text-white inline-flex items-center gap-1 transition disabled:opacity-50"
        >
          <ArrowCounterClockwise size={13} /> 恢复
        </button>
      )}

      <button
        type="button"
        disabled={saving}
        onClick={() => onOpenLifecycleModal('quarantine', selectedProjects)}
        className="px-2.5 py-1 rounded-lg bg-amber-500/85 hover:bg-amber-600 text-white inline-flex items-center gap-1 transition disabled:opacity-50"
      >
        <Archive size={13} /> 隔离
      </button>

      <button
        type="button"
        disabled={saving}
        onClick={() => onOpenLifecycleModal('delete', selectedProjects)}
        className="px-2.5 py-1 rounded-lg bg-rose-500/85 hover:bg-rose-600 text-white inline-flex items-center gap-1 transition disabled:opacity-50"
      >
        <Trash size={13} /> 安全删除
      </button>

      <button
        type="button"
        disabled={saving}
        onClick={() => onOpenLifecycleModal('purge', selectedProjects)}
        title="永久删除选中项目的磁盘文件夹及三端会话记录（不可撤销）"
        className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-semibold inline-flex items-center gap-1 shadow-sm transition disabled:opacity-50"
      >
        <Trash size={13} weight="fill" /> 彻底删除
      </button>

      <button
        type="button"
        onClick={onClear}
        className="p-1 rounded-lg hover:bg-white/15 opacity-75 hover:opacity-100"
        title="清空多选项目"
      >
        <X size={14} />
      </button>
    </div>
  );
}
