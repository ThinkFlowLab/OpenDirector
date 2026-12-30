import { cameraChannelsOf } from "./stageCameraSampling.ts";
import {
  clampTime, explicitTransformFrames, parseLocalStageValue, putStageFrame,
  sampleStage, sampleStageCamera, snapStageTime, stageFrameToTime,
  stageTimeToFrame, type LocalStageDocument, type StageBezierTransition, type StageCamera,
  type StageCameraChannels, type StageMotionClip, type StageTransition, type Vector3Value,
} from "./stageDocument.ts";
import { cameraMoveControlledChannels } from "./stageCameraMoveSampling.ts";
import type { StageMotion } from "./stageMotion.ts";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";

export { stageFrameToTime, stageTimeToFrame } from "./stageDocument.ts";

interface StageTimelinePoint {
  readonly id: string;
  readonly time: number;
  readonly kind: "boundary" | "keyframe";
}

export type StageTimelineTrack = {
  readonly id: string;
  readonly points: readonly StageTimelinePoint[];
} & (
  | { kind: "shots"; intervals: readonly StageTimelineStoryboardInterval[]; sourceId?: never; channel?: never }
  | { kind: "camera-channel"; sourceId: string; name: string; channel: keyof StageCameraChannels }
  | { kind: "object-channel"; sourceId: string; name: string; channel: "position" | "rotation" | "scale" | "motion" }
);

export type StageTimelineChannel = NonNullable<StageTimelineTrack["channel"]>;

interface StageTimelineInterval {
  readonly id: string;
  readonly start: StageTimelinePoint;
  readonly end: StageTimelinePoint;
  readonly cameraId?: string;
  readonly duration?: number;
}

export interface StageTimelineStoryboardInterval extends StageTimelineInterval {
  readonly cameraId: string;
  readonly duration: number;
}

interface StageTimelineRulerTick {
  readonly time: number;
  readonly kind: "major" | "minor";
}

interface StageTimelineRuler {
  readonly majorStep: number;
  readonly minorStep: number;
  readonly ticks: readonly StageTimelineRulerTick[];
}

type StageTimelineTrackGroup =
  | { id: "shots"; kind: "shots"; tracks: StageTimelineTrack[] }
  | { id: string; kind: "camera" | "object"; name: string; sourceId: string; tracks: StageTimelineTrack[] };

type StageTimelineKeyframeTarget = StageTimelineKeyframeAddTarget & { readonly pointId: string };
export type StageTimelineIntervalTarget = StageTimelineKeyframeAddTarget & {
  readonly startPointId: string;
  readonly endPointId: string;
};

const clone = <T>(value: T): T => structuredClone(value);
const sameVector = (left: Vector3Value, right: Vector3Value) =>
  left.x === right.x && left.y === right.y && left.z === right.z;

const boundary = (id: string, time: number): StageTimelinePoint => ({ id, time, kind: "boundary" });

function ordered(points: StageTimelinePoint[]): readonly StageTimelinePoint[] {
  return points.sort((a, b) => a.time - b.time || a.id.localeCompare(b.id));
}

export type StageTimelineKeyframeAddTarget =
  | {
      readonly kind: "camera";
      readonly sourceId: string;
      readonly channel: keyof StageCameraChannels;
    }
  | {
      readonly kind: "object";
      readonly sourceId: string;
      readonly channel: "position" | "rotation" | "scale";
    };

export function stageTimelineTimeAtX(clientX: number, bounds: { left: number; width: number }, duration: number): number {
  return ((clientX - bounds.left) / Math.max(bounds.width, 1)) * duration;
}

export function stageTimelineKeyframeTarget(track: StageTimelineTrack): StageTimelineKeyframeAddTarget | undefined {
  if (track.kind === "shots" || track.channel === "motion") return undefined;
  const { sourceId } = track;
  return track.kind === "camera-channel"
    ? { kind: "camera", sourceId, channel: track.channel }
    : { kind: "object", sourceId, channel: track.channel };
}

function framePoints(frames: readonly { id: string; time: number }[]) {
  return ordered(frames.map(({ id, time }) => ({ id, time, kind: "keyframe" })));
}

