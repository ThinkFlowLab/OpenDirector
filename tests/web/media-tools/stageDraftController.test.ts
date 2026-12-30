import assert from "node:assert/strict";
import test from "node:test";
import {
  CreationEditSupersededError,
  CreationPriorOperationResolvedError,
} from "../../../apps/web/src/backend/creationClient.ts";
import type { CommandReceipt } from "../../../apps/web/src/contracts/generated.ts";
import { defaultTranslate } from "../../../apps/web/src/features/assistant/assistantTranslate.ts";
import type { StageStillItem } from "../../../apps/web/src/features/providers/model.ts";
import type { CameraMoveClip } from "../../../apps/web/src/features/media-tools/stageCameraMoves.ts";
import {
  createStageDraftController,
} from "../../../apps/web/src/features/media-tools/stageDraftController.ts";
import { createLocalStage, type LocalStageDocument, type StagePreviewSource } from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import { createStageHistory } from "../../../apps/web/src/features/media-tools/stageHistory.ts";

import { createMovementHistory } from "../../../apps/web/src/features/media-tools/stageMovementHistory.ts";
import { createStageDeliveryGuard } from "../../../apps/web/src/features/media-tools/stageErrorMessage.ts";
import { appendStoryboardBlock, prepareStoryboardEdit } from "../../../apps/web/src/features/media-tools/stageStoryboard.ts";

function fixture(initial = createStageHistory(createLocalStage())) {
  const initialStills: StageStillItem[] = [];
  const controller = createStageDraftController(initial, initialStills);
  let presentation = initial.present;
  const calls: string[] = [];
  const sources: StagePreviewSource[] = [];
  const movement = createMovementHistory(controller);
  const { deliver, retainDraft } = createStageDeliveryGuard(
    () => { calls.push("conflict"); }, () => new Error("retained draft"),
  );
  const effects: Parameters<typeof movement.accept>[1] = {
    durationChanged: () => { calls.push("duration"); },
    previewSourceChanged: source => { calls.push("source"); sources.push(source); },
    present: change => {
      calls.push(change.kind);
      presentation = change.present;
    },
    retainDraft,
    closeMovement: () => { calls.push("close"); },
    movementNotice: notice => { calls.push(notice); },
  };
  return { controller, movement, deliver, initial, initialStills, effects, calls, sources, presentation: () => presentation };
}

const changed = (stage: LocalStageDocument, background = "#123456"): LocalStageDocument => ({ ...stage, background });

function conversionFixture() {
  const before = createLocalStage();
  const camera = before.cameras[0];
  const clip: CameraMoveClip = {
    id: "recipe", name: "", presetId: "push-in", algorithmVersion: 1,
    start: 0, duration: 2, startingPose: camera.pose, parameters: { distance: 1 },
  };
  camera.moveClips = [clip];
  const f = fixture(createStageHistory(before));
  const acceptedBefore = f.controller.stage;
  const after: LocalStageDocument = {
    ...acceptedBefore,
    cameras: acceptedBefore.cameras.map(value => ({ ...value, moveClips: [] })),
  };
  return { ...f, before: acceptedBefore, after, clip, cameraId: camera.id };
}

function preview(f: ReturnType<typeof fixture>, value: LocalStageDocument) {
  f.controller.beginValueDrag(false);
  f.controller.previewValueEdit(() => value, false, false, f.effects);
  f.calls.length = 0;
}

test("numeric previews leave gesture history/future intact and commit one history step from the base", () => {
  const base = createStageHistory(createLocalStage());
  base.future = [changed(base.present, "#abcdef")];
  const f = fixture(base), first = changed(base.present), second = changed(base.present, "#654321");
  f.controller.beginValueDrag(false);
  f.controller.previewValueEdit(() => first, false, false, f.effects);
  f.controller.previewValueEdit(() => second, false, false, f.effects);
  assert.equal(f.controller.history, base);
  assert.equal(f.controller.history.future, base.future);
  assert.equal(f.controller.stage, second);
  assert.equal(f.presentation(), second);
  f.controller.commitValueEdit(value => value, false, f.effects);
  assert.equal(f.controller.gestureActive, false);
  assert.equal(f.controller.history.past.length, 1);
  assert.equal(f.controller.history.past[0], base.present);
  assert.equal(f.controller.history.present.background, second.background);
  assert.notEqual(f.controller.history.present, second, "the existing history parser retains its boundary");
});

