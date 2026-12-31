import {
  cameraChannelsFromKeyframes, cameraChannelsOf,
  channelAt, mixFov, mixRoll, mixVector, sampleStageCameraRigPose,
  sampleStageSpatialChannel,
} from "./stageCameraSampling.ts";
import { cameraMoveControlledChannels, type CameraMoveClip } from "./stageCameraMoveSampling.ts";
export { transitionProgress, sampleStageCameraRigPose } from "./stageCameraSampling.ts";
import {
  normalizeStoryboardTime, storyboardBlockEnd,
} from "./stageStoryboardRules.ts";

export { normalizeStoryboardTime } from "./stageStoryboardRules.ts";

import type { Translate } from "../../i18n/I18nProvider.tsx";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";
import { type StageMotion } from "./stageMotion.ts";
import type { AssetRef } from "../../contracts/generated.ts";

import {
  STAGE_RATIOS, defaultStageCamera, defaultStageEnvironment, defaultStageLights,
  finite, record, vector, parseTransform, sameAsset, sameVector,
  parseLocalStageValue as readStage, parseImportedStageValue as readImportedStage,
  type StageCamera as ProjectCamera, type StageObject as ProjectObject,
  type StageEnvironment, type StageLight, type StageShot, type StageTransform,
  type Vector3Value,
} from "./stageDocument.ts";
export {
  sameAsset as sameStageAsset, STAGE_RATIOS, probeStageAsset, STAGE_ASSET_MAX_BYTES, defaultStageCamera,
  type StageAssetFormat, type StageAssetRole, type StageEnvironment,
  type StageEnvironmentPreset, type StageLight, type StageLightId,
  type StageMotionClip, type StageShot, type StageTransform, type Vector3Value,
} from "./stageDocument.ts";

export interface StageBezierTransition {
  kind: "bezier";
  controlPoints: [number, number, number, number];
}
export type StageTransition = { kind: "linear" } | StageBezierTransition;
export type StageTransformTransitions = Partial<
  Record<"position" | "rotation" | "scale", StageBezierTransition>
>;
export type StageTransformChannel = "position" | "rotation" | "scale";
export interface StageTransformFrame {
  id: string;
  time: number;
  value: StageTransform;
  keyedChannels?: StageTransformChannel[];
  transitions?: StageTransformTransitions;
}
export interface StageObject extends Omit<ProjectObject, "kind" | "keyframes"> {
  kind: ProjectObject["kind"];
  keyframes: StageTransformFrame[];
}
export interface StageCamera extends ProjectCamera {
  roll?: number;
}
export type StageCameraEndpointKind = "camera" | "viewpoint";
export interface StageCameraEndpoint {
  id: string;
  cameraId: string;
  kind: StageCameraEndpointKind;
  position: Vector3Value;
}
export interface StageCameraVectorFrame {
  id: string;
  time: number;
  value: Vector3Value;
  holdIncoming?: boolean;
  manualBoundary?: boolean;
  transition?: StageBezierTransition;
}
export interface StageCameraNumberFrame {
  id: string;
  time: number;
  value: number;
  holdIncoming?: boolean;
  manualBoundary?: boolean;
  transition?: StageBezierTransition;
}
export interface StageCameraChannels {
  position: StageCameraVectorFrame[];
  target: StageCameraVectorFrame[];
  roll: StageCameraNumberFrame[];
  focalLength: StageCameraNumberFrame[];
}
export interface StageCameraRig {
  moveClips?: CameraMoveClip[];
  id: string;
  name: string;
  aspectRatio?: (typeof STAGE_RATIOS)[number];
  pose: StageCamera;
  channels?: StageCameraChannels;
  keyframes: { id: string; time: number; value: StageCamera }[];
}
export const STAGE_FPS = [24, 25, 30, 50, 60] as const;

