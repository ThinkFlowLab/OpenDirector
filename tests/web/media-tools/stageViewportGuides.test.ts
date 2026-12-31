import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "three";
import { createLocalStage } from "../../../apps/web/src/features/media-tools/stageConsoleDocument.ts";
import {
  type CameraHelperRuntime,
  syncStageCameraRigs,
  syncStageMotionGuides,
} from "../../../apps/web/src/features/media-tools/stageThreeScene.ts";

test("camera guides follow the sampled endpoints, reuse buffers and release removed rigs", () => {
  const scene = { cameraHelpers: new THREE.Group(), cameraRigs: new Map<string, CameraHelperRuntime>() };
  const pose = { position: { x: 0, y: 0, z: 8 }, target: { x: 0, y: 0, z: 0 }, fov: 90 };
  const end = { ...pose, position: { x: 8, y: 0, z: 8 }, target: { x: 8, y: 0, z: 0 } };
  const keyframes = [{ id: "a", time: 0, value: pose }, { id: "b", time: 2, value: end }];
  const rig = { id: "main", name: "Main", pose, keyframes, aspectRatio: "1:1" as const };
  const stage = { cameras: [rig], aspectRatio: "16:9" as const };
  syncStageCameraRigs(scene, stage, 0);
  const { root, camera, viewpoint } = scene.cameraRigs.get(rig.id)!;
  const geometry = camera.guide.geometry;
  const points = geometry.getAttribute("position");
  geometry.computeBoundingSphere();
  assert.equal(geometry.index?.count, 16);
  assert.ok(Math.abs(points.getX(1) - 0.7) < 1e-6);
  syncStageCameraRigs(scene, stage, 1);
  assert.equal(camera.guide.geometry.getAttribute("position"), points);
  assert.equal(points.getX(0), 4);
  assert.equal(camera.hitTarget.position.x, 4);
  assert.equal(viewpoint.hitTarget.position.x, 4);
  assert.equal(viewpoint.guide.geometry.getAttribute("position").getX(1), 4);
  assert.equal(camera.group.userData.cameraEndpoint.id, "main:camera");
  assert.equal(viewpoint.hitTarget.userData.cameraEndpoint.id, "main:viewpoint");
  assert.ok(new THREE.Box3().setFromObject(camera.guide).min.x > 3);
  assert.equal(scene.cameraHelpers.children.length, 1);
  let disposed = 0;
  geometry.addEventListener("dispose", () => disposed++);
  syncStageCameraRigs(scene, { ...stage, cameras: [] }, 1);
  assert.equal(disposed, 1);
  assert.equal(root.parent, null);
  assert.equal(scene.cameraRigs.size, 0);
});

test("motion guides follow position keys only and dispose their lines when hidden", () => {
  const scene = { helpers: new THREE.Group(), root: new THREE.Group() };
  const transform = (x: number) => ({
    position: { x, y: 1, z: 2 }, rotation: { x: 0, y: 0, z: 0 }, scale: { x: 1, y: 1, z: 1 },
  });
  const stage = createLocalStage();
  stage.objects = [{
    id: "box", kind: "box", name: "Box", color: "#ffffff", visible: true, locked: false, opacity: 1,
    ...transform(0), motionClips: [], keyframes: [
      { id: "start", time: 0, value: transform(0), keyedChannels: ["position"] },
      { id: "turn", time: stage.duration / 2, value: transform(99), keyedChannels: ["rotation"] },
      { id: "end", time: stage.duration, value: transform(8), keyedChannels: ["position"] },
    ],
  }];
  syncStageMotionGuides(scene, stage);
  const path = scene.helpers.children[0] as THREE.Line;
  const points = path.geometry.getAttribute("position");
  assert.equal(points.count, 41);
  assert.equal(points.getX(20), 4);
  assert.equal(points.getX(40), 8);
  let disposed = false;
  path.geometry.addEventListener("dispose", () => { disposed = true; });
  stage.objects[0]!.visible = false;
  syncStageMotionGuides(scene, stage);
  assert.equal(scene.helpers.children.length, 0);
  assert.ok(disposed);
});
