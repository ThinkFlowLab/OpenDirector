import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { DirectorData } from "../../contracts/generated.ts";
import { parseLocalStageValue, stageOutputSize, storedStagePreviewSource } from "./stageDocument.ts";
import { stageExportPlan } from "./stageStoryboard.ts";
import type { LoadedStageAsset } from "./stageThreeScene.ts";
import { encodeStageVideo, loadStageBackground } from "./stageVideo.ts";

async function render(data: DirectorData, sources: Record<string, string>, simplifyPeople: boolean) {
  const stage = parseLocalStageValue({ format: "opendirector-local-stage", version: 2, ...data });
  const source = storedStagePreviewSource(stage);
  const size = stageOutputSize(stage.aspectRatio);
  const plan = stageExportPlan(stage, source);
  const asset = stage.environment.backgroundAsset;
  const background = asset ? await loadStageBackground(asset, sources[asset.assetId]!) : null;
  const models = new Map<string, LoadedStageAsset>();
  try {
    const video = await encodeStageVideo({
      plan, size, background, fps: stage.fps, simplifyPeople,
      loadModel: async item => {
        const id = item.asset!.assetId;
        if (!models.has(id)) models.set(id, await new GLTFLoader().loadAsync(sources[id]!));
        return models.get(id)!;
      },
      signal: new AbortController().signal, progress: () => {},
    });
    return {
      video,
      plan: {
        ...size, cameraSource: source.kind,
        cameraId: source.kind === "camera" ? source.cameraId : null,
        durationSeconds: plan.duration, frameRate: stage.fps, simplifyPeople,
      },
    };
  } finally {
    background?.dispose();
  }
}

let result: Awaited<ReturnType<typeof render>> | undefined;
let failure: string | undefined;

export async function start(data: DirectorData, simplifyPeople = false) {
  try {
    const files = Array.from(document.querySelector("input")!.files!);
    result = await render(data, Object.fromEntries(files.map(file => [file.name, URL.createObjectURL(file)])), simplifyPeople);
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
