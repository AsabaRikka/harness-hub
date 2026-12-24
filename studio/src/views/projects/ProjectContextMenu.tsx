import {
  Archive,
  ArrowCounterClockwise,
  ArrowsLeftRight,
  Brain,
  ChatCircleText,
  FolderMinus,
  FolderOpen,
  FolderSimpleUser,
  GitBranch,
  GitMerge,
  PencilSimple,
  PushPin,
  Sparkle,
  Trash,
} from '@phosphor-icons/react';
import { hubApi, type HubConversation, type HubProject } from '@/lib/hubApi';

export type ProjectCtxMenuState =
  | { x: number; y: number; kind: 'project'; project: HubProject }
  | { x: number; y: number; kind: 'conv'; conv: HubConversation };

interface Props {
  ctxMenu: ProjectCtxMenuState | null;
  onClose: () => void;
  onStartInlineProjectRename: (p: HubProject) => void;
  onOpenEdit: (p: HubProject) => void;
  onOpenRelocate: (p: HubProject) => void;
  onOpenMerge: (p: HubProject) => void;
  onTogglePin: (p: HubProject) => void;
  onJumpToGit: (pid: string) => void;
  onJumpToMemory: (pid: string) => void;
  onBatchSyncProject?: (pid: string, target: string) => void;
  onProjectLifecycle: (p: HubProject, action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'restore') => void;
  onOpenLifecycleModal: (kind: 'quarantine' | 'delete' | 'purge', p: HubProject) => void;
  onStartInlineConvRename?: (c: HubConversation) => void;
  onRequestMoveConv?: (c: HubConversation) => void;
  onOpenConversation?: (uid: string) => void;
  onConvLifecycle?: (c: HubConversation, action: 'archive' | 'unarchive' | 'quarantine' | 'delete') => void;
  onNotify: (msg: string) => void;
}

