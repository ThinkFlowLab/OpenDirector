import { cycleTabFocus, EDITOR_FOCUS_SELECTOR } from "../canvas/cycleTabFocus.ts";
import { createStageDraftController, type StageDraftEffects, type StageDraftMovementEffects } from "./stageDraftController.ts";
import type { CameraMoveRequest, CameraMovePreflight, CameraMoveReview } from "./stageCameraMoves.ts";
import { StageCameraMoveTrack } from "./StageCameraMoveTrack.tsx";
import { stageWithCameraMove, cameraMoveDefaultParameters, cameraMoveWithAmplitude, CAMERA_MOVE_PRESETS, isAngularMove } from "./stageCameraMoves.ts";
import { StagePathEditor } from "./StagePathEditor.tsx";
import { StageCameraMoveEditor } from "./StageCameraMoveEditor.tsx";
import { STAGE_CAMERA_PRESET_IDS, cameraPresetPose } from "./stageCameraPresets.ts";
import { type CameraMoveClip } from "./stageCameraMoves.ts";
import { StagePanelHeading, StagePanelSearch } from "./DirectorStageChrome";
import { useEditorCommit } from "./useEditorCommit";
import {
  Fragment,
  useEffect,
  useId,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import * as THREE from "three";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import {
  TransformControls,
} from "three/addons/controls/TransformControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import type { CanvasNode, CanvasNodeData, StageStillItem } from "../providers/model";
import type {
  Asset,
  AssetRef,
  DirectorOutputPlanInput,
} from "../../contracts/generated.ts";
import { ControlSlider } from "../canvas/ControlSlider";
import {
  InspectorColorProperty,
  InspectorCompoundProperty,
  InspectorPropertyList,
  InspectorPropertyRow,
  InspectorSection,
  InspectorToggleProperty,
} from "../canvas/inspector/InspectorPrimitives";
import {
  createLocalStage,
  parseLocalStageValue,
  parseImportedStageValue,
  normalizeLegacyDefaultPersonName,
  probeStageAsset,
  sampleStage,
  sampleStageCamera,
  sampleStageCameraEndpoint,
  stageCameraEndpointId,
  editStageObjectAt,
  editStageObjectPlacement,
  editStageCameraAt,
  stageWithCamera,
  captureStagePreviewFrame,
  stageOutputSize,
  unregisteredStageAssets,
  sameLocalStage,
  defaultStageCamera,
  storedStagePreviewSource,
  resolveStagePreviewSource,
  sampleStagePreview,
  sampleStageEditingViewport,
  stagePreviewFrameTime,
  stagePreviewCameraId,
  stageStoryboardBlockAt,
  STAGE_RATIOS,
  STAGE_ASSET_MAX_BYTES,
} from "./stageDocument";
import type {
  LocalStageDocument,
  StageCamera,
  StageCameraRig,
  StageCameraEndpointKind,
  StageSample,
  StageMotionClip,
  StageObject,
  StageTransform,
  StageAssetRole,
  StageTransition,
  StageShot,
  StagePreviewSource,
  Vector3Value,
} from "./stageDocument";
import {
  createDirectorStageViewState,
  directorStageViewReducer,
} from "./directorStageViewState";
import { constrainLayoutResize, layoutCssVariables, layoutResizeRange } from "./directorStageLayout.ts";
import {
  groundObject,
  groundedPositionY,
  STAGE_GROUND_LEVEL,
} from "./stageGrounding.ts";
import { defaultStageObjectColor, stageObjectDefaults } from "./stageObjectDefaults.ts";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { StageLayoutResizer } from "./StageLayoutResizer.tsx";
import { StageDragNumber } from "./StageDragNumber.tsx";
import type {
  DirectorStageLeftTab,
  DirectorStageCameraPreset,
  DirectorStageResizeTarget,
  DirectorStageViewAction,
  DirectorStageViewFlag,
  DirectorStageTreeGroup,
  DirectorStageGizmo,
  DirectorStagePreviewMode,
} from "./directorStageViewState";
import {
  createStageHistory,
} from "./stageHistory";
import "./director-stage.css";
import {
  STAGE_MOTIONS,
} from "./stageMotion";
import {
  applyStageBackground, buildObject, cloneImportedAsset, createImportedRuntime, encodeStageVideo,
} from "./stageVideo.ts";
import {
  projectStageEnvironment,
  STAGE_GROUND_NAME,
  STAGE_GRID_NAME,
  STAGE_ENVIRONMENT_PRESETS,
} from "./stageEnvironment.ts";
import {
  updateStageInfiniteGrid,
  updateStageInfiniteGridObjects,
} from "./stageInfiniteGrid.ts";
import { downloadFile, downloadFilename } from "../library/assets";
import {
  assetReference,
  fetchMediaSource,
  resolveMediaSource,
} from "../../backend/creationClient.ts";
import { AssetMedia, useAssetMedia } from "../library/useAssetMedia.tsx";
import { withMediaDuration } from "./editorMedia";
import { mediaBlobDataUrl } from "./localMediaRuntime";
import type { LinkedMediaResult } from "../canvas/linkedResults";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import {
  groupStageTimelineTracks,
  projectStageTimeline,
  stageTimelineIntervals,
  stageTimelineIntervalTransition,
  stageTimelineRuler,
  stageTimeToFrame,
  snapStageTimelineTime,
  stageTimelineTimeAtX,
  stageTimelineKeyframeTarget,
  addStageTimelineKeyframeAt,
  recordStageCameraPathPoint,
  editStageObjectClipAt,
  editStageObjectMotionAt,
  removeStageTimelineKeyframe,
  type StageTimelineChannel,
  type StageTimelineTrack,
  setStageTimelineIntervalTransition,
  type StageTimelineIntervalTarget,
  type StageTimelineStoryboardInterval,
} from "./stageTimeline.ts";
import {
  stageExportPlan,
  packStageStoryboard,
  readStageStoryboard,
  sameStageStoryboard,
  type StageCutEdit,
  type StageCutReceipt,
  stageStoryboardIssueMessageKey,
} from "./stageStoryboard.ts";
import { StageStoryboardChooser } from "./StageStoryboardChooser.tsx";
import {
  StageStoryboardTrack,
  type StageStoryboardThumbnailShot,
} from "./StageStoryboardTrack.tsx";
import { StagePreviewSourceSelect } from "./StagePreviewSourceSelect.tsx";
import {
  captureStageStoryboardThumbnail,
  poseStagePreviewCamera,
} from "./stageStoryboardThumbnailRender.ts";
import { stageStoryboardThumbnailSize } from "./stageStoryboardThumbnail.ts";
import {
  applyStageEnvironment,
  aspectOf,
  displayObjects,
  disposeObject,
  isolateStageMaterials,
  missingStageModel,
  previewAspectOf,
  setStageGroundReveal,
  STAGE_UNDERGROUND_GROUND_OPACITY,
  tintStageSelection,
  vector,
  type CameraHelperRuntime,
  type ImportedRuntime,
  type LoadedStageAsset,
  type StageRuntime,
} from "./stageThreeScene.ts";
import { mountStageViewportRuntime } from "./stageViewportRuntime.ts";
import type { StageViewportLiveInputs } from "./stageViewportRuntimeTypes.ts";

/** Host delivery contract:
 * - Apply resolves true after persistence and baseline refresh, or rejects;
 *   React may not have installed the refreshed document when it resolves.
 * - After Apply, append passes savedDraft so the host skips another canvas flush.
 * - Prepare commits the stage/stills and returns a publisher bound to that source;
 *   publishing retains its boolean acknowledgement separately from saving.
 * - Storyboard edits keep their receipt/before/draft protocol; camera operations
 *   keep their accepted before/stage, review and history identities.
 */
export interface DirectorStageProps {
  projectId: string;
  onPreviewCameraMove: (input: CameraMoveRequest) => Promise<CameraMovePreflight>;
  onApplyCameraMove: (input: CameraMoveRequest) => Promise<{stage:LocalStageDocument;before:LocalStageDocument;commandId?:string}>;
  node: CanvasNode;
  onApply: (
    stage: LocalStageDocument,
    stills?: StageStillItem[],
  ) => Promise<true>;
  onClose: () => void;
  onRender: (result: LinkedMediaResult) => boolean | Promise<boolean>;
  onPrepareRender: (
    stage: LocalStageDocument,
    stills?: StageStillItem[],
    directorPlan?: DirectorOutputPlanInput,
  ) => Promise<(result: LinkedMediaResult) => Promise<boolean>>;
  /** Appends an existing camera to the open stage's Storyboard through the shared
   * `director.storyboard.append` command and returns the block as the server stored it. */
  onAppendStoryboard: (input: {
    cameraId: string;
    blockId: string;
    /** An unsaved draft was just committed through `onApply` before this call. */
    savedDraft?: boolean;
  }) => Promise<StageShot>;
  onEditStoryboard: (input: StageCutEdit & {
    before: readonly StageShot[];
    draft?: Pick<CanvasNodeData, "localStage" | "stills">;
  }) => Promise<StageCutReceipt>;
  /** Whether a pinned asset is registered in the currently open project;
   * stage JSON imports reject objects pinning assets it reports as absent. */
  isRegisteredAsset: (asset: AssetRef) => boolean;
  backgroundAssets: readonly Asset[];
  resolveAssetUrl: (asset: AssetRef) => Promise<string>;
  onImportBackground: (file: File) => Promise<AssetRef>;
}

const STAGE_TIMELINE_RULER_HEIGHT = 27;
const STAGE_TIMELINE_GROUP_ROW_HEIGHT = 22;
const STAGE_TIMELINE_TRACK_ROW_HEIGHT = 20;
/** The Storyboard row is taller than an ordinary one, so a block can hold a thumbnail.
 * The track surface receives it as a custom property: the rows the CSS lays out and
 * the height this file computes for the surface are the same number. */
const STAGE_TIMELINE_STORYBOARD_ROW_HEIGHT = 40;
const STAGE_TIMELINE_SURFACE_PADDING = 0;

const DEFAULT_BEZIER_CONTROL_POINTS: [number, number, number, number] = [
  0.333, 0.333, 0.667, 0.667,
];

function StageTransitionGraph({ transition }: { transition: StageTransition }) {
  const [x1, y1, x2, y2] = transition.kind === "bezier"
    ? transition.controlPoints
    : DEFAULT_BEZIER_CONTROL_POINTS;
  const size = 248;
  const inset = 8;
  const span = size - inset * 2;
  const point = (x: number, y: number) =>
    `${inset + x * span},${inset + (1 - y) * span}`;
  return (
    <svg className="cw-stage-transition-graph" viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
      {[0, 0.25, 0.5, 0.75, 1].map((value) => (
        <Fragment key={value}>
          <line x1={inset + value * span} y1={inset} x2={inset + value * span} y2={size - inset} />
          <line x1={inset} y1={inset + value * span} x2={size - inset} y2={inset + value * span} />
        </Fragment>
      ))}
      {transition.kind === "bezier" && (
        <g className="cw-stage-transition-handles">
          <line x1={inset} y1={size - inset} x2={inset + x1 * span} y2={inset + (1 - y1) * span} />
          <line x1={size - inset} y1={inset} x2={inset + x2 * span} y2={inset + (1 - y2) * span} />
          <circle cx={inset + x1 * span} cy={inset + (1 - y1) * span} r="3" />
          <circle cx={inset + x2 * span} cy={inset + (1 - y2) * span} r="3" />
        </g>
      )}
      <path className="cw-stage-transition-curve" d={`M ${point(0, 0)} C ${point(x1, y1)} ${point(x2, y2)} ${point(1, 1)}`} />
      <circle className="cw-stage-transition-endpoint" cx={inset} cy={size - inset} r="3" />
      <circle className="cw-stage-transition-endpoint" cx={size - inset} cy={inset} r="3" />
      <text x="4" y={size - 2}>0.00</text>
      <text x="3" y="10">1.00</text>
    </svg>
  );
}

const CAMERA_HELPER_DISPLAY_SCALE = 0.25;
const VIEWPOINT_HELPER_DISPLAY_SCALE = 0.4;
const CAMERA_ENDPOINT_HIT_RADIUS = 0.24;
const VIEWPOINT_ENDPOINT_HIT_RADIUS = 0.2;

const THUMBNAIL_RENDER_SIZE = { width: 256, height: 192 } as const;
const THUMBNAIL_CROP_SIZE = { width: 192, height: 112 } as const;
const THUMBNAIL_ZERO_TRANSFORM: StageTransform = {
  position: { x: 0, y: 0, z: 0 },
  rotation: { x: 0, y: 0, z: 0 },
  scale: { x: 1, y: 1, z: 1 },
};

function cropStageThumbnail(renderer: THREE.WebGLRenderer): string {
  const source = renderer.domElement;
  const canvas = document.createElement("canvas");
  canvas.width = THUMBNAIL_CROP_SIZE.width;
  canvas.height = THUMBNAIL_CROP_SIZE.height;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Stage thumbnail canvas is unavailable");
  const cropX = Math.max(
    0,
    Math.floor((source.width - THUMBNAIL_CROP_SIZE.width) / 2),
  );
  const cropY = Math.max(
    0,
    Math.floor((source.height - THUMBNAIL_CROP_SIZE.height) / 2),
  );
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
  modelSharesAssetResources: boolean,
  frontPortrait = false,
): string | null {
  let renderer: THREE.WebGLRenderer | null = null;
  let ground: THREE.Mesh | null = null;
  try {
    renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: false,
      preserveDrawingBuffer: true,
    });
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
      // Keep the person centered over the origin with its lowest point on y=0.
      model.position.y -= bounds.min.y;
      bounds.translate(new THREE.Vector3(0, -bounds.min.y, 0));
    }
    const center = bounds.getCenter(new THREE.Vector3());
    const size = bounds.getSize(new THREE.Vector3());
    const extent = Math.max(size.x, size.y, size.z, 0.5);
    const camera = new THREE.PerspectiveCamera(
      32,
      frameSize.width / frameSize.height,
      0.01,
      100,
    );
    const verticalHalfAngle = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    if (frontPortrait) {
      // Fit the full bounds on the final image, with room around head and feet.
      const fit = Math.max(size.y, size.x / camera.aspect);
      const distance = size.z / 2 + (fit * 1.2) / (2 * verticalHalfAngle);
      camera.position.set(center.x, center.y, center.z + distance);
    } else {
      const distance = extent / (2 * verticalHalfAngle);
      camera.position.set(
        center.x + distance * 0.85,
        center.y + extent * 0.25,
        center.z + distance * 1.15,
      );
    }
    camera.lookAt(center);
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
    return frontPortrait
      ? renderer.domElement.toDataURL("image/png")
      : cropStageThumbnail(renderer);
  } catch {
    return null;
  } finally {
    if (ground) {
      ground.geometry.dispose();
      if (ground.material instanceof THREE.Material) ground.material.dispose();
    }
    if (!modelSharesAssetResources) disposeObject(model);
    renderer?.forceContextLoss();
    renderer?.dispose();
  }
}

function renderStageObjectThumbnailNow(
  value: StageObject,
  loaded?: LoadedStageAsset,
): string | null {
  const normalized: StageObject = {
    ...value,
    ...THUMBNAIL_ZERO_TRANSFORM,
  };
  if (loaded) {
    normalized.source = value.source;
    return renderStageObjectModelThumbnail(
      cloneImportedAsset(normalized, loaded),
      true,
    );
  }
  return renderStageObjectModelThumbnail(
    buildObject(normalized),
    false,
    value.kind === "person",
  );
}

function StageObjectPreview({
  object,
  portrait,
}: {
  portrait?: string;
  object: Pick<
    StageObject,
    "kind" | "color" | "thumbnailCapture" | "thumbnailSource"
  >;
}) {
  const thumbnail = portrait ?? object.thumbnailCapture ?? object.thumbnailSource;
  const media = useAssetMedia(thumbnail);
  const ready = Boolean(thumbnail && media.state === "ready" && media.src);
  return (
    <span
      className="cw-stage-object-preview"
      data-stage-object-kind={object.kind}
      data-thumbnail-state={ready ? "ready" : "empty"}
      aria-hidden="true"
    >
      {ready ? (
        <img src={media.src} alt="" />
      ) : (
        <span className="cw-stage-object-preview-empty" />
      )}
    </span>
  );
}

function materializeStageThumbnails(
  stage: LocalStageDocument,
): LocalStageDocument {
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

type CameraPresetId = DirectorStageCameraPreset;
const axes = ["x", "y", "z"] as const;
const titles: Record<StageObject["kind"], MessageKey> = {
  person: "editors.stage.ui.objectPerson",
  box: "editors.stage.ui.objectBox",
  sphere: "editors.stage.ui.objectSphere",
  cylinder: "editors.stage.ui.objectCylinder",
  cone: "editors.stage.ui.objectCone",
  pyramid: "editors.stage.ui.objectPyramid",
  torus: "editors.stage.ui.objectTorus",
  plane: "editors.stage.ui.objectPlane",
  capsule: "editors.stage.ui.objectCapsule",
  disk: "editors.stage.ui.objectDisk",
  arc: "editors.stage.ui.objectArc",
  halfCylinder: "editors.stage.ui.objectHalfCylinder",
  gltf: "editors.stage.ui.objectGltf",
};
const BUILTIN_CHARACTER_KINDS = ["person"] as const;
const BUILTIN_OBJECT_KINDS = [
  "box",
  "sphere",
  "cylinder",
  "cone",
  "pyramid",
  "torus",
  "plane",
  "capsule",
  "disk",
  "arc",
  "halfCylinder",
] as const;

function createStageObjectTemplate(
  kind: StageObject["kind"],
  name: string,
  id: string,
): StageObject {
  return {
    id,
    kind,
    name,
    color: defaultStageObjectColor(kind),
    position: { x: 0, y: 0, z: 0 },
    ...stageObjectDefaults(),
  };
}

/** Measure a placement preview and return the root Y that puts its lowest
 * rendered point on the business ground plane. Built-ins use the same geometry
 * as the viewport; imported scenes use their authored bounds. */
function groundedPlacementY(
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
  const nextY = groundedPositionY(probe, desiredY, STAGE_GROUND_LEVEL);
  if (!sourceGroup) disposeObject(probe);
  return nextY;
}

async function loadStageAsset(source: string): Promise<LoadedStageAsset> {
  const resolved = await resolveMediaSource(source);
  if (!resolved) throw new Error("Stage asset source is missing.");
  const loaded = await new GLTFLoader().loadAsync(resolved);
  return { scene: loaded.scene, animations: loaded.animations };
}
function updateLineSegments(
  line: THREE.LineSegments,
  points: THREE.Vector3[],
) {
  line.geometry.dispose();
  line.geometry = new THREE.BufferGeometry().setFromPoints(points);
}
function buildCameraRigHelper(cameraId: string): CameraHelperRuntime {
  const root = new THREE.Group();
  root.userData.cameraRigId = cameraId;

  const camera = new THREE.Group();
  camera.userData.cameraEndpoint = {
    id: stageCameraEndpointId(cameraId, "camera"),
    cameraId,
    kind: "camera" as const,
  };
  const body = new THREE.Mesh(
    new THREE.BoxGeometry(0.36, 0.24, 0.44),
    new THREE.MeshBasicMaterial({ color: 0x8ea6ff }),
  );
  body.position.z = -0.08;
  camera.add(body);
  camera.scale.setScalar(CAMERA_HELPER_DISPLAY_SCALE);

  // Keep the visual marker small without making it frustratingly precise to
  // select. These transparent meshes are director-only hit targets; their
  // endpoint metadata is the same stable identity used by the visible group.
  const cameraHitTarget = new THREE.Mesh(
    new THREE.SphereGeometry(CAMERA_ENDPOINT_HIT_RADIUS, 8, 6),
    new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0,
      depthWrite: false,
    }),
  );
  cameraHitTarget.userData.cameraEndpoint = camera.userData.cameraEndpoint;

  const viewpoint = new THREE.Group();
  viewpoint.userData.cameraEndpoint = {
    id: stageCameraEndpointId(cameraId, "viewpoint"),
    cameraId,
    kind: "viewpoint" as const,
  };
  viewpoint.add(
    new THREE.Mesh(
      new THREE.SphereGeometry(0.12, 16, 12),
      new THREE.MeshBasicMaterial({ color: 0xffc861 }),
    ),
  );
  viewpoint.scale.setScalar(VIEWPOINT_HELPER_DISPLAY_SCALE);
  const viewpointHitTarget = new THREE.Mesh(
    new THREE.SphereGeometry(VIEWPOINT_ENDPOINT_HIT_RADIUS, 8, 6),
    new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0,
      depthWrite: false,
    }),
  );
  viewpointHitTarget.userData.cameraEndpoint = viewpoint.userData.cameraEndpoint;

  const sightLine = new THREE.LineSegments(
    new THREE.BufferGeometry(),
    new THREE.LineBasicMaterial({ color: 0xffc861 }),
  );
  const frustum = new THREE.LineSegments(
    new THREE.BufferGeometry(),
    new THREE.LineBasicMaterial({ color: 0x8ea6ff }),
  );
  root.add(camera, viewpoint, cameraHitTarget, viewpointHitTarget, sightLine, frustum);
  return {
    root,
    camera,
    viewpoint,
    cameraHitTarget,
    viewpointHitTarget,
    sightLine,
    frustum,
  };
}

/**
 * A still is a clean frame. What only the director works with goes out of it for
 * that one render and comes back afterwards: the camera rigs, the motion paths and
 * guides, the grid and the gizmos. The preview surfaces and the Storyboard pictures
 * leave the rigs and the gizmos out where they draw, and the export drops the rigs'
 * group.
 */
function hideDirectorOnlyLayers(runtime: StageRuntime): () => void {
  const layers = [
    runtime.cameraHelpers,
    runtime.helpers,
    runtime.grid,
    runtime.translate.getHelper(),
    runtime.rotate.getHelper(),
    runtime.scale.getHelper(),
  ];
  const visibility = layers.map((layer) => [layer, layer.visible] as const);
  layers.forEach((layer) => {
    layer.visible = false;
  });
  return () => {
    visibility.forEach(([layer, visible]) => {
      layer.visible = visible;
    });
  };
}

const focalLength = (fov: number) =>
  12 / Math.tan(THREE.MathUtils.degToRad(fov) / 2);
const fovFromFocal = (focal: number) =>
  THREE.MathUtils.radToDeg(2 * Math.atan(12 / focal));
const stageNumberStep = 0.01;
const stagePositionMin = -20;
const stagePositionMax = 20;
const stageRotationMin = -180;
const stageRotationMax = 180;
const stageScaleMin = 0.01;
const stageScaleMax = 4;
const stageFovMin = 10;
const stageFovMax = 120;
const stageFocalMin = focalLength(stageFovMax);
const stageFocalMax = focalLength(stageFovMin);
const stageMotionSpeedMin = 0.1;
const stageMotionSpeedMax = 4;
const formatStageNumber = (value: number) => {
  const rounded = Number(value.toFixed(2));
  return Object.is(rounded, -0) ? "0" : String(rounded);
};

function StageAssetTabIcon({ tab }: { tab: DirectorStageLeftTab }) {
  return (
    <CanvasIcon name={{
      characters: "subject",
      objects: "product",
      cameras: "camera",
      background: "image",
    }[tab]} />
  );
}

type StageBackgroundFilter = "all" | "panoramic" | "flat";

function StageBackgroundImageIcon() {
  return (
    <svg viewBox="0 0 20 20" aria-hidden="true">
      <rect x="2.5" y="3" width="15" height="14" rx="2" />
      <circle cx="7" cy="7.5" r="1.25" />
      <path d="m4.5 15 4-4 2.5 2.25 1.75-1.75 2.75 2.75" />
    </svg>
  );
}

function StageBackgroundPreview({
  asset,
  resolveAssetUrl,
}: {
  asset: Asset;
  resolveAssetUrl: (asset: AssetRef) => Promise<string>;
}) {
  const [source, setSource] = useState("");
  const { id, revision, fingerprint, kind } = asset;
  useEffect(() => {
    let active = true;
    setSource("");
    void resolveAssetUrl({ assetId: id, revision, fingerprint, kind })
        .then((url) => {
          if (active) setSource(url);
        })
        .catch(() => {
          if (active) setSource("");
        });
    return () => {
      active = false;
    };
  }, [id, revision, fingerprint, kind, resolveAssetUrl]);
  return (
    <span className="cw-stage-background-card-preview">
      {source ? (
        <img src={source} alt="" />
      ) : (
        <span className="cw-stage-background-card-placeholder">
          <StageBackgroundImageIcon />
        </span>
      )}
    </span>
  );
}

type StageEdit = (operation: (current: LocalStageDocument) => LocalStageDocument) => void;
type StageEnvironmentSelectValue = (typeof STAGE_ENVIRONMENT_PRESETS)[number]["preset"] | "custom";

function currentEnvironmentPreset(stage: LocalStageDocument): StageEnvironmentSelectValue {
  const preset = STAGE_ENVIRONMENT_PRESETS.find((candidate) =>
    stage.background === candidate.background &&
    stage.environment.groundColor === candidate.groundColor &&
    stage.environment.groundVisible === candidate.groundVisible &&
    stage.environment.exposure === candidate.exposure &&
    stage.lights.every((light) => {
      const expected = candidate.lights[light.id];
      return light.color === expected.color &&
        light.intensity === expected.intensity &&
        light.castShadow === expected.castShadow &&
        light.position.x === expected.position.x &&
        light.position.y === expected.position.y &&
        light.position.z === expected.position.z;
    }),
  );
  return preset?.preset ?? "custom";
}

