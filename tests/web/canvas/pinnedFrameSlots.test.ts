import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  assetReference,
  CreationClient,
  type CreationOperation,
} from "../../../apps/web/src/backend/creationClient.ts";
import { CreationProjection } from "../../../apps/web/src/backend/creationProjection.ts";
import type {
  CanvasItem,
  GenerationSpec,
  ProjectSnapshot,
  Reference,
} from "../../../apps/web/src/contracts/generated.ts";
import {
  applyCommand,
  createDocument,
  createNode,
  pruneFrameReferences,
  type CanvasDocument,
  type CanvasNode,
} from "../../../apps/web/src/features/providers/model.ts";
import { projectFrameCommand } from "../../../apps/web/src/features/canvas/generationReferenceEdit.ts";
import {
  fillConnectedFrames,
  fillPinnedFrames,
  frameSlotPatch,
  frameSlotValue,
  PINNED_FRAME_PREFIX,
  pinnedFrameCandidates,
  swapFramePatch,
} from "../../../apps/web/src/features/canvas/frameReferences.ts";
import {
  changeGenerationSettings,
  generationDefaults,
} from "../../../apps/web/src/features/canvas/generationCatalog.ts";
import {
  copyGenerationSettings,
  isGenerationSettings,
} from "../../../apps/web/src/features/canvas/dataBoundary.ts";
import {
  backendBlocker,
  backendReferences,
  canvasReferenceRole,
  type ModelConfig,
} from "../../../apps/web/src/backend/rules.ts";
import {
  pinnedPrecheckNodes,
  serviceGenerationPlan,
} from "../../../apps/web/src/features/canvas/workspaceInteraction.ts";
import {
  copySelection,
  pasteFragment,
} from "../../../apps/web/src/features/canvas/operations.ts";
import { rebaseCanvasDocument } from "../../../apps/web/src/backend/canvasRebase.ts";
import type { OperationAvailability } from "../../../apps/web/src/contracts/generated.ts";


const base = JSON.parse(
  readFileSync(new URL("../../fixtures/creation-project.json", import.meta.url), "utf8"),
) as ProjectSnapshot;
const images = base.assets.filter((asset) => asset.kind === "image");

function scenario(roles: Reference["role"][], videoMode = "first_frame") {
  const original = base.canvasItems.find(
    (item) => item.kind === "image" && item.binding.role === "generation",
  )!;
  const spec = {
    ...base.generationSpecs.find((s) => s.kind === "image")!,
    kind: "video",
    currentResultId: null,
    prompt: "",
    promptContent: null,
    parameters: {
      videoMode,
      durationSeconds: 5,
      aspectRatio: "16:9",
      resolution: "auto",
      generateAudio: false,
    },
  } as unknown as GenerationSpec;
  const item = {
    ...original,
    kind: "video",
    binding: {
      role: "generation",
      materialOverride: null,
      objectRef: { objectType: "generation_spec", id: spec.id },
    },
    editors: [],
  } as CanvasItem;
  const references = roles.map(
    (role, order) =>
      ({
        id: crypto.randomUUID(),
        revision: 1,
        projectId: base.project.id,
        targetSpecId: spec.id,
        binding: "pinned",
        source: assetReference(images[order]!),
        sourceVersion: null,
        subjectRole: null,
        order,
        role,
        active: true,
      }) as unknown as Reference,
  );
  let snapshot: ProjectSnapshot = {
    ...base,
    canvasItems: [item],
    generationSpecs: [spec],
    references,
    editorDocuments: [],
    jobs: [],
    results: [],
  };
  const client = new CreationClient(base.project.id);
  client.install(snapshot);
  client.view = async () => ({
    projectId: client.id,
    clientId: crypto.randomUUID(),
    viewport: { x: 0, y: 0, zoom: 1 },
    selectedItemIds: [],
    activeEditorId: null,
    playheads: [],
    generationCounts: {},
  });
  const batches: CreationOperation[][] = [];
  client.batch = async (operations) => {
    batches.push(operations);
    snapshot = {
      ...snapshot,
      eventCursor: snapshot.eventCursor + 1,
      references: snapshot.references.map((ref) => {
        const update = operations.find(
          (op) =>
            op.type === "reference.update" &&
            op.payload.reference.id === ref.id,
        );
        return update?.type === "reference.update"
          ? ({ ...ref, role: update.payload.reference.role, revision: ref.revision + 1 } as Reference)
          : ref;
      }),
      generationSpecs: snapshot.generationSpecs.map((current) => {
        const update = operations.find((op) => op.type === "generationSpec.update");
        return update?.type === "generationSpec.update"
          ? ({ ...current, parameters: update.payload.spec.parameters, revision: current.revision + 1 } as GenerationSpec)
          : current;
      }),
    };
    client.install(snapshot);
    return undefined;
  };
  const projection = new CreationProjection(client);
  const save = async (edit: (document: CanvasDocument) => void) => {
    const restored = await projection.read();
    projection.baseline = restored;
    projection.basis = snapshot;
    const next = structuredClone(restored);
    edit(next);
    batches.length = 0;
    await projection.save(next);
    return batches.flat();
  };
  return { projection, references, save, current: () => snapshot };
}

