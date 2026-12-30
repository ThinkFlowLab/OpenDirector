import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { CreationClient, type CreationOperation } from "../../../apps/web/src/backend/creationClient.ts";
import { assetSource } from "../../../apps/web/src/backend/assetSource.ts";
import { CreationProjection } from "../../../apps/web/src/backend/creationProjection.ts";
import type {
  EditorDocument,
  ObjectVersion,
  ProjectSnapshot,
} from "../../../apps/web/src/contracts/generated.ts";
import {
  createImageLayer,
  createLayerDocument,
  hitLayer,
  layerToWorld,
  parseLayerDocument,
  parseLayerDocumentValue,
  recordLayers,
  redoLayers,
  reorderLayer,
  sameLayerDocument,
  undoLayers,
  worldToLayer,
  type LayerHistory,
} from "../../../apps/web/src/features/media-tools/layerDocument.ts";
import {
  classifyImportFile,
  readEditorResource,
  withMediaDuration,
} from "../../../apps/web/src/features/media-tools/editorMedia.ts";
import type { CanvasResource } from "../../../apps/web/src/features/providers/model.ts";
// Creation Layers
function fixture(generated = false) {
  const source = JSON.parse(
    readFileSync(
      new URL("../../fixtures/creation-project.json", import.meta.url),
      "utf8",
    ),
  ) as ProjectSnapshot;
  const item = source.canvasItems.find(
    (item) =>
      item.kind === "image" &&
      item.binding.role === (generated ? "generation" : "material"),
  )!;
  if (item.kind !== "image") throw new Error("missing image fixture");
  const snapshot: ProjectSnapshot = {
    ...source,
    canvasItems: [{ ...item, editors: [] }],
    generationSpecs: generated ? source.generationSpecs : [],
    references: [],
    editorDocuments: [],
    jobs: generated ? source.jobs : [],
    results: generated ? source.results : [],
  };
  const client = new CreationClient(snapshot.project.id);
  client.install(snapshot);
  client.mediaUrl = async (id) => `blob:${id}`;
  client.assetForSource = (src) =>
    source.assets.find(
      (asset) =>
        src === `blob:${asset.id}` || src === assetSource(client.id, asset.id),
    );
  client.view = async () => ({
    projectId: client.id,
    clientId: crypto.randomUUID(),
    viewport: { x: 0, y: 0, zoom: 1 },
    selectedItemIds: [],
    activeEditorId: null,
    playheads: [],
    generationCounts: {},
  });
  const batches: {
    operations: CreationOperation[];
    versions: readonly ObjectVersion[];
  }[] = [];
  client.batch = async (operations, versions) => {
    batches.push({ operations, versions });
    return undefined;
  };
  return { client, batches, item, snapshot };
}

