import { useMemo, useState } from 'react';
import {
  Check,
  Coins,
  Copy,
  FolderOpen,
  Gauge,
  Lightning,
  Sparkle,
} from '@phosphor-icons/react';
import {
  fmtMoney,
  fmtRelTime,
  fmtTokens,
  fmtWindow,
  normalizeHubHarness,
  type ProjectOptimizationReport,
  type TokenOverviewItem,
} from '@/lib/hubApi';
import { HARNESS_META } from '@/lib/format';
import type { HarnessId } from '@shared/types';

export type ProjectTelemetryTab = 'overview' | 'savings';

interface Props {
  projectId: string;
  projectLabel: string;
  projectPath?: string;
  items: TokenOverviewItem[];
  optimization?: ProjectOptimizationReport | null;
  currency: 'CNY' | 'USD';
  initialTab?: ProjectTelemetryTab;
  onSelectConversation: (uid: string) => void;
  onCreateTakeover: (opts: { projectId?: string; convUid?: string; label: string }) => void;
  onNotify?: (msg: string) => void;
}

export function ProjectTelemetryPanel({
  projectId,
  projectLabel,
  projectPath,
  items,
  optimization,
  currency,
  initialTab = 'overview',
  onSelectConversation,
  onCreateTakeover,
  onNotify,
}: Props) {
  const [activeTab, setActiveTab] = useState<ProjectTelemetryTab>(initialTab);
  const [copiedPrompt, setCopiedPrompt] = useState(false);

  const agg = useMemo(() => {
    let costCny = 0;
    let costUsd = 0;
    let cacheSavedCny = 0;
    let cacheSavedUsd = 0;
    let totalTokens = 0;
    let newInputTokens = 0;
    let cacheReadTokens = 0;
    let outputTokens = 0;
    let apiCalls = 0;
    let turns = 0;
    let toolCalls = 0;
    let maxCtxPct = 0;
    let maxPeakCtx = 0;

    const byHarness = new Map<
      HarnessId,
      { harness: HarnessId; costCny: number; costUsd: number; tokens: number; count: number }
    >();

    for (const c of items) {
      costCny += c.cost_cny || 0;
      costUsd += c.cost_usd || 0;
      cacheSavedCny += c.cache_saved_cny || 0;
      cacheSavedUsd += c.cache_saved_usd || 0;
      totalTokens += c.total_tokens || 0;
      newInputTokens += c.new_input_tokens || 0;
      cacheReadTokens += c.cache_read_tokens || 0;
      outputTokens += c.output_tokens || 0;
      apiCalls += c.api_calls || 0;
      turns += c.turns || 0;
      toolCalls += c.tool_calls || 0;
      if ((c.context_used_pct || 0) > maxCtxPct) maxCtxPct = c.context_used_pct || 0;
      if ((c.peak_context || 0) > maxPeakCtx) maxPeakCtx = c.peak_context || 0;

      const h = normalizeHubHarness(c.harness);
      const cur = byHarness.get(h) || { harness: h, costCny: 0, costUsd: 0, tokens: 0, count: 0 };
      cur.costCny += c.cost_cny || 0;
      cur.costUsd += c.cost_usd || 0;
      cur.tokens += c.total_tokens || 0;
      cur.count += 1;
      byHarness.set(h, cur);
    }

    const promptTotal = newInputTokens + cacheReadTokens;
    const cacheHitPct = promptTotal > 0 ? (cacheReadTokens / promptTotal) * 100 : 0;
    const harnessRows = Array.from(byHarness.values()).sort(
      (a, b) => (currency === 'USD' ? b.costUsd - a.costUsd : b.costCny - a.costCny)
    );
    const sortedItems = [...items].sort((a, b) => (b.cost_cny || 0) - (a.cost_cny || 0));

    return {
      costCny,
      costUsd,
      cacheSavedCny,
      cacheSavedUsd,
      totalTokens,
      newInputTokens,
      cacheReadTokens,
      outputTokens,
      apiCalls,
      turns,
      toolCalls,
      maxCtxPct,
      maxPeakCtx,
      cacheHitPct,
      harnessRows,
      sortedItems,
    };
  }, [items, currency]);

  const isRealProject = Boolean(projectId) && projectId !== '__unassigned__';
  const findings = optimization?.recommendations || [];
  const findingsCount = findings.length;

  const scoreToneCls = (score: number) =>
    score >= 80
      ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
      : score >= 55
        ? 'bg-amber-500/12 text-amber-700 dark:text-amber-300'
        : 'bg-rose-500/12 text-rose-600 dark:text-rose-400';

  const handleCopyPrompt = async () => {
    if (!optimization?.quick_prompt) return;
    try {
      await navigator.clipboard.writeText(optimization.quick_prompt);
      setCopiedPrompt(true);
      onNotify?.('已复制项目级省 Token 优化提示词');
      setTimeout(() => setCopiedPrompt(false), 1800);
    } catch {
      onNotify?.('复制失败');
    }
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      {/* Pinned Header */}
      <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 shrink-0 bg-[var(--bg-surface)]">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 min-w-0">
            <FolderOpen size={15} weight="duotone" className="text-sky-600 dark:text-sky-400 shrink-0" />
            <span className="text-xs font-semibold truncate">{projectLabel}</span>
            <span className="px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-sky-500/12 text-sky-700 dark:text-sky-300 shrink-0">
              整项目视图 · {items.length} 条会话
            </span>
            {optimization && !optimization.has_memory && isRealProject && (
              <span className="px-1.5 py-0.5 rounded-md text-[10px] bg-amber-500/12 text-amber-700 dark:text-amber-300 shrink-0 hidden sm:inline">
                缺 MEMORY.md
              </span>
            )}
          </div>
          {projectPath && (
            <div className="text-[10.5px] font-mono text-[var(--ink-muted)] truncate mt-0.5">
              {projectPath}
            </div>
          )}
        </div>

        {isRealProject && (
          <button
            type="button"
            onClick={() => onCreateTakeover({ projectId, label: projectLabel })}
            className="h-7 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-semibold inline-flex items-center gap-1 shadow-2xs transition shrink-0"
            title="浓缩整个项目的历史进度与 MEMORY，一键生成低 Token 接手新对话"
          >
            <Sparkle size={12} weight="fill" />
            <span>整项接手新对话</span>
          </button>
        )}
      </div>

      {/* Pinned 3-Tile Quick Summary Strip */}
      <div className="px-4 py-3 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)]/30 grid grid-cols-3 gap-2 shrink-0">
        <button
          type="button"
          onClick={() => setActiveTab('overview')}
          className={`rounded-xl px-3 py-2 text-left border transition ${
            activeTab === 'overview'
              ? 'bg-[var(--bg-surface)] border-[var(--border-strong)] shadow-2xs'
              : 'bg-[var(--bg-surface)]/65 border-[var(--border-subtle)] hover:border-[var(--border-strong)]'
          }`}
        >
          <div className="text-[10.5px] text-[var(--ink-muted)]">项目累计花费</div>
          <div className="text-sm font-bold font-mono tabular-nums mt-0.5 truncate">
            {fmtMoney(agg.costCny, agg.costUsd, currency)}
          </div>
          <div className="text-[10px] font-mono text-emerald-600 dark:text-emerald-400 truncate">
            缓存省 {fmtMoney(agg.cacheSavedCny, agg.cacheSavedUsd, currency)}
          </div>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab('overview')}
          className={`rounded-xl px-3 py-2 text-left border transition ${
            activeTab === 'overview'
              ? 'bg-[var(--bg-surface)] border-[var(--border-strong)] shadow-2xs'
              : 'bg-[var(--bg-surface)]/65 border-[var(--border-subtle)] hover:border-[var(--border-strong)]'
          }`}
        >
          <div className="text-[10.5px] text-[var(--ink-muted)]">项目总 Token</div>
          <div className="text-sm font-bold font-mono tabular-nums mt-0.5 truncate">
            {fmtTokens(agg.totalTokens)}
          </div>
          <div className="text-[10px] font-mono text-[var(--ink-muted)] truncate">
            缓存 {agg.cacheHitPct.toFixed(1)}% · 峰值 {agg.maxCtxPct.toFixed(0)}%
          </div>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab('savings')}
          className={`rounded-xl px-3 py-2 text-left border transition ${
            activeTab === 'savings'
              ? 'bg-emerald-500/12 border-emerald-500/50 shadow-2xs'
              : optimization && optimization.est_savings_cny > 0
                ? 'bg-emerald-500/[0.06] border-emerald-500/30 hover:border-emerald-500/55'
                : 'bg-[var(--bg-surface)]/65 border-[var(--border-subtle)] hover:border-[var(--border-strong)]'
          }`}
        >
          <div className="text-[10.5px] text-emerald-700 dark:text-emerald-300 font-medium flex items-center gap-1">
            <Lightning size={11} weight="fill" />
            <span>整项省 Token</span>
          </div>
          <div className="text-sm font-bold font-mono tabular-nums mt-0.5 truncate text-emerald-700 dark:text-emerald-300">
            {optimization && optimization.est_savings_cny > 0
              ? fmtMoney(optimization.est_savings_cny, optimization.est_savings_usd, currency)
              : optimization
                ? `${optimization.health_score}分`
                : '—'}
          </div>
          <div className="text-[10px] font-mono text-[var(--ink-muted)] truncate">
            {findingsCount > 0 ? `${findingsCount} 条项目建议` : '点击查看详情'}
          </div>
        </button>
      </div>

      {/* Pinned 2-Tab Switcher Bar */}
      <div className="px-4 py-2 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 shrink-0 bg-[var(--bg-surface)]">
        <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11.5px] gap-0.5">
          <button
            type="button"
            onClick={() => setActiveTab('overview')}
            className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
              activeTab === 'overview'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <Coins size={12} weight="duotone" />
            <span>项目消耗总览</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('savings')}
            className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
              activeTab === 'savings'
                ? 'bg-emerald-600 text-white font-semibold shadow-2xs'
                : 'text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/10'
            }`}
          >
            <Lightning size={12} weight="fill" />
            <span>整项省 Token 建议</span>
            {findingsCount > 0 && (
              <span
                className={`px-1.5 py-0.2 rounded text-[10px] font-mono ${
                  activeTab === 'savings' ? 'bg-white/20 text-white' : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                }`}
              >
                {findingsCount}
              </span>
            )}
          </button>
        </div>

        <span className="text-[10.5px] font-mono text-[var(--ink-muted)] hidden sm:inline">
          {agg.turns} 轮 · {agg.apiCalls} 次调用 · {agg.toolCalls} 次工具
        </span>
      </div>

      {/* Scrollable Tab Body */}
      <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
        {activeTab === 'overview' ? (
          <>
            {/* 2x2 Aggregated Token & Cost Cards */}
            <div className="grid grid-cols-2 gap-2.5">
              <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
                <div className="flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                  <span>新输入 Token</span>
                  <span className="font-mono">{items.length} 话</span>
                </div>
                <div className="text-base font-bold font-mono mt-1 tabular-nums">
                  {fmtTokens(agg.newInputTokens)}
                </div>
                <div className="text-[10.5px] text-[var(--ink-muted)] font-mono mt-0.5">
                  未命中缓存的新增提示
                </div>
              </div>

              <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
                <div className="flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                  <span>缓存读取 Token</span>
                  <span className="px-1.5 py-0.2 rounded text-[10px] font-mono font-semibold bg-emerald-500/12 text-emerald-600 dark:text-emerald-400">
                    {agg.cacheHitPct.toFixed(1)}%
                  </span>
                </div>
                <div className="text-base font-bold font-mono mt-1 tabular-nums">
                  {fmtTokens(agg.cacheReadTokens)}
                </div>
                <div className="text-[10.5px] text-emerald-600 dark:text-emerald-400 font-mono mt-0.5">
                  累计节省 {fmtMoney(agg.cacheSavedCny, agg.cacheSavedUsd, currency)}
                </div>
              </div>

              <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
                <div className="flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                  <span>模型输出 Token</span>
                  <span className="font-mono">{agg.turns} 轮</span>
                </div>
                <div className="text-base font-bold font-mono mt-1 tabular-nums">
                  {fmtTokens(agg.outputTokens)}
                </div>
                <div className="text-[10.5px] text-[var(--ink-muted)] font-mono mt-0.5">
                  含思考与工具调用参数
                </div>
              </div>

              <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
                <div className="flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                  <span>峰值上下文</span>
                  <span className="font-mono">{agg.maxCtxPct.toFixed(1)}%</span>
                </div>
                <div className="text-base font-bold font-mono mt-1 tabular-nums">
                  {fmtTokens(agg.maxPeakCtx)}
                </div>
                <div className="text-[10.5px] text-[var(--ink-muted)] font-mono mt-0.5">
                  {agg.apiCalls} 次 API · {agg.toolCalls} 次工具
                </div>
              </div>
            </div>

            {/* Per-Harness Cost Distribution within This Project */}
            {agg.harnessRows.length > 0 && (
              <div className="rounded-xl p-3.5 border border-[var(--border-subtle)] bg-[var(--bg-surface)] space-y-2.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold flex items-center gap-1.5">
                    <Gauge size={14} weight="duotone" className="text-sky-600 dark:text-sky-400" />
                    <span>本项目各端花费分布</span>
                  </span>
                  <span className="text-[11px] font-mono text-[var(--ink-muted)]">
                    共 {agg.harnessRows.length} 个 Harness
                  </span>
                </div>
                <div className="h-2 w-full rounded-full bg-[var(--bg-subtle)] overflow-hidden flex gap-0.5">
                  {agg.harnessRows.map((hr) => {
                    const total = currency === 'USD' ? agg.costUsd : agg.costCny;
                    const val = currency === 'USD' ? hr.costUsd : hr.costCny;
                    const pct = total > 0 ? (val / total) * 100 : 100 / agg.harnessRows.length;
                    const meta = HARNESS_META[hr.harness];
                    return (
                      <div
                        key={hr.harness}
                        className={`h-full ${meta.dotColor}`}
                        style={{ width: `${Math.max(1, pct)}%` }}
                        title={`${meta.name}: ${fmtMoney(hr.costCny, hr.costUsd, currency)} (${pct.toFixed(1)}%)`}
                      />
                    );
                  })}
                </div>
                <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] font-mono">
                  {agg.harnessRows.map((hr) => {
                    const meta = HARNESS_META[hr.harness];
                    return (
                      <div key={hr.harness} className="flex items-center justify-between gap-2 min-w-0">
                        <span className="inline-flex items-center gap-1.5 text-[var(--ink-secondary)] font-sans truncate">
                          <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} />
                          <span className="truncate">{meta.name}</span>
                          <span className="text-[10px] font-mono text-[var(--ink-muted)]">({hr.count})</span>
                        </span>
                        <span className="font-semibold tabular-nums shrink-0">
                          {fmtMoney(hr.costCny, hr.costUsd, currency)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Per-Conversation Cost Share inside This Project */}
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold">项目内会话消耗明细（点选进入单话诊断）</span>
                <span className="text-[11px] font-mono text-[var(--ink-muted)]">按花费降序</span>
              </div>
              <div className="divide-y divide-[var(--border-subtle)]/60 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-hidden">
                {agg.sortedItems.map((c) => {
                  const meta = HARNESS_META[normalizeHubHarness(c.harness)];
                  const sharePct = agg.costCny > 0 ? (c.cost_cny / agg.costCny) * 100 : 0;
                  return (
                    <button
                      key={c.uid}
                      type="button"
                      onClick={() => onSelectConversation(c.uid)}
                      className="w-full px-3 py-2.5 text-left hover:bg-[var(--bg-subtle)]/55 transition flex items-center justify-between gap-3"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex items-center gap-1.5">
                          <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} />
                          <span className="text-xs font-medium truncate text-[var(--ink-primary)]">{c.title}</span>
                          <span className="text-[10px] font-mono text-[var(--ink-muted)] shrink-0">
                            {fmtRelTime(c.updated_ts)}
                          </span>
                        </div>
                        <div className="flex items-center gap-2 text-[10.5px] font-mono text-[var(--ink-muted)]">
                          <span>{fmtTokens(c.total_tokens)} tok</span>
                          <span>·</span>
                          <span>
                            上下文 {c.context_used_pct.toFixed(1)}% ({fmtTokens(c.current_context)}/{fmtWindow(c.context_window)})
                          </span>
                          <span>·</span>
                          <span className="text-emerald-600 dark:text-emerald-400">缓存 {c.cache_hit_pct.toFixed(0)}%</span>
                        </div>
                      </div>
                      <div className="text-right shrink-0 font-mono">
                        <div className="text-xs font-bold tabular-nums">
                          {fmtMoney(c.cost_cny, c.cost_usd, currency)}
                        </div>
                        <div className="text-[10px] text-[var(--ink-muted)]">占 {sharePct.toFixed(0)}%</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          </>
        ) : (
          /* TAB 2: Whole-Project Token Savings & Takeover Action */
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold">
                <Lightning size={15} weight="duotone" className="text-emerald-600 dark:text-emerald-400" />
                <span>整项目省 Token 优化建议</span>
              </div>
              {optimization && (
                <div className="flex items-center gap-1.5 font-mono text-[11px]">
                  <span className={`px-1.5 py-0.5 rounded-md font-bold ${scoreToneCls(optimization.health_score)}`}>
                    能效 {optimization.health_score}分
                  </span>
                  {optimization.est_savings_cny > 0 && (
                    <span className="px-1.5 py-0.5 rounded-md bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 font-semibold">
                      预计可省 {fmtMoney(optimization.est_savings_cny, optimization.est_savings_usd, currency)} (-{optimization.est_savings_pct}%)
                    </span>
                  )}
                </div>
              )}
            </div>

            {/* Primary Whole-Project Takeover CTA + Copy Prompt */}
            {isRealProject && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => onCreateTakeover({ projectId, label: projectLabel })}
                  className="flex-1 min-w-[210px] h-9 px-3.5 rounded-xl text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs transition inline-flex items-center justify-center gap-1.5"
                >
                  <Sparkle size={14} weight="fill" />
                  <span>一键生成整项目接手新对话</span>
                  {optimization?.takeover_estimate && optimization.takeover_estimate.saved_tokens_10_turns > 0 && (
                    <span className="px-1.5 py-0.5 rounded-md bg-white/18 text-[10.5px] font-mono">
                      续10轮省 {fmtTokens(optimization.takeover_estimate.saved_tokens_10_turns)} ·{' '}
                      {fmtMoney(
                        optimization.takeover_estimate.saved_cny_10_turns,
                        optimization.takeover_estimate.saved_usd_10_turns,
                        currency
                      )}
                    </span>
                  )}
                </button>

                {optimization?.quick_prompt && (
                  <button
                    type="button"
                    onClick={handleCopyPrompt}
                    className="btn-secondary h-9 px-3 rounded-xl text-xs inline-flex items-center justify-center gap-1.5 shrink-0"
                  >
                    {copiedPrompt ? <Check size={13} className="text-emerald-500" /> : <Copy size={13} />}
                    <span>{copiedPrompt ? '已复制提示词' : '复制项目省 Token 提示词'}</span>
                  </button>
                )}
              </div>
            )}

            {findings.length > 0 ? (
              <div className="space-y-2">
                {findings.map((f, idx) => (
                  <div
                    key={`${f.code}-${idx}`}
                    className="rounded-xl p-3 bg-[var(--bg-canvas)]/60 border border-[var(--border-subtle)] space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-[var(--ink-primary)]">{f.title}</span>
                      {f.est_savings_cny > 0 && (
                        <span className="text-[11px] font-mono font-semibold text-emerald-600 dark:text-emerald-400 shrink-0">
                          可省 ~{fmtMoney(f.est_savings_cny, f.est_savings_cny / 7.25, currency)}
                        </span>
                      )}
                    </div>
                    <p className="text-[11.5px] text-[var(--ink-secondary)] leading-relaxed">{f.detail}</p>
                    <p className="text-[11.5px] text-[var(--ink-primary)] bg-[var(--bg-subtle)]/70 rounded-lg px-2.5 py-1.5 leading-relaxed">
                      <span className="font-semibold text-emerald-700 dark:text-emerald-400">优化方案：</span>
                      {f.action}
                    </p>
                  </div>
                ))}
              </div>
            ) : (
              <div className="py-10 text-center space-y-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40">
                <div className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                  {optimization ? '当前项目整体能效良好' : '该项目暂无额外高耗诊断项'}
                </div>
                <p className="text-[11.5px] text-[var(--ink-muted)] max-w-sm mx-auto">
                  你仍可通过上方「一键生成整项目接手新对话」快速浓缩整个项目的上下文并开新对话继续开发。
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