const roleUpdates = (operations: CreationOperation[]) =>
  operations.flatMap((op) =>
    op.type === "reference.update"
      ? [[op.payload.reference.id, op.payload.reference.role] as const]
      : [],
  );

test("a pinned first and last frame reopen in their frame slots", async () => {
  const { projection, references } = scenario(["first_frame", "last_frame"]);
  const restored = await projection.read();
  const settings = restored.nodes[0]!.data.settings!;
  assert.equal(settings.videoMode, "first-last");
  assert.equal(settings.firstFrameReferenceId, references[0]!.id);
  assert.equal(settings.lastFrameReferenceId, references[1]!.id);
  assert.equal(settings.firstFrameNodeId, undefined);
  assert.equal(settings.lastFrameNodeId, undefined);
});

test("a pinned image without a frame role does not fill a slot", async () => {
  const { projection } = scenario(["reference"]);
  const settings = (await projection.read()).nodes[0]!.data.settings!;
  assert.equal(settings.firstFrameReferenceId, undefined);
  assert.equal(settings.lastFrameReferenceId, undefined);
});

test("clearing a pinned frame slot demotes the reference role", async () => {
  const { save, references } = scenario(["first_frame"]);
  const operations = await save((document) => {
    delete document.nodes[0]!.data.settings!.firstFrameReferenceId;
  });
  assert.deepEqual(roleUpdates(operations), [[references[0]!.id, "reference"]]);
  assert.ok(
    !operations.some((op) => op.type === "reference.remove"),
    "clearing a slot keeps the fixed asset as an ordinary reference",
  );
});

test("choosing a pinned image for a slot promotes its role", async () => {
  const { save, references } = scenario(["reference"]);
  const operations = await save((document) => {
    document.nodes[0]!.data.settings!.firstFrameReferenceId = references[0]!.id;
  });
  assert.deepEqual(roleUpdates(operations), [[references[0]!.id, "first_frame"]]);
});

test("swapping pinned frames swaps their persisted roles", async () => {
  const { save, references } = scenario(["first_frame", "last_frame"]);
  const operations = await save((document) => {
    const settings = document.nodes[0]!.data.settings!;
    settings.firstFrameReferenceId = references[1]!.id;
    settings.lastFrameReferenceId = references[0]!.id;
  });
  assert.deepEqual(
    new Map(roleUpdates(operations)),
    new Map([
      [references[0]!.id, "last_frame"],
      [references[1]!.id, "first_frame"],
    ]),
  );
});

test("an unchanged save keeps pinned frame roles", async () => {
  const { save } = scenario(["first_frame", "last_frame"]);
  const operations = await save((document) => {
    document.nodes[0]!.data.settings!.durationSeconds = 8;
  });
  assert.deepEqual(roleUpdates(operations), []);
  assert.ok(operations.some((op) => op.type === "generationSpec.update"));
});

test("a reference-mode round trip restores the pinned first frame", async () => {
  const { projection, references, current } = scenario(["first_frame"]);
  const restored = await projection.read();
  projection.baseline = restored;
  projection.basis = current();
  const document = structuredClone(restored);
  const settings = document.nodes[0]!.data.settings!;
  settings.videoMode = "reference";
  await projection.save(structuredClone(document));
  assert.equal(current().references[0]!.role, "reference");
  assert.equal(
    (current().generationSpecs[0]!.parameters as { videoMode?: string })
      .videoMode,
    "reference",
  );
  projection.baseline = await projection.read();
  projection.basis = current();
  settings.videoMode = "first-last";
  await projection.save(structuredClone(document));
  assert.equal(current().references[0]!.role, "first_frame");
  assert.equal(
    (await projection.read()).nodes[0]!.data.settings!.firstFrameReferenceId,
    references[0]!.id,
  );
});

test("only fixed images in the prompt are frame candidates", () => {
  const content = [
    { type: "text" as const, text: "A " },
    { type: "reference" as const, binding: "asset" as const, assetId: "img", referenceId: "r1", name: "still.png" },
    { type: "reference" as const, binding: "asset" as const, assetId: "img", referenceId: "r1", name: "still.png" },
    { type: "reference" as const, binding: "asset" as const, assetId: "clip", referenceId: "r2", name: "clip.mp4" },
    { type: "reference" as const, assetId: "node:n", nodeId: "n", referenceId: "r3", name: "node" },
    { type: "reference" as const, binding: "asset" as const, assetId: "gone", referenceId: "r4", name: "gone.png" },
  ];
  const assets = [
    { id: "img", name: "still.png", type: "image/png", size: 1, fingerprint: "a" },
    { id: "clip", name: "clip.mp4", type: "video/mp4", size: 1, fingerprint: "b" },
  ];
  assert.deepEqual(pinnedFrameCandidates(content, assets), [
    { referenceId: "r1", assetId: "img", name: "still.png" },
  ]);
  assert.deepEqual(pinnedFrameCandidates(undefined, assets), []);
});

