import { useState } from 'react';
import {
  Archive,
  ArrowCounterClockwise,
  CaretDown,
  CaretRight,
  Check,
  CheckSquare,
  Code,
  DotsThree,
  Folder,
  FolderMinus,
  FolderOpen,
  FolderSimpleUser,
  FunnelSimple,
  GitMerge,
  MagnifyingGlass,
  Moon,
  PencilSimple,
  PushPin,
  ShieldWarning,
  Square,
  Trash,
  Tray,
  X,
} from '@phosphor-icons/react';
import { HARNESS_META } from '@/lib/format';
import type { HubProject } from '@/lib/hubApi';
import type { HarnessId } from '@shared/types';
import type { ProjectGroup, SortField } from './types';

interface Props {
  totalProjectCount: number;
  allProjectsTotal: number;
  inactiveCount?: number;
  archivedCount?: number;
  quarantinedCount?: number;
  totalConvCount: number;
  sidebarGroups: ProjectGroup[];
  projectFilter: string;
  projSearch: string;
  draggingCount: number;
  dropTargetProjectId: string | null;
  // Project-level filters (merged from ProjectsView)
  roots: string[];
  categories: string[];
  collections: string[];
  rootFilter: string;
  catFilter: string;
  collFilter: string;
  projStatusFilter: string;
  projSortBy: SortField;
  onRootFilterChange: (v: string) => void;
  onCatFilterChange: (v: string) => void;
  onCollFilterChange: (v: string) => void;
  onProjStatusFilterChange: (v: string) => void;
  onProjSortByChange: (v: SortField) => void;
  onSwitchSpace?: (space: 'all' | 'project' | 'working' | 'archived' | 'inactive' | 'quarantined') => void;
  // Inline rename & project actions
  inlineRenameProjId: string | null;
  inlineProjDraft: string;
  projSaving: boolean;
  onInlineProjDraftChange: (v: string) => void;
  onStartInlineProjectRename: (p: HubProject) => void;
  onCommitInlineProjectRename: (p: HubProject) => void;
  onCancelInlineProjectRename: () => void;
  onOpenProjectCtxMenu: (e: React.MouseEvent, p: HubProject) => void;
  onOpenRelocate: (p: HubProject) => void;
  onOpenMerge: (p: HubProject) => void;
  onProjectLifecycle: (p: HubProject, action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'restore') => void;
  onOpenLifecycleModal: (kind: 'quarantine' | 'delete' | 'purge', p: HubProject) => void;
  // Multi-select projects
  projSelectMode: boolean;
  selectedProjectIds: Set<string>;
  onToggleProjSelectMode: () => void;
  onToggleSelectProject: (projectId: string, shiftKey?: boolean) => void;
  onSelectAllVisibleProjects: () => void;
  onSelectEmptyVisibleProjects: () => void;
  onClearSelectedProjects: () => void;
  // Existing nav & DnD callbacks
  onProjSearchChange: (q: string) => void;
  onSelectProject: (projectId: string) => void;
  onDragOverProject: (projectId: string | null) => void;
  onDropOnProject: (e: React.DragEvent, projectId: string) => void;
}

