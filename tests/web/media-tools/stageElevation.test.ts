import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "three";
import {
  formatStageElevation,
  layoutStageElevation,
  stageElevationHeight,
  stageElevationRingPath,
  stageElevationRingRadius,
  stageElevationScreenPoint,
  STAGE_ELEVATION_MIN,
  STAGE_ELEVATION_RING_DIAMETER,
} from "../../../apps/web/src/features/media-tools/stageElevation.ts";
import {
  groundObject,
  groundedPositionY,
} from "../../../apps/web/src/features/media-tools/stageGrounding.ts";

const label = { width: 40, height: 14 };
const viewport = { width: 800, height: 600 };

test("a subject shows its height only while it stands above the ground", () => {
  assert.equal(stageElevationHeight(1.31), 1.31);
  assert.equal(stageElevationHeight(STAGE_ELEVATION_MIN), STAGE_ELEVATION_MIN);
  // On the ground, the noise a grounding leaves, and below it: no readout.
  assert.equal(stageElevationHeight(0), null);
  assert.equal(stageElevationHeight(1e-12), null);
  assert.equal(stageElevationHeight(-0.5), null);
  assert.equal(stageElevationHeight(Number.NaN), null);
  assert.equal(stageElevationHeight(Number.POSITIVE_INFINITY), null);
  // The ground is the business plane, not wherever the mesh was drawn.
  assert.equal(stageElevationHeight(2.5, 1), 1.5);
  assert.equal(stageElevationHeight(1.5, 1), 0.5);
});

test("the readout agrees with drop-to-ground on what counts as lifted", () => {
  const object = new THREE.Group();
  const mesh = new THREE.Mesh(
    new THREE.BoxGeometry(1, 2, 1),
    new THREE.MeshBasicMaterial(),
  );
  // The model's origin sits 0.4 below its lowest point.
  mesh.position.y = 1.4;
  object.add(mesh);

  object.position.y = 1.31 - 0.4;
  const lifted = new THREE.Box3().setFromObject(object);
  assert.equal(stageElevationHeight(lifted.min.y), 1.31);

  // However the subject is turned or scaled, a grounded one reads nothing and
  // the one drop-to-ground leaves behind reads nothing either.
  object.rotation.z = 0.6;
  object.scale.set(1.5, 0.75, 2);
  object.updateMatrixWorld(true);
  const turned = new THREE.Box3().setFromObject(object);
  assert.notEqual(stageElevationHeight(turned.min.y), null);
  groundObject(object);
  const dropped = new THREE.Box3().setFromObject(object);
  assert.equal(stageElevationHeight(dropped.min.y), null);

  // The asset cards place a subject through this same function.
  object.position.y = groundedPositionY(object, 0);
  const placed = new THREE.Box3().setFromObject(object);
  assert.equal(stageElevationHeight(placed.min.y), null);
});

test("the value keeps two decimals like the position fields", () => {
  assert.equal(formatStageElevation(1.31), "1.31");
  assert.equal(formatStageElevation(1.3), "1.30");
  assert.equal(formatStageElevation(12), "12.00");
});

test("a long line frames its value in a gap at the middle", () => {
  const foot = { x: 100, y: 400 };
  const bottom = { x: 100, y: 100 };
  const layout = layoutStageElevation(foot, bottom, label, viewport);
  // 14 of value and 3 of air above and below it.
  assert.deepEqual(layout.segments, [
    [
      { x: 100, y: 400 },
      { x: 100, y: 260 },
    ],
    [
      { x: 100, y: 240 },
      { x: 100, y: 100 },
    ],
  ]);
  assert.deepEqual(layout.label, { x: 80, y: 243 });
});

test("the gap follows a slanted line", () => {
  // A view from the side puts the landing point beside, not under, the subject.
  const foot = { x: 0, y: 300 };
  const bottom = { x: 300, y: 0 };
  const { segments, label: value } = layoutStageElevation(
    foot,
    bottom,
    label,
    viewport,
  );
  const along = (from: typeof foot, to: typeof foot) =>
    Math.hypot(to.x - from.x, to.y - from.y);
  // The whole line is 300 * sqrt(2) long and the gap takes 20 of it.
  assert.ok(
    Math.abs(along(foot, segments[0][1]) - (150 * Math.SQRT2 - 10)) < 1e-9,
  );
  assert.ok(
    Math.abs(along(segments[1][0], bottom) - (150 * Math.SQRT2 - 10)) < 1e-9,
  );
  assert.ok(Math.abs(along(segments[0][1], segments[1][0]) - 20) < 1e-9);
  assert.ok(Math.abs(value.x + label.width / 2 - 150) < 1e-9);
  assert.ok(Math.abs(value.y + label.height / 2 - 150) < 1e-9);
});

