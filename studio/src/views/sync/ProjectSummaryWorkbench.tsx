import { useEffect, useMemo, useState } from 'react';
import {
  Brain,
  CaretDown,
  CaretRight,
  Check,
  CheckCircle,
  Copy,
  DownloadSimple,
  Eye,
  FileText,
  FloppyDisk,
  Folder,
  FolderOpen,
  FolderSimple,
  GitBranch,
  MagnifyingGlass,
  PencilSimple,
  Sparkle,
  TerminalWindow,
  X,
} from '@phosphor-icons/react';
import {
  hubApi,
  type HubIndex,
  type HubProject,
  type ProjectSummaryBundle,
} from '@/lib/hubApi';
import { MarkdownView } from '@/components/MarkdownView';
import { SpaceSectionHeader, SpaceSwitcher } from '@/components/SpaceFilterBar';
import { classifyProjectSpace, matchesSpaceFilter, type SpaceFilter } from '@/lib/projectSpace';

interface Props {
  projects: HubProject[];
  initialProjectId?: string;
  selectedProjectId?: string;
  onSelectProject?: (projectId: string) => void;
  globalSearch?: string;
  autoRunToken?: number;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}

type OutputTab = 'summary' | 'handoff' | 'prompt' | 'memory' | 'prompts_lib';

