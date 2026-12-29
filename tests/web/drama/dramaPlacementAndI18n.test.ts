import assert from "node:assert/strict";
import test from "node:test";
import type { ProjectSnapshot } from "../../../apps/web/src/contracts/generated.ts";
import {
  dramaStoryboardPaths,
  unpackStoryboardClip,
} from "../../../apps/web/src/features/drama/dramaApi.ts";
import { partitionStoryboardAssets } from "../../../apps/web/src/features/drama/dramaPresets.ts";
import { discoverDramaWorkflows } from "../../../apps/web/src/features/drama/dramaWorkflowDiscovery.ts";
import { drama as enDrama } from "../../../apps/web/src/i18n/messages/en-US/drama.ts";
import { drama as zhDrama } from "../../../apps/web/src/i18n/messages/zh-CN/drama.ts";

test("zh-CN and en-US drama message catalogs have identical keys and zero Chinese leakage in en-US", () => {
  const zhKeys = Object.keys(zhDrama).sort();
  const enKeys = Object.keys(enDrama).sort();
  assert.deepEqual(zhKeys, enKeys);

  const cjk = /[\u3400-\u9fff]/;
  for (const key of enKeys as Array<keyof typeof enDrama>) {
    const enValue = enDrama[key];
    assert.equal(typeof enValue, "string");
    assert.equal(
      cjk.test(enValue),
      false,
      `en-US key "${key}" leaked CJK text: ${enValue}`,
    );
    if (key !== "drama.style.preset.custom.prompt") {
      assert.ok(enValue.length > 0, `en-US key "${key}" must not be empty`);
      assert.ok(
        zhDrama[key].length > 0,
        `zh-CN key "${key}" must not be empty`,
      );
    }
  }
});

test("discoverDramaWorkflows parses packed multi-shot clips, exposes selectedPackedClips, and preserves decimal unpack order", () => {
  const pid = "11111111-1111-4111-8111-111111111111";
  const packedItemId = "22222222-2222-4222-8222-222222222221";
  const unpackedAId = "22222222-2222-4222-8222-222222222222";
  const unpackedBId = "22222222-2222-4222-8222-222222222223";
  const specPacked = "33333333-3333-4333-8333-333333333331";
  const specA = "33333333-3333-4333-8333-333333333332";
  const specB = "33333333-3333-4333-8333-333333333333";

  const clips = [
    {
      id: unpackedBId,
      spec: specB,
      shot: "s01_sh004",
      order: 2.02,
      duration: 3,
      x: 800,
    },
    {
      id: packedItemId,
      spec: specPacked,
      shot: "s01_sh001",
      order: 1,
      duration: 9,
      x: 100,
    },
    {
      id: unpackedAId,
      spec: specA,
      shot: "s01_sh003",
      order: 2.01,
      duration: 4,
      x: 450,
    },
  ];
  const snapshot = {
    project: { id: pid, revision: 3, name: "Draft" },
    eventCursor: 3,
    assets: [],
    editorDocuments: [],
    references: [],
    results: [],
    jobs: [],
    canvasItems: clips.map(({ id, spec, shot, order, duration, x }) => ({
      id,
      projectId: pid,
      revision: 1,
      kind: "video",
      title: shot,
      position: { x, y: 120 },
      width: 300,
      height: 440,
      zIndex: Math.floor(order),
      visible: true,
      locked: false,
      tags: [
        "drama:wfclean001",
        "drama-role:shot-video",
        "drama-ratio:9:16",
        `drama-shot:${shot}`,
        `drama-order:${order}`,
        `drama-duration-ms:${duration * 1000}`,
        ...(id === packedItemId
          ? [
              "drama-packed:1",
              "drama-subshots:s01_sh001,s01_sh002",
              "drama-subshot-nums:1-1-01,1-1-02",
            ]
          : []),
      ],
      binding: {
        role: "generation",
        objectRef: { objectType: "generation_spec", id: spec, revision: 1 },
      },
    })),
    generationSpecs: clips.map(({ spec, shot, duration }) => ({
      id: spec,
      projectId: pid,
      revision: 1,
      kind: "video",
      modelConfigId: null,
      prompt: shot,
      parameters: { aspectRatio: "9:16", durationSeconds: duration },
      currentResultId: null,
    })),
  } as unknown as ProjectSnapshot;

  const [wf] = discoverDramaWorkflows(snapshot, [], [packedItemId]);
  assert.ok(wf);
  assert.deepEqual(
    wf.shots.map((s) => s.shotKey),
    ["s01_sh001", "s01_sh003", "s01_sh004"],
  );
  assert.equal(wf.shots[0]?.isPackedMultiShot, true);
  assert.deepEqual(wf.shots[0]?.subShotNumbers, ["1-1-01", "1-1-02"]);
  assert.equal(wf.selectedPackedClips?.length, 1);
  assert.deepEqual(wf.selectedPackedClips?.[0], {
    shotKey: "s01_sh001",
    clipItemId: packedItemId,
    subShotKeys: ["s01_sh001", "s01_sh002"],
    subShotNumbers: ["1-1-01", "1-1-02"],
  });
});

