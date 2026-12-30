import { stageCapture } from "./stageCaptureLayers";
import { stageGroundOffset } from "./stageGrounding.ts";
import {
  groundedPlacementY, renderStageObjectThumbnailNow, loadStageAsset,
  importedStageObject, type StageModelFile,
} from "./stageObjectAssets";
import { cameraPresetPose } from "./stageCameraPresets.ts";
import type { TransformControls } from "three/addons/controls/TransformControls.js";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { AssetRef } from "../../contracts/generated.ts";
import {
  sameStageAsset, sampleStage, sampleStageEditingViewport, editStageCameraAt, sampleStageCamera,
  stagePreviewCameraId, stagePreviewFrameTime, type StageObject, type StageCameraEndpointKind,
} from "./stageDocument";
import type { DirectorStageCameraPreset, DirectorStageGizmo } from "./directorStageViewState";
import {
  loadStageBackground, buildObject, createImportedRuntime,
} from "./stageVideo.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { StageStoryboardThumbnailShot } from "./stageStoryboardThumbnail.ts";
import {
  applyStageEnvironment, displayObjects, directorView, disposeObject,
  syncStageCameraRigs, syncStageMotionGuides, tintStageSelection,
  stageObjectGroup, readTransform, isStageTransforming, type StageRuntime,
} from "./stageThreeScene.ts";
import { mountStageViewportRuntime, type StageViewportRuntimeHost } from "./stageViewportRuntime.ts";
import { projectStageEnvironment } from "./stageEnvironment";
import type { StageViewportLiveInputs } from "./stageEditorTypes";

const needsThumbnail = (item: StageObject) =>
  !item.locked && !item.thumbnailAsset && !item.thumbnailCapture && !item.thumbnailSource;

function loadModel(cache: StageRuntime["assetCache"], key: string, source: string) {
  const cached = cache.get(key);
  if (cached) return cached;
  const pending = loadStageAsset(source);
  cache.set(key, pending);
  pending.catch(() => {
    if (cache.get(key) === pending) cache.delete(key);
  });
  return pending;
}

