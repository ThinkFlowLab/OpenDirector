import { useRef } from "react";
import { LAYOUT_KEYS, constrainLayoutResize, layoutResizeRange } from "./directorStageLayout.ts";
import { StageLayoutResizer } from "./StageLayoutResizer.tsx";
import type { DirectorStageResizeTarget } from "./directorStageViewState";

import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import type { DirectorStageLayout } from "./directorStageLayout.ts";
export function useStageLayout(
  consoleRef: React.RefObject<HTMLDivElement | null>,
  stageLayout: DirectorStageLayout,
  setLayoutSizeView: (target: DirectorStageResizeTarget, value: number) => void,
) {
  const { t } = useI18n();
  const layoutDrag = useRef<{
    target: DirectorStageResizeTarget;
    pointerId: number;
  } | null>(null);
  const resizeRange = (target: DirectorStageResizeTarget) =>
    layoutResizeRange(stageLayout, target, consoleRef.current?.clientWidth);
  const setLayoutSize = (target: DirectorStageResizeTarget, value: number) => {
    setLayoutSizeView(
      target,
      constrainLayoutResize(stageLayout, target, value, consoleRef.current?.clientWidth),
    );
  };
  const beginLayoutResize = (
    target: DirectorStageResizeTarget,
    event: React.PointerEvent<HTMLDivElement>,
  ) => {
    layoutDrag.current = { target, pointerId: event.pointerId };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const updateLayoutResize = (
    target: DirectorStageResizeTarget,
    event: React.PointerEvent<HTMLDivElement>,
  ) => {
    const drag = layoutDrag.current;
    if (!drag || drag.target !== target || drag.pointerId !== event.pointerId) return;
    const bounds = consoleRef.current?.getBoundingClientRect();
    if (!bounds) return;
    const value =
      target === "left"
        ? event.clientX - bounds.left - 14
        : target === "right"
          ? bounds.right - event.clientX - 14
          : bounds.bottom - event.clientY;
    setLayoutSize(target, value);
  };
  const endLayoutResize = (event: React.PointerEvent<HTMLDivElement>) => {
    if (layoutDrag.current?.pointerId !== event.pointerId) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId))
      event.currentTarget.releasePointerCapture(event.pointerId);
    layoutDrag.current = null;
  };
  const nudgeLayoutResize = (
    target: DirectorStageResizeTarget,
    event: React.KeyboardEvent<HTMLDivElement>,
  ) => {
    const [grow, shrink] =
      target === "timeline"
        ? ["ArrowUp", "ArrowDown"]
        : target === "left"
          ? ["ArrowRight", "ArrowLeft"]
          : ["ArrowLeft", "ArrowRight"];
    const direction = event.key === grow ? 1 : event.key === shrink ? -1 : 0;
    if (!direction) return;
    event.preventDefault();
    event.stopPropagation();
    const current = stageLayout[LAYOUT_KEYS[target]];
    setLayoutSize(target, current + direction * (event.shiftKey ? 32 : 8));
  };
  const layoutResizer = (target: DirectorStageResizeTarget, label: MessageKey) => (
    <StageLayoutResizer
      target={target}
      label={t(label)}
      range={resizeRange(target)}
      onBegin={beginLayoutResize}
      onMove={updateLayoutResize}
      onEnd={endLayoutResize}
      onNudge={nudgeLayoutResize}
    />
  );
  return layoutResizer;
}
