import * as THREE from "three";
import type { StageCamera } from "./stageConsoleDocument.ts";
const NEAR = 0.05;
const FAR = 1000;

export function poseStagePreviewCamera(
  camera: THREE.PerspectiveCamera,
  pose: StageCamera,
  aspect: number,
  fov = pose.fov,
) {
  camera.aspect = aspect;
  camera.fov = fov;
  camera.position.set(pose.position.x, pose.position.y, pose.position.z);
  camera.up.set(0, 1, 0);
  camera.lookAt(pose.target.x, pose.target.y, pose.target.z);
  camera.rotateZ(pose.roll ?? 0);
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld(true);
}

export function copyStageViewportPixels(
  source: HTMLCanvasElement,
  context: CanvasRenderingContext2D,
  rect: { x: number; y: number; width: number; height: number },
) {
  const { x, y, width, height } = rect;
  context.drawImage(source, x, source.height - y - height, width, height, 0, 0, width, height);
}