export interface LocalStageDocument {
  format: "opendirector-local-stage";
  version: 2;
  background: string;
  grid: boolean;
  duration: number;
  fps: (typeof STAGE_FPS)[number];
  aspectRatio: (typeof STAGE_RATIOS)[number];
  cameras: StageCameraRig[];
  activeCameraId: string;
  cameraSource: "camera" | "storyboard";
  shots: StageShot[];
  objects: StageObject[];
  environment: StageEnvironment;
  lights: StageLight[];
}
export interface StageSampleObject extends StageObject {
  motion?: StageMotion;
  motionTime: number;
}
export interface StageSample {
  camera: StageCamera;
  cameraId: string;
  objects: StageSampleObject[];
}

function parseCamera(
  v: unknown,
  t: Translate = defaultTranslate,
): StageCamera {
  if (
    !record(v) ||
    !vector(v.position) ||
    !vector(v.target) ||
    !finite(v.fov) ||
    v.fov <= 0 ||
    v.fov >= 180 ||
    sameVector(v.position, v.target) ||
    (v.roll !== undefined &&
      (!finite(v.roll) || Math.abs(v.roll) > Math.PI))
  )
    throw new Error(t("editors.stage.error.invalidCamera"));
  return {
    position: { ...v.position },
    target: { ...v.target },
    fov: v.fov,
    ...(v.roll !== undefined && v.roll !== 0 ? { roll: v.roll } : {}),
  };
}

function cameraKeyframesFromChannels(
  pose: StageCamera,
  channels: StageCameraChannels,
): { id: string; time: number; value: StageCamera }[] {
  const times = [...new Set([
    ...channels.position.map((f) => f.time),
    ...channels.target.map((f) => f.time),
    ...channels.roll.map((f) => f.time),
    ...channels.focalLength.map((f) => f.time),
  ])].sort((a, b) => a - b);
  return times.map((time, index) => ({
    id: channels.position.find((f) => f.time === time)?.id ?? `camera-channel-${index}`,
    time,
    value: {
      position: sampleStageSpatialChannel(channels.position, pose.position, time),
      target: sampleStageSpatialChannel(channels.target, pose.target, time),
      fov: channelAt(pose.fov, channels.focalLength, time, mixFov),
      ...(channelAt(pose.roll ?? 0, channels.roll, time, mixRoll)
        ? { roll: channelAt(pose.roll ?? 0, channels.roll, time, mixRoll) }
        : {}),
    },
  }));
}
const LEGACY_DEFAULT_PERSON_NAMES = new Set([
  "\u4eba\u7269 1",
  "\u4eba\u72691",
  "Person 1",
]);

const LEGACY_DEFAULT_PERSON_COLOR = "#a09af9";

export function normalizeLegacyDefaultPersonName(
  stage: LocalStageDocument,
  defaultName: string,
): LocalStageDocument {
  const index = stage.objects.findIndex((object) => object.kind === "person");
  const person = index >= 0 ? stage.objects[index] : undefined;
  if (
    !person ||
    person.name === defaultName ||
    person.color !== LEGACY_DEFAULT_PERSON_COLOR ||
    !LEGACY_DEFAULT_PERSON_NAMES.has(person.name)
  )
    return stage;
  return {
    ...stage,
    objects: stage.objects.map((object, objectIndex) =>
      objectIndex === index ? { ...object, name: defaultName } : object,
    ),
  };
}

export function createLocalStage(
  t: Translate = defaultTranslate,
): LocalStageDocument {
  return {
    format: "opendirector-local-stage",
    version: 2,
    background: "#151923",
    grid: true,
    duration: 6,
    fps: 30,
    aspectRatio: "16:9",
    cameras: [
      {
        id: "camera-1",
        name: t("editors.stage.defaultCameraName"),
        aspectRatio: "16:9",
        pose: defaultStageCamera(),
        channels: cameraChannelsFromKeyframes([]),
        keyframes: [],
      },
    ],
    activeCameraId: "camera-1",
    cameraSource: "camera",
    shots: [],
    objects: [],
    environment: defaultStageEnvironment(),
    lights: defaultStageLights(),
  };
}
export function stageWithCamera(
  stage: LocalStageDocument,
  camera: StageCameraRig,
): LocalStageDocument {
  return parseLocalStageValue({
    ...stage,
    activeCameraId: camera.id,
    cameras: [...stage.cameras, camera],
  });
}
function consoleStage(stage: ReturnType<typeof readStage>): LocalStageDocument {
  return {
    ...stage,
    fps: 30,
    cameras: stage.cameras.map(camera => ({
      ...camera,
      aspectRatio: stage.aspectRatio,
      channels: cameraChannelsFromKeyframes(camera.keyframes),
    })),
  };
}

