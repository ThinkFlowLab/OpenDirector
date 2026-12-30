import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "three";
import {
  createStageInfiniteGrid,
  STAGE_GRID_FADE_END,
  STAGE_GRID_FADE_START,
  STAGE_GRID_FOCUS_FEATHER,
  STAGE_GRID_FOCUS_MIN_RADIUS,
  STAGE_GRID_MAJOR_SPACING,
  updateStageInfiniteGrid,
  updateStageInfiniteGridObjects,
} from "../../../apps/web/src/features/media-tools/stageInfiniteGrid.ts";

test("infinite grid uses derivative anti-aliasing and distance fade", () => {
  const grid = createStageInfiniteGrid();

  assert.match(grid.material.fragmentShader, /fwidth\(coordinate\)/);
  assert.match(grid.material.fragmentShader, /minorVisibility/);
  assert.match(grid.material.fragmentShader, /stageGridWorldPosition\.xz/);
  assert.match(grid.material.fragmentShader, /stageGridFocusCenter/);
  assert.match(grid.material.fragmentShader, /max\(focusFade, distanceFade/);
  assert.match(
    grid.material.fragmentShader,
    new RegExp(
      `${STAGE_GRID_FADE_START.toFixed(1)}[\\s\\S]*${STAGE_GRID_FADE_END.toFixed(1)}`,
    ),
  );
  assert.equal(grid.material.transparent, true);
  assert.equal(grid.material.depthWrite, false);
  assert.equal(grid.material.toneMapped, false);
  assert.equal(grid.rotation.x, -Math.PI / 2);
});

test("infinite grid clear region follows the director view and visible objects", () => {
  const grid = createStageInfiniteGrid();
  const camera = new THREE.PerspectiveCamera(45, 16 / 9, 0.1, 100);
  camera.position.set(0, 8, 12);
  camera.lookAt(0, 0, 0);
  camera.updateProjectionMatrix();
  const objects = new THREE.Group();

  updateStageInfiniteGridObjects(grid, objects);
  updateStageInfiniteGrid(grid, camera);
  const focusCenter = grid.material.uniforms.stageGridFocusCenter!
    .value as THREE.Vector2;
  const focusRange = grid.material.uniforms.stageGridFocusRange!
    .value as THREE.Vector2;
  assert.ok(focusCenter.distanceTo(new THREE.Vector2(0, 0)) < 0.001);
  assert.deepEqual(focusRange.toArray(), [
    STAGE_GRID_FOCUS_MIN_RADIUS,
    STAGE_GRID_FOCUS_MIN_RADIUS + STAGE_GRID_FOCUS_FEATHER,
  ]);

  const visible = new THREE.Mesh(new THREE.BoxGeometry(2, 2, 2));
  visible.position.set(4, 1, 0);
  objects.add(visible);
  const outsideView = new THREE.Mesh(new THREE.BoxGeometry(2, 2, 2));
  outsideView.position.set(-200, 1, 0);
  objects.add(outsideView);
  updateStageInfiniteGridObjects(grid, objects);
  updateStageInfiniteGrid(grid, camera);

  assert.ok(focusCenter.x > 1 && focusCenter.x < 3);
  assert.ok(Math.abs(focusCenter.y) < 0.001);
  assert.equal(focusRange.x, STAGE_GRID_FOCUS_MIN_RADIUS);
  assert.equal(
    focusRange.y,
    STAGE_GRID_FOCUS_MIN_RADIUS + STAGE_GRID_FOCUS_FEATHER,
  );
});

test("infinite grid follows each rendering camera on major-cell boundaries", () => {
  const grid = createStageInfiniteGrid();
  const camera = new THREE.PerspectiveCamera();
  camera.position.set(12.6, 8, -7.6);
  const cameraUniform = grid.material.uniforms.stageGridCameraPosition!.value;

  updateStageInfiniteGrid(grid, camera);

  assert.deepEqual(grid.position.toArray(), [15, 0, -10]);
  assert.deepEqual((cameraUniform as THREE.Vector3).toArray(), [12.6, 8, -7.6]);
  camera.position.set(-2.6, 4, 2.4);
  updateStageInfiniteGrid(grid, camera);
  assert.deepEqual(grid.position.toArray(), [-STAGE_GRID_MAJOR_SPACING, 0, 0]);
  assert.equal(
    grid.material.uniforms.stageGridCameraPosition!.value,
    cameraUniform,
    "camera updates reuse the live uniform vector",
  );
});
