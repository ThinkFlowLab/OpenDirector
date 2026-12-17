import * as THREE from "three";
import type { StageCamera, StageSample } from "./stageDocument.ts";

/** The live viewport a thumbnail is pictured from. The pass borrows its canvas for
 * one frame and leaves everything as it found it. */
export interface StageStoryboardThumbnailViewport {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  /** Hide what only the viewport shows, and return how to put it back. */
  hideViewport: () => () => void;
  /** Pose the scene's objects as a sample has them at its time. */
  pose: (sample: StageSample) => void;
  /** Put the scene back as the viewport shows it now, and draw that frame. */
  show: () => void;
}

/** As far as the viewport's cameras see. */
const NEAR = 0.05;
const FAR = 1000;

/** Pose a camera as a sample has it: level first, then the look at its target,
 * with the sampled roll applied around the view axis. */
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

/** Copy a WebGL viewport rectangle in device pixels into a 2D canvas. */
export function copyStageViewportPixels(
  source: HTMLCanvasElement,
  context: CanvasRenderingContext2D,
  rect: { x: number; y: number; width: number; height: number },
) {
  const { x, y, width, height } = rect;
  context.drawImage(source, x, source.height - y - height, width, height, 0, 0, width, height);
}

/**
 * Picture one frame of the live scene, through a camera of its own.
 *
 * The frame is drawn into a corner of the canvas the viewport owns, at exactly the
 * size it is read back at, and copied out from there. Drawing to that canvas is what
 * the viewport itself does, so the picture has the viewport's tone mapping and
 * colour; a render target would give it neither. The canvas is not resized, and
 * nothing of this frame stays on it: whatever happens, the viewport's own frame is
 * drawn again before this returns, in the same task, so no other frame is ever seen.
 */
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
    // The corner in the canvas's own units. The drawing buffer is that times the
    // pixel ratio, so the picture comes out at `size` device pixels exactly.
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
