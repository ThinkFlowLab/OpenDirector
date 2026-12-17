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

/** The orbit camera is a viewport concern, never the persisted stage camera. */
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

/** Pose cameras carry roll; apply it after lookAt by rotating on the view axis. */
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
      // Some drivers refuse multisample buffers or run out of context
      // slots under pressure; a plain context is enough to keep editing.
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
  // Created first on purpose: both controls listen on the same canvas and
  // pointerdown listeners run in registration order, so the translate gizmo
  // wins any pointerdown that hits both gizmos.
  const translate = new TransformControls(camera, renderer.domElement);
  translate.showXY = false;
  translate.showYZ = false;
  translate.showXZ = false;
  removeStageCenterHandle(translate);
  scene.add(translate.getHelper());
  const rotate = new TransformControls(camera, renderer.domElement);
  rotate.setMode("rotate");
  // Rings sized to sit inside the arrow band instead of crossing it.
  rotate.size = 0.65;
  scene.add(rotate.getHelper());
  const scale = new TransformControls(camera, renderer.domElement);
  scale.setMode("scale");
  scale.size = 0.5;
  // A never-attached helper renders undefined internals into the export
  // clone; it joins the scene only when first shown.
  const grid = createStageInfiniteGrid();
  grid.name = STAGE_GRID_NAME;
  scene.add(grid);
  const { ground, light } = addStageEnvironment(scene);
  const pipCamera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000);
  // Viewport-local helpers live in one named group so captures and the
  // export clone can drop them wholesale; object-name labels stay in the
  // DOM and never touch a render.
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
  // The viewport opens on the director's own view of the stage, never through a
  // stage camera: those are seen in the preview surfaces.
  setDirectorView(current, DEFAULT_DIRECTOR_VIEW);
  let viewportSize: { width: number; height: number } | null = null;
  const resize = () => {
    // Use the rendered CSS box as the source of truth. clientHeight can
    // briefly describe the pre-layout dialog box while the fullscreen
    // console is settling, leaving the WebGL projection narrower than the
    // visible canvas and moving every pointer-driven object interaction.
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
  // View indicator: live pitch/yaw/FOV readout with a reset to the pose
  // the stage opened with. Plain DOM writes keep React out of the frame.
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
  const projectNameTags = () => {
    for (const [id, tag] of nameTags) {
      const child = root.children.find(
        (candidate) => candidate.userData.objectId === id,
      );
      if (!child?.visible) {
        tag.style.display = "none";
        continue;
      }
      child.getWorldPosition(nameAnchor);
      const box = new THREE.Box3().setFromObject(child);
      nameAnchor.y = (box.isEmpty() ? 1 : box.max.y) + 0.25;
      nameAnchor.project(camera);
      const inside =
        nameAnchor.z > -1 &&
        nameAnchor.z < 1 &&
        nameAnchor.x > -1 &&
        nameAnchor.x < 1 &&
        nameAnchor.y > -1 &&
        nameAnchor.y < 1;
      tag.style.display = inside ? "" : "none";
      const position = projectToContainer(nameAnchor);
      tag.style.left = `${position.x}px`;
      tag.style.top = `${position.y}px`;
    }
  };
  // How far a lifted subject stands above the ground: a line down to where it
  // would land, a ring there, and the value between. Like the names it is DOM
  // over the orbit view, so no capture, export or camera preview holds it.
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
      ? root.children.find((child) => child.userData.objectId === selectedId)
      : undefined;
    if (!group?.visible) return hideElevation();
    // The gizmo owns the transform during a drag, so the rendered subject is
    // measured as it stands now, never the saved pose.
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
      // A value of another width is rare: a digit more, or another language.
      // Measuring then costs one layout, not one per frame of a drag.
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
    // The line drops from under what is rendered, not from where the model's
    // own origin happens to sit.
    elevationBounds.getCenter(elevationBottom);
    elevationFoot.set(elevationBottom.x, STAGE_GROUND_LEVEL, elevationBottom.z);
    elevationBottom.y = elevationBounds.min.y;
    // Orbiting and the stride keys move the camera between renders; its
    // inverse from the last one would draw this frame a frame late.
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
    // A value that would leave the viewport is not half shown; the line and
    // ring simply run to its edge.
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
  // Orbiting inspects the stage from a director viewpoint; it must not
  // author a camera pose. Camera position and direction are edited only by
  // the camera and viewpoint translation endpoints below.
  const orbitStart = () => {
    setPlaying(false);
  };
  controls.addEventListener("start", orbitStart);
  let dragTarget: THREE.Object3D | null = null;
  // Both gizmos share one handler; whichever starts a drag disables its
  // sibling so the released pointer cannot also grab the other gizmo.
  const dragChanged =
    (gizmo: TransformControls, siblings: TransformControls[]) =>
    (event: { value: unknown }) => {
      if (event.value) {
        dragTarget = gizmo.object;
        // The same pointerdown also started an orbit gesture, so the drag
        // pauses playback as an orbit does.
        setPlaying(false);

        controls.enabled = false;
        for (const sibling of siblings) sibling.enabled = false;
        return;
      }
      controls.enabled = true;
      for (const sibling of siblings) sibling.enabled = true;
      // detach() never resets dragging, so this end event can still arrive
      // after undo removed the object, or after a GLTF clone replaced the
      // group; only a live subject commits. A keyframe-free subject places
      // through its base transform; a keyframed one poses at the playhead,
      // exactly like a numeric field edit on the same sampler.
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
      const pose = {
        position: vector(group.position),
        rotation: vector(group.rotation),
        scale: vector(group.scale),
      };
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
    /** The first thing under the pointer that has an identity: a subject, or in the
     * director view a camera's body or viewpoint. A rig's sight line and frustum are
     * drawn but not clicked; a hit on one keeps looking for what lies behind it. */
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
    // Camera presets are a two-step interaction: choose the preset first,
    // then choose the scene subject that owns the new camera. Empty-space
    // clicks and camera guides do not consume the armed preset.
    if (pendingCameraPresetRef.current && !readLive().viewfinder) {
      const objectId = pick(root.children)?.userData.objectId;
      if (typeof objectId === "string") {
        const preset = pendingCameraPresetRef.current;
        pendingCameraPresetRef.current = null;
        readLive().commands.placeCamera(preset, objectId);
      }
      return;
    }
    // An armed object placement lands where the click meets the ground plane;
    // placement stays disabled while the viewfinder reframes the view.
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
      // The viewfinder is a camera's picture, drawn through the preview camera and
      // without the rigs, so it is read through that camera and never picks an
      // endpoint: those are clicked in the director view alone.
      const throughPreview = () => {
        root.updateMatrixWorld(true);
        raycaster.setFromCamera(
          pointer,
          poseCameraFor(source, at, stageAspectNow()),
        );
        return pick(root.children);
      };
      // Past the Storyboard's last block the picture holds that frame while the
      // playhead runs on; pick what is shown unless a drag owns the objects.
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
  // WASD/QE is the default viewport navigation. Native listeners keep
  // React out of the frame loop and the pose stays viewport-local (no
  // gesture commit fires).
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
    // Modifier chords stay with the browser/OS (Ctrl+S must save, not
    // strafe); only bare stride keys drive the camera.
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
  /** The viewfinder fills the viewport inside the frame the stylesheet outlines at the
   * stage's aspect, so it keeps the stage's shape whatever camera it shows. Only the
   * camera-preview frame takes a camera's own shape. */
  const stageAspectNow = () =>
    aspectOf(stageOutputSize(draft.stage.aspectRatio));
  /** Pose the picture-in-picture camera for a preview source at the playhead: the
   * camera a Storyboard or a pinned camera shows. A
   * camera may have an aspect of its own: the preview then takes that camera's
   * shape, unless the surface it is drawn into fixes one. */
  const poseCameraFor = (
    source: StagePreviewSource,
    at: number,
    aspect?: number,
  ) => {
    const stage = readLive().previewStage;
    const liveCameraId = stagePreviewCameraId(stage, source, at);
    // A monitor can outlive the rig it references; fall back to the
    // default camera instead of throwing inside the frame loop.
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
  // Reuse the sampled endpoint while the transport keeps running past it.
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
    // A preview surface shows the stage as a camera sees it, never with the
    // director's rigs or the transform handles that stand on whatever is
    // selected. This runs every frame, so it only switches visibility; how the
    // other viewport layers reach a preview is unchanged.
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
      // The drag's live transforms take precedence until the gesture ends.
      if (at === readLive().time || gizmoOwnsObjects()) renderFrame();
      else withHeldObjects(source, at, renderFrame);
    } finally {
      hidden.forEach((layer, index) => {
        layer.visible = visibility[index];
      });
    }
  };
  /** One frame of the viewport, as it is now, without asking for the next. The loop
   * below asks; a thumbnail pass draws the frame again itself, to put back what it
   * borrowed from the canvas. */
  const draw = () => {
    // The modal owns its sampled dual previews. Avoid continuously drawing
    // the covered main viewport while its GPU captures need foreground time.
    if (readLive().movementPreviewOpen) return;
    // The fullscreen overlay can finish its flex/layout pass after the
    // effect's first measurement. Reconcile before drawing so the camera,
    // gizmo and pointer projection always use the same visible CSS box.
    resize();
    pipCanvas.style.display = "none";
    if (!readLive().viewfinder && movementKeys.size) {
      const speed = movementKeys.has("shift") ? 0.15 : 0.05;
      const planarSpeed = speed * 2;
      const forward = new THREE.Vector3();
      camera.getWorldDirection(forward);
      // WASD follows the current director view on the XZ plane. Removing
      // the pitch component keeps it horizontal while preserving the view
      // direction's yaw; Q/E remains the dedicated global Y movement.
      forward.y = 0;
      // A straight-down/up view leaves no horizontal component; fall back
      // to the world axes so movement never silently no-ops.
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
      // Carry the orbit pivot with the eye: the readout and the next orbit
      // gesture then track where the eye actually looks after the move.
      camera.position.add(stride);
      controls.target.add(stride);
    }
    // Viewport-local flags apply every frame: the document keeps its own
    // grid default, helpers never reach captures, and DOM labels follow
    // the orbit view only.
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
      projectNameTags();
      nameLayer.style.display = "";
    } else nameLayer.style.display = "none";
    const bar = actionBarRef.current;
    if (bar) {
      const child = root.children.find(
        (candidate) => candidate.userData.objectId === readLive().selectedId,
      );
      if (child?.visible) {
        child.getWorldPosition(nameAnchor);
        const box = new THREE.Box3().setFromObject(child);
        nameAnchor.y = (box.isEmpty() ? 1 : box.max.y) + 0.45;
        nameAnchor.project(camera);
        const onscreen =
          nameAnchor.z > -1 &&
          nameAnchor.z < 1 &&
          nameAnchor.x > -1 &&
          nameAnchor.x < 1 &&
          nameAnchor.y > -1 &&
          nameAnchor.y < 1;
        bar.style.display = onscreen ? "" : "none";
        const position = projectToContainer(nameAnchor);
        bar.style.left = `${position.x}px`;
        bar.style.top = `${position.y}px`;
      } else bar.style.display = "none";
    }
    renderer.getSize(renderSize);
    const logicalWidth = renderSize.x;
    const logicalHeight = renderSize.y;
    // The readout belongs to the orbit view and, like the gizmo, to editing:
    // the viewfinder shows a camera, and an export shows its progress. The
    // export's own controller outlives the export, so the progress is what
    // says whether one is running.
    if (readLive().viewfinder || readLive().renderProgress !== null)
      hideElevation();
    else updateElevation();
    renderer.setViewport(0, 0, logicalWidth, logicalHeight);
    // Viewfinder renders the camera the preview shows as the main view; the preview
    // pass keeps the orbit view so the working frame is never lost.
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
      // The frame is laid out by the stylesheet and moved by its handle, so the
      // rendered rectangle is read from it rather than computed here.
      const pixelRatio = renderer.getPixelRatio();
      const x = pipFrame.offsetLeft;
      const top = pipFrame.offsetTop;
      const width = pipFrame.offsetWidth;
      const height = pipFrame.offsetHeight;
      const y = logicalHeight - top - height;
      renderer.setScissorTest(true);
      renderer.setViewport(x, y, width, height);
      renderer.setScissor(x, y, width, height);
      // The main orbit pass populated the depth buffer. Clear only the
      // preview rectangle so the camera pass can draw its own scene.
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
  // One pending frame at a time: each draw asks for the next.
  const render = () => {
    draw();
    frame = requestAnimationFrame(render);
  };
  /** Hide what only the viewport shows, and tell how to put it back. A thumbnail
   * pictures the scene the way a still or an export does: without the gizmos, the
   * camera rigs, the motion paths and guides, the grid, the ground's reveal and the
   * selection glow. */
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
    // A gizmo drag owns the objects' transforms until it ends. Posing them for a
    // picture would take them from under the drag, so the picture waits for it.
    if (translate.dragging || rotate.dragging || scale.dragging)
      return { kind: "wait" };
    const stage = draft.stage;
    // A block whose camera the document no longer holds has no picture to show.
    if (!stage.cameras.some((camera) => camera.id === cameraId))
      return { kind: "failed" };
    // The picture is the block's camera at the block's start, sampled as a preview samples.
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
      // Nothing could be made for this frame. The block says so until what it pictures changes.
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
    // Release the context slot immediately: browsers keep disposed
    // contexts counted against their cap until garbage collection.
    renderer.forceContextLoss();
    renderer.dispose();
    renderer.domElement.remove();
    storyboardThumbnail.current = null;
    runtime.current = null;
  };
}