export function parseImportedStageValue(input: unknown, t: Translate = defaultTranslate, projectId?: string) {
  return consoleStage(readImportedStage(input, t, projectId));
}

export function parseLocalStageValue(input: LocalStageDocument, t: Translate = defaultTranslate, projectId?: string) {
  const cameras = input.cameras.map(camera => camera.channels
    ? { ...camera, keyframes: cameraKeyframesFromChannels(camera.pose, camera.channels) }
    : camera);
  return consoleStage(readStage({ ...input, cameras }, t, projectId));
}

const closeVector = (a: Vector3Value, b: Vector3Value) =>
  Math.abs(a.x - b.x) < 1e-9 &&
  Math.abs(a.y - b.y) < 1e-9 &&
  Math.abs(a.z - b.z) < 1e-9;
const sameTransform = (a: StageTransform, b: StageTransform) =>
  closeVector(a.position, b.position) &&
  closeVector(a.rotation, b.rotation) &&
  closeVector(a.scale, b.scale);
const sameCamera = (a: StageCamera, b: StageCamera) =>
  closeVector(a.position, b.position) &&
  closeVector(a.target, b.target) &&
  Math.abs(a.fov - b.fov) < 1e-9 &&
  (a.roll ?? 0) === (b.roll ?? 0);
const sameCameraChannels = (a: StageCameraChannels, b: StageCameraChannels) =>
  sameFrames(a.position, b.position, sameVector) &&
  sameFrames(a.target, b.target, sameVector) &&
  sameFrames(a.roll, b.roll, (x, y) => Math.abs(x - y) < 1e-9) &&
  sameFrames(a.focalLength, b.focalLength, (x, y) => Math.abs(x - y) < 1e-9);
const sameFrames = <T>(
  a: ({ id: string; time: number; value: T; keyedChannels?: StageTransformChannel[]; manualBoundary?: boolean; holdIncoming?: boolean; transition?: StageBezierTransition; transitions?: StageTransformTransitions })[],
  b: ({ id: string; time: number; value: T; keyedChannels?: StageTransformChannel[]; manualBoundary?: boolean; holdIncoming?: boolean; transition?: StageBezierTransition; transitions?: StageTransformTransitions })[],
  same: (a: T, b: T) => boolean,
) =>
  a.length === b.length &&
  a.every(
    (f, i) =>
      f.id === b[i]!.id && f.time === b[i]!.time && same(f.value, b[i]!.value) &&
      (f.keyedChannels ?? []).join("\u0000") === (b[i]!.keyedChannels ?? []).join("\u0000") &&
      !!f.manualBoundary === !!b[i]!.manualBoundary && !!f.holdIncoming === !!b[i]!.holdIncoming &&
      sameTransition(f.transition, b[i]!.transition) &&
      sameTransformTransitions(f.transitions, b[i]!.transitions),
  );
