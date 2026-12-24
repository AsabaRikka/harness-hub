import { useEffect, useMemo, useRef, useState } from 'react';
import {
  X,
  Copy,
  DownloadSimple,
  ArrowsLeftRight,
  Brain,
  CaretRight,
  Gauge,
  ChatsCircle,
  ClipboardText,
  PencilSimple,
  Check,
  Archive,
  FolderMinus,
  Trash,
  ArrowsOutSimple,
  ArrowsInSimple,
  MagnifyingGlass,
  User,
  Sparkle,
  ArrowDown,
  ArrowUp,
  BookmarkSimple,
} from '@phosphor-icons/react';
import {
  fmtMoney,
  hubApi,
  normalizeHubHarness,
  type ConversationOptimization,
  type ConversationTelemetry,
  type HubConversation,
  type HubMessage,
  type HubProject,
  type HubTask,
  type SessionReportResult,
} from '@/lib/hubApi';
import { getActiveNodeId } from '@/lib/nodeContext';
import { HARNESS_META } from '@/lib/format';
import { TelemetryPanel } from '@/components/TelemetryPanel';
import { TakeoverModal } from '@/components/TakeoverModal';
import { MarkdownView } from '@/components/MarkdownView';
import { SessionReportPanel } from '@/components/SessionReportPanel';

interface Props {
  uid: string | null;
  nodeId?: string;
  projects: HubProject[];
  onClose: () => void;
  onMutated: (msg: string, opId?: string, newIndex?: any) => void;
  onJumpToSync: (uid: string) => void;
  onJumpToTokens?: () => void;
  onOpenConversation?: (uid: string) => void;
}

