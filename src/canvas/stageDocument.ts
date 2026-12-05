import {
  cameraMoveIssue,
  sampleCameraMove,
  cameraMoveControlledChannels,
  cameraMoveResumeTime,
  sampleCameraMoveUp,
  type CameraMoveClip,
} from "./stageCameraMoves.ts";
import {
  normalizeStoryboardTime, storyboardBlockEnd, stageStoryboardIssue,
  stageStoryboardIssueMessageKey, STORYBOARD_TIME_TOLERANCE,
} from "./stageStoryboardRules.ts";

export { normalizeStoryboardTime } from "./stageStoryboardRules.ts";

import type { Translate } from "../i18n/I18nProvider.tsx";
import { defaultTranslate } from "./assistantTranslate.ts";
import { parseStageMotion, type StageMotion } from "./stageMotion.ts";
import type { AssetRef } from "../contracts/generated.ts";

/** Local previsualization format. V1 is migrated here, never in consumers. */
export interface Vector3Value {
  x: number;
  y: number;
  z: number;
}
export interface StageTransform {
  position: Vector3Value;
  rotation: Vector3Value;
  scale: Vector3Value;
}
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
export interface StageMotionClip {
  id: string;
  start: number;
  duration: number;
  motion: StageMotion;
}
export type StageAssetRole = "character" | "scene";
export type StageAssetFormat = "glb" | "gltf";
export interface StageObject extends StageTransform {
  id: string;
  kind:
    | "person"
    | "box"
    | "sphere"
    | "gltf"
    | "cylinder"
    | "cone"
    | "pyramid"
    | "torus"
    | "plane"
    | "capsule"
    | "disk"
    | "arc"
    | "halfCylinder";
  name: string;
  color: string;
  visible: boolean;
  locked: boolean;
  opacity: number;
  keyframes: StageTransformFrame[];
  motionClips: StageMotionClip[];
  /** Registered asset identity. Omitted only while a local import is unsaved. */
  asset?: AssetRef;
  /** Browser URL used to reconstruct a preview; never sent to the backend. */
  source?: string;
  /** Registered PNG asset for the object-card thumbnail. */
  thumbnailAsset?: AssetRef;
  /** Unsaved PNG bytes; the backend turns these into thumbnailAsset on apply. */
  thumbnailCapture?: string;
  /** Browser URL projected from thumbnailAsset; never sent to the backend. */
  thumbnailSource?: string;
  role?: StageAssetRole;
  format?: StageAssetFormat;
  animationNames?: string[];
  hasAnimation?: boolean;
}
export interface StageCamera {
  position: Vector3Value;
  target: Vector3Value;
  fov: number;
  /** Roll around the view axis in radians; 0 is level. */
  roll?: number;
}
export type StageCameraEndpointKind = "camera" | "viewpoint";
export interface StageCameraEndpoint {
  /** Stable presentation identity derived from the owning camera rig. */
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
  up: StageCameraVectorFrame[];
  focalLength: StageCameraNumberFrame[];
}
export interface StageCameraRig {
  moveClips?: CameraMoveClip[];
  id: string;
  name: string;
  aspectRatio?: (typeof STAGE_RATIOS)[number];
  pose: StageCamera;
  /** Independent authoritative channels; keyframes remains a compatibility projection. */
  channels?: StageCameraChannels;
  keyframes: { id: string; time: number; value: StageCamera }[];
}
export interface StageShot {
  id: string;
  cameraId: string;
  start: number;
  duration: number;
}
export type StageEnvironmentPreset = "studio" | "warm-sunset" | "moonlit";
export interface StageEnvironment {
  preset: StageEnvironmentPreset;
  groundColor: string;
  groundVisible: boolean;
  exposure: number;
  backgroundAsset: AssetRef | null;
}
export type StageLightId = "hemisphere" | "key" | "fill";
export interface StageLight {
  id: StageLightId;
  color: string;
  intensity: number;
  position: Vector3Value;
  castShadow: boolean;
}
export const STAGE_RATIOS = [
  "16:9",
  "2.39:1",
  "9:16",
  "1:1",
  "4:3",
  "3:4",
] as const;
export const STAGE_FPS = [24, 25, 30, 50, 60] as const;
const isStageFps = (value: unknown): value is LocalStageDocument["fps"] =>
  STAGE_FPS.some((fps) => fps === value);
function hasExternalGltfResources(value: unknown) {
  if (!value || typeof value !== "object") return true;
  const document = value as {
    buffers?: unknown;
    images?: unknown;
  };
  return [document.buffers, document.images].some(
    (resources) =>
      Array.isArray(resources) &&
      resources.some(
        (resource) =>
          resource &&
          typeof resource === "object" &&
          "uri" in resource &&
          typeof resource.uri === "string" &&
          !resource.uri.startsWith("data:"),
      ),
  );
}
const isGltfDocument = (value: unknown) => {
  const asset = (value as { asset?: unknown })?.asset;
  return (
    !!value &&
    typeof value === "object" &&
    !!asset &&
    typeof asset === "object" &&
    "version" in asset
  );
};
export interface StageAssetProbe {
  format: StageAssetFormat;
  /** Whether the parsed document references external buffers or images. */
  external: boolean;
}
/**
 * Container and self-containment come from the actual bytes, matching the
 * backend probe. Returns "corrupt" when a GLB header is valid but its
 * embedded JSON chunk is missing, unparsable, or not a glTF document, and
 * undefined when the bytes are no stage model at all.
 */
export function probeStageAsset(
  buffer: ArrayBuffer,
): StageAssetProbe | "corrupt" | undefined {
  const bytes = new Uint8Array(buffer);
  const view = new DataView(buffer);
  const glbVersion = () => view.getUint32(4, true);
  const declaredLength = () => view.getUint32(8, true);
  const isGlbMagic =
    bytes.length >= 4 &&
    bytes[0] === 0x67 &&
    bytes[1] === 0x6c &&
    bytes[2] === 0x54 &&
    bytes[3] === 0x46;
  const isGlb =
    bytes.length >= 12 &&
    isGlbMagic &&
    glbVersion() === 2 &&
    declaredLength() >= 12 &&
    declaredLength() <= bytes.length;
  if (isGlbMagic && !isGlb) return undefined;
  if (isGlb) {
    let offset = 12;
    while (offset + 8 <= bytes.length) {
      const length = view.getUint32(offset, true);
      if (view.getUint32(offset + 4, true) === 0x4e4f534a) {
        try {
          const document: unknown = JSON.parse(
            new TextDecoder().decode(
              bytes.subarray(offset + 8, offset + 8 + length),
            ),
          );
          if (!isGltfDocument(document)) return "corrupt";
          return {
            format: "glb",
            external: hasExternalGltfResources(document),
          };
        } catch {
          return "corrupt";
        }
      }
      offset += 8 + length;
    }
    return "corrupt";
  }
  try {
    const document: unknown = JSON.parse(new TextDecoder().decode(bytes));
    if (!isGltfDocument(document)) return undefined;
    return {
      format: "gltf",
      external: hasExternalGltfResources(document),
    };
  } catch {
    return undefined;
  }
}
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
export const STAGE_ASSET_MAX_BYTES = 100 * 1024 * 1024;
const record = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const finite = (v: unknown): v is number =>
  typeof v === "number" && Number.isFinite(v);
