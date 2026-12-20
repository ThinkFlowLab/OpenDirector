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
  type StageDraftMovementEffects,
  type StageDraftPresentation,
} from "../../../apps/web/src/features/media-tools/stageDraftController.ts";
import { createLocalStage, type LocalStageDocument, type StagePreviewSource } from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import { commitStageHistory, createStageHistory, type StageHistory } from "../../../apps/web/src/features/media-tools/stageHistory.ts";

function fixture(initial = createStageHistory(createLocalStage())) {
  const initialStills: StageStillItem[] = [];
  const controller = createStageDraftController(initial, initialStills);
  let presentation = initial;
  const changes: StageDraftPresentation[] = [];
  const calls: string[] = [];
  const sources: StagePreviewSource[] = [];
  const effects: StageDraftMovementEffects = {
    durationChanged: () => { calls.push("duration"); },
    previewSourceChanged: source => { calls.push("source"); sources.push(source); },
    present: change => {
      calls.push(change.kind);
      changes.push(change);
      presentation = change.kind === "preview"
        ? { ...presentation, present: change.present, future: [] }
        : change.history;
    },
    conflict: () => { calls.push("conflict"); },
    conflictError: () => new Error("retained draft"),
    closeMovement: () => { calls.push("close"); },
    movementNotice: notice => { calls.push(notice); },
  };
  return { controller, initial, initialStills, effects, calls, changes, sources, presentation: () => presentation };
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
  const after = {
    ...acceptedBefore,
    cameras: acceptedBefore.cameras.map(value => ({ ...value, moveClips: [] })),
  };
  return { ...f, before: acceptedBefore, after, clip, cameraId: camera.id };
}

test("render acknowledgments retain exact draft/source references without advancing history", () => {
  const f = fixture(), raw = changed(f.initial.present), source: StagePreviewSource = { kind: "storyboard" };
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.committed.stage, f.initial.present);
  assert.equal(f.controller.committed.stills, f.initialStills);
  f.controller.renderStage(raw);
  f.controller.renderPreviewSource(source);
  assert.equal(f.controller.stage, raw);
  assert.equal(f.controller.previewSource, source);
  assert.equal(f.controller.history, f.initial);
  assert.deepEqual(f.calls, []);
});

test("an identical history returns before every effect and does not replace an outstanding preview", () => {
  const f = fixture(), preview = changed(f.initial.present);
  f.controller.renderStage(preview);
  f.controller.installHistory(f.initial, "delete", f.effects);
  assert.equal(f.controller.stage, preview);
  assert.deepEqual(f.calls, []);
});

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
  assert.equal(f.presentation().past, base.past);
  assert.deepEqual(f.presentation().future, []);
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
  assert.equal(f.presentation(), f.initial);
  assert.equal(f.controller.gestureActive, false);
  assert.deepEqual(f.calls, ["cancel"]);
});

