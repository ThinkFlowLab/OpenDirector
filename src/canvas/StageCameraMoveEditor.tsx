import { StageCameraMoveGeometry, type CameraMovePicture } from "./StageCameraMoveGeometry.tsx";
import type { MessageKey } from "../i18n/types.ts";
import { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n/I18nProvider.tsx";
import {
  stageWithReplacement,
  type CameraMoveReview,
  type CameraMovePreflight,
  sampleCameraMove,
  cameraMoveIssue,
  cameraMoveStoryboardVisibility,
  cameraMoveSeams,
  CAMERA_MOVE_PRESETS,
  cameraMoveDefaultParameters,
  isTranslationMove,
  isOrbitMove,
  isAngularMove,
  retimeCameraMove,
  stageWithCameraMove,
  type CameraMoveClip,
} from "./stageCameraMoves.ts";
import {
  sampleStage,
  sampleStageCamera,
  sampleStageCameraUp,
  type LocalStageDocument,
  type StageCamera,
  type Vector3Value,
} from "./stageDocument.ts";

export function StageCameraMoveEditor({
  stage,
  cameraId,
  clip,
  mainTime,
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
  onApply: (
    clip: CameraMoveClip,
    applyStartingComposition: boolean,
    review?: CameraMoveReview,
    alignedNeighbors?: CameraMoveClip[],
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
  ) => CameraMovePicture;
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState(() => structuredClone(clip));
  const [alignmentOnly, setAlignmentOnly] = useState(false);
  const [alignedNeighbors, setAlignedNeighbors] = useState<CameraMoveClip[]>([]);

  const [review, setReview] = useState<{
    key: string;
    result: CameraMovePreflight;
  } | null>(null);
  const [approved, setApproved] = useState(false);
  const [staleReview, setStaleReview] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const reviewKey = JSON.stringify({ draft, stage, alignmentOnly, alignedNeighbors });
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
  const [step, setStep] = useState(0);
  const [at, setAt] = useState(clip.start);
  const [playing, setPlaying] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [previewError, setPreviewError] = useState("");
  const sceneCamera = useRef<StageCamera | undefined>(undefined);
  const [framingVersion, setFramingVersion] = useState(0);
  const refitScene = useRef(false);
  const [geometryEndpoint, setGeometryEndpoint] = useState<"position" | "target">("position");
  const [geometryDragging, setGeometryDragging] = useState(false);
  const gestureFeedback = useRef<{compositionChanged: boolean; issue: ReturnType<typeof cameraMoveIssue>}>({compositionChanged: false, issue: null});
  const [pictures, setPictures] = useState({ scene: "", camera: "", at: clip.start });
  const [previewPending, setPreviewPending] = useState(true);
  const [resampling, setResampling] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const busy = useRef(false);
  useEffect(() => {
    const previous = document.activeElement;
    const dialog = root.current;
    dialog?.focus();
    let focusInDialog = true;
    const focused = (event: FocusEvent) => {
      // body is the normal blur target while a dialog is being removed.
      if (event.target !== document.body)
        focusInDialog = !!dialog?.contains(event.target as Node);
    };
    document.addEventListener("focusin", focused);
    return () => {
      document.removeEventListener("focusin", focused);
      if (
        focusInDialog &&
        previous instanceof HTMLElement &&
        document.contains(previous)
      )
        previous.focus();
    };
  }, []);
  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    let previous = performance.now();
    const tick = (now: number) => {
      const elapsed = Math.min(0.1, (now - previous) / 1000);
      previous = now;
      setAt((time) => {
        const next = time + elapsed;
        if (next >= draft.start + draft.duration) {
          setPlaying(false);
          return draft.start + draft.duration;
        }
        return next;
      });
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, draft.start, draft.duration]);
  const compositionChanged =
    !alignmentOnly && JSON.stringify(draft.startingPose) !== JSON.stringify(clip.startingPose);
  const candidate = useMemo(
    () =>
      stageWithCameraMove(
        replacementApproved
          ? stageWithReplacement(stage, cameraId, draft, compositionChanged)
          : {...stage,cameras:stage.cameras.map(c=>c.id===cameraId ? {...c,moveClips:c.moveClips?.map(m=>alignedNeighbors.find(a=>a.id===m.id) ?? m)} : c)},
        cameraId,
        draft,
        compositionChanged,
      ),
    [stage, cameraId, draft, compositionChanged, replacementApproved, alignedNeighbors],
  );
  const camera = candidate.cameras.find((camera) => camera.id === cameraId)!;
  const lensKeys = camera.channels?.focalLength ?? [];
  const animatedLens = lensKeys.some(
    (key) => Math.abs(key.value - lensKeys[0]!.value) > 1e-6,
  );
  const presetContract = CAMERA_MOVE_PRESETS.find(p => p.id === draft.presetId)!;
  const parameterContracts = presetContract.parameters;
  const distanceContract = parameterContracts.distance;
  const unit = (key: keyof CameraMoveClip["parameters"]) => {
    const value = parameterContracts[key]?.unit;
    return value ? t(`cameraMove.unit.${value}` as MessageKey) : "";
  };
  const parameterLabel = (key: "angle" | "distance" | "height" | "sweep" | "center" | "anchor") =>
    t(`cameraMove.${key}`, { unit: unit(key) });
  const range = (key: "angle" | "distance" | "height" | "sweep") => (
    <p data-camera-move-range={key}>
      {t("cameraMove.parameterRange", {min: parameterContracts[key]!.min!, max: parameterContracts[key]!.max!, unit: unit(key)})}
    </p>
  );
  const issue = cameraMoveIssue(camera, stage.duration, stage.fps);
  const seams = cameraMoveSeams(camera);
  // Validation and pictures continue updating, but disclosures must not move
  // the pointer surface underneath an active world-space translation.
  const feedbackComposition = geometryDragging ? gestureFeedback.current.compositionChanged : compositionChanged;
  const feedbackIssue = geometryDragging ? gestureFeedback.current.issue : issue;
  const previewFrames = useRef<[number, number]>([0, 0]);
  const previewRequest = useRef({ candidate, stage, cameraId, at, capture, issue, t, autoFit: step !== 0 });
  previewRequest.current = { candidate, stage, cameraId, at, capture, issue, t, autoFit: step !== 0 };
  useEffect(() => {
    if (issue && pictures.scene && !refitScene.current) {
      previewFrames.current.forEach(cancelAnimationFrame);
      previewFrames.current = [0, 0];
      setPreviewPending(false);
      return;
    }
    setPreviewPending(true);
    if (previewFrames.current.some(Boolean)) return;
    // Paint the control/dialog first, then capture the latest request. Keep
    // this bounded task across clock/input updates: cancelling on each frame
    // would starve captures throughout playback or continuous scrubbing.
    previewFrames.current[0] = requestAnimationFrame(() => {
      previewFrames.current[0] = 0;
      previewFrames.current[1] = requestAnimationFrame(() => {
        previewFrames.current[1] = 0;
        const request = previewRequest.current;
        try {
          const previewStage = request.issue ? request.stage : request.candidate;
          const scene = request.capture(previewStage, request.cameraId, request.at, "scene", request.autoFit || refitScene.current ? undefined : sceneCamera.current);
          refitScene.current = false;
          if (JSON.stringify(sceneCamera.current) !== JSON.stringify(scene.camera)) sceneCamera.current = scene.camera;
          setPictures({
            scene: scene.image,
            camera: request.capture(previewStage, request.cameraId, request.at, "camera").image,
            at: request.at,
          });
          setPreviewError("");
        } catch {
          setPreviewError(request.t("editors.stage.ui.rendererNotReady"));
        } finally {
          setPreviewPending(false);
        }
      });
    });
  }, [candidate, cameraId, at, capture, issue, t, step, framingVersion]);
  useEffect(() => () => {
    previewFrames.current.forEach(cancelAnimationFrame);
    previewFrames.current = [0, 0];
  }, []);
  const sampled = sampleStage(stage, at);
  const fresh = sampleStageCamera({...stage,cameras:stage.cameras.map(c=>c.id===cameraId ? {...c,moveClips:c.moveClips?.filter(m=>m.id!==draft.id && m.start<draft.start)} : c)}, cameraId, draft.start);
  const summary = (pose: CameraMoveClip["startingPose"]) =>
    `${t("cameraMove.position")}: ${[pose.position.x, pose.position.y, pose.position.z].map((value) => value.toFixed(2)).join(", ")}; ${t("cameraMove.lookAt")}: ${[pose.target.x, pose.target.y, pose.target.z].map((value) => value.toFixed(2)).join(", ")}; ${t("cameraMove.fov")}: ${pose.fov.toFixed(2)}`;
  const [snapTiming, setSnapTiming] = useState(true);
  const numeric = (key: "start" | "duration", label: string) => (
    <label>
      {label}
      <input
        type="number"
        step={1 / stage.fps}
        value={draft[key]}
        onChange={(event) => {
          const value = Math.round(Number(event.target.value) * 1e9) / 1e9;
          setDraft((draft) =>
            retimeCameraMove(
              draft,
              key === "start" ? "move" : "right",
              key === "start" ? value : draft.start + value,
              stage.fps,
              snapTiming,
            ),
          );
          setPlaying(false);
          setAt(key === "start" ? value : draft.start);
          setResampling(false);
        }}
      />
    </label>
  );
  const editComposition = (update: (draft: CameraMoveClip) => CameraMoveClip) => {
    setAlignmentOnly(false);
    setDraft(update);
  };
  const editEndpoint = (field: "position" | "target", value: Vector3Value) => {
    setPlaying(false);
    setAt(draft.start);
    editComposition(draft => ({
      ...draft,
      ...(draft.presetId === "dolly-zoom" && field === "target" ? {parameters: {...draft.parameters, anchor: value}} : {}),
      startingPose: {...draft.startingPose, [field]: value},
    }));
  };
  const vector = (field: "position" | "target", label: string) => (
    <fieldset>
      <legend>{label}</legend>
      {(["x", "y", "z"] as const).map(axis => <label key={axis}>
        {axis.toUpperCase()}
        <input aria-label={`${label} ${axis.toUpperCase()}`} type="number" step="0.1" value={draft.startingPose[field][axis]}
          onChange={event => editEndpoint(field, {...draft.startingPose[field], [axis]: Number(event.target.value)})}/>
      </label>)}
    </fieldset>
  );
  const perform = async (action: () => Promise<void>) => {
    if (busy.current) return;
    busy.current = true;
    setError("");
    setSaving(true);
    setPlaying(false);
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      if (review) {
        setReview(null);
        setApproved(false);
        setStaleReview(true);
      }
    } finally {
      busy.current = false;
      setSaving(false);
    }
  };
  return (
    <div
      className="cw-stage-move-backdrop"
      onPointerDown={(event) => event.stopPropagation()}
    >
      <div
        className="cw-stage-move-editor"
        ref={root}
        role="dialog"
        aria-modal="true"
        aria-label={t("cameraMove.title")}
        tabIndex={-1}
        onKeyDown={(event) => {
          event.stopPropagation();
          if (event.key === "Escape" && !saving) {
            event.preventDefault();
            onClose();
          }
          if (event.key === "Tab") {
            const controls = [
              ...(root.current?.querySelectorAll<HTMLElement>(
                'button:not(:disabled), input:not(:disabled), select:not(:disabled), [tabindex="0"]',
              ) ?? []),
            ].filter((node) => node.getClientRects().length);
            const first = controls[0],
              last = controls.at(-1);
            if (
              event.shiftKey &&
              (document.activeElement === first ||
                document.activeElement === root.current)
            ) {
              event.preventDefault();
              last?.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
              event.preventDefault();
              first?.focus();
            }
          }
        }}
      >
        <header>
          <h3>
            {t("cameraMove.title")} · {camera.name}
          </h3>
          <button
            aria-label={t("cameraMove.close")}
            disabled={saving}
            onClick={onClose}
          >
            ×
          </button>
        </header>
        <nav aria-label={t("cameraMove.steps")}>
          {(["composition", "path", "timingStep"] as const).map(
            (key, index) => (
              <button
                key={key}
                aria-label={t(`cameraMove.${key}`)}
                aria-current={step === index ? "step" : undefined}
                onClick={() => setStep(index)}
              >
                {index + 1}. {t(`cameraMove.${key}`)}
              </button>
            ),
          )}
        </nav>
        {step === 0 && (
          <section>
            {vector("position", t("cameraMove.position"))}
            {vector("target", t("cameraMove.lookAt"))}
            <label>
              {t("cameraMove.fov")}
              <input
                type="number"
                min="1"
                max="179"
                disabled={animatedLens}
                value={draft.startingPose.fov}
                onChange={(event) =>
                  editComposition((draft) => ({
                    ...draft,
                    startingPose: {
                      ...draft.startingPose,
                      fov: Number(event.target.value),
                    },
                  }))
                }
              />
            </label>
            {animatedLens && <p>{t("cameraMove.lensIndependent")}</p>}
            <label>
              {t("cameraMove.pickTarget")}
              <select
                aria-label={t("cameraMove.pickTarget")}
                value=""
                onChange={(event) => {
                  const object = sampled.objects.find(
                    (object) => object.id === event.target.value,
                  );
                  if (object)
                    editComposition((draft) => ({
                      ...draft,
                      ...(draft.presetId === "dolly-zoom" ? {parameters:{...draft.parameters,anchor:{...object.position}}} : {}),
                      startingPose: {
                        ...draft.startingPose,
                        target: { ...object.position },
                      },
                    }));
                }}
              >
                <option value="">{t("cameraMove.pickChoose")}</option>
                {sampled.objects.map((object) => (
                  <option key={object.id} value={object.id}>
                    {object.name}
                  </option>
                ))}
              </select>
            </label>
            <p>{t("cameraMove.captureHint", { time: at.toFixed(2) })}</p>
          </section>
        )}
        {step === 1 && (
          <section>
            <label>
              {t("cameraMove.name")}
              <input
                value={draft.name}
                onChange={(event) =>
                  setDraft((draft) => ({ ...draft, name: event.target.value }))
                }
              />
            </label>
            <label>
              {t("cameraMove.path")}
              <select
                aria-label={t("cameraMove.path")}
                value={draft.presetId}
                onChange={(event) =>
                  setDraft((draft) => ({
                    ...draft,
                    presetId: event.target.value as CameraMoveClip["presetId"],
                    algorithmVersion: CAMERA_MOVE_PRESETS.find(p => p.id === event.target.value)!.algorithmVersion,
                    parameters: cameraMoveDefaultParameters(
                      event.target.value as CameraMoveClip["presetId"],
                      draft.startingPose,
                      sampleStageCameraUp({...stage, cameras: stage.cameras.map(c => c.id === cameraId ? {...c, moveClips: c.moveClips?.filter(m => m.id !== draft.id)} : c)}, cameraId, draft.start),
                    ),
                  }))
                }
              >
                {CAMERA_MOVE_PRESETS.map((preset) => (
                  <option key={preset.id} value={preset.id}>
                    {t(`cameraMove.${preset.id}`)}
                  </option>
                ))}
              </select>
            </label>
            {isTranslationMove(draft.presetId) && (
              <label>
                {t("cameraMove.viewingPolicy")}
                <select
                  aria-label={t("cameraMove.viewingPolicy")}
                  value={draft.parameters.viewingPolicy}
                  onChange={(event) =>
                    setDraft((draft) => ({
                      ...draft,
                      parameters: {
                        ...draft.parameters,
                        viewingPolicy: event.target.value as
                          | "fixed-target"
                          | "parallel-sightline",
                      },
                    }))
                  }
                >
{parameterContracts.viewingPolicy!.enum!.map(value => <option key={value} value={value}>{t(`cameraMove.${value}` as MessageKey)}</option>)}
                </select>
              </label>
            )}
            {draft.presetId === "lateral" && (
              <label>
                {t("cameraMove.direction")}
                <select
                  aria-label={t("cameraMove.direction")}
                  value={draft.parameters.direction}
                  onChange={(event) =>
                    setDraft((draft) => ({
                      ...draft,
                      parameters: {
                        ...draft.parameters,
                        direction: event.target.value as "left" | "right",
                      },
                    }))
                  }
                >
{parameterContracts.direction!.enum!.map(value => <option key={value} value={value}>{t(`cameraMove.${value}` as MessageKey)}</option>)}
                </select>
              </label>
            )}
            {isTranslationMove(draft.presetId) && (
              <p>{t("cameraMove.translationHint")}</p>
            )}
            {isAngularMove(draft.presetId) || draft.presetId === "roll" ? (
              <>
                <label>
                  {parameterLabel("angle")}
                  <input
                    aria-label={parameterLabel("angle")}
                    type="number"
                    min={parameterContracts.angle!.min}
                    max={parameterContracts.angle!.max}
                    step=".1"
                    value={draft.parameters.angle}
                    onChange={(event) =>
                      setDraft((draft) => ({
                        ...draft,
                        parameters: {
                          ...draft.parameters,
                          angle: Number(event.target.value),
                        },
                      }))
                    }
                  />
                </label>
                {draft.presetId === "tilt" && (
                  <label>
                    {t("cameraMove.tiltDirection")}
                    <select
                      aria-label={t("cameraMove.tiltDirection")}
                      value={draft.parameters.tiltDirection}
                      onChange={(event) =>
                        setDraft((draft) => ({
                          ...draft,
                          parameters: {
                            ...draft.parameters,
                            tiltDirection: event.target.value as "up" | "down",
                          },
                        }))
                      }
                    >
{parameterContracts.tiltDirection!.enum!.map(value => <option key={value} value={value}>{t(`cameraMove.${value}` as MessageKey)}</option>)}
                    </select>
                  </label>
                )}
                {draft.presetId === "roll" ? (
                  <>
                    <p>{t("cameraMove.rollHint", {min: parameterContracts.angle!.min!, max: parameterContracts.angle!.max!, unit: unit("angle")})}</p>
                    {range("angle")}
                  </>
                ) : (
                  <>
                    <p>{t("cameraMove.angularHint")}</p>
                    {range("angle")}
                    <p>{t("cameraMove.angularUp")}</p>
                  </>
                )}
              </>
            ) : isOrbitMove(draft.presetId) ? (
              <>
                <fieldset>
                  <legend>{parameterLabel("center")}</legend>
                  {(["x", "y", "z"] as const).map((axis) => (
                    <label key={axis}>
                      {axis.toUpperCase()}
                      <input
                        aria-label={`${parameterLabel("center")} ${axis.toUpperCase()}`}
                        type="number"
                        step=".1"
                        value={draft.parameters.center?.[axis] ?? 0}
                        onChange={(event) =>
                          setDraft((draft) => ({
                            ...draft,
                            parameters: {
                              ...draft.parameters,
                              center: {
                                ...draft.parameters.center!,
                                [axis]: Number(event.target.value),
                              },
                            },
                          }))
                        }
                      />
                    </label>
                  ))}
                </fieldset>
                <label>
                  {t("cameraMove.orbitDirection")}
                  <select
                    aria-label={t("cameraMove.orbitDirection")}
                    value={draft.parameters.orbitDirection}
                    onChange={(event) =>
                      setDraft((draft) => ({
                        ...draft,
                        parameters: {
                          ...draft.parameters,
                          orbitDirection: event.target.value as
                            | "clockwise"
                            | "counterclockwise",
                        },
                      }))
                    }
                  >
{parameterContracts.orbitDirection!.enum!.map(value => <option key={value} value={value}>{t(`cameraMove.${value}` as MessageKey)}</option>)}
                  </select>
                </label>
                <label>
                  {parameterLabel("sweep")}
                  <input
                    type="number"
                    min={parameterContracts.sweep!.min}
                    max={parameterContracts.sweep!.max}
                    step=".1"
                    disabled={parameterContracts.sweep!.min === parameterContracts.sweep!.max}
                    value={draft.parameters.sweep}
                    onChange={(event) =>
                      setDraft((draft) => ({
                        ...draft,
                        parameters: {
                          ...draft.parameters,
                          sweep: Number(event.target.value),
                        },
                      }))
                    }
                  />
                </label>
                {draft.presetId === "spiral-rise" && (
                  <>
                    <label>
                      {parameterLabel("height")}
                      <input
                        aria-label={parameterLabel("height")}
                        type="number"
                        min={parameterContracts.height!.min}
                        max={parameterContracts.height!.max}
                        step=".1"
                        value={draft.parameters.height}
                        onChange={(event) =>
                          setDraft((draft) => ({
                            ...draft,
                            parameters: {
                              ...draft.parameters,
                              height: Number(event.target.value),
                            },
                          }))
                        }
                      />
                    </label>
                    <p>{t("cameraMove.spiralHint")}</p>
                    {range("height")}
                    <p>{t("cameraMove.orientationHint")}</p>
                  </>
                )}
                <p>{t("cameraMove.orbitHint")}</p>
                {range("sweep")}
              </>
            ) : (
              <>
                {" "}
                {draft.presetId === "dolly-zoom" && <>
                  <fieldset><legend>{parameterLabel("anchor")}</legend>
                    {(["x","y","z"] as const).map(axis=><label key={axis}>{axis.toUpperCase()}<input aria-label={`${parameterLabel("anchor")} ${axis.toUpperCase()}`} type="number" step=".1" value={draft.parameters.anchor?.[axis] ?? 0} onChange={event=>setDraft(draft=>{
                      const anchor={...draft.parameters.anchor!,[axis]:Number(event.target.value)};
                      return {...draft,parameters:{...draft.parameters,anchor},startingPose:{...draft.startingPose,target:{...anchor}}};
                    })}/></label>)}
                  </fieldset>
                  <p>{t("cameraMove.dollyHint")}</p>
                </>}
                <label>
                  {parameterLabel("distance")}
                  <input
                    type="number"
                    min={distanceContract!.min}
                    max={distanceContract!.max}
                    step="0.1"
                    value={draft.parameters.distance}
                    onChange={(event) =>
                      setDraft((draft) => ({
                        ...draft,
                        parameters: {
                          ...draft.parameters,
                          distance: Number(event.target.value),
                        },
                      }))
                    }
                  />
                </label>
                {range("distance")}
                {draft.presetId === "dolly-zoom" && <p>{t("cameraMove.dollyRange", {min: distanceContract!.min!, max: distanceContract!.max!, minMagnitude: distanceContract!.minMagnitude!, unit: unit("distance")})}</p>}
                <div role="group" aria-label={t("cameraMove.amplitude")}>
                  {distanceContract!.shortcuts!.map((distance) => (
                    <button
                      key={distance}
                      onClick={() =>
                        setDraft((draft) => ({
                          ...draft,
                          parameters: { ...draft.parameters, distance },
                        }))
                      }
                    >
                      {distance} {unit("distance")}
                    </button>
                  ))}
                </div>
              </>
            )}
          </section>
        )}
        {step === 2 && (
          <section>
            {draft.presetId === "dolly-zoom" && !issue && <p data-dolly-lens>{t("cameraMove.coupledLens",{start:draft.startingPose.fov.toFixed(2),end:sampleCameraMove(draft,1).fov.toFixed(2)})}</p>}
            {numeric("start", t("cameraMove.start"))}
            {numeric("duration", t("cameraMove.duration"))}
            <p data-testid="camera-move-storyboard-visibility">
              {t(`cameraMove.visibility.${cameraMoveStoryboardVisibility(draft, cameraId, stage.shots).visibility}`)}
            </p>
            <p>{t("cameraMove.absoluteTimeHint")}</p>
            {(["left", "right"] as const).map((edge) => (
              <label key={edge}>
                {t(`cameraMove.${edge}Time`)}
                <input
                  type="number"
                  step={1 / stage.fps}
                  value={
                    edge === "left"
                      ? draft.start
                      : Math.round((draft.start + draft.duration) * 1e9) / 1e9
                  }
                  onChange={(event) => {
                    setDraft((draft) =>
                      retimeCameraMove(
                        draft,
                        edge,
                        Number(event.target.value),
                        stage.fps,
                        snapTiming,
                      ),
                    );
                    setPlaying(false);
                    setResampling(false);
                  }}
                />
              </label>
            ))}
            <label>
              <input
                type="checkbox"
                checked={snapTiming}
                onChange={(event) => setSnapTiming(event.target.checked)}
              />
              {t("cameraMove.snap")}
            </label>
            <p>{t("cameraMove.stretchHint")}</p>
            <button
              onClick={() => {
                setDraft((draft) => ({ ...draft, start: mainTime }));
                setAt(mainTime);
              }}
            >
              {t("cameraMove.useCurrent")}
            </button>
            <label>
              {t("cameraMove.easing")}
              <select
                value={draft.easing.kind}
                onChange={(event) =>
                  setDraft((draft) => ({
                    ...draft,
                    easing:
                      event.target.value === "linear"
                        ? { kind: "linear" }
                        : { kind: "bezier", controlPoints: [0.42, 0, 0.58, 1] },
                  }))
                }
              >
                <option value="linear">{t("cameraMove.linear")}</option>
                <option value="bezier">{t("cameraMove.ease")}</option>
              </select>
            </label>
            <p>{t("cameraMove.resampleHint")}</p>
            <button onClick={() => setResampling(true)}>
              {t("cameraMove.resample")}
            </button>
            {resampling && (
              <div role="region" aria-label={t("cameraMove.resampleReview")}>
                <p>
                  {t("cameraMove.resampleBefore")} {summary(draft.startingPose)}
                </p>
                <p>
                  {t("cameraMove.resampleAfter")} {summary(fresh)}
                </p>
                <button
                  onClick={() => {
                    setAlignmentOnly(true);
                    setDraft((draft) => ({
                      ...draft,
                      startingPose: structuredClone(fresh),
                      ...(draft.presetId === "dolly-zoom" ? {parameters:{...draft.parameters,anchor:structuredClone(fresh.target)}} : {}),
                      ...(draft.presetId === "roll"
                        ? {
                            parameters: {
                              ...draft.parameters,
                              baselineUp: sampleStageCameraUp(
                                {
                                  ...stage,
                                  cameras: stage.cameras.map((c) =>
                                    c.id === cameraId
                                      ? {
                                          ...c,
                                          moveClips: c.moveClips?.filter(
                                            (m) => m.id !== draft.id,
                                          ),
                                        }
                                      : c,
                                  ),
                                },
                                cameraId,
                                draft.start,
                              ),
                            },
                          }
                        : {}),
                    }));
                    setResampling(false);
                  }}
                >
                  {t("cameraMove.confirmResample")}
                </button>
                <button onClick={() => setResampling(false)}>
                  {t("cameraMove.keepComposition")}
                </button>
              </div>
            )}
          </section>
        )}
        {feedbackComposition && (
          <p role="status">{t("cameraMove.baselineDisclosure")}</p>
        )}
        {feedbackIssue && <p>{t("cameraMove.geometryStale")}</p>}
        <div className="cw-stage-move-previews" aria-busy={previewPending} data-preview-time={pictures.at}>
          {(["scene", "camera"] as const).map((view) => (
            <figure key={view}>
              <figcaption>
                {t(`cameraMove.${view}`)} · {pictures.at.toFixed(2)} s
              </figcaption>
              {view === "scene" && step === 0 && pictures.scene && sceneCamera.current ? (
                <StageCameraMoveGeometry image={pictures.scene} viewCamera={sceneCamera.current}
                  pose={draft.startingPose} disabled={saving}
                  endpoint={geometryEndpoint} onSelectEndpoint={setGeometryEndpoint}
                  onDragChange={dragging => {
                    if (dragging) gestureFeedback.current = {compositionChanged, issue};
                    setGeometryDragging(dragging);
                  }}
                  onFit={() => {refitScene.current = true; setFramingVersion(version => version + 1);}}
                  onEdit={editEndpoint} onGesture={() => {setPlaying(false); setAt(draft.start);}}/>
              ) : pictures[view] && (
                <img
                  data-move-view={view}
                  src={pictures[view]}
                  draggable={false}
                  alt={t(`cameraMove.${view}`)}
                />
              )}
            </figure>
          ))}
        </div>
        <label>
          {t("cameraMove.time")}
          <input
            aria-label={t("cameraMove.time")}
            type="range"
            min={0}
            max={stage.duration}
            step={1 / stage.fps}
            value={at}
            onChange={(event) => {
              setPlaying(false);
              setAt(Number(event.target.value));
            }}
          />
          <output>{at.toFixed(2)}</output>
        </label>
        <button
          disabled={!!issue}
          onClick={() => {
            if (!playing && at >= draft.start + draft.duration)
              setAt(draft.start);
            setPlaying(!playing);
          }}
        >
          {t(playing ? "cameraMove.pause" : "cameraMove.play")}
        </button>
        {seams.length > 0 && <section aria-label={t("cameraMove.seams")}>
          <p>{t("cameraMove.alignDisclosure")}</p>
          {seams.map(seam=><div key={`${seam.clipId}:${seam.channel}`}>
            <p>{t("cameraMove.seamDetail", {clip: camera.moveClips?.find(c=>c.id===seam.clipId)?.name || seam.clipId,time:seam.time.toFixed(9),channel:t(`cameraMove.channel.${seam.channel}` as never),actual:JSON.stringify(seam.actual),expected:JSON.stringify(seam.expected)})}</p>
            {seam.alignedClip && <button disabled={replacementApproved} onClick={()=>{
              const aligned=seam.alignedClip;
              if (!aligned) return;
              if (seam.clipId===draft.id) {setAlignmentOnly(true);setDraft(aligned);}
              else setAlignedNeighbors(neighbors=>[...neighbors.filter(c=>c.id!==seam.clipId),aligned]);
            }}>{t("cameraMove.align",{clip:camera.moveClips?.find(c=>c.id===seam.clipId)?.name || seam.clipId})}</button>}
          </div>)}
          <p>{t("cameraMove.transitionGuidance")}</p>
        </section>}
        {alignedNeighbors.length > 0 && <p role="status">{t("cameraMove.alignedNeighbors",{clips:alignedNeighbors.map(c=>c.name || c.id).join(", ")})}</p>}
        {issue === "cameraMove.animation" && alignedNeighbors.length>0 && <p>{t("cameraMove.reviewClearsAlignment")}</p>}
        {issue === "cameraMove.animation" && onReview && !validReview && (
          <button
            disabled={reviewing || saving}
            onClick={async () => {
              const key = JSON.stringify({draft,stage,alignmentOnly,alignedNeighbors:[]});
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
                  .map((channel) => t(`cameraMove.channel.${channel}` as never))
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
        {onConvert && <section><p>{t("cameraMove.convertDisclosure")}</p><button disabled={saving} onClick={() => void perform(onConvert)}>{t("cameraMove.convert")}</button></section>}
        <footer>
          {onDelete && (
            <button disabled={saving} onClick={() => void perform(onDelete)}>
              {t("cameraMove.delete")}
            </button>
          )}
          <button disabled={saving} onClick={onClose}>
            {t("cameraMove.cancel")}
          </button>
          {step > 0 && (
            <button onClick={() => setStep(step - 1)}>
              {t("cameraMove.back")}
            </button>
          )}
          {step < 2 ? (
            <button onClick={() => setStep(step + 1)}>
              {t("cameraMove.next")}
            </button>
          ) : (
            <button
              disabled={!!issue || saving}
              onClick={() =>
                void perform(() =>
                  onApply(
                    draft,
                    compositionChanged,
                    replacementApproved
                      ? validReview!.replacement.review
                      : undefined,
                    alignedNeighbors,
                  ),
                )
              }
            >
              {t("cameraMove.apply")}
            </button>
          )}
        </footer>
      </div>
    </div>
  );
}
