import { useMemo, useState } from "react";
import { createMovementHistory } from "./stageMovementHistory";
import type { StageDraftEffects, StageHistoryStep } from "./stageDraftController.ts";
import {
  stageWithCameraMove, cameraMoveDefaultParameters, cameraMoveWithAmplitude, CAMERA_MOVE_PRESETS,
  isAngularMove, type CameraMoveReview, type CameraMoveClip,
} from "./stageCameraMoves.ts";
import { StageCameraMoveEditor } from "./StageCameraMoveEditor.tsx";
import * as THREE from "three";
import type { StageStillItem } from "../providers/model";
import {
  parseLocalStageValue, sampleStageCamera, stageWithCamera, sameLocalStage,
  sampleStagePreview, type LocalStageDocument, type StageCamera, type StageCameraRig,
} from "./stageDocument";
import type { DirectorStagePreviewMode } from "./directorStageViewState";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { poseStagePreviewCamera } from "./stageStoryboardThumbnailRender.ts";
import { stageStoryboardThumbnailSize } from "./stageStoryboardThumbnail.ts";
import { disposeObject } from "./stageThreeScene.ts";
import type { DirectorStageProps } from "./useStageHost";
import type { stageCapture } from "./stageCaptureLayers";

type MovementDraft = {
  cameraId: string;
  clip: CameraMoveClip;
  mainTime: number;
  view: StageCamera;
  camera?: StageCameraRig;
};
export function useMovementPreview() {
  const [current, setCurrent] = useState<MovementDraft | null>(null);
  const [seek, setSeek] = useState<{ time: number } | null>(null);
  const [timelineTime, setTimelineTime] = useState<number | null>(null);
  const begin = (movement: MovementDraft) => {
    setCurrent(movement);
    setSeek(null);
    setTimelineTime(null);
  };
  return {
    current, open: current !== null,
    begin,
    close: () => setCurrent(null),
    seek,
    seekTo: current ? (time: number) => setSeek({ time }) : null,
    timelineTime, setTimelineTime,
  };
}