function cameraTracks(camera: LocalStageDocument["cameras"][number]): StageTimelineTrack[] {
  const channels = cameraChannelsOf(camera);
  return (Object.keys(channels) as (keyof StageCameraChannels)[]).map(channel => ({
    id: `camera:${camera.id}:${channel}`,
    kind: "camera-channel", name: camera.name, sourceId: camera.id, channel,
    points: framePoints(channels[channel]),
  }));
}

function objectTracks(object: LocalStageDocument["objects"][number]): StageTimelineTrack[] {
  const explicit = object.keyframes.some(frame => frame.keyedChannels);
  const tracks: StageTimelineTrack[] = (["position", "rotation", "scale"] as const).map(channel => {
    const frames = explicit ? object.keyframes.filter(frame => frame.keyedChannels?.includes(channel)) : object.keyframes;
    const animated = explicit || frames.some(frame => !sameVector(frame.value[channel], object[channel]));
    return {
      id: `object:${object.id}:${channel}`,
      kind: "object-channel", name: object.name, sourceId: object.id, channel,
      points: animated ? framePoints(frames) : [],
    };
  });
  tracks.push({
    id: `object:${object.id}:motion`,
    kind: "object-channel", name: object.name, sourceId: object.id, channel: "motion",
    points: ordered(object.motionClips.flatMap(clip => [
      boundary(`${clip.id}:start`, clip.start),
      boundary(`${clip.id}:end`, clip.start + clip.duration),
    ])),
  });
  return tracks;
}

export function stageTimelineIntervals(
  track: StageTimelineTrack,
): readonly StageTimelineInterval[] {
  if (track.kind === "shots") return track.intervals;
  const { points } = track;
  const step = track.channel === "motion" ? 2 : 1;
  const intervals: StageTimelineInterval[] = [];
  for (let i = 0; i + 1 < points.length; i += step) {
    const start = points[i]!;
    const end = points[i + 1]!;
    intervals.push({ id: `${track.id}:interval:${start.id}:${end.id}`, start, end });
  }
  return intervals;
}

const RULER_MAJOR_STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60] as const;

export function stageTimelineRuler(duration: number): StageTimelineRuler {
  const boundedDuration = Math.max(0, Number.isFinite(duration) ? duration : 0);
  const targetMajorStep = boundedDuration / 24;
  const majorStep =
    RULER_MAJOR_STEPS.find((step) => step >= targetMajorStep) ??
    RULER_MAJOR_STEPS.at(-1)!;
  const minorStep = majorStep / 5;
  const tickCount = Math.ceil(boundedDuration / minorStep);
  const ticks: StageTimelineRulerTick[] = [];

  for (let index = 0; index <= tickCount; index += 1) {
    const time = Number(Math.min(index * minorStep, boundedDuration).toFixed(6));
    if (ticks.at(-1)?.time === time) continue;
    const isMajor =
      Math.abs(time / majorStep - Math.round(time / majorStep)) < 0.000001;
    ticks.push({ time, kind: isMajor || time === boundedDuration ? "major" : "minor" });
  }

  return { majorStep, minorStep, ticks };
}

export function projectStageTimeline(stage: LocalStageDocument) {
  const shotIntervals = [...stage.shots]
    .sort((left, right) => left.start - right.start || left.id.localeCompare(right.id))
    .map((shot) => ({
      id: shot.id,
      cameraId: shot.cameraId,
      duration: shot.duration,
      start: boundary(`${shot.id}:start`, shot.start),
      end: boundary(`${shot.id}:end`, shot.start + shot.duration),
    }));
  const shotPoints = shotIntervals.flatMap((interval) => [interval.start, interval.end]);
  const groups: StageTimelineTrackGroup[] = [{
    id: "shots", kind: "shots",
    tracks: [{ id: "shots", kind: "shots", points: ordered(shotPoints), intervals: shotIntervals }],
  }];
  for (const camera of stage.cameras) {
    groups.push({
      id: `camera:${camera.id}`, kind: "camera", sourceId: camera.id,
      name: camera.name, tracks: cameraTracks(camera),
    });
  }
  for (const object of stage.objects) {
    groups.push({
      id: `object:${object.id}`, kind: "object", sourceId: object.id,
      name: object.name, tracks: objectTracks(object),
    });
  }
  return { groups, tracks: groups.flatMap(group => group.tracks) };
}

