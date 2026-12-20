import test from "node:test";
import assert from "node:assert/strict";
import {
  STAGE_CAMERA_PRESETS,
  STAGE_CAMERA_PRESET_IDS,
  cameraPresetPose,
} from "../../../apps/web/src/features/media-tools/stageCameraPresets.ts";

const subject = {
  kind: "person",
  position: { x: 1, y: 0, z: 2 },
  rotation: { x: 0, y: 0, z: 0 },
};

test("every static camera preset has a pose in target heights", () => {
  assert.equal(STAGE_CAMERA_PRESET_IDS.length, 13);
  for (const preset of STAGE_CAMERA_PRESET_IDS) {
    const pose = cameraPresetPose(preset, subject, 1);
    assert.ok(pose.fov > 0 && pose.fov < 180, preset);
    assert.ok(Number.isFinite(pose.position.x), preset);
    assert.ok(Math.abs(pose.position.y - subject.position.y) < 5, preset);
  }
  assert.equal(STAGE_CAMERA_PRESETS.bird.position.y, 4);
  assert.deepEqual(STAGE_CAMERA_PRESETS.overShoulder.target, { x: 0, y: 0.32, z: 0 });
});

test("a preset offsets the camera and its target by the measured subject height", () => {
  const short = cameraPresetPose("frontMedium", subject, 1);
  const tall = cameraPresetPose("frontMedium", subject, 2);
  assert.deepEqual(short.position, { x: 1, y: 0.58, z: 5 });
  assert.deepEqual(short.target, { x: 1, y: 0.58, z: 2 });
  assert.equal(tall.position.z - subject.position.z, 2 * (short.position.z - subject.position.z));
  assert.equal(tall.position.y - subject.position.y, 2 * (short.position.y - subject.position.y));
  const tracked = cameraPresetPose("sideTrack", subject, 1);
  assert.deepEqual(tracked.position, { x: 4, y: 0.58, z: 2 });
  assert.deepEqual(tracked.target, { x: 1, y: 0.58, z: 2.35 });
});

test("a preset turns its offsets with the subject yaw", () => {
  const turned = cameraPresetPose(
    "frontMedium",
    { ...subject, rotation: { x: 0, y: Math.PI / 2, z: 0 } },
    1,
  );
  assert.ok(Math.abs(turned.position.x - 4) < 1e-12);
  assert.ok(Math.abs(turned.position.z - 2) < 1e-12);
  assert.ok(Math.abs(turned.target.z - 2) < 1e-12);
});

test("a preset falls back to a standing person when no height is measured", () => {
  assert.equal(cameraPresetPose("frontMedium", subject).position.z, 2 + 3 * 1.9);
  assert.equal(cameraPresetPose("frontMedium", { ...subject, kind: "box" }).position.z, 5);
  assert.equal(cameraPresetPose("frontMedium", subject, 0).position.z, 2 + 3 * 1.9);
});

test("the dutch preset banks fifteen degrees and the rest stay level", () => {
  assert.ok(Math.abs(cameraPresetPose("dutch", subject, 1).roll! - Math.PI / 12) < 1e-12);
  assert.equal(cameraPresetPose("frontMedium", subject, 1).roll, 0);
});
