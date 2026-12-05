import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import { removeStageCenterHandle } from "./stageGeometryControls.ts";
import { poseStagePreviewCamera } from "./stageStoryboardThumbnailRender.ts";
import { useI18n } from "../i18n/I18nProvider.tsx";
import type { StageCamera, Vector3Value as Vec3 } from "./stageDocument.ts";

export interface CameraMovePicture {
  image: string;
  camera: StageCamera;
}

/** A viewport adapter for the same world-space camera/viewpoint translation
 * semantics as the main stage. It owns no document or authoring history. */
export function StageCameraMoveGeometry({
  image,
  viewCamera,
  pose,
  disabled,
  onEdit,
  onGesture,
  onFit,
  endpoint,
  onSelectEndpoint,
  onDragChange,
}: {
  image: string;
  viewCamera: StageCamera;
  pose: StageCamera;
  disabled: boolean;
  onEdit: (field: "position" | "target", value: Vec3) => void;
  onGesture: () => void;
  onFit: () => void;
  endpoint: "position" | "target";
  onSelectEndpoint: (endpoint: "position" | "target") => void;
  onDragChange: (dragging: boolean) => void;
}) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const latest = useRef({ pose, disabled, onEdit, onGesture, onDragChange });
  latest.current = { pose, disabled, onEdit, onGesture, onDragChange };
  const [failed, setFailed] = useState(false);
  const runtime = useRef<{ sync: () => void; cancel: () => void } | null>(null);
  const selected = useRef(endpoint);
  selected.current = endpoint;
  useEffect(() => {
    const container = host.current!;
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      viewCamera.fov,
      16 / 9,
      0.05,
      1000,
    );
    poseStagePreviewCamera(camera, viewCamera, { x: 0, y: 1, z: 0 }, 16 / 9);
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: false });
    } catch {
      setFailed(true);
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0, 0);
    renderer.domElement.tabIndex = 0;
    renderer.domElement.setAttribute("role", "application");
    container.append(renderer.domElement);
    const endpoints = {
      position: new THREE.Mesh(
        new THREE.SphereGeometry(0.14, 12, 8),
        new THREE.MeshBasicMaterial({ color: 0x8ea6ff, depthTest: false }),
      ),
      target: new THREE.Mesh(
        new THREE.SphereGeometry(0.14, 12, 8),
        new THREE.MeshBasicMaterial({ color: 0xffc861, depthTest: false }),
      ),
    };
    scene.add(endpoints.position, endpoints.target);
    const lineGeometry = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(),
      new THREE.Vector3(),
    ]);
    const lineMaterial = new THREE.LineBasicMaterial({
      color: 0xffc861,
      depthTest: false,
    });
    scene.add(new THREE.Line(lineGeometry, lineMaterial));
    const control = new TransformControls(camera, renderer.domElement);
    control.showXY = control.showYZ = control.showXZ = false;
    // The main stage disables the free center handle too: only world axes edit endpoints.
    const helper = control.getHelper();
    removeStageCenterHandle(control);
    scene.add(helper);
    let original: Vec3 | null = null;
    let cancelled = false;
    let frame = 0;
    const draw = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        renderer.render(scene, camera);
      });
    };
    const sync = () => {
      if (!control.dragging) {
        endpoints.position.position.copy(latest.current.pose.position);
        endpoints.target.position.copy(latest.current.pose.target);
      }
      if (latest.current.disabled) control.detach();
      else if (control.object !== endpoints[selected.current])
        control.attach(endpoints[selected.current]);
      const points = lineGeometry.attributes.position;
      [endpoints.position, endpoints.target].forEach((object, index) =>
        points.setXYZ(
          index,
          object.position.x,
          object.position.y,
          object.position.z,
        ),
      );
      points.needsUpdate = true;
      draw();
    };
    const cancel = () => {
      if (!original) return;
      const before = original;
      original = null;
      cancelled = true;
      latest.current.onEdit(selected.current, before);
      endpoints[selected.current].position.copy(before);
      // pointerUp releases the control's drag state; release capture separately.
      control.pointerUp(null);
      const canvas = renderer.domElement;
      for (const id of captured)
        if (canvas.hasPointerCapture(id)) canvas.releasePointerCapture(id);
      captured.clear();
      original = null;
      sync();
    };
    const captured = new Set<number>();
    const pointerDown = (event: PointerEvent) => {
      captured.add(event.pointerId);
      renderer.domElement.focus();
    };
    const pointerEnd = (event: PointerEvent) => {
      captured.delete(event.pointerId);
    };
    const drag = (event: { value: unknown }) => {
      if (event.value) {
        original = { ...latest.current.pose[selected.current] };
        cancelled = false;
        latest.current.onDragChange(true);
        latest.current.onGesture();
      } else {
        if (original && !cancelled) {
          const p = endpoints[selected.current].position;
          latest.current.onEdit(selected.current, { x: p.x, y: p.y, z: p.z });
        }
        original = null;
        latest.current.onDragChange(false);
        sync();
      }
    };
    const change = () => {
      if (control.dragging && !cancelled) {
        const p = endpoints[selected.current].position;
        latest.current.onEdit(selected.current, { x: p.x, y: p.y, z: p.z });
      }
      draw();
    };
    control.addEventListener("dragging-changed", drag);
    control.addEventListener("objectChange", change);
    control.addEventListener("change", draw);
    renderer.domElement.addEventListener("pointerdown", pointerDown);
    renderer.domElement.addEventListener("pointerup", pointerEnd);
    renderer.domElement.addEventListener("pointercancel", cancel);
    renderer.domElement.addEventListener("lostpointercapture", cancel);
    renderer.domElement.addEventListener("blur", cancel);
    window.addEventListener("blur", cancel);
    const resize = new ResizeObserver(() => {
      renderer.setSize(container.clientWidth, container.clientHeight);
      draw();
    });
    resize.observe(container);
    runtime.current = { sync, cancel };
    sync();
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("blur", cancel);
      renderer.domElement.removeEventListener("pointerdown", pointerDown);
      renderer.domElement.removeEventListener("pointerup", pointerEnd);
      renderer.domElement.removeEventListener("pointercancel", cancel);
      renderer.domElement.removeEventListener("lostpointercapture", cancel);
      renderer.domElement.removeEventListener("blur", cancel);
      resize.disconnect();
      control.dispose();
      endpoints.position.geometry.dispose();
      endpoints.target.geometry.dispose();
      endpoints.position.material.dispose();
      endpoints.target.material.dispose();
      lineGeometry.dispose();
      lineMaterial.dispose();
      renderer.dispose();
      // This overlay owns its context; release it promptly across repeated
      // wizard opens without touching the stage renderer used for export.
      renderer.forceContextLoss();
      renderer.domElement.remove();
      runtime.current = null;
    };
  }, [viewCamera]);
  useEffect(() => {
    runtime.current?.sync();
  }, [pose, disabled, endpoint]);
  useEffect(() => {
    host.current
      ?.querySelector("canvas")
      ?.setAttribute("aria-label", t("cameraMove.geometryControls"));
  }, [t, viewCamera]);
  return (
    <>
      <div role="group" aria-label={t("cameraMove.geometryEndpoint")}>
        {(["position", "target"] as const).map((field) => (
          <button
            key={field}
            type="button"
            aria-pressed={endpoint === field}
            disabled={disabled}
            onClick={() => onSelectEndpoint(field)}
          >
            {t(
              field === "position"
                ? "cameraMove.geometryCamera"
                : "cameraMove.geometryTarget",
            )}
          </button>
        ))}
        <button
          type="button"
          disabled={disabled}
          onClick={() => {
            runtime.current?.cancel();
            onFit();
          }}
        >
          {t("cameraMove.geometryFit")}
        </button>
      </div>
      <div
        ref={host}
        data-move-geometry
        className="cw-stage-move-geometry"
        onKeyDown={(event) => {
          if (disabled) return;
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
          const negative = ["ArrowLeft", "ArrowDown", "PageDown"].includes(
            event.key,
          );
          onGesture();
          onEdit(endpoint, {
            ...pose[endpoint],
            [axis]:
              pose[endpoint][axis] +
              (negative ? -1 : 1) * (event.shiftKey ? 0.01 : 0.1),
          });
        }}
      >
        <img
          data-move-view="scene"
          src={image}
          alt={t("cameraMove.scene")}
          draggable={false}
        />
      </div>
      <p>{t("cameraMove.geometryHint")}</p>
      {failed && <p role="alert">{t("editors.stage.ui.rendererNotReady")}</p>}
    </>
  );
}
