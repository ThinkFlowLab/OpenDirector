import { parseLocalStageValue, stageOutputSize, sampleStagePreview, type StageSample, type LocalStageDocument } from "./stageDocument.ts";
import { projectStageEnvironment, STAGE_GROUND_NAME } from "./stageEnvironment.ts";
import { updateStageInfiniteGrid, updateStageInfiniteGridObjects } from "./stageInfiniteGrid.ts";
import { captureStageStoryboardThumbnail, poseStagePreviewCamera } from "./stageStoryboardThumbnailRender.ts";
import { encodeStageVideo } from "./stageVideo.ts";
import type { StageDraftController } from "./stageDraftController";
import type { StageViewportLiveInputs } from "./stageEditorTypes";
import {
  applyStageEnvironment, aspectOf, displayObjects, setStageGroundReveal,
  STAGE_UNDERGROUND_GROUND_OPACITY, hasStageBackground, missingStageModel, type StageRuntime,
} from "./stageThreeScene.ts";
import * as THREE from "three";
import type { Translate } from "../../i18n/I18nProvider.tsx";

export function hideDirectorOnlyLayers(
  runtime: Pick<StageRuntime, "cameraHelpers" | "helpers" | "grid" | "translate" | "rotate" | "scale">,
  mode: "preview" | "capture" = "capture",
): () => void {
  const layers = [
    runtime.cameraHelpers, runtime.translate.getHelper(), runtime.rotate.getHelper(), runtime.scale.getHelper(),
  ];
  const hidden: THREE.Object3D[] = mode === "capture" ? [...layers, runtime.helpers, runtime.grid] : layers;
  const visibility = hidden.map(layer => layer.visible);
  for (const layer of hidden) layer.visible = false;
  return () => hidden.forEach((layer, i) => { layer.visible = visibility[i]!; });
}

function outputAssetError(
  value: LocalStageDocument,
  current: Pick<StageRuntime, "imported" | "root" | "scene">,
  t: Translate,
) {
  const missing = missingStageModel(value, current);
  if (missing) return t("editors.stage.ui.outputModelMissing", { name: missing.name });
  const asset = value.environment.backgroundAsset;
  if (asset && !hasStageBackground(current.scene, asset))
    return t("editors.stage.ui.outputBackgroundMissing");
  return null;
}

type VideoOptions = Parameters<typeof encodeStageVideo>[0];

