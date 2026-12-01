import assert from "node:assert/strict";
import test from "node:test";
import { defaultMotionData, type MotionData } from "../src/canvas/motion/motionPresets.ts";
import { createEmptyMotionWebDoc } from "../src/canvas/motion/motionWebDoc.ts";
import type {
  MotionChatStreamEvent,
  streamMotionDirectorChat,
} from "../src/canvas/motion/motionGenerate.ts";
import type { LinkedMediaResult } from "../src/canvas/linkedResults.ts";
import {
  abortMotionRun,
  abortMotionRunsMissingNodes,
  abortMotionRunsNotInProject,
  attachMotionRun,
  cancelMotionExport,
  detachMotionRunIfIdle,
  discardMotionRunIfIdle,
  enqueueMotionAiTurn,
  getMotionRunSnapshot,
  motionRunKey,
  startMotionAiTurn,
  startMotionExport,
  stopMotionAiTurn,
  subscribeMotionRun,
  updateMotionRun,
  type MotionAiRunEnv,
  type MotionExportRunEnv,
  type QueuedMotionTurn,
} from "../src/canvas/motion/motionRunStore.ts";

type MotionChatStreamParams = Parameters<typeof streamMotionDirectorChat>[0];

interface DeferredStream {
  params: MotionChatStreamParams;
  signal?: AbortSignal;
  emit: (event: MotionChatStreamEvent) => void;
  resolve: () => void;
  reject: (err: unknown) => void;
}

