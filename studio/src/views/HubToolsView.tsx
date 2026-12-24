import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowCounterClockwise,
  ArrowsClockwise,
  Broom,
  ClockCounterClockwise,
  Copy,
  DownloadSimple,
  FolderSimpleUser,
  ArrowsLeftRight,
  Brain,
  ShieldWarning,
  Sliders,
  Trash,
  X,
} from '@phosphor-icons/react';
import { fmtBytes, fmtRelTime, hubApi, normalizeHubHarness, type HubIndex, type JournalOp } from '@/lib/hubApi';
import { HARNESS_META } from '@/lib/format';
import { SpaceBadge, SpaceSectionHeader, SpaceSwitcher } from '@/components/SpaceFilterBar';
import { classifyProjectSpace, matchesSpaceFilter, type SpaceFilter } from '@/lib/projectSpace';
import { ProjectSlimTidyPanel } from '@/views/tools/ProjectSlimTidyPanel';

/* ============================================================================
 * 1. ConsolidateView (项目智能分类整合)
 * ========================================================================== */
export function ConsolidateView({
  onMutated,
}: {
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [batchModal, setBatchModal] = useState<{ keyword: string; projects: any[] } | null>(null);
  const [targetParent, setTargetParent] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await hubApi.getConsolidation());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const applyAllCollections = async () => {
    try {
      const res = await hubApi.applyConsolidation({ action: 'apply_collections' });
      onMutated(`已将 ${res.updated_count} 个项目自动归入虚拟合集`, res.op_id, res.index);
      load();
    } catch (e: any) {
      onMutated(`操作失败: ${e?.message || e}`);
    }
  };

  const assignGroup = async (keyword: string, ids: string[]) => {
    try {
      const res = await hubApi.applyConsolidation({
        action: 'assign_collection',
        collection: `${keyword} 合集`,
        project_ids: ids,
      });
      onMutated(`已归入「${keyword} 合集」`, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`操作失败: ${e?.message || e}`);
    }
  };

  const archiveEmpty = async (ids: string[]) => {
    try {
      const res = await hubApi.applyConsolidation({ action: 'archive_empty', project_ids: ids });
      onMutated(`已将 ${res.archived_count} 个空目录标记为已归档`, res.op_id, res.index);
      load();
    } catch (e: any) {
      onMutated(`操作失败: ${e?.message || e}`);
    }
  };

  const submitBatchMove = async () => {
    if (!batchModal || !targetParent.trim()) return;
    try {
      const res = await hubApi.applyConsolidation({
        action: 'batch_relocate',
        target_parent: targetParent.trim(),
        project_ids: batchModal.projects.map((p) => p.id),
      });
      setBatchModal(null);
      onMutated(`已安全移动 ${res.moved_count} 个项目并同步三端路径`, res.op_id, res.index);
      load();
    } catch (e: any) {
      onMutated(`批量移动失败: ${e?.message || e}`);
    }
  };

  if (loading) return <div className="py-12 text-center text-sm text-[var(--ink-muted)]">正在聚类分析项目…</div>;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs text-[var(--ink-muted)]">
          已聚类 <strong>{data?.summary?.total_clusters ?? 0}</strong> 个主题组 · 检测到{' '}
          <strong>{data?.summary?.similar_group_count ?? 0}</strong> 组分散同主题项目 ·{' '}
          <strong>{data?.summary?.empty_count ?? 0}</strong> 个空目录
        </div>
        <div className="flex items-center gap-2">
          <button onClick={load} className="btn-secondary h-8 px-3 rounded-xl text-xs inline-flex items-center gap-1">
            <ArrowsClockwise size={13} /> 重新分析
          </button>
          <button onClick={applyAllCollections} className="btn-primary h-8 px-3.5 rounded-xl text-xs font-medium">
            一键按主题归入虚拟合集
          </button>
        </div>
      </div>

      {/* Similar groups */}
      {data?.similar_groups?.length > 0 && (
        <div className="surface-card rounded-2xl p-5 space-y-3">
          <div>
            <h3 className="text-sm font-semibold">分散的同主题项目（建议整合）</h3>
            <p className="text-xs text-[var(--ink-muted)] mt-0.5">可一键归入虚拟合集（零磁盘风险），或批量移至同一父目录并自动同步三端数据库路径（均可回滚）。</p>
          </div>
          <div className="space-y-2.5">
            {data.similar_groups.map((g: any) => (
              <div key={g.keyword} className="surface-subtle rounded-xl p-3.5 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold">「{g.keyword}」相关项目（{g.count} 个）</span>
                  <div className="flex gap-1.5">
                    <button onClick={() => assignGroup(g.keyword, g.projects.map((p: any) => p.id))} className="btn-secondary h-7 px-2.5 rounded-lg text-[11px]">
                      归入合集
                    </button>
                    <button
                      onClick={() => {
                        setTargetParent(`E:\\Harness\\Working Directory\\${g.keyword}`);
                        setBatchModal({ keyword: g.keyword, projects: g.projects });
                      }}
                      className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] inline-flex items-center gap-1"
                    >
                      <FolderSimpleUser size={12} /> 批量移动并同步路径
                    </button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {g.projects.map((p: any) => (
                    <span key={p.id} className="px-2 py-1 rounded-lg text-[11.5px] bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--ink-secondary)]">
                      {p.display_name} <span className="font-mono text-[10.5px] text-[var(--ink-muted)]">({p.folder_name})</span>
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Empty folders */}
      {data?.empty_projects?.length > 0 && (
        <div className="surface-card rounded-2xl p-5 space-y-2.5">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold">空目录 / 无对话项目（{data.empty_projects.length}）</h3>
              <p className="text-xs text-[var(--ink-muted)]">0 顶层文件且 0 对话记录</p>
            </div>
            <button onClick={() => archiveEmpty(data.empty_projects.map((p: any) => p.id))} className="btn-secondary h-8 px-3 rounded-xl text-xs">
              一键全部标记归档
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {data.empty_projects.map((p: any) => (
              <span key={p.id} className="px-2.5 py-1 rounded-lg text-xs font-mono bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
                {p.root_group} / {p.folder_name}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Theme clusters */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
        {(data?.clusters || []).map((cl: any) => (
          <div key={cl.id} className="surface-card rounded-2xl p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold">{cl.title}</span>
              <span className="text-xs font-mono text-[var(--ink-muted)]">
                {cl.count} 项目 · {cl.total_conversations} 对话
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {cl.projects.slice(0, 18).map((p: any) => (
                <span key={p.id} className="px-2 py-0.5 rounded-md text-[11.5px] bg-[var(--bg-subtle)] text-[var(--ink-secondary)]">
                  {p.display_name} ({p.conversation_count})
                </span>
              ))}
              {cl.projects.length > 18 && <span className="text-xs text-[var(--ink-muted)]">+{cl.projects.length - 18}</span>}
            </div>
          </div>
        ))}
      </div>

      {/* Batch relocate modal */}
      {batchModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setBatchModal(null)} />
          <div className="relative w-full max-w-lg surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold">批量整理「{batchModal.keyword}」相关项目（{batchModal.projects.length} 个）</h3>
              <button onClick={() => setBatchModal(null)}><X size={16} /></button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <pre className="p-3 rounded-xl bg-[var(--bg-subtle)] font-mono text-[11px] max-h-40 overflow-auto">
                {batchModal.projects.map((p) => p.path).join('\n')}
              </pre>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">目标父目录</label>
                <input value={targetParent} onChange={(e) => setTargetParent(e.target.value)} className="w-full h-9 px-3 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none" />
              </div>
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setBatchModal(null)} className="btn-secondary h-8 px-3 rounded-xl text-xs">取消</button>
              <button onClick={submitBatchMove} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">确认批量移动（可回滚）</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ============================================================================
 * 2. SyncMemoryView (跨端原生同步 & 共享记忆 — 独立模块)
 * ========================================================================== */
export { SyncMemoryView } from './SyncMemoryView';

/* ============================================================================
 * 3. BackupView (瘦身备份 & 跨电脑迁移)
 * ========================================================================== */
export function BackupView({
  hubIndex,
  hubConfig,
  onMutated,
}: {
  hubIndex: HubIndex | null;
  hubConfig: any;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}) {
  const [subTab, setSubTab] = useState<'slim_tidy' | 'backup'>('slim_tidy');
  const projects = useMemo(() => (hubIndex?.projects || []).filter((p) => p.exists), [hubIndex]);
  const [spaceFilter, setSpaceFilter] = useState<SpaceFilter>('active_all');
  const [collapseProj, setCollapseProj] = useState(false);
  const [collapseWork, setCollapseWork] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(
    () => new Set(projects.filter((p) => classifyProjectSpace(p) !== 'inactive').map((p) => p.id))
  );
  const [mode, setMode] = useState<'zip' | 'sync'>('zip');
  const [dest, setDest] = useState<string>(hubConfig?.backup?.default_sync_dir || 'E:\\Harness\\Backups');
  const [incConvs, setIncConvs] = useState(true);
  const [incNative, setIncNative] = useState(false);
  const [storageMap, setStorageMap] = useState<Record<string, any>>({});
  const [totals, setTotals] = useState<any>(null);
  const [resultText, setResultText] = useState('');
  const [busy, setBusy] = useState(false);

  const inactiveCount = useMemo(
    () => projects.filter((p) => classifyProjectSpace(p) === 'inactive').length,
    [projects]
  );

  const visibleProjects = useMemo(
    () => projects.filter((p) => matchesSpaceFilter(classifyProjectSpace(p), spaceFilter)),
    [projects, spaceFilter]
  );

  const toggle = (id: string) => {
    const next = new Set(selectedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelectedIds(next);
  };

  const analyze = async () => {
    const ids = Array.from(selectedIds);
    if (!ids.length) return;
    setBusy(true);
    try {
      const res = await hubApi.analyzeStorage(ids);
      setStorageMap((prev) => ({ ...prev, ...(res.results || {}) }));
      setTotals(res.summary);
    } finally {
      setBusy(false);
    }
  };

  const runBackup = async () => {
    const ids = Array.from(selectedIds);
    if (!ids.length || !dest.trim()) return;
    setBusy(true);
    setResultText('正在执行轻量化瘦身备份…');
    try {
      const res = await hubApi.runBackup({
        mode,
        dest_path: dest.trim(),
        project_ids: ids,
        include_conversations: incConvs,
        include_skills: false,
        include_native_state: incNative,
      });
      const r = res.result;
      const sz = r.archive_bytes ? `压缩包 ${fmtBytes(r.archive_bytes)}` : `写入 ${fmtBytes(r.bytes_written || 0)}`;
      setResultText(`备份完成：${r.output_path} · 项目 ${r.projects_backed_up} · 对话 ${r.conversations_exported}（含思考）· ${sz} · 耗时 ${r.elapsed_sec}s`);
      onMutated('备份完成', r.mode === 'zip' ? res.op_id : undefined);
    } catch (e: any) {
      setResultText(`备份失败: ${e?.message || e}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Unified Sub-Tab Bar: In-Place Slim & Tidy vs Portable Backup */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex items-center p-1 rounded-xl bg-[var(--bg-subtle)] border border-[var(--border-subtle)] text-xs gap-0.5">
          <button
            onClick={() => setSubTab('slim_tidy')}
            className={`h-8 px-3.5 rounded-lg inline-flex items-center gap-2 font-medium transition ${
              subTab === 'slim_tidy'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <Broom size={14} weight={subTab === 'slim_tidy' ? 'fill' : 'duotone'} />
            <span>一键瘦身 & 文件整理</span>
          </button>
          <button
            onClick={() => setSubTab('backup')}
            className={`h-8 px-3.5 rounded-lg inline-flex items-center gap-2 font-medium transition ${
              subTab === 'backup'
                ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-2xs font-semibold'
                : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
            }`}
          >
            <DownloadSimple size={14} weight={subTab === 'backup' ? 'bold' : 'duotone'} />
            <span>便携瘦身备份 & 迁移</span>
          </button>
        </div>

        <p className="text-[11.5px] text-[var(--ink-muted)] hidden md:block">
          {subTab === 'slim_tidy'
            ? '原地清理项目缓存、归类根目录散落非代码文件并移除空目录，所有改动均支持在「回滚与设置」一键撤销'
            : '自动剔除依赖与大缓存，打包轻量便携迁移包或同步目录'}
        </p>
      </div>

      {subTab === 'slim_tidy' ? (
        <ProjectSlimTidyPanel hubIndex={hubIndex} onMutated={onMutated} />
      ) : (
        <>
          <div className="surface-card rounded-2xl p-5 space-y-3 text-xs">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label className="block mb-1 text-[var(--ink-secondary)]">备份模式</label>
            <select value={mode} onChange={(e) => setMode(e.target.value as any)} className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none">
              <option value="zip">便携迁移包（.zip + 自带 restore.py）</option>
              <option value="sync">增量同步目录（网盘 / Syncthing / 硬盘）</option>
            </select>
          </div>
          <div className="md:col-span-2">
            <label className="block mb-1 text-[var(--ink-secondary)]">输出路径</label>
            <input value={dest} onChange={(e) => setDest(e.target.value)} className="w-full h-9 px-3 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none" />
          </div>
        </div>

        <div className="space-y-1.5 text-[var(--ink-secondary)]">
          <label className="flex items-center gap-2 cursor-pointer"><input type="checkbox" checked={incConvs} onChange={(e) => setIncConvs(e.target.checked)} /> 导出全端对话（含思考过程 Markdown + JSON，新电脑支持 --import-native codex 原生导入）</label>
          <label className="flex items-center gap-2 cursor-pointer"><input type="checkbox" checked={incNative} onChange={(e) => setIncNative(e.target.checked)} /> 附加完整原生底层快照（Codex DB+sessions / DeepSeek .dsh / Antigravity DB+pb+brain / T3 Code DB，适合移动硬盘整机迁移）</label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div className="flex flex-wrap items-center gap-2">
            <SpaceSwitcher variant="toolbar" value={spaceFilter} onChange={setSpaceFilter} inactiveCount={inactiveCount} />
            <div className="flex items-center gap-1.5">
              <button
                onClick={() => setSelectedIds(new Set(projects.filter((p) => classifyProjectSpace(p) !== 'inactive').map((p) => p.id)))}
                className="btn-secondary h-7 px-2.5 rounded-lg"
              >
                选活跃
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
            <button disabled={busy} onClick={analyze} className="btn-secondary h-8 px-3 rounded-xl">透视所选体积</button>
            <button disabled={busy} onClick={runBackup} className="btn-primary h-8 px-4 rounded-xl font-medium inline-flex items-center gap-1.5">
              <DownloadSimple size={14} /> 开始备份（{selectedIds.size}）
            </button>
          </div>
        </div>

        {totals && (
          <div className="surface-subtle rounded-xl px-3.5 py-2">
            原体积 <strong>{fmtBytes(totals.total_bytes)}</strong> → 瘦身后 <strong className="text-emerald-600 dark:text-emerald-400">{fmtBytes(totals.total_slim_bytes)}</strong>（省掉约{' '}
            {totals.total_bytes > 0 ? Math.round((1 - totals.total_slim_bytes / totals.total_bytes) * 100) : 0}% 冗余体积）
          </div>
        )}
        {resultText && <div className="surface-subtle rounded-xl px-3.5 py-2.5 font-medium">{resultText}</div>}
      </div>

      <div className="surface-card rounded-2xl p-2.5 space-y-2 max-h-[420px] overflow-y-auto">
        {(() => {
          const renderRow = (p: any) => {
            const st = storageMap[p.id];
            const bucket = classifyProjectSpace(p);
            return (
              <label key={p.id} className="px-3 py-2 rounded-xl flex items-center justify-between gap-3 hover:bg-[var(--bg-subtle)]/65 cursor-pointer text-xs transition">
                <div className="flex items-center gap-2.5 min-w-0">
                  <input type="checkbox" checked={selectedIds.has(p.id)} onChange={() => toggle(p.id)} />
                  <SpaceBadge bucket={bucket} />
                  <div className="min-w-0">
                    <div className="font-medium truncate">{p.display_name || p.folder_name}</div>
                    <div className="font-mono text-[10.5px] text-[var(--ink-muted)] truncate">{p.path}</div>
                  </div>
                </div>
                <div className="text-right shrink-0 text-[var(--ink-secondary)]">
                  {st ? (
                    <span>
                      瘦身 <strong>{fmtBytes(st.slim_bytes)}</strong> · 剔除 <span className="text-[var(--ink-muted)]">{fmtBytes(st.bloat_bytes)}</span>
                    </span>
                  ) : (
                    <span className="text-[var(--ink-muted)]">未分析</span>
                  )}
                </div>
              </label>
            );
          };

          if (visibleProjects.length === 0) {
            return <div className="py-10 text-center text-xs text-[var(--ink-muted)]">当前空间没有可备份项目</div>;
          }

          if (spaceFilter === 'active_all') {
            const projList = visibleProjects.filter((p) => classifyProjectSpace(p) === 'project');
            const workList = visibleProjects.filter((p) => classifyProjectSpace(p) === 'working');
            return (
              <>
                {projList.length > 0 && (
                  <div className="space-y-1">
                    <SpaceSectionHeader bucket="project" count={projList.length} collapsed={collapseProj} onToggle={() => setCollapseProj((v) => !v)} />
                    {!collapseProj && <div className="space-y-0.5">{projList.map(renderRow)}</div>}
                  </div>
                )}
                {workList.length > 0 && (
                  <div className="space-y-1">
                    <SpaceSectionHeader bucket="working" count={workList.length} collapsed={collapseWork} onToggle={() => setCollapseWork((v) => !v)} />
                    {!collapseWork && <div className="space-y-0.5">{workList.map(renderRow)}</div>}
                  </div>
                )}
              </>
            );
          }

          return <div className="space-y-0.5">{visibleProjects.map(renderRow)}</div>;
        })()}
      </div>

      <div className="surface-subtle rounded-2xl p-4 text-xs space-y-1.5 text-[var(--ink-secondary)]">
        <div className="font-semibold text-[var(--ink-primary)]">新电脑还原命令</div>
        <div>轻量包还原 + 原生导入 Codex：<code className="px-1.5 py-0.5 rounded bg-[var(--bg-surface)] font-mono">python restore.py --target-root D:\AIProjects --import-native codex</code></div>
        <div>完整原生快照还原 + 自动重映射盘符：<code className="px-1.5 py-0.5 rounded bg-[var(--bg-surface)] font-mono">python restore.py --target-root D:\AIProjects --restore-native</code></div>
      </div>
        </>
      )}
    </div>
  );
}

/* ============================================================================
 * 4. RollbackView (安全隔离箱 + 全操作回滚 + 路径规则设置)
 * ========================================================================== */
export function RollbackView({
  hubIndex,
  hubConfig,
  onMutated,
}: {
  hubIndex?: HubIndex | null;
  hubConfig: any;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}) {
  const [ops, setOps] = useState<JournalOp[]>([]);
  const [loading, setLoading] = useState(true);
  const [qBusyKey, setQBusyKey] = useState<string | null>(null);
  const [roots, setRoots] = useState('');
  const [exDirs, setExDirs] = useState('');
  const [exExts, setExExts] = useState('');
  const [maxMb, setMaxMb] = useState(15);

  const quarantinedProjects = useMemo(
    () => (hubIndex?.projects || []).filter((p) => p.status === 'quarantined'),
    [hubIndex]
  );
  const quarantinedConvs = useMemo(
    () => (hubIndex?.conversations || []).filter((c) => (c.status || 'active') === 'quarantined'),
    [hubIndex]
  );
  const quarantinedTotal = quarantinedProjects.length + quarantinedConvs.length;

  const loadOps = useCallback(async () => {
    setLoading(true);
    try {
      const res = await hubApi.getJournal();
      setOps(res.operations || []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOps();
  }, [loadOps]);

  useEffect(() => {
    if (!hubConfig) return;
    setRoots((hubConfig.workspace_roots || []).join('\n'));
    setExDirs((hubConfig.backup?.exclude_dirs || []).join(', '));
    setExExts((hubConfig.backup?.exclude_exts || []).join(', '));
    setMaxMb(hubConfig.backup?.max_file_mb ?? 15);
  }, [hubConfig]);

  const doRollback = async (opId: string) => {
    try {
      const res = await hubApi.rollback(opId);
      setOps(res.operations || []);
      onMutated(`已回滚：${res.rollback?.label}`, undefined, res.index);
    } catch (e: any) {
      onMutated(`回滚失败: ${e?.message || e}`);
    }
  };

  const handleRestoreProject = async (p: any) => {
    setQBusyKey(p.id);
    try {
      const res = await hubApi.projectLifecycle(p.id, 'restore');
      onMutated(`已从隔离箱无损恢复项目「${p.display_name || p.folder_name}」`, res.op_id, res.index);
      loadOps();
    } catch (e: any) {
      onMutated(`恢复失败: ${e?.message || e}`);
    } finally {
      setQBusyKey(null);
    }
  };

  const handleDeleteProject = async (p: any) => {
    const label = p.display_name || p.folder_name || p.path;
    if (!window.confirm(`确定安全删除隔离项目「${label}」吗？（记录将转入回滚日志，不立即物理销毁）`)) return;
    setQBusyKey(p.id);
    try {
      const res = await hubApi.projectLifecycle(p.id, 'delete');
      onMutated(`已安全删除项目「${label}」`, res.op_id, res.index);
      loadOps();
    } catch (e: any) {
      onMutated(`删除失败: ${e?.message || e}`);
    } finally {
      setQBusyKey(null);
    }
  };

  const handleRestoreConv = async (c: any) => {
    setQBusyKey(c.uid);
    try {
      const res = await hubApi.conversationLifecycle(c.uid, 'restore');
      onMutated(`已从隔离箱无损恢复会话「${c.title}」`, res.op_id, res.index);
      loadOps();
    } catch (e: any) {
      onMutated(`恢复失败: ${e?.message || e}`);
    } finally {
      setQBusyKey(null);
    }
  };

  const handleDeleteConv = async (c: any) => {
    if (!window.confirm(`确定安全删除隔离会话「${c.title}」吗？（原数据会移入回滚回收区，支持一键撤销）`)) return;
    setQBusyKey(c.uid);
    try {
      const res = await hubApi.conversationLifecycle(c.uid, 'delete');
      onMutated(`已安全删除会话「${c.title}」`, res.op_id, res.index);
      loadOps();
    } catch (e: any) {
      onMutated(`删除失败: ${e?.message || e}`);
    } finally {
      setQBusyKey(null);
    }
  };

  const handleRestoreAllQuarantined = async () => {
    if (!quarantinedTotal) return;
    setQBusyKey('__all__');
    try {
      let latestIndex: HubIndex | undefined;
      let restored = 0;
      if (quarantinedProjects.length > 0) {
        const res = await hubApi.batchProjectLifecycle({
          ids: quarantinedProjects.map((p) => p.id),
          action: 'restore',
        });
        restored += res.succeeded || 0;
        latestIndex = res.index;
      }
      if (quarantinedConvs.length > 0) {
        const res = await hubApi.batchConversations({
          uids: quarantinedConvs.map((c) => c.uid),
          action: 'restore',
        });
        restored += res.succeeded || 0;
        latestIndex = res.index;
      }
      onMutated(`已一键无损恢复隔离箱中的 ${restored} 项记录`, undefined, latestIndex);
      loadOps();
    } catch (e: any) {
      onMutated(`批量恢复失败: ${e?.message || e}`);
    } finally {
      setQBusyKey(null);
    }
  };

  const saveRules = async () => {
    try {
      const res = await hubApi.saveConfig({
        workspace_roots: roots.split(/\r?\n/).map((s) => s.trim()).filter(Boolean),
        backup: {
          exclude_dirs: exDirs.split(/[,，]/).map((s) => s.trim()).filter(Boolean),
          exclude_exts: exExts.split(/[,，]/).map((s) => s.trim()).filter(Boolean),
          max_file_mb: maxMb,
        },
      });
      onMutated('监控目录与瘦身排除规则已保存', res.op_id, res.index);
      loadOps();
    } catch (e: any) {
      onMutated(`保存失败: ${e?.message || e}`);
    }
  };

  return (
    <div className="space-y-5">
      {/* Unified Quarantine Box */}
      <div className="surface-card rounded-2xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-semibold flex items-center gap-2">
            <ShieldWarning size={17} weight="duotone" className="text-rose-600 dark:text-rose-400" />
            <span>安全隔离箱 · 项目与会话 ({quarantinedTotal})</span>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-xs text-[var(--ink-muted)] hidden sm:inline">
              误操作可一键无损还原，确认废弃也可安全删除
            </span>
            {quarantinedTotal > 1 && (
              <button
                type="button"
                disabled={qBusyKey !== null}
                onClick={handleRestoreAllQuarantined}
                className="h-7 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
              >
                <ArrowCounterClockwise size={13} /> 全部无损恢复
              </button>
            )}
          </div>
        </div>

        {quarantinedTotal === 0 ? (
          <div className="py-10 text-center text-xs text-[var(--ink-muted)]">
            当前隔离箱为空。在「项目与对话」中点击「隔离」的项目与会话都会集中保存在这里，支持随时一键无损恢复。
          </div>
        ) : (
          <div className="divide-y divide-[var(--border-subtle)]">
            {quarantinedProjects.map((p) => (
              <div key={p.id} className="px-5 py-3 flex items-center justify-between gap-4 hover:bg-[var(--bg-subtle)]/50">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-rose-500/12 text-rose-600 dark:text-rose-400 shrink-0">
                      隔离项目
                    </span>
                    <span className="text-xs font-semibold truncate">{p.display_name || p.folder_name}</span>
                    <span className="text-[10.5px] font-mono text-[var(--ink-muted)] shrink-0">
                      {p.conversation_count || 0} 条会话
                    </span>
                  </div>
                  <div className="text-[11px] text-[var(--ink-muted)] font-mono mt-0.5 truncate">
                    {p.path}
                    {p.quarantine_path ? ` · 隔离目录 ${p.quarantine_path}` : ''}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    disabled={qBusyKey !== null}
                    onClick={() => handleRestoreProject(p)}
                    className="h-7 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
                  >
                    <ArrowCounterClockwise size={13} /> 一键无损恢复
                  </button>
                  <button
                    type="button"
                    disabled={qBusyKey !== null}
                    onClick={() => handleDeleteProject(p)}
                    className="h-7 px-2.5 rounded-lg bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 text-xs inline-flex items-center gap-1 transition disabled:opacity-50"
                  >
                    <Trash size={13} /> 安全删除
                  </button>
                </div>
              </div>
            ))}

            {quarantinedConvs.map((c) => {
              const meta = HARNESS_META[normalizeHubHarness(c.harness)];
              return (
                <div key={c.uid} className="px-5 py-3 flex items-center justify-between gap-4 hover:bg-[var(--bg-subtle)]/50">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-500/12 text-amber-700 dark:text-amber-400 shrink-0">
                        隔离会话
                      </span>
                      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] bg-[var(--bg-subtle)] text-[var(--ink-secondary)] shrink-0">
                        <span className={`w-1.5 h-1.5 rounded-full ${meta.dotColor}`} />
                        {meta.name}
                      </span>
                      <span className="text-xs font-semibold truncate">{c.title}</span>
                    </div>
                    <div className="text-[11px] text-[var(--ink-muted)] mt-0.5 truncate">
                      {c.project_label || '独立对话'}
                      {c.workspace_path ? ` · ${c.workspace_path}` : ''}
                      {c.updated_ts ? ` · ${fmtRelTime(c.updated_ts)}` : ''}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      disabled={qBusyKey !== null}
                      onClick={() => handleRestoreConv(c)}
                      className="h-7 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium inline-flex items-center gap-1 transition disabled:opacity-50"
                    >
                      <ArrowCounterClockwise size={13} /> 一键无损恢复
                    </button>
                    <button
                      type="button"
                      disabled={qBusyKey !== null}
                      onClick={() => handleDeleteConv(c)}
                      className="h-7 px-2.5 rounded-lg bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 text-xs inline-flex items-center gap-1 transition disabled:opacity-50"
                    >
                      <Trash size={13} /> 安全删除
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="surface-card rounded-2xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <div className="text-sm font-semibold flex items-center gap-2">
            <ClockCounterClockwise size={16} /> 写操作事务日志（精准回滚）
          </div>
          <button onClick={loadOps} className="btn-secondary h-7 px-2.5 rounded-lg text-xs">刷新</button>
        </div>

        {loading ? (
          <div className="py-10 text-center text-xs text-[var(--ink-muted)]">加载中…</div>
        ) : ops.length === 0 ? (
          <div className="py-10 text-center text-xs text-[var(--ink-muted)]">
            暂无写操作记录。所有改别名、改目录路径、跨端原生同步、共享记忆与 Git 操作都会自动记录于此，支持随时一键回滚。
          </div>
        ) : (
          <div className="divide-y divide-[var(--border-subtle)]">
            {ops.map((op) => {
              const rolled = op.status === 'rolled_back';
              return (
                <div key={op.id} className="px-5 py-3 flex items-center justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-semibold">{op.label}</div>
                    <div className="text-[11px] text-[var(--ink-muted)] font-mono mt-0.5 truncate">
                      {op.created_at} · {op.id} {op.details ? `· ${op.details}` : ''}
                    </div>
                    {op.rollback_notes?.length > 0 && (
                      <div className="text-[11px] text-[var(--ink-secondary)] mt-1">
                        回滚结果：{op.rollback_notes.join(' · ')}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {rolled ? (
                      <span className="px-2 py-0.5 rounded-md text-[11px] bg-[var(--bg-subtle)] text-[var(--ink-muted)]">已回滚</span>
                    ) : op.reversible ? (
                      <button onClick={() => doRollback(op.id)} className="btn-secondary h-7 px-3 rounded-lg text-xs font-medium">
                        回滚此操作
                      </button>
                    ) : (
                      <span className="px-2 py-0.5 rounded-md text-[11px] bg-[var(--bg-subtle)] text-[var(--ink-muted)]">仅记录</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Rules & Workspace Roots Settings */}
      <div className="surface-card rounded-2xl p-5 space-y-3 text-xs">
        <div className="text-sm font-semibold flex items-center gap-2">
          <Sliders size={16} /> 工作区监控根目录与瘦身排除规则
        </div>
        <div>
          <label className="block mb-1 text-[var(--ink-secondary)]">监控的工作区根目录（每行一个路径）</label>
          <textarea rows={3} value={roots} onChange={(e) => setRoots(e.target.value)} className="w-full p-2.5 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none" />
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="block mb-1 text-[var(--ink-secondary)]">排除目录（逗号分隔）</label>
            <textarea rows={3} value={exDirs} onChange={(e) => setExDirs(e.target.value)} className="w-full p-2.5 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none" />
          </div>
          <div>
            <label className="block mb-1 text-[var(--ink-secondary)]">排除后缀（逗号分隔）</label>
            <textarea rows={3} value={exExts} onChange={(e) => setExExts(e.target.value)} className="w-full p-2.5 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none" />
          </div>
        </div>
        <div className="flex items-end justify-between gap-3">
          <div>
            <label className="block mb-1 text-[var(--ink-secondary)]">单文件最大上限（MB）</label>
            <input type="number" min={1} max={500} value={maxMb} onChange={(e) => setMaxMb(Number(e.target.value))} className="h-8 w-28 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none" />
          </div>
          <button onClick={saveRules} className="btn-primary h-8 px-4 rounded-xl font-medium">保存规则并重新扫描</button>
        </div>
      </div>
    </div>
  );
}
