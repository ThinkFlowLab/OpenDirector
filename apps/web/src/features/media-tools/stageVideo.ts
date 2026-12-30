import * as THREE from "three";
import { clone as cloneSkinnedObject } from "three/addons/utils/SkeletonUtils.js";
import type { AssetRef } from "../../contracts/generated.ts";
import { encodeMp4 } from "../timeline/mp4Export.ts";
import type { StageObject } from "./stageDocument.ts";
import { projectStageEnvironment } from "./stageEnvironment.ts";
import { buildStagePerson } from "./stagePerson.ts";
import type { stageExportPlan } from "./stageStoryboard.ts";
import { poseStagePreviewCamera } from "./stageStoryboardThumbnailRender.ts";
import {
  addStageEnvironment, applyStageEnvironment, applyStageSample, applyTransform, disposeObject, isolateStageMaterials,
  type ImportedRuntime, type LoadedStageAsset, type RestPose,
} from "./stageThreeScene.ts";

export async function loadStageBackground(asset: AssetRef, url: string) {
  const texture = await new THREE.TextureLoader().loadAsync(url);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.userData.stageBackground = { ...asset };
  return texture;
}

export function buildObject(value: StageObject): THREE.Group {
  if (value.kind === "person" || value.kind === "simplePerson") {
    const person = buildStagePerson(value.color, value.kind === "simplePerson");
    person.userData.objectId = value.id;
    person.userData.objectKind = value.kind;
    applyTransform(person, value);
    return person;
  }
  const group = new THREE.Group();
  group.userData.objectId = value.id;
  group.userData.objectKind = value.kind;
  if (value.kind === "gltf") {
    group.userData.assetSource = value.source;
    group.userData.placeholder = true;
  }
  const material = new THREE.MeshStandardMaterial({ color: value.color, roughness: 0.58, metalness: 0.08 });
  const add = (
    geometry: THREE.BufferGeometry,
    x: number,
    y: number,
    z: number,
  ) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(x, y, z);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    group.add(mesh);
  };
  if (value.kind === "box") add(new THREE.BoxGeometry(1, 1, 1), 0, 0.5, 0);
  else if (value.kind === "sphere")
    add(new THREE.SphereGeometry(0.6, 32, 24), 0, 0.6, 0);
  else if (value.kind === "cylinder")
    add(new THREE.CylinderGeometry(0.5, 0.5, 1.4, 32), 0, 0.7, 0);
  else if (value.kind === "cone")
    add(new THREE.ConeGeometry(0.6, 1.4, 32), 0, 0.7, 0);
  else if (value.kind === "pyramid")
    add(new THREE.ConeGeometry(0.7, 1.2, 4), 0, 0.6, 0);
  else if (value.kind === "torus")
    add(new THREE.TorusGeometry(0.55, 0.2, 20, 40), 0, 0.75, 0);
  else if (value.kind === "plane") {
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), material);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.y = 0.02;
    mesh.receiveShadow = true;
    group.add(mesh);
  } else if (value.kind === "capsule")
    add(new THREE.CapsuleGeometry(0.35, 0.9, 8, 16), 0, 0.8, 0);
  else if (value.kind === "disk")
    add(new THREE.CylinderGeometry(0.8, 0.8, 0.12, 40), 0, 0.06, 0);
  else if (value.kind === "arc")
    add(new THREE.TorusGeometry(0.7, 0.16, 16, 40, Math.PI), 0, 0.16, 0);
  else if (value.kind === "halfCylinder")
    add(new THREE.CylinderGeometry(0.6, 0.6, 1.2, 32, 1, false, 0, Math.PI), 0, 0.6, 0);
  else if (value.kind === "gltf") {
    material.transparent = true;
    material.opacity = 0.35;
    add(new THREE.BoxGeometry(1, 1, 1), 0, 0.5, 0);
  }
  applyTransform(group, value);
  return group;
}

export function cloneImportedAsset(
  value: StageObject,
  loaded: LoadedStageAsset,
): THREE.Group {
  const group = new THREE.Group();
  group.userData.objectId = value.id;
  group.userData.objectKind = value.kind;
  group.userData.assetSource = value.source;
  group.add(cloneSkinnedObject(loaded.scene));
  applyTransform(group, value);
  group.traverse((child) => {
    if (child instanceof THREE.Mesh) {
      child.castShadow = true;
      child.receiveShadow = true;
    }
  });
  return group;
}
export function createImportedRuntime(item: StageObject, model: LoadedStageAsset): ImportedRuntime {
  const group = cloneImportedAsset(item, model);
  const clips = model.animations;
  const restPose: RestPose[] = [];
  for (const child of group.children)
    child.traverse((object) => {
      restPose.push({
        object,
        position: object.position.clone(),
        quaternion: object.quaternion.clone(),
        scale: object.scale.clone(),
      });
    });
  return {
    root: group,
    materials: isolateStageMaterials(group),
    clips,
    mixer: clips.length ? new THREE.AnimationMixer(group) : undefined,
    restPose,
  };
}

export async function encodeStageVideo({
  plan, size, fps, simplifyPeople, background, loadModel, signal, progress,
}: {
  plan: ReturnType<typeof stageExportPlan>;
  size: { width: number; height: number };
  fps: number;
  simplifyPeople?: boolean;
  background: THREE.Scene["background"];
  loadModel: (item: StageObject) => Promise<LoadedStageAsset | undefined>;
  signal: AbortSignal;
  progress: (fraction: number) => void;
}) {
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  const scene = new THREE.Scene();
  const root = new THREE.Group();
  const imported = new Map<string, ImportedRuntime>();
  try {
    renderer.setSize(size.width, size.height);
    renderer.shadowMap.enabled = true;
    addStageEnvironment(scene);
    applyStageEnvironment(scene, projectStageEnvironment(plan.stage), undefined, renderer);
    if (plan.stage.environment.backgroundAsset) scene.background = background;
    scene.add(root);
    for (const item of plan.stage.objects) {
      if (item.kind !== "gltf") {
        const simple = simplifyPeople && item.kind === "person";
        root.add(buildObject(simple ? { ...item, kind: "simplePerson" } : item));
        continue;
      }
      const model = await loadModel(item);
      if (!model) continue;
      signal.throwIfAborted();
      const binding = createImportedRuntime(item, model);
      root.add(binding.root);
      imported.set(item.id, binding);
    }
    const aspect = size.width / size.height;
    const camera = new THREE.PerspectiveCamera(45, aspect, 0.05, 1000);
    return await encodeMp4({
      canvas: renderer.domElement,
      duration: plan.duration,
      fps,
      millisecondEndpoint: plan.source.kind === "storyboard",
      signal,
      progress,
      draw: (at) => {
        const pose = plan.sampleAt(at);
        poseStagePreviewCamera(camera, pose.camera, aspect);
        applyStageSample(root, imported, pose);
        renderer.render(scene, camera);
      },
    });
  } finally {
    for (const binding of imported.values()) {
      binding.root.removeFromParent();
      binding.materials?.forEach(material => material.dispose());
    }
    scene.traverse(child => {
      if (child instanceof THREE.DirectionalLight) child.shadow.dispose();
    });
    disposeObject(scene);
    renderer.forceContextLoss();
    renderer.dispose();
  }
}
