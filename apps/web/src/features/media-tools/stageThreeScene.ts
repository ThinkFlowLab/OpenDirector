import * as THREE from "three";
import { STAGE_PERSON_REST_HIPS_Y } from "./stagePerson.ts";
import type { OrbitControls } from "three/addons/controls/OrbitControls.js";
import type { TransformControls } from "three/addons/controls/TransformControls.js";
import {
  stageOutputSize,
  type LocalStageDocument,
  type StagePreviewSource,
  type StageSample,
  type StageSampleObject,
  type StageTransform,
  type Vector3Value,
} from "./stageConsoleDocument.ts";
import {
  STAGE_GROUND_NAME,
  STAGE_LIGHT_NAMES,
  type StageEnvironmentDescriptor,
} from "./stageEnvironment.ts";
import { updateStageGroundFade } from "./stageGroundFade.ts";
import type { StageInfiniteGrid } from "./stageInfiniteGrid.ts";
import { sampleJointPose, selectStageAnimation } from "./stageMotion.ts";

export interface LoadedStageAsset {
  scene: THREE.Object3D;
  animations: THREE.AnimationClip[];
}

export interface RestPose {
  object: THREE.Object3D;
  position: THREE.Vector3;
  quaternion: THREE.Quaternion;
  scale: THREE.Vector3;
}

export interface ImportedRuntime {
  root: THREE.Group;
  clips: THREE.AnimationClip[];
  mixer?: THREE.AnimationMixer;
  activeClip?: THREE.AnimationClip;
  restPose: RestPose[];
  materials?: Set<THREE.Material>;
}

export interface CameraHelperRuntime {
  root: THREE.Group;
  camera: THREE.Group;
  viewpoint: THREE.Group;
  cameraHitTarget: THREE.Mesh;
  viewpointHitTarget: THREE.Mesh;
  sightLine: THREE.LineSegments;
  frustum: THREE.LineSegments;
}

export interface StageRuntime {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  translate: TransformControls;
  rotate: TransformControls;
  scale: TransformControls;
  root: THREE.Group;
  grid: StageInfiniteGrid;
  /** Viewport-local helper group (motion paths, height guides). */
  helpers: THREE.Group;
  /** Director-only camera and viewpoint handles. */
  cameraHelpers: THREE.Group;
  cameraRigs: Map<string, CameraHelperRuntime>;
  imported: Map<string, ImportedRuntime>;
  /** In-flight or resolved loads keyed by pinned asset id or source URL, so
   * concurrent effect runs share one load and one set of GPU resources. */
  assetCache: Map<string, Promise<LoadedStageAsset>>;
}

export const STAGE_UNDERGROUND_GROUND_OPACITY = 0.45;

/**
 * The ground is opaque during normal output, but the director viewport needs
 * to reveal a subject that intersects it. A translucent ground veil keeps the
 * below-ground part visible without changing the saved transform or camera
 * render.
 */
export function setStageGroundReveal(ground: THREE.Mesh, reveal: boolean) {
  if (!(ground.material instanceof THREE.MeshStandardMaterial)) return;
  const material = ground.material;
  const opacity = reveal ? STAGE_UNDERGROUND_GROUND_OPACITY : 1;
  const transparent = reveal;
  const depthWrite = !reveal;
  if (
    material.transparent === transparent &&
    material.opacity === opacity &&
    material.depthWrite === depthWrite
  )
    return;
  material.transparent = transparent;
  material.opacity = opacity;
  material.depthWrite = depthWrite;
  material.needsUpdate = true;
}