function createControlledStreamFn() {
  const streams: DeferredStream[] = [];
  const fn = (
    params: MotionChatStreamParams,
    onEvent: (event: MotionChatStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> =>
    new Promise<void>((resolve, reject) => {
      const handleAbort = () => reject(new DOMException("Aborted", "AbortError"));
      if (signal?.aborted) {
        handleAbort();
        return;
      }
      signal?.addEventListener("abort", handleAbort, { once: true });
      streams.push({
        params,
        signal,
        emit: onEvent,
        resolve: () => {
          signal?.removeEventListener("abort", handleAbort);
          resolve();
        },
        reject: (err) => {
          signal?.removeEventListener("abort", handleAbort);
          reject(err);
        },
      });
    });
  return { fn, streams };
}

function makeTurn(id: string, prompt: string): QueuedMotionTurn {
  return {
    id,
    prompt,
    refs: [],
    styleKey: null,
    selectedIds: [],
    modelId: "test-model",
    thinking: "auto",
  };
}

function makeAiEnv(
  projectId: string,
  streamChatFn: ReturnType<typeof createControlledStreamFn>["fn"],
  persisted: MotionData[],
  persistResult: boolean | Error = true,
): MotionAiRunEnv {
  return {
    projectId,
    locale: "zh-CN",
    t: (key) => key,
    agentModels: [{ id: "test-model", modelId: "test-model" }],
    connectedInputs: [],
    connectedImages: [],
    connectedVideos: [],
    connectedAudios: [],
    stageScriptError: null,
    persistMotion: async (motion) => {
      if (persistResult instanceof Error) throw persistResult;
      persisted.push(motion);
      return persistResult;
    },
    streamChatFn,
  };
}

async function flushMicrotasks(): Promise<void> {
  for (let i = 0; i < 6; i++) {
    await new Promise<void>((resolve) => setTimeout(resolve, 0));
  }
}

test("3 Motion nodes stream AI concurrently, survive closing, stop independently, and auto-dequeue", async () => {
  const projectId = "proj-parallel-1";
  const keyA = motionRunKey(projectId, "node-a");
  const keyB = motionRunKey(projectId, "node-b");
  const keyC = motionRunKey(projectId, "node-c");

  const streamA = createControlledStreamFn();
  const streamB = createControlledStreamFn();
  const streamC = createControlledStreamFn();
  const persistedA: MotionData[] = [];
  const persistedB: MotionData[] = [];
  const persistedC: MotionData[] = [];

  attachMotionRun({ projectId, nodeId: "node-a", persistedMotion: defaultMotionData() });
  attachMotionRun({ projectId, nodeId: "node-b", persistedMotion: defaultMotionData() });
  attachMotionRun({ projectId, nodeId: "node-c", persistedMotion: defaultMotionData() });

  const envA = makeAiEnv(projectId, streamA.fn, persistedA);
  const envB = makeAiEnv(projectId, streamB.fn, persistedB);
  const envC = makeAiEnv(projectId, streamC.fn, persistedC);

  const runA = startMotionAiTurn(keyA, makeTurn("t-a1", "Build hero A"), envA);
  const runB = startMotionAiTurn(keyB, makeTurn("t-b1", "Build hero B"), envB);
  const runC = startMotionAiTurn(keyC, makeTurn("t-c1", "Build hero C"), envC);

  await flushMicrotasks();
  assert.equal(streamA.streams.length, 1);
  assert.equal(streamB.streams.length, 1);
  assert.equal(streamC.streams.length, 1);

  enqueueMotionAiTurn(keyA, makeTurn("t-a2", "Make title larger on A"));
  assert.equal(getMotionRunSnapshot(projectId, "node-a")?.queuedTurns.length, 1);

  detachMotionRunIfIdle(keyA);
  detachMotionRunIfIdle(keyB);
  detachMotionRunIfIdle(keyC);

  assert.equal(getMotionRunSnapshot(projectId, "node-a")?.generating, true);
  assert.equal(getMotionRunSnapshot(projectId, "node-b")?.generating, true);
  assert.equal(getMotionRunSnapshot(projectId, "node-c")?.generating, true);

  streamA.streams[0].emit({ type: "delta", text: "Designing A..." });
  streamB.streams[0].emit({ type: "delta", text: "Designing B..." });
  streamC.streams[0].emit({ type: "delta", text: "Designing C..." });
  streamC.streams[0].emit({
    type: "tool_start",
    id: "tool-c1",
    name: "replace_composition",
    arguments: { duration: 8 },
  });

  stopMotionAiTurn(keyB);
  await runB;
  await flushMicrotasks();

  assert.equal(getMotionRunSnapshot(projectId, "node-a")?.generating, true);
  assert.equal(getMotionRunSnapshot(projectId, "node-c")?.generating, true);
  assert.equal(streamB.streams[0].signal?.aborted, true);
  assert.equal(streamA.streams[0].signal?.aborted, false);
  assert.equal(streamC.streams[0].signal?.aborted, false);

  const reattachedC = attachMotionRun({
    projectId,
    nodeId: "node-c",
    persistedMotion: defaultMotionData(),
  });
  assert.equal(reattachedC.generating, true);
  assert.equal(reattachedC.chatMessages.at(-1)?.text, "Designing C...");
  assert.equal(reattachedC.chatMessages.at(-1)?.tools?.[0]?.name, "replace_composition");

  streamA.streams[0].emit({
    type: "web_update",
    duration: 9,
    web: {
      ...createEmptyMotionWebDoc(1920, 1080),
      html: '<div data-clip-id="a1" data-clip-name="Hero A">Hello A</div>',
    },
  });
  streamA.streams[0].emit({
    type: "done",
    webUpdated: true,
    modelId: "test-model",
    modelName: "test-model",
    toolCount: 1,
  });
  streamA.streams[0].resolve();
  await runA;
  await flushMicrotasks();

  assert.equal(persistedA.length, 1);
  assert.equal(persistedA[0].duration, 9);
  assert.match(persistedA[0].web?.html ?? "", /Hero A/);
  assert.equal(streamA.streams.length, 2);
  assert.equal(getMotionRunSnapshot(projectId, "node-a")?.generating, true);
  assert.equal(getMotionRunSnapshot(projectId, "node-a")?.queuedTurns.length, 0);

  streamA.streams[1].emit({ type: "delta", text: "Enlarged title A" });
  streamA.streams[1].emit({
    type: "done",
    webUpdated: false,
    modelId: "test-model",
    modelName: "test-model",
    toolCount: 0,
  });
  streamA.streams[1].resolve();

  streamC.streams[0].emit({
    type: "tool_end",
    id: "tool-c1",
    name: "replace_composition",
    status: "complete",
    summary: "Built C",
  });
  streamC.streams[0].emit({
    type: "done",
    webUpdated: false,
    modelId: "test-model",
    modelName: "test-model",
    toolCount: 1,
  });
  streamC.streams[0].resolve();
  await runC;
  await flushMicrotasks();

  assert.equal(persistedA.length, 2);
  assert.equal(persistedC.length, 1);
  abortMotionRun(projectId, "node-a");
  abortMotionRun(projectId, "node-b");
  abortMotionRun(projectId, "node-c");
});

test("parallel MP4 exports track independent progress and isolate cancellation", async () => {
  const projectId = "proj-parallel-export";
  const keyX = motionRunKey(projectId, "node-x");
  const keyY = motionRunKey(projectId, "node-y");

  attachMotionRun({ projectId, nodeId: "node-x", persistedMotion: defaultMotionData() });
  attachMotionRun({ projectId, nodeId: "node-y", persistedMotion: defaultMotionData() });

  const unsubX = subscribeMotionRun(keyX, () => {});
  const unsubY = subscribeMotionRun(keyY, () => {});

  const jobs: Array<{
    jobId: string;
    onProgress?: (f: number) => void;
    resolve: (v: { jobId: string }) => void;
    reject: (err: unknown) => void;
  }> = [];

  const publishedX: LinkedMediaResult[] = [];
  const publishedY: LinkedMediaResult[] = [];

  const makeExportEnv = (title: string, published: LinkedMediaResult[], jobId: string): MotionExportRunEnv => ({
    projectId,
    nodeTitle: title,
    t: (key) => key,
    persistMotion: async () => true,
    prepareRender: async () => async (result) => {
      published.push(result);
      return true;
    },
    runRenderJobFn: (_motion, opts) =>
      new Promise((resolve, reject) => {
        const onAbort = () => reject(new DOMException("Aborted", "AbortError"));
        opts?.signal?.addEventListener("abort", onAbort, { once: true });
        jobs.push({
          jobId,
          onProgress: opts?.onProgress,
          resolve: (val) => {
            opts?.signal?.removeEventListener("abort", onAbort);
            resolve(val);
          },
          reject: (err) => {
            opts?.signal?.removeEventListener("abort", onAbort);
            reject(err);
          },
        });
      }),
  });

  const expX = startMotionExport(keyX, "canvas", defaultMotionData(), makeExportEnv("X", publishedX, "job-x"));
  const expY = startMotionExport(keyY, "canvas", defaultMotionData(), makeExportEnv("Y", publishedY, "job-y"));
  await flushMicrotasks();

  assert.equal(jobs.length, 2);
  jobs[0].onProgress?.(0.35);
  jobs[1].onProgress?.(0.8);

  assert.equal(getMotionRunSnapshot(projectId, "node-x")?.renderProgress, 35);
  assert.equal(getMotionRunSnapshot(projectId, "node-y")?.renderProgress, 80);

  cancelMotionExport(keyX);
  await expX;
  assert.equal(getMotionRunSnapshot(projectId, "node-x")?.renderProgress, null);
  assert.equal(getMotionRunSnapshot(projectId, "node-y")?.renderProgress, 80);
  assert.equal(publishedX.length, 0);

  jobs[1].resolve({ jobId: "job-y" });
  await expY;
  assert.equal(publishedY.length, 1);
  assert.equal(publishedY[0].motionRenderJobId, "job-y");
  assert.equal(getMotionRunSnapshot(projectId, "node-y")?.status, "motion.editor.renderDone");

  unsubX();
  unsubY();
  abortMotionRun(projectId, "node-x");
  abortMotionRun(projectId, "node-y");
});

test("unpersisted background web_update is preserved on reopen and cleanup helpers abort removed nodes/projects", async () => {
  const projectId = "proj-cleanup";
  const keyKeep = motionRunKey(projectId, "node-keep");
  const keyDrop = motionRunKey(projectId, "node-drop");
  const keyFailSave = motionRunKey(projectId, "node-failsave");

  const streamKeep = createControlledStreamFn();
  const streamDrop = createControlledStreamFn();
  const streamFail = createControlledStreamFn();

  attachMotionRun({ projectId, nodeId: "node-keep", persistedMotion: defaultMotionData() });
  attachMotionRun({ projectId, nodeId: "node-drop", persistedMotion: defaultMotionData() });
  attachMotionRun({ projectId, nodeId: "node-failsave", persistedMotion: defaultMotionData() });

  const runKeep = startMotionAiTurn(keyKeep, makeTurn("k1", "Keep"), makeAiEnv(projectId, streamKeep.fn, []));
  const runDrop = startMotionAiTurn(keyDrop, makeTurn("d1", "Drop"), makeAiEnv(projectId, streamDrop.fn, []));
  const runFail = startMotionAiTurn(
    keyFailSave,
    makeTurn("f1", "FailSave"),
    makeAiEnv(projectId, streamFail.fn, [], new Error("disk full")),
  );
  await flushMicrotasks();

  streamFail.streams[0].emit({
    type: "web_update",
    duration: 11,
    web: {
      ...createEmptyMotionWebDoc(1920, 1080),
      html: '<div data-clip-id="f1">Unsaved Gem</div>',
    },
  });
  streamFail.streams[0].emit({
    type: "done",
    webUpdated: true,
    modelId: "test-model",
    modelName: "test-model",
    toolCount: 1,
  });
  streamFail.streams[0].resolve();
  await runFail;
  await flushMicrotasks();

  const reopenedFail = attachMotionRun({
    projectId,
    nodeId: "node-failsave",
    persistedMotion: defaultMotionData(),
  });
  assert.match(reopenedFail.draft.web?.html ?? "", /Unsaved Gem/);
  assert.equal(reopenedFail.actionError, "disk full");

  abortMotionRunsMissingNodes(projectId, new Set(["node-keep", "node-failsave"]));
  await runDrop;
  assert.equal(streamDrop.streams[0].signal?.aborted, true);
  assert.equal(streamKeep.streams[0].signal?.aborted, false);
  assert.equal(getMotionRunSnapshot(projectId, "node-drop"), null);
  assert.equal(getMotionRunSnapshot(projectId, "node-keep")?.generating, true);

  abortMotionRunsNotInProject("proj-other");
  await runKeep;
  assert.equal(streamKeep.streams[0].signal?.aborted, true);
  assert.equal(getMotionRunSnapshot(projectId, "node-keep"), null);
  assert.equal(getMotionRunSnapshot(projectId, "node-failsave"), null);
});

test("auto-dequeue never flickers generating=false or drops queued turn on boundary detach, and discard clears unpersisted draft", async () => {
  const projectId = "proj-edge-cases";
  const keyChain = motionRunKey(projectId, "node-chain");
  const keyErr = motionRunKey(projectId, "node-err");

  const streamChain = createControlledStreamFn();
  const streamErr = createControlledStreamFn();
  const persistedChain: MotionData[] = [];

  attachMotionRun({ projectId, nodeId: "node-chain", persistedMotion: defaultMotionData() });

  const observedGenerating: boolean[] = [];
  const unsub = subscribeMotionRun(keyChain, () => {
    const snap = getMotionRunSnapshot(projectId, "node-chain");
    observedGenerating.push(Boolean(snap?.generating));
    if (snap && snap.queuedTurns.length === 0) {
      detachMotionRunIfIdle(keyChain);
    }
  });

  const run1 = startMotionAiTurn(
    keyChain,
    makeTurn("c1", "Turn 1"),
    makeAiEnv(projectId, streamChain.fn, persistedChain),
  );
  await flushMicrotasks();
  enqueueMotionAiTurn(keyChain, makeTurn("c2", "Turn 2"));

  streamChain.streams[0].emit({ type: "delta", text: "Turn 1 ok" });
  streamChain.streams[0].emit({
    type: "done",
    webUpdated: false,
    modelId: "test-model",
    modelName: "test-model",
    toolCount: 0,
  });
  streamChain.streams[0].resolve();
  await run1;
  await flushMicrotasks();

  assert.equal(streamChain.streams.length, 2, "Queued turn 2 must NOT be dropped at handoff boundary");
  assert.equal(
    observedGenerating.every((g) => g === true),
    true,
    `Expected continuous generating=true during auto-dequeue, saw: ${JSON.stringify(observedGenerating)}`,
  );

  streamChain.streams[1].emit({ type: "delta", text: "Turn 2 ok" });
  streamChain.streams[1].emit({
    type: "done",
    webUpdated: false,
    modelId: "test-model",
    modelName: "test-model",
    toolCount: 0,
  });
  streamChain.streams[1].resolve();
  await flushMicrotasks();
  unsub();
  assert.equal(persistedChain.length, 2);
  assert.equal(getMotionRunSnapshot(projectId, "node-chain"), null);
  abortMotionRun(projectId, "node-chain");

  attachMotionRun({ projectId, nodeId: "node-err", persistedMotion: defaultMotionData() });
  let persistStarted = false;
  let persistFinished = false;
  const errEnv: MotionAiRunEnv = {
    ...makeAiEnv(projectId, streamErr.fn, []),
    persistMotion: async () => {
      persistStarted = true;
      await new Promise((r) => setTimeout(r, 15));
      persistFinished = true;
      return false;
    },
  };
  const runErr = startMotionAiTurn(keyErr, makeTurn("e1", "Boom"), errEnv);
  await flushMicrotasks();
  streamErr.streams[0].reject(new Error("upstream 503"));
  await runErr;
  assert.equal(persistStarted, true);
  assert.equal(persistFinished, true, "catch block must await persistMotion before finishing");

  const reopened = attachMotionRun({
    projectId,
    nodeId: "node-err",
    persistedMotion: defaultMotionData(),
  });
  assert.equal(reopened.actionError, "upstream 503");

  discardMotionRunIfIdle(keyErr);
  assert.equal(getMotionRunSnapshot(projectId, "node-err"), null);
  const fresh = attachMotionRun({
    projectId,
    nodeId: "node-err",
    persistedMotion: defaultMotionData(),
  });
  assert.equal(fresh.actionError, null);
  abortMotionRun(projectId, "node-err");
});

test("reattaching after idle detach notifies subscribers and accepts subsequent draft updates", () => {
  const projectId = "proj-strict-remount";
  const nodeId = "node-strict";
  const key = motionRunKey(projectId, nodeId);

  attachMotionRun({ projectId, nodeId, persistedMotion: defaultMotionData() });
  detachMotionRunIfIdle(key);
  assert.equal(getMotionRunSnapshot(projectId, nodeId), null);

  let notifications = 0;
  const unsub = subscribeMotionRun(key, () => {
    notifications += 1;
  });
  try {
    attachMotionRun({
      projectId,
      nodeId,
      persistedMotion: defaultMotionData(),
      notify: true,
    });
    assert.equal(notifications, 1);
    const updated = updateMotionRun(key, (prev) => ({
      ...prev,
      draft: { ...prev.draft, duration: 10 },
    }));
    assert.equal(updated?.draft.duration, 10);
    assert.equal(getMotionRunSnapshot(projectId, nodeId)?.draft.duration, 10);
    assert.equal(notifications, 2);
  } finally {
    unsub();
    abortMotionRun(projectId, nodeId);
  }
});
