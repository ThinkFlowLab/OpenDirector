import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import type { ProjectSnapshot } from "../../../apps/web/src/contracts/generated.ts";
import { createDocument, createNode, type CanvasDocument } from "../../../apps/web/src/features/providers/model.ts";
import { SaveQueue } from "../../../apps/web/src/features/canvas/saveQueue.ts";
import {
  commitWorkspaceEditorData,
  installWorkspaceEditorReadback,
  type WorkspaceEditorCommitHost,
} from "../../../apps/web/src/features/canvas/workspace/editorTransaction.ts";

function gate<T = void>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function fixture() {
  const snapshot = JSON.parse(readFileSync(new URL("../../fixtures/creation-project.json", import.meta.url), "utf8")) as ProjectSnapshot;
  const current = createDocument("current");
  current.id = snapshot.project.id;
  const node = createNode("image", undefined, { title: "old", src: "old-source" });
  current.nodes = [node];
  const next: CanvasDocument = {
    ...current,
    title: "authoritative",
    nodes: [{ ...node, data: { ...node.data, title: "new", src: "new-source" } }],
    viewport: { x: 99, y: 99, zoom: 9 },
    settings: { ...current.settings, prompt: "server prompt" },
  };
  const calls: string[] = [];
  const installed: ProjectSnapshot[] = [];
  const published: CanvasDocument[] = [];
  const client = {
    id: current.id,
    snapshot,
    install(value: ProjectSnapshot) { calls.push("install"); installed.push(value); },
  };
  const projection = {
    baseline: current as CanvasDocument | null,
    basis: snapshot,
    async read(value: ProjectSnapshot) {
      calls.push("read");
      assert.equal(value, snapshot);
      return next;
    },
  };
  const session = {
    itemId: node.id,
    projection: { client },
    async apply(data: object) { calls.push("apply"); assert.equal(data, input); },
  };
  const input = { title: "changed" };
  let saving = false;
  const host: WorkspaceEditorCommitHost = {
    editorSession: { current: session },
    editorSaving: {
      get current() { return saving; },
      set current(value) { saving = value; calls.push(`saving:${value}`); },
    },
    backgroundMotionCommitRef: { current: false },
    motionWriteQueueRef: { current: Promise.resolve() },
    historyRef: { current: { present: current } },
    saveQueue: { current: { async wait() { calls.push("wait"); } } },
    editorOrigin: { current: null },
    invalidateScheduledAutosave() { calls.push("invalidate"); },
    async persist(document) { calls.push("persist"); assert.equal(document, host.historyRef.current.present); return true; },
    workspaceProjection(id) { calls.push("projection"); assert.equal(id, current.id); return projection; },
    publishPresent(document) {
      calls.push("publish");
      assert.equal(projection.baseline, document);
      assert.equal(projection.basis, snapshot);
      published.push(document);
    },
    notify(message) { calls.push(message); },
    t: (key) => typeof key === "string" ? key : key.key,
  };
  return { host, session, client, projection, snapshot, current, next, node, input, calls, installed, published };
}

const savedToast = "canvas.workspace.toast.editorSaved";

test("an editor commit owns the save barrier and publishes matching content before completion", async () => {
  const f = fixture();
  const result = commitWorkspaceEditorData(f.host, f.input);
  assert.deepEqual(f.calls, ["invalidate", "saving:true", "wait"], "coordination starts synchronously before the first await");
  assert.equal(await result, true);
  assert.deepEqual(f.calls, ["invalidate", "saving:true", "wait", "persist", "apply", "projection", "read", "publish", savedToast, "saving:false", "install"]);
  const merged = f.published[0];
  assert.equal(merged.nodes, f.next.nodes);
  assert.equal(merged.viewport, f.current.viewport);
  assert.equal(merged.settings, f.current.settings);
  assert.equal(f.host.historyRef.current.present, f.current, "publication does not pretend React has rendered yet");
  assert.equal(f.host.editorOrigin.current?.src, "new-source");
  assert.deepEqual(f.installed, [f.snapshot]);
});

