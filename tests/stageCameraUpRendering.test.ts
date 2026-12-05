import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "three";
import {
  createLocalStage,
  parseLocalStageValue,
  sampleStageCamera,
  sampleStageCameraUp,
} from "../src/canvas/stageDocument.ts";
import { poseStagePreviewCamera } from "../src/canvas/stageStoryboardThumbnailRender.ts";

// Public parsing/sampling/posing seams: preserve authored keys, recover only
// the rendered orientation, and keep it independent of the preceding frame.
test("ordinary zero up keys reopen unchanged and render with world up", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.channels = {
    position: [],
    target: [],
    focalLength: [],
    up: [{ id: "zero", time: 0, value: { x: 0, y: 0, z: 0 } }],
  };
  const reopened = parseLocalStageValue(JSON.parse(JSON.stringify(stage)));
  assert.deepEqual(reopened.cameras[0]!.channels!.up, camera.channels.up);
  const up = sampleStageCameraUp(reopened, camera.id, 0);
  assert.deepEqual(up, { x: 0, y: 0, z: 0 });
  const view = new THREE.PerspectiveCamera();
  view.up.set(1, 0, 0);
  const pose = sampleStageCamera(reopened, camera.id, 0);
  poseStagePreviewCamera(view, pose, up, 16 / 9);
  const expected = new THREE.PerspectiveCamera();
  poseStagePreviewCamera(expected, pose, { x: 0, y: 1, z: 0 }, 16 / 9);
  assert.ok(
    [
      ...view.quaternion.toArray(),
      ...view.matrixWorld.elements,
      ...view.projectionMatrix.elements,
    ].every(Number.isFinite),
  );
  assert.ok(Math.abs(view.quaternion.length() - 1) < 1e-12);
  assert.ok(view.quaternion.angleTo(expected.quaternion) < 1e-7);
  assert.deepEqual(up, { x: 0, y: 0, z: 0 });
});

test("opposed ordinary up keys stay editable and render finitely through their zero midpoint", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.channels = {
    position: [],
    target: [],
    focalLength: [],
    up: [
      { id: "left", time: 0, value: { x: 0, y: 1, z: 0 } },
      { id: "right", time: 2, value: { x: 0, y: -1, z: 0 } },
    ],
  };
  const reopened = parseLocalStageValue(JSON.parse(JSON.stringify(stage)));
  assert.deepEqual(reopened.cameras[0]!.channels!.up, camera.channels.up);
  assert.deepEqual(sampleStageCameraUp(reopened, camera.id, 1), {
    x: 0,
    y: 0,
    z: 0,
  });
  const view = new THREE.PerspectiveCamera();
  for (const time of [2, 1, 0.999999, 1.000001, 0]) {
    poseStagePreviewCamera(
      view,
      sampleStageCamera(reopened, camera.id, time),
      sampleStageCameraUp(reopened, camera.id, time),
      1,
    );
    assert.ok(
      [
        ...view.up.toArray(),
        ...view.quaternion.toArray(),
        ...view.matrixWorld.elements,
      ].every(Number.isFinite),
      `time ${time}`,
    );
    assert.ok(Math.abs(view.quaternion.length() - 1) < 1e-12);
  }
});

test("huge finite ordinary up vectors retain the same orientation as their unit direction", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.channels = {
    position: [],
    target: [],
    focalLength: [],
    up: [
      { id: "huge", time: 0, value: { x: 1.7e308, y: 1.7e308, z: 1.7e308 } },
    ],
  };
  const reopened = parseLocalStageValue(JSON.parse(JSON.stringify(stage)));
  const pose = sampleStageCamera(reopened, camera.id, 0);
  const view = new THREE.PerspectiveCamera(),
    expected = new THREE.PerspectiveCamera();
  poseStagePreviewCamera(
    view,
    pose,
    sampleStageCameraUp(reopened, camera.id, 0),
    1,
  );
  poseStagePreviewCamera(expected, pose, { x: 1, y: 1, z: 1 }, 1);
  assert.ok(Math.abs(view.up.length() - 1) < 1e-12);
  assert.ok(Math.abs(view.quaternion.length() - 1) < 1e-12);
  assert.ok(view.quaternion.angleTo(expected.quaternion) < 1e-7);
});

test("ordinary huge opposed keys remain readable when interpolation overflows and still render finitely", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.channels = {
    position: [],
    target: [],
    focalLength: [],
    up: [
      { id: "left", time: 0, value: { x: 1e308, y: 1, z: 0 } },
      { id: "right", time: 2, value: { x: -1e308, y: 1, z: 0 } },
    ],
  };
  const reopened = parseLocalStageValue(JSON.parse(JSON.stringify(stage)));
  assert.deepEqual(reopened.cameras[0]!.channels!.up, camera.channels.up);
  const view = new THREE.PerspectiveCamera();
  for (const time of [0, 0.5, 1, 1.5, 2]) {
    poseStagePreviewCamera(
      view,
      sampleStageCamera(reopened, camera.id, time),
      sampleStageCameraUp(reopened, camera.id, time),
      1,
    );
    assert.ok(
      [
        ...view.up.toArray(),
        ...view.quaternion.toArray(),
        ...view.matrixWorld.elements,
      ].every(Number.isFinite),
      `time ${time}`,
    );
    assert.ok(Math.abs(view.quaternion.length() - 1) < 1e-12);
  }
});
