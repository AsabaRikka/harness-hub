import { useMemo, useState } from 'react';
import {
  ArrowRight,
  Broom,
  CaretDown,
  CaretRight,
  CheckCircle,
  FolderSimple,
  MagnifyingGlass,
  ShieldCheck,
  Sparkle,
  Trash,
  WarningCircle,
} from '@phosphor-icons/react';
import {
  fmtBytes,
  hubApi,
  type HubIndex,
  type SlimTidyPreviewResult,
  type SlimTidyProjectPlan,
} from '@/lib/hubApi';
import { SpaceBadge, SpaceSectionHeader, SpaceSwitcher } from '@/components/SpaceFilterBar';
import { classifyProjectSpace, matchesSpaceFilter, type SpaceFilter } from '@/lib/projectSpace';

interface Props {
  hubIndex: HubIndex | null;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}

export function ProjectSlimTidyPanel({ hubIndex, onMutated }: Props) {
  const projects = useMemo(
    () => (hubIndex?.projects || []).filter((p) => p.exists && p.status !== 'quarantined'),
    [hubIndex]
  );

  const [spaceFilter, setSpaceFilter] = useState<SpaceFilter>('active_all');
  const [collapseProj, setCollapseProj] = useState(false);
  const [collapseWork, setCollapseWork] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(
    () => new Set(projects.filter((p) => classifyProjectSpace(p) !== 'inactive').map((p) => p.id))
  );

  // Strategy options
  const [cleanCaches, setCleanCaches] = useState(true);
  const [tidyRootFiles, setTidyRootFiles] = useState(true);
  const [removeEmptyDirs, setRemoveEmptyDirs] = useState(true);
  const [ensureGitignore, setEnsureGitignore] = useState(true);
  const [cleanHeavyDeps, setCleanHeavyDeps] = useState(false);
  const [deleteMode, setDeleteMode] = useState<'trash' | 'permanent'>('trash');

  // Preview & Execution state
  const [preview, setPreview] = useState<SlimTidyPreviewResult | null>(null);
  const [expandedProjIds, setExpandedProjIds] = useState<Record<string, boolean>>({});
  const [scanning, setScanning] = useState(false);
  const [executing, setExecuting] = useState(false);
  const [resultBanner, setResultBanner] = useState<string | null>(null);

  const inactiveCount = useMemo(
    () => projects.filter((p) => classifyProjectSpace(p) === 'inactive').length,
    [projects]
  );

  const visibleProjects = useMemo(
    () => projects.filter((p) => matchesSpaceFilter(classifyProjectSpace(p), spaceFilter)),
    [projects, spaceFilter]
  );

  const planById = useMemo(() => {
    const m = new Map<string, SlimTidyProjectPlan>();
    for (const p of preview?.projects || []) m.set(p.id, p);
    return m;
  }, [preview]);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const runPreview = async () => {
    const ids = Array.from(selectedIds);
    if (!ids.length) return;
    setScanning(true);
    setResultBanner(null);
    try {
      const res = await hubApi.previewSlimTidy({
        project_ids: ids,
        clean_caches: cleanCaches,
        clean_heavy_deps: cleanHeavyDeps,
        tidy_root_files: tidyRootFiles,
        remove_empty_dirs: removeEmptyDirs,
        ensure_gitignore: ensureGitignore,
      });
      setPreview(res);
      // Auto-expand the first actionable project so user immediately sees concrete items
      const firstActionable = res.projects.find((p) => p.action_count > 0);
      if (firstActionable) {
        setExpandedProjIds({ [firstActionable.id]: true });
      }
      const sm = res.summary;
      onMutated(
        `预检完成：${sm.actionable_projects} 个项目可优化（可释放 ${fmtBytes(sm.total_reclaim_bytes)} · 整理 ${sm.total_tidy_moves} 个散落文件）`
      );
    } catch (e: any) {
      onMutated(`预检扫描失败: ${e?.message || e}`);
    } finally {
      setScanning(false);
    }
  };

  const runExecute = async () => {
    const ids = Array.from(selectedIds);
    if (!ids.length) return;
    if (
      cleanHeavyDeps &&
      !window.confirm(
        `你勾选了「清理重量级依赖与构建产物（node_modules / .venv / dist 等）」，清理后对应项目需要重新 npm/pip install 才可运行。确定继续执行吗？`
      )
    ) {
      return;
    }
    if (
      deleteMode === 'permanent' &&
      !window.confirm('当前为「彻底删除」模式，清理的缓存将不可通过回收区恢复。确定继续吗？')
    ) {
      return;
    }
    setExecuting(true);
    setResultBanner(null);
    try {
      const res = await hubApi.executeSlimTidy({
        project_ids: ids,
        clean_caches: cleanCaches,
        clean_heavy_deps: cleanHeavyDeps,
        tidy_root_files: tidyRootFiles,
        remove_empty_dirs: removeEmptyDirs,
        ensure_gitignore: ensureGitignore,
        delete_mode: deleteMode,
      });
      const sm = res.summary;
      const msg =
        `瘦身整理完成：处理 ${sm.projects_processed} 个项目 · 释放 ${fmtBytes(sm.reclaimed_bytes)}（清理 ${sm.cleaned_count} 项）` +
        ` · 归类整理 ${sm.moved_count} 个文件 · 移除 ${sm.empty_removed_count} 个空目录` +
        (sm.gitignore_created_count > 0 ? ` · 补齐 ${sm.gitignore_created_count} 份 .gitignore` : '');
      setResultBanner(msg);
      onMutated(msg, res.op_id, res.index);
      // Re-run preview cleanly so badges show 0 remaining
      const refreshed = await hubApi.previewSlimTidy({
        project_ids: ids,
        clean_caches: cleanCaches,
        clean_heavy_deps: cleanHeavyDeps,
        tidy_root_files: tidyRootFiles,
        remove_empty_dirs: removeEmptyDirs,
        ensure_gitignore: ensureGitignore,
      });
      setPreview(refreshed);
    } catch (e: any) {
      onMutated(`瘦身整理失败: ${e?.message || e}`);
    } finally {
      setExecuting(false);
    }
  };

  const renderProjectRow = (p: any) => {
    const plan = planById.get(p.id);
    const bucket = classifyProjectSpace(p);
    const expanded = Boolean(expandedProjIds[p.id]);
    const hasDetails = Boolean(plan && plan.action_count > 0);

    return (
      <div
        key={p.id}
        className="rounded-xl border border-[var(--border-subtle)]/70 bg-[var(--bg-surface)] overflow-hidden transition"
      >
        <div className="px-3 py-2 flex items-center justify-between gap-3 hover:bg-[var(--bg-subtle)]/55 text-xs transition">
          <div className="flex items-center gap-2.5 min-w-0 flex-1">
            <input
              type="checkbox"
              checked={selectedIds.has(p.id)}
              onChange={() => toggleSelect(p.id)}
              className="shrink-0 cursor-pointer"
            />
            {hasDetails ? (
              <button
                type="button"
                onClick={() => setExpandedProjIds((prev) => ({ ...prev, [p.id]: !prev[p.id] }))}
                className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)] shrink-0"
                title="展开查看具体清理与整理清单"
              >
                {expanded ? <CaretDown size={13} weight="bold" /> : <CaretRight size={13} weight="bold" />}
              </button>
            ) : (
              <span className="w-3 shrink-0" />
            )}
            <SpaceBadge bucket={bucket} />
            <div
              className="min-w-0 flex-1 cursor-pointer"
              onClick={() =>
                hasDetails
                  ? setExpandedProjIds((prev) => ({ ...prev, [p.id]: !prev[p.id] }))
                  : toggleSelect(p.id)
              }
            >
              <div className="font-medium truncate">{p.display_name || p.folder_name}</div>
              <div className="font-mono text-[10.5px] text-[var(--ink-muted)] truncate">{p.path}</div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0 flex-wrap justify-end">
            {!plan ? (
              <span className="text-[11px] text-[var(--ink-muted)]">未预检</span>
            ) : plan.action_count === 0 ? (
              <span className="text-[10.5px] px-2 py-0.5 rounded-md bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 font-medium inline-flex items-center gap-1">
                <CheckCircle size={11} weight="fill" /> 已很整洁
              </span>
            ) : (
              <>
                {plan.reclaim_bytes > 0 && (
                  <span className="text-[10.5px] font-mono px-2 py-0.5 rounded-md bg-amber-500/12 text-amber-700 dark:text-amber-300 font-semibold">
                    可释放 {fmtBytes(plan.reclaim_bytes)}
                  </span>
                )}
                {plan.cache_items.length + plan.heavy_items.length > 0 && (
                  <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-md bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
                    清 {plan.cache_items.length + plan.heavy_items.length} 项
                  </span>
                )}
                {plan.tidy_moves.length > 0 && (
                  <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-md bg-sky-500/12 text-sky-700 dark:text-sky-300">
                    整理 {plan.tidy_moves.length} 文件
                  </span>
                )}
                {plan.empty_dirs.length > 0 && (
                  <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-md bg-[var(--bg-subtle)] text-[var(--ink-muted)]">
                    {plan.empty_dirs.length} 空目录
                  </span>
                )}
                {plan.needs_gitignore && (
                  <span className="text-[10.5px] font-mono px-1.5 py-0.5 rounded-md bg-indigo-500/12 text-indigo-700 dark:text-indigo-300">
                    +.gitignore
                  </span>
                )}
              </>
            )}
          </div>
        </div>

        {/* Expanded Per-Project Concrete Plan Preview */}
        {expanded && plan && hasDetails && (
          <div className="px-4 py-3 border-t border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 space-y-2.5 text-[11px]">
            {plan.tidy_moves.length > 0 && (
              <div className="space-y-1">
                <div className="font-semibold text-sky-700 dark:text-sky-300 flex items-center gap-1">
                  <FolderSimple size={12} weight="duotone" /> 根目录散落文件归类（{plan.tidy_moves.length}）
                </div>
                <div className="space-y-1 pl-3">
                  {plan.tidy_moves.slice(0, 12).map((mv) => (
                    <div key={mv.src} className="flex items-center gap-1.5 font-mono text-[10.5px] text-[var(--ink-secondary)]">
                      <span className="truncate max-w-[200px]">{mv.rel_src}</span>
                      <ArrowRight size={10} className="shrink-0 text-[var(--ink-muted)]" />
                      <span className="text-sky-700 dark:text-sky-300 truncate">{mv.rel_dst}</span>
                      <span className="text-[10px] font-sans text-[var(--ink-muted)] ml-auto shrink-0">{mv.reason}</span>
                    </div>
                  ))}
                  {plan.tidy_moves.length > 12 && (
                    <div className="text-[10px] text-[var(--ink-muted)]">… 其余 {plan.tidy_moves.length - 12} 个文件</div>
                  )}
                </div>
              </div>
            )}

            {plan.cache_items.length > 0 && (
              <div className="space-y-1">
                <div className="font-semibold text-amber-700 dark:text-amber-300 flex items-center gap-1">
                  <Broom size={12} weight="duotone" /> 冗余缓存与临时垃圾（{plan.cache_items.length} · {fmtBytes(plan.cache_bytes)}）
                </div>
                <div className="space-y-0.5 pl-3">
                  {plan.cache_items.slice(0, 8).map((ci) => (
                    <div key={ci.path} className="flex items-center justify-between gap-2 font-mono text-[10.5px] text-[var(--ink-muted)]">
                      <span className="truncate">{ci.rel}</span>
                      <span className="shrink-0">{fmtBytes(ci.bytes)}</span>
                    </div>
                  ))}
                  {plan.cache_items.length > 8 && (
                    <div className="text-[10px] text-[var(--ink-muted)]">… 其余 {plan.cache_items.length - 8} 项</div>
                  )}
                </div>
              </div>
            )}

            {plan.heavy_items.length > 0 && (
              <div className="space-y-1">
                <div className="font-semibold text-rose-600 dark:text-rose-400 flex items-center gap-1">
                  <Trash size={12} weight="duotone" /> 重量级依赖 / 构建产物（{plan.heavy_items.length} · {fmtBytes(plan.heavy_bytes)}）
                </div>
                <div className="space-y-0.5 pl-3">
                  {plan.heavy_items.slice(0, 8).map((hi) => (
                    <div key={hi.path} className="flex items-center justify-between gap-2 font-mono text-[10.5px] text-[var(--ink-secondary)]">
                      <span className="truncate">{hi.rel}</span>
                      <span className="shrink-0 font-semibold">{fmtBytes(hi.bytes)}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {plan.empty_dirs.length > 0 && (
              <div className="text-[10.5px] text-[var(--ink-muted)]">
                将移除空目录（{plan.empty_dirs.length}）：<span className="font-mono">{plan.empty_dirs.slice(0, 6).join(', ')}</span>
                {plan.empty_dirs.length > 6 ? ' …' : ''}
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {/* Top Strategy & Execution Card */}
      <div className="surface-card rounded-2xl p-5 space-y-4 text-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold flex items-center gap-2">
              <Broom size={16} weight="duotone" className="text-[var(--accent)]" />
              <span>一键瘦身并整理项目文件</span>
            </h3>
            <p className="text-[11.5px] text-[var(--ink-muted)] mt-0.5">
              清理缓存垃圾、归类根目录散落非代码文件、清除空目录并补齐 .gitignore——绝不触碰源码与配置文件，默认安全移入回收区支持一键回滚。
            </p>
          </div>

          {/* Safety Mode Switch */}
          <div className="inline-flex p-0.5 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-[11px]">
            <button
              type="button"
              onClick={() => setDeleteMode('trash')}
              className={`px-2.5 py-1 rounded-lg inline-flex items-center gap-1 transition ${
                deleteMode === 'trash'
                  ? 'bg-[var(--bg-surface)] text-emerald-700 dark:text-emerald-300 font-semibold shadow-2xs'
                  : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
              }`}
            >
              <ShieldCheck size={12} weight="fill" /> 安全回收区（可回滚）
            </button>
            <button
              type="button"
              onClick={() => setDeleteMode('permanent')}
              className={`px-2.5 py-1 rounded-lg inline-flex items-center gap-1 transition ${
                deleteMode === 'permanent'
                  ? 'bg-[var(--bg-surface)] text-rose-600 dark:text-rose-400 font-semibold shadow-2xs'
                  : 'text-[var(--ink-muted)] hover:text-[var(--ink-primary)]'
              }`}
            >
              <Trash size={12} /> 彻底删除
            </button>
          </div>
        </div>

        {/* 4 Strategy Checkboxes Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
          <label className="rounded-xl px-3.5 py-2.5 bg-[var(--bg-subtle)]/55 border border-[var(--border-subtle)] flex items-start gap-2.5 cursor-pointer hover:border-[var(--border-strong)] transition">
            <input
              type="checkbox"
              checked={cleanCaches}
              onChange={(e) => setCleanCaches(e.target.checked)}
              className="mt-0.5"
            />
            <div>
              <div className="font-semibold text-[var(--ink-primary)]">清理冗余缓存与临时垃圾</div>
              <div className="text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                __pycache__ / .vite / .turbo / .pytest_cache / .DS_Store / Thumbs.db / *.tmp / *.bak
              </div>
            </div>
          </label>

          <label className="rounded-xl px-3.5 py-2.5 bg-[var(--bg-subtle)]/55 border border-[var(--border-subtle)] flex items-start gap-2.5 cursor-pointer hover:border-[var(--border-strong)] transition">
            <input
              type="checkbox"
              checked={tidyRootFiles}
              onChange={(e) => setTidyRootFiles(e.target.checked)}
              className="mt-0.5"
            />
            <div>
              <div className="font-semibold text-[var(--ink-primary)]">整理根目录散落非代码文件</div>
              <div className="text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                零散文档→docs/、截图→assets/images/、音视频→assets/media/、压缩包→archive/、日志→logs/（绝不动代码/README/配置）
              </div>
            </div>
          </label>

          <label className="rounded-xl px-3.5 py-2.5 bg-[var(--bg-subtle)]/55 border border-[var(--border-subtle)] flex items-start gap-2.5 cursor-pointer hover:border-[var(--border-strong)] transition">
            <input
              type="checkbox"
              checked={removeEmptyDirs && ensureGitignore}
              onChange={(e) => {
                setRemoveEmptyDirs(e.target.checked);
                setEnsureGitignore(e.target.checked);
              }}
              className="mt-0.5"
            />
            <div>
              <div className="font-semibold text-[var(--ink-primary)]">移除空目录 & 补齐标准 .gitignore</div>
              <div className="text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                清除无用空文件夹，并为缺失 .gitignore 的代码仓库自动补齐防膨胀规则
              </div>
            </div>
          </label>

          <label
            className={`rounded-xl px-3.5 py-2.5 border flex items-start gap-2.5 cursor-pointer transition ${
              cleanHeavyDeps
                ? 'bg-amber-500/[0.08] border-amber-500/35'
                : 'bg-[var(--bg-subtle)]/55 border-[var(--border-subtle)] hover:border-[var(--border-strong)]'
            }`}
          >
            <input
              type="checkbox"
              checked={cleanHeavyDeps}
              onChange={(e) => setCleanHeavyDeps(e.target.checked)}
              className="mt-0.5"
            />
            <div>
              <div className="font-semibold text-[var(--ink-primary)] flex items-center gap-1.5">
                <span>深度瘦身：清理重量级依赖与构建产物</span>
                <span className="text-[10px] px-1.5 py-0.2 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 font-medium">
                  适合休眠项目
                </span>
              </div>
              <div className="text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                node_modules / .venv / dist / build / target（可省 GB 级空间，后续按需 npm/pip install 恢复）
              </div>
            </div>
          </label>
        </div>

        {/* Selection & Action Bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-[var(--border-subtle)]">
          <div className="flex flex-wrap items-center gap-2">
            <SpaceSwitcher variant="toolbar" value={spaceFilter} onChange={setSpaceFilter} inactiveCount={inactiveCount} />
            <div className="flex items-center gap-1.5">
              <button
                onClick={() =>
                  setSelectedIds(new Set(projects.filter((p) => classifyProjectSpace(p) !== 'inactive').map((p) => p.id)))
                }
                className="btn-secondary h-7 px-2.5 rounded-lg"
              >
                选活跃
              </button>
              <button
                onClick={() =>
                  setSelectedIds(new Set(projects.filter((p) => classifyProjectSpace(p) === 'inactive').map((p) => p.id)))
                }
                className="btn-secondary h-7 px-2.5 rounded-lg"
              >
                选休眠 ({inactiveCount})
              </button>
              <button
                onClick={() =>
                  setSelectedIds((prev) => {
                    const next = new Set(prev);
                    visibleProjects.forEach((p) => next.add(p.id));
                    return next;
                  })
                }
                className="btn-secondary h-7 px-2.5 rounded-lg"
              >
                全选当前区
              </button>
              <button onClick={() => setSelectedIds(new Set())} className="btn-secondary h-7 px-2.5 rounded-lg">
                清空
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              disabled={scanning || executing || selectedIds.size === 0}
              onClick={runPreview}
              className="btn-secondary h-8 px-3 rounded-xl font-medium inline-flex items-center gap-1.5 disabled:opacity-45"
            >
              <MagnifyingGlass size={13} />
              <span>{scanning ? '正在扫描预检…' : `预检瘦身方案（${selectedIds.size}）`}</span>
            </button>
            <button
              disabled={scanning || executing || selectedIds.size === 0}
              onClick={runExecute}
              className="btn-primary h-8 px-4 rounded-xl font-semibold inline-flex items-center gap-1.5 shadow-sm disabled:opacity-45"
            >
              <Sparkle size={13} weight="fill" />
              <span>{executing ? '正在瘦身整理…' : `一键瘦身并整理（${selectedIds.size}）`}</span>
            </button>
          </div>
        </div>

        {/* Preview KPI Summary Banner */}
        {preview && (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <div className="rounded-xl px-3 py-2 bg-amber-500/[0.08] border border-amber-500/25">
              <div className="text-[10.5px] text-amber-700 dark:text-amber-300">预计可释放空间</div>
              <div className="text-sm font-bold font-mono text-amber-700 dark:text-amber-300 mt-0.5">
                {fmtBytes(preview.summary.total_reclaim_bytes)}
              </div>
            </div>
            <div className="rounded-xl px-3 py-2 bg-[var(--bg-subtle)]/70 border border-[var(--border-subtle)]">
              <div className="text-[10.5px] text-[var(--ink-muted)]">冗余缓存 / 依赖项</div>
              <div className="text-sm font-bold font-mono mt-0.5">
                {preview.summary.total_cache_items + preview.summary.total_heavy_items} 项
              </div>
            </div>
            <div className="rounded-xl px-3 py-2 bg-sky-500/[0.08] border border-sky-500/25">
              <div className="text-[10.5px] text-sky-700 dark:text-sky-300">待归类散落文件</div>
              <div className="text-sm font-bold font-mono text-sky-700 dark:text-sky-300 mt-0.5">
                {preview.summary.total_tidy_moves} 个
              </div>
            </div>
            <div className="rounded-xl px-3 py-2 bg-[var(--bg-subtle)]/70 border border-[var(--border-subtle)]">
              <div className="text-[10.5px] text-[var(--ink-muted)]">空目录 / 缺 .gitignore</div>
              <div className="text-sm font-bold font-mono mt-0.5">
                {preview.summary.total_empty_dirs} 空 · {preview.summary.total_gitignore_adds} 份
              </div>
            </div>
          </div>
        )}

        {resultBanner && (
          <div className="rounded-xl px-3.5 py-2.5 bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 dark:text-emerald-200 flex items-center gap-2 font-medium">
            <CheckCircle size={15} weight="fill" className="text-emerald-500 shrink-0" />
            <span>{resultBanner}</span>
          </div>
        )}

        {cleanHeavyDeps && (
          <div className="rounded-xl px-3.5 py-2 bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 flex items-center gap-2 text-[11px]">
            <WarningCircle size={14} weight="fill" className="text-amber-500 shrink-0" />
            <span>已开启深度依赖清理：建议先点「预检瘦身方案」确认列表，或点击「选休眠」专门为休眠冷库项目大幅瘦身。</span>
          </div>
        )}
      </div>

      {/* Project List with Expandable Per-Project Preview */}
      <div className="surface-card rounded-2xl p-2.5 space-y-2 max-h-[460px] overflow-y-auto">
        {visibleProjects.length === 0 ? (
          <div className="py-10 text-center text-xs text-[var(--ink-muted)]">当前空间没有项目</div>
        ) : spaceFilter === 'active_all' ? (
          (() => {
            const projList = visibleProjects.filter((p) => classifyProjectSpace(p) === 'project');
            const workList = visibleProjects.filter((p) => classifyProjectSpace(p) === 'working');
            return (
              <>
                {projList.length > 0 && (
                  <div className="space-y-1">
                    <SpaceSectionHeader
                      bucket="project"
                      count={projList.length}
                      collapsed={collapseProj}
                      onToggle={() => setCollapseProj((v) => !v)}
                    />
                    {!collapseProj && <div className="space-y-1">{projList.map(renderProjectRow)}</div>}
                  </div>
                )}
                {workList.length > 0 && (
                  <div className="space-y-1">
                    <SpaceSectionHeader
                      bucket="working"
                      count={workList.length}
                      collapsed={collapseWork}
                      onToggle={() => setCollapseWork((v) => !v)}
                    />
                    {!collapseWork && <div className="space-y-1">{workList.map(renderProjectRow)}</div>}
                  </div>
                )}
              </>
            );
          })()
        ) : (
          <div className="space-y-1">{visibleProjects.map(renderProjectRow)}</div>
        )}
      </div>
    </div>
  );
}
