import { type CSSProperties, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { StageDragNumber } from "./StageDragNumber.tsx";
import {
  StageCameraMoveGeometry,
  type CameraMovePicture,
} from "./StageCameraMoveGeometry.tsx";
import { StageCameraMoveTrack } from "./StageCameraMoveTrack.tsx";
import {
  stageWithReplacement,
  stageWithCameraMove,
  cameraMoveIssue,
  cameraMoveSeams,
  cameraMoveAmplitude,
  cameraMoveMinimumDuration,
  cameraMoveMaximumDuration,
  cameraMoveWithAmplitude,
  cameraMovePathLength,
  retimeCameraMove,
  isOrbitMove,
  type CameraMoveClip,
  type CameraMoveReview,
  type CameraMovePreflight,
} from "./stageCameraMoves.ts";
import {
  type LocalStageDocument,
  type StageCamera,
  type Vector3Value,
} from "./stageDocument.ts";

function CameraMoveAxes({ view }: { view: StageCamera | undefined }) {
  const { t } = useI18n();
  const p = view?.position ?? { x: 1, y: 0.8, z: 1 },
    target = view?.target ?? { x: 0, y: 0, z: 0 };
  const bx = p.x - target.x,
    by = p.y - target.y,
    bz = p.z - target.z;
  const length = Math.hypot(bx, by, bz) || 1,
    horizontal = Math.hypot(bx, bz) || 1;
  const right = { x: bz / horizontal, y: 0, z: -bx / horizontal };
  const up = {
    x: (by / length) * right.z,
    y: (bz * right.x - bx * right.z) / length,
    z: (-by / length) * right.x,
  };
  const points = (["x", "y", "z"] as const).map((axis, index) => ({
    axis,
    x: 62 + right[axis] * 33,
    y: 54 - up[axis] * 33,
    color: ["#ff7778", "#64e6c1", "#7e94ff"][index],
  }));
  return (
    <div className="cw-stage-move-axis" aria-hidden="true">
      <svg viewBox="0 0 124 105">
        {points.map((point) => (
          <g key={point.axis}>
            <line
              x1="62"
              y1="54"
              x2={point.x}
              y2={point.y}
              stroke={point.color}
            />
            <circle cx={point.x} cy={point.y} r="12" fill={point.color} />
            <text
              x={point.x}
              y={point.y}
              dominantBaseline="central"
              textAnchor="middle"
            >
              {point.axis.toUpperCase()}
            </text>
          </g>
        ))}
      </svg>
      <small>
        {t("cameraMove.viewFov", { value: (view?.fov ?? 45).toFixed(0) })}
      </small>
    </div>
  );
}

export function StageCameraMoveEditor({
  stage,
  cameraId,
  clip,
  mainTime,
  initialSceneCamera,
  sceneRevision,
  timelineContainer,
  seek,
  onPreview,
  isNew = false,
  onApply,
  onClose,
  capture,
  onDelete,
  onConvert,
  onReview,
}: {
  stage: LocalStageDocument;
  cameraId: string;
  clip: CameraMoveClip;
  mainTime: number;
  initialSceneCamera: StageCamera;
  sceneRevision: number;
  timelineContainer: HTMLElement | null;
  seek: { time: number } | null;
  onPreview: (preview: { time: number; step: number }) => void;
  isNew?: boolean;
  onApply: (
    clip: CameraMoveClip,
    composition: boolean,
    review?: CameraMoveReview,
    neighbors?: CameraMoveClip[],
  ) => Promise<void>;
  onReview?: (
    clip: CameraMoveClip,
    composition: boolean,
  ) => Promise<CameraMovePreflight>;
  onClose: () => void;
  onDelete?: () => Promise<void>;
  onConvert?: () => Promise<void>;
  capture: (
    stage: LocalStageDocument,
    cameraId: string,
    time: number,
    view?: "scene" | "camera",
    sceneCamera?: StageCamera,
    showMovement?: boolean,
    sceneSize?: { width: number; height: number },
  ) => CameraMovePicture;
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState(() => structuredClone(clip));
  const [step, setStep] = useState(0);
  const [placed, setPlaced] = useState(!isNew);
  const [placing, setPlacing] = useState(false);
  const [at, setAt] = useState(clip.start);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [previewError, setPreviewError] = useState("");
  const [alignmentOnly, setAlignmentOnly] = useState(false);
  const [alignedNeighbors, setAlignedNeighbors] = useState<CameraMoveClip[]>(
    [],
  );
  const [review, setReview] = useState<{
    key: string;
    result: CameraMovePreflight;
  } | null>(null);
  const [approved, setApproved] = useState(false);
  const [staleReview, setStaleReview] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [viewVersion, setViewVersion] = useState(0);
  const [viewRevision, setViewRevision] = useState(0);
  const sceneCamera = useRef<StageCamera | undefined>(initialSceneCamera);
  const root = useRef<HTMLDivElement>(null);
  const [sceneSize, setSceneSize] = useState({ width: 1280, height: 720 });
  useEffect(() => {
    const surface = root.current?.querySelector<HTMLElement>(
      step < 2
        ? ".cw-stage-move-world"
        : ".cw-stage-move-previews figure:first-child img",
    );
    if (!surface) return;
    const observer = new ResizeObserver(() => {
      if (surface.clientWidth && surface.clientHeight)
        setSceneSize({
          width: Math.round(surface.clientWidth * Math.min(window.devicePixelRatio, 2)),
          height: Math.round(surface.clientHeight * Math.min(window.devicePixelRatio, 2)),
        });
    });
    observer.observe(surface);
    return () => observer.disconnect();
  }, [step]);
  const busy = useRef(false);
  const [pictures, setPictures] = useState({
    scene: "",
    camera: "",
    at: clip.start,
  });
  const [previewPending, setPreviewPending] = useState(true);
  const compositionChanged =
    isNew ||
    (!alignmentOnly &&
      JSON.stringify(draft.startingPose) !== JSON.stringify(clip.startingPose));
  const reviewKey = useMemo(() => JSON.stringify({
    draft,
    stage,
    alignmentOnly,
    alignedNeighbors,
  }), [draft, stage, alignmentOnly, alignedNeighbors]);
  const currentReviewKey = useRef(reviewKey);
  currentReviewKey.current = reviewKey;
  useEffect(() => {
    if (review && review.key !== reviewKey) {
      setReview(null);
      setApproved(false);
      setStaleReview(true);
    }
  }, [review, reviewKey]);
  const validReview = review?.key === reviewKey ? review.result : null;
  const replacementApproved =
    !!validReview && approved && validReview.replacement.canApply;
  const candidate = useMemo(
    () =>
      stageWithCameraMove(
        replacementApproved
          ? stageWithReplacement(stage, cameraId, draft, compositionChanged)
          : {
              ...stage,
              cameras: stage.cameras.map((c) =>
                c.id === cameraId
                  ? {
                      ...c,
                      moveClips: c.moveClips?.map(
                        (m) => alignedNeighbors.find((a) => a.id === m.id) ?? m,
                      ),
                    }
                  : c,
              ),
            },
        cameraId,
        draft,
        compositionChanged,
      ),
    [
      stage,
      cameraId,
      draft,
      compositionChanged,
      replacementApproved,
      alignedNeighbors,
    ],
  );
  const camera = candidate.cameras.find((c) => c.id === cameraId)!;
  const physicalIssue = cameraMoveIssue(camera, stage.duration, stage.fps);
  const amplitudeValue = cameraMoveAmplitude(draft);
  const issue =
    physicalIssue ??
    (amplitudeValue < 0.1 - 1e-8 || amplitudeValue > 3 + 1e-8
      ? "cameraMove.speed"
      : draft.duration > cameraMoveMaximumDuration(draft) + 1e-8
        ? "cameraMove.timing"
        : null);
  const seams = cameraMoveSeams(camera);
  const feedbackIssue = placing ? null : issue;
  const amplitude = cameraMoveAmplitude(draft);
  const distance = Math.hypot(
    draft.startingPose.position.x - draft.startingPose.target.x,
    draft.startingPose.position.y - draft.startingPose.target.y,
    draft.startingPose.position.z - draft.startingPose.target.z,
  );
  const maximumDuration = Math.min(
    stage.duration - draft.start,
    cameraMoveMaximumDuration(draft),
  );
  const presetName = t(`cameraMove.${draft.presetId}`);
  const update = (next: CameraMoveClip, released = false) => {
    deferPreview(released);
    setDraft(next);
    setAt(next.start);
    setAlignmentOnly(false);
  };
  const timing = (key: "start" | "duration", value: number) =>
    update(
      retimeCameraMove(
        draft,
        key === "start" ? "move" : "right",
        key === "start" ? value : draft.start + value,
        stage.fps,
        false,
        stage.duration,
      ),
    );
  const changeDistance = (value: number) => {
    const p = draft.startingPose;
    const ratio = value / Math.max(distance, 1e-6);
    const position = {
      x: p.target.x + (p.position.x - p.target.x) * ratio,
      y: p.target.y + (p.position.y - p.target.y) * ratio,
      z: p.target.z + (p.position.z - p.target.z) * ratio,
    };
    update(
      cameraMoveWithAmplitude(
        { ...draft, startingPose: { ...p, position } },
        amplitude,
      ),
    );
  };
  const editEndpoint = (field: "position" | "target", value: Vector3Value) => {
    setDraft((current) => {
      const p = current.startingPose;
      const next = {
        ...current,
        startingPose: { ...p, [field]: value },
        parameters: { ...current.parameters },
      };
      if (field === "target") {
        next.startingPose.position = {
          x: p.position.x + value.x - p.target.x,
          y: p.position.y + value.y - p.target.y,
          z: p.position.z + value.z - p.target.z,
        };
        if (isOrbitMove(current.presetId))
          next.parameters.center = { ...value };
        if (current.presetId === "dolly-zoom")
          next.parameters.anchor = { ...value };
      }
      return cameraMoveWithAmplitude(next, cameraMoveAmplitude(current));
    });
    setAt(draft.start);
    setAlignmentOnly(false);
  };
  useEffect(() => {
    const previous = document.activeElement;
    root.current?.focus();
    return () => {
      if (previous instanceof HTMLElement && document.contains(previous))
        previous.focus();
    };
  }, []);
  useEffect(() => {
    onPreview({ time: pictures.at, step });
  }, [pictures.at, step, onPreview]);
  useEffect(() => {
    if (seek)
      setAt(
        Math.max(
          draft.start,
          Math.min(draft.start + draft.duration, seek.time),
        ),
      );
  }, [seek]);
  useEffect(() => {
    if (step !== 2 || saving || issue) return;
    let frame = 0,
      previous = performance.now();
    const tick = (now: number) => {
      const elapsed = Math.min(0.1, (now - previous) / 1000);
      previous = now;
      if (timingEdit.current || now < previewResume.current) {
        frame = requestAnimationFrame(tick);
        return;
      }
      setAt(
        (time) =>
          draft.start +
          ((Math.max(0, time - draft.start) + elapsed) % draft.duration),
      );
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [step, saving, issue, draft.start, draft.duration]);
  const request = useRef({
    candidate,
    stage,
    cameraId,
    at,
    capture,
    issue,
    placed,
    sceneSize,
  });
  request.current = {
    candidate,
    stage,
    cameraId,
    at,
    capture,
    issue,
    placed,
    sceneSize,
  };
  const frames = useRef<[number, number]>([0, 0]);
  const previewResume = useRef(0);
  const timingEdit = useRef(false);
  const previewTimer = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  // Give timing controls their paint before borrowing the renderer again.
  // Repeated drag/input events coalesce into the latest draft capture.
  const deferPreview = (released = false) => {
    if (step !== 2) return;
    timingEdit.current = true;
    previewResume.current = performance.now() + (released ? 0 : 60);
    frames.current.forEach(cancelAnimationFrame);
    frames.current = [0, 0];
    clearTimeout(previewTimer.current);
    previewTimer.current = undefined;
    setViewRevision((v) => v + 1);
  };
  useEffect(() => {
    setPreviewPending(true);
    if (frames.current.some(Boolean) || previewTimer.current !== undefined)
      return;
    const captureNext = () => {
      previewTimer.current = undefined;
      frames.current[0] = requestAnimationFrame(() => {
        frames.current[0] = 0;
        frames.current[1] = requestAnimationFrame(() => {
          frames.current[1] = 0;
          const r = request.current;
          try {
            const source = r.issue
              ? {
                  ...r.stage,
                  cameras: r.stage.cameras.map((c) =>
                    c.id === r.cameraId
                      ? {
                          ...c,
                          pose: r.candidate.cameras.find(
                            (c) => c.id === r.cameraId,
                          )!.pose,
                          moveClips: [],
                        }
                      : c,
                  ),
                }
              : r.candidate;
            const scene = r.capture(
              source,
              r.cameraId,
              r.at,
              "scene",
              sceneCamera.current,
              r.placed,
              r.sceneSize,
            );
            sceneCamera.current ??= scene.camera;
            setPictures({
              scene: scene.image,
              camera: r.placed
                ? r.capture(source, r.cameraId, r.at, "camera").image
                : "",
              at: r.at,
            });
            setPreviewError("");
          } catch {
            setPreviewError(t("editors.stage.ui.rendererNotReady"));
          } finally {
            if (timingEdit.current) {
              timingEdit.current = false;
              previewResume.current = performance.now() + 32;
            }
            setPreviewPending(false);
          }
        });
      });
    };
    const delay =
      step === 2 ? Math.max(0, previewResume.current - performance.now()) : 0;
    if (delay) previewTimer.current = setTimeout(captureNext, delay);
    else captureNext();
  }, [
    candidate,
    stage,
    cameraId,
    at,
    sceneRevision,
    issue,
    placed,
    viewRevision,
    viewVersion,
    sceneSize,
    t,
  ]);
  useEffect(
    () => () => {
      clearTimeout(previewTimer.current);
      previewTimer.current = undefined;
      frames.current.forEach(cancelAnimationFrame);
      frames.current = [0, 0];
    },
    [],
  );
  const perform = async (action: () => Promise<void>) => {
    if (busy.current) return;
    busy.current = true;
    setSaving(true);
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setReview(null);
      setApproved(false);
    } finally {
      busy.current = false;
      setSaving(false);
    }
  };
  const cancel = (
    <button disabled={saving} onClick={onClose}>
      ×　{t("cameraMove.cancel")}
    </button>
  );
  const back = (
    <button
      disabled={saving}
      onClick={() => {
        setAt(draft.start);
        setStep(step - 1);
      }}
    >
      ←　{t("cameraMove.back")}
    </button>
  );
  const next = (
    <button
      disabled={!placed || saving}
      onClick={() => {
        setStep(step + 1);
        setAt(draft.start);
      }}
    >
      {t("cameraMove.next")}　→
    </button>
  );
  const apply = (
    <button
      className="cw-stage-move-apply"
      disabled={!placed || !!issue || saving}
      onClick={() =>
        void perform(() =>
          onApply(
            draft,
            compositionChanged,
            replacementApproved ? validReview!.replacement.review : undefined,
            alignedNeighbors,
          ),
        )
      }
    >
      ✓　{t("cameraMove.apply")}
    </button>
  );
  const targetHeight = placed ? (
    <output className="cw-stage-move-target-height">
      {t("cameraMove.targetHeightCompact", {
        height: draft.startingPose.target.y.toFixed(2),
      })}
    </output>
  ) : null;
  return (
    <div
      className="cw-stage-move-backdrop"
      data-step={step + 1}
      onPointerDown={(e) => e.stopPropagation()}
    >
      <div
        ref={root}
        className="cw-stage-move-editor"
        data-step={step + 1}
        role="dialog"
        aria-modal="false"
        aria-label={t("cameraMove.title")}
        tabIndex={-1}
        onPointerDownCapture={() => deferPreview()}
        onKeyDown={(event) => {
          event.stopPropagation();
          if (event.key === "Escape" && !saving) {
            event.preventDefault();
            onClose();
          }
        }}
      >
        {step < 2 && (
          <div className="cw-stage-move-world">
            {pictures.scene && sceneCamera.current && (
              <StageCameraMoveGeometry
                key={viewVersion}
                image={pictures.scene}
                viewCamera={sceneCamera.current}
                pose={draft.startingPose}
                mode={!placed ? "place" : step === 0 ? "target" : "bearing"}
                disabled={saving}
                onEdit={editEndpoint}
                onPlace={() => setPlaced(true)}
                onDragChange={setPlacing}
                onView={(view) => {
                  sceneCamera.current = view;
                  setViewRevision((v) => v + 1);
                }}
              />
            )}
            <div className="cw-stage-move-view-tools">
              <CameraMoveAxes view={sceneCamera.current} />
              <button
                onClick={() => {
                  sceneCamera.current = undefined;
                  setViewVersion((v) => v + 1);
                }}
              >
                {t("cameraMove.resetView")}
              </button>
            </div>
          </div>
        )}
        <section className="cw-stage-move-panel">
          <header>
            <span className="cw-stage-move-step-icon" aria-hidden="true">
              {step < 2 ? (
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
                  {step === 0 ? (
                    <>
                      <circle cx="12" cy="12" r="8.5" />
                      <path d="M12 1v6m0 10v6M1 12h6m10 0h6" />
                    </>
                  ) : (
                    <>
                      <ellipse cx="12" cy="12" rx="10" ry="4" />
                      <path d="M7 16c-1-2-1.6-4.3-1.6-6.5C5.4 5.4 7 2 9 2c2.4 0 5 4.5 6 10m-3-3 3 3 1.5-4M7 19l-1-3-3 1" />
                    </>
                  )}
                </svg>
              ) : "⠿"}
            </span>
            <span className="cw-stage-move-step">
              {t("cameraMove.stepNumber", { step: step + 1 })}
            </span>
            {step < 2 ? (
              <div className="cw-stage-move-setup-heading">
                <strong>
                  {t(step === 0 ? "cameraMove.setTarget" : "cameraMove.setPath")}
                  <span className="cw-stage-move-setup-operation"> · {presetName}</span>
                </strong>
              </div>
            ) : (
              <strong>{t("cameraMove.timingStep")}</strong>
            )}
            {step === 2 && (
              <div className="cw-stage-move-heading">
                <h3>{t("cameraMove.previewMove", { name: presetName })}</h3>
                <p>{t("cameraMove.timingHint")}</p>
              </div>
            )}
            <div className="cw-stage-move-header-actions">
              {step === 2 && back}
              {cancel}
              {step === 2 && apply}
            </div>
          </header>
          {step === 0 && (
            <>
              <div className="cw-stage-move-setup-description">
                <p className="cw-stage-move-instruction">
                  {t(placed ? "cameraMove.refineTarget" : "cameraMove.placeTarget")}
                </p>
                {targetHeight}
              </div>
              {placed && (
                <div className="cw-stage-move-target-row">
                  <button onClick={() => setPlaced(false)}>
                    ↺　{t("cameraMove.replaceTarget")}
                  </button>
                </div>
              )}
              <footer>{placed && next}</footer>
            </>
          )}
          {step === 1 && (
            <>
              <div className="cw-stage-move-setup-description">
                <p className="cw-stage-move-instruction">{t("cameraMove.bearingHint")}</p>
                {targetHeight}
              </div>
              <div className="cw-stage-move-target-row">
                <StageDragNumber
                  label={t("cameraMove.cameraDistance")}
                  ariaLabel={t("cameraMove.cameraDistance")}
                  value={distance}
                  min={0.2}
                  max={10000}
                  step={0.01}
                  unit={t("cameraMove.unit.m")}
                  valueAlign="start"
                  formatValue={(v) => v.toFixed(2)}
                  onCommit={changeDistance}
                />
              </div>
              <footer>
                {back}
                {next}
              </footer>
            </>
          )}
          {step === 2 && (
            <>
              <div className="cw-stage-move-timing-fields">
                <div>
                  <label>
                    {t("cameraMove.start")}
                    <button
                      className="cw-stage-move-use-current"
                      onClick={() => timing("start", mainTime)}
                    >
                      ◷　{t("cameraMove.useCurrent")}
                    </button>
                  </label>
                  <StageDragNumber
                    label=""
                    ariaLabel={t("cameraMove.start")}
                    value={draft.start}
                    min={0}
                    max={Math.max(0, stage.duration - draft.duration)}
                    step={0.01}
                    unit={t("cameraMove.unit.s")}
                    valueAlign="start"
                    formatValue={(v) => String(Number(v.toFixed(3)))}
                    onCommit={(v) => timing("start", v)}
                  />
                </div>
                <div>
                  <label>{t("cameraMove.duration")}</label>
                  <StageDragNumber
                    label=""
                    ariaLabel={t("cameraMove.duration")}
                    value={draft.duration}
                    min={cameraMoveMinimumDuration(draft, stage.fps)}
                    max={
                      draft.presetId === "half-arc"
                        ? Math.min(
                            stage.duration - draft.start,
                            cameraMovePathLength(draft) * 30,
                          )
                        : maximumDuration
                    }
                    step={0.01}
                    unit={t("cameraMove.unit.s")}
                    valueAlign="start"
                    formatValue={(v) => String(Number(v.toFixed(3)))}
                    onCommit={(v) => timing("duration", v)}
                  />
                </div>
                <div>
                  <label>
                    {t("cameraMove.amplitude")}
                    <output>{amplitude.toFixed(1)}×</output>
                  </label>
                  <div className="cw-stage-move-amplitude">
                    <input
                      aria-label={t("cameraMove.amplitude")}
                      type="range"
                      min={0.1}
                      max={3}
                      step={0.1}
                      value={amplitude}
                      onChange={(event) =>
                        update(
                          cameraMoveWithAmplitude(
                            draft,
                            Number(event.target.value),
                          ),
                        )
                      }
                    />
                  </div>
                  <small>{t("cameraMove.amplitudeHint")}</small>
                </div>
              </div>
              <div
                className="cw-stage-move-previews"
                data-preview-time={pictures.at}
                aria-busy={previewPending}
              >
                <figure>
                  <figcaption>{t("cameraMove.directorView")}</figcaption>
                  {pictures.scene && (
                    <img
                      data-move-view="scene"
                      src={pictures.scene}
                      draggable={false}
                      alt={t("cameraMove.scene")}
                    />
                  )}
                </figure>
                <figure>
                  <figcaption>
                    {t("cameraMove.cameraView")}　
                    <span>{camera.aspectRatio ?? stage.aspectRatio}</span>
                  </figcaption>
                  <div className="cw-stage-move-camera-viewport">
                    <div
                      className="cw-stage-move-frame"
                      style={{
                        "--move-frame-ratio": (camera.aspectRatio ?? stage.aspectRatio).replace(":", "/"),
                      } as CSSProperties}
                    >
                      {pictures.camera && (
                        <img
                          data-move-view="camera"
                          src={pictures.camera}
                          draggable={false}
                          alt={t("cameraMove.camera")}
                        />
                      )}
                    </div>
                  </div>
                </figure>
              </div>
              {timelineContainer &&
                createPortal(
                  <StageCameraMoveTrack
                    camera={{ ...camera, moveClips: [draft] }}
                    shots={stage.shots}
                    duration={stage.duration}
                    fps={stage.fps}
                    editable={!saving}
                    onEdit={() => {}}
                    onCommit={async (next) => update(next, true)}
                    onPreview={(next) => {
                      if (next) update(next);
                    }}
                    onError={setError}
                  />,
                  timelineContainer,
                )}
            </>
          )}
        </section>
        {step < 2 && (
          <aside
            className="cw-stage-move-monitor"
            data-collapsed={collapsed}
            data-empty={!placed || !pictures.camera}
            aria-busy={previewPending}
          >
            <header>
              <span>
                ⠿　
                {t("cameraMove.monitor")}
              </span>
              <button
                aria-label={t("cameraMove.togglePreview")}
                aria-expanded={!collapsed}
                onClick={() => setCollapsed((v) => !v)}
              >
                {collapsed ? "⌄" : "⌃"}
              </button>
            </header>
            {!collapsed &&
              (placed && pictures.camera ? (
                <img
                  data-move-view="camera"
                  src={pictures.camera}
                  draggable={false}
                  alt={t("cameraMove.camera")}
                />
              ) : (
                <p>{t("cameraMove.previewPlaceholder")}</p>
              ))}
          </aside>
        )}
        <div className="cw-stage-move-feedback">
          {seams.length > 0 && (
            <section aria-label={t("cameraMove.seams")}>
              <p>{t("cameraMove.alignDisclosure")}</p>
              {seams.map((seam) => (
                <div key={`${seam.clipId}:${seam.channel}`}>
                  <p>
                    {t("cameraMove.seamDetail", {
                      clip:
                        camera.moveClips?.find((c) => c.id === seam.clipId)
                          ?.name || seam.clipId,
                      time: seam.time.toFixed(9),
                      channel: t(`cameraMove.channel.${seam.channel}` as never),
                      actual: JSON.stringify(seam.actual),
                      expected: JSON.stringify(seam.expected),
                    })}
                  </p>
                  {seam.alignedClip && (
                    <button
                      disabled={replacementApproved}
                      onClick={() => {
                        const aligned = seam.alignedClip;
                        if (!aligned) return;
                        if (seam.clipId === draft.id) {
                          setAlignmentOnly(true);
                          setDraft(aligned);
                        } else
                          setAlignedNeighbors((neighbors) => [
                            ...neighbors.filter((c) => c.id !== seam.clipId),
                            aligned,
                          ]);
                      }}
                    >
                      {t("cameraMove.align", {
                        clip:
                          camera.moveClips?.find((c) => c.id === seam.clipId)
                            ?.name || seam.clipId,
                      })}
                    </button>
                  )}
                </div>
              ))}
              <p>{t("cameraMove.transitionGuidance")}</p>
            </section>
          )}
          {alignedNeighbors.length > 0 && (
            <p role="status">
              {t("cameraMove.alignedNeighbors", {
                clips: alignedNeighbors.map((c) => c.name || c.id).join(", "),
              })}
            </p>
          )}
          {issue === "cameraMove.animation" && alignedNeighbors.length > 0 && (
            <p>{t("cameraMove.reviewClearsAlignment")}</p>
          )}
          {issue === "cameraMove.animation" && onReview && !validReview && (
            <button
              disabled={reviewing || saving}
              onClick={async () => {
                const key = JSON.stringify({
                  draft,
                  stage,
                  alignmentOnly,
                  alignedNeighbors: [],
                });
                setAlignedNeighbors([]);
                currentReviewKey.current = key;
                setReviewing(true);
                setError("");
                setApproved(false);
                try {
                  const result = await onReview(draft, compositionChanged);
                  if (currentReviewKey.current === key) {
                    setReview({ key, result });
                    setStaleReview(false);
                  }
                } catch (error) {
                  setError(
                    error instanceof Error ? error.message : String(error),
                  );
                } finally {
                  setReviewing(false);
                }
              }}
            >
              {t(reviewing ? "cameraMove.reviewing" : "cameraMove.review")}
            </button>
          )}
          {(staleReview || (review && !validReview)) && (
            <p role="status">{t("cameraMove.reviewStale")}</p>
          )}
          {validReview && validReview.impact.channels.length > 0 && (
            <section data-replacement-review>
              <p>
                {t("cameraMove.impact", {
                  camera: validReview.impact.cameraName,
                  version: validReview.version,
                  channels: validReview.impact.channels
                    .map((channel) =>
                      t(`cameraMove.channel.${channel}` as never),
                    )
                    .join(", "),
                  start: validReview.impact.affectedRange.start,
                  end: validReview.impact.affectedRange.end,
                })}
              </p>
              <p>{t("cameraMove.expansion")}</p>
              <p>{t("cameraMove.reviewDraftHint")}</p>
              <ul>
                {validReview.impact.reasons.map((reason) => (
                  <li key={reason}>
                    {t(`cameraMove.reason.${reason}` as never)}
                  </li>
                ))}
              </ul>
              <button
                onClick={() => {
                  setStep(2);
                  setApproved(false);
                }}
              >
                {t("cameraMove.adjustRange")}
              </button>
              <label>
                <input
                  type="checkbox"
                  checked={replacementApproved}
                  disabled={!validReview.replacement.canApply}
                  onChange={(event) => setApproved(event.target.checked)}
                />
                {t("cameraMove.approveReplacement")}
              </label>
              {!validReview.replacement.canApply && (
                <p role="alert">{t("cameraMove.replacementUnavailable")}</p>
              )}
            </section>
          )}
          {feedbackIssue && <p role="alert">{t(feedbackIssue as never)}</p>}
          {previewError && <p role="alert">{previewError}</p>}
          {error && <p role="alert">{error}</p>}
          {placed && maximumDuration + 1e-8 < draft.duration && (
            <p role="alert">
              {t("cameraMove.maximumDuration", {
                duration: maximumDuration.toFixed(2),
              })}
            </p>
          )}
          {step === 2 && (onDelete || onConvert) && (
            <div>
              {onConvert && (
                <button
                  disabled={saving}
                  onClick={() => void perform(onConvert)}
                >
                  {t("cameraMove.convert")}
                </button>
              )}
              {onDelete && (
                <button
                  disabled={saving}
                  onClick={() => void perform(onDelete)}
                >
                  {t("cameraMove.delete")}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
