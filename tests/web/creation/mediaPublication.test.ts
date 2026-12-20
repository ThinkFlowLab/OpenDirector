import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test, { type TestContext } from "node:test";
import {
  CreationClient,
  CreationCommandError,
  assetReference,
} from "../../../apps/web/src/backend/creationClient.ts";
import { CreationProjection } from "../../../apps/web/src/backend/creationProjection.ts";
import { prepareProjectEditorItem } from "../../../apps/web/src/features/assistant/assistantResultEditors.ts";
import { MediaPublication } from "../../../apps/web/src/backend/mediaPublication.ts";
import type {
  CommandReceipt,
  ProjectSnapshot,
} from "../../../apps/web/src/contracts/generated.ts";
import projectFixture from "../../fixtures/creation-project.json" with { type: "json" };

const output = [
  {
    kind: "image" as const,
    src: "data:image/png;base64,eA==",
    mimeType: "image/png",
    title: "Output",
  },
];
function setup(t: TestContext) {
  let snapshot = structuredClone(projectFixture) as ProjectSnapshot;
  const source = snapshot.assets.find((a) => a.kind === "image")!;
  const item = {
    ...snapshot.canvasItems.find((i) => i.kind === "image")!,
    binding: { role: "material" as const, objectRef: assetReference(source) },
  };
  snapshot = {
    ...snapshot,
    canvasItems: snapshot.canvasItems.map((i) => (i.id === item.id ? item : i)),
  };
  const client = new CreationClient(snapshot.project.id);
  client.install(snapshot);
  let imports = 0;
  t.mock.method(CreationProjection.prototype, "importResource", async () => {
    imports++;
    return { ...assetReference(source), assetId: crypto.randomUUID() };
  });
  return { client, snapshot, item, imports: () => imports };
}
function sessionStore(t: TestContext) {
  const original = Object.getOwnPropertyDescriptor(
    globalThis,
    "sessionStorage",
  );
  const saved = new Map<string, string>();
  Object.defineProperty(globalThis, "sessionStorage", {
    configurable: true,
    value: {
      getItem: (k: string) => saved.get(k) ?? null,
      setItem: (k: string, v: string) => saved.set(k, v),
      removeItem: (k: string) => saved.delete(k),
    },
  });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "sessionStorage", original);
    else Reflect.deleteProperty(globalThis, "sessionStorage");
  });
  return saved;
}
test("unknown publication repeats exact fixed input and identities, acknowledged output does not submit twice", async (t) => {
  const { client, snapshot, item, imports } = setup(t);
  const calls: unknown[] = [];
  client.command = async (...args) => {
    calls.push(structuredClone(args));
    if (calls.length === 1) throw Error("offline");
    return { status: "applied" } as CommandReceipt;
  };
  const publication = new MediaPublication(client, snapshot, item.id);
  await assert.rejects(publication.publish(output), /offline/);
  const ids = await publication.publish(output);
  assert.deepEqual(calls[0], calls[1]);
  assert.equal(imports(), 1);
  assert.deepEqual(await publication.publish(output), ids);
  assert.equal(calls.length, 2);
});
test("confirmed rejection retries the same imported outputs, keeps the original source version", async (t) => {
  const { client, snapshot, item, imports } = setup(t);
  const calls: any[] = [];
  client.command = async (...args) => {
    calls.push(structuredClone(args));
    if (calls.length === 1)
      throw new CreationCommandError({
        issues: [{ code: "locked", message: "locked" }],
      } as unknown as CommandReceipt);
    return { status: "applied" } as CommandReceipt;
  };
  const publication = new MediaPublication(client, snapshot, item.id);
  await assert.rejects(publication.publish(output), /locked/);
  await publication.publish(output);
  assert.equal(imports(), 1);
  assert.deepEqual(calls[0].slice(0, 4), calls[1].slice(0, 4));
  assert.notEqual(calls[0][4], calls[1][4]);
});
test("a new editor session resolves a lost publication before sending changed output", async (t) => {
  const saved = sessionStore(t);
  const { client, snapshot, item, imports } = setup(t);
  const calls: unknown[] = [];
  client.command = async (...args) => {
    calls.push(structuredClone(args));
    if (calls.length === 1) throw Error("lost reply");
    return { status: "applied" } as CommandReceipt;
  };
  await assert.rejects(
    new MediaPublication(client, snapshot, item.id).publish(output),
    /lost reply/,
  );
  await assert.rejects(
    new MediaPublication(client, snapshot, item.id).publish([
      { ...output[0], title: "Changed" },
    ]),
    /此前结果已保存/,
  );
  assert.deepEqual(calls[0], calls[1]);
  assert.equal(imports(), 1);
  assert.equal(saved.size, 0);
});

