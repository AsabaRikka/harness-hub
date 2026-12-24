import {
  Archive,
  ArrowCounterClockwise,
  Check,
  CheckSquare,
  DotsSixVertical,
  FolderMinus,
  FolderSimpleUser,
  PencilSimple,
  Square,
  Trash,
  X,
} from '@phosphor-icons/react';
import { fmtMoney, fmtRelTime, fmtTokens, normalizeHubHarness, type TokenOverviewItem } from '@/lib/hubApi';
import { HARNESS_META } from '@/lib/format';

interface Props {
  item: any;
  compactNested: boolean;
  tokenInfo?: TokenOverviewItem;
  highlightMetric?: string;
  isInline: boolean;
  inlineDraft: string;
  isSelected: boolean;
  selectedCount: number;
  isBeingDragged: boolean;
  busy: boolean;
  isClickSuppressed: () => boolean;
  onInlineDraftChange: (v: string) => void;
  onStartInlineRename: () => void;
  onCommitInlineRename: () => void;
  onCancelInlineRename: () => void;
  onToggleSelect: (shiftKey: boolean) => void;
  onOpen: () => void;
  onContextMenu: (e: React.MouseEvent) => void;
  onDragStart: (e: React.DragEvent) => void;
  onDragEnd: () => void;
  onRequestMove: () => void;
  onLifecycle: (action: 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete') => void;
}

export function ConversationRow({
  item,
  compactNested,
  tokenInfo: tk,
  highlightMetric,
  isInline,
  inlineDraft,
  isSelected,
  selectedCount,
  isBeingDragged,
  busy,
  isClickSuppressed,
  onInlineDraftChange,
  onStartInlineRename,
  onCommitInlineRename,
  onCancelInlineRename,
  onToggleSelect,
  onOpen,
  onContextMenu,
  onDragStart,
  onDragEnd,
  onRequestMove,
  onLifecycle,
}: Props) {
  const meta = HARNESS_META[normalizeHubHarness(item.harness)];
  const pct = tk?.context_used_pct || 0;

  return (
    <div
      data-conv-uid={item.uid}
      data-selected-row={isSelected ? '1' : undefined}
      onClick={(e) => {
        if (isClickSuppressed() || isInline) return;
        if (e.ctrlKey || e.metaKey || e.shiftKey) {
          e.preventDefault();
          onToggleSelect(e.shiftKey);
          return;
        }
        onOpen();
      }}
      onContextMenu={onContextMenu}
      className={`group flex items-center justify-between gap-2.5 transition select-none cursor-pointer ${
        compactNested ? 'pl-2.5 pr-4 py-2.5' : 'pl-2.5 pr-4 py-3'
      } ${
        isBeingDragged
          ? 'opacity-45 bg-sky-500/10'
          : isSelected
            ? 'bg-sky-500/[0.10] hover:bg-sky-500/[0.14] ring-1 ring-inset ring-sky-500/35'
            : 'hover:bg-[var(--bg-subtle)]/70'
      }`}
    >
      <div className="flex items-center gap-1.5 min-w-0 flex-1">
        <span
          data-drag-handle="1"
          draggable={!isInline}
          onDragStart={(e) => {
            e.stopPropagation();
            onDragStart(e);
          }}
          onDragEnd={(e) => {
            e.stopPropagation();
            onDragEnd();
          }}
          onClick={(e) => e.stopPropagation()}
          title={
            isSelected && selectedCount > 1
              ? `按住此手柄拖动，将已选的 ${selectedCount} 条会话一次性移到左侧项目`
              : '按住此手柄拖动到左侧任意项目即可无损移动'
          }
          className={`inline-flex items-center gap-0.5 rounded-md cursor-grab active:cursor-grabbing shrink-0 transition ${
            isSelected
              ? 'px-1.5 py-0.5 bg-sky-600 text-white shadow-2xs text-[10px] font-semibold hover:bg-sky-700'
              : 'p-1 text-[var(--ink-muted)]/50 group-hover:text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]'
          }`}
        >
          <DotsSixVertical size={13} weight="bold" />
          {isSelected && <span>{selectedCount > 1 ? `拖移 ${selectedCount}` : '拖移'}</span>}
        </span>

        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onToggleSelect(e.shiftKey);
          }}
          title="勾选多选（支持 Shift 连续选 / 鼠标拉框多选）"
          className={`shrink-0 transition ${
            isSelected
              ? 'text-sky-600 dark:text-sky-400'
              : 'text-[var(--ink-muted)]/45 opacity-70 group-hover:opacity-100 hover:text-[var(--ink-primary)]'
          }`}
        >
          {isSelected ? <CheckSquare size={15} weight="fill" /> : <Square size={15} />}
        </button>

