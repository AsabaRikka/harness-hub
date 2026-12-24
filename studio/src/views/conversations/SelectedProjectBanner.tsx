import { useState } from 'react';
import {
  Archive,
  ArrowCounterClockwise,
  ArrowsLeftRight,
  Brain,
  CircleNotch,
  FolderMinus,
  FolderOpen,
  FolderSimpleUser,
  GitBranch,
  GitMerge,
  PencilSimple,
  PushPin,
  Trash,
  X,
} from '@phosphor-icons/react';
import { hubApi, type HubProject } from '@/lib/hubApi';

interface Props {
  project: HubProject;
  convCount: number;
  saving: boolean;
  onClearSelection: () => void;
  onOpenEdit: (p: HubProject) => void;
  onOpenRelocate: (p: HubProject) => void;
  onOpenMerge: (p: HubProject) => void;
  onTogglePin: (p: HubProject) => void;
  onJumpToGit: (pid: string) => void;
  onJumpToMemory: (pid: string) => void;
  onBatchSyncProject: (pid: string, target: string) => void;
  onProjectLifecycle: (p: HubProject, action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'restore') => void;
  onOpenLifecycleModal: (kind: 'quarantine' | 'delete' | 'purge', p: HubProject) => void;
  onNotify: (msg: string) => void;
}

