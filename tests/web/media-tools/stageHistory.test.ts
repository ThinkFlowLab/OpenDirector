import assert from "node:assert/strict";
import test from "node:test";
import { createLocalStage } from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import { tNow } from "../../../apps/web/src/i18n/messages.ts";
import {
  commitStageHistory,
  createStageHistory,
  navigateStageHistory,
  type StageHistory,
} from "../../../apps/web/src/features/media-tools/stageHistory.ts";

const initial = createLocalStage();
const tinted = (index: number) => ({
  ...initial,
  background: `#${index.toString(16).padStart(2, "0").repeat(3)}`,
});

test("commitStageHistory keeps only the newest limit entries and the newest state", () => {
  const committed = [1, 2, 3, 4, 5].map(tinted);
  let history = createStageHistory(initial, 3);
  for (const value of committed) history = commitStageHistory(history, value);
  const retained = [initial, ...committed.slice(0, -1)].slice(-3);
  assert.equal(history.past.length, 3);
  assert.deepEqual(
    history.past.map((value) => value.background),
    retained.map((value) => value.background),
  );
  assert.equal(history.present.background, committed.at(-1)!.background);
  assert.equal(createStageHistory(initial).limit, 80);
  assert.equal(history.limit, 3);
});

test("navigateStageHistory bounds redo and returns the same history when undo has nothing older", () => {
  const [oldest, middle, current, redoable] = [1, 2, 3, 4].map(tinted);
  const history: StageHistory = {
    past: [oldest, middle],
    present: current,
    future: [redoable],
    limit: 2,
  };
  const redone = navigateStageHistory(history, "redo");
  assert.equal(redone.past.length, 2);
  assert.deepEqual(
    redone.past.map((value) => value.background),
    [middle.background, current.background],
  );
  assert.equal(redone.present.background, redoable.background);
  assert.deepEqual(redone.future, []);

  let exhausted = commitStageHistory(createStageHistory(initial, 2), tinted(1));
  exhausted = navigateStageHistory(exhausted, "undo");
  assert.equal(exhausted.past.length, 0);
  assert.equal(navigateStageHistory(exhausted, "undo"), exhausted);
});

test("createStageHistory rejects a non-positive or non-integer limit with the canvas history message", () => {
  for (const limit of [0, -3, 2.5])
    assert.throws(
      () => createStageHistory(initial, limit),
      new Error(tNow("errors.history.limit")),
    );
});
