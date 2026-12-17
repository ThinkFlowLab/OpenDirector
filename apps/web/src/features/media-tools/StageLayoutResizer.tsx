import type { KeyboardEvent, PointerEvent } from "react";
import type { DirectorStageResizeTarget } from "./directorStageLayout.ts";

interface StageLayoutResizerProps {
  target: DirectorStageResizeTarget;
  label: string;
  range: { min: number; max: number; now: number };
  onBegin: (
    target: DirectorStageResizeTarget,
    event: PointerEvent<HTMLDivElement>,
  ) => void;
  onMove: (
    target: DirectorStageResizeTarget,
    event: PointerEvent<HTMLDivElement>,
  ) => void;
  onEnd: (event: PointerEvent<HTMLDivElement>) => void;
  onNudge: (
    target: DirectorStageResizeTarget,
    event: KeyboardEvent<HTMLDivElement>,
  ) => void;
}

/** The existing separators share DOM, accessibility and gesture wiring. */
export function StageLayoutResizer({
  target,
  label,
  range,
  onBegin,
  onMove,
  onEnd,
  onNudge,
}: StageLayoutResizerProps) {
  return (
    <div
      className={
        target === "timeline"
          ? "cw-stage-timeline-resizer"
          : `cw-stage-layout-resizer is-${target}`
      }
      role="separator"
      aria-orientation={target === "timeline" ? "horizontal" : "vertical"}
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
      onKeyDown={(event) => onNudge(target, event)}
    />
  );
}