export function snapStageTimelineTime(stage: LocalStageDocument, time: number): number {
  const at = clampTime(stage, time);
  let nearest: number | undefined;
  let distance = 0.5 / stage.fps;
  const consider = (candidate: number) => {
    const delta = Math.abs(candidate - at);
    if (delta < distance || (delta === distance && (nearest === undefined || candidate < nearest))) {
      nearest = candidate;
      distance = delta;
    }
  };
  consider(stageFrameToTime(stage, stageTimeToFrame(stage, at)));
  for (const shot of stage.shots) {
    consider(shot.start);
    consider(shot.start + shot.duration);
  }
  for (const camera of stage.cameras) {
    const channels = cameraChannelsOf(camera);
    for (const frames of [channels.position, channels.target, channels.roll, channels.focalLength])
      for (const frame of frames) consider(frame.time);
  }
  for (const object of stage.objects) {
    for (const frame of object.keyframes) consider(frame.time);
    for (const clip of object.motionClips) {
      consider(clip.start);
      consider(clip.start + clip.duration);
    }
  }
  return nearest ?? at;
}

const linearTransition = (): StageTransition => ({ kind: "linear" });

function intervalTrack(stage: LocalStageDocument, target: StageTimelineIntervalTarget): StageTimelineTrack | undefined {
  const trackId = `${target.kind}:${target.sourceId}:${target.channel}`;
  const track = projectStageTimeline(stage).tracks.find((item) => item.id === trackId);
  const interval = track && stageTimelineIntervals(track).find(
    (item) => item.start.id === target.startPointId && item.end.id === target.endPointId,
  );
  return interval ? track : undefined;
}

export function stageTimelineIntervalTransition(
  stage: LocalStageDocument,
  target: StageTimelineIntervalTarget,
): StageTransition {
  if (!intervalTrack(stage, target)) return linearTransition();
  if (target.kind === "camera") {
    const camera = stage.cameras.find((item) => item.id === target.sourceId);
    const frame = camera && cameraChannelsOf(camera)[target.channel].find(
      (item) => item.id === target.startPointId,
    );
    return frame?.transition ? clone(frame.transition) : linearTransition();
  }
  const object = stage.objects.find((item) => item.id === target.sourceId);
  const frame = object?.keyframes.find((item) => item.id === target.startPointId);
  const transition = frame?.transitions?.[target.channel];
  return transition ? clone(transition) : linearTransition();
}

export function setStageTimelineIntervalTransition(
  stage: LocalStageDocument,
  target: StageTimelineIntervalTarget,
  value: StageTransition,
): LocalStageDocument {
  if (!intervalTrack(stage, target)) return stage;
  if (target.kind === "object" && stage.objects.find((o) => o.id === target.sourceId)?.locked)
    return stage;
  const transition: StageBezierTransition | undefined = value.kind === "bezier" ? clone(value) : undefined;
  if (target.kind === "camera") {
    const camera = stage.cameras.find(item => item.id === target.sourceId);
    if (!camera) return stage;
    const channels = cameraChannelsOf(camera);
    return withCameraChannels(stage, camera.id, {
      ...channels,
      [target.channel]: channels[target.channel].map(frame => frame.id === target.startPointId ? { ...frame, transition } : frame),
    });
  }
  return parseLocalStageValue({
    ...stage,
    objects: stage.objects.map((object) => {
      if (object.id !== target.sourceId) return object;
      return {
        ...object,
        keyframes: object.keyframes.map((frame) => {
          if (frame.id !== target.startPointId) return frame;
          const transitions = { ...frame.transitions, [target.channel]: transition };
          if (!transition) delete transitions[target.channel];
          return { ...frame, transitions: Object.keys(transitions).length ? transitions : undefined };
        }),
      };
    }),
  });
}

function withCameraChannels(stage: LocalStageDocument, cameraId: string, channels: StageCameraChannels) {
  return parseLocalStageValue({
    ...stage,
    cameras: stage.cameras.map(camera => camera.id === cameraId ? { ...camera, channels, keyframes: [] } : camera),
  });
}

