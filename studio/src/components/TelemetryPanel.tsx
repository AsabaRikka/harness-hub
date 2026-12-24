import { useEffect, useState } from 'react';
import { Check, Coins, Copy, Gauge, Gear, Lightning, Sparkle, TrendUp } from '@phosphor-icons/react';
import { fmtMoney, fmtTokens, fmtWindow, type ConversationOptimization, type ConversationTelemetry } from '@/lib/hubApi';

export type TelemetryTab = 'context' | 'cost' | 'savings';

interface Props {
  telemetry: ConversationTelemetry;
  optimization?: ConversationOptimization | null;
  currency: 'CNY' | 'USD';
  layout?: 'stacked' | 'tabbed';
  initialTab?: TelemetryTab;
  onOpenPricing?: () => void;
  onCreateTakeover?: () => void;
}

function ContextGrowthChart({ telemetry }: { telemetry: ConversationTelemetry }) {
  const pts = telemetry.trajectory || [];
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  if (pts.length === 0) {
    return (
      <div className="text-xs text-[var(--ink-muted)] py-6 text-center">
        暂无逐调用上下文增长轨迹数据
      </div>
    );
  }

  const W = 520;
  const H = 112;
  const padX = 12;
  const padY = 14;
  const maxY = Math.max(...pts.map((p) => p.context), 1);

  const coords = pts.map((p, idx) => {
    const x = pts.length === 1 ? W / 2 : padX + (idx / (pts.length - 1)) * (W - padX * 2);
    const y = H - padY - (p.context / maxY) * (H - padY * 2);
    return { x, y, ...p };
  });

  const lineD = coords.map((c, i) => `${i === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(' ');
  const areaD = `${lineD} L ${coords[coords.length - 1].x.toFixed(1)} ${H - 2} L ${coords[0].x.toFixed(1)} ${H - 2} Z`;
  const hovered = hoverIdx !== null ? coords[hoverIdx] : null;

  return (
    <div className="space-y-2">
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-[112px] overflow-visible">
          <defs>
            <linearGradient id="ctxAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.22" />
              <stop offset="100%" stopColor="#3b82f6" stopOpacity="0.01" />
            </linearGradient>
          </defs>
          <path d={areaD} fill="url(#ctxAreaGrad)" />
          <path d={lineD} fill="none" stroke="#3b82f6" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
          {coords.map((c, idx) => (
            <circle
              key={idx}
              cx={c.x}
              cy={c.y}
              r={hoverIdx === idx ? 4.5 : pts.length > 45 ? 2 : 3}
              fill="#3b82f6"
              stroke="var(--bg-surface)"
              strokeWidth="1.2"
              className="cursor-pointer transition-all"
              onMouseEnter={() => setHoverIdx(idx)}
              onMouseLeave={() => setHoverIdx(null)}
            />
          ))}
        </svg>
        {hovered && (
          <div className="absolute top-1 right-1 px-2.5 py-1 rounded-lg bg-[var(--cta-bg)] text-[var(--cta-fg)] text-[11px] font-mono shadow-md pointer-events-none">
            第 {hovered.step} 步 · 上下文 {fmtTokens(hovered.context)} · 新输入 {fmtTokens(hovered.new_input)} · 输出 {fmtTokens(hovered.output)}
          </div>
        )}
      </div>

      <div className="flex items-center justify-between text-[11.5px] font-mono text-[var(--ink-muted)] pt-1 border-t border-[var(--border-subtle)]">
        <span>起始 {fmtTokens(telemetry.start_context)}</span>
        <span>峰值 {fmtTokens(telemetry.peak_context)}</span>
        <span>当前 {fmtTokens(telemetry.current_context)}</span>
      </div>
    </div>
  );
}

export function TelemetryPanel({
  telemetry,
  optimization,
  currency,
  layout = 'stacked',
  initialTab,
  onOpenPricing,
  onCreateTakeover,
}: Props) {
  const [copiedPrompt, setCopiedPrompt] = useState(false);
  const [activeTab, setActiveTab] = useState<TelemetryTab>(initialTab || 'context');
  const nonReserve = telemetry.context_breakdown.filter((b) => !b.is_reserve && b.tokens > 0);
  const reserve = telemetry.context_breakdown.find((b) => b.is_reserve);
  const findingsCount = optimization?.findings.length ?? 0;

  useEffect(() => {
    if (initialTab) setActiveTab(initialTab);
  }, [initialTab]);

  const scoreToneCls = (score: number) =>
    score >= 80
      ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
      : score >= 55
        ? 'bg-amber-500/12 text-amber-700 dark:text-amber-300'
        : 'bg-rose-500/12 text-rose-600 dark:text-rose-400';

  const contextSection = (compact = false) => (
    <div className={compact ? 'space-y-3' : 'surface-card rounded-2xl p-4 space-y-3'}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-xs font-semibold">
          <Gauge size={15} weight="duotone" className="text-sky-600 dark:text-sky-400" />
          <span>上下文组成</span>
        </div>
        <span className="text-[11px] font-mono text-[var(--ink-muted)]">
          已用 {telemetry.context_used_pct}% · 剩余 {fmtTokens(telemetry.context_remaining)}
        </span>
      </div>

      {/* Multi-segment stacked context bar */}
      <div className="w-full h-2.5 rounded-full bg-[var(--bg-subtle)] overflow-hidden flex">
        {nonReserve.map((seg) => (
          <div
            key={seg.key}
            style={{
              width: `${Math.max(0.4, (seg.tokens / Math.max(1, telemetry.context_window)) * 100)}%`,
              backgroundColor: seg.color,
            }}
            title={`${seg.label}: ${fmtTokens(seg.tokens)} (${seg.pct}%)`}
          />
        ))}
      </div>

      {/* Itemized context breakdown rows (2-col compact in tabbed mode, 1-col in stacked mode) */}
      <div className={compact ? 'grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1.5 pt-0.5' : 'space-y-1.5 pt-1'}>
        {telemetry.context_breakdown.map((item) => (
          <div key={item.key} className="flex items-center justify-between text-xs gap-2 min-w-0">
            <div className="flex items-center gap-1.5 min-w-0">
              <span
                className="w-2 h-2 rounded-full shrink-0"
                style={{
                  backgroundColor: item.is_reserve ? 'transparent' : item.color,
                  border: item.is_reserve ? `1.5px solid ${item.color}` : 'none',
                }}
              />
              <span className={`truncate ${item.is_reserve ? 'text-[var(--ink-muted)]' : 'text-[var(--ink-secondary)]'}`}>
                {item.label}
              </span>
            </div>
            <div className="flex items-center gap-2 font-mono tabular-nums shrink-0 text-[11px]">
              <span className="text-[var(--ink-primary)] font-medium">{fmtTokens(item.tokens)}</span>
              <span className="text-[var(--ink-muted)] w-10 text-right">{item.pct.toFixed(1)}%</span>
            </div>
          </div>
        ))}
      </div>

      {reserve && telemetry.meta_counts && (
        <div className="pt-2 border-t border-[var(--border-subtle)] flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
          <span>规则 {telemetry.meta_counts.rules}</span>
          <span className="font-mono truncate max-w-[200px]">{telemetry.model}</span>
        </div>
      )}
    </div>
  );

  const trajectorySection = (compact = false) => (
    <div className={compact ? 'pt-3 border-t border-[var(--border-subtle)] space-y-2' : 'surface-card rounded-2xl p-4 space-y-2.5'}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-xs font-semibold">
          <TrendUp size={15} weight="duotone" className="text-sky-600 dark:text-sky-400" />
          <span>上下文增长轨迹</span>
        </div>
        <span className="text-[11px] font-mono text-[var(--ink-muted)]">
          {telemetry.tool_calls} 次工具调用 · {telemetry.api_calls} 次 API
        </span>
      </div>
      <ContextGrowthChart telemetry={telemetry} />
    </div>
  );

  const costSection = (compact = false) => (
    <div className={compact ? 'space-y-3' : 'surface-card rounded-2xl p-4 space-y-3'}>
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold">本会话费用与消耗明细</span>
        <div className="flex items-center gap-2 text-xs text-[var(--ink-muted)]">
          <span className="font-mono tabular-nums">{telemetry.api_calls} 次调用</span>
          {onOpenPricing && (
            <button
              type="button"
              onClick={onOpenPricing}
              className="inline-flex items-center gap-1 text-[var(--accent)] hover:underline font-medium"
            >
              <Gear size={13} /> 单价
            </button>
          )}
        </div>
      </div>

      {/* Hero Cost Box */}
      <div className="rounded-xl p-3.5 bg-gradient-to-r from-[var(--bg-subtle)] to-blue-500/[0.06] border border-[var(--border-subtle)] space-y-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[11.5px] text-[var(--ink-muted)] min-w-0">
            <span className="whitespace-nowrap shrink-0">估算花费</span>
            <span className="px-1.5 py-0.5 rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[10.5px] truncate">
              {telemetry.pricing_label}
            </span>
          </div>
          {telemetry.cache_saved_cny > 0 && (
            <div className="px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold bg-emerald-500/12 text-emerald-600 dark:text-emerald-400 whitespace-nowrap shrink-0">
              缓存省 {fmtMoney(telemetry.cache_saved_cny, telemetry.cache_saved_usd, currency)}
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="text-2xl font-bold font-mono tracking-tight tabular-nums">
            {fmtMoney(telemetry.cost_cny, telemetry.cost_usd, currency)}
          </div>
          <div className="text-[11px] font-mono text-[var(--ink-muted)] tabular-nums whitespace-nowrap">
            均步 {fmtMoney(telemetry.avg_step_cost_cny, telemetry.avg_step_cost_usd, currency)} · 续1轮≈
            {fmtMoney(telemetry.est_next_turn_cny, telemetry.est_next_turn_usd, currency)}
          </div>
        </div>
      </div>

      {/* 2x2 Breakdown Cards */}
      <div className="grid grid-cols-2 gap-2.5">
        <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
          <div className="flex items-center justify-between text-[11.5px] text-[var(--ink-muted)]">
            <span>新输入</span>
            <span className="font-mono tabular-nums">{fmtTokens(telemetry.new_input_tokens)}</span>
          </div>
          <div className="text-base font-bold font-mono mt-1 tabular-nums">
            {fmtMoney(telemetry.new_input_cost_cny, telemetry.new_input_cost_usd, currency)}
          </div>
          <div className="text-[11px] text-[var(--ink-muted)] font-mono mt-0.5">
            总提示 {fmtTokens(telemetry.total_prompt_tokens)} tok
          </div>
        </div>

        <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
          <div className="flex items-center justify-between text-[11.5px] text-[var(--ink-muted)]">
            <span>缓存读取</span>
            <span className="px-1.5 py-0.5 rounded text-[10.5px] font-mono font-semibold bg-emerald-500/12 text-emerald-600 dark:text-emerald-400">
              {telemetry.cache_hit_pct.toFixed(1)}%
            </span>
          </div>
          <div className="text-base font-bold font-mono mt-1 tabular-nums">
            {fmtMoney(telemetry.cache_read_cost_cny, telemetry.cache_read_cost_usd, currency)}
          </div>
          <div className="text-[11px] text-[var(--ink-muted)] font-mono mt-0.5">
            {fmtTokens(telemetry.cache_read_tokens)} tok
          </div>
        </div>

        <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
          <div className="flex items-center justify-between text-[11.5px] text-[var(--ink-muted)]">
            <span>模型输出</span>
            <span className="font-mono tabular-nums">{fmtTokens(telemetry.output_tokens)}</span>
          </div>
          <div className="text-base font-bold font-mono mt-1 tabular-nums">
            {fmtMoney(telemetry.output_cost_cny, telemetry.output_cost_usd, currency)}
          </div>
          <div className="text-[11px] text-[var(--ink-muted)] mt-0.5">
            {telemetry.reasoning_tokens > 0
              ? `含思考 ${fmtTokens(telemetry.reasoning_tokens)}`
              : '含思考 + 工具调用'}
          </div>
        </div>

        <div className="rounded-xl p-3 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50">
          <div className="flex items-center justify-between text-[11.5px] text-[var(--ink-muted)]">
            <span>总 Token</span>
            <span className="font-mono tabular-nums">{telemetry.turns} 轮</span>
          </div>
          <div className="text-base font-bold font-mono mt-1 tabular-nums">
            {fmtTokens(telemetry.total_tokens)}
          </div>
          <div className="text-[11px] text-[var(--ink-muted)] font-mono mt-0.5">
            峰值上下文 {fmtTokens(telemetry.peak_context)}
          </div>
        </div>
      </div>
    </div>
  );

  const savingsSection = (compact = false) => {
    if (!optimization || (optimization.findings.length === 0 && !(onCreateTakeover && optimization.takeover_estimate))) {
      return compact ? (
        <div className="py-12 text-center space-y-2">
          <div className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">当前会话能效良好</div>
          <p className="text-[11.5px] text-[var(--ink-muted)] max-w-sm mx-auto">
            暂未检测到明显上下文膨胀或高单价浪费问题，缓存与轮次控制表现健康。
          </p>
          {onCreateTakeover && (
            <button
              type="button"
              onClick={onCreateTakeover}
              className="btn-secondary h-8 px-3.5 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 mt-1"
            >
              <Sparkle size={13} weight="duotone" />
              <span>生成精简接手新对话</span>
            </button>
          )}
        </div>
      ) : null;
    }

    return (
      <div className={compact ? 'space-y-3' : 'surface-card rounded-2xl p-4 space-y-3 border-emerald-500/20'}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold">
            <Lightning size={15} weight="duotone" className="text-emerald-600 dark:text-emerald-400" />
            <span>本会话省 Token 优化建议</span>
          </div>
          <div className="flex items-center gap-1.5 font-mono text-[11px]">
            <span className={`px-1.5 py-0.5 rounded-md font-bold ${scoreToneCls(optimization.health_score)}`}>
              能效 {optimization.health_score}分
            </span>
            {optimization.est_savings_cny > 0 && (
              <span className="px-1.5 py-0.5 rounded-md bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 font-semibold">
                可省 {fmtMoney(optimization.est_savings_cny, optimization.est_savings_usd, currency)}
              </span>
            )}
          </div>
        </div>

        {/* One-Click Action Bar at Top in Tabbed Mode for Immediate Actionability */}
        {(onCreateTakeover || optimization.quick_prompt) && (
          <div className="flex flex-wrap items-center gap-2">
            {onCreateTakeover && (
              <button
                type="button"
                onClick={onCreateTakeover}
                className="flex-1 min-w-[200px] h-9 px-3.5 rounded-xl text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs transition inline-flex items-center justify-center gap-1.5"
              >
                <Sparkle size={14} weight="fill" />
                <span>一键生成接手新对话</span>
                {optimization.takeover_estimate && optimization.takeover_estimate.saved_tokens_10_turns > 0 && (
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
            )}

            {optimization.quick_prompt && (
              <button
                type="button"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(optimization.quick_prompt);
                    setCopiedPrompt(true);
                    setTimeout(() => setCopiedPrompt(false), 1800);
                  } catch {}
                }}
                className="btn-secondary h-9 px-3 rounded-xl text-xs inline-flex items-center justify-center gap-1.5 shrink-0"
                title="一键复制「压缩上下文 & 沉淀 MEMORY」提示词"
              >
                {copiedPrompt ? <Check size={13} className="text-emerald-500" /> : <Copy size={13} />}
                <span>{copiedPrompt ? '已复制提示词' : '复制省 Token 提示词'}</span>
              </button>
            )}
          </div>
        )}

        {optimization.findings.length > 0 && (
          <div className="space-y-2">
            {optimization.findings.map((f) => (
              <div key={f.code} className="rounded-xl p-3 bg-[var(--bg-canvas)]/60 border border-[var(--border-subtle)] space-y-1.5">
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
                  <span className="font-semibold text-emerald-700 dark:text-emerald-400">建议做法：</span>
                  {f.action}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  };

  if (layout === 'tabbed') {
    return (
      <div className="flex-1 min-h-0 flex flex-col">
        {/* Pinned 3-Tile Quick Summary Strip */}
        <div className="px-4 py-3 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)]/30 grid grid-cols-3 gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setActiveTab('cost')}
            className={`rounded-xl px-3 py-2 text-left border transition ${
              activeTab === 'cost'
                ? 'bg-[var(--bg-surface)] border-[var(--border-strong)] shadow-2xs'
                : 'bg-[var(--bg-surface)]/65 border-[var(--border-subtle)] hover:border-[var(--border-strong)]'
            }`}
          >
            <div className="text-[10.5px] text-[var(--ink-muted)]">本话花费</div>
            <div className="text-sm font-bold font-mono tabular-nums mt-0.5 truncate">
              {fmtMoney(telemetry.cost_cny, telemetry.cost_usd, currency)}
            </div>
            <div className="text-[10px] font-mono text-emerald-600 dark:text-emerald-400 truncate">
              缓存 {telemetry.cache_hit_pct.toFixed(0)}%
            </div>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('context')}
            className={`rounded-xl px-3 py-2 text-left border transition ${
              activeTab === 'context'
                ? 'bg-[var(--bg-surface)] border-[var(--border-strong)] shadow-2xs'
                : 'bg-[var(--bg-surface)]/65 border-[var(--border-subtle)] hover:border-[var(--border-strong)]'
            }`}
          >
            <div className="text-[10.5px] text-[var(--ink-muted)]">当前上下文</div>
            <div className="text-sm font-bold font-mono tabular-nums mt-0.5 truncate">
              {telemetry.context_used_pct}%
            </div>
            <div className="text-[10px] font-mono text-[var(--ink-muted)] truncate">
              {fmtTokens(telemetry.current_context)} / {fmtWindow(telemetry.context_window)}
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
              <span>省 Token 建议</span>
            </div>
            <div className="text-sm font-bold font-mono tabular-nums mt-0.5 truncate text-emerald-700 dark:text-emerald-300">
              {optimization && optimization.est_savings_cny > 0
                ? fmtMoney(optimization.est_savings_cny, optimization.est_savings_usd, currency)
                : optimization
                  ? `${optimization.health_score}分`
                  : '—'}
            </div>
            <div className="text-[10px] font-mono text-[var(--ink-muted)] truncate">
              {findingsCount > 0 ? `${findingsCount} 条可落地建议` : '能效良好'}
            </div>
          </button>
        </div>

        {/* Pinned 3-Tab Switcher Bar */}
        <div className="px-4 py-2 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 shrink-0 bg-[var(--bg-surface)]">
          <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11.5px] gap-0.5">
            <button
              type="button"
              onClick={() => setActiveTab('context')}
              className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
                activeTab === 'context'
                  ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                  : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
              }`}
            >
              <Gauge size={12} weight="duotone" />
              <span>上下文 & 轨迹</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('cost')}
              className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
                activeTab === 'cost'
                  ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                  : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
              }`}
            >
              <Coins size={12} weight="duotone" />
              <span>费用明细</span>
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
              <span>省 Token 建议</span>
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
          <span className="text-[10.5px] font-mono text-[var(--ink-muted)] hidden sm:inline truncate">
            {telemetry.turns} 轮 · {telemetry.api_calls} 次调用
          </span>
        </div>

        {/* Independently Scrollable Body (Never pushes left list into empty void!) */}
        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3.5">
          {activeTab === 'context' && (
            <>
              {contextSection(true)}
              {trajectorySection(true)}
            </>
          )}
          {activeTab === 'cost' && costSection(true)}
          {activeTab === 'savings' && savingsSection(true)}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3.5">
      {contextSection(false)}
      {costSection(false)}
      {trajectorySection(false)}
      {savingsSection(false)}
    </div>
  );
}
