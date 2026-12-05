import { removeStageCenterHandle } from "./stageGeometryControls.ts";
import { CreationEditSupersededError, CreationPriorOperationResolvedError } from "../backend/creationClient.ts";
import type { CameraMoveRequest, CameraMovePreflight, CameraMoveReview } from "./stageCameraMoves.ts";
import { StageCameraMoveTrack } from "./StageCameraMoveTrack.tsx";
import { stageWithCameraMove, cameraMoveDefaultParameters, CAMERA_MOVE_PRESETS, isTranslationMove, isOrbitMove, isAngularMove } from "./stageCameraMoves.ts";
import { StageCameraMoveEditor } from "./StageCameraMoveEditor.tsx";
import { type CameraMoveClip } from "./stageCameraMoves.ts";
import { StagePanelHeading, StagePanelSearch } from "./DirectorStageChrome";
import { useEditorCommit, type EditorApplyResult } from "./useEditorCommit";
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
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import {
  TransformControls,
} from "three/addons/controls/TransformControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { clone as cloneSkinnedObject } from "three/addons/utils/SkeletonUtils.js";
import type { CanvasNode, CanvasNodeData, StageStillItem } from "./model";
import type {
  Asset,
  AssetRef,
  DirectorOutputPlanInput,
} from "../contracts/generated.ts";
import { ControlSlider } from "./ControlSlider";
import {
  InspectorColorProperty,
  InspectorCompoundProperty,
  InspectorPropertyList,
  InspectorPropertyRow,
  InspectorSection,
  InspectorToggleProperty,
} from "./inspector/InspectorPrimitives";
import {
  createLocalStage,
  parseLocalStageValue,
  parseImportedStageValue,
  normalizeLegacyDefaultPersonName,
  probeStageAsset,
  sampleStage,
  sampleStageCamera,
  sampleStageCameraEndpoint,
  sampleStageCameraUp,
  stageCameraEndpointId,
  editStageObjectAt,
  editStageObjectPlacement,
  editStageCameraAt,
  editStageCameraEndpointAt,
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
  StageCameraEndpointKind,
  StageSample,
  StageSampleObject,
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
  LAYOUT_LIMITS,
} from "./directorStageViewState";
import {
  groundObject,
  groundedPositionY,
  STAGE_GROUND_LEVEL,
} from "./stageGrounding.ts";
import {
  formatStageElevation,
  layoutStageElevation,
  stageElevationHeight,
  stageElevationRingPath,
  stageElevationRingRadius,
  stageElevationScreenPoint,
} from "./stageElevation.ts";
import { stageValueWithUnit } from "./stageUnits.ts";
import type {
  DirectorStageLeftTab,
  DirectorStageInteractionMode,
  DirectorStageCameraPreset,
  DirectorStageResizeTarget,
  DirectorStageViewAction,
} from "./directorStageViewState";
import {
  commitStageHistory,
  createStageHistory,
  navigateStageHistory,
  type StageHistory,
} from "./stageHistory";
import "./director-stage.css";
import {
  STAGE_MOTIONS,
  sampleJointPose,
  selectStageAnimation,
  type StageMotion,
} from "./stageMotion";
import { encodeMp4 } from "./mp4Export";
import {
  projectStageEnvironment,
  STAGE_GROUND_NAME,
  STAGE_GRID_NAME,
  STAGE_LIGHT_NAMES,
  STAGE_ENVIRONMENT_PRESETS,
  type StageEnvironmentDescriptor,
} from "./stageEnvironment.ts";
import { updateStageGroundFade } from "./stageGroundFade.ts";
import {
  createStageInfiniteGrid,
  updateStageInfiniteGrid,
  updateStageInfiniteGridObjects,
  type StageInfiniteGrid,
} from "./stageInfiniteGrid.ts";
import { downloadFile, downloadFilename } from "./assets";
import {
  assetReference,
  fetchMediaSource,
  resolveMediaSource,
} from "../backend/creationClient.ts";
import { AssetMedia, useAssetMedia } from "./useAssetMedia.tsx";
import { withMediaDuration } from "./editorMedia";
import { mediaBlobDataUrl } from "./localMediaRuntime";
import type { LinkedMediaResult } from "./linkedResults";
import { useI18n } from "../i18n/I18nProvider.tsx";
import type { MessageKey } from "../i18n/types.ts";
import {
  groupStageTimelineTracks,
  projectStageTimeline,
  stageTimelineIntervals,
  stageTimelineIntervalTransition,
  stageTimelineRuler,
  stageTimeToFrame,
  snapStageTimelineTime,
  addStageTimelineKeyframeAt,
  removeStageTimelineKeyframe,
  type StageTimelineChannel,
  type StageTimelineTrack,
  setStageTimelineIntervalTransition,
  type StageTimelineIntervalTarget,
  type StageTimelineKeyframeAddTarget,
  type StageTimelineKeyframeTarget,
  type StageTimelineStoryboardInterval,
} from "./stageTimeline.ts";
import {
  stageExportPlan,
  mergeStageStoryboardBlock,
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
  copyStageViewportPixels,
  poseStagePreviewCamera,
  setStageCameraUp,
} from "./stageStoryboardThumbnailRender.ts";
import { stageStoryboardThumbnailSize } from "./stageStoryboardThumbnail.ts";

export interface DirectorStageProps {
  onPreviewCameraMove?: (input: CameraMoveRequest) => Promise<CameraMovePreflight>;
  onApplyCameraMove?: (input: CameraMoveRequest) => Promise<{stage:LocalStageDocument;before:LocalStageDocument;commandId?:string}>;
  node: CanvasNode;
  onApply: (
    stage: LocalStageDocument,
    stills?: StageStillItem[],
  ) => EditorApplyResult;
  onClose: () => void;
  onRender: (result: LinkedMediaResult) => boolean | Promise<boolean>;
  onPrepareRender?: (
    stage: LocalStageDocument,
    stills?: StageStillItem[],
    directorPlan?: DirectorOutputPlanInput,
  ) => Promise<(result: LinkedMediaResult) => Promise<boolean>>;
  /** Appends an existing camera to the open stage's Storyboard through the shared
   * `director.storyboard.append` command and returns the block as the server stored it. */
  onAppendStoryboard?: (input: {
    cameraId: string;
    blockId: string;
    /** An unsaved draft was just committed through `onApply` before this call. */
    savedDraft?: boolean;
  }) => Promise<StageShot>;
  onEditStoryboard?: (input: StageCutEdit & {
    before: readonly StageShot[];
    draft?: Pick<CanvasNodeData, "localStage" | "stills">;
  }) => Promise<StageCutReceipt>;
  /** Whether a pinned asset is registered in the currently open project;
   * stage JSON imports reject objects pinning assets it reports as absent. */
  isRegisteredAsset?: (asset: AssetRef) => boolean;
  backgroundAssets?: readonly Asset[];
  resolveAssetUrl?: (asset: AssetRef) => Promise<string>;
  onImportBackground?: (file: File) => Promise<AssetRef>;
}

const STAGE_TIMELINE_RULER_HEIGHT = 27;
const STAGE_TIMELINE_GROUP_ROW_HEIGHT = 22;
const STAGE_TIMELINE_TRACK_ROW_HEIGHT = 20;
/** The Storyboard row is taller than an ordinary one, so a block can hold a thumbnail.
 * The track surface receives it as a custom property: the rows the CSS lays out and
 * the height this file computes for the surface are the same number. */
const STAGE_TIMELINE_STORYBOARD_ROW_HEIGHT = 40;
const STAGE_TIMELINE_SURFACE_PADDING = 0;
/** What the split view's Storyboard tab samples: the Storyboard, whatever the preview
 * source is. */
const STORYBOARD_PREVIEW: StagePreviewSource = { kind: "storyboard" };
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

interface LoadedStageAsset {
  scene: THREE.Object3D;
  animations: THREE.AnimationClip[];
}
interface RestPose {
  object: THREE.Object3D;
  position: THREE.Vector3;
  quaternion: THREE.Quaternion;
  scale: THREE.Vector3;
}
interface ImportedRuntime {
  root: THREE.Group;
  clips: THREE.AnimationClip[];
  mixer?: THREE.AnimationMixer;
  activeClip?: THREE.AnimationClip;
  restPose: RestPose[];
}
interface CameraHelperRuntime {
  root: THREE.Group;
  camera: THREE.Group;
  viewpoint: THREE.Group;
  cameraHitTarget: THREE.Mesh;
  viewpointHitTarget: THREE.Mesh;
  sightLine: THREE.LineSegments;
  frustum: THREE.LineSegments;
}
interface StageRuntime {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  translate: TransformControls;
  rotate: TransformControls;
  scale: TransformControls;
  root: THREE.Group;
  grid: StageInfiniteGrid;
  /** Viewport-local helper group (motion paths, height guides). */
  helpers: THREE.Group;
  /** Director-only camera and viewpoint handles. */
  cameraHelpers: THREE.Group;
  cameraRigs: Map<string, CameraHelperRuntime>;
  imported: Map<string, ImportedRuntime>;
  /** In-flight or resolved loads keyed by pinned asset id or source URL, so
   * concurrent effect runs share one load and one set of GPU resources. */
  assetCache: Map<string, Promise<LoadedStageAsset>>;
}

const STAGE_UNDERGROUND_GROUND_OPACITY = 0.45;

function hasBelowGroundObject(root: THREE.Group, bounds: THREE.Box3): boolean {
  for (const child of root.children) {
    if (!child.visible) continue;
    bounds.setFromObject(child);
    if (!bounds.isEmpty() && bounds.min.y < STAGE_GROUND_LEVEL - 0.001)
      return true;
  }
  return false;
}

/**
 * The ground is opaque during normal output, but the director viewport needs
 * to reveal a subject that intersects it. A translucent ground veil keeps the
 * below-ground part visible without changing the saved transform or camera
 * render.
 */