test("a short line stands its value beside it", () => {
  // 30 pixels cannot hold 20 of value and still read as a line on both sides.
  const foot = { x: 200, y: 315 };
  const bottom = { x: 200, y: 285 };
  const layout = layoutStageElevation(foot, bottom, label, viewport);
  assert.deepEqual(layout.segments, [[foot, bottom]]);
  // Six pixels to the right of the line, centred on its middle.
  assert.deepEqual(layout.label, { x: 206, y: 293 });
});

test("a value with no room on the right stands on the left", () => {
  const foot = { x: 790, y: 315 };
  const bottom = { x: 790, y: 285 };
  const layout = layoutStageElevation(foot, bottom, label, viewport);
  assert.deepEqual(layout.label, { x: 790 - 6 - 40, y: 293 });
});

test("a value with no room on either side stays on the right", () => {
  const narrow = { width: 20, height: 600 };
  const foot = { x: 10, y: 315 };
  const bottom = { x: 10, y: 285 };
  const layout = layoutStageElevation(foot, bottom, label, narrow);
  assert.deepEqual(layout.label, { x: 16, y: 293 });
});

test("a long line whose value would cross an edge stands it beside instead", () => {
  const foot = { x: 10, y: 400 };
  const bottom = { x: 10, y: 100 };
  const { segments, label: value } = layoutStageElevation(
    foot,
    bottom,
    label,
    viewport,
  );
  assert.deepEqual(segments, [[foot, bottom]]);
  // The left half of a centred value would be off screen.
  assert.deepEqual(value, { x: 16, y: 243 });
});

test("a line of no length has no geometry that is not a number", () => {
  const point = { x: 50, y: 50 };
  const layout = layoutStageElevation(point, point, label, viewport);
  for (const [from, to] of layout.segments)
    for (const coordinate of [from.x, from.y, to.x, to.y])
      assert.ok(Number.isFinite(coordinate));
  assert.ok(Number.isFinite(layout.label.x));
  assert.ok(Number.isFinite(layout.label.y));
});

test("the ring keeps one screen diameter however far the camera stands", () => {
  const camera = new THREE.PerspectiveCamera(45, 800 / 600, 0.05, 1000);
  const viewportHeight = 600;
  for (const distance of [2, 9, 40]) {
    camera.position.set(0, distance * 0.35, distance);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    const depth = -new THREE.Vector3().applyMatrix4(camera.matrixWorldInverse)
      .z;
    const radius = stageElevationRingRadius(depth, camera.fov, viewportHeight);
    // The ring's east and west points lie across the view axis at one depth,
    // so perspective leaves their on-screen span exactly the diameter.
    const west = new THREE.Vector3(-radius, 0, 0).project(camera).x;
    const east = new THREE.Vector3(radius, 0, 0).project(camera).x;
    assert.ok(
      Math.abs((east - west) * 400 - STAGE_ELEVATION_RING_DIAMETER) < 1e-9,
      `${distance} m`,
    );
  }
  assert.equal(stageElevationRingRadius(0, 45, 600), 0);
  assert.equal(stageElevationRingRadius(-3, 45, 600), 0);
  assert.equal(stageElevationRingRadius(9, 45, 0), 0);
});