export function ProjectTreeSidebar({
  totalProjectCount,
  allProjectsTotal,
  inactiveCount = 0,
  archivedCount = 0,
  quarantinedCount = 0,
  totalConvCount,
  sidebarGroups,
  projectFilter,
  projSearch,
  draggingCount,
  dropTargetProjectId,
  roots,
  categories,
  collections,
  rootFilter,
  catFilter,
  collFilter,
  projStatusFilter,
  projSortBy,
  onRootFilterChange,
  onCatFilterChange,
  onCollFilterChange,
  onProjStatusFilterChange,
  onProjSortByChange,
  onSwitchSpace,
  inlineRenameProjId,
  inlineProjDraft,
  projSaving,
  onInlineProjDraftChange,
  onStartInlineProjectRename,
  onCommitInlineProjectRename,
  onCancelInlineProjectRename,
  onOpenProjectCtxMenu,
  onOpenRelocate,
  onOpenMerge,
  onProjectLifecycle,
  onOpenLifecycleModal,
  projSelectMode,
  selectedProjectIds,
  onToggleProjSelectMode,
  onToggleSelectProject,
  onSelectAllVisibleProjects,
  onSelectEmptyVisibleProjects,
  onClearSelectedProjects,
  onProjSearchChange,
  onSelectProject,
  onDragOverProject,
  onDropOnProject,
}: Props) {
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [collapseProjSec, setCollapseProjSec] = useState(false);
  const [collapseWorkSec, setCollapseWorkSec] = useState(false);

  const isCodeGroup = (g: ProjectGroup) => {
    const rg = (g.rootGroup || '').toLowerCase();
    const pl = (g.path || '').toLowerCase();
    if (rg === 'project directory' || pl.includes('\\project directory\\')) return true;
    if (rg === 'working directory' || pl.includes('\\working directory\\')) return false;
    if (g.project?.category === 'AI工具与开发' || g.project?.category === '自动化与爬虫') return true;
    return false;
  };

  const showSplitSections = projStatusFilter === 'non_archived' && rootFilter === 'all';
  const codeGroups = sidebarGroups.filter((g) => !g.isUnassigned && isCodeGroup(g));
  const workGroups = sidebarGroups.filter((g) => !g.isUnassigned && !isCodeGroup(g));
  const unassignedGroups = sidebarGroups.filter((g) => g.isUnassigned);

  const hasCustomFilter =
    rootFilter !== 'all' ||
    catFilter !== 'all' ||
    collFilter !== 'all' ||
    projStatusFilter !== 'non_archived' ||
    projSortBy !== 'recent';

  return (
    <aside className="surface-card rounded-2xl overflow-hidden flex flex-col lg:sticky lg:top-[84px] lg:max-h-[calc(100dvh-108px)]">
      <div className="p-2.5 border-b border-[var(--border-subtle)] space-y-2 shrink-0">
        <div className="flex items-center justify-between px-1 gap-1.5">
          <span className="text-[11px] font-semibold tracking-wide text-[var(--ink-muted)] truncate">
            Projects · {totalProjectCount}
            {totalProjectCount !== allProjectsTotal ? ` / ${allProjectsTotal}` : ''}
          </span>
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={onToggleProjSelectMode}
              title="多选项目进行批量休眠 / 唤醒 / 归档 / 删除"
              className={`h-5 px-1.5 rounded-md text-[10.5px] font-medium inline-flex items-center gap-1 transition ${
                projSelectMode || selectedProjectIds.size > 0
                  ? 'bg-indigo-500/15 text-indigo-700 dark:text-indigo-300'
                  : 'text-[var(--ink-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]'
              }`}
            >
              <CheckSquare size={11} weight={projSelectMode || selectedProjectIds.size > 0 ? 'fill' : 'regular'} />
              <span>多选</span>
            </button>
            <button
              type="button"
              onClick={() => setFiltersOpen((v) => !v)}
              title="按目录组、分类、状态与排序筛选项目"
              className={`h-5 px-1.5 rounded-md text-[10.5px] font-medium inline-flex items-center gap-1 transition ${
                filtersOpen || hasCustomFilter
                  ? 'bg-sky-500/12 text-sky-700 dark:text-sky-300'
                  : 'text-[var(--ink-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]'
              }`}
            >
              <FunnelSimple size={11} weight={hasCustomFilter ? 'fill' : 'regular'} />
              <span>筛选</span>
            </button>
            {projectFilter !== 'all' && (
              <button
                type="button"
                onClick={() => onSelectProject('all')}
                className="text-[10.5px] font-medium text-sky-600 dark:text-sky-400 hover:underline px-1"
              >
                看全部
              </button>
            )}
          </div>
        </div>

        {(projSelectMode || selectedProjectIds.size > 0) && (
          <div className="flex items-center justify-between gap-1 px-2 py-1 rounded-lg bg-indigo-500/10 border border-indigo-500/20 text-[10.5px]">
            <span className="font-semibold text-indigo-700 dark:text-indigo-300 tabular-nums">
              已选 {selectedProjectIds.size} 项
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={onSelectAllVisibleProjects}
                className="text-sky-700 dark:text-sky-300 hover:underline font-medium"
                title="全选当前筛选出的所有项目"
              >
                全选
              </button>
              <button
                type="button"
                onClick={onSelectEmptyVisibleProjects}
                className="text-rose-600 dark:text-rose-400 hover:underline font-medium"
                title="快速勾选当前列表中 0 对话的空目录"
              >
                选空目录
              </button>
              <button
                type="button"
                onClick={onClearSelectedProjects}
                className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
              >
                清空
              </button>
            </div>
          </div>
        )}

        <div className="relative">
          <MagnifyingGlass size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
          <input
            value={projSearch}
            onChange={(e) => onProjSearchChange(e.target.value)}
            placeholder="快速定位项目名 / 目录…"
            className="w-full h-7 pl-7 pr-6 rounded-lg text-[11.5px] bg-[var(--bg-subtle)]/80 border border-transparent focus:border-[var(--border-strong)] outline-none"
          />
          {projSearch && (
            <button
              type="button"
              onClick={() => onProjSearchChange('')}
              className="absolute right-1.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
            >
              <X size={11} />
            </button>
          )}
        </div>

        {/* 2-Row Space Switcher: Active (All / Project / Working) + Lifecycle (Archived before Sleep, plus Quarantine Box) */}
        <div className="space-y-1 p-1 rounded-xl bg-[var(--bg-subtle)]/90 text-[10.5px] font-medium">
          <div className="grid grid-cols-3 gap-1">
            <button
              type="button"
              onClick={() => {
                if (onSwitchSpace) onSwitchSpace('all');
                else {
                  onProjStatusFilterChange('non_archived');
                  onRootFilterChange('all');
                }
              }}
              className={`h-6 rounded-lg transition truncate ${
                projStatusFilter === 'non_archived' && rootFilter === 'all'
                  ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                  : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
              }`}
            >
              全部
            </button>
            <button
              type="button"
              onClick={() => {
                if (onSwitchSpace) onSwitchSpace('project');
                else {
                  onProjStatusFilterChange('non_archived');
                  onRootFilterChange('Project Directory');
                }
              }}
              title="工程目录（代码与程序类项目）"
              className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 truncate ${
                projStatusFilter === 'non_archived' && rootFilter === 'Project Directory'
                  ? 'bg-sky-600 text-white shadow-2xs font-semibold'
                  : 'text-[var(--ink-muted)] hover:text-sky-600 dark:hover:text-sky-400'
              }`}
            >
              <Code size={11} weight="bold" />
              <span>工程</span>
            </button>
            <button
              type="button"
              onClick={() => {
                if (onSwitchSpace) onSwitchSpace('working');
                else {
                  onProjStatusFilterChange('non_archived');
                  onRootFilterChange('Working Directory');
                }
              }}
              title="工作目录（非代码：文案/视频/调研）"
              className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 truncate ${
                projStatusFilter === 'non_archived' && rootFilter === 'Working Directory'
                  ? 'bg-amber-600 text-white shadow-2xs font-semibold'
                  : 'text-[var(--ink-muted)] hover:text-amber-600 dark:hover:text-amber-400'
              }`}
            >
              <Folder size={11} weight="duotone" />
              <span>工作</span>
            </button>
          </div>
          <div className="grid grid-cols-3 gap-1">
            <button
              type="button"
              onClick={() => {
                const next = projStatusFilter === 'archived' ? 'all' : 'archived';
                if (onSwitchSpace) onSwitchSpace(next);
                else {
                  onRootFilterChange('all');
                  onProjStatusFilterChange(next === 'all' ? 'non_archived' : 'archived');
                }
              }}
              title="Harness 原生归档箱（显示各端已归档会话与已归档项目）"
              className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 px-1 truncate ${
                projStatusFilter === 'archived'
                  ? 'bg-teal-600 text-white shadow-2xs font-semibold'
                  : 'text-[var(--ink-muted)] hover:text-teal-600 dark:hover:text-teal-400'
              }`}
            >
              <FolderMinus size={11} weight={projStatusFilter === 'archived' ? 'fill' : 'duotone'} className="shrink-0" />
              <span className="truncate">归档{archivedCount > 0 ? ` ${archivedCount}` : ''}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                const next = projStatusFilter === 'inactive' ? 'all' : 'inactive';
                if (onSwitchSpace) onSwitchSpace(next);
                else {
                  onRootFilterChange('all');
                  onProjStatusFilterChange(next === 'all' ? 'non_archived' : 'inactive');
                }
              }}
              title="休眠冷库（Inactive Projects，随时可唤醒调回）"
              className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 px-1 truncate ${
                projStatusFilter === 'inactive'
                  ? 'bg-indigo-600 text-white shadow-2xs font-semibold'
                  : 'text-[var(--ink-muted)] hover:text-indigo-600 dark:hover:text-indigo-400'
              }`}
            >
              <Moon size={10} weight="fill" className="shrink-0" />
              <span className="truncate">休眠{inactiveCount > 0 ? ` ${inactiveCount}` : ''}</span>
            </button>
            <button
              type="button"
              onClick={() => {
                const next = projStatusFilter === 'quarantined' ? 'all' : 'quarantined';
                if (onSwitchSpace) onSwitchSpace(next);
                else {
                  onRootFilterChange('all');
                  onProjStatusFilterChange(next === 'all' ? 'non_archived' : 'quarantined');
                }
              }}
              title="安全隔离箱（已隔离的项目与会话，支持一键无损恢复）"
              className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 px-1 truncate ${
                projStatusFilter === 'quarantined'
                  ? 'bg-rose-600 text-white shadow-2xs font-semibold'
                  : quarantinedCount > 0
                    ? 'text-rose-600 dark:text-rose-400 bg-rose-500/8 hover:bg-rose-500/15'
                    : 'text-[var(--ink-muted)] hover:text-rose-600 dark:hover:text-rose-400'
              }`}
            >
              <ShieldWarning size={11} weight={projStatusFilter === 'quarantined' ? 'fill' : 'duotone'} className="shrink-0" />
              <span className="truncate">隔离箱{quarantinedCount > 0 ? ` ${quarantinedCount}` : ''}</span>
            </button>
          </div>
        </div>

        {/* Collapsible Project Filters (merged from ProjectsView) */}
        {filtersOpen && (
          <div className="grid grid-cols-2 gap-1.5 pt-1 text-[11px]">
            <select
              value={rootFilter}
              onChange={(e) => onRootFilterChange(e.target.value)}
              className="h-7 px-2 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] outline-none truncate"
              title="按目录组筛选"
            >
              <option value="all">全部目录组</option>
              {roots.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            <select
              value={catFilter}
              onChange={(e) => onCatFilterChange(e.target.value)}
              className="h-7 px-2 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] outline-none truncate"
              title="按分类筛选"
            >
              <option value="all">全部分类</option>
              {categories.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <select
              value={projStatusFilter}
              onChange={(e) => onProjStatusFilterChange(e.target.value)}
              className="h-7 px-2 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] outline-none truncate"
              title="按项目状态筛选"
            >
              <option value="non_archived">活跃与临时</option>
              <option value="active">仅活跃</option>
              <option value="inactive">休眠冷库 (Inactive)</option>
              <option value="temp">仅临时/空</option>
              <option value="archived">已归档项目</option>
              <option value="quarantined">已隔离项目</option>
              <option value="all">全部状态</option>
            </select>
            <select
              value={projSortBy}
              onChange={(e) => onProjSortByChange(e.target.value as any)}
              className="h-7 px-2 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] outline-none truncate"
              title="项目排序方式"
            >
              <option value="recent">按最近活跃</option>
              <option value="cost">按费用消耗 (¥)</option>
              <option value="tokens">按 Token 消耗</option>
              <option value="cache">按缓存读取</option>
              <option value="ctx">按上下文占比</option>
              <option value="convs">按会话数量</option>
              <option value="project_name">按项目名称</option>
              <option value="conv_name">按会话名称</option>
            </select>
            {collections.length > 0 && (
              <select
                value={collFilter}
                onChange={(e) => onCollFilterChange(e.target.value)}
                className="col-span-2 h-7 px-2 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] outline-none truncate"
                title="按合集筛选"
              >
                <option value="all">全部合集</option>
                {collections.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            )}
            {hasCustomFilter && (
              <button
                type="button"
                onClick={() => {
                  onRootFilterChange('all');
                  onCatFilterChange('all');
                  onCollFilterChange('all');
                  onProjStatusFilterChange('non_archived');
                  onProjSortByChange('recent');
                }}
                className="col-span-2 h-6 rounded-lg text-[10.5px] font-medium text-sky-600 dark:text-sky-400 hover:bg-[var(--bg-subtle)] transition"
              >
                重置项目筛选
              </button>
            )}
          </div>
        )}
      </div>

      <div className="p-1.5 overflow-y-auto space-y-0.5 max-h-[300px] lg:max-h-none flex-1">
        <button
          type="button"
          onClick={() => onSelectProject('all')}
          className={`w-full px-2.5 py-2 rounded-xl flex items-center justify-between gap-2 text-left text-xs transition ${
            projectFilter === 'all'
              ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] font-semibold shadow-2xs'
              : 'text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]'
          }`}
        >
          <span className="flex items-center gap-2 min-w-0">
            <FolderOpen size={14} weight={projectFilter === 'all' ? 'fill' : 'duotone'} className="shrink-0" />
            <span className="truncate">全部项目</span>
          </span>
          <span
            className={`text-[10.5px] font-mono tabular-nums px-1.5 py-0.5 rounded-md shrink-0 ${
              projectFilter === 'all'
                ? 'bg-white/20 text-current'
                : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
            }`}
          >
            {totalConvCount}
          </span>
        </button>

        {(() => {
          const renderGroupRow = (g: ProjectGroup) => {
          const active = projectFilter === g.id;
          const canDrop = !g.isUnassigned;
          const isDropOver = dropTargetProjectId === g.id;
          const proj = g.project;
          const isChecked = Boolean(proj && selectedProjectIds.has(proj.id));
          const showCheckbox = Boolean(proj && (projSelectMode || selectedProjectIds.size > 0 || isChecked));
          const isInline = Boolean(proj && inlineRenameProjId === proj.id);
          const subHint =
            g.folderName && g.label !== g.folderName
              ? g.folderName
              : g.rootGroup && g.rootGroup !== '其他路径'
                ? g.rootGroup
                : '';

          return (
            <div
              key={g.id}
              role="button"
              tabIndex={0}
              data-drop-project-id={canDrop ? g.id : undefined}
              onDragOver={(e) => {
                if (!canDrop) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                if (dropTargetProjectId !== g.id) onDragOverProject(g.id);
              }}
              onDragLeave={() => {
                if (dropTargetProjectId === g.id) onDragOverProject(null);
              }}
              onDrop={(e) => canDrop && onDropOnProject(e, g.id)}
              onClick={(e) => {
                if (isInline) return;
                if (proj && (projSelectMode || e.ctrlKey || e.metaKey || (e.shiftKey && selectedProjectIds.size > 0))) {
                  onToggleSelectProject(proj.id, e.shiftKey);
                  return;
                }
                onSelectProject(active ? 'all' : g.id);
              }}
              onKeyDown={(e) => {
                if (!isInline && (e.key === 'Enter' || e.key === ' ')) {
                  e.preventDefault();
                  if (proj && projSelectMode) {
                    onToggleSelectProject(proj.id, e.shiftKey);
                  } else {
                    onSelectProject(active ? 'all' : g.id);
                  }
                }
              }}
              onContextMenu={(e) => {
                if (proj) onOpenProjectCtxMenu(e, proj);
              }}
              title={g.path ? `${g.path}（支持 Shift+点击连选 · 右键更多项目操作）` : g.label}
              className={`group relative w-full px-2.5 py-1.5 rounded-xl flex items-center justify-between gap-2 text-left transition cursor-pointer select-none ${
                isDropOver
                  ? 'bg-sky-500/18 text-sky-900 dark:text-sky-100 ring-2 ring-sky-500 shadow-sm'
                  : active
                    ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] shadow-2xs'
                    : isChecked
                      ? 'bg-indigo-500/12 text-[var(--ink-primary)] ring-1 ring-indigo-500/35'
                      : draggingCount > 0 && canDrop
                        ? 'text-[var(--ink-secondary)] hover:bg-sky-500/10 border border-dashed border-sky-500/25'
                        : 'text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]'
              }`}
            >
              {isInline && proj ? (
                <div className="flex items-center gap-1 w-full" onClick={(e) => e.stopPropagation()}>
                  <input
                    value={inlineProjDraft}
                    onChange={(e) => onInlineProjDraftChange(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') onCommitInlineProjectRename(proj);
                      if (e.key === 'Escape') onCancelInlineProjectRename();
                    }}
                    autoFocus
                    className="flex-1 min-w-0 h-6 px-2 rounded-md text-[11.5px] bg-[var(--bg-surface)] text-[var(--ink-primary)] border border-[var(--accent)] outline-none"
                  />
                  <button
                    type="button"
                    disabled={projSaving}
                    onClick={() => onCommitInlineProjectRename(proj)}
                    className="h-6 w-6 rounded-md bg-sky-600 text-white hover:bg-sky-700 inline-flex items-center justify-center shrink-0"
                    title="保存"
                  >
                    <Check size={11} weight="bold" />
                  </button>
                  <button
                    type="button"
                    onClick={onCancelInlineProjectRename}
                    className="h-6 w-6 rounded-md bg-[var(--bg-surface)] text-[var(--ink-secondary)] border border-[var(--border-subtle)] inline-flex items-center justify-center shrink-0"
                    title="取消"
                  >
                    <X size={11} />
                  </button>
                </div>
              ) : (
                <>
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    {proj && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onToggleSelectProject(proj.id, e.shiftKey);
                        }}
                        title="勾选项目（按住 Shift 可连选）"
                        className={`shrink-0 inline-flex items-center justify-center rounded transition ${
                          showCheckbox ? 'inline-flex' : 'hidden group-hover:inline-flex'
                        } ${
                          isChecked
                            ? active
                              ? 'text-white'
                              : 'text-indigo-600 dark:text-indigo-400'
                            : active
                              ? 'text-white/75 hover:text-white'
                              : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
                        }`}
                      >
                        {isChecked ? <CheckSquare size={14} weight="fill" /> : <Square size={14} />}
                      </button>
                    )}
                    {g.isUnassigned ? (
                      <Tray size={13} weight="duotone" className="shrink-0 opacity-80" />
                    ) : active || isDropOver ? (
                      <FolderOpen size={13} weight="fill" className={`shrink-0 ${isDropOver ? 'text-sky-500' : ''} ${proj && !showCheckbox ? 'group-hover:hidden' : ''}`} />
                    ) : (
                      <Folder size={13} weight="duotone" className={`shrink-0 opacity-75 ${proj && !showCheckbox ? 'group-hover:hidden' : ''}`} />
                    )}
                    <div className="min-w-0 flex-1 leading-tight">
                      <div className="flex items-center gap-1 min-w-0">
                        {g.pinned && (
                          <PushPin
                            size={10}
                            weight="fill"
                            className={`shrink-0 ${active ? 'text-amber-300' : 'text-amber-500'}`}
                          />
                        )}
                        <span
                          onDoubleClick={(e) => {
                            if (!proj) return;
                            e.stopPropagation();
                            onStartInlineProjectRename(proj);
                          }}
                          className={`text-[12px] truncate ${active || isDropOver ? 'font-semibold' : 'font-medium'}`}
                        >
                          {g.label}
                        </span>
                        {proj?.is_git && (
                          <span
                            className={`text-[9px] font-mono px-1 rounded shrink-0 ${
                              active
                                ? 'bg-white/20 text-current'
                                : 'bg-emerald-500/12 text-emerald-600 dark:text-emerald-400'
                            }`}
                          >
                            git
                          </span>
                        )}
                      </div>
                      {subHint && (
                        <div className={`text-[10px] truncate ${active ? 'opacity-75' : 'text-[var(--ink-muted)]'}`}>
                          {subHint}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Right Status Badges (hidden on hover when project quick-action toolbar appears) */}
                  <div
                    className={`flex items-center gap-1.5 shrink-0 ${
                      proj && draggingCount === 0 ? 'group-hover:opacity-0 transition-opacity' : ''
                    }`}
                  >
                    {isDropOver ? (
                      <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-sky-600 text-white">
                        移入 {draggingCount || 1}
                      </span>
                    ) : (
                      <>
                        <span className="flex items-center gap-0.5">
                          {g.harnesses.map((h) => (
                            <span
                              key={h}
                              className={`w-1.5 h-1.5 rounded-full ${
                                HARNESS_META[h as HarnessId]?.dotColor || 'bg-slate-400'
                              }`}
                            />
                          ))}
                        </span>
                        <span
                          className={`text-[10px] font-mono tabular-nums px-1.5 py-0.5 rounded-md ${
                            active
                              ? 'bg-white/20 text-current'
                              : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
                          }`}
                        >
                          {g.conversations.length}
                        </span>
                      </>
                    )}
                  </div>

                  {/* Hover Quick-Action Pill Bar (User's Red Box Location!) */}
                  {proj && draggingCount === 0 && (
                    <div
                      onClick={(e) => e.stopPropagation()}
                      className="hidden group-hover:flex items-center gap-0.5 absolute right-1.5 top-1/2 -translate-y-1/2 px-1 py-0.5 rounded-lg bg-[var(--bg-surface)]/95 backdrop-blur-xs border border-[var(--border-strong)] shadow-md text-[var(--ink-secondary)] z-10"
                    >
                      <button
                        type="button"
                        onClick={() => onStartInlineProjectRename(proj)}
                        title="原地无损改名"
                        className="w-5 h-5 rounded hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] inline-flex items-center justify-center transition"
                      >
                        <PencilSimple size={12} />
                      </button>
                      <button
                        type="button"
                        onClick={() => onOpenRelocate(proj)}
                        title="改文件夹路径"
                        className="w-5 h-5 rounded hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] inline-flex items-center justify-center transition"
                      >
                        <FolderSimpleUser size={12} />
                      </button>
                      <button
                        type="button"
                        onClick={() => onOpenMerge(proj)}
                        title="合并到其他项目"
                        className="w-5 h-5 rounded hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] inline-flex items-center justify-center transition"
                      >
                        <GitMerge size={12} />
                      </button>
                      {proj.status === 'quarantined' ? (
                        <button
                          type="button"
                          disabled={projSaving}
                          onClick={() => onProjectLifecycle(proj, 'restore')}
                          title="一键恢复项目"
                          className="w-5 h-5 rounded text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/15 inline-flex items-center justify-center transition"
                        >
                          <ArrowCounterClockwise size={12} />
                        </button>
                      ) : proj.status === 'inactive' ? (
                        <>
                          <button
                            type="button"
                            disabled={projSaving}
                            onClick={() => onProjectLifecycle(proj, 'wake')}
                            title="从休眠冷库一键唤醒调回"
                            className="h-5 px-1.5 rounded text-[10px] font-semibold bg-emerald-600 text-white hover:bg-emerald-700 inline-flex items-center gap-0.5 transition"
                          >
                            <ArrowCounterClockwise size={10} /> 唤醒
                          </button>
                          <button
                            type="button"
                            disabled={projSaving}
                            onClick={() => onOpenLifecycleModal('purge', proj)}
                            title="彻底删除休眠项目（含磁盘目录与三端记录，不可撤销）"
                            className="w-5 h-5 rounded text-rose-600 dark:text-rose-400 hover:bg-rose-500/15 inline-flex items-center justify-center transition"
                          >
                            <Trash size={12} />
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            disabled={projSaving}
                            onClick={() => onProjectLifecycle(proj, 'sleep')}
                            title="转入休眠冷库 (E:\\Inactive Projects)"
                            className="w-5 h-5 rounded text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/15 inline-flex items-center justify-center transition"
                          >
                            <Moon size={11} />
                          </button>
                          <button
                            type="button"
                            disabled={projSaving}
                            onClick={() => onProjectLifecycle(proj, proj.status === 'archived' ? 'unarchive' : 'archive')}
                            title={proj.status === 'archived' ? '取消归档' : '归档项目'}
                            className="w-5 h-5 rounded hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] inline-flex items-center justify-center transition"
                          >
                            <FolderMinus size={12} />
                          </button>
                          <button
                            type="button"
                            disabled={projSaving}
                            onClick={() => onOpenLifecycleModal('quarantine', proj)}
                            title="安全隔离项目"
                            className="w-5 h-5 rounded text-amber-600 dark:text-amber-400 hover:bg-amber-500/15 inline-flex items-center justify-center transition"
                          >
                            <Archive size={12} />
                          </button>
                          <button
                            type="button"
                            disabled={projSaving}
                            onClick={() => onOpenLifecycleModal('delete', proj)}
                            title="安全删除项目"
                            className="w-5 h-5 rounded text-rose-600 dark:text-rose-400 hover:bg-rose-500/15 inline-flex items-center justify-center transition"
                          >
                            <Trash size={12} />
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        onClick={(e) => onOpenProjectCtxMenu(e, proj)}
                        title="更多操作（右键菜单）"
                        className="w-5 h-5 rounded hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] inline-flex items-center justify-center transition"
                      >
                        <DotsThree size={13} weight="bold" />
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          );
          };

          if (showSplitSections) {
            return (
              <>
                {codeGroups.length > 0 && (
                  <div className="pt-1.5">
                    <button
                      type="button"
                      onClick={() => setCollapseProjSec((v) => !v)}
                      className="w-full px-2 py-1 mb-0.5 rounded-lg flex items-center justify-between text-[10.5px] font-semibold tracking-wide text-sky-700 dark:text-sky-300 bg-sky-500/8 hover:bg-sky-500/12 transition"
                    >
                      <span className="inline-flex items-center gap-1">
                        {collapseProjSec ? <CaretRight size={10} weight="bold" /> : <CaretDown size={10} weight="bold" />}
                        <Code size={11} weight="bold" />
                        <span>工程目录 · Project</span>
                      </span>
                      <span className="font-mono text-[10px] px-1.5 py-0 rounded bg-sky-500/15">{codeGroups.length}</span>
                    </button>
                    {!collapseProjSec && <div className="space-y-0.5">{codeGroups.map(renderGroupRow)}</div>}
                  </div>
                )}

                {workGroups.length > 0 && (
                  <div className="pt-2">
                    <button
                      type="button"
                      onClick={() => setCollapseWorkSec((v) => !v)}
                      className="w-full px-2 py-1 mb-0.5 rounded-lg flex items-center justify-between text-[10.5px] font-semibold tracking-wide text-amber-700 dark:text-amber-300 bg-amber-500/8 hover:bg-amber-500/12 transition"
                    >
                      <span className="inline-flex items-center gap-1">
                        {collapseWorkSec ? <CaretRight size={10} weight="bold" /> : <CaretDown size={10} weight="bold" />}
                        <Folder size={11} weight="duotone" />
                        <span>工作目录 · Working</span>
                      </span>
                      <span className="font-mono text-[10px] px-1.5 py-0 rounded bg-amber-500/15">{workGroups.length}</span>
                    </button>
                    {!collapseWorkSec && <div className="space-y-0.5">{workGroups.map(renderGroupRow)}</div>}
                  </div>
                )}

                {unassignedGroups.length > 0 && (
                  <div className="pt-2 border-t border-[var(--border-subtle)] mt-1.5 space-y-0.5">
                    {unassignedGroups.map(renderGroupRow)}
                  </div>
                )}
              </>
            );
          }

          return sidebarGroups.map(renderGroupRow);
        })()}

        {sidebarGroups.length === 0 && (
          <div className="py-6 text-center text-[11px] text-[var(--ink-muted)]">
            {projStatusFilter === 'inactive'
              ? '休眠冷库暂无项目'
              : projStatusFilter === 'archived'
                ? '暂无归档会话或项目'
                : projStatusFilter === 'quarantined'
                  ? '隔离箱为空'
                  : '没有匹配的项目'}
          </div>
        )}
      </div>
    </aside>
  );
}
