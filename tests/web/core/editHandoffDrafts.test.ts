import assert from "node:assert/strict";
import test from "node:test";

class MemoryStorage {
  private records = new Map<string, string>();
  get length() { return this.records.size; }
  clear() { this.records.clear(); }
  getItem(key: string) { return this.records.get(key) ?? null; }
  key(index: number) { return [...this.records.keys()][index] ?? null; }
  removeItem(key: string) { this.records.delete(key); }
  setItem(key: string, value: string) { this.records.set(key, String(value)); }
}

const storage = new MemoryStorage();
Object.defineProperty(globalThis, "localStorage", { configurable: true, value: storage });
Object.defineProperty(globalThis, "sessionStorage", {
  configurable: true,
  value: new MemoryStorage(),
});
Object.defineProperty(globalThis, "window", {
  configurable: true,
  value: { addEventListener() {}, removeEventListener() {} },
});

const { clientPartitionId } = await import("../../../apps/web/src/backend/api.ts");
const {
  applyChatDraftBackup,
  chatDraftDirty,
  clearChatDraftBackup,
  flushChatDraft,
  primeChatDraft,
  readChatDraftBackup,
  rememberChat,
  writeChatDraftBackup,
} = await import("../../../apps/web/src/backend/chatDrafts.ts");
const {
  clearCanvasDraft,
  readCanvasDraft,
  writeCanvasDraft,
} = await import("../../../apps/web/src/backend/workspaceDrafts.ts");
const { installEditingState } = await import("../../../apps/web/src/backend/editSession.ts");
const { workspaceProjection } = await import("../../../apps/web/src/backend/workspace.ts");
const { setPendingRebase } = await import("../../../apps/web/src/features/canvas/workspace/canvasConflictStore.ts");
const { prepareWorkspaceHandoff } = await import("../../../apps/web/src/features/canvas/workspace/editHandoff.ts");

const conversation = (projectId: string, extra: Record<string, unknown> = {}) => ({
  conversationId: crypto.randomUUID(),
  draft: "saved server draft",
  draftContent: null,
  assets: [],
  thinking: "auto" as const,
  builtinModelThinking: {},
  modelSelections: {},
  runtime: "default" as const,
  runtimeModel: null,
  harnessModels: {},
  skills: [],
  messages: [],
  ...extra,
}) as any;

const document = (id: string, title = "Draft canvas") => ({
  id,
  title,
  nodes: [],
  edges: [],
  viewport: { x: 0, y: 0, zoom: 1 },
}) as any;

test("chat draft backups restore after a failed save and stay scoped to the browser partition", async () => {
  const projectId = crypto.randomUUID();
  const server = conversation(projectId);
  primeChatDraft(projectId, server);
  assert.equal(chatDraftDirty(projectId), false);
  const local = { ...server, draft: "unsaved second sentence" };
  rememberChat(projectId, local);
  assert.equal(chatDraftDirty(projectId), true);
  assert.equal(readChatDraftBackup(projectId, server.conversationId)?.draft, "unsaved second sentence");
  const backupKey = [...Array(storage.length).keys()]
    .map((index) => storage.key(index)!)
    .find((key) => key.includes(clientPartitionId) && key.includes(projectId) && key.includes(server.conversationId));
  assert.ok(backupKey);

  const original = globalThis.fetch;
  try {
    globalThis.fetch = (async () => Response.json(
      { detail: "conversation changed", code: "revision_conflict" }, { status: 409 },
    )) as typeof fetch;
    await assert.rejects(flushChatDraft(projectId), { code: "revision_conflict" });
    assert.equal(readChatDraftBackup(projectId, server.conversationId)?.draft, "unsaved second sentence");

    primeChatDraft(projectId, server);
    const restored = applyChatDraftBackup(projectId, server);
    assert.equal(restored.draft, "unsaved second sentence");

    globalThis.fetch = (async (url: string, options?: RequestInit) => {
      assert.ok(String(url).endsWith("/assistant/draft"));
      assert.equal(options?.method, "PUT");
      return Response.json({});
    }) as typeof fetch;
    rememberChat(projectId, restored);
    await flushChatDraft(projectId);
    assert.equal(readChatDraftBackup(projectId, server.conversationId), undefined);
    assert.equal(chatDraftDirty(projectId), false);

    writeChatDraftBackup(projectId, local);
    const stored = JSON.parse(storage.getItem(backupKey!)!);
    stored.clientId = "another-browser-partition";
    storage.setItem(backupKey!, JSON.stringify(stored));
    assert.equal(readChatDraftBackup(projectId, server.conversationId), undefined);
    clearChatDraftBackup(projectId, server.conversationId);
  } finally {
    globalThis.fetch = original;
  }
});

