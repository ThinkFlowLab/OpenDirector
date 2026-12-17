import assert from "node:assert/strict";
import test from "node:test";
import type { StageStillItem } from "../../../apps/web/src/features/providers/model.ts";
import { createStageCommittedBaseline } from "../../../apps/web/src/features/media-tools/stageCommittedBaseline.ts";
import { createLocalStage } from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import { completeStageMovementDelivery } from "../../../apps/web/src/features/media-tools/stageMovementDelivery.ts";

test("the mount baseline and each acknowledgment retain their exact references", () => {
  const loaded = createLocalStage();
  const initial: StageStillItem[] = [{ id: "mount", capture: "original" }];
  const baseline = createStageCommittedBaseline(loaded, initial);
  assert.equal(baseline.stage, loaded);
  assert.equal(baseline.stills, initial);
  assert.equal(baseline.isDirty(loaded, initial), false);

  const saved = { ...loaded, duration: 12 };
  baseline.recordStage(saved);
  assert.equal(baseline.stage, saved);
  assert.equal(baseline.stills, initial);
  assert.equal(baseline.isDirty(loaded, initial), true);

  const savedStills: StageStillItem[] = [];
  baseline.recordStills(savedStills);
  assert.equal(baseline.stage, saved);
  assert.equal(baseline.stills, savedStills);
  assert.equal(baseline.isDirty(saved, savedStills), false);
  // The owner retains values selected by the caller, without freezing or cloning.
  saved.duration = 15;
  savedStills.push({ id: "later", capture: "later" });
  assert.equal(baseline.stage.duration, 15);
  assert.equal(baseline.stills.length, 1);
});

test("updating stills alone keeps the initial stage fallback", () => {
  const loaded = createLocalStage();
  const baseline = createStageCommittedBaseline(loaded, []);
  const stills: StageStillItem[] = [{ id: "capture", capture: "bytes" }];
  baseline.recordStills(stills);
  assert.equal(baseline.stage, loaded);
  assert.equal(baseline.stills, stills);
  assert.equal(baseline.isDirty({ ...loaded }, [...stills]), false);
});

test("drawer comparison uses count, capture and asset identity only", () => {
  const stage = createLocalStage();
  const asset = {
    schemaVersion: 1 as const,
    assetId: "asset-1",
    revision: 1,
    fingerprint: "fingerprint-1",
    kind: "image" as const,
  };
  const still: StageStillItem = { id: "capture", capture: "bytes", asset, src: "old" };
  const baseline = createStageCommittedBaseline(stage, [still]);
  const presentation: StageStillItem = {
    ...still,
    id: "different-drawer-id",
    src: "new-preview",
    asset: { ...asset, revision: 2, fingerprint: "different" },
  };
  assert.equal(baseline.isDirty({ ...stage }, [presentation]), false);
  assert.equal(baseline.isDirty(stage, []), true);
  assert.equal(baseline.isDirty(stage, [still, still]), true);
  assert.equal(baseline.isDirty(stage, [{ ...still, capture: "new-bytes" }]), true);
  assert.equal(baseline.isDirty(stage, [{ ...still, asset: undefined }]), true);
  assert.equal(baseline.isDirty(stage, [{ ...still, asset: { ...asset, assetId: "asset-2" } }]), true);
});

test("a drawer difference short-circuits the stage comparison", () => {
  const stage = createLocalStage();
  const baseline = createStageCommittedBaseline(stage, []);
  const unreadable = new Proxy({ ...stage }, {
    get() { throw new Error("stage comparison was evaluated"); },
  });
  assert.equal(baseline.isDirty(unreadable, [{ id: "new" }]), true);
  assert.throws(() => baseline.isDirty(unreadable, []), /stage comparison was evaluated/);
});

test("a count difference short-circuits reading drawer items", () => {
  const baseline = createStageCommittedBaseline(createLocalStage(), []);
  const stills: StageStillItem[] = new Array(1);
  Object.defineProperty(stills, "0", {
    get() { throw new Error("drawer item was evaluated"); },
  });
  assert.equal(baseline.isDirty(baseline.stage, stills), true);
});

test("a conflicting movement receipt advances the baseline and retains the newer draft", () => {
  const loaded = createLocalStage();
  const baseline = createStageCommittedBaseline(loaded, []);
  const accepted = { ...loaded, duration: 12 };
  const localDraft = { ...accepted, background: "#123456" };
  const capturedStills: StageStillItem[] = [{ id: "request", capture: "request-bytes" }];
  const newerStills: StageStillItem[] = [{ id: "newer", capture: "newer-bytes" }];
  const conflict = new Error("retain local draft");
  assert.throws(() => completeStageMovementDelivery({
    stage: accepted,
    stills: capturedStills,
    checkDraft: () => {
      assert.equal(baseline.stage, accepted);
      assert.equal(baseline.stills, capturedStills);
      throw conflict;
    },
    history: () => { throw new Error("history must remain untouched"); },
    completion: { kind: "converted" },
  }, {
    recordCommitted: (stage, stills) => {
      baseline.recordStage(stage);
      baseline.recordStills(stills);
    },
    installHistory: () => { throw new Error("history must remain untouched"); },
    closeDraft: () => { throw new Error("draft must remain open"); },
    notify: () => { throw new Error("completion must remain unannounced"); },
  }), (reason) => reason === conflict);
  assert.equal(baseline.isDirty(localDraft, capturedStills), true);
  assert.equal(baseline.isDirty(accepted, newerStills), true);
  assert.equal(baseline.isDirty(accepted, capturedStills), false);
});
