import * as THREE from "three";

export const STAGE_GROUND_LEVEL = 0;

export function stageGroundOffset(object: THREE.Object3D) {
  object.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(object);
  if (bounds.isEmpty() || !Number.isFinite(bounds.min.y)) return undefined;
  return STAGE_GROUND_LEVEL - bounds.min.y;
}

export function groundedPositionY(object: THREE.Object3D, desiredPositionY: number) {
  const offset = stageGroundOffset(object);
  return offset === undefined ? desiredPositionY : desiredPositionY + object.position.y + offset;
}