test("cancel restores the exact gesture presentation while leaving committed history untouched", () => {
  const f = fixture();
  f.controller.beginValueDrag(false);
  f.controller.previewValueEdit(value => ({ ...value, duration: 4 }), false, false, f.effects);
  f.calls.length = 0;
  f.controller.cancelValueDrag(f.effects);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.stage, f.initial.present);
  assert.equal(f.presentation(), f.initial.present);
  assert.equal(f.controller.gestureActive, false);
  assert.deepEqual(f.calls, ["cancel"]);
});

test("a no-op gesture commit clears its base but preserves the history identity-return behavior", () => {
  const f = fixture(), preview = changed(f.initial.present);
  f.controller.beginValueDrag(false);
  f.controller.previewValueEdit(() => preview, false, false, f.effects);
  f.calls.length = 0;
  f.controller.commitValueEdit(() => f.initial.present, false, f.effects);
  assert.equal(f.controller.gestureActive, false);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.stage, preview, "identity no-op does not normalize the current draft");
  assert.deepEqual(f.calls, []);
});

test("captured conversion busy blocks ordinary edits and no-gesture preview, but not an existing gesture", () => {
  const f = fixture();
  const unexpected = () => { throw new Error("admission should skip operation"); };
  assert.equal(f.controller.edit(unexpected, true, f.effects), false);
  f.controller.previewValueEdit(unexpected, false, true, f.effects);
  f.controller.commitValueEdit(unexpected, true, f.effects);
  assert.deepEqual(f.calls, []);
  f.controller.beginValueDrag(false);
  f.controller.previewValueEdit(value => changed(value), false, true, f.effects);
  assert.equal(f.controller.stage.background, "#123456");
  f.controller.commitValueEdit(value => value, true, f.effects);
  assert.equal(f.controller.history.past.length, 1);
});

test("an append blocks gesture start/preview without discarding an existing gesture", () => {
  const f = fixture();
  f.controller.beginValueDrag(true);
  assert.equal(f.controller.gestureActive, false);
  f.controller.beginValueDrag(false);
  f.controller.previewValueEdit(() => { throw new Error("blocked"); }, true, false, f.effects);
  assert.equal(f.controller.gestureActive, true);
  assert.equal(f.controller.stage, f.initial.present);
});

test("preview failures keep the gesture, commit failures clear it", () => {
  const f = fixture(), failure = new Error("operation failed");
  f.controller.beginValueDrag(false);
  assert.throws(() => f.controller.previewValueEdit(() => { throw failure; }, false, false, f.effects), error => error === failure);
  assert.equal(f.controller.gestureActive, true);
  assert.throws(() => f.controller.commitValueEdit(() => { throw failure; }, false, f.effects), error => error === failure);
  assert.equal(f.controller.gestureActive, false);
});

function fallbackFixture() {
  const stage = createLocalStage();
  stage.cameras.push({ ...stage.cameras[0], id: "second", name: "Second" });
  const f = fixture(createStageHistory(stage));
  const source: StagePreviewSource = { kind: "camera", cameraId: "second" };
  f.controller.choosePreviewSource(source, f.effects);
  f.calls.length = 0;
  const removed = { ...f.initial.present, duration: 5, cameras: f.initial.present.cameras.slice(0, 1) };
  return { ...f, source, removed };
}

test("duration and automatic preview fallback effects run before history publication, and undo restores the source", () => {
  const f = fallbackFixture();
  const effects = {
    ...f.effects,
    durationChanged: () => { assert.equal(f.controller.history, f.initial); f.calls.push("duration"); },
    previewSourceChanged: (source: StagePreviewSource) => { assert.equal(f.controller.history, f.initial); f.calls.push("source"); f.sources.push(source); },
  };
  f.controller.commit(f.removed, effects, { deleted: true });
  assert.deepEqual(f.calls, ["duration", "source", "install"]);
  assert.equal(f.controller.history.past.length, 1);
  f.controller.navigate("undo", f.effects, () => undefined);
  assert.equal(f.controller.previewSource, f.source);
});

