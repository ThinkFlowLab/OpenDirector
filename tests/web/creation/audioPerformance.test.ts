import assert from "node:assert/strict";
import test from "node:test";
import { copyGenerationSettings, isGenerationSettings } from "../../../apps/web/src/features/canvas/dataBoundary.ts";
import { rebaseCanvasDocument, resolveNodeConflicts } from "../../../apps/web/src/backend/canvasRebase.ts";
import { createDocument, createNode, DEFAULT_SETTINGS } from "../../../apps/web/src/features/providers/model.ts";

const performance = { sourceAssetId: "video-a", dialogueAssetId: "audio-a", speaker: "Green shirt",
  listeners: "Others listen silently", directions: "Happy, then angry, then relieved" };

test("performance survives persisted settings without sharing mutable state", () => {
  const value = { ...DEFAULT_SETTINGS, model: "pika8-frozen-audio", audioPerformance: performance };
  assert.ok(isGenerationSettings(value));
  const copy = copyGenerationSettings(value);
  assert.notEqual(copy.audioPerformance, value.audioPerformance);
  copy.audioPerformance = { ...copy.audioPerformance!, directions: "Surprised" };
  assert.equal(value.audioPerformance.directions, performance.directions);
  assert.deepEqual(copyGenerationSettings(JSON.parse(JSON.stringify(value))), value);
  assert.equal(isGenerationSettings({ ...value, audioPerformance: { ...performance, speaker: 5 } }), false);
});

test("concurrent source and acting edits remain an atomic video reference choice", () => {
  const base = createDocument("Performance");
  const node = createNode("video", { x: 0, y: 0 });
  node.data.settings = { ...DEFAULT_SETTINGS, mode: "video", audioPerformance: performance, videoMode: "reference" };
  base.nodes = [node];
  const local = structuredClone(base), remote = structuredClone(base);
  local.nodes[0]!.data.settings!.audioPerformance = { ...performance, directions: "Angry" };
  remote.nodes[0]!.data.settings!.audioPerformance = { ...performance, dialogueAssetId: "audio-b" };
  const result = rebaseCanvasDocument(base, local, remote);
  assert.equal(result.conflicts.length, 1);
  for (const choice of ["keepMine", "takeTheirs"] as const) {
    const resolved = resolveNodeConflicts(result, { [node.id]: choice });
    assert.deepEqual(resolved.nodes[0]!.data.settings!.audioPerformance,
      (choice === "keepMine" ? local : remote).nodes[0]!.data.settings!.audioPerformance);
  }
});