        <div className="min-w-0 flex-1 ml-0.5">
          {isInline ? (
            <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
              <input
                value={inlineDraft}
                onChange={(e) => onInlineDraftChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') onCommitInlineRename();
                  if (e.key === 'Escape') onCancelInlineRename();
                }}
                autoFocus
                className="flex-1 h-7 px-2.5 rounded-lg text-[13px] font-medium bg-[var(--bg-surface)] border border-[var(--accent)] outline-none"
              />
              <button
                disabled={busy}
                onClick={onCommitInlineRename}
                className="btn-primary h-7 px-2 rounded-lg text-[11px] inline-flex items-center gap-0.5 shrink-0"
              >
                <Check size={12} /> {busy ? '…' : '保存'}
              </button>
              <button onClick={onCancelInlineRename} className="btn-secondary h-7 px-1.5 rounded-lg text-[11px] shrink-0">
                <X size={12} />
              </button>
            </div>
          ) : (
            <div
              onDoubleClick={(e) => {
                e.stopPropagation();
                onStartInlineRename();
              }}
              title="单击阅读 · 双击改名 · 拖 ⋮⋮ 手柄到左侧项目移动 · 框外拉框多选"
              className="text-[13px] font-medium truncate hover:text-[var(--accent)] transition"
            >
              {item.title}
            </div>
          )}
          {(!compactNested || item.snippet) && (
            <div className="text-[11px] text-[var(--ink-muted)] truncate mt-0.5">
              {!compactNested && (item.project_label || '独立对话')}
              {item.snippet
                ? `${!compactNested ? ' · ' : ''}${item.snippet}`
                : !compactNested && item.workspace_path
                  ? ` · ${item.workspace_path}`
                  : ''}
            </div>
          )}
        </div>
      </div>

      <div className="flex items-center gap-1.5 shrink-0">
        {!isInline && (
          <div className="hidden group-hover:flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
            {item.status === 'quarantined' ? (
              <>
                <button
                  disabled={busy}
                  onClick={() => onLifecycle('restore')}
                  className="h-6 px-2 rounded-md text-[11px] bg-emerald-600 text-white hover:bg-emerald-700 inline-flex items-center gap-1"
                  title="从隔离箱无损恢复此会话"
                >
                  <ArrowCounterClockwise size={11} /> 恢复
                </button>
                <button
                  disabled={busy}
                  onClick={() => onLifecycle('delete')}
                  className="h-6 px-1.5 rounded-md text-[11px] bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 inline-flex items-center gap-1"
                  title="安全删除至回滚回收区"
                >
                  <Trash size={11} /> 删除
                </button>
              </>
            ) : (
              <>
                <button
                  onClick={onStartInlineRename}
                  className="h-6 px-2 rounded-md text-[11px] bg-[var(--bg-surface)] border border-[var(--border-strong)] hover:border-[var(--accent)] inline-flex items-center gap-1"
                  title="原地无损修改会话名（同步原软件）"
                >
                  <PencilSimple size={11} /> 改名
                </button>
                <button
                  onClick={onRequestMove}
                  className="h-6 px-2 rounded-md text-[11px] bg-[var(--bg-surface)] border border-[var(--border-strong)] hover:border-[var(--accent)] inline-flex items-center gap-1"
                  title="无损移动到另一个项目（同步原软件）"
                >
                  <FolderSimpleUser size={11} /> 移动
                </button>
                <button
                  disabled={busy}
                  onClick={() => onLifecycle(item.status === 'archived' ? 'unarchive' : 'archive')}
                  className="h-6 px-1.5 rounded-md text-[11px] bg-[var(--bg-surface)] border border-[var(--border-strong)] hover:border-[var(--accent)] inline-flex items-center gap-1"
                  title={item.status === 'archived' ? '取消归档' : '归档会话'}
                >
                  <FolderMinus size={11} /> {item.status === 'archived' ? '恢复' : '归档'}
                </button>
                <button
                  disabled={busy}
                  onClick={() => onLifecycle('quarantine')}
                  className="h-6 px-1.5 rounded-md text-[11px] bg-amber-500/12 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20 inline-flex items-center gap-1"
                  title="安全隔离（可一键恢复）"
                >
                  <Archive size={11} /> 隔离
                </button>
                <button
                  disabled={busy}
                  onClick={() => onLifecycle('delete')}
                  className="h-6 px-1.5 rounded-md text-[11px] bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 inline-flex items-center gap-1"
                  title="安全删除至回滚回收区"
                >
                  <Trash size={11} /> 删除
                </button>
              </>
            )}
          </div>
        )}

        <div className="flex items-center gap-1.5 group-hover:hidden">
          {tk && tk.total_tokens > 0 ? (
            <div className="hidden xl:flex items-center gap-1 font-mono text-[10.5px] tabular-nums">
              <span
                className={`px-1.5 py-0.5 rounded-md ${
                  highlightMetric === 'ctx'
                    ? 'bg-sky-500/18 text-sky-700 dark:text-sky-300 font-semibold ring-1 ring-sky-500/30'
                    : pct >= 80
                      ? 'bg-rose-500/12 text-rose-600 dark:text-rose-400'
                      : pct >= 50
                        ? 'bg-amber-500/12 text-amber-600 dark:text-amber-400'
                        : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
                }`}
                title={`上下文用量 ${pct.toFixed(1)}%`}
              >
                ctx {pct.toFixed(0)}%
              </span>
              {(tk.cache_read_tokens > 0 || highlightMetric === 'cache') && (
                <span
                  className={`px-1.5 py-0.5 rounded-md ${
                    highlightMetric === 'cache'
                      ? 'bg-violet-500/18 text-violet-700 dark:text-violet-300 font-semibold ring-1 ring-violet-500/30'
                      : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
                  }`}
                  title={`缓存读取 ${fmtTokens(tk.cache_read_tokens)} · 命中率 ${(tk.cache_hit_pct || 0).toFixed(0)}%`}
                >
                  缓 {fmtTokens(tk.cache_read_tokens)}
                </span>
              )}
              <span
                className={`px-1.5 py-0.5 rounded-md ${
                  highlightMetric === 'tokens'
                    ? 'bg-sky-500/18 text-sky-700 dark:text-sky-300 font-semibold ring-1 ring-sky-500/30'
                    : 'bg-[var(--bg-subtle)] text-[var(--ink-secondary)]'
                }`}
                title={`总 Token ${fmtTokens(tk.total_tokens)}`}
              >
                {fmtTokens(tk.total_tokens)}
              </span>
              <span
                className={`px-1.5 py-0.5 rounded-md ${
                  highlightMetric === 'cost'
                    ? 'bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 font-bold ring-1 ring-emerald-500/35'
                    : 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 font-semibold'
                }`}
                title={`总费用 ${fmtMoney(tk.cost_cny, tk.cost_usd, 'CNY')}`}
              >
                {fmtMoney(tk.cost_cny, tk.cost_usd, 'CNY')}
              </span>
            </div>
          ) : tk && tk.is_mirror && (tk.ref_total_tokens || 0) > 0 ? (
            <div
              className="hidden xl:flex items-center gap-1 font-mono text-[10px] tabular-nums opacity-80"
              title={`跨端同步镜像（源自 ${tk.mirror_source_label || '原端'} · 上下文 ${(tk.ref_context_used_pct || 0).toFixed(0)}% · 缓存 ${fmtTokens(tk.ref_cache_read_tokens || 0)}）。此数值仅作原对话参考，不重复计入总费用。`}
            >
              <span className="px-1.5 py-0.5 rounded-md border border-dashed border-[var(--border-strong)] text-[var(--ink-muted)]">
                镜像 · 原 {fmtTokens(tk.ref_total_tokens || 0)} · {fmtMoney(tk.ref_cost_cny || 0, tk.ref_cost_usd || 0, 'CNY')}
              </span>
            </div>
          ) : tk && tk.is_mirror ? (
            <div
              className="hidden xl:flex items-center font-mono text-[10px] opacity-65"
              title="跨端同步镜像会话（离线同步写入，无独立 API 计费）"
            >
              <span className="px-1.5 py-0.5 rounded-md border border-dashed border-[var(--border-strong)] text-[var(--ink-muted)]">
                同步镜像
              </span>
            </div>
          ) : null}
          {item.status === 'quarantined' && (
            <span className="px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-rose-500/12 text-rose-600 dark:text-rose-400">
              已隔离
            </span>
          )}
          {item.status === 'archived' && (
            <span className="px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-teal-500/12 text-teal-700 dark:text-teal-300">
              已归档
            </span>
          )}
          <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[10.5px] bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
            <span className={`w-1.5 h-1.5 rounded-full ${meta.dotColor}`} />
            {meta.name}
          </span>
        </div>

        <span className="text-[11px] font-mono text-[var(--ink-muted)] tabular-nums w-8 text-right">
          {item.updated_ts ? fmtRelTime(item.updated_ts) : (item.updated_at || '').slice(0, 10)}
        </span>
      </div>
    </div>
  );
}
