import assert from "node:assert/strict";
import { type FakeDomNode, invokeReactProp, registerDramaHooks, withFakeDom } from "./dramaDom.ts";
import test from "node:test";
import React, { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { ProjectSnapshot } from "../../../apps/web/src/contracts/generated.ts";
import {
  detectUnrecoverablePipelineFailure,
  discoverDramaWorkflows,
  projectDramaDirectorBarAnchor,
  resolveMultiDramaDirectorBarLayout,
} from "../../../apps/web/src/features/drama/dramaWorkflowDiscovery.ts";

const hooks = registerDramaHooks();
const [{ DramaDirectorBar }, { I18nProvider }] = await Promise.all([
  import("../../../apps/web/src/features/drama/DramaDirectorBar.tsx"),
  import("../../../apps/web/src/i18n/I18nProvider.tsx"),
]);
hooks.deregister();

const PID = "10000000-0000-4000-8000-000000000001";
const ITEM_SUBJ = "10000000-0000-4000-8000-000000000011";
const ITEM_ANCHOR = "10000000-0000-4000-8000-000000000012";
const ITEM_S1_TXT = "10000000-0000-4000-8000-000000000021";
const ITEM_S1_IMG = "10000000-0000-4000-8000-000000000022";
const ITEM_S1_VID = "10000000-0000-4000-8000-000000000023";
const ITEM_S2_IMG = "10000000-0000-4000-8000-000000000032";
const ITEM_S2_VID = "10000000-0000-4000-8000-000000000033";
const ITEM_ROUGHCUT = "10000000-0000-4000-8000-000000000099";

function buildMockWorkbenchSnapshot(
  options: {
    workflowId?: string;
    title?: string;
    idPrefix?: string;
    visible?: boolean;
    anchorGenerated?: boolean;
    shot1FrameGenerated?: boolean;
    shot1FramePromptEdited?: boolean;
    shot1FrameRerolled?: boolean;
    shot1VideoGenerated?: boolean;
    shot2FrameGenerated?: boolean;
    shot2VideoGenerated?: boolean;
    shot2VideoPromptEdited?: boolean;
    withRoughCut?: boolean;
  } = {},
): ProjectSnapshot {
  const idOf = (id: string) => (options.idPrefix ? `${options.idPrefix}-${id}` : id);
  const entity = (id: string) => ({ id: idOf(id), projectId: PID, revision: 1 });
  const assets: unknown[] = [];
  const results: unknown[] = [];
  const jobs: unknown[] = [];
  const references: unknown[] = [];
  const generationSpecs: unknown[] = [];
  const canvasItems: unknown[] = [];
  const editorDocuments: unknown[] = [];

  function node(
    id: string,
    kind: string,
    title: string,
    x: number,
    y: number,
    tags: string[],
    binding: object,
    width = 352,
    height = 198,
  ) {
    canvasItems.push({
      ...entity(id),
      kind,
      title,
      position: { x, y },
      width,
      height,
      zIndex: 0,
      parentId: tags.some((tag) => tag.startsWith("drama-shot:")) ? idOf("group-scene-1") : null,
      visible: options.visible ?? true,
      locked: false,
      tags: [`drama:${options.workflowId ?? "wf0011223344"}`, "drama-aspect:9:16", ...tags],
      binding,
    });
  }

  function assetRef(id: string, fingerprint: string, kind = "image") {
    return {
      assetId: idOf(id),
      revision: 1,
      fingerprint: `sha256:${fingerprint.repeat(64)}`,
      kind,
    };
  }

  function generation(
    key: string,
    itemId: string,
    prompt: string,
    settings: {
      generated?: boolean;
      editedPrompt?: string;
      asset: ReturnType<typeof assetRef>;
      input?: { source: string; asset: ReturnType<typeof assetRef> };
    },
  ) {
    const { asset, input, generated, editedPrompt } = settings;
    const video = asset.kind === "video";
    const anchor = key === "anchor";
    const spec = {
      ...entity(`spec-${key}`),
      kind: asset.kind,
      purpose: "generation",
      modelConfigId: video ? "m-vid" : "m-img",
      prompt,
      parameters: anchor
        ? { aspectRatio: "16:9", preset: "three-view" }
        : video
          ? { videoMode: "first_frame", aspectRatio: "9:16", durationSeconds: 4 }
          : { aspectRatio: "9:16" },
      currentResultId: null,
    };
    const result = entity(`res-${key}`);
    const job = entity(`job-${key}`);
    generationSpecs.push({
      ...spec,
      prompt: editedPrompt ?? prompt,
      currentResultId: generated ? result.id : null,
    });
    const reference = entity(`ref-${key}-${video ? "img" : "anchor"}`);
    if (input) {
      references.push({
        ...reference,
        active: true,
        targetSpecId: spec.id,
        binding: "follow_current",
        role: video ? "first_frame" : "reference",
        order: 0,
        source: { id: idOf(input.source) },
      });
    }
    if (generated) {
      assets.push({
        id: asset.assetId,
        projectId: PID,
        revision: 1,
        kind: asset.kind,
        name: `${key.split("-")[0]}.${video ? "mp4" : "png"}`,
        fingerprint: asset.fingerprint,
        metadata: {
          mimeType: video ? "video/mp4" : "image/png",
          size: video ? 500 : 100,
          width: anchor ? 1024 : 1080,
          height: anchor ? 576 : 1920,
          durationSeconds: video ? 4 : null,
        },
        provenance: { source: "generated" },
      });
      results.push({ ...result, specId: spec.id, jobId: job.id, asset: { ...asset } });
      jobs.push({
        ...job,
        originItemId: idOf(itemId),
        status: "succeeded",
        adopted: true,
        inputFingerprint: `fp-${key}`,
        asset: { ...asset },
        inputSnapshot: {
          spec,
          model: { modelConfigId: spec.modelConfigId },
          references: input ? [{ referenceId: reference.id, asset: { ...input.asset } }] : [],
        },
      });
    }
    return { role: "generation", objectRef: { id: spec.id } };
  }

  function editor(id: string, kind: string, data: object, revision = 1) {
    editorDocuments.push({ ...entity(id), revision, kind, inputConnections: [], data });
    return { role: "editor", objectRef: { id: idOf(id), kind } };
  }

  const anchor = assetRef("a-anchor", "1");
  node(
    "item-overview",
    "text",
    `${options.title ?? "末班列车"} · 8 s`,
    0,
    0,
    ["drama-role:overview"],
    { role: "empty", manualText: "Overview" },
  );
  node(
    ITEM_SUBJ,
    "subject",
    "林夏",
    0,
    230,
    ["drama-asset:char_01", "drama-role:subject"],
    editor("doc-subj", "subject", {
      description: "女主角",
      category: "character",
      main: null,
      auxiliaries: [],
    }),
  );
  node(
    ITEM_ANCHOR,
    "image",
    "林夏 · 定妆设定图",
    384,
    230,
    ["drama-asset:char_01", "drama-role:character-anchor"],
    generation("anchor", ITEM_ANCHOR, "Character Erin turnaround", {
      generated: options.anchorGenerated,
      asset: anchor,
    }),
  );
  node(
    "group-scene-1",
    "group",
    "第一场 · 8 s",
    800,
    0,
    ["drama-scene:01", "drama-role:scene-group"],
    { role: "group" },
    1600,
    800,
  );

  for (const shot of [1, 2] as const) {
    const key = `s${shot}`;
    const x = shot === 1 ? 24 : 408;
    const frameId = shot === 1 ? ITEM_S1_IMG : ITEM_S2_IMG;
    const videoId = shot === 1 ? ITEM_S1_VID : ITEM_S2_VID;
    const originalFrame = shot === 1 ? assetRef("a-s1-img-v1", "2") : assetRef("a-s2-img", "5");
    const rerolled = shot === 1 && options.shot1FrameRerolled;
    const tags = [`drama-order:000${shot}`, `drama-shot:s01_sh00${shot}`, "drama-duration-ms:4000"];
    if (shot === 1) {
      node(ITEM_S1_TXT, "text", "01 · 4 s", x, 48, [...tags, "drama-role:shot-text"], {
        role: "empty",
        manualText: "Shot 1",
      });
    }
    node(
      frameId,
      "image",
      `0${shot} · 首帧`,
      x,
      270,
      [...tags, "drama-role:shot-image"],
      generation(`${key}-img`, frameId, `Shot ${shot} first frame`, {
        generated: rerolled || options[`shot${shot}FrameGenerated`],
        editedPrompt:
          shot === 1 && options.shot1FramePromptEdited
            ? "Shot 1 revised rainy close-up"
            : undefined,
        input: shot === 1 ? { source: ITEM_ANCHOR, asset: anchor } : undefined,
        asset: rerolled ? assetRef("a-s1-img-v2", "3") : originalFrame,
      }),
    );
    node(
      videoId,
      "video",
      `0${shot} · 视频 · 4 s`,
      x,
      492,
      [...tags, "drama-role:shot-video"],
      generation(`${key}-vid`, videoId, `Shot ${shot} motion`, {
        generated: options[`shot${shot}VideoGenerated`],
        editedPrompt:
          shot === 2 && options.shot2VideoPromptEdited ? "Shot 2 updated dramatic zoom" : undefined,
        input: { source: frameId, asset: originalFrame },
        asset: assetRef(`a-${key}-vid`, shot === 1 ? "4" : "6", "video"),
      }),
    );
  }

  if (options.withRoughCut) {
    node(
      ITEM_ROUGHCUT,
      "timeline",
      "短剧粗剪时间线",
      0,
      900,
      ["drama-role:rough-cut"],
      editor(
        "doc-rough-cut",
        "timeline",
        {
          fps: 24,
          width: 1080,
          height: 1920,
          tracks: [],
          importedAssets: [],
          fonts: [],
          overlays: [],
        },
        3,
      ),
      600,
      280,
    );
  }

  return {
    project: { id: PID, revision: 1, name: "Drama Test" },
    eventCursor: 20,
    assets,
    canvasItems,
    editorDocuments,
    generationSpecs,
    references,
    results,
    jobs,
  } as unknown as ProjectSnapshot;
}

type DirectorProps = React.ComponentProps<typeof DramaDirectorBar>;
type RequestBody = {
  type?: string;
  workflowId?: string;
  shotKeys?: string[];
  itemIds?: string[];
  clipItemId?: string;
  scope?: { itemIds?: string[] };
};

type ActivePipeline = NonNullable<DirectorProps["activePipeline"]>;
type Step = ActivePipeline["steps"][number];

function execution(
  executionId: string,
  status: ActivePipeline["status"],
  steps: (Pick<Step, "itemId" | "status"> & Partial<Step>)[],
): ActivePipeline {
  return {
    executionId,
    projectId: PID,
    scope: { kind: "selection", itemIds: steps.map((step) => step.itemId) },
    cachePolicy: "reuse",
    status,
    issue: null,
    steps: steps.map((step, index) => ({
      kind: "generation",
      upstreamItemIds: [],
      inputFingerprint: `fp${index + 1}`,
      jobId: null,
      assetId: null,
      issue: null,
      ...step,
    })),
  };
}

function plan(itemIds: string[] = [], projectId = PID) {
  return {
    projectId,
    cachePolicy: "reuse",
    steps: itemIds.map((itemId) => ({
      itemId,
      kind: "generation",
      upstreamItemIds: [],
      cached: false,
    })),
    topologicalOrder: itemIds,
    issues: [],
    plannedNewJobs: itemIds.length,
  };
}

function mountDirector(container: FakeDomNode) {
  const root = createRoot(container as unknown as Element);
  const all = (id: string) => container.queryAll((n) => n.getAttribute("data-testid") === id);
  const get = (id: string) => {
    const [node] = all(id);
    assert.ok(node, `Missing ${id}`);
    return node;
  };
  return {
    container,
    all,
    get,
    async render(snapshot: ProjectSnapshot, props: Partial<DirectorProps> = {}, waitMs = 0) {
      const bar = createElement(DramaDirectorBar, {
        projectId: snapshot.project.id,
        snapshot,
        liveNodes: [],
        selectedNodeIds: [],
        onRunSelectionPipeline: async () => {},
        onSelectAndFocus: () => {},
        onPersistCanvas: async () => true,
        onRefreshCanvasFromBackend: async () => {},
        onOpenTimelineEditor: async () => {},
        onNotify: () => {},
        ...props,
      });
      await act(async () => {
        root.render(createElement(I18nProvider, null, bar));
        if (waitMs) await new Promise((resolve) => setTimeout(resolve, waitMs));
      });
    },
    async click(id: string, waitMs = 0) {
      await act(async () => {
        await invokeReactProp(get(id), "onClick", {});
        if (waitMs) await new Promise((resolve) => setTimeout(resolve, waitMs));
      });
    },
    async unmount() {
      await act(async () => root.unmount());
    },
  };
}

async function withDirector(
  run: (bar: ReturnType<typeof mountDirector>) => Promise<void>,
  reply: (url: string, body: RequestBody) => object = () => plan(),
) {
  const original = globalThis.fetch;
  globalThis.fetch = async (input, init) =>
    Response.json(reply(String(input), JSON.parse(String(init?.body ?? "{}"))));
  try {
    await withFakeDom(async (container) => {
      const bar = mountDirector(container);
      try {
        await run(bar);
      } finally {
        await bar.unmount();
      }
    });
  } finally {
    globalThis.fetch = original;
  }
}

function mergeWorkflows(a: ProjectSnapshot, b: ProjectSnapshot): ProjectSnapshot {
  return {
    ...a,
    assets: [...a.assets, ...b.assets],
    canvasItems: [...a.canvasItems, ...b.canvasItems],
    editorDocuments: [...a.editorDocuments, ...b.editorDocuments],
    generationSpecs: [...a.generationSpecs, ...b.generationSpecs],
    references: [...a.references, ...b.references],
    results: [...a.results, ...b.results],
    jobs: [...a.jobs, ...b.jobs],
  };
}

const frameRerolled = {
  anchorGenerated: true,
  shot1FrameRerolled: true,
  shot1VideoGenerated: true,
  shot2FrameGenerated: true,
  shot2VideoGenerated: true,
};

const generated = {
  anchorGenerated: true,
  shot1FrameGenerated: true,
  shot1VideoGenerated: true,
  shot2FrameGenerated: true,
  shot2VideoGenerated: true,
};

test("DramaDirectorBar discovery recovers full workflow state from persisted ProjectSnapshot after reload", () => {
  const initial = buildMockWorkbenchSnapshot();
  const discovered = discoverDramaWorkflows(initial, [], [ITEM_S2_VID]);
  assert.equal(discovered.length, 1);

  const wf = discovered[0]!;
  assert.equal(wf.workflowId, "wf0011223344");
  assert.equal(wf.title, "末班列车");
  assert.equal(wf.aspectRatio, "9:16");
  assert.equal(wf.shots.length, 2);

  assert.equal(wf.anchorsTotal, 1);
  assert.equal(wf.anchorsReady, 0);
  assert.deepEqual(wf.stage1PendingAnchorIds, [ITEM_ANCHOR]);
  assert.deepEqual(wf.anchorFocusItemIds, [ITEM_SUBJ, ITEM_ANCHOR]);

  assert.equal(wf.firstFramesTotal, 2);
  assert.equal(wf.firstFramesReady, 0);
  assert.deepEqual(wf.stage2PendingFrameIds, [ITEM_ANCHOR, ITEM_S1_IMG, ITEM_S2_IMG]);

  assert.deepEqual(wf.selectedShotKeys, ["s01_sh002"]);
  assert.deepEqual(wf.stage3SelectedPendingIds, [ITEM_S2_IMG, ITEM_S2_VID]);
  assert.deepEqual(wf.stage3AllPendingIds, [
    ITEM_ANCHOR,
    ITEM_S1_IMG,
    ITEM_S1_VID,
    ITEM_S2_IMG,
    ITEM_S2_VID,
  ]);
  assert.equal(wf.roughCutTimeline, null);
});

test("A rerolled frame invalidates its video and a selected rerun skips the other shot", () => {
  const afterReroll = buildMockWorkbenchSnapshot({
    ...frameRerolled,
    withRoughCut: true,
  });

  const [wf] = discoverDramaWorkflows(afterReroll, [], []);
  assert.ok(wf);
  assert.deepEqual(wf.modifiedNodeIds, [ITEM_S1_VID]);
  assert.equal(wf.stage4ExpectedRunCount, 1);
  assert.deepEqual(wf.stage4PartialRerunScopeIds, [ITEM_S1_VID]);

  const bothModified = buildMockWorkbenchSnapshot({
    ...generated,
    shot1FramePromptEdited: true,
    shot2VideoPromptEdited: true,
  });
  const [wfSelected] = discoverDramaWorkflows(bothModified, [], [ITEM_S1_IMG]);
  assert.ok(wfSelected);
  assert.deepEqual(wfSelected.stage4PartialRerunScopeIds, [ITEM_S1_IMG, ITEM_S1_VID]);
  assert.equal(wfSelected.stage4PartialRerunScopeIds.includes(ITEM_S2_VID), false);
  assert.equal(wfSelected.stage4PartialRerunScopeIds.includes(ITEM_S2_IMG), false);
});

test("One director bar mounts, hides and reappears as the project changes", async () => {
  await withDirector(async ({ container, all, get, render }) => {
    const active = buildMockWorkbenchSnapshot();
    const bars = () =>
      container.queryAll((n) => (n.getAttribute("class") ?? "").includes("cw-drama-director"));
    const stages = ["drama-stage-1", "drama-stage-2", "drama-stage-3"];
    await render({ ...active, canvasItems: [] }, { snapshotVersion: 1 });
    assert.equal(bars().length, 0);

    await render(active, { snapshotVersion: 2 });
    for (const id of [...stages, "drama-direct-film-btn"]) {
      assert.equal(all(id).length, 1);
    }
    assert.ok(get("drama-direct-film-btn").getAttribute("class")?.includes("is-primary"));

    await render(buildMockWorkbenchSnapshot({ visible: false }), { snapshotVersion: 3 });
    assert.equal(bars().length, 0);
    await render(active, { snapshotVersion: 4 });
    assert.equal(stages.flatMap(all).length, 3);
  });
});

test("The latest workflow stays active across selections and save failures abort all three actions", async () => {
  const snapshot = mergeWorkflows(
    buildMockWorkbenchSnapshot({ ...frameRerolled, workflowId: "wf_alpha", title: "Alpha Drama" }),
    buildMockWorkbenchSnapshot({
      ...frameRerolled,
      workflowId: "wf_beta",
      title: "Beta Drama",
      idPrefix: "2",
    }),
  );
  let syncCalls = 0;
  let persistResult = false;
  const pipelineCalls: Array<{ ids: readonly string[]; policy?: string }> = [];
  const errors: string[] = [];
  await withDirector(
    async ({ render, container, click, get }) => {
      const select = (snapshotVersion: number, selectedNodeIds: string[]) =>
        render(snapshot, {
          snapshotVersion,
          selectedNodeIds,
          onRunSelectionPipeline: async (ids, policy) => {
            pipelineCalls.push({ ids, policy });
          },
          onPersistCanvas: async () => persistResult,
          onNotify: (msg, opts) => {
            if (opts?.error) errors.push(msg);
          },
        });
      for (const [index, ids] of [[], [ITEM_S1_VID], [ITEM_S1_IMG]].entries()) {
        await select(index + 1, ids);
        assert.equal(get("drama-director-bar").getAttribute("data-workflow-id"), "wf_beta");
        assert.equal(container.queryAll((n) => n.tagName === "SELECT").length, 0);
      }
      await click("drama-director-more-btn");
      await click("drama-sync-animatic");
      await click("drama-wave-4");
      await click("drama-stage-4");
      assert.equal(syncCalls, 0);
      assert.equal(pipelineCalls.length, 0);
      assert.equal(errors.length, 3);

      const betaVideo = `2-${ITEM_S1_VID}`;
      await select(4, [betaVideo]);
      persistResult = true;
      await click("drama-stage-4");
      assert.deepEqual(pipelineCalls, [{ ids: [betaVideo], policy: "reuse" }]);
    },
    (url, body) => {
      if (url.endsWith("/queries") && body.type === "pipeline.plan") {
        return plan(body.scope?.itemIds);
      }
      syncCalls++;
      return { status: "noop" };
    },
  );
});

test("A stale subject revision focuses its shot without starting jobs until Stage 3 expands it", async () => {
  const pid = "aaaaaaaa-1111-4222-8333-bbbbbbbbbbbb";
  const subjDocId = "cccccccc-1111-4222-8333-dddddddddddd";
  const subjItemId = "eeeeeeee-1111-4222-8333-ffffffffffff";
  const img1Id = "12121212-1111-4222-8333-111111111111";
  const spec1Id = "23232323-1111-4222-8333-222222222222";
  const vid1Id = "34343434-1111-4222-8333-333333333333";
  const assetImgId = "45454545-1111-4222-8333-444444444444";

  const image = {
    assetId: assetImgId,
    revision: 1,
    fingerprint: `sha256:${"e".repeat(64)}`,
    kind: "image" as const,
  };
  const progressiveSnap = {
    project: { id: pid, revision: 3, name: "Progressive Test" },
    eventCursor: 5,
    assets: [
      {
        id: assetImgId,
        projectId: pid,
        revision: 1,
        kind: "image" as const,
        name: "f1.png",
        fingerprint: `sha256:${"e".repeat(64)}`,
        metadata: { mimeType: "image/png", size: 120, width: 720, height: 1280 },
        provenance: { source: "upload" as const },
      },
    ],
    editorDocuments: [
      {
        id: subjDocId,
        projectId: pid,
        revision: 2,
        kind: "subject" as const,
        inputConnections: [],
        data: {
          description: "林恩新换装",
          category: "character",
          main: image,
          auxiliaries: [],
        },
      },
    ],
    canvasItems: [
      {
        id: subjItemId,
        projectId: pid,
        revision: 1,
        kind: "subject" as const,
        title: "林恩",
        position: { x: 0, y: 0 },
        width: 320,
        height: 180,
        visible: true,
        locked: false,
        tags: ["drama:wf_prog", "drama-asset:char_01", "drama-role:subject"],
        binding: {
          role: "editor" as const,
          objectRef: {
            objectType: "editor_document" as const,
            id: subjDocId,
            kind: "subject" as const,
          },
        },
      },
      {
        id: img1Id,
        projectId: pid,
        revision: 1,
        kind: "image" as const,
        title: "1-1-01 · 首帧 · 2 s",
        position: { x: 400, y: 0 },
        width: 320,
        height: 180,
        visible: true,
        locked: false,
        tags: [
          "drama:wf_prog",
          "drama-aspect:9:16",
          "drama-order:0001",
          "drama-shot:1-1-01",
          "drama-duration-ms:2000",
          "drama-clip-duration-ms:4000",
          "drama-progressive:1",
          "drama-pinned-rev:char_01@1",
          "drama-role:shot-image",
        ],
        binding: {
          role: "generation" as const,
          objectRef: {
            objectType: "generation_spec" as const,
            id: spec1Id,
          },
          materialOverride: image,
        },
      },
    ],
    generationSpecs: [
      {
        id: spec1Id,
        projectId: pid,
        revision: 1,
        kind: "image" as const,
        purpose: "generation" as const,
        modelConfigId: null,
        prompt: "首帧",
        parameters: { aspectRatio: "9:16" },
        currentResultId: null,
      },
    ],
    references: [],
    results: [],
    jobs: [],
  } as unknown as ProjectSnapshot;

  const discovered = discoverDramaWorkflows(progressiveSnap, [], []);
  assert.equal(discovered.length, 1);
  assert.equal(discovered[0]!.isProgressive, true);
  assert.equal(discovered[0]!.videosTotal, 1);
  assert.deepEqual(discovered[0]!.unexpandedShotKeys, ["1-1-01"]);
  assert.equal(discovered[0]!.staleShotCount, 1);
  assert.deepEqual(discovered[0]!.staleShotItemIds, [img1Id]);

  let expandCalls = 0;
  const focusedSets: string[][] = [];
  const pipelineRuns: string[][] = [];
  await withDirector(
    async ({ render, click }) => {
      await render(progressiveSnap, {
        onRunSelectionPipeline: async (ids) => {
          pipelineRuns.push([...ids]);
        },
        onSelectAndFocus: (ids) => focusedSets.push([...ids]),
      });
      await click("drama-stale-pill");
      assert.deepEqual(focusedSets, [[img1Id]]);
      assert.equal(pipelineRuns.length, 0);
      await click("drama-stage-3");
      assert.equal(expandCalls, 1);
      assert.deepEqual(pipelineRuns, [[vid1Id]]);
    },
    (url) => {
      if (!url.endsWith("/storyboard/expand-shots")) return plan([], pid);
      expandCalls++;
      return {
        status: "applied",
        projectId: pid,
        workflowId: "wf_prog",
        eventCursor: 6,
        createdVideoCount: 1,
        createdAudioCount: 0,
        createdVideoItemIds: [vid1Id],
        createdAudioItemIds: [],
        targetItemIds: [vid1Id],
      };
    },
  );
});

test("Stage 3 normalizes only the shot switched to frameless video", async () => {
  const wbSnap = buildMockWorkbenchSnapshot({
    workflowId: "wf_muse_norm",
    anchorGenerated: true,
    shot1FrameGenerated: true,
    shot2FrameGenerated: true,
  });
  const liveNodes = [
    {
      id: ITEM_S1_VID,
      type: "video",
      position: { x: 0, y: 0 },
      data: {
        kind: "video",
        title: "01 视频",
        settings: {
          mode: "video",
          model: "Meta: Muse Video 2",
          modelConfigId: "m-muse-vid",
          videoMode: "reference",
          aspectRatio: "9:16",
          durationSeconds: 5,
        },
      },
    },
  ];

  const expandBodies: RequestBody[] = [];
  const pipelineRuns: string[][] = [];
  await withDirector(
    async ({ render, click }) => {
      await render(wbSnap, {
        liveNodes: liveNodes as never,
        onRunSelectionPipeline: async (ids) => {
          pipelineRuns.push([...ids]);
        },
      });
      await click("drama-stage-3");
      assert.equal(expandBodies.length, 1);
      assert.deepEqual(expandBodies[0]!.shotKeys, ["s01_sh001"]);
      assert.deepEqual(pipelineRuns, [[ITEM_S1_VID, ITEM_S2_VID]]);
    },
    (url, body) => {
      if (!url.endsWith("/storyboard/expand-shots")) return plan();
      expandBodies.push(body);
      return {
        status: "applied",
        projectId: PID,
        workflowId: "wf_muse_norm",
        eventCursor: 9,
        createdVideoCount: 0,
        createdAudioCount: 0,
        createdVideoItemIds: [],
        createdAudioItemIds: [],
        targetItemIds: [ITEM_S1_VID],
      };
    },
  );
});

test("Stage 1 reports missing models, binds a configured model and shows live progress", async () => {
  const baseSnap = buildMockWorkbenchSnapshot({
    workflowId: "wf_null_models",
    title: "Null Model Healing",
    anchorGenerated: false,
  });
  const nullModelSnap: ProjectSnapshot = {
    ...baseSnap,
    generationSpecs: baseSnap.generationSpecs.map((sp) =>
      sp.id === "spec-anchor" ? { ...sp, modelConfigId: null } : sp,
    ),
  };

  const bindCalls: RequestBody[] = [];
  const pipelineRuns: string[][] = [];
  const errors: string[] = [];
  let missing = true;
  await withDirector(
    async ({ render, all, get, click }) => {
      const props: Partial<DirectorProps> = {
        onRunSelectionPipeline: async (ids) => {
          pipelineRuns.push([...ids]);
        },
        onNotify: (msg, opts) => {
          if (opts?.error) errors.push(msg);
        },
      };
      await render(nullModelSnap, props);
      const primary = get("drama-direct-film-btn");
      assert.match(primary.textContent, /▶/);
      assert.ok(primary.getAttribute("class")?.includes("is-primary"));
      assert.match(get("drama-stage-1").textContent, /0\/1/);
      assert.equal(all("drama-wave-4").length, 1);
      assert.equal(all("drama-sync-animatic").length, 0);

      await click("drama-stage-1");
      assert.equal(bindCalls.length, 1);
      assert.deepEqual(bindCalls[0]!.itemIds, [ITEM_ANCHOR]);
      assert.equal(pipelineRuns.length, 0);
      assert.ok(errors.length > 0);

      missing = false;
      await click("drama-stage-1");
      assert.equal(bindCalls.length, 2);
      assert.deepEqual(pipelineRuns, [[ITEM_ANCHOR]]);

      await render(nullModelSnap, {
        ...props,
        activePipeline: execution("exec-1", "running", [
          { itemId: ITEM_ANCHOR, status: "running" },
        ]),
      });
      assert.match(get("drama-stage-1").textContent, /0\/1/);
    },
    (url, body) => {
      if (!url.endsWith("/storyboard/bind-models")) return plan();
      bindCalls.push(body);
      return {
        status: missing ? "noop" : "applied",
        projectId: PID,
        workflowId: "wf_null_models",
        eventCursor: missing ? 4 : 5,
        updatedSpecCount: missing ? 0 : 1,
        updatedSpecIds: missing ? [] : ["spec-anchor"],
        missingModelKinds: missing ? ["image"] : [],
      };
    },
  );
});

test("Direct Film tracks its own pipeline, supports pause and resume, and publishes without moving a panned viewport", async () => {
  const expandCalls: unknown[] = [];
  const bindCalls: unknown[] = [];
  const renderCutCalls: unknown[] = [];
  const pipelineRuns: string[][] = [];
  const controlCalls: Array<{ id: string; action: string }> = [];
  const refreshFocusCalls: Array<string | undefined> = [];
  const focusedSelections: string[][] = [];

  const finalCutNodeId = "10000000-0000-4000-8000-0000000000f4";
  const allGenIds = [ITEM_ANCHOR, ITEM_S1_IMG, ITEM_S2_IMG, ITEM_S1_VID, ITEM_S2_VID];

  const baseSnap = buildMockWorkbenchSnapshot({ withRoughCut: true });
  const snapWithRenderedCut = buildMockWorkbenchSnapshot({ ...generated, withRoughCut: true });
  const tlDoc = snapWithRenderedCut.editorDocuments.find((d) => d.kind === "timeline")!;
  (snapWithRenderedCut.assets as unknown[]).push({
    id: "asset-final-mp4",
    projectId: PID,
    revision: 1,
    kind: "video",
    name: "final.mp4",
    fingerprint: `sha256:${"9".repeat(64)}`,
    metadata: {
      mimeType: "video/mp4",
      size: 2048,
      width: 1080,
      height: 1920,
      durationSeconds: 12.5,
    },
    provenance: {
      source: "rendered",
      sourceItemId: ITEM_ROUGHCUT,
      editorDocumentId: tlDoc.id,
    },
  });
  (snapWithRenderedCut.canvasItems as unknown[]).push({
    id: finalCutNodeId,
    projectId: PID,
    revision: 1,
    kind: "video",
    title: "Field Notes · Final Cut",
    position: { x: 2200, y: 120 },
    width: 248,
    height: 344,
    zIndex: 0,
    locked: false,
    visible: true,
    parentId: null,
    tags: [],
    binding: {
      role: "material",
      objectRef: {
        assetId: "asset-final-mp4",
        revision: 1,
        fingerprint: `sha256:${"9".repeat(64)}`,
        kind: "video",
      },
    },
    editors: [],
  });

  await withDirector(
    async ({ render, click, get }) => {
      const renderBar = (
        snapshot: ProjectSnapshot,
        activePipeline: ActivePipeline | null = null,
        viewportMoving = false,
        waitMs = 0,
      ) =>
        render(
          snapshot,
          {
            snapshotVersion: 1,
            viewportMoving,
            activePipeline,
            onRunSelectionPipeline: async (ids, _policy, onAccepted) => {
              pipelineRuns.push([...ids]);
              onAccepted?.("exec-auto-1");
            },
            onControlPipeline: async (id, action) => {
              controlCalls.push({ id, action });
              return true;
            },
            onSelectAndFocus: (ids) => {
              focusedSelections.push([...ids]);
            },
            onRefreshCanvasFromBackend: async (focusId) => {
              refreshFocusCalls.push(focusId);
            },
          },
          waitMs,
        );

      await renderBar(baseSnap);
      await click("drama-focus-batch-btn");
      assert.equal(focusedSelections.length, 1);
      assert.ok(focusedSelections[0]!.includes(ITEM_ANCHOR));
      focusedSelections.length = 0;
      await click("drama-direct-film-btn");
      assert.equal(expandCalls.length, 1);
      assert.equal(bindCalls.length, 1);
      assert.deepEqual(pipelineRuns, [allGenIds]);

      const pipeline = (
        status: ActivePipeline["status"],
        states: Step["status"] | Step["status"][],
        id = "exec-auto-1",
      ) =>
        execution(
          id,
          status,
          allGenIds.map((itemId, index) => ({
            itemId,
            status: Array.isArray(states) ? states[index]! : states,
          })),
        );
      await renderBar(baseSnap, pipeline("succeeded", "succeeded", "prior-run"));
      assert.equal(renderCutCalls.length, 0);

      const running = pipeline("running", ["succeeded", "cached", "running", "pending", "pending"]);
      await renderBar(baseSnap, running, true);
      assert.match(get("drama-autopilot-running-status").textContent, /2\/5/);
      await click("drama-pause-autopilot-btn");
      assert.deepEqual(controlCalls, [{ id: "exec-auto-1", action: "pause" }]);

      await renderBar(baseSnap, pipeline("paused", "pending"));
      await click("drama-resume-autopilot-btn");
      assert.deepEqual(controlCalls[1], { id: "exec-auto-1", action: "resume" });
      await renderBar(baseSnap, pipeline("running", "running"), true);

      refreshFocusCalls.length = 0;
      await renderBar(snapWithRenderedCut, pipeline("succeeded", "succeeded"), false, 40);
      assert.equal(renderCutCalls.length, 1);
      assert.ok(refreshFocusCalls.includes(undefined));
      await click("drama-locate-final-cut");
      assert.deepEqual(focusedSelections, [[finalCutNodeId]]);
      await click("drama-update-final-cut", 30);
      assert.equal(renderCutCalls.length, 2);
    },
    (url, body) => {
      if (url.endsWith("/storyboard/expand-shots")) {
        expandCalls.push(body);
        return {
          status: "applied",
          projectId: PID,
          workflowId: "wf0011223344",
          eventCursor: 30,
          createdVideoCount: 0,
          createdAudioCount: 0,
          createdVideoItemIds: [],
          createdAudioItemIds: [],
          targetItemIds: [ITEM_S1_VID, ITEM_S2_VID],
          allGenerationItemIds: allGenIds,
          timelineItemId: ITEM_ROUGHCUT,
          finalCutItemId: finalCutNodeId,
        };
      }
      if (url.endsWith("/storyboard/bind-models")) {
        bindCalls.push(body);
        return {
          status: "noop",
          projectId: PID,
          workflowId: "wf0011223344",
          eventCursor: 30,
          updatedSpecCount: 0,
          updatedSpecIds: [],
          missingModelKinds: [],
        };
      }
      if (url.endsWith("/storyboard/render-cut")) {
        renderCutCalls.push(body);
        return {
          status: "applied",
          projectId: PID,
          workflowId: "wf0011223344",
          eventCursor: 45,
          timelineItemId: ITEM_ROUGHCUT,
          timelineEditorId: "doc-rough-cut",
          finalCutItemId: finalCutNodeId,
          finalCutAssetId: "asset-final-mp4",
          title: "Field Notes · Final Cut",
          aspectRatio: "9:16",
          width: 1080,
          height: 1920,
          fps: 24,
          durationSeconds: 12.5,
          visualClipCount: 2,
          videoClipCount: 2,
          animaticImageClipCount: 0,
          audioClipCount: 0,
          subtitleBurnedCount: 2,
          readbackVerification: {
            passed: true,
            stage: "final_cut_render",
            checkedCounts: { visualClips: 2 },
            discrepancies: [],
            summary: "Final cut readback verified",
          },
        };
      }

      if (url.endsWith("/queries") && body.type === "pipeline.plan")
        return plan(body.scope?.itemIds);
      return {};
    },
  );
});

test("Direct video skips the frame stage and shows progress within each wave", async () => {
  const baseSnap = buildMockWorkbenchSnapshot({ withRoughCut: true });
  const s1VidItem = baseSnap.canvasItems.find((it) => it.id === ITEM_S1_VID)!;
  const s2VidItem = baseSnap.canvasItems.find((it) => it.id === ITEM_S2_VID)!;
  const s1VidSpecId = s1VidItem.binding.role === "generation" ? s1VidItem.binding.objectRef.id : "";
  const s2VidSpecId = s2VidItem.binding.role === "generation" ? s2VidItem.binding.objectRef.id : "";

  const directSnap = {
    ...baseSnap,
    canvasItems: baseSnap.canvasItems
      .filter((it) => it.id !== ITEM_S1_IMG && it.id !== ITEM_S2_IMG && it.id !== ITEM_SUBJ)
      .map((it) =>
        it.id === ITEM_S1_VID || it.id === ITEM_S2_VID
          ? { ...it, tags: [...it.tags, "drama-direct-video:1"] }
          : it,
      ),
    references: [
      {
        id: "40000000-0000-4000-8000-000000000091",
        projectId: PID,
        targetSpecId: s1VidSpecId,
        role: "reference",
        order: 0,
        active: true,
        binding: "follow_current",
        source: { objectType: "canvas_item", id: ITEM_ANCHOR },
      },
      {
        id: "40000000-0000-4000-8000-000000000092",
        projectId: PID,
        targetSpecId: s2VidSpecId,
        role: "reference",
        order: 0,
        active: true,
        binding: "follow_current",
        source: { objectType: "canvas_item", id: ITEM_ANCHOR },
      },
    ],
  } as unknown as ProjectSnapshot;

  const discovered = discoverDramaWorkflows(directSnap);
  assert.equal(discovered.length, 1);
  assert.equal(discovered[0]!.firstFramesTotal, 0);
  assert.equal(discovered[0]!.anchorsTotal, 1);
  assert.equal(discovered[0]!.videosTotal, 2);
  assert.deepEqual(discovered[0]!.allPendingGenerationIds, [ITEM_ANCHOR, ITEM_S1_VID, ITEM_S2_VID]);

  await withDirector(
    async ({ render, all, get }) => {
      const running = (anchor: Step["status"], first: Step["status"], second: Step["status"]) =>
        render(directSnap, {
          activePipeline: execution("exec-direct-1", "running", [
            { itemId: ITEM_ANCHOR, status: anchor },
            { itemId: ITEM_S1_VID, status: first },
            { itemId: ITEM_S2_VID, status: second },
          ]),
        });
      await render(directSnap, { activePipeline: null });
      assert.equal(all("drama-stage-2").length, 0);
      assert.match(get("drama-stage-1").textContent, /①.*0\/1/);
      assert.match(get("drama-stage-3").textContent, /②.*0\/2/);
      assert.match(get("drama-wave-4").textContent, /③/);

      await running("running", "pending", "pending");
      assert.match(get("drama-stage-1").textContent, /0\/1/);
      assert.doesNotMatch(get("drama-stage-1").textContent, /0\/3/);
      await running("succeeded", "succeeded", "running");
      assert.match(get("drama-stage-3").textContent, /1\/2/);
      assert.doesNotMatch(get("drama-stage-3").textContent, /2\/3/);
    },
    () => ({ ...plan(), plannedNewJobs: 1, cachedCount: 0 }),
  );
});

test("DramaDirectorBar world-bounds centering, 40% bird's-eye zoom clamp, multi-batch bars, stage title preservation, and zero internal title tooltips", async () => {
  const boundsA = {
    minX: 1000,
    minY: 200,
    maxX: 3000,
    maxY: 1000,
    width: 2000,
    height: 800,
    centerX: 2000,
  };
  const proj40 = projectDramaDirectorBarAnchor(
    boundsA,
    { x: -160, y: 120, zoom: 0.4 },
    { width: 1600, height: 900 },
  );
  assert.equal(proj40.visible, true);
  assert.equal(proj40.screenCenterX, 640);
  assert.equal(proj40.visualScale >= 0.88, true);

  const projTooTiny = projectDramaDirectorBarAnchor(
    boundsA,
    { x: 0, y: 0, zoom: 0.12 },
    { width: 1600, height: 900 },
  );
  assert.equal(projTooTiny.visible, false);

  const projOffscreen = projectDramaDirectorBarAnchor(
    boundsA,
    { x: -5000, y: 0, zoom: 0.5 },
    { width: 1600, height: 900 },
  );
  assert.equal(projOffscreen.visible, false);

  await withDirector(
    async ({ render, all, container }) => {
      const snapAlpha = buildMockWorkbenchSnapshot({
        workflowId: "wf_alpha",
        title: "第一部短剧",
        idPrefix: "a",
        withRoughCut: true,
      });
      const snapBeta = buildMockWorkbenchSnapshot({
        workflowId: "wf_beta",
        title: "海岛观测日记",
        idPrefix: "b",
        withRoughCut: true,
      });
      const shiftedBetaItems = snapBeta.canvasItems.map((it) =>
        it.parentId
          ? it
          : {
              ...it,
              position: { x: it.position.x + 2600, y: it.position.y },
            },
      );

      const snapshot = mergeWorkflows(snapAlpha, { ...snapBeta, canvasItems: shiftedBetaItems });
      const betaAnchorId = `b-${ITEM_ANCHOR}`;
      const betaVidId = `b-${ITEM_S1_VID}`;
      await render(snapshot, {
        viewport: {
          x: 120,
          y: 160,
          zoom: 0.4,
        },
        regionSize: {
          width: 2400,
          height: 1200,
        },
        activePipeline: execution("exec-beta-run", "running", [
          { itemId: betaAnchorId, status: "running", jobId: "j1" },
          { itemId: betaVidId, status: "pending", upstreamItemIds: [betaAnchorId] },
        ]),
      });
      const bars = all("drama-director-bar");
      assert.equal(bars.length, 2);
      const wfIds = bars.map((b) => b.getAttribute("data-workflow-id")).sort();
      assert.deepEqual(wfIds, ["wf_alpha", "wf_beta"]);
      const left0 = bars[0]!.style.left;
      const left1 = bars[1]!.style.left;
      assert.ok(left0 && left0.endsWith("px"));
      assert.ok(left1 && left1.endsWith("px"));
      assert.notEqual(left0, left1);

      const allButtons = container.queryAll((n) => n.tagName === "BUTTON");
      assert.ok(allButtons.length >= 6);
      for (const btn of allButtons) {
        assert.equal(btn.getAttribute("title"), null);
      }

      const stageButtons = container.queryAll((n) => {
        const tid = n.getAttribute("data-testid") ?? "";
        return tid === "drama-stage-1" || tid === "drama-stage-2" || tid === "drama-stage-3";
      });
      assert.ok(stageButtons.length >= 4);
      for (const btn of stageButtons) {
        assert.equal(btn.textContent.includes("生成中"), false);
        assert.equal(btn.textContent.includes("Generating"), false);
      }
    },
    () => ({ ...plan(), plannedNewJobs: 1, cachedCount: 0 }),
  );
});

test("DramaDirectorBar circuit breaker auto-pauses immediately on 402/401/geo_restricted and renders paused resume state", async () => {
  const snap = buildMockWorkbenchSnapshot({
    workflowId: "wf_cb",
    title: "海岛观测日记",
    withRoughCut: true,
  });

  for (const [jobId, code, message, expected] of [
    [
      "j-402",
      "provider_error",
      "OpenRouter HTTP 402: Insufficient credits or quota exceeded",
      "quota",
    ],
    ["j-401", "authentication_failed", "HTTP 401 Invalid API Key", "authentication"],
    ["j-geo", "geo_restricted", "This model is not available in your region", "geo_restricted"],
  ] as const) {
    const failure = detectUnrecoverablePipelineFailure(
      {
        status: "running",
        steps: [{ itemId: ITEM_ANCHOR, status: "failed", jobId, issue: { code, message } }],
        issue: null,
      },
      snap,
    );
    assert.equal(failure?.kind, expected);
  }

  const controlCalls: Array<{ id: string; action: string }> = [];
  const notices: string[] = [];
  await withDirector(async ({ render, all, get, click }) => {
    const renderWithPipeline = (status: "running" | "paused", other = ITEM_S1_IMG) =>
      render(snap, {
        activePipeline: execution("exec-quota-402", status, [
          {
            itemId: ITEM_ANCHOR,
            status: "failed",
            jobId: "j-402",
            issue: {
              code: "insufficient_quota",
              message: "OpenRouter HTTP 402: Insufficient credits",
            },
          },
          { itemId: other, status: "pending", upstreamItemIds: [ITEM_ANCHOR] },
        ]),
        onControlPipeline: async (id, action) => {
          controlCalls.push({ id, action });
          return true;
        },
        onNotify: (msg) => notices.push(msg),
      });

    await renderWithPipeline("running", "other-workflow-item");
    assert.equal(controlCalls.length, 0);
    assert.equal(notices.length, 0);
    await renderWithPipeline("running");
    assert.deepEqual(controlCalls, [{ id: "exec-quota-402", action: "pause" }]);
    assert.equal(notices.length, 1);

    await renderWithPipeline("paused");
    assert.equal(all("drama-autopilot-running-status").length, 0);
    assert.match(get("drama-paused-status-pill").textContent, /已暂停|Paused/);
    await click("drama-resume-autopilot-btn");
    assert.deepEqual(controlCalls[1], {
      id: "exec-quota-402",
      action: "retry",
    });
  });
});

test("Multi-DramaDirectorBar screen-space collision avoidance guarantees 0 px 2D overlap at 30% zoom across adjacent batches", () => {
  const viewport = { x: -1950, y: 180, zoom: 0.3 };
  const region = { width: 1440, height: 900 };

  for (const [label, gapPx] of [
    ["legacy tight 328px gap", 328],
    ["new >=1100px cluster gap (1200px)", 1200],
  ] as const) {
    const b1MinX = 7493;
    const b1MaxX = 9237;
    const b2MinX = b1MaxX + gapPx;
    const b2MaxX = b2MinX + 1744;
    const makeBounds = (minX: number, maxX: number, minY: number, maxY: number) => ({
      minX,
      maxX,
      minY,
      maxY,
      width: maxX - minX,
      height: maxY - minY,
      centerX: (minX + maxX) / 2,
    });
    const entries = [
      {
        workflowId: "b396370fbb6f",
        worldBounds: makeBounds(b1MinX, b1MaxX, 120, 1680),
        unscaledWidthPx: 820,
        unscaledHeightPx: 48,
        collapsed: false,
      },
      {
        workflowId: "353bfb76dbc1",
        worldBounds: makeBounds(b2MinX, b2MaxX, 120, 1680),
        unscaledWidthPx: 820,
        unscaledHeightPx: 48,
        collapsed: false,
      },
    ];
    const layout = resolveMultiDramaDirectorBarLayout(entries, viewport, region);
    const l1 = layout["b396370fbb6f"]!;
    const l2 = layout["353bfb76dbc1"]!;
    assert.ok(l1 && l2 && l1.visible && l2.visible, `Missing layout entries for ${label}`);

    const rectOf = (entry: typeof l1, rawW: number, rawH: number) => {
      const w = rawW * entry.visualScale;
      const h = rawH * entry.visualScale;
      return {
        left: entry.screenCenterX - w / 2,
        right: entry.screenCenterX + w / 2,
        bottom: entry.screenAnchorBottomY,
        top: entry.screenAnchorBottomY - h,
      };
    };
    const r1 = rectOf(l1, 820, 48);
    const r2 = rectOf(l2, 820, 48);
    const overlapX = Math.max(0, Math.min(r1.right, r2.right) - Math.max(r1.left, r2.left));
    const overlapY = Math.max(0, Math.min(r1.bottom, r2.bottom) - Math.max(r1.top, r2.top));
    assert.equal(
      overlapX > 0 && overlapY > 0,
      false,
      `Expected 0 px 2D bar overlap for ${label}, got overlapX=${overlapX}, overlapY=${overlapY}`,
    );
  }
});

test("DramaDirectorBar exposes packed multi-shot sub-shot pill and 1-click Unpack Clip button calling /storyboard/unpack-clip", async () => {
  const baseSnap = buildMockWorkbenchSnapshot({
    anchorGenerated: true,
    shot1VideoGenerated: false,
  });
  const packedSnapshot: ProjectSnapshot = {
    ...baseSnap,
    canvasItems: baseSnap.canvasItems.map((item) =>
      item.id === ITEM_S1_VID
        ? {
            ...item,
            tags: [
              ...(item.tags ?? []),
              "drama-packed:1",
              "drama-subshots:s01_sh001,s01_sh001b,s01_sh001c",
              "drama-subshot-nums:1-1-01,1-1-02,1-1-03",
            ],
          }
        : item,
    ),
  };

  const unpackRequests: RequestBody[] = [];
  const refreshedCursors: Array<number | undefined> = [];
  const notifications: string[] = [];

  await withDirector(
    async ({ render, get, click }) => {
      await render(packedSnapshot, {
        selectedNodeIds: [ITEM_S1_VID],
        viewport: { x: 0, y: 0, zoom: 0.8 },
        onRefreshCanvasFromBackend: async (_focusId, cursor) => {
          refreshedCursors.push(cursor);
        },
        onNotify: (msg) => notifications.push(msg),
      });
      assert.match(get("drama-packed-subshots-pill").textContent, /3/);
      await click("drama-unpack-clip-btn", 30);
      assert.equal(unpackRequests.length, 1);
      assert.equal(unpackRequests[0]?.clipItemId, ITEM_S1_VID);
      assert.equal(unpackRequests[0]?.workflowId, "wf0011223344");
      assert.deepEqual(refreshedCursors, [42]);
      assert.equal(notifications.length, 1);
      assert.match(notifications[0]!, /3/);
    },
    (url, body) => {
      if (url.endsWith("/api/session")) return { sessionToken: "tok" };
      if (!url.includes("/storyboard/unpack-clip")) return plan();
      unpackRequests.push(body);
      return {
        status: "applied",
        projectId: PID,
        workflowId: "wf0011223344",
        sourceClipItemId: ITEM_S1_VID,
        eventCursor: 42,
        unpackedCount: 3,
        createdItemIds: [
          "10000000-0000-4000-8000-000000000201",
          "10000000-0000-4000-8000-000000000202",
          "10000000-0000-4000-8000-000000000203",
        ],
        createdShotKeys: ["s01_sh001", "s01_sh001b", "s01_sh001c"],
      };
    },
  );
});
