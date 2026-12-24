import { useState } from 'react';
import {
  CaretDown,
  CaretRight,
  Code,
  Folder,
  GitBranch,
  MagnifyingGlass,
  Moon,
  X,
} from '@phosphor-icons/react';
import type { GitRepoSummary } from '@/lib/hubApi';
import { classifyProjectSpace, type SpaceFilter } from '@/lib/projectSpace';

export type GitSpaceFilter = SpaceFilter;
export type GitStatusFilter = 'all' | 'git' | 'dirty' | 'ahead' | 'non_git';
export const classifyGitSpace = classifyProjectSpace;

interface Props {
  allRepos: GitRepoSummary[];
  spaceRepos: GitRepoSummary[];
  filteredRepos: GitRepoSummary[];
  inactiveCount: number;
  spaceFilter: GitSpaceFilter;
  statusFilter: GitStatusFilter;
  search: string;
  activeId: string;
  onSpaceChange: (v: GitSpaceFilter) => void;
  onStatusChange: (v: GitStatusFilter) => void;
  onSearchChange: (q: string) => void;
  onSelectRepo: (id: string) => void;
}

export function GitRepoSidebar({
  allRepos,
  spaceRepos,
  filteredRepos,
  inactiveCount,
  spaceFilter,
  statusFilter,
  search,
  activeId,
  onSpaceChange,
  onStatusChange,
  onSearchChange,
  onSelectRepo,
}: Props) {
  const [collapseProj, setCollapseProj] = useState(false);
  const [collapseWork, setCollapseWork] = useState(false);
  const [collapseInactive, setCollapseInactive] = useState(false);

  const spaceCounts = {
    all: spaceRepos.length,
    git: spaceRepos.filter((r) => r.is_git).length,
    dirty: spaceRepos.filter((r) => r.is_git && r.dirty_count > 0).length,
    ahead: spaceRepos.filter((r) => r.is_git && r.ahead > 0).length,
    non_git: spaceRepos.filter((r) => !r.is_git).length,
  };

  const showSplitSections = spaceFilter === 'active_all';
  const projRepos = filteredRepos.filter((r) => classifyGitSpace(r) === 'project');
  const workRepos = filteredRepos.filter((r) => classifyGitSpace(r) === 'working');

  const renderRepoRow = (r: GitRepoSummary) => {
    const selected = activeId === r.id;
    const dotClass = !r.is_git
      ? 'bg-slate-400/60'
      : r.dirty_count > 0
        ? 'bg-amber-500'
        : r.ahead > 0
          ? 'bg-sky-500'
          : 'bg-emerald-500';

    return (
      <button
        key={r.id}
        type="button"
        onClick={() => onSelectRepo(r.id)}
        className={`w-full px-2.5 py-2 rounded-xl text-left flex items-center justify-between gap-2 transition group ${
          selected
            ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] shadow-sm'
            : 'hover:bg-[var(--bg-subtle)] text-[var(--ink-primary)]'
        }`}
      >
        <div className="min-w-0 flex-1 flex items-start gap-2">
          <span className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${selected ? 'bg-current opacity-85' : dotClass}`} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="text-[12.5px] font-semibold truncate">{r.display_name || r.folder_name}</span>
              {r.is_git && (
                <span
                  className={`px-1.5 py-[1px] rounded text-[9.5px] font-mono font-semibold shrink-0 ${
                    selected
                      ? 'bg-white/18 text-current'
                      : 'bg-emerald-500/12 text-emerald-600 dark:text-emerald-400'
                  }`}
                >
                  git
                </span>
              )}
            </div>
            <div
              className={`text-[10.5px] font-mono truncate mt-0.5 flex items-center gap-1 ${
                selected ? 'opacity-75' : 'text-[var(--ink-muted)]'
              }`}
            >
              {r.is_git ? (
                <>
                  <GitBranch size={10} className="shrink-0" />
                  <span className="truncate">
                    {r.branch}
                    {r.last_commit ? ` · ${r.last_commit.subject}` : ''}
                  </span>
                </>
              ) : (
                <span className="truncate">{r.root_group || r.folder_name}</span>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {r.is_git ? (
            <>
              {r.dirty_count > 0 ? (
                <span
                  className={`px-1.5 py-0.5 rounded-md text-[10px] font-mono font-semibold tabular-nums ${
                    selected
                      ? 'bg-amber-400/25 text-amber-200 dark:text-amber-900 dark:bg-amber-500/25'
                      : 'bg-amber-500/14 text-amber-700 dark:text-amber-300'
                  }`}
                >
                  {r.dirty_count}改
                </span>
              ) : (
                <span
                  className={`px-1.5 py-0.5 rounded-md text-[10px] font-medium ${
                    selected
                      ? 'bg-white/15 text-current opacity-85'
                      : 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                  }`}
                >
                  干净
                </span>
              )}
              {r.ahead > 0 && (
                <span
                  className={`px-1 py-0.5 rounded text-[10px] font-mono font-semibold ${
                    selected ? 'bg-white/15 text-current' : 'bg-sky-500/12 text-sky-600 dark:text-sky-400'
                  }`}
                >
                  ↑{r.ahead}
                </span>
              )}
              {r.behind > 0 && (
                <span
                  className={`px-1 py-0.5 rounded text-[10px] font-mono font-semibold ${
                    selected ? 'bg-white/15 text-current' : 'bg-rose-500/12 text-rose-600 dark:text-rose-400'
                  }`}
                >
                  ↓{r.behind}
                </span>
              )}
            </>
          ) : (
            <span
              className={`px-1.5 py-0.5 rounded-md text-[10px] ${
                selected ? 'bg-white/15 text-current opacity-80' : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
              }`}
            >
              未初始化
            </span>
          )}
        </div>
      </button>
    );
  };

  return (
    <aside className="surface-card rounded-2xl overflow-hidden flex flex-col lg:sticky lg:top-[84px] lg:max-h-[calc(100dvh-112px)]">
      {/* Top Search & 4-Way Space Switcher (matching ProjectTreeSidebar) */}
      <div className="p-2.5 border-b border-[var(--border-subtle)] space-y-2 shrink-0">
        <div className="flex items-center justify-between px-1 gap-1.5">
          <span className="text-[11px] font-semibold tracking-wide text-[var(--ink-muted)] truncate">
            Repos · {filteredRepos.length}
            {filteredRepos.length !== allRepos.length ? ` / ${allRepos.length}` : ''}
          </span>
          {statusFilter !== 'all' && (
            <button
              type="button"
              onClick={() => onStatusChange('all')}
              className="text-[10.5px] font-medium text-sky-600 dark:text-sky-400 hover:underline px-1"
            >
              看本区全部
            </button>
          )}
        </div>

        <div className="relative">
          <MagnifyingGlass size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
          <input
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="快速定位仓库名 / 分支 / 目录…"
            className="w-full h-7 pl-7 pr-6 rounded-lg text-[11.5px] bg-[var(--bg-subtle)]/80 border border-transparent focus:border-[var(--border-strong)] outline-none"
          />
          {search && (
            <button
              type="button"
              onClick={() => onSearchChange('')}
              className="absolute right-1.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
            >
              <X size={11} />
            </button>
          )}
        </div>

        {/* 4-Way Space Switcher */}
        <div className="grid grid-cols-4 gap-1 p-0.5 rounded-xl bg-[var(--bg-subtle)]/90 text-[10.5px] font-medium">
          <button
            type="button"
            onClick={() => onSpaceChange('active_all')}
            className={`h-6 rounded-lg transition truncate ${
              spaceFilter === 'active_all'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
            }`}
          >
            全部
          </button>
          <button
            type="button"
            onClick={() => onSpaceChange('project')}
            title="工程目录（E:\Harness\Project Directory）"
            className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 truncate ${
              spaceFilter === 'project'
                ? 'bg-sky-600 text-white shadow-2xs font-semibold'
                : 'text-[var(--ink-muted)] hover:text-sky-600 dark:hover:text-sky-400'
            }`}
          >
            <Code size={11} weight="bold" />
            <span>工程</span>
          </button>
          <button
            type="button"
            onClick={() => onSpaceChange('working')}
            title="工作目录（E:\Harness\Working Directory）"
            className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 truncate ${
              spaceFilter === 'working'
                ? 'bg-amber-600 text-white shadow-2xs font-semibold'
                : 'text-[var(--ink-muted)] hover:text-amber-600 dark:hover:text-amber-400'
            }`}
          >
            <Folder size={11} weight="bold" />
            <span>工作</span>
          </button>
          <button
            type="button"
            onClick={() => onSpaceChange('inactive')}
            title="休眠冷库（E:\Harness\Inactive Projects）"
            className={`h-6 rounded-lg transition inline-flex items-center justify-center gap-0.5 truncate ${
              spaceFilter === 'inactive'
                ? 'bg-indigo-600 text-white shadow-2xs font-semibold'
                : 'text-[var(--ink-muted)] hover:text-indigo-600 dark:hover:text-indigo-400'
            }`}
          >
            <Moon size={10} weight="fill" />
            <span>休眠{inactiveCount > 0 ? ` ${inactiveCount}` : ''}</span>
          </button>
        </div>

        {/* Git Status Filter Pills (counts scoped strictly to current space) */}
        <div className="flex flex-wrap gap-1 pt-0.5">
          {(
            [
              ['all', `全部 ${spaceCounts.all}`],
              ['git', `已接入 ${spaceCounts.git}`],
              ['dirty', `有改动 ${spaceCounts.dirty}`],
              ['ahead', `待推送 ${spaceCounts.ahead}`],
              ['non_git', `未初始化 ${spaceCounts.non_git}`],
            ] as Array<[GitStatusFilter, string]>
          ).map(([key, label]) => {
            const active = statusFilter === key;
            const highlightDirty = key === 'dirty' && spaceCounts.dirty > 0 && !active;
            return (
              <button
                key={key}
                type="button"
                onClick={() => onStatusChange(key)}
                className={`px-2 py-0.5 rounded-lg text-[10.5px] font-medium transition tabular-nums ${
                  active
                    ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] shadow-2xs'
                    : highlightDirty
                      ? 'bg-amber-500/12 text-amber-700 dark:text-amber-300 hover:bg-amber-500/20'
                      : 'bg-[var(--bg-subtle)]/80 text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]'
                }`}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Grouped Scrollable Repo Tree */}
      <div className="p-2 overflow-y-auto flex-1 space-y-2">
        {filteredRepos.length === 0 ? (
          <div className="py-10 px-3 text-center text-xs text-[var(--ink-muted)]">
            当前分区与筛选条件下没有匹配仓库
          </div>
        ) : showSplitSections ? (
          <>
            {projRepos.length > 0 && (
              <div className="space-y-1">
                <button
                  type="button"
                  onClick={() => setCollapseProj((v) => !v)}
                  className="w-full px-2 py-1 rounded-lg bg-sky-500/8 hover:bg-sky-500/14 flex items-center justify-between text-[11px] font-semibold text-sky-700 dark:text-sky-300 transition"
                >
                  <span className="inline-flex items-center gap-1.5">
                    {collapseProj ? <CaretRight size={11} weight="bold" /> : <CaretDown size={11} weight="bold" />}
                    <Code size={12} weight="bold" />
                    <span>工程目录 · Project</span>
                  </span>
                  <span className="px-1.5 py-0.5 rounded-md bg-sky-500/15 text-[10px] font-mono tabular-nums">
                    {projRepos.length}
                  </span>
                </button>
                {!collapseProj && <div className="space-y-0.5">{projRepos.map(renderRepoRow)}</div>}
              </div>
            )}

            {workRepos.length > 0 && (
              <div className="space-y-1">
                <button
                  type="button"
                  onClick={() => setCollapseWork((v) => !v)}
                  className="w-full px-2 py-1 rounded-lg bg-amber-500/10 hover:bg-amber-500/16 flex items-center justify-between text-[11px] font-semibold text-amber-700 dark:text-amber-300 transition"
                >
                  <span className="inline-flex items-center gap-1.5">
                    {collapseWork ? <CaretRight size={11} weight="bold" /> : <CaretDown size={11} weight="bold" />}
                    <Folder size={12} weight="bold" />
                    <span>工作目录 · Working</span>
                  </span>
                  <span className="px-1.5 py-0.5 rounded-md bg-amber-500/15 text-[10px] font-mono tabular-nums">
                    {workRepos.length}
                  </span>
                </button>
                {!collapseWork && <div className="space-y-0.5">{workRepos.map(renderRepoRow)}</div>}
              </div>
            )}
          </>
        ) : spaceFilter === 'inactive' ? (
          <div className="space-y-1">
            <button
              type="button"
              onClick={() => setCollapseInactive((v) => !v)}
              className="w-full px-2 py-1 rounded-lg bg-indigo-500/10 hover:bg-indigo-500/16 flex items-center justify-between text-[11px] font-semibold text-indigo-700 dark:text-indigo-300 transition"
            >
              <span className="inline-flex items-center gap-1.5">
                {collapseInactive ? <CaretRight size={11} weight="bold" /> : <CaretDown size={11} weight="bold" />}
                <Moon size={12} weight="fill" />
                <span>休眠冷库 · Inactive</span>
              </span>
              <span className="px-1.5 py-0.5 rounded-md bg-indigo-500/15 text-[10px] font-mono tabular-nums">
                {filteredRepos.length}
              </span>
            </button>
            {!collapseInactive && <div className="space-y-0.5">{filteredRepos.map(renderRepoRow)}</div>}
          </div>
        ) : (
          <div className="space-y-0.5">{filteredRepos.map(renderRepoRow)}</div>
        )}
      </div>
    </aside>
  );
}
