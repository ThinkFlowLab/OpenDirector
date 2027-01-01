import assert from "node:assert/strict";
import test from "node:test";
import { audioPerformancePatch, copyGenerationSettings, isGenerationSettings } from "../../../apps/web/src/features/canvas/dataBoundary.ts";
import { rebaseCanvasDocument, resolveNodeConflicts } from "../../../apps/web/src/backend/canvasRebase.ts";
import { createDocument, createNode, DEFAULT_SETTINGS } from "../../../apps/web/src/features/providers/model.ts";
import { normalizeLockedAudio } from "../../../apps/web/src/backend/videoCapabilities.ts";
import { CreationProjection } from "../../../apps/web/src/backend/creationProjection.ts";
import { CreationClient } from "../../../apps/web/src/backend/creationClient.ts";
import type { CanvasItem, ProjectSnapshot, VideoGenerationSpec } from "../../../apps/web/src/contracts/generated.ts";

import { supportsAudioPerformance, type ModelConfig } from "../../../apps/web/src/backend/rules.ts";

test("only declared frozen dialogue endpoints can enable shot performance", () => {
  const service = { protocol: "vllm_omni", videoAdapter: "fasth3",
    inputRules: { videoCapabilities: { lockedAudio: true } } } as ModelConfig;
  assert.equal(supportsAudioPerformance(service), true);
  assert.equal(supportsAudioPerformance(undefined), false);
  assert.equal(supportsAudioPerformance({ ...service, videoAdapter: "standard" }), false);
  assert.equal(supportsAudioPerformance({ ...service, protocol: "openai" }), false);
  assert.equal(supportsAudioPerformance({ ...service, inputRules: { ...service.inputRules,
    videoCapabilities: { ...service.inputRules.videoCapabilities!, lockedAudio: false } } }), false);
});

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

test("enabling performance fixes reference/audio/output defaults and disabling clears only intent", () => {
  const settings = { ...DEFAULT_SETTINGS, videoMode: "first-last" as const, audioEnabled: false,
    videoAutoDuration: true, aspectRatio: "1:1", resolution: "720P", ...audioPerformancePatch(true) };
  assert.equal(settings.videoMode, "reference");
  assert.equal(settings.audioEnabled, true);
  assert.equal(settings.videoAutoDuration, false);
  assert.equal(settings.aspectRatio, "16:9");
  assert.equal(settings.resolution, "480P");
  assert.deepEqual(settings.audioPerformance, { sourceAssetId: null, dialogueAssetId: null,
    speaker: "", listeners: "", directions: "" });
  assert.deepEqual({ ...settings, ...audioPerformancePatch(false) }, { ...settings, audioPerformance: undefined });
});

test("adapter changes clear an ineligible hidden audio lock without mutating saved capabilities", () => {
  const original = { lockedAudio: true };
  for (const adapter of ["auto", "standard", "fasth3_dual"] as const) {
    const changed = normalizeLockedAudio(original, adapter, "vllm_omni");
    assert.equal(changed.lockedAudio, false);
    assert.equal(normalizeLockedAudio(changed, "fasth3", "vllm_omni").lockedAudio, false);
  }
  for (const adapter of ["h3", "fasth3", "minimax_h3"] as const) {
    assert.equal(normalizeLockedAudio(original, adapter, "vllm_omni").lockedAudio, true);
    assert.equal(normalizeLockedAudio(original, adapter, "openai").lockedAudio, false);
  }
  assert.equal(original.lockedAudio, true);
});

test("projection commands and cold reopen retain performance and later edits", async (t) => {
  const id = crypto.randomUUID();
  t.mock.method(CreationClient.prototype, "view", async () => ({ projectId: id, clientId: "fixture",
    viewport: { x: 0, y: 0, zoom: 1 }, selectedItemIds: [], activeEditorId: null,
    playheads: [], generationCounts: {} }));
  const snapshot: ProjectSnapshot = { format: "opendirector-project", formatVersion: 2,
    project: { id, name: "Performance reopen", revision: 1 }, generationSpecs: [], references: [],
    canvasItems: [], assets: [], editorDocuments: [], jobs: [], results: [], eventCursor: 1, undoClearedThrough: 0 };
  const client = new CreationClient(id);
  client.install(snapshot);
  const projection = new CreationProjection(client);
  try {
    const baseline = await projection.read(snapshot);
    projection.baseline = baseline;
    projection.basis = snapshot;
    const document = structuredClone(baseline);
    const node = createNode("video", { x: 0, y: 0 });
    node.data.settings = { ...DEFAULT_SETTINGS, mode: "video", ...audioPerformancePatch(true), audioPerformance: performance };
    document.nodes = [node];
    const prepared = await projection.prepare(document);
    const created = prepared.operations.find(op => op.type === "generationSpec.create");
    const shown = prepared.operations.find(op => op.type === "canvas.show");
    assert.ok(created?.type === "generationSpec.create" && shown?.type === "canvas.show");
    const spec = created.payload.spec as VideoGenerationSpec;
    assert.deepEqual(spec.parameters.audioPerformance, performance);
    const saved = JSON.parse(JSON.stringify({ ...snapshot,
      generationSpecs: [{ ...spec, revision: 1 }], canvasItems: [{ visible: true, locked: false, zIndex: 0, parentId: null, tags: [], editors: [], ...shown.payload.item, revision: 1 }] })) as ProjectSnapshot;
    const reopenedClient = new CreationClient(id);
    reopenedClient.install(saved);
    try {
      const reopenedProjection = new CreationProjection(reopenedClient);
      const reopened = await reopenedProjection.read(saved);
      reopenedProjection.baseline = reopened;
      reopenedProjection.basis = saved;
      assert.deepEqual(reopened.nodes[0]!.data.settings?.audioPerformance, performance);
      const edited = structuredClone(reopened);
      edited.nodes[0]!.data.settings!.audioPerformance = { ...performance, directions: "Surprised, then relieved" };
      const changes = await reopenedProjection.prepare(edited);
      const update = changes.operations.find(op => op.type === "generationSpec.update");
      assert.ok(update?.type === "generationSpec.update");
      assert.deepEqual((update.payload.spec as VideoGenerationSpec).parameters.audioPerformance,
        { ...performance, directions: "Surprised, then relieved" });
    } finally {
      reopenedClient.close();
    }
  } finally {
    client.close();
  }
});
