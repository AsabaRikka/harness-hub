export function fmtTokens(n: number): string {
  if (!n || n <= 0) return '0';
  if (n >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(2)}B`;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(Math.round(n));
}

export function fmtWindow(n: number): string {
  if (!n) return '-';
  if (n >= 1_000_000) return `${n % 1_000_000 === 0 ? n / 1_000_000 : (n / 1_000_000).toFixed(1)}M`;
  return `${Math.round(n / 1_000)}K`;
}

export function fmtMoney(cny: number, usd: number, currency: 'CNY' | 'USD'): string {
  const val = currency === 'CNY' ? cny : usd;
  const sym = currency === 'CNY' ? '¥' : '$';
  if (val > 0 && val < 0.01) return `${sym}${val.toFixed(4)}`;
  return `${sym}${val.toFixed(2)}`;
}

export function fmtBytes(n: number): string {
  if (!n || n <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return i === 0 ? `${v} B` : `${v.toFixed(1)} ${units[i]}`;
}

export function fmtRelTime(ts: number): string {
  if (!ts) return '-';
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)}m`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)}d`;
  const d = new Date(ts * 1000);
  return `${d.getMonth() + 1}/${d.getDate()}`;
}

export function normalizeHubHarness(h: string): 'antigravity' | 'codex' | 'deepseek' | 't3code' {
  if (h === 'codex') return 'codex';
  if (h === 'deepseek') return 'deepseek';
  if (h === 't3code') return 't3code';
  return 'antigravity';
}
