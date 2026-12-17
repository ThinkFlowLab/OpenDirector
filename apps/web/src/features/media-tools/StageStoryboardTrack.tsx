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

/** What the viewport makes of one thumbnail: a picture; nothing possible for that
 * frame, until what it pictures changes; or a request to come back later, while a
 * gesture owns the scene. */
export type StageStoryboardThumbnailShot =
  | { kind: "image"; image: string }
  | { kind: "failed" }
  | { kind: "wait" };

/** Idle time is asked for with a deadline, so a busy page still gets its thumbnails. */
const IDLE_TIMEOUT_MS = 500;
/** How soon to ask again while a gesture owns the scene. */
const GESTURE_POLL_MS = 150;
/** How far the line that says where a carried block would be let in is kept from the
 * right edge of the track, in pixels: its chevrons reach 3.5px either side of it. */
const MARKER_INSET = 4;

export interface StageStoryboardTrackProps {
  /** The stage as it is now. A block reads its camera's name from it on every
   * render, and what its thumbnail must show is taken from it. */
  stage: LocalStageDocument;
  /** How many times the live scene gained something the document alone does not
   * announce, such as a loaded model or an arrived background. Every picture made
   * before a change is stale, and is made again. */
  sceneRevision: number;
  /** Every block of the Storyboard, in stored order. */
  blocks: readonly StageTimelineStoryboardInterval[];
  /** The main timeline's length: where a block starts and ends is a share of it. */
  duration: number;
  /** The block the user selected. It is view state, and the block shows it as a fill. */
  selectedBlockId: string | null;
  /** The block the playhead is on. The track derives it on every render and never
   * stores it; the block shows it as a white outline. */
  activeBlockId: string | null;
  /** Pictures one block's camera at one time. It is asked in idle time, one block at
   * a time, and never in a render or a pointer handler. */
  thumbnail: (cameraId: string, start: number) => StageStoryboardThumbnailShot;
  /** Whether the viewport that pictures thumbnails is up. Nothing is asked before it is. */
  thumbnailReady: boolean;
  onSelect: (blockId: string, cameraId: string) => void;
  displayedShots: readonly StageShot[] | null;
  editable: boolean;
  /** Says when the press on a block has become a drag to another place, and again when
   * that drag is over. While one is in progress nothing is written and nothing outside
   * the track moves; the parent keeps what would change the Storyboard unusable. It is
   * said once each way per drag, and never for a resize. */
  onDraggingChange: (dragging: boolean) => void;
  onPreview: (shots: StageShot[] | null) => void;
  onCommit: (edit: StageStoryboardEdit, block: StageShot, before: readonly StageShot[]) => void;
}

