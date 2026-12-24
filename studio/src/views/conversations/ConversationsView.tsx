import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Archive,
  ArrowCounterClockwise,
  ArrowDown,
  ArrowUp,
  CaretDown,
  CaretRight,
  CheckSquare,
  DotsThree,
  FolderMinus,
  FolderOpen,
  Folders,
  FolderSimple,
  GitMerge,
  ListBullets,
  MagnifyingGlass,
  MinusSquare,
  Moon,
  Plus,
  PushPin,
  ShieldWarning,
  SortAscending,
  Sparkle,
  Square,
  Trash,
  Tray,
  TreeStructure,
  X,
} from '@phosphor-icons/react';
import {
  fmtMoney,
  fmtRelTime,
  fmtTokens,
  hubApi,
  normalizeHubHarness,
  type HubConversation,
  type HubIndex,
  type HubProject,
  type TokenOverviewItem,
} from '@/lib/hubApi';
import { HARNESS_META } from '@/lib/format';
import { useMarqueeSelect } from '@/hooks/useMarqueeSelect';
import type { HarnessId } from '@shared/types';
import { ProjectContextMenu, type ProjectCtxMenuState } from '@/views/projects/ProjectContextMenu';
import { ProjectModals } from '@/views/projects/ProjectModals';
import { useProjectActions } from '@/views/projects/useProjectActions';
import type { ProjectGroup, SortField } from './types';
import { ProjectTreeSidebar } from './ProjectTreeSidebar';
import { SelectedProjectBanner } from './SelectedProjectBanner';
import { ConversationRow } from './ConversationRow';
import { BatchActionBar, ConversationContextMenu } from './BatchActionBar';
import { MoveConversationsModal } from './ConversationModals';

interface Props {
  hubIndex: HubIndex | null;
  hubConfig?: any;
  harnessFilter: HarnessId | 'all';
  globalSearch: string;
  initialProjectId?: string;
  onOpenConversation: (uid: string) => void;
  onMutated?: (msg: string, opId?: string, newIndex?: HubIndex) => void;
  onJumpToGit?: (projectId: string) => void;
  onJumpToMemory?: (projectId: string) => void;
}

const DEFAULT_GROUP_LIMIT = 6;

