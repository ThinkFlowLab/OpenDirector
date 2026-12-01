import assert from "node:assert/strict";
import test from "node:test";
import {
  canvasReferenceFrameTime,
  canvasReferenceRole,
  keyframeFrame,
  pinnedFrameSeconds,
} from "../src/backend/rules.ts";
import { mapSettingsNodeReferences } from "../src/canvas/model.ts";
import { continuesOwnClip } from "../src/canvas/nodeActionWorkflow.ts";

const follow = (id: string) => ({ binding: "follow_current", role: "reference", source: { id } });

test("a pinned image becomes a keyframe at its time in milliseconds", () => {
  const settings = { videoMode: "reference" as const, pinnedFrames: [{ nodeId: "pose", seconds: 1.25 }] };
  assert.equal(canvasReferenceRole(settings, "image", follow("pose")), "keyframe");
  assert.equal(canvasReferenceFrameTime(settings, "image", follow("pose")), 1250);
  assert.equal(canvasReferenceRole(settings, "image", follow("costume")), "reference");
  assert.equal(canvasReferenceFrameTime(settings, "image", follow("costume")), undefined);
});

test("pins apply to images in reference mode only", () => {
  const pinnedFrames = [{ nodeId: "clip", seconds: 2 }];
  assert.equal(pinnedFrameSeconds({ videoMode: "reference", pinnedFrames }, "video", "clip"), undefined);
  for (const videoMode of ["first-last", "continuation", "control"] as const)
    assert.equal(pinnedFrameSeconds({ videoMode, pinnedFrames }, "image", "clip"), undefined);
  assert.equal(pinnedFrameSeconds({ pinnedFrames }, "image", "clip"), 2);
  assert.equal(canvasReferenceRole({ videoMode: "control", pinnedFrames }, "video", follow("clip")), "control");
});

test("a pinned asset version is not tied to a canvas node, so it keeps its stored role", () => {
  const settings = { videoMode: "reference" as const, pinnedFrames: [{ nodeId: "pose", seconds: 1 }] };
  const pinnedAsset = { binding: "pinned", role: "reference", source: { assetId: "pose" } };
  assert.equal(canvasReferenceFrameTime(settings, "image", pinnedAsset), undefined);
  assert.equal(canvasReferenceRole(settings, "image", pinnedAsset), "reference");
});

test("a keyframe on a pinned asset version keeps its role and time through a canvas save", () => {
  const stored = { binding: "pinned", role: "keyframe", frameTimeMs: 1250, source: { assetId: "pose" } };
  for (const settings of [{ videoMode: "reference" as const }, {}]) {
    assert.equal(canvasReferenceRole(settings, "image", stored), "keyframe");
    assert.equal(canvasReferenceFrameTime(settings, "image", stored), 1250);
  }
  for (const videoMode of ["first-last", "continuation", "control"] as const) {
    assert.equal(canvasReferenceRole({ videoMode }, "image", stored), "reference");
    assert.equal(canvasReferenceFrameTime({ videoMode }, "image", stored), undefined);
  }
});

test("times are compared as the output frames they land on", () => {
  assert.equal(keyframeFrame(1), 24);
  assert.equal(keyframeFrame(1.02), 24);
  assert.equal(keyframeFrame(1.05), 25);
  assert.equal(keyframeFrame(4.4583), Math.round((4458 * 24) / 1000));
});

test("a copied node keeps its keyframe times on the copied pictures", () => {
  const settings = {
    videoMode: "reference" as const,
    firstFrameNodeId: "first",
    pinnedFrames: [{ nodeId: "pose", seconds: 1.25 }, { nodeId: "left-behind", seconds: 3 }],
  };
  const copies: Record<string, string> = { first: "first-copy", pose: "pose-copy" };
  const mapped = mapSettingsNodeReferences(settings as never, (id) => copies[id]);
  assert.deepEqual(mapped.pinnedFrames, [{ nodeId: "pose-copy", seconds: 1.25 }]);
  assert.equal(mapped.firstFrameNodeId, "first-copy");
  assert.deepEqual(settings.pinnedFrames.map((frame) => frame.nodeId), ["pose", "left-behind"]);
  const same = { videoMode: "reference" as const, pinnedFrames: [{ nodeId: "pose", seconds: 1 }] };
  assert.equal(mapSettingsNodeReferences(same as never, (id) => id), same);
  const none = mapSettingsNodeReferences(same as never, () => undefined);
  assert.equal(none.pinnedFrames, undefined);
});

test("extend continues only a clip the same model configuration generated", () => {
  const jobs = [
    { id: "by-pika", inputSnapshot: { model: { modelConfigId: "pika" } } },
    { id: "by-other", inputSnapshot: { model: { modelConfigId: "other" } } },
  ];
  const clip = (source: string, jobId?: string, modelConfigId = "pika") =>
    ({ data: { generationProvenance: { source, jobId }, settings: { modelConfigId } } }) as never;
  assert.equal(continuesOwnClip(clip("generated", "by-pika"), jobs, "pika"), true);
  assert.equal(continuesOwnClip(clip("upload"), jobs, "pika"), false);
  assert.equal(continuesOwnClip(clip("edited", "by-pika"), jobs, "pika"), false);
  assert.equal(continuesOwnClip(clip("generated", "by-other"), jobs, "pika"), false);
  assert.equal(continuesOwnClip(clip("generated", "by-pika"), jobs, undefined), false);
  assert.equal(continuesOwnClip(clip("generated", "unknown-job"), jobs, "pika"), false);
  assert.equal(continuesOwnClip({ data: {} } as never, jobs, "pika"), false);
});

test("a node switched to another model after generating does not continue the old model's clip", () => {
  const jobs = [{ id: "by-pika", inputSnapshot: { model: { modelConfigId: "pika" } } }];
  const switched = {
    data: { generationProvenance: { source: "generated", jobId: "by-pika" }, settings: { modelConfigId: "native-h3" } },
  } as never;
  assert.equal(continuesOwnClip(switched, jobs, "native-h3"), false);
});