/**
 * The blocks of the Storyboard lane.
 *
 * The block body selects the block and its camera, moves no playhead
 * and writes nothing. Moved past a small threshold, it carries the block to another
 * place instead: the block alone follows the pointer, sideways and kept inside the
 * track, while every other block, the playhead and what the viewport shows stay as they
 * are. Wherever letting go would change the order, a line in the lane stands in the gap
 * the block would be let into: before the block that would then follow it, or at the end
 * of the Storyboard when it would be last. Flat against either edge of the track, the
 * block is let in last or first, as far as the pointer could take it. Let go where the
 * order would change, the track shows that order at once and one command saves it; let
 * go anywhere else, or cancelled, the block is back in its place and nothing is written.
 * Its name is read from the referenced camera on every render,
 * so a rename reaches every block that shows that camera. The selected block shows
 * it as a fill inside its own box; the block under the playhead as a white outline.
 *
 * A block also shows a picture of its camera at the block's start. The pictures live
 * beside the document, never in it, and are made one at a time in idle time, so the
 * timeline is drawn and the pointer is answered first. A block reports whether its
 * picture is pending, ready or could not be made; while it waits it is a whole block.
 */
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
  // A picture arriving is the one thing that changes a block while the stage stands still.
  const [, setArrived] = useState(0);
  const size = useMemo(
    () => stageStoryboardThumbnailSize(stage.aspectRatio),
    [stage.aspectRatio],
  );
  /** What each block's thumbnail must show now. */
  const wanted = useMemo(() => {
    if (!blocks.length) return [];
    const keyFor = prepareStageStoryboardThumbnailKeys(stage, sceneRevision);
    const shots = new Map(stage.shots.map((shot) => [shot.id, shot]));
    return blocks.map((block) => {
      const shot = shots.get(block.id);
      return { block, key: shot ? keyFor(shot) : null };
    });
  }, [blocks, stage, sceneRevision]);
  // The cache is told in the same render that reads it, so a block reports that it
  // waits from the frame its picture goes stale, not from the frame after.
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
    /** How far the pressed block may be carried from its place, in pixels: up to the
     * track's left edge and up to its right edge, and no further. */
    limits: { min: number; max: number };
    /** The track's width in pixels, for placing the line that says where the block would
     * be let in. */
    width: number;
  } | null>(null);
  /** What the track itself shows of the gesture in progress. It is the track's own view
   * state, so a pointer move re-renders no parent, and nothing outside the track moves
   * before the gesture ends: `mode` picks the cursor of the surface, which owns the
   * pointer once it moves, and `carried` is the block that follows the pointer once the
   * press has become a drag, how far it is from its own place in pixels, and, where a
   * release would change the order, where in the track the block would be let in, in
   * pixels from the track's left edge. */
  const [shownGesture, setShownGesture] = useState<{
    mode: "body" | "reorder" | "resize";
    carried: { blockId: string; offset: number; insertAt: number | null } | null;
  } | null>(null);
  const shoot = useRef(thumbnail);
  shoot.current = thumbnail;

  useEffect(() => {
    // Blocks that left the document are forgotten, with the pictures made for them.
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
    // One picture per task: the next asks for idle time of its own, so the pointer
    // and the next frame come first.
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
  /** Whether the parent now holds a drag as in progress, so it is told each way once. */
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
    // The surface keeps the pointer it captured until the pointer is let go, and the
    // browser lets go of it with that release. Released here instead, the release that
    // follows would land on whatever lies under the pointer: over an empty stretch of
    // the lane, a click on the lane, which moves the playhead although the drag was
    // cancelled. Held, that release reaches this surface alone, and its click stops here.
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
    // The offset is measured from pointerdown, so grabbing either side of a
    // boundary starts at the original time.
    const delta = dx * current.secondsPerPixel;
    let edit: StageStoryboardEdit;
    let ordered: readonly StageShot[];
    /** Of a drag to another place: where in the track, as it lies now, the block would be
     * let in, in seconds. */
    let insertAt: number | undefined;
    if (current.mode === "resize") {
      const span = normalizeStoryboardTime(normalizeStoryboardTime(block.duration) + delta);
      if (span === normalizeStoryboardTime(block.duration)) return;
      edit = { type: "resize", blockId: block.id, duration: span };
      ordered = shots.map((shot) => shot.id === block.id ? { ...shot, duration: span } : shot);
    } else {
      const remaining = shots.filter((shot) => shot.id !== block.id);
      // Flat against an edge of the track the block can be carried no further, and the
      // pointer may not go beyond the window either: there it is let in last, or first.
      // Anywhere else it goes before the first block whose centre is to the right of its
      // own, and last once its centre is past every centre.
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
      // The gap the block would be let into, as the track lies now: before the block that
      // would then follow it, or after the last one when it would be last.
      const last = shots[shots.length - 1];
      insertAt = index < ordered.length - 1
        ? ordered[index + 1].start
        : last.start + last.duration;
    }
    // The same laying-out the parent reads the playhead's landing from.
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
        // One frame answers any number of pointer moves.
        clearPreviewFrame();
        pendingFrame.current = window.requestAnimationFrame(() => {
          pendingFrame.current = null;
          if (gesture.current !== current) return;
          if (current.mode === "resize") {
            // A resize shows the whole track as it would be saved, frame by frame.
            preview.current(result?.packed ?? null);
            return;
          }
          if (current.mode !== "reorder") return;
          // A drag to another place carries the one block and nothing else: the order
          // it would have is the gesture's own until the block is let go. A line stands
          // in the gap the block would be let into, only where letting go would change
          // the order.
          setShownGesture({
            mode: "reorder",
            carried: {
              blockId: current.block.id,
              // The pointer's horizontal travel since the press, kept inside the
              // track. The block shows that travel; where it would land is the
              // gesture's own, and follows the pointer past either edge.
              offset: Math.min(
                Math.max(clientX - current.x, current.limits.min),
                current.limits.max,
              ),
              // At the very end of the track the line is kept just inside it, so that
              // neither of its chevrons is cut off.
              insertAt: result?.insertAt === undefined
                ? null
                : Math.min(
                    (result.insertAt / duration) * current.width,
                    current.width - MARKER_INSET,
                  ),
            },
          });
          // From here to the end of the gesture the parent keeps what would change the
          // Storyboard unusable. Its answer is a render of its own, large enough to hold
          // back the frame in which the block first moves, so it is told in the frame
          // after that one, and not at all once the drag is over.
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
              // A narrow block hides its name, and only the stylesheet knows when: so
              // every block names its camera here, in full.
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
              // "time" is the one value that says "the item at the current position".
              aria-current={activeBlockId === block.id ? "time" : undefined}
              onPointerDown={(event) => {
                const handle = (event.target as HTMLElement).closest<HTMLElement>("[data-boundary-owner]");
                startGesture(event, block, handle?.dataset.boundaryOwner);
              }}
              onClick={(event) => {
                event.stopPropagation();
                // Pointer selection is handled by the gesture. Keyboard activation
                // and activation from a disabled gesture still select the block.
                if (event.detail === 0 || !editable) onSelect(block.id, block.cameraId);
              }}
            >
              <span className="cw-stage-storyboard-block-thumbnail">
                {/* The picture is part of the block. Left draggable, the browser
                    starts its own picture drag on the press and cancels the pointer
                    gesture that would have carried the block. */}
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
