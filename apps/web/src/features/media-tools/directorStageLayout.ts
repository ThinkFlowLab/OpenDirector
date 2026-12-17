export type DirectorStageResizeTarget = "left" | "right" | "timeline";

export interface DirectorStageLayout {
  leftWidth: number;
  rightWidth: number;
  timelineHeight: number;
}

export const LAYOUT_LIMITS: Record<
  DirectorStageResizeTarget,
  { readonly min: number; readonly max: number; readonly fallback: number }
> = {
  left: { min: 170, max: 420, fallback: 184 },
  right: { min: 146, max: 345, fallback: 153 },
  timeline: { min: 140, max: 460, fallback: 176 },
};

export const LAYOUT_KEYS: Record<
  DirectorStageResizeTarget,
  keyof DirectorStageLayout
> = {
  left: "leftWidth",
  right: "rightWidth",
  timeline: "timelineHeight",
};

export function clampLayoutSize(
  target: DirectorStageResizeTarget,
  value: number,
  fallback = LAYOUT_LIMITS[target].fallback,
): number {
  const limits = LAYOUT_LIMITS[target];
  if (!Number.isFinite(value)) return fallback;
  return Math.min(limits.max, Math.max(limits.min, value));
}

/** Physical rail width available after reserving the other rail and viewport. */
export function maximumSidePanelWidth(
  layout: DirectorStageLayout,
  target: "left" | "right",
  viewportWidth?: number,
): number {
  if (!viewportWidth) return LAYOUT_LIMITS[target].max;
  const other = target === "left" ? layout.rightWidth : layout.leftWidth;
  const minimumCenter = Math.min(
    700,
    viewportWidth - LAYOUT_LIMITS.left.min - LAYOUT_LIMITS.right.min,
  );
  return Math.max(
    LAYOUT_LIMITS[target].min,
    Math.min(LAYOUT_LIMITS[target].max, viewportWidth - other - minimumCenter),
  );
}

/** The input interaction caps side widths before the reducer clamps the size. */
export function constrainLayoutResize(
  layout: DirectorStageLayout,
  target: DirectorStageResizeTarget,
  value: number,
  viewportWidth?: number,
): number {
  return target === "timeline"
    ? value
    : Math.min(value, maximumSidePanelWidth(layout, target, viewportWidth));
}

export function layoutResizeRange(
  layout: DirectorStageLayout,
  target: DirectorStageResizeTarget,
  viewportWidth?: number,
): { min: number; max: number; now: number } {
  return {
    min: LAYOUT_LIMITS[target].min,
    max:
      target === "timeline"
        ? LAYOUT_LIMITS.timeline.max
        : maximumSidePanelWidth(layout, target, viewportWidth),
    now: Math.round(layout[LAYOUT_KEYS[target]]),
  };
}

/** Side defaults remain in CSS until resized; the timeline is always explicit. */
export function layoutCssVariables(
  layout: DirectorStageLayout,
): Record<string, string> {
  return {
    ...(layout.leftWidth !== LAYOUT_LIMITS.left.fallback
      ? { "--stage-left-width": `${layout.leftWidth}px` }
      : {}),
    ...(layout.rightWidth !== LAYOUT_LIMITS.right.fallback
      ? { "--stage-right-width": `${layout.rightWidth}px` }
      : {}),
    "--stage-bottom-height": `${layout.timelineHeight}px`,
    "--stage-timeline-min-height": `${LAYOUT_LIMITS.timeline.min}px`,
  };
}