test("failed output preparation retains successful imports and retries the same upload handle", async (t) => {
  const { client, snapshot, item } = setup(t);
  t.mock.restoreAll();
  const handles: string[] = [];
  const reference = assetReference(
    snapshot.assets.find((a) => a.kind === "image")!,
  );
  client.importBlob = async (_blob, _name, _kind, handle) => {
    handles.push(handle!);
    if (handles.length === 2) throw Error("lost import reply");
    return { ...reference, assetId: crypto.randomUUID() };
  };
  client.command = async () => ({ status: "applied" }) as CommandReceipt;
  const publisher = new MediaPublication(client, snapshot, item.id);
  const outputs = [...output, { ...output[0], title: "Second" }];
  await assert.rejects(publisher.publish(outputs), /lost import reply/);
  await publisher.publish(outputs);
  assert.equal(handles.length, 3, "first successful import is reused");
  assert.equal(
    handles[1],
    handles[2],
    "unknown asset import keeps its upload identity",
  );
});

test("reloading during output preparation resumes only the unfinished slot", async (t) => {
  const original = Object.getOwnPropertyDescriptor(
    globalThis,
    "sessionStorage",
  );
  const saved = new Map<string, string>();
  Object.defineProperty(globalThis, "sessionStorage", {
    configurable: true,
    value: {
      getItem: (k: string) => saved.get(k) ?? null,
      setItem: (k: string, v: string) => saved.set(k, v),
      removeItem: (k: string) => saved.delete(k),
    },
  });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "sessionStorage", original);
    else Reflect.deleteProperty(globalThis, "sessionStorage");
  });
  const { client, snapshot, item } = setup(t);
  t.mock.restoreAll();
  const handles: string[] = [];
  const reference = assetReference(
    snapshot.assets.find((candidate) => candidate.kind === "image")!,
  );
  client.importBlob = async (_blob, _name, _kind, handle) => {
    handles.push(handle!);
    if (handles.length === 2) throw Error("lost import reply");
    return { ...reference, assetId: crypto.randomUUID() };
  };
  const outputs = [...output, { ...output[0], title: "Second" }];
  const first = new MediaPublication(client, snapshot, item.id);
  await assert.rejects(first.publish(outputs), /lost import reply/);
  assert.equal(saved.size, 1);

  const calls: unknown[][] = [];
  client.command = async (...args) => {
    calls.push(structuredClone(args));
    return { status: "applied" } as CommandReceipt;
  };
  const reopened = new MediaPublication(client, snapshot, item.id);
  await reopened.publish(outputs);
  assert.equal(handles.length, 3, "the completed first slot is not uploaded again");
  assert.equal(handles[1], handles[2], "the unfinished slot keeps its handle");
  assert.equal((calls[0]![1] as { outputs: unknown[] }).outputs.length, 2);
  assert.equal(saved.size, 0);
});

test("new local results retain normal node dimensions and avoid earlier published results", async (t) => {
  const { client, snapshot, item } = setup(t);
  const occupied = {
    ...item,
    id: crypto.randomUUID(),
    position: { x: item.position.x + item.width + 100, y: item.position.y },
  };
  client.install({
    ...snapshot,
    canvasItems: [...snapshot.canvasItems, occupied],
  });
  client.command = async (_type, payload) => {
    assert.ok("outputs" in payload);
    const placed = payload.outputs[0];
    assert.ok(
      (placed.position?.y ?? 0) >= occupied.position.y + occupied.height + 64,
    );
    assert.ok(placed.width! > 0 && placed.height! > 0);
    return { status: "applied" } as CommandReceipt;
  };
  await new MediaPublication(client, client.snapshot, item.id).publish(output);
});