export function ConversationDrawer({
  uid,
  nodeId,
  projects,
  onClose,
  onMutated,
  onJumpToSync,
  onJumpToTokens,
  onOpenConversation,
}: Props) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conv, setConv] = useState<HubConversation | null>(null);
  const [messages, setMessages] = useState<HubMessage[]>([]);
  const [thinkingCount, setThinkingCount] = useState(0);
  const [markdown, setMarkdown] = useState('');
  const [syncing, setSyncing] = useState<string | null>(null);

  // Reading UX states
  const [expanded, setExpanded] = useState(false);
  const [msgSearch, setMsgSearch] = useState('');
  const [onlyUserPrompts, setOnlyUserPrompts] = useState(false);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  // Telemetry & Session Report state
  const [drawerTab, setDrawerTab] = useState<'messages' | 'report' | 'telemetry'>('messages');
  const [currency, setCurrency] = useState<'CNY' | 'USD'>('CNY');
  const [telemetry, setTelemetry] = useState<ConversationTelemetry | null>(null);
  const [optimization, setOptimization] = useState<ConversationOptimization | null>(null);
  const [loadingTel, setLoadingTel] = useState(false);
  const [sessionReport, setSessionReport] = useState<SessionReportResult | null>(null);
  const [loadingReport, setLoadingReport] = useState(false);
  const [writingReport, setWritingReport] = useState(false);
  const [takeoverOpen, setTakeoverOpen] = useState(false);

  // Inline lossless rename & native move states
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState('');
  const [savingTitle, setSavingTitle] = useState(false);
  const [movingProj, setMovingProj] = useState(false);
  const [linkTaskOpen, setLinkTaskOpen] = useState(false);
  const [boardTasks, setBoardTasks] = useState<HubTask[]>([]);
  const [loadingTasks, setLoadingTasks] = useState(false);
  const [newCardTitle, setNewCardTitle] = useState('');
  const [linkingTask, setLinkingTask] = useState(false);

  useEffect(() => {
    if (!uid) return;
    setLoading(true);
    setLoadingTel(true);
    setError(null);
    setTelemetry(null);
    setOptimization(null);
    setSessionReport(null);
    setTakeoverOpen(false);
    setDrawerTab('messages');
    setEditingTitle(false);
    setMsgSearch('');
    setOnlyUserPrompts(false);
    setLinkTaskOpen(false);

    hubApi
      .getConversationMessages(uid, nodeId)
      .then((res) => {
        setConv(res.conversation);
        setMessages(res.messages || []);
        setThinkingCount(res.thinking_count || 0);
        setMarkdown(res.markdown || '');
      })
      .catch((e) => setError(e?.message || '读取对话失败'))
      .finally(() => setLoading(false));

    hubApi
      .getTokenDetail(uid, nodeId)
      .then((res) => {
        setTelemetry(res.telemetry || null);
        setOptimization(res.optimization || null);
      })
      .catch(() => {
        setTelemetry(null);
        setOptimization(null);
      })
      .finally(() => setLoadingTel(false));
  }, [uid, nodeId]);

  useEffect(() => {
    if (!uid) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !editingTitle && !takeoverOpen) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [uid, editingTitle, takeoverOpen, onClose]);

  const visibleMessages = useMemo(() => {
    const q = msgSearch.trim().toLowerCase();
    return messages
      .map((m, idx) => ({ m, idx }))
      .filter(({ m }) => {
        if (onlyUserPrompts && m.role !== 'user') return false;
        if (q) {
          const hay = `${m.text || ''} ${m.thinking || ''}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
  }, [messages, msgSearch, onlyUserPrompts]);

  if (!uid) return null;

  const harnessMeta = conv ? HARNESS_META[normalizeHubHarness(conv.harness)] : null;

  const handleSummarizeSession = async (writeToProject = false) => {
    if (!conv) return;
    if (writeToProject) setWritingReport(true);
    else setLoadingReport(true);
    setDrawerTab('report');
    try {
      const res = await hubApi.summarizeSession({ uid: conv.uid, write_to_project: writeToProject });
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

  const handleNativeSync = async (target: 'codex' | 'antigravity' | 'deepseek' | 't3code') => {
    if (!conv) return;
    setSyncing(target);
    try {
      const res = await hubApi.nativeSync({ uid: conv.uid, target_harness: target });
      onMutated(res.result?.note || `已原生同步到 ${target}`, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`同步失败: ${e?.message || e}`);
    } finally {
      setSyncing(null);
    }
  };

  const handleSaveTitle = async () => {
    if (!conv || !titleDraft.trim() || titleDraft.trim() === conv.title) {
      setEditingTitle(false);
      return;
    }
    setSavingTitle(true);
    try {
      const res = await hubApi.renameConversation(conv.uid, titleDraft.trim());
      setConv({ ...conv, title: titleDraft.trim() });
      setEditingTitle(false);
      onMutated(`已无损重命名会话（已同步 ${conv.harness_label} 原生库）`, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`重命名失败: ${e?.message || e}`);
    } finally {
      setSavingTitle(false);
    }
  };

  const handleBindProject = async (projectId: string) => {
    if (!conv) return;
    setMovingProj(true);
    try {
      if (projectId) {
        const res = await hubApi.moveConversation(conv.uid, projectId);
        const target = projects.find((p) => p.id === projectId);
        setConv({
          ...conv,
          project_id: projectId,
          project_label: target ? target.display_name || target.folder_name : conv.project_label,
          workspace_path: res.result?.target_path || conv.workspace_path,
        });
        onMutated(`已无损移动会话至「${res.result?.target_name}」（已同步 ${conv.harness_label} 原生库）`, res.op_id, res.index);
      } else {
        const res = await hubApi.linkConversation(conv.uid, '');
        setConv({ ...conv, project_id: '', project_label: '独立对话' });
        onMutated('已解除项目关联', res.op_id, res.index);
      }
    } catch (e: any) {
      onMutated(`移动失败: ${e?.message || e}`);
    } finally {
      setMovingProj(false);
    }
  };

  const downloadMd = () => {
    if (!markdown.trim()) {
      onMutated('暂无可下载的 Markdown 内容');
      return;
    }
    try {
      const rawTitle = (conv?.title || 'conversation').trim();
      const safeName =
        rawTitle
          .replace(/[<>:"/\\|?*\x00-\x1f]+/g, '_')
          .replace(/\s+/g, ' ')
          .trim()
          .slice(0, 80) || 'conversation';
      const filename = `${safeName}.md`;
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      onMutated(`已下载 ${filename}（含思考过程）`);
    } catch {
      onMutated('下载 Markdown 文件失败');
    }
  };

  const copySingleMessage = async (idx: number, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx((curr) => (curr === idx ? null : curr)), 1400);
    } catch {
      // ignore
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={onClose} />
      <aside
        className={`relative w-full h-full bg-[var(--bg-surface)] border-l border-[var(--border-subtle)] shadow-2xl flex flex-col transition-[max-width] duration-200 ${
          expanded ? 'max-w-[95vw]' : 'max-w-[920px]'
        }`}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b border-[var(--border-subtle)] flex items-start justify-between gap-4 shrink-0">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5 mb-1.5">
              {conv && (
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[11px] font-medium bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
                  {harnessMeta && <span className={`w-1.5 h-1.5 rounded-full ${harnessMeta.dotColor}`} />}
                  {conv.harness_label}
                </span>
              )}
              {conv && (
                <span className="px-2 py-0.5 rounded-md text-[11px] bg-[var(--bg-subtle)] text-[var(--ink-muted)]">
                  {conv.project_label}
                </span>
              )}
              <span className="px-2 py-0.5 rounded-md text-[11px] bg-[var(--bg-subtle)] text-[var(--ink-muted)]">
                {messages.length} 条消息
              </span>
              {thinkingCount > 0 && (
                <span className="px-2 py-0.5 rounded-md text-[11px] font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 inline-flex items-center gap-1">
                  <Brain size={12} /> 含 {thinkingCount} 段思考
                </span>
              )}
              {telemetry && telemetry.total_tokens > 0 && (
                <>
                  <button
                    onClick={() => setDrawerTab('telemetry')}
                    className="px-2 py-0.5 rounded-md text-[11px] font-mono font-medium bg-blue-500/10 text-blue-700 dark:text-blue-400 hover:bg-blue-500/20 transition inline-flex items-center gap-1"
                    title="查看上下文与费用详情"
                  >
                    <Gauge size={12} /> 上下文 {telemetry.context_used_pct.toFixed(1)}%
                  </button>
                  <button
                    onClick={() => setDrawerTab('telemetry')}
                    className="px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold bg-amber-500/12 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20 transition"
                    title="查看费用明细"
                  >
                    {fmtMoney(telemetry.cost_cny, telemetry.cost_usd, currency)}
                  </button>
                </>
              )}
            </div>
            {editingTitle && conv ? (
              <div className="flex items-center gap-1.5 mt-0.5">
                <input
                  value={titleDraft}
                  onChange={(e) => setTitleDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleSaveTitle();
                    if (e.key === 'Escape') setEditingTitle(false);
                  }}
                  autoFocus
                  className="flex-1 h-8 px-2.5 rounded-lg text-sm font-medium bg-[var(--bg-canvas)] border border-[var(--accent)] outline-none"
                />
                <button
                  disabled={savingTitle}
                  onClick={handleSaveTitle}
                  className="btn-primary h-8 px-2.5 rounded-lg text-xs inline-flex items-center gap-1"
                >
                  <Check size={13} /> {savingTitle ? '保存中' : '保存'}
                </button>
                <button
                  onClick={() => setEditingTitle(false)}
                  className="btn-secondary h-8 px-2 rounded-lg text-xs"
                >
                  取消
                </button>
              </div>
            ) : (
              <div className="flex items-center gap-1.5 group">
                <h2 className="text-base font-semibold tracking-tight truncate">{conv?.title || '加载对话中…'}</h2>
                {conv && (
                  <button
                    onClick={() => {
                      setTitleDraft(conv.title);
                      setEditingTitle(true);
                    }}
                    className="p-1 rounded-md text-[var(--ink-muted)] hover:text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)] transition shrink-0"
                    title="无损重命名会话（同步写入原软件数据库）"
                  >
                    <PencilSimple size={13} />
                  </button>
                )}
              </div>
            )}
            <p className="text-[11.5px] font-mono text-[var(--ink-muted)] truncate mt-0.5">
              {conv?.workspace_path || '未绑定本地项目路径'} · {conv?.updated_at || ''}
            </p>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <div className="inline-flex rounded-xl p-0.5 bg-[var(--bg-subtle)] text-xs">
              <button
                onClick={() => setDrawerTab('messages')}
                className={`px-2.5 py-1 rounded-lg font-medium inline-flex items-center gap-1 transition ${
                  drawerTab === 'messages'
                    ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs'
                    : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
                }`}
              >
                <ChatsCircle size={13} /> 对话
              </button>
              <button
                onClick={() => {
                  setDrawerTab('report');
                  if (!sessionReport && !loadingReport && conv) {
                    handleSummarizeSession(false);
                  }
                }}
                className={`px-2.5 py-1 rounded-lg font-medium inline-flex items-center gap-1 transition ${
                  drawerTab === 'report'
                    ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs'
                    : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
                }`}
              >
                <ClipboardText size={13} /> 总结报告
              </button>
              <button
                onClick={() => setDrawerTab('telemetry')}
                className={`px-2.5 py-1 rounded-lg font-medium inline-flex items-center gap-1 transition ${
                  drawerTab === 'telemetry'
                    ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs'
                    : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
                }`}
              >
                <Gauge size={13} /> Token 与上下文
              </button>
            </div>
            {drawerTab === 'telemetry' && (
              <button
                onClick={() => setCurrency((c) => (c === 'CNY' ? 'USD' : 'CNY'))}
                className="w-7 h-7 rounded-lg text-xs font-mono font-semibold bg-[var(--bg-subtle)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] transition"
                title="切换人民币 / 美元"
              >
                {currency === 'CNY' ? '¥' : '$'}
              </button>
            )}
            <button
              onClick={() => setExpanded((v) => !v)}
              className="w-8 h-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] transition"
              title={expanded ? '恢复标准宽度' : '宽屏沉浸阅读'}
            >
              {expanded ? <ArrowsInSimple size={15} /> : <ArrowsOutSimple size={15} />}
            </button>
            <button
              onClick={onClose}
              className="w-8 h-8 rounded-lg flex items-center justify-center text-[var(--ink-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)] transition"
              title="关闭 (Esc)"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        {/* Action Toolbar */}
        {conv && (
          <div className="px-6 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-canvas)] flex flex-wrap items-center gap-1.5 shrink-0">
            {conv.harness !== 'codex' && (
              <button
                disabled={!!syncing}
                onClick={() => handleNativeSync('codex')}
                className="btn-primary px-2.5 py-1 rounded-lg text-[11.5px] font-medium inline-flex items-center gap-1"
              >
                <ArrowsLeftRight size={12} />
                {syncing === 'codex' ? '同步中…' : '原生同步到 Codex'}
              </button>
            )}
            {conv.harness !== 'antigravity' && (
              <button
                disabled={!!syncing}
                onClick={() => handleNativeSync('antigravity')}
                className="btn-secondary px-2.5 py-1 rounded-lg text-[11.5px] font-medium"
              >
                {syncing === 'antigravity' ? '同步中…' : '同步到 Antigravity'}
              </button>
            )}
            {conv.harness !== 't3code' && (
              <button
                disabled={!!syncing}
                onClick={() => handleNativeSync('t3code')}
                className="btn-secondary px-2.5 py-1 rounded-lg text-[11.5px] font-medium"
              >
                {syncing === 't3code' ? '同步中…' : '同步到 T3 Code'}
              </button>
            )}
            <button
              disabled={loadingReport}
              onClick={() => handleSummarizeSession(false)}
              className="px-2.5 py-1 rounded-lg text-[11.5px] font-medium bg-indigo-600 text-white hover:bg-indigo-700 inline-flex items-center gap-1 transition disabled:opacity-50"
            >
              <ClipboardText size={12} weight="fill" /> {loadingReport ? '总结中…' : '一键总结报告'}
            </button>
            <button
              onClick={() => {
                onClose();
                onJumpToSync(conv.uid);
              }}
              className="btn-secondary px-2.5 py-1 rounded-lg text-[11.5px] font-medium"
            >
              生成交接卡
            </button>
            <button
              onClick={async () => {
                setNewCardTitle(conv.title || '');
                setLinkTaskOpen(true);
                setLoadingTasks(true);
                try {
                  const res = await hubApi.listTasks({ limit: 80 });
                  setBoardTasks(res.tasks || []);
                } catch (e: any) {
                  onMutated(`加载任务列表失败: ${e?.message || e}`);
                } finally {
                  setLoadingTasks(false);
                }
              }}
              className="btn-secondary px-2.5 py-1 rounded-lg text-[11.5px] font-medium inline-flex items-center gap-1"
              title="将此对话归入云端任务卡上下文小群，便于随时回溯"
            >
              <BookmarkSimple size={12} /> 归入任务卡
            </button>
            <button
              disabled={!markdown}
              onClick={downloadMd}
              className="btn-secondary px-2.5 py-1 rounded-lg text-[11.5px] font-medium inline-flex items-center gap-1 disabled:opacity-50"
              title="下载完整对话为 .md 文件（含思考过程）"
            >
              <DownloadSimple size={12} /> 下载 MD
            </button>
            <button
              onClick={async () => {
                const act = conv.status === 'archived' ? 'unarchive' : 'archive';
                try {
                  const res = await hubApi.conversationLifecycle(conv.uid, act);
                  setConv({ ...conv, status: act === 'archive' ? 'archived' : 'active' });
                  onMutated(act === 'archive' ? '会话已归档' : '已取消归档', res.op_id, res.index);
                } catch (e: any) {
                  onMutated(`操作失败: ${e?.message || e}`);
                }
              }}
              className="btn-secondary px-2.5 py-1 rounded-lg text-[11.5px] font-medium inline-flex items-center gap-1"
              title="归档或取消归档此会话（同步三端，可回滚）"
            >
              <FolderMinus size={12} /> {conv.status === 'archived' ? '取消归档' : '归档'}
            </button>
            <button
              onClick={async () => {
                try {
                  const res = await hubApi.conversationLifecycle(conv.uid, 'quarantine');
                  onClose();
                  onMutated('会话已安全隔离（可在「已隔离」列表或回滚中心一键恢复）', res.op_id, res.index);
                } catch (e: any) {
                  onMutated(`隔离失败: ${e?.message || e}`);
                }
              }}
              className="px-2.5 py-1 rounded-lg text-[11.5px] font-medium bg-amber-500/12 text-amber-700 dark:text-amber-400 hover:bg-amber-500/20 inline-flex items-center gap-1 transition"
              title="安全隔离此会话（从原软件隐藏并留存快照，可一键恢复）"
            >
              <Archive size={12} /> 隔离
            </button>
            <button
              onClick={async () => {
                if (!window.confirm(`确定安全删除会话「${conv.title}」吗？（原数据会移入回滚回收区，可在「回滚与设置」一键撤销）`)) return;
                try {
                  const res = await hubApi.conversationLifecycle(conv.uid, 'delete');
                  onClose();
                  onMutated('会话已安全删除至回滚回收区', res.op_id, res.index);
                } catch (e: any) {
                  onMutated(`删除失败: ${e?.message || e}`);
                }
              }}
              className="px-2.5 py-1 rounded-lg text-[11.5px] font-medium bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 inline-flex items-center gap-1 transition"
              title="安全删除此会话（移入回收区，支持一键回滚）"
            >
              <Trash size={12} /> 删除
            </button>

            <select
              disabled={movingProj}
              value={conv.project_id || ''}
              onChange={(e) => handleBindProject(e.target.value)}
              title="无损移动此会话到其他项目（同步修改三端数据库，不影响历史上下文）"
              className="ml-auto max-w-[190px] h-7 px-2 rounded-lg text-[11.5px] bg-[var(--bg-surface)] border border-[var(--border-strong)] text-[var(--ink-primary)] outline-none"
            >
              <option value="">{movingProj ? '正在无损迁移…' : '移动到项目（未绑定）'}</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  移至：{p.display_name || p.folder_name}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* In-Conversation Reading Filter Bar */}
        {drawerTab === 'messages' && !loading && messages.length > 2 && (
          <div className="px-6 py-2 border-b border-[var(--border-subtle)]/70 bg-[var(--bg-surface)] flex items-center justify-between gap-2 shrink-0">
            <div className="relative flex-1 max-w-xs">
              <MagnifyingGlass size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
              <input
                value={msgSearch}
                onChange={(e) => setMsgSearch(e.target.value)}
                placeholder="在当前对话中搜索关键词…"
                className="w-full h-7 pl-7 pr-6 rounded-lg text-[11.5px] bg-[var(--bg-subtle)]/75 border border-transparent focus:border-[var(--border-strong)] outline-none"
              />
              {msgSearch && (
                <button
                  onClick={() => setMsgSearch('')}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                >
                  <X size={11} />
                </button>
              )}
            </div>
            <div className="flex items-center gap-1.5 text-[11px]">
              <button
                onClick={() => setOnlyUserPrompts((v) => !v)}
                className={`h-7 px-2.5 rounded-lg font-medium transition border ${
                  onlyUserPrompts
                    ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] border-transparent'
                    : 'bg-[var(--bg-subtle)]/70 text-[var(--ink-secondary)] border-transparent hover:border-[var(--border-strong)]'
                }`}
              >
                仅看提问
              </button>
              <button
                onClick={() => scrollRef.current?.scrollTo({ top: 0, behavior: 'smooth' })}
                className="h-7 w-7 rounded-lg bg-[var(--bg-subtle)]/70 text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] inline-flex items-center justify-center transition"
                title="回到顶部"
              >
                <ArrowUp size={12} />
              </button>
              <button
                onClick={() =>
                  scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })
                }
                className="h-7 w-7 rounded-lg bg-[var(--bg-subtle)]/70 text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] inline-flex items-center justify-center transition"
                title="跳到底部最新一条"
              >
                <ArrowDown size={12} />
              </button>
            </div>
          </div>
        )}

        {/* Main Content: Harness-Grade Rendered Messages OR Session Report OR Token & Context Telemetry */}
        <div ref={scrollRef} className="flex-1 overflow-y-auto px-6 sm:px-8 py-6">
          {drawerTab === 'report' ? (
            <div className="max-w-[860px] mx-auto">
              <SessionReportPanel
                report={sessionReport}
                loading={loadingReport}
                writing={writingReport}
                canWriteToProject={Boolean(conv?.project_id)}
                onGenerate={() => handleSummarizeSession(false)}
                onWriteToProject={() => handleSummarizeSession(true)}
                onNotify={(m) => onMutated(m)}
              />
            </div>
          ) : drawerTab === 'telemetry' ? (
            loadingTel ? (
              <div className="text-sm text-[var(--ink-muted)] py-10 text-center">正在解析该会话的 Token、费用与上下文增长轨迹…</div>
            ) : telemetry ? (
              <TelemetryPanel
                telemetry={telemetry}
                optimization={optimization}
                currency={currency}
                onOpenPricing={onJumpToTokens}
                onCreateTakeover={() => setTakeoverOpen(true)}
              />
            ) : (
              <div className="text-sm text-[var(--ink-muted)] py-10 text-center">该对话暂无 Token 与上下文计量记录</div>
            )
          ) : loading ? (
            <div className="space-y-4 max-w-3xl mx-auto">
              <div className="h-16 rounded-2xl bg-[var(--bg-subtle)]/60 animate-pulse" />
              <div className="h-44 rounded-2xl bg-[var(--bg-subtle)]/40 animate-pulse" />
              <div className="h-28 rounded-2xl bg-[var(--bg-subtle)]/40 animate-pulse" />
            </div>
          ) : error ? (
            <div className="text-sm text-rose-500 py-10 text-center">{error}</div>
          ) : visibleMessages.length === 0 ? (
            <div className="text-sm text-[var(--ink-muted)] py-10 text-center">
              {messages.length === 0 ? '该对话暂无可读取文本内容' : '当前过滤条件下没有匹配的消息'}
            </div>
          ) : (
            <div className="max-w-[820px] mx-auto space-y-6">
              {visibleMessages.map(({ m, idx }) => {
                const ts = (m.timestamp || '').slice(0, 19).replace('T', ' ');
                if (m.role === 'user') {
                  return (
                    <article
                      key={idx}
                      className="group rounded-2xl px-4 py-3.5 bg-[var(--bg-subtle)]/75 border border-[var(--border-subtle)] shadow-2xs"
                    >
                      <div className="flex items-center justify-between gap-3 mb-2">
                        <div className="flex items-center gap-2">
                          <span className="w-5 h-5 rounded-md bg-[var(--cta-bg)] text-[var(--cta-fg)] inline-flex items-center justify-center">
                            <User size={11} weight="bold" />
                          </span>
                          <span className="text-xs font-semibold text-[var(--ink-primary)]">你</span>
                          {ts && <span className="text-[11px] font-mono text-[var(--ink-muted)]">{ts}</span>}
                        </div>
                        <button
                          onClick={() => copySingleMessage(idx, m.text)}
                          className="opacity-0 group-hover:opacity-100 inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] hover:bg-[var(--bg-surface)] transition"
                          title="复制本条提问"
                        >
                          {copiedIdx === idx ? <Check size={11} className="text-emerald-500" /> : <Copy size={11} />}
                          <span>{copiedIdx === idx ? '已复制' : '复制'}</span>
                        </button>
                      </div>
                      <div className="pl-7">
                        <MarkdownView
                          content={m.text}
                          onCopyPath={(p) => onMutated(`已复制路径：${p}`)}
                        />
                      </div>
                    </article>
                  );
                }

                return (
                  <article key={idx} className="group space-y-2.5 pb-5 border-b border-[var(--border-subtle)]/55 last:border-b-0">
                    {/* Assistant Header */}
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs">
                        <span
                          className={`w-5 h-5 rounded-md inline-flex items-center justify-center bg-[var(--bg-subtle)] text-[var(--ink-secondary)]`}
                        >
                          <Sparkle size={12} weight="duotone" />
                        </span>
                        <span className="font-semibold text-[var(--ink-primary)]">
                          {conv?.harness_label || 'Assistant'}
                        </span>
                        {m.model && (
                          <span className="px-1.5 py-0.5 rounded-md bg-[var(--bg-subtle)] font-mono text-[10.5px] text-[var(--ink-muted)]">
                            {m.model}
                          </span>
                        )}
                        {ts && <span className="text-[11px] font-mono text-[var(--ink-muted)]">{ts}</span>}
                      </div>
                      <button
                        onClick={() => copySingleMessage(idx, m.text)}
                        className="opacity-0 group-hover:opacity-100 inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)] transition"
                        title="复制本条回复"
                      >
                        {copiedIdx === idx ? <Check size={11} className="text-emerald-500" /> : <Copy size={11} />}
                        <span>{copiedIdx === idx ? '已复制' : '复制'}</span>
                      </button>
                    </div>

                    {/* Antigravity-style Collapsible Thought Block */}
                    {m.thinking && m.thinking.trim() && (
                      <div className="pl-7">
                        <details className="group/thought rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-subtle)]/80 overflow-hidden">
                          <summary className="px-3 py-2 text-[11.5px] font-medium text-[var(--ink-muted)] hover:text-[var(--ink-primary)] cursor-pointer list-none flex items-center gap-1.5 select-none transition">
                            <CaretRight size={11} weight="bold" className="transition-transform group-open/thought:rotate-90" />
                            <Brain size={13} weight="duotone" className="text-emerald-600/80 dark:text-emerald-400/80" />
                            <span>Thought · 思考过程（{m.thinking.trim().length.toLocaleString()} 字）</span>
                          </summary>
                          <div className="px-4 py-3 border-t border-[var(--border-subtle)]/70 bg-[var(--bg-subtle)]/35 max-h-[420px] overflow-y-auto text-[var(--ink-secondary)]">
                            <MarkdownView
                              content={m.thinking.trim()}
                              compact
                              onCopyPath={(p) => onMutated(`已复制路径：${p}`)}
                            />
                          </div>
                        </details>
                      </div>
                    )}

                    {/* Rendered Markdown Response Body */}
                    {m.text && m.text.trim() && (
                      <div className="pl-7">
                        <MarkdownView
                          content={m.text}
                          onCopyPath={(p) => onMutated(`已复制路径：${p}`)}
                        />
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </aside>

      <TakeoverModal
        open={takeoverOpen}
        projectId={conv?.project_id || undefined}
        convUid={conv?.uid || uid || undefined}
        label={conv?.title || '当前对话'}
        currency={currency}
        onClose={() => setTakeoverOpen(false)}
        onOpenConversation={(nextUid) => {
          setTakeoverOpen(false);
          if (onOpenConversation) onOpenConversation(nextUid);
        }}
        onCreated={(msg) => onMutated(msg)}
      />

      {linkTaskOpen && conv && (
        <div className="fixed inset-0 z-[60] bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-2xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-semibold flex items-center gap-1.5">
                <BookmarkSimple size={14} className="text-indigo-500" weight="fill" />
                将对话归入云端任务卡
              </h4>
              <button
                type="button"
                onClick={() => setLinkTaskOpen(false)}
                className="p-1 rounded-md text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
              >
                <X size={14} />
              </button>
            </div>

            <div className="rounded-xl bg-[var(--bg-subtle)] p-2.5 text-[11px] space-y-2">
              <div className="font-medium text-[var(--ink-secondary)]">新建一张功能任务卡并绑定此对话</div>
              <div className="flex items-center gap-2">
                <input
                  value={newCardTitle}
                  onChange={(e) => setNewCardTitle(e.target.value)}
                  placeholder="任务标题"
                  className="flex-1 h-8 px-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-xs outline-none"
                />
                <button
                  type="button"
                  disabled={linkingTask || !newCardTitle.trim()}
                  onClick={async () => {
                    setLinkingTask(true);
                    try {
                      const matchedP = projects.find((p) => p.id === conv.project_id);
                      const projKey = matchedP?.folder_name || conv.project_label || '通用';
                      const created = await hubApi.createTask({
                        project_key: projKey,
                        project_id: conv.project_id || '',
                        title: newCardTitle.trim(),
                        status: 'todo',
                      });
                      await hubApi.linkTaskConversation({
                        id: created.task.id,
                        conv_uid: conv.uid,
                        node_id: nodeId || getActiveNodeId(),
                        title: conv.title,
                        harness: conv.harness,
                      });
                      setLinkTaskOpen(false);
                      onMutated(`已新建任务 #${created.task.id} 并归入此对话`);
                    } catch (err: any) {
                      onMutated(`归入失败: ${err?.message || err}`);
                    } finally {
                      setLinkingTask(false);
                    }
                  }}
                  className="h-8 px-3 rounded-lg btn-primary text-[11px] font-semibold shrink-0 disabled:opacity-50"
                >
                  新建并绑定
                </button>
              </div>
            </div>

            <div className="text-[11px] font-medium text-[var(--ink-muted)]">或直接关联到已有任务卡：</div>
            <div className="max-h-56 overflow-y-auto space-y-1.5">
              {loadingTasks ? (
                <div className="py-6 text-center text-[11px] text-[var(--ink-muted)]">加载任务列表…</div>
              ) : boardTasks.length === 0 ? (
                <div className="py-6 text-center text-[11px] text-[var(--ink-muted)]">暂无任务卡</div>
              ) : (
                boardTasks.map((bt) => {
                  const already = (bt.linked_convs || []).some((lc) => lc.uid === conv.uid);
                  return (
                    <button
                      key={bt.id}
                      type="button"
                      disabled={linkingTask || already}
                      onClick={async () => {
                        setLinkingTask(true);
                        try {
                          await hubApi.linkTaskConversation({
                            id: bt.id,
                            conv_uid: conv.uid,
                            node_id: nodeId || getActiveNodeId(),
                            title: conv.title,
                            harness: conv.harness,
                          });
                          setLinkTaskOpen(false);
                          onMutated(`已将对话关联到任务 #${bt.id}`);
                        } catch (err: any) {
                          onMutated(`关联失败: ${err?.message || err}`);
                        } finally {
                          setLinkingTask(false);
                        }
                      }}
                      className="w-full text-left px-3 py-2 rounded-xl border border-[var(--border-subtle)] hover:bg-[var(--bg-subtle)] flex items-center justify-between gap-2 text-xs disabled:opacity-55"
                    >
                      <span className="truncate">
                        <span className="font-mono text-[10.5px] text-[var(--ink-muted)] mr-1.5">#{bt.id}</span>
                        <span className="text-[10.5px] px-1 py-0.5 rounded bg-[var(--bg-subtle)] mr-1.5">{bt.project_key}</span>
                        {bt.title}
                      </span>
                      <span className="text-[10.5px] text-indigo-500 shrink-0">{already ? '已关联' : '选择'}</span>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
