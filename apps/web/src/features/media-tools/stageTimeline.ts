import { cameraChannelsOf } from "./stageCameraSampling.ts";
import {
  clampTime,
  parseLocalStageValue,
  putStageFrame,
  sampleStage,
  sampleStageCamera,
  snapStageTime,
  stageFrameToTime,
  stageTimeToFrame,
  type LocalStageDocument,
  type StageBezierTransition,
  type StageCamera,
  type StageCameraChannels,
  type StageMotionClip,
  type StageTransition,
  type Vector3Value,
} from "./stageConsoleDocument.ts";
import { cameraMoveControlledChannels } from "./stageCameraMoveSampling.ts";
import type { StageMotion } from "./stageMotion.ts";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";

export { stageFrameToTime, stageTimeToFrame } from "./stageConsoleDocument.ts";

export type StageTimelineTrackKind =
  | "shots"
  | "camera-channel"
  | "object-channel";
export type StageTimelineChannel =
  | keyof StageCameraChannels
  | "position"
  | "rotation"
  | "scale"
  | "motion";
export type StageTimelinePointKind = "boundary" | "keyframe";

/** Structural label data; the Director Stage UI resolves it through i18n. */
export type StageTimelineTrackLabel =
  | { readonly kind: "shots" }
  | {
      readonly kind: "source";
      readonly name: string;
      readonly channel: StageTimelineChannel;
    };

export interface StageTimelinePoint {
  readonly id: string;
  readonly time: number;
  readonly kind: StageTimelinePointKind;
  readonly value?: unknown;
}

export interface StageTimelineTrack {
  readonly id: string;
  readonly kind: StageTimelineTrackKind;
  readonly label: StageTimelineTrackLabel;
  readonly sourceId?: string;
  readonly channel?: StageTimelineChannel;
  readonly points: readonly StageTimelinePoint[];
  readonly intervals?: readonly StageTimelineStoryboardInterval[];
}

export interface StageTimelineInterval {
  readonly id: string;
  readonly start: StageTimelinePoint;
  readonly end: StageTimelinePoint;
  readonly cameraId?: string;
  readonly duration?: number;
}

export interface StageTimelineStoryboardInterval extends StageTimelineInterval {
  /** The interval id is the persisted Storyboard block id. */
  readonly cameraId: string;
  readonly duration: number;
}

export interface StageTimelineProjection {
  readonly duration: number;
  readonly fps: LocalStageDocument["fps"];
  readonly tracks: readonly StageTimelineTrack[];
}

export type StageTimelineRulerTickKind = "major" | "minor";

export interface StageTimelineRulerTick {
  readonly time: number;
  readonly kind: StageTimelineRulerTickKind;
}

export interface StageTimelineRuler {
  readonly majorStep: number;
  readonly minorStep: number;
  readonly ticks: readonly StageTimelineRulerTick[];
}

export type StageTimelineTrackGroup =
  | {
      readonly id: "shots";
      readonly kind: "shots";
      readonly label: { readonly kind: "shots" };
      readonly tracks: readonly StageTimelineTrack[];
    }
  | {
      readonly id: string;
      readonly kind: "camera" | "object";
      readonly label: {
        readonly kind: "source";
        readonly sourceId: string;
        readonly name: string;
      };
      readonly sourceId: string;
      readonly tracks: readonly StageTimelineTrack[];
    };

export interface StageTimelineSnapOptions {
  readonly tolerance?: number;
  readonly includeFrames?: boolean;
  readonly includeKeyframes?: boolean;
  readonly includeShotBoundaries?: boolean;
}

export type StageTimelineKeyframeTarget =
  | {
      readonly kind: "camera";
      readonly sourceId: string;
      readonly channel: keyof StageCameraChannels;
      readonly pointId: string;
    }
  | {
      readonly kind: "object";
      readonly sourceId: string;
      readonly channel: "position" | "rotation" | "scale";
      readonly pointId: string;
    };

export type StageTimelineIntervalTarget =
  | {
      readonly kind: "camera";
      readonly sourceId: string;
      readonly channel: keyof StageCameraChannels;
      readonly startPointId: string;
      readonly endPointId: string;
    }
  | {
      readonly kind: "object";
      readonly sourceId: string;
      readonly channel: "position" | "rotation" | "scale";
      readonly startPointId: string;
      readonly endPointId: string;
    };