export function ConversationsView({
  hubIndex,
  hubConfig,
  harnessFilter,
  globalSearch,
  initialProjectId = 'all',
  onOpenConversation,
  onMutated,
  onJumpToGit,
  onJumpToMemory,
}: Props) {
  const projects = hubIndex?.projects || [];
  const conversations = hubIndex?.conversations || [];
  const categories = hubIndex?.categories || [];

  const [projectFilter, setProjectFilter] = useState<string>(initialProjectId);
  const [statusFilter, setStatusFilter] = useState<'active' | 'archived' | 'quarantined' | 'all'>('active');
  const [viewMode, setViewMode] = useState<'grouped' | 'timeline'>('grouped');
  const [projSearch, setProjSearch] = useState('');
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});
  const [expandedLimits, setExpandedLimits] = useState<Record<string, boolean>>({});

  // Project-level filters (merged from ProjectsView)
  const [rootFilter, setRootFilter] = useState('all');
  const [catFilter, setCatFilter] = useState('all');
  const [collFilter, setCollFilter] = useState('all');
  const [projStatusFilter, setProjStatusFilter] = useState('non_archived');
  const [projSortBy, setProjSortBy] = useState<SortField>('recent');
  const [sortDir, setSortDir] = useState<'desc' | 'asc'>('desc');

  const handleSortFieldChange = (next: SortField) => {
    setProjSortBy(next);
    setSortDir(next === 'project_name' || next === 'conv_name' ? 'asc' : 'desc');
  };

  const [deepQuery, setDeepQuery] = useState('');
  const [deepHits, setDeepHits] = useState<any[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [tokenMap, setTokenMap] = useState<Record<string, TokenOverviewItem>>({});

  // Multi-select & Drag-to-move state
  const [selectedUids, setSelectedUids] = useState<Set<string>>(new Set());
  const lastClickedUidRef = useRef<string | null>(null);
  const listContainerRef = useRef<HTMLDivElement | null>(null);
  const [draggingUids, setDraggingUids] = useState<string[]>([]);
  const [dropTargetProjectId, setDropTargetProjectId] = useState<string | null>(null);

  // Conversation inline rename, move modal & context menu
  const [movingUids, setMovingUids] = useState<string[] | null>(null);
  const [movingTitleHint, setMovingTitleHint] = useState('');
  const [moveTargetId, setMoveTargetId] = useState('');
  const [busy, setBusy] = useState(false);
  const [inlineUid, setInlineUid] = useState<string | null>(null);
  const [inlineDraft, setInlineDraft] = useState('');
  const [rootsModalOpen, setRootsModalOpen] = useState(false);
  const [rootsDraft, setRootsDraft] = useState('');
  const [savingRoots, setSavingRoots] = useState(false);
  const [ctxMenu, setCtxMenu] = useState<{ x: number; y: number; item: any } | null>(null);

  // Project right-click context menu & modular project actions hook + project multi-select
  const [projCtxMenu, setProjCtxMenu] = useState<ProjectCtxMenuState | null>(null);
  const [projSelectMode, setProjSelectMode] = useState(false);
  const [selectedProjectIds, setSelectedProjectIds] = useState<Set<string>>(new Set());
  const lastClickedProjIdRef = useRef<string | null>(null);
  const openRootsModal = () => {
    setRootsDraft((hubConfig?.workspace_roots || []).join('\n'));
    setRootsModalOpen(true);
  };

  const parsedRootsDraft = useMemo(
    () => rootsDraft.split(/\r?\n/).map((s) => s.trim()).filter(Boolean),
    [rootsDraft]
  );

  const saveWorkspaceRoots = async () => {
    if (savingRoots) return;
    setSavingRoots(true);
    try {
      const res = await hubApi.saveConfig({ workspace_roots: parsedRootsDraft });
      setRootsModalOpen(false);
      notifyMutated(`已更新扫描目录（${parsedRootsDraft.length} 个根目录）并重新扫描`, res.op_id, res.index);
    } catch (e: any) {
      notifyMutated(`修改扫描目录失败: ${e?.message || e}`);
    } finally {
      setSavingRoots(false);
    }
  };

  const notifyMutated = (msg: string, opId?: string, newIndex?: HubIndex) => onMutated?.(msg, opId, newIndex);
  const projActions = useProjectActions({
    projects,
    hubConfig,
    selectedProjectId: projectFilter,
    onMutated: notifyMutated,
    onSelectProject: (pid) => setProjectFilter(pid),
  });

  const { marquee, isClickSuppressed } = useMarqueeSelect({
    containerRef: listContainerRef,
    disabled: Boolean(
      inlineUid ||
        movingUids ||
        ctxMenu ||
        projCtxMenu ||
        projActions.inlineRenameProjId ||
        projActions.hasOpenModal
    ),
    selectedUids,
    onChangeSelection: setSelectedUids,
  });

  useEffect(() => {
    setProjectFilter(initialProjectId || 'all');
  }, [initialProjectId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (projCtxMenu) setProjCtxMenu(null);
      else if (ctxMenu) setCtxMenu(null);
      else if (projActions.inlineRenameProjId) projActions.setInlineRenameProjId(null);
      else if (inlineUid) setInlineUid(null);
      else if (selectedUids.size > 0) setSelectedUids(new Set());
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [projCtxMenu, ctxMenu, projActions, inlineUid, selectedUids.size]);

  useEffect(() => {
    if (!ctxMenu && !projCtxMenu) return;
    const close = () => {
      setCtxMenu(null);
      setProjCtxMenu(null);
    };
    window.addEventListener('click', close);
    window.addEventListener('scroll', close, true);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('scroll', close, true);
    };
  }, [ctxMenu, projCtxMenu]);

  useEffect(() => {
    let alive = true;
    hubApi
      .getTokensOverview(false)
      .then((res) => {
        if (!alive) return;
        const m: Record<string, TokenOverviewItem> = {};
        for (const it of res.conversations || []) m[it.uid] = it;
        setTokenMap(m);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const openCtx = (e: React.MouseEvent, item: any) => {
    e.preventDefault();
    e.stopPropagation();
    setProjCtxMenu(null);
    const x = Math.min(e.clientX, window.innerWidth - 220);
    const y = Math.min(e.clientY, window.innerHeight - 240);
    setCtxMenu({ x: Math.max(8, x), y: Math.max(8, y), item });
  };

  const openProjectCtxMenu = (e: React.MouseEvent, p: HubProject) => {
    e.preventDefault();
    e.stopPropagation();
    setCtxMenu(null);
    const x = Math.min(e.clientX, window.innerWidth - 230);
    const y = Math.min(e.clientY, window.innerHeight - 360);
    setProjCtxMenu({ kind: 'project', x: Math.max(8, x), y: Math.max(8, y), project: p });
  };

  const commitInlineRename = async (item: any) => {
    const next = inlineDraft.trim();
    if (!next || next === (item.title || '').trim()) {
      setInlineUid(null);
      return;
    }
    setBusy(true);
    try {
      const res = await hubApi.renameConversation(item.uid, next);
      setInlineUid(null);
      onMutated?.('会话名已无损更新并同步原软件', res.op_id, res.index);
    } catch (err: any) {
      onMutated?.(`修改失败: ${err?.message || err}`);
    } finally {
      setBusy(false);
    }
  };

  const runDeepSearch = async () => {
    const q = (deepQuery || globalSearch).trim();
    if (!q) {
      setDeepHits(null);
      return;
    }
    setSearching(true);
    try {
      const res = await hubApi.deepSearch(q);
      setDeepHits(res.hits || []);
    } finally {
      setSearching(false);
    }
  };

  const runLifecycle = async (
    item: any,
    action: 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete'
  ) => {
    setCtxMenu(null);
    if (
      action === 'delete' &&
      !window.confirm(`确定安全删除会话「${item.title}」吗？（原数据会移入回滚回收区，可在「回滚与设置」一键撤销）`)
    ) {
      return;
    }
    setBusy(true);
    try {
      const res = await hubApi.conversationLifecycle(item.uid, action);
      const msgMap: Record<string, string> = {
        archive: '会话已归档',
        unarchive: '已取消归档',
        quarantine: '会话已安全隔离（切换到「已隔离」筛选可一键恢复）',
        restore: '会话已无损恢复',
        delete: '会话已安全删除至回滚回收区（可一键撤销）',
      };
      setSelectedUids((prev) => {
        if (!prev.has(item.uid)) return prev;
        const next = new Set(prev);
        next.delete(item.uid);
        return next;
      });
      onMutated?.(msgMap[action] || '操作成功', res.op_id, res.index);
    } catch (err: any) {
      onMutated?.(`操作失败: ${err?.message || err}`);
    } finally {
      setBusy(false);
    }
  };

  const runBatchAction = async (
    uids: string[],
    action: 'move' | 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete',
    targetProjectId?: string
  ) => {
    if (!uids.length) return;
    setCtxMenu(null);
    if (
      action === 'delete' &&
      !window.confirm(`确定安全删除选中的 ${uids.length} 条会话吗？（原数据均会备份至回滚回收区，支持一键撤销）`)
    ) {
      return;
    }
    setBusy(true);
    try {
      const res = await hubApi.batchConversations({ uids, action, target_project_id: targetProjectId });
      setSelectedUids(new Set());
      setMovingUids(null);
      if (action === 'move') {
        const msg =
          res.succeeded > 0
            ? `已无损移动 ${res.succeeded} 条会话至「${res.target_name}」${res.skipped ? `（${res.skipped} 条已在目标项目）` : ''}`
            : res.skipped > 0
              ? '所选会话已全部在目标项目中'
              : `移动未完成${res.errors?.length ? `：${res.errors[0]}` : ''}`;
        onMutated?.(msg, res.op_id, res.index);
      } else {
        const cn: Record<string, string> = {
          archive: '归档',
          unarchive: '取消归档',
          quarantine: '安全隔离',
          restore: '无损恢复',
          delete: '安全删除',
        };
        onMutated?.(
          `已批量${cn[action] || '处理'} ${res.succeeded} 条会话${res.errors?.length ? `（${res.errors.length} 条失败）` : ''}`,
          res.op_id,
          res.index
        );
      }
    } catch (err: any) {
      onMutated?.(`批量操作失败: ${err?.message || err}`);
    } finally {
      setBusy(false);
    }
  };

  const roots = useMemo(() => Array.from(new Set(projects.map((p) => p.root_group))).sort(), [projects]);
  const collections = useMemo(
    () => Array.from(new Set(projects.map((p) => p.collection).filter(Boolean) as string[])).sort(),
    [projects]
  );

  const projectMap = useMemo(() => {
    const m = new Map<string, HubProject>();
    for (const p of projects) m.set(p.id, p);
    return m;
  }, [projects]);

  const archivedHarnessConvs = useMemo(
    () =>
      conversations.filter((c) => {
        if ((c.status || 'active') !== 'archived') return false;
        if (harnessFilter !== 'all' && normalizeHubHarness(c.harness) !== harnessFilter) return false;
        const parent = c.project_id ? projectMap.get(c.project_id) : undefined;
        if (parent && (parent.status === 'inactive' || parent.status === 'quarantined')) return false;
        return true;
      }),
    [conversations, harnessFilter, projectMap]
  );

  const archivedProjCount = useMemo(
    () =>
      projects.filter((p) => {
        if (p.status !== 'archived') return false;
        if (harnessFilter !== 'all') {
          const hs = (p.harnesses || []).map(normalizeHubHarness);
          if (!hs.includes(harnessFilter)) return false;
        }
        return true;
      }).length,
    [projects, harnessFilter]
  );

  const archivedConvProjectIds = useMemo(
    () => new Set(archivedHarnessConvs.map((c) => c.project_id).filter(Boolean) as string[]),
    [archivedHarnessConvs]
  );

  const quarantinedProjectsList = useMemo(
    () =>
      projects.filter((p) => {
        if (p.status !== 'quarantined') return false;
        if (harnessFilter !== 'all') {
          const hs = (p.harnesses || []).map(normalizeHubHarness);
          if (!hs.includes(harnessFilter)) return false;
        }
        return true;
      }),
    [projects, harnessFilter]
  );

  const quarantinedConvsList = useMemo(
    () =>
      conversations.filter((c) => {
        if ((c.status || 'active') !== 'quarantined') return false;
        if (harnessFilter !== 'all' && normalizeHubHarness(c.harness) !== harnessFilter) return false;
        return true;
      }),
    [conversations, harnessFilter]
  );

  const quarantinedConvProjectIds = useMemo(
    () => new Set(quarantinedConvsList.map((c) => c.project_id).filter(Boolean) as string[]),
    [quarantinedConvsList]
  );

  const archivedCount = archivedHarnessConvs.length > 0 ? archivedHarnessConvs.length : archivedProjCount;
  const quarantinedCount = quarantinedProjectsList.length + quarantinedConvsList.length;

  const handleSwitchSpace = (space: 'all' | 'project' | 'working' | 'archived' | 'inactive' | 'quarantined') => {
    setProjectFilter('all');
    setSelectedUids(new Set());
    setDeepHits(null);
    if (space === 'all') {
      setProjStatusFilter('non_archived');
      setRootFilter('all');
      setStatusFilter('active');
    } else if (space === 'project') {
      setProjStatusFilter('non_archived');
      setRootFilter('Project Directory');
      setStatusFilter('active');
    } else if (space === 'working') {
      setProjStatusFilter('non_archived');
      setRootFilter('Working Directory');
      setStatusFilter('active');
    } else if (space === 'archived') {
      setRootFilter('all');
      setProjStatusFilter('archived');
      setStatusFilter('archived');
    } else if (space === 'inactive') {
      setRootFilter('all');
      setProjStatusFilter('inactive');
      setStatusFilter('active');
    } else if (space === 'quarantined') {
      setRootFilter('all');
      setProjStatusFilter('quarantined');
      setStatusFilter('quarantined');
    }
  };

  const handleRestoreAllQuarantined = async () => {
    if (!quarantinedCount || busy || projActions.projSaving) return;
    setBusy(true);
    let restored = 0;
    try {
      if (quarantinedProjectsList.length > 0) {
        const ok = await projActions.runBatchProjectLifecycle(quarantinedProjectsList, 'restore');
        if (ok) restored += quarantinedProjectsList.length;
      }
      if (quarantinedConvsList.length > 0) {
        const res = await hubApi.batchConversations({
          uids: quarantinedConvsList.map((c) => c.uid),
          action: 'restore',
        });
        restored += res.succeeded || 0;
        onMutated?.(`已无损恢复隔离箱中的 ${restored} 项数据`, res.op_id, res.index);
      }
    } catch (err: any) {
      onMutated?.(`恢复失败: ${err?.message || err}`);
    } finally {
      setBusy(false);
    }
  };

  const filteredProjects = useMemo(() => {
    const gq = globalSearch.trim().toLowerCase();
    return projects.filter((p) => {
      if (rootFilter !== 'all' && p.root_group !== rootFilter) return false;
      if (catFilter !== 'all' && p.category !== catFilter) return false;
      if (collFilter !== 'all' && p.collection !== collFilter) return false;
      if (harnessFilter !== 'all') {
        const hs = (p.harnesses || []).map(normalizeHubHarness);
        if (!hs.includes(harnessFilter)) return false;
      }
      if (
        projStatusFilter === 'non_archived' &&
        (p.status === 'archived' || p.status === 'quarantined' || p.status === 'inactive')
      ) {
        return false;
      }
      if (projStatusFilter === 'archived') {
        const isArchivedProj = p.status === 'archived';
        const hasArchivedConvs = p.status !== 'inactive' && p.status !== 'quarantined' && archivedConvProjectIds.has(p.id);
        if (!isArchivedProj && !hasArchivedConvs) return false;
      } else if (projStatusFilter === 'quarantined') {
        if (p.status !== 'quarantined' && !quarantinedConvProjectIds.has(p.id)) return false;
      } else if (['active', 'temp', 'inactive'].includes(projStatusFilter) && p.status !== projStatusFilter) {
        return false;
      }
      if (gq) {
        const hay = [p.display_name, p.folder_name, p.path, p.category, p.collection, p.summary, (p.tags || []).join(' ')]
          .join(' ')
          .toLowerCase();
        // Keep project if its metadata matches OR if any of its conversations match
        if (!hay.includes(gq)) {
          const hasMatchingConv = conversations.some(
            (c) => c.project_id === p.id && `${c.title} ${c.preview}`.toLowerCase().includes(gq)
          );
          if (!hasMatchingConv) return false;
        }
      }
      return true;
    });
  }, [projects, conversations, rootFilter, catFilter, collFilter, harnessFilter, projStatusFilter, globalSearch, archivedConvProjectIds, quarantinedConvProjectIds]);

  const allowedProjectIds = useMemo(() => new Set(filteredProjects.map((p) => p.id)), [filteredProjects]);

  const baseFiltered = useMemo(() => {
    const q = (globalSearch + ' ' + deepQuery).trim().toLowerCase();
    const includeArchivedForInactive =
      (projStatusFilter === 'inactive' || projStatusFilter === 'archived') && statusFilter === 'active';
    return conversations.filter((c) => {
      const st = c.status || 'active';
      if (statusFilter === 'active') {
        if (st === 'archived') {
          if (!(includeArchivedForInactive && c.project_id && allowedProjectIds.has(c.project_id))) return false;
        } else if (st !== 'active') {
          return false;
        }
      }
      if (statusFilter === 'archived') {
        if (st !== 'archived') return false;
        if (projStatusFilter === 'archived' && c.project_id) {
          const parent = projectMap.get(c.project_id);
          if (parent && (parent.status === 'inactive' || parent.status === 'quarantined')) return false;
        }
      }
      if (statusFilter === 'quarantined' && st !== 'quarantined') return false;
      if (harnessFilter !== 'all' && normalizeHubHarness(c.harness) !== harnessFilter) return false;
      if (c.project_id && projectMap.has(c.project_id) && !allowedProjectIds.has(c.project_id)) return false;
      if (q && !`${c.title} ${c.preview} ${c.project_label} ${c.workspace_path}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [conversations, statusFilter, projStatusFilter, harnessFilter, globalSearch, deepQuery, projectMap, allowedProjectIds]);

  const { allProjectGroups, convsByProjectId, unassignedConvs } = useMemo(() => {
    const dir = sortDir === 'asc' ? 1 : -1;
    const isMirrorItem = (c: HubConversation) => Boolean(tokenMap[c.uid]?.is_mirror || /^\[(Codex|Cherry|Cherry Studio|CS|Antigravity|AG|Claude|Claude Code|CL|DeepSeek|DS|T3|T3 Code)\]\s*/i.test(c.title || ''));
    const compareConvs = (a: HubConversation, b: HubConversation) => {
      const ta = tokenMap[a.uid];
      const tb = tokenMap[b.uid];
      if (projSortBy === 'cost') return (((ta?.cost_cny || ta?.ref_cost_cny || 0) - (tb?.cost_cny || tb?.ref_cost_cny || 0)) * dir) || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'tokens') return (((ta?.total_tokens || ta?.ref_total_tokens || 0) - (tb?.total_tokens || tb?.ref_total_tokens || 0)) * dir) || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'cache') return (((ta?.cache_read_tokens || ta?.ref_cache_read_tokens || 0) - (tb?.cache_read_tokens || tb?.ref_cache_read_tokens || 0)) * dir) || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'ctx') return (((ta?.context_used_pct || ta?.ref_context_used_pct || 0) - (tb?.context_used_pct || tb?.ref_context_used_pct || 0)) * dir) || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'conv_name') return (a.title || '').localeCompare(b.title || '', 'zh-CN') * dir;
      if (projSortBy === 'project_name') {
        const cmp = (a.project_label || '').localeCompare(b.project_label || '', 'zh-CN') * dir;
        return cmp || (b.updated_ts || 0) - (a.updated_ts || 0);
      }
      // Default recent sort: always show original native conversations (with real telemetry) before synced mirror copies!
      const ma = isMirrorItem(a) ? 1 : 0;
      const mb = isMirrorItem(b) ? 1 : 0;
      if (ma !== mb) return ma - mb;
      return ((a.updated_ts || 0) - (b.updated_ts || 0)) * dir;
    };

    const aggMetrics = (convs: HubConversation[]) => {
      let totalCostCny = 0;
      let totalTokens = 0;
      let totalCacheTokens = 0;
      let maxCtxPct = 0;
      const countedOrigUids = new Set<string>();
      for (const c of convs) {
        const tk = tokenMap[c.uid];
        if (!tk || !(tk.total_tokens > 0)) continue;
        countedOrigUids.add(c.uid);
        totalCostCny += tk.cost_cny || 0;
        totalTokens += tk.total_tokens || 0;
        totalCacheTokens += tk.cache_read_tokens || 0;
        if ((tk.context_used_pct || 0) > maxCtxPct) maxCtxPct = tk.context_used_pct || 0;
      }
      // If a project has mirrors whose source conversation was archived (not in visible active list),
      // include each unique mirror_source_uid ONCE so the project header still shows real historical cost.
      for (const c of convs) {
        const tk = tokenMap[c.uid];
        if (!tk || tk.total_tokens > 0 || !tk.is_mirror || !tk.mirror_source_uid || !(tk.ref_total_tokens || 0)) continue;
        if (countedOrigUids.has(tk.mirror_source_uid)) continue;
        countedOrigUids.add(tk.mirror_source_uid);
        totalCostCny += tk.ref_cost_cny || 0;
        totalTokens += tk.ref_total_tokens || 0;
        totalCacheTokens += tk.ref_cache_read_tokens || 0;
        if ((tk.ref_context_used_pct || 0) > maxCtxPct) maxCtxPct = tk.ref_context_used_pct || 0;
      }
      return { totalCostCny, totalTokens, totalCacheTokens, maxCtxPct };
    };

    const compareGroups = (a: ProjectGroup, b: ProjectGroup) => {
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
      if (projSortBy === 'cost') return ((a.totalCostCny || 0) - (b.totalCostCny || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'tokens') return ((a.totalTokens || 0) - (b.totalTokens || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'cache') return ((a.totalCacheTokens || 0) - (b.totalCacheTokens || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'ctx') return ((a.maxCtxPct || 0) - (b.maxCtxPct || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'convs') return (a.conversations.length - b.conversations.length) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'project_name') return a.label.localeCompare(b.label, 'zh-CN') * dir;
      if (projSortBy === 'conv_name') {
        const fa = a.conversations[0]?.title || a.label;
        const fb = b.conversations[0]?.title || b.label;
        return fa.localeCompare(fb, 'zh-CN') * dir;
      }
      return (a.latestTs - b.latestTs) * dir;
    };

    const byPid = new Map<string, HubConversation[]>();
    const unassigned: HubConversation[] = [];
    for (const c of baseFiltered) {
      const pid = c.project_id || '';
      if (!pid) {
        unassigned.push(c);
        continue;
      }
      const arr = byPid.get(pid);
      if (arr) arr.push(c);
      else byPid.set(pid, [c]);
    }
    for (const arr of byPid.values()) arr.sort(compareConvs);
    unassigned.sort(compareConvs);

    const list: ProjectGroup[] = [];
    for (const [pid, convs] of byPid.entries()) {
      const p = projectMap.get(pid);
      const latestTs = Math.max(p?.last_activity_ts || 0, ...convs.map((c) => c.updated_ts || 0));
      list.push({
        id: pid,
        label: p ? p.display_name || p.folder_name : convs[0]?.project_label || pid,
        folderName: p?.folder_name || '',
        path: p?.path || convs[0]?.workspace_path || '',
        rootGroup: p?.root_group || '',
        pinned: Boolean(p?.pinned),
        harnesses: Array.from(new Set(convs.map((c) => normalizeHubHarness(c.harness)))),
        latestTs,
        conversations: convs,
        project: p,
        ...aggMetrics(convs),
      });
    }

    list.sort(compareGroups);

    if (unassigned.length > 0) {
      list.push({
        id: '__unassigned__',
        label: '独立对话 / 未关联项目',
        folderName: '',
        path: '',
        rootGroup: '',
        pinned: false,
        harnesses: Array.from(new Set(unassigned.map((c) => normalizeHubHarness(c.harness)))),
        latestTs: Math.max(0, ...unassigned.map((c) => c.updated_ts || 0)),
        conversations: unassigned,
        isUnassigned: true,
        ...aggMetrics(unassigned),
      });
    }
    return { allProjectGroups: list, convsByProjectId: byPid, unassignedConvs: unassigned };
  }, [baseFiltered, projectMap, projSortBy, sortDir, tokenMap]);

  // Left Sidebar includes ALL filtered projects (including 0-conversation projects!) + Unassigned
  const sidebarGroups = useMemo<ProjectGroup[]>(() => {
    const pq = projSearch.trim().toLowerCase();
    const dir = sortDir === 'asc' ? 1 : -1;
    const list: ProjectGroup[] = filteredProjects.map((p) => {
      const convs = convsByProjectId.get(p.id) || [];
      const harnesses =
        convs.length > 0
          ? Array.from(new Set(convs.map((c) => normalizeHubHarness(c.harness))))
          : (p.harnesses || []).map(normalizeHubHarness);
      let totalCostCny = 0;
      let totalTokens = 0;
      let totalCacheTokens = 0;
      let maxCtxPct = 0;
      for (const c of convs) {
        const tk = tokenMap[c.uid];
        if (!tk) continue;
        totalCostCny += tk.cost_cny || 0;
        totalTokens += tk.total_tokens || 0;
        totalCacheTokens += tk.cache_read_tokens || 0;
        if ((tk.context_used_pct || 0) > maxCtxPct) maxCtxPct = tk.context_used_pct || 0;
      }
      const latestTs = Math.max(p.last_activity_ts || 0, ...convs.map((c) => c.updated_ts || 0));
      return {
        id: p.id,
        label: p.display_name || p.folder_name,
        folderName: p.folder_name,
        path: p.path,
        rootGroup: p.root_group || '',
        pinned: Boolean(p.pinned),
        harnesses,
        latestTs,
        conversations: convs,
        project: p,
        totalCostCny,
        totalTokens,
        totalCacheTokens,
        maxCtxPct,
      };
    });

    list.sort((a, b) => {
      if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
      if (projSortBy === 'cost') return ((a.totalCostCny || 0) - (b.totalCostCny || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'tokens') return ((a.totalTokens || 0) - (b.totalTokens || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'cache') return ((a.totalCacheTokens || 0) - (b.totalCacheTokens || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'ctx') return ((a.maxCtxPct || 0) - (b.maxCtxPct || 0)) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'convs') return (a.conversations.length - b.conversations.length) * dir || b.latestTs - a.latestTs;
      if (projSortBy === 'project_name') return a.label.localeCompare(b.label, 'zh-CN') * dir;
      if (projSortBy === 'conv_name') {
        const fa = a.conversations[0]?.title || a.label;
        const fb = b.conversations[0]?.title || b.label;
        return fa.localeCompare(fb, 'zh-CN') * dir;
      }
      return (a.latestTs - b.latestTs) * dir;
    });

    if (unassignedConvs.length > 0) {
      list.push({
        id: '__unassigned__',
        label: '独立对话 / 未关联项目',
        folderName: '',
        path: '',
        rootGroup: '',
        pinned: false,
        harnesses: Array.from(new Set(unassignedConvs.map((c) => normalizeHubHarness(c.harness)))),
        latestTs: Math.max(0, ...unassignedConvs.map((c) => c.updated_ts || 0)),
        conversations: unassignedConvs,
        isUnassigned: true,
      });
    }

    if (!pq) return list;
    return list.filter((g) => `${g.label} ${g.folderName} ${g.path} ${g.rootGroup}`.toLowerCase().includes(pq));
  }, [filteredProjects, convsByProjectId, unassignedConvs, projSearch, projSortBy, sortDir, tokenMap]);

  const selectedProject = useMemo(
    () => (projectFilter !== 'all' && projectFilter !== '__unassigned__' ? projectMap.get(projectFilter) || null : null),
    [projectFilter, projectMap]
  );

  // Ordered selectable project IDs matching exact visual order in ProjectTreeSidebar (for Shift+Click range select)
  const orderedSelectableGroups = useMemo(() => {
    const base = sidebarGroups.filter((g) => !g.isUnassigned && g.project);
    const showSplit = projStatusFilter === 'non_archived' && rootFilter === 'all';
    if (!showSplit) return base;
    const isCode = (g: ProjectGroup) => {
      const rg = (g.rootGroup || '').toLowerCase();
      const pl = (g.path || '').toLowerCase();
      if (rg === 'project directory' || pl.includes('\\project directory\\')) return true;
      if (rg === 'working directory' || pl.includes('\\working directory\\')) return false;
      return g.project?.category === 'AI工具与开发' || g.project?.category === '自动化与爬虫';
    };
    return [...base.filter(isCode), ...base.filter((g) => !isCode(g))];
  }, [sidebarGroups, projStatusFilter, rootFilter]);

  useEffect(() => {
    setSelectedProjectIds((prev) => {
      if (prev.size === 0) return prev;
      let changed = false;
      const next = new Set<string>();
      for (const pid of prev) {
        if (projectMap.has(pid)) next.add(pid);
        else changed = true;
      }
      return changed ? next : prev;
    });
  }, [projectMap]);

  const toggleSelectProject = (pid: string, shiftKey = false) => {
    setSelectedProjectIds((prev) => {
      const next = new Set(prev);
      const visibleIds = orderedSelectableGroups.map((g) => g.id);
      if (shiftKey && lastClickedProjIdRef.current) {
        const a = visibleIds.indexOf(lastClickedProjIdRef.current);
        const b = visibleIds.indexOf(pid);
        if (a !== -1 && b !== -1) {
          const [s, e] = a <= b ? [a, b] : [b, a];
          for (let i = s; i <= e; i++) next.add(visibleIds[i]);
          return next;
        }
      }
      if (next.has(pid)) next.delete(pid);
      else next.add(pid);
      return next;
    });
    lastClickedProjIdRef.current = pid;
  };

  const selectedProjectsList = useMemo(
    () => Array.from(selectedProjectIds).map((id) => projectMap.get(id)).filter((p): p is HubProject => Boolean(p)),
    [selectedProjectIds, projectMap]
  );

  const handleBatchProjectAction = async (
    action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'restore'
  ) => {
    if (!selectedProjectsList.length) return;
    const ok = await projActions.runBatchProjectLifecycle(selectedProjectsList, action);
    if (ok) {
      setSelectedProjectIds(new Set());
      setProjSelectMode(false);
    }
  };

  const visibleGroups = useMemo(
    () => (projectFilter === 'all' ? allProjectGroups : allProjectGroups.filter((g) => g.id === projectFilter)),
    [allProjectGroups, projectFilter]
  );

  const filteredFlat = useMemo(() => {
    const arr =
      projectFilter === 'all'
        ? [...baseFiltered]
        : projectFilter === '__unassigned__'
          ? baseFiltered.filter((c) => !c.project_id)
          : baseFiltered.filter((c) => c.project_id === projectFilter);
    const dir = sortDir === 'asc' ? 1 : -1;
    arr.sort((a, b) => {
      const ta = tokenMap[a.uid];
      const tb = tokenMap[b.uid];
      if (projSortBy === 'cost') return ((ta?.cost_cny || 0) - (tb?.cost_cny || 0)) * dir || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'tokens') return ((ta?.total_tokens || 0) - (tb?.total_tokens || 0)) * dir || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'cache') return ((ta?.cache_read_tokens || 0) - (tb?.cache_read_tokens || 0)) * dir || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'ctx') return ((ta?.context_used_pct || 0) - (tb?.context_used_pct || 0)) * dir || (b.updated_ts || 0) - (a.updated_ts || 0);
      if (projSortBy === 'conv_name') return (a.title || '').localeCompare(b.title || '', 'zh-CN') * dir;
      if (projSortBy === 'project_name') {
        const cmp = (a.project_label || '').localeCompare(b.project_label || '', 'zh-CN') * dir;
        return cmp || (b.updated_ts || 0) - (a.updated_ts || 0);
      }
      return ((a.updated_ts || 0) - (b.updated_ts || 0)) * dir;
    });
    return arr;
  }, [baseFiltered, projectFilter, projSortBy, sortDir, tokenMap]);

  const visibleOrderedUids = useMemo(() => {
    if (deepHits !== null) return deepHits.map((h) => h.uid);
    if (viewMode === 'timeline') return filteredFlat.slice(0, 250).map((c) => c.uid);
    const out: string[] = [];
    for (const g of visibleGroups) {
      const isIso = projectFilter === g.id;
      if (!isIso && collapsedGroups[g.id]) continue;
      const slice = isIso || expandedLimits[g.id] ? g.conversations : g.conversations.slice(0, DEFAULT_GROUP_LIMIT);
      for (const c of slice) out.push(c.uid);
    }
    return out;
  }, [deepHits, viewMode, filteredFlat, visibleGroups, projectFilter, collapsedGroups, expandedLimits]);

  const allCollapsed = visibleGroups.length > 0 && visibleGroups.every((g) => Boolean(collapsedGroups[g.id]));
  const toggleAllGroups = () => {
    if (allCollapsed) setCollapsedGroups({});
    else {
      const next: Record<string, boolean> = {};
      for (const g of visibleGroups) next[g.id] = true;
      setCollapsedGroups(next);
    }
  };

  const toggleSelectUid = (uid: string, shiftKey = false) => {
    if (shiftKey && lastClickedUidRef.current) {
      const a = visibleOrderedUids.indexOf(lastClickedUidRef.current);
      const b = visibleOrderedUids.indexOf(uid);
      if (a !== -1 && b !== -1) {
        const [start, end] = a < b ? [a, b] : [b, a];
        setSelectedUids((prev) => {
          const next = new Set(prev);
          for (let i = start; i <= end; i++) next.add(visibleOrderedUids[i]);
          return next;
        });
        lastClickedUidRef.current = uid;
        return;
      }
    }
    setSelectedUids((prev) => {
      const next = new Set(prev);
      if (next.has(uid)) next.delete(uid);
      else next.add(uid);
      return next;
    });
    lastClickedUidRef.current = uid;
  };

  const toggleGroupSelection = (group: ProjectGroup) => {
    const uids = group.conversations.map((c) => c.uid);
    if (!uids.length) return;
    const allIn = uids.every((u) => selectedUids.has(u));
    setSelectedUids((prev) => {
      const next = new Set(prev);
      if (allIn) uids.forEach((u) => next.delete(u));
      else uids.forEach((u) => next.add(u));
      return next;
    });
  };

  const startDragConversations = (e: React.DragEvent, item: any) => {
    const uidsToDrag = selectedUids.has(item.uid) ? Array.from(selectedUids) : [item.uid];
    setDraggingUids(uidsToDrag);
    e.dataTransfer.effectAllowed = 'move';
    try {
      e.dataTransfer.setData('application/x-harness-convs', JSON.stringify(uidsToDrag));
      e.dataTransfer.setData('text/plain', `${uidsToDrag.length} conversations`);
    } catch {}
    const ghost = document.createElement('div');
    ghost.textContent =
      uidsToDrag.length > 1
        ? `移动 ${uidsToDrag.length} 条会话 → 拖到目标项目`
        : `移动：${String(item.title || '会话').slice(0, 26)}`;
    ghost.style.cssText =
      'position:fixed;top:-999px;left:-999px;padding:6px 12px;border-radius:10px;background:#0f172a;color:#fff;font-size:12px;font-weight:600;box-shadow:0 8px 24px rgba(0,0,0,0.28);pointer-events:none;white-space:nowrap;z-index:9999;';
    document.body.appendChild(ghost);
    try {
      e.dataTransfer.setDragImage(ghost, 14, 14);
    } catch {}
    setTimeout(() => ghost.remove(), 0);
  };

  const endDragConversations = () => {
    setDraggingUids([]);
    setDropTargetProjectId(null);
  };

  const handleDropOnProject = (e: React.DragEvent, targetProjectId: string) => {
    e.preventDefault();
    e.stopPropagation();
    setDropTargetProjectId(null);
    if (!targetProjectId || targetProjectId === '__unassigned__' || targetProjectId === 'all') {
      setDraggingUids([]);
      return;
    }
    let uids = draggingUids;
    if (!uids.length) {
      try {
        const raw = e.dataTransfer.getData('application/x-harness-convs');
        if (raw) uids = JSON.parse(raw);
      } catch {}
    }
    setDraggingUids([]);
    if (uids.length > 0) runBatchAction(uids, 'move', targetProjectId);
  };

  const renderRow = (item: any, compactNested = false) => {
    const isSelected = selectedUids.has(item.uid);
    return (
      <ConversationRow
        key={item.uid}
        item={item}
        compactNested={compactNested}
        tokenInfo={tokenMap[item.uid]}
        highlightMetric={projSortBy}
        isInline={inlineUid === item.uid}
        inlineDraft={inlineDraft}
        isSelected={isSelected}
        selectedCount={selectedUids.size}
        isBeingDragged={draggingUids.includes(item.uid)}
        busy={busy}
        isClickSuppressed={isClickSuppressed}
        onInlineDraftChange={setInlineDraft}
        onStartInlineRename={() => {
          setInlineUid(item.uid);
          setInlineDraft(item.title || '');
        }}
        onCommitInlineRename={() => commitInlineRename(item)}
        onCancelInlineRename={() => setInlineUid(null)}
        onToggleSelect={(shift) => toggleSelectUid(item.uid, shift)}
        onOpen={() => onOpenConversation(item.uid)}
        onContextMenu={(e) => openCtx(e, item)}
        onDragStart={(e) => startDragConversations(e, item)}
        onDragEnd={endDragConversations}
        onRequestMove={() => {
          const uids = isSelected && selectedUids.size > 1 ? Array.from(selectedUids) : [item.uid];
          setMovingUids(uids);
          setMovingTitleHint(uids.length > 1 ? `已选 ${uids.length} 条会话` : item.title);
          setMoveTargetId(item.project_id || projects[0]?.id || '');
        }}
        onLifecycle={(act) => runLifecycle(item, act)}
      />
    );
  };

  return (
    <div className="space-y-3.5 pb-16">
      {/* Unified Top Toolbar: Conversation View & Search + Global Project Operations */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex items-center p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs shrink-0">
          <button
            type="button"
            onClick={() => setViewMode('grouped')}
            className={`h-7 px-2.5 rounded-lg inline-flex items-center gap-1.5 font-medium transition ${
              viewMode === 'grouped'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <TreeStructure size={14} weight={viewMode === 'grouped' ? 'fill' : 'duotone'} />
            <span>项目分组树</span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode('timeline')}
            className={`h-7 px-2.5 rounded-lg inline-flex items-center gap-1.5 font-medium transition ${
              viewMode === 'timeline'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <ListBullets size={14} weight={viewMode === 'timeline' ? 'bold' : 'regular'} />
            <span>时间线</span>
          </button>
        </div>

        <select
          value={statusFilter}
          onChange={(e) => {
            const val = e.target.value as 'active' | 'archived' | 'quarantined' | 'all';
            setStatusFilter(val);
            if (val === 'archived') {
              setProjStatusFilter('archived');
              setRootFilter('all');
              setProjectFilter('all');
            } else if (val === 'quarantined') {
              setProjStatusFilter('quarantined');
              setRootFilter('all');
              setProjectFilter('all');
            } else if (val === 'active' && (projStatusFilter === 'archived' || projStatusFilter === 'quarantined')) {
              setProjStatusFilter('non_archived');
            }
            setDeepHits(null);
            setSelectedUids(new Set());
          }}
          className="h-9 px-2.5 rounded-xl text-xs bg-[var(--bg-surface)] border border-[var(--border-subtle)] outline-none shrink-0"
        >
          <option value="active">正常会话</option>
          <option value="archived">已归档会话</option>
          <option value="quarantined">已隔离会话</option>
          <option value="all">全部会话</option>
        </select>

        {/* Multi-dimensional Sort Selector + Asc/Desc Toggle */}
        <div className="inline-flex items-center rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] overflow-hidden shrink-0 h-9">
          <span className="pl-2.5 pr-1 text-[var(--ink-muted)] inline-flex items-center">
            <SortAscending size={13} />
          </span>
          <select
            value={projSortBy}
            onChange={(e) => handleSortFieldChange(e.target.value as SortField)}
            title="切换项目与会话的排序维度"
            className="h-full pr-2 text-xs bg-transparent outline-none text-[var(--ink-primary)] cursor-pointer"
          >
            <option value="recent">按最近活跃</option>
            <option value="cost">按费用消耗 (¥)</option>
            <option value="tokens">按 Token 消耗</option>
            <option value="cache">按缓存读取</option>
            <option value="ctx">按上下文占比</option>
            <option value="project_name">按项目名称</option>
            <option value="conv_name">按会话名称</option>
            <option value="convs">按会话数量</option>
          </select>
          <button
            type="button"
            onClick={() => setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'))}
            title={sortDir === 'desc' ? '当前降序（从高到低），点击切换升序' : '当前升序（从低到高），点击切换降序'}
            className="h-full px-2 border-l border-[var(--border-subtle)] text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] inline-flex items-center gap-0.5 text-[11px] font-medium transition"
          >
            {sortDir === 'desc' ? <ArrowDown size={12} weight="bold" /> : <ArrowUp size={12} weight="bold" />}
            <span>{sortDir === 'desc' ? '降序' : '升序'}</span>
          </button>
        </div>

        <div className="relative flex-1 min-w-[200px]">
          <MagnifyingGlass size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
          <input
            value={deepQuery}
            onChange={(e) => {
              setDeepQuery(e.target.value);
              if (!e.target.value) setDeepHits(null);
            }}
            onKeyDown={(e) => e.key === 'Enter' && runDeepSearch()}
            placeholder="过滤标题或项目，或回车穿透三端 SQLite 深搜正文…"
            className="w-full h-9 pl-8 pr-20 rounded-xl text-xs bg-[var(--bg-surface)] border border-[var(--border-subtle)] outline-none focus:border-[var(--border-strong)]"
          />
          <button
            type="button"
            onClick={runDeepSearch}
            className="absolute right-1.5 top-1/2 -translate-y-1/2 h-6 px-2.5 rounded-lg text-[11px] font-medium btn-secondary"
          >
            {searching ? '搜索中…' : '全库深搜'}
          </button>
        </div>

        {/* Workspace-level Project Management Buttons (merged from ProjectsView) */}
        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          {viewMode === 'grouped' && deepHits === null && visibleGroups.length > 1 && (
            <button type="button" onClick={toggleAllGroups} className="h-9 px-2.5 rounded-xl text-xs btn-secondary">
              {allCollapsed ? '全部展开' : '全部折叠'}
            </button>
          )}
          {!(hubIndex?.stats as any)?.cloud_vault && (
            <button
              type="button"
              onClick={openRootsModal}
              className="btn-secondary h-9 px-2.5 rounded-xl text-xs font-medium inline-flex items-center gap-1"
              title="修改当前电脑要扫描监控的工作区根目录（例如只扫描 F:\Harness）"
            >
              <FolderSimple size={14} /> <span className="hidden xl:inline">扫描目录</span>
            </button>
          )}
          <button
            type="button"
            onClick={projActions.openRootRelocate}
            className="btn-secondary h-9 px-2.5 rounded-xl text-xs font-medium inline-flex items-center gap-1"
            title="批量修改总目录名（例如将 E:\cherry project 改为 E:\gemini project）并同步三端数据库"
          >
            <Folders size={14} /> <span className="hidden xl:inline">改总目录</span>
          </button>
          <button
            type="button"
            onClick={() => projActions.openMergeModal()}
            className="btn-secondary h-9 px-2.5 rounded-xl text-xs font-medium inline-flex items-center gap-1"
            title="无损合并两个项目的磁盘文件夹与三端全部会话"
          >
            <GitMerge size={14} /> <span className="hidden xl:inline">合并项目</span>
          </button>
          <button
            type="button"
            onClick={projActions.previewAutoName}
            className="btn-secondary h-9 px-2.5 rounded-xl text-xs font-medium inline-flex items-center gap-1"
            title="基于三端历史对话自动生成项目虚拟别名"
          >
            <Sparkle size={14} /> <span className="hidden xl:inline">智能命名</span>
          </button>
          <button
            type="button"
            onClick={projActions.openCreate}
            className="btn-primary h-9 px-3 rounded-xl text-xs font-medium inline-flex items-center gap-1"
          >
            <Plus size={14} weight="bold" /> 新建项目
          </button>
        </div>
      </div>

      {/* Interaction Hint Bar */}
      <div
        className={`px-3.5 py-1.5 rounded-xl text-[11px] flex items-center justify-between gap-2 transition ${
          draggingUids.length > 0
            ? 'bg-sky-500/12 text-sky-800 dark:text-sky-200 border border-sky-500/35 font-medium'
            : 'bg-[var(--bg-subtle)]/55 text-[var(--ink-muted)]'
        }`}
      >
        <span>
          {draggingUids.length > 0
            ? `正在拖拽 ${draggingUids.length} 条会话 — 请松开到左侧「Projects」任意目标项目上完成无损移动`
            : '左侧项目悬浮或右键可直接改名/改路径/合并/归档/隔离/删除；右侧空白或列表按住左键可拉框多选，拖动 ⋮⋮ 手柄移动会话'}
        </span>
        {selectedUids.size > 0 && (
          <span className="font-semibold text-sky-600 dark:text-sky-400 shrink-0">已选 {selectedUids.size} 条</span>
        )}
      </div>

      {deepHits !== null && (
        <div className="surface-subtle rounded-xl px-4 py-2.5 flex items-center justify-between text-xs">
          <span>
            全库深搜命中 <strong>{deepHits.length}</strong> 条对话（覆盖 Antigravity / Codex / DeepSeek / T3 Code 正文）
          </span>
          <button
            type="button"
            onClick={() => setDeepHits(null)}
            className="inline-flex items-center gap-1 text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
          >
            <X size={13} /> 返回列表
          </button>
        </div>
      )}

      {/* Main Split: Left Projects Navigator (with Hover Quick Bar & Context Menu) + Right Unified Workbench */}
      <div className="grid grid-cols-1 lg:grid-cols-[296px_minmax(0,1fr)] gap-4 items-start">
        <ProjectTreeSidebar
          totalProjectCount={filteredProjects.length}
          allProjectsTotal={projects.length}
          inactiveCount={projects.filter((p) => p.status === 'inactive').length}
          archivedCount={archivedCount}
          quarantinedCount={quarantinedCount}
          totalConvCount={baseFiltered.length}
          sidebarGroups={sidebarGroups}
          projectFilter={projectFilter}
          projSearch={projSearch}
          draggingCount={draggingUids.length}
          dropTargetProjectId={dropTargetProjectId}
          roots={roots}
          categories={categories}
          collections={collections}
          rootFilter={rootFilter}
          catFilter={catFilter}
          collFilter={collFilter}
          projStatusFilter={projStatusFilter}
          projSortBy={projSortBy}
          onRootFilterChange={setRootFilter}
          onCatFilterChange={setCatFilter}
          onCollFilterChange={setCollFilter}
          onProjStatusFilterChange={setProjStatusFilter}
          onProjSortByChange={handleSortFieldChange}
          onSwitchSpace={handleSwitchSpace}
          inlineRenameProjId={projActions.inlineRenameProjId}
          inlineProjDraft={projActions.inlineProjDraft}
          projSaving={projActions.projSaving}
          onInlineProjDraftChange={projActions.setInlineProjDraft}
          onStartInlineProjectRename={(p) => {
            setProjCtxMenu(null);
            projActions.startInlineProjectRename(p);
          }}
          onCommitInlineProjectRename={projActions.commitInlineProjectRename}
          onCancelInlineProjectRename={() => projActions.setInlineRenameProjId(null)}
          onOpenProjectCtxMenu={openProjectCtxMenu}
          onOpenRelocate={(p) => {
            setProjCtxMenu(null);
            projActions.openRelocate(p);
          }}
          onOpenMerge={(p) => {
            setProjCtxMenu(null);
            projActions.openMergeModal(p);
          }}
          onProjectLifecycle={(p, act) => {
            setProjCtxMenu(null);
            projActions.runProjectLifecycle(p, act);
          }}
          onOpenLifecycleModal={(kind, p) => {
            setProjCtxMenu(null);
            projActions.openLifecycleModal(kind, p);
          }}
          projSelectMode={projSelectMode}
          selectedProjectIds={selectedProjectIds}
          onToggleProjSelectMode={() => {
            setProjSelectMode((v) => {
              if (v) setSelectedProjectIds(new Set());
              return !v;
            });
          }}
          onToggleSelectProject={toggleSelectProject}
          onSelectAllVisibleProjects={() =>
            setSelectedProjectIds(new Set(orderedSelectableGroups.map((g) => g.id)))
          }
          onSelectEmptyVisibleProjects={() =>
            setSelectedProjectIds(
              new Set(orderedSelectableGroups.filter((g) => g.conversations.length === 0).map((g) => g.id))
            )
          }
          onClearSelectedProjects={() => {
            setSelectedProjectIds(new Set());
            setProjSelectMode(false);
          }}
          onProjSearchChange={setProjSearch}
          onSelectProject={(pid) => {
            setProjectFilter(pid);
            setDeepHits(null);
            if (pid !== 'all') setCollapsedGroups((prev) => ({ ...prev, [pid]: false }));
          }}
          onDragOverProject={setDropTargetProjectId}
          onDropOnProject={handleDropOnProject}
        />

        <div
          ref={listContainerRef}
          className={`min-w-0 space-y-3 select-none ${marquee ? 'pointer-events-none' : ''}`}
        >
          {/* Archive Space Banner */}
          {projStatusFilter === 'archived' && deepHits === null && (
            <div className="rounded-2xl border border-teal-500/25 bg-teal-500/[0.06] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <FolderMinus size={15} weight="duotone" className="text-teal-600 dark:text-teal-400 shrink-0" />
                <span className="text-[var(--ink-secondary)]">
                  <strong className="text-[var(--ink-primary)]">Harness 原生归档箱</strong>
                  {' · '}集中展示 Antigravity / Codex / DeepSeek / T3 Code 中已归档的会话与项目（共{' '}
                  <strong className="font-mono">{baseFiltered.length}</strong> 条归档会话），悬浮或勾选可一键取消归档
                </span>
              </div>
              <button
                type="button"
                onClick={() => handleSwitchSpace('all')}
                className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] shrink-0"
              >
                返回活跃项目
              </button>
            </div>
          )}

          {/* Quarantine Box Banner & Isolated Projects */}
          {(projStatusFilter === 'quarantined' || statusFilter === 'quarantined') && deepHits === null && (
            <div className="space-y-2.5">
              <div className="rounded-2xl border border-rose-500/25 bg-rose-500/[0.06] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-2 min-w-0">
                  <ShieldWarning size={16} weight="duotone" className="text-rose-600 dark:text-rose-400 shrink-0" />
                  <span className="text-[var(--ink-secondary)]">
                    <strong className="text-[var(--ink-primary)]">安全隔离箱</strong>
                    {' · '}已隔离项目 <strong className="font-mono">{quarantinedProjectsList.length}</strong> 个、会话{' '}
                    <strong className="font-mono">{quarantinedConvsList.length}</strong> 条，均保留完整原记录，支持随时一键无损恢复
                  </span>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  {quarantinedCount > 0 && (
                    <button
                      type="button"
                      disabled={busy || projActions.projSaving}
                      onClick={handleRestoreAllQuarantined}
                      className="h-7 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
                    >
                      <ArrowCounterClockwise size={12} /> 一键全部恢复
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => handleSwitchSpace('all')}
                    className="btn-secondary h-7 px-2.5 rounded-lg text-[11px]"
                  >
                    返回活跃项目
                  </button>
                </div>
              </div>

              {quarantinedProjectsList.length > 0 && projectFilter === 'all' && (
                <div className="surface-card rounded-2xl overflow-hidden">
                  <div className="px-4 py-2.5 border-b border-[var(--border-subtle)] bg-rose-500/[0.04] flex items-center justify-between text-xs">
                    <span className="font-semibold inline-flex items-center gap-1.5">
                      <Archive size={14} weight="duotone" className="text-rose-600 dark:text-rose-400" />
                      已隔离的项目（{quarantinedProjectsList.length}）
                    </span>
                    <span className="text-[11px] text-[var(--ink-muted)]">独立于下方隔离会话列表，可直接恢复目录与记录</span>
                  </div>
                  <div className="divide-y divide-[var(--border-subtle)]">
                    {quarantinedProjectsList.map((qp) => (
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
                            disabled={projActions.projSaving}
                            onClick={() => projActions.runProjectLifecycle(qp, 'restore')}
                            className="h-7 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
                          >
                            <ArrowCounterClockwise size={12} /> 无损恢复
                          </button>
                          <button
                            type="button"
                            disabled={projActions.projSaving}
                            onClick={() => projActions.openLifecycleModal('delete', qp)}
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
          )}

          {/* Focused Project Action Banner (when a specific project is selected) */}
          {selectedProject && deepHits === null && (
            <SelectedProjectBanner
              project={selectedProject}
              convCount={(convsByProjectId.get(selectedProject.id) || []).length}
              saving={projActions.projSaving}
              onClearSelection={() => setProjectFilter('all')}
              onOpenEdit={projActions.openEdit}
              onOpenRelocate={projActions.openRelocate}
              onOpenMerge={projActions.openMergeModal}
              onTogglePin={projActions.togglePinProject}
              onJumpToGit={(pid) => onJumpToGit?.(pid)}
              onJumpToMemory={(pid) => onJumpToMemory?.(pid)}
              onBatchSyncProject={projActions.batchSyncProject}
              onProjectLifecycle={(p, act) => projActions.runProjectLifecycle(p, act)}
              onOpenLifecycleModal={projActions.openLifecycleModal}
              onNotify={(msg) => notifyMutated(msg)}
            />
          )}

          {deepHits !== null ? (
            <div className="surface-card rounded-2xl overflow-hidden divide-y divide-[var(--border-subtle)]">
              {deepHits.length === 0 ? (
                <div className="p-10 text-center text-xs text-[var(--ink-muted)]">未检索到匹配的对话正文</div>
              ) : (
                deepHits.map((item) => renderRow(item, false))
              )}
            </div>
          ) : viewMode === 'timeline' ? (
            <div className="surface-card rounded-2xl overflow-hidden divide-y divide-[var(--border-subtle)]">
              {filteredFlat.length === 0 ? (
                <div className="p-10 text-center text-xs text-[var(--ink-muted)]">
                  {selectedProject ? '该项目下暂无匹配对话（可将其他项目的会话拖拽到左侧此项目）' : '当前筛选下暂无对话记录'}
                </div>
              ) : (
                filteredFlat.slice(0, 250).map((item) => renderRow(item, false))
              )}
            </div>
          ) : visibleGroups.length === 0 ? (
            <div className="surface-card rounded-2xl p-10 text-center text-xs text-[var(--ink-muted)]">
              {selectedProject ? '该项目下尚无关联对话（可从左侧或其他项目拖拽会话到此项目）' : '当前筛选下暂无对话记录'}
            </div>
          ) : (
            <div className="space-y-2.5">
              {visibleGroups.map((group) => {
                const isIsolated = projectFilter === group.id;
                const isCollapsed = !isIsolated && Boolean(collapsedGroups[group.id]);
                const displayedConvs =
                  isIsolated || expandedLimits[group.id]
                    ? group.conversations
                    : group.conversations.slice(0, DEFAULT_GROUP_LIMIT);
                const hiddenCount = group.conversations.length - displayedConvs.length;
                const groupSelectedCount = group.conversations.filter((c) => selectedUids.has(c.uid)).length;
                const allGroupSelected =
                  group.conversations.length > 0 && groupSelectedCount === group.conversations.length;
                const someGroupSelected = groupSelectedCount > 0 && !allGroupSelected;
                const canDrop = !group.isUnassigned;
                const isHeaderDropOver = dropTargetProjectId === `hdr:${group.id}`;
                const groupProj = group.project;

                return (
                  <section
                    key={group.id}
                    className={`surface-card rounded-2xl overflow-hidden transition ${
                      isHeaderDropOver ? 'ring-2 ring-sky-500' : ''
                    }`}
                  >
                    <div
                      data-no-marquee="1"
                      onDragOver={(e) => {
                        if (!canDrop) return;
                        e.preventDefault();
                        e.dataTransfer.dropEffect = 'move';
                        if (dropTargetProjectId !== `hdr:${group.id}`) setDropTargetProjectId(`hdr:${group.id}`);
                      }}
                      onDragLeave={() => {
                        if (dropTargetProjectId === `hdr:${group.id}`) setDropTargetProjectId(null);
                      }}
                      onDrop={(e) => canDrop && handleDropOnProject(e, group.id)}
                      onContextMenu={(e) => {
                        if (groupProj) openProjectCtxMenu(e, groupProj);
                      }}
                      onClick={() =>
                        !isIsolated && setCollapsedGroups((prev) => ({ ...prev, [group.id]: !prev[group.id] }))
                      }
                      className={`px-3 py-2.5 flex items-center justify-between gap-3 transition ${
                        isHeaderDropOver
                          ? 'bg-sky-500/15'
                          : 'bg-[var(--bg-subtle)]/55 hover:bg-[var(--bg-subtle)]/90'
                      } ${isIsolated ? '' : 'cursor-pointer'}`}
                    >
                      <div className="flex items-center gap-2 min-w-0 flex-1">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            toggleGroupSelection(group);
                          }}
                          title="全选 / 取消全选此项目下的会话"
                          className={`shrink-0 transition ${
                            allGroupSelected || someGroupSelected
                              ? 'text-sky-600 dark:text-sky-400'
                              : 'text-[var(--ink-muted)]/60 hover:text-[var(--ink-primary)]'
                          }`}
                        >
                          {allGroupSelected ? (
                            <CheckSquare size={15} weight="fill" />
                          ) : someGroupSelected ? (
                            <MinusSquare size={15} weight="fill" />
                          ) : (
                            <Square size={15} />
                          )}
                        </button>
                        {!isIsolated && (
                          <span className="text-[var(--ink-muted)] shrink-0">
                            {isCollapsed ? <CaretRight size={13} weight="bold" /> : <CaretDown size={13} weight="bold" />}
                          </span>
                        )}
                        {group.isUnassigned ? (
                          <Tray size={15} weight="duotone" className="text-[var(--ink-secondary)] shrink-0" />
                        ) : (
                          <FolderOpen size={15} weight="duotone" className="text-[var(--ink-secondary)] shrink-0" />
                        )}
                        {group.pinned && <PushPin size={12} weight="fill" className="text-amber-500 shrink-0" />}
                        <span className="text-[13px] font-semibold tracking-tight truncate">{group.label}</span>
                        {groupProj?.is_git && (
                          <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 shrink-0">
                            git
                          </span>
                        )}
                        {group.path && (
                          <span className="hidden sm:inline text-[11px] font-mono text-[var(--ink-muted)] truncate">
                            {group.path}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-2 shrink-0" onClick={(e) => e.stopPropagation()}>
                        {isHeaderDropOver ? (
                          <span className="text-[11px] font-semibold px-2 py-0.5 rounded-md bg-sky-600 text-white">
                            松开移入 {draggingUids.length || 1} 条会话
                          </span>
                        ) : (
                          <>
                            {(group.totalTokens || 0) > 0 && (
                              <div className="hidden lg:flex items-center gap-1 font-mono text-[10.5px] tabular-nums">
                                {projSortBy === 'cache' && (
                                  <span className="px-1.5 py-0.5 rounded-md bg-violet-500/15 text-violet-700 dark:text-violet-300 font-semibold">
                                    缓 {fmtTokens(group.totalCacheTokens || 0)}
                                  </span>
                                )}
                                {(projSortBy === 'tokens' || projSortBy === 'cost') && (
                                  <span className="px-1.5 py-0.5 rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--ink-secondary)]">
                                    {fmtTokens(group.totalTokens || 0)}
                                  </span>
                                )}
                                <span
                                  className={`px-1.5 py-0.5 rounded-md ${
                                    projSortBy === 'cost'
                                      ? 'bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 font-bold'
                                      : 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 font-medium'
                                  }`}
                                >
                                  {fmtMoney(group.totalCostCny || 0, 0, 'CNY')}
                                </span>
                              </div>
                            )}
                            <span className="flex items-center gap-1">
                              {group.harnesses.map((h) => (
                                <span
                                  key={h}
                                  className={`w-1.5 h-1.5 rounded-full ${
                                    HARNESS_META[h as HarnessId]?.dotColor || 'bg-slate-400'
                                  }`}
                                  title={HARNESS_META[h as HarnessId]?.name || h}
                                />
                              ))}
                            </span>
                            <span className="text-[11px] font-mono tabular-nums px-1.5 py-0.5 rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--ink-secondary)]">
                              {group.conversations.length} 条
                            </span>
                            <span className="text-[11px] font-mono text-[var(--ink-muted)] tabular-nums w-8 text-right">
                              {group.latestTs ? fmtRelTime(group.latestTs) : ''}
                            </span>
                            <button
                              type="button"
                              onClick={() => setProjectFilter(isIsolated ? 'all' : group.id)}
                              className="text-[11px] px-2 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] hover:border-[var(--border-strong)] transition"
                            >
                              {isIsolated ? '看全部' : '管理此项'}
                            </button>
                            {groupProj && (
                              <button
                                type="button"
                                onClick={(e) => openProjectCtxMenu(e, groupProj)}
                                title="项目操作菜单（改名/改路径/合并/归档/隔离/删除）"
                                className="w-6 h-6 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] hover:border-[var(--border-strong)] inline-flex items-center justify-center transition"
                              >
                                <DotsThree size={14} weight="bold" />
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    </div>

                    {!isCollapsed && (
                      <div className="divide-y divide-[var(--border-subtle)]/65 border-t border-[var(--border-subtle)]/80">
                        {displayedConvs.map((item) => renderRow(item, true))}
                        {hiddenCount > 0 && (
                          <button
                            type="button"
                            onClick={() => setExpandedLimits((prev) => ({ ...prev, [group.id]: true }))}
                            className="w-full pl-9 pr-4 py-2 text-left text-[11.5px] font-medium text-sky-600 dark:text-sky-400 hover:bg-[var(--bg-subtle)]/60 transition"
                          >
                            展开其余 {hiddenCount} 条会话…
                          </button>
                        )}
                      </div>
                    )}
                  </section>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Rubber-band Selection Marquee Overlay */}
      {marquee && (
        <div
          style={{
            left: marquee.x1,
            top: marquee.y1,
            width: Math.max(2, marquee.x2 - marquee.x1),
            height: Math.max(2, marquee.y2 - marquee.y1),
          }}
          className="fixed z-40 pointer-events-none rounded-md border-[1.5px] border-sky-500 bg-sky-500/12 shadow-xs"
        />
      )}

      <BatchActionBar
        selectedCount={selectedUids.size}
        visibleCount={visibleOrderedUids.length}
        statusFilter={statusFilter}
        busy={busy}
        onSelectAll={() => setSelectedUids(new Set(visibleOrderedUids))}
        onClear={() => setSelectedUids(new Set())}
        onDragStart={(e) => {
          const first = conversations.find((c) => selectedUids.has(c.uid));
          if (first) startDragConversations(e, first);
        }}
        onDragEnd={endDragConversations}
        onOpenMoveModal={() => {
          const uids = Array.from(selectedUids);
          setMovingUids(uids);
          setMovingTitleHint(`已选 ${uids.length} 条会话`);
          setMoveTargetId(projects[0]?.id || '');
        }}
        onBatchAction={(act) => runBatchAction(Array.from(selectedUids), act)}
      />

      {/* Floating Multi-Select Project Action Bar */}
      {selectedProjectsList.length > 0 && selectedUids.size === 0 && (
        <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-40 px-4 py-2.5 rounded-2xl bg-[var(--ink-primary)] text-[var(--bg-surface)] shadow-2xl border border-white/15 flex flex-wrap items-center gap-2 text-xs">
          <span className="font-semibold inline-flex items-center gap-1.5 pr-2 border-r border-white/20">
            <CheckSquare size={15} weight="fill" className="text-indigo-400" />
            已选 <strong className="tabular-nums">{selectedProjectsList.length}</strong> 个项目
            <span className="text-[10.5px] opacity-75 font-mono">
              ({selectedProjectsList.reduce((acc, p) => acc + (p.conversation_count || 0), 0)} 话)
            </span>
          </span>

          <button
            type="button"
            disabled={projActions.projSaving}
            onClick={() => setSelectedProjectIds(new Set(orderedSelectableGroups.map((g) => g.id)))}
            className="px-2 py-1 rounded-lg bg-white/10 hover:bg-white/20 transition"
          >
            全选({orderedSelectableGroups.length})
          </button>

          {selectedProjectsList.some((p) => p.status === 'inactive') && (
            <button
              type="button"
              disabled={projActions.projSaving}
              onClick={() => handleBatchProjectAction('wake')}
              className="px-2.5 py-1 rounded-lg bg-emerald-500 hover:bg-emerald-600 text-white font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
            >
              <ArrowCounterClockwise size={13} /> 批量唤醒
            </button>
          )}

          {selectedProjectsList.some((p) => p.status !== 'inactive' && p.status !== 'quarantined') && (
            <button
              type="button"
              disabled={projActions.projSaving}
              onClick={() => handleBatchProjectAction('sleep')}
              className="px-2.5 py-1 rounded-lg bg-indigo-500 hover:bg-indigo-600 text-white font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
            >
              <Moon size={13} /> 批量休眠
            </button>
          )}

          {selectedProjectsList.some((p) => p.status !== 'archived' && p.status !== 'inactive') && (
            <button
              type="button"
              disabled={projActions.projSaving}
              onClick={() => handleBatchProjectAction('archive')}
              className="px-2.5 py-1 rounded-lg bg-white/15 hover:bg-white/25 inline-flex items-center gap-1 transition disabled:opacity-50"
            >
              <FolderMinus size={13} /> 归档
            </button>
          )}

          {selectedProjectsList.some((p) => p.status === 'quarantined') && (
            <button
              type="button"
              disabled={projActions.projSaving}
              onClick={() => handleBatchProjectAction('restore')}
              className="px-2.5 py-1 rounded-lg bg-emerald-500 hover:bg-emerald-600 text-white inline-flex items-center gap-1 transition disabled:opacity-50"
            >
              <ArrowCounterClockwise size={13} /> 恢复
            </button>
          )}

          <button
            type="button"
            disabled={projActions.projSaving}
            onClick={() => projActions.openLifecycleModal('quarantine', selectedProjectsList)}
            className="px-2.5 py-1 rounded-lg bg-amber-500/85 hover:bg-amber-600 text-white inline-flex items-center gap-1 transition disabled:opacity-50"
          >
            <Archive size={13} /> 隔离
          </button>

          <button
            type="button"
            disabled={projActions.projSaving}
            onClick={() => projActions.openLifecycleModal('delete', selectedProjectsList)}
            className="px-2.5 py-1 rounded-lg bg-rose-500/85 hover:bg-rose-600 text-white inline-flex items-center gap-1 transition disabled:opacity-50"
          >
            <Trash size={13} /> 安全删除
          </button>

          <button
            type="button"
            disabled={projActions.projSaving}
            onClick={() => projActions.openLifecycleModal('purge', selectedProjectsList)}
            title="永久删除选中项目的磁盘文件夹及三端会话记录（不可撤销）"
            className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-semibold inline-flex items-center gap-1 shadow-sm transition disabled:opacity-50"
          >
            <Trash size={13} weight="fill" /> 彻底删除
          </button>

          <button
            type="button"
            onClick={() => {
              setSelectedProjectIds(new Set());
              setProjSelectMode(false);
            }}
            className="p-1 rounded-lg hover:bg-white/15 opacity-75 hover:opacity-100"
            title="清空多选项目"
          >
            <X size={14} />
          </button>
        </div>
      )}

      <MoveConversationsModal
        movingUids={movingUids}
        titleHint={movingTitleHint}
        moveTargetId={moveTargetId}
        projects={projects}
        busy={busy}
        onTargetChange={setMoveTargetId}
        onClose={() => setMovingUids(null)}
        onConfirm={() => movingUids && runBatchAction(movingUids, 'move', moveTargetId)}
      />

      <ConversationContextMenu
        ctxMenu={ctxMenu}
        selectedUids={selectedUids}
        onStartRename={(it) => {
          setCtxMenu(null);
          setInlineUid(it.uid);
          setInlineDraft(it.title || '');
        }}
        onRequestMove={(uids, hint, defProj) => {
          setCtxMenu(null);
          setMovingUids(uids);
          setMovingTitleHint(hint);
          setMoveTargetId(defProj || projects[0]?.id || '');
        }}
        onOpenConv={(uid) => {
          setCtxMenu(null);
          onOpenConversation(uid);
        }}
        onSingleLifecycle={runLifecycle}
        onBatchLifecycle={(uids, act) => runBatchAction(uids, act)}
      />

      <ProjectContextMenu
        ctxMenu={projCtxMenu}
        onClose={() => setProjCtxMenu(null)}
        onStartInlineProjectRename={(p) => {
          setProjCtxMenu(null);
          projActions.startInlineProjectRename(p);
        }}
        onOpenEdit={projActions.openEdit}
        onOpenRelocate={projActions.openRelocate}
        onOpenMerge={projActions.openMergeModal}
        onTogglePin={(p) => {
          setProjCtxMenu(null);
          projActions.togglePinProject(p);
        }}
        onJumpToGit={(pid) => onJumpToGit?.(pid)}
        onJumpToMemory={(pid) => onJumpToMemory?.(pid)}
        onBatchSyncProject={projActions.batchSyncProject}
        onProjectLifecycle={(p, act) => {
          setProjCtxMenu(null);
          projActions.runProjectLifecycle(p, act);
        }}
        onOpenLifecycleModal={projActions.openLifecycleModal}
        onNotify={(msg) => notifyMutated(msg)}
      />

      <ProjectModals actions={projActions} projects={projects} categories={categories} hubConfig={hubConfig} />

      {rootsModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => !savingRoots && setRootsModalOpen(false)} />
          <div className="relative w-full max-w-lg surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold flex items-center gap-2">
                <FolderSimple size={16} />
                <span>配置当前电脑的扫描根目录</span>
              </h3>
              <button onClick={() => !savingRoots && setRootsModalOpen(false)} className="text-[var(--ink-muted)]">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <p className="text-[var(--ink-secondary)] leading-relaxed">
                仅扫描下列目录中的项目（支持一键点 × 移除不需要的盘符，或新增工作区目录，每行一个路径）。
              </p>
              {parsedRootsDraft.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {parsedRootsDraft.map((rp) => (
                    <span
                      key={rp}
                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] font-mono text-[11px]"
                    >
                      <span>{rp}</span>
                      <button
                        type="button"
                        onClick={() => setRootsDraft(parsedRootsDraft.filter((x) => x !== rp).join('\n'))}
                        className="text-[var(--ink-muted)] hover:text-rose-500"
                        title="移除此目录"
                      >
                        <X size={12} />
                      </button>
                    </span>
                  ))}
                </div>
              )}
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">工作区根目录列表（每行一个路径）</label>
                <textarea
                  rows={4}
                  value={rootsDraft}
                  onChange={(e) => setRootsDraft(e.target.value)}
                  placeholder={'F:\\Harness\\Project Directory\nF:\\Harness\\Working Directory'}
                  className="w-full p-2.5 rounded-xl font-mono text-[11.5px] bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none resize-y"
                />
              </div>
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button
                type="button"
                disabled={savingRoots}
                onClick={() => setRootsModalOpen(false)}
                className="btn-secondary h-8 px-3 rounded-xl text-xs"
              >
                取消
              </button>
              <button
                type="button"
                disabled={savingRoots || parsedRootsDraft.length === 0}
                onClick={saveWorkspaceRoots}
                className="btn-primary h-8 px-4 rounded-xl text-xs font-medium disabled:opacity-50"
              >
                {savingRoots ? '保存并扫描中…' : '保存并重新扫描'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
