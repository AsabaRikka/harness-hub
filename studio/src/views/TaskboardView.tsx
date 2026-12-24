import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowSquareOut,
  ArrowsClockwise,
  CheckCircle,
  CloudArrowDown,
  LinkSimple,
  MagnifyingGlass,
  PaperPlaneTilt,
  Play,
  Plugs,
  Plus,
  Trash,
  User,
  X,
} from '@phosphor-icons/react';
import {
  hubApi,
  type HubIndex,
  type HubTask,
  type TaskBoardCounts,
  type TaskMcpConfig,
  type TaskPriority,
  type TaskRunnerStatus,
  type TaskStatus,
} from '@/lib/hubApi';
import { getActiveNodeId } from '@/lib/nodeContext';
import { classifyProjectSpace } from '@/lib/projectSpace';
import { BASE_COLUMNS, CLOSED_COLUMN } from './taskboard/constants';
import { TaskRunnerBar } from './taskboard/TaskRunnerBar';
import { TaskCard } from './taskboard/TaskCard';
import { CreateTaskModal, ImportIssuesModal, McpConnectModal } from './taskboard/TaskModals';

interface Props {
  hubIndex: HubIndex | null;
  globalSearch: string;
  onToast: (msg: string) => void;
  onCountsChanged?: (counts: TaskBoardCounts) => void;
  onOpenConversation?: (uid: string, nodeId?: string) => void;
}

