import type { DirectorStageCameraPreset } from "./directorStageViewState.ts";
import type { StageCamera, Vector3Value } from "./stageConsoleDocument.ts";

interface CameraPresetSpec {
  position: Vector3Value;
  target: Vector3Value;
  fov: number;
  roll?: number;
}

const radians = (degrees: number) => (degrees * Math.PI) / 180;

export const STAGE_CAMERA_PRESETS: Record<
  DirectorStageCameraPreset,
  CameraPresetSpec
> = {
  frontMedium: { position: { x: 0, y: 0.08, z: 3 }, target: { x: 0, y: 0.08, z: 0 }, fov: 35 },
  frontClose: { position: { x: 0, y: 0.32, z: 1.15 }, target: { x: 0, y: 0.32, z: 0 }, fov: 28 },
  frontWide: { position: { x: 0, y: 0, z: 4 }, target: { x: 0, y: 0, z: 0 }, fov: 42 },
  sideTrack: { position: { x: 3, y: 0.08, z: 0 }, target: { x: 0, y: 0.08, z: 0.35 }, fov: 40 },
  sideClose: { position: { x: 1.25, y: 0.32, z: 0 }, target: { x: 0, y: 0.32, z: 0.15 }, fov: 32 },
  backMedium: { position: { x: 0, y: 0.08, z: -3 }, target: { x: 0, y: 0.08, z: 0 }, fov: 36 },
  overheadWide: { position: { x: 0, y: 1.7, z: 3.2 }, target: { x: 0, y: -0.05, z: 0 }, fov: 44 },
  highAngle: { position: { x: 1.55, y: 2.27, z: 1.55 }, target: { x: 0, y: 0.08, z: 0 }, fov: 44 },
  lowAngle: { position: { x: 0, y: -0.42, z: 2.4 }, target: { x: 0, y: 0.18, z: 0 }, fov: 38 },
  lowWide: { position: { x: 0, y: -0.35, z: 1.35 }, target: { x: 0, y: 0.02, z: 0 }, fov: 62 },
  overShoulder: { position: { x: 0.18, y: 0.32, z: -0.2 }, target: { x: 0, y: 0.32, z: 0 }, fov: 34 },
  bird: { position: { x: 0, y: 4, z: 0.01 }, target: { x: 0, y: 0, z: 0 }, fov: 52 },
  dutch: { position: { x: 0, y: 0.08, z: 3 }, target: { x: 0, y: 0.08, z: 0 }, fov: 36, roll: radians(15) },
};

export const STAGE_CAMERA_PRESET_IDS = Object.keys(
  STAGE_CAMERA_PRESETS,
) as DirectorStageCameraPreset[];

export const DEFAULT_PERSON_HEIGHT = 1.9;

export function cameraPresetPose(
  preset: DirectorStageCameraPreset,
  subject: {
    kind?: string;
    position: Vector3Value;
    rotation: Vector3Value;
  },
  height?: number,
): StageCamera {
  const subjectHeight =
    height !== undefined && Number.isFinite(height) && height > 0
      ? height
      : subject.kind === "person"
        ? DEFAULT_PERSON_HEIGHT
        : 1;
  const center = {
    x: subject.position.x,
    y: subject.position.y + subjectHeight / 2,
    z: subject.position.z,
  };
  const cos = Math.cos(subject.rotation.y);
  const sin = Math.sin(subject.rotation.y);
  const spec = STAGE_CAMERA_PRESETS[preset];
  const place = (offset: Vector3Value): Vector3Value => ({
    x: center.x + subjectHeight * (offset.x * cos + offset.z * sin),
    y: center.y + subjectHeight * offset.y,
    z: center.z + subjectHeight * (-offset.x * sin + offset.z * cos),
  });
  return {
    position: place(spec.position),
    target: place(spec.target),
    fov: spec.fov,
    roll: spec.roll ?? 0,
  };
}