function sameCameraMoves(a: readonly CameraMoveClip[], b: readonly CameraMoveClip[]): boolean {
  return a.length === b.length && a.every((clip, index) => {
    const other = b[index]!;
    return clip.id === other.id && clip.name === other.name &&
      clip.presetId === other.presetId && clip.algorithmVersion === other.algorithmVersion &&
      clip.start === other.start && clip.duration === other.duration &&
      (clip.parameters.center === undefined ? other.parameters.center === undefined : other.parameters.center !== undefined && sameVector(clip.parameters.center, other.parameters.center)) &&
      (clip.parameters.anchor === undefined ? other.parameters.anchor === undefined : other.parameters.anchor !== undefined && sameVector(clip.parameters.anchor,other.parameters.anchor)) &&
      clip.parameters.angle === other.parameters.angle &&
      clip.parameters.tiltDirection === other.parameters.tiltDirection &&
      clip.parameters.orbitDirection === other.parameters.orbitDirection &&
      clip.parameters.sweep === other.parameters.sweep &&
      clip.parameters.distance === other.parameters.distance &&
      clip.parameters.direction === other.parameters.direction &&
      clip.parameters.viewingPolicy === other.parameters.viewingPolicy &&
      sameCamera(clip.startingPose, other.startingPose);
  });
}
export function sameLocalStage(
  a: LocalStageDocument | undefined,
  b: LocalStageDocument | undefined,
): boolean {
  return (
    a === b ||
    (!!a &&
      !!b &&
      a.background === b.background &&
      a.grid === b.grid &&
      a.duration === b.duration &&
      a.fps === b.fps &&
      a.aspectRatio === b.aspectRatio &&
      a.activeCameraId === b.activeCameraId &&
      a.cameraSource === b.cameraSource &&
      a.environment.preset === b.environment.preset &&
      a.environment.groundColor === b.environment.groundColor &&
      a.environment.groundVisible === b.environment.groundVisible &&
      a.environment.exposure === b.environment.exposure &&
      sameAsset(a.environment.backgroundAsset ?? undefined, b.environment.backgroundAsset ?? undefined) &&
      a.lights.length === b.lights.length &&
      a.lights.every((light, i) => {
        const other = b.lights[i]!;
        return light.id === other.id && light.color === other.color &&
          light.intensity === other.intensity && light.castShadow === other.castShadow &&
          sameVector(light.position, other.position);
      }) &&
      a.objects.length === b.objects.length &&
      a.objects.every((o, i) => {
        const p = b.objects[i]!;
        return (
          o.id === p.id &&
          o.name === p.name &&
          o.kind === p.kind &&
          o.color === p.color &&
          o.visible === p.visible &&
          o.locked === p.locked &&
          o.opacity === p.opacity &&
          sameAsset(o.asset, p.asset) &&
          o.role === p.role &&
          o.format === p.format &&
          o.hasAnimation === p.hasAnimation &&
          (o.animationNames ?? []).join("\u0000") ===
            (p.animationNames ?? []).join("\u0000") &&
          sameTransform(o, p) &&
          sameFrames(o.keyframes, p.keyframes, sameTransform) &&
          o.motionClips.length === p.motionClips.length &&
          o.motionClips.every((c, j) => {
            const d = p.motionClips[j]!;
            return (
              c.id === d.id &&
              c.start === d.start &&
              c.duration === d.duration &&
              c.motion.preset === d.motion.preset &&
              c.motion.amount === d.motion.amount &&
              c.motion.speed === d.motion.speed
            );
          })
        );
      }) &&
      a.cameras.length === b.cameras.length &&
      a.cameras.every((c, i) => {
        const d = b.cameras[i]!;
        return (
          c.id === d.id &&
          c.name === d.name &&
          (c.aspectRatio ?? a.aspectRatio) === (d.aspectRatio ?? b.aspectRatio) &&
          sameCamera(c.pose, d.pose) &&
          sameCameraChannels(cameraChannelsOf(c), cameraChannelsOf(d)) &&
          sameCameraMoves(c.moveClips ?? [], d.moveClips ?? []) &&
          sameFrames(c.keyframes, d.keyframes, sameCamera)
        );
      }) &&
      a.shots.length === b.shots.length &&
      a.shots.every((s, i) => {
        const t = b.shots[i]!;
        return (
          s.id === t.id &&
          s.cameraId === t.cameraId &&
          s.start === t.start &&
          s.duration === t.duration
        );
      }))
  );
}
const sameTransition = (a: StageBezierTransition | undefined, b: StageBezierTransition | undefined) =>
  a === b || (!!a && !!b && a.controlPoints.every((value, index) => value === b.controlPoints[index]));
const sameTransformTransitions = (a: StageTransformTransitions | undefined, b: StageTransformTransitions | undefined) =>
  (["position", "rotation", "scale"] as const).every((channel) => sameTransition(a?.[channel], b?.[channel]));
