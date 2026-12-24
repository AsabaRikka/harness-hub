import { useEffect, useRef, useState, type RefObject } from 'react';

export interface MarqueeBox {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

interface UseMarqueeSelectOptions {
  containerRef: RefObject<HTMLDivElement | null>;
  disabled: boolean;
  selectedUids: Set<string>;
  onChangeSelection: (next: Set<string>) => void;
  itemAttr?: string;
}

/**
 * Window-level rubber-band marquee selection supporting drags started from outer page margins
 * (outside card borders), smooth edge auto-scroll, Ctrl/Shift additive selection,
 * and click-blank-margin to clear selection — with zero conflict against explicit drag handles.
 */
export function useMarqueeSelect({
  containerRef,
  disabled,
  selectedUids,
  onChangeSelection,
  itemAttr = 'data-conv-uid',
}: UseMarqueeSelectOptions) {
  const [marquee, setMarquee] = useState<MarqueeBox | null>(null);
  const suppressClickUntilRef = useRef<number>(0);
  const selectedRef = useRef<Set<string>>(selectedUids);
  selectedRef.current = selectedUids;
  const onChangeRef = useRef(onChangeSelection);
  onChangeRef.current = onChangeSelection;

  useEffect(() => {
    const onMouseDown = (e: MouseEvent) => {
      if (e.button !== 0 || disabled) return;
      const container = containerRef.current;
      if (!container) return;

      const target = e.target as HTMLElement | null;
      if (!target) return;

      if (
        target.closest(
          'aside, header, nav, button, input, select, textarea, a, [role="dialog"], .fixed, [data-drag-handle="1"], [data-no-marquee="1"]'
        )
      ) {
        return;
      }

      const cRect = container.getBoundingClientRect();
      if (e.clientX < cRect.left - 24 || e.clientY < cRect.top - 24) {
        return;
      }

      const startX = e.clientX;
      const startDocY = e.clientY + window.scrollY;
      let currX = e.clientX;
      let currY = e.clientY;
      const additive = e.ctrlKey || e.metaKey || e.shiftKey;
      const baseSelection = additive ? new Set(selectedRef.current) : new Set<string>();
      const clickedInsideItem = Boolean(target.closest(`[${itemAttr}]`));
      let active = false;
      let rafId = 0;

      const updateSelection = () => {
        const startViewportY = startDocY - window.scrollY;
        const left = Math.min(startX, currX);
        const right = Math.max(startX, currX);
        const top = Math.min(startViewportY, currY);
        const bottom = Math.max(startViewportY, currY);
        setMarquee({ x1: left, y1: top, x2: right, y2: bottom });

        const rows = container.querySelectorAll<HTMLElement>(`[${itemAttr}]`);
        const nextSel = new Set(baseSelection);
        rows.forEach((row) => {
          const uid = row.getAttribute(itemAttr);
          if (!uid) return;
          const r = row.getBoundingClientRect();
          if (r.right >= left && r.left <= right && r.bottom >= top && r.top <= bottom) {
            nextSel.add(uid);
          }
        });
        onChangeRef.current(nextSel);
      };

      const autoScrollTick = () => {
        if (!active) return;
        const edge = 52;
        let delta = 0;
        if (currY > window.innerHeight - edge) {
          delta = Math.min(18, Math.ceil((currY - (window.innerHeight - edge)) / 3));
        } else if (currY < edge + 64) {
          delta = -Math.min(18, Math.ceil((edge + 64 - currY) / 3));
        }
        if (delta !== 0) {
          window.scrollBy(0, delta);
          updateSelection();
        }
        rafId = requestAnimationFrame(autoScrollTick);
      };

      const onMove = (ev: MouseEvent) => {
        currX = ev.clientX;
        currY = ev.clientY;
        const dx = currX - startX;
        const dy = currY - (startDocY - window.scrollY);
        if (!active && Math.hypot(dx, dy) < 5) return;
        if (!active) {
          active = true;
          window.getSelection()?.removeAllRanges();
          rafId = requestAnimationFrame(autoScrollTick);
        }
        updateSelection();
      };

      const onUp = () => {
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
        if (rafId) cancelAnimationFrame(rafId);
        if (active) {
          suppressClickUntilRef.current = Date.now() + 220;
          setMarquee(null);
        } else if (!clickedInsideItem && !additive && selectedRef.current.size > 0) {
          onChangeRef.current(new Set());
        }
      };

      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    };

    window.addEventListener('mousedown', onMouseDown);
    return () => window.removeEventListener('mousedown', onMouseDown);
  }, [containerRef, disabled, itemAttr]);

  return {
    marquee,
    isClickSuppressed: () => Date.now() < suppressClickUntilRef.current,
  };
}