export function applyStageEnvironment(
  scene: THREE.Scene,
  descriptor: StageEnvironmentDescriptor,
  groundVisible = descriptor.ground.visible,
  renderer?: THREE.WebGLRenderer,
) {
  scene.background = new THREE.Color(descriptor.backgroundColor);
  if (renderer) {
    renderer.toneMapping = THREE.LinearToneMapping;
    renderer.toneMappingExposure = descriptor.exposure;
  }
  const ground = scene.getObjectByName(STAGE_GROUND_NAME);
  if (
    ground instanceof THREE.Mesh &&
    ground.material instanceof THREE.MeshStandardMaterial
  ) {
    ground.material.color.set(descriptor.ground.color);
    updateStageGroundFade(
      ground.material,
      descriptor.backgroundColor,
      descriptor.backgroundAsset === null,
    );
    ground.visible = groundVisible;
  }
  for (const light of Object.values(descriptor.lights)) {
    const object = scene.getObjectByName(STAGE_LIGHT_NAMES[light.id]);
    if (!(object instanceof THREE.Light)) continue;
    object.color.set(light.color);
    object.intensity = light.intensity;
    object.position.set(light.position.x, light.position.y, light.position.z);
    object.castShadow = light.castShadow;
  }
}

export const vector = (value: THREE.Vector3 | THREE.Euler): Vector3Value => ({
  x: value.x,
  y: value.y,
  z: value.z,
});

export function applyTransform(object: THREE.Object3D, value: StageTransform) {
  object.position.set(value.position.x, value.position.y, value.position.z);
  object.rotation.set(value.rotation.x, value.rotation.y, value.rotation.z);
  object.scale.set(value.scale.x, value.scale.y, value.scale.z);
}

export function applyImportedAnimation(
  imported: Map<string, ImportedRuntime>,
  value: StageSampleObject,
) {
  if (value.kind !== "gltf") return;
  const binding = imported.get(value.id);
  if (!binding?.mixer) return;
  const clip = value.motion
    ? selectStageAnimation(binding.clips, value.motion.preset)
    : undefined;
  if (binding.activeClip !== clip) {
    binding.mixer.stopAllAction();
    if (clip) binding.mixer.clipAction(clip).reset().play();
    // Leaving a clip must return the skeleton to its authored rest pose;
    // stopAllAction alone leaves bones at the last sampled pose.
    else
      for (const part of binding.restPose) {
        part.object.position.copy(part.position);
        part.object.quaternion.copy(part.quaternion);
        part.object.scale.copy(part.scale);
      }
    binding.activeClip = clip;
  }
  binding.mixer.setTime(
    clip && value.motion ? value.motionTime * value.motion.speed : 0,
  );
}

export function poseJoints(group: THREE.Object3D, value: StageSampleObject) {
  if (value.kind !== "person") return;
  const pose = sampleJointPose(value.motion, value.motionTime);
  const hips = group.getObjectByName("hips");
  if (hips) hips.position.y = STAGE_PERSON_REST_HIPS_Y + pose.hipsY;
  for (const side of ["left", "right"] as const) {
    const hip = group.getObjectByName(`${side}Hip`),
      knee = group.getObjectByName(`${side}Knee`);
    const shoulder = group.getObjectByName(`${side}Shoulder`),
      elbow = group.getObjectByName(`${side}Elbow`);
    if (hip) hip.rotation.x = pose[`${side}Hip`];
    if (knee) knee.rotation.x = pose[`${side}Knee`];
    if (shoulder)
      shoulder.rotation.set(
        pose[`${side}ShoulderX`],
        0,
        side === "right" ? pose.rightShoulderZ : 0,
      );
    if (elbow) elbow.rotation.x = pose[`${side}Elbow`];
  }
}

export function isolateStageMaterials(root: THREE.Object3D) {
  const copies = new Map<THREE.Material, THREE.Material>();
  const copy = (source: THREE.Material) => {
    const existing = copies.get(source);
    if (existing) return existing;
    const material = source.clone();
    const original = originalMaterials.get(source);
    if (original) Object.assign(material, original);
    copies.set(source, material);
    return material;
  };
  root.traverse((child) => {
    if (child instanceof THREE.Mesh)
      child.material = Array.isArray(child.material) ? child.material.map(copy) : copy(child.material);
  });
  return new Set(copies.values());
}

const originalMaterials = new WeakMap<THREE.Material, { opacity: number; transparent: boolean }>();