const clone = <T>(value: T): T => structuredClone(value);
const sameVector = (left: Vector3Value, right: Vector3Value) =>
  left.x === right.x && left.y === right.y && left.z === right.z;

const point = (
  id: string,
  time: number,
  kind: StageTimelinePointKind,
  value?: unknown,
): StageTimelinePoint => ({
  id,
  time,
  kind,
  ...(value === undefined ? {} : { value: clone(value) }),
});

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

/** A lane's coordinate remains unclamped here; the caller chooses snapping. */
export function stageTimelineTimeAtX(clientX: number, bounds: { left: number; width: number }, duration: number): number {
  return ((clientX - bounds.left) / Math.max(bounds.width, 1)) * duration;
}

/** Shared editable-channel policy for adding/deleting keys and interval edits. */
export function stageTimelineKeyframeTarget(track: StageTimelineTrack): StageTimelineKeyframeAddTarget | undefined {
  if (!track.sourceId || !track.channel) return undefined;
  if (track.kind === "camera-channel") {
    if (track.channel !== "position" && track.channel !== "target" && track.channel !== "roll" && track.channel !== "focalLength") return undefined;
    return { kind: "camera", sourceId: track.sourceId, channel: track.channel };
  }
  if (track.kind === "object-channel" && (track.channel === "position" || track.channel === "rotation" || track.channel === "scale")) {
    return { kind: "object", sourceId: track.sourceId, channel: track.channel };
  }
  return undefined;
}

function framePoints(
  frames: readonly { id: string; time: number; value: unknown }[],
): StageTimelinePoint[] {
  return frames.map((frame) => point(frame.id, frame.time, "keyframe", frame.value));
}

function cameraTracks(stage: LocalStageDocument): StageTimelineTrack[] {
  return stage.cameras.flatMap((camera) => {
    const channels = cameraChannelsOf(camera);
    return (Object.keys(channels) as (keyof StageCameraChannels)[]).map((channel) => ({
      id: `camera:${camera.id}:${channel}`,
      kind: "camera-channel" as const,
      label: { kind: "source" as const, name: camera.name, channel },
      sourceId: camera.id,
      channel,
      points: ordered(framePoints(channels[channel] as readonly { id: string; time: number; value: unknown }[])),
    }));
  });
}

function objectTracks(stage: LocalStageDocument): StageTimelineTrack[] {
  return stage.objects.flatMap((object) => {
    const transformChannels = (["position", "rotation", "scale"] as const).map((channel) => {
      const explicitChannels = object.keyframes.some((frame) => frame.keyedChannels);
      const frames = object.keyframes
        .filter((frame) => explicitChannels ? frame.keyedChannels?.includes(channel) : true)
        .map((frame) => ({ id: frame.id, time: frame.time, value: frame.value[channel] }));
      return {
        id: `object:${object.id}:${channel}`,
        kind: "object-channel" as const,
        label: { kind: "source" as const, name: object.name, channel },
        sourceId: object.id,
        channel,
        points: ordered(framePoints(
          explicitChannels || frames.some((frame) => !sameVector(frame.value, object[channel]))
            ? frames
            : [],
        )),
      };
    });
    const motionPoints = object.motionClips.flatMap((clip) => [
      point(`${clip.id}:start`, clip.start, "boundary", clip.motion),
      point(`${clip.id}:end`, clip.start + clip.duration, "boundary"),
    ]);
    return [...transformChannels, {
      id: `object:${object.id}:motion`,
      kind: "object-channel" as const,
      label: { kind: "source" as const, name: object.name, channel: "motion" as const },
      sourceId: object.id,
      channel: "motion" as const,
      points: ordered(motionPoints),
    }];
  });
}