export function stageCapture(
  getRuntime: () => StageRuntime | null,
  draft: Pick<StageDraftController, "stage" | "previewSource">,
  readLive: () => Pick<StageViewportLiveInputs, "time" | "flags" | "editingSample" | "environment" | "translate">,
  retryAssets: () => void,
) {
  const requireRenderer = () => {
    const current = getRuntime();
    if (!current) throw new Error(readLive().translate("editors.stage.ui.rendererNotReady"));
    return current;
  };
  const requireAssets = (stage: LocalStageDocument, current: StageRuntime) => {
    const issue = outputAssetError(stage, current, readLive().translate);
    if (issue) {
      retryAssets();
      throw new Error(issue);
    }
  };
  const captureStill = (mode: "still" | "cover") => {
    const t = readLive().translate;
    const current = mode === "cover" ? getRuntime() : requireRenderer();
    if (!current) return;
    if (mode === "cover") {
      if (outputAssetError(draft.stage, current, t)) return;
    } else requireAssets(draft.stage, current);
    const size = stageOutputSize(draft.stage.aspectRatio);
    const dom = current.renderer.domElement;
    const previous = current.renderer.getSize(new THREE.Vector2());
    const ratio = current.renderer.getPixelRatio();
    const environment = projectStageEnvironment(parseLocalStageValue(draft.stage, t));
    const ground = current.scene.getObjectByName(STAGE_GROUND_NAME);
    const previousGroundVisible = ground?.visible ?? false;
    const previousGroundReveal =
      ground instanceof THREE.Mesh &&
      ground.material instanceof THREE.MeshStandardMaterial &&
      ground.material.transparent &&
      ground.material.opacity === STAGE_UNDERGROUND_GROUND_OPACITY;
    const source = draft.previewSource;
    const frame = sampleStagePreview(draft.stage, source, readLive().time, t);
    const shape = aspectOf(size);
    const stillCamera = new THREE.PerspectiveCamera(frame.camera.fov, shape, 0.05, 1000);
    poseStagePreviewCamera(stillCamera, frame.camera, shape);
    current.renderer.setPixelRatio(1);
    current.renderer.setSize(size.width, size.height, false);
    const restoreDirectorLayers = hideDirectorOnlyLayers(current);
    try {
      if (ground instanceof THREE.Mesh) setStageGroundReveal(ground, false);
      applyStageEnvironment(current.scene, environment, undefined, current.renderer);
      displayObjects(current, frame);
      current.renderer.render(current.scene, stillCamera);
      return dom.toDataURL("image/png");
    } finally {
      current.renderer.setPixelRatio(ratio);
      current.renderer.setSize(previous.x, previous.y, false);
      const restoredEnvironment = readLive().environment;
      applyStageEnvironment(
        current.scene,
        restoredEnvironment,
        restoredEnvironment.ground.visible && readLive().flags.ground,
        current.renderer,
      );
      if (ground instanceof THREE.Mesh) {
        ground.visible = previousGroundVisible;
        setStageGroundReveal(ground, previousGroundReveal);
      }
      restoreDirectorLayers();
      displayObjects(current, readLive().editingSample);
      updateStageInfiniteGridObjects(current.grid, current.root);
      updateStageInfiniteGrid(current.grid, current.camera);
      current.renderer.render(current.scene, current.camera);
    }
  };

  const prepareVideo = (plan: VideoOptions["plan"]) => {
    const current = requireRenderer();
    requireAssets(plan.stage, current);
    return (options: Pick<VideoOptions, "size" | "fps" | "simplifyPeople" | "signal" | "progress">) => {
      const t = readLive().translate;
      const issue = outputAssetError(plan.stage, current, t);
      if (issue) throw new Error(issue);
      return encodeStageVideo({
        ...options, plan, background: current.scene.background,
        loadModel: async item => {
          if (!item.visible || item.opacity === 0) return;
          const model = await current.assetCache.get(item.asset?.assetId ?? item.source ?? "");
          if (!model) throw new Error(t("editors.stage.ui.outputModelMissing", { name: item.name }));
          return model;
        },
      });
    };
  };
  const capturePreview = (sample: StageSample, previewSize: { width: number; height: number }, overlays?: THREE.Group) => {
    const current = requireRenderer();
    const sceneAspect = previewSize.width / previewSize.height;
    const previousSize = current.renderer.getSize(new THREE.Vector2());
    const previousRatio = current.renderer.getPixelRatio();
    const resizeBuffer =
      current.renderer.domElement.width < previewSize.width ||
      current.renderer.domElement.height < previewSize.height;
    if (resizeBuffer) {
      current.renderer.setPixelRatio(1);
      current.renderer.setSize(previewSize.width, previewSize.height, false);
    }
    try {
      return captureStageStoryboardThumbnail(
        {
          renderer: current.renderer,
          scene: current.scene,
          hideViewport: () => {
            const restore = hideDirectorOnlyLayers(current);
            const gridPosition = current.grid.position.clone();
            if (overlays) {
              current.scene.add(overlays);
              current.grid.visible = true;
              const gridCamera = new THREE.PerspectiveCamera(sample.camera.fov, sceneAspect, 0.05, 1000);
              poseStagePreviewCamera(gridCamera, sample.camera, sceneAspect);
              updateStageInfiniteGrid(current.grid, gridCamera);
            }
            return () => {
              overlays?.removeFromParent();
              current.grid.position.copy(gridPosition);
              updateStageInfiniteGrid(current.grid, current.camera);
              restore();
            };
          },
          pose: (frame) => displayObjects(current, frame),
          show: () => {
            displayObjects(current, readLive().editingSample);
          },
        },
        sample,
        previewSize,
      );
    } finally {
      if (resizeBuffer) {
        current.renderer.setPixelRatio(previousRatio);
        current.renderer.setSize(previousSize.x, previousSize.y, false);
      }
    }
  };
  return { captureStill, prepareVideo, capturePreview };
}