test("image layer documents retain asset identities across projection, update and detach", async () => {
  const { client, batches, item, snapshot } = fixture();
  const projection = new CreationProjection(client);
  const document = await projection.read();
  projection.baseline = document;
  projection.basis = snapshot;
  const image = document.nodes[0]!;
  const edited = structuredClone(document);
  edited.nodes[0]!.data.layers = {
    format: "opendirector-layers",
    version: 1,
    width: 128,
    height: 128,
    background: "transparent",
    layers: [
      {
        id: "image-layer",
        name: "Original",
        visible: true,
        locked: false,
        opacity: 0.7,
        x: 12,
        y: 4,
        width: 128,
        height: 128,
        rotation: 15,
        flipX: true,
        flipY: false,
        content: {
          kind: "image",
          src: image.data.src!,
          width: 128,
          height: 128,
        },
        mask: [{ mode: "erase", size: 12, points: [{ x: 2, y: 3 }] }],
      },
    ],
  };
  await projection.save(edited);
  const batch = batches[0]!;
  const created = batch.operations.find((op) => op.type === "editor.create")!;
  assert.equal(created.type, "editor.create");
  const layerDocument = {
    ...created.payload.document,
    schemaVersion: 1,
    revision: 1,
    inputConnections: [],
  } as EditorDocument;
  assert.equal(layerDocument.kind, "layers");
  if (layerDocument.kind !== "layers") throw new Error("missing layers");
  const content = layerDocument.data.layers[0]!.content;
  assert.equal(content.kind, "image");
  if (content.kind !== "image") throw new Error("missing image");
  assert.equal(item.binding.role, "material");
  if (item.binding.role !== "material") throw new Error("missing source");
  assert.deepEqual(content.asset, item.binding.objectRef);
  assert.ok(!JSON.stringify(batch.operations).includes("blob:"));
  assert.ok(
    batch.operations.some(
      (op) =>
        op.type === "canvas.attachEditor" &&
        op.payload.editorId === layerDocument.id,
    ),
  );
  const attached = {
    ...snapshot,
    eventCursor: snapshot.eventCursor + 1,
    canvasItems: [
      {
        ...snapshot.canvasItems[0]!,
        revision: 2,
        editors: [
          {
            objectType: "editor_document" as const,
            id: layerDocument.id,
            kind: "layers" as const,
          },
        ],
      },
    ],
    editorDocuments: [layerDocument],
  };
  client.install(attached);
  const reopened = new CreationProjection(client);
  const restored = await reopened.read();
  assert.deepEqual(
    restored.nodes[0]!.data.layers,
    edited.nodes[0]!.data.layers,
  );
  reopened.baseline = restored;
  reopened.basis = attached;
  const update = structuredClone(restored);
  update.nodes[0]!.data.layers!.layers[0]!.opacity = 0.3;
  await reopened.save(update);
  assert.deepEqual(
    batches[1]!.operations.map((op) => op.type),
    ["editor.save"],
  );
  assert.ok(
    batches[1]!.versions.some(
      (v) =>
        v.objectType === "editor_document" &&
        v.id === layerDocument.id &&
        v.revision === 1,
    ),
  );
  assert.ok(
    batches[1]!.versions.some(
      (v) =>
        v.objectType === "canvas_item" && v.id === item.id && v.revision === 2,
    ),
  );
  const cleared = structuredClone(update);
  delete cleared.nodes[0]!.data.layers;
  await reopened.save(cleared);
  assert.deepEqual(batches[2]!.operations, [
    {
      type: "canvas.detachEditor",
      payload: { itemId: item.id, editorId: layerDocument.id },
    },
  ]);
  assert.equal(
    client.snapshot.editorDocuments.length,
    1,
    "Detaching retains the document for history",
  );
});

for (const hidden of [false, true]) {
  test(`new ${hidden ? "hidden" : "visible"} image nodes attach copied layers after creation`, async () => {
    const { client, batches, snapshot } = fixture();
    const projection = new CreationProjection(client);
    const document = await projection.read();
    projection.baseline = document;
    projection.basis = snapshot;
    const copy = structuredClone(document.nodes[0]!);
    copy.id = crypto.randomUUID();
    copy.data.mediaRole = "asset";
    copy.data.layers = {
      format: "opendirector-layers",
      version: 1,
      width: 128,
      height: 128,
      background: "#ffffff",
      layers: [],
    };
    await projection.save({
      ...document,
      ...(hidden
        ? { hiddenNodes: [copy] }
        : { nodes: [...document.nodes, copy] }),
    });
    const operations = batches[0]!.operations;
    const show = operations.findIndex(
      (op) => op.type === "canvas.show" && op.payload.item.id === copy.id,
    );
    const attach = operations.findIndex(
      (op) =>
        op.type === "canvas.attachEditor" && op.payload.itemId === copy.id,
    );
    assert.ok(show >= 0 && attach > show);
    assert.equal(
      operations.filter((op) => op.type === "editor.create").length,
      1,
    );
  });
}