test("canvas draft backups survive reload and reject another browser partition", () => {
  const projectId = crypto.randomUUID();
  const saved = document(projectId, "Saved");
  assert.equal(readCanvasDraft(projectId), undefined);
  assert.equal(writeCanvasDraft(projectId, document(projectId, "Unsaved local edit")), true);
  assert.equal(readCanvasDraft(projectId)?.title, "Unsaved local edit");
  const key = [...Array(storage.length).keys()]
    .map((index) => storage.key(index)!)
    .find((candidate) => candidate.includes(projectId))!;
  assert.ok(key.includes(clientPartitionId));
  const stored = JSON.parse(storage.getItem(key)!);
  stored.clientId = "another-browser-partition";
  storage.setItem(key, JSON.stringify(stored));
  assert.equal(readCanvasDraft(projectId), undefined);
  assert.equal(writeCanvasDraft(projectId, saved), true);
  clearCanvasDraft(projectId);
  assert.equal(readCanvasDraft(projectId), undefined);
});

function runtimeFor(
  projectId: string,
  projectDocument: any,
  overrides: Record<string, unknown> = {},
) {
  return {
    ready: true,
    switching: false,
    projectRenaming: false,
    interacting: false,
    subjectLibraryBusy: false,
    historyReplaying: false,
    switchPending: { current: false },
    historyRef: { current: { present: projectDocument, transaction: null } },
    pointerGesture: { current: { active: false } },
    editorSaving: { current: false },
    importAbort: { current: null },
    saveQueue: { current: { busy: false, inFlight: false } },
    saveError: { current: "" },
    persist: async () => true,
    ...overrides,
  } as any;
}

test("handoff preparation rejects dragging and unresolved conflicts without saving", async () => {
  const projectId = crypto.randomUUID();
  const projectDocument = document(projectId);
  installEditingState(projectId, { mode: "edit" });
  let saves = 0;
  const busy = runtimeFor(projectId, projectDocument, {
    interacting: true,
    persist: async () => { saves += 1; return true; },
  });
  assert.deepEqual(await prepareWorkspaceHandoff(busy), { ok: false, reason: "busy" });
  setPendingRebase({
    projectId,
    rebased: { merged: projectDocument, remote: projectDocument, conflicts: [] } as any,
  });
  try {
    const conflict = runtimeFor(projectId, projectDocument, {
      persist: async () => { saves += 1; return true; },
    });
    assert.deepEqual(await prepareWorkspaceHandoff(conflict), { ok: false, reason: "conflict" });
  } finally {
    setPendingRebase(null);
  }
  assert.equal(saves, 0);
});

test("handoff preparation flushes dirty chat and canvas and keeps a local backup on save failure", async () => {
  const projectId = crypto.randomUUID();
  const saved = document(projectId, "Saved canvas");
  installEditingState(projectId, { mode: "edit" });
  const projection = workspaceProjection(projectId);
  projection.baseline = saved;
  projection.basis = {} as any;
  primeChatDraft(projectId, conversation(projectId));
  const chat = conversation(projectId);
  primeChatDraft(projectId, chat);
  rememberChat(projectId, { ...chat, draft: "typed before handoff" });

  const original = globalThis.fetch;
  let draftSaves = 0;
  try {
    globalThis.fetch = (async (url: string) => {
      assert.ok(String(url).endsWith("/assistant/draft"));
      draftSaves += 1;
      return Response.json({});
    }) as typeof fetch;
    let canvasSaves = 0;
    const edited = document(projectId, "Edited canvas");
    const clean = runtimeFor(projectId, edited, {
      persist: async (snapshot: any) => {
        canvasSaves += 1;
        projection.baseline = snapshot;
        return true;
      },
    });
    assert.deepEqual(await prepareWorkspaceHandoff(clean), { ok: true });
    assert.equal(draftSaves, 1);
    assert.equal(canvasSaves, 1);

    const failing = document(projectId, "Will fail");
    projection.baseline = saved;
    const noChatRuntime = runtimeFor(projectId, failing, {
      persist: async () => false,
      saveError: { current: "network failed" },
    });
    assert.deepEqual(await prepareWorkspaceHandoff(noChatRuntime), { ok: false, reason: "save_failed" });
    assert.equal(readCanvasDraft(projectId)?.title, "Will fail");
  } finally {
    globalThis.fetch = original;
  }
});
