import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  ArrowsLeftRight,
  Brain,
  CaretDown,
  CaretRight,
  Check,
  CheckCircle,
  ClipboardText,
  CloudArrowUp,
  Columns,
  Copy,
  Eye,
  FileText,
  FloppyDisk,
  Folder,
  FolderOpen,
  MagnifyingGlass,
  PencilSimple,
  PushPin,
  Sparkle,
  Stack,
  Tray,
  WarningCircle,
  X,
} from '@phosphor-icons/react';
import {
  fmtRelTime,
  hubApi,
  normalizeHubHarness,
  type HubConversation,
  type HubIndex,
  type HubProject,
  type SessionReportResult,
} from '@/lib/hubApi';
import { HARNESS_META } from '@/lib/format';
import { MarkdownView } from '@/components/MarkdownView';
import { SessionReportPanel } from '@/components/SessionReportPanel';
import { ProjectSummaryWorkbench } from '@/views/sync/ProjectSummaryWorkbench';
import { CloudServerSyncPanel } from '@/views/sync/CloudServerSyncPanel';
import { SpaceSectionHeader, SpaceSwitcher } from '@/components/SpaceFilterBar';
import { classifyProjectSpace, matchesSpaceFilter, type SpaceBucket, type SpaceFilter } from '@/lib/projectSpace';
import type { HarnessId } from '@shared/types';

type TargetHarness = 'codex' | 'deepseek' | 'antigravity' | 't3code';

const TARGET_CARDS: Array<{
  id: TargetHarness;
  uiKey: HarnessId;
  title: string;
  shortTag: string;
  desc: string;
}> = [
  {
    id: 'codex',
    uiKey: 'codex',
    title: 'Codex',
    shortTag: 'SQLite + sessions',
    desc: '全量原生写入 state_5.sqlite + sessions（含思考与工具轨迹，点开直接续聊）',
  },
  {
    id: 'deepseek',
    uiKey: 'deepseek',
    title: 'DeepSeek',
    shortTag: '.zstd + workspace',
    desc: '全量原生写入 ~/.dsh .zstd + projcache + workspace（含思考与轨迹，点开直接续聊）',
  },
  {
    id: 'antigravity',
    uiKey: 'antigravity',
    title: 'Antigravity',
    shortTag: 'Antigravity 会话库',
    desc: '全量原生写入 Antigravity 会话库 & Projects（含全部历史轮次与思考，重启后可见）',
  },
  {
    id: 't3code',
    uiKey: 't3code',
    title: 'T3 Code',
    shortTag: 'statev2.sqlite',
    desc: '全量原生写入 ~/.t3 statev2.sqlite 事件流与投影表（自动关联项目工作区，重启直接可见）',
  },
];

type HandoffMode = 'distill' | 'full';

function buildMemoryTemplate(p: HubProject) {
  return `# ${p.display_name || p.folder_name} · 项目共享记忆

- **目录**：\`${p.folder_name}\`
- **路径**：\`${p.path}\`
- **分类**：${p.category || '未分类'}

## 核心架构与约定
- 

## 当前进展与关键决策
- 

## 下一步计划
- 
`;
}