export function TaskboardView({ hubIndex, globalSearch, onToast, onCountsChanged, onOpenConversation }: Props) {
  const [tasks, setTasks] = useState<HubTask[]>([]);
  const [counts, setCounts] = useState<TaskBoardCounts>({
    backlog: 0,
    todo: 0,
    doing: 0,
    review: 0,
    done: 0,
    closed: 0,
    active: 0,
  });
  const [taskProjects, setTaskProjects] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [projectFilter, setProjectFilter] = useState('');
  const [localSearch, setLocalSearch] = useState('');
  const [onlyHuman, setOnlyHuman] = useState(false);
  const [includeClosed, setIncludeClosed] = useState(false);
  const [dragTaskId, setDragTaskId] = useState<number | null>(null);
  const [dragOverCol, setDragOverCol] = useState<TaskStatus | null>(null);

  // Runner state
  const [runnerStatus, setRunnerStatus] = useState<TaskRunnerStatus | null>(null);
  const [updatingRunner, setUpdatingRunner] = useState(false);
  const [dispatchingId, setDispatchingId] = useState<number | 'next' | null>(null);

  // Create modal
  const [createOpen, setCreateOpen] = useState(false);
  const [newProj, setNewProj] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [newStatus, setNewStatus] = useState<'todo' | 'backlog'>('todo');
  const [newPriority, setNewPriority] = useState<TaskPriority>('P2');
  const [newHumanOnly, setNewHumanOnly] = useState(false);
  const [newWaitsText, setNewWaitsText] = useState('');
  const [newTagsText, setNewTagsText] = useState('');
  const [newUrl, setNewUrl] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [submittingCreate, setSubmittingCreate] = useState(false);

  // Detail drawer
  const [activeTask, setActiveTask] = useState<HubTask | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [editTitle, setEditTitle] = useState('');
  const [editProj, setEditProj] = useState('');
  const [editStatus, setEditStatus] = useState<TaskStatus>('todo');
  const [editPriority, setEditPriority] = useState<TaskPriority>('P2');
  const [editHumanOnly, setEditHumanOnly] = useState(false);
  const [editTargetNode, setEditTargetNode] = useState('');
  const [editWaitsText, setEditWaitsText] = useState('');
  const [editTagsText, setEditTagsText] = useState('');
  const [editUrl, setEditUrl] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [savingDetail, setSavingDetail] = useState(false);
  const [commentText, setCommentText] = useState('');
  const [postingComment, setPostingComment] = useState(false);
  const [selectedBindConv, setSelectedBindConv] = useState('');

  // Issue Import modal
  const [issueOpen, setIssueOpen] = useState(false);
  const [issueRepoUrl, setIssueRepoUrl] = useState('');
  const [issueProjKey, setIssueProjKey] = useState('');
  const [importingIssues, setImportingIssues] = useState(false);

  // MCP config modal
  const [mcpOpen, setMcpOpen] = useState(false);
  const [mcpConfig, setMcpConfig] = useState<TaskMcpConfig | null>(null);
  const [mcpLoading, setMcpLoading] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const projectOptions = useMemo(() => {
    const map = new Map<string, string>();
    for (const p of hubIndex?.projects || []) {
      if (!p.exists || p.status === 'archived' || p.status === 'quarantined') continue;
      if (classifyProjectSpace(p) === 'inactive') continue;
      const key = p.folder_name || p.display_name || p.id;
      const label =
        p.display_name && p.display_name !== p.folder_name ? `${p.display_name} (${p.folder_name})` : key;
      if (key && !map.has(key)) map.set(key, label);
    }
    for (const tk of taskProjects) {
      if (tk && !map.has(tk)) map.set(tk, tk);
    }
    return Array.from(map.entries()).map(([key, label]) => ({ key, label }));
  }, [hubIndex, taskProjects]);

  const gitProjectsWithRemote = useMemo(() => {
    return (hubIndex?.projects || [])
      .map((p: any) => {
        const remote = p.github_url || p.gitee_url || p.git_remote_url || '';
        return { p, remote: String(remote || '').trim() };
      })
      .filter((x) => x.remote.includes('github.com') || x.remote.includes('gitee.com'));
  }, [hubIndex]);

  const effectiveSearch = (localSearch || globalSearch).trim();

  const loadTasks = useCallback(async () => {
    try {
      const res = await hubApi.listTasks({
        project: projectFilter || undefined,
        include_closed: includeClosed,
        human_only: onlyHuman ? true : undefined,
        q: effectiveSearch || undefined,
        limit: 400,
      });
      setTasks(res.tasks || []);
      setCounts(res.counts);
      setTaskProjects(res.projects || []);
      onCountsChanged?.(res.counts);
    } catch (e: any) {
      onToast(`加载云端任务板失败: ${e?.message || e}`);
    } finally {
      setLoading(false);
    }
  }, [projectFilter, includeClosed, onlyHuman, effectiveSearch, onCountsChanged, onToast]);

  const loadRunnerStatus = useCallback(async (force = false) => {
    try {
      const st = await hubApi.getTaskRunnerStatus(force);
      setRunnerStatus(st);
    } catch {
      // ignore if backend still starting
    }
  }, []);

  useEffect(() => {
    loadTasks();
    loadRunnerStatus(false);
  }, [loadTasks, loadRunnerStatus]);

  // Poll every 5s when jobs are actively running or auto-runner is enabled
  const hasRunningJobs = (runnerStatus?.running_jobs?.length || 0) > 0 || tasks.some((t) => t.run_state === 'running');
  useEffect(() => {
    if (!hasRunningJobs && !runnerStatus?.config?.enabled) return;
    const ms = hasRunningJobs ? 5000 : 15000;
    const timer = window.setInterval(() => {
      loadTasks();
      loadRunnerStatus(false);
    }, ms);
    return () => window.clearInterval(timer);
  }, [hasRunningJobs, runnerStatus?.config?.enabled, loadTasks, loadRunnerStatus]);

  const syncDrawerFields = (t: HubTask) => {
    setEditTitle(t.title);
    setEditProj(t.project_key);
    setEditStatus(t.status);
    setEditPriority(t.priority);
    setEditHumanOnly(t.human_only);
    setEditTargetNode(t.target_node_id || '');
    setEditWaitsText((t.waits_on || []).join(', '));
    setEditTagsText((t.tags || []).join(', '));
    setEditUrl(t.url || '');
    setEditDesc(t.description || '');
    setSelectedBindConv('');
  };

  const openTaskDrawer = async (t: HubTask) => {
    setActiveTask(t);
    syncDrawerFields(t);
    setLoadingDetail(true);
    try {
      const res = await hubApi.getTaskDetail(t.id);
      setActiveTask(res.task);
      syncDrawerFields(res.task);
    } catch (e: any) {
      onToast(`加载任务详情失败: ${e?.message || e}`);
    } finally {
      setLoadingDetail(false);
    }
  };

  const openCreateModal = () => {
    setNewProj(projectFilter || projectOptions[0]?.key || '通用');
    setNewTitle('');
    setNewStatus('todo');
    setNewPriority('P2');
    setNewHumanOnly(false);
    setNewWaitsText('');
    setNewTagsText('');
    setNewUrl('');
    setNewDesc('');
    setCreateOpen(true);
  };

  const parseWaitsInput = (txt: string): number[] =>
    txt
      .split(/[,，\s]+/)
      .map((s) => Number(s.replace(/^#/, '').trim()))
      .filter((n) => Number.isInteger(n) && n > 0);

  const parseTagsInput = (txt: string): string[] =>
    txt
      .split(/[,，]/)
      .map((s) => s.trim())
      .filter(Boolean);

  const handleCreateTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim()) {
      onToast('请填写任务标题');
      return;
    }
    setSubmittingCreate(true);
    try {
      const matchedProj = (hubIndex?.projects || []).find(
        (p) => p.folder_name === newProj.trim() || p.display_name === newProj.trim()
      );
      await hubApi.createTask({
        project_key: newProj.trim() || '通用',
        project_id: matchedProj?.id || '',
        title: newTitle.trim(),
        description: newDesc.trim(),
        status: newStatus,
        priority: newPriority,
        human_only: newHumanOnly,
        waits_on: parseWaitsInput(newWaitsText),
        tags: parseTagsInput(newTagsText),
        url: newUrl.trim(),
      });
      setCreateOpen(false);
      onToast('已创建任务');
      await loadTasks();
    } catch (err: any) {
      onToast(`创建失败: ${err?.message || err}`);
    } finally {
      setSubmittingCreate(false);
    }
  };

  const handleMoveStatus = async (t: HubTask, targetStatus: TaskStatus, toastMsg?: string) => {
    if (t.status === targetStatus) return;
    try {
      const res = await hubApi.updateTask({
        id: t.id,
        expected_version: t.version,
        status: targetStatus,
      });
      if (activeTask && activeTask.id === t.id) {
        const detail = await hubApi.getTaskDetail(t.id);
        setActiveTask(detail.task);
        syncDrawerFields(detail.task);
      }
      onToast(toastMsg || `任务 #${t.id} 已移至「${targetStatus}」`);
      await loadTasks();
      if (res.counts) onCountsChanged?.(res.counts);
    } catch (err: any) {
      onToast(`状态更新失败: ${err?.message || err}`);
      loadTasks();
    }
  };

  const handleDispatchTask = async (taskId?: number, preferredNodeId?: string) => {
    setDispatchingId(taskId ?? 'next');
    try {
      const res = await hubApi.dispatchTask({
        id: taskId,
        node_id: preferredNodeId || undefined,
      });
      onToast(`已派给 ${res.node.name} 执行任务 #${res.task.id}（后台运行 Codex）`);
      await Promise.all([loadTasks(), loadRunnerStatus(false)]);
      if (activeTask && activeTask.id === res.task.id) {
        const detail = await hubApi.getTaskDetail(res.task.id);
        setActiveTask(detail.task);
        syncDrawerFields(detail.task);
      }
    } catch (err: any) {
      onToast(`派发失败: ${err?.message || err}`);
    } finally {
      setDispatchingId(null);
    }
  };

  const handleUpdateRunner = async (patch: Record<string, any>, toastMsg?: string) => {
    setUpdatingRunner(true);
    try {
      const st = await hubApi.updateTaskRunnerConfig(patch);
      setRunnerStatus(st);
      if (toastMsg) onToast(toastMsg);
    } catch (err: any) {
      onToast(`更新巡回配置失败: ${err?.message || err}`);
    } finally {
      setUpdatingRunner(false);
    }
  };

  const handleSaveDetail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTask) return;
    setSavingDetail(true);
    try {
      await hubApi.updateTask({
        id: activeTask.id,
        expected_version: activeTask.version,
        title: editTitle.trim(),
        project_key: editProj.trim() || '通用',
        status: editStatus,
        priority: editPriority,
        human_only: editHumanOnly,
        target_node_id: editTargetNode,
        waits_on: parseWaitsInput(editWaitsText),
        tags: parseTagsInput(editTagsText),
        url: editUrl.trim(),
        description: editDesc.trim(),
      });
      const detail = await hubApi.getTaskDetail(activeTask.id);
      setActiveTask(detail.task);
      syncDrawerFields(detail.task);
      onToast(`已保存任务 #${activeTask.id}`);
      await loadTasks();
    } catch (err: any) {
      onToast(`保存失败: ${err?.message || err}`);
    } finally {
      setSavingDetail(false);
    }
  };

  const handleAddComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTask || !commentText.trim()) return;
    setPostingComment(true);
    try {
      const res = await hubApi.addTaskComment(activeTask.id, commentText.trim(), 'human');
      setActiveTask(res.task);
      setCommentText('');
      await loadTasks();
    } catch (err: any) {
      onToast(`发送评论失败: ${err?.message || err}`);
    } finally {
      setPostingComment(false);
    }
  };

  const handleBindConversation = async () => {
    if (!activeTask || !selectedBindConv) return;
    const conv = (hubIndex?.conversations || []).find((c) => c.uid === selectedBindConv);
    if (!conv) return;
    try {
      const res = await hubApi.linkTaskConversation({
        id: activeTask.id,
        conv_uid: conv.uid,
        node_id: getActiveNodeId(),
        title: conv.title,
        harness: conv.harness,
        action: 'link',
      });
      setActiveTask(res.task);
      setSelectedBindConv('');
      onToast('已关联对话到任务小群');
      await loadTasks();
    } catch (err: any) {
      onToast(`关联失败: ${err?.message || err}`);
    }
  };

  const handleUnlinkConversation = async (uid: string) => {
    if (!activeTask) return;
    try {
      const res = await hubApi.linkTaskConversation({
        id: activeTask.id,
        conv_uid: uid,
        action: 'unlink',
      });
      setActiveTask(res.task);
      onToast('已解除对话关联');
      await loadTasks();
    } catch (err: any) {
      onToast(`解除失败: ${err?.message || err}`);
    }
  };

  const handleImportIssues = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!issueRepoUrl.trim()) {
      onToast('请填写或选择 GitHub / Gitee 仓库地址');
      return;
    }
    setImportingIssues(true);
    try {
      const matched = gitProjectsWithRemote.find((x) => x.remote === issueRepoUrl.trim());
      const res = await hubApi.importRepoIssues({
        repo_url: issueRepoUrl.trim(),
        project_key: issueProjKey.trim() || matched?.p.folder_name || '',
        project_id: matched?.p.id || '',
      });
      setIssueOpen(false);
      onToast(`拉取 ${res.total_open} 条 Open Issue：新导入 ${res.imported_count} 条到「暂存」，跳过重复 ${res.skipped_count} 条`);
      await loadTasks();
    } catch (err: any) {
      onToast(`导入 Issue 失败: ${err?.message || err}`);
    } finally {
      setImportingIssues(false);
    }
  };

  const handleDeleteTask = async (t: HubTask) => {
    if (!window.confirm(`确定彻底删除任务 #${t.id}「${t.title}」吗？如只想暂挂保留记录可使用「关闭」列。`)) {
      return;
    }
    try {
      await hubApi.deleteTask(t.id);
      if (activeTask?.id === t.id) setActiveTask(null);
      onToast(`已删除任务 #${t.id}`);
      await loadTasks();
    } catch (err: any) {
      onToast(`删除失败: ${err?.message || err}`);
    }
  };

  const openMcpModal = async () => {
    setMcpOpen(true);
    setMcpLoading(true);
    try {
      const cfg = await hubApi.getTaskMcpConfig();
      setMcpConfig(cfg);
    } catch (err: any) {
      onToast(`获取 MCP 配置失败: ${err?.message || err}`);
    } finally {
      setMcpLoading(false);
    }
  };

  const copySnippet = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((c) => (c === key ? null : c)), 2000);
    } catch {
      onToast('复制失败，请手动选中复制');
    }
  };

  const candidateConvsForDrawer = useMemo(() => {
    const convs = hubIndex?.conversations || [];
    if (!activeTask) return [];
    const linkedSet = new Set((activeTask.linked_convs || []).map((x) => x.uid));
    const pkLow = activeTask.project_key.toLowerCase();
    const matched = convs.filter(
      (c) =>
        !linkedSet.has(c.uid) &&
        (c.project_label.toLowerCase().includes(pkLow) || c.workspace_path.toLowerCase().includes(pkLow))
    );
    const others = convs.filter((c) => !linkedSet.has(c.uid) && !matched.includes(c));
    return [...matched, ...others].slice(0, 40);
  }, [hubIndex, activeTask]);

  const columns = useMemo(
    () => (includeClosed ? [...BASE_COLUMNS, CLOSED_COLUMN] : BASE_COLUMNS),
    [includeClosed]
  );

  const tasksByStatus = useMemo(() => {
    const map: Record<TaskStatus, HubTask[]> = {
      backlog: [],
      todo: [],
      doing: [],
      review: [],
      done: [],
      closed: [],
    };
    for (const t of tasks) {
      if (map[t.status]) map[t.status].push(t);
    }
    return map;
  }, [tasks]);

  const runnerCfg = runnerStatus?.config;
  return (
    <div className="space-y-3.5">
      {/* Top Action & Filter Toolbar */}
      <div className="surface-card rounded-2xl p-3.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={projectFilter}
            onChange={(e) => setProjectFilter(e.target.value)}
            className="h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs font-medium text-[var(--ink-primary)] outline-none max-w-[220px]"
          >
            <option value="">全部项目 ({counts.active} 活跃)</option>
            {projectOptions.map((opt) => (
              <option key={opt.key} value={opt.key}>
                {opt.label}
              </option>
            ))}
          </select>

          <div className="relative">
            <MagnifyingGlass size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
            <input
              type="text"
              value={localSearch}
              onChange={(e) => setLocalSearch(e.target.value)}
              placeholder="筛选 #ID、标题、标签…"
              className="h-9 pl-8 pr-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs w-44 outline-none focus:border-[var(--border-strong)]"
            />
          </div>

          <label className="inline-flex items-center gap-1.5 px-2.5 h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs cursor-pointer select-none">
            <input
              type="checkbox"
              checked={onlyHuman}
              onChange={(e) => setOnlyHuman(e.target.checked)}
              className="accent-indigo-600"
            />
            <User size={13} className="text-amber-500" />
            <span>仅看人工</span>
          </label>

          <label className="inline-flex items-center gap-1.5 px-2.5 h-9 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs cursor-pointer select-none">
            <input
              type="checkbox"
              checked={includeClosed}
              onChange={(e) => setIncludeClosed(e.target.checked)}
              className="accent-indigo-600"
            />
            <span>已关闭 ({counts.closed})</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              loadTasks();
              loadRunnerStatus(true);
            }}
            className="h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:bg-[var(--bg-subtle)] text-xs font-medium inline-flex items-center gap-1.5 transition"
          >
            <ArrowsClockwise size={14} className={loading ? 'animate-spin' : ''} />
            <span>刷新</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setIssueRepoUrl(gitProjectsWithRemote[0]?.remote || '');
              setIssueProjKey(gitProjectsWithRemote[0]?.p.folder_name || projectFilter || '');
              setIssueOpen(true);
            }}
            className="h-9 px-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:bg-[var(--bg-subtle)] text-xs font-medium inline-flex items-center gap-1.5 transition"
          >
            <CloudArrowDown size={14} />
            <span>导入 Issue</span>
          </button>

          <button
            type="button"
            onClick={openMcpModal}
            className="h-9 px-3 rounded-xl border border-indigo-500/30 bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/15 text-xs font-semibold inline-flex items-center gap-1.5 transition"
          >
            <Plugs size={14} weight="bold" />
            <span>连接 MCP</span>
          </button>

          <button
            type="button"
            onClick={openCreateModal}
            className="h-9 px-3.5 rounded-xl btn-primary text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Plus size={14} weight="bold" />
            <span>新建任务</span>
          </button>
        </div>
      </div>

      {/* Codex Auto-Runner Control Bar */}
      <TaskRunnerBar
        runnerStatus={runnerStatus}
        counts={counts}
        hasRunningJobs={hasRunningJobs}
        updatingRunner={updatingRunner}
        dispatchingId={dispatchingId}
        onUpdateRunner={handleUpdateRunner}
        onDispatchNext={() => handleDispatchTask(undefined)}
      />

      {/* Kanban Columns */}
      <div
        className={`grid gap-3.5 items-start ${
          includeClosed ? 'grid-cols-1 md:grid-cols-3 xl:grid-cols-6' : 'grid-cols-1 md:grid-cols-3 xl:grid-cols-5'
        }`}
      >
        {columns.map((col) => {
          const colTasks = tasksByStatus[col.id] || [];
          const isOver = dragOverCol === col.id;
          return (
            <div
              key={col.id}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOverCol(col.id);
              }}
              onDragLeave={() => setDragOverCol((curr) => (curr === col.id ? null : curr))}
              onDrop={(e) => {
                e.preventDefault();
                setDragOverCol(null);
                if (dragTaskId !== null) {
                  const found = tasks.find((x) => x.id === dragTaskId);
                  setDragTaskId(null);
                  if (found) handleMoveStatus(found, col.id);
                }
              }}
              className={`rounded-2xl border transition min-h-[420px] flex flex-col ${
                isOver
                  ? 'border-indigo-500 bg-indigo-500/5 ring-2 ring-indigo-500/20'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-surface)]'
              }`}
            >
              {/* Column Header */}
              <div className={`px-3.5 py-2.5 rounded-t-2xl border-b border-[var(--border-subtle)] flex items-center justify-between ${col.headerBg}`}>
                <div className="flex items-center gap-2 min-w-0">
                  <span className={`w-2 h-2 rounded-full shrink-0 ${col.dotClass}`} />
                  <span className="text-xs font-semibold truncate">{col.label}</span>
                  <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-full bg-[var(--bg-subtle)] text-[var(--ink-muted)] tabular-nums">
                    {colTasks.length}
                  </span>
                </div>
                <span className="text-[10px] text-[var(--ink-muted)] shrink-0">{col.hint}</span>
              </div>

              {/* Cards */}
              <div className="p-2.5 space-y-2.5 flex-1">
                {colTasks.length === 0 ? (
                  <div className="py-10 text-center text-[11px] text-[var(--ink-muted)] opacity-75">暂无卡片</div>
                ) : (
                  colTasks.map((t) => (
                    <TaskCard
                      key={t.id}
                      task={t}
                      dispatchingId={dispatchingId}
                      onDragStart={(id) => setDragTaskId(id)}
                      onDragEnd={() => {
                        setDragTaskId(null);
                        setDragOverCol(null);
                      }}
                      onOpen={openTaskDrawer}
                      onDispatch={handleDispatchTask}
                      onMoveStatus={handleMoveStatus}
                    />
                  ))
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Create Task Modal */}
      <CreateTaskModal
        open={createOpen}
        projectOptions={projectOptions}
        newProj={newProj}
        newTitle={newTitle}
        newStatus={newStatus}
        newPriority={newPriority}
        newHumanOnly={newHumanOnly}
        newWaitsText={newWaitsText}
        newTagsText={newTagsText}
        newDesc={newDesc}
        submitting={submittingCreate}
        setNewProj={setNewProj}
        setNewTitle={setNewTitle}
        setNewStatus={setNewStatus}
        setNewPriority={setNewPriority}
        setNewHumanOnly={setNewHumanOnly}
        setNewWaitsText={setNewWaitsText}
        setNewTagsText={setNewTagsText}
        setNewDesc={setNewDesc}
        onClose={() => setCreateOpen(false)}
        onSubmit={handleCreateTask}
      />

      {/* Import GitHub / Gitee Issues Modal */}
      <ImportIssuesModal
        open={issueOpen}
        gitProjects={gitProjectsWithRemote}
        repoUrl={issueRepoUrl}
        projKey={issueProjKey}
        importing={importingIssues}
        setRepoUrl={setIssueRepoUrl}
        setProjKey={setIssueProjKey}
        onClose={() => setIssueOpen(false)}
        onSubmit={handleImportIssues}
      />

      {/* Task Detail Drawer */}
      {activeTask && (
        <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex justify-end">
          <div className="w-full max-w-xl h-full bg-[var(--bg-surface)] border-l border-[var(--border-subtle)] shadow-2xl flex flex-col">
            <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <span className="font-mono text-xs px-2 py-0.5 rounded bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
                  #{activeTask.id}
                </span>
                <span className="text-[11px] font-mono text-[var(--ink-muted)]">v{activeTask.version}</span>
                {loadingDetail && <span className="text-[11px] text-[var(--ink-muted)]">同步中…</span>}
              </div>
              <div className="flex items-center gap-1.5">
                {(activeTask.status === 'todo' || activeTask.status === 'backlog') && activeTask.run_state !== 'running' && (
                  <button
                    type="button"
                    disabled={dispatchingId !== null}
                    onClick={() => handleDispatchTask(activeTask.id, editTargetNode || activeTask.target_node_id)}
                    className="h-8 px-3 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-semibold inline-flex items-center gap-1 disabled:opacity-50"
                  >
                    <Play size={12} weight="fill" />
                    <span>{dispatchingId === activeTask.id ? '派发中…' : '派给 Codex 跑'}</span>
                  </button>
                )}
                {activeTask.status !== 'closed' && (
                  <button
                    type="button"
                    onClick={() => handleMoveStatus(activeTask, 'closed', `任务 #${activeTask.id} 已关闭`)}
                    className="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] text-[11px] hover:bg-[var(--bg-subtle)]"
                  >
                    关闭归档
                  </button>
                )}
                <button type="button" onClick={() => handleDeleteTask(activeTask)} className="p-1.5 rounded-lg text-rose-500 hover:bg-rose-500/10" title="彻底删除">
                  <Trash size={15} />
                </button>
                <button type="button" onClick={() => setActiveTask(null)} className="p-1.5 rounded-lg text-[var(--ink-muted)] hover:text-[var(--ink-primary)]">
                  <X size={16} />
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {/* Review Acceptance Banner */}
              {activeTask.status === 'review' && (
                <div className="rounded-xl border border-violet-500/35 bg-violet-500/10 p-3.5 flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs">
                    <div className="font-semibold text-violet-700 dark:text-violet-300">已提交待验收</div>
                    <div className="text-[11px] text-[var(--ink-muted)]">如需继续修改，在底部写评论打回「待办」即可让 Codex 接着改</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleMoveStatus(activeTask, 'todo', `任务 #${activeTask.id} 已打回待办`)}
                      className="h-8 px-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-xs font-medium"
                    >
                      打回待办
                    </button>
                    <button
                      type="button"
                      onClick={() => handleMoveStatus(activeTask, 'done', `任务 #${activeTask.id} 已验收通过`)}
                      className="h-8 px-3.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold inline-flex items-center gap-1"
                    >
                      <CheckCircle size={14} weight="fill" /> 验收通过
                    </button>
                  </div>
                </div>
              )}

              {/* Last run error notice */}
              {activeTask.last_run_error && (
                <div className="rounded-xl border border-rose-500/30 bg-rose-500/8 p-3 text-xs text-rose-600 dark:text-rose-400">
                  <span className="font-semibold">最近执行提示：</span>
                  {activeTask.last_run_error}
                </div>
              )}

              {/* 4-Line AI Handoff Summary */}
              {activeTask.handoff && (
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3.5 space-y-1.5 text-xs">
                  <div className="text-[11px] font-semibold text-emerald-700 dark:text-emerald-400">
                    结构化交接报告（{activeTask.assignee ? `@${activeTask.assignee}` : 'Agent'}）
                  </div>
                  <div><span className="font-semibold">Done：</span>{activeTask.handoff.done || '-'}</div>
                  <div><span className="font-semibold">Remaining：</span>{activeTask.handoff.remaining || '无'}</div>
                  <div><span className="font-semibold">Verified：</span>{activeTask.handoff.verified || '-'}</div>
                  <div><span className="font-semibold">Next step：</span>{activeTask.handoff.next_step || '-'}</div>
                </div>
              )}

              {/* Linked Conversations ("功能小群"上下文聚合) */}
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/45 p-3.5 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold">
                    关联对话上下文小群（{(activeTask.linked_convs || []).length}）
                  </span>
                  <span className="text-[10.5px] text-[var(--ink-muted)]">跨多条对话溯源此功能全貌</span>
                </div>

                {(activeTask.linked_convs || []).length > 0 ? (
                  <div className="space-y-1.5">
                    {(activeTask.linked_convs || []).map((lc) => (
                      <div key={lc.uid} className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[var(--bg-subtle)] text-[var(--ink-muted)] uppercase shrink-0">
                            {lc.harness || 'chat'}
                          </span>
                          <span className="truncate font-medium">{lc.title || lc.uid}</span>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {onOpenConversation && (
                            <button
                              type="button"
                              onClick={() => onOpenConversation(lc.uid, lc.node_id)}
                              className="px-2 py-0.5 rounded-md bg-indigo-500/12 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/20 text-[11px] font-medium inline-flex items-center gap-1"
                            >
                              <ArrowSquareOut size={11} /> 查看对话
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => handleUnlinkConversation(lc.uid)}
                            className="p-0.5 text-[var(--ink-muted)] hover:text-rose-500"
                            title="移除关联"
                          >
                            <X size={12} />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="text-[11px] text-[var(--ink-muted)]">暂未关联对话（Codex 自动执行后会自动挂载，也可下方手动绑定）</div>
                )}

                {candidateConvsForDrawer.length > 0 && (
                  <div className="flex items-center gap-2 pt-1">
                    <select
                      value={selectedBindConv}
                      onChange={(e) => setSelectedBindConv(e.target.value)}
                      className="flex-1 h-8 px-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[11px] outline-none"
                    >
                      <option value="">选择已有对话并入此任务卡…</option>
                      {candidateConvsForDrawer.map((c) => (
                        <option key={c.uid} value={c.uid}>
                          [{c.harness_label}] {c.title} ({c.project_label})
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      disabled={!selectedBindConv}
                      onClick={handleBindConversation}
                      className="h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:bg-[var(--bg-subtle)] text-[11px] font-medium disabled:opacity-45"
                    >
                      关联
                    </button>
                  </div>
                )}
              </div>

              {/* Edit Form */}
              <form onSubmit={handleSaveDetail} className="space-y-3">
                <div>
                  <label className="block text-[11px] text-[var(--ink-muted)] mb-1">标题</label>
                  <input
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    className="w-full h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs font-medium outline-none"
                  />
                </div>

                <div className="grid grid-cols-3 gap-2.5">
                  <div>
                    <label className="block text-[11px] text-[var(--ink-muted)] mb-1">项目</label>
                    <input
                      value={editProj}
                      onChange={(e) => setEditProj(e.target.value)}
                      className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-[var(--ink-muted)] mb-1">状态</label>
                    <select
                      value={editStatus}
                      onChange={(e) => setEditStatus(e.target.value as TaskStatus)}
                      className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                    >
                      {[...BASE_COLUMNS, CLOSED_COLUMN].map((c) => (
                        <option key={c.id} value={c.id}>{c.label} ({c.id})</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-[var(--ink-muted)] mb-1">优先级</label>
                    <select
                      value={editPriority}
                      onChange={(e) => setEditPriority(e.target.value as TaskPriority)}
                      className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                    >
                      <option value="P0">P0</option>
                      <option value="P1">P1</option>
                      <option value="P2">P2</option>
                      <option value="P3">P3</option>
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2.5">
                  <div>
                    <label className="block text-[11px] text-[var(--ink-muted)] mb-1">执行节点</label>
                    <select
                      value={editTargetNode}
                      onChange={(e) => setEditTargetNode(e.target.value)}
                      className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                    >
                      <option value="">自动匹配</option>
                      {(runnerStatus?.nodes || []).map((n) => (
                        <option key={n.id} value={n.id}>{n.name}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-[var(--ink-muted)] mb-1">前置依赖 ID</label>
                    <input
                      value={editWaitsText}
                      onChange={(e) => setEditWaitsText(e.target.value)}
                      className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-[var(--ink-muted)] mb-1">标签</label>
                    <input
                      value={editTagsText}
                      onChange={(e) => setEditTagsText(e.target.value)}
                      className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] text-[var(--ink-muted)] mb-1">关联链接（Issue / PR / 文档）</label>
                  <div className="flex items-center gap-2">
                    <input
                      value={editUrl}
                      onChange={(e) => setEditUrl(e.target.value)}
                      placeholder="https://..."
                      className="flex-1 h-9 px-2.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                    />
                    {editUrl.trim() && (
                      <a
                        href={editUrl.trim()}
                        target="_blank"
                        rel="noreferrer"
                        className="h-9 px-2.5 rounded-xl border border-[var(--border-subtle)] inline-flex items-center gap-1 text-xs hover:bg-[var(--bg-subtle)]"
                      >
                        <LinkSimple size={13} /> 打开
                      </a>
                    )}
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] text-[var(--ink-muted)] mb-1">详细描述</label>
                  <textarea
                    rows={3}
                    value={editDesc}
                    onChange={(e) => setEditDesc(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none resize-y"
                  />
                </div>

                <div className="flex items-center justify-between pt-1">
                  <label className="inline-flex items-center gap-2 text-xs cursor-pointer">
                    <input type="checkbox" checked={editHumanOnly} onChange={(e) => setEditHumanOnly(e.target.checked)} className="accent-amber-500" />
                    <span>人工保留（AI 不自动认领）</span>
                  </label>
                  <button type="submit" disabled={savingDetail} className="h-8 px-4 rounded-xl btn-primary text-xs font-semibold disabled:opacity-60">
                    {savingDetail ? '保存中…' : '保存修改'}
                  </button>
                </div>
              </form>

              {/* Comments Timeline with "查看对话" per execution turn */}
              <div className="pt-3 border-t border-[var(--border-subtle)] space-y-3">
                <div className="text-xs font-semibold">进展与评论（{(activeTask.comments || []).length}）</div>
                <div className="space-y-2">
                  {(activeTask.comments || []).length === 0 ? (
                    <div className="text-[11px] text-[var(--ink-muted)]">暂无评论记录</div>
                  ) : (
                    (activeTask.comments || []).map((c) => (
                      <div key={c.id} className="rounded-xl bg-[var(--bg-subtle)]/70 border border-[var(--border-subtle)] p-2.5 space-y-1.5">
                        <div className="flex items-center justify-between gap-2 text-[10.5px] text-[var(--ink-muted)]">
                          <span className="font-mono font-semibold text-[var(--ink-secondary)]">@{c.author}</span>
                          <div className="flex items-center gap-2">
                            {c.conv_uid && onOpenConversation && (
                              <button
                                type="button"
                                onClick={() => onOpenConversation(c.conv_uid!, c.node_id || undefined)}
                                className="px-2 py-0.5 rounded bg-indigo-500/12 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-500/20 font-medium inline-flex items-center gap-1"
                              >
                                <ArrowSquareOut size={11} /> 查看对话
                              </button>
                            )}
                            <span>{c.created_at}</span>
                          </div>
                        </div>
                        <pre className="text-xs whitespace-pre-wrap font-sans leading-relaxed text-[var(--ink-primary)]">
                          {c.body}
                        </pre>
                      </div>
                    ))
                  )}
                </div>

                <form onSubmit={handleAddComment} className="flex items-center gap-2">
                  <input
                    value={commentText}
                    onChange={(e) => setCommentText(e.target.value)}
                    placeholder="添加反馈或二改要求（打回待办时 Codex 会自动读取此评论）…"
                    className="flex-1 h-9 px-3 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs outline-none"
                  />
                  <button
                    type="submit"
                    disabled={postingComment || !commentText.trim()}
                    className="h-9 px-3.5 rounded-xl btn-primary text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-50"
                  >
                    <PaperPlaneTilt size={13} weight="fill" /> 发送
                  </button>
                </form>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* MCP Integration Modal */}
      <McpConnectModal
        open={mcpOpen}
        loading={mcpLoading}
        config={mcpConfig}
        copiedKey={copiedKey}
        onCopy={copySnippet}
        onClose={() => setMcpOpen(false)}
      />
    </div>
  );
}
