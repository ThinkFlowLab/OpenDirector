import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { LocalStageDocument, StageObject, StageTransform, StageAssetRole } from "./stageConsoleDocument";
import { groundedPositionY } from "./stageGrounding.ts";
import { defaultStageObjectColor, stageObjectDefaults } from "./stageObjectDefaults.ts";
import { buildObject, cloneImportedAsset } from "./stageVideo.ts";
import { resolveMediaSource } from "../../backend/creationClient.ts";
import { useAssetMedia } from "../library/useAssetMedia.tsx";
import { disposeObject, type LoadedStageAsset } from "./stageThreeScene.ts";

const THUMBNAIL_RENDER_SIZE = { width: 256, height: 192 } as const;
const THUMBNAIL_CROP_SIZE = { width: 192, height: 112 } as const;
const THUMBNAIL_ZERO_TRANSFORM: StageTransform = {
  position: { x: 0, y: 0, z: 0 },
  rotation: { x: 0, y: 0, z: 0 },
  scale: { x: 1, y: 1, z: 1 },
};

function cropStageThumbnail(source: HTMLCanvasElement): string {
  const canvas = document.createElement("canvas");
  canvas.width = THUMBNAIL_CROP_SIZE.width;
  canvas.height = THUMBNAIL_CROP_SIZE.height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Stage thumbnail canvas is unavailable");
  const cropX = Math.max(0, Math.floor((source.width - THUMBNAIL_CROP_SIZE.width) / 2));
  const cropY = Math.max(0, Math.floor((source.height - THUMBNAIL_CROP_SIZE.height) / 2));
  context.drawImage(
    source,
    cropX,
    cropY,
    THUMBNAIL_CROP_SIZE.width,
    THUMBNAIL_CROP_SIZE.height,
    0,
    0,
    THUMBNAIL_CROP_SIZE.width,
    THUMBNAIL_CROP_SIZE.height,
  );
  return canvas.toDataURL("image/png");
}

function renderStageObjectModelThumbnail(
  model: THREE.Group,
  mode: "imported" | "portrait" | "object",
): string | null {
  const frontPortrait = mode === "portrait";
  let renderer: THREE.WebGLRenderer | null = null;
  let ground: THREE.Mesh | null = null;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true });
    renderer.setPixelRatio(1);
    const frameSize = frontPortrait ? THUMBNAIL_CROP_SIZE : THUMBNAIL_RENDER_SIZE;
    renderer.setSize(frameSize.width, frameSize.height, false);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.outputColorSpace = THREE.SRGBColorSpace;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#171717");
    scene.add(new THREE.HemisphereLight("#d9e5ff", "#222222", 1.6));
    const keyLight = new THREE.DirectionalLight("#ffffff", 3.2);
    keyLight.position.set(3, 5, 4);
    keyLight.castShadow = true;
    scene.add(keyLight);
    const fillLight = new THREE.DirectionalLight("#7190c8", 1.1);
    fillLight.position.set(-3, 2, -2);
    scene.add(fillLight);

    ground = new THREE.Mesh(
      new THREE.PlaneGeometry(8, 8),
      new THREE.MeshStandardMaterial({ color: "#242424", roughness: 0.92 }),
    );
    ground.rotation.x = -Math.PI / 2;
    ground.receiveShadow = true;
    scene.add(ground);

    scene.add(model);
    scene.updateMatrixWorld(true);

    const bounds = new THREE.Box3().setFromObject(model);
    if (frontPortrait) {
      model.position.y -= bounds.min.y;
      bounds.translate(new THREE.Vector3(0, -bounds.min.y, 0));
    }
    const center = bounds.getCenter(new THREE.Vector3());
    const size = bounds.getSize(new THREE.Vector3());
    const extent = Math.max(size.x, size.y, size.z, 0.5);
    const camera = new THREE.PerspectiveCamera(32, frameSize.width / frameSize.height, 0.01, 100);
    const verticalHalfAngle = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    if (frontPortrait) {
      const fit = Math.max(size.y, size.x / camera.aspect);
      const distance = size.z / 2 + (fit * 1.2) / (2 * verticalHalfAngle);
      camera.position.set(center.x, center.y, center.z + distance);
    } else {
      const distance = extent / (2 * verticalHalfAngle);
      camera.position.set(center.x + distance * 0.85, center.y + extent * 0.25, center.z + distance * 1.15);
    }
    camera.lookAt(center);
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
    return frontPortrait ? renderer.domElement.toDataURL("image/png") : cropStageThumbnail(renderer.domElement);
  } catch {
    return null;
  } finally {
    if (ground) {
      ground.geometry.dispose();
      if (ground.material instanceof THREE.Material) ground.material.dispose();
    }
    if (mode !== "imported") disposeObject(model);
    renderer?.forceContextLoss();
    renderer?.dispose();
  }
}

