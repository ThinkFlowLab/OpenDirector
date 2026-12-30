import * as THREE from "three";
import { STAGE_PERSON_REST_HIPS_Y } from "./stagePerson.ts";
import type { OrbitControls } from "three/addons/controls/OrbitControls.js";
import type { TransformControls } from "three/addons/controls/TransformControls.js";
import {
  sameStageAsset, sampleStageCameraRigPose, stageCameraEndpointId, stageMotionPath, stageOutputSize,
  type StageCamera, type StageCameraEndpointKind, type LocalStageDocument, type StagePreviewSource,
  type StageSample, type StageSampleObject, type StageTransform, type Vector3Value,
} from "./stageDocument.ts";
import { STAGE_GROUND_NAME, STAGE_LIGHT_NAMES, type StageEnvironmentDescriptor } from "./stageEnvironment.ts";
import { updateStageGroundFade } from "./stageGroundFade.ts";
import type { StageStoryboardThumbnailShot } from "./stageStoryboardThumbnail.ts";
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

export type CameraHelperRuntime = ReturnType<typeof buildCameraRigHelper>;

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
  helpers: THREE.Group;
  cameraHelpers: THREE.Group;
  cameraRigs: Map<string, CameraHelperRuntime>;
  imported: Map<string, ImportedRuntime>;
  assetCache: Map<string, Promise<LoadedStageAsset>>;
  previewFov: number | null;
  photograph: (cameraId: string, start: number) => StageStoryboardThumbnailShot;
}

export const STAGE_UNDERGROUND_GROUND_OPACITY = 0.45;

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

export function addStageEnvironment(scene: THREE.Scene) {
  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(200, 200),
    new THREE.MeshStandardMaterial({ color: 0x202737, roughness: 1 }),
  );
  ground.name = STAGE_GROUND_NAME;
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.01;
  ground.receiveShadow = true;
  scene.add(ground);
  const hemisphere = new THREE.HemisphereLight(0xffffff, 0x2a2a2a, 2.4);
  hemisphere.name = STAGE_LIGHT_NAMES.hemisphere;
  scene.add(hemisphere);
  const light = new THREE.DirectionalLight(0xffffff, 3.5);
  light.name = STAGE_LIGHT_NAMES.key;
  light.position.set(5, 10, 6);
  light.castShadow = true;
  light.shadow.mapSize.set(2048, 2048);
  scene.add(light);
  const fill = new THREE.DirectionalLight(0xffffff, 1.6);
  fill.name = STAGE_LIGHT_NAMES.fill;
  fill.position.set(-6, 5, -5);
  scene.add(fill);
  return { ground, light };
}

export function hasStageBackground(scene: THREE.Scene, asset: StageEnvironmentDescriptor["backgroundAsset"]) {
  const texture = scene.background;
  return !!asset && texture instanceof THREE.Texture && sameStageAsset(texture.userData.stageBackground, asset);
}

