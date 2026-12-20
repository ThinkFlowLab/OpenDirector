import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { LocalStageDocument, StageShot } from "./stageDocument.ts";
import {
  StageStoryboardThumbnailCache,
  prepareStageStoryboardThumbnailKeys,
  stageStoryboardThumbnailSize,
} from "./stageStoryboardThumbnail.ts";
import {
  normalizeStoryboardTime,
  packStageStoryboard,
  stageStoryboardIssue,
  type StageStoryboardEdit,
} from "./stageStoryboard.ts";
import type { StageTimelineStoryboardInterval } from "./stageTimeline.ts";

export type StageStoryboardThumbnailShot =
  | { kind: "image"; image: string }
  | { kind: "failed" }
  | { kind: "wait" };

const IDLE_TIMEOUT_MS = 500;
const GESTURE_POLL_MS = 150;
const MARKER_INSET = 4;

export interface StageStoryboardTrackProps {
  stage: LocalStageDocument;
  sceneRevision: number;
  blocks: readonly StageTimelineStoryboardInterval[];
  duration: number;
  selectedBlockId: string | null;
  activeBlockId: string | null;
  thumbnail: (cameraId: string, start: number) => StageStoryboardThumbnailShot;
  thumbnailReady: boolean;
  onSelect: (blockId: string, cameraId: string) => void;
  displayedShots: readonly StageShot[] | null;
  editable: boolean;
  onDraggingChange: (dragging: boolean) => void;
  onPreview: (shots: StageShot[] | null) => void;
  onCommit: (edit: StageStoryboardEdit, block: StageShot, before: readonly StageShot[]) => void;
}

