import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { removeStageCenterHandle } from "./stageGeometryControls.ts";
import { poseStagePreviewCamera } from "./stageStoryboardThumbnailRender.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { StageCamera, Vector3Value as Vec3 } from "./stageDocument.ts";

export interface CameraMovePicture {
  image: string;
  camera: StageCamera;
}

/** A transient viewport. TransformControls edits only the draft; OrbitControls
 * edits only the director view. Neither writes project content or history. */
export function StageCameraMoveGeometry({
  image,
  viewCamera,
  pose,
  mode,
  disabled,
  onEdit,
  onPlace,
  onDragChange,
  onView,
}: {
  image: string;
  viewCamera: StageCamera;
  pose: StageCamera;
  mode: "place" | "target" | "bearing";
  disabled: boolean;
  onEdit: (field: "position" | "target", value: Vec3) => void;
  onPlace: () => void;
  onDragChange: (dragging: boolean) => void;
  onView: (camera: StageCamera) => void;
}) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const latest = useRef({
    pose,
    mode,
    disabled,
    onEdit,
    onPlace,
    onDragChange,
    onView,
  });
  latest.current = {
    pose,
    mode,
    disabled,
    onEdit,
    onPlace,
    onDragChange,
    onView,
  };
  const runtime = useRef<{ sync: () => void; cancel: () => void } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const container = host.current!;
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      viewCamera.fov,
      container.clientWidth / Math.max(1, container.clientHeight),
      0.05,
      10000,
    );
    poseStagePreviewCamera(
      camera,
      viewCamera,
      container.clientWidth / Math.max(1, container.clientHeight),
    );
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
    } catch {
      setFailed(true);
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0, 0);
    const canvas = renderer.domElement;
    canvas.tabIndex = 0;
    canvas.setAttribute("role", "application");
    canvas.setAttribute("aria-label", t("cameraMove.geometryControls"));
    container.append(canvas);
    const orbit = new OrbitControls(camera, canvas);
    orbit.target.set(
      viewCamera.target.x,
      viewCamera.target.y,
      viewCamera.target.z,
    );
    orbit.enableDamping = false;
    orbit.update();
    const target = new THREE.Mesh(
      new THREE.SphereGeometry(0.11, 16, 12),
      new THREE.MeshBasicMaterial({ color: 0xff243c, depthTest: false }),
    );
    scene.add(target);
    const stem = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(),
        new THREE.Vector3(),
      ]),
      new THREE.LineBasicMaterial({ color: 0xdddddd, depthTest: false }),
    );
    scene.add(stem);
    const foot = new THREE.Mesh(
      new THREE.RingGeometry(0.09, 0.12, 32),
      new THREE.MeshBasicMaterial({
        color: 0xdddddd,
        side: THREE.DoubleSide,
        depthTest: false,
      }),
    );
    foot.rotation.x = -Math.PI / 2;
    scene.add(foot);
    const ringRadius = 1.1;
    // The visible arc is a handle for a complete 360-degree yaw, not a path limit.
    const ring = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints(
        Array.from(
          { length: 97 },
          (_, i) =>
            new THREE.Vector3(
              Math.sin((i / 96 - 0.5) * Math.PI) * ringRadius,
              0,
              Math.cos((i / 96 - 0.5) * Math.PI) * ringRadius,
            ),
        ),
      ),
      new THREE.LineBasicMaterial({ color: 0x7ced48, depthTest: false }),
    );
    scene.add(ring);
    const bearingHandle = new THREE.Mesh(
      new THREE.PlaneGeometry(0.19, 0.19),
      new THREE.MeshBasicMaterial({
        color: 0x7ced48,
        depthTest: false,
        side: THREE.DoubleSide,
      }),
    );
    bearingHandle.renderOrder = 10;
    scene.add(bearingHandle);
    const control = new TransformControls(camera, canvas);
    control.showXY = control.showXZ = control.showYZ = false;
    removeStageCenterHandle(control);
    scene.add(control.getHelper());
    const heightLabel = document.createElement("output");
    heightLabel.className = "cw-stage-move-height";
    container.append(heightLabel);
    let frame = 0;
    const draw = () => {
      if (!frame)
        frame = requestAnimationFrame(() => {
          frame = 0;
          renderer.render(scene, camera);
        });
    };
    const toVec = (v: Vec3) => new THREE.Vector3(v.x, v.y, v.z);
    const sync = () => {
      const p = latest.current;
      if (!control.dragging) target.position.copy(p.pose.target);
      target.visible = p.mode !== "place" || !!placement;
      foot.visible = stem.visible = target.visible;
      heightLabel.style.display = target.visible ? "block" : "none";
      const labelPosition = new THREE.Vector3(
        p.pose.target.x,
        p.pose.target.y / 2,
        p.pose.target.z,
      ).project(camera);
      heightLabel.style.left = `${(labelPosition.x + 1) * 50}%`;
      heightLabel.style.top = `${(1 - labelPosition.y) * 50}%`;
      heightLabel.textContent = `${p.pose.target.y.toFixed(2)} m`;
      foot.position.set(p.pose.target.x, 0.005, p.pose.target.z);
      const points = stem.geometry.attributes.position;
      points.setXYZ(0, p.pose.target.x, 0, p.pose.target.z);
      points.setXYZ(1, p.pose.target.x, p.pose.target.y, p.pose.target.z);
      points.needsUpdate = true;
      ring.visible = p.mode === "bearing";
      ring.position.copy(p.pose.target);
      const yaw = Math.atan2(
        p.pose.position.x - p.pose.target.x,
        p.pose.position.z - p.pose.target.z,
      );
      ring.rotation.y = yaw;
      bearingHandle.visible = ring.visible;
      bearingHandle.position.set(
        p.pose.target.x + Math.sin(yaw) * ringRadius,
        p.pose.target.y,
        p.pose.target.z + Math.cos(yaw) * ringRadius,
      );
      bearingHandle.quaternion.copy(camera.quaternion);
      bearingHandle.rotateZ(Math.PI / 4);
      if (p.disabled || p.mode !== "target") control.detach();
      else if (control.object !== target) control.attach(target);
      draw();
    };
    const raycaster = new THREE.Raycaster();
    const ray = (event: PointerEvent) => {
      const bounds = canvas.getBoundingClientRect();
      raycaster.setFromCamera(
        new THREE.Vector2(
          ((event.clientX - bounds.left) / bounds.width) * 2 - 1,
          (-(event.clientY - bounds.top) / bounds.height) * 2 + 1,
        ),
        camera,
      );
      return raycaster;
    };
    let placement: {
      id: number;
      y: number;
      point: Vec3;
      before: StageCamera;
    } | null = null;
    let bearing: { id: number; angle: number; before: StageCamera } | null =
      null;
    let original: Vec3 | null = null;
    const cancel = () => {
      if (placement || bearing) {
        const gesture = placement ?? bearing!;
        placement = null;
        bearing = null;
        latest.current.onEdit("target", gesture.before.target);
        latest.current.onEdit("position", gesture.before.position);
        if (canvas.hasPointerCapture(gesture.id))
          canvas.releasePointerCapture(gesture.id);
      }
      if (original) {
        const before = original;
        original = null;
        latest.current.onEdit("target", before);
        control.pointerUp(null);
      }
      orbit.enabled = true;
      latest.current.onDragChange(false);
      sync();
    };
    const down = (event: PointerEvent) => {
      if (latest.current.disabled || event.button !== 0) return;
      const p = latest.current;
      canvas.focus({ preventScroll: true });
      if (p.mode === "place") {
        const hit = ray(event).ray.intersectPlane(
          new THREE.Plane(new THREE.Vector3(0, 1, 0), 0),
          new THREE.Vector3(),
        );
        if (!hit) return;
        placement = {
          id: event.pointerId,
          y: event.clientY,
          point: { x: hit.x, y: 0, z: hit.z },
          before: structuredClone(p.pose),
        };
        orbit.enabled = false;
        event.stopImmediatePropagation();
        canvas.setPointerCapture(event.pointerId);
        latest.current.onDragChange(true);
        p.onEdit("target", placement.point);
        sync();
      } else if (p.mode === "bearing") {
        const local = ray(event);
        local.params.Line!.threshold = 0.18;
        if (
          !local.intersectObject(bearingHandle).length &&
          !local.intersectObject(ring).length
        )
          return;
        const hit = local.ray.intersectPlane(
          new THREE.Plane(new THREE.Vector3(0, 1, 0), -p.pose.target.y),
          new THREE.Vector3(),
        );
        if (!hit) return;
        bearing = {
          id: event.pointerId,
          angle: Math.atan2(hit.x - p.pose.target.x, hit.z - p.pose.target.z),
          before: structuredClone(p.pose),
        };
        orbit.enabled = false;
        event.stopImmediatePropagation();
        canvas.setPointerCapture(event.pointerId);
        p.onDragChange(true);
      }
    };
    const move = (event: PointerEvent) => {
      if (placement?.id === event.pointerId) {
        const depth = camera.position.distanceTo(toVec(placement.point));
        const units =
          (2 * depth * Math.tan((camera.fov * Math.PI) / 360)) /
          Math.max(1, canvas.clientHeight);
        latest.current.onEdit("target", {
          ...placement.point,
          y: Math.max(0, (placement.y - event.clientY) * units),
        });
        sync();
      } else if (bearing?.id === event.pointerId) {
        const p = bearing.before;
        const hit = ray(event).ray.intersectPlane(
          new THREE.Plane(new THREE.Vector3(0, 1, 0), -p.target.y),
          new THREE.Vector3(),
        );
        if (!hit) return;
        const yaw =
          Math.atan2(hit.x - p.target.x, hit.z - p.target.z) - bearing.angle;
        const dx = p.position.x - p.target.x,
          dz = p.position.z - p.target.z;
        latest.current.onEdit("position", {
          x: p.target.x + dx * Math.cos(yaw) + dz * Math.sin(yaw),
          y: p.position.y,
          z: p.target.z - dx * Math.sin(yaw) + dz * Math.cos(yaw),
        });
        sync();
      }
    };
    const up = (event: PointerEvent) => {
      if (placement?.id !== event.pointerId && bearing?.id !== event.pointerId)
        return;
      const placed = !!placement;
      placement = null;
      bearing = null;
      if (canvas.hasPointerCapture(event.pointerId))
        canvas.releasePointerCapture(event.pointerId);
      orbit.enabled = true;
      latest.current.onDragChange(false);
      if (placed) latest.current.onPlace();
      sync();
    };
    const drag = (event: { value: unknown }) => {
      orbit.enabled = !event.value;
      if (event.value) original = { ...latest.current.pose.target };
      else original = null;
      latest.current.onDragChange(!!event.value);
    };
    const change = () => {
      if (control.dragging) {
        const p = target.position;
        latest.current.onEdit("target", { x: p.x, y: p.y, z: p.z });
      }
      draw();
    };
    const view = () => {
      if (placement || bearing || control.dragging) return;
      latest.current.onView({
        position: {
          x: camera.position.x,
          y: camera.position.y,
          z: camera.position.z,
        },
        target: { x: orbit.target.x, y: orbit.target.y, z: orbit.target.z },
        fov: camera.fov,
      });
      sync();
    };
    canvas.addEventListener("pointerdown", down, true);
    canvas.addEventListener("pointermove", move);
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", cancel);
    canvas.addEventListener("lostpointercapture", () => {
      if (placement || bearing) cancel();
    });
    window.addEventListener("blur", cancel);
    canvas.addEventListener("blur", cancel);
    control.addEventListener("dragging-changed", drag);
    control.addEventListener("objectChange", change);
    control.addEventListener("change", draw);
    orbit.addEventListener("change", view);
    const resize = new ResizeObserver(() => {
      camera.aspect =
        container.clientWidth / Math.max(1, container.clientHeight);
      camera.updateProjectionMatrix();
      renderer.setSize(container.clientWidth, container.clientHeight);
      sync();
    });
    resize.observe(container);
    runtime.current = { sync, cancel };
    sync();
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("blur", cancel);
      resize.disconnect();
      control.dispose();
      orbit.dispose();
      scene.traverse((object) => {
        if (object instanceof THREE.Mesh || object instanceof THREE.Line) {
          object.geometry.dispose();
          const materials = Array.isArray(object.material)
            ? object.material
            : [object.material];
          materials.forEach((material) => material.dispose());
        }
      });
      renderer.dispose();
      renderer.forceContextLoss();
      canvas.remove();
      heightLabel.remove();
      runtime.current = null;
    };
    // The scene view is stable while authoring. A reset deliberately remounts this viewport.
  }, []);
  useEffect(() => runtime.current?.sync(), [pose, mode, disabled]);
  useEffect(() => {
    host.current
      ?.querySelector("canvas")
      ?.setAttribute("aria-label", t("cameraMove.geometryControls"));
  }, [t]);
  return (
    <div
      ref={host}
      data-move-geometry
      className="cw-stage-move-geometry"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          runtime.current?.cancel();
          event.stopPropagation();
        }
        if (disabled || mode !== "target") return;
        const axis = (
          {
            ArrowLeft: "x",
            ArrowRight: "x",
            ArrowUp: "y",
            ArrowDown: "y",
            PageUp: "z",
            PageDown: "z",
          } as const
        )[event.key as "ArrowLeft"];
        if (!axis) return;
        event.preventDefault();
        const sign = ["ArrowLeft", "ArrowDown", "PageDown"].includes(event.key)
          ? -1
          : 1;
        onEdit("target", {
          ...pose.target,
          [axis]: pose.target[axis] + sign * (event.shiftKey ? 0.01 : 0.1),
        });
      }}
    >
      <img
        data-move-view="scene"
        src={image}
        alt={t("cameraMove.scene")}
        draggable={false}
      />
      {failed && <p role="alert">{t("editors.stage.ui.rendererNotReady")}</p>}
    </div>
  );
}
