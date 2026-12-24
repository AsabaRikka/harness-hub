import { useEffect, useState } from 'react';
import {
  ArrowRight,
  ChatCircleText,
  Check,
  CircleNotch,
  Copy,
  Lightning,
  Sparkle,
  WarningCircle,
  X,
} from '@phosphor-icons/react';
import { fmtMoney, fmtTokens, hubApi, type TakeoverResponse } from '@/lib/hubApi';

interface Props {
  open: boolean;
  projectId?: string;
  convUid?: string;
  label?: string;
  currency: 'CNY' | 'USD';
  onClose: () => void;
  onOpenConversation: (uid: string) => void;
  onCreated: (msg: string) => void;
}

const HARNESS_OPTIONS = [
  { id: 'antigravity', label: 'Antigravity', defaultOn: true },
  { id: 'deepseek', label: 'DeepSeek', defaultOn: true },
  { id: 'codex', label: 'Codex', defaultOn: true },
  { id: 't3code', label: 'T3 Code', defaultOn: false },
];

export function TakeoverModal({
  open,
  projectId,
  convUid,
  label,
  currency,
  onClose,
  onOpenConversation,
  onCreated,
}: Props) {
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState<TakeoverResponse | null>(null);
  const [result, setResult] = useState<TakeoverResponse | null>(null);
  const [title, setTitle] = useState('');
  const [promptText, setPromptText] = useState('');
  const [writeFiles, setWriteFiles] = useState(true);
  const [targets, setTargets] = useState<string[]>(['antigravity', 'deepseek', 'codex']);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError('');
    setResult(null);
    hubApi
      .createTakeoverConversation({
        project_id: projectId || '',
        conv_uid: convUid || '',
        preview_only: true,
      })
      .then((res) => {
        setPreview(res);
        setTitle(res.title || '');
        setPromptText(res.prompt_markdown || '');
        const lockedCodex = Boolean(res.client_locks?.codex);
        setTargets(lockedCodex ? ['antigravity', 'deepseek'] : ['antigravity', 'deepseek', 'codex']);
      })
      .catch((e: any) => setError(e?.message || '预估接手上下文失败'))
      .finally(() => setLoading(false));
  }, [open, projectId, convUid]);

  if (!open) return null;

  const activeData = result || preview;
  const est = activeData?.estimate;

  const toggleTarget = (id: string) => {
    setTargets((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleCreate = async () => {
    if (targets.length === 0) {
      setError('请至少选择一个目标 Harness 客户端');
      return;
    }
    setCreating(true);
    setError('');
    try {
      const res = await hubApi.createTakeoverConversation({
        project_id: projectId || preview?.project_id || '',
        conv_uid: convUid || '',
        targets,
        write_files: writeFiles,
        preview_only: false,
        custom_prompt: promptText,
        custom_title: title,
      });
      setResult(res);
      const cnt = (res.created || []).length;
      onCreated(
        `已为「${res.project_label}」生成省 Token 接手新对话（写入 ${cnt} 个端，续 10 轮预计省 ${fmtTokens(res.estimate.saved_tokens_10_turns)} tok）`
      );
    } catch (e: any) {
      setError(e?.message || '生成接手新对话失败');
    } finally {
      setCreating(false);
    }
  };

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(promptText);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {}
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/45 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative w-full max-w-3xl surface-card rounded-2xl overflow-hidden shadow-2xl border border-[var(--border-strong)] flex flex-col max-h-[88vh]">
        {/* Header */}
        <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 min-w-0">
            <span className="w-7 h-7 rounded-xl bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 inline-flex items-center justify-center shrink-0">
              <Lightning size={16} weight="fill" />
            </span>
            <div className="min-w-0">
              <h3 className="text-sm font-semibold truncate">
                一键生成省 Token 接手新对话{label ? ` · ${label}` : ''}
              </h3>
              <p className="text-[11px] text-[var(--ink-muted)] truncate">
                将膨胀的历史上下文浓缩为精简接手包，并直接在多端创建干净的新会话继续开发
              </p>
            </div>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-[var(--bg-subtle)] text-[var(--ink-muted)]">
            <X size={16} />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 space-y-4 overflow-y-auto flex-1">
          {loading ? (
            <div className="py-12 text-center text-xs text-[var(--ink-muted)] flex flex-col items-center gap-2">
              <CircleNotch size={22} className="animate-spin text-emerald-600" />
              <span>正在提炼项目最新进展、Git 提交、关键文件与上下文瘦身收益…</span>
            </div>
          ) : error && !activeData ? (
            <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/25 text-xs text-rose-600 dark:text-rose-400">
              {error}
            </div>
          ) : activeData && est ? (
            <>
              {/* Quantified Savings Hero Card */}
              <div className="rounded-2xl p-4 bg-emerald-500/[0.06] border border-emerald-500/25 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                    <Sparkle size={15} weight="duotone" />
                    <span>上下文瘦身与后续省 Token 预估</span>
                  </div>
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-mono font-bold bg-emerald-600 text-white">
                    上下文立减 -{est.context_reduction_pct}%
                  </span>
                </div>

                {/* Before -> After Visual */}
                <div className="flex flex-wrap items-center gap-3 text-xs font-mono">
                  <div className="px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                    <span className="text-[var(--ink-muted)]">原膨胀上下文：</span>
                    <span className="font-bold text-rose-600 dark:text-rose-400">{fmtTokens(est.old_context_tokens)} tok</span>
                  </div>
                  <ArrowRight size={15} className="text-emerald-600 shrink-0" />
                  <div className="px-3 py-1.5 rounded-xl bg-[var(--bg-surface)] border border-emerald-500/35">
                    <span className="text-[var(--ink-muted)]">新接手上下文：</span>
                    <span className="font-bold text-emerald-600 dark:text-emerald-400">{fmtTokens(est.new_context_tokens)} tok</span>
                  </div>
                  <span className="text-[11px] text-[var(--ink-muted)]">
                    单次调用直降 {fmtTokens(est.saved_tokens_per_call)} tok
                  </span>
                </div>

                {/* 10-turn / 20-turn Savings Grid */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div className="rounded-xl p-3 bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                    <div className="text-[11px] text-[var(--ink-muted)]">继续开发 10 轮对话预计节省</div>
                    <div className="flex items-baseline justify-between mt-1 font-mono">
                      <span className="text-lg font-bold text-emerald-600 dark:text-emerald-400">
                        {fmtTokens(est.saved_tokens_10_turns)} tok
                      </span>
                      <span className="text-sm font-bold text-emerald-700 dark:text-emerald-300">
                        约省 {fmtMoney(est.saved_cny_10_turns, est.saved_usd_10_turns, currency)}
                      </span>
                    </div>
                  </div>
                  <div className="rounded-xl p-3 bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
                    <div className="text-[11px] text-[var(--ink-muted)]">继续开发 20 轮对话预计节省</div>
                    <div className="flex items-baseline justify-between mt-1 font-mono">
                      <span className="text-lg font-bold text-emerald-600 dark:text-emerald-400">
                        {fmtTokens(est.saved_tokens_20_turns)} tok
                      </span>
                      <span className="text-sm font-bold text-emerald-700 dark:text-emerald-300">
                        约省 {fmtMoney(est.saved_cny_20_turns, est.saved_usd_20_turns, currency)}
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Result Banner (after creation) */}
              {result && (
                <div className="rounded-2xl p-4 bg-[var(--bg-subtle)]/70 border border-emerald-500/35 space-y-2.5">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                    <Check size={15} weight="bold" />
                    <span>接手新对话已原生生成完成！</span>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {(result.created || []).map((c) => (
                      <button
                        key={c.harness + c.native_id}
                        onClick={() => {
                          if (c.uid) {
                            onClose();
                            onOpenConversation(c.uid);
                          }
                        }}
                        className="px-2.5 py-1.5 rounded-xl bg-emerald-600 text-white text-xs font-medium inline-flex items-center gap-1.5 hover:bg-emerald-700 transition"
                      >
                        <ChatCircleText size={13} />
                        <span>已写入 {c.harness_label} · 点击打开</span>
                      </button>
                    ))}
                  </div>
                  {result.handoff_path && (
                    <div className="text-[11px] font-mono text-[var(--ink-muted)]">
                      已同步落盘：`{result.handoff_path}`{result.memory_path ? ` · ${result.memory_path}` : ''}
                    </div>
                  )}
                  {(result.skipped || []).length > 0 && (
                    <div className="space-y-1 pt-1">
                      {result.skipped!.map((s, i) => (
                        <div key={i} className="text-[11px] text-amber-700 dark:text-amber-300 flex items-center gap-1">
                          <WarningCircle size={12} />
                          <span>
                            {s.harness_label}：{s.reason}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* Title + Target Harnesses */}
              {!result && (
                <div className="space-y-3">
                  <div>
                    <label className="text-[11px] font-semibold text-[var(--ink-muted)] block mb-1">新对话标题</label>
                    <input
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      className="w-full h-9 px-3 rounded-xl text-xs bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none focus:border-[var(--accent)]"
                    />
                  </div>

                  <div>
                    <label className="text-[11px] font-semibold text-[var(--ink-muted)] block mb-1.5">
                      同时写入以下 Harness（零额度消耗，直接出现在对应项目侧边栏）
                    </label>
                    <div className="flex flex-wrap gap-2">
                      {HARNESS_OPTIONS.map((opt) => {
                        const checked = targets.includes(opt.id);
                        const locked = opt.id === 'codex' && preview?.client_locks?.codex;
                        return (
                          <button
                            key={opt.id}
                            type="button"
                            onClick={() => toggleTarget(opt.id)}
                            className={`px-3 py-1.5 rounded-xl text-xs font-medium border transition inline-flex items-center gap-1.5 ${
                              checked
                                ? 'bg-[var(--cta-bg)] text-[var(--cta-fg)] border-transparent'
                                : 'bg-[var(--bg-surface)] text-[var(--ink-secondary)] border-[var(--border-strong)]'
                            }`}
                          >
                            {checked && <Check size={12} weight="bold" />}
                            <span>{opt.label}</span>
                            {locked && <span className="text-[10px] opacity-75">(运行中)</span>}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <label className="inline-flex items-center gap-2 text-xs text-[var(--ink-secondary)] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={writeFiles}
                      onChange={(e) => setWriteFiles(e.target.checked)}
                      className="rounded"
                    />
                    <span>同步更新项目内 `.harness/HANDOFF.md`（若缺少 `.harness/MEMORY.md` 则自动初始化）</span>
                  </label>
                </div>
              )}

              {/* Distilled Takeover Prompt Editor / Preview */}
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-[11px] font-semibold text-[var(--ink-muted)]">
                    浓缩接手简报正文（约 {fmtTokens(est.new_context_tokens)} tokens，可按需微调）
                  </label>
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="btn-secondary h-6 px-2 rounded-lg text-[11px] inline-flex items-center gap-1"
                  >
                    {copied ? <Check size={11} /> : <Copy size={11} />}
                    {copied ? '已复制' : '复制正文'}
                  </button>
                </div>
                <textarea
                  value={promptText}
                  onChange={(e) => setPromptText(e.target.value)}
                  readOnly={Boolean(result)}
                  rows={10}
                  className="w-full p-3 rounded-xl text-xs font-mono leading-relaxed bg-[var(--bg-canvas)] border border-[var(--border-subtle)] outline-none focus:border-[var(--accent)]"
                />
              </div>

              {error && (
                <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/25 text-xs text-rose-600 dark:text-rose-400">
                  {error}
                </div>
              )}
            </>
          ) : null}
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t border-[var(--border-subtle)] flex items-center justify-between gap-2 bg-[var(--bg-canvas)]/50">
          <span className="text-[11px] text-[var(--ink-muted)]">
            {activeData?.project_path ? `工作区：${activeData.project_path}` : '支持一键复制或直接原生写入多端'}
          </span>
          <div className="flex items-center gap-2">
            <button onClick={onClose} className="btn-secondary h-8 px-3.5 rounded-xl text-xs">
              {result ? '完成关闭' : '取消'}
            </button>
            {!result && (
              <button
                disabled={loading || creating || !preview}
                onClick={handleCreate}
                className="h-8 px-4 rounded-xl text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white inline-flex items-center gap-1.5 transition disabled:opacity-50"
              >
                {creating ? <CircleNotch size={13} className="animate-spin" /> : <Lightning size={13} weight="fill" />}
                {creating ? '正在生成新对话…' : '立即生成接手新对话'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
