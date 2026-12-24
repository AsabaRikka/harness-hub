import { X } from '@phosphor-icons/react';
import type { HubProject } from '@/lib/hubApi';

interface MoveModalProps {
  movingUids: string[] | null;
  titleHint: string;
  moveTargetId: string;
  projects: HubProject[];
  busy: boolean;
  onTargetChange: (id: string) => void;
  onClose: () => void;
  onConfirm: () => void;
}

export function MoveConversationsModal({
  movingUids,
  titleHint,
  moveTargetId,
  projects,
  busy,
  onTargetChange,
  onClose,
  onConfirm,
}: MoveModalProps) {
  if (!movingUids || movingUids.length === 0) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-950/35 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative w-full max-w-md surface-card rounded-2xl overflow-hidden shadow-2xl">
        <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] flex items-center justify-between">
          <h3 className="text-sm font-semibold">
            {movingUids.length > 1 ? `批量无损移动 ${movingUids.length} 条会话` : '无损移动会话到项目'}
          </h3>
          <button onClick={onClose} className="text-[var(--ink-muted)]">
            <X size={16} />
          </button>
        </div>
        <div className="p-5 space-y-3 text-xs">
          <div className="p-2.5 rounded-xl bg-[var(--bg-subtle)] truncate font-medium">{titleHint}</div>
          <p className="text-[var(--ink-muted)]">
            将无损改写原 Harness 数据库与元数据中的项目归属，在原软件打开目标项目即可看到这些会话，且全程支持一键回滚。
          </p>
          <div>
            <label className="block mb-1 text-[var(--ink-secondary)]">目标项目</label>
            <select
              value={moveTargetId}
              onChange={(e) => onTargetChange(e.target.value)}
              className="w-full h-9 px-2.5 rounded-xl bg-[var(--bg-canvas)] border border-[var(--border-strong)] outline-none"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.display_name || p.folder_name} ({p.root_group})
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="px-5 py-3 border-t border-[var(--border-subtle)] flex justify-end gap-2">
          <button onClick={onClose} className="btn-secondary h-8 px-3 rounded-xl text-xs">
            取消
          </button>
          <button
            disabled={busy || !moveTargetId}
            onClick={onConfirm}
            className="btn-primary h-8 px-4 rounded-xl text-xs font-medium"
          >
            {busy ? '迁移中…' : `确认移动${movingUids.length > 1 ? ` (${movingUids.length} 条)` : ''}（可回滚）`}
          </button>
        </div>
      </div>
    </div>
  );
}
