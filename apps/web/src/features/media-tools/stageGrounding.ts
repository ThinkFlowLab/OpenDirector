import * as THREE from "three";

export const STAGE_GROUND_LEVEL = 0;

export function groundedPositionY(
  object: THREE.Object3D,
  desiredPositionY: number,
  groundY = STAGE_GROUND_LEVEL,
): number {
  object.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(object);
  if (bounds.isEmpty() || !Number.isFinite(bounds.min.y))
    return desiredPositionY;
  const localBottom = bounds.min.y - object.position.y;
  return desiredPositionY + groundY - localBottom;
}

export function groundObject(
  object: THREE.Object3D,
  groundY = STAGE_GROUND_LEVEL,
): number {
  object.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(object);
  if (bounds.isEmpty() || !Number.isFinite(bounds.min.y)) return 0;
  const previousY = object.position.y;
  const nextY = previousY + groundY - bounds.min.y;
  object.position.y = nextY;
  object.updateMatrixWorld(true);
  return nextY - previousY;
}
