import {
  ArrowsClockwise,
  CloudArrowDown,
  Desktop,
  HardDrives,
  PencilSimple,
  PlugsConnected,
  Plus,
  Trash,
  WifiHigh,
} from '@phosphor-icons/react';
import type { DiscoveredCandidate, NodesState, RemoteNode } from '@/lib/hubApi';

interface NodeSwitcherProps {
  nodesState: NodesState | null;
  activeNodeId: string;
  scanningNodeId: string | null;
  updatingNodeId?: string | null;
  localActiveCounts?: { projects: number; conversations: number } | null;
  onSelectNode: (nodeId: string) => void;
  onScanNode: (nodeId: string) => void;
  onSelfUpdateNode?: (node: RemoteNode) => void;
  onOpenAddModal: (editNode?: RemoteNode | null, prefillCandidate?: DiscoveredCandidate | null) => void;
  onQuickImport: (candidate: DiscoveredCandidate) => void;
  onDeleteNode: (node: RemoteNode) => void;
}

const MODE_BADGE: Record<string, string> = {
  remote_agent: 'Agent',
  mounted_dir: '挂载盘',
  harness_console: '直连',
};

export function NodeSwitcher({
  nodesState,
  activeNodeId,
  scanningNodeId,
  updatingNodeId = null,
  localActiveCounts,
  onSelectNode,
  onScanNode,
  onSelfUpdateNode,
  onOpenAddModal,
  onQuickImport,
  onDeleteNode,
}: NodeSwitcherProps) {
  const localNode = nodesState?.local;
  const localAgentVersion = localNode?.agent_version || '';
  const remoteNodes = nodesState?.nodes || [];
  const unaddedDiscovered = (nodesState?.discovered || []).filter((c) => !c.already_added);
  const deskcraftSuggestions = unaddedDiscovered.filter((c) => c.source === 'deskcraft').slice(0, 2);

  const rawLocalProjects = localNode?.stats?.total_projects;
  const rawLocalConvs = localNode?.stats?.total_conversations;
  const localProjects = localActiveCounts ? localActiveCounts.projects : rawLocalProjects;
  const localConvs = localActiveCounts ? localActiveCounts.conversations : rawLocalConvs;

  return (
    <div className="px-3 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)]/45 shrink-0 space-y-2">
      {/* Section Header */}
      <div className="flex items-center justify-between px-1">
        <span className="inline-flex items-center gap-1.5 text-[10.5px] font-semibold tracking-wide text-[var(--ink-muted)]">
          <WifiHigh size={13} weight="duotone" className="text-sky-500" />
          <span>主机与组网环境</span>
        </span>
        <button
          onClick={() => onOpenAddModal(null, null)}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[10.5px] font-medium bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--ink-secondary)] hover:border-[var(--accent)] hover:text-[var(--ink-primary)] transition shadow-2xs"
          title="添加 Tailscale / 局域网 / DeskCraft 远程电脑"
        >
          <Plus size={11} weight="bold" />
          <span>添加电脑</span>
        </button>
      </div>

      {/* Node List */}
      <div className="space-y-1 max-h-[156px] overflow-y-auto pr-0.5">
        {/* Local Machine */}
        <button
          onClick={() => onSelectNode('local')}
          className={`group w-full px-2.5 py-1.5 rounded-xl flex items-center justify-between gap-2 text-left transition border ${
            activeNodeId === 'local'
              ? 'bg-[var(--bg-surface)] border-[var(--border-strong)] shadow-xs text-[var(--ink-primary)]'
              : 'border-transparent text-[var(--ink-secondary)] hover:bg-[var(--bg-surface)]/75 hover:text-[var(--ink-primary)]'
          }`}
        >
          <div className="flex items-center gap-2 min-w-0">
            <span className="relative flex h-2 w-2 shrink-0">
              <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
            </span>
            <Desktop size={14} weight={activeNodeId === 'local' ? 'fill' : 'duotone'} className="shrink-0 opacity-85" />
            <div className="min-w-0 leading-tight">
              <div className="text-[11.5px] font-semibold truncate">{localNode?.name || '本机'}</div>
              <div className="text-[9.5px] font-mono text-[var(--ink-muted)] truncate">
                {localNode?.hostname || 'localhost'}
              </div>
            </div>
          </div>
          {localProjects !== undefined && (
            <span
              title={
                rawLocalProjects !== undefined && rawLocalProjects !== localProjects
                  ? `活跃 ${localProjects} 个项目 / ${localConvs ?? 0} 条对话（含休眠冷库与归档总计 ${rawLocalProjects} 项 / ${rawLocalConvs ?? 0} 话）`
                  : undefined
              }
              className="text-[9.5px] font-mono tabular-nums px-1.5 py-0.5 rounded-md bg-[var(--bg-subtle)] text-[var(--ink-muted)] shrink-0"
            >
              {localProjects}项/{localConvs ?? 0}话
            </span>
          )}
        </button>

        {/* Remote Networked PCs */}
        {remoteNodes.map((node) => {
          const isActive = activeNodeId === node.id;
          const isScanning = scanningNodeId === node.id;
          const isUpdating = updatingNodeId === node.id;
          const isOutdated = Boolean(
            node.mode === 'harness_console' &&
              node.online &&
              !node.is_git_repo &&
              localAgentVersion &&
              node.agent_version !== localAgentVersion
          );
          const rawPCount = node.stats?.total_projects;
          const rawCCount = node.stats?.total_conversations;
          const pCount = node.stats?.active_projects ?? rawPCount;
          const cCount = node.stats?.active_conversations ?? rawCCount;
          const hasSynced = Boolean(node.last_synced_at || (rawPCount && rawPCount > 0));
          const dotColor = isScanning || isUpdating
            ? 'bg-sky-500 animate-pulse'
            : node.online
              ? 'bg-emerald-500'
              : node.last_error
                ? 'bg-amber-500'
                : 'bg-slate-400';

          return (
            <div
              key={node.id}
              onClick={() => onSelectNode(node.id)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSelectNode(node.id);
                }
              }}
              className={`group w-full px-2.5 py-1.5 rounded-xl flex items-center justify-between gap-1.5 text-left transition border cursor-pointer ${
                isActive
                  ? 'bg-sky-500/10 border-sky-500/40 shadow-xs text-[var(--ink-primary)]'
                  : 'border-transparent text-[var(--ink-secondary)] hover:bg-[var(--bg-surface)]/80 hover:text-[var(--ink-primary)]'
              }`}
            >
              <div className="flex items-center gap-2 min-w-0 flex-1">
                <span className={`w-2 h-2 rounded-full shrink-0 ${dotColor}`} title={node.last_error || (node.online ? '已连通' : '未连接 / 待检索')} />
                <HardDrives
                  size={14}
                  weight={isActive ? 'fill' : 'duotone'}
                  className={`shrink-0 ${isActive ? 'text-sky-600 dark:text-sky-400' : 'opacity-80'}`}
                />
                <div className="min-w-0 leading-tight flex-1">
                  <div className="flex items-center gap-1 min-w-0">
                    <span className="text-[11.5px] font-semibold truncate">{node.name}</span>
                    <span className="text-[8.5px] px-1 py-0 rounded bg-[var(--bg-subtle)] text-[var(--ink-muted)] shrink-0">
                      {MODE_BADGE[node.mode] || '远程'}
                    </span>
                    {isOutdated && (
                      <span
                        className="text-[8.5px] px-1 py-0 rounded bg-amber-500/20 text-amber-700 dark:text-amber-300 font-semibold shrink-0"
                        title={`节点版本 ${node.agent_version || '旧版'} 落后于云台 ${localAgentVersion}，悬浮点击更新`}
                      >
                        可更新
                      </span>
                    )}
                  </div>
                  <div className="text-[9.5px] font-mono text-[var(--ink-muted)] truncate">
                    {node.mode === 'mounted_dir' ? node.mount_path : node.host}
                  </div>
                </div>
              </div>

              {/* Right passive status pill (hidden on hover when actions appear) */}
              <div className="flex items-center shrink-0">
                <span
                  title={
                    hasSynced && rawPCount !== undefined && rawPCount !== pCount
                      ? `活跃 ${pCount ?? 0} 个项目 / ${cCount ?? 0} 条对话（含休眠冷库与归档总计 ${rawPCount} 项 / ${rawCCount ?? 0} 话）`
                      : undefined
                  }
                  className="group-hover:hidden text-[9.5px] font-mono tabular-nums px-1.5 py-0.5 rounded-md bg-[var(--bg-subtle)] text-[var(--ink-muted)]"
                >
                  {isUpdating ? '更新中…' : isScanning ? '检索中…' : hasSynced ? `${pCount ?? 0}项/${cCount ?? 0}话` : '一键检索'}
                </span>

                {/* Hover Quick Actions: 1-Click Update, Retrieve, Edit, Remove */}
                <div
                  className="hidden group-hover:flex items-center gap-0.5"
                  onClick={(e) => e.stopPropagation()}
                >
                  {node.mode === 'harness_console' && onSelfUpdateNode && !node.is_git_repo && (
                    <button
                      disabled={isUpdating || isScanning}
                      onClick={() => onSelfUpdateNode(node)}
                      className={`p-1 rounded-md transition ${
                        isOutdated
                          ? 'bg-amber-500/20 text-amber-700 dark:text-amber-300 hover:bg-amber-500/30'
                          : 'hover:bg-amber-500/15 text-amber-600 dark:text-amber-400'
                      }`}
                      title={
                        isOutdated
                          ? `一键远程自更新（当前 ${node.agent_version || '旧版'} → ${localAgentVersion}）`
                          : '一键远程自更新该节点服务并重启'
                      }
                    >
                      <CloudArrowDown size={12} className={isUpdating ? 'animate-bounce' : ''} />
                    </button>
                  )}
                  <button
                    disabled={isScanning || isUpdating}
                    onClick={() => onScanNode(node.id)}
                    className="p-1 rounded-md hover:bg-sky-500/15 text-sky-600 dark:text-sky-400 transition"
                    title="一键检索该电脑的 Harness 项目、对话与 Token"
                  >
                    <ArrowsClockwise size={12} className={isScanning ? 'animate-spin' : ''} />
                  </button>
                  <button
                    onClick={() => onOpenAddModal(node, null)}
                    className="p-1 rounded-md hover:bg-[var(--bg-subtle)] text-[var(--ink-secondary)] transition"
                    title="编辑连接配置"
                  >
                    <PencilSimple size={12} />
                  </button>
                  <button
                    onClick={() => onDeleteNode(node)}
                    className="p-1 rounded-md hover:bg-rose-500/15 text-rose-500 transition"
                    title="移除该远程电脑"
                  >
                    <Trash size={12} />
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Auto-discovered DeskCraft Remote Agent quick-import bar */}
      {deskcraftSuggestions.length > 0 && (
        <div className="space-y-1 pt-0.5">
          {deskcraftSuggestions.map((cand) => (
            <button
              key={`${cand.host}:${cand.port}`}
              onClick={() => onQuickImport(cand)}
              className="w-full px-2.5 py-1.5 rounded-xl border border-dashed border-sky-500/40 bg-sky-500/[0.06] hover:bg-sky-500/[0.12] text-left flex items-center justify-between gap-1.5 transition"
              title={`从 project 63 DeskCraft 远程节点自动发现 ${cand.name} (${cand.host}:${cand.port})，点击一键添加并检索`}
            >
              <span className="flex items-center gap-1.5 min-w-0">
                <PlugsConnected size={12} weight="duotone" className="text-sky-600 dark:text-sky-400 shrink-0" />
                <span className="text-[10.5px] font-medium text-sky-700 dark:text-sky-300 truncate">
                  发现 {cand.name}
                </span>
              </span>
              <span className="text-[9.5px] font-semibold px-1.5 py-0.5 rounded-md bg-sky-600 text-white shrink-0">
                一键接入
              </span>
            </button>
          ))}
        </div>
      )}

      {/* Helpful empty hint if no remote nodes added and no DeskCraft suggestion */}
      {remoteNodes.length === 0 && deskcraftSuggestions.length === 0 && (
        <button
          onClick={() => onOpenAddModal(null, null)}
          className="w-full px-2.5 py-1.5 rounded-xl border border-dashed border-[var(--border-strong)] hover:border-sky-500/50 text-[10.5px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] flex items-center justify-center gap-1.5 transition"
        >
          <PlugsConnected size={12} />
          <span>接入其他 Tailscale / 局域网电脑</span>
        </button>
      )}
    </div>
  );
}