test("a slot holds either a node or a fixed asset", () => {
  const settings = {
    ...generationDefaults("video"),
    videoMode: "first-last" as const,
    firstFrameNodeId: "node-a",
  };
  assert.equal(frameSlotValue(settings, "first"), "node-a");
  assert.equal(frameSlotValue(settings, "last"), "");
  const pinnedPatch = frameSlotPatch("first", PINNED_FRAME_PREFIX + "r1");
  assert.equal(JSON.parse(JSON.stringify(pinnedPatch)).firstFrameNodeId, "");
  const pinned = changeGenerationSettings(settings, pinnedPatch);
  assert.equal(pinned.firstFrameNodeId, undefined);
  assert.equal(pinned.firstFrameReferenceId, "r1");
  assert.equal(frameSlotValue(pinned, "first"), PINNED_FRAME_PREFIX + "r1");
  const node = changeGenerationSettings(pinned, frameSlotPatch("first", "node-b"));
  assert.equal(node.firstFrameNodeId, "node-b");
  assert.equal(node.firstFrameReferenceId, undefined);
  const cleared = changeGenerationSettings(pinned, frameSlotPatch("first", ""));
  assert.equal(frameSlotValue(cleared, "first"), "");
  assert.equal(cleared.firstFrameNodeId, undefined);
  assert.equal(cleared.firstFrameReferenceId, undefined);
  const swapped = changeGenerationSettings(
    { ...pinned, lastFrameNodeId: "node-c" },
    swapFramePatch({ ...pinned, lastFrameNodeId: "node-c" }),
  );
  assert.equal(swapped.firstFrameNodeId, "node-c");
  assert.equal(swapped.lastFrameReferenceId, "r1");
  assert.equal(swapped.firstFrameReferenceId, undefined);
  assert.equal(swapped.lastFrameNodeId, undefined);
});

test("a JSON-serialized slot patch still clears the other field on merge", () => {
  const settings = {
    ...generationDefaults("video"),
    videoMode: "first-last" as const,
    firstFrameNodeId: "node-a",
  };
  const raw = frameSlotPatch("first", PINNED_FRAME_PREFIX + "r1");
  const serialized = JSON.parse(JSON.stringify(raw)) as typeof raw;
  assert.ok(Object.hasOwn(serialized, "firstFrameNodeId"));
  const next = changeGenerationSettings(settings, serialized);
  assert.equal(next.firstFrameNodeId, undefined);
  assert.equal(next.firstFrameReferenceId, "r1");
  assert.ok(isGenerationSettings(next));
});

test("removing the fixed image from the prompt empties its slot", () => {
  const settings = {
    ...generationDefaults("video"),
    videoMode: "first-last" as const,
    firstFrameReferenceId: "r1",
    lastFrameReferenceId: "r2",
  };
  const kept = pruneFrameReferences(settings, [
    { type: "reference", binding: "asset", assetId: "img", referenceId: "r1", name: "a" },
  ]);
  assert.equal(kept.firstFrameReferenceId, "r1");
  assert.equal(kept.lastFrameReferenceId, undefined);
  assert.equal(pruneFrameReferences(settings, undefined), settings);
  const document = {
    ...createDocument(),
    nodes: [
      {
        ...createNode("video", { x: 0, y: 0 }),
        id: "video",
        data: {
          ...createNode("video", { x: 0, y: 0 }).data,
          settings,
          promptContent: [
            { type: "reference" as const, binding: "asset" as const, assetId: "img", referenceId: "r1", name: "a" },
            { type: "reference" as const, binding: "asset" as const, assetId: "img2", referenceId: "r2", name: "b" },
          ],
        },
      },
    ],
  };
  const edited = applyCommand(document, {
    type: "update-node",
    id: "video",
    patch: {
      data: {
        promptContent: [{ type: "reference", binding: "asset", assetId: "img2", referenceId: "r2", name: "b" }],
      },
    },
  });
  const next = edited.nodes[0]!.data.settings!;
  assert.equal(next.firstFrameReferenceId, undefined);
  assert.equal(next.lastFrameReferenceId, "r2");
});

test("connecting images never replaces a fixed frame", () => {
  const settings = {
    ...generationDefaults("video"),
    videoMode: "first-last" as const,
    firstFrameReferenceId: "r1",
    frameSlotsInitialized: true,
  };
  const image = {
    ...createNode("image", { x: 0, y: 0 }),
    id: "image",
  };
  image.data = { ...image.data, src: "blob:image" };
  const filled = fillConnectedFrames(settings, [image]);
  assert.equal(filled.firstFrameNodeId, undefined);
  assert.equal(filled.firstFrameReferenceId, "r1");
  assert.equal(filled.lastFrameNodeId, "image");
});

test("stored canvas documents keep fixed frame slots", () => {
  const settings = {
    ...generationDefaults("video"),
    videoMode: "first-last" as const,
    firstFrameReferenceId: "r1",
    lastFrameReferenceId: "r2",
  };
  assert.ok(isGenerationSettings(settings));
  assert.deepEqual(copyGenerationSettings(settings), settings);
  assert.equal(isGenerationSettings({ ...settings, firstFrameReferenceId: "" }), false);
  assert.equal(isGenerationSettings({ ...settings, lastFrameReferenceId: 3 }), false);
});