export function recordStageCameraPathPoint(
  stage: LocalStageDocument,
  cameraId: string,
  time: number,
  view: Pick<StageCamera, "position" | "target">,
  mode: "position" | "target" | "both",
): LocalStageDocument {
  const camera = stage.cameras.find((item) => item.id === cameraId);
  if (!camera) throw new Error(defaultTranslate("editors.stage.error.cameraMissing"));
  const at = snapStageTime(stage, time);
  const channels = mode === "both" ? (["position", "target"] as const) : [mode] as const;
  if (camera.moveClips?.some((clip) => at >= clip.start && at < clip.start + clip.duration &&
      channels.some((key) => cameraMoveControlledChannels(clip).includes(key))))
    throw new Error(defaultTranslate("cameraMove.animation"));
  const next = { ...cameraChannelsOf(camera) };
  for (const channel of channels) next[channel] = putStageFrame(next[channel], at, view[channel]);
  return withCameraChannels(stage, cameraId, next);
}

export function addStageTimelineKeyframeAt(
  stage: LocalStageDocument,
  target: StageTimelineKeyframeAddTarget,
  time: number,
): LocalStageDocument {
  const at = snapStageTime(stage, time);
  if (target.kind === "camera") {
    const camera = stage.cameras.find((item) => item.id === target.sourceId);
    if (!camera) return stage;
    const channels = cameraChannelsOf(camera);
    const sampled = sampleStageCamera(stage, target.sourceId, at);
    const nextChannels =
      target.channel === "position"
        ? { ...channels, position: putStageFrame(channels.position, at, sampled.position) }
        : target.channel === "target"
          ? { ...channels, target: putStageFrame(channels.target, at, sampled.target) }
          : target.channel === "roll"
            ? { ...channels, roll: putStageFrame(channels.roll, at, sampled.roll ?? 0) }
            : { ...channels, focalLength: putStageFrame(channels.focalLength, at, sampled.fov) };
    return withCameraChannels(stage, target.sourceId, nextChannels);
  }

  const object = stage.objects.find((item) => item.id === target.sourceId);
  if (!object || object.locked) return stage;
  const sampled = sampleStage(stage, at).objects.find((item) => item.id === target.sourceId);
  if (!sampled) return stage;
  const keyedFrames = explicitTransformFrames(object.keyframes);
  return parseLocalStageValue({
    ...stage,
    objects: stage.objects.map((item) =>
      item.id === target.sourceId
        ? { ...item, keyframes: putStageFrame(keyedFrames, at, {
            position: clone(sampled.position),
            rotation: clone(sampled.rotation),
            scale: clone(sampled.scale),
          }).map((frame) => frame.time === at
            ? { ...frame, keyedChannels: [...new Set([...(frame.keyedChannels ?? []), target.channel])] }
            : frame) }
        : item,
    ),
  });
}

export function editStageObjectMotionAt(
  stage: LocalStageDocument,
  objectId: string,
  time: number,
  motion: StageMotion,
): LocalStageDocument {
  const object = stage.objects.find((item) => item.id === objectId);
  if (
    !object ||
    object.locked ||
    !(object.kind === "person" ||
      (object.kind === "gltf" && object.role === "character" && object.hasAnimation))
  )
    return stage;
  const at = snapStageTime(stage, time);
  const existing = object.motionClips.find((clip) => at >= clip.start && at < clip.start + clip.duration);
  if (existing) throw new Error(defaultTranslate("editors.stage.error.intervalOverlap", {
    label: defaultTranslate("editors.stage.label.motionClip"),
  }));
  const nextStart = object.motionClips.filter((clip) => clip.start > at).map((clip) => clip.start)
    .sort((a, b) => a - b)[0];
  const frame = 1 / stage.fps;
  const room = nextStart === undefined ? 2 : nextStart - at;
  if (nextStart !== undefined && room < frame - 1e-9)
    throw new Error(defaultTranslate("editors.stage.error.motionClipNoRoom"));
  const duration = Math.min(2, room);
  const clip: StageMotionClip = { id: crypto.randomUUID(), start: at, duration, motion: clone(motion) };
  return parseLocalStageValue({
    ...stage,
    duration: Math.max(stage.duration, at + duration),
    objects: stage.objects.map((item) => item.id !== objectId ? item : {
      ...item,
      motionClips: [...item.motionClips, clip],
    }),
  });
}

