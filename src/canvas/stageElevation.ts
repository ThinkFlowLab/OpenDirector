import * as THREE from "three";
import { STAGE_GROUND_LEVEL } from "./stageGrounding.ts";

/** The smallest height the readout shows. A subject placed or dropped by its
 * rendered bottom lands within floating-point noise of the ground, and below
 * this the value would round to zero. */
export const STAGE_ELEVATION_MIN = 0.005;
/** Diameter of the ring at the landing point, in CSS pixels however far the
 * camera stands from it. */
export const STAGE_ELEVATION_RING_DIAMETER = 12;

const RING_SEGMENTS = 40;
/** Room the line leaves above and below a value it frames. */
const LABEL_PADDING = 3;
/** The least line left beyond a framed value. A shorter one stands the value
 * beside it instead. */
const LABEL_MIN_LINE = 12;
/** Space between the line and a value that stands beside it. */
const LABEL_SIDE_GAP = 6;

export interface StageElevationPoint {
  x: number;
  y: number;
}
export interface StageElevationSize {
  width: number;
  height: number;
}
export interface StageElevationLayout {
  /** The line from the subject to the ground, whole or in two pieces around
   * the value. */
  segments: readonly (readonly [StageElevationPoint, StageElevationPoint])[];
  /** The value's top-left corner. */
  label: StageElevationPoint;
}

/**
 * How far a subject's lowest rendered point stands above the business ground,
 * or null when the subject stands on the ground or reaches below it. It is
 * the distance drop-to-ground moves the subject, so the two agree on what
 * counts as lifted.
 */
export function stageElevationHeight(
  bottomY: number,
  groundY = STAGE_GROUND_LEVEL,
): number | null {
  const height = bottomY - groundY;
  return Number.isFinite(height) && height >= STAGE_ELEVATION_MIN
    ? height
    : null;
}

/** The value in metres, to the two decimals the position fields keep. */
export const formatStageElevation = (height: number) => height.toFixed(2);

/**
 * Where the line and its value go, from the landing point and the subject's
 * lowest point as already projected into the viewport. A line long enough
 * frames its value in a gap. A short one, or one whose value would cross the
 * viewport's edge, stands the value beside it on the side that has room.
 */
export function layoutStageElevation(
  foot: StageElevationPoint,
  bottom: StageElevationPoint,
  label: StageElevationSize,
  viewport: StageElevationSize,
): StageElevationLayout {
  const dx = bottom.x - foot.x;
  const dy = bottom.y - foot.y;
  const length = Math.hypot(dx, dy);
  const ux = length > 1e-6 ? dx / length : 0;
  const uy = length > 1e-6 ? dy / length : -1;
  const middle = { x: (foot.x + bottom.x) / 2, y: (foot.y + bottom.y) / 2 };
  const framed = label.height + LABEL_PADDING * 2;
  const fitsAcross =
    middle.x - label.width / 2 >= 0 &&
    middle.x + label.width / 2 <= viewport.width;
  if (length >= framed + LABEL_MIN_LINE * 2 && fitsAcross) {
    const half = framed / 2;
    return {
      segments: [
        [foot, { x: middle.x - ux * half, y: middle.y - uy * half }],
        [{ x: middle.x + ux * half, y: middle.y + uy * half }, bottom],
      ],
      label: {
        x: middle.x - label.width / 2,
        y: middle.y - label.height / 2,
      },
    };
  }
  const right = middle.x + LABEL_SIDE_GAP;
  const left = middle.x - LABEL_SIDE_GAP - label.width;
  // The right side unless it has no room and the left has.
  const labelX =
    right + label.width <= viewport.width || left < 0 ? right : left;
  return {
    segments: [[foot, bottom]],
    label: { x: labelX, y: middle.y - label.height / 2 },
  };
}

/** The world radius that keeps the ring at its screen diameter at a view depth. */
export function stageElevationRingRadius(
  depth: number,
  fovDegrees: number,
  viewportHeight: number,
): number {
  if (!(depth > 0) || !(viewportHeight > 0)) return 0;
  const visibleHeight =
    2 * depth * Math.tan(THREE.MathUtils.degToRad(fovDegrees) / 2);
  return (STAGE_ELEVATION_RING_DIAMETER / 2) * (visibleHeight / viewportHeight);
}

const ringScratch = new THREE.Vector3();
/**
 * The ring where the ground meets the camera: a circle on the ground plane,
 * projected point by point, so it lies flat on that plane from any angle.
 * `project` is the same projection the line's endpoints go through. An empty
 * path means part of the circle is behind the camera.
 */
export function stageElevationRingPath(
  center: THREE.Vector3,
  radius: number,
  project: (point: THREE.Vector3) => StageElevationPoint | null,
): string {
  let path = "";
  for (let step = 0; step < RING_SEGMENTS; step += 1) {
    const angle = (Math.PI * 2 * step) / RING_SEGMENTS;
    const screen = project(
      ringScratch.set(
        center.x + Math.cos(angle) * radius,
        center.y,
        center.z + Math.sin(angle) * radius,
      ),
    );
    // A circle the camera stands inside has no honest shape on screen.
    if (!screen) return "";
    path += `${step === 0 ? "M" : "L"}${screen.x.toFixed(1)} ${screen.y.toFixed(1)}`;
  }
  return path + "Z";
}

export interface StageElevationScreenPoint extends StageElevationPoint {
  /** Distance along the camera's view axis. */
  depth: number;
}

const viewScratch = new THREE.Vector3();
/**
 * Where a world point lands in the viewport for a camera, or null when the
 * point is behind it: a projection of such a point mirrors across the frame
 * instead of falling outside it. `toViewport` receives the point in normalised
 * device coordinates. The camera's world matrix must be current;
 * `camera.updateMatrixWorld()` makes it so. Neither argument is changed.
 */
export function stageElevationScreenPoint(
  world: THREE.Vector3,
  camera: THREE.PerspectiveCamera,
  toViewport: (ndc: StageElevationPoint) => StageElevationPoint,
): StageElevationScreenPoint | null {
  // The camera looks down its negative Z, so a point at or behind the near
  // plane has no place on screen.
  viewScratch.copy(world).applyMatrix4(camera.matrixWorldInverse);
  if (!(viewScratch.z < -camera.near)) return null;
  const depth = -viewScratch.z;
  viewScratch.applyMatrix4(camera.projectionMatrix);
  const screen = toViewport({ x: viewScratch.x, y: viewScratch.y });
  return { x: screen.x, y: screen.y, depth };
}
