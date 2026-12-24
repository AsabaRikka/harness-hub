import { Folders, GitMerge, Warning, X } from '@phosphor-icons/react';
import type { HubProject } from '@/lib/hubApi';
import type { ProjectActionsHandle } from './useProjectActions';

interface Props {
  actions: ProjectActionsHandle;
  projects: HubProject[];
  categories: string[];
  hubConfig: any;
}

export function ProjectModals({ actions, projects, categories, hubConfig }: Props) {
  const {
    editingProj,
    setEditingProj,
    editForm,
    setEditForm,
    submitEdit,
    creating,
    setCreating,
    createForm,
    setCreateForm,
    submitCreate,
    relocating,
    setRelocating,
    relocatePath,
    setRelocatePath,
    relocateMove,
    setRelocateMove,
    relocatePreview,
    runRelocatePreview,
    runRelocateExec,
    rootRelocateOpen,
    setRootRelocateOpen,
    rootOldPath,
    setRootOldPath,
    rootNewPath,
    setRootNewPath,
    rootMoveFiles,
    setRootMoveFiles,
    rootPreview,
    setRootPreview,
    rootBusy,
    runRootPreview,
    runRootExec,
    mergeOpen,
    setMergeOpen,
    mergeSourceId,
    setMergeSourceId,
    mergeTargetId,
    setMergeTargetId,
    mergeStrategy,
    setMergeStrategy,
    mergeFolders,
    setMergeFolders,
    mergeRemoveEmpty,
    setMergeRemoveEmpty,
    mergeNewName,
    setMergeNewName,
    mergePreview,
    setMergePreview,
    mergeBusy,
    runMergePreview,
    runMergeExec,
    autoNamePreview,
    setAutoNamePreview,
    applyAutoName,
    projLifecycleModal,
    setProjLifecycleModal,
    projMoveDisk,
    setProjMoveDisk,
    projSaving,
    runProjectLifecycle,
    runBatchProjectLifecycle,
  } = actions;

  return (
    <>
      {/* Modal: Lossless Project Rename & Metadata Edit */}
      {editingProj && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setEditingProj(null)} />
          <div className="relative w-full max-w-lg surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold">无损修改项目名与信息 · {editingProj.folder_name}</h3>
              <button onClick={() => setEditingProj(null)} className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)]">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <div className="font-mono text-[11px] text-[var(--ink-muted)] break-all">{editingProj.path}</div>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">项目名称</label>
                <input
                  value={editForm.display_name}
                  onChange={(e) => setEditForm({ ...editForm, display_name: e.target.value })}
                  className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                />
              </div>
              <div className="p-3 rounded-xl bg-[var(--bg-subtle)] space-y-2">
                <label className="flex items-start gap-2 text-[var(--ink-primary)] cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={!!editForm.sync_native}
                    onChange={(e) => setEditForm({ ...editForm, sync_native: e.target.checked })}
                  />
                  <span>
                    <strong>同步改写三端原生项目名</strong>
                    <span className="block text-[11px] text-[var(--ink-muted)]">
                      同时更新 Antigravity 项目配置与 Codex projects，原软件内立即可见。
                    </span>
                  </span>
                </label>
                <label className="flex items-start gap-2 text-[var(--ink-secondary)] cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={!!editForm.rename_folder}
                    onChange={(e) => setEditForm({ ...editForm, rename_folder: e.target.checked })}
                  />
                  <span>同时无损重命名磁盘文件夹（并自动改写三端全部历史会话路径，支持一键回滚）</span>
                </label>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">分类</label>
                  <select
                    value={editForm.category}
                    onChange={(e) => setEditForm({ ...editForm, category: e.target.value })}
                    className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  >
                    {categories.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">所属合集</label>
                  <input
                    value={editForm.collection}
                    onChange={(e) => setEditForm({ ...editForm, collection: e.target.value })}
                    className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">状态</label>
                  <select
                    value={editForm.status}
                    onChange={(e) => setEditForm({ ...editForm, status: e.target.value })}
                    className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  >
                    <option value="active">活跃</option>
                    <option value="temp">临时</option>
                    <option value="archived">已归档</option>
                  </select>
                </div>
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">标签（逗号分隔）</label>
                  <input
                    value={editForm.tags}
                    onChange={(e) => setEditForm({ ...editForm, tags: e.target.value })}
                    className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  />
                </div>
              </div>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">摘要</label>
                <input
                  value={editForm.summary}
                  onChange={(e) => setEditForm({ ...editForm, summary: e.target.value })}
                  className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-[var(--ink-secondary)] cursor-pointer">
                <input
                  type="checkbox"
                  checked={editForm.pinned}
                  onChange={(e) => setEditForm({ ...editForm, pinned: e.target.checked })}
                />
                置顶该项目
              </label>
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setEditingProj(null)} className="btn-secondary h-8 px-3 rounded-xl text-xs">
                取消
              </button>
              <button onClick={submitEdit} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">
                保存（支持一键回滚）
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Create Standardized Project */}
      {creating && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setCreating(false)} />
          <div className="relative w-full max-w-lg surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold">新建规范项目（预装三端共享记忆）</h3>
              <button onClick={() => setCreating(false)} className="text-[var(--ink-muted)]">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">工作区根目录</label>
                <select
                  value={createForm.root_dir}
                  onChange={(e) => setCreateForm({ ...createForm, root_dir: e.target.value })}
                  className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                >
                  {(hubConfig?.workspace_roots || ['E:\\Project Directory', 'E:\\Working Directory']).map((r: string) => {
                    const lower = r.toLowerCase();
                    const label = lower.endsWith('project directory')
                      ? `工程目录 · ${r}（代码与程序类项目）`
                      : lower.endsWith('working directory')
                        ? `工作目录 · ${r}（非代码类：视频/文案/研究）`
                        : r;
                    return (
                      <option key={r} value={r}>
                        {label}
                      </option>
                    );
                  })}
                </select>
              </div>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">项目名称</label>
                <input
                  value={createForm.name}
                  onChange={(e) => setCreateForm({ ...createForm, name: e.target.value })}
                  placeholder="例如：守桥广告模板分析工具"
                  className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">分类</label>
                  <select
                    value={createForm.category}
                    onChange={(e) => setCreateForm({ ...createForm, category: e.target.value })}
                    className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  >
                    {categories.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">标签</label>
                  <input
                    value={createForm.tags}
                    onChange={(e) => setCreateForm({ ...createForm, tags: e.target.value })}
                    placeholder="AE, Python"
                    className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  />
                </div>
              </div>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">简介</label>
                <input
                  value={createForm.summary}
                  onChange={(e) => setCreateForm({ ...createForm, summary: e.target.value })}
                  className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-[var(--ink-secondary)] cursor-pointer">
                <input
                  type="checkbox"
                  checked={createForm.use_date_prefix}
                  onChange={(e) => setCreateForm({ ...createForm, use_date_prefix: e.target.checked })}
                />
                自动加日期前缀（YYYY-MM-DD_项目名）并初始化 AGENTS.md & GEMINI.md
              </label>
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setCreating(false)} className="btn-secondary h-8 px-3 rounded-xl text-xs">
                取消
              </button>
              <button onClick={submitCreate} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">
                创建
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Safe Relocate Folder */}
      {relocating && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setRelocating(null)} />
          <div className="relative w-full max-w-lg surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold">修改文件夹路径 · {relocating.display_name || relocating.folder_name}</h3>
              <button onClick={() => setRelocating(null)} className="text-[var(--ink-muted)]">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">当前路径</label>
                <input
                  value={relocating.path}
                  readOnly
                  className="w-full h-9 px-3 rounded-xl font-mono bg-[var(--bg-subtle)] text-[var(--ink-muted)] border border-[var(--border-subtle)]"
                />
              </div>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">新路径（可改名或移至新盘符/父目录）</label>
                <input
                  value={relocatePath}
                  onChange={(e) => setRelocatePath(e.target.value)}
                  className="w-full h-9 px-3 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-[var(--ink-secondary)] cursor-pointer">
                <input type="checkbox" checked={relocateMove} onChange={(e) => setRelocateMove(e.target.checked)} />
                同时移动磁盘文件夹（取消则仅修正三端数据库路径）
              </label>
              <div>
                <button onClick={runRelocatePreview} className="btn-secondary h-7 px-3 rounded-lg text-xs">
                  预检三端影响范围
                </button>
              </div>
              {relocatePreview && (
                <pre className="p-3 rounded-xl bg-[var(--bg-subtle)] font-mono text-[11.5px] whitespace-pre-wrap text-[var(--ink-secondary)]">
                  {`源目录存在: ${relocatePreview.old_exists ? '是' : '否'} | 目标冲突: ${relocatePreview.new_exists ? '已存在' : '无'}\nAG 项目配置: ${relocatePreview.antigravity_projects ?? 0} · AG 会话索引: ${relocatePreview.antigravity_summaries} · AG 轨迹库: ${relocatePreview.antigravity_conv_dbs ?? 0}\nCodex 会话: ${relocatePreview.codex_threads} · Codex 根路径: ${relocatePreview.codex_project_roots}${
                    relocatePreview.warnings?.length ? '\n提示: ' + relocatePreview.warnings.join('；') : ''
                  }`}
                </pre>
              )}
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setRelocating(null)} className="btn-secondary h-8 px-3 rounded-xl text-xs">
                取消
              </button>
              <button onClick={runRelocateExec} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">
                确认修改（支持一键回滚）
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Batch Root Directory Rename / Relocate */}
      {rootRelocateOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setRootRelocateOpen(false)} />
          <div className="relative w-full max-w-xl surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold inline-flex items-center gap-1.5">
                <Folders size={16} /> 批量修改总项目目录路径（全三端无损同步）
              </h3>
              <button onClick={() => setRootRelocateOpen(false)} className="text-[var(--ink-muted)]">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <p className="text-[var(--ink-muted)] leading-relaxed">
                例如把 <code className="font-mono">E:\cherry project</code> 整体改为 <code className="font-mono">E:\gemini project</code>
                ：会自动同步更新 Antigravity（项目 JSON + 会话索引 + Protobuf 轨迹库）、Codex（SQLite + 全局状态）与控制台配置。
              </p>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">原总目录（可下拉快选或手填）</label>
                <div className="flex gap-2">
                  <select
                    value={(hubConfig?.workspace_roots || []).includes(rootOldPath) ? rootOldPath : '__custom__'}
                    onChange={(e) => {
                      if (e.target.value !== '__custom__') {
                        setRootOldPath(e.target.value);
                        setRootPreview(null);
                      }
                    }}
                    className="h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none max-w-[200px]"
                  >
                    {(hubConfig?.workspace_roots || []).map((r: string) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                    <option value="__custom__">自定义路径</option>
                  </select>
                  <input
                    value={rootOldPath}
                    onChange={(e) => {
                      setRootOldPath(e.target.value);
                      setRootPreview(null);
                    }}
                    className="flex-1 h-9 px-3 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  />
                </div>
              </div>
              <div>
                <label className="block mb-1 text-[var(--ink-secondary)]">新总目录路径</label>
                <input
                  value={rootNewPath}
                  onChange={(e) => {
                    setRootNewPath(e.target.value);
                    setRootPreview(null);
                  }}
                  placeholder="例如：E:\gemini project"
                  className="w-full h-9 px-3 rounded-xl font-mono bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-[var(--ink-secondary)] cursor-pointer">
                <input type="checkbox" checked={rootMoveFiles} onChange={(e) => setRootMoveFiles(e.target.checked)} />
                同时在磁盘上移动/重命名文件夹（取消则仅批量改写三端数据库路径，适合已手动改名或文件夹被占用时）
              </label>
              <div>
                <button onClick={runRootPreview} className="btn-secondary h-7 px-3 rounded-lg text-xs">
                  预检三端影响范围
                </button>
              </div>
              {rootPreview && (
                <div className="p-3 rounded-xl bg-[var(--bg-subtle)] space-y-1.5 font-mono text-[11.5px] text-[var(--ink-secondary)]">
                  <div>
                    源目录存在: <strong>{rootPreview.old_exists ? '是' : '否'}</strong> · 子项目目录:{' '}
                    <strong>{rootPreview.child_projects_count}</strong> · 目标已存在: <strong>{rootPreview.new_exists ? '是' : '否'}</strong>
                  </div>
                  <div>
                    Antigravity: <strong>{rootPreview.antigravity_projects}</strong> 个项目配置 /{' '}
                    <strong>{rootPreview.antigravity_summaries}</strong> 条会话 / <strong>{rootPreview.antigravity_conv_dbs}</strong> 个轨迹库
                  </div>
                  <div>
                    Codex: <strong>{rootPreview.codex_threads}</strong> 条会话 / <strong>{rootPreview.codex_project_roots}</strong> 个根路径 /{' '}
                    <strong>{rootPreview.codex_global_projects}</strong> 项全局配置
                  </div>
                  {rootPreview.warnings?.length > 0 && (
                    <div className="pt-1.5 mt-1 border-t border-[var(--border-subtle)] text-amber-700 dark:text-amber-400 font-sans leading-relaxed">
                      {rootPreview.warnings.map((w: string, i: number) => (
                        <div key={i} className="flex items-start gap-1.5">
                          <Warning size={13} className="shrink-0 mt-0.5" />
                          <span>{w}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setRootRelocateOpen(false)} className="btn-secondary h-8 px-3 rounded-xl text-xs">
                取消
              </button>
              <button
                disabled={rootBusy || !rootOldPath.trim() || !rootNewPath.trim()}
                onClick={runRootExec}
                className="btn-primary h-8 px-4 rounded-xl text-xs font-medium"
              >
                {rootBusy ? '正在批量无损迁移…' : '确认批量修改（支持一键回滚）'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Lossless Merge Two Projects */}
      {mergeOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setMergeOpen(false)} />
          <div className="relative w-full max-w-xl surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold inline-flex items-center gap-1.5">
                <GitMerge size={16} /> 无损合并两个项目（文件夹 + 三端会话）
              </h3>
              <button onClick={() => setMergeOpen(false)} className="text-[var(--ink-muted)]">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs max-h-[75vh] overflow-y-auto">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">源项目 A（被并入）</label>
                  <select
                    value={mergeSourceId}
                    onChange={(e) => {
                      setMergeSourceId(e.target.value);
                      setMergePreview(null);
                    }}
                    className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.display_name || p.folder_name} ({p.conversation_count}对话)
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">目标项目 B（保留并接收）</label>
                  <select
                    value={mergeTargetId}
                    onChange={(e) => {
                      setMergeTargetId(e.target.value);
                      setMergePreview(null);
                    }}
                    className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.display_name || p.folder_name} ({p.conversation_count}对话)
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">同名文件冲突策略（绝不静默覆盖）</label>
                  <select
                    value={mergeStrategy}
                    onChange={(e) => setMergeStrategy(e.target.value as any)}
                    className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  >
                    <option value="subdir_on_conflict">仅冲突项放入 _merged_from_* 子目录（推荐）</option>
                    <option value="all_into_subdir">源项目全部文件放入 _merged_from_* 子目录</option>
                    <option value="skip_existing">跳过目标已存在的同名文件（留在原处）</option>
                  </select>
                </div>
                <div>
                  <label className="block mb-1 text-[var(--ink-secondary)]">合并后项目新名称（留空保持目标原名）</label>
                  <input
                    value={mergeNewName}
                    onChange={(e) => setMergeNewName(e.target.value)}
                    placeholder="可选：合并后顺便统一改名"
                    className="w-full h-9 px-3 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  />
                </div>
              </div>

              <div className="flex flex-wrap gap-4">
                <label className="inline-flex items-center gap-2 text-[var(--ink-secondary)] cursor-pointer">
                  <input type="checkbox" checked={mergeFolders} onChange={(e) => setMergeFolders(e.target.checked)} />
                  同时合并磁盘文件夹与共享记忆
                </label>
                <label className="inline-flex items-center gap-2 text-[var(--ink-secondary)] cursor-pointer">
                  <input type="checkbox" checked={mergeRemoveEmpty} onChange={(e) => setMergeRemoveEmpty(e.target.checked)} />
                  合并后清理空源目录（移入回收区可回滚）
                </label>
              </div>

              <div>
                <button onClick={runMergePreview} className="btn-secondary h-7 px-3 rounded-lg text-xs">
                  预检合并与文件冲突
                </button>
              </div>

              {mergePreview && (
                <div className="p-3.5 rounded-xl bg-[var(--bg-subtle)] space-y-2 text-xs">
                  <div className="font-medium">
                    将把「{mergePreview.source.name}」并入「{mergePreview.target.name}」
                  </div>
                  <div className="font-mono text-[11.5px] text-[var(--ink-secondary)]">
                    迁移全端会话: <strong>{mergePreview.source.conversation_count}</strong> 条（AG {mergePreview.source.by_harness.antigravity} / Codex {mergePreview.source.by_harness.codex} / DeepSeek {mergePreview.source.by_harness.deepseek || 0} / T3 {mergePreview.source.by_harness.t3code || 0}） · 磁盘顶层项:{' '}
                    <strong>{mergePreview.entries.length}</strong> 项 · 同名冲突: <strong>{mergePreview.conflicts.length}</strong> 项
                  </div>
                  {mergePreview.entries.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1">
                      {mergePreview.entries.slice(0, 18).map((e: any) => (
                        <span
                          key={e.name}
                          className={`px-1.5 py-0.5 rounded text-[10.5px] font-mono ${
                            e.conflict
                              ? 'bg-amber-500/15 text-amber-700 dark:text-amber-400'
                              : 'bg-[var(--bg-surface)] text-[var(--ink-secondary)]'
                          }`}
                        >
                          {e.is_dir ? '📁 ' : ''}
                          {e.name}
                          {e.conflict ? ' (冲突)' : ''}
                        </span>
                      ))}
                      {mergePreview.entries.length > 18 && (
                        <span className="text-[10.5px] text-[var(--ink-muted)]">+{mergePreview.entries.length - 18} 项</span>
                      )}
                    </div>
                  )}
                  {mergePreview.warnings?.length > 0 && (
                    <div className="pt-1.5 border-t border-[var(--border-subtle)] text-amber-700 dark:text-amber-400 space-y-1">
                      {mergePreview.warnings.map((w: string, i: number) => (
                        <div key={i} className="flex items-start gap-1.5">
                          <Warning size={13} className="shrink-0 mt-0.5" />
                          <span>{w}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setMergeOpen(false)} className="btn-secondary h-8 px-3 rounded-xl text-xs">
                取消
              </button>
              <button
                disabled={mergeBusy || !mergeSourceId || !mergeTargetId || mergeSourceId === mergeTargetId}
                onClick={runMergeExec}
                className="btn-primary h-8 px-4 rounded-xl text-xs font-medium"
              >
                {mergeBusy ? '正在无损合并…' : '确认无损合并（支持一键回滚）'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Smart Auto-Name Preview */}
      {autoNamePreview && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setAutoNamePreview(null)} />
          <div className="relative w-full max-w-xl surface-card rounded-2xl overflow-hidden shadow-2xl">
            <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
              <h3 className="text-sm font-semibold">智能虚拟命名预览（{autoNamePreview.length} 个项目）</h3>
              <button onClick={() => setAutoNamePreview(null)} className="text-[var(--ink-muted)]">
                <X size={16} />
              </button>
            </div>
            <div className="p-5 space-y-2 max-h-[60vh] overflow-y-auto text-xs">
              <p className="text-[var(--ink-muted)] mb-2">仅写入虚拟别名表，不修改磁盘原文件夹名，且随时可在「操作回滚」一键撤回。</p>
              {autoNamePreview.slice(0, 80).map((s) => (
                <div key={s.id} className="py-1.5 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
                  <span className="font-mono text-[var(--ink-muted)] truncate">{s.folder_name}</span>
                  <span className="font-semibold truncate">{s.display_name}</span>
                  <span className="px-2 py-0.5 rounded bg-[var(--bg-subtle)] text-[10.5px] shrink-0">{s.category}</span>
                </div>
              ))}
            </div>
            <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
              <button onClick={() => setAutoNamePreview(null)} className="btn-secondary h-8 px-3 rounded-xl text-xs">
                取消
              </button>
              <button onClick={applyAutoName} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">
                应用虚拟别名
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal: Project Quarantine / Delete / Permanent Purge Confirmation (Single or Batch) */}
      {projLifecycleModal && (() => {
        const modalKind = projLifecycleModal.kind;
        const modalProjs = projLifecycleModal.projects;
        const isBatch = modalProjs.length > 1;
        const isPurge = modalKind === 'purge';
        const isQuarantine = modalKind === 'quarantine';
        const totalModalConvs = modalProjs.reduce((acc, item) => acc + (item.conversation_count || 0), 0);
        const titleLabel = isQuarantine
          ? '安全隔离项目'
          : isPurge
            ? '彻底删除项目（不可撤销）'
            : '安全删除项目';
        const subjectLabel = isBatch
          ? `共 ${modalProjs.length} 个项目`
          : modalProjs[0]?.display_name || modalProjs[0]?.folder_name || '';

        return (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
            <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={() => setProjLifecycleModal(null)} />
            <div className="relative w-full max-w-md surface-card rounded-2xl overflow-hidden shadow-2xl">
              <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
                <h3 className="text-sm font-semibold">
                  {titleLabel} · {subjectLabel}
                </h3>
                <button onClick={() => setProjLifecycleModal(null)} className="text-[var(--ink-muted)]">
                  <X size={16} />
                </button>
              </div>
              <div className="p-5 space-y-3 text-xs">
                {!isBatch ? (
                  <div className="font-mono text-[11px] text-[var(--ink-muted)] break-all">{modalProjs[0]?.path}</div>
                ) : (
                  <div className="max-h-32 overflow-y-auto rounded-xl bg-[var(--bg-subtle)]/70 p-2.5 space-y-1 text-[11px]">
                    {modalProjs.map((item) => (
                      <div key={item.id} className="flex items-center justify-between gap-2">
                        <span className="truncate font-medium text-[var(--ink-primary)]">
                          {item.display_name || item.folder_name}
                        </span>
                        <span className="font-mono text-[10px] text-[var(--ink-muted)] shrink-0">
                          {item.conversation_count || 0} 条会话
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                {isPurge ? (
                  <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/25 text-rose-700 dark:text-rose-300 leading-relaxed flex items-start gap-2">
                    <Warning size={15} weight="fill" className="shrink-0 mt-0.5" />
                    <span>
                      高危操作：将永久清除 Antigravity / Codex / DeepSeek / T3 Code 全端会话（共 {totalModalConvs} 条）与项目记录，
                      <strong>不支持撤销与回滚</strong>。
                    </span>
                  </div>
                ) : (
                  <p className="text-[var(--ink-secondary)] leading-relaxed">
                    {isQuarantine
                      ? '隔离后该项目会从活跃列表和 Antigravity 侧边栏隐藏，并可在「已隔离」筛选或「回滚与设置」中随时一键无损恢复。'
                      : '安全删除后会从三端项目列表与控制台移除（自动备份三端数据库与配置文件），且所有变动均可在「回滚与设置」一键撤销。'}
                  </p>
                )}

                <label className="flex items-start gap-2 p-3 rounded-xl bg-[var(--bg-subtle)] cursor-pointer">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={projMoveDisk}
                    onChange={(e) => setProjMoveDisk(e.target.checked)}
                  />
                  <span>
                    <strong>
                      {isQuarantine
                        ? '同时将磁盘文件夹移入本机安全隔离区'
                        : isPurge
                          ? '同时永久删除磁盘上的物理文件夹（直接彻底粉碎，不可恢复）'
                          : '同时将磁盘文件夹移入回滚回收区（支持还原，绝不直接永久粉碎）'}
                    </strong>
                    <span className="block text-[11px] text-[var(--ink-muted)] mt-0.5">
                      {isPurge
                        ? '不勾选则仅清除三端历史会话与项目索引，保留磁盘文件夹。'
                        : '不勾选则完全保留磁盘上的原始代码文件夹，仅隔离/移除三端项目记录。'}
                    </span>
                  </span>
                </label>
              </div>
              <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
                <button onClick={() => setProjLifecycleModal(null)} className="btn-secondary h-8 px-3 rounded-xl text-xs">
                  取消
                </button>
                <button
                  disabled={projSaving}
                  onClick={() =>
                    isBatch
                      ? runBatchProjectLifecycle(modalProjs, modalKind, projMoveDisk)
                      : runProjectLifecycle(modalProjs[0], modalKind, projMoveDisk)
                  }
                  className={`h-8 px-4 rounded-xl text-xs font-medium text-white ${
                    isQuarantine ? 'bg-amber-600 hover:bg-amber-700' : 'bg-rose-600 hover:bg-rose-700'
                  }`}
                >
                  {projSaving
                    ? '处理中…'
                    : isQuarantine
                      ? `确认隔离${isBatch ? ` (${modalProjs.length})` : ''}（可恢复）`
                      : isPurge
                        ? `确认彻底删除${isBatch ? ` (${modalProjs.length})` : ''}（不可撤销）`
                        : `确认删除${isBatch ? ` (${modalProjs.length})` : ''}（可回滚）`}
                </button>
              </div>
            </div>
          </div>
        );
      })()}
    </>
  );
}
