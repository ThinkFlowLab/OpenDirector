/** Pure recipe sampling and channel ownership, independent of admission. */
import cameraMovePresets from "../../contracts/cameraMovePresets.json" with { type: "json" };
import type { CameraMovePresetId } from "../../contracts/cameraMovePresetIds.ts";
import type { StageCamera, StageCameraRig } from "./stageConsoleDocument.ts";

export interface CameraMoveClip {
  id: string;
  name: string;
  presetId: CameraMovePresetId;
  algorithmVersion: 1;
  start: number;
  duration: number;
  startingPose: StageCamera;
  parameters: {
    angle?: number;
    anchor?: { x: number; y: number; z: number };
    tiltDirection?: "up" | "down";
    distance: number;
    center?: { x: number; y: number; z: number };
    orbitDirection?: "clockwise" | "counterclockwise";
    sweep?: number;
    direction?: "left" | "right";
    viewingPolicy?: "fixed-target" | "parallel-sightline";
  };
}

export interface CameraMoveParameterContract {
  type: string;
  required?: boolean;
  min?: number;
  max?: number;
  minMagnitude?: number;
  default: number | string;
  unit?: string;
  enum?: string[];
  shortcuts?: number[];
}

export const CAMERA_MOVE_PRESETS = cameraMovePresets as {
  id: CameraMovePresetId;
  algorithmVersion: 1;
  nameKey: string;
  names: Record<string, string>;
  controlledChannels: ("position" | "target" | "roll" | "focalLength")[];
  parameters: Partial<Record<keyof CameraMoveClip["parameters"], CameraMoveParameterContract>>;
}[];

export function cameraMoveControlledChannels(
  clip: CameraMoveClip,
): readonly ("position" | "target" | "roll" | "focalLength")[] {
  return (
    CAMERA_MOVE_PRESETS.find(
      (preset) =>
        preset.id === clip.presetId &&
        preset.algorithmVersion === clip.algorithmVersion,
    )?.controlledChannels ?? []
  );
}

export function isAngularMove(presetId: CameraMoveClip["presetId"]) {
  return ["pan-left", "pan-right", "tilt"].includes(presetId);
}

/** Pan uses world +Y; tilt uses the captured horizontal camera-right axis.
 * The target is an offset from the effective position, which remains independently authored. */
export function angularBasis(clip: CameraMoveClip) {
  const p = clip.startingPose;
  const f = {
    x: p.target.x - p.position.x,
    y: p.target.y - p.position.y,
    z: p.target.z - p.position.z,
  };
  const h = Math.hypot(f.x, f.z);
  const axis =
    clip.presetId === "tilt"
      ? { x: -f.z / h, y: 0, z: f.x / h }
      : { x: 0, y: 1, z: 0 };
  const dot = axis.x * f.x + axis.y * f.y + axis.z * f.z;
  const c = { x: axis.x * dot, y: axis.y * dot, z: axis.z * dot };
  const a = { x: f.x - c.x, y: f.y - c.y, z: f.z - c.z };
  const b = {
    x: axis.y * f.z - axis.z * f.y,
    y: axis.z * f.x - axis.x * f.z,
    z: axis.x * f.y - axis.y * f.x,
  };
  const angle =
    ((clip.parameters.angle! * Math.PI) / 180) *
    (clip.presetId === "pan-right" ||
    (clip.presetId === "tilt" && clip.parameters.tiltDirection === "down")
      ? -1
      : 1);
  return { a, b, c, angle, length: Math.hypot(f.x, f.y, f.z), horizontal: h };
}

export function isTranslationMove(presetId: CameraMoveClip["presetId"]) {
  return ["lateral", "rise", "descend"].includes(presetId);
}

export function isOrbitMove(presetId: CameraMoveClip["presetId"]) {
  return (
    presetId === "orbit" ||
    presetId === "half-arc"
  );
}

