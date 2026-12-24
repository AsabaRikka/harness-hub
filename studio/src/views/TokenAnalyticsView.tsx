import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  ArrowsClockwise,
  CaretDown,
  CaretRight,
  ChatCircleText,
  CurrencyCny,
  CurrencyDollar,
  FolderOpen,
  FolderSimple,
  Gear,
  Lightning,
  ListBullets,
  TreeStructure,
  X,
} from '@phosphor-icons/react';
import {
  fmtMoney,
  fmtRelTime,
  fmtTokens,
  fmtWindow,
  hubApi,
  normalizeHubHarness,
  type ConversationOptimization,
  type ConversationTelemetry,
  type HubConversation,
  type HubIndex,
  type HubProject,
  type PricingConfig,
  type TokenOverview,
  type TokenOverviewItem,
  type TokenSavingsReport,
} from '@/lib/hubApi';
import { HARNESS_META } from '@/lib/format';
import { TelemetryPanel, type TelemetryTab } from '@/components/TelemetryPanel';
import { ProjectTelemetryPanel, type ProjectTelemetryTab } from '@/components/ProjectTelemetryPanel';
import { TokenSavingsAdvisor } from '@/components/TokenSavingsAdvisor';
import { TakeoverModal } from '@/components/TakeoverModal';
import { SpaceSectionHeader, SpaceSwitcher } from '@/components/SpaceFilterBar';
import { classifyProjectSpace, matchesSpaceFilter, type SpaceBucket, type SpaceFilter } from '@/lib/projectSpace';
import type { HarnessId } from '@shared/types';

interface Props {
  hubIndex?: HubIndex | null;
  harnessFilter: HarnessId | 'all';
  globalSearch: string;
  onOpenConversation: (uid: string) => void;
  onMutated: (msg: string, opId?: string) => void;
}

interface TokenProjectGroup {
  key: string;
  label: string;
  space: SpaceBucket;
  items: TokenOverviewItem[];
  costCny: number;
  costUsd: number;
  totalTokens: number;
  maxCtxPct: number;
  latestTs: number;
  harnesses: Set<HarnessId>;
}