test("equal cancellation clears the gesture before returning without replacing a raw equivalent draft", () => {
  const f = fixture(), equivalent = { ...f.initial.present };
  f.controller.beginValueDrag(false);
  f.controller.renderStage(equivalent);
  f.controller.cancelValueDrag(f.effects);
  assert.equal(f.controller.gestureActive, false);
  assert.equal(f.controller.stage, equivalent);
  assert.deepEqual(f.calls, []);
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
  f.controller.edit(unexpected, true, f.effects);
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

test("preview failures keep the gesture, commit failures clear it, and cancellation propagates errors", () => {
  const f = fixture(), failure = new Error("operation failed");
  f.controller.beginValueDrag(false);
  assert.throws(() => f.controller.previewValueEdit(() => { throw failure; }, false, false, f.effects), error => error === failure);
  assert.equal(f.controller.gestureActive, true);
  assert.throws(() => f.controller.commitValueEdit(() => { throw failure; }, false, f.effects), error => error === failure);
  assert.equal(f.controller.gestureActive, false);
  f.controller.beginValueDrag(false);
  f.controller.renderStage(new Proxy({ ...f.initial.present }, { get() { throw failure; } }));
  assert.throws(() => f.controller.cancelValueDrag(f.effects), error => error === failure);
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
  const next = commitStageHistory(f.initial, removed);
  return { ...f, source, next };
}

test("duration and automatic preview fallback effects run before history publication, and undo restores the source", () => {
  const f = fallbackFixture();
  const effects = {
    ...f.effects,
    durationChanged: () => { assert.equal(f.controller.history, f.initial); f.calls.push("duration"); },
    previewSourceChanged: (source: StagePreviewSource) => { assert.equal(f.controller.history, f.initial); f.calls.push("source"); f.sources.push(source); },
  };
  f.controller.installHistory(f.next, "delete", effects);
  assert.deepEqual(f.calls, ["duration", "source", "install"]);
  assert.equal(f.controller.history, f.next);
  const plan = f.controller.planNavigation("undo");
  f.controller.installHistory(plan.next, "undo", f.effects);
  assert.equal(f.controller.previewSource, f.source);
});

test("a render acknowledgment is not an explicit preview choice, while choosing the fallback blocks restoration", () => {
  for (const explicitChoice of [false, true]) {
    const f = fallbackFixture();
    f.controller.installHistory(f.next, "delete", f.effects);
    const fallback = f.controller.previewSource;
    if (explicitChoice) f.controller.choosePreviewSource(fallback, f.effects);
    else f.controller.renderPreviewSource(fallback);
    f.controller.installHistory(f.controller.planNavigation("undo").next, "undo", f.effects);
    assert.equal(f.controller.previewSource, explicitChoice ? fallback : f.source);
  }
});

test("preview restoration requires the same fallback identity, not just an equal source value", () => {
  const f = fallbackFixture();
  f.controller.installHistory(f.next, "delete", f.effects);
  const equivalent = { ...f.controller.previewSource };
  f.controller.renderPreviewSource(equivalent);
  f.controller.installHistory(f.controller.planNavigation("undo").next, "undo", f.effects);
  assert.equal(f.controller.previewSource, equivalent);
});

test("a late local draft is retained after the receipt baseline advances, and the delivery lock is immediate", async () => {
  const f = fixture(), basis = f.controller.stage, accepted = { ...basis, duration: 8 };
  const local = changed(basis), capturedStills: StageStillItem[] = [{ id: "request", capture: "bytes" }];
  f.controller.renderStage(local);
  assert.throws(() => f.controller.acceptMovement({ kind: "saved", basis, stage: accepted, stills: capturedStills }, f.effects), /retained draft/);
  assert.equal(f.controller.committed.stage, accepted);
  assert.equal(f.controller.committed.stills, capturedStills);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.stage, local);
  assert.deepEqual(f.calls, ["conflict"]);
  await assert.rejects(f.controller.observeMovementDelivery(() => { throw new Error("must not run"); }, f.effects), /retained draft/);
});

test("saved movement completion still closes, selects and notifies after a history no-op", () => {
  const f = fixture();
  f.controller.acceptMovement({ kind: "saved", stage: f.controller.stage, stills: f.initialStills, afterClose: () => { f.calls.push("select"); } }, f.effects);
  assert.equal(f.controller.history, f.initial);
  assert.deepEqual(f.calls, ["close", "select", "saved"]);
});

test("unguarded persistence remains unguarded and reviewed history uses the receipt's exact before reference", () => {
  const f = fixture(), accepted = { ...f.initial.present, duration: 8 };
  f.controller.renderStage(changed(f.initial.present));
  f.controller.acceptMovement({ kind: "saved", stage: accepted, stills: [] }, f.effects);
  assert.equal(f.controller.stage.duration, 8);
  assert.equal(f.controller.stage.background, f.initial.present.background);
  const before = { ...f.controller.stage, duration: 9 }, after = { ...before, duration: 10 };
  f.controller.acceptMovement({ kind: "reviewed", basis: f.controller.stage, applied: { before, stage: after }, stills: [] }, f.effects);
  assert.equal(f.controller.history.past.at(-1), before);
  assert.equal(f.controller.stage.duration, 10);
});

test("conversion records its exact ledger entry before a conflicting guard runs", () => {
  const f = conversionFixture();
  const initial: StageHistory = { ...f.initial, future: [f.after] };
  const controller = createStageDraftController(initial, []);
  controller.renderStage(changed(f.before));
  const effects = { ...f.effects, conflict: () => {
    const plan = controller.planNavigation("redo");
    assert.equal(plan.conversion?.before, f.before);
    assert.equal(plan.conversion?.after, f.after);
    assert.equal(plan.conversion?.clip, f.clip);
    f.calls.push("conflict");
  } };
  assert.throws(() => controller.acceptMovement({ kind: "converted", applied: { before: f.before, stage: f.after, commandId: "conversion" }, stills: [], basis: f.before, cameraId: f.cameraId, clip: f.clip }, effects), /retained draft/);
  assert.equal(controller.committed.stage, f.after);
  assert.equal(controller.history, initial);
});

test("conversion undo and redo use their captured history boundary without closing or notifying", () => {
  const f = conversionFixture();
  f.controller.acceptMovement({ kind: "converted", applied: { before: f.before, stage: f.after, commandId: "conversion" }, stills: [], basis: f.before, cameraId: f.cameraId, clip: f.clip }, f.effects);
  const undo = f.controller.planNavigation("undo");
  assert.equal(undo.conversion?.commandId, "conversion");
  assert.equal(undo.conversion?.clip, f.clip);
  f.calls.length = 0;
  f.controller.acceptMovement({ kind: "navigation", plan: undo, applied: { before: f.after, stage: f.before }, stills: [] }, f.effects);
  assert.equal(f.controller.stage, f.before);
  assert.deepEqual(f.calls, ["install"]);
  const redo = f.controller.planNavigation("redo");
  assert.equal(redo.conversion, undo.conversion);
  f.controller.acceptMovement({ kind: "navigation", plan: redo, applied: { before: f.before, stage: f.after }, stills: [] }, f.effects);
  assert.equal(f.controller.stage, f.after);
});

test("only the newest twenty conversion entries convert navigation and an evicted one degrades to local undo", () => {
  const f = conversionFixture();
  const stages = [f.before];
  for (let index = 1; index <= 21; index++)
    stages.push({ ...stages.at(-1)!, background: `#${index.toString(16).padStart(2, "0").repeat(3)}` });
  for (let index = 1; index <= 21; index++)
    f.controller.acceptMovement({
      kind: "converted",
      applied: { before: stages[index - 1]!, stage: stages[index]!, commandId: `conversion-${index}` },
      stills: [],
      basis: stages[index - 1]!,
      cameraId: f.cameraId,
      clip: f.clip,
    }, f.effects);
  assert.equal(f.controller.planNavigation("undo").conversion?.commandId, "conversion-21");
  for (let index = 21; index > 1; index--) {
    const plan = f.controller.planNavigation("undo");
    assert.equal(plan.conversion?.commandId, `conversion-${index}`);
    f.controller.installHistory(plan.next, "undo", f.effects);
  }
  const evicted = f.controller.planNavigation("undo");
  assert.equal(evicted.conversion, undefined);
  assert.doesNotThrow(() => f.controller.installHistory(evicted.next, "undo", f.effects));
  assert.equal(f.controller.stage.background, f.before.background);
});

for (const mismatch of ["preview", "history-identity", "receipt-before", "receipt-after"] as const) {
  test(`a delayed navigation rejects ${mismatch} after recording the historical receipt baseline`, () => {
    const f = conversionFixture();
    f.controller.acceptMovement({ kind: "converted", applied: { before: f.before, stage: f.after, commandId: "conversion" }, stills: [], basis: f.before, cameraId: f.cameraId, clip: f.clip }, f.effects);
    const plan = f.controller.planNavigation("undo");
    if (mismatch === "preview") {
      f.controller.beginValueDrag(false);
      f.controller.previewValueEdit(value => changed(value), false, false, f.effects);
      assert.equal(f.controller.history, plan.basis);
    }
    if (mismatch === "history-identity") f.controller.installHistory({ ...f.controller.history }, undefined, f.effects);
    const before = mismatch === "receipt-before" ? changed(f.after) : f.after;
    const stage = mismatch === "receipt-after" ? changed(f.before) : f.before;
    const local = f.controller.stage, history = f.controller.history;
    f.calls.length = 0;
    assert.throws(() => f.controller.acceptMovement({ kind: "navigation", plan, applied: { before, stage }, stills: [] }, f.effects), /retained draft/);
    assert.equal(f.controller.committed.stage, stage);
    assert.equal(f.controller.stage, local);
    assert.equal(f.controller.history, history);
    assert.deepEqual(f.calls, ["conflict"]);
  });
}

const receipt: CommandReceipt = { commandId: "prior", projectId: "project", inputFingerprint: "fingerprint", status: "applied", changed: [], jobIds: [], issues: [], eventCursor: 1 };
for (const error of [new CreationEditSupersededError(), new CreationPriorOperationResolvedError(receipt)]) {
  test(`${error.name} preserves the original rejection and uses its initiating operation's conflict effects`, async () => {
    const f = fixture();
    let reject!: (reason: unknown) => void;
    const pending = new Promise<void>((_resolve, fail) => { reject = fail; });
    const result = f.controller.observeMovementDelivery(() => pending, f.effects);
    const laterEffects = { ...f.effects, conflict: () => { throw new Error("wrong operation effects"); } };
    f.controller.choosePreviewSource({ kind: "storyboard" }, laterEffects);
    reject(error);
    await assert.rejects(result, reason => reason === error);
    assert.equal(f.calls.at(-1), "conflict");
    await assert.rejects(f.controller.observeMovementDelivery(() => 1, f.effects), /retained draft/);
  });
}

test("an ordinary delivery error does not lock later operations", async () => {
  const f = fixture(), failure = new Error("network");
  await assert.rejects(f.controller.observeMovementDelivery(() => { throw failure; }, f.effects), error => error === failure);
  assert.equal(await f.controller.observeMovementDelivery(() => 7, f.effects), 7);
  assert.deepEqual(f.calls, []);
});

test("append merges the current draft first and advances the committed baseline independently", () => {
  const f = fixture(), local = changed(f.controller.stage), block = { id: "block", cameraId: "camera-1", start: 0, duration: 2 };
  f.controller.renderStage(local);
  f.controller.appendStoryboardBlock(block, defaultTranslate, { ...f.effects, present: change => {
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
  f.controller.committed.recordStage(before);
  f.controller.renderStage(before);
  f.controller.appendStoryboardBlock(block, defaultTranslate, f.effects);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.stage, before);
  assert.deepEqual(f.controller.committed.stage.shots, [block]);
  assert.deepEqual(f.calls, []);
});

test("Storyboard preparation keeps exact snapshots and distinguishes rendered dirty from timeline differences", () => {
  const f = fixture(), local = changed(f.controller.stage);
  f.controller.renderStage(local);
  const resize = f.controller.prepareStoryboardEdit({ type: "resize", blockId: "block", duration: 2 }, true);
  assert.equal(resize.saved, f.initial.present);
  assert.equal(resize.starting, local);
  assert.equal(resize.needsDraft, false, "unrelated dirty content is not sent for a timing-only edit");
  assert.equal(f.controller.prepareStoryboardEdit({ type: "delete", blockId: "block" }, true).needsDraft, true);
  f.controller.renderStage({ ...local, duration: 8 });
  assert.equal(f.controller.prepareStoryboardEdit({ type: "resize", blockId: "block", duration: 2 }, false).needsDraft, true);
  assert.equal(f.controller.prepareStoryboardEdit({ type: "setDuration", duration: 4 }, false).needsDraft, false);
});

function storyboardFixture() {
  const block = { id: "block", cameraId: "camera-1", start: 0, duration: 2 };
  const stage = { ...createLocalStage(), shots: [block] };
  return { ...fixture(createStageHistory(stage)), block };
}

test("a Storyboard receipt preserves late unrelated edits and records only the captured stills when a draft was submitted", () => {
  const f = storyboardFixture(), operation = { type: "resize" as const, blockId: f.block.id, duration: 3 };
  const starting = { ...f.controller.stage, duration: 8 };
  f.controller.renderStage(starting);
  const capture = f.controller.prepareStoryboardEdit(operation, true);
  const late = changed(starting), stills: StageStillItem[] = [{ id: "submitted", capture: "bytes" }];
  f.controller.renderStage(late);
  const received = { shots: [{ ...f.block, duration: 3 }], activeCameraId: "camera-1", cameraSource: "camera" as const };
  assert.equal(f.controller.acceptStoryboardEdit(capture, operation, starting.shots, received, stills, f.effects), true);
  assert.equal(f.controller.stage.background, late.background);
  assert.equal(f.controller.committed.stage.background, starting.background);
  assert.equal(f.controller.committed.stage.duration, 8);
  assert.equal(f.controller.committed.stills, stills);
  assert.equal(f.controller.stage.shots[0].duration, 3);
});

test("a mismatched late Storyboard retains its draft while the authoritative baseline advances without unrelated stills", () => {
  const f = storyboardFixture(), operation = { type: "resize" as const, blockId: f.block.id, duration: 3 };
  const capture = f.controller.prepareStoryboardEdit(operation, true);
  assert.equal(capture.needsDraft, false);
  const late = { ...f.controller.stage, shots: [{ ...f.block, duration: 4 }] };
  f.controller.renderStage(late);
  const received = { shots: [{ ...f.block, duration: 3 }], activeCameraId: "camera-1", cameraSource: "camera" as const };
  assert.equal(f.controller.acceptStoryboardEdit(capture, operation, f.initial.present.shots, received, [{ id: "unsubmitted" }], f.effects), false);
  assert.equal(f.controller.stage, late);
  assert.equal(f.controller.history, f.initial);
  assert.equal(f.controller.committed.stage.shots[0].duration, 3);
  assert.equal(f.controller.committed.stills, f.initialStills);
});

test("a matching Storyboard branch remains matched when history installation is an identity no-op", () => {
  const f = storyboardFixture(), operation = { type: "resize" as const, blockId: f.block.id, duration: 2 };
  const capture = f.controller.prepareStoryboardEdit(operation, false);
  const received = { shots: f.initial.present.shots, activeCameraId: f.initial.present.activeCameraId, cameraSource: f.initial.present.cameraSource };
  assert.equal(f.controller.acceptStoryboardEdit(capture, operation, f.initial.present.shots, received, [], f.effects), true);
  assert.equal(f.controller.history, f.initial);
  assert.deepEqual(f.calls, []);
});
