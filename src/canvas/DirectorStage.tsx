import { useEditorCommit, type EditorApplyResult } from "./useEditorCommit";
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import { buildStageObject as buildObject } from "./stageObjects.ts";
import { CanvasIcon } from "./CanvasIcon.tsx";
import { StageAssetThumbnail } from "./StageAssetThumbnail.tsx";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import type { CanvasNode } from "./model";
import { ControlSlider } from "./ControlSlider";
import {
  createEmptyStage,
  parseLocalStageValue,
  sampleStage,
  editStageObjectAt,
  editStageCameraAt,
  captureStageFrame,
  stageFrameTimes,
  removeStageFrame,
  stageOutputSize,
  defaultStageCamera,
  STAGE_RATIOS,
} from "./stageDocument";
import type {
  LocalStageDocument,
  StageCamera,
  StageSample,
  StageSampleObject,
  StageMotionClip,
  StageShot,
  StageObject,
  StageTransform,
  Vector3Value,
} from "./stageDocument";
import {
  commitStageHistory,
  createStageHistory,
  navigateStageHistory,
  type StageHistory,
} from "./stageHistory";
import { EditorModal } from "./EditorModal";
import "./director-stage.css";
import { STAGE_MOTIONS, sampleJointPose } from "./stageMotion";
import { encodeMp4 } from "./mp4Export";
import { downloadFile, downloadFilename } from "./assets";
import { withMediaDuration } from "./editorMedia";
import { mediaBlobDataUrl } from "./localMediaRuntime";
import type { LinkedMediaResult } from "./linkedResults";
import { useI18n } from "../i18n/I18nProvider.tsx";
import type { MessageKey } from "../i18n/types.ts";