const vector = (v: unknown): v is Vector3Value =>
  record(v) && finite(v.x) && finite(v.y) && finite(v.z);
const nonempty = (v: unknown): v is string =>
  typeof v === "string" && !!v.trim();
const color = (v: unknown): v is string =>
  typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v);
const stageLightIds = ["hemisphere", "key", "fill"] as const;
const defaultStageEnvironment = (): StageEnvironment => ({
  preset: "studio",
  groundColor: "#181818",
  groundVisible: true,
  exposure: 1,
  backgroundAsset: null,
});
const defaultStageLights = (): StageLight[] => [
  { id: "hemisphere", color: "#ffffff", intensity: 2.4, position: { x: 0, y: 1, z: 0 }, castShadow: false },
  { id: "key", color: "#ffffff", intensity: 3.5, position: { x: 5, y: 10, z: 6 }, castShadow: true },
  { id: "fill", color: "#ffffff", intensity: 1.6, position: { x: -6, y: 5, z: -5 }, castShadow: false },
];
const assetRef = (v: unknown): v is AssetRef =>
  record(v) &&
  nonempty(v.assetId) &&
  typeof v.revision === "number" &&
  Number.isInteger(v.revision) &&
  v.revision >= 1 &&
  typeof v.fingerprint === "string" &&
  /^sha256:[0-9a-f]{64}$/.test(v.fingerprint) &&
  v.kind === "file";
const imageAssetRef = (v: unknown): v is AssetRef =>
  record(v) &&
  nonempty(v.assetId) &&
  typeof v.revision === "number" &&
  Number.isInteger(v.revision) &&
  v.revision >= 1 &&
  typeof v.fingerprint === "string" &&
  /^sha256:[0-9a-f]{64}$/.test(v.fingerprint) &&
  v.kind === "image";
const imageDataUrl = (v: unknown): v is string =>
  typeof v === "string" && /^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(v);
const sameVector = (a: Vector3Value, b: Vector3Value) =>
  a.x === b.x && a.y === b.y && a.z === b.z;