test("a model without last-frame support rejects a fixed last frame", () => {
  const config: ModelConfig = {
    id: crypto.randomUUID(),
    kind: "video",
    url: "http://fixture.invalid/v1",
    modelId: "fixture",
    protocol: "openai",
    connectionType: "self_hosted",
    inputRules: {
      allowedKinds: ["text", "image"],
      maxImages: 1, maxVideos: 0, maxAudios: 0,
      videoModes: ["first_frame"], frameRoles: ["first_frame"],
    },
  } as unknown as ModelConfig;
  const settings = {
    ...generationDefaults("video"),
    modelConfigId: config.id,
    videoMode: "first-last" as const,
    prompt: "go",
    lastFrameReferenceId: "r2",
  };
  assert.equal(
    backendBlocker(settings, [], [config]),
    backendBlocker({ ...settings, lastFrameReferenceId: undefined, lastFrameNodeId: "x" }, [], [config]),
  );
  assert.notEqual(backendBlocker(settings, [], [config]), null);
});

test("entering first-last fills empty slots with fixed images in prompt order", () => {
  const candidates = [
    { referenceId: "r1", assetId: "a1", name: "a" },
    { referenceId: "r2", assetId: "a2", name: "b" },
    { referenceId: "r3", assetId: "a3", name: "c" },
  ];
  const settings = { ...generationDefaults("video"), videoMode: "first-last" as const };
  const filled = fillPinnedFrames(settings, candidates);
  assert.equal(filled.firstFrameReferenceId, "r1");
  assert.equal(filled.lastFrameReferenceId, "r2");
  const mixed = fillPinnedFrames({ ...settings, firstFrameNodeId: "node" }, candidates);
  assert.equal(mixed.firstFrameReferenceId, undefined);
  assert.equal(mixed.lastFrameReferenceId, "r1");
  const firstOnly = fillPinnedFrames(
    { ...settings, modelConfigId: "config" },
    candidates,
    { rulesFor: () => undefined, supportsLastFrame: () => false },
  );
  assert.equal(firstOnly.firstFrameReferenceId, "r1");
  assert.equal(firstOnly.lastFrameReferenceId, undefined);
  const reference = { ...settings, videoMode: "reference" as const };
  assert.equal(fillPinnedFrames(reference, candidates), reference);
  assert.equal(fillPinnedFrames(settings, []), settings);
});

const projectImage = (): CanvasNode =>
  createNode("image", { x: 0, y: 0 }, {
    src: "data:image/png;base64,fixture",
    assetState: "ready",
  });

function pinnedSlotDocument(source: CanvasNode) {
  const target = createNode("video", { x: 0, y: 0 }, {
    settings: {
      ...generationDefaults("video"),
      videoMode: "first-last",
      firstFrameReferenceId: "r1",
      lastFrameReferenceId: "r2",
      frameSlotsInitialized: true,
    },
    promptContent: [
      { type: "reference", binding: "asset", assetId: "img", referenceId: "r1", name: "a" },
      { type: "reference", binding: "asset", assetId: "img2", referenceId: "r2", name: "b" },
    ],
  });
  return { target, document: { ...createDocument(), nodes: [target, source] } };
}

test("assigning a project image into a pinned slot clears that slot's fixed reference", () => {
  const source = projectImage();
  const { target, document } = pinnedSlotDocument(source);
  const first = applyCommand(
    document,
    projectFrameCommand(document, target, source, "firstFrameNodeId"),
  );
  const firstSettings = first.nodes.find((node) => node.id === target.id)!.data.settings!;
  assert.equal(firstSettings.firstFrameNodeId, source.id);
  assert.equal(firstSettings.firstFrameReferenceId, undefined);
  assert.equal(firstSettings.lastFrameReferenceId, "r2");
  assert.equal(firstSettings.lastFrameNodeId, undefined);

  const last = applyCommand(
    document,
    projectFrameCommand(document, target, source, "lastFrameNodeId"),
  );
  const lastSettings = last.nodes.find((node) => node.id === target.id)!.data.settings!;
  assert.equal(lastSettings.lastFrameNodeId, source.id);
  assert.equal(lastSettings.lastFrameReferenceId, undefined);
  assert.equal(lastSettings.firstFrameReferenceId, "r1");
  assert.equal(lastSettings.firstFrameNodeId, undefined);
});

test("a project frame assignment rejects a non-image or unavailable source", () => {
  const source = projectImage();
  const { target, document } = pinnedSlotDocument(source);
  const clip = createNode("video", { x: 0, y: 0 }, {
    src: "data:video/mp4;base64,fixture",
    assetState: "ready",
  });
  const missing = projectImage();
  missing.data = { ...missing.data, assetState: "missing" };
  const blank = projectImage();
  blank.data = { ...blank.data, src: undefined };
  for (const invalid of [clip, missing, blank]) {
    assert.throws(() =>
      projectFrameCommand(
        { ...document, nodes: [target, invalid] },
        target,
        invalid,
        "firstFrameNodeId",
      ),
    );
  }
  assert.throws(() =>
    projectFrameCommand(
      document,
      {
        ...target,
        data: {
          ...target.data,
          settings: { ...target.data.settings!, videoMode: "reference" },
        },
      },
      source,
      "lastFrameNodeId",
    ),
  );
  const unchanged = document.nodes.find((node) => node.id === target.id)!.data.settings!;
  assert.equal(unchanged.firstFrameReferenceId, "r1");
  assert.equal(unchanged.lastFrameReferenceId, "r2");
});