export interface DirectorStageProps {
  node: CanvasNode;
  onApply: (
    stage: LocalStageDocument,
    screenshot?: string,
  ) => EditorApplyResult;
  onClose: () => void;
  onRender: (result: LinkedMediaResult) => boolean | Promise<boolean>;
  onPrepareRender?: (
    stage: LocalStageDocument,
  ) => Promise<(result: LinkedMediaResult) => Promise<boolean>>;
}
interface StageRuntime {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  root: THREE.Group;
  grid: THREE.GridHelper;
  axes: THREE.AxesHelper;
  transform: TransformControls;
  previewRenderer: THREE.WebGLRenderer;
  previewCamera: THREE.PerspectiveCamera;
}
const axes = ["x", "y", "z"] as const;
const titles: Record<StageObject["kind"], MessageKey> = {
  person: "editors.stage.ui.objectPerson",
  box: "editors.stage.ui.objectBox",
  sphere: "editors.stage.ui.objectSphere",
};
function applyTransform(object: THREE.Object3D, value: StageTransform) {
  object.position.set(value.position.x, value.position.y, value.position.z);
  object.rotation.set(value.rotation.x, value.rotation.y, value.rotation.z);
  object.scale.set(value.scale.x, value.scale.y, value.scale.z);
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
function setCamera(runtime: StageRuntime, value: StageCamera) {
  runtime.camera.position.set(
    value.position.x,
    value.position.y,
    value.position.z,
  );
  runtime.camera.fov = value.fov;
  runtime.camera.updateProjectionMatrix();
  runtime.controls.target.set(value.target.x, value.target.y, value.target.z);
  runtime.controls.update();
}
function displayPose(
  runtime: StageRuntime,
  pose: StageSample,
  updateCamera = true,
) {
  if (updateCamera) setCamera(runtime, pose.camera);
  for (const child of runtime.root.children) {
    const data = pose.objects.find(
      (item) => item.id === child.userData.objectId,
    );
    if (data) {
      applyTransform(child, data);
      poseJoints(child, data);
    }
  }
}
const focalLength = (fov: number) =>
  35 / (16 / 9) / (2 * Math.tan(THREE.MathUtils.degToRad(fov) / 2));
const fovFromFocal = (focal: number) =>
  THREE.MathUtils.radToDeg(2 * Math.atan(35 / (16 / 9) / (2 * focal)));

function VectorFields({
  label,
  value,
  onChange,
  rotation = false,
  min,
}: {
  label: string;
  value: Vector3Value;
  onChange: (value: Vector3Value) => void;
  rotation?: boolean;
  min?: number;
}) {
  const { t } = useI18n();
  return (
    <fieldset className="cw-stage-vector">
      <legend>
        {label}
        {rotation ? t("editors.stage.ui.degreesSuffix") : ""}
      </legend>
      {axes.map((axis) => (
        <label key={axis}>
          {axis.toUpperCase()}
          <input
            aria-label={`${label} ${axis.toUpperCase()}`}
            type="number"
            step={rotation ? 5 : 0.1}
            min={min}
            value={Number(
              (rotation
                ? THREE.MathUtils.radToDeg(value[axis])
                : value[axis]
              ).toFixed(3),
            )}
            onChange={(event) => {
              const raw = Number(event.target.value);
              if (Number.isFinite(raw) && (min === undefined || raw >= min))
                onChange({
                  ...value,
                  [axis]: rotation ? THREE.MathUtils.degToRad(raw) : raw,
                });
            }}
          />
        </label>
      ))}
    </fieldset>
  );
}

export function DirectorStage({
  node,
  onApply,
  onClose,
  onRender,
  onPrepareRender,
}: DirectorStageProps) {
  const { t } = useI18n();
  const [historyState, setHistoryState] = useState(() =>
    createStageHistory(
      node.data.localStage
        ? parseLocalStageValue(node.data.localStage, t)
        : createEmptyStage(t),
    ),
  );
  const commit = useEditorCommit(onClose);
  const stage = historyState.present;
  const history = useRef(historyState);
  const [selected, setSelected] = useState<string | null>(
      () => stage.objects[0]?.id ?? null,
    ),
    [error, setError] = useState(""),
    [playing, setPlaying] = useState(false),
    [time, setTime] = useState(0),
    [ready, setReady] = useState(false);
  const [workspaceMode, setWorkspaceMode] = useState<"static" | "dynamic">(
    "static",
  );
  const [assetKind, setAssetKind] = useState<StageObject["kind"]>("person");
  const [assetSearch, setAssetSearch] = useState("");
  const [objectSearch, setObjectSearch] = useState("");
  const [transformMode, setTransformMode] = useState<
    "translate" | "rotate" | "scale"
  >("translate");
  const previewMount = useRef<HTMLDivElement>(null);
  const selectionLabel = useRef<HTMLDivElement>(null);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const cancelTransform = useRef(() => {});
  const [inserted, setInserted] = useState(false);
  const [renderProgress, setRenderProgress] = useState<number | null>(null);
  const renderPublisher = useRef<
    ((result: LinkedMediaResult) => boolean | Promise<boolean>) | null
  >(null);
  const [rendered, setRendered] = useState<Blob | null>(null);
  const exporting = useRef<AbortController | null>(null);
  const mount = useRef<HTMLDivElement>(null),
    runtime = useRef<StageRuntime | null>(null),
    stageRef = useRef(stage),
    timeRef = useRef(time),
    playingRef = useRef(playing),
    importInput = useRef<HTMLInputElement>(null),
    active = useRef(true);
  stageRef.current = stage;
  timeRef.current = time;
  playingRef.current = playing;
  const sampled = sampleStage(stage, time);
  const object = sampled.objects.find((item) => item.id === selected);
  const cameraValue = sampled.camera;
  const outputSize = stageOutputSize(stage.aspectRatio);
  const frameTimes = stageFrameTimes(stage);
  const installHistory = (next: StageHistory) => {
    if (next === history.current) return;
    history.current = next;
    stageRef.current = next.present;
    setHistoryState(next);
    setTime((current) => Math.min(current, next.present.duration));
    setPlaying(false);
    setRendered(null);
    setInserted(false);
    setError("");
  };
  const edit = (
    operation: (value: LocalStageDocument) => LocalStageDocument,
  ) => {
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
  const navigate = (direction: "undo" | "redo") => {
    if (renderProgress !== null) return;
    installHistory(navigateStageHistory(history.current, direction));
  };
  const editObject = (patch: Partial<StageObject>) => {
    if (selected)
      edit((current) =>
        editStageObjectAt(current, selected, timeRef.current, patch),
      );
  };
  const editCamera = (patch: Partial<StageCamera>) =>
    edit((current) =>
      editStageCameraAt(
        current,
        sampleStage(current, timeRef.current).cameraId,
        timeRef.current,
        patch,
      ),
    );
  const updateClip = (id: string, patch: Partial<StageMotionClip>) => {
    if (object)
      editObject({
        motionClips: object.motionClips.map((clip) =>
          clip.id === id ? { ...clip, ...patch } : clip,
        ),
      });
  };
  const addMotionClip = () => {
    if (!object) return;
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
  const updateShot = (id: string, patch: Partial<StageShot>) =>
    edit((current) => ({
      ...current,
      shots: current.shots.map((shot) =>
        shot.id === id ? { ...shot, ...patch } : shot,
      ),
    }));
  const addShot = () =>
    edit((current) => {
      const start = timeRef.current;
      const next =
        current.shots.find((shot) => shot.start > start)?.start ??
        current.duration;
      return {
        ...current,
        cameraSource: "storyboard",
        shots: [
          ...current.shots,
          {
            id: crypto.randomUUID(),
            cameraId: current.activeCameraId,
            start,
            duration: Math.min(2, next - start),
          },
        ],
      };
    });
  const addCamera = () =>
    edit((current) => {
      const id = crypto.randomUUID();
      return {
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
            pose: sampleStage(current, timeRef.current).camera,
            keyframes: [],
          },
        ],
      };
    });
  const removeCamera = () =>
    edit((current) => {
      if (current.cameras.length === 1)
        throw new Error(t("editors.stage.ui.keepCamera"));
      const id = current.activeCameraId;
      if (current.shots.some((shot) => shot.cameraId === id))
        throw new Error(t("editors.stage.ui.cameraInUse"));
      const cameras = current.cameras.filter((camera) => camera.id !== id);
      return { ...current, cameras, activeCameraId: cameras[0]!.id };
    });
  const gestureEdit = useRef(edit);
  gestureEdit.current = edit;
  const shortcut = useRef(navigate);
  shortcut.current = navigate;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target;
      if (
        !(target instanceof HTMLElement) ||
        !target.closest(".cw-stage-dialog") ||
        target.matches(
          "input:not([type=range]),textarea,select,[contenteditable=true]",
        )
      )
        return;
      if (event.isComposing) return;
      if (event.key === "Escape" && runtime.current?.transform.dragging) {
        event.preventDefault();
        event.stopImmediatePropagation();
        cancelTransform.current();
        return;
      }
      if (
        ["1", "2", "3"].includes(event.key) &&
        !event.metaKey &&
        !event.ctrlKey
      ) {
        setTransformMode(
          (["translate", "rotate", "scale"] as const)[Number(event.key) - 1]!,
        );
        event.preventDefault();
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") {
        event.preventDefault();
        event.stopPropagation();
        shortcut.current(event.shiftKey ? "redo" : "undo");
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  useEffect(() => {
    active.current = true;
    const container = mount.current;
    if (!container) return;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        preserveDrawingBuffer: true,
      });
    } catch (reason) {
      setError(
        t("editors.stage.ui.webglInit", {
          reason: reason instanceof Error ? reason.message : String(reason),
        }),
      );
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.append(renderer.domElement);
    const scene = new THREE.Scene(),
      camera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000),
      controls = new OrbitControls(camera, renderer.domElement),
      root = new THREE.Group();
    controls.enableDamping = false;
    controls.minDistance = 0.2;
    controls.maxDistance = 200;
    root.name = "stage-objects";
    scene.add(root);
    const grid = new THREE.GridHelper(200, 200, 0x666666, 0x373737);
    scene.add(grid);
    const majorGrid = new THREE.GridHelper(200, 20, 0x777777, 0x4a4a4a);
    majorGrid.position.y = 0.003;
    grid.add(majorGrid);
    scene.fog = new THREE.Fog("#171717", 22, 75);
    const axes = new THREE.AxesHelper(1.2);
    axes.name = "editor-axes";
    scene.add(axes);
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(200, 200),
      new THREE.MeshStandardMaterial({ color: 0x242424, roughness: 1 }),
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -0.01;
    ground.receiveShadow = true;
    scene.add(ground);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x565c53, 2.0));
    const light = new THREE.DirectionalLight(0xffffff, 2.5);
    light.position.set(-3, 9, 4);
    light.castShadow = true;
    light.shadow.mapSize.set(2048, 2048);
    scene.add(light);
    const fill = new THREE.DirectionalLight(0xe1e7dc, 0.6);
    fill.position.set(-6, 5, -5);
    scene.add(fill);
    const transform = new TransformControls(camera, renderer.domElement);
    transform.setSize(0.85);
    const transformHelper = transform.getHelper();
    transformHelper.name = "editor-gizmo";
    scene.add(transformHelper);
    transform.addEventListener("dragging-changed", (event) => {
      controls.enabled = !event.value;
    });
    let transformGestureActive = false;
    transform.addEventListener("mouseDown", () => {
      transformGestureActive = true;
      setPlaying(false);
      playingRef.current = false;
    });
    const cancelGesture = () => {
      if (!transformGestureActive) return;
      transformGestureActive = false;
      transform.reset();
      transform.dragging = false;
      transform.axis = null;
      controls.enabled = true;
    };
    cancelTransform.current = cancelGesture;
    renderer.domElement.addEventListener("pointercancel", cancelGesture);
    window.addEventListener("blur", cancelGesture);
    transform.addEventListener("mouseUp", () => {
      if (!transformGestureActive) return;
      transformGestureActive = false;
      const target = transform.object;
      if (!target) return;
      const vector = (v: THREE.Vector3) => ({ x: v.x, y: v.y, z: v.z });
      gestureEdit.current((current) => {
        try {
          return editStageObjectAt(
            current,
            target.userData.objectId,
            timeRef.current,
            {
              position: vector(target.position),
              rotation: {
                x: target.rotation.x,
                y: target.rotation.y,
                z: target.rotation.z,
              },
              scale: vector(target.scale),
            },
          );
        } catch (reason) {
          const saved = sampleStage(current, timeRef.current).objects.find(
            (item) => item.id === target.userData.objectId,
          );
          if (saved) applyTransform(target, saved);
          throw reason;
        }
      });
    });
    const previewRenderer = new THREE.WebGLRenderer({
      antialias: true,
      preserveDrawingBuffer: true,
    });
    previewRenderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    previewRenderer.outputColorSpace = THREE.SRGBColorSpace;
    previewRenderer.shadowMap.enabled = true;
    previewRenderer.setSize(320, 180, false);
    previewMount.current?.append(previewRenderer.domElement);
    const previewCamera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000);
    const current = {
      renderer,
      scene,
      camera,
      controls,
      root,
      grid,
      axes,
      transform,
      previewRenderer,
      previewCamera,
    };
    runtime.current = current;
    setCamera(current, sampleStage(stageRef.current, timeRef.current).camera);
    const resize = () => {
      const width = container.clientWidth;
      if (!width) return;
      const height = container.clientHeight;
      if (!height) return;
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(container);
    resize();
    const orbitStart = () => {
      setPlaying(false);
      playingRef.current = false;
    };
    controls.addEventListener("start", orbitStart);
    const raycaster = new THREE.Raycaster(),
      pointer = new THREE.Vector2();
    let start: { x: number; y: number; pointerId: number } | null = null;
    const pointerDown = (event: PointerEvent) => {
      start =
        event.isPrimary && event.button === 0
          ? { x: event.clientX, y: event.clientY, pointerId: event.pointerId }
          : null;
    };
    const pointerUp = (event: PointerEvent) => {
      const down = start;
      start = null;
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
      let found: THREE.Object3D | undefined = raycaster.intersectObjects(
        root.children,
        true,
      )[0]?.object;
      while (found && !found.userData.objectId)
        found = found.parent ?? undefined;
      if (found) setSelected(found.userData.objectId as string);
    };
    const pointerCancel = () => {
      start = null;
    };
    renderer.domElement.addEventListener("pointercancel", pointerCancel);
    window.addEventListener("blur", pointerCancel);
    renderer.domElement.addEventListener("pointerdown", pointerDown);
    renderer.domElement.addEventListener("pointerup", pointerUp);
    const contextLost = (event: Event) => {
      event.preventDefault();
      setPlaying(false);
      setError(t("editors.stage.ui.webglLost"));
    };
    renderer.domElement.addEventListener("webglcontextlost", contextLost);
    let frame = 0;
    const labelPoint = new THREE.Vector3();
    const render = () => {
      if (selectionLabel.current) {
        const target = root.children.find(
          (child) => child.userData.objectId === selectedRef.current,
        );
        if (target) {
          labelPoint
            .copy(target.position)
            .add(new THREE.Vector3(0, 2 * target.scale.y, 0))
            .project(camera);
          selectionLabel.current.style.left = `${((labelPoint.x + 1) * container.clientWidth) / 2}px`;
          selectionLabel.current.style.top = `${((1 - labelPoint.y) * container.clientHeight) / 2}px`;
          selectionLabel.current.style.visibility =
            labelPoint.z < 1 ? "visible" : "hidden";
        }
      }
      renderer.render(scene, camera);
      const output = sampleStage(stageRef.current, timeRef.current).camera;
      previewCamera.position.set(
        output.position.x,
        output.position.y,
        output.position.z,
      );
      previewCamera.fov = output.fov;
      previewCamera.lookAt(output.target.x, output.target.y, output.target.z);
      previewCamera.updateProjectionMatrix();
      const axesVisible = axes.visible;
      axes.visible = false;
      transformHelper.visible = false;
      previewRenderer.render(scene, previewCamera);
      axes.visible = axesVisible;
      transformHelper.visible = transform.object !== undefined;
      frame = requestAnimationFrame(render);
    };
    render();
    setReady(true);
    return () => {
      active.current = false;
      exporting.current?.abort();
      setReady(false);
      cancelAnimationFrame(frame);
      observer.disconnect();
      controls.removeEventListener("start", orbitStart);
      renderer.domElement.removeEventListener("pointercancel", cancelGesture);
      window.removeEventListener("blur", cancelGesture);
      transform.detach();
      scene.remove(transformHelper);
      transform.dispose();
      previewRenderer.dispose();
      previewRenderer.domElement.remove();
      controls.dispose();
      renderer.domElement.removeEventListener("pointercancel", pointerCancel);
      window.removeEventListener("blur", pointerCancel);
      renderer.domElement.removeEventListener("pointerdown", pointerDown);
      renderer.domElement.removeEventListener("pointerup", pointerUp);
      renderer.domElement.removeEventListener("webglcontextlost", contextLost);
      disposeObject(scene);
      light.shadow.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      runtime.current = null;
    };
  }, []);

  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    for (const child of [...current.root.children]) {
      current.root.remove(child);
      disposeObject(child);
    }
    stage.objects.forEach((item) => current.root.add(buildObject(item)));
    const target = current.root.children.find(
      (child) => child.userData.objectId === selected,
    );
    if (target) current.transform.attach(target);
    else current.transform.detach();
  }, [stage.objects, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    current.scene.background = new THREE.Color(stage.background);
    current.grid.visible = stage.grid;
  }, [stage.background, stage.grid, ready]);
  useEffect(() => {
    const current = runtime.current;
    if (!current) return;
    const target = current.root.children.find(
      (child) => child.userData.objectId === selected,
    );
    if (target) current.transform.attach(target);
    else current.transform.detach();
    current.root.traverse((child) => {
      if (child instanceof THREE.Mesh) {
        const material = child.material as THREE.MeshStandardMaterial;
        let owner: THREE.Object3D | null = child;
        while (owner && !owner.userData.objectId) owner = owner.parent;
        material.emissive.set(
          owner?.userData.objectId === selected ? "#182012" : "#000000",
        );
      }
    });
  }, [selected, stage.objects, ready]);
  useEffect(() => {
    runtime.current?.transform.setMode(transformMode);
  }, [transformMode, ready]);
  useEffect(() => {
    if (!runtime.current) return;
    runtime.current.controls.enabled = renderProgress === null;
  }, [renderProgress, ready]);
  const displayedCamera = useRef("");
  useEffect(() => {
    if (!runtime.current) return;
    const size = stageOutputSize(stage.aspectRatio);
    runtime.current.previewCamera.aspect = size.width / size.height;
    runtime.current.previewRenderer.setSize(
      320,
      (320 * size.height) / size.width,
      false,
    );
    const pose = sampleStage(stage, time);
    const cameraKey = JSON.stringify([pose.cameraId, pose.camera]);
    displayPose(runtime.current, pose, displayedCamera.current !== cameraKey);
    displayedCamera.current = cameraKey;
  }, [stage, time, ready]);
  useEffect(() => {
    if (!playing) return;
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
  }, [playing]);

  const addObject = (kind: StageObject["kind"]) => {
    const id = crypto.randomUUID();
    edit((current) => ({
      ...current,
      objects: [
        ...current.objects,
        {
          id,
          kind,
          name: `${t(titles[kind])} ${current.objects.length + 1}`,
          color:
            kind === "person"
              ? "#8f9f88"
              : kind === "box"
                ? "#80c9c0"
                : "#e6aa6b",
          position: { x: current.objects.length * 1.3, y: 0, z: 0 },
          rotation: { x: 0, y: 0, z: 0 },
          scale: { x: 1, y: 1, z: 1 },
          keyframes: [],
          motionClips: [],
        },
      ],
    }));
    setSelected(id);
  };
  const removeObject = () => {
    if (!selected) return;
    edit((current) => ({
      ...current,
      objects: current.objects.filter((item) => item.id !== selected),
    }));
    setSelected(null);
  };
  const captureKeyframe = () =>
    edit((current) => captureStageFrame(current, timeRef.current));
  const screenshot = () => {
    const current = runtime.current;
    if (!current) throw new Error(t("editors.stage.ui.rendererNotReady"));
    const helper = current.transform.getHelper();
    const helperVisible = helper.visible;
    const axesVisible = current.axes.visible;
    const output = sampleStage(stageRef.current, timeRef.current).camera;
    const camera = current.previewCamera;
    camera.position.set(
      output.position.x,
      output.position.y,
      output.position.z,
    );
    camera.fov = output.fov;
    camera.lookAt(output.target.x, output.target.y, output.target.z);
    camera.updateProjectionMatrix();
    const size = current.previewRenderer.getSize(new THREE.Vector2());
    const pixelRatio = current.previewRenderer.getPixelRatio();
    const outputSize = stageOutputSize(stageRef.current.aspectRatio);
    try {
      current.axes.visible = false;
      helper.visible = false;
      current.previewRenderer.setPixelRatio(1);
      current.previewRenderer.setSize(outputSize.width, outputSize.height, false);
      current.previewRenderer.render(current.scene, camera);
      return current.previewRenderer.domElement.toDataURL("image/png");
    } finally {
      current.axes.visible = axesVisible;
      helper.visible = helperVisible;
      current.previewRenderer.setPixelRatio(pixelRatio);
      current.previewRenderer.setSize(size.x, size.y, false);
    }
  };
  const download = (content: string, name: string, mime: string) => {
    downloadFile(
      content.startsWith("data:")
        ? content
        : new Blob([content], { type: mime }),
      name,
    );
  };
  const snapshot = () => {
    try {
      download(
        screenshot(),
        `${node.data.title || "director-stage"}.png`,
        "image/png",
      );
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : t("editors.stage.ui.screenshotFailed"),
      );
    }
  };
  const importStage = async (file: File) => {
    try {
      const next = parseLocalStageValue(JSON.parse(await file.text()), t);
      if (active.current) {
        edit(() => next);
        setTime(0);
        setSelected(next.objects[0]?.id ?? null);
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

  const renderVideo = async () => {
    if (!runtime.current) return;
    const controller = new AbortController();
    exporting.current?.abort();
    exporting.current = controller;
    const snapshot = parseLocalStageValue(stageRef.current, t);
    setPlaying(false);
    setError("");
    setRendered(null);
    setInserted(false);
    setRenderProgress(0);
    const scene = runtime.current.scene.clone(false);
    for (const child of runtime.current.scene.children) {
      if (!["editor-gizmo", "editor-axes"].includes(child.name)) scene.add(child.clone(true));
    }
    const root = scene.getObjectByName("stage-objects")!;
    const editorAxes = scene.getObjectByName("editor-axes");
    if (editorAxes) editorAxes.visible = false;
    const editorGizmo = scene.getObjectByName("editor-gizmo");
    if (editorGizmo) editorGizmo.visible = false;
    const materials = new Map<THREE.Material, THREE.Material>();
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
    let renderer: THREE.WebGLRenderer | undefined;
    try {
      renderPublisher.current = onPrepareRender
        ? await onPrepareRender(snapshot)
        : onRender;
      controller.signal.throwIfAborted();
      renderer = new THREE.WebGLRenderer({ antialias: true });
      const size = stageOutputSize(snapshot.aspectRatio);
      renderer.setSize(size.width, size.height);
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      renderer.shadowMap.enabled = true;
      const camera = new THREE.PerspectiveCamera(
        45,
        size.width / size.height,
        0.05,
        1000,
      );
      const blob = await encodeMp4({
        canvas: renderer.domElement,
        duration: snapshot.duration,
        fps: 30,
        signal: controller.signal,
        progress: setRenderProgress,
        draw: (at) => {
          const pose = sampleStage(snapshot, at);
          camera.position.set(
            pose.camera.position.x,
            pose.camera.position.y,
            pose.camera.position.z,
          );
          camera.fov = pose.camera.fov;
          camera.updateProjectionMatrix();
          camera.lookAt(
            pose.camera.target.x,
            pose.camera.target.y,
            pose.camera.target.z,
          );
          for (const child of root.children) {
            const object = pose.objects.find(
              (item) => item.id === child.userData.objectId,
            );
            if (object) {
              applyTransform(child, object);
              poseJoints(child, object);
            }
          }
          renderer!.render(scene, camera);
        },
      });
      if (active.current && !controller.signal.aborted) setRendered(blob);
    } catch (reason) {
      if (active.current && !controller.signal.aborted)
        setError(
          reason instanceof Error
            ? reason.message
            : t("editors.stage.ui.exportFailed"),
        );
    } finally {
      // Geometry stays shared with the preview; cloned materials, renderer and shadows are export-owned.
      scene.traverse((child) => {
        if (child instanceof THREE.DirectionalLight) child.shadow.dispose();
      });
      materials.forEach((material) => material.dispose());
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
  return (
    <EditorModal
      title={t("editors.stage.ui.studioTitle")}
      subtitle={node.data.title}
      className={`cw-stage-dialog cw-stage-${workspaceMode}`}
      onClose={commit.close}
      onApply={() =>
        commit.apply(() =>
          onApply(
            parseLocalStageValue(stageRef.current, t),
            runtime.current ? screenshot() : undefined,
          ),
        )
      }
      disabled={node.locked || renderProgress !== null || commit.saving}
      error={commit.error || error}
      actions={
        <>
          <button
            disabled={!history.current.past.length || renderProgress !== null}
            onClick={() => navigate("undo")}
          >
            {t("editors.stage.ui.undo")}
          </button>
          <button
            disabled={!history.current.future.length || renderProgress !== null}
            onClick={() => navigate("redo")}
          >
            {t("editors.stage.ui.redo")}
          </button>
          <details className="cw-stage-file-menu">
            <summary>{t("editors.stage.ui.files")}</summary>
            <div>
              <button
                disabled={renderProgress !== null}
                onClick={() => importInput.current?.click()}
              >
                {t("editors.stage.ui.importJson")}
              </button>
              <button
                onClick={() =>
                  download(
                    JSON.stringify(stageRef.current, null, 2),
                    `${node.data.title || "director-stage"}.stage.json`,
                    "application/json",
                  )
                }
              >
                {t("editors.stage.ui.exportJson")}
              </button>
              <button disabled={!ready} onClick={snapshot}>
                {t("editors.stage.ui.screenshot")}
              </button>
              <button
                disabled={!ready || renderProgress !== null}
                onClick={() => void renderVideo()}
              >
                {t("editors.stage.ui.renderMp4")}
              </button>
            </div>
          </details>
        </>
      }
    >
      <div className="cw-stage-workspace">
        <div
          className="cw-stage-mode-switch"
          role="tablist"
          aria-label={t("editors.stage.ui.workspace")}
        >
          {(["static", "dynamic"] as const).map((mode) => (
            <button
              key={mode}
              role="tab"
              aria-selected={workspaceMode === mode}
              onClick={() => setWorkspaceMode(mode)}
            >
              {t(
                mode === "static"
                  ? "editors.stage.ui.static"
                  : "editors.stage.ui.dynamic",
              )}
            </button>
          ))}
        </div>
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
        {rendered && (
          <div className="cw-render-status" role="status">
            <span>
              {t("editors.stage.ui.renderDone", {
                width: outputSize.width,
                height: outputSize.height,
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
        <fieldset className="cw-editor-work" disabled={renderProgress !== null}>
          <div className="cw-stage-layout">
            <aside className="cw-stage-objects">
              <h3 className="cw-stage-panel-heading">
                <CanvasIcon name="rail-stage" />
                {t("editors.stage.ui.assets")}
              </h3>
              <div
                className="cw-stage-asset-tabs"
                role="tablist"
                aria-label={t("editors.stage.ui.assets")}
              >
                {(["person", "box", "sphere"] as const).map((kind) => (
                  <button
                    key={kind}
                    role="tab"
                    aria-selected={assetKind === kind}
                    aria-label={t(titles[kind])}
                    onClick={() => setAssetKind(kind)}
                  >
                    <CanvasIcon
                      name={
                        kind === "person"
                          ? "subject"
                          : kind === "box"
                            ? "rail-stage"
                            : "panorama"
                      }
                    />
                  </button>
                ))}
                <button
                  aria-label={t("editors.stage.ui.camera")}
                  onClick={() => setSelected(null)}
                >
                  <CanvasIcon name="camera" />
                </button>
              </div>
              <label className="cw-stage-search">
                <CanvasIcon name="search" />
                <input
                  aria-label={t("editors.stage.ui.searchAssets")}
                  placeholder={t("editors.stage.ui.searchAssets")}
                  value={assetSearch}
                  onChange={(event) => setAssetSearch(event.target.value)}
                />
              </label>
              <div className="cw-stage-catalog-label">
                {t("editors.stage.ui.presets")}
              </div>
              <div className="cw-stage-asset-grid">
                {(!assetSearch ||
                  t(titles[assetKind])
                    .toLowerCase()
                    .includes(assetSearch.toLowerCase())) && (
                  <button
                    className="cw-stage-asset-card"
                    onClick={() => addObject(assetKind)}
                    aria-label={`+ ${t(titles[assetKind])}`}
                  >
                    <StageAssetThumbnail kind={assetKind} />
                    <strong>
                      {t(
                        assetKind === "person"
                          ? "editors.stage.ui.standardPerson"
                          : titles[assetKind],
                      )}
                    </strong>
                    <span>{t("editors.stage.ui.presets")}</span>
                  </button>
                )}
              </div>
              <button
                className="cw-stage-add-subject"
                onClick={() => addObject(assetKind)}
              >
                <CanvasIcon name="plus" />
                {t("editors.stage.ui.addSubject")}
              </button>
              <details className="cw-stage-environment">
                <summary>{t("editors.stage.ui.environment")}</summary>
                <label className="cw-domain-field">
                  {t("editors.stage.ui.background")}
                  <input
                    type="color"
                    value={stage.background}
                    onChange={(event) =>
                      edit((current) => ({
                        ...current,
                        background: event.target.value,
                      }))
                    }
                  />
                </label>
                <label className="cw-domain-checkbox">
                  <input
                    type="checkbox"
                    checked={stage.grid}
                    onChange={(event) =>
                      edit((current) => ({
                        ...current,
                        grid: event.target.checked,
                      }))
                    }
                  />
                  {t("editors.stage.ui.grid")}
                </label>
                <p className="cw-domain-note">
                  {t("editors.stage.ui.orbitHint")}
                  <br />
                  {t("editors.stage.ui.selectHint")}
                </p>
              </details>
            </aside>
            <section className="cw-stage-center">
              <div
                className="cw-stage-viewport"
                ref={mount}
                role="img"
                aria-label={t("editors.stage.ui.stageAria")}
              />
              <div
                className="cw-stage-transform-tools"
                role="toolbar"
                aria-label={t("editors.stage.ui.transform")}
              >
                {(["translate", "rotate", "scale"] as const).map(
                  (mode, index) => (
                    <button
                      key={mode}
                      aria-label={t(`editors.stage.ui.${mode}`)}
                      aria-pressed={transformMode === mode}
                      onClick={() => setTransformMode(mode)}
                    >
                      <CanvasIcon
                        name={
                          mode === "translate"
                            ? "cursor"
                            : mode === "rotate"
                              ? "rotate"
                              : "expand"
                        }
                      />
                      <kbd>{index + 1}</kbd>
                    </button>
                  ),
                )}
                <span />
                <button
                  aria-label={t("editors.stage.ui.grid")}
                  aria-pressed={stage.grid}
                  onClick={() =>
                    edit((current) => ({ ...current, grid: !current.grid }))
                  }
                >
                  <CanvasIcon name="grid" />
                </button>
              </div>
              <div className="cw-stage-camera-preview">
                <div className="cw-stage-preview-heading">
                  <CanvasIcon name="camera" />
                  <select
                    aria-label={t("editors.stage.ui.editCamera")}
                    value={stage.activeCameraId}
                    onChange={(event) =>
                      edit((current) => ({
                        ...current,
                        activeCameraId: event.target.value,
                        cameraSource: "camera",
                      }))
                    }
                  >
                    {stage.cameras.map((camera) => (
                      <option key={camera.id} value={camera.id}>
                        {camera.name}
                      </option>
                    ))}
                  </select>
                  <button
                    aria-label={t("editors.stage.ui.showOutputCamera")}
                    onClick={() => {
                      if (runtime.current)
                        setCamera(
                          runtime.current,
                          sampleStage(stageRef.current, timeRef.current).camera,
                        );
                    }}
                  >
                    <CanvasIcon name="expand" />
                  </button>
                </div>
                <div
                  ref={previewMount}
                  className="cw-stage-preview-image"
                  style={{ aspectRatio: stage.aspectRatio.replace(":", "/") }}
                />
              </div>
              {object && (
                <div ref={selectionLabel} className="cw-stage-selection-label">
                  {object.name}
                </div>
              )}
              <div className="cw-stage-view-label">
                <CanvasIcon name="camera" />
                {t("editors.stage.ui.editorView")}
                <CanvasIcon name="chevronDown" />
              </div>
              <div className="cw-stage-orbit-help">
                {t("editors.stage.ui.orbitHint")}
              </div>
              <div className="cw-stage-timeline">
                <div className="cw-stage-transport">
                  <button
                    disabled={!ready}
                    onClick={() => {
                      if (runtime.current)
                        setCamera(
                          runtime.current,
                          sampleStage(stageRef.current, timeRef.current).camera,
                        );
                    }}
                  >
                    {t("editors.stage.ui.showOutputCamera")}
                  </button>
                  <button
                    disabled={!ready || node.locked}
                    onClick={() => {
                      const current = runtime.current;
                      if (current)
                        editCamera({
                          position: {
                            x: current.camera.position.x,
                            y: current.camera.position.y,
                            z: current.camera.position.z,
                          },
                          target: {
                            x: current.controls.target.x,
                            y: current.controls.target.y,
                            z: current.controls.target.z,
                          },
                          fov: current.camera.fov,
                        });
                    }}
                  >
                    {t("editors.stage.ui.useViewAsCamera")}
                  </button>
                  <button
                    disabled={!ready}
                    onClick={() => {
                      if (time >= stage.duration) setTime(0);
                      setPlaying((current) => !current);
                    }}
                  >
                    {playing
                      ? t("editors.stage.ui.pause")
                      : t("editors.stage.ui.playAction")}
                  </button>
                  <output>
                    {t("editors.stage.ui.time", {
                      time: time.toFixed(2),
                      duration: stage.duration.toFixed(2),
                    })}
                  </output>
                  <label>
                    {t("editors.stage.ui.totalDuration")}
                    <input
                      aria-label={t("editors.stage.ui.stageDurationAria")}
                      type="number"
                      min={0.1}
                      step={0.5}
                      value={stage.duration}
                      onChange={(event) =>
                        edit((current) => ({
                          ...current,
                          duration: Number(event.target.value),
                        }))
                      }
                    />
                  </label>
                  <button onClick={captureKeyframe} disabled={!ready}>
                    {t("editors.stage.ui.recordKeyframe")}
                  </button>
                </div>
                <ControlSlider
                  aria-label={t("editors.stage.ui.playheadAria")}
                  min={0}
                  max={stage.duration}
                  step={0.01}
                  value={Math.min(time, stage.duration)}
                  onChange={(event) => {
                    setPlaying(false);
                    setTime(Number(event.target.value));
                  }}
                />
                <div className="cw-stage-keyframes">
                  {frameTimes.map((frame) => (
                    <div key={frame}>
                      <button
                        onClick={() => {
                          setPlaying(false);
                          setTime(frame);
                        }}
                      >
                        {frame.toFixed(2)}s
                      </button>
                      <button
                        aria-label={t("editors.stage.ui.deleteKeyframe", {
                          frame,
                        })}
                        onClick={() =>
                          edit((current) => removeStageFrame(current, frame))
                        }
                      >
                        ×
                      </button>
                    </div>
                  ))}
                  {!frameTimes.length && (
                    <p>{t("editors.stage.ui.keyframeHint")}</p>
                  )}
                </div>
                <section className="cw-stage-storyboard">
                  <h3>{t("editors.stage.ui.storyboard")}</h3>
                  <button onClick={addShot}>
                    {t("editors.stage.ui.addShot")}
                  </button>
                  <p className="cw-domain-note">
                    {t("editors.stage.ui.shotHint")}
                  </p>
                  {stage.shots.map((shot, index) => (
                    <div className="cw-stage-shot" key={shot.id}>
                      <label>
                        {t("editors.stage.ui.shot", { number: index + 1 })}
                        <select
                          aria-label={t("editors.stage.ui.shotCameraAria", {
                            number: index + 1,
                          })}
                          value={shot.cameraId}
                          onChange={(event) =>
                            updateShot(shot.id, {
                              cameraId: event.target.value,
                            })
                          }
                        >
                          {stage.cameras.map((camera) => (
                            <option key={camera.id} value={camera.id}>
                              {camera.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        {t("editors.stage.ui.startSeconds")}
                        <input
                          aria-label={t("editors.stage.ui.shotStartAria", {
                            number: index + 1,
                          })}
                          type="number"
                          min={0}
                          step={0.1}
                          value={shot.start}
                          onChange={(event) =>
                            updateShot(shot.id, {
                              start: Number(event.target.value),
                            })
                          }
                        />
                      </label>
                      <label>
                        {t("editors.stage.ui.durationSeconds")}
                        <input
                          aria-label={t("editors.stage.ui.shotDurationAria", {
                            number: index + 1,
                          })}
                          type="number"
                          min={0.1}
                          step={0.1}
                          value={shot.duration}
                          onChange={(event) =>
                            updateShot(shot.id, {
                              duration: Number(event.target.value),
                            })
                          }
                        />
                      </label>
                      <button
                        onClick={() => {
                          setPlaying(false);
                          setTime(shot.start);
                          edit((current) => ({
                            ...current,
                            cameraSource: "storyboard",
                          }));
                        }}
                      >
                        {t("editors.stage.ui.locate")}
                      </button>
                      <button
                        onClick={() =>
                          edit((current) => ({
                            ...current,
                            shots: current.shots.filter(
                              (item) => item.id !== shot.id,
                            ),
                          }))
                        }
                      >
                        {t("editors.stage.ui.deleteShot", {
                          number: index + 1,
                        })}
                      </button>
                    </div>
                  ))}
                </section>
              </div>
            </section>
            <aside className="cw-stage-inspector">
              <section className="cw-stage-object-tree">
                <h3 className="cw-stage-panel-heading">
                  <CanvasIcon name="layers" />
                  {t("editors.stage.ui.objects")}
                </h3>
                <label className="cw-stage-search">
                  <CanvasIcon name="search" />
                  <input
                    aria-label={t("editors.stage.ui.searchObjects")}
                    placeholder={t("editors.stage.ui.searchObjects")}
                    value={objectSearch}
                    onChange={(event) => setObjectSearch(event.target.value)}
                  />
                </label>
                <div className="cw-stage-tree-heading">
                  <CanvasIcon name="camera" />
                  {t("editors.stage.ui.camera")}
                  <span>{stage.cameras.length}</span>
                </div>
                <button
                  className="cw-stage-tree-camera"
                  onClick={() => setSelected(null)}
                >
                  <CanvasIcon name="camera" />
                  {
                    stage.cameras.find(
                      (camera) => camera.id === stage.activeCameraId,
                    )?.name
                  }
                  <CanvasIcon name="preview" />
                </button>
                <div className="cw-stage-tree-heading">
                  <CanvasIcon name="subject" />
                  {t("editors.stage.ui.sceneObjects")}
                  <span>{stage.objects.length}</span>
                </div>
                <div className="cw-stage-object-list">
                  {stage.objects
                    .filter((item) =>
                      item.name
                        .toLowerCase()
                        .includes(objectSearch.toLowerCase()),
                    )
                    .map((item) => (
                      <button
                        key={item.id}
                        aria-pressed={selected === item.id}
                        onClick={() => setSelected(item.id)}
                      >
                        <CanvasIcon
                          name={
                            item.kind === "person" ? "subject" : "rail-stage"
                          }
                        />
                        {item.name}
                        <CanvasIcon name="preview" />
                      </button>
                    ))}
                </div>
              </section>
              <div className="cw-stage-properties">
                <h3 className="cw-stage-panel-heading">
                  <CanvasIcon name="settings" />
                  {t("editors.stage.ui.properties")}
                </h3>
                <h3>
                  {object
                    ? t("editors.stage.ui.transform")
                    : t("editors.stage.ui.camera")}
                </h3>
                {object && (
                  <>
                    <label className="cw-domain-field">
                      {t("editors.stage.ui.name")}
                      <input
                        value={object.name}
                        onChange={(event) =>
                          editObject({ name: event.target.value })
                        }
                      />
                    </label>
                    <label className="cw-domain-field">
                      {t("editors.stage.ui.material")}
                      <input
                        type="color"
                        value={object.color}
                        onChange={(event) =>
                          editObject({ color: event.target.value })
                        }
                      />
                    </label>
                    {object.kind === "person" && (
                      <section className="cw-stage-clips">
                        <h3>{t("editors.stage.ui.motionClips")}</h3>
                        <button onClick={addMotionClip}>
                          {t("editors.stage.ui.addMotion")}
                        </button>
                        <p className="cw-domain-note">
                          {t("editors.stage.ui.motionHint")}
                        </p>
                        {object.motionClips.map((clip, index) => (
                          <div className="cw-stage-clip" key={clip.id}>
                            <label>
                              {t("editors.stage.ui.motion", {
                                number: index + 1,
                              })}
                              <select
                                aria-label={t("editors.stage.ui.motionAria", {
                                  number: index + 1,
                                })}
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
                            <label>
                              {t("editors.stage.ui.startSeconds")}
                              <input
                                aria-label={t(
                                  "editors.stage.ui.motionStartAria",
                                  { number: index + 1 },
                                )}
                                type="number"
                                min={0}
                                step={0.1}
                                value={clip.start}
                                onChange={(event) =>
                                  updateClip(clip.id, {
                                    start: Number(event.target.value),
                                  })
                                }
                              />
                            </label>
                            <label>
                              {t("editors.stage.ui.durationSeconds")}
                              <input
                                aria-label={t(
                                  "editors.stage.ui.motionDurationAria",
                                  { number: index + 1 },
                                )}
                                type="number"
                                min={0.1}
                                step={0.1}
                                value={clip.duration}
                                onChange={(event) =>
                                  updateClip(clip.id, {
                                    duration: Number(event.target.value),
                                  })
                                }
                              />
                            </label>
                            <label>
                              {t("editors.stage.ui.speed")}
                              <input
                                aria-label={t(
                                  "editors.stage.ui.motionSpeedAria",
                                  { number: index + 1 },
                                )}
                                type="number"
                                min={0.1}
                                step={0.1}
                                value={clip.motion.speed}
                                onChange={(event) =>
                                  updateClip(clip.id, {
                                    motion: {
                                      ...clip.motion,
                                      speed: Number(event.target.value),
                                    },
                                  })
                                }
                              />
                            </label>
                            <label>
                              {t("editors.stage.ui.amplitude")}
                              <input
                                aria-label={t(
                                  "editors.stage.ui.motionAmplitudeAria",
                                  { number: index + 1 },
                                )}
                                type="range"
                                min={0}
                                max={1}
                                step={0.05}
                                value={clip.motion.amount}
                                onChange={(event) =>
                                  updateClip(clip.id, {
                                    motion: {
                                      ...clip.motion,
                                      amount: Number(event.target.value),
                                    },
                                  })
                                }
                              />
                            </label>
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
                        ))}
                      </section>
                    )}
                    <VectorFields
                      label={t("editors.stage.ui.position")}
                      value={object.position}
                      onChange={(position) => editObject({ position })}
                    />
                    <VectorFields
                      label={t("editors.stage.ui.rotation")}
                      value={object.rotation}
                      rotation
                      onChange={(rotation) => editObject({ rotation })}
                    />
                    <VectorFields
                      label={t("editors.stage.ui.scale")}
                      value={object.scale}
                      min={0.01}
                      onChange={(scale) => editObject({ scale })}
                    />
                    <button onClick={removeObject}>
                      {t("editors.stage.ui.deleteObject")}
                    </button>
                  </>
                )}
                <h3>
                  {t("editors.stage.ui.cameraLabel")}{" "}
                  {
                    stage.cameras.find(
                      (camera) => camera.id === sampled.cameraId,
                    )?.name
                  }
                </h3>
                <label className="cw-domain-field">
                  {t("editors.stage.ui.editCamera")}
                  <select
                    aria-label={t("editors.stage.ui.editCamera")}
                    value={sampled.cameraId}
                    onChange={(event) =>
                      edit((current) => ({
                        ...current,
                        activeCameraId: event.target.value,
                        cameraSource: "camera",
                      }))
                    }
                  >
                    {stage.cameras.map((camera) => (
                      <option value={camera.id} key={camera.id}>
                        {camera.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="cw-domain-field">
                  {t("editors.stage.ui.cameraNameAria")}
                  <input
                    aria-label={t("editors.stage.ui.cameraNameAria")}
                    value={
                      stage.cameras.find(
                        (camera) => camera.id === sampled.cameraId,
                      )?.name ?? ""
                    }
                    onChange={(event) =>
                      edit((current) => ({
                        ...current,
                        cameras: current.cameras.map((camera) =>
                          camera.id === sampled.cameraId
                            ? { ...camera, name: event.target.value }
                            : camera,
                        ),
                      }))
                    }
                  />
                </label>
                <div className="cw-stage-camera-actions">
                  <button onClick={addCamera}>
                    {t("editors.stage.ui.copyCamera")}
                  </button>
                  <button
                    disabled={
                      stage.cameras.length === 1 ||
                      stage.cameraSource === "storyboard"
                    }
                    onClick={removeCamera}
                  >
                    {t("editors.stage.ui.deleteCamera")}
                  </button>
                </div>
                <label className="cw-domain-field">
                  {t("editors.stage.ui.outputAspect")}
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
                </label>
                <label className="cw-domain-field">
                  {t("editors.stage.ui.source")}
                  <select
                    aria-label={t("editors.stage.ui.sourceAria")}
                    value={stage.cameraSource}
                    onChange={(event) =>
                      edit((current) => ({
                        ...current,
                        cameraSource: event.target
                          .value as LocalStageDocument["cameraSource"],
                      }))
                    }
                  >
                    <option value="camera">
                      {t("editors.stage.ui.currentCamera")}
                    </option>
                    <option value="storyboard">
                      {t("editors.stage.ui.storyboardCut")}
                    </option>
                  </select>
                </label>
                <VectorFields
                  label={t("editors.stage.ui.cameraShort")}
                  value={cameraValue.position}
                  onChange={(position) => editCamera({ position })}
                />
                <VectorFields
                  label={t("editors.stage.ui.target")}
                  value={cameraValue.target}
                  onChange={(target) => editCamera({ target })}
                />
                <label className="cw-domain-field">
                  {t("editors.stage.ui.focal")}
                  <input
                    type="number"
                    min={1}
                    step={1}
                    value={Number(focalLength(cameraValue.fov).toFixed(1))}
                    onChange={(event) => {
                      const focal = Number(event.target.value);
                      if (focal > 0) editCamera({ fov: fovFromFocal(focal) });
                    }}
                  />
                </label>
                <label className="cw-domain-field">
                  {t("editors.stage.ui.verticalFov", {
                    value: cameraValue.fov.toFixed(1),
                  })}
                  <input
                    type="range"
                    min={10}
                    max={120}
                    step={0.1}
                    value={cameraValue.fov}
                    onChange={(event) =>
                      editCamera({ fov: Number(event.target.value) })
                    }
                  />
                </label>
                <button
                  onClick={() => {
                    setSelected(null);
                    editCamera(defaultStageCamera());
                  }}
                >
                  {t("editors.stage.ui.resetCamera")}
                </button>
              </div>
            </aside>
          </div>
          <p className="cw-domain-note cw-stage-footer-hint">
            {t("editors.stage.ui.footerHint")}
          </p>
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
        </fieldset>
      </div>
    </EditorModal>
  );
}
export default DirectorStage;
