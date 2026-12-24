import { X } from '@phosphor-icons/react';

interface DiffModalProps {
  diffModal: { title: string; content: string } | null;
  onClose: () => void;
}

export function GitDiffModal({ diffModal, onClose }: DiffModalProps) {
  if (!diffModal) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative w-full max-w-3xl surface-card rounded-2xl overflow-hidden shadow-2xl">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <h3 className="text-sm font-semibold font-mono truncate">{diffModal.title}</h3>
          <button type="button" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
        <div className="p-4 max-h-[70vh] overflow-auto bg-[var(--bg-canvas)] font-mono text-xs leading-relaxed">
          {diffModal.content.split('\n').map((line, i) => (
            <div
              key={i}
              className={`px-2 whitespace-pre ${
                line.startsWith('+') && !line.startsWith('+++')
                  ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
                  : line.startsWith('-') && !line.startsWith('---')
                    ? 'bg-rose-500/12 text-rose-700 dark:text-rose-300'
                    : line.startsWith('@@')
                      ? 'text-blue-600 dark:text-blue-400 font-semibold'
                      : 'text-[var(--ink-secondary)]'
              }`}
            >
              {line || ' '}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

interface BranchModalProps {
  open: boolean;
  value: string;
  onChange: (v: string) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export function GitBranchModal({ open, value, onChange, onClose, onConfirm }: BranchModalProps) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative w-full max-w-md surface-card rounded-2xl overflow-hidden shadow-2xl">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <h3 className="text-sm font-semibold">新建 Git 分支</h3>
          <button type="button" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
        <div className="p-5">
          <input
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') onConfirm();
            }}
            placeholder="feat/new-feature"
            className="w-full h-9 px-3 rounded-xl font-mono text-xs bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
          />
        </div>
        <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
          <button type="button" onClick={onClose} className="btn-secondary h-8 px-3 rounded-xl text-xs">
            取消
          </button>
          <button type="button" onClick={onConfirm} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">
            创建并切换
          </button>
        </div>
      </div>
    </div>
  );
}

interface RemoteModalProps {
  open: boolean;
  value: string;
  onChange: (v: string) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export function GitRemoteModal({ open, value, onChange, onClose, onConfirm }: RemoteModalProps) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative w-full max-w-md surface-card rounded-2xl overflow-hidden shadow-2xl">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <h3 className="text-sm font-semibold">设置远程仓库 (origin)</h3>
          <button type="button" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
        <div className="p-5">
          <input
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') onConfirm();
            }}
            placeholder="https://github.com/user/repo.git（留空移除）"
            className="w-full h-9 px-3 rounded-xl font-mono text-xs bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
          />
        </div>
        <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
          <button type="button" onClick={onClose} className="btn-secondary h-8 px-3 rounded-xl text-xs">
            取消
          </button>
          <button type="button" onClick={onConfirm} className="btn-primary h-8 px-4 rounded-xl text-xs font-medium">
            保存
          </button>
        </div>
      </div>
    </div>
  );
}
