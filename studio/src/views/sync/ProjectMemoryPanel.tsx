import { useState } from 'react';
import {
  Columns,
  Eye,
  FloppyDisk,
  Folder,
  FolderOpen,
  MagnifyingGlass,
  PencilSimple,
  X,
} from '@phosphor-icons/react';
import { MarkdownView } from '@/components/MarkdownView';
import { SpaceSectionHeader, SpaceSwitcher } from '@/components/SpaceFilterBar';
import type { HubProject } from '@/lib/hubApi';
import { classifyProjectSpace, type SpaceFilter } from '@/lib/projectSpace';

interface Props {
  visibleProjects: HubProject[];
  memProjectCount: number;
  inactiveProjectsCount: number;
  onlyWithMemory: boolean;
  setOnlyWithMemory: (fn: (v: boolean) => boolean) => void;
  projSearch: string;
  setProjSearch: (v: string) => void;
  memSpaceFilter: SpaceFilter;
  setMemSpaceFilter: (v: SpaceFilter) => void;
  memProjId: string;
  setMemProjId: (id: string) => void;
  selectedMemProject: HubProject | null;
  memExists: boolean;
  memDirty: boolean;
  memDocKind: 'memory' | 'handoff' | 'prompt';
  setMemDocKind: (k: 'memory' | 'handoff' | 'prompt') => void;
  memEnabled: boolean;
  togglingMem: boolean;
  toggleProjectMem: () => void;
  handoffExists: boolean;
  handoffPromptExists: boolean;
  memEditorMode: 'edit' | 'split' | 'preview';
  setMemEditorMode: (m: 'edit' | 'split' | 'preview') => void;
  loadingMem: boolean;
  projHandoffContent: string;
  projHandoffPromptContent: string;
  memContent: string;
  setMemContent: (v: string) => void;
  savingMem: boolean;
  saveMem: () => void;
  buildMemoryTemplate: (p: HubProject) => string;
}