export function sampleStageCamera(
  stage: LocalStageDocument,
  id: string,
  time: number,
  t: Translate = defaultTranslate,
): StageCamera {
  const c = stage.cameras.find((c) => c.id === id);
  if (!c) throw new Error(t("editors.stage.error.cameraMissing"));
  return sampleStageCameraRigPose(c,time);
}
export function stageCameraEndpointId(
  cameraId: string,
  kind: StageCameraEndpointKind,
): string {
  return `${cameraId}:${kind}`;
}
export function sampleStageCameraEndpoint(
  stage: LocalStageDocument,
  cameraId: string,
  kind: StageCameraEndpointKind,
  time: number,
  t: Translate = defaultTranslate,
): StageCameraEndpoint {
  const pose = sampleStageCamera(stage, cameraId, time, t);
  return {
    id: stageCameraEndpointId(cameraId, kind),
    cameraId,
    kind,
    position: kind === "camera" ? { ...pose.position } : { ...pose.target },
  };
}
export function editStageCameraEndpointAt(
  stage: LocalStageDocument,
  cameraId: string,
  kind: StageCameraEndpointKind,
  time: number,
  position: Vector3Value,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  return editStageCameraAt(
    stage,
    cameraId,
    time,
    kind === "camera" ? { position } : { target: position },
    t,
  );
}

export function stageStoryboardBlockAt(
  stage: LocalStageDocument,
  time: number,
): StageShot | null {
  const owning = stage.shots.find((shot) => {
    const [start, end] = blockRange(shot);
    return time >= start && time < end;
  });
  if (owning) return owning;
  const last = stage.shots.at(-1);
  return last && time === blockRange(last)[1] ? last : null;
}
const blockRange = (shot: StageShot): readonly [number, number] => {
  const start = normalizeStoryboardTime(shot.start);
  return [start, storyboardBlockEnd(shot)];
};
export type StagePreviewSource =
  | { kind: "storyboard" }
  | { kind: "camera"; cameraId: string };
export function stagePreviewCameraId(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  time: number,
): string | null {
  const resolved = resolveStagePreviewSource(stage, source);
  const exists = (cameraId: string) =>
    stage.cameras.some((camera) => camera.id === cameraId);
  if (resolved.kind === "camera") return exists(resolved.cameraId) ? resolved.cameraId : null;
  const last = stage.shots.at(-1);
  const held =
    last && time > blockRange(last)[1] ? last : null;
  const block = stageStoryboardBlockAt(stage, time) ?? held;
  return block && exists(block.cameraId) ? block.cameraId : null;
}
export function resolveStagePreviewSource(
  stage: LocalStageDocument,
  source: StagePreviewSource,
): StagePreviewSource {
  const usable =
    source.kind === "storyboard"
      ? stage.shots.length > 0
      : stage.cameras.some((camera) => camera.id === source.cameraId);
  if (usable) return source;
  const first = stage.cameras[0];
  return first ? { kind: "camera", cameraId: first.id } : source;
}
export function storedStagePreviewSource(
  stage: LocalStageDocument,
): StagePreviewSource {
  return stage.cameraSource === "storyboard"
    ? { kind: "storyboard" }
    : { kind: "camera", cameraId: stage.activeCameraId };
}
function objectChannelFrames(frames: StageTransformFrame[], name: StageTransformChannel) {
  const keyed = frames.some((frame) => frame.keyedChannels);
  return frames
    .filter((frame) => !keyed || frame.keyedChannels?.includes(name))
    .map(({ time, value, transitions }) => ({ time, value: value[name], transition: transitions?.[name] }));
}

export function stageMotionPath({ position, keyframes }: StageObject, duration: number) {
  const first = keyframes[0]?.value.position;
  if (!first || keyframes.every((frame) => sameVector(first, frame.value.position))) return [];
  const frames = objectChannelFrames(keyframes, "position");
  return Array.from({ length: 41 }, (_, step) =>
    channelAt(position, frames, Math.min(duration, (duration * step) / 40), mixVector),
  );
}