for (const generated of [false, true]) {
  test(`layer outputs use an explicit edit command for ${generated ? "generated" : "material"} images`, async () => {
    const { client, batches, snapshot } = fixture(generated);
    const projection = new CreationProjection(client);
    const document = await projection.read();
    projection.baseline = document;
    projection.basis = snapshot;
    const edited = structuredClone(document);
    const node = edited.nodes[0]!;
    const source = node.data.src;
    const output = snapshot.assets.find(
      (a) => a.kind === "image" && assetSource(client.id, a.id) !== source,
    )!;
    node.data.src = `blob:${output.id}`;
    node.data.layers = {
      format: "opendirector-layers",
      version: 1,
      width: 128,
      height: 128,
      background: "transparent",
      layers: [],
    };
    await projection.save(edited);
    const { operations, versions } = batches[0]!;
    assert.ok(!operations.some((op) => op.type === "canvas.materialize"));
    const applied = operations.find((op) => op.type === "canvas.applyEdit");
    assert.ok(applied && applied.type === "canvas.applyEdit");
    assert.equal(applied.payload.asset.assetId, output.id);
    assert.equal(assetSource(client.id, applied.payload.source.assetId), source);
    assert.ok(
      operations.findIndex((op) => op.type === "canvas.attachEditor") <
        operations.indexOf(applied),
    );
    assert.ok(
      versions.some((v) => v.objectType === "asset" && v.id === output.id),
    );
  });
}

test("crop projection reopens original inputs and copies independent documents and specs", async () => {
  const { client, batches, snapshot, item } = fixture(true);
  const { INITIAL_CROP_OPTIONS } = await import("../../../apps/web/src/features/media-tools/imageCrop.ts");
  const { copySelection, pasteFragment } =
    await import("../../../apps/web/src/features/canvas/operations.ts");
  const source = snapshot.results[0]!.asset;
  const crop: EditorDocument = {
    id: crypto.randomUUID(),
    projectId: client.id,
    schemaVersion: 1,
    revision: 1,
    inputConnections: [],
    kind: "image_crop",
    data: {
      source,
      options: { ...INITIAL_CROP_OPTIONS, rotation: 90, aspect: "4:3" },
      width: 240,
      height: 180,
    },
  };
  const attached: ProjectSnapshot = {
    ...snapshot,
    canvasItems: [
      {
        ...item,
        editors: [
          { objectType: "editor_document", id: crop.id, kind: "image_crop" },
        ],
      },
    ],
    editorDocuments: [crop],
  };
  client.install(attached);
  const projection = new CreationProjection(client);
  const document = await projection.read();
  projection.baseline = document;
  projection.basis = attached;
  assert.equal(
    document.nodes[0]!.data.imageCrop!.src,
    assetSource(client.id, source.assetId),
  );
  assert.equal(document.nodes[0]!.data.imageCrop!.options.rotation, 90);
  const copied = pasteFragment(document, copySelection(document, [item.id]));
  await projection.save(copied.document);
  const operations = batches[0]!.operations;
  const created = operations.find((op) => op.type === "editor.create");
  assert.ok(created && created.type === "editor.create");
  assert.notEqual(created.payload.document.id, crop.id);
  assert.equal(created.payload.document.kind, "image_crop");
  if (created.payload.document.kind !== "image_crop")
    throw new Error("missing crop");
  assert.deepEqual(created.payload.document.data, crop.data);
  const spec = operations.find((op) => op.type === "generationSpec.create");
  assert.ok(spec && spec.type === "generationSpec.create");
  assert.equal(spec.payload.spec.currentResultId, null);
  const shown = operations.find((op) => op.type === "canvas.show");
  assert.ok(shown && shown.type === "canvas.show");
  const binding = shown.payload.item.binding;
  assert.equal(binding?.role, "generation");
  if (!binding || binding.role !== "generation")
    throw new Error("missing generation");
  assert.equal(binding.materialOverride?.assetId, source.assetId);
  assert.ok(
    !operations.some(
      (op) => op.type === "canvas.applyEdit" || op.type === "editor.save",
    ),
  );
});

