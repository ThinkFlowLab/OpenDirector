import * as THREE from "three";

/** Business ground height. The visible ground mesh sits a small amount below
 * this plane to avoid depth fighting with objects that are exactly grounded. */
export const STAGE_GROUND_LEVEL = 0;

/**
 * Return the root Y that puts an object with its current local shape on the
 * requested ground plane. The object is measured at its current transform so
 * rotation and scale are included, while the returned value can use a new X/Z
 * placement without mutating the measured object.
 */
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

/** Snap the object in place and return the applied local Y delta. */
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
