import assert from "node:assert/strict";
import test from "node:test";
import { createLocalStage } from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import { createStageHistory } from "../../../apps/web/src/features/media-tools/stageHistory.ts";
import { completeStageMovementDelivery } from "../../../apps/web/src/features/media-tools/stageMovementDelivery.ts";
import type { StageStillItem } from "../../../apps/web/src/features/providers/model.ts";

function fixture() {
  const stage = createLocalStage();
  const stills: StageStillItem[] = [];
  const history = createStageHistory(stage);
  const calls: unknown[] = [];
  const effects = {
    recordCommitted: (savedStage: typeof stage, savedStills: StageStillItem[]) => {
      assert.equal(savedStage, stage);
      assert.equal(savedStills, stills);
      calls.push("baseline");
    },
    installHistory: (next: typeof history, direction?: "undo" | "redo") => {
      assert.equal(next, history);
      calls.push(["install", direction]);
    },
    closeDraft: () => { calls.push("close"); },
    notify: (notice: "saved" | "converted") => { calls.push(notice); },
  };
  return { stage, stills, history, calls, effects };
}

test("a receipt advances the exact baseline before a throwing draft guard", () => {
  const f = fixture(), conflict = new Error("retain draft");
  assert.throws(() => completeStageMovementDelivery({
    stage: f.stage,
    stills: f.stills,
    checkDraft: () => { f.calls.push("guard"); throw conflict; },
    history: () => { f.calls.push("history"); return f.history; },
    completion: { kind: "saved", afterClose: () => { f.calls.push("select"); } },
  }, f.effects), (error) => error === conflict);
  assert.deepEqual(f.calls, ["baseline", "guard"]);
});

for (const direction of ["undo", "redo"] as const) {
  test(`conversion ${direction} preserves direction without closing or notifying`, () => {
    const f = fixture();
    completeStageMovementDelivery({
      stage: f.stage,
      stills: f.stills,
      checkDraft: () => { f.calls.push("guard"); },
      history: () => { f.calls.push("history"); return f.history; },
      completion: { kind: "history", direction },
    }, f.effects);
    assert.deepEqual(f.calls, ["baseline", "guard", "history", ["install", direction]]);
  });
}

for (const kind of ["saved", "converted"] as const) {
  test(`${kind} installs history and closes the draft before its original notice`, () => {
    const f = fixture();
    completeStageMovementDelivery({
      stage: f.stage,
      stills: f.stills,
      history: () => { f.calls.push("history"); return f.history; },
      completion: { kind },
    }, f.effects);
    assert.deepEqual(f.calls, ["baseline", "history", ["install", undefined], "close", kind]);
  });
}

test("new-camera selection and preview run between closing and the saved notice", () => {
  const f = fixture();
  completeStageMovementDelivery({
    stage: f.stage,
    stills: f.stills,
    history: () => f.history,
    completion: { kind: "saved", afterClose: () => { f.calls.push("select", "preview"); } },
  }, f.effects);
  assert.deepEqual(f.calls, ["baseline", ["install", undefined], "close", "select", "preview", "saved"]);
});

test("a history failure preserves the baseline and leaves draft completion untouched", () => {
  const f = fixture(), failure = new Error("history failed");
  assert.throws(() => completeStageMovementDelivery({
    stage: f.stage,
    stills: f.stills,
    history: () => { throw failure; },
    completion: { kind: "converted" },
  }, f.effects), (error) => error === failure);
  assert.deepEqual(f.calls, ["baseline"]);
});