test("only an explicit preview choice blocks restoration after undo", () => {
  for (const explicitChoice of [false, true]) {
    const f = fallbackFixture();
    f.controller.commit(f.removed, f.effects, { deleted: true });
    const fallback = f.controller.previewSource;
    if (explicitChoice) f.controller.choosePreviewSource(fallback, f.effects);
    f.controller.navigate("undo", f.effects, () => undefined);
    assert.equal(f.controller.previewSource, explicitChoice ? fallback : f.source);
  }
});

test("a late local draft is retained after the receipt baseline advances, and the delivery lock is immediate", async () => {
  const f = fixture(), basis = f.controller.stage, accepted = { ...basis, duration: 8 };
  const local = changed(basis), capturedStills: StageStillItem[] = [{ id: "request", capture: "bytes" }];
  preview(f, local);
  assert.throws(() => f.movement.accept({ kind: "saved", basis, stage: accepted, stills: capturedStills }, f.effects), /retained draft/);
  assert.equal(f.controller.committed.stage, accepted);
  assert.equal(f.controller.committed.stills, capturedStills);
  assert.equal(f.controller.committed.isDirty(local, capturedStills), true);
  assert.equal(f.controller.committed.isDirty(accepted, [{id: "later", capture: "new"}]), true);
  assert.equal(f.controller.committed.isDirty(accepted, capturedStills), false);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.stage, local);
  assert.deepEqual(f.calls, ["conflict"]);
  await assert.rejects(f.deliver(() => { throw new Error("must not run"); }), /retained draft/);
});

test("an invalid received stage cannot close the movement editor or replace history", () => {
  const f = fixture();
  const basis = f.controller.stage;
  const stage = { ...basis, duration: -1 };
  assert.throws(() => f.movement.accept({ kind: "saved", stage, basis, stills: [] }, f.effects));
  assert.equal(f.controller.committed.stage, stage);
  assert.equal(f.controller.history, f.initial);
  assert.deepEqual(f.calls, []);
});

test("saved movement completion still closes, selects and notifies after a history no-op", () => {
  const f = fixture();
  f.movement.accept({ kind: "saved", basis: f.controller.stage, stage: f.controller.stage, stills: f.initialStills, afterClose: () => { f.calls.push("select"); } }, f.effects);
  assert.equal(f.controller.history, f.initial);
  assert.deepEqual(f.calls, ["close", "select", "saved"]);
});

test("reviewed history uses the receipt's exact before reference", () => {
  const f = fixture();
  const before = { ...f.controller.stage, duration: 9 }, after = { ...before, duration: 10 };
  f.movement.accept({ kind: "reviewed", basis: f.controller.stage, applied: { before, stage: after }, stills: [] }, f.effects);
  assert.equal(f.controller.history.past.at(-1), before);
  assert.equal(f.controller.stage.duration, 10);
});

function convert(f: ReturnType<typeof conversionFixture>, id = "conversion", before = f.before, stage = f.after) {
  f.movement.accept({
    kind: "converted", applied: { before, stage, commandId: id }, stills: [],
    basis: before, cameraId: f.cameraId, clip: f.clip,
  }, f.effects);
}

function navigate(
  f: ReturnType<typeof fixture>,
  direction: "undo" | "redo",
  apply: Parameters<typeof f.movement.replay>[1],
) {
  return f.controller.navigate(direction, f.effects, step => f.movement.replay(step, apply, [], f.effects.retainDraft));
}

test("a conflicting conversion keeps the command available for replay after reconciliation", async () => {
  const f = conversionFixture();
  const controller = createStageDraftController({ ...f.initial, future: [f.after] }, []);
  const movement = createMovementHistory(controller);
  controller.beginValueDrag(false);
  controller.previewValueEdit(() => changed(f.before), false, false, f.effects);
  assert.throws(() => convert({ ...f, controller, movement }), /retained draft/);
  controller.cancelValueDrag(f.effects);
  await navigate({ ...f, controller, movement }, "redo", async request => {
    assert.equal(request.history?.commandId, "conversion");
    return { before: f.before, stage: f.after };
  });
  assert.equal(controller.stage, f.after);
});

