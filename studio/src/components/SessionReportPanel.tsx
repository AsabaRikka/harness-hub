import { useState } from 'react';
import {
  CaretDown,
  CaretRight,
  Check,
  CheckCircle,
  ClipboardText,
  Copy,
  DownloadSimple,
  Eye,
  FileCode,
  FloppyDisk,
  GitCommit,
  ListChecks,
  PencilSimple,
  Sparkle,
  TerminalWindow,
} from '@phosphor-icons/react';
import type { SessionReportResult } from '@/lib/hubApi';
import { MarkdownView } from '@/components/MarkdownView';

interface Props {
  report: SessionReportResult | null;
  loading: boolean;
  writing?: boolean;
  canWriteToProject?: boolean;
  onGenerate: () => void;
  onWriteToProject?: () => void;
  onNotify: (msg: string) => void;
}

export function SessionReportPanel({
  report,
  loading,
  writing = false,
  canWriteToProject = false,
  onGenerate,
  onWriteToProject,
  onNotify,
}: Props) {
  const [viewTab, setViewTab] = useState<'brief' | 'details' | 'markdown' | 'edit'>('brief');
  const [expandedPrompts, setExpandedPrompts] = useState<Record<number, boolean>>({});
  const [draftMd, setDraftMd] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const activeMd = draftMd !== null ? draftMd : report?.markdown || '';

  const copyText = async (key: string, text: string, label: string) => {
    if (!text.trim()) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      onNotify(`已复制${label}`);
      setTimeout(() => setCopiedKey((c) => (c === key ? null : c)), 1500);
    } catch {
      onNotify('复制失败');
    }
  };

  const downloadMd = () => {
    if (!activeMd.trim() || !report) return;
    const slug = (report.conversation.title || 'session-summary').replace(/[<>:"/\\|?*\s]+/g, '_').slice(0, 40);
    const blob = new Blob([activeMd], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `会话总结_${slug}.md`;
    a.click();
    URL.revokeObjectURL(url);
    onNotify('已下载会话总结 (.md)');
  };

  if (loading) {
    return (
      <div className="p-6 space-y-3">
        <div className="h-14 rounded-xl bg-[var(--bg-subtle)]/75 animate-pulse" />
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <div className="h-24 rounded-xl bg-[var(--bg-subtle)]/55 animate-pulse" />
          <div className="h-24 rounded-xl bg-[var(--bg-subtle)]/55 animate-pulse" />
        </div>
      </div>
    );
  }

  if (!report) {
    return (
      <div className="px-6 py-12 text-center space-y-3">
        <div className="w-10 h-10 rounded-2xl mx-auto bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 flex items-center justify-center">
          <ClipboardText size={20} weight="duotone" />
        </div>
        <div className="space-y-1">
          <div className="text-xs font-semibold text-[var(--ink-primary)]">一键生成 15 秒速览「会话总结」</div>
          <p className="text-[11.5px] text-[var(--ink-muted)] max-w-md mx-auto leading-relaxed">
            提炼为一屏可读的极简总结：一句话结论、核心做了哪几件事、关键产出成果与最值得复用的 3~5 条好提示词（完整时间线与文件清单自动收纳在明细页，不刷屏）。
          </p>
        </div>
        <button
          onClick={onGenerate}
          className="btn-primary h-8 px-4 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5"
        >
          <Sparkle size={13} weight="fill" />
          <span>一键总结本会话</span>
        </button>
      </div>
    );
  }

  const { stats, executive_summary: exec, tasks_timeline, useful_prompts, deliverables, git_commits } = report;
  const topPrompts = exec?.top_prompts || useful_prompts.slice(0, 5);

  return (
    <div className="space-y-3.5">
      {/* Compact Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-[var(--border-subtle)]">
        <div className="inline-flex p-0.5 rounded-lg bg-[var(--bg-subtle)] text-[11px]">
          <button
            onClick={() => setViewTab('brief')}
            className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
              viewTab === 'brief'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <Sparkle size={12} weight="fill" /> 速览总结
          </button>
          <button
            onClick={() => setViewTab('details')}
            className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
              viewTab === 'details'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <ListChecks size={12} /> 完整明细 ({tasks_timeline.length}轮 · {stats.files_count}文件)
          </button>
          <button
            onClick={() => setViewTab('markdown')}
            className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
              viewTab === 'markdown'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <Eye size={12} /> Markdown
          </button>
          <button
            onClick={() => {
              if (draftMd === null) setDraftMd(report.markdown);
              setViewTab('edit');
            }}
            className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
              viewTab === 'edit'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] font-semibold shadow-2xs'
                : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <PencilSimple size={12} /> 编辑
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {canWriteToProject && onWriteToProject && (
            <button
              disabled={writing}
              onClick={onWriteToProject}
              className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-medium inline-flex items-center gap-1"
              title="保存到项目 .harness/reports/ 目录"
            >
              <FloppyDisk size={12} />
              <span>{writing ? '保存中…' : '存到项目'}</span>
            </button>
          )}
          <button
            onClick={downloadMd}
            className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] font-medium inline-flex items-center gap-1"
          >
            <DownloadSimple size={12} /> 下载
          </button>
          <button
            onClick={() => copyText('full_md', activeMd, '会话总结 Markdown')}
            className="btn-primary h-7 px-2.5 rounded-lg text-[11px] font-semibold inline-flex items-center gap-1"
          >
            {copiedKey === 'full_md' ? <Check size={12} /> : <Copy size={12} />}
            <span>{copiedKey === 'full_md' ? '已复制' : '复制总结'}</span>
          </button>
        </div>
      </div>

      {viewTab === 'markdown' ? (
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 max-h-[500px] overflow-y-auto">
          <MarkdownView content={activeMd} compact />
        </div>
      ) : viewTab === 'edit' ? (
        <textarea
          rows={16}
          value={activeMd}
          onChange={(e) => setDraftMd(e.target.value)}
          className="w-full p-3.5 rounded-xl border border-[var(--border-subtle)] font-mono text-[12px] leading-relaxed bg-[var(--bg-canvas)] text-[var(--ink-primary)] outline-none resize-y"
        />
      ) : viewTab === 'brief' ? (
        /* ============================================================== */
        /* 1-SCREEN EXECUTIVE HUMAN SUMMARY (15-SECOND READ!)             */
        /* ============================================================== */
        <div className="space-y-3.5">
          {/* 1. One-Liner Executive TL;DR */}
          <div className="rounded-2xl p-4 bg-gradient-to-br from-indigo-500/[0.08] via-sky-500/[0.04] to-transparent border border-indigo-500/20 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-bold uppercase tracking-wide text-indigo-700 dark:text-indigo-300 inline-flex items-center gap-1.5">
                <Sparkle size={13} weight="fill" /> 一句话看懂这个会话
              </span>
              <span className="text-[10.5px] font-mono text-[var(--ink-muted)]">
                {stats.user_turns} 轮协作 · {stats.files_count} 文件 · {stats.tool_steps} 步操作
              </span>
            </div>
            <p className="text-[13px] font-medium text-[var(--ink-primary)] leading-relaxed">
              {exec?.one_liner || `围绕「${report.conversation.title}」进行了 ${stats.user_turns} 轮协作与迭代。`}
            </p>
          </div>

          {/* 2. Two-Column Core Themes + Key Deliverables */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {/* Core Themes (3-4 clean cards, NOT 24 raw turns!) */}
            <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2.5">
              <div className="text-xs font-bold text-[var(--ink-primary)] flex items-center gap-1.5">
                <ListChecks size={14} weight="duotone" className="text-sky-600 dark:text-sky-400" />
                <span>核心做了哪几件事</span>
              </div>
              <div className="space-y-2">
                {(exec?.key_themes || []).length === 0 ? (
                  <div className="text-xs text-[var(--ink-muted)]">本次会话以问答探索为主</div>
                ) : (
                  (exec?.key_themes || []).map((th, i) => (
                    <div key={i} className="rounded-lg px-3 py-2 bg-[var(--bg-subtle)]/55 space-y-0.5">
                      <div className="text-xs font-semibold text-[var(--ink-primary)]">
                        {i + 1}. {th.title}
                      </div>
                      <div className="text-[11.5px] text-[var(--ink-secondary)] leading-snug">{th.desc}</div>
                    </div>
                  ))
                )}
              </div>
            </section>

            {/* Key Deliverables (4-6 clean shipped results) */}
            <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2.5">
              <div className="text-xs font-bold text-[var(--ink-primary)] flex items-center gap-1.5">
                <CheckCircle size={14} weight="duotone" className="text-emerald-600 dark:text-emerald-400" />
                <span>产出了什么成果</span>
              </div>
              <ul className="space-y-1.5">
                {(exec?.highlights || []).length === 0 ? (
                  <li className="text-xs text-[var(--ink-muted)]">本次会话未产生直接落盘文件</li>
                ) : (
                  (exec?.highlights || []).map((h, i) => (
                    <li key={i} className="flex items-start gap-2 text-[11.5px] text-[var(--ink-secondary)] leading-snug">
                      <span className="text-emerald-500 font-bold mt-0.5 shrink-0">✓</span>
                      <span>{h}</span>
                    </li>
                  ))
                )}
              </ul>
              {exec?.next_steps && exec.next_steps.length > 0 && (
                <div className="pt-2 mt-2 border-t border-[var(--border-subtle)]/70 space-y-1">
                  {exec.next_steps.map((ns, i) => (
                    <div key={i} className="text-[11px] text-[var(--ink-muted)]">
                      • {ns}
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          {/* 3. Top 3-5 Useful Reusable Prompts (Compact 1-line title, click to expand full prompt) */}
          <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-[var(--ink-primary)] inline-flex items-center gap-1.5">
                <Sparkle size={14} weight="duotone" className="text-indigo-600 dark:text-indigo-400" />
                <span>最值得复用的好提示词（{topPrompts.length} 条）</span>
              </span>
              <span className="text-[10.5px] text-[var(--ink-muted)]">点击标题展开原文 · 右侧一键复制</span>
            </div>
            {topPrompts.length === 0 ? (
              <div className="text-xs text-[var(--ink-muted)] py-2">本会话多为简短口令，暂无长篇模板提示词</div>
            ) : (
              <div className="divide-y divide-[var(--border-subtle)]/60">
                {topPrompts.map((p, idx) => {
                  const open = Boolean(expandedPrompts[idx]);
                  const ck = `top-p-${idx}`;
                  return (
                    <div key={ck} className="py-2 first:pt-1 last:pb-0">
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => setExpandedPrompts((prev) => ({ ...prev, [idx]: !prev[idx] }))}
                          className="flex items-center gap-2 min-w-0 flex-1 text-left group"
                        >
                          <span className="text-[var(--ink-muted)] shrink-0">
                            {open ? <CaretDown size={11} weight="bold" /> : <CaretRight size={11} weight="bold" />}
                          </span>
                          <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 shrink-0">
                            {p.category}
                          </span>
                          <span className="text-xs font-medium text-[var(--ink-primary)] group-hover:text-[var(--accent)] truncate">
                            {p.title || p.prompt.slice(0, 32)}
                          </span>
                        </button>
                        <button
                          onClick={() => copyText(ck, p.full_prompt || p.prompt, '该条提示词')}
                          className="h-6 px-2 rounded-md text-[10.5px] font-medium bg-[var(--bg-subtle)] text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] inline-flex items-center gap-1 shrink-0"
                        >
                          {copiedKey === ck ? <Check size={11} className="text-emerald-500" /> : <Copy size={11} />}
                          <span>{copiedKey === ck ? '已复制' : '复制'}</span>
                        </button>
                      </div>
                      {open && (
                        <pre className="mt-2 ml-5 p-2.5 rounded-lg bg-[var(--bg-subtle)]/65 text-[11.5px] text-[var(--ink-secondary)] whitespace-pre-wrap break-words font-sans leading-relaxed">
                          {p.prompt}
                        </pre>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      ) : (
        /* ============================================================== */
        /* SECONDARY TAB: FULL DETAILS ARCHIVE (Timeline / Files / Git)   */
        /* ============================================================== */
        <div className="space-y-3.5 max-h-[480px] overflow-y-auto pr-1">
          {/* Timeline */}
          <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-hidden">
            <div className="px-3.5 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)]/45 text-xs font-semibold">
              逐轮交互时间线（{tasks_timeline.length}）
            </div>
            <div className="divide-y divide-[var(--border-subtle)]/60">
              {tasks_timeline.map((step, i) => (
                <div key={i} className="px-3.5 py-2 space-y-0.5 text-xs">
                  <div className="font-medium text-[var(--ink-primary)]">
                    <span className="font-mono text-[10.5px] text-[var(--ink-muted)] mr-1.5">#{step.turn}</span>
                    {step.request}
                  </div>
                  <div className="text-[11px] text-[var(--ink-secondary)] pl-5">→ {step.outcome}</div>
                </div>
              ))}
            </div>
          </section>

          {/* Files */}
          {Object.keys(deliverables.file_groups).length > 0 && (
            <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2">
              <div className="text-xs font-semibold inline-flex items-center gap-1.5">
                <FileCode size={13} /> 涉及文件分类（{deliverables.files_total}）
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {Object.entries(deliverables.file_groups).map(([grp, files]) => (
                  <div key={grp} className="rounded-lg p-2.5 bg-[var(--bg-subtle)]/50">
                    <div className="text-[11px] font-semibold mb-1">
                      {grp} ({files.length})
                    </div>
                    <div className="space-y-0.5 max-h-[100px] overflow-y-auto">
                      {files.slice(0, 8).map((fp) => (
                        <div key={fp} className="text-[10.5px] font-mono text-[var(--ink-muted)] truncate" title={fp}>
                          {fp}
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Commands & Git */}
          {(deliverables.commands.length > 0 || git_commits.length > 0) && (
            <section className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2">
              {git_commits.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[11px] font-semibold text-[var(--ink-muted)] inline-flex items-center gap-1">
                    <GitCommit size={12} /> 关联项目近期提交
                  </div>
                  {git_commits.slice(0, 6).map((c) => (
                    <div key={c.hash} className="flex items-center gap-2 text-[11px]">
                      <span className="font-mono px-1.5 py-0.5 rounded bg-[var(--bg-subtle)] text-[var(--accent)]">
                        {c.hash}
                      </span>
                      <span className="truncate text-[var(--ink-secondary)]">{c.subject}</span>
                      <span className="text-[10px] font-mono text-[var(--ink-muted)] ml-auto shrink-0">{c.date}</span>
                    </div>
                  ))}
                </div>
              )}
              {deliverables.commands.length > 0 && (
                <div className="space-y-1 pt-1">
                  <div className="text-[11px] font-semibold text-[var(--ink-muted)] inline-flex items-center gap-1">
                    <TerminalWindow size={12} /> 关键验证命令
                  </div>
                  {deliverables.commands.slice(0, 5).map((cmd, idx) => (
                    <div key={idx} className="text-[10.5px] font-mono px-2 py-1 rounded bg-[var(--bg-subtle)]/65 truncate">
                      {cmd}
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  );
}
