import assert from "node:assert/strict";
import test from "node:test";
import { workspaceFolderControls } from "../../../apps/web/src/backend/folders.ts";

const base = {
  source: "user" as const,
  nextSource: "user" as const,
  current: "/shared",
  next: "/shared",
  custom: true,
  restartRequired: false,
  change: null,
};

test("desktop project override disables shared project folder controls and exposes storage locations", () => {
  const location = { ...base, projectsRoot: "/custom/projects", stateRoot: "/original/data" };
  const controls = workspaceFolderControls({ key: "OPENDIRECTOR_ROOT", location });
  assert.equal(controls.overridden, true);
  assert.equal(controls.canChoose, false);
  assert.equal(controls.canReset, false);
  assert.deepEqual(controls.overrideNote, { path: "/custom/projects", state: "/original/data" });
  const other = workspaceFolderControls({ key: "HF_HOME", location: base });
  assert.equal(other.overridden, false);
  assert.equal(other.canChoose, true);
  assert.equal(other.canReset, true);
  assert.equal(other.overrideNote, null);
});

test("shared project folder remains editable without a desktop override", () => {
  const root = workspaceFolderControls({ key: "OPENDIRECTOR_ROOT", location: base });
  assert.equal(root.overridden, false);
  assert.equal(root.canChoose, true);
  assert.equal(root.canReset, true);
  assert.equal(root.overrideNote, null);
  const models = workspaceFolderControls({ key: "HF_HOME", location: { ...base, custom: false } });
  assert.equal(models.overridden, false);
  assert.equal(models.canChoose, true);
  assert.equal(models.canReset, false);
  assert.equal(models.overrideNote, null);
});
