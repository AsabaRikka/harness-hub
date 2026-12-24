import {
  Archive,
  ArrowCounterClockwise,
  ChatCircleText,
  CircleNotch,
  DotsSixVertical,
  FolderMinus,
  FolderSimpleUser,
  PencilSimple,
  Trash,
} from '@phosphor-icons/react';

interface BatchBarProps {
  selectedCount: number;
  visibleCount: number;
  statusFilter: 'active' | 'archived' | 'quarantined' | 'all';
  busy: boolean;
  onSelectAll: () => void;
  onClear: () => void;
  onDragStart: (e: React.DragEvent) => void;
  onDragEnd: () => void;
  onOpenMoveModal: () => void;
  onBatchAction: (action: 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete') => void;
}

export function BatchActionBar({
  selectedCount,
  visibleCount,
  statusFilter,
  busy,
  onSelectAll,
  onClear,
  onDragStart,
  onDragEnd,
  onOpenMoveModal,
  onBatchAction,
}: BatchBarProps) {
  if (selectedCount <= 0) return null;

  return (
    <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-40 px-4 py-2.5 rounded-2xl bg-[var(--bg-surface)] border border-sky-500/40 shadow-2xl flex flex-wrap items-center gap-2 text-xs">
      <div className="flex items-center gap-2 pr-2 border-r border-[var(--border-subtle)]">
        {busy ? (
          <span className="inline-flex items-center gap-1.5 px-2 h-5 rounded-full bg-[var(--accent-soft)] text-[var(--accent)] text-[11px] font-semibold">
            <CircleNotch size={12} className="animate-spin" /> 正在执行…
          </span>
        ) : (
          <>
            <span className="inline-flex items-center justify-center min-w-[22px] h-5 px-1.5 rounded-full bg-sky-600 text-white font-mono text-[11px] font-bold">
              {selectedCount}
            </span>
            <span className="font-semibold">已选会话</span>
          </>
        )}
        <button disabled={busy} onClick={onSelectAll} className="text-[11px] text-sky-600 dark:text-sky-400 hover:underline disabled:opacity-50">
          全选当前({visibleCount})
        </button>
        <button disabled={busy} onClick={onClear} className="text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] disabled:opacity-50">
          清空
        </button>
      </div>

      {statusFilter === 'quarantined' ? (
        <>
          <button
            disabled={busy}
            onClick={() => onBatchAction('restore')}
            className="h-7 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-medium inline-flex items-center gap-1.5 transition"
          >
            <ArrowCounterClockwise size={13} /> 批量恢复
          </button>
          <button
            disabled={busy}
            onClick={() => onBatchAction('delete')}
            className="h-7 px-2.5 rounded-lg font-medium bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 inline-flex items-center gap-1 transition"
          >
            <Trash size={13} /> 批量删除
          </button>
        </>
      ) : (
        <>
          <span
            data-drag-handle="1"
            draggable
            onDragStart={onDragStart}
            onDragEnd={onDragEnd}
            title="按住拖到左侧「Projects」任意项目即可一次性移动全部已选会话"
            className="h-7 px-2.5 rounded-lg bg-sky-600 hover:bg-sky-700 text-white font-semibold inline-flex items-center gap-1 cursor-grab active:cursor-grabbing transition"
          >
            <DotsSixVertical size={13} weight="bold" /> 拖到左侧项目
          </span>
          <button
            disabled={busy}
            onClick={onOpenMoveModal}
            className="btn-primary h-7 px-3 rounded-lg font-medium inline-flex items-center gap-1.5"
            title="弹窗选择目标项目"
          >
            <FolderSimpleUser size={13} /> 批量移动…
          </button>
          <button
            disabled={busy}
            onClick={() => onBatchAction(statusFilter === 'archived' ? 'unarchive' : 'archive')}
            className="btn-secondary h-7 px-2.5 rounded-lg font-medium inline-flex items-center gap-1"
          >
            <FolderMinus size={13} /> {statusFilter === 'archived' ? '批量取消归档' : '批量归档'}
          </button>
          <button
            disabled={busy}
            onClick={() => onBatchAction('quarantine')}
            className="h-7 px-2.5 rounded-lg font-medium bg-amber-500/12 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20 inline-flex items-center gap-1 transition"
          >
            <Archive size={13} /> 批量隔离
          </button>
          <button
            disabled={busy}
            onClick={() => onBatchAction('delete')}
            className="h-7 px-2.5 rounded-lg font-medium bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 inline-flex items-center gap-1 transition"
          >
            <Trash size={13} /> 批量删除
          </button>
        </>
      )}
    </div>
  );
}

interface CtxMenuProps {
  ctxMenu: { x: number; y: number; item: any } | null;
  selectedUids: Set<string>;
  onStartRename: (item: any) => void;
  onRequestMove: (uids: string[], hint: string, defaultProjId: string) => void;
  onOpenConv: (uid: string) => void;
  onSingleLifecycle: (item: any, action: 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete') => void;
  onBatchLifecycle: (uids: string[], action: 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete') => void;
}

export function ConversationContextMenu({
  ctxMenu,
  selectedUids,
  onStartRename,
  onRequestMove,
  onOpenConv,
  onSingleLifecycle,
  onBatchLifecycle,
}: CtxMenuProps) {
  if (!ctxMenu) return null;
  const isBatchCtx = selectedUids.has(ctxMenu.item.uid) && selectedUids.size > 1;
  const batchUids = isBatchCtx ? Array.from(selectedUids) : [ctxMenu.item.uid];

  return (
    <div
      style={{ left: ctxMenu.x, top: ctxMenu.y }}
      onClick={(e) => e.stopPropagation()}
      className="fixed z-50 w-56 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-strong)] shadow-2xl text-xs select-none"
    >
      <div className="px-3 py-1 text-[10.5px] text-[var(--ink-muted)] truncate border-b border-[var(--border-subtle)] mb-1">
        {isBatchCtx ? `已选中 ${batchUids.length} 条会话` : ctxMenu.item.title}
      </div>
      {!isBatchCtx && (
        <button
          onClick={() => onStartRename(ctxMenu.item)}
          className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
        >
          <PencilSimple size={13} /> 原地快速改名
        </button>
      )}
      <button
        onClick={() =>
          onRequestMove(
            batchUids,
            isBatchCtx ? `已选 ${batchUids.length} 条会话` : ctxMenu.item.title,
            ctxMenu.item.project_id || ''
          )
        }
        className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
      >
        <FolderSimpleUser size={13} /> {isBatchCtx ? `批量移动到项目 (${batchUids.length})…` : '无损移动到项目…'}
      </button>
      {!isBatchCtx && (
        <button
          onClick={() => onOpenConv(ctxMenu.item.uid)}
          className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
        >
          <ChatCircleText size={13} /> 阅读对话与 Token
        </button>
      )}
      <div className="my-1 border-t border-[var(--border-subtle)]" />
      {ctxMenu.item.status === 'quarantined' ? (
        <button
          onClick={() => (isBatchCtx ? onBatchLifecycle(batchUids, 'restore') : onSingleLifecycle(ctxMenu.item, 'restore'))}
          className="w-full px-3 py-1.5 text-left hover:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center gap-2"
        >
          <ArrowCounterClockwise size={13} /> {isBatchCtx ? `批量恢复 (${batchUids.length})` : '一键恢复会话'}
        </button>
      ) : (
        <>
          <button
            onClick={() => {
              const act = ctxMenu.item.status === 'archived' ? 'unarchive' : 'archive';
              if (isBatchCtx) onBatchLifecycle(batchUids, act);
              else onSingleLifecycle(ctxMenu.item, act);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <FolderMinus size={13} />{' '}
            {ctxMenu.item.status === 'archived'
              ? isBatchCtx
                ? `批量取消归档 (${batchUids.length})`
                : '取消归档'
              : isBatchCtx
                ? `批量归档 (${batchUids.length})`
                : '归档会话'}
          </button>
          <button
            onClick={() =>
              isBatchCtx ? onBatchLifecycle(batchUids, 'quarantine') : onSingleLifecycle(ctxMenu.item, 'quarantine')
            }
            className="w-full px-3 py-1.5 text-left hover:bg-amber-500/10 text-amber-700 dark:text-amber-400 flex items-center gap-2"
          >
            <Archive size={13} /> {isBatchCtx ? `批量安全隔离 (${batchUids.length})` : '安全隔离会话'}
          </button>
          <button
            onClick={() =>
              isBatchCtx ? onBatchLifecycle(batchUids, 'delete') : onSingleLifecycle(ctxMenu.item, 'delete')
            }
            className="w-full px-3 py-1.5 text-left hover:bg-rose-500/10 text-rose-600 dark:text-rose-400 flex items-center gap-2"
          >
            <Trash size={13} /> {isBatchCtx ? `批量安全删除 (${batchUids.length})` : '安全删除会话'}
          </button>
        </>
      )}
    </div>
  );
}