for (const reason of ["missing-session", "busy", "wrong-project"] as const) {
  test(`${reason} rejects before invalidating or taking transaction ownership`, async () => {
    const f = fixture();
    if (reason === "missing-session") f.host.editorSession.current = null;
    if (reason === "busy") f.host.editorSaving.current = true;
    if (reason === "wrong-project") f.host.historyRef.current.present = { ...f.current, id: "other" };
    f.calls.length = 0;
    await assert.rejects(commitWorkspaceEditorData(f.host, f.input), new RegExp(reason === "wrong-project" ? "editNotCommitted" : "editorUnavailable"));
    assert.equal(f.calls.length, 0);
  });
}

test("a background motion wait captures the session only after the queued write settles", async () => {
  const f = fixture(), pending = gate();
  f.host.editorSaving.current = true;
  f.host.backgroundMotionCommitRef.current = true;
  f.host.motionWriteQueueRef.current = pending.promise;
  f.calls.length = 0;
  let applied = false;
  const replacement = { ...f.session, async apply() { applied = true; f.calls.push("replacement-apply"); } };
  const result = commitWorkspaceEditorData(f.host, f.input);
  assert.equal(f.calls.length, 0);
  f.host.editorSession.current = replacement;
  f.host.editorSaving.current = false;
  f.host.backgroundMotionCommitRef.current = false;
  pending.resolve();
  await result;
  assert.equal(applied, true);
  assert.ok(!f.calls.includes("apply"));
});

test("a rejected background queue does not prevent the next editor commit", async () => {
  const f = fixture();
  f.host.editorSaving.current = true;
  f.host.backgroundMotionCommitRef.current = true;
  f.host.motionWriteQueueRef.current = Promise.reject(new Error("previous motion failed"));
  const result = commitWorkspaceEditorData(f.host, f.input);
  f.host.editorSaving.current = false;
  f.host.backgroundMotionCommitRef.current = false;
  assert.equal(await result, true);
});

test("the save barrier persists the latest queued canvas and readback retains the latest view", async () => {
  const f = fixture(), pending = gate();
  f.host.saveQueue.current = { wait: () => pending.promise };
  const result = commitWorkspaceEditorData(f.host, f.input);
  const newer = { ...f.current, title: "queued edit", viewport: { x: 3, y: 4, zoom: 2 }, settings: { ...f.current.settings } };
  f.host.historyRef.current = { present: newer };
  pending.resolve();
  await result;
  assert.equal(f.published[0].viewport, newer.viewport);
  assert.equal(f.published[0].settings, newer.settings);
});

test("switching projects while waiting rejects and still releases the captured session", async () => {
  const f = fixture(), pending = gate();
  f.host.saveQueue.current = { wait: () => pending.promise };
  const result = commitWorkspaceEditorData(f.host, f.input);
  f.host.historyRef.current.present = { ...f.current, id: "other" };
  pending.resolve();
  await assert.rejects(result, /editNotCommitted/);
  assert.ok(!f.calls.includes("persist"));
  assert.deepEqual(f.calls.slice(-2), ["saving:false", "install"]);
});

for (const phase of ["persist", "apply", "read", "publish"] as const) {
  test(`${phase} failure preserves the original error scope and releases transaction ownership`, async () => {
    const f = fixture(), failure = new Error(`${phase} failed`);
    if (phase === "persist") f.host.persist = async () => false;
    if (phase === "apply") f.session.apply = async () => { throw failure; };
    if (phase === "read") f.projection.read = async () => { throw failure; };
    if (phase === "publish") f.host.publishPresent = () => { throw failure; };
    await assert.rejects(commitWorkspaceEditorData(f.host, f.input), (error) =>
      phase === "persist" ? (error as Error).message.endsWith("editorDraftSaveFailed") :
      phase === "read" ? (error as Error).message.endsWith("editorRefreshFailed") : error === failure);
    assert.equal(f.host.editorSaving.current, false);
    assert.deepEqual(f.calls.slice(-2), ["saving:false", "install"]);
    assert.ok(!f.calls.includes(savedToast));
    if (phase === "publish") {
      assert.notEqual(f.projection.baseline, f.current, "a publisher failure does not roll back the acknowledged baseline");
      assert.equal(f.projection.basis, f.snapshot);
      assert.equal(f.host.editorOrigin.current, null);
    }
  });
}

