import { useMemo, useState } from 'react';
import {
  CaretDown,
  CaretRight,
  ChatCircleText,
  Check,
  Copy,
  FolderSimple,
  Lightning,
  Sparkle,
  WarningCircle,
} from '@phosphor-icons/react';
import {
  fmtMoney,
  fmtTokens,
  normalizeHubHarness,
  type ProjectOptimizationReport,
  type TokenSavingFinding,
  type TokenSavingsReport,
} from '@/lib/hubApi';
import { HARNESS_META } from '@/lib/format';
import { classifyProjectSpace, matchesSpaceFilter, type SpaceFilter } from '@/lib/projectSpace';
import type { HarnessId } from '@shared/types';

interface Props {
  report: TokenSavingsReport | null;
  loading: boolean;
  currency: 'CNY' | 'USD';
  harnessFilter?: HarnessId | 'all';
  spaceFilter: SpaceFilter;
  globalSearch: string;
  onInspectConversation: (uid: string) => void;
  onOpenConversation: (uid: string) => void;
  onCreateTakeover: (opts: { projectId?: string; convUid?: string; label: string }) => void;
  onNotify: (msg: string) => void;
}

function scoreTone(score: number) {
  if (score >= 80) return 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/25';
  if (score >= 55) return 'bg-amber-500/12 text-amber-700 dark:text-amber-300 border-amber-500/25';
  return 'bg-rose-500/12 text-rose-700 dark:text-rose-300 border-rose-500/25';
}

function severityBadge(sev: TokenSavingFinding['severity']) {
  if (sev === 'high') return 'bg-rose-500/12 text-rose-600 dark:text-rose-400';
  if (sev === 'medium') return 'bg-amber-500/12 text-amber-700 dark:text-amber-400';
  return 'bg-sky-500/12 text-sky-700 dark:text-sky-300';
}

function severityLabel(sev: TokenSavingFinding['severity']) {
  if (sev === 'high') return '高优先';
  if (sev === 'medium') return '建议优化';
  return '提示';
}

