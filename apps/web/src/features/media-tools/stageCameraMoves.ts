import {
  CAMERA_MOVE_PRESETS, cameraMoveControlledChannels, isAngularMove, angularBasis,
  isTranslationMove, isOrbitMove, sampleCameraMove, CAMERA_MOVE_SEAM_TOLERANCE,
  cameraMoveResumeTime, seamValueEqual,
} from "./stageCameraMoveSampling.ts";
import type { CameraMoveClip } from "./stageCameraMoveSampling.ts";
export {
  CAMERA_MOVE_PRESETS, cameraMoveControlledChannels, isAngularMove, isTranslationMove,
  isOrbitMove, sampleCameraMove, CAMERA_MOVE_SEAM_TOLERANCE, cameraMoveResumeTime,
  sampleCameraMoveRoll,
} from "./stageCameraMoveSampling.ts";
export type { CameraMoveClip, CameraMoveParameterContract } from "./stageCameraMoveSampling.ts";
import type { CameraMovePresetId } from "../../contracts/cameraMovePresetIds.ts";
import { normalizeStoryboardTime, storyboardBlockEnd } from "./stageStoryboardRules.ts";
import { sampleStageCameraRigPose, spatialImpactStart } from "./stageCameraSampling.ts";
import type {
  StageCamera,
  StageCameraRig,
} from "./stageConsoleDocument.ts";

/** Resolve catalog defaults against the captured composition, without changing IDs. */
export function cameraMoveDefaultParameters(
  presetId: CameraMovePresetId,
  startingPose: StageCamera,
): CameraMoveClip["parameters"] {
  const preset = CAMERA_MOVE_PRESETS.find(p => p.id === presetId)!;
  const parameters: Record<string, unknown> = {};
  for (const [key, contract] of Object.entries(preset.parameters)) {
    parameters[key] = contract.default === "starting-target"
      ? structuredClone(startingPose.target)
      : contract.default;
  }
  // The persisted recipe shape retains distance even for paths that do not use it.
  parameters.distance ??= CAMERA_MOVE_PRESETS.find(p => p.parameters.distance)!.parameters.distance!.default;
  return parameters as CameraMoveClip["parameters"];
}
export type StageCameraChannel = "position" | "target" | "roll" | "focalLength";
export const stageChannelValue = (
  pose: StageCamera,
  channel: StageCameraChannel,
): number | StageCamera["position"] =>
  channel === "focalLength"
    ? pose.fov
    : channel === "roll"
      ? (pose.roll ?? 0)
      : pose[channel];
export const stageChannelField = (channel: StageCameraChannel) =>
  channel === "focalLength" ? "fov" : channel;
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
  const dot = (v: typeof a) => v.y;
  const maxDot = rotationDotMaximum(
    dot(a) / length,
    dot(b) / length,
    dot(c) / length,
    angle,
  );
  if (maxDot >= 1 - 1e-12) return false;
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
          point.y,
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
          point.y,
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
 * vectors for every angle, progress value, and held endpoint, without sampling. */
function safeOrbitOrientation(clip: CameraMoveClip) {
  const p = clip.startingPose;
  const horizontal = Math.hypot(
    p.target.x - p.position.x,
    p.target.z - p.position.z,
  );
  const vertical = Math.abs(p.target.y - p.position.y);
  const gazeLength = Math.hypot(horizontal, vertical);
  return Number.isFinite(gazeLength) && gazeLength > 1e-6 && horizontal > 1e-6;
}

function safeLinearOrientation(clip: CameraMoveClip) {
  const axes = ["x", "y", "z"] as const;
  const poses = [clip.startingPose, sampleCameraMove(clip, 1)];
  let gazes = poses.map((p) => axes.map((a) => p.target[a] - p.position[a]));
  let ups = [[0, 1, 0]];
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
  return null;
}

function relativeAngularJoin(clip: CameraMoveClip, hasPrevious: boolean) {
  return isAngularMove(clip.presetId) && (hasPrevious || clip.start > 0);
}