test("the ring is a closed circle on the ground plane", () => {
  const centre = new THREE.Vector3(3, 0, -2);
  const radius = 8;
  // Seen from straight above, the ground plane is the screen.
  const path = stageElevationRingPath(centre, radius, (point) => ({
    x: point.x,
    y: point.z,
  }));
  assert.ok(path.endsWith("Z"), path);
  // The circle lies on the ground at the centre's own height and starts on
  // its east side.
  assert.ok(
    path.startsWith(
      `M${(centre.x + radius).toFixed(1)} ${centre.z.toFixed(1)}L`,
    ),
    path,
  );
  const points = path
    .slice(1, -1)
    .split("L")
    .map((step) => {
      const [x, y] = step.split(" ").map(Number);
      assert.ok(Number.isFinite(x) && Number.isFinite(y), step);
      return { x, y };
    });
  // Forty points to a ring a few pixels wide leave no corner showing.
  assert.equal(points.length, 40);
  for (const { x, y } of points)
    // Each coordinate is kept to a tenth of a pixel.
    assert.ok(Math.abs(Math.hypot(x - centre.x, y - centre.z) - radius) < 0.08);
  assert.deepEqual(centre, new THREE.Vector3(3, 0, -2));
});

test("a ring the camera stands inside is not drawn", () => {
  let projected = 0;
  const path = stageElevationRingPath(new THREE.Vector3(), 1, () =>
    (projected += 17) === 17 ? { x: 0, y: 0 } : null,
  );
  assert.equal(path, "");
});

test("a point behind the camera has no place on screen", () => {
  const camera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000);
  camera.position.set(5, 3.5, 7);
  camera.lookAt(0, 1, 0);
  camera.updateMatrixWorld();
  const viewportWidth = 1600;
  const viewportHeight = 900;
  // Normalised device coordinates to viewport pixels, as the viewport does it.
  const toViewport = (ndc: { x: number; y: number }) => ({
    x: ((ndc.x + 1) / 2) * viewportWidth,
    y: ((1 - ndc.y) / 2) * viewportHeight,
  });
  const world = new THREE.Vector3(0, 0, 0);

  const ground = stageElevationScreenPoint(world, camera, toViewport);
  assert.ok(ground);
  const expected = world.clone().project(camera);
  assert.ok(Math.abs(ground.x - ((expected.x + 1) / 2) * viewportWidth) < 1e-9);
  assert.ok(
    Math.abs(ground.y - ((1 - expected.y) / 2) * viewportHeight) < 1e-9,
  );
  // Depth runs along the view axis, which meets (0, 1, 0), not the origin.
  assert.ok(Math.abs(ground.depth - 82.75 / Math.sqrt(80.25)) < 1e-9);
  // The world point stays a world point: the caller draws more from it.
  assert.deepEqual(world, new THREE.Vector3(0, 0, 0));

  // Behind the camera a projection does not leave the frame: a point on the
  // view axis lands in its very centre, mirrored, which is why the depth is
  // checked before any projection.
  const behind = camera.position
    .clone()
    .addScaledVector(camera.getWorldDirection(new THREE.Vector3()), -3);
  const mirrored = behind.clone().project(camera);
  assert.ok(Math.abs(mirrored.x) < 1e-9 && Math.abs(mirrored.y) < 1e-9);
  assert.equal(stageElevationScreenPoint(behind, camera, toViewport), null);
  assert.equal(
    stageElevationScreenPoint(camera.position.clone(), camera, toViewport),
    null,
  );
});

test("the projection follows a camera that moved since its last update", () => {
  const camera = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000);
  camera.position.set(5, 3.5, 7);
  camera.lookAt(0, 1, 0);
  camera.updateMatrixWorld();
  const toViewport = (ndc: { x: number; y: number }) => ndc;
  const world = new THREE.Vector3(0, 0, 0);
  const before = stageElevationScreenPoint(world, camera, toViewport);
  assert.ok(before);
  assert.ok(Math.abs(before.depth - 82.75 / Math.sqrt(80.25)) < 1e-9);

  // OrbitControls moves the camera between frames. lookAt refreshes the
  // camera's matrices before it turns the camera, so the inverse it leaves
  // behind still holds the direction the camera had before the turn.
  camera.position.set(-2, 3.5, 12);
  camera.lookAt(0, 1, 0);
  const stale = stageElevationScreenPoint(world, camera, toViewport);
  camera.updateMatrixWorld();
  const moved = stageElevationScreenPoint(world, camera, toViewport);
  assert.ok(stale && moved);
  assert.ok(Math.abs(moved.depth - 156.75 / Math.sqrt(154.25)) < 1e-9);
  assert.notEqual(stale.depth, moved.depth);
});