test("tool drafts persist source identities, reopen parameters and reject stale source projection", async () => {
  const { client, batches, item, snapshot } = fixture();
  const projection = new CreationProjection(client);
  const document = await projection.read();
  projection.baseline = document;
  projection.basis = snapshot;
  const edited = structuredClone(document);
  edited.nodes[0]!.data.taskDraft = {
    version: 1,
    tool: "smart-edit",
    sourceNodeIds: [item.id],
    parameters: { prompt: "edit next", annotationDocument: "saved annotation" },
    selection: {
      sourceNodeId: item.id,
      width: 128,
      height: 128,
      boxes: [{ x: 2, y: 3, width: 10, height: 12 }],
    },
  };
  await projection.save(edited);
  const created = batches[0]!.operations.find(
    (op) => op.type === "editor.create",
  )!;
  assert.equal(created.type, "editor.create");
  if (created.type !== "editor.create") throw new Error("missing editor");
  const editor = {
    ...created.payload.document,
    schemaVersion: 1,
    revision: 1,
  } as EditorDocument;
  assert.equal(editor.kind, "media_edit");
  if (editor.kind !== "media_edit" || item.binding.role !== "material")
    throw new Error("missing media draft");
  assert.deepEqual(editor.data.sourceItems, [item.id]);
  assert.deepEqual(editor.data.sources, [item.binding.objectRef]);
  assert.equal(
    batches[0]!.operations.some((op) => op.type === "canvas.applyEdit"),
    false,
  );
  const attached: ProjectSnapshot = {
    ...snapshot,
    editorDocuments: [editor],
    canvasItems: [
      {
        ...item,
        revision: 2,
        editors: [
          { objectType: "editor_document", id: editor.id, kind: "media_edit" },
        ],
      },
    ],
  };
  client.install(attached);
  const reopened = new CreationProjection(client);
  const restored = await reopened.read();
  assert.deepEqual(
    restored.nodes[0]!.data.taskDraft,
    edited.nodes[0]!.data.taskDraft,
  );
  reopened.baseline = restored;
  reopened.basis = attached;
  const next = structuredClone(restored);
  next.nodes[0]!.data.taskDraft!.parameters.prompt = "new intent";
  await reopened.save(next);
  assert.deepEqual(
    batches[1]!.operations.map((op) => op.type),
    ["editor.save"],
  );
  assert.ok(
    batches[1]!.versions.some(
      (v) =>
        v.objectType === "editor_document" &&
        v.id === editor.id &&
        v.revision === 1,
    ),
  );
  const originalRef = item.binding.objectRef;
  const replacement = {
    ...snapshot.assets.find((a) => a.id === originalRef.assetId)!,
    id: crypto.randomUUID(),
  };
  client.install({
    ...attached,
    assets: [...snapshot.assets, replacement],
    canvasItems: [
      {
        ...item,
        editors:
          attached.canvasItems[0]!.kind === "image"
            ? attached.canvasItems[0]!.editors
            : [],
        binding: {
          role: "material",
          objectRef: { ...item.binding.objectRef, assetId: replacement.id },
        },
      },
    ],
  });
  const changed = await new CreationProjection(client).read();
  assert.equal(
    changed.nodes[0]!.data.taskDraft,
    undefined,
    "old selection cannot attach to replacement pixels of the same size",
  );
});

