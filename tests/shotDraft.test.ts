import assert from "node:assert/strict";
import test from "node:test";
import { formatShotSeconds, removeShotDraftCut, shotDraftSegments, splitShotDraft, updateShotDraftSegment, validShotEdit } from "../src/canvas/shotDraft.ts";

const original = { startPts: 10, endPts: 40, description: "left", joinPrevious: true };

test("split missed boundaries without moving the original edges or its note", () => {
  const draft = splitShotDraft(splitShotDraft(original, 30), 20);
  assert.deepEqual(shotDraftSegments(draft), [
    { startPts: 10, endPts: 20, description: "left" },
    { startPts: 20, endPts: 30, description: "" },
    { startPts: 30, endPts: 40, description: "" },
  ]);
  for (const pts of [9, 10, 20, 40, 40.5, NaN]) assert.equal(splitShotDraft(draft, pts), draft);
  assert.equal(draft.joinPrevious, true);
  assert.ok(!("cuts" in original));
});

test("moving either side of a shared boundary updates both adjacent segments", () => {
  const split = splitShotDraft(original, 20);
  const right = updateShotDraftSegment(split, 1, { startPts: 24, endPts: 37, description: "right" });
  assert.equal(shotDraftSegments(right)[0].endPts, 24);
  const left = updateShotDraftSegment(right, 0, { startPts: 12, endPts: 26 });
  assert.deepEqual(shotDraftSegments(left), [
    { startPts: 12, endPts: 26, description: "left" },
    { startPts: 26, endPts: 37, description: "right" },
  ]);
  assert.deepEqual(removeShotDraftCut(left, 1), { ...original, startPts: 12, endPts: 37 });
  assert.equal(removeShotDraftCut(original, 0), original);
  assert.equal(updateShotDraftSegment(original, 0, { startPts: 10 }), original);
});

test("invalid draft ranges are visible to the form, while zero and the final tick are valid edges", () => {
  const split = splitShotDraft(original, 20);
  for (const startPts of [10, -1, 20.5, NaN, 40]) {
    assert.equal(validShotEdit(updateShotDraftSegment(split, 1, { startPts }), 40), false);
  }
  assert.ok(validShotEdit(updateShotDraftSegment(split, 0, { startPts: 0 }), 40));
  assert.equal(validShotEdit(original, 39), false);
  assert.equal(formatShotSeconds(17408, 1 / 12288), "1.417 s");
  assert.equal(formatShotSeconds(NaN, 1 / 12288), "—");
});

test("removing an invalid cut keeps the other segment and its note", () => {
  const split = splitShotDraft(splitShotDraft(original, 20), 30);
  const noted = updateShotDraftSegment(split, 2, { description: "keep me" });
  for (const startPts of [30, NaN]) {
    const invalid = updateShotDraftSegment(noted, 1, { startPts });
    assert.equal(validShotEdit(invalid, 40), false);
    const repaired = removeShotDraftCut(invalid, 1);
    assert.deepEqual(repaired.cuts, [{ startPts: 30, description: "keep me" }]);
    assert.ok(validShotEdit(repaired, 40));
  }
});