export function SelectedProjectBanner({
  project,
  convCount,
  saving,
  onClearSelection,
  onOpenEdit,
  onOpenRelocate,
  onOpenMerge,
  onTogglePin,
  onJumpToGit,
  onJumpToMemory,
  onBatchSyncProject,
  onProjectLifecycle,
  onOpenLifecycleModal,
  onNotify,
}: Props) {
  const [syncingTarget, setSyncingTarget] = useState<string | null>(null);
  const [openingDir, setOpeningDir] = useState(false);

  const handleSyncClick = async (target: string) => {
    if (syncingTarget) return;
    setSyncingTarget(target);
    try {
      await Promise.resolve(onBatchSyncProject(project.id, target));
    } finally {
      setSyncingTarget(null);
    }
  };

  return (
    <div data-no-marquee="1" className="surface-card rounded-2xl p-4 space-y-2.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {project.pinned && (
              <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10.5px] font-medium bg-amber-500/12 text-amber-700 dark:text-amber-300">
                <PushPin size={10} weight="fill" /> 已置顶
              </span>
            )}
            <span className="px-2 py-0.5 rounded-md text-[10.5px] font-medium bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
              {project.category || '未分类'}
            </span>
            {project.collection && (
              <span className="px-2 py-0.5 rounded-md text-[10.5px] bg-[var(--accent-soft)] text-[var(--accent)]">
                {project.collection}
              </span>
            )}
            {project.is_git && (
              <span className="px-2 py-0.5 rounded-md text-[10.5px] font-mono bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                Git 已接入
              </span>
            )}
            {project.has_memory && (
              <span className="px-2 py-0.5 rounded-md text-[10.5px] bg-violet-500/10 text-violet-600 dark:text-violet-400">
                共享记忆
              </span>
            )}
            {project.status === 'archived' && (
              <span className="px-2 py-0.5 rounded-md text-[10.5px] bg-slate-500/12 text-slate-600 dark:text-slate-300">
                已归档
              </span>
            )}
            {project.status === 'quarantined' && (
              <span className="px-2 py-0.5 rounded-md text-[10.5px] bg-amber-500/15 text-amber-700 dark:text-amber-300">
                已隔离
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-baseline gap-2">
            <h3 className="text-[15px] font-bold tracking-tight text-[var(--ink-primary)] break-words">
              {project.display_name || project.folder_name}
            </h3>
            <span className="text-[11px] font-mono text-[var(--ink-muted)] break-all">{project.path}</span>
          </div>

          {project.summary && <p className="text-xs text-[var(--ink-secondary)] leading-relaxed">{project.summary}</p>}
        </div>

        <button
          type="button"
          onClick={onClearSelection}
          title="返回全部项目"
          className="h-7 px-2 rounded-lg text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)] inline-flex items-center gap-1 shrink-0 transition"
        >
          <X size={12} /> 看全部
        </button>
      </div>

      {/* Unified Project Actions Strip */}
      <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
        <button
          type="button"
          onClick={() => onOpenEdit(project)}
          className="btn-primary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1"
        >
          <PencilSimple size={13} /> 无损改名 / 编辑
        </button>
        <button
          type="button"
          onClick={() => onOpenRelocate(project)}
          className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1"
        >
          <FolderSimpleUser size={13} /> 改文件夹路径
        </button>
        <button
          type="button"
          onClick={() => onOpenMerge(project)}
          className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1"
        >
          <GitMerge size={13} /> 合并项目
        </button>
        <button
          type="button"
          onClick={() => onTogglePin(project)}
          className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1"
        >
          <PushPin size={13} weight={project.pinned ? 'fill' : 'regular'} /> {project.pinned ? '取消置顶' : '置顶'}
        </button>
        <button
          type="button"
          onClick={() => onJumpToGit(project.id)}
          className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1"
        >
          <GitBranch size={13} /> {project.is_git ? 'Git 管理' : '初始化 Git'}
        </button>
        <button
          type="button"
          disabled={openingDir}
          onClick={() => {
            setOpeningDir(true);
            hubApi
              .openFolder(project.id)
              .then((res) => {
                if (res.headless_desktop && res.opened) {
                  navigator.clipboard?.writeText(res.opened).catch(() => {});
                  onNotify(res.hint || `已复制目录路径：${res.opened}`);
                } else {
                  onNotify(`已打开本地目录：${res.opened || project.path}`);
                }
              })
              .catch((e) => onNotify(e.message))
              .finally(() => setOpeningDir(false));
          }}
          className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1 disabled:opacity-60"
        >
          {openingDir ? <CircleNotch size={13} className="animate-spin" /> : <FolderOpen size={13} />} 打开目录
        </button>
        <button
          type="button"
          onClick={() => onJumpToMemory(project.id)}
          className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1"
        >
          <Brain size={13} /> 共享记忆
        </button>

        {convCount > 0 && (
          <>
            <button
              type="button"
              disabled={!!syncingTarget}
              onClick={() => handleSyncClick('antigravity')}
              className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1 disabled:opacity-60"
              title="将该项目下其他端全部对话全量归档并生成 Antigravity 总接力会话"
            >
              {syncingTarget === 'antigravity' ? (
                <CircleNotch size={12} className="animate-spin text-[var(--accent)]" />
              ) : (
                <ArrowsLeftRight size={12} />
              )}{' '}
              {syncingTarget === 'antigravity' ? '同步中…' : '整项同步 Antigravity'}
            </button>
            <button
              type="button"
              disabled={!!syncingTarget}
              onClick={() => handleSyncClick('codex')}
              className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1 disabled:opacity-60"
            >
              {syncingTarget === 'codex' ? (
                <CircleNotch size={12} className="animate-spin text-[var(--accent)]" />
              ) : (
                <ArrowsLeftRight size={12} />
              )}{' '}
              {syncingTarget === 'codex' ? '同步中…' : '整项同步 Codex'}
            </button>
            <button
              type="button"
              disabled={!!syncingTarget}
              onClick={() => handleSyncClick('t3code')}
              className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1 disabled:opacity-60"
            >
              {syncingTarget === 't3code' ? (
                <CircleNotch size={12} className="animate-spin text-[var(--accent)]" />
              ) : (
                <ArrowsLeftRight size={12} />
              )}{' '}
              {syncingTarget === 't3code' ? '同步中…' : '整项同步 T3 Code'}
            </button>
          </>
        )}

        <div className="flex items-center gap-1.5 ml-auto">
          {project.status === 'quarantined' ? (
            <button
              type="button"
              disabled={saving}
              onClick={() => onProjectLifecycle(project, 'restore')}
              className="h-7 px-2.5 rounded-lg text-xs font-medium bg-emerald-600 text-white hover:bg-emerald-700 inline-flex items-center gap-1 disabled:opacity-60"
            >
              {saving ? <CircleNotch size={13} className="animate-spin" /> : <ArrowCounterClockwise size={13} />} 一键恢复项目
            </button>
          ) : project.status === 'inactive' ? (
            <>
              <button
                type="button"
                disabled={saving}
                onClick={() => onProjectLifecycle(project, 'wake')}
                className="h-7 px-2.5 rounded-lg text-xs font-medium bg-emerald-600 text-white hover:bg-emerald-700 inline-flex items-center gap-1 disabled:opacity-60"
              >
                {saving ? <CircleNotch size={13} className="animate-spin" /> : <ArrowCounterClockwise size={13} />} 从休眠冷库唤醒
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => onOpenLifecycleModal('purge', project)}
                title="永久删除磁盘目录与全部三端会话记录（不可撤销）"
                className="h-7 px-2.5 rounded-lg text-xs font-medium bg-rose-600 text-white hover:bg-rose-700 inline-flex items-center gap-1 disabled:opacity-60"
              >
                <Trash size={13} /> 彻底删除
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                disabled={saving}
                onClick={() => onProjectLifecycle(project, 'sleep')}
                title="移入 E:\Harness\Inactive Projects 休眠冷库，隐藏于三端主视图，随时可唤醒"
                className="h-7 px-2.5 rounded-lg text-xs font-medium bg-indigo-500/12 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-500/20 inline-flex items-center gap-1 disabled:opacity-60"
              >
                {saving ? <CircleNotch size={13} className="animate-spin" /> : <Archive size={13} />} 休眠
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => onProjectLifecycle(project, project.status === 'archived' ? 'unarchive' : 'archive')}
                className="btn-secondary h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1"
              >
                <FolderMinus size={13} /> {project.status === 'archived' ? '取消归档' : '归档'}
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => onOpenLifecycleModal('quarantine', project)}
                className="h-7 px-2.5 rounded-lg text-xs font-medium bg-amber-500/12 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20 inline-flex items-center gap-1"
              >
                <Archive size={13} /> 隔离
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => onOpenLifecycleModal('delete', project)}
                className="h-7 px-2.5 rounded-lg text-xs font-medium bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 inline-flex items-center gap-1"
              >
                <Trash size={13} /> 删除
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