test("reopening a refused publication reuses prepared assets instead of importing duplicate files", async (t) => {
  const saved = sessionStore(t);
  const { client, snapshot, item, imports } = setup(t);
  const calls: unknown[][] = [];
  client.command = async (...args) => {
    calls.push(structuredClone(args));
    if (calls.length === 1)
      throw new CreationCommandError({
        issues: [{ code: "locked", message: "locked" }],
      } as unknown as CommandReceipt);
    return { status: "applied" } as CommandReceipt;
  };
  await assert.rejects(
    new MediaPublication(client, snapshot, item.id).publish(output),
    /locked/,
  );
  await new MediaPublication(client, snapshot, item.id).publish(output);
  assert.equal(imports(), 1);
  assert.deepEqual(calls[0]!.slice(0, 4), calls[1]!.slice(0, 4));
  assert.notEqual(calls[0]![4], calls[1]![4]);
  assert.equal(saved.size, 0);
});
test("a director stage publication freezes the director document as its source", async (t) => {
  const snapshot = JSON.parse(
    readFileSync(
      new URL("../../fixtures/creation-project.json", import.meta.url),
      "utf8",
    ),
  ) as ProjectSnapshot;
  const document = snapshot.editorDocuments.find(
    (candidate) => candidate.kind === "director",
  )!;
  const item = snapshot.canvasItems.find(
    (candidate) => candidate.kind === "external",
  )!;
  const client = new CreationClient(snapshot.project.id);
  client.install(snapshot);
  t.mock.method(CreationProjection.prototype, "importResource", async () => ({
    ...assetReference(
      snapshot.assets.find((asset) => asset.kind === "image")!,
    ),
    assetId: crypto.randomUUID(),
  }));
  const calls: unknown[][] = [];
  client.command = async (...args) => {
    calls.push(structuredClone(args));
    return { status: "applied" } as CommandReceipt;
  };
  const publication = new MediaPublication(client, snapshot, item.id);
  const ids = await publication.publish(output);
  assert.equal(ids.length, 1);
  const payload = calls[0]![1]! as {
    source: unknown;
    sourceEditorId: string;
    document: { id: string; kind: string; data: typeof document.data };
  };
  assert.equal(payload.source, null);
  assert.equal(payload.sourceEditorId, document.id);
  assert.equal(payload.document.kind, "director");
  assert.notEqual(payload.document.id, document.id);
  assert.deepEqual(payload.document.data, document.data);
});


test("accepted director video retains historical source without requiring the edited revision", async (t) => {
  const snapshot = structuredClone(projectFixture) as ProjectSnapshot;
  const document = snapshot.editorDocuments.find(entry => entry.kind === "director")!;
  const item = snapshot.canvasItems.find(entry => entry.kind === "external")!;
  const client = new CreationClient(snapshot.project.id);
  client.install(snapshot);
  t.mock.method(CreationProjection.prototype, "importResource", async () => ({
    ...assetReference(snapshot.assets.find(entry => entry.kind === "video")!),
    assetId: crypto.randomUUID(),
  }));
  const publication = new MediaPublication(client, snapshot, item.id);
  client.install({...snapshot, eventCursor: snapshot.eventCursor + 1,
    editorDocuments: snapshot.editorDocuments.map(entry => entry.id === document.id
      ? {...entry, revision: entry.revision + 1} : entry)});
  client.command = async (type, payload, versions) => {
    assert.equal(type, "canvas.publishMedia");
    assert.ok("directorAcceptedAt" in payload);
    assert.equal(payload.directorAcceptedAt, snapshot.eventCursor);
    assert.deepEqual(payload.document.data, document.data);
    assert.equal(versions?.some(version => version.objectType === "editor_document"), false);
    assert.ok(versions?.some(version => version.objectType === "canvas_item" && version.id === item.id));
    return {commandId: crypto.randomUUID(), projectId: snapshot.project.id,
      inputFingerprint: "sha256:" + "0".repeat(64), status: "applied", changed: [],
      jobIds: [], issues: [], eventCursor: snapshot.eventCursor + 2};
  };
  await publication.publish([{...output[0], kind: "video", mimeType: "video/mp4"}], undefined,
    {cameraSource: "camera", cameraId: "camera-1", width: 640, height: 360,
      durationSeconds: 6, frameRate: 30});
});

test("unplaced media keeps one hidden source across lost placement and publication replies", async (t) => {
  const saved = sessionStore(t);
  const { client, snapshot, imports } = setup(t);
  const audio = snapshot.assets.find(asset => asset.kind === "audio")!;
  const target = { kind: "media" as const, asset: audio, itemId: null };
  client.install({ ...snapshot, canvasItems: [] });
  const open = async () => {
    const targetItem = await prepareProjectEditorItem(client, target, () => ({ x: 200, y: 200 }));
    const item = targetItem.unplaced!;
    const basis = { ...client.snapshot, canvasItems: [item] };
    return { item, publication: new MediaPublication(client, basis, item.id, item) };
  };
  const { item, publication } = await open();
  const trimmed = [{ ...output[0], kind: "audio" as const, mimeType: "audio/wav", title: "Trim" }];
  const calls: Parameters<CreationClient["command"]>[] = [];
  client.command = async (...args) => {
    calls.push(structuredClone(args));
    if (calls.length === 1 || calls.length === 3) throw Error("lost reply");
    return { status: "applied" } as CommandReceipt;
  };
  assert.equal(calls.length, 0);
  await assert.rejects(publication.publish(trimmed), /lost reply/);
  const reopened = await open();
  assert.deepEqual(reopened.item, item);
  await assert.rejects(reopened.publication.publish(trimmed), /lost reply/);
  const ids = await reopened.publication.publish(trimmed);
  assert.deepEqual(calls[0], calls[1], "retry the same atomic show/hide command");
  assert.equal(calls[0][0], "creation.batch");
  assert.deepEqual(calls[0][1], { operations: [
    { type: "canvas.show", payload: { item } },
    { type: "canvas.hide", payload: { itemId: item.id } },
  ] });
  assert.deepEqual(calls[2], calls[3], "retry publication without creating the source again");
  assert.equal(calls[2][0], "canvas.publishMedia");
  assert.equal(calls[2][2]?.find(version => version.objectType === "canvas_item")?.id, item.id);
  assert.deepEqual(await reopened.publication.publish(trimmed), ids);
  assert.equal(saved.size, 0);
  assert.equal(imports(), 1);
  assert.equal(calls.length, 4);
});

