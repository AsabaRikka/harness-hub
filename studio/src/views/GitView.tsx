import { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowsClockwise, CircleNotch, CloudArrowUp, Key } from '@phosphor-icons/react';
import {
  hubApi,
  type GitDetails,
  type GitProviderId,
  type GitProvidersState,
  type GitRepoSummary,
  type HubIndex,
  type HubProject,
} from '@/lib/hubApi';
import {
  classifyGitSpace,
  GitRepoSidebar,
  type GitSpaceFilter,
  type GitStatusFilter,
} from './git/GitRepoSidebar';
import { GitWorkbench } from './git/GitWorkbench';
import { GitBranchModal, GitDiffModal, GitRemoteModal } from './git/GitModals';
import { GitProviderSettingsModal, GitPublishModal } from './git/GitPublishModals';

interface Props {
  globalSearch: string;
  initialProjectId?: string;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}

function repoPriority(r: GitRepoSummary): number {
  if (r.is_git && r.dirty_count > 0) return 0;
  if (r.is_git && r.ahead > 0) return 1;
  if (r.is_git) return 2;
  return 3;
}

export function GitView({ globalSearch, initialProjectId = '', onMutated }: Props) {
  const [overview, setOverview] = useState<{ summary: any; repos: GitRepoSummary[] } | null>(null);
  const [spaceFilter, setSpaceFilter] = useState<GitSpaceFilter>('active_all');
  const [statusFilter, setStatusFilter] = useState<GitStatusFilter>('all');
  const [localSearch, setLocalSearch] = useState('');
  const [selectedId, setSelectedId] = useState(initialProjectId);
  const [details, setDetails] = useState<{ project: HubProject; git: GitDetails } | null>(null);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [commitMsg, setCommitMsg] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  // Modals
  const [diffModal, setDiffModal] = useState<{ title: string; content: string } | null>(null);
  const [branchModal, setBranchModal] = useState(false);
  const [newBranchName, setNewBranchName] = useState('');
  const [remoteModal, setRemoteModal] = useState(false);
  const [remoteUrl, setRemoteUrl] = useState('');
  const [providers, setProviders] = useState<GitProvidersState | null>(null);
  const [providerModalOpen, setProviderModalOpen] = useState(false);
  const [publishModal, setPublishModal] = useState<{
    open: boolean;
    mode: 'single' | 'batch';
    provider: GitProviderId;
    project: GitRepoSummary | null;
  }>({ open: false, mode: 'batch', provider: 'github', project: null });

  const loadProviders = useCallback(async () => {
    try {
      const res = await hubApi.getGitProviders();
      setProviders(res.providers);
    } catch {
      // ignore
    }
  }, []);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const res = await hubApi.getGitOverview();
      setOverview(res);
      if (initialProjectId) {
        const hit = res.repos.find((r) => r.id === initialProjectId);
        if (hit) {
          setSelectedId(hit.id);
          const sp = classifyGitSpace(hit);
          if (sp === 'inactive') setSpaceFilter('inactive');
          if (!hit.is_git) setStatusFilter('all');
        }
      }
    } finally {
      setLoading(false);
    }
  }, [initialProjectId]);

  useEffect(() => {
    loadOverview();
    loadProviders();
  }, [loadOverview, loadProviders]);

  const allRepos = overview?.repos || [];

  const inactiveCount = useMemo(
    () => allRepos.filter((r) => classifyGitSpace(r) === 'inactive').length,
    [allRepos]
  );

  const activeSummary = useMemo(() => {
    const active = allRepos.filter((r) => classifyGitSpace(r) !== 'inactive');
    return {
      total: active.length,
      git: active.filter((r) => r.is_git).length,
      dirty: active.filter((r) => r.is_git && r.dirty_count > 0).length,
      ahead: active.filter((r) => r.is_git && r.ahead > 0).length,
    };
  }, [allRepos]);

  const spaceRepos = useMemo(() => {
    return allRepos.filter((r) => {
      const sp = classifyGitSpace(r);
      if (spaceFilter === 'active_all') return sp !== 'inactive';
      if (spaceFilter === 'project') return sp === 'project';
      if (spaceFilter === 'working') return sp === 'working';
      return sp === 'inactive';
    });
  }, [allRepos, spaceFilter]);

  const filteredRepos = useMemo(() => {
    const q = (localSearch || globalSearch).trim().toLowerCase();
    return spaceRepos
      .filter((r) => {
        if (statusFilter === 'git' && !r.is_git) return false;
        if (statusFilter === 'dirty' && !(r.is_git && r.dirty_count > 0)) return false;
        if (statusFilter === 'ahead' && !(r.is_git && r.ahead > 0)) return false;
        if (statusFilter === 'non_git' && r.is_git) return false;
        if (q && !`${r.display_name} ${r.folder_name} ${r.path} ${r.branch} ${r.last_commit?.subject || ''}`.toLowerCase().includes(q)) {
          return false;
        }
        return true;
      })
      .sort((a, b) => {
        const pa = repoPriority(a);
        const pb = repoPriority(b);
        if (pa !== pb) return pa - pb;
        if ((b.dirty_count || 0) !== (a.dirty_count || 0)) return (b.dirty_count || 0) - (a.dirty_count || 0);
        return (a.display_name || a.folder_name).localeCompare(b.display_name || b.folder_name, 'zh-Hans-CN');
      });
  }, [spaceRepos, statusFilter, localSearch, globalSearch]);

  const activeId =
    selectedId && filteredRepos.some((r) => r.id === selectedId)
      ? selectedId
      : filteredRepos[0]?.id || (selectedId && allRepos.some((r) => r.id === selectedId) ? selectedId : '');

  const loadDetails = useCallback(async (pid: string) => {
    if (!pid) {
      setDetails(null);
      return;
    }
    setLoadingDetails(true);
    try {
      const res = await hubApi.getGitDetails(pid);
      setDetails(res);
    } catch {
      setDetails(null);
    } finally {
      setLoadingDetails(false);
    }
  }, []);

  useEffect(() => {
    loadDetails(activeId);
  }, [activeId, loadDetails]);

  const refreshAll = async (pid?: string) => {
    await loadOverview();
    if (pid || activeId) await loadDetails(pid || activeId);
  };

  const runAction = async (fn: () => Promise<any>, okMsg: string) => {
    setBusy(true);
    try {
      const res = await fn();
      onMutated(okMsg, res?.op_id, res?.index);
      await refreshAll();
    } catch (e: any) {
      onMutated(`操作失败: ${e?.message || e}`);
    } finally {
      setBusy(false);
    }
  };

  const openDiff = async (file = '', commit = '') => {
    if (!details) return;
    setDiffModal({ title: commit ? `Commit ${commit.slice(0, 7)}` : file, content: '正在加载 Diff…' });
    try {
      const res = await hubApi.getGitDiff(details.project.id, file, commit);
      setDiffModal({ title: commit ? `Commit ${commit.slice(0, 7)}` : file, content: res.diff || '无差异' });
    } catch (e: any) {
      setDiffModal({ title: 'Diff 失败', content: e?.message || String(e) });
    }
  };

  return (
    <div className="space-y-3.5">
      {/* Slim Top Summary & Batch Actions Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="px-2.5 py-1 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--ink-secondary)] font-medium tabular-nums">
            活跃项目 <strong className="text-[var(--ink-primary)] font-mono">{activeSummary.total}</strong>
          </span>
          <span className="px-2.5 py-1 rounded-xl bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium tabular-nums">
            已接入 Git <strong className="font-mono">{activeSummary.git}</strong>
          </span>
          {activeSummary.dirty > 0 && (
            <button
              type="button"
              onClick={() => {
                setSpaceFilter('active_all');
                setStatusFilter('dirty');
              }}
              className="px-2.5 py-1 rounded-xl bg-amber-500/14 hover:bg-amber-500/22 text-amber-700 dark:text-amber-300 font-medium tabular-nums transition"
            >
              待提交改动 <strong className="font-mono">{activeSummary.dirty}</strong>
            </button>
          )}
          {activeSummary.ahead > 0 && (
            <button
              type="button"
              onClick={() => {
                setSpaceFilter('active_all');
                setStatusFilter('ahead');
              }}
              className="px-2.5 py-1 rounded-xl bg-sky-500/12 hover:bg-sky-500/20 text-sky-700 dark:text-sky-300 font-medium tabular-nums transition"
            >
              待推送 <strong className="font-mono">{activeSummary.ahead}</strong>
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => runAction(() => hubApi.gitBatch('commit_all_dirty'), '已批量提交全部有改动仓库')}
            className="btn-primary h-8 px-3 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-60"
          >
            {busy && <CircleNotch size={12} className="animate-spin" />} 批量提交有改动
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => runAction(() => hubApi.gitBatch('pull_all'), '已完成批量 Pull')}
            className="btn-secondary h-8 px-3 rounded-xl text-xs disabled:opacity-60"
          >
            批量 Pull
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => runAction(() => hubApi.gitBatch('push_all'), '已完成批量 Push')}
            className="btn-secondary h-8 px-3 rounded-xl text-xs disabled:opacity-60"
          >
            批量 Push
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setPublishModal({ open: true, mode: 'batch', provider: 'github', project: null })}
            className="h-8 px-3 rounded-xl text-xs font-medium bg-slate-900 hover:bg-slate-800 dark:bg-slate-100 dark:hover:bg-white dark:text-slate-900 text-white inline-flex items-center gap-1.5 disabled:opacity-60 transition"
          >
            <CloudArrowUp size={14} weight="bold" /> 批量推送 GitHub
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setPublishModal({ open: true, mode: 'batch', provider: 'gitee', project: null })}
            className="h-8 px-3 rounded-xl text-xs font-medium bg-rose-600 hover:bg-rose-700 text-white inline-flex items-center gap-1.5 disabled:opacity-60 transition"
          >
            <CloudArrowUp size={14} weight="bold" /> 批量推送 Gitee
          </button>
          <button
            type="button"
            onClick={() => setProviderModalOpen(true)}
            className="btn-secondary h-8 px-2.5 rounded-xl text-xs inline-flex items-center gap-1"
            title="配置 GitHub 与 Gitee 个人令牌，用于一键建仓推送"
          >
            <Key size={13} />
            <span>账号配置</span>
            {(providers?.gitee?.has_token || providers?.github?.has_token) && (
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
            )}
          </button>
          <button
            type="button"
            onClick={() => refreshAll()}
            className="btn-secondary h-8 px-2.5 rounded-xl text-xs inline-flex items-center gap-1"
          >
            <ArrowsClockwise size={13} className={loading ? 'animate-spin' : ''} /> 刷新
          </button>
        </div>
      </div>

      {/* Unified Split-Pane Layout matching Projects & Conversations */}
      <div className="grid grid-cols-1 lg:grid-cols-[315px_minmax(0,1fr)] xl:grid-cols-[345px_minmax(0,1fr)] gap-4 items-start">
        <GitRepoSidebar
          allRepos={allRepos}
          spaceRepos={spaceRepos}
          filteredRepos={filteredRepos}
          inactiveCount={inactiveCount}
          spaceFilter={spaceFilter}
          statusFilter={statusFilter}
          search={localSearch}
          activeId={activeId}
          onSpaceChange={(sp) => {
            setSpaceFilter(sp);
            setStatusFilter('all');
          }}
          onStatusChange={setStatusFilter}
          onSearchChange={setLocalSearch}
          onSelectRepo={setSelectedId}
        />

        <div className="min-w-0">
          <GitWorkbench
            details={details}
            loadingDetails={loadingDetails}
            busy={busy}
            commitMsg={commitMsg}
            onCommitMsgChange={setCommitMsg}
            onRunAction={runAction}
            onOpenDiff={openDiff}
            onOpenBranchModal={() => {
              setNewBranchName('');
              setBranchModal(true);
            }}
            onOpenRemoteModal={() => {
              setRemoteUrl(details?.git.remote_url || '');
              setRemoteModal(true);
            }}
            onOpenPublish={(provider) => {
              if (!details) return;
              const summary = allRepos.find((r) => r.id === details.project.id) || {
                ...details.git,
                id: details.project.id,
                display_name: details.project.display_name,
                folder_name: details.project.folder_name,
                root_group: details.project.root_group,
                path: details.project.path,
                category: details.project.category,
                status: details.project.status,
              };
              setPublishModal({ open: true, mode: 'single', provider, project: summary });
            }}
            onOpenProviderSettings={() => setProviderModalOpen(true)}
            onNotify={(m) => onMutated(m)}
          />
        </div>
      </div>

      {/* Modals */}
      <GitDiffModal diffModal={diffModal} onClose={() => setDiffModal(null)} />

      <GitBranchModal
        open={branchModal && !!details}
        value={newBranchName}
        onChange={setNewBranchName}
        onClose={() => setBranchModal(false)}
        onConfirm={() => {
          const b = newBranchName.trim();
          if (!b || !details) return;
          setBranchModal(false);
          runAction(() => hubApi.gitBranch(details.project.id, b, true), `已创建并切换到 ${b}`);
        }}
      />

      <GitRemoteModal
        open={remoteModal && !!details}
        value={remoteUrl}
        onChange={setRemoteUrl}
        onClose={() => setRemoteModal(false)}
        onConfirm={() => {
          if (!details) return;
          setRemoteModal(false);
          runAction(() => hubApi.gitRemote(details.project.id, remoteUrl.trim()), '已更新远程仓库 origin');
        }}
      />

      <GitProviderSettingsModal
        open={providerModalOpen}
        providers={providers}
        onClose={() => setProviderModalOpen(false)}
        onSaved={(next, msg) => {
          setProviders(next);
          onMutated(msg);
        }}
      />

      <GitPublishModal
        open={publishModal.open}
        mode={publishModal.mode}
        initialProvider={publishModal.provider}
        singleProject={publishModal.project}
        allRepos={allRepos}
        providers={providers}
        onClose={() => setPublishModal((prev) => ({ ...prev, open: false }))}
        onOpenSettings={() => setProviderModalOpen(true)}
        onPublished={async (msg, opId, newIndex) => {
          onMutated(msg, opId, newIndex);
          await refreshAll();
        }}
      />
    </div>
  );
}
