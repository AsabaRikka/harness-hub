import { CaretDown, CaretRight, Code, Folder, Moon } from '@phosphor-icons/react';
import type { SpaceBucket, SpaceFilter } from '@/lib/projectSpace';

interface SwitcherProps {
  value: SpaceFilter;
  onChange: (next: SpaceFilter) => void;
  inactiveCount?: number;
  variant?: 'sidebar' | 'toolbar';
}

/**
 * Unified 4-way Space Switcher matching「项目与对话」and「Git 管理」:
 * 全部 (active only) | </> 工程 | 📂 工作 | 🌙 休眠 N
 */
export function SpaceSwitcher({ value, onChange, inactiveCount = 0, variant = 'sidebar' }: SwitcherProps) {
  const isToolbar = variant === 'toolbar';
  return (
    <div
      className={
        isToolbar
          ? 'inline-flex items-center p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] gap-1 text-xs font-medium'
          : 'grid grid-cols-4 gap-1 p-0.5 rounded-xl bg-[var(--bg-subtle)]/90 text-[10.5px] font-medium'
      }
    >
      <button
        type="button"
        onClick={() => onChange('active_all')}
        className={`${isToolbar ? 'px-2.5 py-1 rounded-lg' : 'h-6 rounded-lg truncate'} transition ${
          value === 'active_all'
            ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
            : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
        }`}
      >
        全部
      </button>
      <button
        type="button"
        onClick={() => onChange('project')}
        title="工程目录（E:\Harness\Project Directory）"
        className={`${isToolbar ? 'px-2.5 py-1 rounded-lg' : 'h-6 rounded-lg truncate'} transition inline-flex items-center justify-center gap-1 ${
          value === 'project'
            ? 'bg-sky-600 text-white shadow-2xs font-semibold'
            : 'text-[var(--ink-muted)] hover:text-sky-600 dark:hover:text-sky-400'
        }`}
      >
        <Code size={isToolbar ? 12 : 11} weight="bold" />
        <span>工程</span>
      </button>
      <button
        type="button"
        onClick={() => onChange('working')}
        title="工作目录（E:\Harness\Working Directory）"
        className={`${isToolbar ? 'px-2.5 py-1 rounded-lg' : 'h-6 rounded-lg truncate'} transition inline-flex items-center justify-center gap-1 ${
          value === 'working'
            ? 'bg-amber-600 text-white shadow-2xs font-semibold'
            : 'text-[var(--ink-muted)] hover:text-amber-600 dark:hover:text-amber-400'
        }`}
      >
        <Folder size={isToolbar ? 12 : 11} weight="bold" />
        <span>工作</span>
      </button>
      <button
        type="button"
        onClick={() => onChange('inactive')}
        title="休眠冷库（E:\Harness\Inactive Projects）"
        className={`${isToolbar ? 'px-2.5 py-1 rounded-lg' : 'h-6 rounded-lg truncate'} transition inline-flex items-center justify-center gap-1 ${
          value === 'inactive'
            ? 'bg-indigo-600 text-white shadow-2xs font-semibold'
            : 'text-[var(--ink-muted)] hover:text-indigo-600 dark:hover:text-indigo-400'
        }`}
      >
        <Moon size={isToolbar ? 11 : 10} weight="fill" />
        <span>休眠{inactiveCount > 0 ? ` ${inactiveCount}` : ''}</span>
      </button>
    </div>
  );
}

interface SectionHeaderProps {
  bucket: SpaceBucket;
  count: number;
  collapsed: boolean;
  onToggle: () => void;
  rightText?: string;
}

export function SpaceSectionHeader({ bucket, count, collapsed, onToggle, rightText }: SectionHeaderProps) {
  const cfg =
    bucket === 'project'
      ? {
          wrap: 'bg-sky-500/8 hover:bg-sky-500/14 text-sky-700 dark:text-sky-300',
          pill: 'bg-sky-500/15',
          icon: <Code size={12} weight="bold" />,
          title: '工程目录 · Project',
        }
      : bucket === 'working'
        ? {
            wrap: 'bg-amber-500/10 hover:bg-amber-500/16 text-amber-700 dark:text-amber-300',
            pill: 'bg-amber-500/15',
            icon: <Folder size={12} weight="bold" />,
            title: '工作目录 · Working',
          }
        : {
            wrap: 'bg-indigo-500/10 hover:bg-indigo-500/16 text-indigo-700 dark:text-indigo-300',
            pill: 'bg-indigo-500/15',
            icon: <Moon size={11} weight="fill" />,
            title: '休眠冷库 · Inactive',
          };

  return (
    <button
      type="button"
      onClick={onToggle}
      className={`w-full px-2.5 py-1.5 rounded-lg flex items-center justify-between text-[11px] font-semibold transition ${cfg.wrap}`}
    >
      <span className="inline-flex items-center gap-1.5">
        {collapsed ? <CaretRight size={11} weight="bold" /> : <CaretDown size={11} weight="bold" />}
        {cfg.icon}
        <span>{cfg.title}</span>
      </span>
      <span className="inline-flex items-center gap-2">
        {rightText && <span className="font-mono text-[10.5px] opacity-85">{rightText}</span>}
        <span className={`px-1.5 py-0.5 rounded-md text-[10px] font-mono tabular-nums ${cfg.pill}`}>{count}</span>
      </span>
    </button>
  );
}

export function SpaceBadge({ bucket }: { bucket: SpaceBucket }) {
  if (bucket === 'project') {
    return (
      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-sky-500/10 text-sky-700 dark:text-sky-300 shrink-0">
        <Code size={10} weight="bold" /> 工程
      </span>
    );
  }
  if (bucket === 'working') {
    return (
      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-amber-500/12 text-amber-700 dark:text-amber-300 shrink-0">
        <Folder size={10} weight="bold" /> 工作
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-indigo-500/12 text-indigo-700 dark:text-indigo-300 shrink-0">
      <Moon size={9} weight="fill" /> 休眠
    </span>
  );
}
