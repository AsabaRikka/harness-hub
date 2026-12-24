import { Archive, ArrowCounterClockwise, FolderMinus, ShieldWarning, Trash } from '@phosphor-icons/react';
import type { HubProject } from '@/lib/hubApi';

interface ArchiveBannerProps {
  convCount: number;
  onBack: () => void;
}

export function ArchiveSpaceBanner({ convCount, onBack }: ArchiveBannerProps) {
  return (
    <div className="rounded-2xl border border-teal-500/25 bg-teal-500/[0.06] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
      <div className="flex items-center gap-2 min-w-0">
        <FolderMinus size={15} weight="duotone" className="text-teal-600 dark:text-teal-400 shrink-0" />
        <span className="text-[var(--ink-secondary)]">
          <strong className="text-[var(--ink-primary)]">Harness 原生归档箱</strong>
          {' · '}集中展示 Antigravity / Codex / DeepSeek / T3 Code 中已归档的会话与项目（共{' '}
          <strong className="font-mono">{convCount}</strong> 条归档会话），悬浮或勾选可一键取消归档
        </span>
      </div>
      <button
        type="button"
        onClick={onBack}
        className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] shrink-0"
      >
        返回活跃项目
      </button>
    </div>
  );
}

interface QuarantineBannerProps {
  quarantinedProjects: HubProject[];
  quarantinedConvCount: number;
  quarantinedCount: number;
  showProjectList: boolean;
  busy: boolean;
  saving: boolean;
  onRestoreAll: () => void;
  onBack: () => void;
  onRestoreProject: (p: HubProject) => void;
  onDeleteProject: (p: HubProject) => void;
}

export function QuarantineSpaceBanner({
  quarantinedProjects,
  quarantinedConvCount,
  quarantinedCount,
  showProjectList,
  busy,
  saving,
  onRestoreAll,
  onBack,
  onRestoreProject,
  onDeleteProject,
}: QuarantineBannerProps) {
  return (
    <div className="space-y-2.5">
      <div className="rounded-2xl border border-rose-500/25 bg-rose-500/[0.06] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 min-w-0">
          <ShieldWarning size={16} weight="duotone" className="text-rose-600 dark:text-rose-400 shrink-0" />
          <span className="text-[var(--ink-secondary)]">
            <strong className="text-[var(--ink-primary)]">安全隔离箱</strong>
            {' · '}已隔离项目 <strong className="font-mono">{quarantinedProjects.length}</strong> 个、会话{' '}
            <strong className="font-mono">{quarantinedConvCount}</strong> 条，均保留完整原记录，支持随时一键无损恢复
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {quarantinedCount > 0 && (
            <button
              type="button"
              disabled={busy || saving}
              onClick={onRestoreAll}
              className="h-7 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
            >
              <ArrowCounterClockwise size={12} /> 一键全部恢复
            </button>
          )}
          <button
            type="button"
            onClick={onBack}
            className="btn-secondary h-7 px-2.5 rounded-lg text-[11px]"
          >
            返回活跃项目
          </button>
        </div>
      </div>

      {quarantinedProjects.length > 0 && showProjectList && (
        <div className="surface-card rounded-2xl overflow-hidden">
          <div className="px-4 py-2.5 border-b border-[var(--border-subtle)] bg-rose-500/[0.04] flex items-center justify-between text-xs">
            <span className="font-semibold inline-flex items-center gap-1.5">
              <Archive size={14} weight="duotone" className="text-rose-600 dark:text-rose-400" />
              已隔离的项目（{quarantinedProjects.length}）
            </span>
            <span className="text-[11px] text-[var(--ink-muted)]">独立于下方隔离会话列表，可直接恢复目录与记录</span>
          </div>
          <div className="divide-y divide-[var(--border-subtle)]">
            {quarantinedProjects.map((qp) => (
              <div key={qp.id} className="px-4 py-2.5 flex items-center justify-between gap-3 text-xs hover:bg-[var(--bg-subtle)]/60">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-rose-500/12 text-rose-600 dark:text-rose-400 shrink-0">
                      隔离项目
                    </span>
                    <span className="font-semibold truncate">{qp.display_name || qp.folder_name}</span>
                    <span className="text-[10.5px] font-mono text-[var(--ink-muted)] shrink-0">
                      {qp.conversation_count || 0} 条会话
                    </span>
                  </div>
                  <div className="text-[11px] font-mono text-[var(--ink-muted)] truncate mt-0.5">{qp.path}</div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => onRestoreProject(qp)}
                    className="h-7 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
                  >
                    <ArrowCounterClockwise size={12} /> 无损恢复
                  </button>
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => onDeleteProject(qp)}
                    className="h-7 px-2 rounded-lg bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 text-[11px] inline-flex items-center gap-1 transition disabled:opacity-50"
                  >
                    <Trash size={12} /> 删除
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