test("swapping two pinned frame slots exchanges their reference ids", () => {
  const settings = {
    ...generationDefaults("video"),
    videoMode: "first-last" as const,
    firstFrameReferenceId: "r1",
    lastFrameReferenceId: "r2",
  };
  const swapped = changeGenerationSettings(settings, swapFramePatch(settings));
  assert.equal(swapped.firstFrameReferenceId, "r2");
  assert.equal(swapped.lastFrameReferenceId, "r1");
  assert.equal(swapped.firstFrameNodeId, undefined);
  assert.equal(swapped.lastFrameNodeId, undefined);
  assert.equal(frameSlotValue(swapped, "first"), PINNED_FRAME_PREFIX + "r2");
  assert.equal(frameSlotValue(swapped, "last"), PINNED_FRAME_PREFIX + "r1");
});

test("F1: pinned-only and mixed frames flow through precheck, backendReferences, backendBlocker, and serviceGenerationPlan", () => {
  const i2vOnly: ModelConfig = {
    id: crypto.randomUUID(),
    kind: "video",
    url: "http://fixture.invalid/v1",
    modelId: "fixture-i2v",
    protocol: "kling_video",
    connectionType: "api",
    authMode: "bearer",
    inputRules: {
      profile: "higgsfield-kling-4.5-preview",
      allowedKinds: ["text", "image"],
      maxImages: 2,
      maxVideos: 0,
      maxAudios: 0,
      videoModes: ["first_frame", "reference"],
      frameRoles: ["first_frame", "last_frame"],
    },
  } as unknown as ModelConfig;

  const now = Date.now();
  const operations: OperationAvailability[] = [
    {
      operation: "video_generate",
      profile: "text_to_video",
      method: "POST",
      path: "/v1/videos",
      output: "video",
      status: "unavailable",
      reasonCode: "route_disabled",
      checkedAt: now,
      expiresAt: now + 60_000,
      inputDetails: [],
    },
    {
      operation: "video_generate",
      profile: "image_to_video",
      method: "POST",
      path: "/v1/videos",
      output: "video",
      status: "available",
      reasonCode: "supported",
      checkedAt: now,
      expiresAt: now + 60_000,
      inputDetails: [],
    },
  ];
  i2vOnly.availability = {
    configId: i2vOnly.id,
    modelId: i2vOnly.modelId,
    identity: "test",
    revision: crypto.randomUUID(),
    autoCheck: true,
    status: "unknown",
    reasonCode: "mixed_operations",
    checkedAt: now,
    expiresAt: now + 60_000,
    operations,
  };

  const assets = [
    { id: "asset-1", kind: "image" as const, name: "start.png" },
    { id: "asset-2", kind: "image" as const, name: "end.png" },
    { id: "asset-3", kind: "image" as const, name: "extra.png" },
  ];

  const pinnedOnlyBlank = createNode("video", { x: 0, y: 0 }, {
    title: "pinned-only-blank",
    prompt: "",
    promptContent: [
      { type: "reference", binding: "asset", assetId: "asset-1", referenceId: "ref-1", name: "start.png" },
      { type: "reference", binding: "asset", assetId: "asset-3", referenceId: "ref-3", name: "extra.png" },
    ],
    settings: {
      ...generationDefaults("video"),
      modelConfigId: i2vOnly.id,
      videoMode: "first-last",
      prompt: "",
      firstFrameReferenceId: "ref-1",
    },
  });

  const pinnedNodes = pinnedPrecheckNodes({ node: pinnedOnlyBlank, incoming: [], assets });
  assert.equal(pinnedNodes.length, 2);
  assert.equal(pinnedNodes[0]!.pinnedReferenceId, "ref-1");

  const resolvedBlank = backendReferences(pinnedOnlyBlank.data.settings!, pinnedNodes, i2vOnly);
  assert.equal(resolvedBlank.length, 1);
  assert.equal(resolvedBlank[0]!.role, "firstFrame");
  assert.equal(resolvedBlank[0]!.node.pinnedReferenceId, "ref-1");

  assert.equal(backendBlocker(pinnedOnlyBlank.data.settings!, [], [i2vOnly], pinnedNodes), null);

  const blankPlan = serviceGenerationPlan({
    document: { ...createDocument("f1"), nodes: [pinnedOnlyBlank] },
    node: pinnedOnlyBlank,
    incoming: [],
    models: [i2vOnly],
    assets,
  });
  assert.equal(blankPlan.status, "ready");
  if (blankPlan.status === "ready") {
    assert.equal(blankPlan.request.videoMode, "first_frame");
    const ref1 = blankPlan.request.references.find((r) => r.referenceId === "ref-1");
    const ref3 = blankPlan.request.references.find((r) => r.referenceId === "ref-3");
    assert.equal(ref1?.contextOnly, false);
    assert.equal(ref3?.contextOnly, true);
  }

  const pinnedOnlyPrompt = structuredClone(pinnedOnlyBlank);
  pinnedOnlyPrompt.data.prompt = "Camera pushes in";
  pinnedOnlyPrompt.data.settings!.prompt = "Camera pushes in";
  const promptPlan = serviceGenerationPlan({
    document: { ...createDocument("f1"), nodes: [pinnedOnlyPrompt] },
    node: pinnedOnlyPrompt,
    incoming: [],
    models: [i2vOnly],
    assets,
  });
  assert.equal(promptPlan.status, "ready");

  const followed = createNode("image", { x: 0, y: 0 }, {
    title: "follow.png",
    src: "data:image/png;base64,AA==",
    assetState: "ready",
    backendAssetId: "asset-follow",
  });
  const mixedNode = createNode("video", { x: 200, y: 0 }, {
    title: "mixed",
    prompt: "Transition smoothly",
    promptContent: [
      { type: "reference", binding: "asset", assetId: "asset-2", referenceId: "ref-2", name: "end.png" },
    ],
    settings: {
      ...generationDefaults("video"),
      modelConfigId: i2vOnly.id,
      videoMode: "first-last",
      prompt: "Transition smoothly",
      firstFrameNodeId: followed.id,
      lastFrameReferenceId: "ref-2",
    },
  });
  const mixedPinned = pinnedPrecheckNodes({ node: mixedNode, incoming: [followed], assets });
  const mixedRefs = backendReferences(mixedNode.data.settings!, [followed, ...mixedPinned], i2vOnly);
  assert.equal(mixedRefs.length, 2);
  assert.deepEqual(
    mixedRefs.map((r) => r.role),
    ["firstFrame", "lastFrame"],
  );
  const mixedPlan = serviceGenerationPlan({
    document: { ...createDocument("f1"), nodes: [followed, mixedNode] },
    node: mixedNode,
    incoming: [followed],
    models: [i2vOnly],
    assets,
  });
  assert.equal(mixedPlan.status, "ready");
  if (mixedPlan.status === "ready") {
    assert.equal(mixedPlan.request.videoMode, "first_frame");
    const followInput = mixedPlan.request.references.find((r) => "nodeId" in r && r.nodeId === followed.id);
    const pinnedInput = mixedPlan.request.references.find((r) => r.referenceId === "ref-2");
    assert.equal(followInput?.contextOnly, false);
    assert.equal(pinnedInput?.contextOnly, false);
  }

  const sameAssetFollow = createNode("image", { x: 0, y: 0 }, {
    title: "same.png",
    src: "data:image/png;base64,AA==",
    assetState: "ready",
    backendAssetId: "asset-2",
  });
  const sameAssetPinned = pinnedPrecheckNodes({
    node: mixedNode,
    incoming: [sameAssetFollow],
    assets,
  });
  assert.equal(sameAssetPinned.length, 1);
  assert.equal(sameAssetPinned[0]!.pinnedReferenceId, "ref-2");

  const missingFirst = backendBlocker(
    { ...pinnedOnlyPrompt.data.settings!, firstFrameReferenceId: "ref-missing" },
    [],
    [i2vOnly],
    pinnedNodes,
  );
  assert.notEqual(missingFirst, null);
  const missingLast = backendBlocker(
    {
      ...mixedNode.data.settings!,
      firstFrameNodeId: followed.id,
      lastFrameReferenceId: "ref-missing",
    },
    [followed],
    [i2vOnly],
    mixedPinned,
  );
  assert.notEqual(missingLast, null);

  const runninghub: ModelConfig = {
    ...i2vOnly,
    id: crypto.randomUUID(),
    protocol: "runninghub",
    modelId: "rh-video",
    inputRules: { ...i2vOnly.inputRules, profile: "runninghub" },
  };
  assert.notEqual(
    backendBlocker(
      { ...generationDefaults("video"), modelConfigId: runninghub.id, videoMode: "first-last", prompt: "" },
      [],
      [runninghub],
      pinnedNodes,
    ),
    null,
  );
  assert.equal(
    backendBlocker(
      {
        ...generationDefaults("video"),
        modelConfigId: runninghub.id,
        videoMode: "first-last",
        prompt: "",
        firstFrameReferenceId: "ref-1",
      },
      [],
      [runninghub],
      pinnedNodes,
    ),
    null,
  );

  const magi: ModelConfig = {
    ...i2vOnly,
    id: crypto.randomUUID(),
    protocol: "sandai_magi",
    modelId: "magi-2",
    inputRules: { ...i2vOnly.inputRules, profile: "sandai-magi-2" },
  };
  assert.notEqual(
    backendBlocker(
      {
        ...generationDefaults("video"),
        modelConfigId: magi.id,
        videoMode: "first-last",
        prompt: "",
        lastFrameReferenceId: "ref-1",
      },
      [],
      [magi],
      pinnedNodes,
    ),
    null,
  );
  assert.equal(
    backendBlocker(
      {
        ...generationDefaults("video"),
        modelConfigId: magi.id,
        videoMode: "first-last",
        prompt: "",
        firstFrameReferenceId: "ref-1",
        lastFrameReferenceId: "ref-2",
      },
      [],
      [magi],
      [
        ...pinnedNodes,
        { ...createNode("image", { x: 0, y: 0 }, { src: "pinned-asset:asset-2", assetState: "ready" }), pinnedReferenceId: "ref-2" },
      ],
    ),
    null,
  );
});