export function ProjectMemoryPanel(p: Props) {
  const [collapseMemProjSec, setCollapseMemProjSec] = useState(false);
  const [collapseMemWorkSec, setCollapseMemWorkSec] = useState(false);

  const renderMemProjBtn = (proj: HubProject) => {
    const active = proj.id === p.memProjId;
    return (
      <button
        key={proj.id}
        onClick={() => p.setMemProjId(proj.id)}
        className={`w-full px-2.5 py-2 rounded-xl text-left flex items-center justify-between gap-2 transition ${
          active
            ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] shadow-2xs'
            : 'text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]'
        }`}
      >
        <div className="flex items-center gap-2 min-w-0 flex-1">
          {active ? (
            <FolderOpen size={14} weight="fill" className="shrink-0" />
          ) : (
            <Folder size={14} weight="duotone" className="shrink-0 opacity-75" />
          )}
          <div className="min-w-0 flex-1 leading-tight">
            <div className={`text-[12px] truncate ${active ? 'font-semibold' : 'font-medium'}`}>
              {proj.display_name || proj.folder_name}
            </div>
            <div className={`text-[10px] font-mono truncate ${active ? 'opacity-75' : 'text-[var(--ink-muted)]'}`}>
              {proj.root_group}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {proj.has_memory && (
            <span
              className={`text-[9.5px] font-mono px-1.5 py-0.5 rounded ${
                active
                  ? 'bg-white/20 text-current'
                  : 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-400'
              }`}
            >
              MEM
            </span>
          )}
          {proj.has_handoff && (
            <span
              className={`text-[9.5px] font-mono px-1.5 py-0.5 rounded ${
                active
                  ? 'bg-white/20 text-current'
                  : 'bg-sky-500/12 text-sky-700 dark:text-sky-400'
              }`}
            >
              HO
            </span>
          )}
        </div>
      </button>
    );
  };

  return (
    <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
      {/* Left: Click-to-Auto-Load Project Directory */}
      <aside className="xl:col-span-4 surface-card rounded-2xl overflow-hidden flex flex-col xl:sticky xl:top-[84px] xl:max-h-[calc(100dvh-160px)]">
        <div className="p-3 border-b border-[var(--border-subtle)] space-y-2 shrink-0">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold">选择项目（自动加载记忆）</span>
            <button
              onClick={() => p.setOnlyWithMemory((v) => !v)}
              className={`text-[10.5px] px-2 py-0.5 rounded-md font-medium transition ${
                p.onlyWithMemory
                  ? 'bg-emerald-600 text-white'
                  : 'bg-[var(--bg-subtle)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
              }`}
            >
              仅看已有记忆 ({p.memProjectCount})
            </button>
          </div>
          <div className="relative">
            <MagnifyingGlass size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
            <input
              value={p.projSearch}
              onChange={(e) => p.setProjSearch(e.target.value)}
              placeholder="快速筛选项目…"
              className="w-full h-8 pl-8 pr-7 rounded-xl text-xs bg-[var(--bg-subtle)]/80 border border-transparent focus:border-[var(--border-strong)] outline-none"
            />
            {p.projSearch && (
              <button
                onClick={() => p.setProjSearch('')}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
              >
                <X size={12} />
              </button>
            )}
          </div>
          <SpaceSwitcher
            value={p.memSpaceFilter}
            onChange={p.setMemSpaceFilter}
            inactiveCount={p.inactiveProjectsCount}
          />
        </div>

        <div className="p-2 overflow-y-auto flex-1 space-y-2 max-h-[340px] xl:max-h-none">
          {p.visibleProjects.length === 0 ? (
            <div className="py-10 text-center text-xs text-[var(--ink-muted)]">当前空间没有匹配项目</div>
          ) : p.memSpaceFilter === 'active_all' ? (
            (() => {
              const projs = p.visibleProjects.filter((proj) => classifyProjectSpace(proj) === 'project');
              const works = p.visibleProjects.filter((proj) => classifyProjectSpace(proj) === 'working');
              return (
                <>
                  {projs.length > 0 && (
                    <div className="space-y-1">
                      <SpaceSectionHeader
                        bucket="project"
                        count={projs.length}
                        collapsed={collapseMemProjSec}
                        onToggle={() => setCollapseMemProjSec((v) => !v)}
                      />
                      {!collapseMemProjSec && <div className="space-y-0.5">{projs.map(renderMemProjBtn)}</div>}
                    </div>
                  )}
                  {works.length > 0 && (
                    <div className="space-y-1">
                      <SpaceSectionHeader
                        bucket="working"
                        count={works.length}
                        collapsed={collapseMemWorkSec}
                        onToggle={() => setCollapseMemWorkSec((v) => !v)}
                      />
                      {!collapseMemWorkSec && <div className="space-y-0.5">{works.map(renderMemProjBtn)}</div>}
                    </div>
                  )}
                </>
              );
            })()
          ) : (
            <div className="space-y-0.5">{p.visibleProjects.map(renderMemProjBtn)}</div>
          )}
        </div>
      </aside>

      {/* Right: Shared Memory Editor + Live Split Markdown Preview */}
      <div className="xl:col-span-8 surface-card rounded-2xl overflow-hidden flex flex-col">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 flex-wrap">
              <h3 className="text-sm font-bold truncate">
                {p.selectedMemProject?.display_name || p.selectedMemProject?.folder_name || '请选择项目'}
              </h3>
              <span
                className={`text-[10.5px] px-2 py-0.5 rounded-md font-medium ${
                  p.memExists
                    ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-400'
                    : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
                }`}
              >
                {p.memExists ? '已建立共享记忆' : '新建模板（保存后生效）'}
              </span>
              {p.memDirty && p.memDocKind === 'memory' && (
                <span className="text-[10.5px] text-amber-600 dark:text-amber-400 font-medium">● 未保存</span>
              )}
            </div>
            {p.selectedMemProject && (
              <div className="text-[11px] font-mono text-[var(--ink-muted)] truncate mt-0.5">
                {p.selectedMemProject.path}\.harness\MEMORY.md
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            {p.selectedMemProject && (
              <button
                type="button"
                disabled={p.togglingMem}
                onClick={p.toggleProjectMem}
                className={`h-7 px-2.5 rounded-lg border text-[11px] font-medium inline-flex items-center gap-1.5 transition ${
                  p.memEnabled
                    ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-300'
                    : 'bg-[var(--bg-subtle)] border-[var(--border-subtle)] text-[var(--ink-muted)]'
                }`}
                title={p.memEnabled ? '点击关闭：从 AGENTS.md / GEMINI.md 暂停记忆自动注入' : '点击打开：恢复多端自动加载 MEMORY.md'}
              >
                <span className={`w-2 h-2 rounded-full ${p.memEnabled ? 'bg-emerald-500' : 'bg-slate-400'}`} />
                <span>{p.memEnabled ? '记忆已打开' : '记忆已关闭'}</span>
              </button>
            )}

            {(p.handoffExists || p.handoffPromptExists) && (
              <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px]">
                <button
                  onClick={() => p.setMemDocKind('memory')}
                  className={`px-2 py-1 rounded-md transition ${
                    p.memDocKind === 'memory'
                      ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                      : 'text-[var(--ink-muted)]'
                  }`}
                >
                  MEMORY.md
                </button>
                {p.handoffExists && (
                  <button
                    onClick={() => p.setMemDocKind('handoff')}
                    className={`px-2 py-1 rounded-md transition ${
                      p.memDocKind === 'handoff'
                        ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                        : 'text-[var(--ink-muted)]'
                    }`}
                  >
                    HANDOFF.md
                  </button>
                )}
                {p.handoffPromptExists && (
                  <button
                    onClick={() => p.setMemDocKind('prompt')}
                    className={`px-2 py-1 rounded-md transition ${
                      p.memDocKind === 'prompt'
                        ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                        : 'text-[var(--ink-muted)]'
                    }`}
                  >
                    交接提示词
                  </button>
                )}
              </div>
            )}

            {p.memDocKind === 'memory' && (
              <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px]">
                <button
                  onClick={() => p.setMemEditorMode('edit')}
                  className={`px-2 py-1 rounded-md inline-flex items-center gap-1 transition ${
                    p.memEditorMode === 'edit'
                      ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                      : 'text-[var(--ink-muted)]'
                  }`}
                  title="纯源码编辑"
                >
                  <PencilSimple size={11} /> 编辑
                </button>
                <button
                  onClick={() => p.setMemEditorMode('split')}
                  className={`px-2 py-1 rounded-md inline-flex items-center gap-1 transition ${
                    p.memEditorMode === 'split'
                      ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                      : 'text-[var(--ink-muted)]'
                  }`}
                  title="左写右看分屏预览"
                >
                  <Columns size={11} /> 分屏
                </button>
                <button
                  onClick={() => p.setMemEditorMode('preview')}
                  className={`px-2 py-1 rounded-md inline-flex items-center gap-1 transition ${
                    p.memEditorMode === 'preview'
                      ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                      : 'text-[var(--ink-muted)]'
                  }`}
                  title="沉浸阅读预览"
                >
                  <Eye size={11} /> 预览
                </button>
              </div>
            )}
          </div>
        </div>

        {p.loadingMem ? (
          <div className="p-8 space-y-3">
            <div className="h-5 w-1/3 rounded bg-[var(--bg-subtle)] animate-pulse" />
            <div className="h-32 rounded-xl bg-[var(--bg-subtle)]/60 animate-pulse" />
          </div>
        ) : p.memDocKind === 'handoff' ? (
          <div className="p-6 min-h-[420px] max-h-[560px] overflow-y-auto">
            <MarkdownView content={p.projHandoffContent || '（HANDOFF.md 为空）'} />
          </div>
        ) : p.memDocKind === 'prompt' ? (
          <div className="p-6 min-h-[420px] max-h-[560px] overflow-y-auto">
            <MarkdownView content={p.projHandoffPromptContent || '（HANDOFF_PROMPT.md 为空）'} />
          </div>
        ) : (
          <div
            className={`min-h-[430px] ${
              p.memEditorMode === 'split' ? 'grid grid-cols-1 lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-[var(--border-subtle)]' : ''
            }`}
          >
            {p.memEditorMode !== 'preview' && (
              <textarea
                value={p.memContent}
                onChange={(e) => p.setMemContent(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                    e.preventDefault();
                    p.saveMem();
                  }
                }}
                placeholder="编写项目核心背景、架构约定、避坑清单与下一步计划（支持 Markdown，Ctrl+S 快速保存）…"
                className="w-full min-h-[430px] p-4 font-mono text-[12.5px] leading-relaxed bg-[var(--bg-canvas)] text-[var(--ink-primary)] outline-none resize-none"
              />
            )}
            {p.memEditorMode !== 'edit' && (
              <div className="p-5 min-h-[430px] max-h-[560px] overflow-y-auto bg-[var(--bg-surface)]">
                <MarkdownView content={p.memContent || '_暂无内容，在左侧输入 Markdown 即可实时预览_'} compact />
              </div>
            )}
          </div>
        )}

        {p.memDocKind === 'memory' && (
          <div className="px-5 py-3 border-t border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 text-[11px] text-[var(--ink-muted)]">
              <span>自动桥接：</span>
              <span className="font-mono px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                AGENTS.md
              </span>
              <span className="font-mono px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                GEMINI.md
              </span>
              <span className="hidden sm:inline">· 快捷键 Ctrl+S</span>
            </div>
            <div className="flex items-center gap-2">
              {p.selectedMemProject && (
                <button
                  onClick={() => p.setMemContent(p.buildMemoryTemplate(p.selectedMemProject!))}
                  className="btn-secondary h-8 px-3 rounded-xl text-xs"
                >
                  重置模板
                </button>
              )}
              <button
                disabled={!p.memProjId || p.savingMem}
                onClick={p.saveMem}
                className="btn-primary h-8 px-4 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 shadow-xs disabled:opacity-50"
              >
                <FloppyDisk size={14} weight="bold" />
                <span>{p.savingMem ? '保存桥接中…' : '保存并桥接 AGENTS.md & GEMINI.md'}</span>
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