export function StageStoryboardTrack({
  stage,
  sceneRevision,
  blocks,
  duration,
  selectedBlockId,
  activeBlockId,
  thumbnail,
  thumbnailReady,
  onSelect,
  displayedShots,
  editable,
  onDraggingChange,
  onPreview,
  onCommit,
}: StageStoryboardTrackProps) {
  const { t } = useI18n();
  const cache = useState(() => new StageStoryboardThumbnailCache())[0];
  const [, setArrived] = useState(0);
  const size = useMemo(
    () => stageStoryboardThumbnailSize(stage.aspectRatio),
    [stage.aspectRatio],
  );
  const wanted = useMemo(() => {
    if (!blocks.length) return [];
    const keyFor = prepareStageStoryboardThumbnailKeys(stage, sceneRevision);
    const shots = new Map(stage.shots.map((shot) => [shot.id, shot]));
    return blocks.map((block) => {
      const shot = shots.get(block.id);
      return { block, key: shot ? keyFor(shot) : null };
    });
  }, [blocks, stage, sceneRevision]);
  for (const { block, key } of wanted)
    if (key !== null) cache.want(block.id, key);
  const gesture = useRef<{
    pointerId: number;
    block: StageShot;
    shots: readonly StageShot[];
    mode: "body" | "reorder" | "resize";
    x: number;
    y: number;
    secondsPerPixel: number;
    limits: { min: number; max: number };
    width: number;
  } | null>(null);
  const [shownGesture, setShownGesture] = useState<{
    mode: "body" | "reorder" | "resize";
    carried: { blockId: string; offset: number; insertAt: number | null } | null;
  } | null>(null);
  const shoot = useRef(thumbnail);
  shoot.current = thumbnail;

  useEffect(() => {
    cache.retain(
      wanted.flatMap(({ block, key }) => (key === null ? [] : [block.id])),
    );
    if (!thumbnailReady) return;
    let stopped = false;
    let idle: number | null = null;
    let timer: number | null = null;
    const cancel = () => {
      if (idle !== null) window.cancelIdleCallback(idle);
      if (timer !== null) window.clearTimeout(timer);
      idle = timer = null;
    };
    const later = (task: () => void) => {
      if (typeof window.requestIdleCallback === "function")
        idle = window.requestIdleCallback(task, { timeout: IDLE_TIMEOUT_MS });
      else timer = window.setTimeout(task, 0);
    };
    const run = () => {
      idle = timer = null;
      if (stopped) return;
      const next = cache.pending()[0];
      if (!next) return;
      const block = wanted.find(({ block }) => block.id === next.blockId)?.block;
      if (!block) return;
      const shot: StageStoryboardThumbnailShot = gesture.current ? { kind: "wait" } : shoot.current(block.cameraId, block.start.time);
      if (shot.kind === "wait") {
        timer = window.setTimeout(run, GESTURE_POLL_MS);
        return;
      }
      cache.store(
        next.blockId,
        next.key,
        shot.kind === "failed" ? null : shot.image,
      );
      setArrived((count) => count + 1);
      if (cache.pending().length) later(run);
    };
    if (cache.pending().length) later(run);
    return () => {
      stopped = true;
      cancel();
    };
  }, [wanted, thumbnailReady]);

  const track = useRef<HTMLDivElement>(null);
  const pendingFrame = useRef<number | null>(null);
  const clearPreviewFrame = () => {
    if (pendingFrame.current === null) return;
    window.cancelAnimationFrame(pendingFrame.current);
    pendingFrame.current = null;
  };
  const preview = useRef(onPreview);
  preview.current = onPreview;
  const draggingChange = useRef(onDraggingChange);
  draggingChange.current = onDraggingChange;
  const reportedDrag = useRef(false);
  const dragReportQueued = useRef(false);
  const reportDrag = (dragging: boolean) => {
    if (reportedDrag.current === dragging) return;
    reportedDrag.current = dragging;
    draggingChange.current(dragging);
  };
  const cancelGesture = () => {
    const current = gesture.current;
    if (!current) return;
    gesture.current = null;
    clearPreviewFrame();
    setShownGesture(null);
    reportDrag(false);
    preview.current(null);
  };
  useEffect(() => {
    const cancelOnEscape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !gesture.current) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      cancelGesture();
    };
    window.addEventListener("keydown", cancelOnEscape, true);
    window.addEventListener("blur", cancelGesture);
    return () => {
      window.removeEventListener("keydown", cancelOnEscape, true);
      window.removeEventListener("blur", cancelGesture);
      cancelGesture();
    };
  }, []);
  useEffect(() => {
    if (!editable || (gesture.current && gesture.current.shots !== stage.shots))
      cancelGesture();
  }, [editable, stage.shots]);

  const startGesture = (
    event: ReactPointerEvent<HTMLButtonElement>,
    block: StageShot,
    ownerId?: string,
  ) => {
    if (!editable || !event.isPrimary || event.button !== 0 || gesture.current)
      return;
    const surface = track.current;
    if (!surface) return;
    const owner = ownerId ? stage.shots.find((shot) => shot.id === ownerId) : block;
    if (!owner) return;
    const pressed = event.currentTarget.closest<HTMLElement>(".cw-stage-storyboard-block-shell");
    const bounds = surface.getBoundingClientRect();
    const box = pressed?.getBoundingClientRect();
    gesture.current = {
      pointerId: event.pointerId,
      block: owner,
      shots: stage.shots,
      mode: ownerId ? "resize" : "body",
      x: event.clientX,
      y: event.clientY,
      secondsPerPixel: duration / Math.max(1, bounds.width),
      limits: !ownerId && box
        ? { min: bounds.left - box.left, max: bounds.right - box.right }
        : { min: 0, max: 0 },
      width: bounds.width,
    };
    setShownGesture({ mode: gesture.current.mode, carried: null });
    surface.setPointerCapture(event.pointerId);
    event.stopPropagation();
  };
  const projectGesture = ({ pointerId, clientX, clientY }: Pick<PointerEvent, "pointerId" | "clientX" | "clientY">) => {
    const current = gesture.current;
    if (!current || current.pointerId !== pointerId) return;
    const dx = clientX - current.x;
    if (current.mode === "body") {
      if (Math.hypot(dx, clientY - current.y) < 5) return;
      current.mode = "reorder";
    }
    const { block, shots } = current;
    const delta = dx * current.secondsPerPixel;
    let edit: StageStoryboardEdit;
    let ordered: readonly StageShot[];
    let insertAt: number | undefined;
    if (current.mode === "resize") {
      const span = normalizeStoryboardTime(normalizeStoryboardTime(block.duration) + delta);
      if (span === normalizeStoryboardTime(block.duration)) return;
      edit = { type: "resize", blockId: block.id, duration: span };
      ordered = shots.map((shot) => shot.id === block.id ? { ...shot, duration: span } : shot);
    } else {
      const remaining = shots.filter((shot) => shot.id !== block.id);
      const center = block.start + block.duration / 2 + delta;
      const crossing = remaining.findIndex((shot) => center < shot.start + shot.duration / 2);
      const index = dx >= current.limits.max
        ? remaining.length
        : dx <= current.limits.min
          ? 0
          : crossing === -1 ? remaining.length : crossing;
      ordered = [...remaining.slice(0, index), block, ...remaining.slice(index)];
      if (ordered.every((shot, position) => shot === shots[position])) return;
      edit = { type: "reorder", blockIds: ordered.map((shot) => shot.id) };
      const last = shots[shots.length - 1];
      insertAt = index < ordered.length - 1
        ? ordered[index + 1].start
        : last.start + last.duration;
    }
    const packed = packStageStoryboard(ordered, ordered.map((shot) => shot.id));
    if (stageStoryboardIssue({ ...stage, shots: packed })) return;
    return { edit, packed, insertAt };
  };
  const finishGesture = (event: ReactPointerEvent<HTMLDivElement>) => {
    const current = gesture.current;
    if (!current || current.pointerId !== event.pointerId) return;
    clearPreviewFrame();
    const result = projectGesture(event);
    gesture.current = null;
    setShownGesture(null);
    reportDrag(false);
    if (result) {
      onPreview(result.packed);
      onCommit(result.edit, current.block, current.shots);
    } else {
      onPreview(null);
      if (current.mode === "body") onSelect(current.block.id, current.block.cameraId);
    }
  };
  const layout = displayedShots ?? stage.shots;
  return (
    <div
      ref={track}
      className="cw-stage-storyboard-blocks"
      data-editable={editable ? "true" : "false"}
      data-gesture={shownGesture?.mode}
      onPointerMove={(event) => {
        const current = gesture.current;
        if (!current || current.pointerId !== event.pointerId) return;
        const result = projectGesture(event);
        const { clientX } = event;
        clearPreviewFrame();
        pendingFrame.current = window.requestAnimationFrame(() => {
          pendingFrame.current = null;
          if (gesture.current !== current) return;
          if (current.mode === "resize") {
            preview.current(result?.packed ?? null);
            return;
          }
          if (current.mode !== "reorder") return;
          setShownGesture({
            mode: "reorder",
            carried: {
              blockId: current.block.id,
              offset: Math.min(
                Math.max(clientX - current.x, current.limits.min),
                current.limits.max,
              ),
              insertAt: result?.insertAt === undefined
                ? null
                : Math.min(
                    (result.insertAt / duration) * current.width,
                    current.width - MARKER_INSET,
                  ),
            },
          });
          if (reportedDrag.current || dragReportQueued.current) return;
          dragReportQueued.current = true;
          window.requestAnimationFrame(() => {
            dragReportQueued.current = false;
            if (gesture.current === current) reportDrag(true);
          });
        });
      }}
      onPointerUp={finishGesture}
      onPointerCancel={cancelGesture}
      onLostPointerCapture={cancelGesture}
      onClick={(event) => event.stopPropagation()}
    >
      {shownGesture?.carried?.insertAt != null && (
        <div
          className="cw-stage-storyboard-insert-marker"
          data-testid="director-stage-storyboard-insert-marker"
          aria-hidden="true"
          style={{ left: shownGesture.carried.insertAt }}
        />
      )}
      {layout.map((block, index) => {
        const name =
          stage.cameras.find((camera) => camera.id === block.cameraId)?.name ??
          block.cameraId;
        const image = cache.image(block.id);
        const carried = shownGesture?.carried;
        const drag = carried && carried.blockId === block.id ? carried : null;
        return (
          <div
            key={block.id}
            className="cw-stage-storyboard-block-shell"
            data-dragging={drag ? "true" : undefined}
            style={{
              left: `${(block.start / duration) * 100}%`,
              width: `${(block.duration / duration) * 100}%`,
              transform: drag ? `translateX(${drag.offset}px)` : undefined,
            }}
          >
            <button
              className="cw-stage-storyboard-block"
              data-testid="director-stage-storyboard-block"
              data-block-id={block.id}
              data-thumbnail-state={cache.state(block.id)}
              title={name}
              type="button"
              style={
                {
                  "--stage-thumbnail-ratio": `${size.width} / ${size.height}`,
                } as React.CSSProperties
              }
              aria-label={t("editors.stage.ui.storyboardBlockAria", {
                name,
                start: block.start.toFixed(2),
                end: (block.start + block.duration).toFixed(2),
              })}
              aria-pressed={selectedBlockId === block.id}
              aria-current={activeBlockId === block.id ? "time" : undefined}
              onPointerDown={(event) => {
                const handle = (event.target as HTMLElement).closest<HTMLElement>("[data-boundary-owner]");
                startGesture(event, block, handle?.dataset.boundaryOwner);
              }}
              onClick={(event) => {
                event.stopPropagation();
                if (event.detail === 0 || !editable) onSelect(block.id, block.cameraId);
              }}
            >
              <span className="cw-stage-storyboard-block-thumbnail">
                {image && <img src={image} alt="" draggable={false} />}
              </span>
              <span className="cw-stage-storyboard-block-name">{name}</span>
              {editable && (index === 0 ? ["right"] : ["left", "right"]).map((edge) => (
                <span
                  aria-hidden="true"
                  className={`cw-stage-storyboard-resize-handle is-${edge}`}
                  data-testid="director-stage-storyboard-resize-handle"
                  data-edge={edge}
                  data-boundary-owner={edge === "left" ? layout[index - 1].id : block.id}
                  key={edge}
                />
              ))}
            </button>
            {editable && !displayedShots && shownGesture?.mode !== "reorder" && (
              <button
                className="cw-stage-storyboard-delete"
                data-testid="director-stage-storyboard-delete-block"
                data-block-id={block.id}
                type="button"
                aria-label={t("editors.stage.ui.storyboardDeleteBlock")}
                title={t("editors.stage.ui.storyboardDeleteBlock")}
                onPointerDown={(event) => event.stopPropagation()}
                onClick={(event) => {
                  event.stopPropagation();
                  if (!gesture.current) onCommit({ type: "delete", blockId: block.id }, block, stage.shots);
                }}
              >
                <CanvasIcon name="trash" size={12} />
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