test("F2: duplicate pinned selection clears opposite slot (first->last and last->first) and preserves RunningHub node guard", async () => {
  const baseSettings = {
    ...generationDefaults("video"),
    videoMode: "first-last" as const,
    firstFrameReferenceId: "r1",
    lastFrameReferenceId: "r2",
  };

  const movedToLast = changeGenerationSettings(
    baseSettings,
    frameSlotPatch("last", PINNED_FRAME_PREFIX + "r1", baseSettings),
  );
  assert.equal(movedToLast.firstFrameReferenceId, undefined);
  assert.equal(movedToLast.lastFrameReferenceId, "r1");

  const movedToFirst = changeGenerationSettings(
    movedToLast,
    frameSlotPatch("first", PINNED_FRAME_PREFIX + "r1", movedToLast),
  );
  assert.equal(movedToFirst.firstFrameReferenceId, "r1");
  assert.equal(movedToFirst.lastFrameReferenceId, undefined);

  const mixed = changeGenerationSettings(
    { ...generationDefaults("video"), videoMode: "first-last" as const, firstFrameNodeId: "node-a" },
    frameSlotPatch("last", PINNED_FRAME_PREFIX + "r1", {
      firstFrameNodeId: "node-a",
    }),
  );
  assert.equal(mixed.firstFrameNodeId, "node-a");
  assert.equal(mixed.lastFrameReferenceId, "r1");

  const rhNode = changeGenerationSettings(
    { ...generationDefaults("video"), videoMode: "first-last" as const, firstFrameNodeId: "node-a" },
    frameSlotPatch("last", "node-a", { firstFrameNodeId: "node-a" }, "runninghub"),
  );
  assert.equal(rhNode.firstFrameNodeId, undefined);
  assert.equal(rhNode.lastFrameNodeId, "node-a");

  const nonRhNode = changeGenerationSettings(
    { ...generationDefaults("video"), videoMode: "first-last" as const, firstFrameNodeId: "node-a" },
    frameSlotPatch("last", "node-a", { firstFrameNodeId: "node-a" }, "minimax_video_v2"),
  );
  assert.equal(nonRhNode.firstFrameNodeId, "node-a");
  assert.equal(nonRhNode.lastFrameNodeId, "node-a");

  const { projection, references, current } = scenario(["first_frame", "last_frame"]);
  const restored = await projection.read();
  projection.baseline = restored;
  projection.basis = current();
  const doc = structuredClone(restored);
  doc.nodes[0]!.data.settings = changeGenerationSettings(
    doc.nodes[0]!.data.settings!,
    frameSlotPatch("last", PINNED_FRAME_PREFIX + references[0]!.id, doc.nodes[0]!.data.settings!),
  );
  await projection.save(doc);
  const reopened = await projection.read();
  assert.equal(reopened.nodes[0]!.data.settings!.firstFrameReferenceId, undefined);
  assert.equal(reopened.nodes[0]!.data.settings!.lastFrameReferenceId, references[0]!.id);
  assert.equal(
    current().references.find((r) => r.id === references[0]!.id)?.role,
    "last_frame",
  );
});

