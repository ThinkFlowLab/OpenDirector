import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import type {
  LocalStageDocument,
  StageCamera,
  StageCameraEndpointKind,
  StagePreviewSource,
  StageSample,
} from "./stageDocument.ts";
import {
  defaultStageCamera,
  editStageCameraEndpointAt,
  editStageObjectAt,
  editStageObjectPlacement,
  sampleStageCamera,
  sampleStagePreview,
  stageOutputSize,
  stagePreviewCameraId,
  stagePreviewFrameTime,
} from "./stageDocument.ts";
import {
  formatStageElevation,
  layoutStageElevation,
  stageElevationHeight,
  stageElevationRingPath,
  stageElevationRingRadius,
  stageElevationScreenPoint,
} from "./stageElevation.ts";
import {
  projectStageEnvironment,
  STAGE_GRID_NAME,
  STAGE_GROUND_NAME,
  STAGE_LIGHT_NAMES,
} from "./stageEnvironment.ts";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { removeStageCenterHandle } from "./stageGeometryControls.ts";
import { STAGE_GROUND_LEVEL } from "./stageGrounding.ts";
import {
  createStageInfiniteGrid,
  updateStageInfiniteGrid,
  updateStageInfiniteGridObjects,
} from "./stageInfiniteGrid.ts";
import { stageStoryboardThumbnailSize } from "./stageStoryboardThumbnail.ts";
import {
  captureStageStoryboardThumbnail,
  copyStageViewportPixels,
  poseStagePreviewCamera,
} from "./stageStoryboardThumbnailRender.ts";
import {
  applyStageEnvironment,
  aspectOf,
  displayObjects,
  disposeObject,
  previewAspectOf,
  readTransform,
  stageObjectGroup,
  setStageGroundReveal,
  STAGE_UNDERGROUND_GROUND_OPACITY,
  tintStageSelection,
  vector,
  type StageRuntime,
} from "./stageThreeScene.ts";
import type {
  StageViewportRendererFactory,
  StageViewportRuntimeHost,
} from "./stageViewportRuntimeTypes.ts";

