import assert from "node:assert/strict";
import test from "node:test";
import {
  modelEditError,
  patchModelEdit,
  type ModelEdit,
} from "../../../apps/web/src/features/providers/editorValidity.ts";

test("each editor can only clear its own model error", () => {
  let edits = new Map<string, ModelEdit>();
  const report = (patch: ModelEdit) => {
    edits = patchModelEdit(edits, "video", patch);
    return modelEditError(edits, ["video"]);
  };
  assert.equal(report({ weightError: "steps" }), "video · steps");
  assert.equal(report({ outputError: "" }), "video · steps");
  assert.equal(report({ outputError: "durations" }), "video · durations");
  assert.equal(report({ weightError: "" }), "video · durations");
  assert.equal(report({ outputError: "" }), "");
});

test("a hidden model keeps its own refusal without blocking a different selection", () => {
  const issue = { request: "draft", message: "invalid name", refused: true };
  let edits = patchModelEdit(new Map(), "one", { readIssue: issue, weightError: issue.message });
  edits = patchModelEdit(edits, "two", { outputError: "size" });
  assert.equal(modelEditError(edits, ["two", "one"]), "two · size");
  edits = patchModelEdit(edits, "two", { outputError: "" });
  assert.equal(modelEditError(edits, ["two"]), "");
  assert.equal(modelEditError(edits, ["one", "two"]), "one · invalid name");
  assert.deepEqual(edits.get("one")?.readIssue, issue);
});