export function cameraMoveSeams(camera: StageCameraRig) {
  const details: {clipId:string;time:number;channel:string;actual:unknown;expected:unknown;tolerance:number;alignedClip:CameraMoveClip | null}[] = [];
  if (camera.moveClips?.some(c=>primitiveCameraMoveIssue(c))) return details;
  const clips=[...(camera.moveClips ?? [])].sort((a,b)=>a.start-b.start);
  for (const [index,clip] of clips.entries()) {
    const before = {...camera,moveClips:camera.moveClips?.filter(c=>c.start<clip.start)};
    const pose = sampleStageCameraRigPose(before,clip.start);
    const alignedClip = structuredClone(clip);
    const entries: Omit<(typeof details)[number],'alignedClip'>[] = [];
    for (const channel of cameraMoveControlledChannels(clip)) {
      const actual = stageChannelValue(clip.startingPose, channel);
      let expected = stageChannelValue(pose, channel);
      if (channel==='target' && relativeAngularJoin(clip,index>0)) expected = Object.fromEntries((['x','y','z'] as const).map(axis=>[axis,clip.startingPose.position[axis]+pose.target[axis]-pose.position[axis]])) as unknown as StageCamera['target'];
      if (!seamValueEqual(actual,expected)) entries.push({clipId:clip.id,time:clip.start,channel,actual,expected,tolerance:CAMERA_MOVE_SEAM_TOLERANCE});
      (alignedClip.startingPose as unknown as Record<string, unknown>)[stageChannelField(channel)] = expected;
    }
    if (clip.presetId==='dolly-zoom') alignedClip.parameters.anchor = structuredClone(alignedClip.startingPose.target);
    details.push(...entries.map(entry=>({...entry,alignedClip})));
    for (const channel of cameraMoveControlledChannels(clip)) {
      const resume=cameraMoveResumeTime(camera,clip,channel);
      if (!Number.isFinite(resume) || camera.channels?.[channel]?.some(k=>k.time===resume && k.manualBoundary) || camera.moveClips?.some(c=>c.start>clip.start && c.start<=resume && cameraMoveControlledChannels(c).includes(channel))) continue;
      const held={...camera,channels:{...camera.channels!,[channel]:[]}};
      const expected=stageChannelValue(sampleStageCameraRigPose(held,resume),channel);
      const actual=camera.channels?.[channel]?.find(k=>k.time===resume)?.value;
      if (!seamValueEqual(actual,expected)) details.push({clipId:clip.id,time:resume,channel,actual,expected,tolerance:CAMERA_MOVE_SEAM_TOLERANCE,alignedClip:null});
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
        ? !safeRollGeometry(clip)
        : isAngularMove(clip.presetId)
          ? !safeAngularGeometry(camera, clip)
          : !validMoveGeometry(clip)) ||
      (isOrbitMove(clip.presetId) &&
        !safeOrbitOrientation(clip)) ||
      (clip.presetId === "dolly-zoom" && !safeDollyOrientation(clip)) ||
      ((isTranslationMove(clip.presetId) || clip.presetId === "push-in" || clip.presetId === "pull-out") && !safeLinearOrientation(clip))
    )
      return "cameraMove.geometry";
    if (cameraMoveControlledChannels(clip).some(ch=>camera.channels?.[ch]?.some(k=>(k.manualBoundary || k.holdIncoming) && k.time>clip.start && k.time<clip.start+clip.duration))) return "cameraMove.animation";
    if (cameraMoveImpact(camera, clip, duration).channels.length)
      return "cameraMove.animation";
    for (const channel of cameraMoveControlledChannels(clip)) {
      const resume = cameraMoveResumeTime(camera,clip,channel);
      if (Number.isFinite(resume) && !camera.channels?.[channel]?.some(k=>k.time===resume && k.manualBoundary) && !clips.some(c=>c.start>clip.start && c.start<=resume && cameraMoveControlledChannels(c).includes(channel))) {
        const heldCamera = {...camera,channels:{...camera.channels!,[channel]:[]}};
        const held = stageChannelValue(sampleStageCameraRigPose(heldCamera,resume),channel);
        const key = camera.channels?.[channel]?.find(k=>k.time===resume);
        if (!seamValueEqual(held,key?.value)) return 'cameraMove.seam';
      }
    }
    if (
      clip.presetId === "roll" &&
      !seamValueEqual(
        clip.startingPose.roll ?? 0,
        sampleStageCameraRigPose(
          { ...camera, moveClips: clips.filter((c) => c.start < clip.start) },
          clip.start,
        ).roll ?? 0,
      )
    )
      return "cameraMove.seam";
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
  stage: import("./stageConsoleDocument.ts").LocalStageDocument,
  cameraId: string,
  clip: CameraMoveClip,
  applyStartingComposition = false,
): import("./stageConsoleDocument.ts").LocalStageDocument {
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

/** Wizard speed: 3× = 1 m/s, or 30 degrees/s for a stationary camera. */
export const CAMERA_MOVE_CLEARANCE = 0.1;
export function cameraMovePathLength(clip: CameraMoveClip): number {
  if (isAngularMove(clip.presetId) || clip.presetId === "roll") return Math.abs(clip.parameters.angle ?? 0);
  if (isOrbitMove(clip.presetId)) {
    const center = clip.parameters.center ?? clip.startingPose.target;
    return Math.hypot(clip.startingPose.position.x - center.x, clip.startingPose.position.z - center.z) * (clip.parameters.sweep ?? 0) * Math.PI / 180;
  }
  return Math.abs(clip.parameters.distance);
}
export function cameraMoveAmplitude(clip: CameraMoveClip): number {
  return cameraMovePathLength(clip) / clip.duration *
    (isAngularMove(clip.presetId) || clip.presetId === "roll" ? 0.1 : 3);
}
export function cameraMoveMinimumDuration(clip: CameraMoveClip, fps: number): number {
  const amplitude=cameraMoveAmplitude(clip);
  if(amplitude<=0)return 1/fps;
  if(clip.presetId === "roll")return 1/fps;
  if(clip.presetId === "half-arc")return Math.max(1/fps,cameraMovePathLength(clip));
  if(isAngularMove(clip.presetId))return Math.max(1/fps,.1/(amplitude*10));
  if(isOrbitMove(clip.presetId)){
    const center=clip.parameters.center ?? clip.startingPose.target;
    return Math.max(1/fps,Math.hypot(clip.startingPose.position.x-center.x,clip.startingPose.position.z-center.z)*Math.PI/180*.1/(amplitude/3));
  }
  return Math.max(1/fps,.001/(amplitude/3));
}
export function cameraMoveMaximumDuration(clip: CameraMoveClip, amplitude = cameraMoveAmplitude(clip)): number {
  const speed = amplitude / 3;
  if(speed<=0)return Infinity;
  const p = clip.startingPose;
  if (clip.presetId === "push-in" || (clip.presetId === "dolly-zoom" && clip.parameters.distance > 0)) {
    const distance = Math.hypot(p.position.x-p.target.x,p.position.y-p.target.y,p.position.z-p.target.z);
    const lensClearance = clip.presetId === "dolly-zoom" ? distance * Math.tan(p.fov*Math.PI/360) / Math.tan(179*Math.PI/360) + 1e-6 : 0;
    return Math.max(0, distance-Math.max(CAMERA_MOVE_CLEARANCE,lensClearance)) / speed;
  }
  if (isOrbitMove(clip.presetId)) {
    const center = clip.parameters.center ?? p.target;
    const radius = Math.hypot(p.position.x-center.x,p.position.z-center.z);
    return radius * 2 * Math.PI / speed;
  }
  if (isAngularMove(clip.presetId) || clip.presetId === "roll") return (clip.presetId === "tilt" ? 89 : 180) / (amplitude*10);
  return 10000 / speed;
}
export function cameraMoveWithAmplitude(clip: CameraMoveClip, amplitude: number): CameraMoveClip {
  const multiplier = amplitude;
  const parameters = {...clip.parameters};
  if (clip.presetId === "half-arc") {
    return {...clip, duration: cameraMovePathLength(clip) * 3 / multiplier};
  }
  if (isAngularMove(clip.presetId) || clip.presetId === "roll") parameters.angle = Math.sign(parameters.angle ?? 1) * multiplier * 10 * clip.duration;
  else if (isOrbitMove(clip.presetId)) {
    const center = parameters.center ?? clip.startingPose.target;
    const radius = Math.hypot(clip.startingPose.position.x-center.x,clip.startingPose.position.z-center.z);
    parameters.sweep = multiplier / 3 * clip.duration / radius * 180 / Math.PI;
  } else parameters.distance = Math.sign(parameters.distance || 1) * multiplier / 3 * clip.duration;
  return {...clip, parameters};
}

export type CameraMoveEdge = "move" | "left" | "right";

/** Shared bounded timing for the wizard, saved lane and Agent retime operation. */
export function retimeCameraMove(
  clip: CameraMoveClip,
  edge: CameraMoveEdge,
  time: number,
  fps: number,
  snap = true,
  stageDuration = Infinity,
): CameraMoveClip {
  const normalize = (value: number) => Number.isFinite(value*1e9) ? Math.floor(value*1e9+.5)/1e9 : value;
  const value = normalize(snap && Number.isFinite(time*fps) ? Math.floor(time*fps+.5)/fps : time);
  if (!Number.isFinite(value)) return clip;
  if (edge === "move") return {...clip,start:normalize(Math.max(0,Math.min(stageDuration-clip.duration,value)))};
  const amplitude = cameraMoveAmplitude(clip);
  const end = clip.start + clip.duration;
  const minimum = cameraMoveMinimumDuration(clip,fps);
  const maximum = clip.presetId === "half-arc" ? cameraMovePathLength(clip)*30 : cameraMoveMaximumDuration(clip,amplitude);
  const duration = Math.max(minimum,Math.min(maximum,edge === "left" ? end-Math.max(0,Math.min(end-minimum,value)) : Math.min(stageDuration,value)-clip.start));
  const next = {...clip,start:edge === "left" ? normalize(Math.max(0,end-duration)) : clip.start,duration:normalize(duration)};
  return clip.presetId === "half-arc" ? next : cameraMoveWithAmplitude(next,amplitude);
}

function safeRollGeometry(clip: CameraMoveClip) {
  return Number.isFinite(clip.parameters.angle);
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
function safeDollyOrientation(clip:CameraMoveClip) {
  const p=clip.startingPose,f={x:p.target.x-p.position.x,y:p.target.y-p.position.y,z:p.target.z-p.position.z};
  const length=Math.hypot(f.x,f.y,f.z); f.x/=length;f.y/=length;f.z/=length;
  return Math.max(Math.abs(f.x), Math.abs(f.z)) > 1e-6;
}

/** Shared interpolator computes right-left before blending. Guard that derived
 * subtraction for every independently sampled vector before geometric proofs. */
function finiteVectorInterpolation(camera:StageCameraRig) {
  return (["position","target"] as const).every(channel=>{
    const keys=camera.channels?.[channel] ?? camera.keyframes.map(k=>({...k,value:k.value[channel]}));
    return keys.every((key,index)=>index===0 || (["x","y","z"] as const).every(axis=>Number.isFinite(key.value[axis]-keys[index-1]!.value[axis])));
  }) && (camera.channels?.roll ?? []).every((key,index)=>index===0 || Number.isFinite(key.value-(camera.channels!.roll[index-1]!.value)));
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
  stage: import("./stageConsoleDocument.ts").LocalStageDocument;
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
    const differs = (a: (typeof keys)[number]["value"], b: typeof a) =>
      typeof a === "number" && typeof b === "number"
        ? a !== b
        : typeof a !== "number" &&
          typeof b !== "number" &&
          (["x", "y", "z"] as const).some(
            (axis) => a[axis] !== b[axis],
          );
    const resume = cameraMoveResumeTime(camera,clip,channel);
    let mismatch = false;
    if (Number.isFinite(resume) && !camera.channels?.[channel]?.some(k=>k.time===resume && k.manualBoundary) && !primitiveCameraMoveIssue(clip) && !camera.moveClips?.some(c=>c.id!==clip.id && c.start>clip.start && c.start<=resume && cameraMoveControlledChannels(c).includes(channel))) {
      const held={...camera,moveClips:[...(camera.moveClips ?? []).filter(c=>c.id!==clip.id),clip],channels:{...camera.channels!,[channel]:[]}};
      const expected=stageChannelValue(sampleStageCameraRigPose(held,resume),channel);
      mismatch=!seamValueEqual(expected,keys.find(k=>k.time===resume)?.value);
    }
    const affected = keys
      .slice(1)
      .flatMap((right, i) =>
        !right.holdIncoming && right.time > clip.start &&
        keys[i]!.time < duration &&
        (keys[i]!.time < clip.start + clip.duration || mismatch && keys[i]!.time >= resume) &&
        (differs(keys[i]!.value, right.value))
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
      const desired = stageChannelValue(clip.startingPose, channel as StageCameraChannel);
      const sampled = stageChannelValue(pose, channel as StageCameraChannel);
      if (
        boundary === clip.start &&
        JSON.stringify(desired) !== JSON.stringify(sampled)
      ) {
        const earlier = keys.filter((k) => k.time < clip.start).at(-1);
        boundary = earlier ? Math.min(boundary, earlier.time) : 0;
      }
      channelRanges[channel] = { start: boundary, end: duration };
      start = Math.min(start, boundary);
      if (channel === "position" || channel === "target")
        start = Math.min(start, spatialImpactStart(camera.channels?.[channel] ?? [],
          boundary, clip.start, clip.startingPose[channel]));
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
  stage: import("./stageConsoleDocument.ts").LocalStageDocument,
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
    | "roll"
    | "focalLength"
  )[]) {
    const boundary = composition ? 0 : impact.channelRanges[channel]!.start;
    const boundaryPose = sampleStageCameraRigPose(manual, boundary);
    const keys: { id: string; time: number; value: unknown }[] = (
      camera.channels?.[channel] ?? []
    ).filter((k) => k.time <= boundary);
    if (!keys.length || keys[keys.length - 1]!.time < boundary)
      keys.push({
        id: `replacement-boundary-${clip.id}-${channel}`,
        time: boundary,
        value: stageChannelValue(boundaryPose, channel as StageCameraChannel),
      });
    const value = stageChannelValue(clip.startingPose, channel as StageCameraChannel);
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
