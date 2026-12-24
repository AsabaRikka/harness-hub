import { useCallback, useEffect, useMemo, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  MagnifyingGlass,
  ArrowsClockwise,
  CloudArrowDown,
  Moon,
  Sun,
  CubeTransparent,
  FolderSimple,
  GitBranch,
  ArrowsLeftRight,
  DownloadSimple,
  ClockCounterClockwise,
  Coins,
  Check,
  Copy,
  Kanban,
  PlugsConnected,
  X,
} from '@phosphor-icons/react';
import {
  hubApi,
  type AgentWhoami,
  type DiscoveredCandidate,
  type HubIndex,
  type NodesState,
  type RemoteNode,
  type TaskBoardCounts,
} from '@/lib/hubApi';
import { getActiveNodeId, setActiveNodeId as persistActiveNodeId } from '@/lib/nodeContext';
import { ConversationsView } from '@/views/ConversationsView';
import { TaskboardView } from '@/views/TaskboardView';
import { TokenAnalyticsView } from '@/views/TokenAnalyticsView';
import { GitView } from '@/views/GitView';
import { SyncMemoryView, BackupView, RollbackView } from '@/views/HubToolsView';
import { ConversationDrawer } from '@/components/ConversationDrawer';
import { NodeSwitcher } from '@/components/NodeSwitcher';
import { AddNodeModal } from '@/components/AddNodeModal';
import { OperationProgressDock } from '@/components/OperationProgressDock';
import { classifyProjectSpace } from '@/lib/projectSpace';
import type { HarnessId } from '@shared/types';

type NavTab = 'projects' | 'tasks' | 'tokens' | 'git' | 'sync' | 'backup' | 'rollback';

const WORKSPACE_NAV: Array<{ id: NavTab; label: string; icon: any }> = [
  { id: 'projects', label: '项目与对话', icon: FolderSimple },
  { id: 'tasks', label: '云端任务板', icon: Kanban },
  { id: 'tokens', label: 'Token 与费用', icon: Coins },
  { id: 'git', label: 'Git 管理', icon: GitBranch },
  { id: 'sync', label: '跨端同步 & 记忆', icon: ArrowsLeftRight },
  { id: 'backup', label: '瘦身备份 & 迁移', icon: DownloadSimple },
  { id: 'rollback', label: '回滚与设置', icon: ClockCounterClockwise },
];

function resolveInitialTab(): NavTab {
  if (typeof window === 'undefined') return 'projects';
  const qs = new URLSearchParams(window.location.search).get('tab');
  if (qs === 'conversations') return 'projects';
  if (qs && WORKSPACE_NAV.some((n) => n.id === qs)) return qs as NavTab;
  return 'projects';
}