function StageEnvironmentControls({
  stage,
  backgroundAssets,
  includeBackgroundAsset = false,
  onApplyPreset,
  onEdit,
  onPreview,
  onValueDragStart,
  onValueDragCancel,
}: {
  stage: LocalStageDocument;
  backgroundAssets: readonly Asset[];
  includeBackgroundAsset?: boolean;
  onApplyPreset: (preset: (typeof STAGE_ENVIRONMENT_PRESETS)[number]["preset"]) => void;
  onEdit: StageEdit;
  onPreview?: StageEdit;
  onValueDragStart?: () => void;
  onValueDragCancel?: () => void;
}) {
  const { t } = useI18n();
  const activePreset = currentEnvironmentPreset(stage);
  const editEnvironment = (patch: Partial<LocalStageDocument["environment"]>) =>
    onEdit((current) => ({
      ...current,
      environment: { ...current.environment, ...patch },
    }));
  const previewEnvironment = (patch: Partial<LocalStageDocument["environment"]>) =>
    (onPreview ?? onEdit)((current) => ({
      ...current,
      environment: { ...current.environment, ...patch },
    }));
  return (
    <>
      <InspectorPropertyList>
      <InspectorPropertyRow label={t("editors.stage.ui.environmentPreset")}>
        <select aria-label={t("editors.stage.ui.environmentPreset")} value={activePreset}
          onChange={(event) => {
            const preset = STAGE_ENVIRONMENT_PRESETS.find((candidate) => candidate.preset === event.target.value);
            if (preset) onApplyPreset(preset.preset);
          }}>
          <option value="custom" disabled>{t("editors.stage.ui.environmentPreset.custom")}</option>
          {STAGE_ENVIRONMENT_PRESETS.map((preset) => (
            <option key={preset.preset} value={preset.preset}>
              {t(`editors.stage.ui.environmentPreset.${preset.preset}` as never)}
            </option>
          ))}
        </select>
      </InspectorPropertyRow>
      <InspectorColorProperty label={t("editors.stage.ui.background")}
        value={stage.background}
        onChange={(background) => onEdit((current) => ({ ...current, background }))} />
      {includeBackgroundAsset && (
        <InspectorPropertyRow label={t("editors.stage.ui.backgroundAsset")}>
          <select aria-label={t("editors.stage.ui.backgroundAsset")}
            value={stage.environment.backgroundAsset?.assetId ?? ""}
            onChange={(event) => {
              const selected = backgroundAssets.find((asset) => asset.id === event.target.value);
              editEnvironment({ backgroundAsset: selected ? assetReference(selected) : null });
            }}>
            <option value="">{t("editors.stage.ui.backgroundAssetFallback")}</option>
            {backgroundAssets.map((asset) => <option key={asset.id} value={asset.id}>{asset.name}</option>)}
          </select>
        </InspectorPropertyRow>
      )}
      <InspectorColorProperty label={t("editors.stage.ui.groundColor")}
        value={stage.environment.groundColor}
        onChange={(groundColor) => editEnvironment({ groundColor })} />
      <InspectorToggleProperty label={t("editors.stage.ui.groundVisible")}
        checked={stage.environment.groundVisible}
        onChange={(groundVisible) => editEnvironment({ groundVisible })} />
      <StageDragNumber
        label={t("editors.stage.ui.exposure")}
        ariaLabel={t("editors.stage.ui.exposure")}
        value={stage.environment.exposure}
        min={0}
        max={4}
        step={stageNumberStep}
        formatValue={formatStageNumber}
        onDragStart={onValueDragStart}
        onDragCancel={onValueDragCancel}
        onPreview={(exposure) => previewEnvironment({ exposure })}
        onCommit={(exposure) => editEnvironment({ exposure })}
      />
      </InspectorPropertyList>
      {stage.lights.map((light) => {
        const roleLabel = t(`editors.stage.ui.light.${light.id}` as never);
        const updateLight = (patch: Partial<typeof light>, preview = false) =>
          (preview ? onPreview ?? onEdit : onEdit)((current) => ({
            ...current,
            lights: current.lights.map((candidate) =>
              candidate.id === light.id ? { ...candidate, ...patch } : candidate,
            ),
          }));
        const updateLightPosition = (
          axis: keyof Vector3Value,
          value: number,
          preview = false,
        ) => updateLight({ position: { ...light.position, [axis]: value } }, preview);
        return (
          <InspectorSection key={light.id} title={roleLabel} defaultExpanded={false}>
            <InspectorPropertyList>
            <InspectorColorProperty label={t("editors.stage.ui.lightColor", { role: roleLabel })}
              value={light.color} onChange={(color) => updateLight({ color })} />
            <StageDragNumber
              label={t("editors.stage.ui.lightIntensity", { role: roleLabel })}
              ariaLabel={t("editors.stage.ui.lightIntensity", { role: roleLabel })}
              value={light.intensity}
              min={0}
              max={10}
              step={0.1}
              formatValue={formatStageNumber}
              onDragStart={onValueDragStart}
              onDragCancel={onValueDragCancel}
              onPreview={(intensity) => updateLight({ intensity }, true)}
              onCommit={(intensity) => updateLight({ intensity })}
            />
            <InspectorCompoundProperty label={t("editors.stage.ui.lightPosition", { role: roleLabel })}>
            <div className="cw-stage-vector">
              {(["x", "y", "z"] as const).map((axis) => (
                <StageDragNumber
                  key={axis}
                  label={axis.toUpperCase()}
                  ariaLabel={t("editors.stage.ui.lightPositionAxis", {
                    role: roleLabel,
                    axis: axis.toUpperCase(),
                  })}
                  value={light.position[axis]}
                  min={stagePositionMin}
                  max={stagePositionMax}
                  step={stageNumberStep}
                  formatValue={formatStageNumber}
                  unit={t("editors.stage.ui.unit.metres")}
                  valueAlign="start"
                  onDragStart={onValueDragStart}
                  onDragCancel={onValueDragCancel}
                  onPreview={(value) => updateLightPosition(axis, value, true)}
                  onCommit={(value) => updateLightPosition(axis, value)}
                />
              ))}
            </div>
            </InspectorCompoundProperty>
            <InspectorToggleProperty label={t("editors.stage.ui.lightCastShadow", { role: roleLabel })}
              checked={light.castShadow} disabled={light.id === "hemisphere"}
              onChange={(castShadow) => updateLight({ castShadow })} />
            </InspectorPropertyList>
          </InspectorSection>
        );
      })}
      <InspectorPropertyList>
        <InspectorToggleProperty label={t("editors.stage.ui.grid")}
          checked={stage.grid}
          onChange={(grid) => onEdit((current) => ({ ...current, grid }))} />
      </InspectorPropertyList>
    </>
  );
}

function VectorFields({
  label,
  value,
  onChange,
  onPreviewChange,
  onDragStart,
  onDragCancel,
  rotation = false,
  min,
  unit,
}: {
  label: string;
  value: Vector3Value;
  onChange: (value: Vector3Value) => void;
  onPreviewChange?: (value: Vector3Value) => void;
  onDragStart?: () => void;
  onDragCancel?: () => void;
  rotation?: boolean;
  min?: number;
  /** The unit of each axis, already translated; none for a ratio such as scale. */
  unit?: string;
}) {
  const rangeMin = rotation ? stageRotationMin : min ?? stagePositionMin;
  const rangeMax = rotation
    ? stageRotationMax
    : min !== undefined
      ? stageScaleMax
      : stagePositionMax;
  const display = (axis: keyof Vector3Value) =>
    Number(
      (rotation ? THREE.MathUtils.radToDeg(value[axis]) : value[axis]).toFixed(2),
    );
  return (
    <InspectorSection title={label}>
      <div className="cw-stage-vector">
        {axes.map((axis) => {
          const update = (raw: number, preview: boolean) => {
            const next = {
              ...value,
              [axis]: rotation ? THREE.MathUtils.degToRad(raw) : raw,
            };
            if (preview) (onPreviewChange ?? onChange)(next);
            else onChange(next);
          };
          return (
            <StageDragNumber
              key={axis}
              label={axis.toUpperCase()}
              // Show the persisted value even when it sits outside the
              // input range: pre-clamping here displays a value the object
              // does not hold and the first drag would commit the clamp.
              value={display(axis)}
              ariaLabel={label + " " + axis.toUpperCase()}
              step={stageNumberStep}
              formatValue={formatStageNumber}
              min={rangeMin}
              max={rangeMax}
              unit={unit}
              valueAlign="start"
              onDragStart={onDragStart}
              onDragCancel={onDragCancel}
              onPreview={(next) => update(next, true)}
              onCommit={(next) => update(next, false)}
            />
          );
        })}
      </div>
    </InspectorSection>
  );
}