const sampleStageObjects = (
  stage: LocalStageDocument,
  at: number,
): StageSampleObject[] =>
  stage.objects.map((o) => {
    const channel = (name: StageTransformChannel) =>
      channelAt(o[name], objectChannelFrames(o.keyframes, name), at, mixVector);
    const clip = o.motionClips.find(
      (c) =>
        at >= c.start &&
        (at < c.start + c.duration ||
          (at === stage.duration && at === c.start + c.duration)),
    );
    return {
      ...o,
      position: channel("position"),
      rotation: channel("rotation"),
      scale: channel("scale"),
      motion: clip?.motion,
      motionTime: clip ? at - clip.start : 0,
    };
  });
export function sampleStage(
  stage: LocalStageDocument,
  time: number,
): StageSample {
  const at = Math.max(0, Math.min(stage.duration, time));
  const shot = stage.cameraSource === "storyboard" ? stageStoryboardBlockAt(stage, at) : null;
  const cameraId = shot?.cameraId ?? stage.activeCameraId;
  return {
    cameraId,
    camera: sampleStageCamera(stage, cameraId, at),
    objects: sampleStageObjects(stage, at),
  };
}
export function stagePreviewFrameTime(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  time: number,
): number {
  const at = Math.max(0, Math.min(stage.duration, time));
  const last = source.kind === "storyboard" ? stage.shots.at(-1) : undefined;
  return last ? Math.min(at, blockRange(last)[1]) : at;
}

export function sampleStagePreview(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  time: number,
  t: Translate = defaultTranslate,
): StageSample {
  return sampleStageEditingViewport(stage, source, stagePreviewFrameTime(stage, source, time), t);
}

export function sampleStageEditingViewport(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  time: number,
  t: Translate = defaultTranslate,
): StageSample {
  const at = Math.max(0, Math.min(stage.duration, time));
  const cameraId = stagePreviewCameraId(stage, source, at);
  if (cameraId === null) throw new Error(t("editors.stage.error.cameraMissing"));
  return {
    cameraId,
    camera: sampleStageCamera(stage, cameraId, at, t),
    objects: sampleStageObjects(stage, at),
  };
}
export function clampTime(stage: LocalStageDocument, time: number): number {
  return Math.max(0, Math.min(stage.duration, Number.isFinite(time) ? time : 0));
}
export function stageFrameToTime(stage: LocalStageDocument, frame: number): number {
  const lastFrame = Math.max(0, Math.round(stage.duration * stage.fps));
  const requested = Number.isFinite(frame) ? Math.round(frame) : 0;
  const bounded = Math.max(0, Math.min(lastFrame, requested));
  return Math.min(stage.duration, bounded / stage.fps);
}
export function stageTimeToFrame(stage: LocalStageDocument, time: number): number {
  return Math.round(clampTime(stage, time) * stage.fps);
}
export function snapStageTime(stage: LocalStageDocument, time: number): number {
  const lastFrame = Math.floor(stage.duration * stage.fps) / stage.fps;
  return Math.min(stageFrameToTime(stage, stageTimeToFrame(stage, time)), lastFrame);
}
export function putStageFrame<F extends { id: string; time: number; value: unknown }>(
  frames: readonly F[],
  time: number,
  value: F["value"],
): F[] {
  const existing = frames.find((frame) => Math.abs(frame.time - time) < 1e-9);
  return [
    ...frames.filter((frame) => Math.abs(frame.time - time) >= 1e-9),
    {
      ...existing,
      id: existing?.id ?? crypto.randomUUID(),
      time,
      value: structuredClone(value),
    } as F,
  ].sort((a, b) => a.time - b.time);
}
function authorFrame<T>(
  frames: { id: string; time: number; value: T }[],
  time: number,
  value: T,
  base: T,
) {
  return putStageFrame(
    !frames.length && time > 0
      ? putStageFrame<{ id: string; time: number; value: T }>([], 0, base)
      : frames,
    time,
    value,
  );
}
function authorTransformFrame(
  frames: StageTransformFrame[],
  time: number,
  value: StageTransform,
  base: StageTransform,
  channels: StageTransformChannel[],
): StageTransformFrame[] {
  const normalized = frames.some((frame) => frame.keyedChannels)
    ? frames
    : frames.map((frame) => ({
        ...frame,
        keyedChannels: ["position", "rotation", "scale"] as StageTransformChannel[],
      }));
  const missing = channels.filter((channel) =>
    !normalized.some((frame) => frame.keyedChannels?.includes(channel)));
  let opening: StageTransformFrame[] = normalized;
  if (time > 0 && missing.length) {
    const first = normalized.find((frame) => Math.abs(frame.time) < 1e-9);
    const initial = { ...(first?.value ?? base) };
    for (const channel of missing) initial[channel] = base[channel];
    opening = putStageFrame<StageTransformFrame>(normalized, 0, initial).map((frame) =>
      frame.time === 0
        ? { ...frame, keyedChannels: [...(frame.keyedChannels ?? []), ...missing] }
        : frame);
  }
  const next = putStageFrame(opening, time, value);
  return next.map((frame) => frame.time === time
    ? { ...frame, keyedChannels: [...new Set([...(frame.keyedChannels ?? []), ...channels])] }
    : frame);
}
export function editStageObjectAt(
  stage: LocalStageDocument,
  id: string,
  time: number,
  patch: Partial<StageObject>,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  const at = snapStageTime(stage, time);
  const pose = sampleStage(stage, at).objects.find((o) => o.id === id);
  if (!pose || pose.locked) return stage;
  const transform = parseTransform({ ...pose, ...patch }, t);
  const {
    position: _position,
    rotation: _rotation,
    scale: _scale,
    ...metadata
  } = patch;
  const changesTransform =
    !!(patch.position || patch.rotation || patch.scale) &&
    !sameTransform(pose, transform);
  const changedChannels = (["position", "rotation", "scale"] as const).filter(
    (channel) => patch[channel] && !sameVector(pose[channel], transform[channel]),
  );
  return parseLocalStageValue(
    {
      ...stage,
      objects: stage.objects.map((o) =>
        o.id !== id
          ? o
          : {
              ...o,
              ...metadata,
              ...(changesTransform ? transform : {}),
              keyframes: changesTransform
                ? authorTransformFrame(o.keyframes, at, transform, parseTransform(o, t), changedChannels)
                : o.keyframes,
            },
      ),
    },
    t,
  );
}
export function transformStageObject(stage: LocalStageDocument, id: string, time: number, pose: StageTransform) {
  const item = stage.objects.find(object => object.id === id);
  if (!item || item.locked) return stage;
  return item.keyframes.length
    ? editStageObjectAt(stage, id, time, pose)
    : editStageObjectPlacement(stage, id, pose);
}