test("motion rendered video publication projects a post_edit_result edge from the source motion node", async () => {
  const snapshot = structuredClone(projectFixture) as ProjectSnapshot;
  const templateVideo = snapshot.assets.find((a) => a.kind === "video")!;
  const motionEditorId = crypto.randomUUID();
  const execEditorId = crypto.randomUUID();
  const motionItemId = crypto.randomUUID();
  const videoItemId = crypto.randomUUID();
  const videoAssetId = crypto.randomUUID();
  const motionData = {
    presetId: null,
    width: 1920,
    height: 1080,
    fps: 30,
    duration: 4,
    audioVolume: 1,
    videoAudioVolume: 1,
    inputs: [],
    web: {
      version: 1 as const,
      baseWidth: 1920,
      baseHeight: 1080,
      theme: { background: "#0B1120", accentColor: "#4C7DF5", textColor: "#FFFFFF" },
      html: '<h1 data-clip-id="t1">Intro</h1>',
      css: "",
      script: "",
      overrides: {},
    },
  };
  const nextSnapshot: ProjectSnapshot = {
    ...snapshot,
    assets: [
      ...snapshot.assets,
      {
        ...templateVideo,
        id: videoAssetId,
        name: "Intro.mp4",
        path: `assets/${videoAssetId}`,
        fingerprint: "sha256:" + "a".repeat(64),
        provenance: {
          ...templateVideo.provenance,
          source: "rendered",
          sourceItemId: motionItemId,
          editorDocumentId: execEditorId,
          editorRevision: 1,
          sources: [],
        },
      },
    ],
    editorDocuments: [
      ...snapshot.editorDocuments,
      {
        id: motionEditorId,
        projectId: snapshot.project.id,
        revision: 1,
        schemaVersion: 1 as const,
        kind: "motion",
        inputConnections: [],
        data: motionData,
      },
      {
        id: execEditorId,
        projectId: snapshot.project.id,
        revision: 1,
        schemaVersion: 1 as const,
        kind: "motion",
        inputConnections: [],
        data: motionData,
      },
    ],
    canvasItems: [
      ...snapshot.canvasItems,
      {
        id: motionItemId,
        projectId: snapshot.project.id,
        revision: 1,
        kind: "motion",
        title: "Motion Source",
        position: { x: 100, y: 120 },
        width: 352,
        height: 198,
        zIndex: 0,
        parentId: null,
        locked: false,
        visible: true,
        color: "",
        tags: [],
        binding: {
          role: "editor",
          objectRef: { objectType: "editor_document", id: motionEditorId, kind: "motion" },
        },
      },
      {
        id: videoItemId,
        projectId: snapshot.project.id,
        revision: 1,
        kind: "video",
        title: "Intro.mp4",
        position: { x: 552, y: 120 },
        width: 352,
        height: 198,
        zIndex: 0,
        parentId: null,
        locked: false,
        visible: true,
        color: "",
        tags: [],
        editors: [],
        binding: {
          role: "material",
          objectRef: {
            assetId: videoAssetId,
            revision: 1,
            fingerprint: "sha256:" + "a".repeat(64),
            kind: "video",
          },
        },
      },
    ],
  };
  const client = new CreationClient(nextSnapshot.project.id);
  client.install(nextSnapshot);
  client.view = async () => ({
    projectId: client.id,
    clientId: crypto.randomUUID(),
    viewport: { x: 0, y: 0, zoom: 1 },
    selectedItemIds: [],
    activeEditorId: null,
    playheads: [],
    generationCounts: {},
  });
  const projection = new CreationProjection(client);
  const doc = await projection.read();
  const linkedEdge = doc.edges.find(
    (edge) => edge.source === motionItemId && edge.target === videoItemId,
  );
  assert.ok(linkedEdge, "Expected projected linked edge from motion node to rendered video node");
  assert.equal(linkedEdge.id, `publication:${videoItemId}:${videoAssetId}`);
  assert.equal(linkedEdge.intent, "post_edit_result");
});