function setStageGroundReveal(ground: THREE.Mesh, reveal: boolean) {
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

/** The orbit camera is a viewport concern, never the persisted stage camera. */
const DEFAULT_DIRECTOR_VIEW: StageCamera = {
  position: { x: 8, y: 6, z: 10 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};
const CAMERA_HELPER_DISPLAY_SCALE = 0.25;
const VIEWPOINT_HELPER_DISPLAY_SCALE = 0.4;
const CAMERA_ENDPOINT_HIT_RADIUS = 0.24;
const VIEWPOINT_ENDPOINT_HIT_RADIUS = 0.2;
function applyStageEnvironment(
  scene: THREE.Scene,
  descriptor: StageEnvironmentDescriptor,
  groundVisible = descriptor.ground.visible,
  renderer?: THREE.WebGLRenderer,
) {
  scene.background = new THREE.Color(descriptor.backgroundColor);
  if (renderer) {
    renderer.toneMapping = THREE.LinearToneMapping;
    renderer.toneMappingExposure = descriptor.exposure;
  }
  const ground = scene.getObjectByName(STAGE_GROUND_NAME);
  if (ground instanceof THREE.Mesh && ground.material instanceof THREE.MeshStandardMaterial) {
    ground.material.color.set(descriptor.ground.color);
    updateStageGroundFade(
      ground.material,
      descriptor.backgroundColor,
      descriptor.backgroundAsset === null,
    );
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
async function applyStageBackground(
  scene: THREE.Scene,
  descriptor: StageEnvironmentDescriptor,
  resolveAssetUrl?: (asset: AssetRef) => Promise<string>,
  isCurrent: () => boolean = () => true,
) {
  scene.background = new THREE.Color(descriptor.backgroundColor);
  if (!descriptor.backgroundAsset || !resolveAssetUrl) return false;
  try {
    const url = await resolveAssetUrl(descriptor.backgroundAsset);
    const texture = await new THREE.TextureLoader().loadAsync(url);
    if (!isCurrent()) {
      texture.dispose();
      return false;
    }
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.userData.stageBackgroundAssetId = descriptor.backgroundAsset.assetId;
    scene.background = texture;
    return true;
  } catch {
    return false;
  }
}
const vector = (value: THREE.Vector3 | THREE.Euler): Vector3Value => ({
  x: value.x,
  y: value.y,
  z: value.z,
});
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
const CAMERA_PRESETS: Record<CameraPresetId, { offset: Vector3Value; fov: number; roll?: number }> = {
  frontMedium: { offset: { x: 0, y: 0.6, z: 6 }, fov: 45 },
  frontClose: { offset: { x: 0, y: 0.5, z: 2.6 }, fov: 40 },
  frontWide: { offset: { x: 0, y: 2.2, z: 11 }, fov: 50 },
  sideTrack: { offset: { x: 6, y: 0.6, z: 0.6 }, fov: 45 },
  sideClose: { offset: { x: 2.6, y: 0.4, z: 0.4 }, fov: 40 },
  backMedium: { offset: { x: 0, y: 0.9, z: -6 }, fov: 45 },
  overheadWide: { offset: { x: 0, y: 10, z: 3.5 }, fov: 50 },
  highAngle: { offset: { x: 3.5, y: 3.5, z: 3.5 }, fov: 45 },
  lowAngle: { offset: { x: 0, y: -0.5, z: 4 }, fov: 40 },
  lowWide: { offset: { x: 0, y: -0.6, z: 7 }, fov: 75 },
  overShoulder: { offset: { x: 1.1, y: 0.35, z: 2.1 }, fov: 42 },
  bird: { offset: { x: 0, y: 13, z: 0.01 }, fov: 45 },
  dutch: { offset: { x: 0, y: 0.8, z: 5.5 }, fov: 45, roll: 0.32 },
};
function cameraPresetPoseForObject(
  preset: CameraPresetId,
  subject: Pick<StageSampleObject, "kind" | "position" | "rotation">,
): StageCamera {
  const spec = CAMERA_PRESETS[preset];
  const center = {
    x: subject.position.x,
    y: subject.position.y + (subject.kind === "person" ? 1.3 : 0.5),
    z: subject.position.z,
  };
  // Preset offsets describe a camera in the object's local X/Z plane. Rotate
  // that offset by the sampled subject yaw so "front" follows the subject.
  const cos = Math.cos(subject.rotation.y);
  const sin = Math.sin(subject.rotation.y);
  const offset = {
    x: spec.offset.x * cos + spec.offset.z * sin,
    y: spec.offset.y,
    z: -spec.offset.x * sin + spec.offset.z * cos,
  };
  return {
    position: {
      x: center.x + offset.x,
      y: center.y + offset.y,
      z: center.z + offset.z,
    },
    target: center,
    fov: spec.fov,
    roll: spec.roll ?? 0,
  };
}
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

function defaultStageObjectColor(kind: StageObject["kind"]): string {
  if (kind === "person") return "#d0d0d0";
  if (kind === "gltf") return "#b8c5ff";
  return kind === "box" ? "#c4c4c4" : "#b8b8b8";
}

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
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
    visible: true,
    locked: false,
    opacity: 1,
    keyframes: [],
    motionClips: [],
  };
}
function applyTransform(object: THREE.Object3D, value: StageTransform) {
  object.position.set(value.position.x, value.position.y, value.position.z);
  object.rotation.set(value.rotation.x, value.rotation.y, value.rotation.z);
  object.scale.set(value.scale.x, value.scale.y, value.scale.z);
}
function buildObject(value: StageObject): THREE.Group {
  const group = new THREE.Group();
  group.userData.objectId = value.id;
  group.userData.objectKind = value.kind;
  if (value.kind === "gltf") {
    group.userData.assetSource = value.source;
    // The translucent box owns exclusive GPU resources, unlike loaded
    // clones that share them with the cached scene.
    group.userData.placeholder = true;
  }
  const material = new THREE.MeshStandardMaterial({
    color: value.color,
    roughness: 0.58,
    metalness: 0.08,
  });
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
    add(
      new THREE.CylinderGeometry(0.6, 0.6, 1.2, 32, 1, false, 0, Math.PI),
      0,
      0.6,
      0,
    );
  else if (value.kind === "gltf") {
    material.transparent = true;
    material.opacity = 0.35;
    add(new THREE.BoxGeometry(1, 1, 1), 0, 0.5, 0);
  } else {
    const bone = (
      parent: THREE.Object3D,
      name: string,
      x: number,
      y: number,
      z = 0,
    ) => {
      const joint = new THREE.Bone();
      joint.name = name;
      joint.position.set(x, y, z);
      parent.add(joint);
      return joint;
    };
    const mesh = (
      parent: THREE.Object3D,
      geometry: THREE.BufferGeometry,
      y: number,
    ) => {
      const part = new THREE.Mesh(geometry, material);
      part.position.y = y;
      part.castShadow = true;
      part.receiveShadow = true;
      parent.add(part);
    };
    const hips = bone(group, "hips", 0, 0.9);
    mesh(hips, new THREE.CylinderGeometry(0.23, 0.19, 0.55, 16), 0.28);
    mesh(hips, new THREE.SphereGeometry(0.22, 24, 16), 0.8);
    for (const [side, sign] of [
      ["left", -1],
      ["right", 1],
    ] as const) {
      const hip = bone(hips, `${side}Hip`, sign * 0.13, 0);
      mesh(hip, new THREE.CapsuleGeometry(0.085, 0.25, 6, 12), -0.21);
      const knee = bone(hip, `${side}Knee`, 0, -0.42);
      mesh(knee, new THREE.CapsuleGeometry(0.075, 0.28, 6, 12), -0.22);
      const shoulder = bone(hips, `${side}Shoulder`, sign * 0.3, 0.5);
      mesh(shoulder, new THREE.CapsuleGeometry(0.065, 0.2, 6, 12), -0.16);
      const elbow = bone(shoulder, `${side}Elbow`, 0, -0.32);
      mesh(elbow, new THREE.CapsuleGeometry(0.055, 0.2, 6, 12), -0.15);
    }
  }
  applyTransform(group, value);
  return group;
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

function cloneImportedAsset(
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
async function loadStageAsset(source: string): Promise<LoadedStageAsset> {
  const resolved = await resolveMediaSource(source);
  if (!resolved) throw new Error("Stage asset source is missing.");
  const loaded = await new GLTFLoader().loadAsync(resolved);
  return { scene: loaded.scene, animations: loaded.animations };
}
function createImportedRuntime(
  group: THREE.Group,
  clips: THREE.AnimationClip[],
): ImportedRuntime {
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
    clips,
    mixer: clips.length ? new THREE.AnimationMixer(group) : undefined,
    restPose,
  };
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
    // Leaving a clip must return the skeleton to its authored rest pose;
    // stopAllAction alone leaves bones at the last sampled pose.
    else
      for (const part of binding.restPose) {
        part.object.position.copy(part.position);
        part.object.quaternion.copy(part.quaternion);
        part.object.scale.copy(part.scale);
      }
    binding.activeClip = clip;
  }
  binding.mixer.setTime(
    clip && value.motion ? value.motionTime * value.motion.speed : 0,
  );
}
function poseJoints(group: THREE.Object3D, value: StageSampleObject) {
  if (value.kind !== "person") return;
  const pose = sampleJointPose(value.motion, value.motionTime);
  const hips = group.getObjectByName("hips");
  if (hips) hips.position.y = 0.9 + pose.hipsY;
  for (const side of ["left", "right"] as const) {
    const hip = group.getObjectByName(`${side}Hip`),
      knee = group.getObjectByName(`${side}Knee`);
    const shoulder = group.getObjectByName(`${side}Shoulder`),
      elbow = group.getObjectByName(`${side}Elbow`);
    if (hip) hip.rotation.x = pose[`${side}Hip`];
    if (knee) knee.rotation.x = pose[`${side}Knee`];
    if (shoulder)
      shoulder.rotation.set(
        pose[`${side}ShoulderX`],
        0,
        side === "right" ? pose.rightShoulderZ : 0,
      );
    if (elbow) elbow.rotation.x = pose[`${side}Elbow`];
  }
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
function disposeObject(object: THREE.Object3D) {
  const materials = new Set<THREE.Material>();
  object.traverse((child) => {
    if (child instanceof THREE.Mesh || child instanceof THREE.LineSegments) {
      child.geometry.dispose();
      (Array.isArray(child.material)
        ? child.material
        : [child.material]
      ).forEach((material) => materials.add(material));
    }
  });
  materials.forEach((material) => material.dispose());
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
/** Pose the scene's objects as a sample has them at its time. The camera is not this
 * function's: a thumbnail poses the objects for its own frame and then for the
 * viewport's, and the viewport's camera is never moved. The viewport camera is the
 * director's own view; stage cameras are drawn by poseCameraFor() in separate passes. */
function displayObjects(runtime: StageRuntime, pose: StageSample) {
  // The gizmo owns object transforms while a drag is in flight; an async
  // GLTF-load or undo re-pose must not stomp it.
  if (runtime.translate.dragging || runtime.rotate.dragging || runtime.scale.dragging) return;
  for (const child of runtime.root.children) {
    const data = pose.objects.find(
      (item) => item.id === child.userData.objectId,
    );
    if (data) {
      applyTransform(child, data);
      child.visible = data.visible;
      child.traverse((descendant) => {
        if (descendant instanceof THREE.Mesh) {
          const material = descendant.material as THREE.MeshStandardMaterial;
          material.transparent = data.opacity < 1 || material.transparent;
          material.opacity = data.opacity;
        }
      });
      poseJoints(child, data);
      applyImportedAnimation(runtime.imported, data);
    }
  }
}
/** The one selected object glows faintly and nothing else does. It is a mark of the
 * viewport, not of the scene: a thumbnail pictures the scene without it and puts it
 * back by calling this again. */
function tintStageSelection(root: THREE.Group, selectedId: string | null) {
  root.traverse((child) => {
    if (!(child instanceof THREE.Mesh)) return;
    const material = child.material as THREE.MeshStandardMaterial;
    let owner: THREE.Object3D | null = child;
    while (owner && !owner.userData.objectId) owner = owner.parent;
    material.emissive.set(
      owner?.userData.objectId === selectedId ? "#1e1536" : "#000000",
    );
  });
}
const focalLength = (fov: number) =>
  35 / (16 / 9) / (2 * Math.tan(THREE.MathUtils.degToRad(fov) / 2));
const fovFromFocal = (focal: number) =>
  THREE.MathUtils.radToDeg(2 * Math.atan(35 / (16 / 9) / (2 * focal)));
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
/** The aspect of an output size, as its width divided by its height. */
const aspectOf = (size: { width: number; height: number }) =>
  size.width / size.height;
/** The shape of what a preview source shows. A camera that has an aspect of its own is
 * previewed in that shape; a camera without one, and the Storyboard, take the stage's.
 * The Storyboard is cut from its cameras but delivered as one video, so its frame does
 * not change shape from block to block. The camera-preview frame is laid out with this
 * value and its picture is posed with the same one. */
function previewAspectOf(
  stage: Pick<LocalStageDocument, "aspectRatio" | "cameras">,
  source: StagePreviewSource,
): number {
  const rig =
    source.kind === "camera"
      ? stage.cameras.find((camera) => camera.id === source.cameraId)
      : undefined;
  return aspectOf(stageOutputSize(rig?.aspectRatio ?? stage.aspectRatio));
}

function StageAssetTabIcon({ tab }: { tab: DirectorStageLeftTab }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      {tab === "characters" && (
        <>
          <circle cx="8" cy="5" r="2.25" />
          <path d="M3.5 14c.3-3 1.8-4.5 4.5-4.5s4.2 1.5 4.5 4.5" />
        </>
      )}
      {tab === "objects" && (
        <>
          <path d="m8 1.8 5 2.9v6.1L8 14l-5-3.2V4.7l5-2.9Z" />
          <path d="m3 4.7 5 3 5-3M8 7.7V14" />
        </>
      )}
      {tab === "cameras" && (
        <>
          <rect x="2" y="4.5" width="12" height="8" rx="1.5" />
          <circle cx="8" cy="8.5" r="2.25" />
          <path d="m5 4.5.8-1.5h4.4l.8 1.5" />
        </>
      )}
      {tab === "background" && (
        <>
          <rect x="2" y="2.5" width="12" height="11" rx="1.5" />
          <path d="m3.5 11 3-3 2.1 2 1.4-1.4 2.5 2.4M11 5.5h.01" />
        </>
      )}
    </svg>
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
  resolveAssetUrl?: (asset: AssetRef) => Promise<string>;
}) {
  const [source, setSource] = useState("");
  const { id, revision, fingerprint, kind } = asset;
  useEffect(() => {
    let active = true;
    setSource("");
    if (resolveAssetUrl)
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
  backgroundAssets?: readonly Asset[];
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
              const selected = backgroundAssets?.find((asset) => asset.id === event.target.value);
              editEnvironment({ backgroundAsset: selected ? assetReference(selected) : null });
            }}>
            <option value="">{t("editors.stage.ui.backgroundAssetFallback")}</option>
            {(backgroundAssets ?? []).map((asset) => <option key={asset.id} value={asset.id}>{asset.name}</option>)}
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

function StageDragNumber({
  label,
  value,
  ariaLabel,
  step,
  min,
  max,
  formatValue = (next) => String(next),
  unit,
  valueAlign = "end",
  onDragStart,
  onDragCancel,
  onPreview,
  onCommit,
}: {
  label: string;
  value: number;
  ariaLabel: string;
  step: number;
  min?: number;
  max?: number;
  formatValue?: (value: number) => string;
  /** The value's unit, already translated. It is shown after the number and
   * read with it. */
  unit?: string;
  /** Where the number sits in its box. The three-across rows start it after
   * the axis letter, so values line up as a column and one too long to show
   * keeps its sign and leading digits. */
  valueAlign?: "start" | "end";
  onDragStart?: () => void;
  onDragCancel?: () => void;
  onPreview?: (value: number) => void;
  onCommit: (value: number) => void;
}) {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(value);
  const draftRef = useRef(value);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startValue: number;
    changed: boolean;
  } | null>(null);

  useEffect(() => {
    if (dragRef.current) return;
    draftRef.current = value;
    setDraft(value);
  }, [value]);

  const clamp = (next: number): number => {
    if (!Number.isFinite(next)) return draftRef.current;
    if (min !== undefined) next = Math.max(min, next);
    if (max !== undefined) next = Math.min(max, next);
    return next;
  };
  const snap = (next: number): number => {
    const snapped = Math.round(clamp(next) / step) * step;
    return clamp(Number(snapped.toFixed(2)));
  };
  const setDraftValue = (next: number) => {
    draftRef.current = next;
    setDraft(next);
  };
  const emitPreview = (next: number) => {
    setDraftValue(next);
    (onPreview ?? onCommit)(next);
  };
  const finishDrag = (
    event: React.PointerEvent<HTMLDivElement>,
    commit: boolean,
  ) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId))
      event.currentTarget.releasePointerCapture(event.pointerId);
    dragRef.current = null;
    if (commit && drag.changed) onCommit(draftRef.current);
    else onDragCancel?.();
  };
  const handlePointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    // The input is intentionally part of the drag surface. Preventing the
    // browser's native input/text drag keeps it from rendering a second,
    // differently sized drag ghost on top of the real value row.
    event.preventDefault();
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startValue: draftRef.current,
      changed: false,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    onDragStart?.();
    // A press anywhere on the row puts the caret in the number, on the axis
    // letter and the unit as much as on the number itself, so typing
    // follows a click wherever it landed.
    const input = inputRef.current;
    if (input) input.focus({ preventScroll: true });
    else event.currentTarget.focus({ preventScroll: true });
  };
  const handlePointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const next = snap(
      drag.startValue + ((event.clientX - drag.startX) * step) / 8,
    );
    if (next === draftRef.current) return;
    event.preventDefault();
    drag.changed = true;
    emitPreview(next);
  };
  const handleInputChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const next = snap(Number(event.target.value));
    if (!Number.isFinite(next)) return;
    setDraftValue(next);
    onCommit(next);
  };
  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.target !== event.currentTarget) return;
    const direction =
      event.key === "ArrowRight" || event.key === "ArrowUp"
        ? 1
        : event.key === "ArrowLeft" || event.key === "ArrowDown"
          ? -1
          : 0;
    if (!direction && event.key !== "Home" && event.key !== "End") return;
    event.preventDefault();
    const next =
      event.key === "Home"
        ? min ?? draftRef.current
        : event.key === "End"
          ? max ?? draftRef.current
          : draftRef.current + direction * step * (event.shiftKey ? 10 : 1);
    const normalized = snap(next);
    setDraftValue(normalized);
    onCommit(normalized);
  };

  return (
    <div
      className="cw-stage-drag-value"
      data-stage-drag-value={ariaLabel}
      data-value-align={valueAlign}
      {...(unit ? { "data-has-unit": "" } : {})}
      draggable={false}
      role="slider"
      tabIndex={0}
      aria-label={t("editors.stage.ui.sliderAria", { name: ariaLabel })}
      aria-valuenow={draft}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuetext={stageValueWithUnit(formatValue(draft), unit)}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={(event) => finishDrag(event, true)}
      onPointerCancel={(event) => finishDrag(event, false)}
      onKeyDown={handleKeyDown}
    >
      <span className="cw-stage-drag-value-label" title={ariaLabel}>
        {label}
      </span>
      <span className="cw-stage-drag-value-number">
        <input
          ref={inputRef}
          aria-label={ariaLabel}
          type="number"
          inputMode="decimal"
          draggable={false}
          step={step}
          min={min}
          max={max}
          value={formatValue(draft)}
          onChange={handleInputChange}
          onDragStart={(event) => event.preventDefault()}
        />
      </span>
      {unit ? (
        // The row's slider text reads the unit; this text is for the eye only.
        <span className="cw-stage-unit" aria-hidden="true">
          {unit}
        </span>
      ) : null}
    </div>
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
  const movementConflictRef = useRef(false);
  const assertMovementResolved = () => {
    if(movementConflictRef.current)throw new Error(t("cameraMove.appliedDraftRetained"));
  };
  const retainMovementDraft = (): never => {
    movementConflictRef.current=true;
    setMovementConflict(true);
    throw new Error(t("cameraMove.appliedDraftRetained"));
  };
  const observeMovementDelivery = async <T,>(perform: () => T | Promise<T>): Promise<T> => {
    assertMovementResolved();
    try {return await perform();}
    catch(error) {
      if(error instanceof CreationEditSupersededError || error instanceof CreationPriorOperationResolvedError) {
        movementConflictRef.current=true;
        setMovementConflict(true);
      }
      throw error;
    }
  };
  const onApply: DirectorStageProps["onApply"] = (...args) => observeMovementDelivery(() => deliverApply(...args));
  const onPrepareRender = deliverPrepareRender ? (...args: Parameters<NonNullable<DirectorStageProps["onPrepareRender"]>>) => observeMovementDelivery(() => deliverPrepareRender(...args)) : undefined;
  const onAppendStoryboard = deliverAppendStoryboard ? (...args: Parameters<NonNullable<DirectorStageProps["onAppendStoryboard"]>>) => observeMovementDelivery(() => deliverAppendStoryboard(...args)) : undefined;
  const onEditStoryboard = deliverEditStoryboard ? (...args: Parameters<NonNullable<DirectorStageProps["onEditStoryboard"]>>) => observeMovementDelivery(() => deliverEditStoryboard(...args)) : undefined;
  const onApplyCameraMove = deliverApplyCameraMove ? (...args: Parameters<NonNullable<DirectorStageProps["onApplyCameraMove"]>>) => observeMovementDelivery(() => deliverApplyCameraMove(...args)) : undefined;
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
  const history = useRef(historyState);
  const [movementDestination, setMovementDestination] = useState("");
  const [movementDraft, setMovementDraft] = useState<{
    cameraId: string;
    clip: CameraMoveClip;
    mainTime: number;
  } | null>(null);
  const movementPreviewOpen = useRef(false);
  movementPreviewOpen.current = movementDraft !== null;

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
  const selectedCameraRef = useRef(selectedCameraId);
  selectedCameraRef.current = selectedCameraId;
  useEffect(() => {
    if (selectedCameraId) setMovementDestination(selectedCameraId);
  }, [selectedCameraId]);
  /** Which end of the selected camera the gizmo edits. Read while a camera is selected. */
  const cameraEndpoint = viewState.cameraEndpoint;
  const cameraPreview = viewState.cameraPreview;
  const previewMode = viewState.previewMode;
  const splitView = viewState.splitView.kind === "open";
  const splitRatio = viewState.splitView.ratio;
  const splitCameraId =
    viewState.splitView.kind === "open"
      ? viewState.splitView.cameraId
      : null;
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
  const setSplitRatio = (ratio: number) =>
    setView({ type: "setSplitRatio", ratio });
  const setSplitCameraId = (cameraId: string | null) =>
    setView({ type: "setSplitCamera", cameraId });
  const setViewMenu = (open: boolean) => setView({ type: "setViewMenu", open });
  const setLeftTab = (tab: DirectorStageLeftTab) =>
    setView({ type: "setLeftTab", tab });
  const setAssetRole = (role: StageAssetRole) =>
    setView({ type: "setAssetRole", role });
  const setPreviewStillId = (stillId: string | null) =>
    setView({ type: "setPreviewStill", stillId });
  const setExportSource = (source: string) =>
    setView({ type: "setExportSource", source });
  const setExportClarity = (clarity: number) =>
    setView({ type: "setExportClarity", clarity });
  const setExportFps = (fps: number) => setView({ type: "setExportFps", fps });
  const setDrawerOpen = (open: boolean) => setView({ type: "setDrawer", open });
  const setHelpOpen = (open: boolean) => setView({ type: "setHelp", open });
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
  const loadedStage = useRef(historyState.present);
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
        'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex="0"]',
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
    const root = nestedDialogRef.current;
    const elements = [
      ...(root?.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex="0"]',
      ) ?? []),
    ];
    const first = elements[0];
    const last = elements.at(-1);
    if (!first || !last) {
      event.preventDefault();
      return;
    }
    if (
      event.shiftKey &&
      (document.activeElement === first || document.activeElement === root)
    ) {
      event.preventDefault();
      last.focus();
    } else if (
      !event.shiftKey &&
      (document.activeElement === last || document.activeElement === root)
    ) {
      event.preventDefault();
      first.focus();
    }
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
  const selectedRef = useRef<string | null>(null);
  selectedRef.current = selected;
  const actionBarRef = useRef<HTMLDivElement | null>(null);
  const pendingKindRef = useRef<StageObject["kind"] | null>(null);
  pendingKindRef.current = pendingKind;
  const pendingPlacementRef = useRef<Extract<
    DirectorStageInteractionMode,
    { kind: "placement" }
  > | null>(null);
  pendingPlacementRef.current = pendingPlacement;
  const viewSettingsButtonRef = useRef<HTMLButtonElement | null>(null);
  const viewMenuRef = useRef<HTMLDivElement | null>(null);
  const pendingCameraPresetRef = useRef<CameraPresetId | null>(null);
  pendingCameraPresetRef.current = pendingCameraPreset;
  const cameraPresetPlacementRef = useRef<
    (preset: CameraPresetId, objectId: string) => void
  >(() => {});
  const placeRef = useRef<(x: number, z: number) => void>(() => {});
  const splitRef = useRef({
    open: false,
    ratio: 0.5,
    cameraId: null as string | null,
  });
  splitRef.current = { open: splitView, ratio: splitRatio, cameraId: splitCameraId };
  /** Viewport-local helpers. Never dirty the document and never reach the
   * still or the MP4; the document keeps its own grid and aspect. */
  const viewRef = useRef(viewFlags);
  viewRef.current = viewFlags;
  // The frame loop outlives renders, so its text follows a language change.
  const translateRef = useRef(t);
  translateRef.current = t;
  const renderProgressRef = useRef(renderProgress);
  renderProgressRef.current = renderProgress;
  const cameraPreviewRef = useRef(cameraPreview);
  cameraPreviewRef.current = cameraPreview;
  const viewfinderRef = useRef(false);
  viewfinderRef.current = viewfinder;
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
  const committedStills = useRef<StageStillItem[]>(node.data.stills ?? []);
  const committedStage = useRef<LocalStageDocument | null>(null);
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
    stageRef = useRef(stage),
    timeRef = useRef(time),
    playingRef = useRef(playing),
    importInput = useRef<HTMLInputElement>(null),
    assetInput = useRef<HTMLInputElement>(null),
    backgroundInput = useRef<HTMLInputElement>(null),
    ownedAssetUrls = useRef(new Set<string>()),
    active = useRef(true);
  const layoutDrag = useRef<{
    target: DirectorStageResizeTarget;
    pointerId: number;
  } | null>(null);
  const valueDragBase = useRef<StageHistory | null>(null);
  const timelineRulerDrag = useRef<number | null>(null);
  const setLayoutSize = (target: DirectorStageResizeTarget, value: number) =>
    setView({ type: "setLayoutSize", target, value });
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
  stageRef.current = stage;
  const previewStage = useMemo(
    () => storyboardPreview ? { ...stage, shots: storyboardPreview } : stage,
    [stage, storyboardPreview],
  );
  const previewStageRef = useRef(previewStage);
  previewStageRef.current = previewStage;
  timeRef.current = time;
  playingRef.current = playing;
  const previewSource = viewState.previewSource;
  const previewSourceRef = useRef(previewSource);
  previewSourceRef.current = previewSource;
  const previewChoiceRevision = useRef(0);
  // Restore a preview on undo only while the automatic fallback is still in effect.
  const previewFallbacks = useRef(new WeakMap<LocalStageDocument, {
    before: LocalStageDocument;
    previousSource: StagePreviewSource;
    fallback: StagePreviewSource;
    choiceRevision: number;
  }>());
  const installPreviewSource = (source: StagePreviewSource) => {
    previewSourceRef.current = source;
    setView({ type: "setPreviewSource", source });
  };
  const choosePreviewSource = (source: StagePreviewSource) => {
    previewChoiceRevision.current += 1;
    installPreviewSource(source);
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
    sampleStageEditingViewport(previewStageRef.current, previewSourceRef.current, timeRef.current);
  const sampled = useMemo(
    () => sampleStageEditingViewport(previewStage, previewSource, time),
    [previewStage, previewSource, time],
  );
  const editingSampleRef = useRef(sampled);
  editingSampleRef.current = sampled;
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
  /** Read by the history paths that install a document outside a render. */
  const selectedStoryboardBlockRef = useRef(selectedStoryboardBlockId);
  selectedStoryboardBlockRef.current = selectedStoryboardBlockId;
  /** Selecting a block also selects its camera, ephemerally. It moves no playhead and
   * writes neither the persisted active camera nor the preview source. */
  const selectStoryboardBlock = (blockId: string, cameraId: string) => {
    setView({ type: "selectStoryboardBlock", blockId });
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
  const timelineProgress = time / timelineDuration;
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
  const stageEnvironmentRef = useRef(stageEnvironment);
  stageEnvironmentRef.current = stageEnvironment;
  const object = sampled.objects.find((item) => item.id === selected);
  const selectedCamera = selectedCameraId
    ? stage.cameras.find((camera) => camera.id === selectedCameraId)
    : undefined;
  const cameraValue = selectedCamera
    ? sampleStageCamera(stage, selectedCamera.id, time, t)
    : undefined;
  const outputSize = stageOutputSize(stage.aspectRatio);
  const exportSize = stageOutputSize(stage.aspectRatio, exportClarity);
  // The frame sits centered at a comfortable size (a 16:9 stage is 900px
  // wide) and the timeline track and transport match its width.
  const stageStackWidth = `min(100%, calc(min(60vh, 506px) * ${outputSize.width / outputSize.height}))`;
  const setPlayhead = (value: number) => {
    setPlaying(false);
    setTime(snapStageTimelineTime(stageRef.current, value));
  };
  const setPlayheadFromTimelineX = (clientX: number, scale: HTMLElement): void => {
    const bounds = scale.getBoundingClientRect();
    setPlayhead(
      ((clientX - bounds.left) / Math.max(bounds.width, 1)) * timeline.duration,
    );
  };
  const timelineChannelLabel = (channel: StageTimelineChannel): string => {
    const keys: Record<StageTimelineChannel, MessageKey> = {
      position: "editors.stage.ui.trackPosition",
      rotation: "editors.stage.ui.trackRotation",
      scale: "editors.stage.ui.trackScale",
      motion: "editors.stage.ui.trackMotion",
      target: "editors.stage.ui.trackTarget",
      up: "editors.stage.ui.trackUp",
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
    if (!track.sourceId || !track.channel) return;
    if (track.kind === "camera-channel") {
      if (
        track.channel !== "position" &&
        track.channel !== "target" &&
        track.channel !== "up" &&
        track.channel !== "focalLength"
      ) return;
      const target: StageTimelineKeyframeAddTarget = {
        kind: "camera",
        sourceId: track.sourceId,
        channel: track.channel,
      };
      edit((current) => addStageTimelineKeyframeAt(current, target, timeRef.current));
      return;
    }
    if (track.kind !== "object-channel" || track.channel === "motion") return;
    if (
      track.channel !== "position" &&
      track.channel !== "rotation" &&
      track.channel !== "scale"
    ) return;
    const target: StageTimelineKeyframeAddTarget = {
      kind: "object",
      sourceId: track.sourceId,
      channel: track.channel,
    };
    edit((current) => addStageTimelineKeyframeAt(current, target, timeRef.current));
  };
  const removeTimelineKeyframe = (
    track: StageTimelineTrack,
    pointId: string,
  ): void => {
    if (!track.sourceId || !track.channel) return;
    let target: StageTimelineKeyframeTarget | undefined;
    if (track.kind === "camera-channel") {
      if (
        track.channel !== "position" &&
        track.channel !== "target" &&
        track.channel !== "up" &&
        track.channel !== "focalLength"
      )
        return;
      target = {
        kind: "camera",
        sourceId: track.sourceId,
        channel: track.channel,
        pointId,
      };
    } else if (
      track.kind === "object-channel" &&
      track.channel !== "motion" &&
      (track.channel === "position" ||
        track.channel === "rotation" ||
        track.channel === "scale")
    ) {
      target = {
        kind: "object",
        sourceId: track.sourceId,
        channel: track.channel,
        pointId,
      };
    }
    if (!target) return;
    edit((current) => removeStageTimelineKeyframe(current, target));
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
    if (!selectedIntervalTrack?.sourceId || !selectedIntervalTrack.channel || !selectedInterval)
      return undefined;
    if (selectedIntervalTrack.kind === "camera-channel") {
      if (
        selectedIntervalTrack.channel !== "position" &&
        selectedIntervalTrack.channel !== "target" &&
        selectedIntervalTrack.channel !== "up" &&
        selectedIntervalTrack.channel !== "focalLength"
      ) return undefined;
      return {
        kind: "camera",
        sourceId: selectedIntervalTrack.sourceId,
        channel: selectedIntervalTrack.channel,
        startPointId: selectedInterval.start.id,
        endPointId: selectedInterval.end.id,
      };
    }
    if (
      selectedIntervalTrack.kind !== "object-channel" ||
      (selectedIntervalTrack.channel !== "position" &&
        selectedIntervalTrack.channel !== "rotation" &&
        selectedIntervalTrack.channel !== "scale")
    ) return undefined;
    return {
      kind: "object",
      sourceId: selectedIntervalTrack.sourceId,
      channel: selectedIntervalTrack.channel,
      startPointId: selectedInterval.start.id,
      endPointId: selectedInterval.end.id,
    };
  })();
  const selectedTransition = selectedIntervalTarget
    ? stageTimelineIntervalTransition(stage, selectedIntervalTarget)
    : undefined;
  const installHistory = (next: StageHistory, transition?: "delete" | "undo" | "redo") => {
    if (next === history.current) return;
    const before = history.current.present;
    if (before.duration !== next.present.duration) setDurationNotice("");
    const source = previewSourceRef.current;
    const choiceRevision = previewChoiceRevision.current;
    if (transition === "undo") {
      const previous = previewFallbacks.current.get(before);
      if (previous?.before === next.present && previous.choiceRevision === choiceRevision &&
          previous.fallback === source) {
        installPreviewSource(previous.previousSource);
      }
    } else if (transition === "delete" || transition === "redo") {
      const fallback = resolveStagePreviewSource(next.present, source);
      if (fallback !== source) {
        previewFallbacks.current.set(next.present, {
          before,
          previousSource: source,
          fallback,
          choiceRevision,
        });
        installPreviewSource(fallback);
      }
    }
    history.current = next;
    stageRef.current = next.present;
    setHistoryState(next);
    setTime((current) => Math.min(current, next.present.duration));
    setPlaying(false);
    setRendered(null);
    setInserted(false);
    setError("");
    setAssetNotice("");
    // An undo, a redo or a merge can remove the selected block. A block that is no
    // longer in the document cannot stay selected, and nothing takes its place: a
    // block that redo brings back is not selected again without the user's action.
    const selectedBlock = selectedStoryboardBlockRef.current;
    if (
      selectedBlock !== null &&
      !next.present.shots.some((shot) => shot.id === selectedBlock)
    )
      setView({ type: "selectStoryboardBlock", blockId: null });
    const selectedCamera = selectedCameraRef.current;
    if (selectedCamera && !next.present.cameras.some((camera) => camera.id === selectedCamera))
      setSelectedCamera(next.present.cameras[0]?.id ?? null);
  };
  const edit = (
    operation: (value: LocalStageDocument) => LocalStageDocument,
  ) => {
    if(conversionHistoryBusy)return;
    try {
      installHistory(
        commitStageHistory(history.current, operation(stageRef.current)),
      );
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.editFailed"),
      );
    }
  };
  const beginValueDrag = () => {
    if (storyboardAppendingRef.current) return;
    valueDragBase.current ??= history.current;
  };
  const previewValueEdit = (
    operation: (value: LocalStageDocument) => LocalStageDocument,
  ) => {
    if (storyboardAppendingRef.current) return;
    if (!valueDragBase.current) {
      edit(operation);
      return;
    }
    try {
      const present = operation(stageRef.current);
      if (sameLocalStage(stageRef.current, present)) return;
      stageRef.current = present;
      setHistoryState((current) => ({ ...current, present, future: [] }));
      setPlaying(false);
      playingRef.current = false;
      setRendered(null);
      setInserted(false);
      setError("");
      setAssetNotice("");
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.editFailed"),
      );
    }
  };
  const commitValueEdit = (
    operation: (value: LocalStageDocument) => LocalStageDocument,
  ) => {
    const base = valueDragBase.current;
    if (!base) {
      edit(operation);
      return;
    }
    try {
      const present = operation(stageRef.current);
      valueDragBase.current = null;
      installHistory(commitStageHistory(base, present));
    } catch (reason) {
      valueDragBase.current = null;
      setError(
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.editFailed"),
      );
    }
  };
  const cancelValueDrag = () => {
    const base = valueDragBase.current;
    valueDragBase.current = null;
    if (!base || sameLocalStage(stageRef.current, base.present)) return;
    stageRef.current = base.present;
    setHistoryState(base);
    setTime((current) => Math.min(current, base.present.duration));
    setPlaying(false);
    playingRef.current = false;
    setRendered(null);
    setInserted(false);
    setError("");
    setAssetNotice("");
  };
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
  const conversionHistory = useRef<{before:LocalStageDocument;after:LocalStageDocument;commandId:string;cameraId:string;clip:CameraMoveClip}[]>([]);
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
    const navigationBasis=history.current;
    const next=navigateStageHistory(navigationBasis,direction);
    const conversion=conversionHistory.current.find(entry=>sameLocalStage(history.current.present,direction==='undo'?entry.after:entry.before) && sameLocalStage(next.present,direction==='undo'?entry.before:entry.after));
    if(conversion && onApplyCameraMove){
      setConversionHistoryBusy(true);
      void onApplyCameraMove({stage:history.current.present,cameraId:conversion.cameraId,clip:conversion.clip,applyStartingComposition:false,history:{direction,commandId:conversion.commandId}}).then(applied=>{
        committedStage.current=applied.stage;
        committedStills.current=stills;
        // A numeric gesture can preview without replacing history.current.
        // Never install a delayed inverse over that newer local content, or
        // treat unrelated newer server content as the expected history step.
        if(history.current!==navigationBasis ||
            !sameLocalStage(stageRef.current,navigationBasis.present) ||
            !sameLocalStage(applied.before,navigationBasis.present) ||
            !sameLocalStage(applied.stage,next.present))
          retainMovementDraft();
        installHistory({...next,present:applied.stage},direction);
      }).catch(error=>setError(error instanceof Error?error.message:String(error))).finally(()=>setConversionHistoryBusy(false));
      return;
    }
    installHistory(next, direction);
  };
  const editObject = (patch: Partial<StageObject>) => {
    if (selected)
      edit((current) =>
        editStageObjectAt(current, selected, timeRef.current, patch),
      );
  };
  const previewObject = (patch: Partial<StageObject>) => {
    if (selected)
      previewValueEdit((current) =>
        editStageObjectAt(current, selected, timeRef.current, patch),
      );
  };
  const commitObject = (patch: Partial<StageObject>) => {
    if (selected)
      commitValueEdit((current) =>
        editStageObjectAt(current, selected, timeRef.current, patch),
      );
  };
  const editCamera = (patch: Partial<StageCamera>) => {
    if (!selectedCameraId) return;
    edit((current) =>
      editStageCameraAt(
        current,
        selectedCameraId,
        timeRef.current,
        patch,
      ),
    );
  };
  /** Selects a camera and the end of it being edited, its body or its viewpoint. */
  const selectCameraEndpoint = (
    cameraId: string,
    endpoint: StageCameraEndpointKind,
  ) => setView({ type: "selectCameraEndpoint", cameraId, endpoint });
  const previewCamera = (patch: Partial<StageCamera>) => {
    if (!selectedCameraId) return;
    previewValueEdit((current) =>
      editStageCameraAt(
        current,
        selectedCameraId,
        timeRef.current,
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
        timeRef.current,
        patch,
      ),
    );
  };
  const updateClip = (id: string, patch: Partial<StageMotionClip>) => {
    if (object)
      editObject({
        motionClips: object.motionClips.map((clip) =>
          clip.id === id ? { ...clip, ...patch } : clip,
        ),
      });
  };
  const previewClip = (id: string, patch: Partial<StageMotionClip>) => {
    if (object)
      previewObject({
        motionClips: object.motionClips.map((clip) =>
          clip.id === id ? { ...clip, ...patch } : clip,
        ),
      });
  };
  const commitClip = (id: string, patch: Partial<StageMotionClip>) => {
    if (object)
      commitObject({
        motionClips: object.motionClips.map((clip) =>
          clip.id === id ? { ...clip, ...patch } : clip,
        ),
      });
  };
  const addMotionClip = () => {
    if (
      !object ||
      (object.kind !== "person" &&
        !(
          object.kind === "gltf" &&
          object.role === "character" &&
          object.hasAnimation
        ))
    )
      return;
    const start = timeRef.current;
    const next =
      object.motionClips.find((clip) => clip.start > start)?.start ??
      stage.duration;
    editObject({
      motionClips: [
        ...object.motionClips,
        {
          id: crypto.randomUUID(),
          start,
          duration: Math.min(2, next - start),
          motion: { preset: "walk", speed: 1, amount: 1 },
        },
      ],
    });
  };
  /** Adds one camera at a given pose and makes it the camera to work with: selected
   * here, active in the document and shown by the preview. Placing a preset is the only
   * way the interface adds a camera; it works the pose out from the subject and calls
   * this, so both start a camera the same way. */
  const addCamera = (pose: StageCamera) => {
    const id = crypto.randomUUID();
    edit((current) => ({
      ...current,
      activeCameraId: id,
      cameraSource: "camera",
      cameras: [
        ...current.cameras,
        {
          id,
          name: t("editors.stage.ui.cameraName", {
            number: current.cameras.length + 1,
          }),
          pose,
          keyframes: [],
        },
      ],
    }));
    setSelectedCamera(id);
    // The preview follows the camera that was added. It did so before through the
    // stored active camera this edit still writes; the preview source is now view state,
    // so it is told here, and nothing is written beyond the camera and its keys.
    choosePreviewSource({ kind: "camera", cameraId: id });
  };
  const removeCamera = () => {
    const current = stageRef.current;
    if (current.cameras.length <= 1 || storyboardPreviewRef.current ||
        storyboardDraggingRef.current) return;
    const cameraId = selectedCameraId ?? current.activeCameraId;
    void commitStoryboardEdit({ type: "deleteCamera", cameraId }, undefined, current.shots);
  };
  const gestureEdit = useRef(edit);
  gestureEdit.current = edit;
  const shortcut = useRef(navigate);
  shortcut.current = navigate;
  const selectedPose = () => {
    const selectedObjectId = selectedRef.current;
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
    const selectedObjectId = selectedRef.current;
    const item = stageRef.current.objects.find(
      (entry) => entry.id === selectedObjectId,
    );
    const group = current?.root.children.find(
      (child) => child.userData.objectId === selectedObjectId,
    );
    if (!current || !item || item.locked || !group) return;
    group.position.set(pose.position.x, pose.position.y, pose.position.z);
    group.rotation.set(pose.rotation.x, pose.rotation.y, pose.rotation.z);
    group.scale.set(pose.scale.x, pose.scale.y, pose.scale.z);
    gestureEdit.current((doc) =>
      item.keyframes.length
        ? editStageObjectAt(doc, item.id, timeRef.current, pose)
        : editStageObjectPlacement(doc, item.id, pose),
    );
  };
  const dropSelectedToGround = () => {
    const current = runtime.current;
    const selectedObjectId = selectedRef.current;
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
        target.closest(".cw-stage-move-editor") ||
        target.matches(
          "input:not([type=range]),textarea,select,[contenteditable=true]",
        )
      )
        return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") {
        event.preventDefault();
        event.stopPropagation();
        shortcut.current(event.shiftKey ? "redo" : "undo");
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      // A focused range slider owns its arrow keys; so does the page scroll.
      const arrows = event.key.startsWith("Arrow");
      if (
        arrows &&
        ((target instanceof HTMLInputElement && target.type === "range") ||
          (target instanceof Element && target.closest(".cw-stage-pip-drag")))
      )
        return;
      if (event.key === "1") {
        setView({ type: "setGizmo", gizmo: "translate" });
        return;
      }
      if (event.key === "2") {
        setView({ type: "setGizmo", gizmo: "rotate" });
        return;
      }
      if (event.key === "3") {
        setView({ type: "setGizmo", gizmo: "scale" });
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
      setView({ type: "cancelCameraPreset" });
  }, [hasSubjects, viewState.interactionMode]);

  useEffect(() => {
    active.current = true;
    const container = mount.current;
    if (!container) return;
    let renderer: THREE.WebGLRenderer;
    try {
      try {
        renderer = new THREE.WebGLRenderer({
          antialias: true,
          preserveDrawingBuffer: true,
        });
      } catch (first) {
        // Some drivers refuse multisample buffers or run out of context
        // slots under pressure; a plain context is enough to keep editing.
        console.debug("stage renderer retry without antialias", first);
        renderer = new THREE.WebGLRenderer({
          antialias: false,
          preserveDrawingBuffer: true,
        });
      }
    } catch (reason) {
      setError(
        t("editors.stage.ui.webglInit", {
          reason:
            reason instanceof Error ? reason.message : String(reason),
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
    applyStageEnvironment(scene, stageEnvironmentRef.current, undefined, renderer);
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
      const objects = stageRef.current.objects;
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
          canvasRect.left - containerRect.left +
          ((point.x + 1) / 2) * canvasRect.width,
        y:
          canvasRect.top - containerRect.top +
          ((1 - point.y) / 2) * canvasRect.height,
      };
    };
    const projectNameTags = () => {
      for (const [id, tag] of nameTags) {
        const child = root.children.find(
          (candidate) => candidate.userData.objectId === id,
        );
        if (!child) {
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
      const selectedId = selectedRef.current;
      const group = selectedId
        ? root.children.find(
            (child) => child.userData.objectId === selectedId,
          )
        : undefined;
      if (!group) return hideElevation();
      // The gizmo owns the transform during a drag, so the rendered subject is
      // measured as it stands now, never the saved pose.
      elevationBounds.setFromObject(group);
      const height = stageElevationHeight(elevationBounds.min.y);
      if (height === null) return hideElevation();
      const split = splitRef.current;
      const layerWidth = split.open
        ? Math.round(renderSize.x * split.ratio)
        : renderSize.x;
      if (!elevationShown) {
        elevationShown = true;
        elevationLayer.style.display = "";
      }
      // The layer stops where the working pane does, so nothing of it can
      // cross into the split view's camera pane.
      elevationLayer.style.width = split.open ? `${layerWidth}px` : "";
      const translate = translateRef.current;
      const value = formatStageElevation(height);
      const text = translate("editors.stage.ui.elevationValue", {
        height: value,
      });
      if (text.length !== elevationText.length || translate !== elevationTranslate) {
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
        width: layerWidth,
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
        x + elevationSize.width <= layerWidth &&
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
      playingRef.current = false;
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
          playingRef.current = false;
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
          gestureEdit.current((current) =>
            editStageCameraEndpointAt(
              current,
              endpoint.cameraId,
              endpoint.kind,
              timeRef.current,
              vector(group.position),
            ),
          );
          return;
        }
        const item = stageRef.current.objects.find(
          (entry) => entry.id === group.userData.objectId,
        );
        if (!item) return;
        const pose = {
          position: vector(group.position),
          rotation: vector(group.rotation),
          scale: vector(group.scale),
        };
        gestureEdit.current((current) =>
          item.keyframes.length
            ? editStageObjectAt(current, item.id, timeRef.current, pose)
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
        gizmoPointerDown = Boolean(
          translate.axis || rotate.axis || scale.axis,
        );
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
          if (candidate) return candidate;
        }
        return undefined;
      };
      // Camera presets are a two-step interaction: choose the preset first,
      // then choose the scene subject that owns the new camera. Empty-space
      // clicks and camera guides do not consume the armed preset.
      if (pendingCameraPresetRef.current && !viewfinderRef.current) {
        const objectId = pick(root.children)?.userData.objectId;
        if (typeof objectId === "string") {
          const preset = pendingCameraPresetRef.current;
          pendingCameraPresetRef.current = null;
          cameraPresetPlacementRef.current(preset, objectId);
        }
        return;
      }
      // An armed object placement lands where the click meets the ground plane;
      // placement stays disabled while the viewfinder reframes the view.
      if (pendingPlacementRef.current && !viewfinderRef.current) {
        const hit = raycaster.ray.intersectPlane(
          new THREE.Plane(new THREE.Vector3(0, 1, 0), 0),
          new THREE.Vector3(),
        );
        if (hit) placeRef.current(hit.x, hit.z);
        return;
      }
      let found: THREE.Object3D | undefined;
      const source = previewSourceRef.current;
      const at = stagePreviewFrameTime(previewStageRef.current, source, timeRef.current);
      if (viewfinderRef.current && !splitRef.current.open) {
        // The viewfinder is a camera's picture, drawn through the preview camera and
        // without the rigs, so it is read through that camera and never picks an
        // endpoint: those are clicked in the director view alone.
        const throughPreview = () => {
          root.updateMatrixWorld(true);
          raycaster.setFromCamera(pointer, poseCameraFor(source, at, stageAspectNow()));
          return pick(root.children);
        };
        // Past the Storyboard's last block the picture holds that frame while the
        // playhead runs on; pick what is shown unless a drag owns the objects.
        if (at < timeRef.current && !gizmoOwnsObjects())
          found = withHeldObjects(source, at, throughPreview);
        else found = throughPreview();
        root.updateMatrixWorld(true);
      } else {
        found = pick(
          viewfinderRef.current
            ? root.children
            : [...root.children, ...cameraHelpers.children],
        );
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
      aspectOf(stageOutputSize(stageRef.current.aspectRatio));
    /** Pose the picture-in-picture camera for a preview source at the playhead: the
     * camera a split tab names, or the one a Storyboard or a pinned camera shows. A
     * camera may have an aspect of its own: the preview then takes that camera's
     * shape, unless the surface it is drawn into fixes one. */
    const poseCameraFor = (source: StagePreviewSource, at: number, aspect?: number) => {
      const stage = previewStageRef.current;
      const liveCameraId = stagePreviewCameraId(
        stage,
        source,
        at,
      );
      // A split view or monitor can outlive the rig it references; fall back to the
      // default camera instead of throwing inside the frame loop.
      const pose = liveCameraId
        ? sampleStageCamera(stage, liveCameraId, at, t)
        : defaultStageCamera();
      const up = liveCameraId
        ? sampleStageCameraUp(stage, liveCameraId, at)
        : { x: 0, y: 1, z: 0 };
      poseStagePreviewCamera(
        pipCamera,
        pose,
        up,
        aspect ?? previewAspectOf(stage, source),
        liveFovRef.current ?? pose.fov,
      );
      return pipCamera;
    };
    // Reuse the sampled endpoint while the transport keeps running past it.
    let held: { stage: LocalStageDocument; time: number; sample: StageSample } | undefined;
    const gizmoOwnsObjects = () => translate.dragging || rotate.dragging || scale.dragging;
    const withHeldObjects = <T,>(source: StagePreviewSource, at: number, run: () => T): T => {
      const stage = previewStageRef.current;
      if (!held || held.stage !== stage || held.time !== at)
        held = { stage, time: at, sample: sampleStagePreview(stage, source, at, t) };
      displayObjects(current, held.sample);
      try {
        return run();
      } finally {
        displayObjects(current, editingSampleRef.current);
      }
    };
    const renderPreview = (source: StagePreviewSource, aspect?: number) => {
      const at = stagePreviewFrameTime(previewStageRef.current, source, timeRef.current);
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
        if (at === timeRef.current || gizmoOwnsObjects()) renderFrame();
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
      if (movementPreviewOpen.current) return;
      // The fullscreen overlay can finish its flex/layout pass after the
      // effect's first measurement. Reconcile before drawing so the camera,
      // gizmo and pointer projection always use the same visible CSS box.
      resize();
      pipCanvas.style.display = "none";
      if (!viewfinderRef.current && movementKeys.size) {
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
        if (movementKeys.has("s"))
          stride.addScaledVector(forward, -planarSpeed);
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
      const flags = viewRef.current;
      const environment = projectStageEnvironment(stageRef.current);
      ground.visible = environment.ground.visible && flags.ground;
      grid.visible = stageRef.current.grid && flags.grid;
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
          (candidate) => candidate.userData.objectId === selectedRef.current,
        );
        if (child) {
          child.getWorldPosition(nameAnchor);
          const box = new THREE.Box3().setFromObject(child);
          nameAnchor.y = (box.isEmpty() ? 1 : box.max.y) + 0.45;
          nameAnchor.project(camera);
          const onscreen =
            nameAnchor.z > -1 && nameAnchor.z < 1 && nameAnchor.x > -1 &&
            nameAnchor.x < 1 && nameAnchor.y > -1 && nameAnchor.y < 1;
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
      if (viewfinderRef.current || renderProgressRef.current !== null)
        hideElevation();
      else updateElevation();
      renderer.setViewport(0, 0, logicalWidth, logicalHeight);
      if (splitRef.current.open) {
        // Split view: the working orbit keeps the left share. The chosen tab fills
        // the right pane at the pane's own aspect: one camera, or the Storyboard
        // sampled the way a Storyboard preview is.
        const { ratio, cameraId } = splitRef.current;
        const width = logicalWidth;
        const height = logicalHeight;
        const splitWidth = Math.round(width * ratio);
        const paneAspect = (width - splitWidth) / height;
        renderer.setScissorTest(true);
        renderer.setViewport(0, 0, splitWidth, height);
        renderer.setScissor(0, 0, splitWidth, height);
        setStageGroundReveal(ground, revealUnderground);
        updateStageInfiniteGrid(grid, camera);
        renderer.render(scene, camera);
        renderer.setViewport(splitWidth, 0, width - splitWidth, height);
        renderer.setScissor(splitWidth, 0, width - splitWidth, height);
        setStageGroundReveal(ground, false);
        // The right pane always shows the chosen tab; duplicating the working
        // camera there would waste the pane.
        renderPreview(
          cameraId === null ? STORYBOARD_PREVIEW : { kind: "camera", cameraId },
          paneAspect,
        );
        renderer.setScissorTest(false);
        return;
      }
      // Viewfinder renders the camera the preview shows as the main view; the preview
      // pass keeps the orbit view so the working frame is never lost.
      if (viewfinderRef.current) {
        setStageGroundReveal(ground, false);
        renderPreview(previewSourceRef.current, stageAspectNow());
      } else {
        setStageGroundReveal(ground, revealUnderground);
        updateStageInfiniteGrid(grid, camera);
        renderer.render(scene, camera);
      }
      const pipFrame = pipFrameRef.current;
      if (cameraPreviewRef.current && !viewfinderRef.current && pipFrame) {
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
        renderPreview(previewSourceRef.current);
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
      ground.visible = stageEnvironmentRef.current.ground.visible;
      setStageGroundReveal(ground, false);
      tintStageSelection(root, null);
      return () => {
        for (const restore of gizmos) restore();
        cameraHelpers.visible = rigsVisible;
        helpers.visible = helpersVisible;
        grid.visible = gridVisible;
        ground.visible = groundVisible;
        setStageGroundReveal(ground, groundRevealed);
        tintStageSelection(root, selectedRef.current);
      };
    };
    storyboardThumbnail.current = (cameraId, start) => {
      // A gizmo drag owns the objects' transforms until it ends. Posing them for a
      // picture would take them from under the drag, so the picture waits for it.
      if (translate.dragging || rotate.dragging || scale.dragging)
        return { kind: "wait" };
      const stage = stageRef.current;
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
            sampleStageCameraUp(stage, cameraId, start),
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
  }, []);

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
          if (child instanceof THREE.Mesh) {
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
      const sampledUp=sampleStageCameraUp(stage,rig.id,time);
      setStageCameraUp(helper.camera,sampledUp);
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
            createImportedRuntime(group, loaded.animations),
          );
          sceneGained();
          const needsThumbnail = !item.thumbnailCapture && !item.thumbnailSource;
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
  }, [stage.objects, ready, t]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    applyStageEnvironment(
      current.scene,
      stageEnvironment,
      stageEnvironment.ground.visible && viewRef.current.ground,
      current.renderer,
    );
    current.grid.visible = stage.grid;
  }, [stage, stageEnvironment, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    let cancelled = false;
    const isCurrent = () =>
      !cancelled && runtime.current === current && stageEnvironmentRef.current === stageEnvironment;
    // A background image is a texture the scene loads after the colour is in.
    const loadsTexture = Boolean(stageEnvironment.backgroundAsset) && Boolean(resolveAssetUrl);
    void applyStageBackground(current.scene, stageEnvironment, resolveAssetUrl, isCurrent).then((available) => {
      if (!isCurrent()) return;
      // Until the texture arrives the scene shows the plain colour, so a picture
      // made meanwhile is made again, whether the texture arrived or could not.
      if (loadsTexture) sceneGained();
      if (stageEnvironment.backgroundAsset && !available)
        setAssetNotice(t("editors.stage.ui.backgroundAssetUnavailable"));
    });
    return () => { cancelled = true; };
  }, [stageEnvironment, ready, resolveAssetUrl, t]);
  // Rebuild the motion paths and height guides whenever the trajectories
  // or the objects change; visibility itself is a per-frame view flag.
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    disposeObject(current.helpers);
    current.helpers.clear();
    const box = new THREE.Box3();
    for (const object of stage.objects) {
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
        : !!item && !item.locked;
      if (allowed && target && renderProgress === null && visible) {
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
    const initial = timeRef.current,
      start = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const next = Math.min(
        stageRef.current.duration,
        initial + (now - start) / 1000,
      );
      setTime(next);
      if (next >= stageRef.current.duration) {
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
    return (backgroundAssets ?? []).filter((asset) => {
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
    const pose = sampleStage(stageRef.current, timeRef.current).objects.find(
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
            rotation: { x: 0, y: 0, z: 0 },
            scale: { x: 1, y: 1, z: 1 },
            visible: true,
            locked: false,
            opacity: 1,
            keyframes: [],
            motionClips: [],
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
  placeRef.current = (x, z) => {
    const placement = pendingPlacementRef.current;
    if (!placement) return;
    const source = placement.sourceObjectId
      ? stageRef.current.objects.find(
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
      previewSourceRef.current,
      timeRef.current,
    ) ?? doc.activeCameraId;
  /** Places a new camera with a preset beside the subject the director clicked: the
   * preset's offset is turned to follow the subject's facing. It ends the armed
   * placement; adding the camera itself is the one path every camera is added by. */
  const addCameraForPreset = (
    preset: CameraPresetId,
    objectId: string,
  ) => {
    const subject = sampleStage(stageRef.current, timeRef.current).objects.find(
      (entry) => entry.id === objectId,
    );
    if (!subject) return;
    addCamera(cameraPresetPoseForObject(preset, subject));
    setPendingCameraPreset(null);
  };
  cameraPresetPlacementRef.current = addCameraForPreset;
  const armCameraPreset = (preset: CameraPresetId) =>
    setPendingCameraPreset(preset);
  const commitLiveFov = () => {
    const fov = liveFov.current;
    liveFov.current = null;
    if (fov === null) return;
    gestureEdit.current((doc) =>
      // Only the field of view is passed: the camera keeps the rest of its own pose.
      editStageCameraAt(doc, poseCommitCameraId(doc), timeRef.current, { fov }),
    );
  };
  const duplicateObject = () => {
    if (!selected) return;
    const source = stageRef.current.objects.find(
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
    const source = stageRef.current.objects.find(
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
      captureStagePreviewFrame(current, previewSourceRef.current, timeRef.current),
    );
  /** Capture an encoder-sized frame from the current stage sampler. */
  const captureOutputStill = () => {
    const current = runtime.current;
    if (!current) throw new Error(t("editors.stage.ui.rendererNotReady"));
    const size = stageOutputSize(stageRef.current.aspectRatio);
    const dom = current.renderer.domElement;
    // setSize() takes CSS units while the drawing buffer multiplies by the
    // pixel ratio; save CSS units and pin the ratio to 1 so the still is
    // captured at exactly the encoder resolution on high-DPI displays.
    const previous = current.renderer.getSize(new THREE.Vector2());
    const ratio = current.renderer.getPixelRatio();
    const environment = projectStageEnvironment(
      parseLocalStageValue(stageRef.current, t),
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
    const source = previewSourceRef.current;
    const frame = sampleStagePreview(stageRef.current, source, timeRef.current, t);
    const shape = aspectOf(size);
    const stillCamera = new THREE.PerspectiveCamera(frame.camera.fov, shape, 0.05, 1000);
    poseStagePreviewCamera(
      stillCamera,
      frame.camera,
      sampleStageCameraUp(
        stageRef.current,
        frame.cameraId,
        stagePreviewFrameTime(stageRef.current, source, timeRef.current),
      ),
      shape,
    );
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
      const restoredEnvironment = stageEnvironmentRef.current;
      applyStageEnvironment(
        current.scene,
        restoredEnvironment,
        restoredEnvironment.ground.visible && viewRef.current.ground,
        current.renderer,
      );
      const stillBackgroundIsCurrent = () =>
        active.current && runtime.current === current && stageEnvironmentRef.current === restoredEnvironment;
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
          Boolean(restoredEnvironment.backgroundAsset) &&
          Boolean(resolveAssetUrl)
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
      displayObjects(current, editingSampleRef.current);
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
    const current = stageRef.current;
    if (!current.cameras.some((camera) => camera.id === cameraId)) return;
    setPlaying(false);
    const start = Math.min(
      timeRef.current,
      Math.max(0, current.duration - 1 / current.fps),
    );
    setMovementDraft({
      cameraId,
      mainTime: timeRef.current,
      clip: existing ?? {
        id: crypto.randomUUID(),
        name: "",
        presetId,
        algorithmVersion: CAMERA_MOVE_PRESETS.find(p => p.id === presetId)!.algorithmVersion,
        start,
        duration: Math.min(2, current.duration - start),
        startingPose: sampleStageCamera(current, cameraId, start),
        parameters: cameraMoveDefaultParameters(presetId, sampleStageCamera(current, cameraId, start), sampleStageCameraUp(current, cameraId, start)),
        easing: { kind: "linear" },
      },
    });
  };
  const captureMovement = (
    draft: LocalStageDocument,
    cameraId: string,
    time: number,
    view: "scene" | "camera" = "camera",
    sceneCamera?: StageCamera,
  ) => {
    const current = runtime.current;
    if (!current) throw new Error(t("editors.stage.ui.rendererNotReady"));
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
      moves.find((value) => value.id === clip?.id) ?? moves.at(-1);
    if (view === "scene") {
      const points = selected ? Array.from({ length: 33 }, (_, index) => {
        const pose = sampleStageCamera(draft,cameraId,selected.start+selected.duration*index/32,t);
        const position = isAngularMove(selected.presetId) ? pose.target : pose.position;
        return new THREE.Vector3(position.x, position.y, position.z);
      }) : [sample.camera.position, sample.camera.target].map(position => new THREE.Vector3(position.x, position.y, position.z));
      if (selected) {
        overlays.add(
          new THREE.Line(
            new THREE.BufferGeometry().setFromPoints(points),
            new THREE.LineBasicMaterial({ color: 0xbda0ff, depthTest: false }),
          ),
        );
        for (const position of [points[0]!, points.at(-1)!]) {
          const marker = new THREE.Mesh(
            new THREE.SphereGeometry(0.12, 12, 8),
            new THREE.MeshBasicMaterial({ color: 0xbda0ff, depthTest: false }),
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
            poseStagePreviewCamera(markerCamera,pose,sampleStageCameraUp(draft,cameraId,at),1);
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
    const scale = Math.min(
      3,
      current.renderer.domElement.width / thumbnailSize.width,
      current.renderer.domElement.height / thumbnailSize.height,
    );
    try {
      const image = captureStageStoryboardThumbnail(
        {
          renderer: current.renderer,
          scene: current.scene,
          hideViewport: () => {
            const restore = hideDirectorOnlyLayers(current);
            if (view === "scene") current.scene.add(overlays);
            return () => {
              overlays.removeFromParent();
              restore();
            };
          },
          pose: (frame) => displayObjects(current, frame),
          show: () => {
            displayObjects(current, editingSampleRef.current);
            current.renderer.render(current.scene, current.camera);
          },
        },
        sample,
        view === "scene"
          ? { x: 0, y: 1, z: 0 }
          : sampleStageCameraUp(draft, cameraId, time),
        {
          width: Math.floor(thumbnailSize.width * scale),
          height: Math.floor(thumbnailSize.height * scale),
        },
      );
      return { image, camera: sample.camera };
    } finally {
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
      ? stageWithCameraMove(stageRef.current, cameraId, composition, true)
      : stageRef.current;
    const next = parseLocalStageValue(
      {
        ...basis,
        cameras: basis.cameras.map((camera) =>
          camera.id === cameraId ? { ...camera, moveClips: clips } : camera,
        ),
      },
      t,
    );
    if (sameLocalStage(stageRef.current, next)) {
      setMovementDraft(null);
      return;
    }
    if ((await onApply(next, stills)) === false)
      throw new Error(t("editors.commit.notSaved"));
    committedStage.current = next;
    committedStills.current = stills;
    installHistory(commitStageHistory(history.current, next));
    setMovementDraft(null);
    setAssetNotice(t("cameraMove.saved"));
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
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.screenshotFailed"),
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
  const toggleStill = (id: string) =>
    setView({ type: "toggleStillSelection", stillId: id });
  const deleteSelectedStills = () => {
    setStills((current) =>
      current.filter((item) => !selectedStills.has(item.id)),
    );
    setView({ type: "clearStillSelection" });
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
      const publisher = onPrepareRender
        ? await onPrepareRender(
            parseLocalStageValue(stageRef.current, t),
            stills,
          )
        : onRender;
      // What just committed is the new baseline for the close guard and the
      // auto-poster rule. Do not advance it when preparation failed.
      committedStills.current = stills;
      committedStage.current = stageRef.current;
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
            reason instanceof Error
              ? reason.message
              : t("editors.stage.ui.addCanvasFailed"),
          );
        }
      }
      setAssetNotice(
        t("editors.stage.ui.stillsAddedToCanvas", { count: added }),
      );
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.addCanvasFailed"),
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
    setView({
      type: "openExport",
      source: stageRef.current.shots.length
        ? "storyboard"
        : resolved.kind === "camera"
          ? resolved.cameraId
          : stageRef.current.activeCameraId,
      clarity: exportClarity,
      // Seed the dialog from the persisted document once. Submit reads the
      // dialog state so a user's later FPS choice remains authoritative.
      fps: stage.fps,
    });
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
    const starting = stageRef.current;
    try {
      const contents = await file.text();
      if (storyboardAppendingRef.current || storyboardEditPendingRef.current || stageRef.current !== starting) return;
      const next = parseImportedStageValue(JSON.parse(contents), t);
      const foreign = isRegisteredAsset
        ? unregisteredStageAssets(next, isRegisteredAsset)
        : [];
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
          reason instanceof Error
            ? reason.message
            : t("editors.stage.ui.importFailed"),
        );
    }
  };
  const importAsset = async (file: File) => {
    const lowerName = file.name.toLowerCase();
    let source: string | undefined;
    try {
      if (!lowerName.endsWith(".glb") && !lowerName.endsWith(".gltf"))
        throw new Error(t("editors.stage.ui.assetUnsupported"));
      if (file.size > STAGE_ASSET_MAX_BYTES)
        throw new Error(
          t("editors.stage.ui.assetTooLarge", {
            name: file.name,
            size: STAGE_ASSET_MAX_BYTES / 1024 / 1024,
          }),
        );
      const probed = probeStageAsset(await file.arrayBuffer());
      if (probed === "corrupt")
        throw new Error(t("editors.stage.ui.assetCorrupt", { name: file.name }));
      if (!probed)
        throw new Error(
          t("editors.stage.ui.assetLoadFailed", { name: file.name }),
        );
      if (probed.external)
        throw new Error(t("editors.stage.ui.assetUnsupported"));
      const url = URL.createObjectURL(file);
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
      const name = file.name.replace(/\.(?:glb|gltf)$/i, "") || file.name;
      const importedGroundY = groundedPositionY(
        loaded.scene,
        0,
        STAGE_GROUND_LEVEL,
      );
      const importedObject: StageObject = {
        id,
        kind: "gltf",
        name,
        color: "#b8c5ff",
        role: assetRole,
        format: probed.format,
        source,
        animationNames: loaded.animations.map(
          // Fallback must match the backend probe's animation_{index}.
          (clip, index) => clip.name.trim() || `animation_${index}`,
        ),
        hasAnimation: loaded.animations.length > 0,
        position: { x: 0, y: importedGroundY, z: 0 },
        rotation: { x: 0, y: 0, z: 0 },
        scale: { x: 1, y: 1, z: 1 },
        visible: true,
        locked: false,
        opacity: 1,
        keyframes: [],
        motionClips: [],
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
            rotation: { x: 0, y: 0, z: 0 },
            scale: { x: 1, y: 1, z: 1 },
            visible: true,
            locked: false,
            opacity: 1,
            keyframes: [],
            motionClips: [],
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
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.assetLoadFailed", { name: file.name }),
      );
    }
  };

  const importBackground = async (file: File) => {
    if (!onImportBackground || backgroundImporting) return;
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
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.backgroundImportFailed", { name: file.name }),
      );
    } finally {
      if (active.current) setBackgroundImporting(false);
    }
  };

  const renderVideo = async (
    source: string,
    clarity: number,
    fps: number,
  ) => {
    if (!runtime.current) return;
    const previewRuntime = runtime.current;
    const controller = new AbortController();
    exporting.current?.abort();
    exporting.current = controller;
    const exportStage = parseLocalStageValue(stageRef.current, t);
    // Freeze the dialog selection and the stage before preparing publication.
    const size = stageOutputSize(exportStage.aspectRatio, clarity);
    setPlaying(false);
    setError("");
    setRendered(null);
    setInserted(false);
    setRenderProgress(0);
    let scene: THREE.Scene | undefined;
    const materials = new Map<THREE.Material, THREE.Material>();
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
      const plan = stageExportPlan(exportStage, source, t);
      const directorPlan = {
        cameraSource: source === "storyboard" ? "storyboard" : "camera",
        ...(source === "storyboard" ? {} : { cameraId: source }),
        width: size.width,
        height: size.height,
        durationSeconds: plan.duration,
        frameRate: fps,
      } satisfies DirectorOutputPlanInput;
      // The render's publication freezes the stage AND the stills draft:
      // captures made before this render are pinned with it, and the
      // committed baselines advance so the close guard stops nagging.
      renderPublisher.current = onPrepareRender
        ? await onPrepareRender(exportStage, stills, directorPlan)
        : onRender;
      committedStills.current = stills;
      committedStage.current = exportStage;
      controller.signal.throwIfAborted();
      // Snapshot the scene only after preparation: a model whose preview
      // load lands while preparing would otherwise export as its placeholder.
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
        const source =
          (cached ? await cached.catch(() => undefined) : undefined)?.scene ??
          binding.root.children[0];
        if (!item || !cloned || !source) continue;
        const replacement = cloneImportedAsset(item, {
          scene: source,
          animations: binding.clips,
        });
        root.remove(cloned);
        root.add(replacement);
        renderImported.set(id, createImportedRuntime(replacement, binding.clips));
      }
      scene.traverse((child) => {
        if (!(child instanceof THREE.Mesh)) return;
        const clone = (source: THREE.Material) => {
          let material = materials.get(source);
          if (!material) {
            material = source.clone();
            if (material instanceof THREE.MeshStandardMaterial)
              material.emissive.set("#000000");
            materials.set(source, material);
          }
          return material;
        };
        child.material = Array.isArray(child.material)
          ? child.material.map(clone)
          : clone(child.material);
      });
      renderer = new THREE.WebGLRenderer({ antialias: true });
      renderer.setSize(size.width, size.height);
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      applyStageEnvironment(scene, projectStageEnvironment(exportStage), undefined, renderer);
      await applyStageBackground(scene, projectStageEnvironment(exportStage), resolveAssetUrl);
      renderer.shadowMap.enabled = true;
      const camera = new THREE.PerspectiveCamera(
        45,
        size.width / size.height,
        0.05,
        1000,
      );
      const blob = await encodeMp4({
        canvas: renderer.domElement,
        duration: plan.duration,
        fps,
        millisecondEndpoint: source === "storyboard",
        signal: controller.signal,
        progress: setRenderProgress,
        draw: (at) => {
          const pose = plan.sampleAt(at);
          poseStagePreviewCamera(camera,pose.camera,plan.upAt(at),size.width/size.height);
          for (const child of root.children) {
            const object = pose.objects.find(
              (item) => item.id === child.userData.objectId,
            );
            if (object) {
              applyTransform(child, object);
              child.visible = object.visible;
              child.traverse((descendant) => {
                if (descendant instanceof THREE.Mesh) {
                  const material = descendant.material as THREE.MeshStandardMaterial;
                  material.transparent = object.opacity < 1 || material.transparent;
                  material.opacity = object.opacity;
                }
              });
              poseJoints(child, object);
              applyImportedAnimation(renderImported, object);
            }
          }
          renderer!.render(scene!, camera);
        },
      });
      if (active.current && !controller.signal.aborted) {
        setRendered(blob);
        setRenderedAt({ width: size.width, height: size.height, fps });
      }
    } catch (reason) {
      if (active.current && !controller.signal.aborted)
        setError(
          reason instanceof Error
            ? reason.message
            : t("editors.stage.ui.exportFailed"),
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
          reason instanceof Error
            ? reason.message
            : t("editors.stage.ui.addCanvasFailed"),
        );
    } finally {
      if (active.current) setRenderProgress(null);
    }
  };
  const applyEdits = () =>
    onApply(
      parseLocalStageValue(stageRef.current, t),
      // The drawer draft is the source of truth: captures, deletions and
      // pinned items all commit as one list. A fresh stage with no history
      // of stills pins a poster so the canvas keeps a preview. The baseline
      // is the last committed state, not the mount-time node props, so a
      // mid-session prepare does not resurrect a deleted drawer.
      stills.length || committedStills.current.length
        ? stills
        : runtime.current
          ? [{ id: crypto.randomUUID(), capture: captureOutputStill() }]
          : stills,
    );
  // Drawer edits (captures, deletions) are unsaved work the close guard
  // must catch even when the stage itself is untouched. Both baselines
  // advance on every mid-session prepare, so a committed export stops
  // counting as unsaved.
  const stillsDirty =
    stills.length !== committedStills.current.length ||
    stills.some(
      (item, index) =>
        item.capture !== committedStills.current[index]?.capture ||
        item.asset?.assetId !== committedStills.current[index]?.asset?.assetId,
    );
  const stageBaseline = committedStage.current ?? loadedStage.current;
  const dirty = stillsDirty || !sameLocalStage(stageBaseline, stage);
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;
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
    if (!onAppendStoryboard || storyboardAppendingRef.current || storyboardBusyNow() ||
        valueDragBase.current || commit.saving || renderProgress !== null) return;
    storyboardAppendingRef.current = true;
    setStoryboardAppending(true);
    setError("");
    try {
      const draftDirty = dirtyRef.current;
      if (draftDirty) {
        // What is sent is what becomes the committed baseline, even if the draft
        // moves on while the save is in flight.
        const saved = stageRef.current;
        if ((await onApply(parseLocalStageValue(saved, t), stills)) === false)
          throw new Error(t("editors.commit.notSaved"));
        committedStills.current = stills;
        committedStage.current = saved;
      }
      const block = await onAppendStoryboard({
        cameraId,
        blockId: crypto.randomUUID(),
        savedDraft: draftDirty,
      });
      if (!active.current) return;
      // The user may have kept editing while the command was in flight: the block is
      // merged onto the draft as it is now, never onto a copy from before.
      installHistory(
        commitStageHistory(
          history.current,
          mergeStageStoryboardBlock(stageRef.current, block, t),
        ),
      );
      // The project now holds the committed stage plus the stored block.
      committedStage.current = mergeStageStoryboardBlock(
        committedStage.current ?? loadedStage.current,
        block,
        t,
      );
      // The new block is the selected one and its camera the selected camera; the
      // playhead jumps to the block's start. None of this writes the document.
      selectStoryboardBlock(block.id, block.cameraId);
      setPlayhead(block.start);
    } catch (reason) {
      if (active.current)
        setError(
          reason instanceof Error
            ? reason.message
            : t("editors.stage.ui.editFailed"),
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
    if (!onEditStoryboard || storyboardEditPendingRef.current ||
        storyboardAppendingRef.current || !sameStageStoryboard(stageRef.current.shots, before)) {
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
    const playheadBefore = landing === undefined ? undefined : timeRef.current;
    if (landing !== undefined) {
      setPlaying(false);
      setTime(landing);
    }
    try {
      const saved = committedStage.current ?? loadedStage.current;
      const starting = stageRef.current;
      const deleting = operation.type === "deleteCamera" || operation.type === "delete";
      const needsDraft = deleting || operation.type === "setDuration"
        ? dirtyRef.current
        : starting.duration !== saved.duration || !sameStageStoryboard(starting.shots, saved.shots);
      const draftData = needsDraft
        ? { localStage: parseLocalStageValue(starting, t), stills }
        : undefined;
      const receipt = await onEditStoryboard({ ...operation, before, draft: draftData });
      if (!active.current) return;
      const cameraId = operation.type === "deleteCamera" ? operation.cameraId : null;
      const basis = needsDraft ? starting : saved;
      const applyReceipt = (stage: LocalStageDocument): LocalStageDocument => ({
        ...stage,
        shots: receipt.shots,
        duration: receipt.durationChange?.appliedDuration ?? stage.duration,
        ...(cameraId ? { cameras: stage.cameras.filter((camera) => camera.id !== cameraId) } : {}),
        activeCameraId: stage.activeCameraId === basis.activeCameraId || stage.activeCameraId === cameraId
          ? receipt.activeCameraId : stage.activeCameraId,
        cameraSource: stage.cameraSource === basis.cameraSource || !receipt.shots.length
          ? receipt.cameraSource : stage.cameraSource,
      });
      committedStage.current = applyReceipt(basis);
      if (needsDraft) committedStills.current = stills;
      // Keep unrelated draft changes made while the command was in flight.
      const draft = stageRef.current;
      if (sameStageStoryboard(draft.shots, before)) {
        installHistory(
          commitStageHistory(history.current, applyReceipt(draft)),
          deleting ? "delete" : undefined,
        );
        if (operation.type === "reorder" && block) {
          selectStoryboardBlock(block.id, block.cameraId);
          // The playhead went to where the drag would start the block from, read from
          // the Storyboard as it was. The server says where it stored the block: where
          // that is another time, and the user has not moved the playhead since, the
          // playhead follows the block there. The user's own move always wins.
          const stored = receipt.shots.find((shot) => shot.id === block.id);
          if (stored && landing !== undefined && stored.start !== landing &&
              timeRef.current === landing)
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
        setError(reason instanceof Error ? reason.message : t("editors.stage.ui.editFailed"));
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
                const unsaved = stageRef.current.objects.filter(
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
                      ...stageRef.current,
                      objects: stageRef.current.objects.map(
                        ({ source: _source, ...object }) => object,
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
      <StagePanelHeading icon="☷">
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
                onClick={() => setView({ type: "toggleTreeGroup", group })}
              >
                <span
                  className="cw-stage-tree-chevron"
                  data-expanded={treeGroups[group]}
                  aria-hidden="true"
                />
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
                        <span style={{ background: item.color }} />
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
                        ◎
                      </button>
                    </div>
                  ))}
            </div>
          ))}
          <div role="group">
            <button
              className="cw-stage-tree-head"
              aria-expanded={treeGroups.cameras}
              onClick={() => setView({ type: "toggleTreeGroup", group: "cameras" })}
            >
              <span
                className="cw-stage-tree-chevron"
                data-expanded={treeGroups.cameras}
                aria-hidden="true"
              />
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
                          ◉
                        </span>
                        {rig.name}
                      </button>
                      <button
                        className="cw-stage-row-action"
                        aria-label={t("editors.stage.ui.splitPreview", {
                          name: rig.name,
                        })}
                        onClick={() => {
                          setView({ type: "openSplit", cameraId: rig.id });
                        }}
                      >
                        ↗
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
                          ⊙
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
            // Use the shared stylesheet defaults until the user resizes.
            ...(stageLayout.leftWidth !== LAYOUT_LIMITS.left.fallback
              ? { "--stage-left-width": `${stageLayout.leftWidth}px` }
              : {}),
            ...(stageLayout.rightWidth !== LAYOUT_LIMITS.right.fallback
              ? { "--stage-right-width": `${stageLayout.rightWidth}px` }
              : {}),
            "--stage-bottom-height": `${stageLayout.timelineHeight}px`,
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
            else if (pendingPlacementRef.current) setPendingKind(null);
            else if (pendingCameraPresetRef.current)
              setPendingCameraPreset(null);
            else requestClose();
          }
          if (event.key === "Tab") {
            const elements = [
              ...(consoleRef.current?.querySelectorAll<HTMLElement>(
                'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex="0"]',
              ) ?? []),
            ];
            const first = elements[0],
              last = elements.at(-1);
            if (!first || !last) {
              event.preventDefault();
              return;
            }
            if (
              event.shiftKey &&
              (document.activeElement === first ||
                document.activeElement === consoleRef.current)
            ) {
              event.preventDefault();
              last.focus();
            }
            if (
              !event.shiftKey &&
              (document.activeElement === last ||
                document.activeElement === consoleRef.current)
            ) {
              event.preventDefault();
              first.focus();
            }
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
          onClick={() => setView({ type: "setGizmo", gizmo: "select" })}
        >
          {t("editors.stage.ui.gizmoSelect")}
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
              setView({ type: "setGizmo", gizmo: axis })
            }
          >
            {t(
              axis === "translate"
                ? "editors.stage.ui.gizmoMove"
                : axis === "rotate"
                  ? "editors.stage.ui.gizmoRotate"
                  : "editors.stage.ui.gizmoScale",
            )}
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
          {t("editors.stage.ui.gizmoDropGround")}
        </button>
        <div className="cw-stage-view-settings-anchor">
          <button
            ref={viewSettingsButtonRef}
            type="button"
            data-icon="◉"
            title={t("editors.stage.ui.viewSettings")}
            aria-label={t("editors.stage.ui.viewSettingsRail")}
            aria-expanded={viewMenu}
            onClick={() => setView({ type: "toggleViewMenu" })}
          >
            {t("editors.stage.ui.viewSettings")}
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
                      setView({
                        type: "setViewFlag",
                        flag,
                        enabled: event.target.checked,
                      })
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
            onClick={() => setView({ type: "toggleCameraPreview" })}
          >
            <span aria-hidden="true" />
          </button>
        </div>
      </div>
      {splitView && (
        <>
          {/* The divider owns its pointer stream; the renderer below
           * reads the ratio every frame. */}
          <div
            className="cw-stage-split-divider"
            role="separator"
            aria-orientation="vertical"
            aria-label={t("editors.stage.ui.splitRatioAria")}
            aria-valuenow={Math.round(splitRatio * 100)}
            tabIndex={0}
            style={{ left: `${splitRatio * 100}%` }}
            onPointerDown={(event) => {
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={(event) => {
              if (!event.currentTarget.hasPointerCapture(event.pointerId))
                return;
              const bounds = mount.current?.getBoundingClientRect();
              if (!bounds) return;
              const next =
                (event.clientX - bounds.left) / bounds.width;
              setSplitRatio(next);
            }}
            onKeyDown={(event) => {
              // Arrow keys nudge the split for keyboard users.
              if (event.key === "ArrowLeft")
                setSplitRatio(splitRatio - 0.05);
              if (event.key === "ArrowRight")
                setSplitRatio(splitRatio + 0.05);
            }}
          />
          <div
            className="cw-stage-split-tabs"
            role="tablist"
            style={{ left: `calc(${splitRatio * 100}% + 10px)` }}
          >
            {stage.shots.length ? (
              <button
                role="tab"
                aria-selected={splitCameraId === null}
                onClick={() => setSplitCameraId(null)}
              >
                {t("editors.stage.ui.exportSourceStoryboard")}
              </button>
            ) : null}
            {stage.cameras.map((rig) => (
              <button
                key={rig.id}
                role="tab"
                aria-selected={splitCameraId === rig.id}
                onClick={() => setSplitCameraId(rig.id)}
              >
                {rig.name}
              </button>
            ))}
            <button
              className="cw-stage-row-action"
              onClick={() => setView({ type: "closeSplit" })}
            >
              {t("editors.stage.ui.splitExit")}
            </button>
          </div>
        </>
      )}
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
                  setView({
                    type: "setStillSelection",
                    stillIds: event.target.checked
                      ? stills.map((item) => item.id)
                      : [],
                  })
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
              onClick={() => setView({ type: "toggleHelp" })}
            >
              {t("editors.stage.ui.shortcuts")}
            </button>
            <button
              data-icon="↶"
              title={t("editors.stage.ui.undo")}
              aria-label={t("editors.stage.ui.undo")}
              disabled={movementConflict || conversionHistoryBusy || !history.current.past.length || renderProgress !== null || storyboardAppending ||
                storyboardBusy}
              onClick={() => navigate("undo")}
            >
              {t("editors.stage.ui.undo")}
            </button>
            <button
              data-icon="↷"
              title={t("editors.stage.ui.redo")}
              aria-label={t("editors.stage.ui.redo")}
              disabled={movementConflict || conversionHistoryBusy || !history.current.future.length || renderProgress !== null || storyboardAppending ||
                storyboardBusy}
              onClick={() => navigate("redo")}
            >
              {t("editors.stage.ui.redo")}
            </button>
            <button
              data-icon="⇩"
              title={t("editors.stage.ui.importJson")}
              aria-label={t("editors.stage.ui.importJson")}
              disabled={renderProgress !== null || storyboardAppending || storyboardEditPending}
              onClick={() => importInput.current?.click()}
            >
              {t("editors.stage.ui.importJson")}
            </button>
            <button
              data-icon="⇧"
              title={t("editors.stage.ui.exportJson")}
              aria-label={t("editors.stage.ui.exportJson")}
              disabled={renderProgress !== null}
              onClick={downloadDraft}
            >
              {t("editors.stage.ui.exportJson")}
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
              onClick={() => {
                setView({ type: "setPreviewMode", mode: "static" });
                setPlaying(false);
              }}
            >
              {t("editors.stage.ui.previewModeStatic")}
            </button>
            <button
              type="button"
              aria-pressed={previewMode === "dynamic"}
              onClick={() => {
                setView({ type: "setPreviewMode", mode: "dynamic" });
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
            onClick={() => setView({ type: "toggleDrawer" })}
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
              setView({ type: "toggleViewfinder" });
            }}
          >
            {t("editors.stage.ui.viewfinder")}
          </button>
          <button
            data-icon="▣"
            title={t("editors.stage.ui.aspectMask")}
            aria-label={t("editors.stage.ui.aspectMask")}
            aria-pressed={viewFlags.aspectMask}
            onClick={() =>
              setView({ type: "toggleViewFlag", flag: "aspectMask" })
            }
          >
            {t("editors.stage.ui.aspectMask")}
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
          <StagePanelHeading icon="◇">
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
              <div className="cw-stage-object-list cw-stage-object-grid">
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
              {!hasSubjects && (
                <p className="cw-domain-note" role="status">
                  {t("editors.stage.ui.cameraPresetNeedsSubject")}
                </p>
              )}
              <div className="cw-stage-preset-grid">
                {(Object.keys(CAMERA_PRESETS) as CameraPresetId[]).map(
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
              <label>
                {t("cameraMove.target")}
                <select
                  aria-label={t("cameraMove.target")}
                  value={movementDestination || selectedCameraId || ""}
                  onChange={(event) =>
                    setMovementDestination(event.target.value)
                  }
                >
                  <option value="">{t("cameraMove.choose")}</option>
                  {stage.cameras.map((camera) => (
                    <option value={camera.id} key={camera.id}>
                      {camera.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="cw-stage-preset-grid">
                {CAMERA_MOVE_PRESETS.map(({id: preset}) => (
                  <button
                    key={preset}
                    disabled={!(movementDestination || selectedCameraId)}
                    onClick={() =>
                      openMovement(
                        movementDestination || selectedCameraId || "",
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
                  disabled={!onImportBackground || backgroundImporting}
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
                      {(backgroundAssets ?? []).length
                        ? t("editors.stage.ui.backgroundNoMatches")
                        : t("editors.stage.ui.backgroundEmpty")}
                    </p>
                  </div>
                )}
              </section>
            </div>
          )}
        </aside>
        <div
          className="cw-stage-layout-resizer is-left"
          role="separator"
          aria-orientation="vertical"
          aria-label={t("editors.stage.ui.leftPanelWidthAria")}
          aria-valuemin={180}
          aria-valuemax={420}
          aria-valuenow={Math.round(stageLayout.leftWidth)}
          data-testid="director-stage-left-resizer"
          tabIndex={0}
          onPointerDown={(event) => beginLayoutResize("left", event)}
          onPointerMove={(event) => updateLayoutResize("left", event)}
          onPointerUp={endLayoutResize}
          onPointerCancel={endLayoutResize}
          onKeyDown={(event) => nudgeLayoutResize("left", event)}
        />
        <aside className="cw-stage-right">
              {sceneTree}
              <section className="cw-stage-inspector">
                <StagePanelHeading icon="☷">
                  {t("editors.stage.ui.properties")}
                </StagePanelHeading>
                <div className="cw-stage-inspector-scroll">
              {object && (
                <section className="cw-stage-inspector-section">
                  <InspectorSection title={t("editors.stage.ui.transform")}>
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
                        <button onClick={addMotionClip}>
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
                                max={Math.max(0, stage.duration - clip.duration)}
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
                                max={Math.max(0.1, stage.duration - clip.start)}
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
                    stage.cameras.length <= 1 || !onEditStoryboard ||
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
        <div
          className="cw-stage-layout-resizer is-right"
          role="separator"
          aria-orientation="vertical"
          aria-label={t("editors.stage.ui.rightPanelWidthAria")}
          aria-valuemin={220}
          aria-valuemax={460}
          aria-valuenow={Math.round(stageLayout.rightWidth)}
          data-testid="director-stage-right-resizer"
          tabIndex={0}
          onPointerDown={(event) => beginLayoutResize("right", event)}
          onPointerMove={(event) => updateLayoutResize("right", event)}
          onPointerUp={endLayoutResize}
          onPointerCancel={endLayoutResize}
          onKeyDown={(event) => nudgeLayoutResize("right", event)}
        />
        {previewMode === "dynamic" && (
          <footer className="cw-stage-bottom">
          <div
            className="cw-stage-timeline-resizer"
            role="separator"
            aria-orientation="horizontal"
            aria-label={t("editors.stage.ui.timelineHeightAria")}
            aria-valuemin={140}
            aria-valuemax={460}
            aria-valuenow={Math.round(stageLayout.timelineHeight)}
            data-testid="director-stage-timeline-resizer"
            tabIndex={0}
            onPointerDown={(event) => beginLayoutResize("timeline", event)}
            onPointerMove={(event) => updateLayoutResize("timeline", event)}
            onPointerUp={endLayoutResize}
            onPointerCancel={endLayoutResize}
            onKeyDown={(event) => nudgeLayoutResize("timeline", event)}
          />
          <div className="cw-stage-timeline-shell">
          <div className="cw-stage-transport">
            <strong className="cw-stage-timeline-title">
              <span aria-hidden="true">▦</span>
              {t("editors.stage.ui.timelineTitle")}
            </strong>
            <button
              className="cw-stage-transport-play"
              disabled={!ready}
              aria-label={playing ? t("editors.stage.ui.pause") : t("editors.stage.ui.playAction")}
              title={playing ? t("editors.stage.ui.pause") : t("editors.stage.ui.playAction")}
              onClick={() => {
                setView({ type: "setPreviewMode", mode: "dynamic" });
                if (time >= stage.duration) setTime(0);
                setPlaying((current) => !current);
              }}
            >
              <span aria-hidden="true">{playing ? "Ⅱ" : "▶"}</span>
            </button>
            <output>
              {t("editors.stage.ui.time", {
                time: time.toFixed(2),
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
                disabled={!onEditStoryboard || storyboardBusy ||
                  storyboardAppending || commit.saving}
                value={durationInput ?? stage.duration}
                onChange={(event) => setDurationInput(event.target.value)}
                onBlur={(event) => {
                  const duration = event.currentTarget.valueAsNumber;
                  setDurationInput(null);
                  if (Number.isFinite(duration) && duration > 0 && duration !== stageRef.current.duration) {
                    void commitStoryboardEdit({ type: "setDuration", duration }, undefined, stageRef.current.shots);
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
          <ControlSlider
            className="cw-stage-playhead-slider"
            aria-label={t("editors.stage.ui.playheadAria")}
            min={0}
            max={stage.duration}
            step={1 / stage.fps}
            value={Math.min(time, stage.duration)}
            onChange={(event) => {
              setPlayhead(Number(event.target.value));
            }}
          />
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
              const bounds = event.currentTarget.getBoundingClientRect();
              setPlayhead(
                ((event.clientX - bounds.left) / Math.max(bounds.width, 1)) *
                  timeline.duration,
              );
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
                    time: time.toFixed(2),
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
                        const camera = stageRef.current.cameras.find((camera) => camera.id === group.sourceId)!;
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
                          const bounds = event.currentTarget.getBoundingClientRect();
                          setPlayhead(
                            ((event.clientX - bounds.left) /
                              Math.max(bounds.width, 1)) *
                              timeline.duration,
                          );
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
                            editable={Boolean(onEditStoryboard) && !storyboardAppending &&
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
            accept=".glb,.gltf,model/gltf-binary,model/gltf+json"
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
              trapNestedDialog(event, () => setView({ type: "closeExport" }))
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
                setView({ type: "closeExport" });
                void renderVideo(exportSource, exportClarity, selectedFps);
              }}
            >
              <header className="cw-stage-export-head">
                <h4>{t("editors.stage.ui.exportVideo")}</h4>
                <button
                  type="button"
                  aria-label={t("editors.stage.ui.exportCancel")}
                  onClick={() => setView({ type: "closeExport" })}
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
                  value={exportSource}
                  onChange={(event) => setExportSource(event.target.value)}
                >
                  {stage.shots.length ? (
                    <option value="storyboard">
                      {t("editors.stage.ui.exportSourceStoryboard")}
                    </option>
                  ) : null}
                  {stage.cameras.map((camera) => (
                    <option key={camera.id} value={camera.id}>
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
                    exportSource === "storyboard" ? storyboard.end : stage.duration,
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
                {exportSource === "storyboard"
                  ? t("editors.stage.ui.exportNoteStoryboard")
                  : t("editors.stage.ui.exportNoteCamera", {
                      name:
                        stage.cameras.find(
                          (camera) => camera.id === exportSource,
                        )?.name ?? "",
                    })}
                <br />
                {t("editors.stage.ui.exportNoteClean")}
              </p>
              <footer className="cw-stage-export-actions">
                <button
                  type="button"
                  onClick={() => setView({ type: "closeExport" })}
                >
                  {t("editors.stage.ui.exportCancel")}
                </button>
                <button
                  type="submit"
                  className="cw-stage-drawer-primary"
                  disabled={
                    !exportSource ||
                    (exportSource === "storyboard" && !stage.shots.length)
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
            stage={stage}
            cameraId={movementDraft.cameraId}
            clip={movementDraft.clip}
            mainTime={movementDraft.mainTime}
            capture={captureMovement}
            onClose={() => setMovementDraft(null)}
            onReview={onPreviewCameraMove ? (clip,applyStartingComposition) => onPreviewCameraMove({stage:stageRef.current,cameraId:movementDraft.cameraId,clip,applyStartingComposition}) : undefined}
            onApply={async (clip, applyStartingComposition, replacementReview?: CameraMoveReview, alignedNeighbors: CameraMoveClip[] = []) => {
              if(replacementReview && onApplyCameraMove) {
                const basis=stageRef.current;
                const applied=await onApplyCameraMove({stage:basis,cameraId:movementDraft.cameraId,clip,applyStartingComposition,replacementReview});
                const next=applied.stage;
                committedStage.current=next;
                committedStills.current=stills;
                if(!sameLocalStage(stageRef.current,basis))retainMovementDraft();
                installHistory(commitStageHistory({...history.current,present:applied.before},next));
                setMovementDraft(null);
                setAssetNotice(t("cameraMove.saved"));
                return;
              }
              const camera = stageRef.current.cameras.find(
                (camera) => camera.id === movementDraft.cameraId,
              )!;
              await persistMovement(camera.id, [
                ...(camera.moveClips ?? []).filter(
                  (value) => value.id !== clip.id,
                ).map(value=>alignedNeighbors.find(aligned=>aligned.id===value.id) ?? value),
                clip,
              ], applyStartingComposition ? clip : undefined);
            }}
            onConvert={onApplyCameraMove && stage.cameras.some(c=>c.id===movementDraft.cameraId && c.moveClips?.some(m=>m.id===movementDraft.clip.id)) ? async () => {
              const saved=stageRef.current.cameras.find(c=>c.id===movementDraft.cameraId)!.moveClips!.find(m=>m.id===movementDraft.clip.id)!;
              const basis=stageRef.current;
              const applied=await onApplyCameraMove({stage:basis,cameraId:movementDraft.cameraId,clip:saved,applyStartingComposition:false,convert:true});
              if(applied.commandId)conversionHistory.current.push({before:applied.before,after:applied.stage,commandId:applied.commandId,cameraId:movementDraft.cameraId,clip:saved});
              committedStage.current=applied.stage;
              committedStills.current=stills;
              if(!sameLocalStage(stageRef.current,basis))retainMovementDraft();
              installHistory(commitStageHistory({...history.current,present:applied.before},applied.stage));
              setMovementDraft(null);
              setAssetNotice(t("cameraMove.converted"));
            } : undefined}
            onDelete={
              stage.cameras.some((camera) =>
                camera.moveClips?.some(
                  (clip) => clip.id === movementDraft.clip.id,
                ),
              )
                ? async () => {
                    const camera = stageRef.current.cameras.find(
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