test("repeated project projections reuse immutable mask bytes", async (t) => {
  const { client, item, snapshot } = fixture();
  if (item.binding.role !== "material") throw new Error("missing material");
  const ref = item.binding.objectRef;
  const editor: EditorDocument = {
    schemaVersion: 1,
    id: crypto.randomUUID(),
    projectId: client.id,
    revision: 1,
    kind: "media_edit",
    inputConnections: [],
    data: {
      tool: "smart-edit",
      sources: [ref],
      sourceItems: [item.id],
      parameters: {},
      selection: { source: ref, width: 128, height: 128, mask: ref, boxes: [] },
    },
  };
  const host = globalThis as unknown as Record<string, unknown>;
  const original = Object.getOwnPropertyDescriptor(host, "FileReader");
  class Reader {
    result = "data:image/png;base64,bWFzaw==";
    onload: (() => void) | null = null;
    readAsDataURL() {
      queueMicrotask(() => this.onload?.());
    }
  }
  Object.defineProperty(host, "FileReader", {
    configurable: true,
    value: Reader,
  });
  t.after(() => {
    if (original) Object.defineProperty(host, "FileReader", original);
    else delete host.FileReader;
  });
  let downloads = 0;
  client.blob = async () => {
    downloads++;
    return new Blob(["mask"], { type: "image/png" });
  };
  const projection = new CreationProjection(client);
  const first = await projection.editorData(editor);
  const second = await projection.editorData({ ...editor, revision: 2 });
  assert.deepEqual(first, second);
  assert.equal(
    downloads,
    1,
    "status/configuration notifications do not re-download the mask",
  );
  const imported = await projection.importResource({
    kind: "image",
    title: "selection",
    src: first.taskDraft!.selection!.maskDataUrl,
  });
  assert.deepEqual(
    imported,
    ref,
    "reopened unmodified masks retain original identity",
  );
});

