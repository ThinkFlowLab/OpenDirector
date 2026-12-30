import { useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import type { DirectorStageResizeTarget } from "./directorStageLayout.ts";

interface StageLayoutResizerProps<T> {
  target: T;
  label: string;
  range: { min: number; max: number; now: number };
  onBegin: (target: T, event: PointerEvent<HTMLDivElement>) => void;
  onMove: (target: T, event: PointerEvent<HTMLDivElement>) => void;
  onEnd: (event: PointerEvent<HTMLDivElement>) => void;
  onNudge: (target: T, event: KeyboardEvent<HTMLDivElement>) => void;
}

export function StageLayoutResizer<
  T extends DirectorStageResizeTarget | "tree",
>({
  target,
  label,
  range,
  onBegin,
  onMove,
  onEnd,
  onNudge,
}: StageLayoutResizerProps<T>) {
  return (
    <div
      className={
        target === "timeline" || target === "tree"
          ? `cw-stage-${target}-resizer`
          : `cw-stage-layout-resizer is-${target}`
      }
      role="separator"
      aria-orientation={
        target === "timeline" || target === "tree" ? "horizontal" : "vertical"
      }
      aria-label={label}
      aria-valuemin={range.min}
      aria-valuemax={range.max}
      aria-valuenow={range.now}
      data-testid={`director-stage-${target}-resizer`}
      tabIndex={0}
      onPointerDown={(event) => onBegin(target, event)}
      onPointerMove={(event) => onMove(target, event)}
      onPointerUp={onEnd}
      onPointerCancel={onEnd}
      onLostPointerCapture={onEnd}
      onKeyDown={(event) => onNudge(target, event)}
    />
  );
}

export function StageTreeResizer({ label }: { label: string }) {
  const anchor = useRef<HTMLDivElement>(null);
  const [range, setRange] = useState({ min: 0, max: 100, now: 0 });
  useLayoutEffect(() => {
    const panel = anchor.current!.parentElement!;
    const tree = anchor.current!.previousElementSibling!;
    const observer = new ResizeObserver(() => {
      const height = panel.getBoundingClientRect().height;
      if (!height) return;
      const min = Math.min(110, Math.floor(height / 2));
      setRange({
        min,
        max: Math.round(height) - min,
        now: Math.round(tree.getBoundingClientRect().height),
      });
    });
    observer.observe(panel);
    observer.observe(tree);
    return () => observer.disconnect();
  }, []);
  const resize = (height: number) => {
    const panel = anchor.current!.parentElement!;
    const size = Math.max(range.min, Math.min(range.max, height));
    panel.style.setProperty(
      "--stage-tree-height",
      `${(100 * size) / panel.getBoundingClientRect().height}%`,
    );
  };
  return (
    <div className="cw-stage-tree-divider" ref={anchor}>
      <StageLayoutResizer
        target="tree"
        label={label}
        range={range}
        onBegin={(_, event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          event.currentTarget.focus({ preventScroll: true });
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onMove={(_, event) => {
          if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
          resize(
            event.clientY -
              anchor.current!.parentElement!.getBoundingClientRect().top,
          );
        }}
        onEnd={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId))
            event.currentTarget.releasePointerCapture(event.pointerId);
        }}
        onNudge={(_, event) => {
          if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
          event.preventDefault();
          event.stopPropagation();
          resize(
            range.now +
              (event.key === "ArrowDown" ? 1 : -1) * (event.shiftKey ? 32 : 8),
          );
        }}
      />
    </div>
  );
}