export function applyStageOpacity(root: THREE.Object3D, opacity: number) {
  root.traverse((child) => {
    if (!(child instanceof THREE.Mesh)) return;
    for (const material of Array.isArray(child.material) ? child.material : [child.material]) {
      let base = originalMaterials.get(material);
      if (!base) {
        base = { opacity: material.opacity, transparent: material.transparent };
        originalMaterials.set(material, base);
      }
      material.opacity = opacity * base.opacity;
      const transparent = opacity < 1 || base.transparent;
      if (material.transparent !== transparent) {
        material.transparent = transparent;
        material.needsUpdate = true;
      }
    }
  });
}

export function missingStageModel(stage: LocalStageDocument, runtime: Pick<StageRuntime, "imported" | "root">) {
  return stage.objects.find((object) => {
    if (object.kind !== "gltf" || !object.visible || object.opacity === 0) return false;
    const group = runtime.imported.get(object.id)?.root;
    return !object.source || !group || group.parent !== runtime.root ||
      group.userData.placeholder || group.userData.assetSource !== object.source;
  });
}

/** Pose the scene's objects as a sample has them at its time. The camera is not this
 * function's: a thumbnail poses the objects for its own frame and then for the
 * viewport's, and the viewport's camera is never moved. The viewport camera is the
 * director's own view; stage cameras are drawn by poseCameraFor() in separate passes. */
export function displayObjects(runtime: StageRuntime, pose: StageSample) {
  // The gizmo owns object transforms while a drag is in flight; an async
  // GLTF-load or undo re-pose must not stomp it.
  if (
    runtime.translate.dragging ||
    runtime.rotate.dragging ||
    runtime.scale.dragging
  )
    return;
  for (const child of runtime.root.children) {
    const data = pose.objects.find(
      (item) => item.id === child.userData.objectId,
    );
    if (data) {
      applyTransform(child, data);
      child.visible = data.visible;
      applyStageOpacity(child, data.opacity);
      poseJoints(child, data);
      applyImportedAnimation(runtime.imported, data);
    }
  }
}

export function disposeObject(object: THREE.Object3D) {
  const materials = new Set<THREE.Material>();
  object.traverse((child) => {
    if (child instanceof THREE.Mesh || child instanceof THREE.LineSegments) {
      child.geometry.dispose();
      (Array.isArray(child.material)
        ? child.material
        : [child.material]
      ).forEach((material) => materials.add(material));
    }
  });
  materials.forEach((material) => material.dispose());
}

/** The one selected object glows faintly and nothing else does. It is a mark of the
 * viewport, not of the scene: a thumbnail pictures the scene without it and puts it
 * back by calling this again. */
export function tintStageSelection(
  root: THREE.Group,
  selectedId: string | null,
) {
  root.traverse((child) => {
    if (!(child instanceof THREE.Mesh)) return;
    let owner: THREE.Object3D | null = child;
    while (owner && !owner.userData.objectId) owner = owner.parent;
    for (const material of Array.isArray(child.material) ? child.material : [child.material]) {
      if (material.emissive instanceof THREE.Color)
        material.emissive.set(owner?.userData.objectId === selectedId ? "#1e1536" : "#000000");
    }
  });
}

/** The aspect of an output size, as its width divided by its height. */
export const aspectOf = (size: { width: number; height: number }) =>
  size.width / size.height;

/** The shape of what a preview source shows. A camera that has an aspect of its own is
 * previewed in that shape; a camera without one, and the Storyboard, take the stage's.
 * The Storyboard is cut from its cameras but delivered as one video, so its frame does
 * not change shape from block to block. The camera-preview frame is laid out with this
 * value and its picture is posed with the same one. */
export function previewAspectOf(
  stage: Pick<LocalStageDocument, "aspectRatio" | "cameras">,
  source: StagePreviewSource,
): number {
  const rig =
    source.kind === "camera"
      ? stage.cameras.find((camera) => camera.id === source.cameraId)
      : undefined;
  return aspectOf(stageOutputSize(rig?.aspectRatio ?? stage.aspectRatio));
}