// Layer Document
test("Layer Document — createLayerDocument", () => {
  // mask coordinates round trip through rotation, non-uniform resize, and both flips
  {
    const initial = createLayerDocument("data:image/png;base64,a", 800, 600)
      .layers[0]!;
    for (const rotation of [0, 90, 270, 37, -63])
      for (const flipX of [true, false])
        for (const flipY of [true, false]) {
          const layer = {
            ...initial,
            x: -150,
            y: 230,
            width: 350,
            height: 912,
            rotation,
            flipX,
            flipY,
          };
          for (const point of [
            { x: 0, y: 0 },
            { x: 800, y: 600 },
            { x: 301.5, y: 278 },
          ]) {
            const back = worldToLayer(layer, layerToWorld(layer, point));
            assert.ok(Math.abs(back.x - point.x) < 1e-8);
            assert.ok(Math.abs(back.y - point.y) < 1e-8);
          }
        }
  }
  // hit selection follows actual painter order and skips hidden, locked or transparent layers
  {
    const doc = createLayerDocument("data:image/png;base64,a", 800, 600);
    const upper = {
      ...createImageLayer(
        { kind: "rectangle", color: "#ffffff", width: 100, height: 100 },
        "upper",
      ),
      x: 10,
      y: 10,
      rotation: 45,
    };
    const stacked = { ...doc, layers: [...doc.layers, upper] };
    assert.equal(hitLayer(stacked, { x: 60, y: 60 })?.id, upper.id);
    for (const change of [{ visible: false }, { locked: true }, { opacity: 0 }])
      assert.equal(
        hitLayer(
          { ...stacked, layers: [doc.layers[0]!, { ...upper, ...change }] },
          { x: 60, y: 60 },
        )?.id,
        doc.layers[0]!.id,
      );
    assert.equal(
      hitLayer(reorderLayer(stacked, upper.id, 0), { x: 60, y: 60 })?.id,
      doc.layers[0]!.id,
    );
    assert.equal(stacked.layers[1], upper);
  }
  // a complete mask stroke and drag are one undo entry each, redo preserves painter order
  {
    const original = createLayerDocument("data:image/png;base64,a", 800, 600);
    const mask = [
      {
        mode: "erase" as const,
        size: 32,
        points: [
          { x: 10, y: 20 },
          { x: 50, y: 90 },
        ],
      },
    ];
    const masked = { ...original, layers: [{ ...original.layers[0]!, mask }] };
    let history: LayerHistory = { past: [], present: original, future: [] };
    history = recordLayers(history, masked);
    const moved = {
      ...masked,
      layers: [{ ...masked.layers[0]!, x: 150, y: 90 }],
    };
    history = recordLayers(
      {
        ...history,
        present: { ...masked, layers: [{ ...masked.layers[0]!, x: 80 }] },
      },
      moved,
      masked,
    );
    assert.equal(history.past.length, 2);
    assert.equal(undoLayers(history).present, masked);
    assert.equal(undoLayers(undoLayers(history)).present, original);
    assert.equal(redoLayers(undoLayers(history)).present, moved);
  }
  // locked layers cannot be reordered and do not add an undo entry
  {
    const original = createLayerDocument("data:image/png;base64,a", 100, 100);
    original.layers[0]!.locked = true;
    original.layers.push(
      createImageLayer(
        { kind: "rectangle", color: "#ffffff", width: 100, height: 100 },
        "upper",
      ),
    );
    const history: LayerHistory = { past: [], present: original, future: [] };
    const refused = reorderLayer(original, original.layers[0]!.id, 1);
    assert.equal(refused, original);
    assert.equal(recordLayers(history, refused), history);
    const unlocked = {
      ...original,
      layers: original.layers.map((layer) => ({ ...layer, locked: false })),
    };
    assert.equal(
      reorderLayer(unlocked, unlocked.layers[0]!.id, 1).layers[1]!.id,
      unlocked.layers[0]!.id,
    );
  }
  // editable layer document round trips masks and content and ignores unowned fields
  {
    const original = createLayerDocument("data:image/png;base64,a", 800, 600);
    original.layers.push(
      createImageLayer(
        {
          kind: "text",
          text: "第一行\n第二行",
          color: "#abc123",
          fontSize: 48,
          width: 600,
          height: 200,
        },
        "标题",
      ),
    );
    original.layers[0]!.mask = [
      { mode: "restore", size: 23, points: [{ x: -12, y: 99 }] },
    ];
    const parsed = parseLayerDocument(
      JSON.stringify({ ...original, other: "ignored" }),
    );
    assert.ok(sameLayerDocument(original, parsed));
    assert.equal("other" in parsed, false);
    assert.ok(
      !sameLayerDocument(original, {
        ...parsed,
        layers: parsed.layers.map((layer, index) =>
          index ? { ...layer, opacity: 0.4 } : layer,
        ),
      }),
    );
    assert.ok(
      !sameLayerDocument(original, {
        ...parsed,
        layers: [...parsed.layers].reverse(),
      }),
    );
  }
});
test("Layer Document — boundary rejects remote assets, duplicate ids, invalid geometry and malformed masks", () => {
  // boundary rejects remote assets, duplicate ids, invalid geometry and malformed masks
  {
    const original = createLayerDocument("data:image/png;base64,a", 800, 600);
    const layer = original.layers[0]!;
    for (const bad of [
      { ...original, width: 0 },
      { ...original, width: 8192, height: 8192 },
      { ...original, layers: [layer, layer] },
      { ...original, layers: [{ ...layer, opacity: NaN }] },
      {
        ...original,
        layers: [
          {
            ...layer,
            content: {
              ...layer.content,
              src: "https://outside.example/image.png",
            },
          },
        ],
      },
      {
        ...original,
        layers: [
          {
            ...layer,
            mask: [
              { mode: "arbitrary-operation", size: 20, points: [{ x: 1, y: 1 }] },
            ],
          },
        ],
      },
    ])
      assert.throws(() => parseLayerDocumentValue(bad));
  }
  // project layer sources accept current-origin blobs but reject foreign and opaque origins
  {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, "location");
    Object.defineProperty(globalThis, "location", {
      configurable: true,
      value: { origin: "http://localhost:5173" },
    });
    try {
      const document = createLayerDocument(
        "blob:http://localhost:5173/source",
        800,
        600,
      );
      assert.deepEqual(parseLayerDocumentValue(document), document);
      for (const src of [
        "blob:https://outside.example/source",
        "blob:http://localhost:5174/source",
        "blob:null/source",
      ]) {
        assert.throws(() =>
          parseLayerDocumentValue(createLayerDocument(src, 800, 600)),
        );
      }
    } finally {
      if (descriptor) Object.defineProperty(globalThis, "location", descriptor);
      else Reflect.deleteProperty(globalThis, "location");
    }
  }
});