test("progressive references honor each clip's own image budget and replace draft hints", () => {
  const storyboard = {
    assets: [
      {
        key: "group",
        kind: "character" as const,
        name: "船员们",
        description: "",
        isEnsemble: true,
      },
      { key: "pier", kind: "scene" as const, name: "Pier", description: "" },
      ...["prop_1", "prop_10", "spare", "offscreen"].map((key) => ({
        key,
        kind: "prop" as const,
        name: key,
        description: "",
        isPlotCritical: true,
      })),
    ],
    scenes: [],
  };
  const missingAnchors = [{ assetKey: "spare" }, { assetKey: "prop_1" }];
  const draft = partitionStoryboardAssets(storyboard, { missingAnchors });
  assert.ok(draft.coreKeySet.has("prop_1"));
  assert.ok(!draft.coreKeySet.has("prop_10"));
  const preview = partitionStoryboardAssets(storyboard, {
    missingAnchors,
    clipPlans: [
      { attachedReferenceKeys: ["group", "pier", "prop_1"] },
      { attachedReferenceKeys: ["group", "pier", "prop_10"] },
    ],
  });
  assert.deepEqual(
    [...preview.coreKeySet],
    ["group", "pier", "prop_1", "prop_10"],
  );
  assert.deepEqual(
    preview.secondaryAssets.map((a) => a.key),
    ["spare", "offscreen"],
  );
  assert.equal(
    partitionStoryboardAssets(storyboard, { clipPlans: [] }).coreKeySet.size,
    0,
  );
});

test("partitionStoryboardAssets uses structural ensemble grammar without hardcoded occupation blacklists and unpackStoryboardClip posts canonical route", async () => {
  const partitioned = partitionStoryboardAssets({
    assets: [
      {
        key: "char_guard_lead",
        kind: "character",
        name: "保安",
        description: "夜班主角",
      },
      {
        key: "char_crowd",
        kind: "character",
        name: "保安群像",
        description: "背景群演",
      },
      {
        key: "scene_lobby",
        kind: "scene",
        name: "大厦大堂",
        description: "夜间大堂",
      },
      {
        key: "prop_cup",
        kind: "prop",
        name: "水杯",
        description: "指纹线索水杯",
        isPlotCritical: true,
      },
    ],
    scenes: [
      {
        title: "场1",
        shots: [
          {
            number: "1-1-01",
            durationMs: 3000,
            text: "保安拿起水杯检查。",
            sources: [{ assetId: "src_1" }],
            characterKeys: ["char_guard_lead"],
            sceneKey: "scene_lobby",
            propKeys: ["prop_cup"],
            speakerKey: "char_guard_lead",
            dialogue: "杯口有指纹。",
          },
        ],
      },
    ],
  });

  assert.deepEqual(
    partitioned.coreAnchors.map((a) => a.key),
    ["char_guard_lead", "scene_lobby"],
  );
  assert.deepEqual(
    partitioned.secondaryAssets.map((a) => a.key),
    ["char_crowd", "prop_cup"],
  );

  const pid = "44444444-4444-4444-8444-444444444444";
  const clipId = "55555555-5555-4555-8555-555555555555";
  assert.equal(
    dramaStoryboardPaths(pid).unpackClip,
    `/creation/projects/${pid}/storyboard/unpack-clip`,
  );

  const originalFetch = globalThis.fetch;
  let capturedUrl = "";
  let capturedBody: Record<string, unknown> | null = null;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/api/session")) {
      return Response.json({ sessionToken: "tok" });
    }
    capturedUrl = url;
    capturedBody = JSON.parse(String(init?.body ?? "{}")) as Record<
      string,
      unknown
    >;
    return Response.json({
      status: "applied",
      projectId: pid,
      workflowId: "wfclean001",
      sourceClipItemId: clipId,
      eventCursor: 9,
      unpackedCount: 2,
      createdItemIds: ["a", "b"],
      createdShotKeys: ["s01_sh001", "s01_sh002"],
    });
  }) as typeof fetch;

  try {
    const res = await unpackStoryboardClip(pid, {
      workflowId: "wfclean001",
      clipItemId: clipId,
    });
    assert.ok(capturedUrl.endsWith(`/storyboard/unpack-clip`));
    assert.equal(capturedBody?.["clipItemId"], clipId);
    assert.equal(capturedBody?.["workflowId"], "wfclean001");
    assert.equal(res.unpackedCount, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }

  const withActiveEnsemble = partitionStoryboardAssets({
    assets: [
      {
        key: "char_lead",
        kind: "character",
        name: "陆寒",
        description: "男主",
      },
      {
        key: "char_guards_active",
        kind: "character",
        name: "黑衣队员们",
        description: "蓝色工作服",
        isEnsemble: true,
      },
      {
        key: "char_idle_crowd",
        kind: "character",
        name: "围观群众",
        description: "未出镜群像",
      },
      {
        key: "scene_hall",
        kind: "scene",
        name: "展览中心",
        description: "挑高木梁大厅",
      },
    ],
    scenes: [
      {
        title: "场 1-1 展览中心",
        shots: [
          {
            number: "1-1-01",
            durationMs: 3000,
            text: "黑衣队员们在厅内搬运展架。",
            sources: [{ assetId: "src_1" }],
            characterKeys: ["char_guards_active", "char_lead"],
            subjectRefs: [{ assetKey: "@char_guards_active" }],
            sceneKey: "scene_hall",
          },
        ],
      },
    ],
  });
  assert.deepEqual(withActiveEnsemble.coreAnchors.map((a) => a.key).sort(), [
    "char_guards_active",
    "char_lead",
    "scene_hall",
  ]);
  assert.deepEqual(
    withActiveEnsemble.secondaryAssets.map((a) => a.key),
    ["char_idle_crowd"],
  );
});
