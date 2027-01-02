import assert from "node:assert/strict";
import { test } from "node:test";
import { dialogueChoices } from "../../../apps/web/src/features/canvas/dialogueChoices.ts";

test("surprise highlights the reveal without changing the count or the speaker", () => {
  const line = "其中有六个模型，是我参与接进这个框架的。";
  const choices = dialogueChoices(line, "surprised");
  assert.equal(new Set(choices).size, 3);
  assert.ok(choices.includes("其中有六个模型，竟然是我参与接进这个框架的！"));
  assert.ok(choices.every(text => text.includes("六个模型") && text.includes("是我参与接进这个框架的")));
  assert.notDeepEqual(choices, dialogueChoices(line, "calm"));
});

test("single-line suggestions follow the dialogue language and retain questions", () => {
  const line = "Are you sure?";
  const options = dialogueChoices(line, "fearful");
  assert.equal(options.length, 3);
  assert.ok(options.every(text => text.endsWith(line)));
  assert.ok(dialogueChoices("真的是你吗？", "happy").every(text => text.endsWith("？")));
});

test("skip empty text, multi-speaker lines, cues, quotes and markup", () => {
  for (const text of [" ", "第一句。第二句。", "Yes. No.", "A\nB", "【低声】别动", "“你是谁？”", "<break/>Hello"]) {
    assert.deepEqual(dialogueChoices(text, "angry"), []);
  }
});