export default function App() {
  const [hubIndex, setHubIndex] = useState<HubIndex | null>(null);
  const [hubConfig, setHubConfig] = useState<any>(null);
  const [loadingHub, setLoadingHub] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [syncingAgCodex, setSyncingAgCodex] = useState(false);
  const [hubError, setHubError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<NavTab>(resolveInitialTab);
  const [harnessFilter, setHarnessFilter] = useState<HarnessId | 'all'>('all');
  const [globalSearch, setGlobalSearch] = useState('');

  // Multi-machine / Networked PC Node state
  const [nodesState, setNodesState] = useState<NodesState | null>(null);
  const [activeNodeId, setActiveNodeIdState] = useState<string>(() => getActiveNodeId());
  const [scanningNodeId, setScanningNodeId] = useState<string | null>(null);
  const [updatingNodeId, setUpdatingNodeId] = useState<string | null>(null);
  const [legacyUpdatePrompt, setLegacyUpdatePrompt] = useState<{
    nodeName: string;
    error: string;
    winCmd: string;
    unixCmd: string;
  } | null>(null);
  const [copiedLegacyCmd, setCopiedLegacyCmd] = useState(false);
  const [addNodeOpen, setAddNodeOpen] = useState(false);
  const [editNodeTarget, setEditNodeTarget] = useState<RemoteNode | null>(null);
  const [prefillCandidate, setPrefillCandidate] = useState<DiscoveredCandidate | null>(null);
  const [whoami, setWhoami] = useState<AgentWhoami | null>(null);
  const [dismissedAgentBanner, setDismissedAgentBanner] = useState(false);
  const [checkingAgent, setCheckingAgent] = useState(false);
  const [copiedAgentCmd, setCopiedAgentCmd] = useState(false);
  const [taskCounts, setTaskCounts] = useState<TaskBoardCounts | null>(null);

  // Cross-view drilldown states
  const [inspectedConv, setInspectedConv] = useState<{ uid: string; nodeId?: string } | null>(null);
  const [gitTargetProjId, setGitTargetProjId] = useState<string>('');
  const [convTargetProjId, setConvTargetProjId] = useState<string>('all');
  const [syncTargetUid, setSyncTargetUid] = useState<string>('');
  const [syncTargetProjId, setSyncTargetProjId] = useState<string>('');

  const [toast, setToast] = useState<{ msg: string; undoOpId?: string } | null>(null);
  const [dark, setDark] = useState<boolean>(() => {
    try {
      return localStorage.getItem('harness_studio_theme') === 'dark';
    } catch {
      return false;
    }
  });

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark);
    try {
      localStorage.setItem('harness_studio_theme', dark ? 'dark' : 'light');
    } catch {
      // ignore
    }
  }, [dark]);

  const showToast = useCallback((msg: string, undoOpId?: string) => {
    setToast({ msg, undoOpId });
    setTimeout(() => {
      setToast((curr) => (curr && curr.msg === msg ? null : curr));
    }, undoOpId ? 6500 : 3600);
  }, []);

  const loadNodes = useCallback(async () => {
    try {
      const ns = await hubApi.listNodes();
      setNodesState(ns);
      // If persisted activeNodeId was deleted, cleanly fall back to local
      const curr = getActiveNodeId();
      if (curr !== 'local' && !ns.nodes.some((n) => n.id === curr)) {
        persistActiveNodeId('local');
        setActiveNodeIdState('local');
      }
    } catch {
      // ignore if backend not ready yet
    }
  }, []);

  const loadHub = useCallback(async (force = false) => {
    if (!force) setLoadingHub(true);
    setHubError(null);
    try {
      const [idx, cfg] = await Promise.all([
        force ? hubApi.rescan().then((r) => r.index) : hubApi.getIndex(),
        hubApi.getConfig(),
      ]);
      setHubIndex(idx);
      setHubConfig(cfg);
    } catch (e: any) {
      setHubError(e?.message || '无法连接 Harness Hub 后端 (8788)');
    } finally {
      setLoadingHub(false);
    }
  }, []);

  const handleSelectNode = useCallback(
    async (nodeId: string) => {
      if (nodeId === activeNodeId) return;
      persistActiveNodeId(nodeId);
      setActiveNodeIdState(nodeId);
      setInspectedConv(null);
      setConvTargetProjId('all');
      setGitTargetProjId('');
      setHubIndex(null);
      await loadHub(false);
      const targetName =
        nodeId === 'local'
          ? nodesState?.local?.name || '本机'
          : nodesState?.nodes.find((n) => n.id === nodeId)?.name || '远程电脑';
      showToast(`已切换至：${targetName}`);
    },
    [activeNodeId, loadHub, nodesState, showToast]
  );

  const handleScanRemoteNode = useCallback(
    async (nodeId: string) => {
      setScanningNodeId(nodeId);
      try {
        const res = await hubApi.scanNode(nodeId);
        if (res.nodes) setNodesState(res.nodes);
        const isCurrent = getActiveNodeId() === nodeId;
        if (!isCurrent) {
          persistActiveNodeId(nodeId);
          setActiveNodeIdState(nodeId);
          setInspectedConv(null);
        }
        setHubIndex(res.index);
        const pCnt = res.index?.stats?.total_projects ?? 0;
        const cCnt = res.index?.stats?.total_conversations ?? 0;
        const dl = res.sync?.downloaded;
        showToast(
          `已一键检索「${res.node?.name}」：${pCnt} 个项目、${cCnt} 条三端对话${dl !== undefined ? `（更新 ${dl} 个文件）` : ''}`
        );
      } catch (e: any) {
        showToast(`检索远程电脑失败: ${e?.message || e}`);
        loadNodes();
      } finally {
        setScanningNodeId(null);
      }
    },
    [loadNodes, showToast]
  );

  const handleQuickImportCandidate = useCallback(
    async (cand: DiscoveredCandidate) => {
      try {
        const saved = await hubApi.saveNode({
          name: cand.name,
          mode: cand.mode || 'remote_agent',
          host: cand.host,
          port: cand.port || 3848,
        });
        if (saved.nodes) setNodesState(saved.nodes);
        showToast(`已接入「${saved.node.name}」，正在一键检索 Harness 环境…`);
        await handleScanRemoteNode(saved.node.id);
      } catch (e: any) {
        showToast(`接入失败: ${e?.message || e}`);
      }
    },
    [handleScanRemoteNode, showToast]
  );

  const handleDeleteNode = useCallback(
    async (node: RemoteNode) => {
      if (!window.confirm(`确定移除组网电脑「${node.name}」并清理其本地同步缓存吗？（不会修改对方电脑上的任何文件）`)) {
        return;
      }
      try {
        const res = await hubApi.deleteNode(node.id);
        if (res.nodes) setNodesState(res.nodes);
        if (getActiveNodeId() === node.id) {
          persistActiveNodeId('local');
          setActiveNodeIdState('local');
          await loadHub(false);
        }
        showToast(`已移除远程节点：${node.name}`, res.op_id);
      } catch (e: any) {
        showToast(`移除失败: ${e?.message || e}`);
      }
    },
    [loadHub, showToast]
  );

  const handleSelfUpdateNode = useCallback(
    async (node: RemoteNode) => {
      if (updatingNodeId) return;
      setUpdatingNodeId(node.id);
      setLegacyUpdatePrompt(null);
      try {
        const res = await hubApi.selfUpdateNode(node.id);
        if (res.nodes) setNodesState(res.nodes);
        if (res.ok) {
          if (res.index && getActiveNodeId() === node.id) {
            setHubIndex(res.index);
          }
          showToast(
            `「${node.name}」已完成远程自更新并重启上线${res.new_version ? `（${res.new_version}）` : ''}`
          );
          return;
        }
        if (res.needs_bootstrap) {
          setLegacyUpdatePrompt({
            nodeName: node.name,
            error: res.message || res.error || '对方节点代理版本过旧，需要执行一次升级命令以启用永久远程自更新',
            winCmd: res.win_cmd || '',
            unixCmd: res.unix_cmd || '',
          });
          return;
        }
        showToast(res.message || res.error || `远程更新失败`);
      } catch (e: any) {
        showToast(`远程自更新失败: ${e?.message || e}`);
      } finally {
        setUpdatingNodeId(null);
      }
    },
    [updatingNodeId, showToast]
  );

  const handleSyncAgCodex = useCallback(async () => {
    if (syncingAgCodex) return;
    const currentRemote =
      activeNodeId !== 'local' ? nodesState?.nodes.find((n) => n.id === activeNodeId) || null : null;
    if (
      currentRemote &&
      currentRemote.mode !== 'harness_console' &&
      !(currentRemote.mode === 'remote_agent' && currentRemote.allow_terminal !== false)
    ) {
      showToast(`远程节点「${currentRemote.name}」当前模式不支持原地执行 AG ⇄ Codex 同步`);
      return;
    }
    const hostPrefix = currentRemote ? `[${currentRemote.name}] ` : '';
    setSyncingAgCodex(true);
    try {
      const res = await hubApi.syncAgCodex({ include_stale: true });
      if (res.index) setHubIndex(res.index);
      if (currentRemote) {
        loadNodes();
      }
      const ap = res.summary?.applied;
      const vp = res.verify?.projects;
      const vc = res.verify?.conversations;
      const agToCx = (ap?.ag_to_codex_created || 0) + (ap?.ag_to_codex_updated || 0);
      const cxToAg = (ap?.codex_to_ag_created || 0) + (ap?.codex_to_ag_updated || 0);
      const deferred = res.summary?.deferred_locked || [];
      const projTxt = vp ? `${vp.ag_active_count}⇄${vp.codex_local_projects_count} 项目对齐` : '项目已对齐';
      const convTxt = vc ? `${vc.ag_active_in_projects}⇄${vc.codex_active_in_projects} 会话` : '';
      const changeTxt = agToCx + cxToAg > 0 ? `，本次同步 AG→CX ${agToCx} / CX→AG ${cxToAg}` : '，双端已是最新状态';
      const warnTxt = deferred.length > 0 ? `（${deferred[0]}）` : res.summary?.note ? `（${res.summary.note}）` : '';
      showToast(`${hostPrefix}AG ⇄ Codex 完整同步完成：${projTxt} · ${convTxt}${changeTxt}${warnTxt}`);
    } catch (e: any) {
      showToast(`${hostPrefix}AG ⇄ Codex 同步失败：${e?.message || e}`);
    } finally {
      setSyncingAgCodex(false);
    }
  }, [syncingAgCodex, activeNodeId, nodesState, loadNodes, showToast]);

  const refreshEverything = useCallback(async () => {
    setRefreshing(true);
    if (activeNodeId !== 'local') {
      await handleScanRemoteNode(activeNodeId);
    } else {
      await Promise.all([loadHub(true), loadNodes()]);
      showToast('已刷新三端项目与对话最新状态');
    }
    setRefreshing(false);
  }, [activeNodeId, handleScanRemoteNode, loadHub, loadNodes, showToast]);

  const checkCurrentClientAgent = useCallback(async (switchIfOnline = false) => {
    setCheckingAgent(true);
    try {
      const w = await hubApi.getAgentWhoami();
      setWhoami(w);
      if (switchIfOnline && w.agent_online) {
        await loadNodes();
        if (w.node_id) {
          persistActiveNodeId(w.node_id);
          setActiveNodeIdState(w.node_id);
          setInspectedConv(null);
          setHubIndex(null);
          await loadHub(false);
        }
        showToast(`当前电脑「${w.client_name || w.client_ip}」已接入云端总控台`);
      } else if (switchIfOnline && !w.agent_online) {
        showToast('暂未检测到本机 8788 服务，请先下载并双击运行接入工具');
      }
    } catch {
      // ignore
    } finally {
      setCheckingAgent(false);
    }
  }, [loadHub, loadNodes, showToast]);

  const loadTaskSummary = useCallback(async () => {
    try {
      const res = await hubApi.getTasksSummary();
      setTaskCounts(res.counts);
    } catch {
      // ignore if backend upgrading
    }
  }, []);

  useEffect(() => {
    loadNodes();
    loadHub(false);
    loadTaskSummary();
    checkCurrentClientAgent(false);
  }, [loadNodes, loadHub, loadTaskSummary, checkCurrentClientAgent]);

  const handleHubMutated = useCallback(
    (msg: string, opId?: string, newIndex?: HubIndex) => {
      showToast(msg, opId);
      if (newIndex) setHubIndex(newIndex);
      else loadHub(true);
      hubApi.getConfig().then(setHubConfig).catch(() => {});
      loadTaskSummary();
    },
    [showToast, loadHub, loadTaskSummary]
  );

  const handleToastUndo = async () => {
    if (!toast?.undoOpId) return;
    const opId = toast.undoOpId;
    setToast(null);
    try {
      const res = await hubApi.rollback(opId);
      if (res.index) setHubIndex(res.index);
      showToast(`已撤销：${res.rollback?.label}`);
    } catch (e: any) {
      showToast(`撤销失败: ${e?.message || e}`);
    }
  };

  const pageMeta: Record<NavTab, { title: string; subtitle: string }> = {
    projects: {
      title: '项目与全端对话',
      subtitle: '按项目目录树统一管理 Antigravity / Codex / DeepSeek / T3 Code 项目与对话，支持快捷管理、框选多选、拖拽归组与无损回滚',
    },
    tasks: {
      title: '云端统一任务板 & MCP 派活',
      subtitle: '跨电脑共享的 Kanban 任务队列与极薄 L0/L1/L2 MCP 服务：AI 自动认领并推进至「待验收」，人工点头放行「已完成」',
    },
    tokens: {
      title: 'Token 消耗、费用与上下文用量',
      subtitle: '实时聚合 Antigravity / Codex / DeepSeek / T3 Code 对话的 Token 消耗、缓存节省、估算花费（¥ / $）与上下文窗口占用及增长轨迹',
    },
    git: {
      title: 'Git 仓库管理',
      subtitle: '多项目分支、Diff 预览、防膨胀 .gitignore、一键提交 / Push / Pull 与安全回退',
    },
    sync: {
      title: '跨端原生同步 & 共享记忆',
      subtitle: '直接把全端对话（含思考）生成总结/交接卡或写入另一端数据库，并维护跨端共享的 .harness/MEMORY.md',
    },
    backup: {
      title: '项目瘦身整理 & 跨电脑迁移',
      subtitle: '一键原地清理缓存与整理根目录散落文件（可回滚），并支持轻量便携备份包与完整原生迁移快照',
    },
    rollback: {
      title: '操作回滚与规则设置',
      subtitle: '管理器所有写操作均留存快照支持精准回滚，同时可调整监控目录与排除规则',
    },
  };

  const activeProjectsList = (hubIndex?.projects || []).filter(
    (p) =>
      p.exists &&
      p.status !== 'archived' &&
      p.status !== 'quarantined' &&
      classifyProjectSpace(p) !== 'inactive'
  );
  const activeProjectIdSet = new Set(activeProjectsList.map((p) => p.id));
  const activeConvCount = (hubIndex?.conversations || []).filter(
    (c) => (c.status || 'active') === 'active' && (!c.project_id || activeProjectIdSet.has(c.project_id))
  ).length;
  const gitCount = activeProjectsList.filter((p) => p.is_git).length;
  const quarantinedTotal =
    (hubIndex?.projects || []).filter((p) => p.status === 'quarantined').length +
    (hubIndex?.conversations || []).filter((c) => (c.status || 'active') === 'quarantined').length;
  const activeRemoteNode =
    activeNodeId !== 'local' ? nodesState?.nodes.find((n) => n.id === activeNodeId) || null : null;
  const canSyncAgCodex =
    activeNodeId === 'local' ||
    Boolean(
      activeRemoteNode &&
        (activeRemoteNode.mode === 'harness_console' ||
          (activeRemoteNode.mode === 'remote_agent' && activeRemoteNode.allow_terminal !== false))
    );

  const renderNavButton = (item: { id: NavTab; label: string; icon: any }) => {
    const active = activeTab === item.id;
    let badge: string | number | null = null;
    if (item.id === 'projects' && hubIndex) {
      badge = `${activeProjectsList.length}/${activeConvCount}`;
    } else if (item.id === 'tasks' && taskCounts) {
      if (taskCounts.review > 0) badge = `待验 ${taskCounts.review}`;
      else if (taskCounts.active > 0) badge = taskCounts.active;
    } else if (item.id === 'git' && gitCount > 0) badge = gitCount;
    else if (item.id === 'rollback' && quarantinedTotal > 0) badge = `隔离 ${quarantinedTotal}`;

    return (
      <button
        key={item.id}
        onClick={() => setActiveTab(item.id)}
        className={`relative w-full px-3 py-2 rounded-xl flex items-center justify-between text-xs font-medium transition ${
          active
            ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] shadow-sm'
            : 'text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]'
        }`}
      >
        <span className="flex items-center gap-2.5 truncate">
          <item.icon size={15} weight={active ? 'fill' : 'duotone'} className="shrink-0" />
          <span className="truncate">{item.label}</span>
        </span>
        {badge !== null && (
          <span
            className={`font-mono text-[10.5px] px-1.5 py-0.5 rounded-full tabular-nums shrink-0 ${
              active ? 'bg-white/20 text-current' : 'bg-[var(--bg-subtle)] text-[var(--ink-muted)]'
            }`}
          >
            {badge}
          </span>
        )}
      </button>
    );
  };

  return (
    <div className="min-h-[100dvh] flex bg-[var(--bg-canvas)] text-[var(--ink-primary)]">
      {/* Unified Left Sidebar */}
      <aside className="w-[248px] shrink-0 hidden lg:flex flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] sticky top-0 h-[100dvh]">
        {/* Brand */}
        <div className="px-5 h-16 border-b border-[var(--border-subtle)] flex items-center gap-2.5 shrink-0">
          <div className="w-8 h-8 rounded-xl bg-[var(--cta-bg)] text-[var(--cta-fg)] flex items-center justify-center shadow-sm">
            <CubeTransparent size={18} weight="duotone" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-bold tracking-tight">Harness 控制台</div>
            <div className="text-[10px] font-mono text-[var(--ink-muted)] truncate">Codex · AG · DS · T3 Code</div>
          </div>
        </div>

        {/* Networked PC / Machine Environment Switcher (Top Big Section) */}
        <NodeSwitcher
          nodesState={nodesState}
          activeNodeId={activeNodeId}
          scanningNodeId={scanningNodeId}
          updatingNodeId={updatingNodeId}
          localActiveCounts={
            activeNodeId === 'local' && hubIndex
              ? { projects: activeProjectsList.length, conversations: activeConvCount }
              : null
          }
          onSelectNode={handleSelectNode}
          onScanNode={handleScanRemoteNode}
          onSelfUpdateNode={handleSelfUpdateNode}
          onOpenAddModal={(editNode, cand) => {
            setEditNodeTarget(editNode || null);
            setPrefillCandidate(cand || null);
            setAddNodeOpen(true);
          }}
          onQuickImport={handleQuickImportCandidate}
          onDeleteNode={handleDeleteNode}
        />

        {/* Harness Scope Switcher */}
        <div className="px-3.5 py-2.5 border-b border-[var(--border-subtle)] shrink-0">
          <div className="grid grid-cols-5 gap-1 p-1 rounded-xl bg-[var(--bg-subtle)] text-[10.5px]">
            {[
              ['all', '全部', '显示全部四端 Harness'],
              ['codex', 'CX', 'Codex'],
              ['antigravity', 'AG', 'Antigravity'],
              ['deepseek', 'DS', 'DeepSeek Harness'],
              ['t3code', 'T3', 'T3 Code'],
            ].map(([id, label, title]) => (
              <button
                key={id}
                title={title}
                onClick={() => setHarnessFilter(id as any)}
                className={`py-1 rounded-lg font-medium transition ${
                  harnessFilter === id
                    ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold'
                    : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Workspace Navigation */}
        <nav className="flex-1 px-3 py-3 space-y-4 overflow-y-auto">
          <div className="space-y-0.5">
            <div className="px-3 pb-1 text-[10.5px] font-semibold tracking-wide text-[var(--ink-muted)]">
              项目、对话与 Git
            </div>
            {WORKSPACE_NAV.map(renderNavButton)}
          </div>
        </nav>

        {/* Bottom Status & Theme Toggle */}
        <div className="px-3.5 py-2.5 border-t border-[var(--border-subtle)] flex items-center justify-between gap-1.5 text-[11px] text-[var(--ink-muted)] shrink-0">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className={`w-2 h-2 rounded-full shrink-0 ${!hubError ? 'bg-emerald-500' : 'bg-amber-500'}`} />
            <span className="truncate">四端在线</span>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <button
              onClick={() => setDark((d) => !d)}
              className="p-1.5 rounded-lg hover:bg-[var(--bg-subtle)] text-[var(--ink-secondary)] transition"
              title="切换浅色 / 深色主题"
            >
              {dark ? <Sun size={15} weight="duotone" /> : <Moon size={15} weight="duotone" />}
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Unified Top Header */}
        <header className="sticky top-0 z-30 h-16 px-5 lg:px-7 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/85 backdrop-blur-md flex items-center justify-between gap-4">
          <div className="flex lg:hidden items-center gap-1.5 overflow-x-auto">
            {WORKSPACE_NAV.map((item) => (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                className={`px-2.5 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap ${
                  activeTab === item.id ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)]' : 'text-[var(--ink-secondary)]'
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="hidden lg:block min-w-0">
            <h1 className="text-base font-semibold tracking-tight leading-tight">{pageMeta[activeTab].title}</h1>
            <p className="text-[11.5px] text-[var(--ink-muted)] truncate">{pageMeta[activeTab].subtitle}</p>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <div className="relative hidden sm:block w-64">
              <MagnifyingGlass size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
              <input
                type="text"
                value={globalSearch}
                onChange={(e) => setGlobalSearch(e.target.value)}
                placeholder="全局搜索项目与全端对话…"
                className="w-full pl-8 pr-3 py-1.5 rounded-xl surface-subtle text-xs focus:outline-none focus:ring-2 focus:ring-[var(--accent)]/30"
              />
            </div>

            {canSyncAgCodex && (
              <button
                type="button"
                disabled={syncingAgCodex}
                onClick={handleSyncAgCodex}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white shadow-2xs transition disabled:opacity-55 whitespace-nowrap"
                title={
                  activeRemoteNode
                    ? `在远程主机「${activeRemoteNode.name}」原地执行无损双向完整同步 Antigravity 与 Codex 的项目目录与全部会话（自动先在对方主机备份，同步完成后自动回拉最新镜像）`
                    : '一键无损双向完整同步 Antigravity 与 Codex 的项目目录与全部会话（自动先备份，支持零摩擦切换）'
                }
              >
                <ArrowsLeftRight size={14} weight="bold" className={syncingAgCodex ? 'animate-pulse' : ''} />
                <span className="hidden md:inline">
                  {syncingAgCodex
                    ? activeRemoteNode
                      ? `${activeRemoteNode.name} 同步中…`
                      : '双端同步中…'
                    : activeRemoteNode
                      ? `${activeRemoteNode.name} · AG ⇄ Codex`
                      : 'AG ⇄ Codex 同步'}
                </span>
              </button>
            )}

            <button
              disabled={refreshing}
              onClick={refreshEverything}
              className="btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium"
              title="重新扫描全部项目与三端对话"
            >
              <ArrowsClockwise size={14} className={refreshing ? 'animate-spin' : ''} />
              <span className="hidden md:inline">{refreshing ? '扫描中' : '重新扫描'}</span>
            </button>
          </div>
        </header>

        {/* Auto-detected New Desktop Onboarding Banner (Cloud Console only) */}
        {whoami?.is_cloud_console && whoami.is_desktop && !whoami.agent_online && !dismissedAgentBanner && (
          <div className="px-5 lg:px-7 py-2.5 border-b border-amber-500/30 bg-amber-500/[0.08] flex flex-wrap items-center justify-between gap-3 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              <PlugsConnected size={16} weight="duotone" className="text-amber-600 dark:text-amber-400 shrink-0" />
              <div className="min-w-0">
                <span className="font-semibold text-amber-900 dark:text-amber-100">
                  检测到当前电脑「{whoami.client_name || whoami.client_ip}」尚未接入云台
                </span>
                <span className="text-[11px] text-amber-800/85 dark:text-amber-200/80 ml-2">
                  双击下载文件即可自动安装后台同步服务并上线（支持直接推/拉本机 Antigravity / Codex / DeepSeek / T3 Code 会话）
                </span>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <a
                href={
                  whoami.client_os === 'macos' || whoami.client_os === 'linux'
                    ? '/api/agent/HarnessNodeSetup.command'
                    : '/api/agent/HarnessNodeSetup.bat'
                }
                download={
                  whoami.client_os === 'macos' || whoami.client_os === 'linux'
                    ? 'HarnessNodeSetup.command'
                    : 'HarnessNodeSetup.bat'
                }
                className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-[11px] font-semibold shadow-2xs transition"
              >
                <DownloadSimple size={13} weight="bold" />
                <span>
                  {whoami.client_os === 'macos' || whoami.client_os === 'linux'
                    ? '下载一键接入脚本 (.command)'
                    : '下载一键接入工具 (.bat)'}
                </span>
              </a>
              <button
                type="button"
                onClick={() => {
                  const cmd =
                    whoami.client_os === 'macos' || whoami.client_os === 'linux'
                      ? whoami.unix_cmd || ''
                      : whoami.win_cmd || '';
                  if (!cmd) return;
                  navigator.clipboard?.writeText(cmd).then(() => {
                    setCopiedAgentCmd(true);
                    setTimeout(() => setCopiedAgentCmd(false), 2000);
                  });
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-[var(--border-strong)] text-[11px] font-medium transition"
              >
                {copiedAgentCmd ? <Check size={12} className="text-emerald-600" /> : <Copy size={12} />}
                <span>{copiedAgentCmd ? '已复制命令' : '复制终端命令'}</span>
              </button>
              <button
                type="button"
                disabled={checkingAgent}
                onClick={() => checkCurrentClientAgent(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-medium transition disabled:opacity-60"
              >
                <ArrowsClockwise size={12} className={checkingAgent ? 'animate-spin' : ''} />
                <span>{checkingAgent ? '检测中…' : '已运行，检测上线'}</span>
              </button>
              <button
                type="button"
                onClick={() => setDismissedAgentBanner(true)}
                className="p-1 rounded-md text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                title="暂时收起"
              >
                <X size={13} />
              </button>
            </div>
          </div>
        )}

        {/* Active Remote Machine Context Strip */}
        {activeRemoteNode && (
          <div className="px-5 lg:px-7 py-2 border-b border-sky-500/25 bg-sky-500/[0.07] flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  scanningNodeId === activeRemoteNode.id
                    ? 'bg-sky-500 animate-pulse'
                    : activeRemoteNode.online
                      ? 'bg-emerald-500'
                      : 'bg-amber-500'
                }`}
              />
              <span className="font-semibold text-sky-900 dark:text-sky-100 truncate">
                远程主机：{activeRemoteNode.name}
              </span>
              <span className="font-mono text-[11px] text-sky-700/85 dark:text-sky-300/85 truncate">
                {activeRemoteNode.mode === 'mounted_dir'
                  ? activeRemoteNode.mount_path
                  : `${activeRemoteNode.host}:${activeRemoteNode.port}`}
              </span>
              {activeRemoteNode.last_synced_at ? (
                <span className="text-[11px] text-[var(--ink-muted)] hidden md:inline">
                  · 上次检索 {activeRemoteNode.last_synced_at}
                </span>
              ) : (
                <span className="text-[11px] text-amber-600 dark:text-amber-400">
                  · 尚未检索，点击右侧「一键检索」拉取该电脑的 Harness 数据
                </span>
              )}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {activeRemoteNode.mode === 'harness_console' && !activeRemoteNode.is_git_repo && (() => {
                const localVer = nodesState?.local?.agent_version || '';
                const outdated = Boolean(
                  activeRemoteNode.online && localVer && activeRemoteNode.agent_version !== localVer
                );
                const isUpdating = updatingNodeId === activeRemoteNode.id;
                return (
                  <button
                    disabled={isUpdating || scanningNodeId === activeRemoteNode.id}
                    onClick={() => handleSelfUpdateNode(activeRemoteNode)}
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium transition disabled:opacity-60 ${
                      outdated
                        ? 'bg-amber-600 hover:bg-amber-700 text-white shadow-2xs'
                        : 'bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-amber-500/50 text-[var(--ink-secondary)] hover:text-amber-700 dark:hover:text-amber-300'
                    }`}
                    title={
                      outdated
                        ? `检测到版本落后 (${activeRemoteNode.agent_version || '旧版'} → ${localVer})，点击一键远程自更新`
                        : '将云端最新节点代码下发到该电脑并自动重启服务'
                    }
                  >
                    <CloudArrowDown size={13} className={isUpdating ? 'animate-bounce' : ''} />
                    <span>{isUpdating ? '远程更新中…' : outdated ? '一键远程自更新（有新版）' : '一键远程自更新'}</span>
                  </button>
                );
              })()}
              <button
                disabled={scanningNodeId === activeRemoteNode.id || updatingNodeId === activeRemoteNode.id}
                onClick={() => handleScanRemoteNode(activeRemoteNode.id)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-sky-600 hover:bg-sky-700 text-white text-[11px] font-medium transition disabled:opacity-60"
              >
                <ArrowsClockwise size={12} className={scanningNodeId === activeRemoteNode.id ? 'animate-spin' : ''} />
                <span>{scanningNodeId === activeRemoteNode.id ? '正在检索…' : '一键检索'}</span>
              </button>
              <button
                onClick={() => handleSelectNode('local')}
                className="px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] hover:border-[var(--border-strong)] text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] transition"
              >
                {`切回${nodesState?.local?.name || '本机'}`}
              </button>
            </div>
          </div>
        )}

        {/* Legacy Node One-Time Bootstrap Upgrade Banner */}
        {legacyUpdatePrompt && (
          <div className="px-5 lg:px-7 py-2.5 border-b border-amber-500/35 bg-amber-500/[0.1] flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="font-semibold text-amber-900 dark:text-amber-100">
                「{legacyUpdatePrompt.nodeName}」{legacyUpdatePrompt.error}
              </div>
              {legacyUpdatePrompt.winCmd && (
                <code className="block text-[10.5px] font-mono bg-[var(--bg-surface)]/80 px-2.5 py-1 rounded-md border border-amber-500/25 select-all truncate">
                  {legacyUpdatePrompt.winCmd}
                </code>
              )}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {legacyUpdatePrompt.winCmd && (
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard?.writeText(legacyUpdatePrompt.winCmd).catch(() => {});
                    setCopiedLegacyCmd(true);
                    setTimeout(() => setCopiedLegacyCmd(false), 2000);
                  }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-[11px] font-medium transition"
                >
                  {copiedLegacyCmd ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedLegacyCmd ? '已复制命令' : '复制升级命令'}</span>
                </button>
              )}
              <a
                href="/api/agent/HarnessNodeSetup.bat"
                download="HarnessNodeSetup.bat"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] font-medium hover:border-[var(--border-strong)] transition"
              >
                <DownloadSimple size={12} /> 下载 .bat
              </a>
              <button
                type="button"
                onClick={() => setLegacyUpdatePrompt(null)}
                className="p-1 rounded-md text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
              >
                <X size={13} />
              </button>
            </div>
          </div>
        )}

        {/* Scrollable Canvas */}
        <main key={activeNodeId} className="flex-1 px-5 lg:px-7 py-6 max-w-[1440px] w-full mx-auto">
          {loadingHub && !hubIndex ? (
            <div className="space-y-4">
              <div className="h-24 rounded-2xl surface-card animate-pulse" />
              <div className="h-72 rounded-2xl surface-card animate-pulse" />
            </div>
          ) : hubError && !hubIndex ? (
            <div className="surface-card rounded-2xl p-8 text-center space-y-3">
              <div className="text-sm font-semibold text-rose-600">Hub 后端未连接</div>
              <p className="text-xs text-[var(--ink-muted)]">{hubError}</p>
              <button onClick={() => loadHub(true)} className="btn-primary px-4 py-2 rounded-xl text-xs font-medium">
                重试连接
              </button>
            </div>
          ) : (
            <>
              {activeTab === 'projects' && (
                <ConversationsView
                  hubIndex={hubIndex}
                  hubConfig={hubConfig}
                  harnessFilter={harnessFilter}
                  globalSearch={globalSearch}
                  initialProjectId={convTargetProjId}
                  onOpenConversation={(uid) => setInspectedConv({ uid })}
                  onMutated={handleHubMutated}
                  onJumpToGit={(pid) => {
                    setGitTargetProjId(pid);
                    setActiveTab('git');
                  }}
                  onJumpToMemory={(pid) => {
                    setSyncTargetProjId(pid);
                    setActiveTab('sync');
                  }}
                />
              )}
              {activeTab === 'tasks' && (
                <TaskboardView
                  hubIndex={hubIndex}
                  globalSearch={globalSearch}
                  onToast={(msg) => showToast(msg)}
                  onCountsChanged={(nextCounts) => setTaskCounts(nextCounts)}
                  onOpenConversation={(uid, nodeId) => setInspectedConv({ uid, nodeId })}
                />
              )}
              {activeTab === 'tokens' && (
                <TokenAnalyticsView
                  hubIndex={hubIndex}
                  harnessFilter={harnessFilter}
                  globalSearch={globalSearch}
                  onOpenConversation={(uid) => setInspectedConv({ uid })}
                  onMutated={handleHubMutated}
                />
              )}
              {activeTab === 'git' && (
                <GitView
                  globalSearch={globalSearch}
                  initialProjectId={gitTargetProjId}
                  onMutated={handleHubMutated}
                />
              )}
              {activeTab === 'sync' && (
                <SyncMemoryView
                  hubIndex={hubIndex}
                  harnessFilter={harnessFilter}
                  globalSearch={globalSearch}
                  initialConvUid={syncTargetUid}
                  initialProjectId={syncTargetProjId}
                  activeNodeName={activeRemoteNode ? activeRemoteNode.name : '本机'}
                  canSyncAgCodex={canSyncAgCodex}
                  onMutated={handleHubMutated}
                />
              )}
              {activeTab === 'backup' && (
                <BackupView hubIndex={hubIndex} hubConfig={hubConfig} onMutated={handleHubMutated} />
              )}
              {activeTab === 'rollback' && (
                <RollbackView hubIndex={hubIndex} hubConfig={hubConfig} onMutated={handleHubMutated} />
              )}
            </>
          )}
        </main>
      </div>

      <ConversationDrawer
        uid={inspectedConv?.uid || null}
        nodeId={inspectedConv?.nodeId}
        projects={hubIndex?.projects || []}
        onClose={() => setInspectedConv(null)}
        onMutated={handleHubMutated}
        onJumpToSync={(uid) => {
          setSyncTargetUid(uid);
          setActiveTab('sync');
        }}
        onJumpToTokens={() => {
          setInspectedConv(null);
          setActiveTab('tokens');
        }}
        onOpenConversation={(nextUid) => setInspectedConv((curr) => ({ uid: nextUid, nodeId: curr?.nodeId }))}
      />

      {/* Add / Edit Networked PC Modal */}
      <AddNodeModal
        open={addNodeOpen}
        editNode={editNodeTarget}
        prefillCandidate={prefillCandidate}
        discovered={nodesState?.discovered || []}
        onClose={() => setAddNodeOpen(false)}
        onSaved={async (savedNode, autoScan) => {
          await loadNodes();
          if (autoScan) {
            await handleScanRemoteNode(savedNode.id);
          } else {
            showToast(`已保存组网节点：${savedNode.name}`);
          }
        }}
      />

      {/* Global Live Operation Progress Bar & Floating Status Dock */}
      <OperationProgressDock hasToast={!!toast} />

      {/* Unified Toast with Instant Undo */}
      <AnimatePresence>
        {toast && (
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 14 }}
            className="fixed bottom-5 right-6 z-50 px-4 py-2.5 rounded-xl bg-[var(--cta-bg)] text-[var(--cta-fg)] text-xs font-medium shadow-xl flex items-center gap-3"
          >
            <span>{toast.msg}</span>
            {toast.undoOpId && (
              <button
                onClick={handleToastUndo}
                className="px-2 py-0.5 rounded-md border border-current text-[11px] font-semibold opacity-90 hover:opacity-100"
              >
                撤销
              </button>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
