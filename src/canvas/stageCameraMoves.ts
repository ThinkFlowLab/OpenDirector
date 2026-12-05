import cameraMovePresets from "../contracts/cameraMovePresets.json" with { type: "json" };
import type { CameraMovePresetId } from "../contracts/cameraMovePresetIds.ts";
import { normalizeStoryboardTime, storyboardBlockEnd } from "./stageStoryboardRules.ts";
import {
  sampleStageCameraRigUp,
  sampleStageCameraRigPose,
} from "./stageDocument.ts";
import type {
  StageCamera,
  StageCameraRig,
  StageTransition,
} from "./stageDocument.ts";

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
    baselineUp?: { x: number; y: number; z: number };
    tiltDirection?: "up" | "down";
    distance: number;
    center?: { x: number; y: number; z: number };
    orbitDirection?: "clockwise" | "counterclockwise";
    sweep?: number;
    height?: number;
    direction?: "left" | "right";
    viewingPolicy?: "fixed-target" | "parallel-sightline";
  };
  easing: StageTransition;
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
  controlledChannels: ("position" | "target" | "up" | "focalLength")[];
  parameters: Partial<Record<keyof CameraMoveClip["parameters"], CameraMoveParameterContract>>;
}[];

/** Resolve catalog defaults against the captured composition, without changing IDs. */
export function cameraMoveDefaultParameters(
  presetId: CameraMovePresetId,
  startingPose: StageCamera,
  sampledUp = { x: 0, y: 1, z: 0 },
): CameraMoveClip["parameters"] {
  const preset = CAMERA_MOVE_PRESETS.find(p => p.id === presetId)!;
  const parameters: Record<string, unknown> = {};
  for (const [key, contract] of Object.entries(preset.parameters)) {
    parameters[key] = contract.default === "starting-target"
      ? structuredClone(startingPose.target)
      : contract.default === "sampled-up" ? structuredClone(sampledUp) : contract.default;
  }
  // The persisted recipe shape retains distance even for paths that do not use it.
  parameters.distance ??= CAMERA_MOVE_PRESETS.find(p => p.parameters.distance)!.parameters.distance!.default;
  return parameters as CameraMoveClip["parameters"];
}
export function cameraMoveControlledChannels(
  clip: CameraMoveClip,
): readonly ("position" | "target" | "up" | "focalLength")[] {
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
function angularBasis(clip: CameraMoveClip) {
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
function rotationDotMaximum(a: number, b: number, c: number, angle: number) {
  const candidates = [0, angle],
    critical = Math.atan2(b, a);
  for (let k = -3; k <= 3; k++) {
    const t = critical + k * Math.PI;
    if (t >= Math.min(0, angle) && t <= Math.max(0, angle)) candidates.push(t);
  }
  return Math.max(
    ...candidates.map((t) => Math.abs(a * Math.cos(t) + b * Math.sin(t) + c)),
  );
}
function safeAngularGeometry(camera: StageCameraRig, clip: CameraMoveClip) {
  const { a, b, c, angle, length, horizontal } = angularBasis(clip);
  if (!Number.isFinite(length) || length <= 1e-6 || horizontal <= 1e-6)
    return false;
  const up = camera.channels?.up?.length
    ? camera.channels.up.map((k) => k.value)
    : [{ x: 0, y: 1, z: 0 }];
  const norm = Math.hypot(up[0]!.x, up[0]!.y, up[0]!.z);
  if (!Number.isFinite(norm) || norm <= 1e-6) return false;
  const ref = { x: up[0]!.x / norm, y: up[0]!.y / norm, z: up[0]!.z / norm };
  const dot = (v: typeof a) => v.x * ref.x + v.y * ref.y + v.z * ref.z;
  const maxDot = rotationDotMaximum(
    dot(a) / length,
    dot(b) / length,
    dot(c) / length,
    angle,
  );
  const minParallel = Math.min(...up.map(dot));
  const maxPerp = Math.max(
    ...up.map((v) =>
      Math.hypot(
        v.x - ref.x * dot(v),
        v.y - ref.y * dot(v),
        v.z - ref.z * dot(v),
      ),
    ),
  );
  if (
    maxDot >= 1 - 1e-12 ||
    minParallel <= 1e-6 ||
    Math.sqrt(Math.max(0, 1 - maxDot * maxDot)) * minParallel <=
      maxDot * maxPerp + 1e-6
  )
    return false;
  const positionKeys =
    camera.channels?.position ??
    camera.keyframes.map((key) => ({ ...key, value: key.value.position }));
  // The existing interpolator subtracts endpoints before blending. Finite
  // convex bounds alone do not prove those intermediate deltas are representable.
  if (
    positionKeys.some(
      (key, index) =>
        index > 0 &&
        (["x", "y", "z"] as const).some(
          (axis) =>
            !Number.isFinite(
              key.value[axis] - positionKeys[index - 1]!.value[axis],
            ),
        ),
    )
  )
    return false;
  const positions = [
    camera.pose.position,
    ...(camera.channels?.position ?? []).map((k) => k.value),
    ...(camera.moveClips ?? []).flatMap((m) =>
      isOrbitMove(m.presetId) &&
      (!m.parameters.center || m.parameters.sweep === undefined)
        ? []
        : [m.startingPose.position, sampleCameraMove(m, 1).position],
    ),
  ];
  return positions.every((p) =>
    ["x", "y", "z"].every((axis) => {
      const value = p[axis as "x"];
      return (
        Number.isFinite(Math.abs(value) + length) &&
        length > 1e-6 + 64 * Number.EPSILON * (Math.abs(value) + length)
      );
    }),
  );
}

export function isTranslationMove(presetId: CameraMoveClip["presetId"]) {
  return ["lateral", "rise", "descend"].includes(presetId);
}

export function isOrbitMove(presetId: CameraMoveClip["presetId"]) {
  return (
    presetId === "orbit" ||
    presetId === "half-arc" ||
    presetId === "spiral-rise"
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
      y:
        point.y +
        (clip.presetId === "spiral-rise"
          ? clip.parameters.height! * Math.max(0, Math.min(1, progress))
          : 0),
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

/** Minimum segment separation catches a target crossing even when both endpoints are valid. */
function validMoveGeometry(clip: CameraMoveClip) {
  const pose = clip.startingPose;
  if (clip.presetId === "dolly-zoom") return validDollyGeometry(clip);
  if (isOrbitMove(clip.presetId)) {
    const center = clip.parameters.center;
    if (!center) return false;
    const separation = Math.hypot(
      pose.target.x - pose.position.x,
      pose.target.y - pose.position.y,
      pose.target.z - pose.position.z,
    );
    const boundsFinite = [pose.position, pose.target].every((point) => {
      const radius = Math.hypot(point.x - center.x, point.z - center.z);
      const scale = Math.max(
        1,
        Math.abs(center.x) + radius,
        Math.abs(center.z) + radius,
        Math.abs(point.y),
        Math.abs(
          point.y +
            (clip.presetId === "spiral-rise" ? clip.parameters.height! : 0),
        ),
      );
      return (
        separation > 1e-6 + 64 * Number.EPSILON * scale &&
        Number.isFinite(radius) &&
        [
          center.x + radius,
          center.x - radius,
          center.z + radius,
          center.z - radius,
          point.y +
            (clip.presetId === "spiral-rise" ? clip.parameters.height! : 0),
        ].every(Number.isFinite)
      );
    });
    return (
      boundsFinite &&
      Math.hypot(pose.position.x - center.x, pose.position.z - center.z) > 1e-6
    );
  }
  const end = sampleCameraMove(clip, 1);
  if (![end.position.x, end.position.y, end.position.z].every(Number.isFinite))
    return false;
  if (
    isTranslationMove(clip.presetId) &&
    clip.parameters.viewingPolicy === "parallel-sightline"
  )
    return true;
  const delta = {
    x: end.position.x - pose.position.x,
    y: end.position.y - pose.position.y,
    z: end.position.z - pose.position.z,
  };
  const toward = {
    x: pose.target.x - pose.position.x,
    y: pose.target.y - pose.position.y,
    z: pose.target.z - pose.position.z,
  };
  const nearest = Math.max(
    0,
    Math.min(
      1,
      (toward.x * delta.x + toward.y * delta.y + toward.z * delta.z) /
        (delta.x ** 2 + delta.y ** 2 + delta.z ** 2),
    ),
  );
  return (
    Math.hypot(
      toward.x - delta.x * nearest,
      toward.y - delta.y * nearest,
      toward.z - delta.z * nearest,
    ) > 1e-6
  );
}

/** Conservative full-yaw proof. Up interpolation stays in the key-value hull;
 * common vertical sign and this strict cone separation exclude zero/collinear
 * vectors for every angle, easing value, and held endpoint, without sampling. */
function safeSpiralOrientation(camera: StageCameraRig, clip: CameraMoveClip) {
  const p = clip.startingPose;
  const horizontal = Math.hypot(
    p.target.x - p.position.x,
    p.target.z - p.position.z,
  );
  const vertical = Math.abs(p.target.y - p.position.y);
  const up = camera.channels?.up?.length
    ? camera.channels.up.map((key) => key.value)
    : [{ x: 0, y: 1, z: 0 }];
  if (
    up.every(
      (value) =>
        value.x === up[0]!.x && value.y === up[0]!.y && value.z === up[0]!.z,
    )
  ) {
    const gazeLength = Math.hypot(horizontal, vertical),
      u = up[0]!;
    const upLength = Math.hypot(u.x, u.y, u.z);
    if (!Number.isFinite(upLength) || upLength <= 1e-6) return false;
    const fx = (p.target.x - p.position.x) / gazeLength,
      fy = (p.target.y - p.position.y) / gazeLength,
      fz = (p.target.z - p.position.z) / gazeLength;
    const ux = u.x / upLength,
      uy = u.y / upLength,
      uz = u.z / upLength;
    const a = fx * ux + fz * uz,
      b = fz * ux - fx * uz,
      c = fy * uy;
    const sweep =
      ((clip.parameters.sweep! * Math.PI) / 180) *
      (clip.parameters.orbitDirection === "clockwise" ? 1 : -1);
    const angles = [0, sweep],
      critical = Math.atan2(b, a);
    for (let k = -3; k <= 3; k++) {
      const angle = critical + k * Math.PI;
      if (angle >= Math.min(0, sweep) && angle <= Math.max(0, sweep))
        angles.push(angle);
    }
    return angles.every(
      (angle) =>
        Math.abs(a * Math.cos(angle) + b * Math.sin(angle) + c) < 1 - 1e-12,
    );
  }
  const norms = up.map((v) => Math.hypot(v.x, v.y, v.z));
  if (norms.some((n) => !Number.isFinite(n) || n <= 1e-6)) return false;
  // Positive key scaling preserves the interpolation cone, not its magnitude.
  const directions = up.map((v, i) => ({
    x: v.x / norms[i]!,
    y: v.y / norms[i]!,
    z: v.z / norms[i]!,
  }));
  const sign = Math.sign(directions[0]!.y);
  const minY = Math.min(...directions.map((value) => value.y * sign));
  const maxHorizontal = Math.max(
    ...directions.map((value) => Math.hypot(value.x, value.z)),
  );
  return minY > 1e-6 && horizontal * minY > vertical * maxHorizontal + 1e-6;
}

/** The gaze segment / up-key hull has a bilinear cross-product hull. A
 * separating plane excludes zero across the complete path and endpoint hold.
 * With static up, use the exact nearest point on the cross-product segment.
 * Animated up uses the same witness conservatively; ambiguous hulls reject. */
function safeLinearOrientation(camera: StageCameraRig, clip: CameraMoveClip) {
  const axes = ["x", "y", "z"] as const;
  const poses = [clip.startingPose, sampleCameraMove(clip, 1)];
  let gazes = poses.map((p) => axes.map((a) => p.target[a] - p.position[a]));
  let ups = camera.channels?.up?.length
    ? camera.channels.up.map((k) => axes.map((a) => k.value[a]))
    : [[0, 1, 0]];
  const lengths = [...gazes, ...ups].map((v) => Math.hypot(...v));
  if (lengths.some((n) => !Number.isFinite(n) || n <= 1e-6)) return false;
  gazes = gazes.map((g, i) => g.map((v) => v / lengths[i]!));
  ups = ups.map((u, i) => u.map((v) => v / lengths[i + 2]!));
  const cross = (a: number[], b: number[]) => [
    a[1]! * b[2]! - a[2]! * b[1]!,
    a[2]! * b[0]! - a[0]! * b[2]!,
    a[0]! * b[1]! - a[1]! * b[0]!,
  ];
  const first = cross(gazes[0]!, ups[0]!),
    last = cross(gazes[1]!, ups[0]!);
  const delta = last.map((v, i) => v - first[i]!);
  const squared = delta.reduce((n, v) => n + v * v, 0);
  const nearest = squared
    ? Math.max(
        0,
        Math.min(1, -first.reduce((n, v, i) => n + v * delta[i]!, 0) / squared),
      )
    : 0;
  let witness = first.map((v, i) => v + nearest * delta[i]!);
  const norm = Math.hypot(...witness);
  if (norm <= 1e-6) return false;
  witness = witness.map((v) => v / norm);
  return gazes.every((g) =>
    ups.every(
      (u) => cross(g, u).reduce((n, v, i) => n + v * witness[i]!, 0) > 1e-6,
    ),
  );
}

function primitiveCameraMoveIssue(clip: CameraMoveClip) {
  const preset = CAMERA_MOVE_PRESETS.find(p => p.id === clip.presetId && p.algorithmVersion === clip.algorithmVersion);
  if (!preset) return "cameraMove.unsupported";
  if (!clip.parameters) return "cameraMove.geometry";
  // Validate active required fields and any optional fields retained in the
  // persisted shape against the same contract the editor uses.
  const keys = new Set([...Object.keys(preset.parameters), ...Object.keys(clip.parameters)]);
  for (const name of keys) {
    const key = name as keyof CameraMoveClip["parameters"];
    const active = preset.parameters[key];
    const contract = active ?? CAMERA_MOVE_PRESETS.find(p => p.parameters[key])?.parameters[key];
    if (!contract) continue;
    const value = clip.parameters[key];
    if (value === undefined && !active?.required) continue;
    if (contract.type === "number") {
      if (typeof value !== "number" || !Number.isFinite(value) ||
          (contract.min !== undefined && value < contract.min) ||
          (contract.max !== undefined && value > contract.max) ||
          (contract.minMagnitude !== undefined && Math.abs(value) < contract.minMagnitude))
        return "cameraMove.geometry";
    } else if (contract.enum) {
      if (typeof value !== "string" || !contract.enum.includes(value)) return "cameraMove.geometry";
    } else if (contract.type === "vector3") {
      if (!value || typeof value !== "object" || ![value.x, value.y, value.z].every(Number.isFinite))
        return "cameraMove.geometry";
    }
  }
  const distanceContract = preset.parameters.distance ?? CAMERA_MOVE_PRESETS.find(p => p.parameters.distance)!.parameters.distance!;
  const distance = clip.parameters.distance;
  if (!Number.isFinite(distance) || distance < distanceContract.min! || distance > distanceContract.max!)
    return "cameraMove.geometry";
  const p = clip.startingPose;
  if (!p || ![p.position?.x, p.position?.y, p.position?.z, p.target?.x, p.target?.y, p.target?.z, p.fov].every(Number.isFinite) || p.fov <= 0 || p.fov >= 180)
    return "cameraMove.geometry";
  if (clip.presetId === "dolly-zoom" && !validDollyGeometry(clip)) return "cameraMove.geometry";
  if (clip.presetId === "roll" && Math.hypot(clip.parameters.baselineUp!.x, clip.parameters.baselineUp!.y, clip.parameters.baselineUp!.z) <= 1e-6)
    return "cameraMove.geometry";
  return null;
}

export const CAMERA_MOVE_SEAM_TOLERANCE = 1e-6;

export function cameraMoveResumeTime(camera: StageCameraRig, clip: CameraMoveClip, channel: ReturnType<typeof cameraMoveControlledChannels>[number]) {
  const keys = camera.channels?.[channel] ?? [];
  const explicit=keys.find(k=>k.manualBoundary && k.time>=clip.start+clip.duration)?.time ?? Infinity;
  return Math.min(explicit, keys.find((left, index) => {
    const right = keys[index + 1];
    return right && left.time >= clip.start + clip.duration && (channel==='up' ? !seamValueEqual(channel,left.value,right.value,0) : (typeof left.value==='number' && typeof right.value==='number' ? left.value!==right.value : (['x','y','z'] as const).some(axis=>(left.value as StageCamera['position'])[axis] !== (right.value as StageCamera['position'])[axis])));
  })?.time ?? Infinity);
}

function seamValueEqual(channel: string, a: unknown, b: unknown, tolerance=CAMERA_MOVE_SEAM_TOLERANCE): boolean {
  if (typeof a === 'number' && typeof b === 'number') return Math.abs(a-b) <= tolerance;
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
  const left = a as {x:number;y:number;z:number}, right = b as typeof left;
  const na = channel === 'up' ? Math.hypot(left.x,left.y,left.z) : 1;
  const nb = channel === 'up' ? Math.hypot(right.x,right.y,right.z) : 1;
  return Math.min(na,nb)>1e-6 && (['x','y','z'] as const).every(axis=>Math.abs(left[axis]/na-right[axis]/nb)<=tolerance);
}

function relativeAngularJoin(clip: CameraMoveClip, hasPrevious: boolean) {
  return isAngularMove(clip.presetId) && (hasPrevious || clip.start > 0);
}

export function cameraMoveSeams(camera: StageCameraRig) {
  const details: {clipId:string;time:number;channel:string;actual:unknown;expected:unknown;tolerance:number;alignedClip:CameraMoveClip | null}[] = [];
  if (camera.moveClips?.some(c=>primitiveCameraMoveIssue(c))) return details;
  const clips=[...(camera.moveClips ?? [])].sort((a,b)=>a.start-b.start);
  for (const [index,clip] of clips.entries()) {
    if (primitiveCameraMoveIssue(clip)) continue;
    const before = {...camera,moveClips:camera.moveClips?.filter(c=>c.start<clip.start)};
    const pose = sampleStageCameraRigPose(before,clip.start);
    const alignedClip = structuredClone(clip);
    const entries: Omit<(typeof details)[number],'alignedClip'>[] = [];
    for (const channel of cameraMoveControlledChannels(clip)) {
      const actual = channel==='up' ? clip.parameters.baselineUp : channel==='focalLength' ? clip.startingPose.fov : clip.startingPose[channel];
      let expected = channel==='up' ? sampleStageCameraRigUp(before,clip.start) : channel==='focalLength' ? pose.fov : pose[channel];
      if (channel==='target' && relativeAngularJoin(clip,index>0)) expected = Object.fromEntries((['x','y','z'] as const).map(axis=>[axis,clip.startingPose.position[axis]+pose.target[axis]-pose.position[axis]])) as unknown as StageCamera['target'];
      if (!seamValueEqual(channel,actual,expected)) entries.push({clipId:clip.id,time:clip.start,channel,actual,expected,tolerance:CAMERA_MOVE_SEAM_TOLERANCE});
      if (channel==='up') alignedClip.parameters.baselineUp = expected as StageCamera['target'];
      else if(channel==='focalLength') alignedClip.startingPose.fov = expected as number;
      else alignedClip.startingPose[channel] = expected as StageCamera['target'];
    }
    if (clip.presetId==='dolly-zoom') alignedClip.parameters.anchor = structuredClone(alignedClip.startingPose.target);
    details.push(...entries.map(entry=>({...entry,alignedClip})));
    for (const channel of cameraMoveControlledChannels(clip)) {
      const resume=cameraMoveResumeTime(camera,clip,channel);
      if (!Number.isFinite(resume) || camera.channels?.[channel]?.some(k=>k.time===resume && k.manualBoundary) || camera.moveClips?.some(c=>c.start>clip.start && c.start<=resume && cameraMoveControlledChannels(c).includes(channel))) continue;
      const held={...camera,channels:{...camera.channels!,[channel]:[]}};
      const expected=channel==='up' ? sampleStageCameraRigUp(held,resume) : channel==='focalLength' ? sampleStageCameraRigPose(held,resume).fov : sampleStageCameraRigPose(held,resume)[channel];
      const actual=camera.channels?.[channel]?.find(k=>k.time===resume)?.value;
      if (!seamValueEqual(channel,actual,expected)) details.push({clipId:clip.id,time:resume,channel,actual,expected,tolerance:CAMERA_MOVE_SEAM_TOLERANCE,alignedClip:null});
    }

  }
  return details;
}

export function cameraMoveIssue(
  camera: StageCameraRig,
  duration: number,
  fps: number,
) {
  const clips = [...(camera.moveClips ?? [])].sort((a, b) => a.start - b.start);
  const ids = new Set<string>();
  let previous: CameraMoveClip | undefined;
  if (clips.length && !finiteVectorInterpolation(camera))
    return "cameraMove.geometry";
  for (const clip of clips) {
    if (
      !clip ||
      !CAMERA_MOVE_PRESETS.some((p) => p.id === clip.presetId && p.algorithmVersion === clip.algorithmVersion)
    )
      return "cameraMove.unsupported";
    const issue = primitiveCameraMoveIssue(clip);
    if (issue) return issue;
  }

  for (const clip of clips) {
    if (
      !clip ||
      !clip.id?.trim() ||
      ids.has(clip.id) ||
      !CAMERA_MOVE_PRESETS.some((preset) => preset.id === clip.presetId && preset.algorithmVersion === clip.algorithmVersion)
    )
      return "cameraMove.unsupported";
    ids.add(clip.id);
    if (
      ![clip.start, clip.duration].every(Number.isFinite) ||
      clip.start < 0 ||
      clip.duration + 1e-8 < 1 / fps ||
      clip.start + clip.duration > duration + 1e-8
    )
      return "cameraMove.timing";
    if (previous && previous.start + previous.duration > clip.start + 1e-8)
      return "cameraMove.overlap";
    const p = clip.startingPose;
    const separation = Math.hypot(
      p.target.x - p.position.x,
      p.target.y - p.position.y,
      p.target.z - p.position.z,
    );
    if (
      !Number.isFinite(separation) ||
      separation <= 1e-6 ||
      (clip.presetId === "roll"
        ? !safeRollGeometry(camera, clip)
        : isAngularMove(clip.presetId)
          ? !safeAngularGeometry(camera, clip)
          : !validMoveGeometry(clip)) ||
      (isOrbitMove(clip.presetId) &&
        !safeSpiralOrientation(camera, clip)) ||
      (clip.presetId === "dolly-zoom" && !safeDollyOrientation(camera, clip)) ||
      ((isTranslationMove(clip.presetId) || clip.presetId === "push-in" || clip.presetId === "pull-out") && !safeLinearOrientation(camera, clip))
    )
      return "cameraMove.geometry";
    if (
      !clip.easing ||
      !["linear", "bezier"].includes(clip.easing.kind) ||
      (clip.easing.kind === "bezier" &&
        (clip.easing.controlPoints?.length !== 4 ||
          !clip.easing.controlPoints.every(
            (v) => Number.isFinite(v) && v >= 0 && v <= 1,
          )))
    )
      return "cameraMove.geometry";
    if (cameraMoveControlledChannels(clip).some(ch=>camera.channels?.[ch]?.some(k=>(k.manualBoundary || k.holdIncoming) && k.time>clip.start && k.time<clip.start+clip.duration))) return "cameraMove.animation";
    if (cameraMoveImpact(camera, clip, duration).channels.length)
      return "cameraMove.animation";
    for (const channel of cameraMoveControlledChannels(clip)) {
      const resume = cameraMoveResumeTime(camera,clip,channel);
      if (Number.isFinite(resume) && !camera.channels?.[channel]?.some(k=>k.time===resume && k.manualBoundary) && !clips.some(c=>c.start>clip.start && c.start<=resume && cameraMoveControlledChannels(c).includes(channel))) {
        const heldCamera = {...camera,channels:{...camera.channels!,[channel]:[]}};
        const held = channel==='up' ? sampleStageCameraRigUp(heldCamera,resume) : channel==='focalLength' ? sampleStageCameraRigPose(heldCamera,resume).fov : sampleStageCameraRigPose(heldCamera,resume)[channel];
        const key = camera.channels?.[channel]?.find(k=>k.time===resume);
        if (!seamValueEqual(channel,held,key?.value)) return 'cameraMove.seam';
      }
    }
    if (clip.presetId === "roll") {
      const expectedUp = sampleStageCameraRigUp(
        { ...camera, moveClips: clips.filter((c) => c.start < clip.start) },
        clip.start,
      );
      if (
        !Number.isFinite(Math.hypot(...Object.values(expectedUp))) ||
        Math.hypot(...Object.values(expectedUp)) <= 1e-6 ||
        (["x", "y", "z"] as const).some(
          (a) =>
            Math.abs(
              clip.parameters.baselineUp![a] /
                Math.hypot(...Object.values(clip.parameters.baselineUp!)) -
                expectedUp[a] / Math.hypot(...Object.values(expectedUp)),
            ) > 1e-6,
        )
      )
        return "cameraMove.seam";
    }
    const expected = sampleStageCameraRigPose(
      { ...camera, moveClips: clips.filter((c) => c.start < clip.start) },
      clip.start,
    );
    if (
      cameraMoveControlledChannels(clip).includes("focalLength") &&
      Math.abs(p.fov - expected.fov) > 1e-6
    )
      return "cameraMove.seam";
    // At time zero there is no earlier frame; positive starts must join the
    // actual manual target, including unowned position interpolation.
    const relative =
      relativeAngularJoin(clip,!!previous);
    if (
      cameraMoveControlledChannels(clip)
        .filter(
          (name): name is "position" | "target" =>
            name === "position" || name === "target",
        )
        .some((name) =>
          ["x", "y", "z"].some(
            (axis) =>
              Math.abs(
                p[name][axis as "x"] -
                  (relative && name === "target"
                    ? p.position[axis as "x"]
                    : 0) -
                  (expected[name][axis as "x"] -
                    (relative && name === "target"
                      ? expected.position[axis as "x"]
                      : 0)),
              ) > 1e-6,
          ),
        )
    )
      return "cameraMove.seam";
    previous = clip;
  }
  return null;
}

/** Explicit first-composition edit, shared by temporary previews and the UI save
 * adapter. Admission still checks animated channels and subsequent joins. */
export function stageWithCameraMove(
  stage: import("./stageDocument.ts").LocalStageDocument,
  cameraId: string,
  clip: CameraMoveClip,
  applyStartingComposition = false,
): import("./stageDocument.ts").LocalStageDocument {
  const next = structuredClone(stage);
  const camera = next.cameras.find((camera) => camera.id === cameraId)!;
  if (
    applyStartingComposition &&
    !(camera.moveClips ?? []).some(
      (other) => other.id !== clip.id && other.start <= clip.start,
    )
  ) {
    for (const [channel, field] of [
      ["position", "position"],
      ["target", "target"],
      ["focalLength", "fov"],
    ] as const) {
      const keys = camera.channels?.[channel] ?? [];
      const baseline = keys[0]?.value ?? camera.pose[field];
      const old = camera.moveClips?.find((old) => old.id === clip.id);
      if (
        old &&
        JSON.stringify(old.startingPose[field]) ===
          JSON.stringify(clip.startingPose[field])
      )
        continue;
      const same = (a: unknown, b: unknown) => {
        if (typeof a === "number" && typeof b === "number")
          return Math.abs(a - b) <= 1e-6;
        const left = a as { x: number; y: number; z: number };
        const right = b as typeof left;
        return (["x", "y", "z"] as const).every(
          (axis) => Math.abs(left[axis] - right[axis]) <= 1e-6,
        );
      };
      if (keys.some((key) => !same(key.value, baseline))) continue;
      const value = structuredClone(clip.startingPose[field]);
      // Channels have distinct value types, paired explicitly above.
      (camera.pose as unknown as Record<string, unknown>)[field] = value;
      for (const key of keys)
        (key as { value: unknown }).value = structuredClone(value);
      for (const key of camera.keyframes)
        (key.value as unknown as Record<string, unknown>)[field] =
          structuredClone(value);
    }
  }
  camera.moveClips = [
    ...(camera.moveClips ?? []).filter((old) => old.id !== clip.id),
    structuredClone(clip),
  ];
  return next;
}

export type CameraMoveEdge = "move" | "left" | "right";

/** Snap only the edited endpoint; fixed endpoint, normalized path and identity stay intact.
 * Matches director.cameraMove.retime. Shared admission rejects invalid intervals. */
export function retimeCameraMove(
  clip: CameraMoveClip,
  edge: CameraMoveEdge,
  time: number,
  fps: number,
  snap = true,
): CameraMoveClip {
  const normalize = (value: number) => Math.floor(value * 1e9 + 0.5) / 1e9;
  const value = normalize(snap ? Math.floor(time * fps + 0.5) / fps : time);
  return {
    ...clip,
    start: edge === "right" ? clip.start : value,
    duration: normalize(
      edge === "move"
        ? clip.duration
        : edge === "right"
          ? value - clip.start
          : clip.start + clip.duration - value,
    ),
  };
}

/** Positive dynamic angle matches THREE.rotateZ: around camera backward, then static rig roll. */
export function sampleCameraMoveUp(
  clip: CameraMoveClip,
  progress: number,
  pose: StageCamera,
) {
  const captured = clip.parameters.baselineUp!;
  const norm = Math.hypot(captured.x, captured.y, captured.z);
  const up = {
    x: captured.x / norm,
    y: captured.y / norm,
    z: captured.z / norm,
  };
  const d = {
    x: pose.position.x - pose.target.x,
    y: pose.position.y - pose.target.y,
    z: pose.position.z - pose.target.z,
  };
  const length = Math.hypot(d.x, d.y, d.z),
    a = { x: d.x / length, y: d.y / length, z: d.z / length };
  const t =
      ((clip.parameters.angle! * Math.PI) / 180) *
      Math.max(0, Math.min(1, progress)),
    c = Math.cos(t),
    s = Math.sin(t);
  const dot = a.x * up.x + a.y * up.y + a.z * up.z;
  return {
    x: up.x * c + (a.y * up.z - a.z * up.y) * s + a.x * dot * (1 - c),
    y: up.y * c + (a.z * up.x - a.x * up.z) * s + a.y * dot * (1 - c),
    z: up.z * c + (a.x * up.y - a.y * up.x) * s + a.z * dot * (1 - c),
  };
}

/** Conservative hull proof over all independent manual vector interpolation.
 * Cross(view, capturedUp) is linear in view; a separated component proves both
 * nonzero view and non-collinearity throughout every interval, including holds. */
function safeRollGeometry(camera: StageCameraRig, clip: CameraMoveClip) {
  const up = clip.parameters.baselineUp;
  if (
    !up ||
    ![up.x, up.y, up.z, clip.parameters.angle].every(Number.isFinite) ||
    !Number.isFinite(Math.hypot(up.x, up.y, up.z)) ||
    Math.hypot(up.x, up.y, up.z) <= 1e-6
  )
    return false;
  const values = (channel: "position" | "target") => [
    camera.pose[channel],
    ...(camera.channels?.[channel] ?? []).map((k) => k.value),
  ];
  const positions = values("position"),
    targets = values("target");
  for (const other of camera.moveClips ?? []) {
    if (other.presetId === "roll") continue;
    // Conservative bounds for curved recipes; reject unproven combinations.
    if (isOrbitMove(other.presetId) || isAngularMove(other.presetId)) {
      if (
        isOrbitMove(other.presetId) &&
        (!other.parameters.center || other.parameters.sweep === undefined)
      )
        return false;
      const oriented = {
        ...camera,
        channels: {
          ...camera.channels,
          up: [{ id: "proof", time: 0, value: up }],
        },
      } as StageCameraRig;
      if (
        !(isAngularMove(other.presetId)
          ? safeAngularGeometry(oriented, other)
          : safeSpiralOrientation(oriented, other))
      )
        return false;
      continue;
    }
    const end = sampleCameraMove(other, 1);
    positions.push(other.startingPose.position, end.position);
    targets.push(other.startingPose.target, end.target);
  }
  const range = (
    values: typeof positions,
    project: (v: StageCamera["position"]) => number,
  ) =>
    values.reduce(
      (bounds, v) => {
        const value = project(v);
        return [Math.min(bounds[0]!, value), Math.max(bounds[1]!, value)];
      },
      [Infinity, -Infinity],
    );
  const axes = ["x", "y", "z"] as const;
  const pBounds = axes.map((a) => range(positions, (v) => v[a])),
    tBounds = axes.map((a) => range(targets, (v) => v[a]));
  if (
    [...pBounds, ...tBounds].some(([min, max]) => !Number.isFinite(max! - min!))
  )
    return false;
  const viewBounds = axes.map((_, i) =>
    Math.max(
      Math.abs(tBounds[i]![0]! - pBounds[i]![1]!),
      Math.abs(tBounds[i]![1]! - pBounds[i]![0]!),
    ),
  );
  if (!Number.isFinite(Math.hypot(...viewBounds))) return false;
  const projections = [
    (v: StageCamera["position"]) => v.y * up.z - v.z * up.y,
    (v: StageCamera["position"]) => v.z * up.x - v.x * up.z,
    (v: StageCamera["position"]) => v.x * up.y - v.y * up.x,
  ];
  // Extrema of cross(target-position, up) factor into independent extrema.
  // This is linear in key count; no Cartesian product of channel keys is needed.
  return projections.some((project) => {
    const p = range(positions, project),
      t = range(targets, project);
    const min = t[0]! - p[1]!,
      max = t[1]! - p[0]!;
    return (
      Number.isFinite(min) &&
      Number.isFinite(max) &&
      (min > 1e-6 || max < -1e-6)
    );
  });
}

/** The path is a ray toward the fixed optical-axis anchor. Positive remaining
 * depth and FOV are monotone, so endpoint bounds prove the whole eased interval.
 * A strict 1–179° lens interval avoids singular projection/vanishing precision. */
function validDollyGeometry(clip: CameraMoveClip) {
  const p=clip.startingPose,a=clip.parameters.anchor;
  if(!a || ![a.x,a.y,a.z].every(Number.isFinite) || p.fov<1 || p.fov>179) return false;
  if((["x","y","z"] as const).some(k=>Math.abs(a[k]-p.target[k])>1e-6)) return false;
  const depth=Math.hypot(a.x-p.position.x,a.y-p.position.y,a.z-p.position.z), remaining=depth-clip.parameters.distance;
  const scale=Math.max(1,...(["x","y","z"] as const).flatMap(k=>[Math.abs(a[k]),Math.abs(p.position[k])]));
  if(!Number.isFinite(depth) || !Number.isFinite(remaining) || Math.min(depth,remaining)<=1e-6+64*Number.EPSILON*scale || Math.abs(clip.parameters.distance)<=64*Number.EPSILON*(scale+Math.abs(clip.parameters.distance))) return false;
  const end=sampleCameraMove(clip,1);
  return [end.position.x,end.position.y,end.position.z,end.fov].every(Number.isFinite) && end.fov>=1 && end.fov<=179;
}
function safeDollyOrientation(camera:StageCameraRig,clip:CameraMoveClip) {
  const p=clip.startingPose,f={x:p.target.x-p.position.x,y:p.target.y-p.position.y,z:p.target.z-p.position.z};
  const length=Math.hypot(f.x,f.y,f.z); f.x/=length;f.y/=length;f.z/=length;
  const up=camera.channels?.up?.length?camera.channels.up.map(k=>k.value):[{x:0,y:1,z:0}];
  const maxNorm=Math.max(...up.map(u=>Math.hypot(u.x,u.y,u.z)));
  if(!Number.isFinite(maxNorm) || maxNorm<=1e-6) return false;
  // One common scale preserves the full convex interpolation hull while
  // bounding the relative angle, rather than accepting huge near-parallel up.
  const cross=up.map(raw=>{const u={x:raw.x/maxNorm,y:raw.y/maxNorm,z:raw.z/maxNorm};return {x:f.y*u.z-f.z*u.y,y:f.z*u.x-f.x*u.z,z:f.x*u.y-f.y*u.x};});
  return up.every(u=>Number.isFinite(Math.hypot(u.x,u.y,u.z))) && (["x","y","z"] as const).some(k=>cross.every(c=>Number.isFinite(c[k]) && c[k]>1e-6) || cross.every(c=>Number.isFinite(c[k]) && c[k]<-1e-6));
}

/** Shared interpolator computes right-left before blending. Guard that derived
 * subtraction for every independently sampled vector before geometric proofs. */
function finiteVectorInterpolation(camera:StageCameraRig) {
  return (["position","target","up"] as const).every(channel=>{
    const keys=camera.channels?.[channel] ?? (channel === "up" ? [] : camera.keyframes.map(k=>({...k,value:k.value[channel]})));
    return keys.every((key,index)=>index===0 || (["x","y","z"] as const).every(axis=>Number.isFinite(key.value[axis]-keys[index-1]!.value[axis])));
  });
}
export interface CameraMoveReview {
  version: number;
  basis: string;
}
export interface CameraMoveImpact {
  cameraId: string;
  cameraName: string;
  channels: string[];
  channelRanges: Record<string, { start: number; end: number }>;
  affectedRange: { start: number; end: number };
  reasons: string[];
}
export interface CameraMovePreflight {
  version: number;
  canApply: boolean;
  reason: string | null;
  impact: CameraMoveImpact;
  replacement: {
    canApply: boolean;
    reason: string | null;
    review: CameraMoveReview;
  };
}
export type CameraMoveRequest = {
  convert?: boolean;
  history?: {direction: "undo" | "redo"; commandId: string};
  cameraId: string;
  clip: CameraMoveClip;
  applyStartingComposition: boolean;
  replacementReview?: CameraMoveReview;
  stage: import("./stageDocument.ts").LocalStageDocument;
};

export function cameraMoveImpact(
  camera: StageCameraRig,
  clip: CameraMoveClip,
  duration: number,
): CameraMoveImpact {
  let start = clip.start;
  const channels: string[] = [];
  const channelRanges: CameraMoveImpact["channelRanges"] = {};
  for (const channel of cameraMoveControlledChannels(clip)) {
    const keys: {
      time: number;
      manualBoundary?: boolean;
      holdIncoming?: boolean;
      value: number | { x: number; y: number; z: number };
    }[] = camera.channels?.[channel] ?? [];
    const upAnchor=channel === "up" ? sampleStageCameraRigUp({...camera,moveClips:[]},clip.start) : undefined;
    const differs = (a: (typeof keys)[number]["value"], b: typeof a) =>
      typeof a === "number" && typeof b === "number"
        ? a !== b
        : typeof a !== "number" &&
          typeof b !== "number" &&
          (["x", "y", "z"] as const).some(
            (axis) => a[axis] !== b[axis],
          );
    const equalUp = (a: (typeof keys)[number]["value"], b: typeof a) => {
      if (typeof a === "number" || typeof b === "number") return false;
      const na = Math.hypot(a.x, a.y, a.z),
        nb = Math.hypot(b.x, b.y, b.z);
      return (
        Number.isFinite(na) &&
        Number.isFinite(nb) &&
        Math.min(na, nb) > 1e-6 &&
        (["x", "y", "z"] as const).every(
          (axis) => Math.abs(a[axis] / na - b[axis] / nb) <= 1e-6,
        )
      );
    };
    const resume = cameraMoveResumeTime(camera,clip,channel);
    let mismatch = false;
    if (Number.isFinite(resume) && !camera.channels?.[channel]?.some(k=>k.time===resume && k.manualBoundary) && !primitiveCameraMoveIssue(clip) && !camera.moveClips?.some(c=>c.id!==clip.id && c.start>clip.start && c.start<=resume && cameraMoveControlledChannels(c).includes(channel))) {
      const held={...camera,moveClips:[...(camera.moveClips ?? []).filter(c=>c.id!==clip.id),clip],channels:{...camera.channels!,[channel]:[]}};
      const expected=channel==='up' ? sampleStageCameraRigUp(held,resume) : channel==='focalLength' ? sampleStageCameraRigPose(held,resume).fov : sampleStageCameraRigPose(held,resume)[channel];
      mismatch=!seamValueEqual(channel,expected,keys.find(k=>k.time===resume)?.value);
    }
    const affected = keys
      .slice(1)
      .flatMap((right, i) =>
        !right.holdIncoming && right.time > clip.start &&
        keys[i]!.time < duration &&
        (keys[i]!.time < clip.start + clip.duration || mismatch && keys[i]!.time >= resume) &&
        (channel === "up"
          ? (!equalUp(keys[i]!.value, upAnchor!) || !equalUp(right.value, upAnchor!))
          : differs(keys[i]!.value, right.value))
          ? [keys[i]!]
          : [],
      );
    if (affected.length) {
      channels.push(channel);
      let boundary = Math.max(
        0,
        Math.min(clip.start, ...affected.map((k) => k.time)),
      );
      const manual = { ...camera, moveClips: [] },
        pose = sampleStageCameraRigPose(manual, clip.start);
      const desired =
        channel === "up"
          ? clip.parameters.baselineUp
          : channel === "focalLength"
            ? clip.startingPose.fov
            : clip.startingPose[channel];
      const sampled =
        channel === "up"
          ? sampleStageCameraRigUp(manual, clip.start)
          : channel === "focalLength"
            ? pose.fov
            : pose[channel];
      if (
        boundary === clip.start &&
        JSON.stringify(desired) !== JSON.stringify(sampled)
      ) {
        const earlier = keys.filter((k) => k.time < clip.start).at(-1);
        boundary = earlier ? Math.min(boundary, earlier.time) : 0;
      }
      channelRanges[channel] = { start: boundary, end: duration };
      start = Math.min(start, boundary);
    }
  }
  return {
    cameraId: camera.id,
    cameraName: camera.name,
    channels,
    channelRanges,
    affectedRange: { start: Math.max(0, start), end: duration },
    reasons: channels.length
      ? ["boundary_anchor", "endpoint_hold", "interpolation"]
      : [],
  };
}

/** Temporary preview only. Approval and durable replacement use the server query/command. */
export function stageWithReplacement(
  stage: import("./stageDocument.ts").LocalStageDocument,
  cameraId: string,
  clip: CameraMoveClip,
  composition = false,
) {
  const next = structuredClone(stage);
  const camera = next.cameras.find((c) => c.id === cameraId)!;
  const manual = { ...camera, moveClips: [] };
  const impact = cameraMoveImpact(camera, clip, stage.duration);
  for (const channel of impact.channels as (
    | "position"
    | "target"
    | "up"
    | "focalLength"
  )[]) {
    const boundary = composition ? 0 : impact.channelRanges[channel]!.start;
    const boundaryPose = sampleStageCameraRigPose(manual, boundary);
    const boundaryUp = sampleStageCameraRigUp(manual, boundary);
    const keys: { id: string; time: number; value: unknown }[] = (
      camera.channels?.[channel] ?? []
    ).filter((k) => k.time <= boundary);
    if (!keys.length || keys[keys.length - 1]!.time < boundary)
      keys.push({
        id: `replacement-boundary-${clip.id}-${channel}`,
        time: boundary,
        value:
          channel === "up"
            ? boundaryUp
            : channel === "focalLength"
              ? boundaryPose.fov
              : boundaryPose[channel],
      });
    const value =
      channel === "up"
        ? clip.parameters.baselineUp!
        : channel === "focalLength"
          ? clip.startingPose.fov
          : clip.startingPose[channel];
    if (keys[keys.length - 1]!.time === clip.start)
      keys[keys.length - 1]!.value = structuredClone(value);
    else
      keys.push({
        id: `replacement-${clip.id}-${channel}`,
        time: clip.start,
        value: structuredClone(value),
      });
    (camera.channels as unknown as Record<string, unknown>)[channel] = keys;
  }
  if (impact.channels.length) camera.keyframes = [];
  return next;
}

/** Measure only the movement interval covered by the current Storyboard output.
 * Repeated cameras contribute each selected interval once. Earlier blocks own
 * overlaps in legacy drafts, matching stageStoryboardBlockAt; no endpoint hold
 * beyond the Storyboard output is counted. */
export function cameraMoveStoryboardVisibility(
  clip: Pick<CameraMoveClip, "start" | "duration">,
  cameraId: string,
  shots: readonly { cameraId: string; start: number; duration: number }[],
): { visibility: "all" | "partial" | "never"; visibleDuration: number } {
  const end = clip.start + clip.duration;
  const ranges = shots.map((shot) => ({
    cameraId: shot.cameraId,
    start: normalizeStoryboardTime(shot.start),
    end: storyboardBlockEnd(shot),
  }));
  const bounds = [...new Set([clip.start, end, ...ranges.flatMap((range) =>
    [range.start, range.end].filter((time) => time > clip.start && time < end))])].sort((a, b) => a - b);
  let visibleDuration = 0;
  for (let index = 1; index < bounds.length; index++) {
    const left = bounds[index - 1]!, right = bounds[index]!;
    if (ranges.find((range) => range.start <= left && range.end > left)?.cameraId === cameraId)
      visibleDuration += right - left;
  }
  return { visibility: visibleDuration <= 1e-8 ? "never" :
    Math.abs(visibleDuration - clip.duration) <= 1e-8 ? "all" : "partial", visibleDuration };
}