export function groupStageTimelineTracks(
  projection: StageTimelineProjection,
): readonly StageTimelineTrackGroup[] {
  const groups: StageTimelineTrackGroup[] = [];
  const sourceTracks = new Map<string, StageTimelineTrack[]>();
  const sourceMeta = new Map<
    string,
    { kind: "camera" | "object"; sourceId: string; name: string }
  >();

  for (const track of projection.tracks) {
    if (track.kind === "shots") {
      if (!groups.some((group) => group.kind === "shots")) {
        groups.push({
          id: "shots",
          kind: "shots",
          label: { kind: "shots" },
          tracks: [track],
        });
      }
      continue;
    }
    if (!track.sourceId || track.label.kind === "shots") continue;
    const sourceId = track.sourceId;
    const key = `${track.kind}:${sourceId}`;
    const tracks = sourceTracks.get(key) ?? [];
    tracks.push(track);
    sourceTracks.set(key, tracks);
    sourceMeta.set(key, {
      kind: track.kind === "camera-channel" ? "camera" : "object",
      sourceId,
      name: track.label.name,
    });
  }

  for (const [key, tracks] of sourceTracks) {
    const meta = sourceMeta.get(key);
    if (!meta) continue;
    groups.push({
      id: `${meta.kind}:${meta.sourceId}`,
      kind: meta.kind,
      label: {
        kind: "source",
        sourceId: meta.sourceId,
        name: meta.name,
      },
      sourceId: meta.sourceId,
      tracks,
    });
  }
  return groups;
}

/**
 * Projects the directly interpolated spans in a track. Keyframe tracks use
 * adjacent keyframes, motion tracks use boundary pairs, and Storyboard tracks
 * expose the identity-bearing intervals projected from their persisted blocks.
 */
export function stageTimelineIntervals(
  track: StageTimelineTrack,
): readonly StageTimelineInterval[] {
  if (track.kind === "shots") return track.intervals ?? [];
  const keyframes = track.points.filter((point) => point.kind === "keyframe");
  if (keyframes.length >= 2) {
    return keyframes.flatMap((start, index) => {
      const end = keyframes[index + 1];
      return end
        ? [{
            id: `${track.id}:interval:${start.id}:${end.id}`,
            start,
            end,
          }]
        : [];
    });
  }
  const boundaries = track.points.filter((point) => point.kind === "boundary");
  return boundaries.flatMap((start, index) => {
    if (index % 2 !== 0) return [];
    const end = boundaries[index + 1];
    return end
      ? [{
          id: `${track.id}:interval:${start.id}:${end.id}`,
          start,
          end,
        }]
      : [];
  });
}

const RULER_MAJOR_STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30, 60] as const;

export function stageTimelineRuler(duration: number): StageTimelineRuler {
  const boundedDuration = Math.max(
    0,
    Number.isFinite(duration) ? duration : 0,
  );
  const targetMajorStep = boundedDuration / 24;
  const majorStep =
    RULER_MAJOR_STEPS.find((step) => step >= targetMajorStep) ??
    RULER_MAJOR_STEPS.at(-1)!;
  const minorStep = majorStep / 5;
  const tickCount = Math.ceil(boundedDuration / minorStep);
  const ticks: StageTimelineRulerTick[] = [];

  for (let index = 0; index <= tickCount; index += 1) {
    const time = Number(
      Math.min(index * minorStep, boundedDuration).toFixed(6),
    );
    if (ticks.at(-1)?.time === time) continue;
    const isMajor =
      Math.abs(time / majorStep - Math.round(time / majorStep)) < 0.000001;
    ticks.push({
      time,
      kind: isMajor || time === boundedDuration ? "major" : "minor",
    });
  }

  return { majorStep, minorStep, ticks };
}

export function projectStageTimeline(stage: LocalStageDocument): StageTimelineProjection {
  const shotIntervals = [...stage.shots]
    .sort((left, right) => left.start - right.start || left.id.localeCompare(right.id))
    .map((shot) => ({
      id: shot.id,
      cameraId: shot.cameraId,
      duration: shot.duration,
      start: point(`${shot.id}:start`, shot.start, "boundary", shot.id),
      end: point(
        `${shot.id}:end`,
        shot.start + shot.duration,
        "boundary",
        shot.id,
      ),
    }));
  const shotPoints = shotIntervals.flatMap((interval) => [
    interval.start,
    interval.end,
  ]);
  return {
    duration: stage.duration,
    fps: stage.fps,
    tracks: [
      {
        id: "shots",
        kind: "shots",
        label: { kind: "shots" },
        points: ordered(shotPoints),
        intervals: shotIntervals,
      },
      ...cameraTracks(stage),
      ...objectTracks(stage),
    ],
  };
}

