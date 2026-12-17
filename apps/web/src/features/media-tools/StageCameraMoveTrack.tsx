import {
  useEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { StageCameraRig, StageShot } from "./stageDocument.ts";
import {
  cameraMoveIssue,
  cameraMoveStoryboardVisibility,
  retimeCameraMove,
  type CameraMoveClip,
  type CameraMoveEdge,
} from "./stageCameraMoves.ts";

/** A gesture owns only temporary interval presentation. Geometry and the main
 * playhead remain untouched until one admitted release is committed. */
export function StageCameraMoveTrack({
  camera,
  shots,
  duration,
  fps,
  editable,
  onEdit,
  onCommit,
  onError,
  onPreview,
}: {
  camera: StageCameraRig;
  shots: readonly StageShot[];
  duration: number;
  fps: number;
  editable: boolean;
  onEdit: (clip: CameraMoveClip) => void;
  onCommit: (clip: CameraMoveClip) => Promise<void>;
  onError: (message: string) => void;
  onPreview?: (clip: CameraMoveClip | null) => void;
}) {
  const { t } = useI18n();
  const surface = useRef<HTMLDivElement>(null);
  const gesture = useRef<{
    pointerId: number;
    clip: CameraMoveClip;
    edge: CameraMoveEdge;
    x: number;
    scale: number;
    moved: boolean;
  } | null>(null);
  const cancelledPointer = useRef<number | null>(null);
  const suppressClick = useRef(false);
  const [shown, setShown] = useState<CameraMoveClip | null>(null);
  const [busy, setBusy] = useState(false);
  const cancel = () => {
    if (gesture.current) cancelledPointer.current = gesture.current.pointerId;
    if (gesture.current) onPreview?.(gesture.current.clip);
    gesture.current = null;
    setShown(null);
    // Keep capture until release, including after Escape/blur. The release and
    // its synthesized click must not reach the lane or controls underneath.
  };
  useEffect(() => {
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !gesture.current) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      cancel();
    };
    const release = (event: PointerEvent) => {
      if (cancelledPointer.current !== event.pointerId) return;
      cancelledPointer.current = null;
      suppressClick.current = true;
      event.preventDefault();
      event.stopImmediatePropagation();
    };
    const click = (event: MouseEvent) => {
      if (!suppressClick.current) return;
      suppressClick.current = false;
      event.preventDefault();
      event.stopImmediatePropagation();
    };
    const freshPress = () => {
      cancelledPointer.current = null;
      suppressClick.current = false;
    };
    window.addEventListener("pointerdown", freshPress, true);
    window.addEventListener("pointerup", release, true);
    window.addEventListener("click", click, true);
    window.addEventListener("keydown", escape, true);
    window.addEventListener("blur", cancel);
    return () => {
      window.removeEventListener("pointerdown", freshPress, true);
      window.removeEventListener("pointerup", release, true);
      window.removeEventListener("click", click, true);
      window.removeEventListener("keydown", escape, true);
      window.removeEventListener("blur", cancel);
    };
  }, []);
  useEffect(() => {
    if (!onPreview) cancel();
  }, [camera, duration, fps, editable]);
  const candidate = (clientX: number) => {
    const current = gesture.current;
    if (!current) return null;
    if (Math.abs(clientX - current.x) >= 5) current.moved = true;
    if (!current.moved) return null;
    if (Math.abs(clientX - current.x) < 0.5) return current.clip;
    const endpoint =
      current.edge === "right"
        ? current.clip.start + current.clip.duration
        : current.clip.start;
    return retimeCameraMove(
      current.clip,
      current.edge,
      endpoint + (clientX - current.x) * current.scale,
      fps,
      true,
      duration,
    );
  };
  const start = (
    event: ReactPointerEvent<HTMLButtonElement>,
    clip: CameraMoveClip,
  ) => {
    if (
      !editable ||
      busy ||
      gesture.current ||
      !event.isPrimary ||
      event.button !== 0
    )
      return;
    const bounds = surface.current!.getBoundingClientRect();
    const edge = (event.target as HTMLElement).closest<HTMLElement>(
      "[data-move-edge]",
    )?.dataset.moveEdge as CameraMoveEdge | undefined;
    gesture.current = {
      pointerId: event.pointerId,
      clip,
      edge: edge ?? "move",
      x: event.clientX,
      scale: duration / bounds.width,
      moved: false,
    };
    surface.current!.setPointerCapture(event.pointerId);
    event.preventDefault();
    event.stopPropagation();
  };
  const issue = shown
    ? cameraMoveIssue(
        {
          ...camera,
          moveClips: (camera.moveClips ?? []).map((clip) =>
            clip.id === shown.id ? shown : clip,
          ),
        },
        duration,
        fps,
      )
    : null;
  return (
    <div
      ref={surface}
      className="cw-stage-track-lane cw-stage-move-lane"
      data-testid="director-stage-move-lane"
      data-invalid={issue ? "true" : undefined}
      onDragStart={(event) => event.preventDefault()}
      onPointerMove={(event) => {
        if (gesture.current?.pointerId === event.pointerId) {
          const next = candidate(event.clientX);
          setShown(next);
          if (next) onPreview?.(next);
        }
      }}
      onPointerUp={(event) => {
        const current = gesture.current;
        if (!current || current.pointerId !== event.pointerId) return;
        const next = candidate(event.clientX);
        gesture.current = null;
        setShown(null);
        if (!current.moved) {
          if (current.edge === "move") onEdit(current.clip);
          return;
        }
        if (
          !next ||
          (next.start === current.clip.start &&
            next.duration === current.clip.duration)
        )
          return;
        const rejection = cameraMoveIssue(
          {
            ...camera,
            moveClips: (camera.moveClips ?? []).map((clip) =>
              clip.id === next.id ? next : clip,
            ),
          },
          duration,
          fps,
        );
        if (rejection) {
          onError(t(rejection));
          return;
        }
        setBusy(true);
        void onCommit(next)
          .catch((reason: unknown) =>
            onError(reason instanceof Error ? reason.message : String(reason)),
          )
          .finally(() => setBusy(false));
      }}
      onPointerCancel={cancel}
      onLostPointerCapture={cancel}
      onClick={(event) => event.stopPropagation()}
    >
      {(camera.moveClips ?? []).map((stored) => {
        const clip = shown?.id === stored.id ? shown : stored;
        const coverage = cameraMoveStoryboardVisibility(clip, camera.id, shots);
        const visibility = t(`cameraMove.visibility.${coverage.visibility}`);
        return (
          <button
            key={clip.id}
            type="button"
            data-camera-move-id={clip.id}
            data-storyboard-visibility={coverage.visibility}
            disabled={!editable || busy}
            title={
              onPreview
                ? t("cameraMove.stretchHint")
                : `${t("cameraMove.edit")} · ${visibility}`
            }
            aria-label={`${t("cameraMove.interval", {
              name: clip.name || t(`cameraMove.${clip.presetId}`),
              start: clip.start.toFixed(3),
              end: (clip.start + clip.duration).toFixed(3),
            })}${onPreview ? "" : ` · ${visibility}`}`}
            style={{
              position: "absolute",
              left: `${(clip.start / duration) * 100}%`,
              width: `${(clip.duration / duration) * 100}%`,
            }}
            onPointerDown={(event) => start(event, stored)}
            onClick={(event) => {
              event.stopPropagation();
              if (event.detail === 0) onEdit(stored);
            }}
          >
            <span
              aria-hidden="true"
              className="cw-stage-move-handle is-left"
              data-move-edge="left"
            />
            {clip.name || t(`cameraMove.${clip.presetId}`)} ·{" "}
            {clip.start.toFixed(2)}–{(clip.start + clip.duration).toFixed(2)}
            {onPreview ? "" : ` · ${visibility}`}
            <span
              aria-hidden="true"
              className="cw-stage-move-handle is-right"
              data-move-edge="right"
            />
          </button>
        );
      })}
      {issue && (
        <span className="cw-stage-move-issue" role="status">
          {t(issue)}
        </span>
      )}
    </div>
  );
}
