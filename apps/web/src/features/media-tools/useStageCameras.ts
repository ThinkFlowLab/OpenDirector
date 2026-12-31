import { useEffect } from "react";
import { useI18n } from "../../i18n/I18nProvider";
import {
  editStageCameraAt, defaultStageCamera, sampleStageCameraRigPose, stageWithCamera,
  type Vector3Value, type LocalStageDocument, type StageCamera, type StagePreviewSource,
} from "./stageConsoleDocument";
import type { StageValueEdits } from "./stageEditorTypes";
import type { DirectorStageCameraPreset } from "./directorStageViewState";

type Props = {
  stage: Pick<LocalStageDocument, "objects" | "cameras" | "aspectRatio" | "duration" | "fps">;
  edits: StageValueEdits;
  selectedCameraId: string | null;
  time: number;
  getTime: () => number;
  getView: () => StageCamera | null;
  presetPose: (preset: DirectorStageCameraPreset, objectId: string) => StageCamera | undefined;
  canUseView: boolean;
  setSelectedCamera: (id: string | null) => void;
  choosePreviewSource: (source: StagePreviewSource) => void;
  pendingCameraPreset: DirectorStageCameraPreset | null;
  setPendingCameraPreset: (preset: DirectorStageCameraPreset | null) => void;
};
export function useStageCameras({
  stage, edits, selectedCameraId, time, getTime, getView, presetPose, canUseView,
  setSelectedCamera, choosePreviewSource,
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
      canRemove: stage.cameras.length > 1,
      remove: () => edit(current => {
        if (current.cameras.length <= 1) return current;
        const cameras = current.cameras.filter(camera => camera.id !== id);
        return { ...current, cameras, activeCameraId: current.activeCameraId === id ? cameras[0]!.id : current.activeCameraId };
      }),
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
    };
  };
  const selectedCamera = stage.cameras.find((camera) => camera.id === selectedCameraId);
  const inspector = selectedCamera && {
    selectedCamera,
    stage,
    cameraValue: sampleStageCameraRigPose(selectedCamera, time),
    actions: forCamera(selectedCamera.id),
  };
  const addCameraForPreset = (preset: DirectorStageCameraPreset, objectId: string) => {
    const pose = presetPose(preset, objectId);
    if (!pose) return;
    addCamera(pose);
  };
  return {
    addCameraForPreset, inspector,
    shelf: { canUseView, addFromView, hasSubjects, pendingCameraPreset, armCameraPreset: setPendingCameraPreset },
  };
}