export function applyStageEnvironment(
  scene: THREE.Scene,
  descriptor: StageEnvironmentDescriptor,
  groundVisible = descriptor.ground.visible,
  renderer?: THREE.WebGLRenderer,
) {
  if (!hasStageBackground(scene, descriptor.backgroundAsset))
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
    updateStageGroundFade(ground.material, descriptor.backgroundColor, descriptor.backgroundAsset === null);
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

export function stageObjectGroup(root: THREE.Object3D | undefined, id: string | null) {
  return root?.children.find((child) => child.userData.objectId === id);
}

export function readTransform(group: THREE.Object3D): StageTransform {
  return { position: vector(group.position), rotation: vector(group.rotation), scale: vector(group.scale) };
}

export function applyTransform(object: THREE.Object3D, value: StageTransform) {
  object.position.set(value.position.x, value.position.y, value.position.z);
  object.rotation.set(value.rotation.x, value.rotation.y, value.rotation.z);
  object.scale.set(value.scale.x, value.scale.y, value.scale.z);
}

function applyImportedAnimation(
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
    else
      for (const part of binding.restPose) {
        part.object.position.copy(part.position);
        part.object.quaternion.copy(part.quaternion);
        part.object.scale.copy(part.scale);
      }
    binding.activeClip = clip;
  }
  binding.mixer.setTime(clip && value.motion ? value.motionTime * value.motion.speed : 0);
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
      shoulder.rotation.set(pose[`${side}ShoulderX`], 0, side === "right" ? pose.rightShoulderZ : 0);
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

export function isStageTransforming(runtime: Pick<StageRuntime, "translate" | "rotate" | "scale"> | null) {
  return !!runtime && (runtime.translate.dragging || runtime.rotate.dragging || runtime.scale.dragging);
}

export function displayObjects(runtime: StageRuntime, pose: StageSample) {
  if (isStageTransforming(runtime)) return;
  applyStageSample(runtime.root, runtime.imported, pose);
}

export function applyStageSample(root: THREE.Group, imported: Map<string, ImportedRuntime>, pose: StageSample) {
  for (const child of root.children) {
    const data = pose.objects.find((item) => item.id === child.userData.objectId);
    if (data) {
      applyTransform(child, data);
      child.visible = data.visible;
      applyStageOpacity(child, data.opacity);
      poseJoints(child, data);
      applyImportedAnimation(imported, data);
    }
  }
}

export function disposeObject(object: THREE.Object3D) {
  const materials = new Set<THREE.Material>();
  object.traverse((child) => {
    if (child instanceof THREE.Mesh || child instanceof THREE.Line) {
      child.geometry.dispose();
      (Array.isArray(child.material)
        ? child.material
        : [child.material]
      ).forEach((material) => materials.add(material));
    }
  });
  materials.forEach((material) => material.dispose());
}

export function syncStageMotionGuides(
  { helpers, root }: Pick<StageRuntime, "helpers" | "root">,
  { objects, duration }: Pick<LocalStageDocument, "objects" | "duration">,
) {
  disposeObject(helpers);
  helpers.clear();
  const children = new Map(root.children.map((child) => [child.userData.objectId, child]));
  const box = new THREE.Box3();
  const line = (points: THREE.Vector3[], color: number) =>
    helpers.add(new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(points),
      new THREE.LineBasicMaterial({ color }),
    ));
  for (const object of objects) {
    if (!object.visible) continue;
    const path = stageMotionPath(object, duration);
    if (path.length) line(path.map(({ x, z }) => new THREE.Vector3(x, 0.02, z)), 0x8e76d1);
    const child = children.get(object.id);
    if (!child) continue;
    box.setFromObject(child);
    if (box.isEmpty() || box.max.y <= 0.05) continue;
    const { x, z } = object.position;
    line([new THREE.Vector3(x, 0, z), new THREE.Vector3(x, box.max.y, z)], 0x535b76);
  }
}

const CAMERA_HELPER_DISPLAY_SCALE = 0.25;

function buildCameraRigHelper(cameraId: string) {
  function endpoint(kind: StageCameraEndpointKind) {
    const body = kind === "camera";
    const color = body ? 0x8ea6ff : 0xffc861;
    const group = new THREE.Group();
    group.userData.cameraEndpoint = { id: stageCameraEndpointId(cameraId, kind), cameraId, kind };
    group.scale.setScalar(body ? CAMERA_HELPER_DISPLAY_SCALE : 0.4);
    const marker = new THREE.Mesh(
      body ? new THREE.BoxGeometry(0.36, 0.24, 0.44) : new THREE.SphereGeometry(0.12, 16, 12),
      new THREE.MeshBasicMaterial({ color }),
    );
    if (body) marker.position.z = -0.08;
    group.add(marker);
    const hitTarget = new THREE.Mesh(
      new THREE.SphereGeometry(body ? 0.24 : 0.2, 8, 6),
      new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }),
    );
    hitTarget.userData.cameraEndpoint = group.userData.cameraEndpoint;
    const guide = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color }));
    function select(selected: boolean) {
      marker.material.color.set(selected ? 0xffffff : color);
      guide.material.color.copy(marker.material.color);
    }
    return { group, hitTarget, guide, select };
  }

  const root = new THREE.Group();
  root.userData.cameraRigId = cameraId;
  const camera = endpoint("camera");
  const viewpoint = endpoint("viewpoint");
  camera.guide.geometry.setIndex([0, 1, 0, 2, 0, 3, 0, 4, 1, 2, 2, 3, 3, 4, 4, 1]);
  root.add(camera.group, viewpoint.group, camera.hitTarget, viewpoint.hitTarget, viewpoint.guide, camera.guide);
  return { root, camera, viewpoint };
}