export function renderStageObjectThumbnailNow(value: StageObject, loaded?: LoadedStageAsset): string | null {
  const normalized: StageObject = { ...value, ...THUMBNAIL_ZERO_TRANSFORM };
  if (loaded) {
    normalized.source = value.source;
    return renderStageObjectModelThumbnail(cloneImportedAsset(normalized, loaded), "imported");
  }
  return renderStageObjectModelThumbnail(buildObject(normalized), value.kind === "person" ? "portrait" : "object");
}

export function StageObjectPreview({ object, portrait }: {
  portrait?: string;
  object: Pick<StageObject, "kind" | "thumbnailCapture" | "thumbnailSource">;
}) {
  const thumbnail = portrait ?? object.thumbnailCapture ?? object.thumbnailSource;
  const media = useAssetMedia(thumbnail);
  const ready = Boolean(thumbnail && media.state === "ready" && media.src);
  return (
    <span
      className="cw-stage-object-preview" data-stage-object-kind={object.kind}
      data-thumbnail-state={ready ? "ready" : "empty"} aria-hidden="true"
    >
      {ready ? <img src={media.src} alt="" /> : <span className="cw-stage-object-preview-empty" />}
    </span>
  );
}

export function materializeStageThumbnails(stage: LocalStageDocument): LocalStageDocument {
  let changed = false;
  const objects = stage.objects.map((object) => {
    if (
      object.locked ||
      object.thumbnailAsset ||
      object.thumbnailCapture ||
      object.thumbnailSource ||
      object.kind === "gltf"
    )
      return object;
    const thumbnailCapture = renderStageObjectThumbnailNow(object);
    if (!thumbnailCapture) return object;
    changed = true;
    return { ...object, thumbnailCapture };
  });
  return changed ? { ...stage, objects } : stage;
}

export function createStageObjectTemplate(kind: StageObject["kind"], name: string, id: string): StageObject {
  return {
    id,
    kind,
    name,
    color: defaultStageObjectColor(kind),
    position: { x: 0, y: 0, z: 0 },
    ...stageObjectDefaults(),
  };
}

export function groundedPlacementY(
  value: StageObject,
  desiredY: number,
  sourceGroup?: THREE.Object3D,
): number {
  if (value.kind === "gltf" && !sourceGroup) return desiredY;
  const probe = sourceGroup
    ? sourceGroup.clone(true)
    : buildObject({
        ...value,
        position: { ...value.position, y: desiredY },
        rotation: { x: 0, y: 0, z: 0 },
        scale: { x: 1, y: 1, z: 1 },
      });
  if (sourceGroup) {
    probe.position.set(0, 0, 0);
    probe.rotation.set(0, 0, 0);
    probe.scale.set(1, 1, 1);
  }
  const nextY = groundedPositionY(probe, desiredY);
  if (!sourceGroup) disposeObject(probe);
  return nextY;
}

export type StageModelFile = {
  blob: Blob;
  name: string;
  role: StageAssetRole;
  format: NonNullable<StageObject["format"]>;
};

export function importedStageObject(
  { name, role, format }: StageModelFile, source: string, loaded: LoadedStageAsset,
): StageObject {
  const object: StageObject = {
    ...createStageObjectTemplate("gltf", name, crypto.randomUUID()),
    role, format, source,
    animationNames: loaded.animations.map((clip, index) => clip.name.trim() || `animation_${index}`),
    hasAnimation: loaded.animations.length > 0,
    position: { x: 0, y: groundedPositionY(loaded.scene, 0), z: 0 },
  };
  const thumbnail = renderStageObjectThumbnailNow(object, loaded);
  if (thumbnail) object.thumbnailCapture = thumbnail;
  return object;
}

export async function loadStageAsset(source: string): Promise<LoadedStageAsset> {
  const resolved = await resolveMediaSource(source);
  if (!resolved) throw new Error("Stage asset source is missing.");
  const loaded = await new GLTFLoader().loadAsync(resolved);
  return { scene: loaded.scene, animations: loaded.animations };
}
