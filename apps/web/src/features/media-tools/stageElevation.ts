import * as THREE from "three";
import { STAGE_GROUND_LEVEL } from "./stageGrounding.ts";

export const STAGE_ELEVATION_MIN = 0.005;
export const STAGE_ELEVATION_RING_DIAMETER = 12;

const RING_SEGMENTS = 40;
const LABEL_PADDING = 3;
const LABEL_MIN_LINE = 12;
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
  segments: readonly (readonly [StageElevationPoint, StageElevationPoint])[];
  label: StageElevationPoint;
}

export function stageElevationHeight(
  bottomY: number,
  groundY = STAGE_GROUND_LEVEL,
): number | null {
  const height = bottomY - groundY;
  return Number.isFinite(height) && height >= STAGE_ELEVATION_MIN
    ? height
    : null;
}

export const formatStageElevation = (height: number) => height.toFixed(2);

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
  const labelX =
    right + label.width <= viewport.width || left < 0 ? right : left;
  return {
    segments: [[foot, bottom]],
    label: { x: labelX, y: middle.y - label.height / 2 },
  };
}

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
    if (!screen) return "";
    path += `${step === 0 ? "M" : "L"}${screen.x.toFixed(1)} ${screen.y.toFixed(1)}`;
  }
  return path + "Z";
}

export interface StageElevationScreenPoint extends StageElevationPoint {
  depth: number;
}

const viewScratch = new THREE.Vector3();
export function stageElevationScreenPoint(
  world: THREE.Vector3,
  camera: THREE.PerspectiveCamera,
  toViewport: (ndc: StageElevationPoint) => StageElevationPoint,
): StageElevationScreenPoint | null {
  viewScratch.copy(world).applyMatrix4(camera.matrixWorldInverse);
  if (!(viewScratch.z < -camera.near)) return null;
  const depth = -viewScratch.z;
  viewScratch.applyMatrix4(camera.projectionMatrix);
  const screen = toViewport({ x: viewScratch.x, y: viewScratch.y });
  return { x: screen.x, y: screen.y, depth };
}