export function SyncMemoryView({
  hubIndex,
  harnessFilter = 'all',
  globalSearch = '',
  initialConvUid = '',
  initialProjectId = '',
  activeNodeName = '本机',
  canSyncAgCodex = true,
  onMutated,
}: {
  hubIndex: HubIndex | null;
  harnessFilter?: HarnessId | 'all';
  globalSearch?: string;
  initialConvUid?: string;
  initialProjectId?: string;
  activeNodeName?: string;
  canSyncAgCodex?: boolean;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}) {
  const convs = useMemo(
    () => (hubIndex?.conversations || []).filter((c) => (c.status || 'active') !== 'quarantined'),
    [hubIndex]
  );
  const projects = useMemo(
    () => (hubIndex?.projects || []).filter((p) => p.exists && p.status !== 'quarantined'),
    [hubIndex]
  );

  const visibleTargetCards = TARGET_CARDS;

  // Top-level mode switch: Cloud Server Sync (default #1) vs Conversation Sync/Report vs Project Full Summary vs Shared Memory
  const [subTab, setSubTab] = useState<'cloud' | 'sync' | 'project_summary' | 'memory'>(
    initialConvUid ? 'sync' : initialProjectId ? 'memory' : 'cloud'
  );
  // Shared active project across all 3 tabs so switching tabs preserves project context
  const [activeProjId, setActiveProjId] = useState(initialProjectId || projects[0]?.id || '');
  const [summaryAutoRunToken, setSummaryAutoRunToken] = useState(0);

  // --- Tab 1: Cross-Harness Sync, Session Report & Handoff ---
  const [convSpaceFilter, setConvSpaceFilter] = useState<SpaceFilter>('active_all');
  const [convSearch, setConvSearch] = useState('');
  const [collapsedProjIds, setCollapsedProjIds] = useState<Record<string, boolean>>({});
  const [expandedProjLimits, setExpandedProjLimits] = useState<Record<string, boolean>>({});
  const [selectedUid, setSelectedUid] = useState(initialConvUid || convs[0]?.uid || '');
  const [targetHarness, setTargetHarness] = useState<TargetHarness>('codex');
  const [handoffMode, setHandoffMode] = useState<HandoffMode>('distill');
  const [handoffMd, setHandoffMd] = useState('');
  const [handoffView, setHandoffView] = useState<'preview' | 'edit'>('preview');
  const [syncing, setSyncing] = useState(false);
  const [syncingAgCodex, setSyncingAgCodex] = useState(false);
  const [agCodexBanner, setAgCodexBanner] = useState<{
    kind: 'ok' | 'warn' | 'err';
    title: string;
    detail: string;
    note?: string;
  } | null>(null);
  const [generating, setGenerating] = useState(false);
  const [syncBanner, setSyncBanner] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [copiedHandoff, setCopiedHandoff] = useState(false);
  const [convPanelTab, setConvPanelTab] = useState<'sync' | 'report' | 'handoff'>('sync');
  const [sessionReport, setSessionReport] = useState<SessionReportResult | null>(null);
  const [loadingReport, setLoadingReport] = useState(false);
  const [writingReport, setWritingReport] = useState(false);

  // --- Tab 3: Project Shared Memory (MEMORY.md) ---
  const [memSpaceFilter, setMemSpaceFilter] = useState<SpaceFilter>('active_all');
  const [collapseMemProjSec, setCollapseMemProjSec] = useState(false);
  const [collapseMemWorkSec, setCollapseMemWorkSec] = useState(false);
  const [projSearch, setProjSearch] = useState('');
  const [onlyWithMemory, setOnlyWithMemory] = useState(false);
  const [memContent, setMemContent] = useState('');
  const [savedMemContent, setSavedMemContent] = useState('');
  const [memExists, setMemExists] = useState(false);
  const [memEnabled, setMemEnabled] = useState(true);
  const [togglingMem, setTogglingMem] = useState(false);
  const [handoffExists, setHandoffExists] = useState(false);
  const [projHandoffContent, setProjHandoffContent] = useState('');
  const [handoffPromptExists, setHandoffPromptExists] = useState(false);
  const [projHandoffPromptContent, setProjHandoffPromptContent] = useState('');
  const [memDocKind, setMemDocKind] = useState<'memory' | 'handoff' | 'prompt'>('memory');
  const [memEditorMode, setMemEditorMode] = useState<'split' | 'edit' | 'preview'>('split');
  const [loadingMem, setLoadingMem] = useState(false);
  const [savingMem, setSavingMem] = useState(false);

  const memProjId = activeProjId;
  const setMemProjId = setActiveProjId;

  // Sync deep-link props
  useEffect(() => {
    if (initialConvUid) {
      setSelectedUid(initialConvUid);
      setSubTab('sync');
    }
  }, [initialConvUid]);

  useEffect(() => {
    if (initialProjectId) {
      setActiveProjId(initialProjectId);
      if (!initialConvUid) setSubTab('memory');
    }
  }, [initialProjectId, initialConvUid]);

  useEffect(() => {
    if (!activeProjId && projects.length > 0) setActiveProjId(projects[0].id);
  }, [projects, activeProjId]);

  const projectLookup = useMemo(() => {
    const m = new Map<string, HubProject>();
    for (const p of hubIndex?.projects || []) m.set(p.id, p);
    return m;
  }, [hubIndex]);

  const inactiveProjectsCount = useMemo(
    () => projects.filter((p) => classifyProjectSpace(p) === 'inactive').length,
    [projects]
  );

  const visibleConvs = useMemo(() => {
    const q = (convSearch.trim() || globalSearch.trim()).toLowerCase();
    return convs.filter((c) => {
      const p = c.project_id ? projectLookup.get(c.project_id) : undefined;
      const space = classifyProjectSpace(p);
      if (!matchesSpaceFilter(space, convSpaceFilter)) return false;
      if (convSpaceFilter !== 'inactive' && (c.status || 'active') === 'archived') return false;
      if (harnessFilter !== 'all' && normalizeHubHarness(c.harness) !== harnessFilter) return false;
      if (q && !`${c.title} ${c.project_label} ${c.harness_label} ${c.workspace_path}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [convs, projectLookup, convSpaceFilter, convSearch, globalSearch, harnessFilter]);

  // Keep selected conversation valid whenever global harnessFilter / spaceFilter / search narrows the list
  useEffect(() => {
    if (visibleConvs.length === 0) {
      if (selectedUid) setSelectedUid('');
      return;
    }
    if (!visibleConvs.some((c) => c.uid === selectedUid)) {
      setSelectedUid(visibleConvs[0].uid);
    }
  }, [visibleConvs, selectedUid]);

  const selectedConv = useMemo(
    () => visibleConvs.find((c) => c.uid === selectedUid) || convs.find((c) => c.uid === selectedUid) || null,
    [visibleConvs, convs, selectedUid]
  );

  // Carry selected conversation's project into Tab 2 & Tab 3 automatically
  useEffect(() => {
    if (selectedConv?.project_id) {
      setActiveProjId(selectedConv.project_id);
    }
  }, [selectedConv?.project_id]);

  // Smartly pick a different target harness when selecting a source conversation
  useEffect(() => {
    if (!selectedConv) return;
    if (selectedConv.harness === targetHarness) {
      const next: TargetHarness =
        selectedConv.harness === 'codex'
          ? 'antigravity'
          : 'codex';
      setTargetHarness(next);
    }
    setSyncBanner(null);
    setSessionReport(null);
    setHandoffMd('');
  }, [selectedConv?.uid]);

  const groupedSourceProjects = useMemo(() => {
    type SyncGroup = {
      id: string;
      label: string;
      folderName: string;
      space: SpaceBucket;
      pinned: boolean;
      latestTs: number;
      isUnassigned?: boolean;
      conversations: HubConversation[];
    };
    const map = new Map<string, SyncGroup>();
    const unassigned: HubConversation[] = [];

    for (const c of visibleConvs) {
      const pid = c.project_id || '';
      if (!pid) {
        unassigned.push(c);
        continue;
      }
      let g = map.get(pid);
      if (!g) {
        const p = projectLookup.get(pid);
        g = {
          id: pid,
          label: p ? p.display_name || p.folder_name : c.project_label || pid,
          folderName: p?.folder_name || '',
          space: classifyProjectSpace(p),
          pinned: Boolean(p?.pinned),
          latestTs: c.updated_ts || 0,
          conversations: [],
        };
        map.set(pid, g);
      }
      g.conversations.push(c);
      if ((c.updated_ts || 0) > g.latestTs) g.latestTs = c.updated_ts || 0;
    }

    const list = Array.from(map.values());
    for (const g of list) {
      g.conversations.sort((a, b) => (b.updated_ts || 0) - (a.updated_ts || 0));
    }
    list.sort((a, b) => (a.pinned !== b.pinned ? (a.pinned ? -1 : 1) : b.latestTs - a.latestTs));

    if (unassigned.length > 0) {
      unassigned.sort((a, b) => (b.updated_ts || 0) - (a.updated_ts || 0));
      list.push({
        id: '__unassigned__',
        label: '独立对话 / 未关联项目',
        folderName: '',
        space: 'working',
        pinned: false,
        latestTs: unassigned[0]?.updated_ts || 0,
        isUnassigned: true,
        conversations: unassigned,
      });
    }
    return list;
  }, [visibleConvs, projectLookup]);

  const allSourceCollapsed =
    groupedSourceProjects.length > 0 && groupedSourceProjects.every((g) => Boolean(collapsedProjIds[g.id]));

  const toggleAllSourceGroups = () => {
    if (allSourceCollapsed) {
      setCollapsedProjIds({});
    } else {
      const next: Record<string, boolean> = {};
      for (const g of groupedSourceProjects) next[g.id] = true;
      setCollapsedProjIds(next);
    }
  };

  const runSyncWholeProject = async (projectId: string, projectLabel: string) => {
    setSyncing(true);
    setSyncBanner(null);
    try {
      const res = await hubApi.nativeSync({ project_id: projectId, target_harness: targetHarness });
      const msg = `整项目同步完成：「${projectLabel}」已写入 ${res.synced_count ?? 0} 条会话到 ${dstMeta.name}`;
      setSyncBanner({ kind: 'ok', text: msg });
      onMutated(msg, res.op_id, res.index);
    } catch (e: any) {
      setSyncBanner({ kind: 'err', text: `整项目同步失败：${e?.message || e}` });
    } finally {
      setSyncing(false);
    }
  };

  const selectedMemProject = useMemo(
    () => projects.find((p) => p.id === memProjId) || null,
    [projects, memProjId]
  );

  const visibleProjects = useMemo(() => {
    const q = (projSearch.trim() || globalSearch.trim()).toLowerCase();
    return projects.filter((p) => {
      if (!matchesSpaceFilter(classifyProjectSpace(p), memSpaceFilter)) return false;
      if (onlyWithMemory && !p.has_memory && !p.has_handoff) return false;
      if (q && !`${p.display_name} ${p.folder_name} ${p.root_group} ${p.category}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [projects, memSpaceFilter, projSearch, globalSearch, onlyWithMemory]);

  const memProjectCount = useMemo(() => projects.filter((p) => p.has_memory).length, [projects]);

  // Auto-load MEMORY.md & HANDOFF.md whenever selected project changes!
  const fetchProjectMemory = useCallback(async (pid: string) => {
    if (!pid) return;
    setLoadingMem(true);
    setMemDocKind('memory');
    try {
      const d = await hubApi.getProjectMemory(pid);
      const initial = d.memory_exists ? d.memory_content : buildMemoryTemplate(d.project);
      setMemExists(Boolean(d.memory_exists));
      setMemEnabled(Boolean(d.memory_enabled));
      setMemContent(initial);
      setSavedMemContent(d.memory_exists ? d.memory_content : '');
      setHandoffExists(Boolean(d.handoff_exists));
      setProjHandoffContent(d.handoff_content || '');
      setHandoffPromptExists(Boolean(d.handoff_prompt_exists));
      setProjHandoffPromptContent(d.handoff_prompt_content || '');
    } catch {
      setMemExists(false);
      setMemContent('');
      setSavedMemContent('');
    } finally {
      setLoadingMem(false);
    }
  }, []);

  useEffect(() => {
    if (subTab === 'memory' && memProjId) {
      fetchProjectMemory(memProjId);
    }
  }, [subTab, memProjId, fetchProjectMemory]);

  const memDirty = memExists ? memContent !== savedMemContent : memContent.trim().length > 0;

  const runFullAgCodexSync = async () => {
    if (syncingAgCodex || !canSyncAgCodex) return;
    const isRemote = activeNodeName !== '本机';
    const hostTag = isRemote ? `[${activeNodeName}] ` : '';
    setSyncingAgCodex(true);
    setAgCodexBanner(null);
    try {
      const res = await hubApi.syncAgCodex({ include_stale: true });
      const ap = res.summary?.applied;
      const vp = res.verify?.projects;
      const vc = res.verify?.conversations;
      const deferred = res.summary?.deferred_locked || [];
      const errs = res.summary?.errors || [];
      const agCreated = ap?.ag_to_codex_created || 0;
      const agUpdated = ap?.ag_to_codex_updated || 0;
      const cxCreated = ap?.codex_to_ag_created || 0;
      const cxUpdated = ap?.codex_to_ag_updated || 0;
      const projPart = vp ? `活跃项目 ${vp.ag_active_count} ⇄ ${vp.codex_local_projects_count} 双向对齐` : '项目目录已对齐';
      const convPart = vc
        ? `活跃会话 ${vc.ag_active_in_projects} ⇄ ${vc.codex_active_in_projects}（重复镜像 ${vc.double_mirror_count} · 错归属 ${vc.misassigned_in_codex}）`
        : '';
      const deltaPart =
        agCreated + agUpdated + cxCreated + cxUpdated > 0
          ? `AG→Codex 新增 ${agCreated} / 原位更新 ${agUpdated}；Codex→AG 新增 ${cxCreated} / 原位更新 ${cxUpdated}`
          : '双端项目与会话均已是最新，无需补写（0 重复）';
      const hasWarn = deferred.length > 0 || errs.length > 0;
      const noteLines = [...deferred, ...errs, ...(res.summary?.note ? [res.summary.note] : [])];
      setAgCodexBanner({
        kind: hasWarn ? 'warn' : 'ok',
        title: hasWarn
          ? `${hostTag}Antigravity ⇄ Codex 同步完成（部分项需留意）`
          : `${hostTag}Antigravity ⇄ Codex 完整无损同步完成`,
        detail: `${projPart} · ${convPart} · ${deltaPart}`,
        note: noteLines.join('；') || (res.summary?.backup_dir ? `已自动备份快照：${res.summary.backup_dir}` : undefined),
      });
      onMutated(`${hostTag}AG ⇄ Codex 无损同步完成：${projPart}，${deltaPart}`, res.op_id, res.index);
    } catch (e: any) {
      setAgCodexBanner({
        kind: 'err',
        title: `${hostTag}Antigravity ⇄ Codex 完整同步失败`,
        detail: String(e?.message || e),
      });
    } finally {
      setSyncingAgCodex(false);
    }
  };

  const runSync = async () => {
    if (!selectedUid) return;
    setSyncing(true);
    setSyncBanner(null);
    try {
      const res = await hubApi.nativeSync({ uid: selectedUid, target_harness: targetHarness });
      const msgCnt = res.result?.messages_synced ?? 0;
      const traceCnt = res.result?.tool_traces_synced ?? 0;
      const tracePart = traceCnt > 0 ? ` · ${traceCnt} 步工具/文件轨迹` : '';
      const msg = `全量同步完成（${msgCnt} 条消息${tracePart}）：${res.result?.note || '重启或刷新目标端即可直接续聊'}`;
      setSyncBanner({ kind: 'ok', text: msg });
      onMutated('跨端全量原生同步成功（支持一键撤销）', res.op_id, res.index);
    } catch (e: any) {
      setSyncBanner({ kind: 'err', text: `同步失败：${e?.message || e}` });
    } finally {
      setSyncing(false);
    }
  };

  const genHandoff = async (writeToProject = false, overrideMode?: HandoffMode) => {
    if (!selectedUid) return;
    const activeMode = overrideMode || handoffMode;
    setGenerating(true);
    try {
      const res = await hubApi.generateHandoff({
        uid: selectedUid,
        target_harness: targetHarness,
        mode: activeMode,
        write_to_project: writeToProject,
      });
      setHandoffMd(res.markdown || '');
      setHandoffView('preview');
      setConvPanelTab('handoff');
      onMutated(
        res.written_path
          ? `全对话交接卡已写入 ${res.written_path}`
          : activeMode === 'full'
            ? '全量无截断交接原文已生成'
            : '全对话智能提炼交接卡已生成',
        res.op_id
      );
    } catch (e: any) {
      onMutated(`生成交接卡失败: ${e?.message || e}`);
    } finally {
      setGenerating(false);
    }
  };

  const genSessionReport = async (writeToProject = false) => {
    if (!selectedUid) return;
    if (writeToProject) setWritingReport(true);
    else setLoadingReport(true);
    setConvPanelTab('report');
    try {
      const res = await hubApi.summarizeSession({
        uid: selectedUid,
        write_to_project: writeToProject,
      });
      setSessionReport(res);
      onMutated(
        res.written_path
          ? `会话复盘报告已保存到 ${res.written_path}`
          : `已生成会话复盘报告（提炼 ${res.stats.useful_prompts_count} 条有用提示词 · ${res.stats.files_count} 个文件）`,
        res.op_id
      );
    } catch (e: any) {
      onMutated(`生成会话复盘报告失败: ${e?.message || e}`);
    } finally {
      setLoadingReport(false);
      setWritingReport(false);
    }
  };

  const toggleProjectMem = async () => {
    if (!memProjId || togglingMem) return;
    const next = !memEnabled;
    setTogglingMem(true);
    try {
      const res = await hubApi.toggleProjectMemory(memProjId, next);
      setMemEnabled(res.memory_enabled);
      onMutated(
        res.memory_enabled
          ? '已开启共享记忆自动注入（AGENTS.md & GEMINI.md 已接入）'
          : '已关闭共享记忆自动注入（原 MEMORY.md 内容已保留）',
        res.op_id,
        res.index
      );
    } catch (e: any) {
      onMutated(`切换记忆状态失败: ${e?.message || e}`);
    } finally {
      setTogglingMem(false);
    }
  };

  const handleCopyHandoff = async () => {
    if (!handoffMd.trim()) return;
    try {
      await navigator.clipboard.writeText(handoffMd);
      setCopiedHandoff(true);
      onMutated('已复制交接卡 Markdown');
      setTimeout(() => setCopiedHandoff(false), 1600);
    } catch {
      onMutated('复制失败');
    }
  };

  const saveMem = async () => {
    if (!memProjId || savingMem) return;
    setSavingMem(true);
    try {
      const res = await hubApi.saveProjectMemory(memProjId, memContent, memEnabled);
      setMemExists(true);
      setSavedMemContent(memContent);
      onMutated(
        memEnabled
          ? '已保存 .harness/MEMORY.md 并自动桥接 AGENTS.md & GEMINI.md'
          : '已保存 .harness/MEMORY.md（当前处于关闭自动注入状态）',
        res.op_id,
        res.index
      );
    } catch (e: any) {
      onMutated(`保存失败: ${e?.message || e}`);
    } finally {
      setSavingMem(false);
    }
  };

  const srcMeta = selectedConv ? HARNESS_META[normalizeHubHarness(selectedConv.harness)] : null;
  const selectedTargetCard =
    visibleTargetCards.find((t) => t.id === targetHarness) || visibleTargetCards[0] || TARGET_CARDS[0];
  const dstMeta = HARNESS_META[selectedTargetCard.uiKey];
  const selectedProjectGroup = useMemo(
    () =>
      selectedConv?.project_id
        ? groupedSourceProjects.find((g) => g.id === selectedConv.project_id) || null
        : null,
    [groupedSourceProjects, selectedConv?.project_id]
  );

  return (
    <div className="space-y-4">
      {/* Top Mode Switcher Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex flex-wrap items-center p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs gap-0.5">
          <button
            onClick={() => setSubTab('cloud')}
            className={`h-8 px-3.5 rounded-lg inline-flex items-center gap-2 font-medium transition ${
              subTab === 'cloud'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <CloudArrowUp size={14} weight={subTab === 'cloud' ? 'fill' : 'duotone'} />
            <span>服务器云同步 (SSH)</span>
          </button>
          <button
            onClick={() => setSubTab('sync')}
            className={`h-8 px-3.5 rounded-lg inline-flex items-center gap-2 font-medium transition ${
              subTab === 'sync'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <ArrowsLeftRight size={14} weight={subTab === 'sync' ? 'bold' : 'duotone'} />
            <span>跨端同步 & 单话复盘</span>
          </button>
          <button
            onClick={() => setSubTab('project_summary')}
            className={`h-8 px-3.5 rounded-lg inline-flex items-center gap-2 font-medium transition ${
              subTab === 'project_summary'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <Stack size={14} weight={subTab === 'project_summary' ? 'fill' : 'duotone'} />
            <span>项目全量总结 & 交接</span>
          </button>
          <button
            onClick={() => setSubTab('memory')}
            className={`h-8 px-3.5 rounded-lg inline-flex items-center gap-2 font-medium transition ${
              subTab === 'memory'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <Brain size={14} weight={subTab === 'memory' ? 'fill' : 'duotone'} />
            <span>项目共享记忆（MEMORY.md）</span>
            {memProjectCount > 0 && (
              <span className="px-1.5 py-0.5 rounded-md text-[10px] font-mono bg-emerald-500/12 text-emerald-700 dark:text-emerald-400">
                {memProjectCount}
              </span>
            )}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <p className="text-[11.5px] text-[var(--ink-muted)] hidden 2xl:block">
            {subTab === 'sync'
              ? '选定源对话后，可原生同步到任意目标端、生成单话复盘报告或导出单话交接卡'
              : subTab === 'cloud'
                ? '通过 SSH/SFTP 把三端原生会话备份到你的服务器，或在新电脑拉取会话并自动建空白目录等待从 GitHub / Gitee 拉代码'
                : subTab === 'project_summary'
                  ? '一键汇总项目多端全部历史对话，产出项目总结、交接文档、交接提示词与记忆文件'
                  : '编辑项目共享记忆（.harness/MEMORY.md），随时开关 AGENTS.md / GEMINI.md 自动注入'}
          </p>
          <button
            type="button"
            disabled={syncingAgCodex || !canSyncAgCodex}
            onClick={runFullAgCodexSync}
            className="h-9 px-3.5 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white shadow-sm transition disabled:opacity-55 whitespace-nowrap"
            title={
              !canSyncAgCodex
                ? `远程节点「${activeNodeName}」当前模式不支持原地执行同步（需开启远程终端或使用远程控制台 8788 模式）`
                : activeNodeName !== '本机'
                  ? `在远程主机「${activeNodeName}」自动先备份，双向对齐全部活跃项目目录并全量/原位增量同步 Antigravity ⇄ Codex 会话，完成后自动回拉最新镜像`
                  : '自动先备份，双向对齐全部活跃项目目录（含 Codex 新版侧边栏与 trusted 配置）并全量/原位增量同步所有 Antigravity ⇄ Codex 会话'
            }
          >
            <ArrowsLeftRight size={14} weight="bold" className={syncingAgCodex ? 'animate-pulse' : ''} />
            <span>
              {syncingAgCodex
                ? activeNodeName !== '本机'
                  ? `正在远程同步 ${activeNodeName} AG ⇄ Codex…`
                  : '正在双向同步 AG ⇄ Codex…'
                : activeNodeName !== '本机'
                  ? `${activeNodeName} · 一键完整同步 AG ⇄ Codex`
                  : '一键完整同步 AG ⇄ Codex'}
            </span>
          </button>
        </div>
      </div>

      {agCodexBanner && (
        <div
          className={`rounded-2xl px-4 py-3 text-xs border flex items-start justify-between gap-3 ${
            agCodexBanner.kind === 'ok'
              ? 'bg-emerald-500/8 border-emerald-500/30 text-emerald-900 dark:text-emerald-200'
              : agCodexBanner.kind === 'warn'
                ? 'bg-amber-500/10 border-amber-500/35 text-amber-900 dark:text-amber-200'
                : 'bg-rose-500/8 border-rose-500/30 text-rose-700 dark:text-rose-300'
          }`}
        >
          <div className="flex items-start gap-2.5 min-w-0 flex-1">
            {agCodexBanner.kind === 'ok' ? (
              <CheckCircle size={16} weight="fill" className="text-emerald-500 shrink-0 mt-0.5" />
            ) : (
              <WarningCircle
                size={16}
                weight="fill"
                className={`${agCodexBanner.kind === 'warn' ? 'text-amber-500' : 'text-rose-500'} shrink-0 mt-0.5`}
              />
            )}
            <div className="space-y-0.5 min-w-0">
              <div className="font-semibold">{agCodexBanner.title}</div>
              <div className="leading-relaxed opacity-90">{agCodexBanner.detail}</div>
              {agCodexBanner.note && <div className="text-[11px] opacity-80 font-mono break-all">{agCodexBanner.note}</div>}
            </div>
          </div>
          <button
            type="button"
            onClick={() => setAgCodexBanner(null)}
            className="text-current opacity-60 hover:opacity-100 shrink-0"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {/* ================================================================ */}
      {/* TAB 1: Cross-Harness Native Sync, Session Report & Handoff       */}
      {/* ================================================================ */}
      {subTab === 'sync' ? (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Left: Visual Source Conversation Picker (Synced with global sidebar Harness filter) */}
          <aside className="xl:col-span-4 surface-card rounded-2xl overflow-hidden flex flex-col xl:sticky xl:top-[84px] xl:max-h-[calc(100dvh-160px)]">
            <div className="p-3 border-b border-[var(--border-subtle)] space-y-2 shrink-0">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span className="text-xs font-semibold text-[var(--ink-primary)] truncate">
                    选择源对话（{groupedSourceProjects.length} 项 · {visibleConvs.length} 话）
                  </span>
                  {harnessFilter !== 'all' && (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md bg-sky-500/10 text-sky-700 dark:text-sky-300 text-[10px] font-semibold shrink-0">
                      <span className={`w-1.5 h-1.5 rounded-full ${HARNESS_META[harnessFilter].dotColor}`} />
                      {HARNESS_META[harnessFilter].short}
                    </span>
                  )}
                </div>
                {groupedSourceProjects.length > 1 && (
                  <button
                    onClick={toggleAllSourceGroups}
                    className="text-[10.5px] font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] px-1.5 py-0.5 rounded bg-[var(--bg-subtle)] transition shrink-0"
                  >
                    {allSourceCollapsed ? '全部展开' : '全部折叠'}
                  </button>
                )}
              </div>

              <div className="relative">
                <MagnifyingGlass size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
                <input
                  value={convSearch}
                  onChange={(e) => setConvSearch(e.target.value)}
                  placeholder="搜索项目名或对话标题…"
                  className="w-full h-8 pl-8 pr-7 rounded-xl text-xs bg-[var(--bg-subtle)]/80 border border-transparent focus:border-[var(--border-strong)] outline-none"
                />
                {convSearch && (
                  <button
                    onClick={() => setConvSearch('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                  >
                    <X size={12} />
                  </button>
                )}
              </div>

              <SpaceSwitcher
                value={convSpaceFilter}
                onChange={setConvSpaceFilter}
                inactiveCount={inactiveProjectsCount}
              />
            </div>

            {/* Harness-Style Project Folder -> Nested Conversations Tree */}
            <div className="p-2 overflow-y-auto flex-1 max-h-[420px] xl:max-h-none space-y-1.5">
              {groupedSourceProjects.length === 0 ? (
                <div className="py-12 text-center text-xs text-[var(--ink-muted)]">没有匹配的项目或对话</div>
              ) : (
                groupedSourceProjects.map((g) => {
                  const isCollapsed = Boolean(collapsedProjIds[g.id]);
                  const showAll = Boolean(expandedProjLimits[g.id]) || Boolean(convSearch.trim());
                  const items = showAll ? g.conversations : g.conversations.slice(0, 5);
                  const hidden = g.conversations.length - items.length;
                  const containsSelected = g.conversations.some((c) => c.uid === selectedUid);

                  return (
                    <div
                      key={g.id}
                      className={`rounded-xl border overflow-hidden transition ${
                        containsSelected
                          ? 'border-sky-500/35 bg-sky-500/[0.02]'
                          : 'border-[var(--border-subtle)]/75 bg-[var(--bg-surface)]'
                      }`}
                    >
                      {/* Project Folder Header */}
                      <div
                        onClick={() =>
                          setCollapsedProjIds((prev) => ({ ...prev, [g.id]: !prev[g.id] }))
                        }
                        className="group/hdr px-2.5 py-1.5 bg-[var(--bg-subtle)]/60 hover:bg-[var(--bg-subtle)] cursor-pointer flex items-center justify-between gap-2 transition"
                      >
                        <div className="flex items-center gap-1.5 min-w-0 flex-1">
                          <span className="text-[var(--ink-muted)] shrink-0">
                            {isCollapsed ? <CaretRight size={11} weight="bold" /> : <CaretDown size={11} weight="bold" />}
                          </span>
                          {g.isUnassigned ? (
                            <Tray size={13} weight="duotone" className="text-[var(--ink-secondary)] shrink-0" />
                          ) : (
                            <FolderOpen size={13} weight="duotone" className="text-[var(--ink-secondary)] shrink-0" />
                          )}
                          {g.pinned && <PushPin size={10} weight="fill" className="text-amber-500 shrink-0" />}
                          <span className="text-[12px] font-semibold truncate text-[var(--ink-primary)]">
                            {g.label}
                          </span>
                          {g.folderName && g.label !== g.folderName && (
                            <span className="text-[10px] font-mono text-[var(--ink-muted)] truncate hidden sm:inline">
                              {g.folderName}
                            </span>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5 shrink-0" onClick={(e) => e.stopPropagation()}>
                          {!g.isUnassigned && (
                            <>
                              <button
                                onClick={() => {
                                  setActiveProjId(g.id);
                                  setSubTab('project_summary');
                                  setSummaryAutoRunToken((n) => n + 1);
                                }}
                                className="hidden group-hover/hdr:inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-indigo-600 text-white text-[10px] font-medium"
                                title={`一键总结「${g.label}」全部对话，生成交接文档、交接提示词与记忆文件`}
                              >
                                整项总结
                              </button>
                              <button
                                disabled={syncing}
                                onClick={() => runSyncWholeProject(g.id, g.label)}
                                className="hidden group-hover/hdr:inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[var(--cta-bg)] text-[var(--cta-fg)] text-[10px] font-medium"
                                title={`把该项目下全部 ${g.conversations.length} 条会话批量同步到 ${dstMeta.name}`}
                              >
                                整项同步
                              </button>
                            </>
                          )}
                          <span className="text-[10px] font-mono tabular-nums px-1.5 py-0.5 rounded bg-[var(--bg-surface)] text-[var(--ink-muted)] border border-[var(--border-subtle)]">
                            {g.conversations.length}
                          </span>
                        </div>
                      </div>

                      {/* Nested Indented Conversations */}
                      {!isCollapsed && (
                        <div className="divide-y divide-[var(--border-subtle)]/50">
                          {items.map((c) => {
                            const active = c.uid === selectedUid;
                            const meta = HARNESS_META[normalizeHubHarness(c.harness)];
                            return (
                              <button
                                key={c.uid}
                                onClick={() => setSelectedUid(c.uid)}
                                className={`w-full pl-7 pr-3 py-2 text-left transition flex items-center justify-between gap-2 ${
                                  active
                                    ? 'bg-sky-500/[0.12] text-[var(--ink-primary)] font-semibold'
                                    : 'text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)]/65 hover:text-[var(--ink-primary)]'
                                }`}
                              >
                                <div className="flex items-center gap-2 min-w-0 flex-1">
                                  <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} title={meta.name} />
                                  <span className="text-[12px] truncate">{c.title}</span>
                                </div>
                                <span className="text-[10px] font-mono text-[var(--ink-muted)] tabular-nums shrink-0">
                                  {c.updated_ts ? fmtRelTime(c.updated_ts) : ''}
                                </span>
                              </button>
                            );
                          })}
                          {hidden > 0 && (
                            <button
                              onClick={() => setExpandedProjLimits((prev) => ({ ...prev, [g.id]: true }))}
                              className="w-full pl-7 pr-3 py-1.5 text-left text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:bg-[var(--bg-subtle)]/50 transition"
                            >
                              展开其余 {hidden} 条会话…
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </aside>

          {/* Right: Focused Single-Conversation Workbench (Sync / Report / Handoff) */}
          <div className="xl:col-span-8 space-y-4">
            {/* Compact Selected Conversation Header */}
            <div className="surface-card rounded-2xl p-4">
              {selectedConv ? (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex items-center gap-1.5 text-[11px] text-[var(--ink-muted)] flex-wrap">
                      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[var(--bg-subtle)] border border-[var(--border-subtle)] font-medium text-[var(--ink-secondary)]">
                        {srcMeta && <span className={`w-1.5 h-1.5 rounded-full ${srcMeta.dotColor}`} />}
                        {selectedConv.harness_label}
                      </span>
                      <span className="truncate font-medium text-[var(--ink-secondary)]">
                        · {selectedConv.project_label}
                      </span>
                      {selectedConv.updated_ts && (
                        <span className="font-mono text-[10.5px]">· {fmtRelTime(selectedConv.updated_ts)}</span>
                      )}
                    </div>
                    <div className="text-sm font-semibold truncate text-[var(--ink-primary)]">
                      {selectedConv.title}
                    </div>
                    {selectedConv.workspace_path && (
                      <div className="text-[11px] font-mono text-[var(--ink-muted)] truncate">
                        {selectedConv.workspace_path}
                      </div>
                    )}
                  </div>

                  {selectedConv.project_id && (
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => {
                          setActiveProjId(selectedConv.project_id!);
                          setSubTab('project_summary');
                        }}
                        className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-medium inline-flex items-center gap-1"
                        title="跳转到「项目全量总结 & 交接」并锁定该项目"
                      >
                        <Stack size={12} weight="duotone" />
                        <span>项目总结</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setActiveProjId(selectedConv.project_id!);
                          setSubTab('memory');
                        }}
                        className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-medium inline-flex items-center gap-1"
                        title="跳转到「项目共享记忆」并打开该项目的 MEMORY.md"
                      >
                        <Brain size={12} weight="duotone" />
                        <span>项目记忆</span>
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                <div className="text-xs text-[var(--ink-muted)] py-3 text-center">
                  {harnessFilter !== 'all'
                    ? `当前侧边栏仅筛选 ${HARNESS_META[harnessFilter].name}，暂无匹配的源对话`
                    : '请先在左侧选择一条源对话'}
                </div>
              )}
            </div>

            {/* Unified Action Workbench: Native Sync | Session Report | Handoff Card */}
            <div className="surface-card rounded-2xl overflow-hidden">
              <div className="px-4 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex flex-wrap p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11.5px] gap-0.5">
                  <button
                    type="button"
                    onClick={() => setConvPanelTab('sync')}
                    className={`px-3 py-1.5 rounded-md inline-flex items-center gap-1.5 transition ${
                      convPanelTab === 'sync'
                        ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                        : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
                    }`}
                  >
                    <ArrowsLeftRight size={13} weight={convPanelTab === 'sync' ? 'bold' : 'duotone'} />
                    <span>跨端原生同步</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setConvPanelTab('report')}
                    className={`px-3 py-1.5 rounded-md inline-flex items-center gap-1.5 transition ${
                      convPanelTab === 'report'
                        ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                        : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
                    }`}
                  >
                    <ClipboardText size={13} weight={convPanelTab === 'report' ? 'fill' : 'duotone'} />
                    <span>单话复盘报告</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setConvPanelTab('handoff')}
                    className={`px-3 py-1.5 rounded-md inline-flex items-center gap-1.5 transition ${
                      convPanelTab === 'handoff'
                        ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                        : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
                    }`}
                  >
                    <FileText size={13} weight={convPanelTab === 'handoff' ? 'fill' : 'duotone'} />
                    <span>单话交接卡（HANDOFF.md）</span>
                  </button>
                </div>

                {/* Contextual Toolbar for Handoff Tab ONLY */}
                {convPanelTab === 'handoff' && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <div className="inline-flex items-center p-0.5 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)]">
                      <button
                        type="button"
                        onClick={() => {
                          setHandoffMode('distill');
                          if (handoffMd) genHandoff(false, 'distill');
                        }}
                        className={`px-2 py-0.5 rounded-md text-[11px] font-medium transition ${
                          handoffMode === 'distill'
                            ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                            : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
                        }`}
                      >
                        智能提炼
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setHandoffMode('full');
                          if (handoffMd) genHandoff(false, 'full');
                        }}
                        className={`px-2 py-0.5 rounded-md text-[11px] font-medium transition ${
                          handoffMode === 'full'
                            ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                            : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
                        }`}
                      >
                        无截断原文
                      </button>
                    </div>
                    {handoffMd && (
                      <>
                        <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px]">
                          <button
                            type="button"
                            onClick={() => setHandoffView('preview')}
                            className={`px-2 py-0.5 rounded-md inline-flex items-center gap-1 transition ${
                              handoffView === 'preview'
                                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                                : 'text-[var(--ink-muted)]'
                            }`}
                          >
                            <Eye size={11} /> 预览
                          </button>
                          <button
                            type="button"
                            onClick={() => setHandoffView('edit')}
                            className={`px-2 py-0.5 rounded-md inline-flex items-center gap-1 transition ${
                              handoffView === 'edit'
                                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                                : 'text-[var(--ink-muted)]'
                            }`}
                          >
                            <PencilSimple size={11} /> 编辑
                          </button>
                        </div>
                        <button
                          type="button"
                          disabled={!selectedConv || generating}
                          onClick={() => genHandoff(false)}
                          className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-medium inline-flex items-center gap-1"
                        >
                          <Sparkle size={11} weight="duotone" />
                          <span>{generating ? '生成中…' : '重新生成'}</span>
                        </button>
                        <button
                          type="button"
                          disabled={!selectedConv || generating}
                          onClick={() => genHandoff(true)}
                          className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-medium"
                        >
                          写入项目
                        </button>
                        <button
                          type="button"
                          onClick={handleCopyHandoff}
                          className="btn-primary h-7 px-2.5 rounded-lg text-[11px] font-semibold inline-flex items-center gap-1"
                        >
                          {copiedHandoff ? <Check size={12} /> : <Copy size={12} />}
                          <span>{copiedHandoff ? '已复制' : '复制'}</span>
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>

              {convPanelTab === 'sync' ? (
                /* ------------------------------------------------------------ */
                /* MODE 1: Clean Cross-Harness Native Sync Panel                 */
                /* ------------------------------------------------------------ */
                <div className="p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs">
                      <span className="font-semibold text-[var(--ink-primary)]">选择目标端 Harness</span>
                      {selectedConv && (
                        <span className="inline-flex items-center gap-1.5 text-[11px] text-[var(--ink-muted)]">
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[var(--bg-subtle)] text-[var(--ink-secondary)] font-medium">
                            {srcMeta && <span className={`w-1.5 h-1.5 rounded-full ${srcMeta.dotColor}`} />}
                            {selectedConv.harness_label}
                          </span>
                          <ArrowRight size={11} />
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-sky-500/12 text-sky-700 dark:text-sky-300 font-semibold">
                            <span className={`w-1.5 h-1.5 rounded-full ${dstMeta.dotColor}`} />
                            {dstMeta.name}
                          </span>
                        </span>
                      )}
                    </div>
                    <span className="text-[10.5px] px-2 py-0.5 rounded-md bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium">
                      全量无截断 · 含思考与工具轨迹
                    </span>
                  </div>

                  {/* Balanced Single-Row Target Harness Selector */}
                  <div className="grid gap-2.5 grid-cols-1 sm:grid-cols-3">
                    {visibleTargetCards.map((t) => {
                      const meta = HARNESS_META[t.uiKey];
                      const isSameAsSource = selectedConv?.harness === t.id;
                      const active = targetHarness === t.id;
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setTargetHarness(t.id)}
                          className={`px-3 py-2.5 rounded-xl border text-left transition space-y-1 ${
                            active
                              ? 'border-sky-500 bg-sky-500/[0.08] shadow-2xs'
                              : isSameAsSource
                                ? 'border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 opacity-75 hover:opacity-100'
                                : 'border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-1">
                            <span className="inline-flex items-center gap-1.5 text-xs font-semibold truncate">
                              <span className={`w-2 h-2 rounded-full shrink-0 ${meta.dotColor}`} />
                              <span className="truncate">{t.title}</span>
                            </span>
                            {active && <CheckCircle size={13} weight="fill" className="text-sky-500 shrink-0" />}
                          </div>
                          <div className="flex items-center justify-between gap-1">
                            <span className="text-[10px] font-mono text-[var(--ink-muted)] truncate">
                              {t.shortTag}
                            </span>
                            {isSameAsSource && (
                              <span className="text-[9.5px] px-1 py-0.2 rounded bg-[var(--bg-subtle)] text-[var(--ink-muted)] shrink-0">
                                源端
                              </span>
                            )}
                          </div>
                        </button>
                      );
                    })}
                  </div>

                  {/* Selected Target Description + Focused Sync Action Bar */}
                  <div className="rounded-xl p-3.5 bg-[var(--bg-subtle)]/55 border border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="text-xs font-semibold text-[var(--ink-primary)]">
                        写入方式 · {selectedTargetCard.title}
                      </div>
                      <div className="text-[11px] text-[var(--ink-muted)] leading-relaxed">
                        {selectedTargetCard.desc}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={!selectedConv || syncing}
                        onClick={runSync}
                        className="btn-primary h-9 px-4 rounded-xl text-xs font-semibold inline-flex items-center gap-2 shadow-sm disabled:opacity-50"
                      >
                        <ArrowsLeftRight size={14} weight="bold" />
                        <span>{syncing ? '正在全量写入…' : `一键全量同步到 ${dstMeta.name}`}</span>
                      </button>

                      {selectedConv?.project_id && selectedProjectGroup && selectedProjectGroup.conversations.length > 1 && (
                        <button
                          type="button"
                          disabled={syncing}
                          onClick={() => runSyncWholeProject(selectedProjectGroup.id, selectedProjectGroup.label)}
                          className="btn-secondary h-9 px-3 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
                          title={`将「${selectedProjectGroup.label}」下全部 ${selectedProjectGroup.conversations.length} 条会话批量同步到 ${dstMeta.name}`}
                        >
                          <Stack size={13} weight="duotone" />
                          <span>整项目同步 ({selectedProjectGroup.conversations.length} 条)</span>
                        </button>
                      )}
                    </div>
                  </div>

                  {syncBanner && (
                    <div
                      className={`rounded-xl px-3.5 py-2.5 text-xs flex items-start gap-2 border ${
                        syncBanner.kind === 'ok'
                          ? 'bg-emerald-500/8 border-emerald-500/30 text-emerald-800 dark:text-emerald-200'
                          : 'bg-rose-500/8 border-rose-500/30 text-rose-700 dark:text-rose-300'
                      }`}
                    >
                      {syncBanner.kind === 'ok' ? (
                        <CheckCircle size={15} weight="fill" className="text-emerald-500 shrink-0 mt-0.5" />
                      ) : (
                        <WarningCircle size={15} weight="fill" className="text-rose-500 shrink-0 mt-0.5" />
                      )}
                      <span className="leading-relaxed">{syncBanner.text}</span>
                    </div>
                  )}
                </div>
              ) : convPanelTab === 'report' ? (
                /* ------------------------------------------------------------ */
                /* MODE 2: Single-Session Review Report (Single Trigger, Clean) */
                /* ------------------------------------------------------------ */
                <div className="p-4">
                  <SessionReportPanel
                    report={sessionReport}
                    loading={loadingReport}
                    writing={writingReport}
                    canWriteToProject={Boolean(selectedConv?.project_id)}
                    onGenerate={() => genSessionReport(false)}
                    onWriteToProject={() => genSessionReport(true)}
                    onNotify={(m) => onMutated(m)}
                  />
                </div>
              ) : !handoffMd ? (
                /* ------------------------------------------------------------ */
                /* MODE 3: Single-Session Handoff Card (HANDOFF.md)             */
                /* ------------------------------------------------------------ */
                <div className="px-6 py-12 text-center space-y-3">
                  <div className="w-10 h-10 rounded-2xl mx-auto bg-sky-500/10 text-sky-600 dark:text-sky-400 flex items-center justify-center">
                    <FileText size={20} weight="duotone" />
                  </div>
                  <div className="space-y-1">
                    <div className="text-xs font-semibold text-[var(--ink-primary)]">
                      生成单话交接卡（{handoffMode === 'distill' ? '全对话智能提炼' : '全量无截断原文'}）
                    </div>
                    <p className="text-[11.5px] text-[var(--ink-muted)] max-w-md mx-auto leading-relaxed">
                      {handoffMode === 'distill'
                        ? '自动扫描整条对话 100% 全部轮次，提炼完整需求演进、改动文件清单、命令轨迹与最新高保真上下文，不按固定轮次盲切。'
                        : '导出整条对话 100% 无截断原文（含思考过程与工具轨迹），适合直接喂给超长上下文模型无缝接力。'}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-center gap-2">
                    <button
                      type="button"
                      disabled={!selectedConv || generating}
                      onClick={() => genHandoff(false)}
                      className="btn-primary h-8 px-4 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
                    >
                      <Sparkle size={13} weight="fill" />
                      <span>{generating ? '正在生成交接卡…' : '一键生成交接卡'}</span>
                    </button>
                    {selectedConv?.project_id && (
                      <button
                        type="button"
                        disabled={generating}
                        onClick={() => genHandoff(true)}
                        className="btn-secondary h-8 px-3.5 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
                      >
                        <FloppyDisk size={13} weight="duotone" />
                        <span>生成并写入 .harness/HANDOFF.md</span>
                      </button>
                    )}
                  </div>
                </div>
              ) : handoffView === 'preview' ? (
                <div className="p-5 max-h-[520px] overflow-y-auto">
                  <MarkdownView content={handoffMd} compact />
                </div>
              ) : (
                <textarea
                  rows={18}
                  value={handoffMd}
                  onChange={(e) => setHandoffMd(e.target.value)}
                  className="w-full p-4 font-mono text-[12px] leading-relaxed bg-[var(--bg-canvas)] text-[var(--ink-primary)] outline-none resize-y"
                />
              )}
            </div>
          </div>
        </div>
      ) : subTab === 'cloud' ? (
        <CloudServerSyncPanel hubIndex={hubIndex} activeNodeKey={activeNodeName} onMutated={onMutated} />
      ) : subTab === 'project_summary' ? (
        /* ================================================================ */
        /* TAB 2: Whole-Project All-Conversations Summary & Handoff Bundle  */
        /* ================================================================ */
        <ProjectSummaryWorkbench
          projects={projects}
          initialProjectId={activeProjId}
          selectedProjectId={activeProjId}
          onSelectProject={setActiveProjId}
          globalSearch={globalSearch}
          autoRunToken={summaryAutoRunToken}
          onMutated={onMutated}
        />
      ) : (
        /* ================================================================ */
        /* TAB 2: Project Shared Memory (.harness/MEMORY.md) Workbench      */
        /* ================================================================ */
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Left: Click-to-Auto-Load Project Directory */}
          <aside className="xl:col-span-4 surface-card rounded-2xl overflow-hidden flex flex-col xl:sticky xl:top-[84px] xl:max-h-[calc(100dvh-160px)]">
            <div className="p-3 border-b border-[var(--border-subtle)] space-y-2 shrink-0">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold">选择项目（自动加载记忆）</span>
                <button
                  onClick={() => setOnlyWithMemory((v) => !v)}
                  className={`text-[10.5px] px-2 py-0.5 rounded-md font-medium transition ${
                    onlyWithMemory
                      ? 'bg-emerald-600 text-white'
                      : 'bg-[var(--bg-subtle)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
                  }`}
                >
                  仅看已有记忆 ({memProjectCount})
                </button>
              </div>
              <div className="relative">
                <MagnifyingGlass size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
                <input
                  value={projSearch}
                  onChange={(e) => setProjSearch(e.target.value)}
                  placeholder="快速筛选项目…"
                  className="w-full h-8 pl-8 pr-7 rounded-xl text-xs bg-[var(--bg-subtle)]/80 border border-transparent focus:border-[var(--border-strong)] outline-none"
                />
                {projSearch && (
                  <button
                    onClick={() => setProjSearch('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                  >
                    <X size={12} />
                  </button>
                )}
              </div>
              <SpaceSwitcher
                value={memSpaceFilter}
                onChange={setMemSpaceFilter}
                inactiveCount={inactiveProjectsCount}
              />
            </div>

            <div className="p-2 overflow-y-auto flex-1 space-y-2 max-h-[340px] xl:max-h-none">
              {(() => {
                const renderMemProjBtn = (p: HubProject) => {
                  const active = p.id === memProjId;
                  return (
                    <button
                      key={p.id}
                      onClick={() => setMemProjId(p.id)}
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
                            {p.root_group}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        {p.has_memory && (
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
                        {p.has_handoff && (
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

                if (visibleProjects.length === 0) {
                  return <div className="py-10 text-center text-xs text-[var(--ink-muted)]">当前空间没有匹配项目</div>;
                }

                if (memSpaceFilter === 'active_all') {
                  const projs = visibleProjects.filter((p) => classifyProjectSpace(p) === 'project');
                  const works = visibleProjects.filter((p) => classifyProjectSpace(p) === 'working');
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
                }

                return <div className="space-y-0.5">{visibleProjects.map(renderMemProjBtn)}</div>;
              })()}
            </div>
          </aside>

          {/* Right: Shared Memory Editor + Live Split Markdown Preview */}
          <div className="xl:col-span-8 surface-card rounded-2xl overflow-hidden flex flex-col">
            {/* Project Memory Header */}
            <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <h3 className="text-sm font-bold truncate">
                    {selectedMemProject?.display_name || selectedMemProject?.folder_name || '请选择项目'}
                  </h3>
                  <span
                    className={`text-[10.5px] px-2 py-0.5 rounded-md font-medium ${
                      memExists
                        ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-400'
                        : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
                    }`}
                  >
                    {memExists ? '已建立共享记忆' : '新建模板（保存后生效）'}
                  </span>
                  {memDirty && memDocKind === 'memory' && (
                    <span className="text-[10.5px] text-amber-600 dark:text-amber-400 font-medium">● 未保存</span>
                  )}
                </div>
                {selectedMemProject && (
                  <div className="text-[11px] font-mono text-[var(--ink-muted)] truncate mt-0.5">
                    {selectedMemProject.path}\.harness\MEMORY.md
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2 shrink-0">
                {/* Live Memory Enable/Disable Switch */}
                {selectedMemProject && (
                  <button
                    type="button"
                    disabled={togglingMem}
                    onClick={toggleProjectMem}
                    className={`h-7 px-2.5 rounded-lg border text-[11px] font-medium inline-flex items-center gap-1.5 transition ${
                      memEnabled
                        ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-300'
                        : 'bg-[var(--bg-subtle)] border-[var(--border-subtle)] text-[var(--ink-muted)]'
                    }`}
                    title={memEnabled ? '点击关闭：从 AGENTS.md / GEMINI.md 暂停记忆自动注入' : '点击打开：恢复多端自动加载 MEMORY.md'}
                  >
                    <span className={`w-2 h-2 rounded-full ${memEnabled ? 'bg-emerald-500' : 'bg-slate-400'}`} />
                    <span>{memEnabled ? '记忆已打开' : '记忆已关闭'}</span>
                  </button>
                )}

                {(handoffExists || handoffPromptExists) && (
                  <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px]">
                    <button
                      onClick={() => setMemDocKind('memory')}
                      className={`px-2 py-1 rounded-md transition ${
                        memDocKind === 'memory'
                          ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                          : 'text-[var(--ink-muted)]'
                      }`}
                    >
                      MEMORY.md
                    </button>
                    {handoffExists && (
                      <button
                        onClick={() => setMemDocKind('handoff')}
                        className={`px-2 py-1 rounded-md transition ${
                          memDocKind === 'handoff'
                            ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                            : 'text-[var(--ink-muted)]'
                        }`}
                      >
                        HANDOFF.md
                      </button>
                    )}
                    {handoffPromptExists && (
                      <button
                        onClick={() => setMemDocKind('prompt')}
                        className={`px-2 py-1 rounded-md transition ${
                          memDocKind === 'prompt'
                            ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                            : 'text-[var(--ink-muted)]'
                        }`}
                      >
                        交接提示词
                      </button>
                    )}
                  </div>
                )}

                {memDocKind === 'memory' && (
                  <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px]">
                    <button
                      onClick={() => setMemEditorMode('edit')}
                      className={`px-2 py-1 rounded-md inline-flex items-center gap-1 transition ${
                        memEditorMode === 'edit'
                          ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                          : 'text-[var(--ink-muted)]'
                      }`}
                      title="纯源码编辑"
                    >
                      <PencilSimple size={11} /> 编辑
                    </button>
                    <button
                      onClick={() => setMemEditorMode('split')}
                      className={`px-2 py-1 rounded-md inline-flex items-center gap-1 transition ${
                        memEditorMode === 'split'
                          ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                          : 'text-[var(--ink-muted)]'
                      }`}
                      title="左写右看分屏预览"
                    >
                      <Columns size={11} /> 分屏
                    </button>
                    <button
                      onClick={() => setMemEditorMode('preview')}
                      className={`px-2 py-1 rounded-md inline-flex items-center gap-1 transition ${
                        memEditorMode === 'preview'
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

            {/* Editor / Split Preview Body */}
            {loadingMem ? (
              <div className="p-8 space-y-3">
                <div className="h-5 w-1/3 rounded bg-[var(--bg-subtle)] animate-pulse" />
                <div className="h-32 rounded-xl bg-[var(--bg-subtle)]/60 animate-pulse" />
              </div>
            ) : memDocKind === 'handoff' ? (
              <div className="p-6 min-h-[420px] max-h-[560px] overflow-y-auto">
                <MarkdownView content={projHandoffContent || '（HANDOFF.md 为空）'} />
              </div>
            ) : memDocKind === 'prompt' ? (
              <div className="p-6 min-h-[420px] max-h-[560px] overflow-y-auto">
                <MarkdownView content={projHandoffPromptContent || '（HANDOFF_PROMPT.md 为空）'} />
              </div>
            ) : (
              <div
                className={`min-h-[430px] ${
                  memEditorMode === 'split' ? 'grid grid-cols-1 lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-[var(--border-subtle)]' : ''
                }`}
              >
                {memEditorMode !== 'preview' && (
                  <textarea
                    value={memContent}
                    onChange={(e) => setMemContent(e.target.value)}
                    onKeyDown={(e) => {
                      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                        e.preventDefault();
                        saveMem();
                      }
                    }}
                    placeholder="编写项目核心背景、架构约定、避坑清单与下一步计划（支持 Markdown，Ctrl+S 快速保存）…"
                    className="w-full min-h-[430px] p-4 font-mono text-[12.5px] leading-relaxed bg-[var(--bg-canvas)] text-[var(--ink-primary)] outline-none resize-none"
                  />
                )}
                {memEditorMode !== 'edit' && (
                  <div className="p-5 min-h-[430px] max-h-[560px] overflow-y-auto bg-[var(--bg-surface)]">
                    <MarkdownView content={memContent || '_暂无内容，在左侧输入 Markdown 即可实时预览_'} compact />
                  </div>
                )}
              </div>
            )}

            {/* Footer Action Bar */}
            {memDocKind === 'memory' && (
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
                  {selectedMemProject && (
                    <button
                      onClick={() => setMemContent(buildMemoryTemplate(selectedMemProject))}
                      className="btn-secondary h-8 px-3 rounded-xl text-xs"
                    >
                      重置模板
                    </button>
                  )}
                  <button
                    disabled={!memProjId || savingMem}
                    onClick={saveMem}
                    className="btn-primary h-8 px-4 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 shadow-xs disabled:opacity-50"
                  >
                    <FloppyDisk size={14} weight="bold" />
                    <span>{savingMem ? '保存桥接中…' : '保存并桥接 AGENTS.md & GEMINI.md'}</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