/** Metres in world space. Lateral right is the horizontal right of the opening sightline; elevation follows world Y. */
export function sampleCameraMove(
  clip: CameraMoveClip,
  progress: number,
  effectivePosition?: StageCamera["position"],
): StageCamera {
  const pose = clip.startingPose;
  if (clip.presetId === "roll") return structuredClone(pose);
  if (clip.presetId === "dolly-zoom") {
    const anchor = clip.parameters.anchor!;
    const depth = Math.hypot(anchor.x-pose.position.x, anchor.y-pose.position.y, anchor.z-pose.position.z);
    const travel = clip.parameters.distance*Math.max(0,Math.min(1,progress));
    const ratio = (depth-travel)/depth;
    return {...pose, position: {x:pose.position.x+(anchor.x-pose.position.x)*(travel/depth), y:pose.position.y+(anchor.y-pose.position.y)*(travel/depth), z:pose.position.z+(anchor.z-pose.position.z)*(travel/depth)}, target:{...anchor}, fov:2*Math.atan(Math.tan(pose.fov*Math.PI/360)/ratio)*180/Math.PI};
  }
  if (isAngularMove(clip.presetId)) {
    const { a, b, c, angle } = angularBasis(clip),
      t = angle * Math.max(0, Math.min(1, progress));
    const position = effectivePosition ?? pose.position;
    return {
      ...pose,
      position: { ...position },
      target: {
        x: position.x + a.x * Math.cos(t) + b.x * Math.sin(t) + c.x,
        y: position.y + a.y * Math.cos(t) + b.y * Math.sin(t) + c.y,
        z: position.z + a.z * Math.cos(t) + b.z * Math.sin(t) + c.z,
      },
    };
  }
  if (isOrbitMove(clip.presetId)) {
    if (progress <= 0)
      return {
        ...pose,
        position: { ...pose.position },
        target: { ...pose.target },
      };
    const center = clip.parameters.center!;
    const angle =
      ((Math.max(0, Math.min(1, progress)) * clip.parameters.sweep! * Math.PI) /
        180) *
      (clip.parameters.orbitDirection === "clockwise" ? 1 : -1);
    const rotate = (point: typeof pose.position) => ({
      x:
        center.x +
        (point.x - center.x) * Math.cos(angle) +
        (point.z - center.z) * Math.sin(angle),
      y: point.y,
      z:
        center.z -
        (point.x - center.x) * Math.sin(angle) +
        (point.z - center.z) * Math.cos(angle),
    });
    return {
      ...pose,
      position: rotate(pose.position),
      target: rotate(pose.target),
    };
  }
  const forward = {
    x: pose.target.x - pose.position.x,
    y: pose.target.y - pose.position.y,
    z: pose.target.z - pose.position.z,
  };
  let direction: typeof forward;
  if (clip.presetId === "lateral") {
    const horizontal = Math.hypot(forward.x, forward.z);
    const length = horizontal > 1e-6 ? horizontal : NaN;
    const sign = clip.parameters.direction === "left" ? -1 : 1;
    direction = {
      x: (-forward.z / length) * sign,
      y: 0,
      z: (forward.x / length) * sign,
    };
  } else if (clip.presetId === "rise" || clip.presetId === "descend") {
    direction = { x: 0, y: clip.presetId === "rise" ? 1 : -1, z: 0 };
  } else {
    const length = Math.hypot(forward.x, forward.y, forward.z);
    const sign = clip.presetId === "push-in" ? 1 : -1;
    direction = {
      x: (forward.x / length) * sign,
      y: (forward.y / length) * sign,
      z: (forward.z / length) * sign,
    };
  }
  const distance =
    Math.max(0, Math.min(1, progress)) * clip.parameters.distance;
  const translated = (point: typeof forward) => ({
    x: point.x + direction.x * distance,
    y: point.y + direction.y * distance,
    z: point.z + direction.z * distance,
  });
  return {
    ...pose,
    position: translated(pose.position),
    target:
      isTranslationMove(clip.presetId) &&
      clip.parameters.viewingPolicy === "parallel-sightline"
        ? translated(pose.target)
        : { ...pose.target },
  };
}

export const CAMERA_MOVE_SEAM_TOLERANCE = 1e-6;

export function cameraMoveResumeTime(camera: StageCameraRig, clip: CameraMoveClip, channel: ReturnType<typeof cameraMoveControlledChannels>[number]) {
  const keys = camera.channels?.[channel] ?? [];
  const explicit=keys.find(k=>k.manualBoundary && k.time>=clip.start+clip.duration)?.time ?? Infinity;
  return Math.min(explicit, keys.find((left, index) => {
    const right = keys[index + 1];
    return right && left.time >= clip.start + clip.duration && (typeof left.value==='number' && typeof right.value==='number' ? left.value!==right.value : (['x','y','z'] as const).some(axis=>(left.value as StageCamera['position'])[axis] !== (right.value as StageCamera['position'])[axis]));
  })?.time ?? Infinity);
}

export function seamValueEqual(a: unknown, b: unknown, tolerance=CAMERA_MOVE_SEAM_TOLERANCE): boolean {
  if (typeof a === 'number' && typeof b === 'number') return Math.abs(a-b) <= tolerance;
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
  const left = a as {x:number;y:number;z:number}, right = b as typeof left;
  return (['x','y','z'] as const).every(axis=>Math.abs(left[axis]-right[axis])<=tolerance);
}

export function sampleCameraMoveRoll(clip: CameraMoveClip, progress: number) {
  return (
    (clip.startingPose.roll ?? 0) +
    ((clip.parameters.angle ?? 0) * Math.PI) / 180 * Math.max(0, Math.min(1, progress))
  );
}