test("F3: pasteFragment (paste & duplicate) remaps firstFrameReferenceId/lastFrameReferenceId and canvasRebase conflicts on concurrent slot edits", () => {
  const original = createNode("video", { x: 0, y: 0 }, {
    title: "shot",
    prompt: "@start @end",
    promptContent: [
      { type: "reference", binding: "asset", assetId: "a1", fingerprint: "fp1", referenceId: "r1", name: "start.png" },
      { type: "text", text: " " },
      { type: "reference", binding: "asset", assetId: "a2", fingerprint: "fp2", referenceId: "r2", name: "end.png" },
    ],
    settings: {
      ...generationDefaults("video"),
      videoMode: "first-last",
      firstFrameReferenceId: "r2",
      lastFrameReferenceId: "r1",
    },
  });
  const doc = { ...createDocument("copy-test"), nodes: [original] };
  const fragment = copySelection(doc, [original.id]);

  for (const mode of ["paste", "duplicate"] as const) {
    const pasted = pasteFragment(doc, fragment, { x: 60, y: 60 }, mode);
    assert.equal(pasted.ids.length, 1);
    const copied = pasted.document.nodes.find((n) => n.id === pasted.ids[0])!;
    const refs = (copied.data.promptContent ?? []).filter(
      (part): part is Extract<typeof part, { type: "reference" }> => part.type === "reference",
    );
    assert.equal(refs.length, 2);
    assert.notEqual(refs[0]!.referenceId, "r1");
    assert.notEqual(refs[1]!.referenceId, "r2");
    assert.equal(copied.data.settings!.firstFrameReferenceId, refs[1]!.referenceId);
    assert.equal(copied.data.settings!.lastFrameReferenceId, refs[0]!.referenceId);
    assert.equal(
      canvasReferenceRole(copied.data.settings, "image", {
        id: refs[1]!.referenceId,
        binding: "pinned",
        source: { assetId: "a2" },
      }),
      "first_frame",
    );
    assert.equal(
      canvasReferenceRole(copied.data.settings, "image", {
        id: refs[0]!.referenceId,
        binding: "pinned",
        source: { assetId: "a1" },
      }),
      "last_frame",
    );
  }

  const baseDoc = { ...createDocument("rebase-test"), nodes: [original] };
  const localDoc = structuredClone(baseDoc);
  localDoc.nodes[0]!.data.settings!.firstFrameNodeId = "node-1";
  delete localDoc.nodes[0]!.data.settings!.firstFrameReferenceId;
  const remoteDoc = structuredClone(baseDoc);
  remoteDoc.nodes[0]!.data.settings!.firstFrameReferenceId = "r1";
  const rebased = rebaseCanvasDocument(baseDoc, localDoc, remoteDoc);
  assert.equal(rebased.conflicts.length, 1);
  assert.ok(rebased.conflicts[0]!.groups.includes("video_references"));
});

