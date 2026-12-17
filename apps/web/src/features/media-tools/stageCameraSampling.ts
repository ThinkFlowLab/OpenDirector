/** Manual channels and effective camera sampling; no parser or admission dependency. */
import {
  sampleCameraMove, cameraMoveControlledChannels, cameraMoveResumeTime, sampleCameraMoveRoll,
} from "./stageCameraMoveSampling.ts";
import type { CameraMoveClip } from "./stageCameraMoveSampling.ts";
import type {
  StageCamera, StageCameraRig, StageCameraChannels, StageBezierTransition,
  StageTransition, Vector3Value,
} from "./stageConsoleDocument.ts";

export const LINEAR_TRANSITION: StageTransition = { kind: "linear" };

const cameraFocalLength = (camera: StageCamera) => camera.fov;

export function cameraChannelsFromKeyframes(
  keyframes: { id: string; time: number; value: StageCamera }[],
): StageCameraChannels {
  return {
    position: keyframes.map(({ id, time, value }) => ({ id, time, value: { ...value.position } })),
    target: keyframes.map(({ id, time, value }) => ({ id, time, value: { ...value.target } })),
    roll: keyframes.map(({ id, time, value }) => ({ id, time, value: value.roll ?? 0 })),
    focalLength: keyframes.map(({ id, time, value }) => ({ id, time, value: cameraFocalLength(value) })),
  };
}

export function cameraChannelsOf(camera: StageCameraRig): StageCameraChannels {
  return camera.channels ?? cameraChannelsFromKeyframes(camera.keyframes);
}

export type ChannelFrame<T> = {
  time: number;
  value: T;
  transition?: StageBezierTransition;
  manualBoundary?: boolean;
  holdIncoming?: boolean;
};

function channelSegment<T>(frames: readonly ChannelFrame<T>[], time: number) {
  let leftIndex = 0;
  for (let index = 0; index < frames.length; index += 1)
    if (frames[index]!.time <= time) leftIndex = index;
  let rightIndex = frames.length - 1;
  for (let index = 0; index < frames.length; index += 1)
    if (frames[index]!.time >= time) {
      rightIndex = index;
      break;
    }
  const left = frames[leftIndex]!;
  const right = frames[rightIndex]!;
  return {
    leftIndex,
    rightIndex,
    left,
    right,
    amount:
      left.time === right.time || (right.holdIncoming && time < right.time)
        ? 0
        : transitionProgress(
            left.transition ?? LINEAR_TRANSITION,
            (time - left.time) / (right.time - left.time),
          ),
  };
}

export function channelAt<T>(base: T, frames: readonly ChannelFrame<T>[], time: number, mix: (a: T, b: T, amount: number) => T): T {
  if (!frames.length) return base;
  const { left, right, amount } = channelSegment(frames, time);
  return mix(left.value, right.value, amount);
}

export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;

export const fovToFocal = (fov: number) => 12 / Math.tan((fov * Math.PI) / 360);

export const focalToFov = (focal: number) => (2 * Math.atan(12 / focal) * 180) / Math.PI;