export function snapStageTimelineTime(
  stage: LocalStageDocument,
  time: number,
  options: StageTimelineSnapOptions = {},
): number {
  const at = clampTime(stage, time);
  const candidates: number[] = [];
  if (options.includeFrames !== false) candidates.push(stageFrameToTime(stage, stageTimeToFrame(stage, at)));
  if (options.includeKeyframes !== false || options.includeShotBoundaries !== false) {
    if (options.includeShotBoundaries !== false) {
      candidates.push(...stage.shots.flatMap((shot) => [shot.start, shot.start + shot.duration]));
    }
    if (options.includeKeyframes !== false) {
      for (const camera of stage.cameras) {
        const channels = cameraChannelsOf(camera);
        const channelFrames = [
          channels.position,
          channels.target,
          channels.roll,
          channels.focalLength,
        ];
        candidates.push(...channelFrames.flatMap((frames) => frames.map((frame) => frame.time)));
      }
      for (const object of stage.objects) {
        candidates.push(...object.keyframes.map((frame) => frame.time));
        candidates.push(...object.motionClips.flatMap((clip) => [clip.start, clip.start + clip.duration]));
      }
    }
  }
  const tolerance = options.tolerance ?? 0.5 / stage.fps;
  const nearest = candidates
    .map((candidate) => ({ candidate, distance: Math.abs(candidate - at) }))
    .filter((item) => item.distance <= tolerance)
    .sort((a, b) => a.distance - b.distance || a.candidate - b.candidate)[0];
  return nearest?.candidate ?? at;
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
    return parseLocalStageValue({
      ...stage,
      cameras: stage.cameras.map((camera) => {
        if (camera.id !== target.sourceId) return camera;
        const channels = cameraChannelsOf(camera);
        return {
          ...camera,
          channels: {
            ...channels,
            [target.channel]: channels[target.channel].map((frame) =>
              frame.id === target.startPointId ? { ...frame, transition } : frame,
            ),
          },
        };
      }),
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

/** Add one explicit channel keyframe without changing sibling channels. */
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
  const keyedFrames = object.keyframes.some((frame) => frame.keyedChannels)
    ? object.keyframes
    : object.keyframes.map((frame) => ({
        ...frame,
        keyedChannels: ["position", "rotation", "scale"] as ("position" | "rotation" | "scale")[],
      }));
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
  const nextStart = object.motionClips
    .filter((clip) => clip.start > at)
    .map((clip) => clip.start)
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
  patch: { start?: number; duration?: number },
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
        ? { ...clip, start, duration }
        : candidate),
    }),
  });
}

/** Remove one projected channel point while retaining sibling channels. */
export function removeStageTimelineKeyframe(
  stage: LocalStageDocument,
  target: StageTimelineKeyframeTarget,
): LocalStageDocument {
  if (target.kind === "camera") {
    return parseLocalStageValue({
      ...stage,
      cameras: stage.cameras.map((camera) => {
        if (camera.id !== target.sourceId) return camera;
        const channels = cameraChannelsOf(camera);
        return {
          ...camera,
          channels: {
            ...channels,
            [target.channel]: channels[target.channel].filter(
              (frame) => frame.id !== target.pointId,
            ),
          },
        };
      }),
    });
  }
  return parseLocalStageValue({
    ...stage,
    objects: stage.objects.map((object) => {
      if (object.id !== target.sourceId) return object;
      // Locked subjects refuse keyframe edits on every other authoring path;
      // removing a channel keyframe is the same class of mutation.
      if (object.locked) return object;
      const base = object[target.channel];
      const keyedFrames = object.keyframes.some((frame) => frame.keyedChannels)
        ? object.keyframes
        : object.keyframes.map((frame) => ({
            ...frame,
            keyedChannels: ["position", "rotation", "scale"] as ("position" | "rotation" | "scale")[],
          }));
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