test("F4: reference-mode round trip persists swapped pinned slots in project snapshot for a fresh client", async () => {
  const { projection, references, current } = scenario(["first_frame", "last_frame"]);
  const restored = await projection.read();
  projection.baseline = restored;
  projection.basis = current();

  const doc = structuredClone(restored);
  doc.nodes[0]!.data.settings = changeGenerationSettings(
    doc.nodes[0]!.data.settings!,
    swapFramePatch(doc.nodes[0]!.data.settings!),
  );
  await projection.save(structuredClone(doc));
  assert.equal(current().references[0]!.role, "last_frame");
  assert.equal(current().references[1]!.role, "first_frame");
  assert.equal(
    (current().generationSpecs[0] as Extract<GenerationSpec, { kind: "video" }>).parameters.frameSlots,
    undefined,
  );

  const refDoc = structuredClone(await projection.read());
  refDoc.nodes[0]!.data.settings!.videoMode = "reference";
  await projection.save(structuredClone(refDoc));
  assert.equal(current().references[0]!.role, "reference");
  assert.equal(current().references[1]!.role, "reference");
  assert.deepEqual(
    (current().generationSpecs[0] as Extract<GenerationSpec, { kind: "video" }>).parameters.frameSlots,
    { first: references[1]!.id, last: references[0]!.id },
  );

  const freshClient = new CreationClient(base.project.id);
  freshClient.install(structuredClone(current()));
  freshClient.view = async () => ({
    projectId: freshClient.id,
    clientId: crypto.randomUUID(),
    viewport: { x: 0, y: 0, zoom: 1 },
    selectedItemIds: [],
    activeEditorId: null,
    playheads: [],
    generationCounts: {},
  });
  const freshProjection = new CreationProjection(freshClient);
  const afterReloadInRefMode = await freshProjection.read();
  const reloadedSettings = afterReloadInRefMode.nodes[0]!.data.settings!;
  assert.equal(reloadedSettings.videoMode, "reference");
  assert.equal(reloadedSettings.firstFrameReferenceId, references[1]!.id);
  assert.equal(reloadedSettings.lastFrameReferenceId, references[0]!.id);

  const backDoc = structuredClone(afterReloadInRefMode);
  backDoc.nodes[0]!.data.settings = { ...reloadedSettings, videoMode: "first-last" };
  projection.baseline = afterReloadInRefMode;
  projection.basis = current();
  await projection.save(backDoc);
  assert.equal(current().references[0]!.role, "last_frame");
  assert.equal(current().references[1]!.role, "first_frame");
  assert.equal(
    (current().generationSpecs[0] as Extract<GenerationSpec, { kind: "video" }>).parameters.frameSlots,
    undefined,
  );
});

test("F4b: single explicit pinned slot survives reference-mode round trip in a fresh client without auto-filling the empty slot", async () => {
  const { projection, references, current } = scenario(["reference", "first_frame"]);
  const restored = await projection.read();
  projection.baseline = restored;
  projection.basis = current();
  assert.equal(restored.nodes[0]!.data.settings?.firstFrameReferenceId, references[1]!.id);
  assert.equal(restored.nodes[0]!.data.settings?.lastFrameReferenceId, undefined);

  const refDoc = structuredClone(restored);
  refDoc.nodes[0]!.data.settings!.videoMode = "reference";
  await projection.save(refDoc);
  assert.deepEqual(
    (current().generationSpecs[0] as Extract<GenerationSpec, { kind: "video" }>).parameters.frameSlots,
    { first: references[1]!.id },
  );

  const freshClient = new CreationClient(base.project.id);
  freshClient.install(structuredClone(current()));
  freshClient.view = async () => ({
    projectId: freshClient.id,
    clientId: crypto.randomUUID(),
    viewport: { x: 0, y: 0, zoom: 1 },
    selectedItemIds: [],
    activeEditorId: null,
    playheads: [],
    generationCounts: {},
  });
  const freshDoc = await new CreationProjection(freshClient).read();
  const updated = applyCommand(freshDoc, {
    type: "update-node",
    id: freshDoc.nodes[0]!.id,
    patch: {
      data: {
        settings: { ...freshDoc.nodes[0]!.data.settings!, videoMode: "first-last" },
      },
    },
  });
  assert.equal(updated.nodes[0]!.data.settings?.firstFrameReferenceId, references[1]!.id);
  assert.equal(updated.nodes[0]!.data.settings?.lastFrameReferenceId, undefined);
});
