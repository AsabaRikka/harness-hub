import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowsClockwise,
  CaretDown,
  CaretUp,
  CheckCircle,
  CheckSquare,
  CloudArrowDown,
  CloudArrowUp,
  FolderPlus,
  GitBranch,
  HardDrives,
  Key,
  Lock,
  MagnifyingGlass,
  PlugsConnected,
  Square,
  Trash,
  WarningCircle,
  X,
} from '@phosphor-icons/react';
import {
  fmtBytes,
  hubApi,
  type CloudProjectEntry,
  type CloudSyncConfig,
  type GitProviderId,
  type GitProvidersState,
  type HubIndex,
  type SshHostPreset,
} from '@/lib/hubApi';

interface Props {
  hubIndex: HubIndex | null;
  activeNodeKey?: string;
  onMutated: (msg: string, opId?: string, newIndex?: HubIndex) => void;
}

export function CloudServerSyncPanel({ hubIndex, activeNodeKey = '', onMutated }: Props) {
  const projects = hubIndex?.projects || [];
  const isCloudVault = Boolean((hubIndex?.stats as any)?.cloud_vault);

  // Server connection state
  const [connOpen, setConnOpen] = useState(true);
  const [cfg, setCfg] = useState<CloudSyncConfig>({
    host: '',
    port: 22,
    username: '',
    auth_mode: 'key',
    key_path: '',
    has_password: false,
    remote_dir: '~/harness_cloud_sync',
    last_connected_at: '',
    last_push_at: '',
    last_pull_at: '',
  });
  const [passwordDraft, setPasswordDraft] = useState('');
  const [sshHosts, setSshHosts] = useState<SshHostPreset[]>([]);
  const [testing, setTesting] = useState(false);
  const [loadingRemote, setLoadingRemote] = useState(false);
  const [connStatus, setConnStatus] = useState<{
    kind: 'ok' | 'err';
    text: string;
    detail?: string;
  } | null>(null);

  // Local Push column state
  const [localSearch, setLocalSearch] = useState('');
  const [localScope, setLocalScope] = useState<'active' | 'all' | 'inactive'>('active');
  const [selectedLocalIds, setSelectedLocalIds] = useState<Set<string>>(new Set());
  const [pushing, setPushing] = useState(false);

  // Remote Pull column state
  const [remoteSearch, setRemoteSearch] = useState('');
  const [remoteProjects, setRemoteProjects] = useState<CloudProjectEntry[]>([]);
  const [remoteDirResolved, setRemoteDirResolved] = useState('');
  const [selectedSlugs, setSelectedSlugs] = useState<Set<string>>(new Set());
  const [targetRoot, setTargetRoot] = useState('E:\\Harness');
  const [createEmptyDir, setCreateEmptyDir] = useState(true);
  const [pullHarnesses, setPullHarnesses] = useState<string[]>(['antigravity', 'codex', 'deepseek', 't3code']);
  const [pulling, setPulling] = useState(false);
  const [cloningKey, setCloningKey] = useState<string | null>(null);
  const [deletingRemote, setDeletingRemote] = useState(false);
  const [gitProviders, setGitProviders] = useState<GitProvidersState | null>(null);

  // Result banner
  const [banner, setBanner] = useState<{ kind: 'ok' | 'warn' | 'err'; title: string; detail: string } | null>(null);

  // Load config & infer default target root (re-sync when switching node)
  useEffect(() => {
    setRemoteProjects([]);
    setConnStatus(null);
    hubApi
      .getCloudSyncConfig()
      .then((res) => {
        setCfg(res.config);
        setSshHosts(res.ssh_hosts || []);
        if (res.config.host && res.config.last_connected_at) {
          setConnOpen(false);
          refreshRemote();
        } else {
          setConnOpen(true);
        }
      })
      .catch(() => {});
    hubApi
      .getGitProviders()
      .then((res) => setGitProviders(res.providers))
      .catch(() => {});
  }, [activeNodeKey]);

  useEffect(() => {
    const activeProjs = (hubIndex?.projects || []).filter((p) => p.exists && p.status !== 'inactive' && p.root_group);
    const firstRoot = activeProjs[0]?.path || hubIndex?.projects?.find((p) => p.exists && p.root_group)?.path || '';
    if (firstRoot) {
      const m = firstRoot.match(/^([a-zA-Z]:\\[^\\]+)[\\/](Project Directory|Working Directory)[\\/]/i);
      if (m) setTargetRoot(m[1]);
    }
  }, [activeNodeKey, hubIndex?.projects]);

  const refreshRemote = useCallback(async () => {
    setLoadingRemote(true);
    try {
      const res = await hubApi.listCloudProjects();
      setRemoteProjects(res.projects || []);
      setRemoteDirResolved(res.remote_dir || '');
      setConnStatus({
        kind: 'ok',
        text: `已连接 ${res.resolved_user}@${res.resolved_host}`,
        detail: `云端目录 ${res.remote_dir} · 共 ${res.projects.length} 个云端项目`,
      });
    } catch (e: any) {
      setConnStatus({ kind: 'err', text: e?.message || '拉取云端列表失败' });
    } finally {
      setLoadingRemote(false);
    }
  }, []);

  // Auto-load remote list once if host already configured
  useEffect(() => {
    if (cfg.host && cfg.last_connected_at && remoteProjects.length === 0 && !loadingRemote) {
      refreshRemote();
    }
  }, [cfg.host, cfg.last_connected_at]);

  const handleSaveAndTest = async () => {
    setTesting(true);
    setBanner(null);
    try {
      const payload = {
        ...cfg,
        ...(passwordDraft ? { password: passwordDraft } : {}),
      };
      const res = await hubApi.testCloudSync(payload);
      setPasswordDraft('');
      setConnStatus({
        kind: 'ok',
        text: `连接成功：${res.resolved_user}@${res.resolved_host}:${res.resolved_port} (${res.server_hostname})`,
        detail: `远端目录 ${res.remote_dir}${res.disk_free_mb != null ? ` · 可用空间 ${res.disk_free_mb} MB` : ''} · 已存 ${res.remote_project_count} 个项目`,
      });
      await refreshRemote();
    } catch (e: any) {
      setConnStatus({ kind: 'err', text: e?.message || 'SSH 连接失败' });
    } finally {
      setTesting(false);
    }
  };

  const applyHostPreset = (h: SshHostPreset) => {
    setCfg((prev) => ({
      ...prev,
      host: h.alias,
      port: h.port || 22,
      username: h.user || prev.username,
      auth_mode: 'key',
      key_path: h.identity_file || prev.key_path,
    }));
  };

  const visibleLocalProjects = useMemo(() => {
    const q = localSearch.trim().toLowerCase();
    return projects
      .filter((p) => {
        if (!p.exists || p.status === 'quarantined') return false;
        if (localScope === 'active' && (p.status === 'inactive' || p.status === 'archived')) return false;
        if (localScope === 'inactive' && p.status !== 'inactive') return false;
        if (q && !`${p.display_name} ${p.folder_name} ${p.path}`.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => (b.last_activity_ts || 0) - (a.last_activity_ts || 0));
  }, [projects, localSearch, localScope]);

  const visibleRemoteProjects = useMemo(() => {
    const q = remoteSearch.trim().toLowerCase();
    return remoteProjects.filter(
      (rp) =>
        !q ||
        `${rp.display_name} ${rp.folder_name} ${rp.git_remote_url} ${rp.source_host}`.toLowerCase().includes(q)
    );
  }, [remoteProjects, remoteSearch]);

  const toggleLocal = (id: string) => {
    setSelectedLocalIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleRemote = (slug: string) => {
    setSelectedSlugs((prev) => {
      const next = new Set(prev);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  };

  const toggleHarness = (h: string) => {
    setPullHarnesses((prev) => (prev.includes(h) ? prev.filter((x) => x !== h) : [...prev, h]));
  };

  const handlePush = async () => {
    const ids = Array.from(selectedLocalIds);
    if (!ids.length) return;
    setPushing(true);
    setBanner(null);
    try {
      const res = await hubApi.pushCloudProjects(ids);
      setSelectedLocalIds(new Set());
      await refreshRemote();
      const errNote = res.failed_count > 0 ? `（失败 ${res.failed_count}：${res.errors.slice(0, 2).join('；')}）` : '';
      setBanner({
        kind: res.failed_count > 0 ? 'warn' : 'ok',
        title: `已上传 ${res.pushed_count} 个项目会话到服务器`,
        detail: `已打包三端原生会话 + MEMORY.md + Gitee 地址并推送至 ${res.remote_dir}${errNote}`,
      });
      onMutated(`已备份 ${res.pushed_count} 个项目会话到服务器`);
    } catch (e: any) {
      setBanner({ kind: 'err', title: '上传到服务器失败', detail: e?.message || String(e) });
    } finally {
      setPushing(false);
    }
  };

  const handlePull = async () => {
    const slugs = Array.from(selectedSlugs);
    if (!slugs.length) return;
    if (pullHarnesses.length === 0) {
      setBanner({ kind: 'warn', title: '请至少勾选一个本地目标 Harness', detail: '至少选择 Antigravity / Codex / DeepSeek / T3 Code 之一' });
      return;
    }
    setPulling(true);
    setBanner(null);
    try {
      const res = await hubApi.pullCloudProjects({
        slugs,
        target_root: targetRoot.trim(),
        target_harnesses: pullHarnesses,
        create_empty_dir: createEmptyDir,
      });
      setSelectedSlugs(new Set());
      const pulledList = res.pulled || [];
      const pulledNames = pulledList
        .map((p) => p.display_name || p.slug)
        .filter(Boolean)
        .join('、');
      const createdDirs = pulledList.filter((p) => p.created_empty_dir).length;
      const totalAg = pulledList.reduce((acc, p) => acc + (p.restored?.antigravity || 0), 0);
      const totalCx = pulledList.reduce((acc, p) => acc + (p.restored?.codex || 0), 0);
      const totalDs = pulledList.reduce((acc, p) => acc + (p.restored?.deepseek || 0), 0);
      const totalT3 = pulledList.reduce((acc, p) => acc + (p.restored?.t3code || 0), 0);
      const skipAg = pulledList.reduce((acc, p) => acc + (p.skipped?.antigravity || 0), 0);
      const skipCx = pulledList.reduce((acc, p) => acc + (p.skipped?.codex || 0), 0);
      const skipDs = pulledList.reduce((acc, p) => acc + (p.skipped?.deepseek || 0), 0);
      const skipT3 = pulledList.reduce((acc, p) => acc + (p.skipped?.t3code || 0), 0);
      const totalRestored = totalAg + totalCx + totalDs + totalT3;
      const totalSkipped = skipAg + skipCx + skipDs + skipT3;
      const allWarnings = Array.from(new Set(pulledList.flatMap((p) => p.warnings || []).filter(Boolean)));
      const skipNote = totalSkipped > 0 ? ` · 本地已存在跳过 AG ${skipAg} / Codex ${skipCx} / DS ${skipDs} / T3 ${skipT3} 条` : '';
      const warnNote = allWarnings.length ? ` · 提示：${allWarnings.join('；')}` : '';

      setBanner({
        kind: res.failed_count > 0 || allWarnings.length > 0 || (totalRestored === 0 && totalSkipped > 0) ? 'warn' : 'ok',
        title: `已从服务器拉取并加载 ${res.pulled_count} 个项目${pulledNames ? `：${pulledNames}` : ''}`,
        detail: `新建空白项目目录 ${createdDirs} 个 · 原生注入 AG ${totalAg} / Codex ${totalCx} / DS ${totalDs} / T3 ${totalT3} 条会话${skipNote}${warnNote}`,
      });
      onMutated(`已从服务器拉取 ${res.pulled_count} 个项目会话`, res.op_id, res.index);
      await refreshRemote();
    } catch (e: any) {
      setBanner({ kind: 'err', title: '从服务器拉取失败', detail: e?.message || String(e) });
    } finally {
      setPulling(false);
    }
  };

  const getProviderUrls = (rp: CloudProjectEntry) => {
    const raw = (rp.git_remote_url || '').trim();
    const ghUrl = (rp.github_url || (raw.toLowerCase().includes('github.com') ? raw : '')).trim();
    const gtUrl = (rp.gitee_url || (raw.toLowerCase().includes('gitee.com') ? raw : '')).trim();
    return { ghUrl, gtUrl };
  };

  const handleGitClone = async (rp: CloudProjectEntry, provider: GitProviderId) => {
    if (isCloudVault) {
      setBanner({
        kind: 'warn',
        title: '当前位于「服务器」云库节点',
        detail: '请先在左上角切换到目标电脑（例如 DESKTOP-3QLLIBL 或 DESKTOP-CQMMQS0），再拉取代码到该电脑目录。',
      });
      return;
    }
    const { ghUrl, gtUrl } = getProviderUrls(rp);
    const recordedUrl = provider === 'github' ? ghUrl : gtUrl;
    const otherUrl = provider === 'github' ? gtUrl : ghUrl;
    const provLabel = provider === 'github' ? 'GitHub' : 'Gitee';
    let prefill = recordedUrl;
    if (!prefill) {
      const uname = gitProviders?.[provider]?.username;
      const tailMatch = (otherUrl || rp.git_remote_url || '').match(/\/([^/]+?)(?:\.git)?$/);
      const guessedSlug = tailMatch?.[1] || rp.slug.replace(/_[0-9a-f]{6}$/i, '');
      if (uname && guessedSlug) {
        prefill = `https://${provider}.com/${uname}/${guessedSlug}.git`;
      }
    }
    const url = (
      recordedUrl ||
      window.prompt(`请输入项目「${rp.display_name}」的 ${provLabel} 仓库地址：`, prefill) ||
      ''
    ).trim();
    if (!url) return;

    const busyKey = `${rp.slug}:${provider}`;
    setCloningKey(busyKey);
    setBanner(null);
    try {
      const res = await hubApi.cloudGitClone({
        project_id: rp.local_project_id,
        path: rp.local_path,
        target_root: targetRoot.trim(),
        root_group: rp.root_group,
        folder_name: rp.folder_name,
        provider,
        git_remote_url: url,
        branch: rp.git_branch,
      });
      onMutated(`已从 ${provLabel} 拉取「${rp.display_name}」代码到 ${res.path}`, undefined, res.index);
      setBanner({
        kind: 'ok',
        title: `${provLabel} 代码拉取完成：${rp.display_name}`,
        detail: `分支 ${res.branch} 已检出至 ${res.path}（.harness/ 已自动加入 .git/info/exclude）`,
      });
      await refreshRemote();
    } catch (e: any) {
      setBanner({ kind: 'err', title: `拉取 ${provLabel} 代码失败：${rp.display_name}`, detail: e?.message || String(e) });
    } finally {
      setCloningKey(null);
    }
  };

  const handleDeleteRemote = async () => {
    const slugs = Array.from(selectedSlugs);
    if (!slugs.length) return;
    if (!window.confirm(`确定从服务器云端目录删除选中的 ${slugs.length} 个项目备份包吗？（不会影响任何本地项目和会话）`)) return;
    setDeletingRemote(true);
    try {
      const res = await hubApi.deleteCloudProjects(slugs);
      setSelectedSlugs(new Set());
      await refreshRemote();
      setBanner({
        kind: 'ok',
        title: `已清理 ${res.deleted_count} 个服务器云端备份`,
        detail: '本地项目文件与会话未受影响',
      });
    } catch (e: any) {
      setBanner({ kind: 'err', title: '删除云端备份失败', detail: e?.message || String(e) });
    } finally {
      setDeletingRemote(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* 1. Server SSH/SFTP Connection Card */}
      <div className="surface-card rounded-2xl overflow-hidden">
        <div
          onClick={() => setConnOpen((v) => !v)}
          className="px-4 py-3 flex flex-wrap items-center justify-between gap-2 cursor-pointer hover:bg-[var(--bg-subtle)]/40 transition"
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <HardDrives size={16} className="text-sky-500 shrink-0" />
            <span className="text-xs font-semibold">SSH / SFTP 个人服务器云库</span>
            {connStatus?.kind === 'ok' ? (
              <span className="text-[11px] px-2 py-0.5 rounded-full bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 font-medium truncate">
                ● {connStatus.text}
              </span>
            ) : cfg.host ? (
              <span className="text-[11px] px-2 py-0.5 rounded-full bg-[var(--bg-subtle)] text-[var(--ink-muted)] font-mono">
                {cfg.username || 'root'}@{cfg.host}:{cfg.port || 22}
              </span>
            ) : (
              <span className="text-[11px] text-amber-600 dark:text-amber-400">未配置服务器连接</span>
            )}
          </div>
          <div className="flex items-center gap-2 text-xs">
            {cfg.host && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  refreshRemote();
                }}
                disabled={loadingRemote}
                className="btn-secondary h-7 px-2.5 rounded-lg text-[11px] inline-flex items-center gap-1"
              >
                <ArrowsClockwise size={12} className={loadingRemote ? 'animate-spin' : ''} />
                刷新云端
              </button>
            )}
            <span className="text-[var(--ink-muted)] inline-flex items-center gap-1 text-[11px]">
              {connOpen ? <CaretUp size={13} /> : <CaretDown size={13} />}
              {connOpen ? '收起配置' : '连接设置'}
            </span>
          </div>
        </div>

        {connOpen && (
          <div className="px-4 pb-4 pt-2 border-t border-[var(--border-subtle)] space-y-3 text-xs">
            {sshHosts.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] text-[var(--ink-muted)]">从 ~/.ssh/config 快选主机：</span>
                {sshHosts.map((h) => (
                  <button
                    key={h.alias}
                    type="button"
                    onClick={() => applyHostPreset(h)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-mono border transition ${
                      cfg.host === h.alias
                        ? 'bg-sky-500/15 border-sky-500/40 text-sky-700 dark:text-sky-300 font-semibold'
                        : 'bg-[var(--bg-subtle)] border-transparent hover:border-[var(--border-strong)]'
                    }`}
                    title={`${h.user || 'root'}@${h.hostname}:${h.port}`}
                  >
                    {h.alias} ({h.hostname})
                  </button>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2.5">
              <div className="lg:col-span-2">
                <label className="block text-[11px] text-[var(--ink-muted)] mb-1">服务器 IP / SSH Alias</label>
                <input
                  value={cfg.host}
                  onChange={(e) => setCfg({ ...cfg, host: e.target.value })}
                  placeholder="例: 1.2.3.4 或 ~/.ssh/config 别名"
                  className="w-full h-8 px-2.5 rounded-lg bg-[var(--bg-canvas)] border border-[var(--border-strong)] font-mono outline-none focus:border-[var(--accent)]"
                />
              </div>
              <div>
                <label className="block text-[11px] text-[var(--ink-muted)] mb-1">端口</label>
                <input
                  type="number"
                  value={cfg.port}
                  onChange={(e) => setCfg({ ...cfg, port: Number(e.target.value) || 22 })}
                  className="w-full h-8 px-2.5 rounded-lg bg-[var(--bg-canvas)] border border-[var(--border-strong)] font-mono outline-none"
                />
              </div>
              <div>
                <label className="block text-[11px] text-[var(--ink-muted)] mb-1">用户名</label>
                <input
                  value={cfg.username}
                  onChange={(e) => setCfg({ ...cfg, username: e.target.value })}
                  placeholder="root / ubuntu"
                  className="w-full h-8 px-2.5 rounded-lg bg-[var(--bg-canvas)] border border-[var(--border-strong)] font-mono outline-none"
                />
              </div>
              <div>
                <label className="block text-[11px] text-[var(--ink-muted)] mb-1">认证方式</label>
                <div className="grid grid-cols-2 gap-1 h-8 p-0.5 rounded-lg bg-[var(--bg-subtle)]">
                  <button
                    type="button"
                    onClick={() => setCfg({ ...cfg, auth_mode: 'key' })}
                    className={`rounded-md inline-flex items-center justify-center gap-1 text-[11px] font-medium transition ${
                      cfg.auth_mode === 'key' ? 'bg-[var(--bg-surface)] shadow-2xs text-[var(--ink-primary)]' : 'text-[var(--ink-muted)]'
                    }`}
                  >
                    <Key size={11} /> 密钥
                  </button>
                  <button
                    type="button"
                    onClick={() => setCfg({ ...cfg, auth_mode: 'password' })}
                    className={`rounded-md inline-flex items-center justify-center gap-1 text-[11px] font-medium transition ${
                      cfg.auth_mode === 'password' ? 'bg-[var(--bg-surface)] shadow-2xs text-[var(--ink-primary)]' : 'text-[var(--ink-muted)]'
                    }`}
                  >
                    <Lock size={11} /> 密码
                  </button>
                </div>
              </div>
              <div>
                <label className="block text-[11px] text-[var(--ink-muted)] mb-1">
                  {cfg.auth_mode === 'key' ? '私钥路径（可留空自动找）' : cfg.has_password ? 'SSH 密码（已保存，留空不变）' : 'SSH 密码'}
                </label>
                {cfg.auth_mode === 'key' ? (
                  <input
                    value={cfg.key_path}
                    onChange={(e) => setCfg({ ...cfg, key_path: e.target.value })}
                    placeholder="~/.ssh/id_ed25519"
                    className="w-full h-8 px-2.5 rounded-lg bg-[var(--bg-canvas)] border border-[var(--border-strong)] font-mono outline-none"
                  />
                ) : (
                  <input
                    type="password"
                    value={passwordDraft}
                    onChange={(e) => setPasswordDraft(e.target.value)}
                    placeholder={cfg.has_password ? '••••••••' : '输入 SSH 密码'}
                    className="w-full h-8 px-2.5 rounded-lg bg-[var(--bg-canvas)] border border-[var(--border-strong)] font-mono outline-none"
                  />
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-end justify-between gap-3">
              <div className="flex-1 min-w-[240px]">
                <label className="block text-[11px] text-[var(--ink-muted)] mb-1">服务器云端存储目录（免部署服务端，直接 SFTP 存取）</label>
                <input
                  value={cfg.remote_dir}
                  onChange={(e) => setCfg({ ...cfg, remote_dir: e.target.value })}
                  placeholder="~/harness_cloud_sync"
                  className="w-full h-8 px-2.5 rounded-lg bg-[var(--bg-canvas)] border border-[var(--border-strong)] font-mono outline-none"
                />
              </div>
              <button
                type="button"
                disabled={testing || !cfg.host.trim()}
                onClick={handleSaveAndTest}
                className="btn-primary h-8 px-4 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <PlugsConnected size={14} weight="bold" />
                {testing ? '连接测试中…' : '保存并测试连接'}
              </button>
            </div>

            {connStatus && (
              <div
                className={`px-3 py-2 rounded-xl text-[11.5px] border ${
                  connStatus.kind === 'ok'
                    ? 'bg-emerald-500/8 border-emerald-500/30 text-emerald-800 dark:text-emerald-200'
                    : 'bg-rose-500/8 border-rose-500/30 text-rose-700 dark:text-rose-300'
                }`}
              >
                <div className="font-semibold">{connStatus.text}</div>
                {connStatus.detail && <div className="text-[11px] opacity-85 font-mono">{connStatus.detail}</div>}
              </div>
            )}
          </div>
        )}
      </div>

      {banner && (
        <div
          className={`rounded-2xl px-4 py-3 text-xs border flex items-start justify-between gap-3 ${
            banner.kind === 'ok'
              ? 'bg-emerald-500/8 border-emerald-500/30 text-emerald-900 dark:text-emerald-200'
              : banner.kind === 'warn'
                ? 'bg-amber-500/10 border-amber-500/35 text-amber-900 dark:text-amber-200'
                : 'bg-rose-500/8 border-rose-500/30 text-rose-700 dark:text-rose-300'
          }`}
        >
          <div className="flex items-start gap-2.5 min-w-0">
            {banner.kind === 'ok' ? (
              <CheckCircle size={16} weight="fill" className="text-emerald-500 shrink-0 mt-0.5" />
            ) : (
              <WarningCircle
                size={16}
                weight="fill"
                className={`${banner.kind === 'warn' ? 'text-amber-500' : 'text-rose-500'} shrink-0 mt-0.5`}
              />
            )}
            <div className="space-y-0.5 min-w-0">
              <div className="font-semibold">{banner.title}</div>
              <div className="opacity-90 break-all">{banner.detail}</div>
            </div>
          </div>
          <button type="button" onClick={() => setBanner(null)} className="opacity-60 hover:opacity-100">
            <X size={14} />
          </button>
        </div>
      )}

      {/* 2. Two-Column Push (Local -> Server) & Pull (Server -> New PC) Workbench */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
        {/* Left: Upload local projects to server */}
        <div className="surface-card rounded-2xl overflow-hidden flex flex-col">
          <div className="p-4 border-b border-[var(--border-subtle)] space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <CloudArrowUp size={16} weight="fill" className="text-sky-500" />
                <span className="text-xs font-semibold">1. 备份本地项目会话到服务器</span>
              </div>
              <button
                type="button"
                disabled={pushing || selectedLocalIds.size === 0}
                onClick={handlePush}
                className="btn-primary h-8 px-3.5 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-45"
              >
                <CloudArrowUp size={14} weight="bold" />
                {pushing ? '打包上传中…' : `上传到服务器 (${selectedLocalIds.size})`}
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <div className="relative flex-1 min-w-[160px]">
                <MagnifyingGlass size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
                <input
                  value={localSearch}
                  onChange={(e) => setLocalSearch(e.target.value)}
                  placeholder="筛选本地项目…"
                  className="w-full h-7 pl-7 pr-6 rounded-lg bg-[var(--bg-subtle)] outline-none"
                />
              </div>
              <select
                value={localScope}
                onChange={(e) => setLocalScope(e.target.value as any)}
                className="h-7 px-2 rounded-lg bg-[var(--bg-subtle)] border border-[var(--border-subtle)] outline-none"
              >
                <option value="active">仅活跃项目</option>
                <option value="inactive">仅休眠项目</option>
                <option value="all">全部本地项目</option>
              </select>
              <button
                type="button"
                onClick={() => setSelectedLocalIds(new Set(visibleLocalProjects.map((p) => p.id)))}
                className="text-sky-600 dark:text-sky-400 hover:underline px-1"
              >
                全选
              </button>
              <button
                type="button"
                onClick={() =>
                  setSelectedLocalIds(
                    new Set(visibleLocalProjects.filter((p) => (p.conversation_count || 0) > 0).map((p) => p.id))
                  )
                }
                className="text-emerald-600 dark:text-emerald-400 hover:underline px-1"
              >
                只选有会话
              </button>
              {selectedLocalIds.size > 0 && (
                <button
                  type="button"
                  onClick={() => setSelectedLocalIds(new Set())}
                  className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                >
                  清空
                </button>
              )}
            </div>
          </div>

          <div className="divide-y divide-[var(--border-subtle)] max-h-[540px] overflow-y-auto">
            {visibleLocalProjects.length === 0 ? (
              <div className="p-8 text-center text-xs text-[var(--ink-muted)]">没有匹配的本地项目</div>
            ) : (
              visibleLocalProjects.map((p) => {
                const checked = selectedLocalIds.has(p.id);
                const hc = p.harness_counts || {};
                return (
                  <div
                    key={p.id}
                    onClick={() => toggleLocal(p.id)}
                    className={`px-4 py-2.5 flex items-center justify-between gap-2.5 cursor-pointer transition text-xs ${
                      checked ? 'bg-sky-500/8' : 'hover:bg-[var(--bg-subtle)]/50'
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <span className={checked ? 'text-sky-600 dark:text-sky-400' : 'text-[var(--ink-muted)]'}>
                        {checked ? <CheckSquare size={15} weight="fill" /> : <Square size={15} />}
                      </span>
                      <div className="min-w-0">
                        <div className="font-medium truncate flex items-center gap-1.5">
                          <span className="truncate">{p.display_name || p.folder_name}</span>
                          {p.is_git && (
                            <span className="text-[9.5px] px-1.5 py-0.2 rounded bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 font-mono">
                              git
                            </span>
                          )}
                        </div>
                        <div className="text-[10.5px] text-[var(--ink-muted)] font-mono truncate">{p.path}</div>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0 text-[10.5px] font-mono">
                      {!!hc.antigravity && <span className="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-700 dark:text-emerald-300">AG {hc.antigravity}</span>}
                      {!!hc.codex && <span className="px-1.5 py-0.5 rounded bg-sky-500/10 text-sky-700 dark:text-sky-300">CX {hc.codex}</span>}
                      {!!hc.deepseek && <span className="px-1.5 py-0.5 rounded bg-purple-500/10 text-purple-700 dark:text-purple-300">DS {hc.deepseek}</span>}
                      {!!hc.t3code && <span className="px-1.5 py-0.5 rounded bg-amber-500/12 text-amber-700 dark:text-amber-300">T3 {hc.t3code}</span>}
                      {p.conversation_count === 0 && <span className="text-[var(--ink-muted)]">0话</span>}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right: Pull from server -> auto-create empty folder -> optional Gitee clone */}
        <div className="surface-card rounded-2xl overflow-hidden flex flex-col">
          <div className="p-4 border-b border-[var(--border-subtle)] space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <CloudArrowDown size={16} weight="fill" className="text-emerald-500" />
                <span className="text-xs font-semibold">2. 从服务器拉取到本机（自动建空白项目目录）</span>
              </div>
              <div className="flex items-center gap-1.5">
                {selectedSlugs.size > 0 && (
                  <button
                    type="button"
                    disabled={deletingRemote}
                    onClick={handleDeleteRemote}
                    className="h-8 px-2.5 rounded-xl text-xs bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 inline-flex items-center gap-1"
                    title="从服务器移除选中云端包"
                  >
                    <Trash size={13} /> 删云端
                  </button>
                )}
                <button
                  type="button"
                  disabled={pulling || selectedSlugs.size === 0 || isCloudVault}
                  onClick={handlePull}
                  className="h-8 px-3.5 rounded-xl text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white inline-flex items-center gap-1.5 disabled:opacity-45"
                >
                  <FolderPlus size={14} weight="bold" />
                  {pulling ? '拉取加载中…' : `拉取并建空白目录 (${selectedSlugs.size})`}
                </button>
              </div>
            </div>

            {isCloudVault && (
              <div className="rounded-xl px-3 py-2 bg-amber-500/12 border border-amber-500/30 text-[11px] text-amber-800 dark:text-amber-200">
                当前选中节点为「服务器」云库（仅用于备份存储）。请先在左上角切换到目标电脑（如 <strong>DESKTOP-3QLLIBL</strong> 或 <strong>DESKTOP-CQMMQS0</strong>），再拉取会话或代码。
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px]">
              <div>
                <label className="block text-[10.5px] text-[var(--ink-muted)] mb-0.5">本机工作区根目录</label>
                <input
                  value={targetRoot}
                  onChange={(e) => setTargetRoot(e.target.value)}
                  placeholder="E:\Harness 或 D:\Harness"
                  className="w-full h-7 px-2.5 rounded-lg bg-[var(--bg-subtle)] font-mono outline-none"
                />
              </div>
              <div className="flex flex-col justify-end gap-1">
                <label className="inline-flex items-center gap-1.5 cursor-pointer text-[11px]">
                  <input
                    type="checkbox"
                    checked={createEmptyDir}
                    onChange={(e) => setCreateEmptyDir(e.target.checked)}
                  />
                  <span>本地不存在时自动创建空白项目目录（等拉代码）</span>
                </label>
                <div className="flex items-center gap-2 text-[10.5px]">
                  <span className="text-[var(--ink-muted)]">写入端:</span>
                  {[
                    { id: 'antigravity', label: 'AG' },
                    { id: 'codex', label: 'Codex' },
                    { id: 'deepseek', label: 'DS' },
                    { id: 't3code', label: 'T3' },
                  ].map((h) => (
                    <label key={h.id} className="inline-flex items-center gap-1 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={pullHarnesses.includes(h.id)}
                        onChange={() => toggleHarness(h.id)}
                      />
                      <span>{h.label}</span>
                    </label>
                  ))}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2 text-[11px]">
              <div className="relative flex-1">
                <MagnifyingGlass size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-muted)]" />
                <input
                  value={remoteSearch}
                  onChange={(e) => setRemoteSearch(e.target.value)}
                  placeholder="筛选云端项目 / GitHub & Gitee 地址 / 来源主机…"
                  className="w-full h-7 pl-7 pr-6 rounded-lg bg-[var(--bg-subtle)] outline-none"
                />
              </div>
              <button
                type="button"
                onClick={() => setSelectedSlugs(new Set(visibleRemoteProjects.map((p) => p.slug)))}
                className="text-emerald-600 dark:text-emerald-400 hover:underline px-1"
              >
                全选
              </button>
              <button
                type="button"
                onClick={() =>
                  setSelectedSlugs(new Set(visibleRemoteProjects.filter((p) => !p.local_exists).map((p) => p.slug)))
                }
                className="text-sky-600 dark:text-sky-400 hover:underline px-1"
              >
                仅选本地缺失
              </button>
              {selectedSlugs.size > 0 && (
                <button
                  type="button"
                  onClick={() => setSelectedSlugs(new Set())}
                  className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                >
                  清空
                </button>
              )}
            </div>
          </div>

          <div className="divide-y divide-[var(--border-subtle)] max-h-[540px] overflow-y-auto">
            {visibleRemoteProjects.length === 0 ? (
              <div className="p-8 text-center text-xs text-[var(--ink-muted)] space-y-1">
                <div>{remoteDirResolved ? '云端暂无项目备份' : '请先在上方保存并连接你的 SSH 服务器，然后点击「刷新云端」'}</div>
              </div>
            ) : (
              visibleRemoteProjects.map((rp) => {
                const checked = selectedSlugs.has(rp.slug);
                const c = rp.counts || { total: 0, antigravity: 0, codex: 0, deepseek: 0, t3code: 0 };
                return (
                  <div
                    key={rp.slug}
                    onClick={() => toggleRemote(rp.slug)}
                    className={`px-4 py-3 space-y-1.5 cursor-pointer transition text-xs ${
                      checked ? 'bg-emerald-500/8' : 'hover:bg-[var(--bg-subtle)]/50'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-start gap-2.5 min-w-0">
                        <span className={`mt-0.5 ${checked ? 'text-emerald-600 dark:text-emerald-400' : 'text-[var(--ink-muted)]'}`}>
                          {checked ? <CheckSquare size={15} weight="fill" /> : <Square size={15} />}
                        </span>
                        <div className="min-w-0 space-y-0.5">
                          <div className="font-semibold flex flex-wrap items-center gap-1.5">
                            <span className="truncate">{rp.display_name || rp.folder_name}</span>
                            {rp.local_exists ? (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 font-medium">
                                本地已有{rp.local_has_git ? ' (含Git)' : ' (待拉代码)'}
                              </span>
                            ) : (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/12 text-sky-700 dark:text-sky-300 font-medium">
                                本地缺失 · 自动建空白目录
                              </span>
                            )}
                          </div>
                          <div className="text-[10.5px] text-[var(--ink-muted)] font-mono flex flex-wrap items-center gap-2">
                            <span>{rp.root_group}/{rp.folder_name}</span>
                            <span>· 来源 {rp.source_host}</span>
                            {rp.bundle_bytes ? <span>· {fmtBytes(rp.bundle_bytes)}</span> : null}
                            <span>· {rp.updated_at}</span>
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-1 shrink-0 text-[10.5px] font-mono">
                        {!!c.antigravity && <span className="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-700 dark:text-emerald-300">AG {c.antigravity}</span>}
                        {!!c.codex && <span className="px-1.5 py-0.5 rounded bg-sky-500/10 text-sky-700 dark:text-sky-300">CX {c.codex}</span>}
                        {!!c.deepseek && <span className="px-1.5 py-0.5 rounded bg-purple-500/10 text-purple-700 dark:text-purple-300">DS {c.deepseek}</span>}
                        {!!c.t3code && <span className="px-1.5 py-0.5 rounded bg-amber-500/12 text-amber-700 dark:text-amber-300">T3 {c.t3code}</span>}
                      </div>
                    </div>

                    {(() => {
                      const { ghUrl, gtUrl } = getProviderUrls(rp);
                      const busyGh = cloningKey === `${rp.slug}:github`;
                      const busyGt = cloningKey === `${rp.slug}:gitee`;
                      return (
                        <div
                          className="pl-6 flex flex-wrap items-center justify-between gap-2 text-[11px]"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <span className="font-mono text-[var(--ink-muted)] truncate inline-flex items-center gap-1.5 min-w-0">
                            <GitBranch size={12} className="shrink-0 text-emerald-600" />
                            <span className="truncate">
                              {ghUrl || gtUrl || rp.git_remote_url || '未记录 GitHub / Gitee 地址（可点右侧手动填入拉取）'}
                              {rp.git_branch ? ` (${rp.git_branch})` : ''}
                            </span>
                          </span>
                          {!isCloudVault && (
                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                type="button"
                                disabled={cloningKey !== null}
                                onClick={() => handleGitClone(rp, 'github')}
                                title={ghUrl ? `从 GitHub 拉取：${ghUrl}` : '填写或从 GitHub 仓库拉取代码'}
                                className={`h-6 px-2.5 rounded-lg text-[10.5px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50 ${
                                  ghUrl
                                    ? 'bg-slate-900 hover:bg-slate-800 dark:bg-slate-100 dark:hover:bg-white dark:text-slate-900 text-white'
                                    : 'bg-[var(--bg-subtle)] hover:bg-slate-900 hover:text-white border border-[var(--border-strong)]'
                                }`}
                              >
                                <GitBranch size={11} />
                                {busyGh ? 'GitHub 拉取中…' : '从 GitHub 拉取'}
                              </button>
                              <button
                                type="button"
                                disabled={cloningKey !== null}
                                onClick={() => handleGitClone(rp, 'gitee')}
                                title={gtUrl ? `从 Gitee 拉取：${gtUrl}` : '填写或从 Gitee 仓库拉取代码'}
                                className={`h-6 px-2.5 rounded-lg text-[10.5px] font-medium inline-flex items-center gap-1 transition disabled:opacity-50 ${
                                  gtUrl
                                    ? 'bg-rose-600 hover:bg-rose-700 text-white'
                                    : 'bg-[var(--bg-subtle)] hover:bg-rose-600 hover:text-white border border-[var(--border-strong)]'
                                }`}
                              >
                                <GitBranch size={11} />
                                {busyGt ? 'Gitee 拉取中…' : '从 Gitee 拉取'}
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })()}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