export function ProjectContextMenu({
  ctxMenu,
  onClose,
  onStartInlineProjectRename,
  onOpenEdit,
  onOpenRelocate,
  onOpenMerge,
  onTogglePin,
  onJumpToGit,
  onJumpToMemory,
  onBatchSyncProject,
  onProjectLifecycle,
  onOpenLifecycleModal,
  onStartInlineConvRename,
  onRequestMoveConv,
  onOpenConversation,
  onConvLifecycle,
  onNotify,
}: Props) {
  if (!ctxMenu) return null;

  return (
    <div
      style={{ left: ctxMenu.x, top: ctxMenu.y }}
      onClick={(e) => e.stopPropagation()}
      className="fixed z-50 w-52 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-strong)] shadow-2xl text-xs select-none"
    >
      {ctxMenu.kind === 'project' ? (
        <>
          <div className="px-3 py-1 text-[10.5px] font-mono text-[var(--ink-muted)] truncate border-b border-[var(--border-subtle)] mb-1">
            {ctxMenu.project.display_name || ctxMenu.project.folder_name}
          </div>
          <button
            onClick={() => onStartInlineProjectRename(ctxMenu.project)}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <PencilSimple size={13} /> 原地快速改名
          </button>
          <button
            onClick={() => {
              const p = ctxMenu.project;
              onClose();
              onOpenEdit(p);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <Sparkle size={13} /> 编辑名称与元数据…
          </button>
          <button
            onClick={() => {
              const p = ctxMenu.project;
              onClose();
              onOpenRelocate(p);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <FolderSimpleUser size={13} /> 改文件夹路径…
          </button>
          <button
            onClick={() => {
              const p = ctxMenu.project;
              onClose();
              onOpenMerge(p);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <GitMerge size={13} /> 合并到其他项目…
          </button>
          <div className="my-1 border-t border-[var(--border-subtle)]" />
          <button
            onClick={() => onTogglePin(ctxMenu.project)}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <PushPin size={13} /> {ctxMenu.project.pinned ? '取消置顶' : '置顶该项目'}
          </button>
          <button
            onClick={() => {
              const p = ctxMenu.project;
              onClose();
              hubApi
                .openFolder(p.id)
                .then((res) => {
                  if (res.headless_desktop && res.opened) {
                    navigator.clipboard?.writeText(res.opened).catch(() => {});
                    onNotify(res.hint || `已复制目录路径：${res.opened}`);
                  } else {
                    onNotify(`已打开本地目录：${res.opened || p.path}`);
                  }
                })
                .catch((e) => onNotify(e.message));
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <FolderOpen size={13} /> 打开本地目录
          </button>
          <button
            onClick={() => {
              const p = ctxMenu.project;
              onClose();
              onJumpToGit(p.id);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <GitBranch size={13} /> {ctxMenu.project.is_git ? 'Git 管理' : '初始化 Git'}
          </button>
          <button
            onClick={() => {
              const p = ctxMenu.project;
              onClose();
              onJumpToMemory(p.id);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <Brain size={13} /> 共享记忆
          </button>
          {onBatchSyncProject && ctxMenu.project.conversation_count > 0 && (
            <>
              <button
                onClick={() => {
                  const p = ctxMenu.project;
                  onClose();
                  onBatchSyncProject(p.id, 'antigravity');
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
              >
                <ArrowsLeftRight size={13} /> 整项目同步到 Antigravity
              </button>
              <button
                onClick={() => {
                  const p = ctxMenu.project;
                  onClose();
                  onBatchSyncProject(p.id, 'codex');
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
              >
                <ArrowsLeftRight size={13} /> 整项目同步到 Codex
              </button>
              <button
                onClick={() => {
                  const p = ctxMenu.project;
                  onClose();
                  onBatchSyncProject(p.id, 't3code');
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
              >
                <ArrowsLeftRight size={13} /> 整项目同步到 T3 Code
              </button>
            </>
          )}
          <div className="my-1 border-t border-[var(--border-subtle)]" />
          {ctxMenu.project.status === 'quarantined' ? (
            <button
              onClick={() => onProjectLifecycle(ctxMenu.project, 'restore')}
              className="w-full px-3 py-1.5 text-left hover:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center gap-2"
            >
              <ArrowCounterClockwise size={13} /> 一键恢复项目
            </button>
          ) : ctxMenu.project.status === 'inactive' ? (
            <>
              <button
                onClick={() => onProjectLifecycle(ctxMenu.project, 'wake')}
                className="w-full px-3 py-1.5 text-left hover:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center gap-2 font-medium"
              >
                <ArrowCounterClockwise size={13} /> 从休眠冷库唤醒调回
              </button>
              <button
                onClick={() => {
                  const p = ctxMenu.project;
                  onClose();
                  onOpenLifecycleModal('purge', p);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-rose-500/15 text-rose-600 dark:text-rose-400 flex items-center gap-2 font-medium"
              >
                <Trash size={13} /> 彻底删除（含磁盘与三端记录）…
              </button>
            </>
          ) : (
            <>
              <button
                onClick={() => onProjectLifecycle(ctxMenu.project, 'sleep')}
                className="w-full px-3 py-1.5 text-left hover:bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 flex items-center gap-2"
              >
                <Archive size={13} /> 转入休眠冷库 (Inactive)
              </button>
              <button
                onClick={() =>
                  onProjectLifecycle(
                    ctxMenu.project,
                    ctxMenu.project.status === 'archived' ? 'unarchive' : 'archive'
                  )
                }
                className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
              >
                <FolderMinus size={13} /> {ctxMenu.project.status === 'archived' ? '取消归档' : '归档项目'}
              </button>
              <button
                onClick={() => {
                  const p = ctxMenu.project;
                  onClose();
                  onOpenLifecycleModal('quarantine', p);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-amber-500/10 text-amber-700 dark:text-amber-400 flex items-center gap-2"
              >
                <Archive size={13} /> 安全隔离项目…
              </button>
              <button
                onClick={() => {
                  const p = ctxMenu.project;
                  onClose();
                  onOpenLifecycleModal('delete', p);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-rose-500/10 text-rose-600 dark:text-rose-400 flex items-center gap-2"
              >
                <Trash size={13} /> 安全删除项目…
              </button>
              <button
                onClick={() => {
                  const p = ctxMenu.project;
                  onClose();
                  onOpenLifecycleModal('purge', p);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-rose-500/15 text-rose-600 dark:text-rose-400 flex items-center gap-2 font-medium"
              >
                <Trash size={13} /> 彻底删除（含磁盘与三端记录）…
              </button>
            </>
          )}
        </>
      ) : (
        <>
          <div className="px-3 py-1 text-[10.5px] text-[var(--ink-muted)] truncate border-b border-[var(--border-subtle)] mb-1">
            {ctxMenu.conv.title}
          </div>
          <button
            onClick={() => onStartInlineConvRename?.(ctxMenu.conv)}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <PencilSimple size={13} /> 原地快速改名
          </button>
          <button
            onClick={() => {
              const c = ctxMenu.conv;
              onClose();
              onRequestMoveConv?.(c);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <FolderSimpleUser size={13} /> 无损移动到项目…
          </button>
          <button
            onClick={() => {
              const uid = ctxMenu.conv.uid;
              onClose();
              onOpenConversation?.(uid);
            }}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <ChatCircleText size={13} /> 阅读对话与 Token
          </button>
          <div className="my-1 border-t border-[var(--border-subtle)]" />
          <button
            onClick={() => onConvLifecycle?.(ctxMenu.conv, ctxMenu.conv.status === 'archived' ? 'unarchive' : 'archive')}
            className="w-full px-3 py-1.5 text-left hover:bg-[var(--bg-subtle)] flex items-center gap-2"
          >
            <FolderMinus size={13} /> {ctxMenu.conv.status === 'archived' ? '取消归档' : '归档会话'}
          </button>
          <button
            onClick={() => onConvLifecycle?.(ctxMenu.conv, 'quarantine')}
            className="w-full px-3 py-1.5 text-left hover:bg-amber-500/10 text-amber-700 dark:text-amber-400 flex items-center gap-2"
          >
            <Archive size={13} /> 安全隔离会话
          </button>
          <button
            onClick={() => onConvLifecycle?.(ctxMenu.conv, 'delete')}
            className="w-full px-3 py-1.5 text-left hover:bg-rose-500/10 text-rose-600 dark:text-rose-400 flex items-center gap-2"
          >
            <Trash size={13} /> 安全删除会话
          </button>
        </>
      )}
    </div>
  );
}