export function editStageObjectPlacement(
  stage: LocalStageDocument,
  id: string,
  transform: StageTransform,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  const value = parseTransform(transform, t);
  if (!stage.objects.some((o) => o.id === id && !o.locked)) return stage;
  return parseLocalStageValue(
    {
      ...stage,
      objects: stage.objects.map((o) => (o.id === id ? { ...o, ...value } : o)),
    },
    t,
  );
}
export function editStageCameraAt(
  stage: LocalStageDocument,
  id: string,
  time: number,
  patch: Partial<StageCamera>,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  const at = snapStageTime(stage, time);
  const current = sampleStageCamera(stage, id, at, t);
  const pose = parseCamera({ ...current, ...patch }, t);
  if (sameCamera(current, pose)) return stage;
  const rig = stage.cameras.find((camera) => camera.id === id)!;
  const owned = new Set((rig.moveClips ?? []).flatMap(cameraMoveControlledChannels));
  if (rig.moveClips?.some(clip=>at>=clip.start && at<clip.start+clip.duration && cameraMoveControlledChannels(clip).includes("focalLength")) && Math.abs(current.fov-pose.fov)>1e-9) throw new Error(t("cameraMove.animation"));
  if (
    rig.moveClips?.some(clip => at>=clip.start && at<clip.start+clip.duration && cameraMoveControlledChannels(clip).filter((channel): channel is "position" | "target" => channel === "position" || channel === "target").some(channel => !sameVector(current[channel], pose[channel])))
  )
    throw new Error(t("cameraMove.animation"));
  return parseLocalStageValue(
    {
      ...stage,
      cameras: stage.cameras.map((c) =>
        c.id !== id
          ? c
          : {
              ...c,
              pose: {
                ...c.pose,
                ...(!sameVector(current.position, pose.position) && !owned.has("position") && { position: pose.position }),
                ...(!sameVector(current.target, pose.target) && !owned.has("target") && { target: pose.target }),
                ...(current.fov !== pose.fov && !owned.has("focalLength") && { fov: pose.fov }),
                ...((current.roll ?? 0) !== (pose.roll ?? 0) && !owned.has("roll") && { roll: pose.roll ?? 0 }),
              },
              channels: {
                position: sameVector(current.position, pose.position)
                  ? cameraChannelsOf(c).position
                  : authorFrame(
                      cameraChannelsOf(c).position,
                      at,
                      pose.position,
                      c.pose.position,
                    ),
                target: sameVector(current.target, pose.target)
                  ? cameraChannelsOf(c).target
                  : authorFrame(
                      cameraChannelsOf(c).target,
                      at,
                      pose.target,
                      c.pose.target,
                    ),
                roll:
                  (current.roll ?? 0) === (pose.roll ?? 0)
                    ? cameraChannelsOf(c).roll
                    : authorFrame(
                        cameraChannelsOf(c).roll,
                        at,
                        pose.roll ?? 0,
                        c.pose.roll ?? 0,
                      ),
                focalLength:
                  current.fov === pose.fov
                    ? cameraChannelsOf(c).focalLength
                    : authorFrame(
                        cameraChannelsOf(c).focalLength,
                        at,
                        pose.fov,
                        c.pose.fov,
                      ),
              },
            },
      ),
    },
    t,
  );
}
export function captureStagePreviewFrame(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  time: number,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  return captureFrameFor(
    stage,
    stagePreviewCameraId(stage, source, time),
    time,
    t,
  );
}
function captureFrameFor(
  stage: LocalStageDocument,
  cameraId: string | null,
  time: number,
  t: Translate,
): LocalStageDocument {
  const at = snapStageTime(stage, time);
  const pose = sampleStageObjects(stage, at);
  const camera =
    cameraId === null ? undefined : sampleStageCamera(stage, cameraId, at, t);
  return parseLocalStageValue(
    {
      ...stage,
      objects: stage.objects.map((o) => ({
        ...o,
        keyframes: o.locked
          ? o.keyframes
          : putStageFrame(
              o.keyframes,
              at,
              parseTransform(pose.find((p) => p.id === o.id)!, t),
            ).map((frame) =>
              frame.time === at || !frame.keyedChannels
                ? { ...frame, keyedChannels: ["position", "rotation", "scale"] }
                : frame,
            ),
      })),
      cameras: stage.cameras.map((c) =>
        c.id === cameraId && camera
          ? {
              ...c,
              channels: {
                position: putStageFrame(cameraChannelsOf(c).position, at, camera.position),
                target: putStageFrame(cameraChannelsOf(c).target, at, camera.target),
                roll: putStageFrame(cameraChannelsOf(c).roll, at, camera.roll ?? 0),
                focalLength: putStageFrame(cameraChannelsOf(c).focalLength, at, camera.fov),
              },
            }
          : c,
      ),
    },
    t,
  );
}
export function stageOutputSize(
  ratio: LocalStageDocument["aspectRatio"],
  longEdge = 1280,
): {
  width: number;
  height: number;
} {
  const [w, h] = ratio.split(":").map(Number);
  return {
    width: Math.round((longEdge * w!) / Math.max(w!, h!) / 2) * 2,
    height: Math.round((longEdge * h!) / Math.max(w!, h!) / 2) * 2,
  };
}
export function unregisteredStageAssets(
  stage: LocalStageDocument,
  isRegistered: (asset: AssetRef) => boolean,
): StageObject[] {
  return stage.objects.filter((object) => {
    const modelMissing =
      object.kind === "gltf" && object.asset && !isRegistered(object.asset);
    const thumbnailMissing =
      object.thumbnailAsset && !isRegistered(object.thumbnailAsset);
    return Boolean(modelMissing || thumbnailMissing);
  });
}