type Props = {
  draft: Parameters<typeof createMovementHistory>[0];
  preview: ReturnType<typeof useMovementPreview>;
  getTime: () => number;
  choosePreviewMode: (mode: DirectorStagePreviewMode) => void;
  getView: () => StageCamera | null;
  capturePreview: ReturnType<typeof stageCapture>["capturePreview"];
  onApply: DirectorStageProps["onApply"];
  stills: StageStillItem[];
  draftEffects: StageDraftEffects;
  retainDraft: () => never;
  setAssetNotice: (value: string) => void;
  sceneRevision: number;
  onPreviewCameraMove: DirectorStageProps["onPreviewCameraMove"];
  activateCamera: (id: string) => void;
  editable: boolean;
  setError: (message: string) => void;
  onApplyCameraMove: DirectorStageProps["onApplyCameraMove"];
};
export function useStageMovement({
  draft, preview, getTime, choosePreviewMode, getView, capturePreview,
  onApply, stills, draftEffects, retainDraft, setAssetNotice, sceneRevision, onPreviewCameraMove,
  activateCamera, editable, setError, onApplyCameraMove,
}: Props) {
  const { current: movementDraft } = preview;
  const [movementTimelineContainer, setMovementTimelineContainer] = useState<HTMLDivElement | null>(null);
  const stage = draft.stage;
  const movementStage = useMemo(
    () => (movementDraft?.camera ? { ...stage, cameras: [...stage.cameras, movementDraft.camera] } : stage),
    [stage, movementDraft?.camera],
  );
  const { t } = useI18n();
  const [history] = useState(() => createMovementHistory(draft));
  const movementEffects = {
    ...draftEffects, retainDraft, closeMovement: preview.close,
    movementNotice: (notice: "saved" | "converted") =>
      setAssetNotice(t(notice === "saved" ? "cameraMove.saved" : "cameraMove.converted")),
  };
  const openMovement = (
    cameraId: string | null,
    presetId: CameraMoveClip["presetId"],
    existing?: CameraMoveClip,
  ) => {
    const current = draft.stage;
    if (cameraId && !current.cameras.some((camera) => camera.id === cameraId)) return;
    const view = getView();
    if (!view) return;
    const start = Math.min(getTime(), Math.max(0, current.duration - 1 / current.fps));
    const available = current.duration - start;
    const radius = presetId === "half-arc" ? Math.max(0.2, Math.min(4, available / (3 * Math.PI))) : 4;
    const temporary: StageCameraRig | undefined = cameraId
      ? undefined
      : {
          id: crypto.randomUUID(),
          name: t("editors.stage.ui.cameraName", { number: current.cameras.length + 1 }),
          aspectRatio: current.aspectRatio,
          pose: { position: { x: 0, y: 0, z: radius }, target: { x: 0, y: 0, z: 0 }, fov: 50 },
          keyframes: [],
        };
    const targetId = cameraId ?? temporary!.id;
    const pose = temporary?.pose ?? sampleStageCamera(current, targetId, start);
    const recipe =
      existing ??
      cameraMoveWithAmplitude(
        {
          id: crypto.randomUUID(),
          name: "",
          presetId,
          algorithmVersion: CAMERA_MOVE_PRESETS.find((p) => p.id === presetId)!.algorithmVersion,
          start,
          duration: Math.min(3, available),
          startingPose: pose,
          parameters: cameraMoveDefaultParameters(presetId, pose),
        },
        1,
      );
    choosePreviewMode("dynamic");
    preview.begin({ cameraId: targetId, mainTime: getTime(), clip: recipe, view, camera: temporary });
  };

  const captureMovement = (
    draft: LocalStageDocument,
    cameraId: string,
    time: number,
    view: "scene" | "camera" = "camera",
    sceneCamera?: StageCamera,
    showMovement = true,
    sceneSize = { width: 1280, height: 720 },
  ) => {
    const camera = draft.cameras.find((camera) => camera.id === cameraId)!;
    const sample = sampleStagePreview(draft, { kind: "camera", cameraId }, time, t);
    const overlays = new THREE.Group();
    const clip = movementDraft?.clip;
    const moves = camera.moveClips ?? [];
    const selected = showMovement
      ? (moves.find((value) => value.id === clip?.id) ?? moves.at(-1))
      : undefined;
    if (view === "scene") {
      const body = new THREE.Mesh(
        new THREE.BoxGeometry(0.32, 0.23, 0.45),
        new THREE.MeshBasicMaterial({ color: 0x9ca5a5 }),
      );
      body.position.copy(sample.camera.position);
      body.lookAt(sample.camera.target.x, sample.camera.target.y, sample.camera.target.z);
      if (showMovement) overlays.add(body);
      else {
        body.geometry.dispose();
        body.material.dispose();
      }
      const optical = new THREE.PerspectiveCamera(sample.camera.fov, 16 / 9, 0.1, 0.7);
      poseStagePreviewCamera(optical, sample.camera, 16 / 9);
      optical.updateMatrixWorld();
      const helper = new THREE.CameraHelper(optical);
      helper.setColors(
        ...(Array.from({ length: 5 }, () => new THREE.Color(0x7ccbc9)) as [
          THREE.Color,
          THREE.Color,
          THREE.Color,
          THREE.Color,
          THREE.Color,
        ]),
      );
      if (showMovement) overlays.add(helper);
      else helper.dispose();
      const sightline = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3().copy(sample.camera.position),
          new THREE.Vector3().copy(sample.camera.target),
        ]),
        new THREE.LineBasicMaterial({ color: 0xc9a14d, depthTest: false }),
      );
      if (showMovement) overlays.add(sightline);
      else {
        sightline.geometry.dispose();
        sightline.material.dispose();
      }
      if (showMovement) {
        const point = selected?.startingPose.target ?? sample.camera.target;
        const targetMarker = new THREE.Mesh(
          new THREE.SphereGeometry(0.09, 12, 8),
          new THREE.MeshBasicMaterial({ color: 0xff243c, depthTest: false }),
        );
        targetMarker.position.copy(point);
        const stem = new THREE.Line(
          new THREE.BufferGeometry().setFromPoints([
            new THREE.Vector3(point.x, 0, point.z),
            new THREE.Vector3().copy(point),
          ]),
          new THREE.LineBasicMaterial({ color: 0xdddddd, depthTest: false }),
        );
        const foot = new THREE.Mesh(
          new THREE.RingGeometry(0.09, 0.12, 24),
          new THREE.MeshBasicMaterial({ color: 0xdddddd, side: THREE.DoubleSide, depthTest: false }),
        );
        foot.rotation.x = -Math.PI / 2;
        foot.position.set(point.x, 0.005, point.z);
        overlays.add(targetMarker, stem, foot);
      }
      const points = selected
        ? Array.from({ length: 33 }, (_, index) => {
            const pose = sampleStageCamera(
              draft,
              cameraId,
              selected.start + (selected.duration * index) / 32,
              t,
            );
            const position = isAngularMove(selected.presetId) ? pose.target : pose.position;
            return new THREE.Vector3(position.x, position.y, position.z);
          })
        : [sample.camera.position, sample.camera.target].map(
            (position) => new THREE.Vector3(position.x, position.y, position.z),
          );
      if (selected) {
        overlays.add(
          new THREE.Line(
            new THREE.BufferGeometry().setFromPoints(points),
            new THREE.LineBasicMaterial({ color: 0xc9a14d, depthTest: false }),
          ),
        );
        for (const position of [points[0]!, points.at(-1)!]) {
          const marker = new THREE.Mesh(
            new THREE.SphereGeometry(0.045, 12, 8),
            new THREE.MeshBasicMaterial({ color: 0x7ccbc9, depthTest: false }),
          );
          marker.position.copy(position);
          overlays.add(marker);
        }
        if (selected.presetId === "roll") {
          const markerCamera = new THREE.PerspectiveCamera();
          const markerPoints: THREE.Vector3[] = [];
          for (let i = 0; i <= 8; i++) {
            const at = selected.start + (selected.duration * i) / 8;
            const pose = sampleStageCamera(draft, cameraId, at, t);
            poseStagePreviewCamera(markerCamera, pose, 1);
            const origin = new THREE.Vector3(pose.position.x, pose.position.y, pose.position.z);
            markerPoints.push(
              origin,
              origin.clone().add(new THREE.Vector3(0, 1, 0).applyQuaternion(markerCamera.quaternion)),
            );
          }
          overlays.add(
            new THREE.LineSegments(
              new THREE.BufferGeometry().setFromPoints(markerPoints),
              new THREE.LineBasicMaterial({ color: 0xbda0ff, depthTest: false }),
            ),
          );
        }
      }
      const viewTarget = selected?.startingPose.target ?? sample.camera.target;
      const bounds = new THREE.Box3().setFromPoints([
        ...points,
        ...draft.objects
          .flatMap((object) => [object.position, ...object.keyframes.map((frame) => frame.value.position)])
          .map((position) => new THREE.Vector3(position.x, position.y, position.z)),
        new THREE.Vector3(viewTarget.x, viewTarget.y, viewTarget.z),
      ]);
      const center = bounds.getCenter(new THREE.Vector3());
      const radius = Math.max(3, bounds.getSize(new THREE.Vector3()).length() * 0.9);
      sample.camera = {
        position: { x: center.x + radius, y: center.y + radius * 0.8, z: center.z + radius },
        target: { x: center.x, y: center.y, z: center.z },
        fov: 45,
      };
    }
    if (view === "scene" && sceneCamera) sample.camera = sceneCamera;
    const thumbnailSize = stageStoryboardThumbnailSize(
      view === "scene" ? "16:9" : (camera.aspectRatio ?? draft.aspectRatio),
    );
    const scale = 768 / Math.max(thumbnailSize.width, thumbnailSize.height);
    const previewSize =
      view === "scene"
        ? sceneSize
        : {
            width: Math.round(thumbnailSize.width * scale),
            height: Math.round(thumbnailSize.height * scale),
          };
    try {
      const image = capturePreview(sample, previewSize, view === "scene" ? overlays : undefined);
      return { image, camera: sample.camera };
    } finally {
      disposeObject(overlays);
    }
  };
  const save = async (next: LocalStageDocument, afterClose?: () => void) => {
    const basis = draft.stage;
    if (sameLocalStage(basis, next)) return preview.close();
    await onApply(next, stills);
    history.accept({ kind: "saved", stage: next, stills, basis, afterClose }, movementEffects);
  };
  const updateClips = (cameraId: string, clipId: string, replacement?: CameraMoveClip) => {
    const current = draft.stage;
    const clips = current.cameras.find(camera => camera.id === cameraId)?.moveClips;
    if (!clips?.some(clip => clip.id === clipId)) throw new Error(t("editors.stage.ui.editFailed"));
    const moveClips = replacement
      ? clips.map(clip => clip.id === clipId ? replacement : clip)
      : clips.filter(clip => clip.id !== clipId);
    return save(parseLocalStageValue({
      ...current, cameras: current.cameras.map(camera => camera.id === cameraId ? { ...camera, moveClips } : camera),
    }, t));
  };
  const savedClip = () => draft.stage.cameras.find(camera => camera.id === movementDraft?.cameraId)
    ?.moveClips?.find(clip => clip.id === movementDraft?.clip.id);
  const canEditClip = movementDraft && !!savedClip();
  return {
    replay: (step: StageHistoryStep) => history.replay(step, onApplyCameraMove, stills, retainDraft),
    startMovement: (preset: CameraMoveClip["presetId"]) => openMovement(null, preset),
    timeline: {
      preview: movementDraft && { time: preview.timelineTime, mount: setMovementTimelineContainer },
      track: (cameraId: string) => ({
        editable,
        onError: setError,
        onEdit: (clip: CameraMoveClip) => openMovement(cameraId, clip.presetId, clip),
        onCommit: async (clip: CameraMoveClip) => updateClips(cameraId, clip.id, clip),
      }),
    },
    movementEditor: movementDraft && (
      <StageCameraMoveEditor
        key={movementDraft.clip.id}
        stage={movementStage}
        isNew={!!movementDraft.camera}
        cameraId={movementDraft.cameraId}
        clip={movementDraft.clip}
        mainTime={movementDraft.mainTime}
        initialSceneCamera={movementDraft.view}
        sceneRevision={sceneRevision}
        timelineContainer={movementTimelineContainer}
        seek={preview.seek}
        onTimelineTime={preview.setTimelineTime}
        capture={captureMovement}
        onClose={preview.close}
        onReview={
          !movementDraft.camera
            ? (clip, applyStartingComposition) =>
                onPreviewCameraMove({
                  stage: draft.stage, cameraId: movementDraft.cameraId, clip, applyStartingComposition,
                })
            : undefined
        }
        onApply={async (
          clip,
          applyStartingComposition,
          replacementReview?: CameraMoveReview,
          alignedNeighbors: CameraMoveClip[] = [],
        ) => {
          const { cameraId, camera } = movementDraft;
          const basis = draft.stage;
          if (camera) {
            const next = stageWithCamera(basis, { ...camera, pose: clip.startingPose, moveClips: [clip] });
            return save(next, () => activateCamera(cameraId));
          }
          if (replacementReview) {
            const applied = await onApplyCameraMove({
              stage: basis, cameraId, clip, applyStartingComposition, replacementReview,
            });
            history.accept({ kind: "reviewed", applied, stills, basis }, movementEffects);
            return;
          }
          const next = stageWithCameraMove(basis, cameraId, clip, applyStartingComposition, alignedNeighbors);
          await save(parseLocalStageValue(next, t));
        }}
        onConvert={canEditClip ? async () => {
          const { cameraId } = movementDraft;
          const clip = savedClip();
          if (!clip) throw new Error(t("editors.stage.ui.editFailed"));
          const basis = draft.stage;
          const applied = await onApplyCameraMove({
            stage: basis, cameraId, clip, applyStartingComposition: false, convert: true,
          });
          history.accept({ kind: "converted", applied, stills, basis, cameraId, clip }, movementEffects);
        } : undefined}
        onDelete={canEditClip ? async () => updateClips(movementDraft.cameraId, movementDraft.clip.id) : undefined}
      />
    ),
  };
}
