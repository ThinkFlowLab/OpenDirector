import assert from "node:assert/strict";
import test from "node:test";
import {
  defaultStageObjectColor,
  stageObjectDefaults,
} from "../../../apps/web/src/features/media-tools/stageObjectDefaults.ts";
import { stageErrorMessage } from "../../../apps/web/src/features/media-tools/stageErrorMessage.ts";

test("new stage objects own independent transforms and animation collections", () => {
  const first = stageObjectDefaults(),
    second = stageObjectDefaults();
  first.rotation.x = 10;
  first.scale.y = 3;
  first.keyframes.length = 1;
  first.motionClips!.length = 1;
  assert.deepEqual(second, {
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
    visible: true,
    locked: false,
    opacity: 1,
    keyframes: [],
    motionClips: [],
  });
  assert.deepEqual(
    (["person", "gltf", "box", "sphere"] as const).map(defaultStageObjectColor),
    ["#d0d0d0", "#b8c5ff", "#c4c4c4", "#b8b8b8"],
  );
});

test("stage error presentation retains Error messages and each lazy fallback", () => {
  let evaluated = 0;
  const fallback = () => {
    evaluated++;
    return "specific fallback";
  };
  assert.equal(stageErrorMessage(new Error(""), fallback), "");
  assert.equal(
    stageErrorMessage(new Error("provider error"), fallback),
    "provider error",
  );
  assert.equal(evaluated, 0);
  assert.equal(stageErrorMessage(null, fallback), "specific fallback");
  assert.equal(evaluated, 1);
});