export function DirectorStage({
  node,
  projectId,
  onApply: deliverApply,
  onClose,
  onRender,
  onPrepareRender: deliverPrepareRender,
  onAppendStoryboard: deliverAppendStoryboard,
  onEditStoryboard: deliverEditStoryboard,
  onPreviewCameraMove,
  onApplyCameraMove: deliverApplyCameraMove,
  isRegisteredAsset,
  backgroundAssets,
  resolveAssetUrl,
  onImportBackground,
}: DirectorStageProps) {
  const { t } = useI18n();
  const [movementConflict, setMovementConflict] = useState(false);
  const observeMovementDelivery = <T,>(perform: () => T | Promise<T>): Promise<T> =>
    draft.observeMovementDelivery(perform, {
      conflict: () => setMovementConflict(true),
      conflictError: () => new Error(t("cameraMove.appliedDraftRetained")),
    });
  const onApply: DirectorStageProps["onApply"] = (...args) => observeMovementDelivery(() => deliverApply(...args));
  const onPrepareRender = (...args: Parameters<DirectorStageProps["onPrepareRender"]>) => observeMovementDelivery(() => deliverPrepareRender(...args));
  const onAppendStoryboard = (...args: Parameters<DirectorStageProps["onAppendStoryboard"]>) => observeMovementDelivery(() => deliverAppendStoryboard(...args));
  const onEditStoryboard = (...args: Parameters<DirectorStageProps["onEditStoryboard"]>) => observeMovementDelivery(() => deliverEditStoryboard(...args));
  const onApplyCameraMove = (...args: Parameters<DirectorStageProps["onApplyCameraMove"]>) => observeMovementDelivery(() => deliverApplyCameraMove(...args));
  const [historyState, setHistoryState] = useState(() =>
    createStageHistory(
      materializeStageThumbnails(
        normalizeLegacyDefaultPersonName(
          node.data.localStage
            ? parseLocalStageValue(node.data.localStage, t)
            : createLocalStage(t),
          t("editors.stage.defaultPersonName"),
        ),
      ),
    ),
  );
  const commit = useEditorCommit(onClose);
  const stage = historyState.present;
  interface DirectorStageLiveInputs extends StageViewportLiveInputs {
    selectedCameraId: string | null;
    /** Read by history paths that install a document outside a render. */
    selectedStoryboardBlockId: string | null;
    dirty: boolean;
    navigate: (direction: "undo" | "redo") => void;
  }
  const liveInputs = useRef<DirectorStageLiveInputs | null>(null);
  const readLive = (): DirectorStageLiveInputs => liveInputs.current!;

  const [draft] = useState(() =>
    createStageDraftController(historyState, node.data.stills ?? []),
  );
  const [movementDraft, setMovementDraft] = useState<{
    cameraId: string;
    clip: CameraMoveClip;
    mainTime: number;
    view: StageCamera;
    camera?: StageCameraRig;
  } | null>(null);
  const [movementTimelineContainer, setMovementTimelineContainer] = useState<HTMLDivElement | null>(null);
  const [movementPreview, setMovementPreview] = useState({ time: 0, step: 0 });
  const [movementSeek, setMovementSeek] = useState<{ time: number } | null>(null);
  const movementStage = useMemo(() => movementDraft?.camera ? {...stage,cameras:[...stage.cameras,movementDraft.camera]} : stage,[stage,movementDraft?.camera]);

  const [viewState, dispatchView] = useReducer(
    directorStageViewReducer,
    // What the preview opens on is read from the stored document this one time.
    createDirectorStageViewState(
      stage.objects[0]?.id ?? null,
      storedStagePreviewSource(stage),
    ),
  );
  const selection = viewState.selection;
  const selected = selection?.kind === "object" ? selection.objectId : null;
  const selectedCameraId =
    selection?.kind === "camera" ? selection.cameraId : null;

  /** Which end of the selected camera the gizmo edits. Read while a camera is selected. */
  const cameraEndpoint = viewState.cameraEndpoint;
  const cameraPreview = viewState.cameraPreview;
  const previewMode = viewState.previewMode;
  const viewFlags = viewState.viewFlags;
  const viewMenu = viewState.viewMenuOpen;
  const viewfinder = viewState.interactionMode.kind === "viewfinder";
  const pendingPlacement =
    viewState.interactionMode.kind === "placement"
      ? viewState.interactionMode
      : null;
  const pendingKind = pendingPlacement?.objectKind ?? null;
  const pendingPlacementSourceId = pendingPlacement?.sourceObjectId ?? null;
  const pendingCameraPreset =
    viewState.interactionMode.kind === "cameraPreset"
      ? viewState.interactionMode.preset
      : null;
  /** A preset is placed on a subject, so a stage without one has nothing to place a
   * camera on. A new stage opens without subjects. */
  const hasSubjects = stage.objects.length > 0;
  const assetRole = viewState.assetRole;
  const leftTab = viewState.leftTab;
  const treeGroups = viewState.treeGroups;
  const helpOpen = viewState.helpOpen;
  const drawerOpen = viewState.drawerOpen;
  const selectedStills = viewState.selectedStillIds;
  const previewStillId = viewState.previewStillId;
  const exportOpen = viewState.exportDialog.kind === "open";
  const exportSource = viewState.exportDialog.source;
  const exportClarity = viewState.exportDialog.clarity;
  const exportFps = viewState.exportDialog.fps;
  const activeGizmo = viewState.activeGizmo;
  const stageLayout = viewState.layout;
  // View action payloads live here; callers choose intent without rebuilding them.
  const setView = (action: DirectorStageViewAction) => dispatchView(action);
  const setSelected = (objectId: string | null) =>
    setView({ type: "selectObject", objectId });
  const setSelectedCamera = (cameraId: string | null) =>
    setView({ type: "selectCamera", cameraId });
  const setPendingKind = (
      objectKind: StageObject["kind"] | null,
      sourceObjectId: string | null = null,
    ) =>
    setView(
      objectKind
        ? { type: "armPlacement", objectKind, sourceObjectId }
        : { type: "cancelPlacement" },
    );
  const setPendingCameraPreset = (preset: CameraPresetId | null) =>
    setView(
      preset
        ? { type: "armCameraPreset", preset }
        : { type: "cancelCameraPreset" },
    );
  const setViewMenu = (open: boolean) => setView({ type: "setViewMenu", open });
  const setLeftTab = (tab: DirectorStageLeftTab) =>
    setView({ type: "setLeftTab", tab });
  const setAssetRole = (role: StageAssetRole) =>
    setView({ type: "setAssetRole", role });
  const setPreviewStillId = (stillId: string | null) =>
    setView({ type: "setPreviewStill", stillId });
  const setExportSource = (source: StagePreviewSource) =>
    setView({ type: "setExportSource", source });
  const setExportClarity = (clarity: number) =>
    setView({ type: "setExportClarity", clarity });
  const setExportFps = (fps: number) => setView({ type: "setExportFps", fps });
  const setDrawerOpen = (open: boolean) => setView({ type: "setDrawer", open });
  const setHelpOpen = (open: boolean) => setView({ type: "setHelp", open });
  const setStoryboardSelection = (blockId: string | null) =>
    setView({ type: "selectStoryboardBlock", blockId });
  const setPreviewSourceView = (source: StagePreviewSource) =>
    setView({ type: "setPreviewSource", source });
  const setLayoutSizeView = (target: DirectorStageResizeTarget, value: number) =>
    setView({ type: "setLayoutSize", target, value });
  const setGizmo = (gizmo: DirectorStageGizmo) => setView({ type: "setGizmo", gizmo });
  const setPreviewMode = (mode: DirectorStagePreviewMode) => setView({ type: "setPreviewMode", mode });
  const toggleViewMenu = () => setView({ type: "toggleViewMenu" });
  const setViewFlag = (flag: DirectorStageViewFlag, enabled: boolean) =>
    setView({ type: "setViewFlag", flag, enabled });
  const toggleViewFlag = (flag: DirectorStageViewFlag) => setView({ type: "toggleViewFlag", flag });
  const toggleTreeGroup = (group: DirectorStageTreeGroup) => setView({ type: "toggleTreeGroup", group });
  const toggleCameraPreview = () => setView({ type: "toggleCameraPreview" });
  const toggleViewfinder = () => setView({ type: "toggleViewfinder" });
  const toggleHelp = () => setView({ type: "toggleHelp" });
  const toggleDrawer = () => setView({ type: "toggleDrawer" });
  const clearStillSelection = () => setView({ type: "clearStillSelection" });
  const setStillSelection = (stillIds: readonly string[]) => setView({ type: "setStillSelection", stillIds });
  const openExportDialog = (source: StagePreviewSource, clarity: number, fps: number) =>
    setView({ type: "openExport", source, clarity, fps });
  const closeExport = () => setView({ type: "closeExport" });
  /** Selects a camera and the end of it being edited, its body or its viewpoint. */
  const selectCameraEndpoint = (
    cameraId: string,
    endpoint: StageCameraEndpointKind,
  ) => setView({ type: "selectCameraEndpoint", cameraId, endpoint });
  const toggleStill = (id: string) =>
    setView({ type: "toggleStillSelection", stillId: id });
  const [error, setError] = useState(""),
    [playing, setPlaying] = useState(false),
    [time, setTime] = useState(0),
    [ready, setReady] = useState(false);
  const [inserted, setInserted] = useState(false);
  const [selectedTimelinePoint, setSelectedTimelinePoint] = useState<{
    trackId: string;
    pointId: string;
  } | null>(null);
  const [selectedTimelineInterval, setSelectedTimelineInterval] = useState<{
    id: string;
    trackId: string;
    startPointId: string;
    endPointId: string;
    anchorLeft: number;
    anchorBottom: number;
  } | null>(null);
  const [expandedTimelineGroups, setExpandedTimelineGroups] = useState<
    Record<string, boolean>
  >({});
  /** The camera chooser above the Storyboard track's `+`. View state only: it is
   * never saved, and it closes with the timeline that owns the `+`. */
  const [storyboardChooserOpen, setStoryboardChooserOpen] = useState(false);
  /** One add at a time: the `+` cannot start a second command while one is in flight. */
  const [storyboardAppending, setStoryboardAppending] = useState(false);
  const storyboardAppendingRef = useRef(false);
  const [storyboardEditPending, setStoryboardEditPending] = useState(false);
  const storyboardEditPendingRef = useRef(false);
  const [storyboardPreview, setStoryboardPreview] = useState<StageShot[] | null>(null);
  const storyboardPreviewRef = useRef(storyboardPreview);
  const previewStoryboard = (shots: StageShot[] | null) => {
    storyboardPreviewRef.current = shots;
    setStoryboardPreview(shots);
  };
  /** A block is being dragged to another place in the Storyboard. Like a command in
   * flight or a preview, it keeps what would change the Storyboard unusable until it is
   * over. It is view state, and nothing is written. */
  const [storyboardDragging, setStoryboardDragging] = useState(false);
  const storyboardDraggingRef = useRef(false);
  const dragStoryboard = (dragging: boolean) => {
    storyboardDraggingRef.current = dragging;
    setStoryboardDragging(dragging);
  };
  /** Whether the Storyboard is being changed, and whatever would change it must
   * wait: one of its commands is in flight, an edit of it is previewed, or a block is
   * being dragged to another place. The first is read in a render, the second by the
   * code that runs between renders. */
  const storyboardBusy = storyboardEditPending || storyboardPreview !== null || storyboardDragging;
  const storyboardBusyNow = () =>
    storyboardEditPendingRef.current || storyboardPreviewRef.current ||
    storyboardDraggingRef.current;
  const storyboardAddRef = useRef<HTMLButtonElement | null>(null);
  const storyboardChooserId = useId();
  const storyboardReasonId = useId();
  const [confirmingClose, setConfirmingClose] = useState(false);
  const consoleRef = useRef<HTMLDivElement>(null);
  const pipFrameRef = useRef<HTMLDivElement>(null);
  const pipDrag = useRef<{
    pointerId: number;
    x: number;
    y: number;
  } | null>(null);
  const consoleId = useId();
  const nestedDialogRef = useRef<HTMLDivElement>(null);
  const nestedDialog = helpOpen
    ? "help"
    : exportOpen
      ? "export"
      : previewStillId
        ? "preview"
        : confirmingClose
          ? "confirm"
          : null;
  useEffect(() => {
    if (!nestedDialog) return;
    const previous =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const frame = requestAnimationFrame(() => {
      const root = nestedDialogRef.current;
      const first = root?.querySelector<HTMLElement>(
        EDITOR_FOCUS_SELECTOR,
      );
      (first ?? root)?.focus();
    });
    return () => {
      cancelAnimationFrame(frame);
      if (previous?.isConnected) previous.focus();
    };
  }, [nestedDialog]);
  const trapNestedDialog = (
    event: React.KeyboardEvent<HTMLDivElement>,
    onEscape: () => void,
  ) => {
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      onEscape();
      return;
    }
    if (event.key !== "Tab") return;
    cycleTabFocus(event, nestedDialogRef.current);
  };
  useEffect(() => {
    const previous =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    consoleRef.current?.focus();
    return () => {
      document.body.style.overflow = overflow;
      if (previous?.isConnected) previous.focus();
    };
  }, []);
  const [renderProgress, setRenderProgress] = useState<number | null>(null);
  const [assetQuery, setAssetQuery] = useState("");
  const [backgroundFilter, setBackgroundFilter] =
    useState<StageBackgroundFilter>("all");
  const [backgroundImporting, setBackgroundImporting] = useState(false);
  const [backgroundNotice, setBackgroundNotice] = useState("");
  const [treeQuery, setTreeQuery] = useState("");

  const actionBarRef = useRef<HTMLDivElement | null>(null);
  const viewSettingsButtonRef = useRef<HTMLButtonElement | null>(null);
  const viewMenuRef = useRef<HTMLDivElement | null>(null);
  const pendingCameraPresetRef = useRef<CameraPresetId | null>(null);
  pendingCameraPresetRef.current = pendingCameraPreset;

  /** One-time first-add help: survives reloads and sibling editors. */
  const helpSeen = useRef(
    (() => {
      try {
        return localStorage.getItem("opendirector.stageHelp.v1") === "seen";
      } catch {
        return false;
      }
    })(),
  );
  const liveFov = useRef<number | null>(null);
  const liveFovRef = liveFov;
  const [assetRetry, setAssetRetry] = useState(0);
  const [assetNotice, setAssetNotice] = useState("");
  const [durationInput, setDurationInput] = useState<string | null>(null);
  const [durationNotice, setDurationNotice] = useState("");
  /** Drawer draft over node.data.stills: pinned items plus unsaved captures,
   * committed as a whole by the next prepare or apply operation. */
  const [stills, setStills] = useState<StageStillItem[]>(
    node.data.stills ?? [],
  );
  const [stillSaving, setStillSaving] = useState(false);
  /** Last state a prepare or apply committed. The unsaved-close guard and
   * the auto-poster rule must compare against this, not the mount-time
   * node props, because prepares commit mid-session. */
  const committedBaseline = draft.committed;
  const [renderedAt, setRenderedAt] = useState<{
    width: number;
    height: number;
    fps: number;
  } | null>(null);
  const renderPublisher = useRef<
    ((result: LinkedMediaResult) => boolean | Promise<boolean>) | null
  >(null);
  const [rendered, setRendered] = useState<Blob | null>(null);
  const exporting = useRef<AbortController | null>(null);
  /** Pictures one Storyboard block's frame on the live scene. It exists only while the
   * viewport does, and the track asks it for one picture at a time, in idle time. */
  const storyboardThumbnail = useRef<
    ((cameraId: string, start: number) => StageStoryboardThumbnailShot) | null
  >(null);
  /** How many times the live scene gained what the document alone does not announce:
   * a model's load landing, a background texture arriving or failing. The Storyboard
   * pictures name it, so one made before such a change is made again. It is view
   * state: never written into the stage. */
  const [sceneRevision, setSceneRevision] = useState(0);
  /** Call where the scene itself changes and no document field does. */
  const sceneGained = () => setSceneRevision((count) => count + 1);
  // The view HUD is plain DOM built inside the mount-only runtime effect;
  // this ref lets a locale switch re-render its labels.
  const viewHudRef = useRef<{
    mode: HTMLElement;
    reset: HTMLElement;
  } | null>(null);
  const mount = useRef<HTMLDivElement>(null),
    runtime = useRef<StageRuntime | null>(null),
    importInput = useRef<HTMLInputElement>(null),
    assetInput = useRef<HTMLInputElement>(null),
    backgroundInput = useRef<HTMLInputElement>(null),
    ownedAssetUrls = useRef(new Set<string>()),
    active = useRef(true);
  const layoutDrag = useRef<{
    target: DirectorStageResizeTarget;
    pointerId: number;
  } | null>(null);
  const timelineRulerDrag = useRef<number | null>(null);
  const resizeRange = (target: DirectorStageResizeTarget) =>
    layoutResizeRange(stageLayout, target, consoleRef.current?.clientWidth);
  const setLayoutSize = (target: DirectorStageResizeTarget, value: number) => {
    setLayoutSizeView(target, constrainLayoutResize(stageLayout, target, value, consoleRef.current?.clientWidth));
  };
  const beginLayoutResize = (
    target: DirectorStageResizeTarget,
    event: React.PointerEvent<HTMLDivElement>,
  ) => {
    layoutDrag.current = { target, pointerId: event.pointerId };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const updateLayoutResize = (
    target: DirectorStageResizeTarget,
    event: React.PointerEvent<HTMLDivElement>,
  ) => {
    const drag = layoutDrag.current;
    if (!drag || drag.target !== target || drag.pointerId !== event.pointerId)
      return;
    const bounds = consoleRef.current?.getBoundingClientRect();
    if (!bounds) return;
    const value =
      target === "left"
        ? event.clientX - bounds.left - 14
        : target === "right"
          ? bounds.right - event.clientX - 14
          : bounds.bottom - event.clientY;
    setLayoutSize(target, value);
  };
  const endLayoutResize = (event: React.PointerEvent<HTMLDivElement>) => {
    if (layoutDrag.current?.pointerId !== event.pointerId) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId))
      event.currentTarget.releasePointerCapture(event.pointerId);
    layoutDrag.current = null;
  };
  const nudgeLayoutResize = (
    target: DirectorStageResizeTarget,
    event: React.KeyboardEvent<HTMLDivElement>,
  ) => {
    const direction =
      target === "left"
        ? event.key === "ArrowRight"
          ? 1
          : event.key === "ArrowLeft"
            ? -1
            : 0
        : target === "right"
          ? event.key === "ArrowLeft"
            ? 1
            : event.key === "ArrowRight"
              ? -1
              : 0
          : event.key === "ArrowUp"
            ? 1
            : event.key === "ArrowDown"
              ? -1
              : 0;
    if (!direction) return;
    event.preventDefault();
    event.stopPropagation();
    const current =
      target === "left"
        ? stageLayout.leftWidth
        : target === "right"
          ? stageLayout.rightWidth
          : stageLayout.timelineHeight;
    setLayoutSize(target, current + direction * (event.shiftKey ? 32 : 8));
  };
  draft.renderStage(stage);
  const previewStage = useMemo(
    () => storyboardPreview ? { ...stage, shots: storyboardPreview } : stage,
    [stage, storyboardPreview],
  );

  const previewSource = viewState.previewSource;
  draft.renderPreviewSource(previewSource);
  const choosePreviewSource = (source: StagePreviewSource) => {
    draft.choosePreviewSource(source, draftEffects);
  };
  const resolvedPreviewSource = useMemo(
    () => resolveStagePreviewSource(stage, previewSource),
    [stage, previewSource],
  );
  /** The camera-preview frame has the shape of what it shows. Its picture is posed
   * with the same value, so the frame and the picture never disagree. */
  const previewAspectRatio = previewAspectOf(stage, resolvedPreviewSource);
  /** The preview as it is now, for the code that runs between renders: the viewport
   * loop, the transport and the flows that await. */
  const editingSampleNow = (): StageSample =>
    sampleStageEditingViewport(readLive().previewStage, draft.previewSource, readLive().time);
  const sampled = useMemo(
    () => sampleStageEditingViewport(previewStage, previewSource, time),
    [previewStage, previewSource, time],
  );

  const timeline = useMemo(() => projectStageTimeline(stage), [stage]);
  const timelineGroups = useMemo(() => groupStageTimelineTracks(timeline), [timeline]);
  /** What the draft's Storyboard stores and whether another block can follow. The
   * server decides the block itself; this only drives presentation and the `+`. */
  const storyboard = useMemo(() => readStageStoryboard(stage), [stage]);
  const storyboardAddReason = storyboard.cannotAppendReason
    ? t(stageStoryboardIssueMessageKey(storyboard.cannotAppendReason))
    : storyboardBusy
      ? t("editors.stage.ui.storyboardEditing")
      : storyboardAppending
      ? t("editors.stage.ui.storyboardAdding")
      : commit.saving
        ? t("canvas.workspace.error.editorSaving")
        : undefined;
  /** The one preview-source selector. The inspector shows it in two places and the
   * camera-preview frame shows it in its control bar; all are this element, so there is
   * one option list and one choice to make. It shows the resolved source, so a disabled
   * option is never the selected one. */
  const previewSourceSelect = (
    <StagePreviewSourceSelect
      value={resolvedPreviewSource}
      cameras={stage.cameras}
      storyboardReason={
        storyboard.blocks.length ? null : t("editors.stage.ui.storyboardEmpty")
      }
      onSelect={choosePreviewSource}
    />
  );
  // The chooser belongs to the `+`; it cannot stay open without the track that holds it.
  const storyboardTrackShown =
    previewMode === "dynamic" && (expandedTimelineGroups.shots ?? true);
  useEffect(() => {
    if (!storyboardTrackShown) setStoryboardChooserOpen(false);
  }, [storyboardTrackShown]);
  const selectedStoryboardBlockId = viewState.selectedStoryboardBlockId;

  /** Selecting a block also selects its camera, ephemerally. It moves no playhead and
   * writes neither the persisted active camera nor the preview source. */
  const selectStoryboardBlock = (blockId: string, cameraId: string) => {
    setStoryboardSelection(blockId);
    setSelectedCamera(cameraId);
  };
  /** The block the playhead is on, derived on every render. It is never stored: a
   * playhead change moves the outline and selects nothing. */
  const activeStoryboardBlockId =
    stageStoryboardBlockAt(previewStage, time)?.id ?? null;
  /** A block's thumbnail from the live viewport, or a request to come back later. */
  const photographStoryboardBlock = (
    cameraId: string,
    start: number,
  ): StageStoryboardThumbnailShot =>
    storyboardPreviewRef.current ? { kind: "wait" } :
      storyboardThumbnail.current?.(cameraId, start) ?? { kind: "wait" };
  const timelineDuration = Math.max(timeline.duration, Number.EPSILON);
  const timelineRuler = useMemo(
    () => stageTimelineRuler(timelineDuration),
    [timelineDuration],
  );
  const timelineTime = movementDraft && movementPreview.step === 2 ? movementPreview.time : time;
  const timelineProgress = timelineTime / timelineDuration;
  const timelineTrackSurfaceHeight = useMemo(
    () =>
      timelineGroups.reduce(
        (height, group) =>
          height +
          STAGE_TIMELINE_GROUP_ROW_HEIGHT +
          ((expandedTimelineGroups[group.id] ?? true)
            ? (group.kind === "camera" ? STAGE_TIMELINE_TRACK_ROW_HEIGHT : 0) + group.tracks.reduce(
                (height, track) =>
                  height +
                  (track.kind === "shots"
                    ? STAGE_TIMELINE_STORYBOARD_ROW_HEIGHT
                    : STAGE_TIMELINE_TRACK_ROW_HEIGHT),
                0,
              )
            : 0),
        STAGE_TIMELINE_RULER_HEIGHT + STAGE_TIMELINE_SURFACE_PADDING,
      ),
    [expandedTimelineGroups, timelineGroups],
  );
  const stageEnvironment = useMemo(
    () => projectStageEnvironment(stage),
    [stage.background, stage.environment, stage.lights],
  );

  const object = sampled.objects.find((item) => item.id === selected);
  const selectedCamera = selectedCameraId
    ? stage.cameras.find((camera) => camera.id === selectedCameraId)
    : undefined;
  const cameraValue = selectedCamera
    ? sampleStageCamera(stage, selectedCamera.id, time, t)
    : undefined;
  const outputSize = stageOutputSize(stage.aspectRatio);
  const exportSize = stageOutputSize(stage.aspectRatio, exportClarity);
  const setPlayhead = (value: number) => {
    if (movementDraft) { setMovementSeek({ time: snapStageTimelineTime(draft.stage, value) }); return; }
    setPlaying(false);
    setTime(snapStageTimelineTime(draft.stage, value));
  };
  const setPlayheadFromTimelineX = (clientX: number, scale: HTMLElement): void => {
    setPlayhead(stageTimelineTimeAtX(clientX, scale.getBoundingClientRect(), timeline.duration));
  };
  const timelineChannelLabel = (channel: StageTimelineChannel): string => {
    const keys: Record<StageTimelineChannel, MessageKey> = {
      position: "editors.stage.ui.trackPosition",
      rotation: "editors.stage.ui.trackRotation",
      scale: "editors.stage.ui.trackScale",
      motion: "editors.stage.ui.trackMotion",
      target: "editors.stage.ui.trackTarget",
      roll: "editors.stage.ui.trackRoll",
      focalLength: "editors.stage.ui.trackFocalLength",
    };
    return t(keys[channel]);
  };
  const timelineTrackLabel = (track: StageTimelineTrack): string =>
    track.label.kind === "shots"
      ? t("editors.stage.ui.trackShots")
      : `${track.label.name} · ${timelineChannelLabel(track.label.channel)}`;
  const timelineTrackGroupLabel = (group: (typeof timelineGroups)[number]): string =>
    group.label.kind === "shots"
      ? t("editors.stage.ui.trackShots")
      : group.label.name;
  const timelineTrackChildLabel = (track: StageTimelineTrack): string =>
    track.label.kind === "shots"
      ? t("editors.stage.ui.trackShots")
      : timelineChannelLabel(track.label.channel);
  const isTimelineGroupExpanded = (groupId: string): boolean =>
    expandedTimelineGroups[groupId] ?? true;
  const toggleTimelineGroup = (groupId: string): void => {
    setExpandedTimelineGroups((current) => ({
      ...current,
      [groupId]: !(current[groupId] ?? true),
    }));
  };
  const addTimelineKeyframe = (track: StageTimelineTrack): void => {
    const target = stageTimelineKeyframeTarget(track);
    if (!target) return;
    edit((current) => addStageTimelineKeyframeAt(current, target, readLive().time));
  };
  const removeTimelineKeyframe = (
    track: StageTimelineTrack,
    pointId: string,
  ): void => {
    const target = stageTimelineKeyframeTarget(track);
    if (!target) return;
    edit((current) => removeStageTimelineKeyframe(current, { ...target, pointId }));
    setSelectedTimelinePoint(null);
  };
  const selectedIntervalTrack = selectedTimelineInterval
    ? timeline.tracks.find((track) => track.id === selectedTimelineInterval.trackId)
    : undefined;
  const selectedInterval = selectedIntervalTrack && selectedTimelineInterval
    ? stageTimelineIntervals(selectedIntervalTrack).find(
        (interval) => interval.id === selectedTimelineInterval.id &&
          interval.start.id === selectedTimelineInterval.startPointId &&
          interval.end.id === selectedTimelineInterval.endPointId,
      )
    : undefined;
  const selectedIntervalTarget: StageTimelineIntervalTarget | undefined = (() => {
    if (!selectedIntervalTrack || !selectedInterval) return undefined;
    if (selectedIntervalTrack.kind === "object-channel" &&
        stage.objects.find((item) => item.id === selectedIntervalTrack.sourceId)?.locked) return undefined;
    const target = stageTimelineKeyframeTarget(selectedIntervalTrack);
    return target ? {
      ...target,
      startPointId: selectedInterval.start.id,
      endPointId: selectedInterval.end.id,
    } : undefined;
  })();
  const selectedTransition = selectedIntervalTarget
    ? stageTimelineIntervalTransition(stage, selectedIntervalTarget)
    : undefined;
  const draftEffects: StageDraftEffects = {
    durationChanged: () => setDurationNotice(""),
    previewSourceChanged: setPreviewSourceView,
    present: (change) => {
      if (change.kind === "preview")
        setHistoryState((current) => ({ ...current, present: change.present, future: [] }));
      else
        setHistoryState(change.history);
      if (change.kind !== "preview")
        setTime((current) => Math.min(current, change.history.present.duration));
      setPlaying(false);
      setRendered(null);
      setInserted(false);
      setError("");
      setAssetNotice("");
      if (change.kind === "install") {
        // Keep the original post-history selection cleanup confined to installs.
        const selectedBlock = readLive().selectedStoryboardBlockId;
        if (selectedBlock !== null &&
            !change.history.present.shots.some((shot) => shot.id === selectedBlock))
          setStoryboardSelection(null);
        const selectedCamera = readLive().selectedCameraId;
        if (selectedCamera && !change.history.present.cameras.some((camera) => camera.id === selectedCamera))
          setSelectedCamera(change.history.present.cameras[0]?.id ?? null);
      }
    },
  };
  const movementEffects: StageDraftMovementEffects = {
    ...draftEffects,
    conflict: () => setMovementConflict(true),
    conflictError: () => new Error(t("cameraMove.appliedDraftRetained")),
    closeMovement: () => setMovementDraft(null),
    movementNotice: (notice) => setAssetNotice(t(notice === "saved" ? "cameraMove.saved" : "cameraMove.converted")),
  };
  const edit = (operation: (value: LocalStageDocument) => LocalStageDocument) => {
    try {
      draft.edit(operation, conversionHistoryBusy, draftEffects);
    } catch (reason) {
      setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
    }
  };
  const beginValueDrag = () => draft.beginValueDrag(storyboardAppendingRef.current);
  const previewValueEdit = (operation: (value: LocalStageDocument) => LocalStageDocument) => {
    try {
      draft.previewValueEdit(operation, storyboardAppendingRef.current, conversionHistoryBusy, draftEffects);
    } catch (reason) {
      setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
    }
  };
  const commitValueEdit = (operation: (value: LocalStageDocument) => LocalStageDocument) => {
    try {
      draft.commitValueEdit(operation, conversionHistoryBusy, draftEffects);
    } catch (reason) {
      setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
    }
  };
  const cancelValueDrag = () => draft.cancelValueDrag(draftEffects);
  const setSelectedTransition = (value: StageTransition) => {
    if (!selectedIntervalTarget) return;
    edit((current) => setStageTimelineIntervalTransition(current, selectedIntervalTarget, value));
  };
  const applyEnvironmentPreset = (presetId: (typeof STAGE_ENVIRONMENT_PRESETS)[number]["preset"]) => {
    const preset = STAGE_ENVIRONMENT_PRESETS.find((candidate) => candidate.preset === presetId);
    if (!preset) return;
    edit((current) => ({
      ...current,
      background: preset.background,
      environment: {
        ...current.environment,
        preset: preset.preset,
        groundColor: preset.groundColor,
        groundVisible: preset.groundVisible,
        exposure: preset.exposure,
        backgroundAsset: current.environment.backgroundAsset,
      },
      lights: current.lights.map((light) => ({ ...light, ...preset.lights[light.id] })),
    }));
  };
  const [conversionHistoryBusy,setConversionHistoryBusy]=useState(false);
  const navigate = (direction: "undo" | "redo") => {
    if(conversionHistoryBusy || movementConflict)return;
    if (renderProgress !== null || storyboardAppendingRef.current ||
        storyboardBusyNow()) return;
    if (
      runtime.current?.translate.dragging ||
      runtime.current?.rotate.dragging ||
      runtime.current?.scale.dragging
    )
      return;
    const plan = draft.planNavigation(direction);
    const { next, conversion } = plan;
    if(conversion){
      setConversionHistoryBusy(true);
      void onApplyCameraMove({stage:draft.history.present,cameraId:conversion.cameraId,clip:conversion.clip,applyStartingComposition:false,history:{direction,commandId:conversion.commandId}}).then(applied=>{
        draft.acceptMovement({ kind: "navigation", applied, stills, plan }, movementEffects);
      }).catch(error=>setError(stageErrorMessage(error, () => String(error)))).finally(()=>setConversionHistoryBusy(false));
      return;
    }
    draft.installHistory(next, direction, draftEffects);
  };
  const editObject = (patch: Partial<StageObject>) => {
    if (selected)
      edit((current) =>
        editStageObjectAt(current, selected, readLive().time, patch),
      );
  };
  const previewObject = (patch: Partial<StageObject>) => {
    if (selected)
      previewValueEdit((current) =>
        editStageObjectAt(current, selected, readLive().time, patch),
      );
  };
  const editCamera = (patch: Partial<StageCamera>) => {
    if (!selectedCameraId) return;
    edit((current) =>
      editStageCameraAt(
        current,
        selectedCameraId,
        readLive().time,
        patch,
      ),
    );
  };
  const previewCamera = (patch: Partial<StageCamera>) => {
    if (!selectedCameraId) return;
    previewValueEdit((current) =>
      editStageCameraAt(
        current,
        selectedCameraId,
        readLive().time,
        patch,
      ),
    );
  };
  const commitCamera = (patch: Partial<StageCamera>) => {
    if (!selectedCameraId) return;
    commitValueEdit((current) =>
      editStageCameraAt(
        current,
        selectedCameraId,
        readLive().time,
        patch,
      ),
    );
  };
  const clipEdit = (
    current: LocalStageDocument,
    objectId: string,
    clipId: string,
    patch: Partial<StageMotionClip>,
  ) => {
    const next = editStageObjectClipAt(current, objectId, clipId, {
      start: patch.start,
      duration: patch.duration,
    });
    const motion = patch.motion;
    if (motion === undefined) return next;
    const clips = next.objects.find((item) => item.id === objectId)?.motionClips;
    if (!clips) return next;
    return editStageObjectAt(next, objectId, readLive().time, {
      motionClips: clips.map((clip) =>
        clip.id === clipId ? { ...clip, motion } : clip,
      ),
    });
  };
  const updateClip = (id: string, patch: Partial<StageMotionClip>) => {
    if (object)
      edit((current) => clipEdit(current, object.id, id, patch));
  };
  const previewClip = (id: string, patch: Partial<StageMotionClip>) => {
    if (object)
      previewValueEdit((current) => clipEdit(current, object.id, id, patch));
  };
  const commitClip = (id: string, patch: Partial<StageMotionClip>) => {
    if (object)
      commitValueEdit((current) => clipEdit(current, object.id, id, patch));
  };
  const clipLimits = (clip: StageMotionClip, index: number) => {
    const following = object?.motionClips[index + 1];
    return {
      start: Math.max(0, (following?.start ?? stage.duration) - clip.duration),
      duration: following
        ? following.start - clip.start
        : Math.max(1 / stage.fps, stage.duration - clip.start),
    };
  };
  const directorView = (viewport: StageRuntime): StageCamera => ({
    position: { x: viewport.camera.position.x, y: viewport.camera.position.y, z: viewport.camera.position.z },
    target: { x: viewport.controls.target.x, y: viewport.controls.target.y, z: viewport.controls.target.z },
    fov: viewport.camera.fov,
  });
  const addCamera = (pose: StageCamera) => {
    const id = crypto.randomUUID();
    edit((current) =>
      stageWithCamera(current, {
        id,
        name: t("editors.stage.ui.cameraName", {
          number: current.cameras.length + 1,
        }),
        pose,
        aspectRatio: current.aspectRatio,
        keyframes: [],
      }),
    );
    setSelectedCamera(id);
    choosePreviewSource({ kind: "camera", cameraId: id });
  };
  const removeCamera = () => {
    const current = draft.stage;
    if (current.cameras.length <= 1 || storyboardPreviewRef.current ||
        storyboardDraggingRef.current) return;
    const cameraId = selectedCameraId ?? current.activeCameraId;
    void commitStoryboardEdit({ type: "deleteCamera", cameraId }, undefined, current.shots);
  };

  const selectedPose = () => {
    const selectedObjectId = readLive().selectedId;
    const group = runtime.current?.root.children.find(
      (child) => child.userData.objectId === selectedObjectId,
    );
    if (!group) return undefined;
    return {
      position: vector(group.position),
      rotation: vector(group.rotation),
      scale: vector(group.scale),
    };
  };
  const poseSelected = (pose: StageTransform) => {
    const current = runtime.current;
    const selectedObjectId = readLive().selectedId;
    const item = draft.stage.objects.find(
      (entry) => entry.id === selectedObjectId,
    );
    const group = current?.root.children.find(
      (child) => child.userData.objectId === selectedObjectId,
    );
    if (!current || !item || item.locked || !group) return;
    group.position.set(pose.position.x, pose.position.y, pose.position.z);
    group.rotation.set(pose.rotation.x, pose.rotation.y, pose.rotation.z);
    group.scale.set(pose.scale.x, pose.scale.y, pose.scale.z);
    readLive().commands.edit((doc) =>
      item.keyframes.length
        ? editStageObjectAt(doc, item.id, readLive().time, pose)
        : editStageObjectPlacement(doc, item.id, pose),
    );
  };
  const dropSelectedToGround = () => {
    const current = runtime.current;
    const selectedObjectId = readLive().selectedId;
    const group = current?.root.children.find(
      (child) => child.userData.objectId === selectedObjectId,
    );
    if (!group) return;
    groundObject(group, STAGE_GROUND_LEVEL);
    const pose = selectedPose();
    if (pose) poseSelected(pose);
  };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target;
      if (
        !(target instanceof HTMLElement) ||
        !target.closest(".cw-stage-console") ||
        readLive().movementPreviewOpen ||
        target.closest(".cw-stage-move-editor") ||
        target.matches(
          "input:not([type=range]),textarea,select,[contenteditable=true]",
        )
      )
        return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") {
        event.preventDefault();
        event.stopPropagation();
        readLive().navigate(event.shiftKey ? "redo" : "undo");
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      // A focused range slider owns its arrow keys; so does the page scroll.
      const arrows = event.key.startsWith("Arrow");
      if (
        arrows &&
        ((target instanceof HTMLInputElement && target.type === "range") ||
          target.closest('.cw-stage-pip-drag, [role="separator"]'))
      )
        return;
      if (event.key === "1") {
        setGizmo("translate");
        return;
      }
      if (event.key === "2") {
        setGizmo("rotate");
        return;
      }
      if (event.key === "3") {
        setGizmo("scale");
        return;
      }
      if (event.key.toLowerCase() === "g") {
        dropSelectedToGround();
        return;
      }
      if (!arrows) return;
      event.preventDefault();
      const pose = selectedPose();
      if (!pose) return;
      const step = event.shiftKey ? 0.5 : 0.1;
      const delta = {
        ArrowLeft: { x: -step, z: 0 },
        ArrowRight: { x: step, z: 0 },
        ArrowUp: { x: 0, z: -step },
        ArrowDown: { x: 0, z: step },
      }[event.key as "ArrowLeft" | "ArrowRight" | "ArrowUp" | "ArrowDown"];
      if (!delta) return;
      poseSelected({
        ...pose,
        position: {
          x: pose.position.x + delta.x,
          y: pose.position.y,
          z: pose.position.z + delta.z,
        },
      });
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // The view HUD is created inside the mount-only runtime effect; keep its
  // labels in the active language when the locale changes mid-session.
  useEffect(() => {
    const hud = viewHudRef.current;
    if (!hud) return;
    hud.mode.textContent = t("editors.stage.ui.directorView");
    hud.reset.textContent = t("editors.stage.ui.resetView");
  }, [t, ready]);
  // A preset is placed by clicking a subject. Once the stage has none left, an armed
  // preset has nowhere to go and is cancelled rather than left waiting.
  useEffect(() => {
    if (!hasSubjects && viewState.interactionMode.kind === "cameraPreset")
      setPendingCameraPreset(null);
  }, [hasSubjects, viewState.interactionMode]);

  useEffect(
    () => mountStageViewportRuntime({
      surfaces: { mount, pipFrameRef, actionBarRef },
      bindings: {
        active,
        runtime,
        exporting,
        ownedAssetUrls,
        pendingCameraPresetRef,
        liveFovRef,
        storyboardThumbnail,
        viewHudRef,
      },
      readLive,
      draft,
      editingSampleNow,
      effects: {
        t,
        setError,
        setPlaying,
        setReady,
        setSelected,
        selectCameraEndpoint,
      },
    }),
    [],
  );

  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    const objects = new Map(stage.objects.map((item) => [item.id, item]));
    for (const child of [...current.root.children]) {
      const item = objects.get(child.userData.objectId as string);
      const sourceChanged =
        item?.kind === "gltf" &&
        child.userData.assetSource !== item.source;
      if (!item || child.userData.objectKind !== item.kind || sourceChanged) {
        current.root.remove(child);
        // Loaded imported clones share GPU resources with the cached scene;
        // placeholders own theirs and must be disposed.
        if (child.userData.objectKind !== "gltf" || child.userData.placeholder)
          disposeObject(child);
        current.imported.get(child.userData.objectId as string)?.materials?.forEach((m) => m.dispose());
        current.imported.delete(child.userData.objectId as string);
      }
    }
    for (const item of stage.objects) {
      const existing = current.root.children.find(
        (child) => child.userData.objectId === item.id,
      );
      if (!existing) current.root.add(buildObject(item));
      else if (item.kind !== "gltf")
        existing.traverse((child) => {
          if (child instanceof THREE.Mesh && !child.userData.stageFixedColor) {
            const materials = Array.isArray(child.material)
              ? child.material
              : [child.material];
            materials.forEach((material) => {
              if (material instanceof THREE.MeshStandardMaterial)
                material.color.set(item.color);
            });
          }
        });
    }
  }, [stage.objects, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current || !ready) return;
    const cameraIds = new Set(stage.cameras.map((rig) => rig.id));
    for (const [cameraId, helper] of current.cameraRigs) {
      if (cameraIds.has(cameraId)) continue;
      helper.root.removeFromParent();
      disposeObject(helper.root);
      current.cameraRigs.delete(cameraId);
    }
    for (const rig of stage.cameras) {
      let helper = current.cameraRigs.get(rig.id);
      if (!helper) {
        helper = buildCameraRigHelper(rig.id);
        current.cameraRigs.set(rig.id, helper);
        current.cameraHelpers.add(helper.root);
      }
      const pose = sampleStageCamera(stage, rig.id, time, t);
      const cameraEndpoint = sampleStageCameraEndpoint(
        stage,
        rig.id,
        "camera",
        time,
        t,
      );
      const viewpointEndpoint = sampleStageCameraEndpoint(
        stage,
        rig.id,
        "viewpoint",
        time,
        t,
      );
      const cameraPosition = new THREE.Vector3(
        cameraEndpoint.position.x,
        cameraEndpoint.position.y,
        cameraEndpoint.position.z,
      );
      const viewpointPosition = new THREE.Vector3(
        viewpointEndpoint.position.x,
        viewpointEndpoint.position.y,
        viewpointEndpoint.position.z,
      );
      helper.camera.position.copy(cameraPosition);
      helper.camera.up.set(0,1,0);
      helper.camera.lookAt(viewpointPosition);
      // Group.lookAt points local +Z forward; its local roll sign is reversed.
      helper.camera.rotateZ(-(pose.roll??0));
      helper.cameraHitTarget.position.copy(cameraPosition);
      helper.viewpoint.position.copy(viewpointPosition);
      helper.viewpointHitTarget.position.copy(viewpointPosition);
      updateLineSegments(helper.sightLine, [cameraPosition, viewpointPosition]);

      const direction = viewpointPosition
        .clone()
        .sub(cameraPosition)
        .normalize();
      const right=new THREE.Vector3(-1,0,0).applyQuaternion(helper.camera.quaternion);
      const up=new THREE.Vector3(0,1,0).applyQuaternion(helper.camera.quaternion);
      // The frustum is part of the camera marker, so keep its wireframe at
      // the same 1/4 display scale as the camera body.
      const distance =
        Math.max(1.2, cameraPosition.distanceTo(viewpointPosition) * 0.35) *
        CAMERA_HELPER_DISPLAY_SCALE;
      const [ratioWidth, ratioHeight] = (rig.aspectRatio ?? stage.aspectRatio)
        .split(":")
        .map(Number);
      const aspect = (ratioWidth ?? 16) / (ratioHeight ?? 9);
      const halfHeight = distance * Math.tan(THREE.MathUtils.degToRad(pose.fov) / 2);
      const halfWidth = halfHeight * aspect;
      const center = cameraPosition.clone().addScaledVector(direction, distance);
      const corners = [
        center.clone().addScaledVector(right, halfWidth).addScaledVector(up, halfHeight),
        center.clone().addScaledVector(right, -halfWidth).addScaledVector(up, halfHeight),
        center.clone().addScaledVector(right, -halfWidth).addScaledVector(up, -halfHeight),
        center.clone().addScaledVector(right, halfWidth).addScaledVector(up, -halfHeight),
      ];
      updateLineSegments(helper.frustum, [
        cameraPosition,
        corners[0]!,
        cameraPosition,
        corners[1]!,
        cameraPosition,
        corners[2]!,
        cameraPosition,
        corners[3]!,
        corners[0]!,
        corners[1]!,
        corners[1]!,
        corners[2]!,
        corners[2]!,
        corners[3]!,
        corners[3]!,
        corners[0]!,
      ]);
    }
  }, [stage, time, ready, t]);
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
        const existing = current.root.children.find(
          (child) => child.userData.objectId === item.id,
        );
        if (
          existing?.userData.assetSource === item.source &&
          current.imported.has(item.id)
        )
          continue;
        try {
          const cacheKey = item.asset?.assetId ?? item.source;
          let pending = current.assetCache.get(cacheKey);
          if (!pending) {
            pending = loadStageAsset(item.source);
            current.assetCache.set(cacheKey, pending);
            // A failed load must not poison the cache; evict it so a later
            // effect run can retry.
            pending.catch(() => {
              if (current.assetCache.get(cacheKey) === pending)
                current.assetCache.delete(cacheKey);
            });
          }
          const loaded = await pending;
          if (cancelled || !active.current) return;
          const previous = current.root.children.find(
            (child) => child.userData.objectId === item.id,
          );
          if (previous) {
            current.root.remove(previous);
            // A mid-drag model swap kills the drag rather than continuing it
            // on a detached group.
            if (
              previous === current.translate.object ||
              previous === current.rotate.object
            ) {
              current.translate.detach();
              current.rotate.detach();
            }
            if (previous.userData.placeholder) disposeObject(previous);
          }
          const group = cloneImportedAsset(item, loaded);
          current.root.add(group);
          current.imported.set(
            item.id,
            { ...createImportedRuntime(group, loaded.animations), materials: isolateStageMaterials(group) },
          );
          sceneGained();
          const needsThumbnail = !item.locked && !item.thumbnailAsset && !item.thumbnailCapture && !item.thumbnailSource;
          const thumbnailCapture = needsThumbnail
            ? renderStageObjectThumbnailNow(item, loaded)
            : null;
          if (thumbnailCapture) {
            edit((currentStage) => {
              const currentObject = currentStage.objects.find(
                (object) => object.id === item.id,
              );
              if (
                !currentObject ||
                currentObject.locked ||
                currentObject.source !== item.source ||
                currentObject.thumbnailAsset ||
                currentObject.thumbnailCapture ||
                currentObject.thumbnailSource
              )
                return currentStage;
              return {
                ...currentStage,
                objects: currentStage.objects.map((object) =>
                  object.id === item.id
                    ? { ...object, thumbnailCapture }
                    : object,
                ),
              };
            });
          }
          if (item.role === "character" && !loaded.animations.length)
            setAssetNotice(t("editors.stage.ui.assetNotice"));
          if (needsThumbnail && !thumbnailCapture)
            setAssetNotice(
              t("editors.stage.ui.thumbnailFailed", { name: item.name }),
            );
          displayObjects(current, editingSampleNow());
        } catch {
          if (cancelled || !active.current) return;
          // The placeholder stays. A picture made before the load landed is made
          // again for the scene as it stands now, and one that could not be made is
          // asked for again instead of waiting for a document change that may not come.
          setError(
            t("editors.stage.ui.assetLoadFailed", { name: item.name }),
          );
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
  }, [stage, stageEnvironment, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    let cancelled = false;
    const isCurrent = () =>
      !cancelled && runtime.current === current && readLive().environment === stageEnvironment;
    // A background image is a texture the scene loads after the colour is in.
    const loadsTexture = Boolean(stageEnvironment.backgroundAsset);
    void applyStageBackground(current.scene, stageEnvironment, resolveAssetUrl, isCurrent).then((available) => {
      if (!isCurrent()) return;
      // Until the texture arrives the scene shows the plain colour, so a picture
      // made meanwhile is made again, whether the texture arrived or could not.
      if (loadsTexture) sceneGained();
      if (stageEnvironment.backgroundAsset && !available)
        setAssetNotice(t("editors.stage.ui.backgroundAssetUnavailable"));
    });
    return () => { cancelled = true; };
  }, [stageEnvironment, ready, resolveAssetUrl, t, assetRetry]);
  // Rebuild the motion paths and height guides whenever the trajectories
  // or the objects change; visibility itself is a per-frame view flag.
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    disposeObject(current.helpers);
    current.helpers.clear();
    const box = new THREE.Box3();
    for (const object of stage.objects) {
      if (!object.visible) continue;
      const child = current.root.children.find(
        (candidate) => candidate.userData.objectId === object.id,
      );
      const moving = object.keyframes.some(
        (frame, index) =>
          index > 0 &&
          (frame.value.position.x !== object.keyframes[0]!.value.position.x ||
            frame.value.position.y !== object.keyframes[0]!.value.position.y ||
            frame.value.position.z !== object.keyframes[0]!.value.position.z),
      );
      if (moving) {
        const points: THREE.Vector3[] = [];
        for (let step = 0; step <= 40; step++) {
          const at = (stage.duration * step) / 40;
          const pose = sampleStage(stage, at).objects.find(
            (item) => item.id === object.id,
          );
          if (pose) points.push(new THREE.Vector3(pose.position.x, 0.02, pose.position.z));
        }
        current.helpers.add(
          new THREE.Line(
            new THREE.BufferGeometry().setFromPoints(points),
            new THREE.LineBasicMaterial({ color: 0x8e76d1 }),
          ),
        );
      }
      if (child) {
        box.setFromObject(child);
        if (!box.isEmpty() && box.max.y > 0.05) {
          const base = object.position;
          current.helpers.add(
            new THREE.Line(
              new THREE.BufferGeometry().setFromPoints([
                new THREE.Vector3(base.x, 0, base.z),
                new THREE.Vector3(base.x, box.max.y, base.z),
              ]),
              new THREE.LineBasicMaterial({ color: 0x535b76 }),
            ),
          );
        }
      }
    }
  }, [stage, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    tintStageSelection(current.root, selected);
  }, [selected, stage.objects, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    for (const [cameraId, helper] of current.cameraRigs) {
      const cameraSelected =
        selectedCameraId === cameraId && cameraEndpoint === "camera";
      const viewpointSelected =
        selectedCameraId === cameraId && cameraEndpoint === "viewpoint";
      helper.camera.traverse((child) => {
        if (
          child instanceof THREE.Mesh &&
          child.material instanceof THREE.MeshBasicMaterial
        )
          child.material.color.set(cameraSelected ? 0xffffff : 0x8ea6ff);
      });
      helper.viewpoint.traverse((child) => {
        if (
          child instanceof THREE.Mesh &&
          child.material instanceof THREE.MeshBasicMaterial
        )
          child.material.color.set(viewpointSelected ? 0xffffff : 0xffc861);
      });
      if (helper.sightLine.material instanceof THREE.LineBasicMaterial)
        helper.sightLine.material.color.set(
          viewpointSelected ? 0xffffff : 0xffc861,
        );
      if (helper.frustum.material instanceof THREE.LineBasicMaterial)
        helper.frustum.material.color.set(
          cameraSelected ? 0xffffff : 0x8ea6ff,
        );
    }
  }, [selectedCameraId, cameraEndpoint, stage.cameras, ready]);
  useEffect(() => {
    if (!runtime.current) return;
    runtime.current.controls.enabled =
      renderProgress === null && !viewfinder;
  }, [renderProgress, ready, viewfinder]);
  useEffect(() => {
    const current = runtime.current;
    if (!current || !ready) return;
    const item = stage.objects.find((entry) => entry.id === selected);
    const group = current.root.children.find(
      (child) => child.userData.objectId === selected,
    );
    // The gizmo edits the selected camera's body or viewpoint, whichever end is
    // selected; a subject is edited as a whole.
    const endpointGroup = selectedCameraId
      ? current.cameraRigs.get(selectedCameraId)?.[cameraEndpoint]
      : undefined;
    const attach = (
      gizmo: TransformControls,
      visible: boolean,
      target: THREE.Object3D | undefined,
    ) => {
      // A camera is moved, never rotated or scaled: its direction is the viewpoint's.
      const allowed = selectedCameraId
        ? gizmo === current.translate
        : !!item && item.visible && !item.locked;
      if (allowed && target && !viewfinder && renderProgress === null && visible) {
        const helper = gizmo.getHelper();
        if (!helper.parent) current.scene.add(helper);
        gizmo.attach(target);
      } else gizmo.detach();
    };
    attach(current.translate, activeGizmo === "translate", endpointGroup ?? group);
    attach(current.rotate, activeGizmo === "rotate", group);
    attach(current.scale, activeGizmo === "scale", group);
  }, [
    selected,
    selectedCameraId,
    cameraEndpoint,
    stage.objects,
    ready,
    renderProgress,
    viewfinder,
    activeGizmo,
  ]);
  useEffect(() => {
    if (!runtime.current) return;
    // The preview renderer stays in the visible fullscreen viewport. Output
    // dimensions belong to still capture/export, not to stage edits;
    // changing the document or playhead must not stretch the pointer surface. The
    // sample changes with the document, the playhead and the preview source alike, so
    // choosing another source poses the objects as that source shows them, in the same
    // render. Only the objects follow the sample: the director's own view is not the
    // sample's camera and stays where the director left it.
    displayObjects(runtime.current, sampled);
  }, [sampled, ready]);
  useEffect(() => {
    if (!playing || previewMode !== "dynamic") return;
    const initial = readLive().time,
      start = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const next = Math.min(
        draft.stage.duration,
        initial + (now - start) / 1000,
      );
      setTime(next);
      if (next >= draft.stage.duration) {
        setPlaying(false);
        return;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, previewMode]);

  const isCharacter = (item: StageObject) =>
    item.kind === "person" || (item.kind === "gltf" && item.role === "character");
  const isProp = (item: StageObject) => !isCharacter(item);
  const builtinKinds =
    leftTab === "characters"
      ? BUILTIN_CHARACTER_KINDS
      : BUILTIN_OBJECT_KINDS;
  const builtinPlacementTemplates = useMemo(() => {
    const templates = new Map<StageObject["kind"], StageObject>();
    for (const kind of builtinKinds) {
      const template = createStageObjectTemplate(
        kind,
        t(titles[kind]),
        `placement:${kind}`,
      );
      const thumbnailCapture = renderStageObjectThumbnailNow(template);
      templates.set(
        kind,
        thumbnailCapture ? { ...template, thumbnailCapture } : template,
      );
    }
    return templates;
  }, [builtinKinds, t]);
  const existingBuiltinCards = new Map<StageObject["kind"], StageObject>();
  for (const item of stage.objects) {
    if (!existingBuiltinCards.has(item.kind) && item.kind !== "gltf")
      existingBuiltinCards.set(item.kind, item);
  }
  const placementCards = [
    ...builtinKinds.map(
      (kind) => existingBuiltinCards.get(kind) ?? builtinPlacementTemplates.get(kind)!,
    ),
    ...stage.objects.filter(
      (item) =>
        item.kind === "gltf" &&
        (leftTab === "characters" ? isCharacter(item) : isProp(item)),
    ),
  ];
  const visibleBackgroundAssets = useMemo(() => {
    const query = assetQuery.trim().toLocaleLowerCase();
    return backgroundAssets.filter((asset) => {
      const width = asset.metadata.width;
      const height = asset.metadata.height;
      const panoramic =
        typeof width === "number" &&
        typeof height === "number" &&
        height > 0 &&
        width / height >= 1.8;
      return (
        (!query || asset.name.toLocaleLowerCase().includes(query)) &&
        (backgroundFilter === "all" ||
          (backgroundFilter === "panoramic" ? panoramic : !panoramic))
      );
    });
  }, [assetQuery, backgroundAssets, backgroundFilter]);
  /** Centers the orbit view on a subject. View-only: no camera pose is
   * committed, so focusing never dirties the document. */
  const focusObject = (id: string) => {
    setSelected(id);
    const current = runtime.current;
    const pose = sampleStage(draft.stage, readLive().time).objects.find(
      (item) => item.id === id,
    );
    if (!current || !pose) return;
    const target = new THREE.Vector3(
      pose.position.x,
      pose.position.y + 0.9,
      pose.position.z,
    );
    const offset = current.camera.position
      .clone()
      .sub(current.controls.target)
      .normalize()
      .multiplyScalar(5.5);
    current.controls.target.copy(target);
    current.camera.position.copy(target).add(offset);
    current.controls.update();
  };
  const addObject = (
    kind: StageObject["kind"],
    at?: { x: number; z: number },
    template?: StageObject,
  ) => {
    const id = crypto.randomUUID();
    const source = template?.kind === kind ? template : undefined;
    const templateName =
      source?.name.replace(/\s+\d+$/, "") ?? t(titles[kind]);
    const thumbnailObject: StageObject = {
      ...createStageObjectTemplate(kind, templateName, id),
      ...(source
        ? {
            color: source.color,
            rotation: { ...source.rotation },
            scale: { ...source.scale },
            opacity: source.opacity,
            ...(source.asset ? { asset: { ...source.asset } } : {}),
            ...(source.source ? { source: source.source } : {}),
            ...(source.thumbnailAsset
              ? { thumbnailAsset: { ...source.thumbnailAsset } }
              : {}),
            ...(source.thumbnailCapture
              ? { thumbnailCapture: source.thumbnailCapture }
              : {}),
            ...(source.thumbnailSource
              ? { thumbnailSource: source.thumbnailSource }
              : {}),
            ...(source.role ? { role: source.role } : {}),
            ...(source.format ? { format: source.format } : {}),
            ...(source.animationNames
              ? { animationNames: [...source.animationNames] }
              : {}),
            ...(source.hasAnimation !== undefined
              ? { hasAnimation: source.hasAnimation }
              : {}),
          }
        : {}),
    };
    const thumbnailCapture =
      thumbnailObject.thumbnailCapture ??
      (thumbnailObject.thumbnailSource
        ? undefined
        : renderStageObjectThumbnailNow(thumbnailObject));
    const sourceGroup =
      source?.kind === "gltf"
        ? runtime.current?.root.children.find(
            (child) => child.userData.objectId === source.id,
          )
        : undefined;
    const placementY = groundedPlacementY(thumbnailObject, 0, sourceGroup);
    let placedName = thumbnailObject.name;
    edit((current) => {
      placedName = `${templateName} ${current.objects.length + 1}`;
      return {
        ...current,
        objects: [
          ...current.objects,
          {
            ...thumbnailObject,
            name: placedName,
            position: at
              ? { x: at.x, y: placementY, z: at.z }
              : { x: current.objects.length * 1.3, y: placementY, z: 0 },
            ...stageObjectDefaults(),
            ...(thumbnailCapture ? { thumbnailCapture } : {}),
          },
        ],
      };
    });
    // A projected template deliberately carries no capture (its preview
    // resolves from the registered asset); only a real thumbnail miss
    // deserves the failure notice.
    if (
      !thumbnailCapture &&
      !thumbnailObject.thumbnailCapture &&
      !thumbnailObject.thumbnailSource &&
      !thumbnailObject.thumbnailAsset
    )
      setAssetNotice(
        t("editors.stage.ui.thumbnailFailed", { name: placedName }),
      );
    setSelected(id);
  }
  // Completing a placement is also the first-run teachable moment.
  const place = (x: number, z: number) => {
    const placement = readLive().pendingPlacement;
    if (!placement) return;
    const source = placement.sourceObjectId
      ? draft.stage.objects.find(
          (item) => item.id === placement.sourceObjectId,
        )
      : undefined;
    setPendingKind(null);
    addObject(placement.objectKind, { x, z }, source);
    if (!helpSeen.current) {
      helpSeen.current = true;
      try {
        localStorage.setItem("opendirector.stageHelp.v1", "seen");
      } catch {
        // Private-mode storages throw; the help just shows again.
      }
      setHelpOpen(true);
    }
  };
  /** The camera a pose committed from the transport lands on: the one the preview
   * shows. Only a stage without any camera falls back to the stored one. */
  const poseCommitCameraId = (doc: LocalStageDocument) =>
    stagePreviewCameraId(
      doc,
      draft.previewSource,
      readLive().time,
    ) ?? doc.activeCameraId;
  const subjectHeight = (objectId: string) => {
    const group = runtime.current?.root.children.find(
      (child) => child.userData.objectId === objectId,
    );
    if (!group) return undefined;
    const bounds = new THREE.Box3().setFromObject(group);
    return bounds.isEmpty() ? undefined : bounds.max.y - bounds.min.y;
  };
  /** Places a new camera with a preset beside the subject the director clicked: the
   * preset's offset is turned to follow the subject's facing. It ends the armed
   * placement; adding the camera itself is the one path every camera is added by. */
  const addCameraForPreset = (
    preset: CameraPresetId,
    objectId: string,
  ) => {
    const subject = sampleStage(draft.stage, readLive().time).objects.find(
      (entry) => entry.id === objectId,
    );
    if (!subject) return;
    addCamera(cameraPresetPose(preset, subject, subjectHeight(objectId)));
    setPendingCameraPreset(null);
  };

  const armCameraPreset = (preset: CameraPresetId) =>
    setPendingCameraPreset(preset);
  const commitLiveFov = () => {
    const fov = liveFov.current;
    liveFov.current = null;
    if (fov === null) return;
    readLive().commands.edit((doc) =>
      // Only the field of view is passed: the camera keeps the rest of its own pose.
      editStageCameraAt(doc, poseCommitCameraId(doc), readLive().time, { fov }),
    );
  };
  const duplicateObject = () => {
    if (!selected) return;
    const source = draft.stage.objects.find(
      (item) => item.id === selected,
    );
    if (!source) return;
    const copy: StageObject = {
      ...source,
      id: crypto.randomUUID(),
      name: t("editors.stage.ui.duplicateSuffix", { name: source.name }),
      position: { ...source.position, x: source.position.x + 1.3 },
      keyframes: [],
    };
    edit((current) => ({ ...current, objects: [...current.objects, copy] }));
    setSelected(copy.id);
  };
  const removeObject = () => {
    if (!selected) return;
    // The backend refuses to remove locked stage objects; refusing here
    // keeps the local draft and the persisted document in step.
    const source = draft.stage.objects.find(
      (item) => item.id === selected,
    );
    if (source?.locked) {
      setError(t("editors.stage.ui.objectLocked"));
      return;
    }
    edit((current) => ({
      ...current,
      objects: current.objects.filter((item) => item.id !== selected),
    }));
    setSelected(null);
  };
  /** Key the objects and the camera the preview shows where they are at the playhead. */
  const captureKeyframe = () =>
    edit((current) =>
      captureStagePreviewFrame(current, draft.previewSource, readLive().time),
    );
  /** Capture an encoder-sized frame from the current stage sampler. */
  const outputAssetError = (value: LocalStageDocument, current: StageRuntime) => {
    const missing = missingStageModel(value, current);
    if (missing) return t("editors.stage.ui.outputModelMissing", { name: missing.name });
    const asset = value.environment.backgroundAsset;
    const background = current.scene.background;
    if (asset && (!(background instanceof THREE.Texture) ||
        background.userData.stageBackgroundAssetId !== asset.assetId))
      return t("editors.stage.ui.outputBackgroundMissing");
    return null;
  };
  const captureOutputStill = () => {
    const current = runtime.current;
    if (!current) throw new Error(t("editors.stage.ui.rendererNotReady"));
    const issue = outputAssetError(draft.stage, current);
    if (issue) {
      setAssetRetry((attempt) => attempt + 1);
      throw new Error(issue);
    }
    const size = stageOutputSize(draft.stage.aspectRatio);
    const dom = current.renderer.domElement;
    // setSize() takes CSS units while the drawing buffer multiplies by the
    // pixel ratio; save CSS units and pin the ratio to 1 so the still is
    // captured at exactly the encoder resolution on high-DPI displays.
    const previous = current.renderer.getSize(new THREE.Vector2());
    const ratio = current.renderer.getPixelRatio();
    const environment = projectStageEnvironment(
      parseLocalStageValue(draft.stage, t),
    );
    const previousGroundVisible = current.scene.getObjectByName(STAGE_GROUND_NAME)?.visible;
    const ground = current.scene.getObjectByName(STAGE_GROUND_NAME);
    const previousGroundReveal =
      ground instanceof THREE.Mesh &&
      ground.material instanceof THREE.MeshStandardMaterial &&
      ground.material.transparent &&
      ground.material.opacity === STAGE_UNDERGROUND_GROUND_OPACITY;
    const previousBackground = current.scene.background;
    // A still is the picture of the preview source, taken through a camera of its own and
    // posed as the preview surfaces pose theirs, at the frame time a preview shows. The
    // output's size fixes the picture's shape. The viewport's camera is the director's
    // view and stays exactly as it is, its aspect included.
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
      if (
        environment.backgroundAsset &&
        previousBackground instanceof THREE.Texture &&
        previousBackground.userData.stageBackgroundAssetId === environment.backgroundAsset.assetId
      )
        current.scene.background = previousBackground;
      // The objects are where the preview frame has them.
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
      const stillBackgroundIsCurrent = () =>
        active.current && runtime.current === current && readLive().environment === restoredEnvironment;
      void applyStageBackground(
        current.scene,
        restoredEnvironment,
        resolveAssetUrl,
        stillBackgroundIsCurrent,
      ).then(() => {
        // The restore put the plain colour back for as long as the texture takes to
        // load again, so a picture made either side of a still is made once more.
        if (
          stillBackgroundIsCurrent() &&
          Boolean(restoredEnvironment.backgroundAsset)
        )
          sceneGained();
      });
      const restoredGround = current.scene.getObjectByName(STAGE_GROUND_NAME);
      if (restoredGround instanceof THREE.Mesh) {
        if (previousGroundVisible !== undefined)
          restoredGround.visible = previousGroundVisible;
        setStageGroundReveal(restoredGround, previousGroundReveal);
      }
      restoreDirectorLayers();
      // A frame held past the Storyboard's end posed the objects at another time
      // than the playhead; the viewport shows them at the playhead again.
      displayObjects(current, readLive().editingSample);
      updateStageInfiniteGridObjects(current.grid, current.root);
      updateStageInfiniteGrid(current.grid, current.camera);
      current.renderer.render(current.scene, current.camera);
    }
  };
  const openMovement = (
    cameraId: string,
    presetId: CameraMoveClip["presetId"],
    existing?: CameraMoveClip,
  ) => {
    const current = draft.stage;
    if (cameraId && !current.cameras.some(camera => camera.id === cameraId)) return;
    setPlaying(false);
    const start = Math.min(readLive().time,Math.max(0,current.duration-1/current.fps));
    const available=current.duration-start;
    const radius=presetId==="half-arc" ? Math.max(.2,Math.min(4,available/(3*Math.PI))) : 4;
    const temporary: StageCameraRig | undefined=cameraId ? undefined : {
      id:crypto.randomUUID(),name:t("editors.stage.ui.cameraName",{number:current.cameras.length+1}),
      aspectRatio:current.aspectRatio,pose:{position:{x:0,y:0,z:radius},target:{x:0,y:0,z:0},fov:50},keyframes:[],
    };
    const targetId=temporary?.id ?? cameraId;
    const pose=temporary?.pose ?? sampleStageCamera(current,targetId,start);
    const recipe=existing ?? cameraMoveWithAmplitude({
      id:crypto.randomUUID(),name:"",presetId,
      algorithmVersion:CAMERA_MOVE_PRESETS.find(p=>p.id===presetId)!.algorithmVersion,
      start,duration:Math.min(3,available),startingPose:pose,
      parameters:cameraMoveDefaultParameters(presetId,pose),
    },1);
    setPreviewMode("dynamic");
    setMovementPreview({ time: recipe.start, step: 0 });
    setMovementSeek(null);
    const viewport = runtime.current;
    if (!viewport) return;
    const view = directorView(viewport);
    setMovementDraft({cameraId:targetId,mainTime:readLive().time,clip:recipe,view,camera:temporary});
  };

  const captureMovement = (
    draft: LocalStageDocument,
    cameraId: string,
    time: number,
    view: "scene" | "camera" = "camera",
    sceneCamera?: StageCamera,
    showMovement = true,
    sceneSize = { width: 1280, height: 720 },
  ) => {
    const current = runtime.current;
    if (!current) throw new Error(t("editors.stage.ui.rendererNotReady"));
    const sceneAspect = sceneSize.width / sceneSize.height;
    const camera = draft.cameras.find((camera) => camera.id === cameraId)!;
    const sample = sampleStagePreview(
      draft,
      { kind: "camera", cameraId },
      time,
      t,
    );
    const overlays = new THREE.Group();
    const clip = movementDraft?.clip;
    const moves = camera.moveClips ?? [];
    const selected =
      showMovement ? moves.find((value) => value.id === clip?.id) ?? moves.at(-1) : undefined;
    if (view === "scene") {
      const body=new THREE.Mesh(new THREE.BoxGeometry(.32,.23,.45),new THREE.MeshBasicMaterial({color:0x9ca5a5}));
      body.position.copy(sample.camera.position);
      body.lookAt(sample.camera.target.x,sample.camera.target.y,sample.camera.target.z);
      if(showMovement)overlays.add(body);else {body.geometry.dispose();body.material.dispose();}
      const optical=new THREE.PerspectiveCamera(sample.camera.fov,16/9,.1,.7);
      poseStagePreviewCamera(optical,sample.camera,16/9);
      optical.updateMatrixWorld();
      const helper=new THREE.CameraHelper(optical);
      helper.setColors(...Array.from({length:5},()=>new THREE.Color(0x7ccbc9)) as [THREE.Color,THREE.Color,THREE.Color,THREE.Color,THREE.Color]);
      if(showMovement)overlays.add(helper);else helper.dispose();
      const sightline=new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3().copy(sample.camera.position),new THREE.Vector3().copy(sample.camera.target)]),new THREE.LineBasicMaterial({color:0xc9a14d,depthTest:false}));
      if(showMovement)overlays.add(sightline);else {sightline.geometry.dispose();sightline.material.dispose();}
      if(showMovement){
        const point=selected?.startingPose.target ?? sample.camera.target;
        const targetMarker=new THREE.Mesh(new THREE.SphereGeometry(.09,12,8),new THREE.MeshBasicMaterial({color:0xff243c,depthTest:false}));
        targetMarker.position.copy(point);
        const stem=new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(point.x,0,point.z),new THREE.Vector3().copy(point)]),new THREE.LineBasicMaterial({color:0xdddddd,depthTest:false}));
        const foot=new THREE.Mesh(new THREE.RingGeometry(.09,.12,24),new THREE.MeshBasicMaterial({color:0xdddddd,side:THREE.DoubleSide,depthTest:false}));
        foot.rotation.x=-Math.PI/2;foot.position.set(point.x,.005,point.z);
        overlays.add(targetMarker,stem,foot);
      }
      const points = selected ? Array.from({ length: 33 }, (_, index) => {
        const pose = sampleStageCamera(draft,cameraId,selected.start+selected.duration*index/32,t);
        const position = isAngularMove(selected.presetId) ? pose.target : pose.position;
        return new THREE.Vector3(position.x, position.y, position.z);
      }) : [sample.camera.position, sample.camera.target].map(position => new THREE.Vector3(position.x, position.y, position.z));
      if (selected) {
        overlays.add(
          new THREE.Line(
            new THREE.BufferGeometry().setFromPoints(points),
            new THREE.LineBasicMaterial({ color: 0xc9a14d, depthTest: false }),
          ),
        );
        for (const position of [points[0]!, points.at(-1)!]) {
          const marker = new THREE.Mesh(
            new THREE.SphereGeometry(0.045, 12, 8),
            new THREE.MeshBasicMaterial({ color: 0x7ccbc9, depthTest: false }),
          );
          marker.position.copy(position);
          overlays.add(marker);
        }
        if(selected.presetId === "roll") {
          const markerCamera=new THREE.PerspectiveCamera();
          const markerPoints:THREE.Vector3[]=[];
          for(let i=0;i<=8;i++) {
            const at=selected.start+selected.duration*i/8;
            const pose=sampleStageCamera(draft,cameraId,at,t);
            poseStagePreviewCamera(markerCamera,pose,1);
            const origin=new THREE.Vector3(pose.position.x,pose.position.y,pose.position.z);
            markerPoints.push(origin,origin.clone().add(new THREE.Vector3(0,1,0).applyQuaternion(markerCamera.quaternion)));
          }
          overlays.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(markerPoints),new THREE.LineBasicMaterial({color:0xbda0ff,depthTest:false})));
        }
      }
      // Even an initially invalid movement needs a director view of its
      // endpoints: the source rig's own view would put its body at the eye.
      const viewTarget = selected?.startingPose.target ?? sample.camera.target;
      const bounds = new THREE.Box3().setFromPoints([
        ...points,
        ...draft.objects
          .flatMap((object) => [
            object.position,
            ...object.keyframes.map((frame) => frame.value.position),
          ])
          .map(
            (position) => new THREE.Vector3(position.x, position.y, position.z),
          ),
        new THREE.Vector3(
          viewTarget.x,
          viewTarget.y,
          viewTarget.z,
        ),
      ]);
      const center = bounds.getCenter(new THREE.Vector3());
      const radius = Math.max(
        3,
        bounds.getSize(new THREE.Vector3()).length() * 0.9,
      );
      sample.camera = {
        position: {
          x: center.x + radius,
          y: center.y + radius * 0.8,
          z: center.z + radius,
        },
        target: { x: center.x, y: center.y, z: center.z },
        fov: 45,
      };
    }
    if (view === "scene" && sceneCamera) sample.camera = sceneCamera;
    const thumbnailSize = stageStoryboardThumbnailSize(
      view === "scene" ? "16:9" : (camera.aspectRatio ?? draft.aspectRatio),
    );
    // The full-scene editor must not upscale a Storyboard-sized thumbnail.
    // Borrow the shared renderer at preview resolution and restore its buffer
    // synchronously; the covered main viewport keeps its own projection.
    const scale = 768 / Math.max(thumbnailSize.width,thumbnailSize.height);
    const previewSize=view === "scene" ? sceneSize : {width:Math.round(thumbnailSize.width*scale),height:Math.round(thumbnailSize.height*scale)};
    const previousSize=current.renderer.getSize(new THREE.Vector2());
    const previousRatio=current.renderer.getPixelRatio();
    const resizeBuffer = current.renderer.domElement.width < previewSize.width ||
      current.renderer.domElement.height < previewSize.height;
    if (resizeBuffer) {
      current.renderer.setPixelRatio(1);
      current.renderer.setSize(previewSize.width, previewSize.height, false);
    }
    try {
      const image = captureStageStoryboardThumbnail(
        {
          renderer: current.renderer,
          scene: current.scene,
          hideViewport: () => {
            const restore = hideDirectorOnlyLayers(current);
            // Authoring guides belong to the preview, never the exported video.
            const gridPosition=current.grid.position.clone();
            if(view === "scene") {
              current.scene.add(overlays);
              current.grid.visible=true;
              const gridCamera=new THREE.PerspectiveCamera(sample.camera.fov,sceneAspect,.05,1000);
              poseStagePreviewCamera(gridCamera,sample.camera,sceneAspect);
              updateStageInfiniteGrid(current.grid,gridCamera);
            }
            return () => {
              overlays.removeFromParent();
              current.grid.position.copy(gridPosition);
              updateStageInfiniteGrid(current.grid,current.camera);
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
      return { image, camera: sample.camera };
    } finally {
      if (resizeBuffer) {
        current.renderer.setPixelRatio(previousRatio);
        current.renderer.setSize(previousSize.x, previousSize.y, false);
      }
      overlays.traverse((object) => {
        if (object instanceof THREE.Mesh || object instanceof THREE.Line) {
          object.geometry.dispose();
          const materials = Array.isArray(object.material)
            ? object.material
            : [object.material];
          materials.forEach((material) => material.dispose());
        }
      });
    }
  };
  const persistMovement = async (
    cameraId: string,
    clips: CameraMoveClip[],
    composition?: CameraMoveClip,
  ) => {
    const basis = composition
      ? stageWithCameraMove(draft.stage, cameraId, composition, true)
      : draft.stage;
    const next = parseLocalStageValue(
      {
        ...basis,
        cameras: basis.cameras.map((camera) =>
          camera.id === cameraId ? { ...camera, moveClips: clips } : camera,
        ),
      },
      t,
    );
    if (sameLocalStage(draft.stage, next)) {
      setMovementDraft(null);
      return;
    }
    await onApply(next, stills);
    draft.acceptMovement({ kind: "saved", stage: next, stills }, movementEffects);
  };
  /** Captures at the encoder resolution through the shared sampler. The
   * saving state stays visible for the whole render-and-read pass so the
   * shoot button can honestly report in-flight work. */
  const captureStill = async () => {
    if (stillSaving) return;
    setStillSaving(true);
    try {
      // Yield two painted frames so the saving label actually shows before
      // the synchronous render-and-read pass blocks the main thread.
      await new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      );
      if (!active.current) return;
      const capture = captureOutputStill();
      setStills((current) => [...current, { id: crypto.randomUUID(), capture }]);
      setAssetNotice(t("editors.stage.ui.stillCaptured"));
    } catch (reason) {
      setError(
        stageErrorMessage(reason, () => t("editors.stage.ui.screenshotFailed")),
      );
    } finally {
      setStillSaving(false);
    }
  };
  const stillName = (index: number) =>
    t("editors.stage.ui.stillName", {
      number: String(index + 1).padStart(2, "0"),
    });
  const selectedStillItems = stills.filter((item) =>
    selectedStills.has(item.id),
  );
  const deleteSelectedStills = () => {
    setStills((current) =>
      current.filter((item) => !selectedStills.has(item.id)),
    );
    clearStillSelection();
  };
  const downloadSelectedStills = async () => {
    for (const item of selectedStillItems) {
      const name = `${stillName(stills.indexOf(item))}.png`;
      try {
        if (item.capture) download(item.capture, name, "image/png");
        // Pinned items resolve their bytes from the view-only media URL.
        else if (item.src)
          downloadFile(await (await fetchMediaSource(item.src)).blob(), name);
      } catch {
        setError(t("editors.stage.ui.stillDownloadFailed"));
      }
    }
  };
  const addSelectedStillsToCanvas = async () => {
    let added = 0;
    try {
      // Publishing needs a committed source: always prepare fresh (save the
      // stage and stills draft, establish the linked publication). Reusing an
      // MP4-era publication would freeze a document without captures made
      // since that render, and the fingerprint gate rejects those stills.
      const publisher = await onPrepareRender(
        parseLocalStageValue(draft.stage, t),
        stills,
      );
      // What just committed is the new baseline for the close guard and the
      // auto-poster rule. Do not advance it when preparation failed.
      committedBaseline.recordStills(stills);
      committedBaseline.recordStage(draft.stage);
      for (const item of selectedStillItems) {
        try {
          const abort = AbortSignal.timeout(30_000);
          const src = item.capture
            ? item.capture
            : item.src
              ? await mediaBlobDataUrl(
                  await (await fetchMediaSource(item.src, { signal: abort })).blob(),
                  abort,
                )
              : undefined;
          if (!src) continue;
          // One publish per still keeps each image an independent canvas
          // node the user can place and edit on its own.
          if (
            await publisher({
              kind: "image",
              src,
              mimeType: "image/png",
              title: `${node.data.title} · ${stillName(stills.indexOf(item))}`,
              media: { width: outputSize.width, height: outputSize.height },
            })
          )
            added += 1;
        } catch (reason) {
          // A failed publish must not block the remaining stills, but the
          // reason stays visible instead of disappearing silently.
          setError(
            stageErrorMessage(reason, () => t("editors.stage.ui.addCanvasFailed")),
          );
        }
      }
      setAssetNotice(
        t("editors.stage.ui.stillsAddedToCanvas", { count: added }),
      );
    } catch (reason) {
      setError(
        stageErrorMessage(reason, () => t("editors.stage.ui.addCanvasFailed")),
      );
    }
  };
  const previewStill =
    stills.find((item) => item.id === previewStillId) ?? null;
  const openExport = () => {
    // The dialog keeps its own rule: the Storyboard exactly when an edit list exists.
    // Without one it opens on the camera being previewed, as it did when choosing a
    // camera to edit still wrote the stored active camera.
    const resolved = resolvedPreviewSource;
    // Seed the dialog from the persisted document once. Submit reads the
    // dialog state so a user's later FPS choice remains authoritative.
    openExportDialog(
      draft.stage.shots.length
        ? { kind: "storyboard" }
        : { kind: "camera", cameraId: resolved.kind === "camera" ? resolved.cameraId : draft.stage.activeCameraId },
      exportClarity,
      stage.fps,
    );
  };
  /** mm:ss.d clock matching the export dialog of the reference console.
   * Arithmetic on total tenths so a rounded 59.96s renders 01:00.0, never
   * 00:60.0. */
  const formatClock = (seconds: number) => {
    const tenths = Math.max(0, Math.round(seconds * 10));
    const minutes = Math.floor(tenths / 600);
    const rest = tenths - minutes * 600;
    return `${String(minutes).padStart(2, "0")}:${String(Math.floor(rest / 10)).padStart(2, "0")}.${rest % 10}`;
  };
  const download = (content: string, name: string, mime: string) => {
    downloadFile(
      content.startsWith("data:")
        ? content
        : new Blob([content], { type: mime }),
      name,
    );
  };
  const importStage = async (file: File) => {
    if (storyboardAppendingRef.current || storyboardEditPendingRef.current) return;
    const starting = draft.stage;
    try {
      const contents = await file.text();
      if (storyboardAppendingRef.current || storyboardEditPendingRef.current || draft.stage !== starting) return;
      const next = parseImportedStageValue(JSON.parse(contents), t, projectId);
      const foreign = unregisteredStageAssets(next, isRegisteredAsset);
      if (foreign.length)
        throw new Error(
          t("editors.stage.ui.importForeignAssets", {
            names: foreign.map((object) => object.name).join(", "),
          }),
        );
      if (active.current) {
        edit(() => next);
        setTime(0);
        setSelected(next.objects[0]?.id ?? null);
        // The imported document replaces the one being edited, so the preview opens on
        // what that document stores as its source, as it does when the editor opens.
        choosePreviewSource(storedStagePreviewSource(next));
      }
    } catch (reason) {
      if (active.current)
        setError(
          stageErrorMessage(reason, () => t("editors.stage.ui.importFailed")),
        );
    }
  };
  const importAsset = async (file: File) => {
    const lowerName = file.name.toLowerCase();
    let source: string | undefined;
    try {
      const staticModel = lowerName.endsWith(".obj") || lowerName.endsWith(".fbx");
      if (!staticModel && !lowerName.endsWith(".glb") && !lowerName.endsWith(".gltf"))
        throw new Error(t("editors.stage.ui.assetUnsupported"));
      if (file.size > STAGE_ASSET_MAX_BYTES)
        throw new Error(
          t("editors.stage.ui.assetTooLarge", {
            name: file.name,
            size: STAGE_ASSET_MAX_BYTES / 1024 / 1024,
          }),
        );
      let bytes = await file.arrayBuffer();
      if (staticModel) {
        try {
          const { staticModelGlb } = await import("./stageStaticModel.ts");
          bytes = await staticModelGlb(bytes, lowerName.endsWith(".fbx"));
        } catch {
          throw new Error(t("editors.stage.ui.assetLoadFailed", { name: file.name }));
        }
        if (bytes.byteLength > STAGE_ASSET_MAX_BYTES)
          throw new Error(t("editors.stage.ui.assetTooLarge", { name: file.name, size: STAGE_ASSET_MAX_BYTES / 1024 / 1024 }));
      }
      const probed = probeStageAsset(bytes);
      if (probed === "corrupt")
        throw new Error(t("editors.stage.ui.assetCorrupt", { name: file.name }));
      if (!probed)
        throw new Error(
          t("editors.stage.ui.assetLoadFailed", { name: file.name }),
        );
      if (probed.external)
        throw new Error(t("editors.stage.ui.assetUnsupported"));
      const url = URL.createObjectURL(staticModel ? new Blob([bytes], {type:"model/gltf-binary"}) : file);
      source = url;
      ownedAssetUrls.current.add(url);
      let loaded: LoadedStageAsset;
      try {
        // Seed the shared cache so the effect run that follows this edit
        // reuses this load instead of parsing the same blob twice.
        const current = runtime.current;
        const pending = loadStageAsset(url);
        if (current) {
          current.assetCache.set(url, pending);
          pending.catch(() => {
            if (current.assetCache.get(url) === pending)
              current.assetCache.delete(url);
          });
        }
        loaded = await pending;
      } catch (reason) {
        console.debug("stage asset import failed", reason);
        throw new Error(
          t("editors.stage.ui.assetLoadFailed", { name: file.name }),
        );
      }
      const id = crypto.randomUUID();
      const name = file.name.replace(/\.(?:glb|gltf|obj|fbx)$/i, "") || file.name;
      const importedGroundY = groundedPositionY(
        loaded.scene,
        0,
        STAGE_GROUND_LEVEL,
      );
      const importedObject: StageObject = {
        id,
        kind: "gltf",
        name,
        color: defaultStageObjectColor("gltf"),
        role: assetRole,
        format: probed.format,
        source,
        animationNames: loaded.animations.map(
          // Fallback must match the backend probe's animation_{index}.
          (clip, index) => clip.name.trim() || `animation_${index}`,
        ),
        hasAnimation: loaded.animations.length > 0,
        position: { x: 0, y: importedGroundY, z: 0 },
        ...stageObjectDefaults(),
      };
      const thumbnailCapture = renderStageObjectThumbnailNow(
        importedObject,
        loaded,
      );
      edit((current) => ({
        ...current,
        objects: [
          ...current.objects,
          {
            ...importedObject,
            position: {
              x: current.objects.length * 1.3,
              y: importedGroundY,
              z: 0,
            },
            ...stageObjectDefaults(),
            ...(thumbnailCapture ? { thumbnailCapture } : {}),
          },
        ],
      }));
      setSelected(id);
      setAssetNotice(
        thumbnailCapture
          ? loaded.animations.length
            ? t("editors.stage.ui.assetImported", {
                name,
                animationCount: loaded.animations.length,
              })
            : t("editors.stage.ui.assetImportedStatic", { name })
          : t("editors.stage.ui.thumbnailFailed", { name }),
      );
    } catch (reason) {
      if (source) {
        URL.revokeObjectURL(source);
        ownedAssetUrls.current.delete(source);
      }
      setError(
        stageErrorMessage(reason, () => t("editors.stage.ui.assetLoadFailed", { name: file.name })),
      );
    }
  };

  const importBackground = async (file: File) => {
    if (backgroundImporting) return;
    setBackgroundImporting(true);
    setBackgroundNotice(t("editors.stage.ui.backgroundImporting"));
    try {
      const asset = await onImportBackground(file);
      if (!active.current) return;
      edit((current) => ({
        ...current,
        environment: { ...current.environment, backgroundAsset: asset },
      }));
      setBackgroundNotice(
        t("editors.stage.ui.backgroundImported", { name: file.name }),
      );
    } catch (reason) {
      if (!active.current) return;
      setBackgroundNotice(
        stageErrorMessage(reason, () => t("editors.stage.ui.backgroundImportFailed", { name: file.name })),
      );
    } finally {
      if (active.current) setBackgroundImporting(false);
    }
  };

  const renderVideo = async (
    source: StagePreviewSource,
    clarity: number,
    fps: number,
  ) => {
    if (!runtime.current) return;
    const previewRuntime = runtime.current;
    const controller = new AbortController();
    exporting.current?.abort();
    exporting.current = controller;
    const exportStage = parseLocalStageValue(draft.stage, t);
    // Freeze the dialog selection and the stage before preparing publication.
    const size = stageOutputSize(exportStage.aspectRatio, clarity);
    setPlaying(false);
    setError("");
    setRendered(null);
    setInserted(false);
    setRenderProgress(0);
    let scene: THREE.Scene | undefined;
    const materials = new Set<THREE.Material>();
    let renderer: THREE.WebGLRenderer | undefined;
    // The export scene must not contain the placement gizmos; restore them
    // even on abort or throw, but only while this preview runtime still lives.
    const helpers = [
      previewRuntime.translate,
      previewRuntime.rotate,
      previewRuntime.scale,
    ].map((gizmo) => ({
      helper: gizmo.getHelper(),
      inScene: gizmo.getHelper().parent === previewRuntime.scene,
    }));
    for (const { helper } of helpers) previewRuntime.scene.remove(helper);
    try {
      const issue = outputAssetError(exportStage, previewRuntime);
      if (issue) {
        setAssetRetry((attempt) => attempt + 1);
        throw new Error(issue);
      }
      const plan = stageExportPlan(exportStage, source, t);
      const directorPlan = {
        cameraSource: source.kind,
        ...(source.kind === "storyboard" ? {} : { cameraId: source.cameraId }),
        width: size.width,
        height: size.height,
        durationSeconds: plan.duration,
        frameRate: fps,
      } satisfies DirectorOutputPlanInput;
      // The render's publication freezes the stage AND the stills draft:
      // captures made before this render are pinned with it, and the
      // committed baselines advance so the close guard stops nagging.
      renderPublisher.current = await onPrepareRender(exportStage, stills, directorPlan);
      committedBaseline.recordStills(stills);
      committedBaseline.recordStage(exportStage);
      controller.signal.throwIfAborted();
      const currentIssue = outputAssetError(exportStage, previewRuntime);
      if (currentIssue) throw new Error(currentIssue);
      scene = previewRuntime.scene.clone(true);
      applyStageEnvironment(scene, projectStageEnvironment(exportStage));
      // The export must not contain the viewport helpers either.
      scene.getObjectByName("stage-helpers")?.removeFromParent();
      scene.getObjectByName("stage-camera-helpers")?.removeFromParent();
      scene.getObjectByName(STAGE_GRID_NAME)?.removeFromParent();
      const root = scene.getObjectByName("stage-objects")!;
      const renderImported = new Map<string, ImportedRuntime>();
      for (const [id, binding] of previewRuntime.imported) {
        const item = exportStage.objects.find((object) => object.id === id);
        const cloned = root.children.find(
          (child) => child.userData.objectId === id,
        );
        // Clone from the pristine cached scene, not the posed runtime clone,
        // so frames outside motion clips render the authored rest pose.
        const cached = previewRuntime.assetCache.get(
          item?.asset?.assetId ?? item?.source ?? "",
        );
        if (!item || !item.visible || item.opacity === 0) continue;
        const source = (cached ? await cached : undefined)?.scene;
        if (!cloned || !source) throw new Error(t("editors.stage.ui.outputModelMissing", { name: item.name }));
        const replacement = cloneImportedAsset(item, {
          scene: source,
          animations: binding.clips,
        });
        root.remove(cloned);
        root.add(replacement);
        renderImported.set(id, createImportedRuntime(replacement, binding.clips));
      }
      root.removeFromParent();
      for (const group of [scene, ...root.children]) {
        for (const material of isolateStageMaterials(group)) {
          if (material instanceof THREE.MeshStandardMaterial) material.emissive.set("#000000");
          materials.add(material);
        }
      }
      scene.add(root);
      renderer = new THREE.WebGLRenderer({ antialias: true });
      renderer.setSize(size.width, size.height);
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      applyStageEnvironment(scene, projectStageEnvironment(exportStage), undefined, renderer);
      if (exportStage.environment.backgroundAsset) {
        scene.background = previewRuntime.scene.background;
      }
      renderer.shadowMap.enabled = true;
      const blob = await encodeStageVideo({
        renderer, scene, root, renderImported, size, plan, source, fps,
        signal: controller.signal, progress: setRenderProgress,
      });
      if (active.current && !controller.signal.aborted) {
        setRendered(blob);
        setRenderedAt({ width: size.width, height: size.height, fps });
      }
    } catch (reason) {
      if (active.current && !controller.signal.aborted)
        setError(
          stageErrorMessage(reason, () => t("editors.stage.ui.exportFailed")),
        );
    } finally {
      for (const { helper, inScene } of helpers)
        if (inScene && previewRuntime === runtime.current)
          previewRuntime.scene.add(helper);
      // Geometry stays shared with the preview; cloned materials, renderer and shadows are export-owned.
      scene?.traverse((child) => {
        if (child instanceof THREE.DirectionalLight) child.shadow.dispose();
      });
      materials.forEach((material) => material.dispose());
      renderer?.forceContextLoss();
      renderer?.dispose();
      if (active.current && exporting.current === controller)
        setRenderProgress(null);
    }
  };
  const insertRender = async () => {
    if (!rendered) return;
    const controller = new AbortController();
    exporting.current = controller;
    setRenderProgress(1);
    try {
      const src = await mediaBlobDataUrl(rendered, controller.signal);
      const media = await withMediaDuration(
        { id: "rendered", kind: "video", title: node.data.title, src },
        controller.signal,
      );
      if (active.current && !controller.signal.aborted) {
        setInserted(
          await (renderPublisher.current ?? onRender)({
            kind: "video",
            src,
            mimeType: "video/mp4",
            title: t("editors.stage.ui.motionTitle", {
              title: node.data.title,
            }),
            media: {
              width: media.width,
              height: media.height,
              durationSeconds: media.durationSeconds,
            },
          }),
        );
      }
    } catch (reason) {
      if (active.current && !controller.signal.aborted)
        setError(
          stageErrorMessage(reason, () => t("editors.stage.ui.addCanvasFailed")),
        );
    } finally {
      if (active.current) setRenderProgress(null);
    }
  };
  const applyEdits = () =>
    onApply(
      parseLocalStageValue(draft.stage, t),
      // The drawer draft is the source of truth: captures, deletions and
      // pinned items all commit as one list. A fresh stage with no history
      // of stills pins a poster so the canvas keeps a preview. The baseline
      // is the last committed state, not the mount-time node props, so a
      // mid-session prepare does not resurrect a deleted drawer.
      stills.length || committedBaseline.stills.length
        ? stills
        : runtime.current && !outputAssetError(draft.stage, runtime.current)
          ? [{ id: crypto.randomUUID(), capture: captureOutputStill() }]
          : stills,
    );
  // Drawer edits (captures, deletions) are unsaved work the close guard
  // must catch even when the stage itself is untouched. Both baselines
  // advance on every mid-session prepare, so a committed export stops
  // counting as unsaved.
  const dirty = committedBaseline.isDirty(stage, stills);

  /**
   * Add one existing camera at the end of the Storyboard.
   *
   * The block is never built here: the shared command computes and stores it, and the
   * block that comes back is merged into the draft as it is now, as one history step.
   * A draft with unsaved changes is committed first, exactly like a publication,
   * because the command extends what the project holds. A failure at any point leaves
   * the draft as it is and names the reason.
   */
  const appendStoryboardCamera = async (cameraId: string) => {
    setStoryboardChooserOpen(false);
    if (storyboardAppendingRef.current || storyboardBusyNow() ||
        draft.gestureActive || commit.saving || renderProgress !== null) return;
    storyboardAppendingRef.current = true;
    setStoryboardAppending(true);
    setError("");
    try {
      const draftDirty = readLive().dirty;
      if (draftDirty) {
        // What is sent is what becomes the committed baseline, even if the draft
        // moves on while the save is in flight.
        const saved = draft.stage;
        await onApply(parseLocalStageValue(saved, t), stills);
        committedBaseline.recordStills(stills);
        committedBaseline.recordStage(saved);
      }
      const block = await onAppendStoryboard({
        cameraId,
        blockId: crypto.randomUUID(),
        savedDraft: draftDirty,
      });
      if (!active.current) return;
      // The user may have kept editing while the command was in flight: the block is
      // merged onto the draft as it is now, never onto a copy from before.
      draft.appendStoryboardBlock(block, t, draftEffects);
      // The new block is the selected one and its camera the selected camera; the
      // playhead jumps to the block's start. None of this writes the document.
      selectStoryboardBlock(block.id, block.cameraId);
      setPlayhead(block.start);
    } catch (reason) {
      if (active.current)
        setError(
          stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")),
        );
    } finally {
      storyboardAppendingRef.current = false;
      if (active.current) setStoryboardAppending(false);
    }
  };
  const commitStoryboardEdit = async (
    operation: StageCutEdit,
    block: StageShot | undefined,
    before: readonly StageShot[],
  ) => {
    if (storyboardEditPendingRef.current ||
        storyboardAppendingRef.current || !sameStageStoryboard(draft.stage.shots, before)) {
      previewStoryboard(null);
      return;
    }
    storyboardEditPendingRef.current = true;
    setStoryboardEditPending(true);
    setError("");
    // A drag to another place ends here. The blocks now lie in their new order, and
    // the playhead goes with the block that was dragged, to where it starts now: once,
    // in the same frame as that order. It is view state and reaches no command. The
    // time is not snapped: what it would be snapped to is the stored boundaries, the
    // very ones this order moves.
    const landing = operation.type === "reorder" && block
      ? packStageStoryboard(before, operation.blockIds)
        .find((shot) => shot.id === block.id)?.start
      : undefined;
    /** Where the playhead stood before it followed the drag, for a save that fails. */
    const playheadBefore = landing === undefined ? undefined : readLive().time;
    if (landing !== undefined) {
      setPlaying(false);
      setTime(landing);
    }
    try {
      const editBasis = draft.prepareStoryboardEdit(operation, readLive().dirty);
      const { starting, needsDraft } = editBasis;
      const draftData = needsDraft
        ? { localStage: parseLocalStageValue(starting, t), stills }
        : undefined;
      const receipt = await onEditStoryboard({ ...operation, before, draft: draftData });
      if (!active.current) return;
      const matched = draft.acceptStoryboardEdit(editBasis, operation, before, receipt, stills, draftEffects);
      if (matched) {
        if (operation.type === "reorder" && block) {
          selectStoryboardBlock(block.id, block.cameraId);
          // The playhead went to where the drag would start the block from, read from
          // the Storyboard as it was. The server says where it stored the block: where
          // that is another time, and the user has not moved the playhead since, the
          // playhead follows the block there. The user's own move always wins.
          const stored = receipt.shots.find((shot) => shot.id === block.id);
          if (stored && landing !== undefined && stored.start !== landing &&
              readLive().time === landing)
            setTime(stored.start);
        }
        if (receipt.durationChange) {
          const { requestedDuration, appliedDuration, clampReason } = receipt.durationChange;
          setDurationNotice(clampReason === "storyboard_end"
            ? t("editors.stage.ui.stageDurationClamped", { requested: requestedDuration, applied: appliedDuration })
            : "");
        }
      } else if (playheadBefore !== undefined) {
        // The draft's Storyboard was changed elsewhere while the command was in flight,
        // so this order is not the one the draft holds now. As when nothing was saved,
        // the playhead goes back to where it stood before the drag ended.
        setTime(playheadBefore);
      }
    } catch (reason) {
      if (active.current) {
        setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
        // Nothing was saved. The blocks are back in their stored order, and the
        // playhead goes back with them, to where it stood before the drag ended.
        if (playheadBefore !== undefined) setTime(playheadBefore);
      }
    } finally {
      storyboardEditPendingRef.current = false;
      if (active.current) {
        previewStoryboard(null);
        setStoryboardEditPending(false);
      }
    }
  };
  const downloadDraft = () => {
                // Exports carry no model bytes: an import that exists only as a
                // browser URL would become an unopenable object, so name it.
                const unsaved = draft.stage.objects.filter(
                  (object) => object.kind === "gltf" && !object.asset,
                );
                if (unsaved.length) {
                  setError(
                    t("editors.stage.ui.exportUnsavedImports", {
                      names: unsaved.map((object) => object.name).join(", "),
                    }),
                  );
                  return;
                }
                download(
                  JSON.stringify(
                    {
                      ...draft.stage,
                      objects: draft.stage.objects.map(
                        ({ source: _source, thumbnailSource: _thumbnail, ...object }) => object,
                      ),
                    },
                    null,
                    2,
                  ),
                  `${node.data.title || "director-stage"}.stage.json`,
                  "application/json",
                );
  };
  const requestClose = () => {
    if (storyboardAppendingRef.current || storyboardEditPendingRef.current) return;
    if (dirty && !commit.saving) setConfirmingClose(true);
    else commit.close();
  };
  const treeNeedle = treeQuery.trim().toLocaleLowerCase();
  const matchesTreeQuery = (name: string) =>
    !treeNeedle || name.toLocaleLowerCase().includes(treeNeedle);
  const sceneTree = (
    <section className="cw-stage-right-tree-panel cw-stage-right-tree">
      <StagePanelHeading icon={<CanvasIcon name="layers" />}>
        {t("editors.stage.ui.objectTreeTitle")}
      </StagePanelHeading>
      <StagePanelSearch
        className="cw-stage-tree-search"
        label={t("editors.stage.ui.objectSearchAria")}
        placeholder={t("editors.stage.ui.objectSearchPlaceholder")}
        value={treeQuery}
        onChange={setTreeQuery}
      />
      <div className="cw-stage-tree-scroll">
        <div className="cw-stage-tree" role="tree">
          {(
            [
              ["characters", isCharacter, stage.objects.filter(isCharacter)],
              ["objects", isProp, stage.objects.filter(isProp)],
            ] as const
          ).map(([group, _match, items]) => (
            <div key={group} role="group">
              <button
                className="cw-stage-tree-head"
                aria-expanded={treeGroups[group]}
                onClick={() => toggleTreeGroup(group)}
              >
                <span
                  className="cw-stage-tree-chevron"
                  data-expanded={treeGroups[group]}
                  aria-hidden="true"
                />
                <CanvasIcon name={group === "characters" ? "subject" : "rail-stage"} size={16} />
                {t(
                  `editors.stage.ui.tab${group[0]!.toUpperCase()}${group.slice(1)}` as never,
                )}
                {` (${items.length})`}
              </button>
              {treeGroups[group] &&
                items
                  .filter((item) => matchesTreeQuery(item.name))
                  .map((item) => (
                    <div className="cw-stage-tree-row" key={item.id} role="treeitem">
                      <button
                        aria-selected={selected === item.id}
                        onClick={() => setSelected(item.id)}
                      >
                        <CanvasIcon name={isCharacter(item) ? "subject" : "rail-stage"} size={15} style={{ color: item.color }} />
                        {item.name}
                      </button>
                      <button
                        className="cw-stage-row-action"
                        aria-label={t("editors.stage.ui.focusObject", {
                          name: item.name,
                        })}
                        title={t("editors.stage.ui.focusObject", {
                          name: item.name,
                        })}
                        onClick={() => focusObject(item.id)}
                      >
                        <CanvasIcon name="preview" size={15} />
                      </button>
                    </div>
                  ))}
            </div>
          ))}
          <div role="group">
            <button
              className="cw-stage-tree-head"
              aria-expanded={treeGroups.cameras}
              onClick={() => toggleTreeGroup("cameras")}
            >
              <span
                className="cw-stage-tree-chevron"
                data-expanded={treeGroups.cameras}
                aria-hidden="true"
              />
              <CanvasIcon name="camera" size={16} />
              {t("editors.stage.ui.tabCameras")}
              {` (${stage.cameras.length})`}
            </button>
            {treeGroups.cameras &&
              stage.cameras
                .filter((rig) => matchesTreeQuery(rig.name))
                .map((rig) => (
                  // Clicking a camera or its viewpoint only selects it: neither writes
                  // the stored active camera nor moves the preview source.
                  <div key={rig.id} role="group">
                    <div
                      className="cw-stage-tree-row cw-stage-camera-tree-row"
                      role="treeitem"
                    >
                      <button
                        aria-selected={
                          selectedCameraId === rig.id && cameraEndpoint === "camera"
                        }
                        onClick={() => selectCameraEndpoint(rig.id, "camera")}
                      >
                        <span className="cw-stage-tree-icon" aria-hidden="true">
                          <CanvasIcon name="camera" size={15} />
                        </span>
                        {rig.name}
                      </button>
                    </div>
                    <div
                      className="cw-stage-tree-row cw-stage-tree-row-child cw-stage-camera-tree-row-child"
                      role="treeitem"
                    >
                      <button
                        aria-selected={
                          selectedCameraId === rig.id && cameraEndpoint === "viewpoint"
                        }
                        onClick={() => selectCameraEndpoint(rig.id, "viewpoint")}
                      >
                        <span className="cw-stage-tree-icon" aria-hidden="true">
                          <CanvasIcon name="cursor" size={15} />
                        </span>
                        {t("editors.stage.ui.viewpoint")}
                      </button>
                    </div>
                  </div>
                ))}
          </div>
        </div>
      </div>
    </section>
  );
  liveInputs.current = {
    movementPreviewOpen: movementDraft !== null,
    selectedCameraId,
    selectedId: selected,
    pendingPlacement,
    flags: viewFlags,
    translate: t,
    renderProgress,
    cameraPreview,
    viewfinder,
    time,
    previewStage,
    editingSample: sampled,
    selectedStoryboardBlockId,
    environment: stageEnvironment,
    commands: { edit, place, placeCamera: addCameraForPreset },
    navigate,
    dirty,
  };
  return (
    <div
      className="cw-domain-overlay"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
    >
      <div
        ref={consoleRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={consoleId}
        tabIndex={-1}
        className={`cw-stage-console${viewfinder ? " is-viewfinder" : ""}`}
        data-preview-mode={previewMode}
        style={
          {
            "--stage-aspect": String(outputSize.width / outputSize.height),
            ...layoutCssVariables(stageLayout),
          } as React.CSSProperties
        }
        onPointerDown={(event) => {
          if (!viewMenu) return;
          const target = event.target;
          if (!(target instanceof Node)) return;
          if (
            viewMenuRef.current?.contains(target) ||
            viewSettingsButtonRef.current?.contains(target)
          )
            return;
          setViewMenu(false);
        }}
        onKeyDown={(event) => {
          event.stopPropagation();
          if (event.key === "Escape") {
            event.preventDefault();
            if (storyboardChooserOpen) setStoryboardChooserOpen(false);
            else if (readLive().pendingPlacement) setPendingKind(null);
            else if (pendingCameraPresetRef.current)
              setPendingCameraPreset(null);
            else requestClose();
          }
          if (event.key === "Tab") {
            cycleTabFocus(event, consoleRef.current);
          }
        }}
      >
      {/* The 3D frame is the base layer; every panel floats above it. */}
      <div
        className="cw-stage-scene"
        ref={mount}
        role="img"
        aria-label={t("editors.stage.ui.stageAria")}
      />
      <div
        className="cw-stage-gizmo"
        role="group"
        aria-label={t("editors.stage.ui.gizmoModeAria")}
      >
        <button
          type="button"
          data-icon="↖"
          data-tool="select"
          title={t("editors.stage.ui.gizmoSelect")}
          aria-pressed={activeGizmo === "select"}
          onClick={() => setGizmo("select")}
        >
          <CanvasIcon name="cursor" />
          <span className="cw-stage-visually-hidden">{t("editors.stage.ui.gizmoSelect")}</span>
        </button>
        {(["translate", "rotate", "scale"] as const).map((axis) => (
          <button
            key={axis}
            data-icon={axis === "translate" ? "↔" : axis === "rotate" ? "⟳" : "↗"}
            data-tool={axis}
            title={t(
              axis === "translate"
                ? "editors.stage.ui.gizmoMove"
                : axis === "rotate"
                  ? "editors.stage.ui.gizmoRotate"
                  : "editors.stage.ui.gizmoScale",
            )}
            aria-pressed={activeGizmo === axis}
            onClick={() =>
              setGizmo(axis)
            }
          >
            <CanvasIcon name={axis === "translate" ? "swapHorizontal" : axis === "rotate" ? "rotate" : "expand"} />
            <span className="cw-stage-visually-hidden">{t(
              axis === "translate"
                ? "editors.stage.ui.gizmoMove"
                : axis === "rotate"
                  ? "editors.stage.ui.gizmoRotate"
                  : "editors.stage.ui.gizmoScale",
            )}</span>
          </button>
        ))}
        <button
          type="button"
          data-icon="⇩"
          data-tool="drop-ground"
          title={t("editors.stage.ui.gizmoDropGround")}
          aria-label={t("editors.stage.ui.gizmoDropGround")}
          disabled={!selected || !object || object.locked}
          onClick={dropSelectedToGround}
        >
          <CanvasIcon name="arrowDown" />
          <span className="cw-stage-visually-hidden">{t("editors.stage.ui.gizmoDropGround")}</span>
        </button>
        <div className="cw-stage-view-settings-anchor">
          <button
            ref={viewSettingsButtonRef}
            type="button"
            data-icon="◉"
            title={t("editors.stage.ui.viewSettings")}
            aria-label={t("editors.stage.ui.viewSettingsRail")}
            aria-expanded={viewMenu}
            onClick={() => toggleViewMenu()}
          >
            <CanvasIcon name="grid" />
            <span className="cw-stage-visually-hidden">{t("editors.stage.ui.viewSettings")}</span>
          </button>
          {viewMenu && (
            <div
              ref={viewMenuRef}
              className="cw-stage-viewmenu"
              role="dialog"
              aria-label={t("editors.stage.ui.viewSettings")}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  event.stopPropagation();
                  event.preventDefault();
                  setViewMenu(false);
                }
              }}
            >
              {(
                [
                  ["ground", "viewGround"],
                  ["grid", "viewGrid"],
                  ["motionPaths", "viewMotionPaths"],
                  ["objectNames", "viewObjectNames"],
                  ["heightGuides", "viewHeightGuides"],
                  ["aspectMask", "aspectMask"],
                  ["viewIndicator", "viewIndicator"],
                ] as const
              ).map(([flag, label]) => (
                <label key={flag}>
                  <input
                    type="checkbox"
                    checked={viewFlags[flag]}
                    onChange={(event) =>
                      setViewFlag(flag, event.target.checked)
                    }
                  />
                  {t(`editors.stage.ui.${label}` as never)}
                </label>
              ))}
            </div>
          )}
        </div>
        {object?.keyframes.length ? (
          <span className="cw-domain-note">
            {t("editors.stage.ui.gizmoAnimatedHint")}
          </span>
        ) : null}
      </div>
      {viewfinder && (
        <div className="cw-stage-fovbar">
          <label>
            {t("editors.stage.ui.viewfinderFov")}
            <input
              type="range"
              min={20}
              max={110}
              step={1}
              // Opens on the field of view of the camera the preview shows; a change
              // is committed to that same camera.
              defaultValue={sampleStageCamera(
                stage,
                sampled.cameraId,
                stagePreviewFrameTime(stage, previewSource, time),
                t,
              ).fov}
              onInput={(event) => {
                liveFov.current = Number(
                  (event.target as HTMLInputElement).value,
                );
              }}
              onPointerUp={commitLiveFov}
              onKeyUp={commitLiveFov}
            />
          </label>
        </div>
      )}
      {viewFlags.aspectMask && (
        <div className="cw-stage-mask" aria-hidden="true" />
      )}
      {selected && (
        <div className="cw-stage-actionbar" ref={actionBarRef}>
          <button
            onClick={duplicateObject}
          >
            {t("editors.stage.ui.duplicateObject")}
          </button>
          <button
            disabled={stage.objects.find((item) => item.id === selected)?.locked}
            onClick={removeObject}
          >
            {t("editors.stage.ui.deleteObject")}
          </button>
        </div>
      )}
      {pendingKind && (
        <div className="cw-stage-placehint" role="status">
          {t("editors.stage.ui.placeHint", {
            name: t(titles[pendingKind]),
          })}
        </div>
      )}
      {/* The camera-preview frame: a handle to move it, the preview-source selector
          while it is open, and a toggle to collapse it. The selector is the same
          element the inspector shows, so the preview has one choice to make. The
          stylesheet lays the frame out at --stage-pip-aspect, which follows what the
          preview shows; the stage's own --stage-aspect stays one value. */}
      <div
        ref={pipFrameRef}
        className={`cw-stage-pipframe${cameraPreview ? "" : " is-collapsed"}`}
        style={
          { "--stage-pip-aspect": String(previewAspectRatio) } as React.CSSProperties
        }
      >
        <div className="cw-stage-pip-controls">
          <button
            type="button"
            className="cw-stage-pip-drag"
            aria-label={t("editors.stage.ui.moveCameraPreview")}
            title={t("editors.stage.ui.moveCameraPreview")}
            disabled={renderProgress !== null}
            onPointerDown={(event) => {
              const frame = pipFrameRef.current;
              if (!frame || event.button !== 0 || pipDrag.current) return;
              event.preventDefault();
              event.currentTarget.setPointerCapture(event.pointerId);
              pipDrag.current = {
                pointerId: event.pointerId,
                x: event.clientX - frame.offsetLeft,
                y: event.clientY - frame.offsetTop,
              };
            }}
            onPointerMove={(event) => {
              const drag = pipDrag.current;
              const frame = pipFrameRef.current;
              if (!frame || drag?.pointerId !== event.pointerId) return;
              frame.style.setProperty("--stage-pip-x", `${event.clientX - drag.x}px`);
              frame.style.setProperty("--stage-pip-y", `${event.clientY - drag.y}px`);
            }}
            onLostPointerCapture={(event) => {
              if (pipDrag.current?.pointerId === event.pointerId) pipDrag.current = null;
            }}
            onKeyDown={(event) => {
              const frame = pipFrameRef.current;
              if (!frame) return;
              const x = event.key === "ArrowLeft" ? -8 : event.key === "ArrowRight" ? 8 : 0;
              const y = event.key === "ArrowUp" ? -8 : event.key === "ArrowDown" ? 8 : 0;
              if (!x && !y) return;
              event.preventDefault();
              event.stopPropagation();
              frame.style.setProperty("--stage-pip-x", `${frame.offsetLeft + x}px`);
              frame.style.setProperty("--stage-pip-y", `${frame.offsetTop + y}px`);
            }}
          >
            <span aria-hidden="true" />
          </button>
          {!cameraPreview && (
            <span className="cw-stage-pip-label">{t("editors.stage.ui.cameraPreview")}</span>
          )}
          {cameraPreview && previewSourceSelect}
          <button
            type="button"
            className="cw-stage-pip-toggle"
            aria-label={t("editors.stage.ui.cameraPreview")}
            aria-expanded={cameraPreview}
            title={t(cameraPreview
              ? "editors.stage.ui.collapseCameraPreview"
              : "editors.stage.ui.expandCameraPreview")}
            disabled={renderProgress !== null}
            onClick={() => toggleCameraPreview()}
          >
            <span aria-hidden="true" />
          </button>
        </div>
      </div>
      {drawerOpen && (
        <section
          className="cw-stage-drawer"
          aria-label={t("editors.stage.ui.shotMaterials")}
        >
          <header className="cw-stage-drawer-head">
            <h4>{t("editors.stage.ui.shotMaterials")}</h4>
            <span className="cw-stage-drawer-count">{stills.length}</span>
            <button
              aria-label={t("editors.stage.ui.closeDrawer")}
              onClick={() => setDrawerOpen(false)}
            >
              ×
            </button>
          </header>
          <div className="cw-stage-drawer-toolbar">
            <label>
              <input
                type="checkbox"
                disabled={!stills.length}
                checked={
                  !!stills.length && selectedStills.size === stills.length
                }
                onChange={(event) =>
                  setStillSelection(event.target.checked
                    ? stills.map((item) => item.id)
                    : [])
                }
              />
              {t("editors.stage.ui.selectAllStills")}
            </label>
            <span>
              {t("editors.stage.ui.selectedStillsCount", {
                count: selectedStills.size,
              })}
            </span>
          </div>
          <ul className="cw-stage-drawer-list">
            {stills.map((item, index) => {
              const src = item.capture ?? item.src;
              return (
                <li key={item.id}>
                  <div className="cw-stage-drawer-item">
                    <input
                      type="checkbox"
                      checked={selectedStills.has(item.id)}
                      onChange={() => toggleStill(item.id)}
                      aria-label={stillName(index)}
                    />
                    <button
                      className="cw-stage-drawer-preview"
                      onClick={() => setPreviewStillId(item.id)}
                      disabled={!src}
                      aria-label={t("editors.stage.ui.previewStill", {
                        name: stillName(index),
                      })}
                    >
                      {src ? (
                        <AssetMedia as="img" src={src} alt="" />
                      ) : (
                        <span className="cw-stage-drawer-missing">
                          {t("editors.stage.ui.stillMissing")}
                        </span>
                      )}
                      <span className="cw-stage-drawer-caption">
                        <span>{stillName(index)}</span>
                        <span>{stage.aspectRatio}</span>
                      </span>
                    </button>
                  </div>
                </li>
              );
            })}
            {!stills.length && (
              <li className="cw-stage-drawer-empty">
                {t("editors.stage.ui.stillEmpty")}
              </li>
            )}
          </ul>
          <footer className="cw-stage-drawer-actions">
            <button
              disabled={!selectedStills.size}
              onClick={deleteSelectedStills}
            >
              {t("editors.stage.ui.deleteSelectedStills")}
            </button>
            <button
              disabled={!selectedStills.size}
              onClick={() => void downloadSelectedStills()}
            >
              {t("editors.stage.ui.downloadSelectedStills")}
            </button>
            <button
              className="cw-stage-drawer-primary"
              disabled={!selectedStills.size}
              onClick={() => void addSelectedStillsToCanvas()}
            >
              {t("editors.stage.ui.addStillsToCanvas")}
            </button>
          </footer>
        </section>
      )}
      {renderProgress !== null && (
        <div className="cw-render-status" role="status">
          <progress value={renderProgress} max={1} />
          <span>
            {t("editors.stage.ui.renderProgress", {
              percent: Math.round(renderProgress * 100),
            })}
          </span>
          <button onClick={() => exporting.current?.abort()}>
            {t("editors.stage.ui.cancelRender")}
          </button>
        </div>
      )}
      <fieldset className="cw-stage-panels" disabled={renderProgress !== null}>
        <header className="cw-stage-topbar">
          <div className="cw-stage-identity">
            <h2 id={consoleId}>
              {t("editors.stage.ui.brand")}
            </h2>
          </div>
          <div className="cw-stage-toolbar">
            <button
              data-icon="?"
              title={t("editors.stage.ui.shortcuts")}
              aria-label={t("editors.stage.ui.shortcuts")}
              onClick={() => toggleHelp()}
            >
              <CanvasIcon name="help" />
              <span className="cw-stage-visually-hidden">{t("editors.stage.ui.shortcuts")}</span>
            </button>
            <button
              data-icon="↶"
              title={t("editors.stage.ui.undo")}
              aria-label={t("editors.stage.ui.undo")}
              disabled={movementConflict || conversionHistoryBusy || !draft.history.past.length || renderProgress !== null || storyboardAppending ||
                storyboardBusy}
              onClick={() => navigate("undo")}
            >
              <CanvasIcon name="undo" />
              <span className="cw-stage-visually-hidden">{t("editors.stage.ui.undo")}</span>
            </button>
            <button
              data-icon="↷"
              title={t("editors.stage.ui.redo")}
              aria-label={t("editors.stage.ui.redo")}
              disabled={movementConflict || conversionHistoryBusy || !draft.history.future.length || renderProgress !== null || storyboardAppending ||
                storyboardBusy}
              onClick={() => navigate("redo")}
            >
              <CanvasIcon name="redo" />
              <span className="cw-stage-visually-hidden">{t("editors.stage.ui.redo")}</span>
            </button>
            <button
              data-icon="⇩"
              title={t("editors.stage.ui.importJson")}
              aria-label={t("editors.stage.ui.importJson")}
              disabled={renderProgress !== null || storyboardAppending || storyboardEditPending}
              onClick={() => importInput.current?.click()}
            >
              <CanvasIcon name="download" />
              <span className="cw-stage-visually-hidden">{t("editors.stage.ui.importJson")}</span>
            </button>
            <button
              data-icon="⇧"
              title={t("editors.stage.ui.exportJson")}
              aria-label={t("editors.stage.ui.exportJson")}
              disabled={renderProgress !== null}
              onClick={downloadDraft}
            >
              <CanvasIcon name="upload" />
              <span className="cw-stage-visually-hidden">{t("editors.stage.ui.exportJson")}</span>
            </button>
            <span
              className={`cw-stage-chip${dirty ? " is-unsaved" : ""}`}
              aria-live="polite"
            >
              {t(dirty ? "editors.stage.ui.unsavedChip" : "editors.stage.ui.savedChip")}
            </span>
          </div>
          <div
            className="cw-stage-preview-mode"
            role="group"
            aria-label={t("editors.stage.ui.previewMode")}
          >
            <button
              type="button"
              aria-pressed={previewMode === "static"}
              disabled={movementDraft !== null}
              onClick={() => {
                setPreviewMode("static");
                setPlaying(false);
              }}
            >
              {t("editors.stage.ui.previewModeStatic")}
            </button>
            <button
              type="button"
              aria-pressed={previewMode === "dynamic"}
              onClick={() => {
                setPreviewMode("dynamic");
                setPlaying(false);
              }}
            >
              {t("editors.stage.ui.previewModeDynamic")}
            </button>
          </div>
          <button
            className="cw-stage-render-action"
            title={t("editors.stage.ui.renderMp4")}
            aria-label={t("editors.stage.ui.renderMp4")}
            disabled={!ready || renderProgress !== null || storyboardAppending || storyboardEditPending}
            onClick={openExport}
          >
            {t("editors.stage.ui.renderMp4")}
          </button>
          <button
            className="cw-stage-topbar-icon"
            title={t(stillSaving ? "editors.stage.ui.stillSaving" : "editors.stage.ui.screenshot")}
            aria-label={t("editors.stage.ui.screenshot")}
            disabled={!ready || stillSaving}
            onClick={() => void captureStill()}
          >
            <StageAssetTabIcon tab="cameras" />
          </button>
          <button
            className="cw-stage-topbar-icon"
            title={t("editors.stage.ui.shotMaterials") + (stills.length ? ` (${stills.length})` : "")}
            aria-label={t("editors.stage.ui.shotMaterials")}
            aria-expanded={drawerOpen}
            onClick={() => toggleDrawer()}
          >
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M5 2.5h7a1.5 1.5 0 0 1 1.5 1.5v7" />
              <rect x="2" y="5" width="9" height="8.5" rx="1.25" />
              <path d="m3.5 11.5 2.3-2.4 1.4 1.3 1.1-1 1.2 1.2M8.4 7.1h.01" />
            </svg>
          </button>
          <button
            data-icon="⌗"
            title={t("editors.stage.ui.viewfinder")}
            aria-label={t("editors.stage.ui.viewfinder")}
            aria-pressed={viewfinder}
            onClick={() => {
              if (!viewfinder) liveFov.current = null;
              toggleViewfinder();
            }}
          >
            <CanvasIcon name="expand" />
            <span className="cw-stage-visually-hidden">{t("editors.stage.ui.viewfinder")}</span>
          </button>
          <button
            data-icon="▣"
            title={t("editors.stage.ui.aspectMask")}
            aria-label={t("editors.stage.ui.aspectMask")}
            aria-pressed={viewFlags.aspectMask}
            onClick={() =>
              toggleViewFlag("aspectMask")
            }
          >
            <CanvasIcon name="crop" />
            <span className="cw-stage-visually-hidden">{t("editors.stage.ui.aspectMask")}</span>
          </button>
          <div className="cw-stage-topactions">
            <button onClick={requestClose}>
              {t("common.cancel")}
            </button>
            <button
              className="cw-domain-primary"
              disabled={movementConflict || conversionHistoryBusy || node.locked || renderProgress !== null || commit.saving || storyboardAppending || storyboardEditPending}
              onClick={() => commit.apply(applyEdits)}
            >
              {t("editors.modal.apply")}
            </button>
            <button
              onClick={requestClose}
              aria-label={t("editors.modal.closeAria")}
            >
              ×
            </button>
          </div>
        </header>
        {(movementConflict || commit.error || error) && (
          <div className={`cw-stage-error${movementConflict ? " is-recovery" : ""}`} role="alert">
            <p>{movementConflict ? t("cameraMove.appliedDraftRetained") : commit.error || error}</p>
            {movementConflict && <div className="cw-stage-recovery-actions">
              <button onClick={downloadDraft}>{t("cameraMove.downloadDraft")}</button>
              <button onClick={requestClose}>{t("cameraMove.inspectConfirmed")}</button>
            </div>}
          </div>
        )}
        {rendered && (
          <div className="cw-render-status" role="status">
            <span>
              {t("editors.stage.ui.renderDone", {
                width: renderedAt?.width ?? outputSize.width,
                height: renderedAt?.height ?? outputSize.height,
                fps: renderedAt?.fps ?? 30,
              })}
            </span>
            <button
              disabled={renderProgress !== null}
              onClick={() =>
                downloadFile(
                  rendered,
                  downloadFilename(
                    `${node.data.title}-${t("editors.stage.ui.previewSuffix")}`,
                    "video/mp4",
                  ),
                )
              }
            >
              {t("editors.stage.ui.downloadMp4")}
            </button>
            <button
              disabled={renderProgress !== null || node.locked || inserted}
              onClick={() => void insertRender()}
            >
              {inserted
                ? t("editors.stage.ui.addedToCanvas")
                : t("editors.stage.ui.addToCanvas")}
            </button>
          </div>
        )}
        <aside className="cw-stage-left">
          <StagePanelHeading icon={<CanvasIcon name="rail-stage" />}>
            {t("editors.stage.ui.assetLibrary")}
          </StagePanelHeading>
          <div className="cw-stage-tabs" role="tablist">
            {(["characters", "objects", "cameras", "background"] as const).map(
              (tab) => {
                const label = t(
                  `editors.stage.ui.tab${tab[0]!.toUpperCase()}${tab.slice(1)}` as never,
                );
                return (
                <button
                  key={tab}
                  role="tab"
                  aria-label={label}
                  title={label}
                  aria-selected={leftTab === tab}
                  onClick={() => {
                    setLeftTab(tab);
                    if (tab === "background") setSelected(null);
                  }}
                >
                  <span className="cw-stage-tab-icon" aria-hidden="true">
                    <StageAssetTabIcon tab={tab} />
                  </span>
                  <span className="cw-stage-visually-hidden">{label}</span>
                </button>
                );
              },
            )}
          </div>
          <StagePanelSearch
            className="cw-stage-asset-search"
            type="search"
            label={t("editors.stage.ui.assetSearchAria")}
            placeholder={t("editors.stage.ui.assetSearchPlaceholder")}
            value={assetQuery}
            onChange={setAssetQuery}
          />
          {(leftTab === "characters" || leftTab === "objects") && (
            <>
              <button
                className="cw-stage-import-button"
                onClick={() => {
                  setAssetRole(leftTab === "characters" ? "character" : "scene");
                  assetInput.current?.click();
                }}
              >
                + {t("editors.stage.ui.importAsset")}
              </button>
              {assetNotice && (
                <p className="cw-domain-note" role="status">
                  {assetNotice}
                </p>
              )}
              <div className="cw-stage-object-grid">
                {placementCards
                  .filter((item) =>
                    item.name.toLocaleLowerCase().includes(
                      assetQuery.trim().toLocaleLowerCase(),
                    ),
                  )
                  .map((item) => {
                    const sourceObjectId = stage.objects.some(
                      (candidate) => candidate.id === item.id,
                    )
                      ? item.id
                      : null;
                    const armed =
                      pendingKind === item.kind &&
                      pendingPlacementSourceId === sourceObjectId;
                    return (
                      <button
                        key={`${item.id}:placement`}
                        data-stage-placement-kind={item.kind}
                        aria-pressed={armed}
                        onClick={() =>
                          setPendingKind(
                            armed ? null : item.kind,
                            armed ? null : sourceObjectId,
                          )
                        }
                      >
                        <StageObjectPreview
                          object={item}
                          portrait={item.kind === "person"
                            ? builtinPlacementTemplates.get("person")?.thumbnailCapture
                            : undefined}
                        />
                        <span className="cw-stage-object-card-name">
                          <span
                            className="cw-stage-object-color"
                            style={{ background: item.color }}
                          />
                          {item.name}
                        </span>
                      </button>
                    );
                  })}
              </div>
              <p className="cw-domain-note" role="status">
                {t("editors.stage.ui.assetPlacementHint")}
              </p>
            </>
          )}
          {leftTab === "cameras" && (
            <>
              <h4>{t("cameraMove.placement")}</h4>
              <button type="button" className="cw-stage-from-view"
                disabled={!ready || viewfinder || !!movementDraft || renderProgress !== null}
                onClick={() => {
                  if (!runtime.current) return;
                  setPendingCameraPreset(null);
                  addCamera(directorView(runtime.current));
                }}>
                {t("editors.stage.ui.cameraFromView")}
              </button>
              {!hasSubjects && (
                <p className="cw-domain-note" role="status">
                  {t("editors.stage.ui.cameraPresetNeedsSubject")}
                </p>
              )}
              <div className="cw-stage-preset-grid" data-stage-preset="camera">
                {STAGE_CAMERA_PRESET_IDS.map(
                  (preset) => (
                    <button
                      key={preset}
                      aria-pressed={pendingCameraPreset === preset}
                      disabled={!hasSubjects}
                      onClick={() => armCameraPreset(preset)}
                    >
                      {t(`editors.stage.ui.preset.${preset}` as never)}
                    </button>
                  ),
                )}
              </div>
              <h4>{t("editors.stage.ui.cameraMoves")}</h4>
              <div className="cw-stage-preset-grid" data-stage-preset="moves">
                {CAMERA_MOVE_PRESETS.map(({id: preset}) => (
                  <button
                    key={preset}
                    onClick={() =>
                      openMovement(
                        "",
                        preset,
                      )
                    }
                  >
                    {t(`cameraMove.${preset}`)}
                  </button>
                ))}
              </div>
              <p className="cw-domain-note" role="status">
                {pendingCameraPreset
                  ? t("editors.stage.ui.cameraPresetPlacementHint")
                  : t("editors.stage.ui.cameraHint")}
              </p>
            </>
          )}
          {leftTab === "background" && (
            <div className="cw-stage-background-library">
              <div
                className="cw-stage-background-filters"
                role="group"
                aria-label={t("editors.stage.ui.backgroundFilters")}
              >
                {(["all", "panoramic", "flat"] as const).map((filter) => (
                  <button
                    key={filter}
                    type="button"
                    aria-pressed={backgroundFilter === filter}
                    onClick={() => setBackgroundFilter(filter)}
                  >
                    {t(`editors.stage.ui.backgroundFilter.${filter}` as never)}
                  </button>
                ))}
              </div>
              <section className="cw-stage-background-section">
                <h4>{t("editors.stage.ui.backgroundMine")}</h4>
                <button
                  type="button"
                  className="cw-stage-background-add"
                  disabled={backgroundImporting}
                  onClick={() => backgroundInput.current?.click()}
                >
                  <span aria-hidden="true">＋</span>
                  {backgroundImporting
                    ? t("editors.stage.ui.backgroundImporting")
                    : t("editors.stage.ui.backgroundAdd")}
                </button>
                {backgroundNotice && (
                  <p className="cw-stage-background-notice" role="status">
                    {backgroundNotice}
                  </p>
                )}
              </section>
              <section className="cw-stage-background-section is-canvas-images">
                <h4>{t("editors.stage.ui.backgroundCanvasImages")}</h4>
                {visibleBackgroundAssets.length ? (
                  <div className="cw-stage-background-grid">
                    {visibleBackgroundAssets.map((asset) => (
                      <button
                        key={asset.id}
                        type="button"
                        className="cw-stage-background-card"
                        aria-pressed={
                          stage.environment.backgroundAsset?.assetId === asset.id
                        }
                        onClick={() =>
                          edit((current) => ({
                            ...current,
                            environment: {
                              ...current.environment,
                              backgroundAsset: assetReference(asset),
                            },
                          }))
                        }
                      >
                        <StageBackgroundPreview
                          asset={asset}
                          resolveAssetUrl={resolveAssetUrl}
                        />
                        <span>{asset.name}</span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="cw-stage-background-empty">
                    <span className="cw-stage-background-empty-icon">
                      <StageBackgroundImageIcon />
                    </span>
                    <p>
                      {backgroundAssets.length
                        ? t("editors.stage.ui.backgroundNoMatches")
                        : t("editors.stage.ui.backgroundEmpty")}
                    </p>
                  </div>
                )}
              </section>
            </div>
          )}
        </aside>
        <StageLayoutResizer
          target="left"
          label={t("editors.stage.ui.leftPanelWidthAria")}
          range={resizeRange("left")}
          onBegin={beginLayoutResize}
          onMove={updateLayoutResize}
          onEnd={endLayoutResize}
          onNudge={nudgeLayoutResize}
        />
        <aside className="cw-stage-right">
              {sceneTree}
              <section className="cw-stage-inspector">
                <StagePanelHeading icon={<CanvasIcon name="settings" />}>
                  {t("editors.stage.ui.properties")}
                </StagePanelHeading>
                <div className="cw-stage-inspector-scroll">
              {object && (
                <section className="cw-stage-inspector-section">
                  <InspectorSection title={t("editors.stage.ui.transform")}>
                  {object.kind !== "person" && object.kind !== "gltf" && object.motionClips.length > 0 && (
                    <div role="alert">
                      <p>{t("editors.stage.error.jointMotionPerson")}</p>
                      <button type="button" disabled={object.locked} onClick={() => editObject({ motionClips: [] })}>
                        {t("editors.stage.ui.removeUnsupportedClips")}
                      </button>
                    </div>
                  )}
                  <div className="cw-stage-object-state">
                    <button type="button" disabled={object.locked}
                      aria-pressed={object.visible} onClick={() => editObject({ visible: !object.visible })}>
                      {t(object.visible ? "editors.stage.ui.hideObject" : "editors.stage.ui.showObject")}
                    </button>
                    <button type="button" disabled={commit.saving || !!node.locked || renderProgress !== null ||
                        conversionHistoryBusy || movementConflict || storyboardAppending || storyboardEditPending}
                      onClick={() => {
                        const persisted = committedBaseline.stage.objects.find((item) => item.id === object.id);
                        const toggle = (current: LocalStageDocument) => ({
                          ...current,
                          objects: current.objects.map((item) =>
                            item.id === object.id ? { ...item, locked: !item.locked } : item),
                        });
                        if (persisted?.locked && object.locked)
                          void commit.apply(() => onApply(toggle(draft.stage), stills));
                        else edit(toggle);
                      }}>
                      {t(!object.locked ? "editors.stage.ui.lockObject"
                        : committedBaseline.stage.objects.some((item) => item.id === object.id && item.locked)
                          ? "editors.stage.ui.unlockApply" : "editors.stage.ui.unlockObject")}
                    </button>
                  </div>
                  {!object.locked && (
                    <StageDragNumber
                      label={t("editors.stage.ui.opacity")}
                      ariaLabel={t("editors.stage.ui.opacity")}
                      value={object.opacity * 100} min={0} max={100} step={1} unit="%"
                      onDragStart={beginValueDrag} onDragCancel={cancelValueDrag}
                      onPreview={(value) => previewObject({ opacity: value / 100 })}
                      onCommit={(value) => commitValueEdit((current) =>
                        editStageObjectAt(current, object.id, readLive().time, { opacity: value / 100 }))}
                    />
                  )}
                  <InspectorPropertyList>
                    <InspectorPropertyRow label={t("editors.stage.ui.name")}>
                      <input
                        value={object.name}
                        onChange={(event) =>
                          editObject({ name: event.target.value })
                        }
                      />
                    </InspectorPropertyRow>
                    {object.kind !== "gltf" && (
                      <InspectorColorProperty label={t("editors.stage.ui.material")}
                        value={object.color}
                        onChange={(color) => editObject({ color })} />
                    )}
                  </InspectorPropertyList>
                  {object.kind === "gltf" && (
                    <p className="cw-domain-note" role="status">
                      {object.role === "character"
                        ? t("editors.stage.ui.assetCharacter")
                        : t("editors.stage.ui.assetScene")}
                      {" · "}
                      {object.hasAnimation
                        ? t("editors.stage.ui.assetImported", {
                            name: object.name,
                            animationCount: object.animationNames?.length ?? 0,
                          })
                        : t("editors.stage.ui.assetImportedStatic", {
                            name: object.name,
                          })}
                    </p>
                  )}
                  {(object.kind === "person" ||
                    (object.kind === "gltf" &&
                      object.role === "character" &&
                      object.hasAnimation)) && (
                    <InspectorSection
                      title={t("editors.stage.ui.motionClips")}
                    >
                      <div className="cw-stage-clips">
                        <button
                          disabled={object.locked}
                          onClick={() => {
                            if (!object) return;
                            edit((current) =>
                              editStageObjectMotionAt(
                                current,
                                object.id,
                                readLive().time,
                                { preset: "walk", speed: 1, amount: 1 },
                              ),
                            );
                          }}
                        >
                          {t("editors.stage.ui.addMotion")}
                        </button>
                        <p className="cw-domain-note">
                          {t("editors.stage.ui.motionHint")}
                        </p>
                        {object.motionClips.map((clip, index) => (
                          <InspectorSection
                            key={clip.id}
                            title={t("editors.stage.ui.motion", {
                              number: index + 1,
                            })}
                          >
                            <div className="cw-stage-clip">
                              <label>
                                {t("editors.stage.ui.motion", {
                                  number: index + 1,
                                })}
                                <select
                                  aria-label={t(
                                    "editors.stage.ui.motionAria",
                                    { number: index + 1 },
                                  )}
                                  value={clip.motion.preset}
                                  onChange={(event) =>
                                    updateClip(clip.id, {
                                      motion: {
                                        ...clip.motion,
                                        preset: event.target
                                          .value as keyof typeof STAGE_MOTIONS,
                                      },
                                    })
                                  }
                                >
                                  {Object.entries(STAGE_MOTIONS).map(
                                    ([id, label]) => (
                                      <option key={id} value={id}>
                                        {t(label)}
                                      </option>
                                    ),
                                  )}
                                </select>
                              </label>
                              <StageDragNumber
                                label={t("editors.stage.ui.startSeconds")}
                                ariaLabel={t(
                                  "editors.stage.ui.motionStartAria",
                                  { number: index + 1 },
                                )}
                                value={clip.start}
                                min={0}
                                max={clipLimits(clip, index).start}
                                step={stageNumberStep}
                                formatValue={formatStageNumber}
                                onDragStart={beginValueDrag}
                                onDragCancel={cancelValueDrag}
                                onPreview={(start) =>
                                  previewClip(clip.id, { start })
                                }
                                onCommit={(start) =>
                                  commitClip(clip.id, { start })
                                }
                              />
                              <StageDragNumber
                                label={t("editors.stage.ui.durationSeconds")}
                                ariaLabel={t(
                                  "editors.stage.ui.motionDurationAria",
                                  { number: index + 1 },
                                )}
                                value={clip.duration}
                                min={0.1}
                                max={clipLimits(clip, index).duration}
                                step={stageNumberStep}
                                formatValue={formatStageNumber}
                                onDragStart={beginValueDrag}
                                onDragCancel={cancelValueDrag}
                                onPreview={(duration) =>
                                  previewClip(clip.id, { duration })
                                }
                                onCommit={(duration) =>
                                  commitClip(clip.id, { duration })
                                }
                              />
                              <StageDragNumber
                                label={t("editors.stage.ui.speed")}
                                ariaLabel={t(
                                  "editors.stage.ui.motionSpeedAria",
                                  { number: index + 1 },
                                )}
                                value={clip.motion.speed}
                                min={stageMotionSpeedMin}
                                max={stageMotionSpeedMax}
                                step={stageNumberStep}
                                formatValue={formatStageNumber}
                                onDragStart={beginValueDrag}
                                onDragCancel={cancelValueDrag}
                                onPreview={(speed) =>
                                  previewClip(clip.id, {
                                    motion: { ...clip.motion, speed },
                                  })
                                }
                                onCommit={(speed) =>
                                  commitClip(clip.id, {
                                    motion: { ...clip.motion, speed },
                                  })
                                }
                              />
                              <StageDragNumber
                                label={t("editors.stage.ui.amplitude")}
                                ariaLabel={t(
                                  "editors.stage.ui.motionAmplitudeAria",
                                  { number: index + 1 },
                                )}
                                value={clip.motion.amount}
                                min={0}
                                max={1}
                                step={stageNumberStep}
                                formatValue={formatStageNumber}
                                onDragStart={beginValueDrag}
                                onDragCancel={cancelValueDrag}
                                onPreview={(amount) =>
                                  previewClip(clip.id, {
                                    motion: { ...clip.motion, amount },
                                  })
                                }
                                onCommit={(amount) =>
                                  commitClip(clip.id, {
                                    motion: { ...clip.motion, amount },
                                  })
                                }
                              />
                              <button
                                onClick={() => {
                                  setPlaying(false);
                                  setTime(clip.start);
                                }}
                              >
                                {t("editors.stage.ui.locate")}
                              </button>
                              <button
                                onClick={() =>
                                  editObject({
                                    motionClips: object.motionClips.filter(
                                      (item) => item.id !== clip.id,
                                    ),
                                  })
                                }
                              >
                                {t("editors.stage.ui.deleteMotion", {
                                  number: index + 1,
                                })}
                              </button>
                            </div>
                          </InspectorSection>
                        ))}
                      </div>
                    </InspectorSection>
                  )}
                  <VectorFields
                    label={t("editors.stage.ui.position")}
                    value={object.position}
                    unit={t("editors.stage.ui.unit.metres")}
                    onChange={(position) => editObject({ position })}
                    onPreviewChange={(position) => previewObject({ position })}
                    onDragStart={beginValueDrag}
                    onDragCancel={cancelValueDrag}
                  />
                  <VectorFields
                    label={t("editors.stage.ui.rotation")}
                    value={object.rotation}
                    rotation
                    unit={t("editors.stage.ui.unit.degrees")}
                    onChange={(rotation) => editObject({ rotation })}
                    onPreviewChange={(rotation) => previewObject({ rotation })}
                    onDragStart={beginValueDrag}
                    onDragCancel={cancelValueDrag}
                  />
                  <VectorFields
                    label={t("editors.stage.ui.scale")}
                    value={object.scale}
                    min={stageScaleMin}
                    onChange={(scale) => editObject({ scale })}
                    onPreviewChange={(scale) => previewObject({ scale })}
                    onDragStart={beginValueDrag}
                    onDragCancel={cancelValueDrag}
                  />
                  <button
                    onClick={removeObject}
                  >
                    {t("editors.stage.ui.deleteObject")}
                  </button>
                  </InspectorSection>
                </section>
              )}
              {/* The preview source is a view choice rather than a property of the
                  selected subject or camera, so it stays reachable either way. */}
              <section className="cw-stage-inspector-section">
              <InspectorPropertyList>
              <InspectorPropertyRow label={t("editors.stage.ui.source")}>
                {previewSourceSelect}
              </InspectorPropertyRow>
              </InspectorPropertyList>
              </section>
              {selectedCamera && cameraValue && (
              <section className="cw-stage-inspector-section">
              <InspectorSection
                title={
                  t("editors.stage.ui.cameraLabel") + " " + selectedCamera.name
                }
              >
              <InspectorPropertyList>
              <InspectorPropertyRow label={t("editors.stage.ui.editCamera")}>
                <select
                  aria-label={t("editors.stage.ui.editCamera")}
                  value={selectedCamera.id}
                  // Which camera the inspector edits is a selection and nothing else: it
                  // writes no document, and it does not choose what the preview shows.
                  onChange={(event) => setSelectedCamera(event.target.value)}
                >
                  {stage.cameras.map((camera) => (
                    <option value={camera.id} key={camera.id}>
                      {camera.name}
                    </option>
                  ))}
                </select>
              </InspectorPropertyRow>
              <InspectorPropertyRow label={t("editors.stage.ui.cameraNameAria")}>
                <input
                  aria-label={t("editors.stage.ui.cameraNameAria")}
                  value={selectedCamera.name}
                  onChange={(event) =>
                    edit((current) => ({
                      ...current,
                      cameras: current.cameras.map((camera) =>
                        camera.id === selectedCamera.id
                          ? { ...camera, name: event.target.value }
                          : camera,
                      ),
                    }))
                  }
                />
              </InspectorPropertyRow>
              </InspectorPropertyList>
              <div className="cw-stage-camera-actions">
                <button
                  disabled={
                    stage.cameras.length <= 1 ||
                    storyboardBusy || storyboardAppending || commit.saving ||
                    renderProgress !== null
                  }
                  title={stage.cameras.length === 1 ? t("editors.stage.ui.keepCamera") : undefined}
                  onClick={removeCamera}
                >
                  {t("editors.stage.ui.deleteCamera")}
                </button>
              </div>
              <InspectorPropertyList>
              <InspectorPropertyRow label={t("editors.stage.ui.outputAspect")}>
                <select
                  aria-label={t("editors.stage.ui.outputAspectAria")}
                  value={stage.aspectRatio}
                  onChange={(event) =>
                    edit((current) => ({
                      ...current,
                      aspectRatio: event.target
                        .value as LocalStageDocument["aspectRatio"],
                    }))
                  }
                >
                  {STAGE_RATIOS.map((ratio) => (
                    <option key={ratio} value={ratio}>
                      {ratio}
                    </option>
                  ))}
                </select>
              </InspectorPropertyRow>
              </InspectorPropertyList>
              {previewMode === "dynamic" && (
                <details className="cw-stage-record-path">
                  <summary><CanvasIcon name="chevronRight" size={12} />{t("editors.stage.ui.recordPath")}</summary>
                  <StagePathEditor key={selectedCamera.id} stage={stage} camera={selectedCamera} time={time} edit={edit}
                    disabled={!ready || viewfinder || !!movementDraft || renderProgress !== null || playing}
                    record={mode => {
                      if (!runtime.current) return;
                      const view = directorView(runtime.current);
                      edit(current => recordStageCameraPathPoint(current, selectedCamera.id, readLive().time, view, mode));
                    }} />
                </details>
              )}
              <VectorFields
                label={t("editors.stage.ui.cameraShort")}
                value={cameraValue.position}
                unit={t("editors.stage.ui.unit.metres")}
                onChange={(position) => editCamera({ position })}
                onPreviewChange={(position) => previewCamera({ position })}
                onDragStart={beginValueDrag}
                onDragCancel={cancelValueDrag}
              />
              <VectorFields
                label={t("editors.stage.ui.target")}
                value={cameraValue.target}
                unit={t("editors.stage.ui.unit.metres")}
                onChange={(target) => editCamera({ target })}
                onPreviewChange={(target) => previewCamera({ target })}
                onDragStart={beginValueDrag}
                onDragCancel={cancelValueDrag}
              />
              {/* The title keeps the note on the convention; the row names the
                  value, which a unit of its own follows. */}
              <InspectorSection title={t("editors.stage.ui.focal")}>
                <StageDragNumber
                  label={t("editors.stage.ui.focalLabel")}
                  ariaLabel={t("editors.stage.ui.focalLabel")}
                  value={Number(focalLength(cameraValue.fov).toFixed(2))}
                  step={stageNumberStep}
                  min={stageFocalMin}
                  max={stageFocalMax}
                  formatValue={formatStageNumber}
                  unit={t("editors.stage.ui.unit.millimetres")}
                  onDragStart={beginValueDrag}
                  onDragCancel={cancelValueDrag}
                  onPreview={(focal) =>
                    previewCamera({ fov: fovFromFocal(focal) })
                  }
                  onCommit={(focal) =>
                    commitCamera({ fov: fovFromFocal(focal) })
                  }
                />
              </InspectorSection>
              {/* The title carries the live angle for while the section is
                  folded; the field carries it once, beside its unit. */}
              <InspectorSection
                title={t("editors.stage.ui.verticalFov", {
                  value: formatStageNumber(cameraValue.fov),
                })}
              >
                <StageDragNumber
                  label={t("editors.stage.ui.verticalFovLabel")}
                  ariaLabel={t("editors.stage.ui.verticalFovLabel")}
                  value={cameraValue.fov}
                  min={stageFovMin}
                  max={stageFovMax}
                  step={stageNumberStep}
                  formatValue={formatStageNumber}
                  unit={t("editors.stage.ui.unit.degrees")}
                  onDragStart={beginValueDrag}
                  onDragCancel={cancelValueDrag}
                  onPreview={(fov) => previewCamera({ fov })}
                  onCommit={(fov) => commitCamera({ fov })}
                />
              </InspectorSection>
              <InspectorSection title={t("editors.stage.ui.rollLabel")}>
                <StageDragNumber
                  label={t("editors.stage.ui.rollLabel")}
                  ariaLabel={t("editors.stage.ui.rollLabel")}
                  value={THREE.MathUtils.radToDeg(cameraValue.roll ?? 0)}
                  min={-180}
                  max={180}
                  step={stageNumberStep}
                  formatValue={formatStageNumber}
                  unit={t("editors.stage.ui.unit.degrees")}
                  onDragStart={beginValueDrag}
                  onDragCancel={cancelValueDrag}
                  onPreview={(roll) =>
                    previewCamera({ roll: THREE.MathUtils.degToRad(roll) })
                  }
                  onCommit={(roll) =>
                    commitCamera({ roll: THREE.MathUtils.degToRad(roll) })
                  }
                />
              </InspectorSection>
              <button onClick={() => {
                  editCamera(defaultStageCamera());
                }}
              >
                {t("editors.stage.ui.resetCamera")}
              </button>
              </InspectorSection>
              </section>
              )}
              {!object && !selectedCamera && (
                <section
                  className="cw-stage-inspector-section"
                  data-testid="director-stage-environment-inspector"
                >
                  <StageEnvironmentControls
                    stage={stage}
                    backgroundAssets={backgroundAssets}
                    includeBackgroundAsset
                    onApplyPreset={applyEnvironmentPreset}
                    onEdit={commitValueEdit}
                    onPreview={previewValueEdit}
                    onValueDragStart={beginValueDrag}
                    onValueDragCancel={cancelValueDrag}
                  />
                </section>
              )}
            </div>
          </section>
        </aside>
        <StageLayoutResizer
          target="right"
          label={t("editors.stage.ui.rightPanelWidthAria")}
          range={resizeRange("right")}
          onBegin={beginLayoutResize}
          onMove={updateLayoutResize}
          onEnd={endLayoutResize}
          onNudge={nudgeLayoutResize}
        />
        {previewMode === "dynamic" && (
          <footer className="cw-stage-bottom">
          <StageLayoutResizer
            target="timeline"
            label={t("editors.stage.ui.timelineHeightAria")}
            range={resizeRange("timeline")}
            onBegin={beginLayoutResize}
            onMove={updateLayoutResize}
            onEnd={endLayoutResize}
            onNudge={nudgeLayoutResize}
          />
          <div className="cw-stage-timeline-shell">
          <div className="cw-stage-transport">
            <strong className="cw-stage-timeline-title">
              <span aria-hidden="true">▦</span>
              {t("editors.stage.ui.timelineTitle")}
            </strong>
            {!movementDraft && <button
              className="cw-stage-transport-play"
              disabled={!ready}
              aria-label={playing ? t("editors.stage.ui.pause") : t("editors.stage.ui.playAction")}
              title={playing ? t("editors.stage.ui.pause") : t("editors.stage.ui.playAction")}
              onClick={() => {
                setPreviewMode("dynamic");
                if (time >= stage.duration) setTime(0);
                setPlaying((current) => !current);
              }}
            >
              <span aria-hidden="true">{playing ? "Ⅱ" : "▶"}</span>
            </button>}
            <output>
              {t("editors.stage.ui.time", {
                time: timelineTime.toFixed(2),
                duration: stage.duration.toFixed(2),
              })}
            </output>
            <span className="cw-stage-transport-spacer" />
            <span className="cw-stage-transport-meta">
              {t("timeline.player.fps")} <b>{stage.fps}</b>
              <span className="cw-stage-unit">{t("editors.stage.ui.unit.fps")}</span>
            </span>
            <label className="cw-stage-duration-control">
              {t("editors.stage.ui.totalDuration")}
              <input
                aria-label={t("editors.stage.ui.stageDurationAria")}
                type="number"
                min={0.001}
                step="any"
                disabled={storyboardBusy ||
                  storyboardAppending || commit.saving}
                value={durationInput ?? stage.duration}
                onChange={(event) => setDurationInput(event.target.value)}
                onBlur={(event) => {
                  const duration = event.currentTarget.valueAsNumber;
                  setDurationInput(null);
                  if (Number.isFinite(duration) && duration > 0 && duration !== draft.stage.duration) {
                    void commitStoryboardEdit({ type: "setDuration", duration }, undefined, draft.stage.shots);
                  }
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") event.currentTarget.blur();
                }}
              />
              <span className="cw-stage-unit">{t("editors.stage.ui.unit.seconds")}</span>
            </label>
            {durationNotice && <output role="status">{durationNotice}</output>}
            <button
              className="cw-stage-record-keyframe"
              onClick={captureKeyframe}
              disabled={!ready}
              aria-label={t("editors.stage.ui.recordKeyframe")}
              title={t("editors.stage.ui.recordKeyframe")}
            >
              <span aria-hidden="true">◆</span>
            </button>
          </div>
          {!movementDraft && <ControlSlider
            className="cw-stage-playhead-slider"
            aria-label={t("editors.stage.ui.playheadAria")}
            min={0}
            max={stage.duration}
            step={1 / stage.fps}
            value={Math.min(time, stage.duration)}
            onChange={(event) => {
              setPlayhead(Number(event.target.value));
            }}
          />}
          <section
            className="cw-stage-track-surface"
            aria-label={t("editors.stage.ui.timelineAria")}
            data-testid="director-stage-timeline"
            style={
              {
                flexBasis: timelineTrackSurfaceHeight,
                height: timelineTrackSurfaceHeight,
                "--stage-storyboard-row-height": `${STAGE_TIMELINE_STORYBOARD_ROW_HEIGHT}px`,
              } as React.CSSProperties
            }
            onClick={(event) => {
              if (event.target !== event.currentTarget) return;
              setPlayheadFromTimelineX(event.clientX, event.currentTarget);
            }}
          >
            <div className="cw-stage-track-ruler">
              <span className="cw-stage-track-ruler-caption">
                {t("editors.stage.ui.timelineCurrentTime")}
              </span>
              <div className="cw-stage-track-ruler-scale">
                {timelineRuler.ticks.map((tick, index) => {
                  const isStart = index === 0;
                  const isEnd = index === timelineRuler.ticks.length - 1;
                  const precision =
                    timelineRuler.majorStep < 1 || tick.time % 1 !== 0 ? 1 : 0;
                  return (
                    <span
                      className={`cw-stage-track-ruler-tick is-${tick.kind}${
                        isStart ? " is-start" : ""
                      }${isEnd ? " is-end" : ""}`}
                      data-tick-kind={tick.kind}
                      key={`${tick.kind}:${tick.time}`}
                      style={{ left: `${(tick.time / timelineDuration) * 100}%` }}
                    >
                      {tick.kind === "major" && (
                        <span className="cw-stage-track-ruler-label">
                          {t("editors.stage.ui.timelineTime", {
                            time: tick.time.toFixed(precision),
                          })}
                        </span>
                      )}
                    </span>
                  );
                })}
                <span
                  className="cw-stage-track-ruler-hit"
                  data-testid="director-stage-ruler-playhead"
                  title={t("editors.stage.ui.timelinePlayheadAria", {
                    time: timelineTime.toFixed(2),
                  })}
                  style={{ left: `${timelineProgress * 100}%` }}
                  onPointerDown={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    timelineRulerDrag.current = event.pointerId;
                    event.currentTarget.setPointerCapture(event.pointerId);
                    if (event.currentTarget.parentElement)
                      setPlayheadFromTimelineX(
                        event.clientX,
                        event.currentTarget.parentElement,
                      );
                  }}
                  onPointerMove={(event) => {
                    if (
                      timelineRulerDrag.current !== event.pointerId ||
                      !event.currentTarget.parentElement
                    ) return;
                    setPlayheadFromTimelineX(
                      event.clientX,
                      event.currentTarget.parentElement,
                    );
                  }}
                  onPointerUp={(event) => {
                    if (timelineRulerDrag.current === event.pointerId)
                      timelineRulerDrag.current = null;
                    event.currentTarget.releasePointerCapture(event.pointerId);
                  }}
                  onPointerCancel={(event) => {
                    if (timelineRulerDrag.current === event.pointerId)
                      timelineRulerDrag.current = null;
                  }}
                />
              </div>
            </div>
            <div className="cw-stage-track-grid" aria-hidden="true">
              {timelineRuler.ticks.map((tick) => (
                <span
                  className={`cw-stage-track-grid-line is-${tick.kind}`}
                  data-grid-kind={tick.kind}
                  key={`grid:${tick.kind}:${tick.time}`}
                  style={{ left: `${(tick.time / timelineDuration) * 100}%` }}
                />
              ))}
            </div>
            {movementDraft && <div className="cw-stage-track-row" data-track-kind="camera-move-draft" hidden={movementPreview.step !== 2}>
              <div className="cw-stage-track-label">{t("cameraMove.title")}</div>
              <div ref={setMovementTimelineContainer} className="cw-stage-move-timeline-slot" />
            </div>}
            {timelineGroups.map((group) => {
              const expanded = isTimelineGroupExpanded(group.id);
              const groupLabel = timelineTrackGroupLabel(group);
              return (
                <Fragment key={group.id}>
                <div
                  className="cw-stage-track-group-row"
                  data-track-group-kind={group.kind}
                  {...(group.kind === "shots"
                    ? {}
                    : { "data-source-id": group.sourceId })}
                >
                  <button
                    className="cw-stage-track-group-toggle"
                    type="button"
                    aria-expanded={expanded}
                    aria-label={t(
                      expanded
                        ? "editors.stage.ui.timelineCollapseGroup"
                        : "editors.stage.ui.timelineExpandGroup",
                      { label: groupLabel },
                    )}
                    onClick={() => toggleTimelineGroup(group.id)}
                  >
                    <span
                      className="cw-stage-track-group-chevron"
                      data-expanded={expanded}
                      aria-hidden="true"
                    />
                    <span
                      className={`cw-stage-track-group-icon is-${group.kind}`}
                      aria-hidden="true"
                    >
                      {group.kind === "camera" ? "◉" : group.kind === "object" ? "●" : "▤"}
                    </span>
                    <span className="cw-stage-track-group-label">{groupLabel}</span>
                  </button>
                  <div className="cw-stage-track-group-lane" aria-hidden="true" />
                </div>
                {expanded && group.kind === "camera" && (
                  <div
                    className="cw-stage-track-row"
                    data-track-kind="camera-moves"
                    data-source-id={group.sourceId}
                  >
                    <div className="cw-stage-track-label">
                      {t("cameraMove.title")}
                    </div>
                    <StageCameraMoveTrack
                      camera={stage.cameras.find((camera) => camera.id === group.sourceId)!}
                      shots={stage.shots}
                      duration={timelineDuration}
                      fps={stage.fps}
                      editable={renderProgress === null && !storyboardAppending && !storyboardEditPending}
                      onEdit={(clip) => openMovement(group.sourceId, clip.presetId, clip)}
                      onError={setError}
                      onCommit={async (clip) => {
                        const camera = draft.stage.cameras.find((camera) => camera.id === group.sourceId)!;
                        await persistMovement(camera.id, (camera.moveClips ?? []).map((old) => old.id === clip.id ? clip : old));
                      }}
                    />
                  </div>
                )}
                {expanded && group.tracks.map((track) => {
                  const intervals = stageTimelineIntervals(track);
                  const hasKeyframeAtPlayhead = track.points.some(
                    (point) =>
                      point.kind === "keyframe" && point.time <= stage.duration &&
                      stageTimeToFrame(stage, point.time) ===
                        stageTimeToFrame(stage, time),
                  );
                  return (
                    <div
                      className="cw-stage-track-row"
                      data-track-kind={track.kind}
                      {...(track.sourceId ? { "data-source-id": track.sourceId } : {})}
                      key={track.id}
                    >
                      <div
                        className="cw-stage-track-label"
                        title={timelineTrackLabel(track)}
                      >
                        <span className="cw-stage-track-label-text">
                          {timelineTrackChildLabel(track)}
                        </span>
                        {track.kind === "shots" && (
                          <>
                            <button
                              ref={storyboardAddRef}
                              className="cw-stage-storyboard-add"
                              type="button"
                              disabled={
                                !storyboard.canAppend ||
                                renderProgress !== null ||
                                storyboardAppending ||
                                storyboardBusy ||
                                commit.saving
                              }
                              aria-haspopup="dialog"
                              aria-expanded={storyboardChooserOpen}
                              aria-controls={
                                storyboardChooserOpen
                                  ? storyboardChooserId
                                  : undefined
                              }
                              aria-label={t("editors.stage.ui.storyboardAdd")}
                              aria-describedby={
                                storyboardAddReason ? storyboardReasonId : undefined
                              }
                              title={
                                storyboardAddReason ??
                                t("editors.stage.ui.storyboardAdd")
                              }
                              onClick={(event) => {
                                event.stopPropagation();
                                setStoryboardChooserOpen((open) => !open);
                              }}
                            >
                              <span
                                className="cw-stage-storyboard-add-glyph"
                                aria-hidden="true"
                              />
                            </button>
                            {storyboardAddReason && (
                              <span
                                id={storyboardReasonId}
                                className="cw-stage-visually-hidden"
                              >
                                {storyboardAddReason}
                              </span>
                            )}
                          </>
                        )}
                        {track.kind !== "shots" && track.channel !== "motion" && (
                          <button
                            className="cw-stage-track-add"
                            type="button"
                            aria-pressed={hasKeyframeAtPlayhead}
                            aria-label={t("editors.stage.ui.addTrackKeyframe", {
                              label: timelineTrackLabel(track),
                              time: time.toFixed(2),
                            })}
                            title={t("editors.stage.ui.addTrackKeyframe", {
                              label: timelineTrackLabel(track),
                              time: time.toFixed(2),
                            })}
                            onClick={(event) => {
                              event.stopPropagation();
                              addTimelineKeyframe(track);
                            }}
                          >
                            <span
                              className={`cw-stage-track-add-glyph${
                                hasKeyframeAtPlayhead ? " is-set" : ""
                              }`}
                              aria-hidden="true"
                            />
                          </button>
                        )}
                      </div>
                      <div
                        className="cw-stage-track-lane"
                        role="presentation"
                        onClick={(event) => {
                          setPlayheadFromTimelineX(event.clientX, event.currentTarget);
                        }}
                      >
                        {track.kind === "shots" && (
                          <StageStoryboardTrack
                            stage={stage}
                            sceneRevision={sceneRevision}
                            blocks={intervals as readonly StageTimelineStoryboardInterval[]}
                            duration={timelineDuration}
                            selectedBlockId={selectedStoryboardBlockId}
                            activeBlockId={activeStoryboardBlockId}
                            onSelect={selectStoryboardBlock}
                            displayedShots={storyboardPreview}
                            editable={!storyboardAppending &&
                              !storyboardEditPending && !commit.saving && (!storyboard.cannotAppendReason || storyboard.cannotAppendReason === "storyboard_exhausted") &&
                              renderProgress === null}
                            onDraggingChange={dragStoryboard}
                            onPreview={previewStoryboard}
                            onCommit={commitStoryboardEdit}
                            thumbnail={photographStoryboardBlock}
                            thumbnailReady={ready}
                          />
                        )}
                        {track.kind !== "shots" &&
                          intervals.filter((interval) => interval.start.time < stage.duration).map((interval) => (
                            <button
                              className="cw-stage-track-interval"
                              data-testid="director-stage-track-interval"
                              disabled={track.kind === "object-channel" && stage.objects.find((item) => item.id === track.sourceId)?.locked}
                              key={interval.id}
                              type="button"
                              style={{
                                left: `${(interval.start.time / timelineDuration) * 100}%`,
                                width: `${((Math.min(interval.end.time, stage.duration) - interval.start.time) / timelineDuration) * 100}%`,
                              }}
                              title={t("editors.stage.ui.timelineIntervalAria", {
                                label: timelineTrackLabel(track),
                                start: interval.start.time.toFixed(2),
                                end: interval.end.time.toFixed(2),
                              })}
                              aria-label={t("editors.stage.ui.timelineIntervalAria", {
                                label: timelineTrackLabel(track),
                                start: interval.start.time.toFixed(2),
                                end: interval.end.time.toFixed(2),
                              })}
                              aria-pressed={selectedTimelineInterval?.id === interval.id}
                              onClick={(event) => {
                                event.stopPropagation();
                                const intervalBounds = event.currentTarget.getBoundingClientRect();
                                setSelectedTimelinePoint(null);
                                setSelectedTimelineInterval({
                                  id: interval.id,
                                  trackId: track.id,
                                  startPointId: interval.start.id,
                                  endPointId: interval.end.id,
                                  anchorLeft: Math.max(
                                    164,
                                    Math.min(window.innerWidth - 164, intervalBounds.left + intervalBounds.width / 2),
                                  ),
                                  anchorBottom: window.innerHeight - intervalBounds.top + 8,
                                });
                              }}
                            >
                              {selectedTimelineInterval?.id === interval.id && (
                                <span className="cw-stage-track-interval-curve" aria-hidden="true">⌁</span>
                              )}
                            </button>
                          ))}
                        {/* A Storyboard block is one target across its whole box and
                         * the block on its own says where it ends. The track's boundary
                         * points are drawn on every other lane; here each would sit on
                         * a block's edge, over the playhead's ring, and take the clicks
                         * of the block it belongs to. */}
                        {track.kind !== "shots" &&
                          track.points.filter((point) => point.time <= stage.duration).map((point) => (
                            <Fragment key={point.id}>
                            <button
                              className={`cw-stage-track-point is-${point.kind}`}
                              type="button"
                              style={{ left: `${(point.time / timelineDuration) * 100}%` }}
                              title={t("editors.stage.ui.timelinePointAria", {
                                label: timelineTrackLabel(track),
                                time: point.time.toFixed(2),
                              })}
                              aria-label={t("editors.stage.ui.timelinePointAria", {
                                label: timelineTrackLabel(track),
                                time: point.time.toFixed(2),
                              })}
                              aria-pressed={selectedTimelinePoint?.trackId === track.id && selectedTimelinePoint?.pointId === point.id}
                              onClick={(event) => {
                                event.stopPropagation();
                                setSelectedTimelineInterval(null);
                                setSelectedTimelinePoint({ trackId: track.id, pointId: point.id });
                                setPlayhead(point.time);
                              }}
                            />
                            {selectedTimelinePoint?.trackId === track.id && selectedTimelinePoint?.pointId === point.id && (
                              <button
                                className="cw-stage-track-point-delete"
                                type="button"
                                style={{ left: `calc(${(point.time / timelineDuration) * 100}% + 9px)` }}
                                aria-label={t("editors.stage.ui.deleteTrackKeyframe", {
                                  label: timelineTrackLabel(track),
                                  time: point.time.toFixed(2),
                                })}
                                onClick={(event) => {
                                  event.stopPropagation();
                                  removeTimelineKeyframe(track, point.id);
                                }}
                              >
                                ×
                              </button>
                            )}
                            </Fragment>
                          ))}
                      </div>
                    </div>
                  );
                })}
              </Fragment>
              );
            })}
            <span className="cw-stage-track-playhead-lane" aria-hidden="true">
              <span
                className="cw-stage-track-playhead"
                style={{ left: `${timelineProgress * 100}%` }}
              />
            </span>
          </section>
          {storyboardChooserOpen && (
            <StageStoryboardChooser
              id={storyboardChooserId}
              anchor={storyboardAddRef}
              cameras={stage.cameras}
              onSelect={appendStoryboardCamera}
              onClose={() => setStoryboardChooserOpen(false)}
            />
          )}
          {selectedTimelineInterval && selectedIntervalTarget && selectedIntervalTrack && selectedInterval && selectedTransition && (
            <section
              className="cw-stage-transition-editor"
              data-testid="director-stage-transition-editor"
              role="dialog"
              aria-label={t("editors.stage.ui.transitionEditorAria", { label: timelineTrackLabel(selectedIntervalTrack) })}
              style={{ left: selectedTimelineInterval.anchorLeft, bottom: selectedTimelineInterval.anchorBottom }}
            >
              <header>
                <div>
                  <strong>{t("editors.stage.ui.transitionEditorTitle", {
                    label: timelineTrackLabel(selectedIntervalTrack),
                    start: stageTimeToFrame(stage, selectedInterval.start.time),
                    end: stageTimeToFrame(stage, selectedInterval.end.time),
                  })}</strong>
                  <small>{t("editors.stage.ui.transitionFormula")}</small>
                </div>
                <button
                  type="button"
                  aria-label={t("editors.stage.ui.transitionClose")}
                  onClick={() => setSelectedTimelineInterval(null)}
                >
                  ×
                </button>
              </header>
              <label className="cw-stage-transition-select">
                <span>{t("editors.stage.ui.transitionLabel")}</span>
                <select
                  aria-label={t("editors.stage.ui.transitionLabel")}
                  value={selectedTransition.kind}
                  onChange={(event) => setSelectedTransition(
                    event.target.value === "bezier"
                      ? { kind: "bezier", controlPoints: [...DEFAULT_BEZIER_CONTROL_POINTS] }
                      : { kind: "linear" },
                  )}
                >
                  <option value="linear">{t("editors.stage.ui.transitionLinear")}</option>
                  <option value="bezier">{t("editors.stage.ui.transitionBezier")}</option>
                </select>
              </label>
              <StageTransitionGraph transition={selectedTransition} />
              <fieldset className="cw-stage-transition-controls" disabled={selectedTransition.kind !== "bezier"}>
                <legend>{t("editors.stage.ui.transitionControlPoints")}</legend>
                {(selectedTransition.kind === "bezier" ? selectedTransition.controlPoints : DEFAULT_BEZIER_CONTROL_POINTS)
                  .map((value, index) => (
                    <input
                      key={index}
                      type="number"
                      min="0"
                      max="1"
                      step="0.001"
                      aria-label={t("editors.stage.ui.transitionControlPoint", {
                        point: ["x1", "y1", "x2", "y2"][index],
                      })}
                      value={value}
                      onChange={(event) => {
                        if (selectedTransition.kind !== "bezier") return;
                        const controlPoints = [...selectedTransition.controlPoints] as [number, number, number, number];
                        controlPoints[index] = Math.max(0, Math.min(1, Number(event.target.value) || 0));
                        setSelectedTransition({ kind: "bezier", controlPoints });
                      }}
                    />
                  ))}
              </fieldset>
            </section>
          )}
          </div>
          </footer>
        )}
          <input
            className="cw-domain-file-input"
            ref={importInput}
            type="file"
            accept="application/json,.json"
            aria-label={t("editors.stage.ui.importAria")}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void importStage(file);
              event.target.value = "";
            }}
          />
          <input
            className="cw-domain-file-input"
            ref={assetInput}
            type="file"
            accept=".glb,.gltf,.obj,.fbx,model/gltf-binary,model/gltf+json"
            aria-label={t("editors.stage.ui.importAsset")}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void importAsset(file);
              event.target.value = "";
            }}
          />
          <input
            className="cw-domain-file-input"
            ref={backgroundInput}
            type="file"
            accept="image/*,.heic,.heif"
            aria-label={t("editors.stage.ui.backgroundAdd")}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void importBackground(file);
              event.target.value = "";
            }}
          />
        </fieldset>
        {helpOpen && (
          <div
            ref={nestedDialogRef}
            className="cw-stage-lightbox"
            role="dialog"
            aria-modal="true"
            tabIndex={-1}
            aria-label={t("editors.stage.ui.helpTitle")}
            onKeyDown={(event) =>
              trapNestedDialog(event, () => setHelpOpen(false))
            }
          >
            <section className="cw-stage-help">
              <header className="cw-stage-export-head">
                <h4>{t("editors.stage.ui.helpTitle")}</h4>
                <button
                  type="button"
                  autoFocus
                  aria-label={t("editors.stage.ui.closeHelp")}
                  onClick={() => setHelpOpen(false)}
                >
                  ×
                </button>
              </header>
              <h5>{t("editors.stage.ui.helpViewNav")}</h5>
              <ul>
                <li>{t("editors.stage.ui.helpOrbit")}</li>
                <li>{t("editors.stage.ui.helpPan")}</li>
                <li>{t("editors.stage.ui.helpZoom")}</li>
                <li>{t("editors.stage.ui.helpMove")}</li>
              </ul>
              <h5>{t("editors.stage.ui.helpEditor")}</h5>
              <ul>
                <li>{t("editors.stage.ui.helpEscape")}</li>
                <li>{t("editors.stage.ui.helpTab")}</li>
              </ul>
            </section>
          </div>
        )}
        {exportOpen && (
          <div
            ref={nestedDialogRef}
            className="cw-stage-lightbox"
            role="dialog"
            aria-modal="true"
            tabIndex={-1}
            aria-label={t("editors.stage.ui.exportVideo")}
            onKeyDown={(event) =>
              trapNestedDialog(event, () => closeExport())
            }
          >
            <form
              className="cw-stage-export"
              onSubmit={(event) => {
                event.preventDefault();
                const fpsField = event.currentTarget.elements.namedItem("stage-fps");
                const selectedFps =
                  fpsField instanceof HTMLSelectElement
                    ? Number(fpsField.value)
                    : exportFps;
                closeExport();
                void renderVideo(exportSource, exportClarity, selectedFps);
              }}
            >
              <header className="cw-stage-export-head">
                <h4>{t("editors.stage.ui.exportVideo")}</h4>
                <button
                  type="button"
                  aria-label={t("editors.stage.ui.exportCancel")}
                  onClick={() => closeExport()}
                >
                  ×
                </button>
              </header>
              <p className="cw-domain-note">
                {t("editors.stage.ui.exportSubtitle")}
              </p>
              <label className="cw-stage-export-field">
                {t("editors.stage.ui.exportSourceLabel")}
                <select
                  autoFocus
                  value={exportSource.kind === "storyboard" ? "storyboard" : `camera:${exportSource.cameraId}`}
                  onChange={({ target }) => setExportSource(target.value === "storyboard"
                    ? { kind: "storyboard" }
                    : { kind: "camera", cameraId: target.value.slice("camera:".length) })}
                >
                  {stage.shots.length ? (
                    <option value="storyboard">
                      {t("editors.stage.ui.exportSourceStoryboard")}
                    </option>
                  ) : null}
                  {stage.cameras.map((camera) => (
                    <option key={camera.id} value={`camera:${camera.id}`}>
                      {camera.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="cw-stage-export-grid">
                <span>
                  {t("editors.stage.ui.exportAspectLabel")}:{" "}
                  {stage.aspectRatio} · {exportSize.width} × {exportSize.height}
                </span>
                <span>
                  {t("editors.stage.ui.exportDurationLabel")}:{" "}
                  {formatClock(
                    exportSource.kind === "storyboard" ? storyboard.end : stage.duration,
                  )}
                </span>
              </div>
              <label className="cw-stage-export-field">
                {t("editors.stage.ui.exportClarityLabel")}
                <select
                  value={exportClarity}
                  onChange={(event) =>
                    setExportClarity(Number(event.target.value))
                  }
                >
                  <option value={1280}>
                    {t("editors.stage.ui.exportClarityStandard")}
                  </option>
                  <option value={1920}>
                    {t("editors.stage.ui.exportClarityHigh")}
                  </option>
                </select>
              </label>
              <label className="cw-stage-export-field">
                {t("editors.stage.ui.exportFpsLabel")}
                <select
                  name="stage-fps"
                  value={exportFps}
                  onChange={(event) =>
                    setExportFps(Number(event.target.value))
                  }
                >
                  {[24, 25, 30, 50, 60].map((fps) => (
                    <option
                      key={fps}
                      value={fps}
                    >
                      {t("editors.stage.ui.exportFpsOption", { fps })}
                    </option>
                  ))}
                </select>
              </label>
              <p className="cw-domain-note">
                {exportSource.kind === "storyboard"
                  ? t("editors.stage.ui.exportNoteStoryboard")
                  : t("editors.stage.ui.exportNoteCamera", {
                      name:
                        stage.cameras.find(
                          (camera) => camera.id === exportSource.cameraId,
                        )?.name ?? "",
                    })}
                <br />
                {t("editors.stage.ui.exportNoteClean")}
              </p>
              <footer className="cw-stage-export-actions">
                <button
                  type="button"
                  onClick={() => closeExport()}
                >
                  {t("editors.stage.ui.exportCancel")}
                </button>
                <button
                  type="submit"
                  className="cw-stage-drawer-primary"
                  disabled={
                    (exportSource.kind === "storyboard" && !stage.shots.length)
                  }
                >
                  {t("editors.stage.ui.exportConfirm")}
                </button>
              </footer>
            </form>
          </div>
        )}
        {previewStill && (
          <div
            ref={nestedDialogRef}
            className="cw-stage-lightbox"
            role="dialog"
            aria-modal="true"
            tabIndex={-1}
            aria-label={stillName(stills.indexOf(previewStill))}
            onKeyDown={(event) =>
              trapNestedDialog(event, () => setPreviewStillId(null))
            }
          >
            <figure>
              <AssetMedia
                as="img"
                src={previewStill.capture ?? previewStill.src}
                alt={stillName(stills.indexOf(previewStill))}
              />
              <figcaption>
                <span>
                  {stillName(stills.indexOf(previewStill))} ·{" "}
                  {stage.aspectRatio}
                </span>
                <button
                  autoFocus
                  onClick={() => setPreviewStillId(null)}
                >
                  {t("editors.stage.ui.closePreview")}
                </button>
              </figcaption>
            </figure>
          </div>
        )}
        {movementDraft && (
          <StageCameraMoveEditor
            key={movementDraft.clip.id}
            stage={movementStage}
            isNew={!!movementDraft.camera}
            cameraId={movementDraft.cameraId}
            clip={movementDraft.clip}
            mainTime={movementDraft.mainTime}
            initialSceneCamera={movementDraft.view}
            sceneRevision={sceneRevision}
            timelineContainer={movementTimelineContainer}
            seek={movementSeek}
            onPreview={setMovementPreview}
            capture={captureMovement}
            onClose={() => setMovementDraft(null)}
            onReview={!movementDraft.camera ? (clip,applyStartingComposition) => onPreviewCameraMove({stage:draft.stage,cameraId:movementDraft.cameraId,clip,applyStartingComposition}) : undefined}
            onApply={async (clip, applyStartingComposition, replacementReview?: CameraMoveReview, alignedNeighbors: CameraMoveClip[] = []) => {
              if(movementDraft.camera) {
                const basis=draft.stage;
                const next=stageWithCamera(basis,{...movementDraft.camera,pose:clip.startingPose,moveClips:[clip]});
                await onApply(next,stills);
                draft.acceptMovement({
                  kind: "saved", stage: next, stills, basis,
                  afterClose: () => {
                    setSelectedCamera(movementDraft.cameraId);
                    choosePreviewSource({kind:"camera",cameraId:movementDraft.cameraId});
                  },
                }, movementEffects);
                return;
              }
              if(replacementReview) {
                const basis=draft.stage;
                const applied=await onApplyCameraMove({stage:basis,cameraId:movementDraft.cameraId,clip,applyStartingComposition,replacementReview});
                draft.acceptMovement({ kind: "reviewed", applied, stills, basis }, movementEffects);
                return;
              }
              const camera = draft.stage.cameras.find(
                (camera) => camera.id === movementDraft.cameraId,
              )!;
              await persistMovement(camera.id, [
                ...(camera.moveClips ?? []).filter(
                  (value) => value.id !== clip.id,
                ).map(value=>alignedNeighbors.find(aligned=>aligned.id===value.id) ?? value),
                clip,
              ], applyStartingComposition ? clip : undefined);
            }}
            onConvert={stage.cameras.some(c=>c.id===movementDraft.cameraId && c.moveClips?.some(m=>m.id===movementDraft.clip.id)) ? async () => {
              const saved=draft.stage.cameras.find(c=>c.id===movementDraft.cameraId)!.moveClips!.find(m=>m.id===movementDraft.clip.id)!;
              const basis=draft.stage;
              const applied=await onApplyCameraMove({stage:basis,cameraId:movementDraft.cameraId,clip:saved,applyStartingComposition:false,convert:true});
              draft.acceptMovement({
                kind: "converted", applied, stills, basis,
                cameraId: movementDraft.cameraId, clip: saved,
              }, movementEffects);
            } : undefined}
            onDelete={
              stage.cameras.some((camera) =>
                camera.moveClips?.some(
                  (clip) => clip.id === movementDraft.clip.id,
                ),
              )
                ? async () => {
                    const camera = draft.stage.cameras.find(
                      (camera) => camera.id === movementDraft.cameraId,
                    )!;
                    await persistMovement(
                      camera.id,
                      (camera.moveClips ?? []).filter(
                        (clip) => clip.id !== movementDraft.clip.id,
                      ),
                    );
                  }
                : undefined
            }
          />
        )}
        {confirmingClose && (
          <div
            ref={nestedDialogRef}
            className="cw-stage-confirm"
            role="dialog"
            aria-modal="true"
            tabIndex={-1}
            onKeyDown={(event) =>
              trapNestedDialog(event, () => setConfirmingClose(false))
            }
          >
            <div>
              <h3>{t("editors.stage.ui.unsavedTitle")}</h3>
              <button
                onClick={() => setConfirmingClose(false)}
              >
                {t("editors.stage.ui.keepEditing")}
              </button>
              <button
                onClick={commit.close}
              >
                {t("editors.stage.ui.discardClose")}
              </button>
              <button
                className="cw-domain-primary"
                disabled={movementConflict || commit.saving}
                onClick={() => {
                  setConfirmingClose(false);
                  commit.apply(applyEdits);
                }}
              >
                {t("editors.stage.ui.saveClose")}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
export default DirectorStage;