const LINEAR_TRANSITION: StageTransition = { kind: "linear" };
const transition = (v: unknown): StageBezierTransition | undefined => {
  if (v == null) return undefined;
  if (
    !record(v) ||
    v.kind !== "bezier" ||
    !Array.isArray(v.controlPoints) ||
    v.controlPoints.length !== 4 ||
    !v.controlPoints.every((point) => finite(point) && point >= 0 && point <= 1)
  )
    throw new Error(defaultTranslate("editors.stage.error.invalidKeyframes"));
  return {
    kind: "bezier",
    controlPoints: [...v.controlPoints] as [number, number, number, number],
  };
};
const transformTransitions = (v: unknown): StageTransformTransitions | undefined => {
  if (v == null) return undefined;
  if (!record(v))
    throw new Error(defaultTranslate("editors.stage.error.invalidKeyframes"));
  const parsed = Object.fromEntries(
    (["position", "rotation", "scale"] as const).flatMap((channel) => {
      const value = transition(v[channel]);
      return value ? [[channel, value]] : [];
    }),
  ) as StageTransformTransitions;
  return Object.keys(parsed).length ? parsed : undefined;
};
const keyedChannels = (v: unknown): StageTransformChannel[] | undefined => {
  if (v == null) return undefined;
  if (
    !Array.isArray(v) ||
    !v.every((channel) => channel === "position" || channel === "rotation" || channel === "scale")
  )
    throw new Error(defaultTranslate("editors.stage.error.invalidKeyframes"));
  return [...new Set(v)];
};
function parseTransform(
  v: unknown,
  t: Translate = defaultTranslate,
): StageTransform {
  if (
    !record(v) ||
    !vector(v.position) ||
    !vector(v.rotation) ||
    !vector(v.scale) ||
    v.scale.x <= 0 ||
    v.scale.y <= 0 ||
    v.scale.z <= 0
  )
    throw new Error(t("editors.stage.error.invalidTransform"));
  return {
    position: { ...v.position },
    rotation: { ...v.rotation },
    scale: { ...v.scale },
  };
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
function parseCameraMoveVector(value: unknown, t: Translate): Vector3Value {
  if (!vector(value) || Object.keys(value).some(key => !["x", "y", "z"].includes(key)))
    throw new Error(t("cameraMove.geometry"));
  // Recipe vectors belong to the parsed snapshot, just like pose/channel vectors.
  return { ...value };
}
function parseCameraMoves(raw: unknown, t: Translate): CameraMoveClip[] | undefined {
  if (raw === undefined) return undefined;
  if (!Array.isArray(raw)) throw new Error(t("cameraMove.unsupported"));
  return raw.map((value) => {
    if (!record(value) || !nonempty(value.id) || value.id.length > 100 ||
        typeof value.presetId !== "string" ||
        Object.keys(value).some(key => !["id", "name", "presetId", "algorithmVersion", "start", "duration", "startingPose", "parameters", "easing"].includes(key)))
      throw new Error(t("cameraMove.unsupported"));
    const name = value.name === undefined ? "" : value.name;
    const algorithmVersion = value.algorithmVersion === undefined ? 1 : value.algorithmVersion;
    if (typeof name !== "string" || name.length > 255 || !Number.isInteger(algorithmVersion))
      throw new Error(t("cameraMove.unsupported"));
    const parameters = value.parameters === undefined ? {} : value.parameters;
    if (!record(parameters) || Object.keys(parameters).some(key => !["distance", "direction", "viewingPolicy", "center", "orbitDirection", "sweep", "height", "angle", "tiltDirection", "baselineUp", "anchor"].includes(key)))
      throw new Error(t("cameraMove.geometry"));
    const easing = value.easing === undefined ? { kind: "linear" } : value.easing;
    if (!record(easing) || Object.keys(easing).some(key => !["kind", "controlPoints"].includes(key)))
      throw new Error(t("cameraMove.geometry"));
    let curve: StageTransition;
    if (easing.kind === undefined || easing.kind === "linear") {
      if (easing.controlPoints !== undefined) throw new Error(t("cameraMove.geometry"));
      curve = {kind: "linear"};
    } else {
      curve = transition(easing)!;
    }
    return {
      id: value.id, name, presetId: value.presetId as CameraMoveClip["presetId"],
      algorithmVersion: algorithmVersion as 1,
      start: value.start as number, duration: value.duration as number,
      startingPose: parseCamera(value.startingPose, t),
      parameters: {
        ...(parameters.anchor === undefined ? {} : {anchor: parseCameraMoveVector(parameters.anchor, t)}),
        ...(parameters.center === undefined ? {} : {center: parseCameraMoveVector(parameters.center, t)}),
        ...(parameters.orbitDirection === undefined ? {} : {orbitDirection: parameters.orbitDirection as "clockwise" | "counterclockwise"}),
        ...(parameters.sweep === undefined ? {} : {sweep: parameters.sweep as number}),
        ...(parameters.height === undefined ? {} : {height: parameters.height as number}),
        ...(parameters.baselineUp === undefined ? {} : {baselineUp: parseCameraMoveVector(parameters.baselineUp, t)}),
        ...(parameters.angle === undefined ? {} : {angle: parameters.angle as number}),
        ...(parameters.tiltDirection === undefined ? {} : {tiltDirection: parameters.tiltDirection as "up" | "down"}),
        distance: (parameters.distance === undefined ? 1 : parameters.distance) as number,
        ...(parameters.direction === undefined ? {} : {direction: parameters.direction as "left" | "right"}),
        ...(parameters.viewingPolicy === undefined ? {} : {viewingPolicy: parameters.viewingPolicy as "fixed-target" | "parallel-sightline"})},
      easing: curve,
    };
  });
}
const defaultCameraUp = (): Vector3Value => ({ x: 0, y: 1, z: 0 });
const cameraFocalLength = (camera: StageCamera) => camera.fov;
function cameraChannelsFromKeyframes(
  keyframes: { id: string; time: number; value: StageCamera }[],
): StageCameraChannels {
  return {
    position: keyframes.map(({ id, time, value }) => ({ id, time, value: { ...value.position } })),
    target: keyframes.map(({ id, time, value }) => ({ id, time, value: { ...value.target } })),
    up: keyframes.map(({ id, time }) => ({ id, time, value: defaultCameraUp() })),
    focalLength: keyframes.map(({ id, time, value }) => ({ id, time, value: cameraFocalLength(value) })),
  };
}
function cameraChannelsOf(camera: StageCameraRig): StageCameraChannels {
  return camera.channels ?? cameraChannelsFromKeyframes(camera.keyframes);
}
function parseCameraChannels(
  raw: unknown,
  legacy: { id: string; time: number; value: StageCamera }[],
  t: Translate,
): StageCameraChannels {
  if (raw === undefined) return cameraChannelsFromKeyframes(legacy);
  if (!record(raw)) throw new Error(t("editors.stage.error.invalidCamera"));
  const position = frames(raw.position, undefined, (v) => {
    if (!vector(v)) throw new Error(t("editors.stage.error.invalidCamera"));
    return { ...v };
  }, t, (frame) => {
    const value = transition(frame.transition);
    if (frame.manualBoundary !== undefined && typeof frame.manualBoundary !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    if (frame.holdIncoming !== undefined && typeof frame.holdIncoming !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    return { ...(frame.holdIncoming ? {holdIncoming:true} : {}), ...(frame.manualBoundary ? {manualBoundary:true} : {}), ...(value ? { transition: value } : {}) };
  });
  const target = frames(raw.target, undefined, (v) => {
    if (!vector(v)) throw new Error(t("editors.stage.error.invalidCamera"));
    return { ...v };
  }, t, (frame) => {
    const value = transition(frame.transition);
    if (frame.manualBoundary !== undefined && typeof frame.manualBoundary !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    if (frame.holdIncoming !== undefined && typeof frame.holdIncoming !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    return { ...(frame.holdIncoming ? {holdIncoming:true} : {}), ...(frame.manualBoundary ? {manualBoundary:true} : {}), ...(value ? { transition: value } : {}) };
  });
  const up = frames(raw.up, undefined, (v) => {
    if (!vector(v)) throw new Error(t("editors.stage.error.invalidCamera"));
    return { ...v };
  }, t, (frame) => {
    const value = transition(frame.transition);
    if (frame.manualBoundary !== undefined && typeof frame.manualBoundary !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    if (frame.holdIncoming !== undefined && typeof frame.holdIncoming !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    return { ...(frame.holdIncoming ? {holdIncoming:true} : {}), ...(frame.manualBoundary ? {manualBoundary:true} : {}), ...(value ? { transition: value } : {}) };
  });
  const focalLength = frames(raw.focalLength, undefined, (v) => {
    if (!finite(v) || v <= 0) throw new Error(t("editors.stage.error.invalidCamera"));
    return v;
  }, t, (frame) => {
    const value = transition(frame.transition);
    if (frame.manualBoundary !== undefined && typeof frame.manualBoundary !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    if (frame.holdIncoming !== undefined && typeof frame.holdIncoming !== "boolean") throw new Error(t("editors.stage.error.invalidCamera"));
    return { ...(frame.holdIncoming ? {holdIncoming:true} : {}), ...(frame.manualBoundary ? {manualBoundary:true} : {}), ...(value ? { transition: value } : {}) };
  });
  return { position, target, up, focalLength };
}
function channelAt<T>(base: T, frames: { time: number; value: T; transition?: StageBezierTransition; manualBoundary?: boolean; holdIncoming?: boolean }[], time: number, mix: (a: T, b: T, amount: number) => T): T {
  if (!frames.length) return base;
  const left = [...frames].reverse().find((f) => f.time <= time) ?? frames[0]!;
  const right = frames.find((f) => f.time >= time) ?? frames.at(-1)!;
  return mix(left.value, right.value, left.time === right.time || right.holdIncoming && time < right.time ? 0 : transitionProgress(left.transition ?? LINEAR_TRANSITION, (time - left.time) / (right.time - left.time)));
}
function cameraKeyframesFromChannels(
  pose: StageCamera,
  channels: StageCameraChannels,
): { id: string; time: number; value: StageCamera }[] {
  const times = [...new Set([
    ...channels.position.map((f) => f.time),
    ...channels.target.map((f) => f.time),
    ...channels.up.map((f) => f.time),
    ...channels.focalLength.map((f) => f.time),
  ])].sort((a, b) => a - b);
  return times.map((time, index) => ({
    id: channels.position.find((f) => f.time === time)?.id ?? `camera-channel-${index}`,
    time,
    value: {
      position: channelAt(pose.position, channels.position, time, mixVector),
      target: channelAt(pose.target, channels.target, time, mixVector),
      fov: channelAt(pose.fov, channels.focalLength, time, lerp),
      ...(pose.roll ? { roll: pose.roll } : {}),
    },
  }));
}
export function defaultStageCamera(): StageCamera {
  return {
    position: { x: 5, y: 3.5, z: 7 },
    target: { x: 0, y: 1, z: 0 },
    fov: 45,
  };
}

const LEGACY_DEFAULT_PERSON_NAMES = new Set([
  "\u4eba\u7269 1",
  "\u4eba\u72691",
  "Person 1",
]);

/** The built-in default person's color before stages started empty; a person
 * freshly placed from the generic template carries the template color
 * instead, so the label migration can leave new placements alone. */
const LEGACY_DEFAULT_PERSON_COLOR = "#a09af9";

/**
 * Keep stages created before the default-person label change readable in the
 * editor without rewriting arbitrary user-renamed characters. Only the first
 * person with one of the generated legacy names and the legacy default color
 * is eligible for normalization; a subject the user placed and named
 * themselves keeps its name across reopens.
 */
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
    // Stages start empty; subjects appear through explicit placement.
    objects: [],
    environment: defaultStageEnvironment(),
    lights: defaultStageLights(),
  };
}
function frames<T, E extends object = Record<string, never>>(
  raw: unknown,
  duration: number | undefined,
  parse: (v: unknown) => T,
  t: Translate = defaultTranslate,
  extras: (frame: Record<string, unknown>) => E = (() => ({} as E)),
): ({ id: string; time: number; value: T } & E)[] {
  if (!Array.isArray(raw))
    throw new Error(t("editors.stage.error.invalidKeyframes"));
  const ids = new Set<string>(),
    times = new Set<number>();
  return raw
    .map((v) => {
      if (
        !record(v) ||
        !nonempty(v.id) ||
        ids.has(v.id) ||
        !finite(v.time) ||
        v.time < 0 ||
        (duration !== undefined && v.time > duration) ||
        times.has(v.time)
      )
        throw new Error(t("editors.stage.error.invalidKeyframeTime"));
      ids.add(v.id);
      times.add(v.time);
      return { id: v.id, time: v.time, value: parse(v.value), ...extras(v) };
    })
    .sort((a, b) => a.time - b.time);
}
function intervals<T extends { id: string; start: number; duration: number }>(
  items: T[],
  duration: number | undefined,
  label: string,
  t: Translate = defaultTranslate,
): T[] {
  const ids = new Set<string>();
  const sorted = items.sort((a, b) => a.start - b.start);
  for (const [i, v] of sorted.entries()) {
    if (
      !nonempty(v.id) ||
      ids.has(v.id) ||
      !finite(v.start) ||
      !finite(v.duration) ||
      v.start < 0 ||
      v.duration <= 0 ||
      (duration !== undefined && v.start + v.duration > duration + 1e-8)
    )
      throw new Error(t("editors.stage.error.intervalInvalid", { label }));
    if (i && sorted[i - 1]!.start + sorted[i - 1]!.duration > v.start + 1e-8)
      throw new Error(t("editors.stage.error.intervalOverlap", { label }));
    ids.add(v.id);
  }
  return sorted;
}
function migrateV1(
  v: Record<string, unknown>,
  t: Translate = defaultTranslate,
): Record<string, unknown> {
  if (
    !Array.isArray(v.objects) ||
    !Array.isArray(v.keyframes) ||
    !finite(v.duration)
  )
    throw new Error(t("editors.stage.error.invalidLegacy"));
  const objectIds = new Set(
    v.objects.map((o) => (record(o) ? o.id : undefined)),
  );
  const legacy = frames(
    v.keyframes.map((f) => (record(f) ? { ...f, value: f } : f)),
    v.duration,
    (f) => {
      if (!record(f) || !Array.isArray(f.objects))
        throw new Error(t("editors.stage.error.invalidLegacyKeyframe"));
      const ids = new Set();
      return {
        camera: parseCamera(f.camera, t),
        objects: f.objects.map((o) => {
          if (!record(o) || !objectIds.has(o.id) || ids.has(o.id))
            throw new Error(t("editors.stage.error.missingObject"));
          ids.add(o.id);
          return { id: o.id, transform: parseTransform(o.transform, t) };
        }),
      };
    },
    t,
  );
  return {
    ...v,
    version: 2,
    aspectRatio: "16:9",
    fps: 30,
    activeCameraId: "camera-1",
    cameraSource: "camera",
    shots: [],
    environment: defaultStageEnvironment(),
    lights: defaultStageLights(),
    cameras: [
      {
        id: "camera-1",
        name: t("editors.stage.defaultCameraName"),
        pose: parseCamera(v.camera, t),
        keyframes: legacy.map((f) => ({
          id: f.id,
          time: f.time,
          value: f.value.camera,
        })),
      },
    ],
    objects: v.objects.map((o) => {
      if (!record(o))
        throw new Error(t("editors.stage.error.invalidLegacyObject"));
      if (o.motion !== undefined && o.kind !== "person")
        throw new Error(t("editors.stage.error.jointMotionPerson"));
      return {
        ...o,
        keyframes: legacy.map((f) => ({
          id: f.id,
          time: f.time,
          value:
            f.value.objects.find((item) => item.id === o.id)?.transform ??
            parseTransform(o, t),
        })),
        motionClips:
          o.motion === undefined
            ? []
            : [
                {
                  id: `legacy-${String(o.id)}`,
                  start: 0,
                  duration: v.duration,
                  motion: o.motion,
                },
              ],
      };
    }),
  };
}
export function parseImportedStageValue(
  input: unknown,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  return parseStageValue(input, t, "import");
}

export function parseLocalStageValue(
  input: unknown,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  return parseStageValue(input, t, "stored");
}

function parseStageValue(input: unknown, t: Translate, source: "stored" | "import"): LocalStageDocument {
  let v = input;
  if (record(v) && v.format === "opendirector-local-stage" && v.version === 1)
    v = migrateV1(v, t);
  if (
    record(v) &&
    v.format === "opendirector-local-stage" &&
    v.version === 2 &&
    v.fps === undefined
  )
    v = { ...v, fps: 30 };
  if (record(v) && v.format === "opendirector-local-stage" && v.version === 2) {
    v = {
      ...v,
      environment: record(v.environment)
        ? { ...defaultStageEnvironment(), ...v.environment }
        : defaultStageEnvironment(),
      lights: v.lights ?? defaultStageLights(),
    };
  }
  if (
    !record(v) ||
    v.format !== "opendirector-local-stage" ||
    v.version !== 2 ||
    !color(v.background) ||
    typeof v.grid !== "boolean" ||
    !finite(v.duration) ||
    v.duration <= 0 ||
    !isStageFps(v.fps) ||
    !Array.isArray(v.objects) ||
    !Array.isArray(v.cameras) ||
    !Array.isArray(v.shots) ||
    !STAGE_RATIOS.includes(
      v.aspectRatio as LocalStageDocument["aspectRatio"],
    ) ||
    !["camera", "storyboard"].includes(String(v.cameraSource))
  )
    throw new Error(t("editors.stage.error.invalidDocument"));
  const environment = record(v.environment) &&
    ["studio", "warm-sunset", "moonlit"].includes(String(v.environment.preset)) &&
    color(v.environment.groundColor) &&
    typeof v.environment.groundVisible === "boolean" &&
    finite(v.environment.exposure) &&
    v.environment.exposure >= 0 && v.environment.exposure <= 4 &&
    (v.environment.backgroundAsset === null || imageAssetRef(v.environment.backgroundAsset))
    ? {
        preset: v.environment.preset as StageEnvironmentPreset,
        groundColor: v.environment.groundColor,
        groundVisible: v.environment.groundVisible,
        exposure: v.environment.exposure,
        backgroundAsset: v.environment.backgroundAsset as AssetRef | null,
      }
      : (() => { throw new Error(t("editors.stage.error.invalidDocument")); })();
  if (!Array.isArray(v.lights) || v.lights.length !== 3)
    throw new Error(t("editors.stage.error.invalidDocument"));
  const lightIds = new Set<string>();
  const lights: StageLight[] = v.lights.map((raw) => {
    if (!record(raw) || !stageLightIds.includes(raw.id as StageLightId) || lightIds.has(String(raw.id)) ||
        !color(raw.color) || !finite(raw.intensity) || raw.intensity < 0 || raw.intensity > 10 ||
        !vector(raw.position) || typeof raw.castShadow !== "boolean" ||
        (raw.id === "hemisphere" && raw.castShadow))
      throw new Error(t("editors.stage.error.invalidDocument"));
    lightIds.add(String(raw.id));
    return {
      id: raw.id as StageLightId,
      color: raw.color,
      intensity: raw.intensity,
      position: { ...raw.position },
      castShadow: raw.castShadow,
    };
  });
  if (lightIds.size !== 3) throw new Error(t("editors.stage.error.invalidDocument"));
  const duration = v.duration,
    ids = new Set<string>(),
    cameraIds = new Set<string>();
  const objects: StageObject[] = v.objects.map((o) => {
    const rawObject = record(o) ? o : undefined;
    const imported = rawObject?.kind === "gltf";
    const importedAsset =
      imported && assetRef(rawObject?.asset) ? rawObject.asset : undefined;
    const importedSource =
      imported && typeof rawObject?.source === "string" && rawObject.source.trim()
        ? rawObject.source
        : undefined;
    const thumbnailAsset =
      rawObject && imageAssetRef(rawObject.thumbnailAsset)
        ? rawObject.thumbnailAsset
        : undefined;
    const thumbnailCapture = imageDataUrl(rawObject?.thumbnailCapture)
      ? rawObject.thumbnailCapture
      : undefined;
    const thumbnailSource = nonempty(rawObject?.thumbnailSource)
      ? rawObject.thumbnailSource
      : undefined;
    const animationNames =
      imported && Array.isArray(rawObject?.animationNames)
        ? rawObject.animationNames.filter((name): name is string => nonempty(name))
        : [];
    if (
      !record(o) ||
      !nonempty(o.id) ||
      ids.has(o.id) ||
      ![
            "person",
            "box",
            "sphere",
            "gltf",
            "cylinder",
            "cone",
            "pyramid",
            "torus",
            "plane",
            "capsule",
            "disk",
            "arc",
            "halfCylinder",
          ].includes(String(o.kind)) ||
      typeof o.name !== "string" ||
      !color(o.color) ||
      (o.visible !== undefined && typeof o.visible !== "boolean") ||
      (o.locked !== undefined && typeof o.locked !== "boolean") ||
      (o.opacity !== undefined && (!finite(o.opacity) || o.opacity < 0 || o.opacity > 1)) ||
      !Array.isArray(o.motionClips) ||
      (rawObject?.thumbnailAsset != null && !thumbnailAsset) ||
      (rawObject?.thumbnailCapture != null && !thumbnailCapture) ||
      (rawObject?.thumbnailSource != null && !thumbnailSource) ||
      (imported &&
        ((!importedAsset && !importedSource) ||
          !["character", "scene"].includes(String(rawObject?.role)) ||
          !["glb", "gltf"].includes(String(rawObject?.format)) ||
          !Array.isArray(rawObject?.animationNames) ||
          animationNames.length !== rawObject?.animationNames.length ||
          typeof rawObject?.hasAnimation !== "boolean" ||
          rawObject.hasAnimation !== Boolean(animationNames.length)))
    )
      throw new Error(t("editors.stage.error.invalidObject"));
    ids.add(o.id);
    if (o.kind !== "person" && o.kind !== "gltf" && o.motionClips.length)
      throw new Error(t("editors.stage.error.jointMotionPerson"));
    if (imported && o.role === "scene" && o.motionClips.length)
      throw new Error(t("editors.stage.error.importedSceneMotion"));
    if (imported && !o.hasAnimation && o.motionClips.length)
      throw new Error(t("editors.stage.error.importedMotionUnavailable"));
    return {
      id: o.id,
      kind: o.kind as StageObject["kind"],
      name: o.name,
      color: o.color,
      visible: o.visible ?? true,
      locked: o.locked ?? false,
      opacity: o.opacity ?? 1,
      ...parseTransform(o, t),
      keyframes: frames(
        o.keyframes,
        undefined,
        (v) => parseTransform(v, t),
        t,
        (frame) => {
          const channels = keyedChannels(frame.keyedChannels);
          const transitions = transformTransitions(frame.transitions);
          return {
            ...(channels ? { keyedChannels: channels } : {}),
            ...(transitions ? { transitions } : {}),
          };
        },
      ),
      motionClips: intervals(
        o.motionClips.map((c) => {
          if (!record(c))
            throw new Error(t("editors.stage.error.invalidMotionClip"));
          return {
            id: c.id as string,
            start: c.start as number,
            duration: c.duration as number,
            motion: parseStageMotion(c.motion),
          };
        }),
        undefined,
        t("editors.stage.label.motionClip"),
        t,
      ),
      ...(importedAsset ? { asset: { ...importedAsset } } : {}),
      ...(importedSource ? { source: importedSource } : {}),
      ...(thumbnailAsset ? { thumbnailAsset: { ...thumbnailAsset } } : {}),
      ...(thumbnailCapture ? { thumbnailCapture } : {}),
      ...(thumbnailSource ? { thumbnailSource } : {}),
      ...(imported
        ? {
            role: o.role as StageAssetRole,
            format: o.format as StageAssetFormat,
            animationNames: [...animationNames],
            hasAnimation: o.hasAnimation as boolean,
          }
        : {}),
    };
  });
  const cameras: StageCameraRig[] = v.cameras.map((c) => {
    if (
      !record(c) ||
      !nonempty(c.id) ||
      cameraIds.has(c.id) ||
      typeof c.name !== "string"
    )
      throw new Error(t("editors.stage.error.invalidCameraId"));
    cameraIds.add(c.id);
    const pose = parseCamera(c.pose, t);
    const keyframes = frames(c.keyframes, undefined, (v) => parseCamera(v, t), t);
    const channels = parseCameraChannels(c.channels, keyframes, t);
    const aspectRatio = c.aspectRatio ?? v.aspectRatio;
    if (!STAGE_RATIOS.includes(aspectRatio as LocalStageDocument["aspectRatio"]))
      throw new Error(t("editors.stage.error.invalidCamera"));
    return {
      id: c.id,
      name: c.name,
      aspectRatio: aspectRatio as LocalStageDocument["aspectRatio"],
      pose,
      ...(c.moveClips === undefined
        ? {}
        : { moveClips: parseCameraMoves(c.moveClips, t) }),
      channels,
      keyframes: c.channels === undefined ? keyframes : cameraKeyframesFromChannels(pose, channels),
    };
  });
  const movementIds = new Set<string>();
  for (const camera of cameras) {
    if (camera.moveClips !== undefined && !Array.isArray(camera.moveClips))
      throw new Error(t("cameraMove.unsupported"));
    for (const clip of camera.moveClips ?? []) {
      if (movementIds.has(clip.id))
        throw new Error(t("cameraMove.unsupported"));
      movementIds.add(clip.id);
    }
    const issue = cameraMoveIssue(
      camera,
      v.duration as number,
      (v.fps as number) ?? 30,
    );
    if (issue) throw new Error(t(issue as never));
  }
  if (!cameras.length || !cameraIds.has(v.activeCameraId as string))
    throw new Error(t("editors.stage.error.cameraRequired"));
  const shots: StageShot[] = v.shots.map((shot) => {
    if (!record(shot) || !nonempty(shot.id) || !finite(shot.start) || shot.start < 0)
      throw new Error(t(stageStoryboardIssueMessageKey("storyboard_block_invalid")));
    if (!finite(shot.duration) || shot.duration <= 0)
      throw new Error(t(stageStoryboardIssueMessageKey("storyboard_duration_invalid")));
    if (typeof shot.cameraId !== "string" || !cameraIds.has(shot.cameraId))
      throw new Error(t(stageStoryboardIssueMessageKey("storyboard_camera_unknown")));
    return { id: shot.id, cameraId: shot.cameraId, start: shot.start, duration: shot.duration };
  });
  const issue = stageStoryboardIssue({ shots, duration, cameras });
  if (issue && source === "import")
    throw new Error(t(stageStoryboardIssueMessageKey(issue)));
  if (issue)
    intervals([...shots], duration, t("editors.stage.label.shot"), t);
  if (shots.some((shot) => shot.start + shot.duration > duration + STORYBOARD_TIME_TOLERANCE))
    throw new Error(t(stageStoryboardIssueMessageKey("storyboard_exceeds_duration")));
  return {
    format: "opendirector-local-stage",
    version: 2,
    background: v.background,
    grid: v.grid,
    duration,
    fps: v.fps,
    aspectRatio: v.aspectRatio as LocalStageDocument["aspectRatio"],
    activeCameraId: v.activeCameraId as string,
    cameraSource: v.cameraSource as LocalStageDocument["cameraSource"],
    objects,
    cameras,
    shots,
    environment,
    lights,
  };
}
/** Gesture values round-trip through the renderer's spherical camera math,
 * so an unchanged pose can still differ by float noise; an edit comparison
 * must treat that as unchanged while parseCamera keeps exact validation. */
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
  sameFrames(a.up, b.up, sameVector) &&
  sameFrames(a.focalLength, b.focalLength, (x, y) => Math.abs(x - y) < 1e-9);
const sameAsset = (a: AssetRef | undefined, b: AssetRef | undefined) =>
  a === b ||
  (!!a &&
    !!b &&
    a.assetId === b.assetId &&
    a.revision === b.revision &&
    a.fingerprint === b.fingerprint &&
    a.kind === b.kind);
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
    const otherPoints = other.easing.kind === "bezier" ? other.easing.controlPoints : undefined;
    return clip.id === other.id && clip.name === other.name &&
      clip.presetId === other.presetId && clip.algorithmVersion === other.algorithmVersion &&
      clip.start === other.start && clip.duration === other.duration &&
      (clip.parameters.center === undefined ? other.parameters.center === undefined : other.parameters.center !== undefined && sameVector(clip.parameters.center, other.parameters.center)) &&
      (clip.parameters.anchor === undefined ? other.parameters.anchor === undefined : other.parameters.anchor !== undefined && sameVector(clip.parameters.anchor,other.parameters.anchor)) &&
      (clip.parameters.baselineUp === undefined ? other.parameters.baselineUp === undefined : other.parameters.baselineUp !== undefined && sameVector(clip.parameters.baselineUp,other.parameters.baselineUp)) &&
      clip.parameters.height === other.parameters.height &&
      clip.parameters.angle === other.parameters.angle &&
      clip.parameters.tiltDirection === other.parameters.tiltDirection &&
      clip.parameters.orbitDirection === other.parameters.orbitDirection &&
      clip.parameters.sweep === other.parameters.sweep &&
      clip.parameters.distance === other.parameters.distance &&
      clip.parameters.direction === other.parameters.direction &&
      clip.parameters.viewingPolicy === other.parameters.viewingPolicy &&
      sameCamera(clip.startingPose, other.startingPose) &&
      clip.easing.kind === other.easing.kind &&
      (clip.easing.kind === "linear" || (other.easing.kind === "bezier" &&
        clip.easing.controlPoints.every((point, index) => point === otherPoints?.[index])));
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
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const sameTransition = (a: StageBezierTransition | undefined, b: StageBezierTransition | undefined) =>
  a === b || (!!a && !!b && a.controlPoints.every((value, index) => value === b.controlPoints[index]));
const sameTransformTransitions = (a: StageTransformTransitions | undefined, b: StageTransformTransitions | undefined) =>
  (["position", "rotation", "scale"] as const).every((channel) => sameTransition(a?.[channel], b?.[channel]));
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
const mixVector = (
  a: Vector3Value,
  b: Vector3Value,
  t: number,
): Vector3Value => ({
  x: lerp(a.x, b.x, t),
  y: lerp(a.y, b.y, t),
  z: lerp(a.z, b.z, t),
});
function sample<T>(
  base: T,
  frames: { time: number; value: T; transition?: StageBezierTransition; manualBoundary?: boolean; holdIncoming?: boolean }[],
  time: number,
  mix: (a: T, b: T, t: number) => T,
): T {
  if (!frames.length) return base;
  const left = [...frames].reverse().find((f) => f.time <= time) ?? frames[0]!,
    right = frames.find((f) => f.time >= time) ?? frames.at(-1)!;
  return mix(
    left.value,
    right.value,
    left.time === right.time
      ? 0
      : transitionProgress(left.transition ?? LINEAR_TRANSITION, (time - left.time) / (right.time - left.time)),
  );
}
/** Manual position before recipe ownership; shared with admission so first joins use actual interpolation. */
export function sampleStageCameraManualPosition(camera: StageCameraRig, time: number): StageCamera["position"] {
  return channelAt(camera.pose.position, cameraChannelsOf(camera).position, time, mixVector);
}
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
export function sampleStageCameraRigPose(c: StageCameraRig,time: number): StageCamera {
  const channels = cameraChannelsOf(c);
  // Resolve each channel's latest owner independently; target-only moves do not
  // erase a preceding position hold. Rotation targets follow this effective position.
  const clips = [...(c.moveClips ?? [])]
    .sort((a, b) => b.start - a.start)
    .filter((clip) => clip.start <= time);
  const evaluate = (clip: CameraMoveClip, position?: StageCamera["position"]) =>
    sampleCameraMove(clip, transitionProgress(clip.easing,
      Math.max(0, Math.min(1, (time - clip.start) / clip.duration))), position);
  const positionOwner = clips.find((clip) => cameraMoveControlledChannels(clip).includes("position") && time < cameraMoveResumeTime(c,clip,"position"));
  const position = positionOwner
    ? evaluate(positionOwner).position
    : channelAt(c.pose.position, channels.position, time, mixVector);
  const targetOwner = clips.find((clip) => cameraMoveControlledChannels(clip).includes("target") && time < cameraMoveResumeTime(c,clip,"target"));
  return {
    position,
    target: targetOwner
      ? evaluate(targetOwner, position).target
      : channelAt(c.pose.target, channels.target, time, mixVector),
    fov: clips.find(clip=>cameraMoveControlledChannels(clip).includes("focalLength") && time < cameraMoveResumeTime(c,clip,"focalLength")) ? evaluate(clips.find(clip=>cameraMoveControlledChannels(clip).includes("focalLength") && time < cameraMoveResumeTime(c,clip,"focalLength"))!).fov : channelAt(c.pose.fov, channels.focalLength, time, lerp),
    ...(c.pose.roll ? { roll: c.pose.roll } : {}),
  };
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
/**
 * Sample the authored up channel for a camera at a time. The up channel is
 * the editable camera orientation input alongside roll; renderers apply it
 * as the camera up vector before lookAt.
 */
export function sampleStageCameraUp(
  stage: LocalStageDocument,
  id: string,
  time: number,
): Vector3Value {
  const c = stage.cameras.find((c) => c.id === id);
  if (!c) return defaultCameraUp();
  return sampleStageCameraRigUp(c,time);
}
export function sampleStageCameraRigUp(c: StageCameraRig,time: number): Vector3Value {
  const owner = [...(c.moveClips??[])].sort((a,b)=>b.start-a.start).find(clip=>clip.start<=time && time < cameraMoveResumeTime(c,clip,"up") && cameraMoveControlledChannels(clip).includes("up"));
  if(owner) return sampleCameraMoveUp(owner,transitionProgress(owner.easing, Math.max(0,Math.min(1,(time-owner.start)/owner.duration))),sampleStageCameraRigPose(c,time));
  return channelAt(defaultCameraUp(),cameraChannelsOf(c).up,time,mixVector);
}
/**
 * The Storyboard block that owns `time`, or null when none does.
 *
 * A block owns the half-open interval from its start to its end, so a time that is
 * exactly a shared boundary belongs to the block on its right. The exact final endpoint
 * belongs to the last block. Saved boundaries are millisecond-normalized.
 */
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
/** A stored block's start and end in millisecond-normalized seconds. */
const blockRange = (shot: StageShot): readonly [number, number] => {
  const start = normalizeStoryboardTime(shot.start);
  return [start, storyboardBlockEnd(shot)];
};
/**
 * What a preview shows: the Storyboard, whose camera is the one of the block under the
 * playhead, or one camera held for the whole timeline. It is view state and is never
 * saved with the stage.
 */
export type StagePreviewSource =
  | { kind: "storyboard" }
  | { kind: "camera"; cameraId: string };
/**
 * The camera a preview source shows at `time`, or null when it names none.
 *
 * The Storyboard names the camera of the block that owns the time, and after its end it
 * stays on the last block's camera: no further cut and no other camera, exactly like the
 * terminal time of the main timeline. A concrete camera names itself while it exists.
 * The chosen source uses the same fallback as the selector.
 */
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
/**
 * The one fallback rule for a preview source. A Storyboard with no blocks and a camera
 * that no longer exists resolve to the first existing camera; a source that names
 * something is returned as it was chosen.
 *
 * It only derives. The chosen source is kept as it is, so it applies again by itself
 * once it names something again, for example after an undo.
 */
export function resolveStagePreviewSource(
  stage: LocalStageDocument,
  source: StagePreviewSource,
): StagePreviewSource {
  const usable =
    source.kind === "storyboard"
      ? stage.shots.length > 0
      : stage.cameras.some((camera) => camera.id === source.cameraId);
  if (usable) return source;
  // Nothing can be shown without a camera; a stage that holds none has none to offer.
  const first = stage.cameras[0];
  return first ? { kind: "camera", cameraId: first.id } : source;
}
/**
 * The preview source a stored document opens with: its Storyboard when the document
 * stores that as its source, otherwise the camera it stores as the active one.
 *
 * A document becomes the draft when the editor opens and when one is imported, and these
 * are the only moments the preview reads what it stores. The result is kept as chosen;
 * `resolveStagePreviewSource` settles whatever it fails to name.
 */
export function storedStagePreviewSource(
  stage: LocalStageDocument,
): StagePreviewSource {
  return stage.cameraSource === "storyboard"
    ? { kind: "storyboard" }
    : { kind: "camera", cameraId: stage.activeCameraId };
}
/** The scene at a time: every object as its keyframes and motion clips have it there. */
const sampleStageObjects = (
  stage: LocalStageDocument,
  at: number,
): StageSampleObject[] =>
  stage.objects.map((o) => {
    const channel = (name: StageTransformChannel) =>
      sample(
        o[name],
        o.keyframes
          .filter((frame) =>
            !o.keyframes.some((candidate) => candidate.keyedChannels) || frame.keyedChannels?.includes(name),
          )
          .map((frame) => ({
            time: frame.time,
            value: frame.value[name],
            transition: frame.transitions?.[name],
          })),
        at,
        mixVector,
      );
    const transform: StageTransform = {
      position: channel("position"),
      rotation: channel("rotation"),
      scale: channel("scale"),
    };
    const clip = o.motionClips.find(
      (c) =>
        at >= c.start &&
        (at < c.start + c.duration ||
          (at === stage.duration && at === c.start + c.duration)),
    );
    return {
      ...o,
      ...transform,
      motion: clip?.motion,
      motionTime: clip ? at - clip.start : 0,
    };
  });
/** Same global timeline and half-open cut boundaries for editor, screenshots and MP4. */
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
/** The transport time a picture uses, with a Storyboard's final frame held. */
export function stagePreviewFrameTime(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  time: number,
): number {
  const at = Math.max(0, Math.min(stage.duration, time));
  const last = source.kind === "storyboard" ? stage.shots.at(-1) : undefined;
  return last ? Math.min(at, blockRange(last)[1]) : at;
}

/** The frame shown in a preview pane or captured as a still. */
export function sampleStagePreview(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  time: number,
  t: Translate = defaultTranslate,
): StageSample {
  return sampleStageEditingViewport(stage, source, stagePreviewFrameTime(stage, source, time), t);
}

/** Keep the viewport editable at the playhead through the preview's chosen camera. */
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
const putFrame = <F extends { id: string; time: number; value: unknown }>(
  frames: F[],
  time: number,
  value: F["value"],
): F[] =>
  [
    ...frames.filter((f) => f.time !== time),
    {
      ...frames.find((f) => f.time === time),
      id: frames.find((f) => f.time === time)?.id ?? crypto.randomUUID(),
      time,
      value,
    } as F,
  ].sort((a, b) => a.time - b.time);
function authorFrame<T>(
  frames: { id: string; time: number; value: T }[],
  time: number,
  value: T,
  base: T,
) {
  // The first edit later in time must not retroactively replace the opening pose.
  return putFrame(
    !frames.length && time > 0
      ? putFrame<{ id: string; time: number; value: T }>([], 0, base)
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
  const opening = !normalized.length && time > 0
    ? putFrame<StageTransformFrame>([], 0, base).map((frame) => ({ ...frame, keyedChannels: [...channels] }))
    : normalized;
  const next = putFrame(opening, time, value);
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
  const pose = sampleStage(stage, time).objects.find((o) => o.id === id);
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
                ? authorTransformFrame(o.keyframes, time, transform, parseTransform(o, t), changedChannels)
                : o.keyframes,
            },
      ),
    },
    t,
  );
}
/** Placement writes the base transform only and never authors keyframes:
 * dragging repositions a static subject instead of animating it. */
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
  const current = sampleStageCamera(stage, id, time, t);
  const pose = parseCamera({ ...current, ...patch }, t);
  if (sameCamera(current, pose)) return stage;
  const rig = stage.cameras.find((camera) => camera.id === id)!;
  if (rig.moveClips?.some(clip=>time>=clip.start && time<clip.start+clip.duration && cameraMoveControlledChannels(clip).includes("focalLength")) && Math.abs(current.fov-pose.fov)>1e-9) throw new Error(t("cameraMove.animation"));
  if (
    rig.moveClips?.some(clip => time>=clip.start && time<clip.start+clip.duration && cameraMoveControlledChannels(clip).filter((channel): channel is "position" | "target" => channel === "position" || channel === "target").some(channel => !sameVector(current[channel], pose[channel])))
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
              pose: { ...pose, ...(c.moveClips?.some(clip=>cameraMoveControlledChannels(clip).includes("focalLength")) ? {fov:c.pose.fov} : {}), ...Object.fromEntries((c.moveClips ?? []).flatMap(clip => cameraMoveControlledChannels(clip).filter((channel): channel is "position" | "target" => channel === "position" || channel === "target").map(channel => [channel, c.pose[channel]]))) },
              channels: {
                position: sameVector(current.position, pose.position)
                  ? cameraChannelsOf(c).position
                  : authorFrame(
                      cameraChannelsOf(c).position,
                      time,
                      pose.position,
                      c.pose.position,
                    ),
                target: sameVector(current.target, pose.target)
                  ? cameraChannelsOf(c).target
                  : authorFrame(
                      cameraChannelsOf(c).target,
                      time,
                      pose.target,
                      c.pose.target,
                    ),
                up: cameraChannelsOf(c).up,
                focalLength:
                  current.fov === pose.fov
                    ? cameraChannelsOf(c).focalLength
                    : authorFrame(
                        cameraChannelsOf(c).focalLength,
                        time,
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
/** Key the editable scene and the selected preview camera at the transport time. */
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
/** Key every unlocked object, and one named camera, where they are at `time`. */
function captureFrameFor(
  stage: LocalStageDocument,
  cameraId: string | null,
  time: number,
  t: Translate,
): LocalStageDocument {
  const at = Math.max(0, Math.min(stage.duration, time));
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
          : putFrame(
              o.keyframes,
              time,
              parseTransform(pose.find((p) => p.id === o.id)!, t),
            ).map((frame) =>
              // The captured frame keys every channel; pre-channel frames
              // also keyed every channel, so once per-channel keying enters
              // the list they must carry the full set or the sampler drops
              // them as unkeyed.
              frame.time === time || !frame.keyedChannels
                ? { ...frame, keyedChannels: ["position", "rotation", "scale"] }
                : frame,
            ),
      })),
      cameras: stage.cameras.map((c) =>
        c.id === cameraId && camera
          ? {
              ...c,
              channels: {
                position: putFrame(cameraChannelsOf(c).position, time, camera.position),
                target: putFrame(cameraChannelsOf(c).target, time, camera.target),
                up: putFrame(cameraChannelsOf(c).up, time, defaultCameraUp()),
                focalLength: putFrame(cameraChannelsOf(c).focalLength, time, camera.fov),
              },
            }
          : c,
      ),
    },
    t,
  );
}
export function removeStageFrame(
  stage: LocalStageDocument,
  time: number,
): LocalStageDocument {
  return {
    ...stage,
    objects: stage.objects.map((o) => ({
      ...o,
      keyframes: o.keyframes.filter((f) => f.time !== time),
    })),
    cameras: stage.cameras.map((c) => ({
      ...c,
      channels: {
        position: cameraChannelsOf(c).position.filter((f) => f.time !== time),
        target: cameraChannelsOf(c).target.filter((f) => f.time !== time),
        up: cameraChannelsOf(c).up.filter((f) => f.time !== time),
        focalLength: cameraChannelsOf(c).focalLength.filter((f) => f.time !== time),
      },
    })),
  };
}
/** Encoder resolution for a stage ratio. The default long edge matches the
 * standard export quality; high quality doubles nothing but the long edge. */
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
/** Imported objects pinning assets the current project has not registered.
 * Stage JSON exports carry no model bytes, so such objects can neither
 * preview nor apply; importers reject them explicitly instead of failing
 * at save time. */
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