export function editStageObjectClipAt(
  stage: LocalStageDocument,
  objectId: string,
  clipId: string,
  patch: { start?: number; duration?: number; motion?: Partial<StageMotion> },
): LocalStageDocument {
  const object = stage.objects.find((item) => item.id === objectId);
  const clip = object?.motionClips.find((item) => item.id === clipId);
  if (!object || object.locked || !clip) return stage;
  const requested = patch.start ?? clip.start;
  const target = Number.isFinite(requested) ? Math.max(0, requested) : 0;
  const start = target <= stage.duration
    ? snapStageTime(stage, target)
    : snapStageTime({ ...stage, duration: target }, target);
  const authored = patch.duration ?? clip.duration;
  const frames = Math.max(1, Math.round((Number.isFinite(authored) ? authored : 0) * stage.fps));
  const duration = frames / stage.fps;
  return parseLocalStageValue({
    ...stage,
    duration: Math.max(stage.duration, start + duration),
    objects: stage.objects.map((item) => item.id !== objectId ? item : {
      ...item,
      motionClips: item.motionClips.map((candidate) => candidate.id === clipId
        ? { ...clip, start, duration, motion: { ...clip.motion, ...patch.motion } }
        : candidate),
    }),
  });
}

export function removeStageTimelineKeyframe(
  stage: LocalStageDocument,
  target: StageTimelineKeyframeTarget,
): LocalStageDocument {
  if (target.kind === "camera") {
    const camera = stage.cameras.find(item => item.id === target.sourceId);
    if (!camera) return stage;
    const channels = cameraChannelsOf(camera);
    return withCameraChannels(stage, camera.id, {
      ...channels,
      [target.channel]: channels[target.channel].filter(frame => frame.id !== target.pointId),
    });
  }
  return parseLocalStageValue({
    ...stage,
    objects: stage.objects.map((object) => {
      if (object.id !== target.sourceId) return object;
      if (object.locked) return object;
      const base = object[target.channel];
      const keyedFrames = explicitTransformFrames(object.keyframes);
      return {
        ...object,
        keyframes: keyedFrames.map((frame) =>
          frame.id !== target.pointId
            ? frame
            : {
                ...frame,
                value: { ...frame.value, [target.channel]: clone(base) },
                keyedChannels: frame.keyedChannels?.filter((channel) => channel !== target.channel),
                transitions: frame.transitions
                  ? Object.fromEntries(Object.entries(frame.transitions).filter(([channel]) => channel !== target.channel))
                  : undefined,
              },
        ).filter((frame) => frame.keyedChannels?.length),
      };
    }),
  });
}

export function applyStageCameraPath(
  stage: LocalStageDocument,
  cameraId: string,
  start: number,
  end: number,
  paths: Partial<Record<"position" | "target", readonly Vector3Value[]>>,
): LocalStageDocument {
  const rig = stage.cameras.find(camera => camera.id === cameraId);
  if (!rig) throw new Error(defaultTranslate("editors.stage.error.cameraMissing"));
  if (!(start >= 0 && end <= stage.duration && end > start))
    throw new Error(defaultTranslate("editors.stage.ui.pathFrames"));
  start = snapStageTime(stage, start);
  end = snapStageTime(stage, end);
  const channels = { ...cameraChannelsOf(rig) };
  for (const channel of ["position", "target"] as const) {
    const points = paths[channel];
    if (!points) continue;
    if (rig.moveClips?.some(clip => clip.start <= end && clip.start + clip.duration > start &&
        cameraMoveControlledChannels(clip).includes(channel)))
      throw new Error(defaultTranslate("cameraMove.animation"));
    const existing = channels[channel];
    const selected = existing.filter(key => key.time >= start && key.time <= end);
    if (points.length && selected.length === points.length) {
      const values = new Map(selected.map((key, i) => [key.id, points[i]!]));
      channels[channel] = existing.map(key => ({ ...key, value: values.get(key.id) ?? key.value }));
      continue;
    }
    const times = points.map((_, i) => snapStageTime(stage, start + (end - start) * i / (points.length - 1)));
    if (points.length < 2 || new Set(times).size !== points.length)
      throw new Error(defaultTranslate("editors.stage.ui.pathFrames"));
    let keys = existing.filter(key => key.time < start || key.time > end || times.includes(key.time));
    points.forEach((value, i) => { keys = putStageFrame(keys, times[i]!, value); });
    channels[channel] = keys;
  }
  return withCameraChannels(stage, cameraId, channels);
}