test("a project switch during apply skips installation but keeps the acknowledged success", async () => {
  const f = fixture();
  f.session.apply = async () => {
    f.host.historyRef.current.present = { ...f.current, id: "other" };
  };
  assert.equal(await commitWorkspaceEditorData(f.host, f.input), true);
  assert.deepEqual(f.published, []);
  assert.equal(f.projection.baseline, f.current);
  assert.equal(f.host.editorOrigin.current, null);
  assert.ok(f.calls.includes(savedToast));
});

test("a project switch during readback skips installation without replacing the selected session", async () => {
  const f = fixture(), pending = gate<CanvasDocument>();
  f.projection.read = () => pending.promise;
  const result = commitWorkspaceEditorData(f.host, f.input);
  await new Promise((resolve) => setImmediate(resolve));
  f.host.editorSession.current = null;
  f.host.historyRef.current.present = { ...f.current, id: "other" };
  pending.resolve(f.next);
  assert.equal(await result, true);
  assert.deepEqual(f.published, []);
  assert.deepEqual(f.installed, [f.snapshot]);
});

test("hidden editor items still refresh their result source", async () => {
  const f = fixture();
  f.next.hiddenNodes = f.next.nodes;
  f.next.nodes = [];
  await commitWorkspaceEditorData(f.host, f.input);
  assert.equal(f.host.editorOrigin.current?.nodeId, f.node.id);
  assert.equal(f.host.editorOrigin.current?.src, "new-source");
});

test("finally reads the captured session's current client and its current snapshot", async () => {
  const f = fixture(), later = { ...f.snapshot, eventCursor: f.snapshot.eventCursor + 1 };
  f.host.notify = () => {
    f.session.projection.client = { ...f.client, snapshot: later, install(snapshot) {
      assert.equal(f.host.editorSaving.current, false);
      assert.equal(snapshot, later);
      f.calls.push("current-client-install");
    } };
  };
  await commitWorkspaceEditorData(f.host, f.input);
  assert.equal(f.calls.at(-1), "current-client-install");
  assert.deepEqual(f.installed, []);
});

test("an already-due automatic callback is invalidated before the editor acknowledgment", async () => {
  const f = fixture();
  let epoch = 0, writes = 0;
  const dueEpoch = epoch;
  const due = () => {
    if (dueEpoch === epoch && !f.host.editorSaving.current) writes++;
  };
  const queue = new SaveQueue<CanvasDocument>(async () => true);
  f.host.saveQueue.current = queue;
  f.host.invalidateScheduledAutosave = () => { epoch++; };
  f.host.notify = () => { due(); };
  await commitWorkspaceEditorData(f.host, f.input);
  due();
  assert.equal(writes, 0);
});

test("readback installs content and view references in baseline, basis, publication order", () => {
  const f = fixture(), order: string[] = [];
  const projection = {
    get baseline() { return f.current; },
    set baseline(value: CanvasDocument | null) { assert.equal(value?.nodes, f.next.nodes); order.push("baseline"); },
    get basis() { return f.snapshot; },
    set basis(value) { assert.equal(value, f.snapshot); order.push("basis"); },
  };
  const merged = installWorkspaceEditorReadback(projection, f.next, f.current, () => {
    order.push("read-basis"); return f.snapshot;
  }, (value) => { order.push("publish"); assert.equal(value.viewport, f.current.viewport); });
  assert.deepEqual(order, ["baseline", "read-basis", "basis", "publish"]);
  assert.equal(merged.nodes, f.next.nodes);
  assert.equal(merged.settings, f.current.settings);
});

test("a live package-import basis is selected after baseline installation", () => {
  const f = fixture(), later = { ...f.snapshot, eventCursor: f.snapshot.eventCursor + 1 };
  let live = f.snapshot;
  const projection = {
    get baseline() { return f.current; },
    set baseline(_value: CanvasDocument | null) { live = later; },
    basis: f.snapshot,
  };
  installWorkspaceEditorReadback(projection, f.next, f.current, () => live, () => {});
  assert.equal(projection.basis, later);
});