export function TokenAnalyticsView({ hubIndex, harnessFilter, globalSearch, onOpenConversation, onMutated }: Props) {
  const [overview, setOverview] = useState<TokenOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [currency, setCurrency] = useState<'CNY' | 'USD'>('CNY');
  const [spaceFilter, setSpaceFilter] = useState<SpaceFilter>('active_all');
  const [hideZeroCost, setHideZeroCost] = useState(true);
  const [sortBy, setSortBy] = useState<'cost' | 'context' | 'tokens' | 'recent'>('cost');
  const [groupByProject, setGroupByProject] = useState(true);
  const [collapsedProjects, setCollapsedProjects] = useState<Set<string>>(new Set());
  const [collapseProjSec, setCollapseProjSec] = useState(false);
  const [collapseWorkSec, setCollapseWorkSec] = useState(false);
  const [collapseInactiveSec, setCollapseInactiveSec] = useState(false);
  const [expandedLimits, setExpandedLimits] = useState<Record<string, number>>({});
  const [selectedUid, setSelectedUid] = useState<string>('');
  const [selectedProjectKey, setSelectedProjectKey] = useState<string>('');
  const [projectInspectorTab, setProjectInspectorTab] = useState<ProjectTelemetryTab>('overview');
  const [detail, setDetail] = useState<{
    conversation: HubConversation;
    telemetry: ConversationTelemetry;
    optimization?: ConversationOptimization;
  } | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [viewMode, setViewMode] = useState<'details' | 'advisor'>('details');
  const [inspectorTab, setInspectorTab] = useState<TelemetryTab | undefined>(undefined);
  const [savingsReport, setSavingsReport] = useState<TokenSavingsReport | null>(null);
  const [loadingSavings, setLoadingSavings] = useState(false);

  // Pricing modal
  const [pricingModal, setPricingModal] = useState<PricingConfig | null>(null);
  // One-click Takeover modal
  const [takeoverTarget, setTakeoverTarget] = useState<{
    projectId?: string;
    convUid?: string;
    label: string;
  } | null>(null);

  const loadOverview = useCallback(async (refresh = false) => {
    setLoading(true);
    setLoadingSavings(true);
    try {
      const [res, optRes] = await Promise.all([
        hubApi.getTokensOverview(refresh),
        hubApi.getTokensOptimize(refresh).catch(() => null),
      ]);
      setOverview(res);
      if (optRes) setSavingsReport(optRes);
      if (res.pricing?.default_currency === 'USD') setCurrency('USD');
    } finally {
      setLoading(false);
      setLoadingSavings(false);
    }
  }, []);

  useEffect(() => {
    loadOverview(false);
  }, [loadOverview]);

  const projectById = useMemo(() => {
    const m = new Map<string, HubProject>();
    for (const p of hubIndex?.projects || []) m.set(p.id, p);
    return m;
  }, [hubIndex]);

  const getConvSpace = useCallback(
    (c: TokenOverviewItem): SpaceBucket => {
      const p = c.project_id ? projectById.get(c.project_id) : undefined;
      if (p) return classifyProjectSpace(p);
      const lbl = (c.project_label || '').toLowerCase();
      if (lbl.includes('inactive')) return 'inactive';
      return 'working';
    },
    [projectById]
  );

  const inactiveProjectCount = useMemo(() => {
    const keys = new Set<string>();
    for (const c of overview?.conversations || []) {
      if (hideZeroCost && (c.total_tokens || 0) <= 0 && (c.cost_cny || 0) <= 0) continue;
      if (getConvSpace(c) === 'inactive') keys.add(c.project_id || c.project_label || c.uid);
    }
    return keys.size;
  }, [overview, hideZeroCost, getConvSpace]);

  const zeroCostCount = useMemo(
    () =>
      (overview?.conversations || []).filter(
        (c) =>
          matchesSpaceFilter(getConvSpace(c), spaceFilter) &&
          (c.total_tokens || 0) <= 0 &&
          (c.cost_cny || 0) <= 0
      ).length,
    [overview, spaceFilter, getConvSpace]
  );

  const filtered = useMemo(() => {
    const q = globalSearch.trim().toLowerCase();
    return (overview?.conversations || [])
      .filter((c) => {
        if (!matchesSpaceFilter(getConvSpace(c), spaceFilter)) return false;
        if (hideZeroCost && (c.total_tokens || 0) <= 0 && (c.cost_cny || 0) <= 0) return false;
        if (harnessFilter !== 'all' && normalizeHubHarness(c.harness) !== harnessFilter) return false;
        if (q && !`${c.title} ${c.project_label} ${c.model} ${c.harness_label}`.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => {
        if (sortBy === 'cost') return b.cost_cny - a.cost_cny || b.total_tokens - a.total_tokens;
        if (sortBy === 'context') return b.context_used_pct - a.context_used_pct || b.current_context - a.current_context;
        if (sortBy === 'tokens') return b.total_tokens - a.total_tokens;
        return (b.updated_ts || 0) - (a.updated_ts || 0);
      });
  }, [overview, spaceFilter, hideZeroCost, harnessFilter, globalSearch, sortBy, getConvSpace]);

  const groupedProjects = useMemo<TokenProjectGroup[]>(() => {
    const map = new Map<string, TokenProjectGroup>();
    for (const c of filtered) {
      const key = c.project_id || c.project_label || '__unassigned__';
      let g = map.get(key);
      if (!g) {
        g = {
          key,
          label: c.project_label || '独立对话 / 未关联项目',
          space: getConvSpace(c),
          items: [],
          costCny: 0,
          costUsd: 0,
          totalTokens: 0,
          maxCtxPct: 0,
          latestTs: 0,
          harnesses: new Set(),
        };
        map.set(key, g);
      }
      g.items.push(c);
      g.costCny += c.cost_cny || 0;
      g.costUsd += c.cost_usd || 0;
      g.totalTokens += c.total_tokens || 0;
      if ((c.context_used_pct || 0) > g.maxCtxPct) g.maxCtxPct = c.context_used_pct || 0;
      if ((c.updated_ts || 0) > g.latestTs) g.latestTs = c.updated_ts || 0;
      g.harnesses.add(normalizeHubHarness(c.harness));
    }
    return Array.from(map.values()).sort((a, b) => {
      if (sortBy === 'cost') return b.costCny - a.costCny;
      if (sortBy === 'context') return b.maxCtxPct - a.maxCtxPct;
      if (sortBy === 'tokens') return b.totalTokens - a.totalTokens;
      return b.latestTs - a.latestTs;
    });
  }, [filtered, sortBy, getConvSpace]);

  const allCollapsed = groupedProjects.length > 0 && groupedProjects.every((g) => collapsedProjects.has(g.key));

  const toggleProjectCollapse = (key: string) => {
    setCollapsedProjects((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const toggleCollapseAll = () => {
    if (allCollapsed) setCollapsedProjects(new Set());
    else setCollapsedProjects(new Set(groupedProjects.map((g) => g.key)));
  };

  const defaultUid = groupByProject ? groupedProjects[0]?.items[0]?.uid || '' : filtered[0]?.uid || '';
  const activeUid = selectedUid && overview?.conversations.some((c) => c.uid === selectedUid)
    ? selectedUid
    : defaultUid;

  useEffect(() => {
    if (!activeUid) {
      setDetail(null);
      return;
    }
    setLoadingDetail(true);
    hubApi
      .getTokenDetail(activeUid)
      .then((res) => setDetail(res))
      .catch(() => setDetail(null))
      .finally(() => setLoadingDetail(false));
  }, [activeUid]);

  const savePricingConfig = async () => {
    if (!pricingModal) return;
    try {
      const res = await hubApi.savePricing(pricingModal);
      setPricingModal(null);
      onMutated('单价与汇率配置已保存，正在重新计算费用', res.op_id);
      await loadOverview(false);
      if (activeUid) {
        const d = await hubApi.getTokenDetail(activeUid);
        setDetail(d);
      }
    } catch (e: any) {
      onMutated(`保存失败: ${e?.message || e}`);
    }
  };

  const activeProjectGroup = useMemo(
    () => (selectedProjectKey ? groupedProjects.find((g) => g.key === selectedProjectKey) || null : null),
    [groupedProjects, selectedProjectKey]
  );

  const activeProjectOpt = useMemo(() => {
    if (!activeProjectGroup || !savingsReport) return null;
    return savingsReport.projects.find((p) => p.project_id === activeProjectGroup.key) || null;
  }, [activeProjectGroup, savingsReport]);

  const t = overview?.totals;
  const savings = savingsReport?.summary;

  const harnessBreakdown = useMemo(() => {
    const keys = ['antigravity', 'codex', 'deepseek', 't3code'] as const;
    const rows = keys.map((hk) => {
      const bh = overview?.by_harness?.[hk];
      const meta = HARNESS_META[normalizeHubHarness(hk)];
      const val = bh ? (currency === 'USD' ? bh.cost_usd : bh.cost_cny) : 0;
      return { hk, bh, meta, val };
    });
    rows.sort((a, b) => b.val - a.val);
    const total = rows.reduce((acc, r) => acc + r.val, 0);
    return {
      rows: rows.map((r) => ({ ...r, pct: total > 0 ? (r.val / total) * 100 : 0 })),
      total,
      top: rows[0] && total > 0 ? { name: rows[0].meta.short, pct: Math.round((rows[0].val / total) * 100) } : null,
    };
  }, [overview, currency]);

  return (
    <div className="space-y-4">
      {/* Top Symmetric 4-Card KPI Strip (Equal Height & Visual Weight) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5 items-stretch">
        {/* Card 1: Total Estimated Cost */}
        <div className="surface-card rounded-2xl p-4 flex flex-col justify-between gap-2.5 min-h-[128px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-[var(--ink-muted)]">全端累计估算花费</span>
            <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-md bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
              {t?.conversations_with_data ?? 0} 计费话
            </span>
          </div>
          <div className="text-2xl font-bold font-mono tabular-nums tracking-tight">
            {t ? fmtMoney(t.cost_cny, t.cost_usd, currency) : '—'}
          </div>
          <div className="text-[11px] font-mono text-emerald-600 dark:text-emerald-400 flex items-center justify-between gap-2">
            <span>缓存累计省 {t ? fmtMoney(t.cache_saved_cny, t.cache_saved_usd, currency) : '—'}</span>
          </div>
        </div>

        {/* Card 2: Total Tokens + Cache Hit Bar */}
        <div className="surface-card rounded-2xl p-4 flex flex-col justify-between gap-2.5 min-h-[128px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-[var(--ink-muted)]">全端累计总 Token</span>
            <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-md bg-emerald-500/10 text-emerald-700 dark:text-emerald-300">
              缓存 {t ? `${t.cache_hit_pct.toFixed(1)}%` : '—'}
            </span>
          </div>
          <div className="text-2xl font-bold font-mono tabular-nums tracking-tight">
            {t ? fmtTokens(t.total_tokens) : '—'}
          </div>
          <div className="space-y-1">
            <div className="h-1.5 w-full rounded-full bg-[var(--bg-subtle)] overflow-hidden">
              <div
                className="h-full rounded-full bg-emerald-500 transition-all"
                style={{ width: `${Math.min(100, Math.max(0, t?.cache_hit_pct ?? 0))}%` }}
              />
            </div>
            <div className="text-[10.5px] text-[var(--ink-muted)] flex items-center justify-between font-mono">
              <span>平均缓存命中率</span>
              <span>{t ? `${t.cache_hit_pct.toFixed(1)}%` : '—'}</span>
            </div>
          </div>
        </div>

        {/* Card 3: Actionable Token Savings KPI Card (1-Click Jump to Advisor) */}
        <button
          type="button"
          onClick={() => setViewMode((m) => (m === 'advisor' ? 'details' : 'advisor'))}
          className={`surface-card rounded-2xl p-4 flex flex-col justify-between gap-2.5 min-h-[128px] text-left transition cursor-pointer border ${
            viewMode === 'advisor'
              ? 'border-emerald-500 bg-emerald-500/[0.08] ring-2 ring-emerald-500/20'
              : 'border-emerald-500/30 bg-emerald-500/[0.04] hover:border-emerald-500/55 hover:bg-emerald-500/[0.07]'
          }`}
        >
          <div className="flex items-center justify-between gap-2 w-full">
            <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-300 inline-flex items-center gap-1">
              <Lightning size={13} weight="fill" />
              <span>预计可省费用</span>
            </span>
            {savings ? (
              <span className="text-[10.5px] font-mono font-semibold px-1.5 py-0.5 rounded-md bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                能效 {savings.health_score}分
              </span>
            ) : (
              <span className="text-[10.5px] font-mono text-[var(--ink-muted)]">诊断中…</span>
            )}
          </div>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-bold font-mono tabular-nums tracking-tight text-emerald-700 dark:text-emerald-300">
              {savings ? fmtMoney(savings.est_savings_cny, savings.est_savings_usd, currency) : '—'}
            </span>
            {savings && savings.est_savings_pct > 0 && (
              <span className="text-xs font-mono font-semibold text-emerald-600 dark:text-emerald-400">
                -{savings.est_savings_pct}%
              </span>
            )}
          </div>
          <div className="flex items-center justify-between gap-2 w-full text-[11px]">
            <span className="text-[var(--ink-muted)] font-mono truncate">
              {savings
                ? `${savings.high_risk_projects} 热点项目 · ${savings.high_risk_conversations} 高耗话`
                : '正在分析省 Token 机会'}
            </span>
            <span className="inline-flex items-center gap-0.5 font-semibold text-emerald-700 dark:text-emerald-300 shrink-0">
              <span>{viewMode === 'advisor' ? '返回明细' : '查看建议'}</span>
              <ArrowRight size={11} weight="bold" />
            </span>
          </div>
        </button>

        {/* Card 4: Compact Symmetric Harness Cost Distribution */}
        <div className="surface-card rounded-2xl p-4 flex flex-col justify-between gap-2 min-h-[128px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-[var(--ink-muted)]">按 Harness 花费分布</span>
            {harnessBreakdown.top && (
              <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-md bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
                {harnessBreakdown.top.name} {harnessBreakdown.top.pct}%
              </span>
            )}
          </div>

          {/* Stacked proportional bar */}
          <div className="h-2 w-full rounded-full bg-[var(--bg-subtle)] overflow-hidden flex gap-0.5">
            {harnessBreakdown.rows
              .filter((r) => r.pct > 0.5)
              .map((r) => (
                <div
                  key={r.hk}
                  className={`h-full ${r.meta.dotColor}`}
                  style={{ width: `${r.pct}%` }}
                  title={`${r.meta.name}: ${r.bh ? fmtMoney(r.bh.cost_cny, r.bh.cost_usd, currency) : '—'} (${r.pct.toFixed(1)}%)`}
                />
              ))}
          </div>

          {/* Compact 2-column legend so height matches sibling KPI cards */}
          <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[10.5px] font-mono">
            {harnessBreakdown.rows.map(({ hk, bh, meta }) => (
              <div key={hk} className="flex items-center justify-between gap-1 min-w-0">
                <span className="inline-flex items-center gap-1 text-[var(--ink-secondary)] font-sans truncate">
                  <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} />
                  <span className="truncate">{meta.short}</span>
                </span>
                <span className="font-semibold tabular-nums shrink-0 text-[var(--ink-primary)]">
                  {bh ? fmtMoney(bh.cost_cny, bh.cost_usd, currency) : '—'}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Row 1: Primary Mode Switcher + Currency / Pricing / Refresh Utilities */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="inline-flex p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] gap-1">
          <button
            type="button"
            onClick={() => setViewMode('details')}
            className={`h-8 px-3.5 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 transition ${
              viewMode === 'details'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <TreeStructure size={13} />
            <span>费用与消耗明细</span>
            <span className="px-1.5 py-0.2 rounded-md text-[10px] font-mono bg-[var(--bg-subtle)] text-[var(--ink-muted)]">
              {filtered.length}
            </span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode('advisor')}
            className={`h-8 px-3.5 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 transition ${
              viewMode === 'advisor'
                ? 'bg-emerald-600 text-white shadow-xs font-semibold'
                : 'text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/10'
            }`}
          >
            <Lightning size={13} weight="fill" />
            <span>省 Token 诊断建议</span>
            {savings && savings.est_savings_cny > 0 && (
              <span
                className={`px-1.5 py-0.2 rounded-md text-[10px] font-mono ${
                  viewMode === 'advisor'
                    ? 'bg-white/20 text-white'
                    : 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                }`}
              >
                可省 {fmtMoney(savings.est_savings_cny, savings.est_savings_usd, currency)}
              </span>
            )}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] h-8 items-center">
            <button
              type="button"
              onClick={() => setCurrency('CNY')}
              className={`h-7 px-2 rounded-md text-xs font-medium inline-flex items-center gap-0.5 whitespace-nowrap transition ${
                currency === 'CNY' ? 'bg-[var(--bg-surface)] shadow-xs font-semibold text-[var(--ink-primary)]' : 'text-[var(--ink-muted)]'
              }`}
            >
              <CurrencyCny size={12} /> CNY
            </button>
            <button
              type="button"
              onClick={() => setCurrency('USD')}
              className={`h-7 px-2 rounded-md text-xs font-medium inline-flex items-center gap-0.5 whitespace-nowrap transition ${
                currency === 'USD' ? 'bg-[var(--bg-surface)] shadow-xs font-semibold text-[var(--ink-primary)]' : 'text-[var(--ink-muted)]'
              }`}
            >
              <CurrencyDollar size={12} /> USD
            </button>
          </div>

          <button
            type="button"
            onClick={() => overview && setPricingModal(JSON.parse(JSON.stringify(overview.pricing)))}
            className="btn-secondary h-8 px-2.5 rounded-xl text-xs inline-flex items-center gap-1 whitespace-nowrap"
          >
            <Gear size={13} /> 单价
          </button>

          <button
            type="button"
            disabled={loading}
            onClick={() => loadOverview(true)}
            className="btn-secondary h-8 px-3 rounded-xl text-xs inline-flex items-center gap-1 whitespace-nowrap"
          >
            <ArrowsClockwise size={13} className={loading ? 'animate-spin' : ''} /> 重新统计
          </button>
        </div>
      </div>

      {/* Row 2: Scoped Filter Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <SpaceSwitcher
            variant="toolbar"
            value={spaceFilter}
            onChange={setSpaceFilter}
            inactiveCount={inactiveProjectCount}
          />

          {viewMode === 'details' && (
            <>
              <div className="inline-flex p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] gap-1">
                <button
                  type="button"
                  onClick={() => setGroupByProject(true)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-medium inline-flex items-center gap-1 transition ${
                    groupByProject ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold' : 'text-[var(--ink-secondary)]'
                  }`}
                >
                  <TreeStructure size={13} /> 按项目分组
                </button>
                <button
                  type="button"
                  onClick={() => setGroupByProject(false)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-medium inline-flex items-center gap-1 transition ${
                    !groupByProject ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold' : 'text-[var(--ink-secondary)]'
                  }`}
                >
                  <ListBullets size={13} /> 排行平铺
                </button>
              </div>

              <div className="inline-flex p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] gap-1">
                {[
                  ['cost', '花费最高'],
                  ['recent', '最近更新'],
                  ['context', '上下文最满'],
                  ['tokens', 'Token 最多'],
                ].map(([k, label]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setSortBy(k as any)}
                    className={`px-2.5 py-1 rounded-lg text-xs font-medium transition ${
                      sortBy === k ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold' : 'text-[var(--ink-secondary)]'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              <button
                type="button"
                onClick={() => setHideZeroCost((v) => !v)}
                title="过滤 0 Token 的跨端同步镜像会话，聚焦真实计费对话"
                className={`h-8 px-2.5 rounded-xl text-xs font-medium border transition ${
                  hideZeroCost
                    ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-300'
                    : 'bg-[var(--bg-surface)] border-[var(--border-subtle)] text-[var(--ink-secondary)]'
                }`}
              >
                {hideZeroCost ? `已隐藏 0 消耗 (${zeroCostCount})` : `含 0 消耗镜像 (${zeroCostCount})`}
              </button>
            </>
          )}
        </div>

        {viewMode === 'details' && (
          <div className="flex items-center gap-2">
            <span className="text-xs font-mono text-[var(--ink-muted)]">
              {groupByProject ? `${groupedProjects.length} 个项目 · ` : ''}共 {filtered.length} 条会话
            </span>
            {groupByProject && groupedProjects.length > 0 && (
              <button
                type="button"
                onClick={toggleCollapseAll}
                className="btn-secondary h-8 px-2.5 rounded-xl text-xs"
              >
                {allCollapsed ? '全部展开' : '全部折叠'}
              </button>
            )}
          </div>
        )}
      </div>

      {viewMode === 'advisor' ? (
        <TokenSavingsAdvisor
          report={savingsReport}
          loading={loadingSavings}
          currency={currency}
          harnessFilter={harnessFilter}
          spaceFilter={spaceFilter}
          globalSearch={globalSearch}
          onInspectConversation={(uid) => {
            setSelectedProjectKey('');
            setSelectedUid(uid);
            setInspectorTab('savings');
            setViewMode('details');
          }}
          onOpenConversation={onOpenConversation}
          onCreateTakeover={(opts) => setTakeoverTarget(opts)}
          onNotify={(m) => onMutated(m)}
        />
      ) : (
      /* Symmetric 50/50 Equal-Height Dual-Pane Master-Detail (Zero Empty Left Void!) */
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-stretch">
        <div className="xl:col-span-6 surface-card rounded-2xl overflow-hidden flex flex-col xl:h-[calc(100dvh-225px)] xl:min-h-[560px]">
          {loading && !overview ? (
            <div className="flex-1 flex items-center justify-center py-16 text-center text-sm text-[var(--ink-muted)]">正在汇总多端 Token 与上下文用量…</div>
          ) : filtered.length === 0 ? (
            <div className="flex-1 flex items-center justify-center py-16 text-center text-sm text-[var(--ink-muted)]">当前空间与筛选条件下暂无计费会话</div>
          ) : groupByProject ? (
            <div className="p-2.5 space-y-2.5 flex-1 min-h-0 overflow-y-auto max-h-[560px] xl:max-h-none">
              {(() => {
                const renderGroupCard = (grp: TokenProjectGroup) => {
                  const isCollapsed = collapsedProjects.has(grp.key);
                  const isProjSelected = activeProjectGroup?.key === grp.key;
                  const isRealProj = grp.key !== '__unassigned__';
                  const limit = expandedLimits[grp.key] ?? 5;
                  const visibleItems = grp.items.slice(0, limit);
                  const hiddenCount = grp.items.length - visibleItems.length;
                  return (
                    <div
                      key={grp.key}
                      className={`rounded-xl border overflow-hidden transition ${
                        isProjSelected
                          ? 'border-sky-500/60 bg-[var(--bg-surface)] ring-1 ring-sky-500/20'
                          : 'border-[var(--border-subtle)] bg-[var(--bg-surface)]'
                      }`}
                    >
                      {/* Project Folder Header (Click row to inspect whole project; click chevron to collapse/expand) */}
                      <div
                        onClick={() => {
                          setSelectedProjectKey(grp.key);
                          setProjectInspectorTab('overview');
                        }}
                        title="点击查看整个项目的 Token 消耗、各端占比与整项省 Token 接手"
                        className={`group/projhdr w-full px-3 py-2.5 flex items-center justify-between gap-2 cursor-pointer transition text-left ${
                          isProjSelected
                            ? 'bg-sky-500/[0.11]'
                            : 'bg-[var(--bg-subtle)]/55 hover:bg-[var(--bg-subtle)]'
                        }`}
                      >
                        <div className="flex items-center gap-1.5 min-w-0 flex-1">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleProjectCollapse(grp.key);
                            }}
                            title={isCollapsed ? '展开项目内会话' : '折叠项目内会话'}
                            className="p-0.5 rounded hover:bg-[var(--bg-surface)] text-[var(--ink-muted)] hover:text-[var(--ink-primary)] shrink-0 transition"
                          >
                            {isCollapsed ? <CaretRight size={12} weight="bold" /> : <CaretDown size={12} weight="bold" />}
                          </button>
                          {isCollapsed ? (
                            <FolderSimple size={15} weight="duotone" className="text-sky-600 dark:text-sky-400 shrink-0" />
                          ) : (
                            <FolderOpen size={15} weight="duotone" className="text-sky-600 dark:text-sky-400 shrink-0" />
                          )}
                          <span className="text-[13px] font-semibold text-[var(--ink-primary)] truncate">
                            {grp.label}
                          </span>
                          <span className="text-[11px] font-mono text-[var(--ink-muted)] shrink-0">
                            {grp.items.length} 条
                          </span>
                          <span className="inline-flex items-center gap-1 shrink-0 ml-0.5">
                            {Array.from(grp.harnesses).map((h) => (
                              <span key={h} className={`w-1.5 h-1.5 rounded-full ${HARNESS_META[h].dotColor}`} title={HARNESS_META[h].name} />
                            ))}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 shrink-0 font-mono text-[11px]">
                          {isRealProj && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setTakeoverTarget({ projectId: grp.key, label: grp.label });
                              }}
                              title={`浓缩「${grp.label}」全部进展，一键生成整项目接手新对话`}
                              className={`h-6 px-2 rounded-md text-[10.5px] font-sans font-semibold bg-emerald-600 hover:bg-emerald-700 text-white inline-flex items-center gap-1 transition ${
                                isProjSelected ? 'inline-flex' : 'hidden group-hover/projhdr:inline-flex'
                              }`}
                            >
                              <Lightning size={10} weight="fill" />
                              <span>整项接手</span>
                            </button>
                          )}
                          <span className="text-[var(--ink-muted)] hidden sm:inline">
                            {fmtTokens(grp.totalTokens)} tok
                          </span>
                          <span className="text-xs font-bold text-[var(--ink-primary)] tabular-nums">
                            {fmtMoney(grp.costCny, grp.costUsd, currency)}
                          </span>
                        </div>
                      </div>

                      {/* Nested Indented Conversations under this Project */}
                      {!isCollapsed && (
                        <div className="divide-y divide-[var(--border-subtle)]/60">
                          {visibleItems.map((c) => {
                            const isSel = !activeProjectGroup && activeUid === c.uid;
                            const meta = HARNESS_META[normalizeHubHarness(c.harness)];
                            const ctxBarColor =
                              c.context_used_pct >= 80 ? 'bg-rose-500' : c.context_used_pct >= 50 ? 'bg-amber-500' : 'bg-blue-500';
                            return (
                              <div
                                key={c.uid}
                                onClick={() => {
                                  setSelectedProjectKey('');
                                  setSelectedUid(c.uid);
                                }}
                                className={`pl-8 pr-4 py-2.5 cursor-pointer flex items-center justify-between gap-3 transition border-l-2 ${
                                  isSel
                                    ? 'bg-sky-50/75 dark:bg-sky-950/25 border-l-sky-500'
                                    : 'border-l-transparent hover:bg-[var(--bg-subtle)]/45'
                                }`}
                              >
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center gap-2">
                                    <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} />
                                    <span className={`text-[12.5px] truncate ${isSel ? 'font-semibold text-[var(--ink-primary)]' : 'font-medium text-[var(--ink-primary)]'}`}>
                                      {c.title}
                                    </span>
                                    <span className="text-[10.5px] font-mono text-[var(--ink-muted)] shrink-0">
                                      {fmtRelTime(c.updated_ts)}
                                    </span>
                                  </div>
                                  <div className="flex items-center gap-2 text-[11px] text-[var(--ink-muted)] mt-1">
                                    <span>{meta.name}</span>
                                    <span>·</span>
                                    <span className="font-mono">{fmtTokens(c.total_tokens)} tok</span>
                                    <span>·</span>
                                    <div className="inline-flex items-center gap-1.5">
                                      <div className="w-14 h-1.5 rounded-full bg-[var(--bg-subtle)] overflow-hidden">
                                        <div className={`h-full ${ctxBarColor}`} style={{ width: `${Math.min(100, c.context_used_pct)}%` }} />
                                      </div>
                                      <span className="font-mono tabular-nums">
                                        {c.context_used_pct.toFixed(1)}% ({fmtTokens(c.current_context)}/{fmtWindow(c.context_window)})
                                      </span>
                                    </div>
                                  </div>
                                </div>

                                <div className="text-right shrink-0">
                                  <div className="text-[13px] font-bold font-mono tabular-nums">
                                    {fmtMoney(c.cost_cny, c.cost_usd, currency)}
                                  </div>
                                  <div className="text-[10.5px] font-mono text-emerald-600 dark:text-emerald-400">
                                    缓存 {c.cache_hit_pct.toFixed(0)}%
                                  </div>
                                </div>
                              </div>
                            );
                          })}

                          {hiddenCount > 0 && (
                            <button
                              type="button"
                              onClick={() => setExpandedLimits((prev) => ({ ...prev, [grp.key]: grp.items.length }))}
                              className="w-full pl-8 pr-4 py-2 text-left text-[11.5px] font-medium text-sky-600 dark:text-sky-400 hover:bg-[var(--bg-subtle)]/50 transition"
                            >
                              展开其余 {hiddenCount} 条会话…
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                };

                const sumSection = (list: TokenProjectGroup[]) => {
                  const cny = list.reduce((a, g) => a + g.costCny, 0);
                  const usd = list.reduce((a, g) => a + g.costUsd, 0);
                  return fmtMoney(cny, usd, currency);
                };

                if (spaceFilter === 'active_all') {
                  const projGroups = groupedProjects.filter((g) => g.space === 'project');
                  const workGroups = groupedProjects.filter((g) => g.space === 'working');
                  return (
                    <>
                      {projGroups.length > 0 && (
                        <div className="space-y-2">
                          <SpaceSectionHeader
                            bucket="project"
                            count={projGroups.length}
                            collapsed={collapseProjSec}
                            onToggle={() => setCollapseProjSec((v) => !v)}
                            rightText={sumSection(projGroups)}
                          />
                          {!collapseProjSec && <div className="space-y-2">{projGroups.map(renderGroupCard)}</div>}
                        </div>
                      )}
                      {workGroups.length > 0 && (
                        <div className="space-y-2">
                          <SpaceSectionHeader
                            bucket="working"
                            count={workGroups.length}
                            collapsed={collapseWorkSec}
                            onToggle={() => setCollapseWorkSec((v) => !v)}
                            rightText={sumSection(workGroups)}
                          />
                          {!collapseWorkSec && <div className="space-y-2">{workGroups.map(renderGroupCard)}</div>}
                        </div>
                      )}
                    </>
                  );
                }

                if (spaceFilter === 'inactive') {
                  return (
                    <div className="space-y-2">
                      <SpaceSectionHeader
                        bucket="inactive"
                        count={groupedProjects.length}
                        collapsed={collapseInactiveSec}
                        onToggle={() => setCollapseInactiveSec((v) => !v)}
                        rightText={sumSection(groupedProjects)}
                      />
                      {!collapseInactiveSec && <div className="space-y-2">{groupedProjects.map(renderGroupCard)}</div>}
                    </div>
                  );
                }

                return <div className="space-y-2">{groupedProjects.map(renderGroupCard)}</div>;
              })()}
            </div>
          ) : (
            <div className="divide-y divide-[var(--border-subtle)] flex-1 min-h-0 overflow-y-auto max-h-[560px] xl:max-h-none">
              {filtered.slice(0, 200).map((c) => {
                const isSel = !activeProjectGroup && activeUid === c.uid;
                const meta = HARNESS_META[normalizeHubHarness(c.harness)];
                const ctxBarColor =
                  c.context_used_pct >= 80 ? 'bg-rose-500' : c.context_used_pct >= 50 ? 'bg-amber-500' : 'bg-blue-500';
                return (
                  <div
                    key={c.uid}
                    onClick={() => {
                      setSelectedProjectKey('');
                      setSelectedUid(c.uid);
                    }}
                    className={`px-4 py-3 cursor-pointer flex items-center justify-between gap-3 transition ${
                      isSel ? 'bg-[var(--bg-subtle)]' : 'hover:bg-[var(--bg-subtle)]/50'
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} />
                        <span className="text-[13px] font-semibold truncate">{c.title}</span>
                      </div>
                      <div className="flex items-center gap-2 text-[11px] text-[var(--ink-muted)] mt-1">
                        <span className="truncate max-w-[160px]">{c.project_label}</span>
                        <span>·</span>
                        <span className="font-mono">{fmtTokens(c.total_tokens)} tok</span>
                        <span>·</span>
                        <div className="inline-flex items-center gap-1.5">
                          <div className="w-16 h-1.5 rounded-full bg-[var(--bg-subtle)] overflow-hidden">
                            <div className={`h-full ${ctxBarColor}`} style={{ width: `${Math.min(100, c.context_used_pct)}%` }} />
                          </div>
                          <span className="font-mono tabular-nums">
                            {c.context_used_pct.toFixed(1)}% ({fmtTokens(c.current_context)}/{fmtWindow(c.context_window)})
                          </span>
                        </div>
                      </div>
                    </div>

                    <div className="text-right shrink-0">
                      <div className="text-sm font-bold font-mono tabular-nums">
                        {fmtMoney(c.cost_cny, c.cost_usd, currency)}
                      </div>
                      <div className="text-[10.5px] font-mono text-emerald-600 dark:text-emerald-400">
                        缓存 {c.cache_hit_pct.toFixed(0)}%
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right Equal-Height Tabbed Inspector (Whole-Project OR Single-Conversation) */}
        <div className="xl:col-span-6 surface-card rounded-2xl overflow-hidden flex flex-col xl:h-[calc(100dvh-225px)] xl:min-h-[560px]">
          {activeProjectGroup ? (
            <ProjectTelemetryPanel
              key={activeProjectGroup.key}
              projectId={activeProjectGroup.key}
              projectLabel={activeProjectGroup.label}
              projectPath={projectById.get(activeProjectGroup.key)?.path || activeProjectOpt?.path}
              items={activeProjectGroup.items}
              optimization={activeProjectOpt}
              currency={currency}
              initialTab={projectInspectorTab}
              onSelectConversation={(uid) => {
                setSelectedProjectKey('');
                setSelectedUid(uid);
              }}
              onCreateTakeover={(opts) => setTakeoverTarget(opts)}
              onNotify={(m) => onMutated(m)}
            />
          ) : loadingDetail && !detail ? (
            <div className="flex-1 flex items-center justify-center p-8 text-center text-xs text-[var(--ink-muted)]">正在分析上下文轨迹…</div>
          ) : detail ? (
            <>
              <div className="px-4 py-3 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2 shrink-0 bg-[var(--bg-surface)]">
                <div className="min-w-0">
                  <div className="text-xs font-semibold truncate">{detail.conversation.title}</div>
                  <div className="text-[11px] text-[var(--ink-muted)] truncate">
                    {detail.conversation.harness_label} · {detail.conversation.project_label}
                  </div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  {detail.conversation.project_id && groupedProjects.some((g) => g.key === detail.conversation.project_id) && (
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedProjectKey(detail.conversation.project_id!);
                        setProjectInspectorTab('overview');
                      }}
                      className="btn-secondary h-7 px-2.5 rounded-lg text-xs inline-flex items-center gap-1 shrink-0"
                      title="切换到该项目整体的 Token 消耗总览与整项接手"
                    >
                      <FolderOpen size={13} weight="duotone" className="text-sky-600 dark:text-sky-400" />
                      <span>整项目</span>
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => onOpenConversation(detail.conversation.uid)}
                    className="btn-secondary h-7 px-2.5 rounded-lg text-xs inline-flex items-center gap-1 shrink-0"
                  >
                    <ChatCircleText size={13} /> 阅读对话
                  </button>
                </div>
              </div>
              <TelemetryPanel
                telemetry={detail.telemetry}
                optimization={detail.optimization}
                currency={currency}
                layout="tabbed"
                initialTab={inspectorTab}
                onOpenPricing={() => overview && setPricingModal(JSON.parse(JSON.stringify(overview.pricing)))}
                onCreateTakeover={() =>
                  setTakeoverTarget({
                    projectId: detail.conversation.project_id || undefined,
                    convUid: detail.conversation.uid,
                    label: detail.conversation.title,
                  })
                }
              />
            </>
          ) : (
            <div className="flex-1 flex items-center justify-center p-8 text-center text-xs text-[var(--ink-muted)]">点击左侧任意项目查看整项 Token 消耗与接手，或点选单条对话查看明细</div>
          )}
        </div>
      </div>
      )}

      {/* Customizable Pricing Modal */}
      {pricingModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setPricingModal(null)} />
          <div className="relative w-full max-w-2xl surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold">自定义模型参考单价（美元 / 1M Tokens）与汇率</h3>
              <button onClick={() => setPricingModal(null)}><X size={16} /></button>
            </div>
            <div className="p-5 space-y-4 max-h-[65vh] overflow-y-auto text-xs">
              <div className="flex items-center gap-3">
                <label className="text-[var(--ink-secondary)]">汇率：1 USD =</label>
                <input
                  type="number"
                  step="0.05"
                  value={pricingModal.usd_to_cny}
                  onChange={(e) => setPricingModal({ ...pricingModal, usd_to_cny: Number(e.target.value) || 7.25 })}
                  className="w-24 h-8 px-2.5 rounded-lg font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                />
                <span className="text-[var(--ink-muted)]">CNY</span>
              </div>

              <div className="space-y-2">
                <div className="grid grid-cols-12 gap-2 text-[11px] font-medium text-[var(--ink-muted)] px-1">
                  <div className="col-span-4">模型分组</div>
                  <div className="col-span-2">新输入 $/M</div>
                  <div className="col-span-2">缓存读 $/M</div>
                  <div className="col-span-2">输出 $/M</div>
                  <div className="col-span-2">窗口大小</div>
                </div>
                {pricingModal.models.map((m, idx) => (
                  <div key={m.id} className="grid grid-cols-12 gap-2 items-center">
                    <div className="col-span-4 font-medium truncate">{m.label}</div>
                    <input
                      type="number"
                      step="0.05"
                      value={m.input_per_m}
                      onChange={(e) => {
                        const next = [...pricingModal.models];
                        next[idx] = { ...m, input_per_m: Number(e.target.value) };
                        setPricingModal({ ...pricingModal, models: next });
                      }}
                      className="col-span-2 h-8 px-2 rounded-lg font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)]"
                    />
                    <input
                      type="number"
                      step="0.01"
                      value={m.cache_read_per_m}
                      onChange={(e) => {
                        const next = [...pricingModal.models];
                        next[idx] = { ...m, cache_read_per_m: Number(e.target.value) };
                        setPricingModal({ ...pricingModal, models: next });
                      }}
                      className="col-span-2 h-8 px-2 rounded-lg font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)]"
                    />
                    <input
                      type="number"
                      step="0.1"
                      value={m.output_per_m}
                      onChange={(e) => {
                        const next = [...pricingModal.models];
                        next[idx] = { ...m, output_per_m: Number(e.target.value) };
                        setPricingModal({ ...pricingModal, models: next });
                      }}
                      className="col-span-2 h-8 px-2 rounded-lg font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)]"
                    />
                    <input
                      type="number"
                      step="10000"
                      value={m.context_window}
                      onChange={(e) => {
                        const next = [...pricingModal.models];
                        next[idx] = { ...m, context_window: Number(e.target.value) };
                        setPricingModal({ ...pricingModal, models: next });
                      }}
                      className="col-span-2 h-8 px-2 rounded-lg font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)]"
                    />
                  </div>
                ))}
              </div>
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setPricingModal(null)} className="btn-secondary h-8 px-3 rounded-xl text-xs">取消</button>
              <button onClick={savePricingConfig} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">保存单价（支持回滚）</button>
            </div>
          </div>
        </div>
      )}

      {/* One-Click Clean Takeover Conversation Modal */}
      <TakeoverModal
        open={Boolean(takeoverTarget)}
        projectId={takeoverTarget?.projectId}
        convUid={takeoverTarget?.convUid}
        label={takeoverTarget?.label}
        currency={currency}
        onClose={() => setTakeoverTarget(null)}
        onOpenConversation={onOpenConversation}
        onCreated={(msg) => {
          onMutated(msg);
          loadOverview(false);
        }}
      />
    </div>
  );
}