// Editor Media
const resource: CanvasResource = {
  id: "recorded",
  kind: "video",
  title: "Recorded WebM",
  src: "data:video/webm;base64,fixture",
  mimeType: "video/webm",
};

test("Editor Media — imports fall back only for missing or generic MIME and preserve explicit types", async () => {
  // imports fall back only for missing or generic MIME and preserve explicit types
  {
    for (const type of ["", "application/octet-stream"]) {
      for (const [name, kind, mimeType] of [
        ["portrait.JPG", "image", "image/jpeg"],
        ["portrait.HEIC", "image", "image/heic"],
        ["portrait.heif", "image", "image/heif"],
        ["clip.MOV", "video", "video/quicktime"],
        ["voice.wav", "audio", "audio/wav"],
      ])
        assert.deepEqual(classifyImportFile({ name: name!, type }), {
          kind,
          mimeType,
        });
    }
    assert.deepEqual(
      classifyImportFile({ name: "photo.jpg", type: "application/pdf" }),
      { kind: "file", mimeType: "application/pdf" },
    );
    assert.deepEqual(
      classifyImportFile({ name: "photo.bin", type: " IMAGE/PNG " }),
      { kind: "image", mimeType: "image/png" },
    );
    assert.deepEqual(classifyImportFile({ name: "unknown.xyz", type: "" }), {
      kind: "file",
      mimeType: "",
    });
    assert.deepEqual(classifyImportFile({ name: "png", type: "" }), {
      kind: "file",
      mimeType: "",
    });
  }
  // normalized import MIME reaches both the data URL reader and retained media metadata
  {
    const previous = Object.getOwnPropertyDescriptor(globalThis, "FileReader");
    class Reader {
      onload: (() => void) | null = null;
      onerror = null;
      onabort = null;
      result = "";
      readAsDataURL(blob: Blob) {
        assert.equal(blob.type, "video/quicktime");
        this.result = `data:${blob.type};base64,fixture`;
        queueMicrotask(() => this.onload?.());
      }
    }
    Object.defineProperty(globalThis, "FileReader", {
      value: Reader,
      configurable: true,
    });
    try {
      await loaderFixture(2, async () => {
        const imported = await readEditorResource(
          new File(["fixture"], "clip.MOV", { type: "application/octet-stream" }),
        );
        assert.equal(imported.kind, "video");
        assert.equal(imported.mimeType, "video/quicktime");
        assert.match(imported.src!, /^data:video\/quicktime;/);
        assert.equal(imported.durationSeconds, 2);
      });
    } finally {
      if (previous) Object.defineProperty(globalThis, "FileReader", previous);
      else Reflect.deleteProperty(globalThis, "FileReader");
    }
  }
});
async function loaderFixture(
  initialDuration: number,
  run: (getElement: () => Video) => Promise<void>,
) {
  class Media {
    duration = initialDuration;
    currentTime = 0;
    preload = "";
    muted = false;
    pauses = 0;
    releases = 0;
    loads = 0;
    onloadedmetadata: (() => void) | null = null;
    ondurationchange: (() => void) | null = null;
    onseeked: (() => void) | null = null;
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    set src(_value: string) {
      queueMicrotask(() => this.onloadedmetadata?.());
    }
    pause() {
      this.pauses++;
    }
    removeAttribute(name: string) {
      assert.equal(name, "src");
      this.releases++;
    }
    load() {
      this.loads++;
    }
  }
  class Video extends Media {
    videoWidth = 360;
    videoHeight = 360;
  }
  class Image {}
  let element: Video;
  const replacements: Record<string, unknown> = {
    HTMLMediaElement: Media,
    HTMLVideoElement: Video,
    HTMLImageElement: Image,
    Image,
    document: {
      createElement: (kind: string) => {
        assert.equal(kind, "video");
        element = new Video();
        return element;
      },
    },
  };
  const previous = new Map(
    Object.keys(replacements).map((key) => [
      key,
      Object.getOwnPropertyDescriptor(globalThis, key),
    ]),
  );
  for (const [key, value] of Object.entries(replacements))
    Object.defineProperty(globalThis, key, {
      value,
      configurable: true,
      writable: true,
    });
  try {
    await run(() => element!);
  } finally {
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else Reflect.deleteProperty(globalThis, key);
    }
  }
}
// The fixture exposes the browser-produced duration separately from currentTime.
type Video = {
  duration: number;
  currentTime: number;
  preload: string;
  muted: boolean;
  pauses: number;
  releases: number;
  loads: number;
  onloadedmetadata: (() => void) | null;
  ondurationchange: (() => void) | null;
  onseeked: (() => void) | null;
  onerror: (() => void) | null;
};

