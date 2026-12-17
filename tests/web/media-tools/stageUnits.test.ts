import assert from "node:assert/strict";
import test from "node:test";
import { stageValueWithUnit } from "../../../apps/web/src/features/media-tools/stageUnits.ts";

test("a value with a unit stands a space before all but a degree sign", () => {
  assert.equal(stageValueWithUnit("-19.99", "m"), "-19.99 m");
  assert.equal(stageValueWithUnit("23.76", "mm"), "23.76 mm");
  assert.equal(stageValueWithUnit("6", "秒"), "6 秒");
  assert.equal(stageValueWithUnit("30", "FPS"), "30 FPS");
  // A degree sign is a part of the number it follows, as the stage already
  // writes it in the camera's field of view.
  assert.equal(stageValueWithUnit("45", "°"), "45°");
  assert.equal(stageValueWithUnit("-0.5", "°"), "-0.5°");
});

test("a value without a unit, or with an empty one, stays as it was", () => {
  assert.equal(stageValueWithUnit("1.2"), "1.2");
  assert.equal(stageValueWithUnit("1.2", undefined), "1.2");
  assert.equal(stageValueWithUnit("1.2", ""), "1.2");
  // The value is not parsed or rounded on the way through.
  assert.equal(stageValueWithUnit("007.00", "m"), "007.00 m");
});