function updateGuide(line: THREE.LineSegments, points: THREE.Vector3[]) {
  line.geometry.setFromPoints(points);
  line.geometry.boundingBox = null;
  line.geometry.boundingSphere = null;
}

function positionCameraRig({ camera, viewpoint }: CameraHelperRuntime, pose: StageCamera, ratio: string) {
  const origin = camera.group.position.copy(pose.position);
  const target = viewpoint.group.position.copy(pose.target);
  camera.group.lookAt(target);
  camera.group.rotateZ(-(pose.roll ?? 0));
  camera.hitTarget.position.copy(origin);
  viewpoint.hitTarget.position.copy(target);
  updateGuide(viewpoint.guide, [origin, target]);

  const distance = Math.max(1.2, origin.distanceTo(target) * 0.35) * CAMERA_HELPER_DISPLAY_SCALE;
  const [width, height] = ratio.split(":").map(Number);
  const halfHeight = distance * Math.tan(THREE.MathUtils.degToRad(pose.fov) / 2);
  const halfWidth = halfHeight * ((width ?? 16) / (height ?? 9));
  const center = origin.clone().addScaledVector(target.clone().sub(origin).normalize(), distance);
  const right = new THREE.Vector3(-1, 0, 0).applyQuaternion(camera.group.quaternion);
  const up = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.group.quaternion);
  const corner = (x: number, y: number) => center.clone().addScaledVector(right, x).addScaledVector(up, y);
  updateGuide(camera.guide, [
    origin,
    corner(halfWidth, halfHeight),
    corner(-halfWidth, halfHeight),
    corner(-halfWidth, -halfHeight),
    corner(halfWidth, -halfHeight),
  ]);
}

export function syncStageCameraRigs(
  { cameraRigs, cameraHelpers }: Pick<StageRuntime, "cameraRigs" | "cameraHelpers">,
  { cameras, aspectRatio }: Pick<LocalStageDocument, "cameras" | "aspectRatio">,
  time: number,
) {
  const ids = new Set(cameras.map((rig) => rig.id));
  for (const [id, helper] of cameraRigs) {
    if (ids.has(id)) continue;
    helper.root.removeFromParent();
    disposeObject(helper.root);
    cameraRigs.delete(id);
  }
  for (const rig of cameras) {
    let helper = cameraRigs.get(rig.id);
    if (!helper) {
      helper = buildCameraRigHelper(rig.id);
      cameraRigs.set(rig.id, helper);
      cameraHelpers.add(helper.root);
    }
    positionCameraRig(helper, sampleStageCameraRigPose(rig, time), rig.aspectRatio ?? aspectRatio);
  }
}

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

export const aspectOf = (size: { width: number; height: number }) =>
  size.width / size.height;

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

export const directorView = (viewport: Pick<StageRuntime, "camera" | "controls">): StageCamera => ({
  position: { x: viewport.camera.position.x, y: viewport.camera.position.y, z: viewport.camera.position.z },
  target: { x: viewport.controls.target.x, y: viewport.controls.target.y, z: viewport.controls.target.z },
  fov: viewport.camera.fov,
});