test("Editor Media — loaderFixture", async () => {
  // finite browser duration is retained with actual output dimensions
  {
    await loaderFixture(3.137, async (get) => {
      const result = await withMediaDuration(resource);
      assert.equal(result.durationSeconds, 3.137);
      assert.equal(result.width, 360);
      assert.equal(result.height, 360);
      assert.equal(get().currentTime, 0);
      assert.equal(get().releases, 1);
    });
  }
  // unindexed WebM waits for browser duration after tail seeking, not the selected range or seek position
  {
    await loaderFixture(Infinity, async (get) => {
      let settled = false;
      const pending = withMediaDuration({
        ...resource,
        durationSeconds: Infinity,
        width: 360,
        height: 360,
      });
      void pending.then(() => {
        settled = true;
      });
      await Promise.resolve();
      const element = get();
      assert.equal(element.currentTime, Number.MAX_SAFE_INTEGER);
      assert.equal(element.preload, "auto");
      element.currentTime = 3;
      element.onseeked?.();
      await Promise.resolve();
      assert.equal(settled, false);
      element.duration = 3.027;
      element.ondurationchange?.();
      const actual = await pending;
      assert.equal(actual.durationSeconds, 3.027);
      assert.equal(element.onloadedmetadata, null);
      assert.equal(element.ondurationchange, null);
      assert.equal(element.onseeked, null);
      assert.equal(element.releases, 1);
      assert.equal(element.pauses, 1);
    });
  }
  // cancelling duration discovery releases the loader and prevents a late measured result
  {
    await loaderFixture(Infinity, async (get) => {
      const controller = new AbortController();
      const pending = withMediaDuration(resource, controller.signal);
      await Promise.resolve();
      const element = get();
      controller.abort();
      await assert.rejects(pending, { name: "AbortError" });
      element.duration = 3;
      assert.equal(element.ondurationchange, null);
      assert.equal(element.onseeked, null);
      assert.equal(element.onerror, null);
      assert.equal(element.releases, 1);
      assert.equal(element.loads, 1);
    });
  }
  // a decode error during tail discovery rejects instead of inventing a duration
  {
    await loaderFixture(Infinity, async (get) => {
      const pending = withMediaDuration(resource);
      await Promise.resolve();
      get().onerror?.();
      await assert.rejects(pending, /元数据/);
      assert.equal(get().onseeked, null);
      assert.equal(get().releases, 1);
    });
  }
});
