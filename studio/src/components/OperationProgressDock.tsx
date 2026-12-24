import { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { CheckCircle, CircleNotch, WarningCircle, X } from '@phosphor-icons/react';
import { dismissOperation, useOperations, type OperationTask } from '@/lib/progressBus';

function formatElapsed(ms: number): string {
  const sec = Math.max(0, ms) / 1000;
  if (sec < 10) return `${sec.toFixed(1)}s`;
  return `${Math.round(sec)}s`;
}

function ProgressCard({ task, now }: { task: OperationTask; now: number }) {
  const elapsed = (task.finishedAt ?? now) - task.startedAt;
  const isRunning = task.status === 'running';
  const isDone = task.status === 'done';
  const isErr = task.status === 'error';
  const hasDeterminate = typeof task.progress === 'number' && task.progress >= 0 && task.progress <= 100;

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 14, scale: 0.96 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 10, scale: 0.96 }}
      transition={{ duration: 0.18 }}
      className="relative overflow-hidden w-[330px] max-w-[calc(100vw-32px)] rounded-xl bg-[var(--bg-elevated)] border border-[var(--border-strong)] shadow-[var(--shadow-float)] backdrop-blur-md"
    >
      <div className="px-3.5 py-2.5 flex items-start gap-2.5">
        <div className="mt-0.5 shrink-0">
          {isRunning && <CircleNotch size={16} weight="bold" className="text-[var(--accent)] animate-spin" />}
          {isDone && <CheckCircle size={16} weight="fill" className="text-emerald-500" />}
          {isErr && <WarningCircle size={16} weight="fill" className="text-rose-500" />}
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[var(--ink-primary)] truncate">{task.label}</span>
            <span className="text-[11px] font-mono tabular-nums text-[var(--ink-muted)] shrink-0">
              {isRunning ? formatElapsed(elapsed) : isDone ? `完成 · ${formatElapsed(elapsed)}` : '失败'}
            </span>
          </div>

          {(task.detail || task.resultText) && (
            <p
              className={`mt-0.5 text-[11px] leading-snug truncate ${
                isErr ? 'text-rose-600 dark:text-rose-400' : 'text-[var(--ink-muted)]'
              }`}
              title={isErr ? task.resultText : task.detail}
            >
              {isErr ? task.resultText : isDone && task.resultText !== '已完成' ? task.resultText : task.detail}
            </p>
          )}
        </div>

        {!isRunning && (
          <button
            type="button"
            onClick={() => dismissOperation(task.id)}
            className="p-0.5 rounded text-[var(--ink-muted)] hover:text-[var(--ink-primary)] transition shrink-0"
            aria-label="关闭进度提示"
          >
            <X size={12} />
          </button>
        )}
      </div>

      {/* Slim bottom progress rail */}
      <div className="h-[3px] w-full bg-[var(--bg-subtle)] overflow-hidden">
        {isRunning ? (
          hasDeterminate ? (
            <div
              className="h-full bg-[var(--accent)] transition-[width] duration-200 ease-out"
              style={{ width: `${Math.max(4, Math.min(100, task.progress!))}%` }}
            />
          ) : (
            <div className="h-full w-2/5 rounded-full bg-[var(--accent)] progress-indeterminate-bar" />
          )
        ) : (
          <div className={`h-full w-full ${isDone ? 'bg-emerald-500' : 'bg-rose-500'}`} />
        )}
      </div>
    </motion.div>
  );
}

/**
 * Global live progress feedback layer:
 * 1. Slim 3px animated progress bar pinned to the top viewport edge whenever any operation is in flight.
 * 2. Floating task progress cards docked at bottom-right (stacked cleanly above the Toast banner).
 */
export function OperationProgressDock({ hasToast }: { hasToast: boolean }) {
  const tasks = useOperations();
  const runningTasks = tasks.filter((t) => t.status === 'running');
  const hasRunning = runningTasks.length > 0;
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!hasRunning) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 120);
    return () => window.clearInterval(timer);
  }, [hasRunning]);

  // Compute aggregate determinate progress if all running tasks provide progress
  const determinatePct =
    hasRunning && runningTasks.every((t) => typeof t.progress === 'number')
      ? Math.round(runningTasks.reduce((acc, t) => acc + (t.progress ?? 0), 0) / runningTasks.length)
      : null;

  return (
    <>
      {/* Top Viewport Progress Bar */}
      <AnimatePresence>
        {hasRunning && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            className="fixed top-0 left-0 right-0 z-[70] h-[3px] bg-[var(--accent-soft)] overflow-hidden pointer-events-none"
          >
            {determinatePct !== null ? (
              <div
                className="h-full bg-[var(--accent)] shadow-[0_0_10px_var(--accent)] transition-[width] duration-200"
                style={{ width: `${Math.max(5, determinatePct)}%` }}
              />
            ) : (
              <div className="h-full w-1/3 rounded-full bg-gradient-to-r from-transparent via-[var(--accent)] to-transparent progress-indeterminate-bar" />
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Bottom-right Live Operation Progress Stack (auto-offsets above Toast) */}
      <div
        className={`fixed right-6 z-[60] flex flex-col gap-2 items-end pointer-events-none transition-[bottom] duration-200 ${
          hasToast ? 'bottom-16' : 'bottom-5'
        }`}
      >
        <AnimatePresence mode="popLayout">
          {tasks.map((task) => (
            <div key={task.id} className="pointer-events-auto">
              <ProgressCard task={task} now={now} />
            </div>
          ))}
        </AnimatePresence>
      </div>
    </>
  );
}