test("conversion undo and redo replay the captured command without closing or notifying", async () => {
  const f = conversionFixture();
  convert(f);
  assert.deepEqual(f.calls.slice(-2), ["close", "converted"]);
  for (const direction of ["undo", "redo"] as const) {
    const target = direction === "undo" ? f.before : f.after;
    f.calls.length = 0;
    await navigate(f, direction, async request => {
      assert.deepEqual(request.history, { direction, commandId: "conversion" });
      assert.equal(request.clip, f.clip);
      assert.equal(request.cameraId, f.cameraId);
      return { before: request.stage, stage: target };
    });
    assert.equal(f.controller.stage, target);
    assert.deepEqual(f.calls, ["install"]);
  }
});

test("only the newest twenty conversions replay and an evicted one falls back to local undo", async () => {
  const f = conversionFixture();
  for (let index = 1; index <= 21; index++) {
    const before = f.controller.stage;
    convert(f, "conversion-" + index, before, changed(before, "#" + index.toString(16).padStart(2, "0").repeat(3)));
  }
  for (let index = 21; index >= 1; index--) {
    const pending = navigate(f, "undo", async request => {
      assert.equal(request.history?.commandId, "conversion-" + index);
      return { before: request.stage, stage: f.controller.history.past.at(-1)! };
    });
    assert.equal(!!pending, index > 1);
    await pending;
  }
  assert.equal(f.controller.stage.background, f.before.background);
});

for (const mismatch of ["preview", "history-identity", "receipt-before", "receipt-after"] as const) {
  test("a delayed conversion undo retains the draft on " + mismatch, async () => {
    const f = conversionFixture();
    convert(f);
    const before = mismatch === "receipt-before" ? changed(f.after) : f.after;
    const stage = mismatch === "receipt-after" ? changed(f.before) : f.before;
    const pending = navigate(f, "undo", async () => ({ before, stage }));
    if (mismatch === "preview") preview(f, changed(f.after));
    if (mismatch === "history-identity") {
      f.controller.commit(changed(f.after), f.effects);
      f.controller.navigate("undo", f.effects, () => undefined);
    }
    const local = f.controller.stage, history = f.controller.history;
    f.calls.length = 0;
    await assert.rejects(pending!, /retained draft/);
    assert.equal(f.controller.committed.stage, stage);
    assert.equal(f.controller.stage, local);
    assert.equal(f.controller.history, history);
    assert.deepEqual(f.calls, ["conflict"]);
  });
}

const receipt: CommandReceipt = { commandId: "prior", projectId: "project", inputFingerprint: "fingerprint", status: "applied", changed: [], jobIds: [], issues: [], eventCursor: 1 };
for (const error of [new CreationEditSupersededError(), new CreationPriorOperationResolvedError(receipt)]) {
  test(`${error.name} preserves the original rejection and blocks later writes`, async () => {
    const f = fixture();
    let reject!: (reason: unknown) => void;
    const pending = new Promise<void>((_resolve, fail) => { reject = fail; });
    const result = f.deliver(() => pending);
    reject(error);
    await assert.rejects(result, reason => reason === error);
    assert.equal(f.calls.at(-1), "conflict");
    await assert.rejects(f.deliver(() => 1), /retained draft/);
  });
}

test("an ordinary delivery error does not lock later operations", async () => {
  const f = fixture(), failure = new Error("network");
  await assert.rejects(f.deliver(() => { throw failure; }), error => error === failure);
  assert.equal(await f.deliver(() => 7), 7);
  assert.deepEqual(f.calls, []);
});

test("append merges the current draft first and advances the committed baseline independently", () => {
  const f = fixture(), local = changed(f.controller.stage), block = { id: "block", cameraId: "camera-1", start: 0, duration: 2 };
  preview(f, local);
  appendStoryboardBlock(f.controller, block, defaultTranslate, { ...f.effects, present: change => {
    assert.equal(f.controller.committed.stage.shots.length, 0, "baseline follows draft installation");
    f.effects.present(change);
  } });
  assert.equal(f.controller.stage.background, local.background);
  assert.equal(f.controller.committed.stage.background, f.initial.present.background);
  assert.deepEqual(f.controller.stage.shots, [block]);
  assert.deepEqual(f.controller.committed.stage.shots, [block]);
  assert.equal(f.controller.committed.stills, f.initialStills);
});

