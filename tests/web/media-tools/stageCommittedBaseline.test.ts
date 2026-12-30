import assert from "node:assert/strict";
import test from "node:test";
import type { StageStillItem } from "../../../apps/web/src/features/providers/model.ts";
import { createStageCommittedBaseline } from "../../../apps/web/src/features/media-tools/stageHistory.ts";
import { createLocalStage } from "../../../apps/web/src/features/media-tools/stageDocument.ts";
test("the mount baseline and each acknowledgment retain their exact references", () => {
  const loaded = createLocalStage();
  const initial: StageStillItem[] = [{ id: "mount", capture: "original" }];
  const baseline = createStageCommittedBaseline(loaded, initial);
  assert.equal(baseline.stage, loaded);
  assert.equal(baseline.stills, initial);
  assert.equal(baseline.isDirty(loaded, initial), false);

  const saved = { ...loaded, duration: 12 };
  baseline.acknowledge(saved);
  assert.equal(baseline.stage, saved);
  assert.equal(baseline.stills, initial);
  assert.equal(baseline.isDirty(loaded, initial), true);

  const savedStills: StageStillItem[] = [];
  baseline.acknowledge(saved, savedStills);
  assert.equal(baseline.stage, saved);
  assert.equal(baseline.stills, savedStills);
  assert.equal(baseline.isDirty(saved, savedStills), false);
  saved.duration = 15;
  savedStills.push({ id: "later", capture: "later" });
  assert.equal(baseline.stage.duration, 15);
  assert.equal(baseline.stills.length, 1);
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
