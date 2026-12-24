import { useState } from 'react';
import { hubApi, type HubIndex, type HubProject } from '@/lib/hubApi';

interface UseProjectActionsOptions {
  projects: HubProject[];
  hubConfig: any;
  selectedProjectId?: string;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
  onSelectProject?: (pid: string) => void;
}

export function useProjectActions({
  projects,
  hubConfig,
  selectedProjectId,
  onMutated,
  onSelectProject,
}: UseProjectActionsOptions) {
  const [inlineRenameProjId, setInlineRenameProjId] = useState<string | null>(null);
  const [inlineProjDraft, setInlineProjDraft] = useState('');
  const [projSaving, setProjSaving] = useState(false);

  // Edit / Create / Relocate / RootRelocate / Merge / AutoName / Lifecycle modals
  const [editingProj, setEditingProj] = useState<HubProject | null>(null);
  const [editForm, setEditForm] = useState<any>({});

  const [creating, setCreating] = useState(false);
  const [createForm, setCreateForm] = useState({
    root_dir: '',
    name: '',
    category: 'AI工具与开发',
    tags: '',
    summary: '',
    use_date_prefix: false,
  });

  const [relocating, setRelocating] = useState<HubProject | null>(null);
  const [relocatePath, setRelocatePath] = useState('');
  const [relocateMove, setRelocateMove] = useState(true);
  const [relocatePreview, setRelocatePreview] = useState<any>(null);

  const [autoNamePreview, setAutoNamePreview] = useState<any[] | null>(null);

  const [rootRelocateOpen, setRootRelocateOpen] = useState(false);
  const [rootOldPath, setRootOldPath] = useState('');
  const [rootNewPath, setRootNewPath] = useState('');
  const [rootMoveFiles, setRootMoveFiles] = useState(true);
  const [rootPreview, setRootPreview] = useState<any>(null);
  const [rootBusy, setRootBusy] = useState(false);

  const [mergeOpen, setMergeOpen] = useState(false);
  const [mergeSourceId, setMergeSourceId] = useState('');
  const [mergeTargetId, setMergeTargetId] = useState('');
  const [mergeStrategy, setMergeStrategy] = useState<'subdir_on_conflict' | 'all_into_subdir' | 'skip_existing'>(
    'subdir_on_conflict'
  );
  const [mergeFolders, setMergeFolders] = useState(true);
  const [mergeRemoveEmpty, setMergeRemoveEmpty] = useState(true);
  const [mergeNewName, setMergeNewName] = useState('');
  const [mergePreview, setMergePreview] = useState<any>(null);
  const [mergeBusy, setMergeBusy] = useState(false);

  const [projLifecycleModal, setProjLifecycleModal] = useState<{
    kind: 'quarantine' | 'delete' | 'purge';
    projects: HubProject[];
  } | null>(null);
  const [projMoveDisk, setProjMoveDisk] = useState(false);

  const startInlineProjectRename = (p: HubProject) => {
    setInlineRenameProjId(p.id);
    setInlineProjDraft(p.display_name || p.folder_name || '');
  };

  const commitInlineProjectRename = async (p: HubProject) => {
    const next = inlineProjDraft.trim();
    const prev = (p.display_name || p.folder_name || '').trim();
    if (!next || next === prev) {
      setInlineRenameProjId(null);
      return;
    }
    setProjSaving(true);
    try {
      const res = await hubApi.renameProject({
        id: p.id,
        new_name: next,
        sync_native: true,
        rename_folder: true,
      });
      setInlineRenameProjId(null);
      const r = res.result || {};
      const msg = r.folder_renamed
        ? `已同步改名为「${next}」（本地文件夹与三端路径已联动更新）`
        : r.folder_rename_warning
          ? `已同步三端项目名为「${next}」（${r.folder_rename_warning}）`
          : `已无损改名为「${next}」（已同步三端原生项目名）`;
      onMutated(msg, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`改名失败: ${e?.message || e}`);
    } finally {
      setProjSaving(false);
    }
  };

  const togglePinProject = async (p: HubProject) => {
    try {
      const res = await hubApi.updateProject({ id: p.id, pinned: !p.pinned });
      onMutated(p.pinned ? '已取消置顶' : '已置顶该项目', res.op_id, res.index);
    } catch (e: any) {
      onMutated(`操作失败: ${e?.message || e}`);
    }
  };

  const runProjectLifecycle = async (
    p: HubProject,
    action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'quarantine' | 'restore' | 'delete' | 'purge',
    moveDisk = false
  ) => {
    setProjSaving(true);
    try {
      const res = await hubApi.projectLifecycle(p.id, action, moveDisk);
      setProjLifecycleModal(null);
      const name = p.display_name || p.folder_name;
      const msgMap: Record<string, string> = {
        archive: `已归档项目「${name}」`,
        unarchive: `已恢复项目「${name}」为活跃状态`,
        sleep: `已将「${name}」转入休眠冷库（E:\\Harness\\Inactive Projects），不在三端主视图显示`,
        wake: `已将「${name}」从休眠冷库唤醒调回`,
        quarantine: `已安全隔离项目「${name}」（可在项目筛选「已隔离」中一键恢复）`,
        restore: `已无损恢复隔离项目「${name}」`,
        delete: `已安全删除项目「${name}」（可在「回滚与设置」一键撤销）`,
        purge: `已彻底删除项目「${name}」${moveDisk ? '（含磁盘目录与三端会话记录）' : '（已清理三端记录）'}`,
      };
      onMutated(msgMap[action] || '操作成功', action === 'purge' ? undefined : res.op_id, res.index);
      return true;
    } catch (e: any) {
      onMutated(`操作失败: ${e?.message || e}`);
      return false;
    } finally {
      setProjSaving(false);
    }
  };

  const runBatchProjectLifecycle = async (
    projectList: HubProject[],
    action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'quarantine' | 'restore' | 'delete' | 'purge',
    moveDisk = false
  ) => {
    if (!projectList.length) return false;
    if (projectList.length === 1) {
      return runProjectLifecycle(projectList[0], action, moveDisk);
    }
    setProjSaving(true);
    try {
      const res = await hubApi.batchProjectLifecycle({
        ids: projectList.map((p) => p.id),
        action,
        move_disk: moveDisk,
      });
      setProjLifecycleModal(null);
      const cnMap: Record<string, string> = {
        archive: '批量归档',
        unarchive: '批量取消归档',
        sleep: '批量休眠',
        wake: '批量唤醒',
        quarantine: '批量隔离',
        restore: '批量恢复',
        delete: '批量安全删除',
        purge: '批量彻底删除',
      };
      const errSuffix = res.failed > 0 ? `（失败 ${res.failed} 项：${(res.errors || []).slice(0, 2).join('；')}）` : '';
      onMutated(
        `${cnMap[action] || '批量操作'}完成：成功 ${res.succeeded} 个项目${errSuffix}`,
        action === 'purge' ? undefined : res.op_id,
        res.index
      );
      return res.succeeded > 0;
    } catch (e: any) {
      onMutated(`批量操作失败: ${e?.message || e}`);
      return false;
    } finally {
      setProjSaving(false);
    }
  };

  const openLifecycleModal = (
    kind: 'quarantine' | 'delete' | 'purge',
    projectOrList: HubProject | HubProject[]
  ) => {
    const list = Array.isArray(projectOrList) ? projectOrList : [projectOrList];
    if (!list.length) return;
    setProjMoveDisk(kind === 'purge');
    setProjLifecycleModal({ kind, projects: list });
  };

  const openEdit = (p: HubProject) => {
    setEditingProj(p);
    setEditForm({
      display_name: p.display_name || p.folder_name || '',
      category: p.category || '未分类',
      collection: p.collection || '',
      status: p.status || 'active',
      tags: (p.tags || []).join(', '),
      summary: p.summary || '',
      notes: p.notes || '',
      pinned: !!p.pinned,
      sync_native: true,
      rename_folder: true,
    });
  };

  const submitEdit = async () => {
    if (!editingProj) return;
    try {
      const newName = String(editForm.display_name || '').trim();
      const origName = editingProj.display_name || editingProj.folder_name || '';
      let lastRes: any = await hubApi.updateProject({
        id: editingProj.id,
        display_name: newName,
        category: editForm.category,
        collection: editForm.collection,
        status: editForm.status,
        summary: editForm.summary,
        notes: editForm.notes,
        pinned: editForm.pinned,
        tags: String(editForm.tags || '')
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
      });

      if (newName && (editForm.sync_native || editForm.rename_folder) && (newName !== origName || editForm.rename_folder)) {
        lastRes = await hubApi.renameProject({
          id: editingProj.id,
          new_name: newName,
          sync_native: !!editForm.sync_native,
          rename_folder: !!editForm.rename_folder,
        });
      }

      setEditingProj(null);
      onMutated(
        editForm.rename_folder
          ? '项目名、磁盘文件夹与三端数据库已无损更新'
          : editForm.sync_native
            ? '项目名已无损同步到三端原生配置与控制台'
            : '项目别名与元数据已保存',
        lastRes?.op_id,
        lastRes?.index
      );
    } catch (e: any) {
      onMutated(`保存失败: ${e?.message || e}`);
    }
  };

  const openCreate = () => {
    const defaultRoot = hubConfig?.workspace_roots?.[0] || 'E:\\Project Directory';
    setCreateForm({
      root_dir: defaultRoot,
      name: '',
      category: 'AI工具与开发',
      tags: '',
      summary: '',
      use_date_prefix: false,
    });
    setCreating(true);
  };

  const submitCreate = async () => {
    if (!createForm.name.trim()) return;
    try {
      const res = await hubApi.createProject({
        ...createForm,
        tags: createForm.tags
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setCreating(false);
      onMutated(`已创建规范项目: ${res.created?.folder_name}`, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`创建失败: ${e?.message || e}`);
    }
  };

  const openRelocate = (p: HubProject) => {
    setRelocating(p);
    setRelocatePath(p.path);
    setRelocateMove(true);
    setRelocatePreview(null);
  };

  const runRelocatePreview = async () => {
    if (!relocating) return;
    try {
      const res = await hubApi.previewRelocate({ id: relocating.id, new_path: relocatePath.trim() });
      setRelocatePreview(res.preview);
    } catch (e: any) {
      onMutated(`预检失败: ${e?.message || e}`);
    }
  };

  const runRelocateExec = async () => {
    if (!relocating) return;
    try {
      const res = await hubApi.executeRelocate({
        id: relocating.id,
        new_path: relocatePath.trim(),
        move_files: relocateMove,
      });
      setRelocating(null);
      onMutated('项目文件夹路径及三端原生引用已无损更新', res.op_id, res.index);
    } catch (e: any) {
      onMutated(`迁移失败: ${e?.message || e}`);
    }
  };

  const openRootRelocate = () => {
    const firstRoot = hubConfig?.workspace_roots?.[0] || 'E:\\cherry project';
    setRootOldPath(firstRoot);
    setRootNewPath(firstRoot.replace(/cherry project/i, 'gemini project'));
    setRootMoveFiles(true);
    setRootPreview(null);
    setRootRelocateOpen(true);
  };

  const runRootPreview = async () => {
    try {
      const res = await hubApi.previewRelocate({ old_path: rootOldPath.trim(), new_path: rootNewPath.trim() });
      setRootPreview(res.preview);
    } catch (e: any) {
      onMutated(`预检失败: ${e?.message || e}`);
    }
  };

  const runRootExec = async () => {
    setRootBusy(true);
    try {
      const res = await hubApi.executeRelocate({
        old_path: rootOldPath.trim(),
        new_path: rootNewPath.trim(),
        move_files: rootMoveFiles,
      });
      setRootRelocateOpen(false);
      const sk = res.result?.skipped_locked?.length || 0;
      onMutated(
        sk > 0
          ? `总目录路径已批量更新（${sk} 个被占用子目录保留原位，其余已无损迁移）`
          : '总项目目录及三端全部会话路径已无损更新',
        res.op_id,
        res.index
      );
    } catch (e: any) {
      onMutated(`修改总目录失败: ${e?.message || e}`);
    } finally {
      setRootBusy(false);
    }
  };

  const openMergeModal = (srcProj?: HubProject) => {
    const src =
      srcProj?.id ||
      (selectedProjectId && selectedProjectId !== 'all' && selectedProjectId !== '__unassigned__'
        ? selectedProjectId
        : projects[0]?.id || '');
    const dst = projects.find((p) => p.id !== src)?.id || '';
    setMergeSourceId(src);
    setMergeTargetId(dst);
    setMergeStrategy('subdir_on_conflict');
    setMergeFolders(true);
    setMergeRemoveEmpty(true);
    setMergeNewName('');
    setMergePreview(null);
    setMergeOpen(true);
  };

  const runMergePreview = async () => {
    if (!mergeSourceId || !mergeTargetId) return;
    try {
      const res = await hubApi.previewMergeProjects(mergeSourceId, mergeTargetId);
      setMergePreview(res.preview);
    } catch (e: any) {
      onMutated(`合并预检失败: ${e?.message || e}`);
    }
  };

  const runMergeExec = async () => {
    if (!mergeSourceId || !mergeTargetId) return;
    setMergeBusy(true);
    try {
      const res = await hubApi.executeMergeProjects({
        source_id: mergeSourceId,
        target_id: mergeTargetId,
        conflict_strategy: mergeStrategy,
        merge_folders: mergeFolders,
        remove_empty_source: mergeRemoveEmpty,
        new_target_name: mergeNewName.trim(),
      });
      setMergeOpen(false);
      onSelectProject?.(mergeTargetId);
      onMutated(
        `合并完成：已无损合并 ${res.result?.moved_files_count ?? 0} 项文件与 ${res.result?.moved_sessions_count ?? 0} 条三端会话`,
        res.op_id,
        res.index
      );
    } catch (e: any) {
      onMutated(`合并失败: ${e?.message || e}`);
    } finally {
      setMergeBusy(false);
    }
  };

  const previewAutoName = async () => {
    try {
      const res = await hubApi.autoName(true, false);
      setAutoNamePreview(res.suggestions || []);
    } catch (e: any) {
      onMutated(`预览失败: ${e?.message || e}`);
    }
  };

  const applyAutoName = async () => {
    try {
      const res = await hubApi.autoName(true, true);
      setAutoNamePreview(null);
      onMutated(`已批量应用 ${res.applied_count} 个虚拟别名（原目录名未改）`, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`应用失败: ${e?.message || e}`);
    }
  };

  const batchSyncProject = async (pid: string, target: string) => {
    const labelMap: Record<string, string> = {
      antigravity: 'Antigravity',
      codex: 'Codex',
      deepseek: 'DeepSeek',
      t3code: 'T3 Code',
    };
    const label = labelMap[target] || target;
    try {
      const res = await hubApi.nativeSync({ project_id: pid, target_harness: target });
      const msg =
        res.result?.note ||
        `已全量同步 ${res.synced_count ?? 0} 条对话到 ${label}`;
      onMutated(msg, res.op_id, res.index);
    } catch (e: any) {
      onMutated(`批量同步失败: ${e?.message || e}`);
    }
  };

  const hasOpenModal = Boolean(
    editingProj || creating || relocating || rootRelocateOpen || mergeOpen || autoNamePreview || projLifecycleModal
  );

  return {
    inlineRenameProjId,
    setInlineRenameProjId,
    inlineProjDraft,
    setInlineProjDraft,
    projSaving,
    hasOpenModal,
    // Modal states
    editingProj,
    setEditingProj,
    editForm,
    setEditForm,
    creating,
    setCreating,
    createForm,
    setCreateForm,
    relocating,
    setRelocating,
    relocatePath,
    setRelocatePath,
    relocateMove,
    setRelocateMove,
    relocatePreview,
    autoNamePreview,
    setAutoNamePreview,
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
    projLifecycleModal,
    setProjLifecycleModal,
    projMoveDisk,
    setProjMoveDisk,
    // Actions
    startInlineProjectRename,
    commitInlineProjectRename,
    togglePinProject,
    runProjectLifecycle,
    runBatchProjectLifecycle,
    openLifecycleModal,
    openEdit,
    submitEdit,
    openCreate,
    submitCreate,
    openRelocate,
    runRelocatePreview,
    runRelocateExec,
    openRootRelocate,
    runRootPreview,
    runRootExec,
    openMergeModal,
    runMergePreview,
    runMergeExec,
    previewAutoName,
    applyAutoName,
    batchSyncProject,
  };
}

export type ProjectActionsHandle = ReturnType<typeof useProjectActions>;