type Props = Pick<StageViewportRuntimeHost, "draft">
  & Pick<StageViewportLiveInputs, "time" | "suspended" | "placing" | "flags" | "cameraPreview" | "rendering" |
    "viewfinder" | "commands" | "previewStage">
  & Omit<StageViewportRuntimeHost["effects"], "setReady"> & {
  pendingCameraPreset: DirectorStageCameraPreset | null;
  toggleViewfinder: () => void;
  setAssetNotice: (message: string) => void;
  resolveAssetUrl: (asset: AssetRef) => Promise<string>;
  selected: string | null;
  selectedCameraId: string | null;
  cameraEndpoint: StageCameraEndpointKind;
  activeGizmo: DirectorStageGizmo;
};
export function useStageViewport({
  flags, placing, cameraPreview, commands, previewStage, draft, cancelExport, pause, setError,
  pendingCameraPreset, toggleViewfinder, setSelected, selectCameraEndpoint,
  time, suspended, setAssetNotice, resolveAssetUrl,
  selected, selectedCameraId, cameraEndpoint, rendering, viewfinder, activeGizmo,
}: Props) {
  const { t } = useI18n();
  const stage = draft.stage;
  const previewSource = draft.previewSource;
  const sampled = useMemo(
    () => sampleStageEditingViewport(previewStage, previewSource, time),
    [previewStage, previewSource, time],
  );

  const stageEnvironment = useMemo(
    () => projectStageEnvironment(stage),
    [stage.background, stage.environment, stage.lights],
  );

  const frame: StageViewportLiveInputs = {
    suspended, selectedId: selected, placing, flags, translate: t, rendering, cameraPreview,
    viewfinder, time, previewStage, editingSample: sampled, environment: stageEnvironment, commands,
  };
  const latest = useRef(frame);
  latest.current = frame;
  const readLive = () => latest.current;
  const active = useRef(true);
  const runtime = useRef<StageRuntime | null>(null);
  const [sceneRevision, setSceneRevision] = useState(0);
  const sceneGained = () => setSceneRevision(count => count + 1);
  const [assetRetry, setAssetRetry] = useState(0);
  const retryAssets = () => setAssetRetry(attempt => attempt + 1);
  const [ready, setReady] = useState(false);
  const mount = useRef<HTMLDivElement>(null);
  const pipFrameRef = useRef<HTMLDivElement>(null);
  const actionBarRef = useRef<HTMLDivElement>(null);
  const pendingCameraPresetRef = useRef(pendingCameraPreset);
  pendingCameraPresetRef.current = pendingCameraPreset;
  const ownedAssetUrls = useRef(new Set<string>());
  const editingSampleNow = () =>
    sampleStageEditingViewport(readLive().previewStage, draft.previewSource, readLive().time);
  useEffect(() => mountStageViewportRuntime({
    surfaces: { mount, pipFrameRef, actionBarRef },
    bindings: { active, runtime, ownedAssetUrls, pendingCameraPresetRef },
    readLive, draft, editingSampleNow,
    effects: { setError, pause, cancelExport, setReady, setSelected, selectCameraEndpoint },
  }), []);

  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    const objects = new Map(stage.objects.map((item) => [item.id, item]));
    for (const child of [...current.root.children]) {
      const item = objects.get(child.userData.objectId as string);
      const sourceChanged = item?.kind === "gltf" && child.userData.assetSource !== item.source;
      if (!item || child.userData.objectKind !== item.kind || sourceChanged) {
        current.root.remove(child);
        if (child.userData.objectKind !== "gltf" || child.userData.placeholder) disposeObject(child);
        current.imported.get(child.userData.objectId as string)?.materials?.forEach((m) => m.dispose());
        current.imported.delete(child.userData.objectId as string);
      }
    }
    for (const item of stage.objects) {
      const existing = stageObjectGroup(current.root, item.id);
      if (!existing) current.root.add(buildObject(item));
      else if (item.kind !== "gltf")
        existing.traverse((child) => {
          if (child instanceof THREE.Mesh && !child.userData.stageFixedColor) {
            const materials = Array.isArray(child.material) ? child.material : [child.material];
            materials.forEach((material) => {
              if (material instanceof THREE.MeshStandardMaterial) material.color.set(item.color);
            });
          }
        });
    }
  }, [stage.objects, ready]);
  useEffect(() => {
    if (runtime.current && ready) syncStageCameraRigs(runtime.current, stage, time);
  }, [stage, time, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current || !ready) return;
    let cancelled = false;
    const load = async () => {
      for (const item of stage.objects) {
        if (item.kind !== "gltf") continue;
        if (!item.source) {
          if (item.asset) setError(t("editors.stage.ui.assetUnavailable"));
          continue;
        }
        const existing = stageObjectGroup(current.root, item.id);
        if (existing?.userData.assetSource === item.source && current.imported.has(item.id)) continue;
        try {
          const cacheKey = item.asset?.assetId ?? item.source;
          const loaded = await loadModel(current.assetCache, cacheKey, item.source);
          if (cancelled || !active.current) return;
          const previous = stageObjectGroup(current.root, item.id);
          if (previous) {
            current.root.remove(previous);
            for (const gizmo of [current.translate, current.rotate, current.scale]) {
              if (gizmo.object === previous) gizmo.detach();
            }
            if (previous.userData.placeholder) disposeObject(previous);
          }
          const binding = createImportedRuntime(item, loaded);
          current.root.add(binding.root);
          current.imported.set(item.id, binding);
          sceneGained();
          const thumbnailCapture = needsThumbnail(item) ? renderStageObjectThumbnailNow(item, loaded) : null;
          if (thumbnailCapture) {
            readLive().commands.edit((currentStage) => {
              const currentObject = currentStage.objects.find((object) => object.id === item.id);
              if (!currentObject || currentObject.source !== item.source || !needsThumbnail(currentObject))
                return currentStage;
              return {
                ...currentStage,
                objects: currentStage.objects.map((object) =>
                  object.id === item.id ? { ...object, thumbnailCapture } : object,
                ),
              };
            });
          }
          if (item.role === "character" && !loaded.animations.length)
            setAssetNotice(t("editors.stage.ui.assetNotice"));
          if (needsThumbnail(item) && !thumbnailCapture)
            setAssetNotice(t("editors.stage.ui.thumbnailFailed", { name: item.name }));
          displayObjects(current, editingSampleNow());
        } catch {
          if (cancelled || !active.current) return;
          setError(t("editors.stage.ui.assetLoadFailed", { name: item.name }));
          sceneGained();
        }
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [stage.objects, ready, t, assetRetry]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    applyStageEnvironment(
      current.scene,
      stageEnvironment,
      stageEnvironment.ground.visible && readLive().flags.ground,
      current.renderer,
    );
    current.grid.visible = stage.grid;
  }, [stage.grid, stageEnvironment, ready, assetRetry, resolveAssetUrl]);
  const background = stageEnvironment.backgroundAsset;
  useEffect(() => {
    const current = runtime.current;
    if (!current || !ready || !background) return;
    let cancelled = false;
    let texture: THREE.Texture | undefined;
    const isCurrent = () => !cancelled && current === runtime.current &&
      sameStageAsset(background, readLive().environment.backgroundAsset ?? undefined);
    const load = async () => {
      try {
        const image = await loadStageBackground(background, await resolveAssetUrl(background));
        if (!isCurrent()) return image.dispose();
        texture = image;
        current.scene.background = image;
      } catch {
        if (!isCurrent()) return;
        setAssetNotice(readLive().translate("editors.stage.ui.backgroundAssetUnavailable"));
      }
      sceneGained();
    };
    void load();
    return () => {
      cancelled = true;
      if (current.scene.background === texture) current.scene.background = null;
      texture?.dispose();
    };
  }, [background?.assetId, background?.revision, background?.fingerprint, ready, resolveAssetUrl, assetRetry]);
  useEffect(() => {
    if (runtime.current) syncStageMotionGuides(runtime.current, stage);
  }, [stage, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    tintStageSelection(current.root, selected);
  }, [selected, stage.objects, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    for (const [id, { camera, viewpoint }] of current.cameraRigs) {
      camera.select(id === selectedCameraId && cameraEndpoint === "camera");
      viewpoint.select(id === selectedCameraId && cameraEndpoint === "viewpoint");
    }
  }, [selectedCameraId, cameraEndpoint, stage.cameras, ready]);
  useEffect(() => {
    if (!runtime.current) return;
    runtime.current.controls.enabled = !rendering && !viewfinder;
  }, [rendering, ready, viewfinder]);
  useEffect(() => {
    const current = runtime.current;
    if (!current || !ready) return;
    const item = stage.objects.find((entry) => entry.id === selected);
    const group = stageObjectGroup(current.root, selected);
    const endpointGroup = selectedCameraId
      ? current.cameraRigs.get(selectedCameraId)?.[cameraEndpoint].group
      : undefined;
    const attach = (gizmo: TransformControls, visible: boolean, target: THREE.Object3D | undefined) => {
      const allowed = selectedCameraId ? gizmo === current.translate : !!item && item.visible && !item.locked;
      if (allowed && target && !viewfinder && !rendering && visible) {
        const helper = gizmo.getHelper();
        if (!helper.parent) current.scene.add(helper);
        gizmo.attach(target);
      } else gizmo.detach();
    };
    attach(current.translate, activeGizmo === "translate", endpointGroup ?? group);
    attach(current.rotate, activeGizmo === "rotate", group);
    attach(current.scale, activeGizmo === "scale", group);
  }, [selected, selectedCameraId, cameraEndpoint, stage.objects, ready, rendering, viewfinder, activeGizmo]);
  useEffect(() => {
    if (!runtime.current) return;
    displayObjects(runtime.current, sampled);
  }, [sampled, ready]);

  const focusObject = (id: string) => {
    setSelected(id);
    const current = runtime.current;
    const pose = sampleStage(draft.stage, readLive().time).objects.find((item) => item.id === id);
    if (!current || !pose) return;
    const target = new THREE.Vector3(pose.position.x, pose.position.y + 0.9, pose.position.z);
    const offset = current.camera.position.clone().sub(current.controls.target).normalize()
      .multiplyScalar(5.5);
    current.controls.target.copy(target);
    current.camera.position.copy(target).add(offset);
    current.controls.update();
  };
  const commitFov = () => {
    const current = runtime.current;
    if (!current || current.previewFov === null) return;
    const fov = current.previewFov;
    current.previewFov = null;
    readLive().commands.edit((doc) => {
      const at = readLive().time;
      const cameraId = stagePreviewCameraId(doc, draft.previewSource, at) ?? doc.activeCameraId;
      return editStageCameraAt(doc, cameraId, at, { fov });
    });
  };
  return {
    ready, sceneRevision,
    isActive: () => active.current,
    object: sampled.objects.find(item => item.id === selected),
    canUseView: ready && !viewfinder && !suspended && !rendering,
    pipFrameRef,
    focusObject,
    ...stageCapture(() => runtime.current, draft, readLive, retryAssets),
    isTransforming: () => isStageTransforming(runtime.current),
    objectPose: (id: string, grounded: boolean) => {
      const group = stageObjectGroup(runtime.current?.root, id);
      if (!group) return;
      const pose = readTransform(group);
      if (grounded) {
        const offset = stageGroundOffset(group);
        if (offset === undefined) return;
        pose.position.y += offset;
      }
      return pose;
    },
    getView: () => runtime.current && directorView(runtime.current),
    presetPose: (preset: DirectorStageCameraPreset, objectId: string) => {
      const subject = sampleStage(draft.stage, readLive().time).objects.find(item => item.id === objectId);
      if (!subject) return;
      const group = stageObjectGroup(runtime.current?.root, objectId);
      const bounds = group && new THREE.Box3().setFromObject(group);
      const height = bounds && !bounds.isEmpty() ? bounds.max.y - bounds.min.y : undefined;
      return cameraPresetPose(preset, subject, height);
    },
    placementHeight: (object: StageObject, sourceId?: string) =>
      groundedPlacementY(object, 0, sourceId ? stageObjectGroup(runtime.current?.root, sourceId) : undefined),
    photograph: (cameraId: string, start: number): StageStoryboardThumbnailShot =>
      runtime.current?.photograph(cameraId, start) ?? { kind: "wait" },
    importModel: async (file: StageModelFile) => {
      const current = runtime.current;
      if (!active.current) return null;
      const source = URL.createObjectURL(file.blob);
      ownedAssetUrls.current.add(source);
      try {
        const loaded = await (current
          ? loadModel(current.assetCache, source, source)
          : loadStageAsset(source));
        return active.current ? importedStageObject(file, source, loaded) : null;
      } catch (reason) {
        if (ownedAssetUrls.current.delete(source)) URL.revokeObjectURL(source);
        throw reason;
      }
    },
    toggleViewfinder: () => {
      if (!viewfinder && runtime.current) runtime.current.previewFov = null;
      toggleViewfinder();
    },
    tools: {
      mount, actionBarRef,
      fovControl: viewfinder
        ? {
            value: sampleStageCamera(
              stage,
              sampled.cameraId,
              stagePreviewFrameTime(stage, draft.previewSource, time),
              t,
            ).fov,
            preview: (value: number) => {
              if (runtime.current) runtime.current.previewFov = value;
            },
            commit: commitFov,
          }
        : null,
    },
  };
}