export const mixRoll = (a: number, b: number, amount: number) => {
  const delta =
    ((((b - a + Math.PI) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI)) - Math.PI;
  return amount <= 0 ? a : amount >= 1 ? b : a + delta * amount;
};

export const mixFov = (a: number, b: number, amount: number) =>
  amount <= 0
    ? a
    : amount >= 1
      ? b
      : focalToFov(lerp(fovToFocal(a), fovToFocal(b), amount));

const cubic = (a: number, b: number, t: number) => {
  const inverse = 1 - t;
  return 3 * inverse * inverse * t * a + 3 * inverse * t * t * b + t * t * t;
};

export function transitionProgress(transition: StageTransition, progress: number): number {
  const target = Math.max(0, Math.min(1, progress));
  if (transition.kind === "linear" || target === 0 || target === 1) return target;
  const [x1, y1, x2, y2] = transition.controlPoints;
  let low = 0;
  let high = 1;
  for (let index = 0; index < 40; index += 1) {
    const midpoint = (low + high) / 2;
    if (cubic(x1, x2, midpoint) < target) low = midpoint;
    else high = midpoint;
  }
  return cubic(y1, y2, (low + high) / 2);
}

export const mixVector = (
  a: Vector3Value,
  b: Vector3Value,
  t: number,
): Vector3Value => ({
  x: lerp(a.x, b.x, t),
  y: lerp(a.y, b.y, t),
  z: lerp(a.z, b.z, t),
});

const offsetBy = (value: Vector3Value, base: Vector3Value): Vector3Value => ({
  x: value.x - base.x,
  y: value.y - base.y,
  z: value.z - base.z,
});

const measure = (value: Vector3Value) => Math.hypot(value.x, value.y, value.z);

const finiteVector = (value: Vector3Value) =>
  Number.isFinite(value.x) && Number.isFinite(value.y) && Number.isFinite(value.z);

const spatialPoint = (
  from: Vector3Value,
  out: Vector3Value,
  into: Vector3Value,
  to: Vector3Value,
  at: number,
): Vector3Value => {
  const inverse = 1 - at;
  const first = inverse * inverse * inverse;
  const second = 3 * inverse * inverse * at;
  const third = 3 * inverse * at * at;
  const fourth = at * at * at;
  return {
    x: first * from.x + second * out.x + third * into.x + fourth * to.x,
    y: first * from.y + second * out.y + third * into.y + fourth * to.y,
    z: first * from.z + second * out.z + third * into.z + fourth * to.z,
  };
};

const SPATIAL_STEPS = 96;

const spatialHandles = (
  frames: readonly ChannelFrame<Vector3Value>[],
  index: number,
) => {
  const from = frames[index]!.value;
  const to = frames[index + 1]!.value;
  const before = frames[index]!.manualBoundary ? from : frames[index - 1]?.value ?? from;
  const after = frames[index + 1]!.manualBoundary ? to : frames[index + 2]?.value ?? to;
  const leaving = offsetBy(to, before);
  const entering = offsetBy(from, after);
  return {
    from,
    to,
    out: {
      x: from.x + leaving.x / 6,
      y: from.y + leaving.y / 6,
      z: from.z + leaving.z / 6,
    },
    into: {
      x: to.x + entering.x / 6,
      y: to.y + entering.y / 6,
      z: to.z + entering.z / 6,
    },
  };
};

const chordDistance = (
  from: Vector3Value,
  to: Vector3Value,
  point: Vector3Value,
) => {
  const chord = offsetBy(to, from);
  const offset = offsetBy(point, from);
  return measure({
    x: chord.y * offset.z - chord.z * offset.y,
    y: chord.z * offset.x - chord.x * offset.z,
    z: chord.x * offset.y - chord.y * offset.x,
  });
};

const spatialParameter = (
  shape: ReturnType<typeof spatialHandles>,
  target: number,
) => {
  const steps = [0];
  let total = 0;
  let previous = shape.from;
  for (let index = 1; index <= SPATIAL_STEPS; index += 1) {
    const point = spatialPoint(
      shape.from,
      shape.out,
      shape.into,
      shape.to,
      index / SPATIAL_STEPS,
    );
    total += measure(offsetBy(point, previous));
    steps.push(total);
    previous = point;
  }
  if (!(total > 0) || !Number.isFinite(total)) return target;
  const wanted = target * total;
  let low = 0;
  let high = steps.length - 1;
  while (low + 1 < high) {
    const middle = (low + high) >> 1;
    if (steps[middle]! < wanted) low = middle;
    else high = middle;
  }
  const span = steps[high]! - steps[low]!;
  const within = span > 0 ? (wanted - steps[low]!) / span : 0;
  return Math.min(1, Math.max(0, (low + within) / SPATIAL_STEPS));
};

export function spatialImpactStart(
  frames: readonly ChannelFrame<Vector3Value>[], boundary: number, start: number, desired: Vector3Value,
) {
  const index = frames.findIndex((frame) => frame.time === boundary);
  if (index < 1) return boundary;
  const left = frames[index - 1]!, right = frames[index]!;
  const incoming = measure(offsetBy(right.value, left.value));
  if (right.manualBoundary || right.holdIncoming || !incoming) return boundary;
  const old = frames[index + 1]?.value ?? right.value;
  const next = boundary < start ? desired : right.value;
  if (!measure(offsetBy(next, old))) return boundary;
  const before = left.manualBoundary ? left.value : frames[index - 2]?.value ?? left.value;
  return [before, old, next].some((point) =>
    chordDistance(left.value, right.value, point) > 6e-9 * Math.max(1, incoming))
    ? left.time : boundary;
}

export function sampleStageSpatialChannel(
  frames: readonly ChannelFrame<Vector3Value>[],
  base: Vector3Value,
  time: number,
): Vector3Value {
  if (!frames.length) return base;
  const { leftIndex, rightIndex, left, right, amount } =
    channelSegment(frames, time);
  const linear = () => mixVector(left.value, right.value, amount);
  if (amount <= 0 || rightIndex !== leftIndex + 1) return linear();
  const shape = spatialHandles(frames, leftIndex);
  if (![shape.from, shape.to, shape.out, shape.into].every(finiteVector))
    return linear();
  const span = measure(offsetBy(shape.to, shape.from));
  const bend = Math.max(
    chordDistance(shape.from, shape.to, shape.out),
    chordDistance(shape.from, shape.to, shape.into),
  );
  if (bend <= 1e-9 * Math.max(1, span)) return linear();
  const value = spatialPoint(
    shape.from,
    shape.out,
    shape.into,
    shape.to,
    spatialParameter(shape, amount),
  );
  return finiteVector(value) ? value : linear();
}

export function sampleStageCameraRigPose(c: StageCameraRig,time: number): StageCamera {
  const channels = cameraChannelsOf(c);
  // Resolve each channel's latest owner independently; target-only moves do not
  // erase a preceding position hold. Rotation targets follow this effective position.
  const clips = [...(c.moveClips ?? [])]
    .sort((a, b) => b.start - a.start)
    .filter((clip) => clip.start <= time);
  const evaluate = (clip: CameraMoveClip, position?: StageCamera["position"]) =>
    sampleCameraMove(clip, Math.max(0, Math.min(1, (time - clip.start) / clip.duration)), position);
  const positionOwner = clips.find((clip) => cameraMoveControlledChannels(clip).includes("position") && time < cameraMoveResumeTime(c,clip,"position"));
  const position = positionOwner
    ? evaluate(positionOwner).position
    : sampleStageSpatialChannel(channels.position, c.pose.position, time);
  const targetOwner = clips.find((clip) => cameraMoveControlledChannels(clip).includes("target") && time < cameraMoveResumeTime(c,clip,"target"));
  const lensOwner = clips.find((clip) => cameraMoveControlledChannels(clip).includes("focalLength") && time < cameraMoveResumeTime(c,clip,"focalLength"));
  const bankOwner = clips.find((clip) => cameraMoveControlledChannels(clip).includes("roll") && time < cameraMoveResumeTime(c,clip,"roll"));
  const roll = bankOwner
    ? sampleCameraMoveRoll(bankOwner, Math.max(0, Math.min(1, (time - bankOwner.start) / bankOwner.duration)))
    : channelAt(c.pose.roll ?? 0, channels.roll, time, mixRoll);
  return {
    position,
    target: targetOwner
      ? evaluate(targetOwner, position).target
      : sampleStageSpatialChannel(channels.target, c.pose.target, time),
    fov: lensOwner ? evaluate(lensOwner).fov : channelAt(c.pose.fov, channels.focalLength, time, mixFov),
    ...(roll ? { roll } : {}),
  };
}
