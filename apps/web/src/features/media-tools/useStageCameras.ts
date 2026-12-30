import { useEffect } from "react";
import { useI18n } from "../../i18n/I18nProvider";
import { applyStageCameraPath, recordStageCameraPathPoint } from "./stageTimeline";
import {
  editStageCameraAt, defaultStageCamera, sampleStageCameraRigPose, stageWithCamera,
  type Vector3Value, type LocalStageDocument, type StageCamera, type StagePreviewSource,
} from "./stageDocument";
import type { StageValueEdits } from "./stageEditorTypes";
import type { DirectorStageCameraPreset } from "./directorStageViewState";

type Props = {
  stage: Pick<LocalStageDocument, "objects" | "cameras" | "aspectRatio" | "duration" | "fps">;
  edits: StageValueEdits;
  selectedCameraId: string | null;
  time: number;
  dynamic: boolean;
  playing: boolean;
  getTime: () => number;
  getView: () => StageCamera | null;
  presetPose: (preset: DirectorStageCameraPreset, objectId: string) => StageCamera | undefined;
  canUseView: boolean;
  canDeleteCamera: boolean;
  setSelectedCamera: (id: string | null) => void;
  choosePreviewSource: (source: StagePreviewSource) => void;
  deleteCamera: (id: string) => void;
  pendingCameraPreset: DirectorStageCameraPreset | null;
  setPendingCameraPreset: (preset: DirectorStageCameraPreset | null) => void;
};
export function useStageCameras({
  stage, edits, selectedCameraId, time, dynamic,
  playing, getTime, getView, presetPose, canUseView,
  canDeleteCamera, setSelectedCamera, choosePreviewSource, deleteCamera,
  pendingCameraPreset, setPendingCameraPreset,
}: Props) {
  const { t } = useI18n();
  const { edit } = edits;
  const hasSubjects = stage.objects.length > 0;
  const activateCamera = (cameraId: string) => {
    setSelectedCamera(cameraId);
    choosePreviewSource({ kind: "camera", cameraId });
  };
  const addCamera = (pose: StageCamera) => {
    const id = crypto.randomUUID();
    const added = edit((current) =>
      stageWithCamera(current, {
        id,
        name: t("editors.stage.ui.cameraName", { number: current.cameras.length + 1 }),
        pose,
        aspectRatio: current.aspectRatio,
        keyframes: [],
      }),
    );
    if (added) {
      activateCamera(id);
      setPendingCameraPreset(null);
    }
  };
  const addFromView = () => {
    if (!canUseView) return;
    const pose = getView();
    if (!pose) return;
    addCamera(pose);
  };
  useEffect(() => {
    if (!hasSubjects && pendingCameraPreset) setPendingCameraPreset(null);
  }, [hasSubjects, pendingCameraPreset]);
  const forCamera = (id: string) => {
    const bindCamera = <T,>(patch: (value: T) => Partial<StageCamera>) =>
      edits.bindValue<T>((current, value) => editStageCameraAt(current, id, getTime(), patch(value)));
    return {
      select: setSelectedCamera,
      canRemove: canDeleteCamera,
      remove: () => deleteCamera(id),
      rename: (name: string) =>
        edit((current) => ({
          ...current,
          cameras: current.cameras.map((camera) => (camera.id === id ? { ...camera, name } : camera)),
        })),
      setAspectRatio: (aspectRatio: LocalStageDocument["aspectRatio"]) =>
        edit((current) => ({ ...current, aspectRatio })),
      reset: () => edit((current) => editStageCameraAt(current, id, getTime(), defaultStageCamera())),
      vector: (field: "position" | "target") => bindCamera<Vector3Value>((value) => ({ [field]: value })),
      number: (patch: (value: number) => Partial<StageCamera>) => bindCamera(patch),
      record: (mode: "position" | "target" | "both") => {
        const view = getView();
        if (view) edit((current) => recordStageCameraPathPoint(current, id, getTime(), view, mode));
      },
      applyPath: (start: number, end: number, paths: Parameters<typeof applyStageCameraPath>[4]) =>
        edit((current) => applyStageCameraPath(current, id, start, end, paths)),
    };
  };
  const selectedCamera = stage.cameras.find((camera) => camera.id === selectedCameraId);
  const inspector = selectedCamera && {
    selectedCamera,
    stage,
    time,
    cameraValue: sampleStageCameraRigPose(selectedCamera, time),
    actions: forCamera(selectedCamera.id),
    path: dynamic ? { disabled: !canUseView || playing } : null,
  };
  const addCameraForPreset = (preset: DirectorStageCameraPreset, objectId: string) => {
    const pose = presetPose(preset, objectId);
    if (!pose) return;
    addCamera(pose);
  };
  return {
    activateCamera, addCameraForPreset, inspector,
    shelf: { canUseView, addFromView, hasSubjects, pendingCameraPreset, armCameraPreset: setPendingCameraPreset },
  };
}