test("append still advances its independent baseline when draft history installation is an identity no-op", () => {
  const before = createLocalStage(), block = { id: "block", cameraId: "camera-1", start: 0, duration: 2 };
  const f = fixture(createStageHistory({ ...before, shots: [block] }));
  f.controller.committed.acknowledge(before);
  preview(f, before);
  appendStoryboardBlock(f.controller, block, defaultTranslate, f.effects);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.stage, before);
  assert.deepEqual(f.controller.committed.stage.shots, [block]);
  assert.deepEqual(f.calls, []);
});

test("Storyboard preparation keeps exact snapshots and distinguishes rendered dirty from timeline differences", () => {
  const f = fixture(), local = changed(f.controller.stage);
  preview(f, local);
  const resize = prepareStoryboardEdit(f.controller, { type: "resize", blockId: "block", duration: 2 }, true);
  assert.equal(resize.submitted, undefined, "unrelated dirty content is not sent for a timing-only edit");
  assert.equal(prepareStoryboardEdit(f.controller, { type: "delete", blockId: "block" }, true).submitted, local);
  preview(f, { ...local, duration: 8 });
  assert.equal(prepareStoryboardEdit(f.controller, { type: "resize", blockId: "block", duration: 2 }, false).submitted, f.controller.stage);
  assert.equal(prepareStoryboardEdit(f.controller, { type: "setDuration", duration: 4 }, false).submitted, undefined);
});

function storyboardFixture() {
  const block = { id: "block", cameraId: "camera-1", start: 0, duration: 2 };
  const stage = { ...createLocalStage(), shots: [block] };
  return { ...fixture(createStageHistory(stage)), block };
}

test("a Storyboard receipt preserves late unrelated edits and records only the captured stills when a draft was submitted", () => {
  const f = storyboardFixture(), operation = { type: "resize" as const, blockId: f.block.id, duration: 3 };
  const starting = { ...f.controller.stage, duration: 8 };
  preview(f, starting);
  const capture = prepareStoryboardEdit(f.controller, operation, true);
  const late = changed(starting), stills: StageStillItem[] = [{ id: "submitted", capture: "bytes" }];
  preview(f, late);
  const received = { shots: [{ ...f.block, duration: 3 }], activeCameraId: "camera-1", cameraSource: "camera" as const };
  assert.equal(capture.accept(received, stills, f.effects), true);
  assert.equal(f.controller.stage.background, late.background);
  assert.equal(f.controller.committed.stage.background, starting.background);
  assert.equal(f.controller.committed.stage.duration, 8);
  assert.equal(f.controller.committed.stills, stills);
  assert.equal(f.controller.stage.shots[0].duration, 3);
});

test("a mismatched late Storyboard retains its draft while the authoritative baseline advances without unrelated stills", () => {
  const f = storyboardFixture(), operation = { type: "resize" as const, blockId: f.block.id, duration: 3 };
  const capture = prepareStoryboardEdit(f.controller, operation, true);
  assert.equal(capture.submitted, undefined);
  const late = { ...f.controller.stage, shots: [{ ...f.block, duration: 4 }] };
  preview(f, late);
  const received = { shots: [{ ...f.block, duration: 3 }], activeCameraId: "camera-1", cameraSource: "camera" as const };
  assert.equal(capture.accept(received, [{ id: "unsubmitted" }], f.effects), false);
  assert.equal(f.controller.stage, late);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.committed.stage.shots[0].duration, 3);
  assert.equal(f.controller.committed.stills, f.initialStills);
});

test("a matching Storyboard branch remains matched when history installation is an identity no-op", () => {
  const f = storyboardFixture(), operation = { type: "resize" as const, blockId: f.block.id, duration: 2 };
  const capture = prepareStoryboardEdit(f.controller, operation, false);
  const received = { shots: f.initial.present.shots, activeCameraId: f.initial.present.activeCameraId, cameraSource: f.initial.present.cameraSource };
  assert.equal(capture.accept(received, [], f.effects), true);
  assert.equal(f.controller.history, f.initial);
  assert.deepEqual(f.calls, []);
});
