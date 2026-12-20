import * as THREE from "three";
import type { StageCamera, StageSample } from "./stageDocument.ts";

export interface StageStoryboardThumbnailViewport {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  hideViewport: () => () => void;
  pose: (sample: StageSample) => void;
  show: () => void;
}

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

export function captureStageStoryboardThumbnail(
  viewport: StageStoryboardThumbnailViewport,
  sample: StageSample,
  size: { width: number; height: number },
): string {
  const { renderer, scene } = viewport;
  const camera = new THREE.PerspectiveCamera(
    sample.camera.fov,
    size.width / size.height,
    NEAR,
    FAR,
  );
  poseStagePreviewCamera(camera, sample.camera, size.width / size.height);
  const previous = {
    viewport: renderer.getViewport(new THREE.Vector4()),
    scissor: renderer.getScissor(new THREE.Vector4()),
    scissorTest: renderer.getScissorTest(),
  };
  const restoreViewport = viewport.hideViewport();
  try {
    viewport.pose(sample);
    const ratio = renderer.getPixelRatio();
    renderer.setScissorTest(true);
    renderer.setViewport(0, 0, size.width / ratio, size.height / ratio);
    renderer.setScissor(0, 0, size.width / ratio, size.height / ratio);
    renderer.render(scene, camera);
    const picture = document.createElement("canvas");
    picture.width = size.width;
    picture.height = size.height;
    const context = picture.getContext("2d");
    if (!context) throw new Error("Stage thumbnail canvas is unavailable");
    copyStageViewportPixels(renderer.domElement, context, { x: 0, y: 0, ...size });
    return picture.toDataURL("image/png");
  } finally {
    renderer.setViewport(previous.viewport);
    renderer.setScissor(previous.scissor);
    renderer.setScissorTest(previous.scissorTest);
    restoreViewport();
    viewport.show();
  }
}
