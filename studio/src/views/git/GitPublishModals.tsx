import { useEffect, useMemo, useState } from 'react';
import {
  ArrowSquareOut,
  CheckCircle,
  CircleNotch,
  CloudArrowUp,
  GearSix,
  Key,
  Lock,
  LockOpen,
  WarningCircle,
  X,
} from '@phosphor-icons/react';
import {
  hubApi,
  type GitProviderId,
  type GitProvidersState,
  type GitPublishResult,
  type GitRepoSummary,
} from '@/lib/hubApi';

function suggestRepoSlug(folderName: string, displayName = ''): string {
  const raw = (folderName || displayName || 'project').trim();
  const tokens = raw.match(/[A-Za-z0-9]+/g) || [];
  const hasNonAscii = /[^\x00-\x7f]/.test(raw);
  const joined = tokens.join('-').replace(/-{2,}/g, '-').replace(/^[-._]+|[-._]+$/g, '');
  // Simple deterministic short hash in JS for display suggestion (backend uses authoritative SHA-1)
  let h = 2166136261;
  for (let i = 0; i < raw.length; i++) {
    h ^= raw.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const suffix = (h >>> 0).toString(16).padStart(6, '0').slice(0, 6);
  if (!joined || joined.length < 2) return `harness-proj-${suffix}`;
  if (hasNonAscii) return `${joined.slice(0, 52)}-${suffix}`;
  return joined.slice(0, 64);
}

interface ProviderSettingsModalProps {
  open: boolean;
  providers: GitProvidersState | null;
  onClose: () => void;
  onSaved: (providers: GitProvidersState, msg: string) => void;
}

export function GitProviderSettingsModal({ open, providers, onClose, onSaved }: ProviderSettingsModalProps) {
  const [ghToken, setGhToken] = useState('');
  const [ghPrivate, setGhPrivate] = useState(true);
  const [gtToken, setGtToken] = useState('');
  const [gtPrivate, setGtPrivate] = useState(true);
  const [busyProv, setBusyProv] = useState<GitProviderId | 'save' | null>(null);
  const [statusMsg, setStatusMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    setGhToken('');
    setGtToken('');
    setGhPrivate(providers?.github?.default_private ?? true);
    setGtPrivate(providers?.gitee?.default_private ?? true);
    setStatusMsg(null);
  }, [open, providers]);

  if (!open) return null;

  const handleTest = async (prov: GitProviderId) => {
    setBusyProv(prov);
    setStatusMsg(null);
    try {
      const tok = prov === 'github' ? ghToken.trim() : gtToken.trim();
      const defPriv = prov === 'github' ? ghPrivate : gtPrivate;
      const res = await hubApi.testGitProvider({ provider: prov, token: tok, default_private: defPriv });
      setStatusMsg({
        kind: 'ok',
        text: `${prov === 'github' ? 'GitHub' : 'Gitee'} 验证成功：已登录 @${res.profile.username}`,
      });
      onSaved(res.providers, `已验证并保存 ${prov === 'github' ? 'GitHub' : 'Gitee'} 账号 (@${res.profile.username})`);
      if (prov === 'github') setGhToken('');
      else setGtToken('');
    } catch (e: any) {
      setStatusMsg({ kind: 'err', text: e?.message || '验证失败' });
    } finally {
      setBusyProv(null);
    }
  };

  const handleSaveAll = async () => {
    setBusyProv('save');
    setStatusMsg(null);
    try {
      const res = await hubApi.saveGitProviders({
        github: { ...(ghToken.trim() ? { token: ghToken.trim() } : {}), default_private: ghPrivate },
        gitee: { ...(gtToken.trim() ? { token: gtToken.trim() } : {}), default_private: gtPrivate },
      });
      onSaved(res.providers, '已保存 GitHub / Gitee 账号设置');
      onClose();
    } catch (e: any) {
      setStatusMsg({ kind: 'err', text: e?.message || '保存失败' });
    } finally {
      setBusyProv(null);
    }
  };

  const handleClear = async (prov: GitProviderId) => {
    setBusyProv(prov);
    try {
      const res = await hubApi.saveGitProviders({ [prov]: { clear_token: true, username: '' } });
      onSaved(res.providers, `已清除 ${prov === 'github' ? 'GitHub' : 'Gitee'} Token`);
    } finally {
      setBusyProv(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/40 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative w-full max-w-xl surface-card rounded-2xl overflow-hidden shadow-2xl">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Key size={16} weight="duotone" className="text-sky-500" />
            <h3 className="text-sm font-semibold">GitHub / Gitee 一键建仓与推送账号</h3>
          </div>
          <button type="button" onClick={onClose} className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)]">
            <X size={16} />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs max-h-[76vh] overflow-y-auto">
          <p className="text-[var(--ink-secondary)] leading-relaxed">
            令牌集中保存在云端控制台（<code className="font-mono text-[11px]">git_providers.json</code>），所有组网电脑推送时自动临时注入认证，
            <strong>绝不写入本地项目 <code className="font-mono text-[11px]">.git/config</code></strong>。
          </p>

          {/* Gitee */}
          <div className="p-4 rounded-xl bg-[var(--bg-subtle)]/70 border border-[var(--border-subtle)] space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-bold text-sm">Gitee（码云）</span>
                {providers?.gitee?.has_token ? (
                  <span className="px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                    已绑定 {providers.gitee.username ? `@${providers.gitee.username}` : providers.gitee.token_masked}
                  </span>
                ) : (
                  <span className="px-2 py-0.5 rounded-full text-[10.5px] bg-[var(--bg-surface)] text-[var(--ink-muted)]">
                    未配置
                  </span>
                )}
              </div>
              <a
                href="https://gitee.com/profile/personal_access_tokens/new"
                target="_blank"
                rel="noreferrer"
                className="text-[11px] text-sky-600 dark:text-sky-400 hover:underline inline-flex items-center gap-1"
              >
                去 Gitee 创建私人令牌 <ArrowSquareOut size={11} />
              </a>
            </div>
            <div className="flex gap-2">
              <input
                type="password"
                value={gtToken}
                onChange={(e) => setGtToken(e.target.value)}
                placeholder={
                  providers?.gitee?.has_token
                    ? `已保存 (${providers.gitee.token_masked})，留空保持不变`
                    : '粘贴 Gitee 私人令牌（勾选 projects 权限）'
                }
                className="flex-1 h-8 px-3 rounded-lg font-mono text-xs bg-[var(--bg-surface)] border border-[var(--border-strong)] outline-none"
              />
              <button
                type="button"
                disabled={busyProv !== null || (!gtToken.trim() && !providers?.gitee?.has_token)}
                onClick={() => handleTest('gitee')}
                className="btn-secondary h-8 px-3 rounded-lg text-xs inline-flex items-center gap-1 disabled:opacity-50"
              >
                {busyProv === 'gitee' ? <CircleNotch size={12} className="animate-spin" /> : <CheckCircle size={12} />}
                验证并绑定
              </button>
              {providers?.gitee?.has_token && (
                <button
                  type="button"
                  disabled={busyProv !== null}
                  onClick={() => handleClear('gitee')}
                  className="h-8 px-2.5 rounded-lg text-xs text-rose-600 hover:bg-rose-500/10"
                >
                  清除
                </button>
              )}
            </div>
            <label className="inline-flex items-center gap-1.5 cursor-pointer text-[11px] text-[var(--ink-secondary)]">
              <input type="checkbox" checked={gtPrivate} onChange={(e) => setGtPrivate(e.target.checked)} />
              <span>默认创建为私有仓库（Private）</span>
            </label>
          </div>

          {/* GitHub */}
          <div className="p-4 rounded-xl bg-[var(--bg-subtle)]/70 border border-[var(--border-subtle)] space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-bold text-sm">GitHub</span>
                {providers?.github?.has_token ? (
                  <span className="px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                    已绑定 {providers.github.username ? `@${providers.github.username}` : providers.github.token_masked}
                  </span>
                ) : (
                  <span className="px-2 py-0.5 rounded-full text-[10.5px] bg-[var(--bg-surface)] text-[var(--ink-muted)]">
                    未配置
                  </span>
                )}
              </div>
              <a
                href="https://github.com/settings/tokens/new?scopes=repo&description=Harness-Hub"
                target="_blank"
                rel="noreferrer"
                className="text-[11px] text-sky-600 dark:text-sky-400 hover:underline inline-flex items-center gap-1"
              >
                去 GitHub 创建 Token (repo) <ArrowSquareOut size={11} />
              </a>
            </div>
            <div className="flex gap-2">
              <input
                type="password"
                value={ghToken}
                onChange={(e) => setGhToken(e.target.value)}
                placeholder={
                  providers?.github?.has_token
                    ? `已保存 (${providers.github.token_masked})，留空保持不变`
                    : '粘贴 GitHub PAT（Classic repo 或 Fine-grained Read/Write）'
                }
                className="flex-1 h-8 px-3 rounded-lg font-mono text-xs bg-[var(--bg-surface)] border border-[var(--border-strong)] outline-none"
              />
              <button
                type="button"
                disabled={busyProv !== null || (!ghToken.trim() && !providers?.github?.has_token)}
                onClick={() => handleTest('github')}
                className="btn-secondary h-8 px-3 rounded-lg text-xs inline-flex items-center gap-1 disabled:opacity-50"
              >
                {busyProv === 'github' ? <CircleNotch size={12} className="animate-spin" /> : <CheckCircle size={12} />}
                验证并绑定
              </button>
              {providers?.github?.has_token && (
                <button
                  type="button"
                  disabled={busyProv !== null}
                  onClick={() => handleClear('github')}
                  className="h-8 px-2.5 rounded-lg text-xs text-rose-600 hover:bg-rose-500/10"
                >
                  清除
                </button>
              )}
            </div>
            <label className="inline-flex items-center gap-1.5 cursor-pointer text-[11px] text-[var(--ink-secondary)]">
              <input type="checkbox" checked={ghPrivate} onChange={(e) => setGhPrivate(e.target.checked)} />
              <span>默认创建为私有仓库（Private）</span>
            </label>
          </div>

          {statusMsg && (
            <div
              className={`p-3 rounded-xl flex items-center gap-2 text-xs ${
                statusMsg.kind === 'ok'
                  ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
                  : 'bg-rose-500/12 text-rose-700 dark:text-rose-300'
              }`}
            >
              {statusMsg.kind === 'ok' ? <CheckCircle size={15} weight="fill" /> : <WarningCircle size={15} weight="fill" />}
              <span>{statusMsg.text}</span>
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
          <button type="button" onClick={onClose} className="btn-secondary h-8 px-3 rounded-xl text-xs">
            关闭
          </button>
          <button
            type="button"
            disabled={busyProv !== null}
            onClick={handleSaveAll}
            className="btn-primary h-8 px-4 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-60"
          >
            {busyProv === 'save' && <CircleNotch size={12} className="animate-spin" />}
            保存设置
          </button>
        </div>
      </div>
    </div>
  );
}

interface PublishModalProps {
  open: boolean;
  mode: 'single' | 'batch';
  initialProvider?: GitProviderId;
  singleProject: GitRepoSummary | null;
  allRepos: GitRepoSummary[];
  providers: GitProvidersState | null;
  onClose: () => void;
  onOpenSettings: () => void;
  onPublished: (msg: string, opId?: string, newIndex?: any) => Promise<void> | void;
}

export function GitPublishModal({
  open,
  mode,
  initialProvider,
  singleProject,
  allRepos,
  providers,
  onClose,
  onOpenSettings,
  onPublished,
}: PublishModalProps) {
  const defaultProv: GitProviderId =
    initialProvider ||
    (providers?.gitee?.has_token ? 'gitee' : providers?.github?.has_token ? 'github' : 'gitee');
  const [provider, setProvider] = useState<GitProviderId>(defaultProv);
  const [repoSlug, setRepoSlug] = useState('');
  const [description, setDescription] = useState('');
  const [isPrivate, setIsPrivate] = useState(true);
  const [commitDirty, setCommitDirty] = useState(true);
  const [commitMsg, setCommitMsg] = useState('');
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [publishing, setPublishing] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [singleResult, setSingleResult] = useState<GitPublishResult | null>(null);
  const [batchResult, setBatchResult] = useState<{
    succeeded_count: number;
    failed_count: number;
    results: Array<{ id: string; name: string } & GitPublishResult>;
    errors: string[];
  } | null>(null);

  const activeRepos = useMemo(
    () => allRepos.filter((r) => r.status !== 'inactive' && r.status !== 'quarantined'),
    [allRepos]
  );

  useEffect(() => {
    if (!open) return;
    const pChoice: GitProviderId =
      initialProvider ||
      (providers?.gitee?.has_token ? 'gitee' : providers?.github?.has_token ? 'github' : 'gitee');
    setProvider(pChoice);
    setIsPrivate(providers?.[pChoice]?.default_private ?? true);
    setCommitDirty(true);
    setCommitMsg('');
    setErrorMsg('');
    setSingleResult(null);
    setBatchResult(null);

    if (mode === 'single' && singleProject) {
      setRepoSlug(suggestRepoSlug(singleProject.folder_name, singleProject.display_name));
      setDescription(singleProject.display_name || singleProject.folder_name);
    } else {
      const noOriginIds = activeRepos.filter((r) => !r.is_git || !r.remote_url).map((r) => r.id);
      setSelectedIds(new Set(noOriginIds.length ? noOriginIds : activeRepos.slice(0, 8).map((r) => r.id)));
    }
  }, [open, mode, initialProvider, singleProject, providers, activeRepos]);

  if (!open) return null;

  const activeCred = provider === 'github' ? providers?.github : providers?.gitee;
  const hasToken = Boolean(activeCred?.has_token);
  const owner = activeCred?.username || '<your-username>';
  const previewUrl =
    provider === 'github'
      ? `https://github.com/${owner}/${repoSlug || 'repo'}.git`
      : `https://gitee.com/${owner}/${repoSlug || 'repo'}.git`;

  const toggleId = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handlePublish = async () => {
    setPublishing(true);
    setErrorMsg('');
    try {
      if (mode === 'single' && singleProject) {
        const res = await hubApi.gitPublish({
          id: singleProject.id,
          provider,
          repo_slug: repoSlug.trim(),
          description: description.trim(),
          private: isPrivate,
          commit_message: commitMsg.trim(),
          commit_dirty: commitDirty,
        });
        setSingleResult(res.result);
        await onPublished(
          `已一键发布「${singleProject.display_name || singleProject.folder_name}」到 ${provider === 'github' ? 'GitHub' : 'Gitee'}`,
          res.op_id,
          res.index
        );
      } else {
        const ids = Array.from(selectedIds);
        if (!ids.length) {
          setErrorMsg('请至少勾选一个项目');
          return;
        }
        const res = await hubApi.gitBatchPublish({
          project_ids: ids,
          provider,
          private: isPrivate,
          commit_dirty: commitDirty,
          commit_message: commitMsg.trim(),
        });
        setBatchResult(res);
        await onPublished(
          `批量发布完成：成功 ${res.succeeded_count} 个${res.failed_count ? `，失败 ${res.failed_count} 个` : ''}`,
          res.op_id,
          res.index
        );
      }
    } catch (e: any) {
      setErrorMsg(e?.message || String(e));
    } finally {
      setPublishing(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/40 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative w-full max-w-2xl surface-card rounded-2xl overflow-hidden shadow-2xl">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CloudArrowUp size={17} weight="duotone" className="text-emerald-500" />
            <h3 className="text-sm font-semibold">
              {mode === 'single'
                ? `一键推送到 ${provider === 'github' ? 'GitHub' : 'Gitee'} · ${singleProject?.display_name || singleProject?.folder_name}`
                : `批量一键推送到 ${provider === 'github' ? 'GitHub' : 'Gitee'}`}
            </h3>
          </div>
          <button type="button" onClick={onClose} className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)]">
            <X size={16} />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs max-h-[75vh] overflow-y-auto">
          {/* Provider Switch */}
          <div className="grid grid-cols-2 gap-2.5">
            {(['gitee', 'github'] as GitProviderId[]).map((pid) => {
              const pInfo = providers?.[pid];
              const active = provider === pid;
              return (
                <button
                  key={pid}
                  type="button"
                  onClick={() => {
                    setProvider(pid);
                    setIsPrivate(pInfo?.default_private ?? true);
                  }}
                  className={`p-3 rounded-xl border text-left transition ${
                    active
                      ? 'border-emerald-500 bg-emerald-500/[0.08] shadow-2xs'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 hover:border-[var(--border-strong)]'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-sm">{pid === 'gitee' ? 'Gitee（码云）' : 'GitHub'}</span>
                    {pInfo?.has_token ? (
                      <span className="text-[10.5px] font-mono text-emerald-700 dark:text-emerald-300">
                        @{pInfo.username || '已绑定'}
                      </span>
                    ) : (
                      <span className="text-[10.5px] text-amber-600 dark:text-amber-400">未配置 Token</span>
                    )}
                  </div>
                  <div className="text-[10.5px] text-[var(--ink-muted)] mt-0.5">
                    自动 init → .gitignore → commit → API 建仓 → 绑定 origin → push
                  </div>
                </button>
              );
            })}
          </div>

          {!hasToken && (
            <div className="p-3 rounded-xl bg-amber-500/12 border border-amber-500/30 flex items-center justify-between gap-2 text-amber-900 dark:text-amber-100">
              <span>当前尚未配置 {provider === 'gitee' ? 'Gitee' : 'GitHub'} 个人令牌，请先完成绑定即可一键建仓推送。</span>
              <button
                type="button"
                onClick={onOpenSettings}
                className="shrink-0 h-7 px-3 rounded-lg bg-amber-600 hover:bg-amber-700 text-white font-medium inline-flex items-center gap-1"
              >
                <GearSix size={12} /> 立即配置账号
              </button>
            </div>
          )}

          {mode === 'single' && singleProject && !singleResult && (
            <div className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] text-[var(--ink-secondary)] mb-1">远程仓库英文名 (Repo Slug)</label>
                  <input
                    value={repoSlug}
                    onChange={(e) => setRepoSlug(e.target.value)}
                    placeholder="my-project"
                    className="w-full h-8 px-3 rounded-lg font-mono text-xs bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-[var(--ink-secondary)] mb-1">仓库简介 (Description)</label>
                  <input
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="项目简介"
                    className="w-full h-8 px-3 rounded-lg text-xs bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
                  />
                </div>
              </div>
              <div className="text-[11px] font-mono px-3 py-1.5 rounded-lg bg-[var(--bg-subtle)] text-[var(--ink-muted)] truncate">
                目标仓库地址：{previewUrl}
              </div>
            </div>
          )}

          {mode === 'batch' && !batchResult && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-medium text-[var(--ink-secondary)]">
                  选择要一键发布的活跃项目（已选 {selectedIds.size} / {activeRepos.length}）
                </span>
                <div className="flex items-center gap-2 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setSelectedIds(new Set(activeRepos.filter((r) => !r.is_git || !r.remote_url).map((r) => r.id)))}
                    className="text-sky-600 dark:text-sky-400 hover:underline"
                  >
                    仅选未推送/未建仓
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedIds(new Set(activeRepos.map((r) => r.id)))}
                    className="text-emerald-600 dark:text-emerald-400 hover:underline"
                  >
                    全选
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedIds(new Set())}
                    className="text-[var(--ink-muted)] hover:underline"
                  >
                    清空
                  </button>
                </div>
              </div>
              <div className="max-h-52 overflow-y-auto rounded-xl border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)]">
                {activeRepos.map((r) => {
                  const checked = selectedIds.has(r.id);
                  return (
                    <label
                      key={r.id}
                      className="px-3 py-2 flex items-center justify-between gap-2 cursor-pointer hover:bg-[var(--bg-subtle)]/60"
                    >
                      <span className="flex items-center gap-2 min-w-0">
                        <input type="checkbox" checked={checked} onChange={() => toggleId(r.id)} />
                        <span className="truncate font-medium">{r.display_name || r.folder_name}</span>
                        <span className="font-mono text-[10.5px] text-[var(--ink-muted)] truncate">
                          → {suggestRepoSlug(r.folder_name, r.display_name)}
                        </span>
                      </span>
                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-[var(--bg-subtle)] shrink-0">
                        {!r.is_git ? '未初始化' : !r.remote_url ? '未绑远端' : r.dirty_count > 0 ? '有改动' : '已有远端'}
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>
          )}

          {!singleResult && !batchResult && (
            <div className="space-y-2.5 pt-1">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex items-center gap-1.5 cursor-pointer">
                  <input type="checkbox" checked={isPrivate} onChange={(e) => setIsPrivate(e.target.checked)} />
                  {isPrivate ? <Lock size={13} className="text-amber-500" /> : <LockOpen size={13} className="text-emerald-500" />}
                  <span>创建为{isPrivate ? '私有仓库 (Private)' : '公开仓库 (Public)'}</span>
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer">
                  <input type="checkbox" checked={commitDirty} onChange={(e) => setCommitDirty(e.target.checked)} />
                  <span>自动生成防膨胀 .gitignore 并提交当前修改</span>
                </label>
              </div>
              <input
                value={commitMsg}
                onChange={(e) => setCommitMsg(e.target.value)}
                placeholder="提交说明（留空自动生成 initial / sync 提交信息）"
                className="w-full h-8 px-3 rounded-lg text-xs bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
              />
            </div>
          )}

          {errorMsg && (
            <div className="p-3 rounded-xl bg-rose-500/12 text-rose-700 dark:text-rose-300 flex items-start gap-2">
              <WarningCircle size={15} weight="fill" className="shrink-0 mt-0.5" />
              <span className="break-all">{errorMsg}</span>
            </div>
          )}

          {singleResult && (
            <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-emerald-700 dark:text-emerald-300 flex items-center gap-1.5">
                  <CheckCircle size={16} weight="fill" /> 发布成功！
                </span>
                <a
                  href={singleResult.web_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs font-medium text-emerald-700 dark:text-emerald-300 hover:underline inline-flex items-center gap-1"
                >
                  在浏览器打开仓库 <ArrowSquareOut size={13} />
                </a>
              </div>
              <div className="font-mono text-[11px] text-[var(--ink-secondary)] break-all">{singleResult.repo_url}</div>
              <ul className="space-y-0.5 text-[11px] text-[var(--ink-secondary)] list-disc pl-4">
                {singleResult.steps.map((s, idx) => (
                  <li key={idx}>{s}</li>
                ))}
              </ul>
            </div>
          )}

          {batchResult && (
            <div className="space-y-2">
              <div className="p-3 rounded-xl bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium">
                批量发布完成：成功 {batchResult.succeeded_count} 个
                {batchResult.failed_count > 0 ? `，失败 ${batchResult.failed_count} 个` : ''}
              </div>
              {batchResult.results.length > 0 && (
                <div className="max-h-40 overflow-y-auto rounded-xl border border-[var(--border-subtle)] divide-y divide-[var(--border-subtle)]">
                  {batchResult.results.map((r) => (
                    <div key={r.id} className="px-3 py-2 flex items-center justify-between gap-2">
                      <span className="font-medium truncate">{r.name}</span>
                      <a
                        href={r.web_url}
                        target="_blank"
                        rel="noreferrer"
                        className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400 hover:underline inline-flex items-center gap-1 shrink-0"
                      >
                        {r.owner}/{r.repo_slug} <ArrowSquareOut size={11} />
                      </a>
                    </div>
                  ))}
                </div>
              )}
              {batchResult.errors.length > 0 && (
                <div className="p-3 rounded-xl bg-rose-500/10 text-rose-700 dark:text-rose-300 space-y-1 text-[11px]">
                  {batchResult.errors.map((err, i) => (
                    <div key={i}>{err}</div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={onOpenSettings}
            className="text-xs text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] inline-flex items-center gap-1"
          >
            <GearSix size={13} /> 管理 GitHub / Gitee Token
          </button>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="btn-secondary h-8 px-3 rounded-xl text-xs">
              {singleResult || batchResult ? '完成' : '取消'}
            </button>
            {!singleResult && !batchResult && (
              <button
                type="button"
                disabled={publishing || !hasToken}
                onClick={handlePublish}
                className="btn-primary h-8 px-4 rounded-xl text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                {publishing ? <CircleNotch size={13} className="animate-spin" /> : <CloudArrowUp size={14} />}
                {publishing
                  ? '正在自动建仓并推送…'
                  : mode === 'single'
                    ? `一键推送到 ${provider === 'gitee' ? 'Gitee' : 'GitHub'}`
                    : `批量推送 (${selectedIds.size})`}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