const DEFAULT_DIRECTOR_VIEW: StageCamera = {
  position: { x: 8, y: 6, z: 10 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};

function hasBelowGroundObject(root: THREE.Group, bounds: THREE.Box3): boolean {
  for (const child of root.children) {
    if (!child.visible) continue;
    bounds.setFromObject(child);
    if (!bounds.isEmpty() && bounds.min.y < STAGE_GROUND_LEVEL - 0.001)
      return true;
  }
  return false;
}

function cameraEndpointOf(
  object: THREE.Object3D,
): { id: string; cameraId: string; kind: StageCameraEndpointKind } | undefined {
  const value: unknown = object.userData.cameraEndpoint;
  if (typeof value !== "object" || value === null) return undefined;
  if (!("id" in value) || typeof value.id !== "string") return undefined;
  if (!("cameraId" in value) || typeof value.cameraId !== "string")
    return undefined;
  if (
    !("kind" in value) ||
    (value.kind !== "camera" && value.kind !== "viewpoint")
  )
    return undefined;
  return { id: value.id, cameraId: value.cameraId, kind: value.kind };
}

function setDirectorView(runtime: StageRuntime, value: StageCamera) {
  runtime.camera.position.set(
    value.position.x,
    value.position.y,
    value.position.z,
  );
  runtime.camera.fov = value.fov;
  runtime.camera.updateProjectionMatrix();
  runtime.controls.target.set(value.target.x, value.target.y, value.target.z);
  runtime.controls.update();
  applyRoll(runtime.camera, value);
}

function applyRoll(camera: THREE.PerspectiveCamera, value: StageCamera) {
  camera.lookAt(value.target.x, value.target.y, value.target.z);
  camera.rotateZ(value.roll ?? 0);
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

export function mountStageViewportRuntime(
  host: StageViewportRuntimeHost,
  createRenderer: StageViewportRendererFactory = (options) =>
    new THREE.WebGLRenderer(options),
): (() => void) | undefined {
  const { mount, pipFrameRef, actionBarRef } = host.surfaces;
  const {
    active,
    runtime,
    exporting,
    ownedAssetUrls,
    pendingCameraPresetRef,
    liveFovRef,
    storyboardThumbnail,
    viewHudRef,
  } = host.bindings;
  const { readLive, draft, editingSampleNow } = host;
  const {
    t,
    setError,
    setPlaying,
    setReady,
    setSelected,
    selectCameraEndpoint,
  } = host.effects;

  active.current = true;
  const container = mount.current;
  if (!container) return;
  let renderer: THREE.WebGLRenderer;
  try {
    try {
      renderer = createRenderer({
        antialias: true,
        preserveDrawingBuffer: true,
      });
    } catch (first) {
      console.debug("stage renderer retry without antialias", first);
      renderer = createRenderer({
        antialias: false,
        preserveDrawingBuffer: true,
      });
    }
  } catch (reason) {
    setError(
      t("editors.stage.ui.webglInit", {
        reason: stageErrorMessage(reason, () => String(reason)),
      }),
    );
    return;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  container.append(renderer.domElement);
  const pipCanvas = document.createElement("canvas");
  pipCanvas.className = "cw-stage-pipcanvas";
  pipCanvas.setAttribute("aria-hidden", "true");
  const pipContext = pipCanvas.getContext("2d");
  container.append(pipCanvas);
  const scene = new THREE.Scene(),
    camera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000),
    controls = new OrbitControls(camera, renderer.domElement),
    root = new THREE.Group();
  controls.enableDamping = false;
  controls.minDistance = 0.2;
  controls.maxDistance = 200;
  root.name = "stage-objects";
  scene.add(root);
  const translate = new TransformControls(camera, renderer.domElement);
  translate.showXY = false;
  translate.showYZ = false;
  translate.showXZ = false;
  removeStageCenterHandle(translate);
  scene.add(translate.getHelper());
  const rotate = new TransformControls(camera, renderer.domElement);
  rotate.setMode("rotate");
  rotate.size = 0.65;
  scene.add(rotate.getHelper());
  const scale = new TransformControls(camera, renderer.domElement);
  scale.setMode("scale");
  scale.size = 0.5;
  const grid = createStageInfiniteGrid();
  grid.name = STAGE_GRID_NAME;
  scene.add(grid);
  const { ground, light } = addStageEnvironment(scene);
  const pipCamera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000);
  const helpers = new THREE.Group();
  helpers.name = "stage-helpers";
  scene.add(helpers);
  const cameraHelpers = new THREE.Group();
  cameraHelpers.name = "stage-camera-helpers";
  scene.add(cameraHelpers);
  const current: StageRuntime = {
    renderer,
    scene,
    camera,
    controls,
    translate,
    rotate,
    scale,
    root,
    grid,
    helpers,
    cameraHelpers,
    cameraRigs: new Map(),
    imported: new Map(),
    assetCache: new Map(),
  };
  runtime.current = current;
  applyStageEnvironment(scene, readLive().environment, undefined, renderer);
  setDirectorView(current, DEFAULT_DIRECTOR_VIEW);
  let viewportSize: { width: number; height: number } | null = null;
  const resize = () => {
    const rect = container.getBoundingClientRect();
    const width = Math.max(1, rect.width);
    const height = Math.max(1, rect.height);
    const pixelRatio = Math.min(window.devicePixelRatio, 2);
    const unchanged =
      viewportSize &&
      Math.abs(viewportSize.width - width) < 0.01 &&
      Math.abs(viewportSize.height - height) < 0.01 &&
      Math.abs(renderer.getPixelRatio() - pixelRatio) < 0.001;
    if (unchanged) return;
    viewportSize = { width, height };
    renderer.setPixelRatio(pixelRatio);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  };
  const observer = new ResizeObserver(resize);
  observer.observe(container);
  resize();
  const resizeFrame = requestAnimationFrame(resize);
  const renderSize = new THREE.Vector2();
  const objectBounds = new THREE.Box3();
  window.addEventListener("resize", resize);
  const home = {
    position: camera.position.clone(),
    target: controls.target.clone(),
    fov: camera.fov,
  };
  const indicator = document.createElement("div");
  indicator.className = "cw-stage-viewinfo";
  const mode = document.createElement("strong");
  mode.className = "cw-stage-viewmode";
  mode.textContent = t("editors.stage.ui.directorView");
  const readout = document.createElement("span");
  readout.className = "cw-stage-viewreadout";
  const resetView = document.createElement("button");
  resetView.type = "button";
  resetView.textContent = t("editors.stage.ui.resetView");
  resetView.addEventListener("click", () => {
    camera.position.copy(home.position);
    controls.target.copy(home.target);
    camera.fov = home.fov;
    camera.updateProjectionMatrix();
    controls.update();
  });
  indicator.append(mode, readout, resetView);
  container.append(indicator);
  viewHudRef.current = { mode, reset: resetView };
  const nameLayer = document.createElement("div");
  nameLayer.className = "cw-stage-names";
  container.append(nameLayer);
  const nameTags = new Map<string, HTMLSpanElement>();
  const syncNameTags = () => {
    const objects = draft.stage.objects;
    for (const object of objects) {
      let tag = nameTags.get(object.id);
      if (!tag) {
        tag = document.createElement("span");
        tag.className = "cw-stage-name";
        nameTags.set(object.id, tag);
        nameLayer.append(tag);
      }
      if (tag.textContent !== object.name) tag.textContent = object.name;
    }
    for (const [id, tag] of nameTags)
      if (!objects.some((object) => object.id === id)) {
        tag.remove();
        nameTags.delete(id);
      }
  };
  const nameAnchor = new THREE.Vector3();
  const projectToContainer = (point: THREE.Vector3) => {
    const canvasRect = renderer.domElement.getBoundingClientRect();
    const containerRect = container.getBoundingClientRect();
    return {
      x:
        canvasRect.left -
        containerRect.left +
        ((point.x + 1) / 2) * canvasRect.width,
      y:
        canvasRect.top -
        containerRect.top +
        ((1 - point.y) / 2) * canvasRect.height,
    };
  };
  const positionOverlay = (element: HTMLElement, id: string | null, offset: number) => {
    const child = stageObjectGroup(root, id);
    if (!child?.visible) {
      element.style.display = "none";
      return;
    }
    child.getWorldPosition(nameAnchor);
    const box = new THREE.Box3().setFromObject(child);
    nameAnchor.y = (box.isEmpty() ? 1 : box.max.y) + offset;
    nameAnchor.project(camera);
    const { x, y, z } = nameAnchor;
    const inside = x > -1 && x < 1 && y > -1 && y < 1 && z > -1 && z < 1;
    element.style.display = inside ? "" : "none";
    const position = projectToContainer(nameAnchor);
    element.style.left = `${position.x}px`;
    element.style.top = `${position.y}px`;
  };
  const svgNamespace = "http://www.w3.org/2000/svg";
  const elevationLayer = document.createElement("div");
  elevationLayer.className = "cw-stage-elevation";
  elevationLayer.style.display = "none";
  const elevationSvg = document.createElementNS(svgNamespace, "svg");
  const elevationRing = document.createElementNS(svgNamespace, "path");
  elevationRing.setAttribute("class", "cw-stage-elevation-ring");
  const elevationLines = [0, 1].map(() => {
    const line = document.createElementNS(svgNamespace, "line");
    line.setAttribute("class", "cw-stage-elevation-line");
    return line;
  });
  elevationSvg.append(elevationRing, ...elevationLines);
  const elevationLabel = document.createElement("span");
  elevationLabel.className = "cw-stage-elevation-value";
  elevationLayer.append(elevationSvg, elevationLabel);
  container.append(elevationLayer);
  const elevationBounds = new THREE.Box3();
  const elevationFoot = new THREE.Vector3();
  const elevationBottom = new THREE.Vector3();
  const ndcPoint = new THREE.Vector3();
  const elevationSize = { width: 0, height: 0 };
  let elevationShown = false;
  let elevationText = "";
  let elevationAria = "";
  let elevationTranslate: typeof t | null = null;
  const hideElevation = () => {
    if (!elevationShown) return;
    elevationShown = false;
    elevationLayer.style.display = "none";
  };
  const updateElevation = () => {
    const selectedId = readLive().selectedId;
    const group = selectedId
      ? stageObjectGroup(root, selectedId)
      : undefined;
    if (!group?.visible) return hideElevation();
    elevationBounds.setFromObject(group);
    const height = stageElevationHeight(elevationBounds.min.y);
    if (height === null) return hideElevation();
    if (!elevationShown) {
      elevationShown = true;
      elevationLayer.style.display = "";
    }
    const translate = readLive().translate;
    const value = formatStageElevation(height);
    const text = translate("editors.stage.ui.elevationValue", {
      height: value,
    });
    if (
      text.length !== elevationText.length ||
      translate !== elevationTranslate
    ) {
      elevationTranslate = translate;
      elevationText = text;
      elevationLabel.textContent = text;
      elevationLabel.style.display = "";
      elevationSize.width = elevationLabel.offsetWidth;
      elevationSize.height = elevationLabel.offsetHeight;
    } else if (text !== elevationText) {
      elevationText = text;
      elevationLabel.textContent = text;
    }
    elevationBounds.getCenter(elevationBottom);
    elevationFoot.set(elevationBottom.x, STAGE_GROUND_LEVEL, elevationBottom.z);
    elevationBottom.y = elevationBounds.min.y;
    camera.updateMatrixWorld();
    const toViewport = (point: { x: number; y: number }) =>
      projectToContainer(ndcPoint.set(point.x, point.y, 0));
    const project = (point: THREE.Vector3) =>
      stageElevationScreenPoint(point, camera, toViewport);
    const foot = project(elevationFoot);
    const bottom = project(elevationBottom);
    if (!foot || !bottom) return hideElevation();
    const layout = layoutStageElevation(foot, bottom, elevationSize, {
      width: renderSize.x,
      height: renderSize.y,
    });
    elevationLines.forEach((line, index) => {
      const segment = layout.segments[index];
      line.style.display = segment ? "" : "none";
      if (!segment) return;
      line.setAttribute("x1", segment[0].x.toFixed(1));
      line.setAttribute("y1", segment[0].y.toFixed(1));
      line.setAttribute("x2", segment[1].x.toFixed(1));
      line.setAttribute("y2", segment[1].y.toFixed(1));
    });
    const ring = stageElevationRingPath(
      elevationFoot,
      stageElevationRingRadius(foot.depth, camera.fov, renderSize.y),
      project,
    );
    if (ring !== elevationRing.getAttribute("d"))
      elevationRing.setAttribute("d", ring);
    const { x, y } = layout.label;
    const inside =
      x >= 0 &&
      y >= 0 &&
      x + elevationSize.width <= renderSize.x &&
      y + elevationSize.height <= renderSize.y;
    elevationLabel.style.display = inside ? "" : "none";
    elevationLabel.style.left = `${x.toFixed(1)}px`;
    elevationLabel.style.top = `${y.toFixed(1)}px`;
    const aria = translate("editors.stage.ui.elevationAria", {
      height: value,
    });
    if (aria !== elevationAria) {
      elevationAria = aria;
      elevationLabel.setAttribute("aria-label", aria);
    }
  };
  let lastReadout = "";
  const orbitStart = () => {
    setPlaying(false);
  };
  controls.addEventListener("start", orbitStart);
  let dragTarget: THREE.Object3D | null = null;
  const dragChanged =
    (gizmo: TransformControls, siblings: TransformControls[]) =>
    (event: { value: unknown }) => {
      if (event.value) {
        dragTarget = gizmo.object;
        setPlaying(false);

        controls.enabled = false;
        for (const sibling of siblings) sibling.enabled = false;
        return;
      }
      controls.enabled = true;
      for (const sibling of siblings) sibling.enabled = true;
      const group = dragTarget;
      dragTarget = null;
      if (!group || gizmo.object !== group) return;
      const endpoint = cameraEndpointOf(group);
      if (endpoint) {
        readLive().commands.edit((current) =>
          editStageCameraEndpointAt(
            current,
            endpoint.cameraId,
            endpoint.kind,
            readLive().time,
            vector(group.position),
          ),
        );
        return;
      }
      const item = draft.stage.objects.find(
        (entry) => entry.id === group.userData.objectId,
      );
      if (!item) return;
      const pose = readTransform(group);
      readLive().commands.edit((current) =>
        item.keyframes.length
          ? editStageObjectAt(current, item.id, readLive().time, pose)
          : editStageObjectPlacement(current, item.id, pose),
      );
    };
  const translateDragChanged = dragChanged(translate, [rotate, scale]);
  const rotateDragChanged = dragChanged(rotate, [translate, scale]);
  const scaleDragChanged = dragChanged(scale, [translate, rotate]);
  translate.addEventListener("dragging-changed", translateDragChanged);
  rotate.addEventListener("dragging-changed", rotateDragChanged);
  scale.addEventListener("dragging-changed", scaleDragChanged);
  const raycaster = new THREE.Raycaster(),
    pointer = new THREE.Vector2();
  let start: { x: number; y: number; pointerId: number } | null = null;
  let gizmoPointerDown = false;
  const pointerDown = (event: PointerEvent) => {
    gizmoPointerDown = false;
    start =
      event.isPrimary && event.button === 0
        ? { x: event.clientX, y: event.clientY, pointerId: event.pointerId }
        : null;
    if (start)
      gizmoPointerDown = Boolean(translate.axis || rotate.axis || scale.axis);
  };
  const pointerUp = (event: PointerEvent) => {
    const down = start;
    start = null;
    const wasGizmoPointer = gizmoPointerDown;
    gizmoPointerDown = false;
    if (
      !down ||
      down.pointerId !== event.pointerId ||
      Math.hypot(event.clientX - down.x, event.clientY - down.y) > 4
    )
      return;
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.set(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      (-(event.clientY - rect.top) / rect.height) * 2 + 1,
    );
    raycaster.setFromCamera(pointer, camera);
    const pick = (targets: THREE.Object3D[]) => {
      for (const intersection of raycaster.intersectObjects(targets, true)) {
        let candidate: THREE.Object3D | undefined = intersection.object;
        while (
          candidate &&
          !candidate.userData.objectId &&
          !cameraEndpointOf(candidate)
        )
          candidate = candidate.parent ?? undefined;
        if (candidate?.visible) return candidate;
      }
      return undefined;
    };
    if (pendingCameraPresetRef.current && !readLive().viewfinder) {
      const objectId = pick(root.children)?.userData.objectId;
      if (typeof objectId === "string") {
        const preset = pendingCameraPresetRef.current;
        pendingCameraPresetRef.current = null;
        readLive().commands.placeCamera(preset, objectId);
      }
      return;
    }
    if (readLive().pendingPlacement && !readLive().viewfinder) {
      const hit = raycaster.ray.intersectPlane(
        new THREE.Plane(new THREE.Vector3(0, 1, 0), 0),
        new THREE.Vector3(),
      );
      if (hit) readLive().commands.place(hit.x, hit.z);
      return;
    }
    let found: THREE.Object3D | undefined;
    const source = draft.previewSource;
    const at = stagePreviewFrameTime(
      readLive().previewStage,
      source,
      readLive().time,
    );
    if (readLive().viewfinder) {
      const throughPreview = () => {
        root.updateMatrixWorld(true);
        raycaster.setFromCamera(
          pointer,
          poseCameraFor(source, at, stageAspectNow()),
        );
        return pick(root.children);
      };
      if (at < readLive().time && !gizmoOwnsObjects())
        found = withHeldObjects(source, at, throughPreview);
      else found = throughPreview();
      root.updateMatrixWorld(true);
    } else {
      found = pick([...root.children, ...cameraHelpers.children]);
    }
    if (found) {
      const endpoint = cameraEndpointOf(found);
      if (endpoint) selectCameraEndpoint(endpoint.cameraId, endpoint.kind);
      else if (typeof found.userData.objectId === "string")
        setSelected(found.userData.objectId);
    } else if (!wasGizmoPointer) setSelected(null);
  };
  const pointerCancel = () => {
    start = null;
    gizmoPointerDown = false;
  };
  renderer.domElement.addEventListener("pointercancel", pointerCancel);
  window.addEventListener("blur", pointerCancel);
  renderer.domElement.addEventListener("pointerdown", pointerDown);
  renderer.domElement.addEventListener("pointerup", pointerUp);
  const movementKeys = new Set<string>();
  const strideKeys = new Set(["w", "a", "s", "d", "q", "e", "shift"]);
  const cameraKeyDown = (event: KeyboardEvent) => {
    const target = event.target;
    if (
      !(target instanceof HTMLElement) ||
      !target.closest(".cw-stage-console") ||
      readLive().movementPreviewOpen ||
      target.closest(".cw-stage-move-editor") ||
      target.closest(
        "button,input,textarea,select,[contenteditable=true],[role=slider]",
      )
    )
      return;
    const key = event.key.toLowerCase();
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    if (strideKeys.has(key)) {
      movementKeys.add(key);
      event.preventDefault();
    }
  };
  const cameraKeyUp = (event: KeyboardEvent) =>
    movementKeys.delete(event.key.toLowerCase());
  const clearCameraKeys = () => movementKeys.clear();
  window.addEventListener("keydown", cameraKeyDown, true);
  window.addEventListener("keyup", cameraKeyUp, true);
  window.addEventListener("blur", clearCameraKeys);
  const contextLost = (event: Event) => {
    event.preventDefault();
    setPlaying(false);
    setError(t("editors.stage.ui.webglLost"));
  };
  renderer.domElement.addEventListener("webglcontextlost", contextLost);
  let frame = 0;
  const stageAspectNow = () =>
    aspectOf(stageOutputSize(draft.stage.aspectRatio));
  const poseCameraFor = (
    source: StagePreviewSource,
    at: number,
    aspect?: number,
  ) => {
    const stage = readLive().previewStage;
    const liveCameraId = stagePreviewCameraId(stage, source, at);
    const pose = liveCameraId
      ? sampleStageCamera(stage, liveCameraId, at, t)
      : defaultStageCamera();
    poseStagePreviewCamera(
      pipCamera,
      pose,
      aspect ?? previewAspectOf(stage, source),
      liveFovRef.current ?? pose.fov,
    );
    return pipCamera;
  };
  let held:
    | { stage: LocalStageDocument; time: number; sample: StageSample }
    | undefined;
  const gizmoOwnsObjects = () =>
    translate.dragging || rotate.dragging || scale.dragging;
  const withHeldObjects = <T>(
    source: StagePreviewSource,
    at: number,
    run: () => T,
  ): T => {
    const stage = readLive().previewStage;
    if (!held || held.stage !== stage || held.time !== at)
      held = {
        stage,
        time: at,
        sample: sampleStagePreview(stage, source, at, t),
      };
    displayObjects(current, held.sample);
    try {
      return run();
    } finally {
      displayObjects(current, readLive().editingSample);
    }
  };
  const renderPreview = (source: StagePreviewSource, aspect?: number) => {
    const at = stagePreviewFrameTime(
      readLive().previewStage,
      source,
      readLive().time,
    );
    const previewCamera = poseCameraFor(source, at, aspect);
    updateStageInfiniteGrid(grid, previewCamera);
    const renderFrame = () => renderer.render(scene, previewCamera);
    const hidden = [
      cameraHelpers,
      translate.getHelper(),
      rotate.getHelper(),
      scale.getHelper(),
    ];
    const visibility = hidden.map((layer) => layer.visible);
    hidden.forEach((layer) => {
      layer.visible = false;
    });
    try {
      if (at === readLive().time || gizmoOwnsObjects()) renderFrame();
      else withHeldObjects(source, at, renderFrame);
    } finally {
      hidden.forEach((layer, index) => {
        layer.visible = visibility[index];
      });
    }
  };
  const draw = () => {
    if (readLive().movementPreviewOpen) return;
    resize();
    pipCanvas.style.display = "none";
    if (!readLive().viewfinder && movementKeys.size) {
      const speed = movementKeys.has("shift") ? 0.15 : 0.05;
      const planarSpeed = speed * 2;
      const forward = new THREE.Vector3();
      camera.getWorldDirection(forward);
      forward.y = 0;
      if (forward.lengthSq() < 1e-6) forward.set(0, 0, -1);
      forward.normalize();
      const right = new THREE.Vector3()
        .crossVectors(forward, camera.up)
        .normalize();
      const stride = new THREE.Vector3();
      if (movementKeys.has("w")) stride.addScaledVector(forward, planarSpeed);
      if (movementKeys.has("s")) stride.addScaledVector(forward, -planarSpeed);
      if (movementKeys.has("a")) stride.addScaledVector(right, -planarSpeed);
      if (movementKeys.has("d")) stride.addScaledVector(right, planarSpeed);
      if (movementKeys.has("e")) stride.y += speed;
      if (movementKeys.has("q")) stride.y -= speed;
      camera.position.add(stride);
      controls.target.add(stride);
    }
    const flags = readLive().flags;
    const environment = projectStageEnvironment(draft.stage);
    ground.visible = environment.ground.visible && flags.ground;
    grid.visible = draft.stage.grid && flags.grid;
    if (grid.visible) updateStageInfiniteGridObjects(grid, root);
    helpers.visible = flags.motionPaths || flags.heightGuides;
    const revealUnderground =
      ground.visible && hasBelowGroundObject(root, objectBounds);
    indicator.style.display = flags.viewIndicator ? "" : "none";
    if (flags.objectNames) {
      syncNameTags();
      for (const [id, tag] of nameTags) positionOverlay(tag, id, 0.25);
      nameLayer.style.display = "";
    } else nameLayer.style.display = "none";
    const bar = actionBarRef.current;
    if (bar) positionOverlay(bar, readLive().selectedId, 0.45);
    renderer.getSize(renderSize);
    const logicalWidth = renderSize.x;
    const logicalHeight = renderSize.y;
    if (readLive().viewfinder || readLive().renderProgress !== null)
      hideElevation();
    else updateElevation();
    renderer.setViewport(0, 0, logicalWidth, logicalHeight);
    if (readLive().viewfinder) {
      setStageGroundReveal(ground, false);
      renderPreview(draft.previewSource, stageAspectNow());
    } else {
      setStageGroundReveal(ground, revealUnderground);
      updateStageInfiniteGrid(grid, camera);
      renderer.render(scene, camera);
    }
    const pipFrame = pipFrameRef.current;
    if (readLive().cameraPreview && !readLive().viewfinder && pipFrame) {
      setStageGroundReveal(ground, false);
      const pixelRatio = renderer.getPixelRatio();
      const x = pipFrame.offsetLeft;
      const top = pipFrame.offsetTop;
      const width = pipFrame.offsetWidth;
      const height = pipFrame.offsetHeight;
      const y = logicalHeight - top - height;
      renderer.setScissorTest(true);
      renderer.setViewport(x, y, width, height);
      renderer.setScissor(x, y, width, height);
      renderer.clearDepth();
      renderPreview(draft.previewSource);
      if (pipContext) {
        const sourceWidth = Math.round(width * pixelRatio);
        const sourceHeight = Math.round(height * pixelRatio);
        pipCanvas.width = sourceWidth;
        pipCanvas.height = sourceHeight;
        pipCanvas.style.display = "block";
        pipCanvas.style.left = `${x}px`;
        pipCanvas.style.top = `${top}px`;
        pipCanvas.style.width = `${width}px`;
        pipCanvas.style.height = `${height}px`;
        pipContext.clearRect(0, 0, sourceWidth, sourceHeight);
        copyStageViewportPixels(renderer.domElement, pipContext, {
          x: Math.round(x * pixelRatio),
          y: Math.round(y * pixelRatio),
          width: sourceWidth,
          height: sourceHeight,
        });
      }
      renderer.setScissorTest(false);
    }
    const offset = camera.position.clone().sub(controls.target);
    const pitch = THREE.MathUtils.radToDeg(
      THREE.MathUtils.clamp(offset.y / (offset.length() || 1), -1, 1),
    );
    const yaw = THREE.MathUtils.radToDeg(Math.atan2(offset.x, offset.z));
    const text = `${pitch.toFixed(0)}° / ${yaw.toFixed(0)}° · FOV ${camera.fov.toFixed(0)}°`;
    if (text !== lastReadout) {
      lastReadout = text;
      readout.textContent = text;
    }
  };
  const render = () => {
    draw();
    frame = requestAnimationFrame(render);
  };
  const hideViewport = () => {
    const gizmos = [translate, rotate, scale].map((gizmo) => {
      const helper = gizmo.getHelper();
      const visible = helper.visible;
      helper.visible = false;
      return () => {
        helper.visible = visible;
      };
    });
    const rigsVisible = cameraHelpers.visible;
    const helpersVisible = helpers.visible;
    const gridVisible = grid.visible;
    const groundVisible = ground.visible;
    const groundRevealed =
      ground.material.transparent &&
      ground.material.opacity === STAGE_UNDERGROUND_GROUND_OPACITY;
    cameraHelpers.visible = false;
    helpers.visible = false;
    grid.visible = false;
    ground.visible = readLive().environment.ground.visible;
    setStageGroundReveal(ground, false);
    tintStageSelection(root, null);
    return () => {
      for (const restore of gizmos) restore();
      cameraHelpers.visible = rigsVisible;
      helpers.visible = helpersVisible;
      grid.visible = gridVisible;
      ground.visible = groundVisible;
      setStageGroundReveal(ground, groundRevealed);
      tintStageSelection(root, readLive().selectedId);
    };
  };
  storyboardThumbnail.current = (cameraId, start) => {
    if (translate.dragging || rotate.dragging || scale.dragging)
      return { kind: "wait" };
    const stage = draft.stage;
    if (!stage.cameras.some((camera) => camera.id === cameraId))
      return { kind: "failed" };
    const sample = sampleStagePreview(
      stage,
      { kind: "camera", cameraId },
      start,
      t,
    );
    try {
      return {
        kind: "image",
        image: captureStageStoryboardThumbnail(
          {
            renderer,
            scene,
            hideViewport,
            pose: (frame) => displayObjects(current, frame),
            show: () => {
              displayObjects(current, editingSampleNow());
              draw();
            },
          },
          sample,
          stageStoryboardThumbnailSize(stage.aspectRatio),
        ),
      };
    } catch {
      return { kind: "failed" };
    }
  };
  render();
  setReady(true);
  return () => {
    active.current = false;
    exporting.current?.abort();
    setReady(false);
    cancelAnimationFrame(frame);
    cancelAnimationFrame(resizeFrame);
    observer.disconnect();
    window.removeEventListener("resize", resize);
    controls.removeEventListener("start", orbitStart);
    translate.removeEventListener("dragging-changed", translateDragChanged);
    rotate.removeEventListener("dragging-changed", rotateDragChanged);
    scale.removeEventListener("dragging-changed", scaleDragChanged);
    indicator.remove();
    elevationLayer.remove();
    viewHudRef.current = null;
    controls.dispose();
    renderer.domElement.removeEventListener("pointercancel", pointerCancel);
    window.removeEventListener("blur", pointerCancel);
    renderer.domElement.removeEventListener("pointerdown", pointerDown);
    renderer.domElement.removeEventListener("pointerup", pointerUp);
    window.removeEventListener("keydown", cameraKeyDown, true);
    window.removeEventListener("keyup", cameraKeyUp, true);
    window.removeEventListener("blur", clearCameraKeys);
    renderer.domElement.removeEventListener("webglcontextlost", contextLost);
    pipCanvas.remove();
    translate.detach();
    translate.dispose();
    rotate.detach();
    rotate.dispose();
    scale.detach();
    scale.dispose();
    disposeObject(scene);
    for (const pending of runtime.current?.assetCache.values() ?? [])
      void pending.then(
        (loaded) => disposeObject(loaded.scene),
        () => undefined,
      );
    for (const url of ownedAssetUrls.current) URL.revokeObjectURL(url);
    ownedAssetUrls.current.clear();
    light.shadow.dispose();
    renderer.forceContextLoss();
    renderer.dispose();
    renderer.domElement.remove();
    storyboardThumbnail.current = null;
    runtime.current = null;
  };
}