export function TokenSavingsAdvisor({
  report,
  loading,
  currency,
  harnessFilter = 'all',
  spaceFilter,
  globalSearch,
  onInspectConversation,
  onOpenConversation,
  onCreateTakeover,
  onNotify,
}: Props) {
  const [subTab, setSubTab] = useState<'projects' | 'conversations'>('projects');
  const [openOverrides, setOpenOverrides] = useState<Record<string, boolean>>({});
  const [copiedId, setCopiedId] = useState<string>('');

  const copyPrompt = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      onNotify('已复制省 Token 优化提示词，可直接粘贴到任意 Harness 对话执行');
      setTimeout(() => setCopiedId((cur) => (cur === id ? '' : cur)), 2000);
    } catch {
      onNotify('复制失败，请手动复制');
    }
  };

  const isProjOpen = (pid: string, idx: number) =>
    openOverrides[pid] !== undefined ? openOverrides[pid] : idx < 2;

  const toggleProj = (pid: string, idx: number) => {
    setOpenOverrides((prev) => ({
      ...prev,
      [pid]: !(prev[pid] !== undefined ? prev[pid] : idx < 2),
    }));
  };

  const filteredProjects = useMemo(() => {
    if (!report) return [];
    const q = globalSearch.trim().toLowerCase();
    return report.projects.filter((p) => {
      const sp = classifyProjectSpace({ status: p.status, root_group: p.root_group, path: p.path });
      if (!matchesSpaceFilter(sp, spaceFilter)) return false;
      if (harnessFilter !== 'all') {
        const hasMatch = p.hot_conversations.some((c) => normalizeHubHarness(c.harness) === harnessFilter);
        if (!hasMatch && p.hot_conversations.length > 0) return false;
      }
      if (q && !`${p.project_label} ${p.path} ${p.recommendations.map((r) => r.title).join(' ')}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [report, spaceFilter, harnessFilter, globalSearch]);

  const filteredConvs = useMemo(() => {
    if (!report) return [];
    const q = globalSearch.trim().toLowerCase();
    const allowedPids = new Set(filteredProjects.map((p) => p.project_id));
    return report.top_conversations.filter((c) => {
      if (harnessFilter !== 'all' && normalizeHubHarness(c.harness) !== harnessFilter) return false;
      if (c.project_id && !allowedPids.has(c.project_id)) return false;
      if (q && !`${c.title} ${c.project_label} ${c.model} ${c.badges.join(' ')}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [report, filteredProjects, harnessFilter, spaceFilter, globalSearch]);

  const allProjsCollapsed =
    filteredProjects.length > 0 && filteredProjects.every((p, idx) => !isProjOpen(p.project_id, idx));

  const toggleAllProjs = () => {
    const next: Record<string, boolean> = {};
    const targetOpen = allProjsCollapsed;
    for (const p of filteredProjects) next[p.project_id] = targetOpen;
    setOpenOverrides(next);
  };

  if (loading && !report) {
    return (
      <div className="surface-card rounded-2xl p-10 text-center text-xs text-[var(--ink-muted)]">
        正在深度分析全部项目与会话的上下文曲线、缓存命中率、模型单价与工具调用开销…
      </div>
    );
  }

  if (!report) {
    return (
      <div className="surface-card rounded-2xl p-10 text-center text-xs text-[var(--ink-muted)]">
        暂无可分析的 Token 消耗数据
      </div>
    );
  }

  const s = report.summary;

  return (
    <div className="space-y-4">
      {/* Compact 1-Row Diagnostic Summary Strip (Avoids duplicating top 4 KPI cards so recommendations appear above the fold!) */}
      <div className="surface-card rounded-2xl px-4 py-3 border-emerald-500/25 bg-emerald-500/[0.04] flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 min-w-0">
          <span className={`px-2 py-0.5 rounded-lg text-xs font-mono font-bold border shrink-0 ${scoreTone(s.health_score)}`}>
            能效 {s.health_score} / 100
          </span>
          <span className="text-xs font-medium text-[var(--ink-primary)]">
            {s.health_score >= 80
              ? '整体能效优秀，上下文与缓存控制良好'
              : s.health_score >= 55
                ? '存在明显优化空间，优先治理下方 Top 项目与长上下文会话即可显著降本'
                : '高耗热点较多，按下方建议切换接手新对话与模型分级可立省一半以上费用'}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-[11px] font-mono shrink-0">
          <span className="text-rose-600 dark:text-rose-400 font-semibold">
            高耗项目 {s.high_risk_projects}/{s.analyzed_projects}
          </span>
          <span className="text-amber-600 dark:text-amber-400 font-semibold">
            高耗会话 {s.high_risk_conversations}/{s.analyzed_conversations}
          </span>
          <span className="text-emerald-700 dark:text-emerald-300 font-bold">
            预计可省 {fmtMoney(s.est_savings_cny, s.est_savings_usd, currency)} (-{s.est_savings_pct}%)
          </span>
        </div>
      </div>

      {/* Global Structural & System Overhead Recommendations */}
      {report.global_recommendations.length > 0 && (
        <div className="surface-card rounded-2xl p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-semibold">
              <Sparkle size={16} weight="duotone" className="text-amber-500" />
              <span>全局共性诊断与立即可落地的省 Token 策略</span>
            </div>
            <span className="text-[11px] text-[var(--ink-muted)]">基于本机规则体积、技能索引与全端历史调用统计</span>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 items-stretch">
            {report.global_recommendations.map((rec) => (
              <div
                key={rec.code}
                className="rounded-xl p-3.5 border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 flex flex-col justify-between gap-2"
              >
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className={`px-1.5 py-0.5 rounded-md text-[10px] font-semibold shrink-0 ${severityBadge(rec.severity)}`}>
                        {severityLabel(rec.severity)}
                      </span>
                      <span className="text-xs font-semibold truncate" title={rec.title}>
                        {rec.title}
                      </span>
                    </div>
                    {rec.est_savings_cny > 0 && (
                      <span className="text-[11px] font-mono font-semibold text-emerald-600 dark:text-emerald-400 shrink-0">
                        可省 ~{fmtMoney(rec.est_savings_cny, rec.est_savings_cny / 7.25, currency)}
                      </span>
                    )}
                  </div>
                  <p className="text-[11.5px] text-[var(--ink-secondary)] leading-relaxed">{rec.detail}</p>
                </div>
                <p className="text-[11.5px] text-[var(--ink-primary)] bg-[var(--bg-subtle)]/75 rounded-lg px-2.5 py-1.5 leading-relaxed">
                  <span className="font-semibold text-emerald-700 dark:text-emerald-400">建议做法：</span>
                  {rec.action}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Sub-view switcher: By Project vs Top High-Waste Conversations */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] gap-1">
          <button
            type="button"
            onClick={() => setSubTab('projects')}
            className={`px-3 py-1 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 transition ${
              subTab === 'projects'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold'
                : 'text-[var(--ink-secondary)]'
            }`}
          >
            <FolderSimple size={13} /> 按项目省 Token 诊断 ({filteredProjects.length})
          </button>
          <button
            type="button"
            onClick={() => setSubTab('conversations')}
            className={`px-3 py-1 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 transition ${
              subTab === 'conversations'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold'
                : 'text-[var(--ink-secondary)]'
            }`}
          >
            <WarningCircle size={13} /> 高耗会话 Top 排行 ({filteredConvs.length})
          </button>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-[11px] text-[var(--ink-muted)] hidden md:inline">
            基于真实原生调用去重计算，不含跨端镜像重复计费
          </span>
          {subTab === 'projects' && filteredProjects.length > 0 && (
            <button
              type="button"
              onClick={toggleAllProjs}
              className="btn-secondary h-7 px-2.5 rounded-lg text-[11px]"
            >
              {allProjsCollapsed ? '全部展开' : '全部折叠'}
            </button>
          )}
        </div>
      </div>

      {/* Project-Level Diagnostics List */}
      {subTab === 'projects' ? (
        <div className="space-y-2.5">
          {filteredProjects.length === 0 ? (
            <div className="surface-card rounded-2xl p-8 text-center text-xs text-[var(--ink-muted)]">
              当前筛选条件下暂无项目消耗记录
            </div>
          ) : (
            filteredProjects.map((p: ProjectOptimizationReport, idx) => {
              const isOpen = isProjOpen(p.project_id, idx);
              return (
                <div key={p.project_id} className="surface-card rounded-2xl overflow-hidden">
                  <div
                    onClick={() => toggleProj(p.project_id, idx)}
                    className="px-4 py-3 flex flex-wrap items-center justify-between gap-3 cursor-pointer hover:bg-[var(--bg-subtle)]/50 transition"
                  >
                    <div className="flex items-center gap-2.5 min-w-0 flex-1">
                      <span className="text-[var(--ink-muted)] shrink-0">
                        {isOpen ? <CaretDown size={13} weight="bold" /> : <CaretRight size={13} weight="bold" />}
                      </span>
                      <span className={`px-2 py-0.5 rounded-lg text-[11px] font-mono font-bold border shrink-0 ${scoreTone(p.health_score)}`}>
                        {p.health_score}分
                      </span>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-[13px] font-semibold truncate">{p.project_label}</span>
                          {!p.has_memory && p.project_id !== '__unassigned__' && (
                            <span className="px-1.5 py-0.5 rounded-md text-[10px] bg-amber-500/12 text-amber-700 dark:text-amber-300 shrink-0">
                              缺 MEMORY.md
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-[var(--ink-muted)] font-mono mt-0.5">
                          {p.conv_count} 条原生会话 · {p.api_calls} 次调用 · {fmtTokens(p.total_tokens)} tok · 峰值上下文 {p.max_context_pct.toFixed(0)}%
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-3 shrink-0 font-mono tabular-nums">
                      <div className="text-right">
                        <div className="text-xs text-[var(--ink-muted)]">
                          当前花费 <span className="text-[var(--ink-primary)] font-semibold">{fmtMoney(p.cost_cny, p.cost_usd, currency)}</span>
                        </div>
                        {p.est_savings_cny > 0 ? (
                          <div className="text-xs font-bold text-emerald-600 dark:text-emerald-400">
                            预计可省 {fmtMoney(p.est_savings_cny, p.est_savings_usd, currency)} (-{p.est_savings_pct}%)
                          </div>
                        ) : (
                          <div className="text-[11px] text-emerald-600 dark:text-emerald-400">能效良好</div>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onCreateTakeover({ projectId: p.project_id, label: p.project_label });
                        }}
                        title={
                          p.takeover_estimate && p.takeover_estimate.saved_tokens_10_turns > 0
                            ? `一键浓缩项目状态并生成新对话：续 10 轮预计省 ${fmtTokens(p.takeover_estimate.saved_tokens_10_turns)} tok（约 ${fmtMoney(p.takeover_estimate.saved_cny_10_turns, p.takeover_estimate.saved_usd_10_turns, currency)}）`
                            : '一键生成省 Token 接手新对话'
                        }
                        className="h-8 px-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-sans font-semibold inline-flex items-center gap-1 shadow-2xs transition"
                      >
                        <Lightning size={12} weight="fill" />
                        <span>生成接手新对话</span>
                        {p.takeover_estimate && p.takeover_estimate.saved_tokens_10_turns > 0 && (
                          <span className="px-1.5 py-0.2 rounded-md bg-white/20 font-mono text-[10px]">
                            续10轮省 {fmtTokens(p.takeover_estimate.saved_tokens_10_turns)}
                          </span>
                        )}
                      </button>
                    </div>
                  </div>

                  {isOpen && (
                    <div className="px-4 pb-4 pt-2 border-t border-[var(--border-subtle)]/70 space-y-3 bg-[var(--bg-canvas)]/35">
                      {p.recommendations.length > 0 && (
                        <div className="space-y-2">
                          {p.recommendations.map((rec, rIdx) => (
                            <div
                              key={`${rec.code}-${rIdx}`}
                              className="rounded-xl p-3 bg-[var(--bg-surface)] border border-[var(--border-subtle)] space-y-1"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <div className="flex items-center gap-1.5 min-w-0">
                                  <span className={`px-1.5 py-0.5 rounded-md text-[10px] font-semibold shrink-0 ${severityBadge(rec.severity)}`}>
                                    {severityLabel(rec.severity)}
                                  </span>
                                  <span className="text-xs font-semibold">{rec.title}</span>
                                </div>
                                {rec.est_savings_cny > 0 && (
                                  <span className="text-[11px] font-mono font-semibold text-emerald-600 dark:text-emerald-400 shrink-0">
                                    可省 ~{fmtMoney(rec.est_savings_cny, rec.est_savings_cny / 7.25, currency)}
                                  </span>
                                )}
                              </div>
                              <p className="text-[11.5px] text-[var(--ink-secondary)]">{rec.detail}</p>
                              <p className="text-[11.5px] text-[var(--ink-primary)]">
                                <span className="font-semibold text-emerald-700 dark:text-emerald-400">优化方案：</span>
                                {rec.action}
                              </p>
                            </div>
                          ))}
                        </div>
                      )}

                      {/* Hot conversations inside this project */}
                      {p.hot_conversations.length > 0 && (
                        <div className="space-y-1.5">
                          <div className="text-[11px] font-semibold text-[var(--ink-muted)]">本项目主要消耗热点会话</div>
                          <div className="divide-y divide-[var(--border-subtle)]/60 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-hidden">
                            {p.hot_conversations.map((c) => {
                              const meta = HARNESS_META[normalizeHubHarness(c.harness)];
                              return (
                                <div
                                  key={c.uid}
                                  className="px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs hover:bg-[var(--bg-subtle)]/50 transition"
                                >
                                  <div className="flex items-center gap-2 min-w-0 flex-1">
                                    <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} />
                                    <span className="font-medium truncate">{c.title}</span>
                                    {c.badges.map((b) => (
                                      <span key={b} className="px-1.5 py-0.5 rounded-md text-[10px] bg-amber-500/10 text-amber-700 dark:text-amber-300 shrink-0">
                                        {b}
                                      </span>
                                    ))}
                                  </div>
                                  <div className="flex items-center gap-2 shrink-0 font-mono text-[11px]">
                                    <span className="text-[var(--ink-muted)]">{fmtMoney(c.cost_cny, c.cost_usd, currency)}</span>
                                    {c.est_savings_cny > 0 && (
                                      <span className="text-emerald-600 dark:text-emerald-400 font-semibold">
                                        可省 {fmtMoney(c.est_savings_cny, c.est_savings_usd, currency)}
                                      </span>
                                    )}
                                    <button
                                      onClick={() => onCreateTakeover({ projectId: p.project_id, convUid: c.uid, label: c.title })}
                                      className="h-6 px-2 rounded-md text-[10.5px] font-sans font-medium bg-emerald-600 hover:bg-emerald-700 text-white inline-flex items-center gap-1"
                                    >
                                      <Lightning size={10} weight="fill" /> 接手新对话
                                    </button>
                                    <button
                                      onClick={() => onInspectConversation(c.uid)}
                                      className="btn-secondary h-6 px-2 rounded-md text-[10.5px] font-sans"
                                    >
                                      看诊断
                                    </button>
                                    <button
                                      onClick={() => onOpenConversation(c.uid)}
                                      className="btn-secondary h-6 px-2 rounded-md text-[10.5px] font-sans inline-flex items-center gap-1"
                                    >
                                      <ChatCircleText size={11} /> 详情
                                    </button>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {/* Tailored One-Click Prompt */}
                      {p.quick_prompt && (
                        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl px-3 py-2 bg-emerald-500/[0.06] border border-emerald-500/20">
                          <div className="text-[11.5px] text-[var(--ink-secondary)] flex-1 min-w-[200px]">
                            <span className="font-semibold text-emerald-700 dark:text-emerald-400">一键省 Token 提示词：</span>
                            {p.quick_prompt}
                          </div>
                          <button
                            onClick={() => copyPrompt(p.project_id, p.quick_prompt)}
                            className="btn-primary h-7 px-2.5 rounded-lg text-[11px] inline-flex items-center gap-1 shrink-0"
                          >
                            {copiedId === p.project_id ? <Check size={12} /> : <Copy size={12} />}
                            {copiedId === p.project_id ? '已复制' : '复制提示词'}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      ) : (
        /* Top High-Waste Conversations Ranking */
        <div className="surface-card rounded-2xl divide-y divide-[var(--border-subtle)] overflow-hidden">
          {filteredConvs.length === 0 ? (
            <div className="p-8 text-center text-xs text-[var(--ink-muted)]">当前筛选条件下暂无高耗优化项</div>
          ) : (
            filteredConvs.map((c) => {
              const meta = HARNESS_META[normalizeHubHarness(c.harness)];
              return (
                <div key={c.uid} className="p-4 space-y-2 hover:bg-[var(--bg-subtle)]/35 transition">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0 flex-1">
                      <span className={`px-1.5 py-0.5 rounded-md text-[10.5px] font-mono font-bold border shrink-0 ${scoreTone(c.health_score)}`}>
                        {c.health_score}分
                      </span>
                      <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${meta.dotColor}`} />
                      <span className="text-[13px] font-semibold truncate">{c.title}</span>
                      {c.badges.map((b) => (
                        <span key={b} className="px-1.5 py-0.5 rounded-md text-[10px] bg-amber-500/12 text-amber-700 dark:text-amber-300 shrink-0">
                          {b}
                        </span>
                      ))}
                    </div>
                    <div className="flex items-center gap-2 shrink-0 font-mono text-xs">
                      <span className="text-[var(--ink-muted)]">花 {fmtMoney(c.cost_cny, c.cost_usd, currency)}</span>
                      <span className="font-bold text-emerald-600 dark:text-emerald-400">
                        可省 {fmtMoney(c.est_savings_cny, c.est_savings_usd, currency)} (-{c.est_savings_pct}%)
                      </span>
                      <button
                        onClick={() => onCreateTakeover({ projectId: c.project_id, convUid: c.uid, label: c.title })}
                        className="h-7 px-2.5 rounded-lg text-[11px] font-sans font-semibold bg-emerald-600 hover:bg-emerald-700 text-white inline-flex items-center gap-1"
                      >
                        <Lightning size={12} weight="fill" />
                        <span>生成接手新对话</span>
                        {c.takeover_estimate && c.takeover_estimate.saved_tokens_10_turns > 0 && (
                          <span className="font-mono text-[10px] opacity-90">
                            (省 {fmtTokens(c.takeover_estimate.saved_tokens_10_turns)})
                          </span>
                        )}
                      </button>
                      <button
                        onClick={() => onInspectConversation(c.uid)}
                        className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-sans"
                      >
                        追踪轨迹
                      </button>
                      <button
                        onClick={() => onOpenConversation(c.uid)}
                        className="btn-primary h-7 px-2.5 rounded-lg text-[11px] font-sans inline-flex items-center gap-1"
                      >
                        <ChatCircleText size={12} /> 打开会话
                      </button>
                    </div>
                  </div>
                  <div className="text-[11px] text-[var(--ink-muted)] font-mono">
                    {c.project_label} · {c.harness_label} · {c.model || '默认模型'} · {c.api_calls} 次调用 · 上下文 {c.context_used_pct.toFixed(0)}% · 缓存命中 {c.cache_hit_pct.toFixed(0)}%
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-0.5">
                    {c.findings.slice(0, 2).map((f) => (
                      <div key={f.code} className="rounded-lg px-2.5 py-2 bg-[var(--bg-subtle)]/65 text-[11.5px] space-y-0.5">
                        <div className="font-semibold text-[var(--ink-primary)]">{f.title}</div>
                        <div className="text-[var(--ink-secondary)]">{f.action}</div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
