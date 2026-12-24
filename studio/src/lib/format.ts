import type { HarnessId, SkillGrade, SkillVerdict } from '@shared/types';

export const HARNESS_META: Record<
  HarnessId,
  {
    name: string;
    short: string;
    dotColor: string;
    badgeBg: string;
    badgeText: string;
    hex: string;
  }
> = {
  codex: {
    name: 'Codex',
    short: 'CDX',
    dotColor: 'bg-emerald-600',
    badgeBg: 'bg-emerald-500/10 border-emerald-500/20',
    badgeText: 'text-emerald-700 dark:text-emerald-300',
    hex: '#059669',
  },
  antigravity: {
    name: 'Antigravity',
    short: 'AGY',
    dotColor: 'bg-blue-600',
    badgeBg: 'bg-blue-500/10 border-blue-500/20',
    badgeText: 'text-blue-700 dark:text-blue-300',
    hex: '#2563eb',
  },
  deepseek: {
    name: 'DeepSeek',
    short: 'DSH',
    dotColor: 'bg-violet-600',
    badgeBg: 'bg-violet-500/12 border-violet-500/25',
    badgeText: 'text-violet-700 dark:text-violet-300',
    hex: '#7c3aed',
  },
  t3code: {
    name: 'T3 Code',
    short: 'T3C',
    dotColor: 'bg-amber-600',
    badgeBg: 'bg-amber-500/12 border-amber-500/25',
    badgeText: 'text-amber-700 dark:text-amber-300',
    hex: '#d97706',
  },
};

export const GRADE_STYLE: Record<
  SkillGrade,
  { bg: string; text: string; ring: string; bar: string; label: string }
> = {
  S: {
    bg: 'bg-emerald-500/12 border-emerald-500/30',
    text: 'text-emerald-700 dark:text-emerald-300',
    ring: '#059669',
    bar: 'bg-emerald-500',
    label: '卓越 S',
  },
  A: {
    bg: 'bg-teal-500/12 border-teal-500/25',
    text: 'text-teal-700 dark:text-teal-300',
    ring: '#0d9488',
    bar: 'bg-teal-500',
    label: '优质 A',
  },
  B: {
    bg: 'bg-blue-500/10 border-blue-500/25',
    text: 'text-blue-700 dark:text-blue-300',
    ring: '#2563eb',
    bar: 'bg-blue-500',
    label: '良好 B',
  },
  C: {
    bg: 'bg-amber-500/12 border-amber-500/30',
    text: 'text-amber-700 dark:text-amber-300',
    ring: '#d97706',
    bar: 'bg-amber-500',
    label: '存疑 C',
  },
  D: {
    bg: 'bg-orange-500/14 border-orange-500/30',
    text: 'text-orange-700 dark:text-orange-300',
    ring: '#ea580c',
    bar: 'bg-orange-500',
    label: '偏弱 D',
  },
  F: {
    bg: 'bg-rose-500/14 border-rose-500/35',
    text: 'text-rose-700 dark:text-rose-300',
    ring: '#e11d48',
    bar: 'bg-rose-500',
    label: '失效 F',
  },
};

export const VERDICT_STYLE: Record<SkillVerdict, { bg: string; text: string; label: string }> = {
  keep: {
    bg: 'bg-emerald-500/10 border-emerald-500/25',
    text: 'text-emerald-700 dark:text-emerald-300',
    label: '精选保留',
  },
  optimize: {
    bg: 'bg-blue-500/10 border-blue-500/20',
    text: 'text-blue-700 dark:text-blue-300',
    label: '建议微调',
  },
  review: {
    bg: 'bg-amber-500/12 border-amber-500/30',
    text: 'text-amber-700 dark:text-amber-300',
    label: '待测甄别',
  },
  prune: {
    bg: 'bg-rose-500/12 border-rose-500/30',
    text: 'text-rose-700 dark:text-rose-300',
    label: '优先清理',
  },
};

export function formatTokens(tokens: number): string {
  if (tokens >= 1000000) return `${(tokens / 1000000).toFixed(2)}M`;
  if (tokens >= 10000) return `${(tokens / 1000).toFixed(1)}k`;
  if (tokens >= 1000) return `${(tokens / 1000).toFixed(1)}k`;
  return String(tokens);
}

export function formatTimeAgo(ts: number): string {
  if (!ts) return '—';
  const diff = Date.now() - ts;
  if (diff < 60_000) return '刚刚';
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
  if (diff < 86_400_000 * 30) return `${Math.floor(diff / 86_400_000)} 天前`;
  return new Date(ts).toLocaleDateString('zh-CN');
}
