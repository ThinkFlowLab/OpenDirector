import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "three";
import { buildStagePerson } from "../../../apps/web/src/features/media-tools/stagePerson.ts";

test("the detailed mannequin preserves saved ground placement and named animation bones", () => {
  const person = buildStagePerson("#d0d0d0");
  person.position.y = -0.045;
  const bounds = new THREE.Box3().setFromObject(person);
  assert.ok(Math.abs(bounds.min.y) < 0.000001, `saved soles must stay on the ground: ${bounds.min.y}`);
  for (const side of ["left", "right"]) {
    const hip = person.getObjectByName(`${side}Hip`);
    const knee = person.getObjectByName(`${side}Knee`);
    const shoulder = person.getObjectByName(`${side}Shoulder`);
    const elbow = person.getObjectByName(`${side}Elbow`);
    assert.ok(hip instanceof THREE.Bone && knee instanceof THREE.Bone);
    assert.ok(shoulder instanceof THREE.Bone && elbow instanceof THREE.Bone);
    assert.equal(knee.parent, hip);
    assert.equal(elbow.parent, shoulder);
  }
});

test("body tint and fixed joint accents remain distinguishable on viewport/export clones", () => {
  const original = buildStagePerson("#e04030");
  for (const person of [original, original.clone(true)]) {
    let body = 0, joints = 0;
    person.traverse((child) => {
      if (!(child instanceof THREE.Mesh)) return;
      assert.ok(child.material instanceof THREE.MeshStandardMaterial);
      if (child.userData.stageFixedColor) {
        joints++;
        assert.equal(child.material.color.getHexString(), "303631");
      } else {
        body++;
        assert.equal(child.material.color.getHexString(), "e04030");
      }
    });
    assert.ok(body > 0 && joints > 0);
  }
});

import { poseJoints } from "../../../apps/web/src/features/media-tools/stageThreeScene.ts";
import type { StageSampleObject } from "../../../apps/web/src/features/media-tools/stageDocument.ts";

test("the existing pose sampler animates the new limbs and restores saved foot placement", () => {
  const value: StageSampleObject = {
    id: "saved-person", name: "Saved person", kind: "person", color: "#d0d0d0",
    position: {x: 0, y: -0.045, z: 0}, rotation: {x: 0, y: 0, z: 0}, scale: {x: 1, y: 1, z: 1},
    visible: true, locked: false, opacity: 1, keyframes: [], motionClips: [], motionTime: 0,
  };
  const person = buildStagePerson(value.color);
  person.position.set(value.position.x, value.position.y, value.position.z);
  const elbow = person.getObjectByName("rightElbow")!;
  const hand = elbow.children.find((child) => child instanceof THREE.Mesh && child.position.y < -0.33)!;
  assert.ok(hand);
  const start = hand.getWorldPosition(new THREE.Vector3());
  poseJoints(person, {...value, motion: {preset: "wave", speed: 1, amount: 1}, motionTime: 0.3});
  assert.ok(hand.getWorldPosition(new THREE.Vector3()).distanceTo(start) > 0.1);
  poseJoints(person, value);
  const bounds = new THREE.Box3().setFromObject(person);
  assert.ok(Math.abs(bounds.min.y) < 0.000001, `sampling rest must not reset the hips below ground: ${bounds.min.y}`);
});