export function ProjectSummaryWorkbench({
  projects,
  initialProjectId = '',
  selectedProjectId,
  onSelectProject,
  globalSearch = '',
  autoRunToken = 0,
  onMutated,
}: Props) {
  const [spaceFilter, setSpaceFilter] = useState<SpaceFilter>('active_all');
  const [search, setSearch] = useState('');
  const [collapseProjSec, setCollapseProjSec] = useState(false);
  const [collapseWorkSec, setCollapseWorkSec] = useState(false);
  const [internalProjId, setInternalProjId] = useState(selectedProjectId || initialProjectId || projects[0]?.id || '');

  const selectedProjId = selectedProjectId !== undefined ? selectedProjectId : internalProjId;
  const setSelectedProjId = (pid: string) => {
    setInternalProjId(pid);
    onSelectProject?.(pid);
  };

  // Memory toggles
  const [includeMemory, setIncludeMemory] = useState(true);
  const [memoryEnabled, setMemoryEnabled] = useState(true);
  const [togglingMem, setTogglingMem] = useState(false);

  const [generating, setGenerating] = useState(false);
  const [writing, setWriting] = useState(false);
  const [bundle, setBundle] = useState<ProjectSummaryBundle | null>(null);
  const [outputTab, setOutputTab] = useState<OutputTab>('summary');
  const [editorMode, setEditorMode] = useState<'preview' | 'edit'>('preview');
  const [expandedPrompts, setExpandedPrompts] = useState<Record<number, boolean>>({});

  const [draftSummary, setDraftSummary] = useState('');
  const [draftHandoff, setDraftHandoff] = useState('');
  const [draftPrompt, setDraftPrompt] = useState('');
  const [draftMemory, setDraftMemory] = useState('');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  useEffect(() => {
    if (initialProjectId) setSelectedProjId(initialProjectId);
  }, [initialProjectId]);

  useEffect(() => {
    if (!selectedProjId && projects.length > 0) setSelectedProjId(projects[0].id);
  }, [projects, selectedProjId]);

  const selectedProject = useMemo(
    () => projects.find((p) => p.id === selectedProjId) || null,
    [projects, selectedProjId]
  );

  useEffect(() => {
    if (!selectedProject) return;
    setMemoryEnabled(Boolean(selectedProject.memory_enabled ?? selectedProject.has_memory));
    setBanner(null);
    if (bundle && bundle.project.id !== selectedProject.id) {
      setBundle(null);
    }
  }, [selectedProject?.id, selectedProject?.memory_enabled]);

  const inactiveCount = useMemo(
    () => projects.filter((p) => classifyProjectSpace(p) === 'inactive').length,
    [projects]
  );

  const visibleProjects = useMemo(() => {
    const q = (search.trim() || globalSearch.trim()).toLowerCase();
    return projects.filter((p) => {
      if (!matchesSpaceFilter(classifyProjectSpace(p), spaceFilter)) return false;
      if (q && !`${p.display_name} ${p.folder_name} ${p.root_group} ${p.category}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [projects, spaceFilter, search, globalSearch]);

  const runSummarize = async (overrideProjId?: string, overrideIncludeMem?: boolean) => {
    const pid = overrideProjId || selectedProjId;
    if (!pid) return;
    const incMem = overrideIncludeMem !== undefined ? overrideIncludeMem : includeMemory;
    setGenerating(true);
    setBanner(null);
    try {
      const res = await hubApi.summarizeProject({
        project_id: pid,
        include_memory: incMem,
        enable_memory_bridge: incMem ? memoryEnabled : false,
        write_files: false,
      });
      setBundle(res);
      setDraftSummary(res.project_summary_md || '');
      setDraftHandoff(res.handoff_doc || '');
      setDraftPrompt(res.handoff_prompt || '');
      setDraftMemory(res.memory_md || '');
      setMemoryEnabled(Boolean(res.memory_enabled));
      setEditorMode('preview');
      onMutated(
        `已完成「${res.project.display_name || res.project.folder_name}」项目速览总结与交接包`
      );
    } catch (e: any) {
      onMutated(`项目全量总结失败: ${e?.message || e}`);
    } finally {
      setGenerating(false);
    }
  };

  useEffect(() => {
    if (autoRunToken > 0 && initialProjectId) {
      runSummarize(initialProjectId);
    }
  }, [autoRunToken, initialProjectId]);

  const runWriteFiles = async () => {
    if (!selectedProjId) return;
    setWriting(true);
    setBanner(null);
    try {
      const res = await hubApi.summarizeProject({
        project_id: selectedProjId,
        include_memory: includeMemory,
        enable_memory_bridge: includeMemory ? memoryEnabled : false,
        write_files: true,
        project_summary_md: draftSummary || undefined,
        handoff_doc: draftHandoff || undefined,
        handoff_prompt: draftPrompt || undefined,
        memory_md: includeMemory ? draftMemory || undefined : undefined,
      });
      setBundle(res);
      setDraftSummary(res.project_summary_md || draftSummary);
      setDraftHandoff(res.handoff_doc || draftHandoff);
      setDraftPrompt(res.handoff_prompt || draftPrompt);
      if (includeMemory) {
        setDraftMemory(res.memory_md || draftMemory);
        setMemoryEnabled(Boolean(res.memory_enabled));
      }
      const filesDesc = includeMemory
        ? memoryEnabled
          ? 'PROJECT_SUMMARY.md + HANDOFF.md + HANDOFF_PROMPT.md + MEMORY.md（已开启多端自动注入）'
          : 'PROJECT_SUMMARY.md + HANDOFF.md + HANDOFF_PROMPT.md + MEMORY.md（记忆注入已关闭）'
        : 'PROJECT_SUMMARY.md + HANDOFF.md + HANDOFF_PROMPT.md（已关闭记忆文件生成）';
      setBanner(`已写入项目 .harness/ 目录：${filesDesc}`);
      onMutated(`已写入全项目总结与交接包：${filesDesc}`, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`写入项目文件失败: ${e?.message || e}`);
    } finally {
      setWriting(false);
    }
  };

  const handleToggleMemoryEnabled = async () => {
    if (!selectedProjId || togglingMem) return;
    const next = !memoryEnabled;
    setTogglingMem(true);
    try {
      const res = await hubApi.toggleProjectMemory(selectedProjId, next);
      setMemoryEnabled(res.memory_enabled);
      setBanner(
        res.memory_enabled
          ? '已开启项目共享记忆：AGENTS.md 与 GEMINI.md 已自动接入 .harness/MEMORY.md'
          : '已关闭项目共享记忆：已从 AGENTS.md / GEMINI.md 移除自动注入块（原 MEMORY.md 内容无损保留）'
      );
      onMutated(
        res.memory_enabled ? '已开启项目记忆文件自动注入' : '已关闭项目记忆文件自动注入（可随时重新开启）',
        res.op_id,
        res.index
      );
    } catch (e: any) {
      onMutated(`切换记忆状态失败: ${e?.message || e}`);
    } finally {
      setTogglingMem(false);
    }
  };

  const copyText = async (key: string, text: string, label: string) => {
    if (!text.trim()) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      onMutated(`已复制${label}`);
      setTimeout(() => setCopiedKey((c) => (c === key ? null : c)), 1600);
    } catch {
      onMutated('复制失败');
    }
  };

  const downloadActive = () => {
    if (!selectedProject) return;
    const fnameMap: Record<OutputTab, { name: string; content: string }> = {
      summary: { name: 'PROJECT_SUMMARY.md', content: draftSummary },
      handoff: { name: 'HANDOFF.md', content: draftHandoff },
      prompt: { name: 'HANDOFF_PROMPT.md', content: draftPrompt },
      memory: { name: 'MEMORY.md', content: draftMemory },
      prompts_lib: {
        name: 'USEFUL_PROMPTS.md',
        content: (bundle?.useful_prompts || [])
          .map((p, i) => `## ${i + 1}. [${p.category}] ${p.title || ''}\n\n${p.full_prompt || p.prompt}`)
          .join('\n\n---\n\n'),
      },
    };
    const item = fnameMap[outputTab];
    if (!item.content.trim()) return;
    const blob = new Blob([item.content], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${selectedProject.folder_name}_${item.name}`;
    a.click();
    URL.revokeObjectURL(url);
    onMutated(`已下载 ${item.name}`);
  };

  const renderProjBtn = (p: HubProject) => {
    const active = p.id === selectedProjId;
    const memOn = Boolean(p.memory_enabled ?? p.has_memory);
    return (
      <button
        key={p.id}
        onClick={() => setSelectedProjId(p.id)}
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
              {p.display_name || p.folder_name}
            </div>
            <div className={`text-[10px] font-mono truncate ${active ? 'opacity-75' : 'text-[var(--ink-muted)]'}`}>
              {p.conversation_count || 0} 条会话 · {p.root_group}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          {p.has_memory && (
            <span
              className={`text-[9.5px] font-mono px-1.5 py-0.5 rounded ${
                active
                  ? 'bg-white/20 text-current'
                  : memOn
                    ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-400'
                    : 'bg-slate-500/12 text-slate-500 line-through'
              }`}
              title={memOn ? '共享记忆已开启' : '共享记忆已关闭'}
            >
              MEM
            </span>
          )}
        </div>
      </button>
    );
  };

  const currentDocContent =
    outputTab === 'summary'
      ? draftSummary
      : outputTab === 'handoff'
        ? draftHandoff
        : outputTab === 'prompt'
          ? draftPrompt
          : draftMemory;

  const brief = bundle?.project_brief;

  return (
    <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
      {/* Left: Project Selector */}
      <aside className="xl:col-span-4 surface-card rounded-2xl overflow-hidden flex flex-col xl:sticky xl:top-[84px] xl:max-h-[calc(100dvh-160px)]">
        <div className="p-3 border-b border-[var(--border-subtle)] space-y-2 shrink-0">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold">选择要汇总的项目（{visibleProjects.length}）</span>
          </div>
          <div className="relative">
            <MagnifyingGlass size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="快速筛选项目名或目录…"
              className="w-full h-8 pl-8 pr-7 rounded-xl text-xs bg-[var(--bg-subtle)]/80 border border-transparent focus:border-[var(--border-strong)] outline-none"
            />
            {search && (
              <button
                onClick={() => setSearch('')}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
              >
                <X size={12} />
              </button>
            )}
          </div>
          <SpaceSwitcher value={spaceFilter} onChange={setSpaceFilter} inactiveCount={inactiveCount} />
        </div>

        <div className="p-2 overflow-y-auto flex-1 space-y-2 max-h-[340px] xl:max-h-none">
          {visibleProjects.length === 0 ? (
            <div className="py-10 text-center text-xs text-[var(--ink-muted)]">当前空间没有匹配项目</div>
          ) : spaceFilter === 'active_all' ? (
            (() => {
              const projs = visibleProjects.filter((p) => classifyProjectSpace(p) === 'project');
              const works = visibleProjects.filter((p) => classifyProjectSpace(p) === 'working');
              return (
                <>
                  {projs.length > 0 && (
                    <div className="space-y-1">
                      <SpaceSectionHeader
                        bucket="project"
                        count={projs.length}
                        collapsed={collapseProjSec}
                        onToggle={() => setCollapseProjSec((v) => !v)}
                      />
                      {!collapseProjSec && <div className="space-y-0.5">{projs.map(renderProjBtn)}</div>}
                    </div>
                  )}
                  {works.length > 0 && (
                    <div className="space-y-1">
                      <SpaceSectionHeader
                        bucket="working"
                        count={works.length}
                        collapsed={collapseWorkSec}
                        onToggle={() => setCollapseWorkSec((v) => !v)}
                      />
                      {!collapseWorkSec && <div className="space-y-0.5">{works.map(renderProjBtn)}</div>}
                    </div>
                  )}
                </>
              );
            })()
          ) : (
            <div className="space-y-0.5">{visibleProjects.map(renderProjBtn)}</div>
          )}
        </div>
      </aside>

      {/* Right: Summary Controls & Crisp Human Summary + AI Handoff Outputs */}
      <div className="xl:col-span-8 space-y-4">
        {/* Control Card */}
        <div className="surface-card rounded-2xl p-5 space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-sm font-bold truncate">
                  {selectedProject?.display_name || selectedProject?.folder_name || '请选择项目'}
                </h3>
                {selectedProject && (
                  <span className="text-[10.5px] font-mono px-2 py-0.5 rounded-md bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
                    {selectedProject.conversation_count || 0} 条历史对话
                  </span>
                )}
              </div>
              {selectedProject && (
                <div className="text-[11px] font-mono text-[var(--ink-muted)] truncate mt-0.5">
                  {selectedProject.path}
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                disabled={!selectedProject || generating}
                onClick={() => runSummarize()}
                className="btn-primary h-9 px-4 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm disabled:opacity-50"
              >
                <Sparkle size={14} weight="fill" />
                <span>{generating ? '正在精炼总结…' : '一键总结项目全部对话'}</span>
              </button>
              <button
                disabled={!selectedProject || !bundle || writing}
                onClick={runWriteFiles}
                className="btn-secondary h-9 px-3.5 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-45"
                title="一键将项目总结、交接文档、交接提示词（及已开启的记忆文件）写入项目 .harness/ 目录"
              >
                <FloppyDisk size={14} weight="duotone" />
                <span>{writing ? '写入中…' : '一键写入项目目录'}</span>
              </button>
            </div>
          </div>

          {/* Memory File Switches Row */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 pt-2 border-t border-[var(--border-subtle)]">
            <div className="rounded-xl px-3.5 py-2.5 bg-[var(--bg-subtle)]/55 border border-[var(--border-subtle)]/80 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-xs font-semibold text-[var(--ink-primary)] flex items-center gap-1.5">
                  <Brain size={14} weight="duotone" className="text-indigo-500 shrink-0" />
                  <span>生成并更新记忆文件（MEMORY.md）</span>
                </div>
                <div className="text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                  {includeMemory ? '开启：同步产出 .harness/MEMORY.md' : '关闭：仅产出项目总结与交接文档/提示词'}
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  const next = !includeMemory;
                  setIncludeMemory(next);
                  if (bundle) runSummarize(selectedProjId, next);
                }}
                className={`relative w-10 h-5.5 rounded-full transition-colors shrink-0 ${
                  includeMemory ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-700'
                }`}
              >
                <span
                  className={`block w-4 h-4 rounded-full bg-white shadow-sm transform transition-transform ${
                    includeMemory ? 'translate-x-5' : 'translate-x-1'
                  }`}
                />
              </button>
            </div>

            <div className="rounded-xl px-3.5 py-2.5 bg-[var(--bg-subtle)]/55 border border-[var(--border-subtle)]/80 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-xs font-semibold text-[var(--ink-primary)] flex items-center gap-1.5">
                  <span className={`w-2 h-2 rounded-full shrink-0 ${memoryEnabled ? 'bg-emerald-500' : 'bg-slate-400'}`} />
                  <span>记忆文件生效开关（{memoryEnabled ? '已打开' : '已关闭'}）</span>
                </div>
                <div className="text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                  {memoryEnabled ? '通过 AGENTS.md / GEMINI.md 自动读取记忆' : '已暂停自动注入，原内容无损保留'}
                </div>
              </div>
              <button
                type="button"
                disabled={!selectedProject || togglingMem}
                onClick={handleToggleMemoryEnabled}
                className={`relative w-10 h-5.5 rounded-full transition-colors shrink-0 disabled:opacity-50 ${
                  memoryEnabled ? 'bg-emerald-500' : 'bg-slate-300 dark:bg-slate-700'
                }`}
              >
                <span
                  className={`block w-4 h-4 rounded-full bg-white shadow-sm transform transition-transform ${
                    memoryEnabled ? 'translate-x-5' : 'translate-x-1'
                  }`}
                />
              </button>
            </div>
          </div>

          {banner && (
            <div className="rounded-xl px-3.5 py-2.5 text-xs bg-emerald-500/8 border border-emerald-500/30 text-emerald-800 dark:text-emerald-200 flex items-center gap-2">
              <CheckCircle size={15} weight="fill" className="text-emerald-500 shrink-0" />
              <span>{banner}</span>
            </div>
          )}
        </div>

        {/* Summary Output Panel */}
        <div className="surface-card rounded-2xl overflow-hidden">
          <div className="px-4 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px] flex-wrap">
              {[
                { id: 'summary', label: '项目总结（给人看）', icon: Sparkle },
                { id: 'handoff', label: '交接文档', icon: FileText },
                { id: 'prompt', label: '交接提示词', icon: TerminalWindow },
                { id: 'memory', label: `记忆文件 (${includeMemory ? '开' : '关'})`, icon: Brain },
                { id: 'prompts_lib', label: `好提示词 (${bundle?.useful_prompts.length || 0})`, icon: Sparkle },
              ].map((t) => {
                const Icon = t.icon;
                const active = outputTab === t.id;
                return (
                  <button
                    key={t.id}
                    onClick={() => setOutputTab(t.id as OutputTab)}
                    className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
                      active
                        ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                        : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
                    }`}
                  >
                    <Icon size={12} weight={active ? 'fill' : 'duotone'} />
                    <span>{t.label}</span>
                  </button>
                );
              })}
            </div>

            {bundle && (
              <div className="flex items-center gap-1.5">
                {outputTab !== 'prompts_lib' && (outputTab !== 'memory' || includeMemory) && (
                  <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px]">
                    <button
                      onClick={() => setEditorMode('preview')}
                      className={`px-2 py-0.5 rounded-md inline-flex items-center gap-1 transition ${
                        editorMode === 'preview'
                          ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                          : 'text-[var(--ink-muted)]'
                      }`}
                    >
                      <Eye size={11} /> 速览
                    </button>
                    <button
                      onClick={() => setEditorMode('edit')}
                      className={`px-2 py-0.5 rounded-md inline-flex items-center gap-1 transition ${
                        editorMode === 'edit'
                          ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                          : 'text-[var(--ink-muted)]'
                      }`}
                    >
                      <PencilSimple size={11} /> 编辑
                    </button>
                  </div>
                )}

                <button
                  onClick={downloadActive}
                  className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-medium inline-flex items-center gap-1"
                >
                  <DownloadSimple size={12} /> 下载
                </button>

                {outputTab !== 'prompts_lib' && (outputTab !== 'memory' || includeMemory) && (
                  <button
                    onClick={() =>
                      copyText(
                        outputTab,
                        currentDocContent,
                        outputTab === 'summary'
                          ? '项目总结'
                          : outputTab === 'prompt'
                            ? '交接提示词（可直接粘贴到新会话）'
                            : outputTab === 'memory'
                              ? '记忆文件'
                              : '交接文档'
                      )
                    }
                    className="btn-primary h-7 px-2.5 rounded-lg text-[11px] font-semibold inline-flex items-center gap-1"
                  >
                    {copiedKey === outputTab ? <Check size={12} /> : <Copy size={12} />}
                    <span>{copiedKey === outputTab ? '已复制' : outputTab === 'prompt' ? '复制给新会话' : '复制'}</span>
                  </button>
                )}
              </div>
            )}
          </div>

          {generating ? (
            <div className="p-8 space-y-3">
              <div className="h-14 rounded-xl bg-[var(--bg-subtle)]/75 animate-pulse" />
              <div className="grid grid-cols-2 gap-3">
                <div className="h-28 rounded-xl bg-[var(--bg-subtle)]/55 animate-pulse" />
                <div className="h-28 rounded-xl bg-[var(--bg-subtle)]/55 animate-pulse" />
              </div>
            </div>
          ) : !bundle ? (
            <div className="px-6 py-14 text-center space-y-2.5">
              <div className="text-xs font-semibold text-[var(--ink-primary)]">
                一键生成「给人看的 30 秒项目总结」+「给 AI 用的交接三件套」
              </div>
              <p className="text-[11.5px] text-[var(--ink-muted)] max-w-lg mx-auto leading-relaxed">
                自动汇总项目全部历史会话、README 与近期 Git 提交：首屏直接输出
                <strong className="text-[var(--ink-secondary)]"> 极简项目总结（一句话定位 / 核心功能 / 演进里程碑 / 目录结构）</strong>，
                同时同步准备好 <strong className="text-[var(--ink-secondary)]">交接文档</strong>、
                <strong className="text-[var(--ink-secondary)]">即贴即用交接提示词</strong> 与
                <strong className="text-[var(--ink-secondary)]">可开关记忆文件</strong>。
              </p>
            </div>
          ) : (
            <div>
              {outputTab === 'summary' && editorMode === 'preview' && brief ? (
                /* ====================================================== */
                /* TAB 1: CRISP 1-SCREEN HUMAN PROJECT SUMMARY (30s READ) */
                /* ====================================================== */
                <div className="p-5 space-y-4">
                  {/* Hero One-Liner + Tech Stack */}
                  <div className="rounded-2xl p-4 bg-gradient-to-br from-sky-500/[0.08] via-indigo-500/[0.04] to-transparent border border-sky-500/20 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] font-bold text-sky-700 dark:text-sky-300 inline-flex items-center gap-1.5">
                        <Sparkle size={13} weight="fill" /> 一句话看懂这个项目
                      </span>
                      <div className="flex flex-wrap items-center gap-1">
                        {brief.tech_stack.map((tk) => (
                          <span
                            key={tk}
                            className="text-[10px] font-mono font-semibold px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--ink-secondary)]"
                          >
                            {tk}
                          </span>
                        ))}
                      </div>
                    </div>
                    <p className="text-[13.5px] font-medium text-[var(--ink-primary)] leading-relaxed">
                      {brief.one_liner}
                    </p>
                    <div className="text-[11px] text-[var(--ink-muted)] flex items-center gap-1.5 pt-0.5">
                      <GitBranch size={12} className="shrink-0" />
                      <span>{brief.status_note}</span>
                    </div>
                  </div>

                  {/* Core Features + Milestones/Directory 2-col */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
                    <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-2.5">
                      <div className="text-xs font-bold text-[var(--ink-primary)] flex items-center gap-1.5">
                        <CheckCircle size={14} weight="duotone" className="text-emerald-600 dark:text-emerald-400" />
                        <span>核心功能与已落地成果</span>
                      </div>
                      <div className="space-y-2">
                        {brief.core_features.length === 0 ? (
                          <div className="text-xs text-[var(--ink-muted)]">暂无已提炼的核心功能模块</div>
                        ) : (
                          brief.core_features.map((cf, i) => (
                            <div key={i} className="rounded-lg px-3 py-2 bg-[var(--bg-subtle)]/55 space-y-0.5">
                              <div className="text-xs font-semibold text-[var(--ink-primary)]">
                                {i + 1}. {cf.title}
                              </div>
                              <div className="text-[11.5px] text-[var(--ink-secondary)] leading-snug">{cf.desc}</div>
                            </div>
                          ))
                        )}
                      </div>
                    </section>

                    <div className="space-y-3.5">
                      {/* Milestones */}
                      <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-2">
                        <div className="text-xs font-bold text-[var(--ink-primary)]">关键演进里程碑</div>
                        <ul className="space-y-1.5">
                          {brief.milestones.length === 0 ? (
                            <li className="text-xs text-[var(--ink-muted)]">暂无里程碑记录</li>
                          ) : (
                            brief.milestones.map((ms, i) => (
                              <li key={i} className="text-[11.5px] text-[var(--ink-secondary)] flex items-start gap-2 leading-snug">
                                <span className="text-sky-500 font-bold shrink-0">•</span>
                                <span>{ms}</span>
                              </li>
                            ))
                          )}
                        </ul>
                      </section>

                      {/* Directory Map */}
                      {brief.directory_map.length > 0 && (
                        <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-2">
                          <div className="text-xs font-bold text-[var(--ink-primary)] flex items-center gap-1.5">
                            <FolderSimple size={14} weight="duotone" className="text-amber-500" />
                            <span>核心目录一览</span>
                          </div>
                          <div className="space-y-1">
                            {brief.directory_map.map((dm) => (
                              <div key={dm.name} className="flex items-center justify-between gap-2 text-[11.5px]">
                                <span className="font-mono text-[11px] font-semibold text-[var(--ink-primary)] truncate">
                                  {dm.name}
                                </span>
                                <span className="text-[11px] text-[var(--ink-muted)] truncate">{dm.role}</span>
                              </div>
                            ))}
                          </div>
                        </section>
                      )}
                    </div>
                  </div>
                </div>
              ) : outputTab === 'memory' && !includeMemory ? (
                <div className="px-6 py-14 text-center space-y-3">
                  <div className="text-xs font-semibold text-[var(--ink-secondary)]">已关闭记忆文件生成</div>
                  <p className="text-[11.5px] text-[var(--ink-muted)] max-w-md mx-auto">
                    当前仅产出项目总结、交接文档与交接提示词，不会改动项目的 `.harness/MEMORY.md`。
                  </p>
                  <button
                    onClick={() => {
                      setIncludeMemory(true);
                      runSummarize(selectedProjId, true);
                    }}
                    className="btn-secondary h-8 px-3.5 rounded-xl text-xs font-medium inline-flex items-center gap-1.5"
                  >
                    <Brain size={14} weight="duotone" /> 开启并生成记忆文件
                  </button>
                </div>
              ) : outputTab === 'prompts_lib' ? (
                <div className="p-4 divide-y divide-[var(--border-subtle)]/60 max-h-[480px] overflow-y-auto">
                  {bundle.useful_prompts.length === 0 ? (
                    <div className="py-8 text-center text-xs text-[var(--ink-muted)]">暂无精选提示词</div>
                  ) : (
                    bundle.useful_prompts.map((p, idx) => {
                      const open = Boolean(expandedPrompts[idx]);
                      const ck = `proj-p-${idx}`;
                      return (
                        <div key={ck} className="py-2.5 first:pt-1">
                          <div className="flex items-center justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => setExpandedPrompts((prev) => ({ ...prev, [idx]: !prev[idx] }))}
                              className="flex items-center gap-2 min-w-0 flex-1 text-left group"
                            >
                              <span className="text-[var(--ink-muted)] shrink-0">
                                {open ? <CaretDown size={11} weight="bold" /> : <CaretRight size={11} weight="bold" />}
                              </span>
                              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 shrink-0">
                                {p.category}
                              </span>
                              <span className="text-xs font-medium text-[var(--ink-primary)] group-hover:text-[var(--accent)] truncate">
                                {p.title || p.prompt.slice(0, 32)}
                              </span>
                            </button>
                            <button
                              onClick={() => copyText(ck, p.full_prompt || p.prompt, '该条提示词')}
                              className="h-6 px-2 rounded-md text-[10.5px] font-medium bg-[var(--bg-subtle)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] inline-flex items-center gap-1 shrink-0"
                            >
                              {copiedKey === ck ? <Check size={11} className="text-emerald-500" /> : <Copy size={11} />}
                              <span>{copiedKey === ck ? '已复制' : '复制'}</span>
                            </button>
                          </div>
                          {open && (
                            <pre className="mt-2 ml-5 p-2.5 rounded-lg bg-[var(--bg-subtle)]/65 text-[11.5px] text-[var(--ink-secondary)] whitespace-pre-wrap break-words font-sans leading-relaxed">
                              {p.prompt}
                            </pre>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              ) : editorMode === 'preview' ? (
                <div className="p-5 max-h-[480px] overflow-y-auto">
                  {outputTab === 'prompt' && (
                    <div className="mb-3 px-3 py-2 rounded-xl bg-sky-500/[0.08] border border-sky-500/25 text-[11.5px] text-sky-800 dark:text-sky-200">
                      精简高密度的「即贴即用交接提示词」，点击右上角「复制给新会话」粘进任意一端即可秒接手。
                    </div>
                  )}
                  <MarkdownView content={currentDocContent || '（内容为空）'} compact />
                </div>
              ) : (
                <textarea
                  rows={16}
                  value={currentDocContent}
                  onChange={(e) => {
                    if (outputTab === 'summary') setDraftSummary(e.target.value);
                    else if (outputTab === 'handoff') setDraftHandoff(e.target.value);
                    else if (outputTab === 'prompt') setDraftPrompt(e.target.value);
                    else setDraftMemory(e.target.value);
                  }}
                  className="w-full p-4 font-mono text-[12px] leading-relaxed bg-[var(--bg-canvas)] text-[var(--ink-primary)] outline-none resize-y"
                />
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
