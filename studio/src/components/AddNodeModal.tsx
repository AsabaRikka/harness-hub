import { useEffect, useState } from 'react';
import {
  ArrowsClockwise,
  Check,
  CheckCircle,
  Copy,
  Desktop,
  FolderOpen,
  HardDrives,
  PlugsConnected,
  WarningCircle,
  WifiHigh,
  X,
} from '@phosphor-icons/react';
import { hubApi, type DiscoveredCandidate, type RemoteNode } from '@/lib/hubApi';

interface AddNodeModalProps {
  open: boolean;
  editNode: RemoteNode | null;
  prefillCandidate: DiscoveredCandidate | null;
  discovered: DiscoveredCandidate[];
  onClose: () => void;
  onSaved: (node: RemoteNode, autoScan: boolean) => void;
}

type EditableMode = 'remote_agent' | 'mounted_dir' | 'harness_console';

const HARNESS_LABELS: Record<string, string> = {
  antigravity: 'Antigravity',
  codex: 'Codex',
  deepseek: 'DeepSeek',
};

export function AddNodeModal({
  open,
  editNode,
  prefillCandidate,
  discovered,
  onClose,
  onSaved,
}: AddNodeModalProps) {
  const [mode, setMode] = useState<EditableMode>('remote_agent');
  const [name, setName] = useState('');
  const [host, setHost] = useState('');
  const [port, setPort] = useState('3848');
  const [token, setToken] = useState('');
  const [connStr, setConnStr] = useState('');
  const [mountPath, setMountPath] = useState('');
  const [remoteHome, setRemoteHome] = useState('');

  const [probing, setProbing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [probeResult, setProbeResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);

  const cloudOrigin = typeof window !== 'undefined' ? window.location.origin : 'http://100.88.53.47:8788';
  const winInstallCmd = `curl.exe --noproxy "*" -fsSL ${cloudOrigin}/api/agent/install.ps1 | powershell -ExecutionPolicy Bypass -Command -`;
  const unixInstallCmd = `curl -fsSL ${cloudOrigin}/api/agent/install.sh | bash`;

  const copyInstallCmd = (key: string, txt: string) => {
    navigator.clipboard?.writeText(txt).then(() => {
      setCopiedCmd(key);
      window.setTimeout(() => setCopiedCmd(null), 2000);
    }).catch(() => {});
  };

  useEffect(() => {
    if (!open) return;
    setProbeResult(null);
    setError(null);
    setConnStr('');
    if (editNode) {
      const m: EditableMode =
        editNode.mode === 'mounted_dir' || editNode.mode === 'harness_console' ? editNode.mode : 'remote_agent';
      setMode(m);
      setName(editNode.name || '');
      setHost(editNode.host || '');
      setPort(String(editNode.port || (m === 'harness_console' ? 8788 : 3848)));
      setToken('');
      setMountPath(editNode.mount_path || '');
      setRemoteHome(editNode.remote_home || '');
    } else if (prefillCandidate) {
      const candMode: EditableMode =
        prefillCandidate.mode === 'remote_agent' && !prefillCandidate.has_token && prefillCandidate.source !== 'deskcraft'
          ? 'harness_console'
          : prefillCandidate.mode || 'harness_console';
      setMode(candMode);
      setName(prefillCandidate.name || '');
      setHost(prefillCandidate.host || '');
      setPort(String(candMode === 'harness_console' ? 8788 : prefillCandidate.port || 3848));
      setToken('');
      setMountPath('');
      setRemoteHome('');
    } else {
      setMode('harness_console');
      setName('');
      setHost('');
      setPort('8788');
      setToken('');
      setMountPath('');
      setRemoteHome('');
    }
  }, [open, editNode, prefillCandidate]);

  if (!open) return null;

  const handleModeSwitch = (next: EditableMode) => {
    setMode(next);
    setProbeResult(null);
    setError(null);
    if (next === 'harness_console' && (!port || port === '3848')) setPort('8788');
    if (next === 'remote_agent' && (!port || port === '8788')) setPort('3848');
  };

  const handleConnStrChange = (val: string) => {
    setConnStr(val);
    const trimmed = val.trim();
    if (!trimmed) return;
    // Parse DeskCraft format: NAME@HOST:PORT|TOKEN
    let main = trimmed;
    let tok = '';
    if (main.includes('|')) {
      const idx = main.indexOf('|');
      tok = main.slice(idx + 1).trim();
      main = main.slice(0, idx).trim();
    } else if (main.includes('#')) {
      const idx = main.indexOf('#');
      tok = main.slice(idx + 1).trim();
      main = main.slice(0, idx).trim();
    }
    main = main.replace(/^https?:\/\//i, '').replace(/\/+$/, '');
    let parsedName = '';
    if (main.includes('@')) {
      const idx = main.indexOf('@');
      parsedName = main.slice(0, idx).trim();
      main = main.slice(idx + 1).trim();
    }
    let parsedHost = main;
    let parsedPort = '';
    const lastColon = main.lastIndexOf(':');
    if (lastColon > 0 && /^\d+$/.test(main.slice(lastColon + 1))) {
      parsedHost = main.slice(0, lastColon).trim();
      parsedPort = main.slice(lastColon + 1).trim();
    }
    if (parsedName) setName(parsedName);
    if (parsedHost) setHost(parsedHost);
    if (parsedPort) setPort(parsedPort);
    if (tok) setToken(tok);
  };

  const applyCandidate = (c: DiscoveredCandidate) => {
    setMode(c.mode || 'remote_agent');
    setName(c.name);
    setHost(c.host);
    setPort(String(c.port || 3848));
    setToken('');
    setProbeResult(null);
    setError(null);
  };

  const handleProbe = async () => {
    setProbing(true);
    setError(null);
    setProbeResult(null);
    try {
      const res = await hubApi.probeNode({
        id: editNode?.id || undefined,
        mode,
        host: host.trim(),
        port: Number(port || (mode === 'harness_console' ? 8788 : 3848)),
        token: token.trim(),
        mount_path: mountPath.trim(),
        remote_home: remoteHome.trim(),
      });
      setProbeResult(res);
      if (res.remote_home && !remoteHome) {
        setRemoteHome(res.remote_home);
      }
      if (res.node_name && !name) {
        setName(res.node_name);
      }
    } catch (e: any) {
      setError(e?.message || '探测失败');
    } finally {
      setProbing(false);
    }
  };

  const handleSubmit = async (autoScan: boolean) => {
    setSaving(true);
    setError(null);
    try {
      const res = await hubApi.saveNode({
        id: editNode?.id || undefined,
        name: name.trim() || host.trim() || '远程电脑',
        mode,
        host: host.trim(),
        port: Number(port || (mode === 'harness_console' ? 8788 : 3848)),
        token: token.trim() || undefined,
        connection_string: connStr.trim() || undefined,
        mount_path: mountPath.trim() || undefined,
        remote_home: remoteHome.trim() || undefined,
      });
      onSaved(res.node, autoScan);
      onClose();
    } catch (e: any) {
      setError(e?.message || '保存节点失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 backdrop-blur-xs p-4">
      <div className="w-full max-w-xl rounded-2xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="px-5 py-4 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-sky-500/12 text-sky-600 dark:text-sky-400 flex items-center justify-center">
              <PlugsConnected size={18} weight="duotone" />
            </div>
            <div>
              <h2 className="text-sm font-bold">{editNode ? `编辑组网电脑 · ${editNode.name}` : '添加组网电脑的 Harness 环境'}</h2>
              <p className="text-[11px] text-[var(--ink-muted)]">
                支持直连 DeskCraft Remote Agent (3848)、已挂载网络盘，或远程 Harness 控制台
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-[var(--bg-subtle)] text-[var(--ink-muted)] transition"
          >
            <X size={16} />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 overflow-y-auto space-y-4">
          {/* Auto-discovered peers */}
          {discovered.length > 0 && !editNode && (
            <div className="space-y-2">
              <div className="text-[11px] font-semibold text-[var(--ink-secondary)] flex items-center gap-1.5">
                <WifiHigh size={13} className="text-sky-500" />
                <span>自动发现的组网设备（点击快速填入）</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {discovered.map((c) => (
                  <button
                    key={`${c.host}:${c.port}`}
                    type="button"
                    onClick={() => applyCandidate(c)}
                    className={`p-2.5 rounded-xl border text-left transition flex items-center justify-between gap-2 ${
                      host === c.host
                        ? 'border-sky-500 bg-sky-500/10'
                        : 'border-[var(--border-subtle)] bg-[var(--bg-subtle)]/50 hover:border-sky-500/40'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className={`w-1.5 h-1.5 rounded-full ${c.tailscale_online ? 'bg-emerald-500' : 'bg-slate-400'}`} />
                        <span className="text-xs font-semibold truncate">{c.name}</span>
                      </div>
                      <div className="text-[10.5px] font-mono text-[var(--ink-muted)] truncate mt-0.5">
                        {c.host}:{c.port}
                      </div>
                    </div>
                    <span
                      className={`text-[10px] px-1.5 py-0.5 rounded-md font-medium shrink-0 ${
                        c.source === 'deskcraft'
                          ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
                          : 'bg-sky-500/12 text-sky-700 dark:text-sky-300'
                      }`}
                    >
                      {c.source === 'deskcraft' ? (c.has_token ? 'DeskCraft · 含密钥' : 'DeskCraft') : 'Tailscale'}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Mode Tabs */}
          <div className="grid grid-cols-3 gap-1.5 p-1 rounded-xl bg-[var(--bg-subtle)] text-[11.5px]">
            {[
              { id: 'harness_console' as const, label: '远程控制台 (8788·推荐)', icon: Desktop },
              { id: 'remote_agent' as const, label: 'DeskCraft 远程节点', icon: HardDrives },
              { id: 'mounted_dir' as const, label: '已挂载网络盘', icon: FolderOpen },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => handleModeSwitch(tab.id)}
                className={`py-1.5 px-2 rounded-lg font-medium flex items-center justify-center gap-1.5 transition ${
                  mode === tab.id
                    ? 'bg-[var(--bg-surface)] text-[var(--ink-primary)] shadow-xs font-semibold'
                    : 'text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]'
                }`}
              >
                <tab.icon size={13} weight={mode === tab.id ? 'fill' : 'duotone'} />
                <span className="truncate">{tab.label}</span>
              </button>
            ))}
          </div>

          {/* Mode A: DeskCraft Connection String shortcut */}
          {mode === 'remote_agent' && (
            <div className="space-y-1">
              <label className="text-[11px] font-medium text-[var(--ink-secondary)]">
                粘贴 DeskCraft 连接串（可选，自动拆分主机、端口与密钥）
              </label>
              <input
                type="text"
                value={connStr}
                onChange={(e) => handleConnStrChange(e.target.value)}
                placeholder="例如：RIKKA@100.102.198.8:3848|tOjAjhPg..."
                className="w-full px-3 py-2 rounded-xl surface-subtle text-xs font-mono focus:outline-none focus:ring-2 focus:ring-sky-500/35"
              />
            </div>
          )}

          {/* Core Form Fields */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div className="space-y-1">
              <label className="text-[11px] font-medium text-[var(--ink-secondary)]">节点名称</label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如：RIKKA / 工作室主机"
                className="w-full px-3 py-2 rounded-xl surface-subtle text-xs focus:outline-none focus:ring-2 focus:ring-sky-500/35"
              />
            </div>

            {mode !== 'mounted_dir' ? (
              <div className="grid grid-cols-3 gap-2">
                <div className="col-span-2 space-y-1">
                  <label className="text-[11px] font-medium text-[var(--ink-secondary)]">Tailscale / 局域网 IP</label>
                  <input
                    type="text"
                    value={host}
                    onChange={(e) => setHost(e.target.value)}
                    placeholder="100.102.198.8"
                    className="w-full px-3 py-2 rounded-xl surface-subtle text-xs font-mono focus:outline-none focus:ring-2 focus:ring-sky-500/35"
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-[var(--ink-secondary)]">端口</label>
                  <input
                    type="number"
                    value={port}
                    onChange={(e) => setPort(e.target.value)}
                    className="w-full px-2.5 py-2 rounded-xl surface-subtle text-xs font-mono focus:outline-none focus:ring-2 focus:ring-sky-500/35"
                  />
                </div>
              </div>
            ) : (
              <div className="space-y-1">
                <label className="text-[11px] font-medium text-[var(--ink-secondary)]">远程用户目录（已挂载盘符）</label>
                <input
                  type="text"
                  value={mountPath}
                  onChange={(e) => setMountPath(e.target.value)}
                  placeholder="例如：Y:\C\Users\shin 或 R:\Users\shin"
                  className="w-full px-3 py-2 rounded-xl surface-subtle text-xs font-mono focus:outline-none focus:ring-2 focus:ring-sky-500/35"
                />
              </div>
            )}
          </div>

          {mode === 'remote_agent' && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1">
                <label className="text-[11px] font-medium text-[var(--ink-secondary)]">
                  访问密钥 Token {editNode?.has_token ? `（已保存 ${editNode.token_masked}，留空保持不变）` : '（已配对设备可留空自动复用）'}
                </label>
                <input
                  type="password"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder="留空则自动从 DeskCraft 配对列表匹配"
                  className="w-full px-3 py-2 rounded-xl surface-subtle text-xs font-mono focus:outline-none focus:ring-2 focus:ring-sky-500/35"
                />
              </div>
              <div className="space-y-1">
                <label className="text-[11px] font-medium text-[var(--ink-secondary)]">对方用户目录（留空自动探测）</label>
                <input
                  type="text"
                  value={remoteHome}
                  onChange={(e) => setRemoteHome(e.target.value)}
                  placeholder="例如：C:\Users\shin"
                  className="w-full px-3 py-2 rounded-xl surface-subtle text-xs font-mono focus:outline-none focus:ring-2 focus:ring-sky-500/35"
                />
              </div>
            </div>
          )}

          {/* Mode Explanation */}
          <div className="rounded-xl px-3.5 py-2.5 bg-[var(--bg-subtle)]/70 text-[11px] text-[var(--ink-secondary)] leading-relaxed">
            {mode === 'remote_agent' && (
              <>
                <b className="text-[var(--ink-primary)]">零额外部署</b>：直接复用对方已运行的{' '}
                <code className="font-mono text-[10.5px]">project 63 / remote-agent</code> (端口 3848)，一键增量拉取对方{' '}
                Antigravity、Codex、DeepSeek、T3 Code 的项目、对话、思考链与 Token 统计并在前端原生浏览。
              </>
            )}
            {mode === 'mounted_dir' && (
              <>
                <b className="text-[var(--ink-primary)]">盘符直读</b>：如果你已通过 DeskCraft WebDAV / SMB 把对方磁盘映射为本地盘符（如{' '}
                <code className="font-mono text-[10.5px]">Y:\C\Users\shin</code>），指定用户目录即可一键同步检索，不锁远端 SQLite。
              </>
            )}
            {mode === 'harness_console' && (
              <div className="space-y-2">
                <div>
                  <b className="text-[var(--ink-primary)]">双向实时管理 + 云同步直连</b>：对方电脑无需开浏览器 UI，只要运行轻量节点代理（默认监听 8788），即可在本控制台实时切换管理对方项目、会话、记忆并一键推拉云端包。
                </div>
                <div className="rounded-lg bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-2 space-y-1.5">
                  <div className="flex items-center justify-between text-[10.5px] font-medium text-[var(--ink-primary)]">
                    <span>新电脑一键接入命令（在对方电脑终端粘贴执行，自动安装+配好SSH+自动上线）</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <code className="flex-1 text-[10px] font-mono bg-[var(--bg-subtle)] px-2 py-1 rounded truncate select-all">
                      {winInstallCmd}
                    </code>
                    <button
                      type="button"
                      onClick={() => copyInstallCmd('win', winInstallCmd)}
                      className="shrink-0 h-6 px-2 rounded bg-sky-600 hover:bg-sky-700 text-white text-[10px] inline-flex items-center gap-1"
                    >
                      {copiedCmd === 'win' ? <Check size={11} /> : <Copy size={11} />}
                      <span>{copiedCmd === 'win' ? '已复制' : 'Win'}</span>
                    </button>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <code className="flex-1 text-[10px] font-mono bg-[var(--bg-subtle)] px-2 py-1 rounded truncate select-all">
                      {unixInstallCmd}
                    </code>
                    <button
                      type="button"
                      onClick={() => copyInstallCmd('unix', unixInstallCmd)}
                      className="shrink-0 h-6 px-2 rounded bg-[var(--bg-subtle)] hover:bg-[var(--border-subtle)] text-[var(--ink-primary)] text-[10px] inline-flex items-center gap-1"
                    >
                      {copiedCmd === 'unix' ? <Check size={11} /> : <Copy size={11} />}
                      <span>{copiedCmd === 'unix' ? '已复制' : 'Mac/Linux'}</span>
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Probe Result Banner */}
          {probeResult && (
            <div
              className={`rounded-xl px-3.5 py-2.5 border text-xs space-y-1.5 ${
                probeResult.online
                  ? 'border-emerald-500/35 bg-emerald-500/8 text-emerald-800 dark:text-emerald-200'
                  : 'border-amber-500/35 bg-amber-500/8 text-amber-800 dark:text-amber-200'
              }`}
            >
              <div className="flex items-center gap-1.5 font-semibold">
                {probeResult.online ? (
                  <>
                    <CheckCircle size={15} weight="fill" className="text-emerald-500" />
                    <span>连接成功！{probeResult.hostname ? `主机：${probeResult.hostname}` : ''}</span>
                  </>
                ) : (
                  <>
                    <WarningCircle size={15} weight="fill" className="text-amber-500" />
                    <span>暂未连通</span>
                  </>
                )}
              </div>
              {probeResult.error && <div className="text-[11px] opacity-90">{probeResult.error}</div>}
              {probeResult.online && (
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  {probeResult.remote_home && (
                    <span className="font-mono px-1.5 py-0.5 rounded bg-black/5 dark:bg-white/10">
                      {probeResult.remote_home}
                    </span>
                  )}
                  {(probeResult.harnesses_detected || []).map((h: string) => (
                    <span key={h} className="px-1.5 py-0.5 rounded bg-emerald-600/15 font-medium">
                      ✓ {HARNESS_LABELS[h] || h}
                    </span>
                  ))}
                  {probeResult.allow_terminal && (
                    <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-700 dark:text-sky-300">
                      高速清单检索已就绪
                    </span>
                  )}
                </div>
              )}
            </div>
          )}

          {error && (
            <div className="rounded-xl px-3.5 py-2.5 border border-rose-500/35 bg-rose-500/8 text-rose-700 dark:text-rose-300 text-xs">
              {error}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t border-[var(--border-subtle)] bg-[var(--bg-subtle)]/40 flex items-center justify-between gap-2">
          <button
            type="button"
            disabled={probing || saving}
            onClick={handleProbe}
            className="btn-secondary inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium"
          >
            <ArrowsClockwise size={13} className={probing ? 'animate-spin' : ''} />
            <span>{probing ? '探测中…' : '测试连通 & 探测环境'}</span>
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={saving}
              onClick={() => handleSubmit(false)}
              className="btn-secondary px-3 py-1.5 rounded-xl text-xs font-medium"
            >
              仅保存
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => handleSubmit(true)}
              className="btn-primary inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-semibold"
            >
              <PlugsConnected size={13} weight="bold" />
              <span>{saving ? '保存中…' : '保存并一键检索'}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
