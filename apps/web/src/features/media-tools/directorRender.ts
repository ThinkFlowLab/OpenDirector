import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { DirectorData } from "../../contracts/generated.ts";
import { parseLocalStageValue, stageOutputSize, storedStagePreviewSource } from "./stageDocument.ts";
import { projectStageEnvironment } from "./stageEnvironment.ts";
import { stageExportPlan } from "./stageStoryboard.ts";
import { applyStageEnvironment, isolateStageMaterials, type ImportedRuntime, type LoadedStageAsset } from "./stageThreeScene.ts";
import { addStageEnvironment } from "./stageViewportRuntime.ts";
import {
  applyStageBackground, buildObject, cloneImportedAsset, createImportedRuntime, encodeStageVideo,
} from "./stageVideo.ts";

async function render(data: DirectorData, sources: Record<string, string>) {
  const stage = parseLocalStageValue({ format: "opendirector-local-stage", version: 2, ...data });
  const source = storedStagePreviewSource(stage);
  const size = stageOutputSize(stage.aspectRatio);
  const plan = stageExportPlan(stage, source);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  try {
    renderer.setSize(size.width, size.height);
    renderer.shadowMap.enabled = true;
    const scene = new THREE.Scene();
    addStageEnvironment(scene);
    const descriptor = projectStageEnvironment(stage);
    applyStageEnvironment(scene, descriptor, undefined, renderer);
    if (descriptor.backgroundAsset && !await applyStageBackground(
      scene, descriptor, async (asset) => sources[asset.assetId]!,
    )) throw new Error("background");
    const root = new THREE.Group();
    scene.add(root);
    const renderImported = new Map<string, ImportedRuntime>();
    const models = new Map<string, LoadedStageAsset>();
    for (const item of stage.objects) {
      if (item.kind !== "gltf") {
        root.add(buildObject(item));
        continue;
      }
      const id = item.asset!.assetId;
      if (!models.has(id)) models.set(id, await new GLTFLoader().loadAsync(sources[id]!));
      const model = models.get(id)!;
      const group = cloneImportedAsset(item, model);
      isolateStageMaterials(group);
      root.add(group);
      renderImported.set(item.id, createImportedRuntime(group, model.animations));
    }
    const video = await encodeStageVideo({
      renderer, scene, root, renderImported, size, plan, source, fps: stage.fps,
      signal: new AbortController().signal, progress: () => {},
    });
    return {
      video,
      plan: {
        ...size, cameraSource: source.kind,
        cameraId: source.kind === "camera" ? source.cameraId : null,
        durationSeconds: plan.duration, frameRate: stage.fps,
      },
    };
  } finally {
    renderer.forceContextLoss();
    renderer.dispose();
  }
}

let result: Awaited<ReturnType<typeof render>> | undefined;
let failure: string | undefined;

export async function start(data: DirectorData) {
  try {
    const files = Array.from(document.querySelector("input")!.files!);
    result = await render(data, Object.fromEntries(files.map(file => [file.name, URL.createObjectURL(file)])));
  } catch (error) {
    failure = String(error);
  }
}

export function status() {
  if (failure) return { error: failure };
  return result && { plan: result.plan, size: result.video.size };
}

export function chunk(start: number, end: number) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]!);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(result!.video.slice(start, end));
  });
}
