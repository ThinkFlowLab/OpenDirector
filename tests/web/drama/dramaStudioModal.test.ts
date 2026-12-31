import assert from "node:assert/strict";
import { type FakeDomNode, invokeReactProp, registerDramaHooks, withFakeDom } from "./dramaDom.ts";
import test from "node:test";
import React, { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { DramaStoryboard } from "../../../apps/web/src/features/drama/dramaTypes.ts";

const hooks = registerDramaHooks();
const [
  {
    ShortDramaStudioModal,
    computePhysicalBreakdownProgress,
    isDirectReferenceVideoRules,
    resolveDefaultDramaPlaceMode,
    sanitizeRestoredDramaStyleModelIds,
  },
  { computeBreakdownSceneProgress },
  { I18nProvider, useI18n },
  {
    MAX_PENDING_PLACE_OPERATIONS,
    readLocalWorkingDraft,
    readPendingPlaceOperation,
    readPendingPlaceOperations,
    writeLocalWorkingDraft,
  },
  { resolveDefaultModelConfigId },
  { creationClient },
  { railSafeFitPadding },
] = await Promise.all([
  import("../../../apps/web/src/features/drama/ShortDramaStudioModal.tsx"),
  import("../../../apps/web/src/features/drama/dramaStreamTelemetry.ts"),
  import("../../../apps/web/src/i18n/I18nProvider.tsx"),
  import("../../../apps/web/src/features/drama/dramaApi.ts"),
  import("../../../apps/web/src/features/providers/modelResolution.ts"),
  import("../../../apps/web/src/backend/creationClient.ts"),
  import("../../../apps/web/src/features/canvas/workspaceInteraction.ts"),
]);
hooks.deregister();

type ModalProps = React.ComponentProps<typeof ShortDramaStudioModal>;

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const settle = (ms: number) => act(() => wait(ms));

function studioControls(container: FakeDomNode, root: ReturnType<typeof createRoot>) {
  let setLocale: ReturnType<typeof useI18n>["setLocale"];
  function LocalizedModal(props: ModalProps) {
    setLocale = useI18n().setLocale;
    return createElement(ShortDramaStudioModal, props);
  }

  const render = (projectId: string, projectTitle: string, overrides: Partial<ModalProps> = {}) =>
    act(async () => {
      const modal = createElement(LocalizedModal, {
        key: projectId,
        projectId,
        projectTitle,
        canvasNodes: [],
        models: [],
        onClose: () => {},
        ...overrides,
      });
      root.render(createElement(I18nProvider, null, modal));
    });

  const byTestId = (id: string) =>
    container.queryAll((node) => node.getAttribute("data-testid") === id);
  const byClass = (name: string) =>
    container.queryAll((node) => (node.getAttribute("class") ?? "").includes(name));
  const steps = () => byClass("cw-drama-step-btn");
  const click = (target: FakeDomNode | string, delay = 0) =>
    act(async () => {
      const button = typeof target === "string" ? byTestId(target)[0]! : target;
      invokeReactProp(button, "onClick", {});
      if (delay) await wait(delay);
    });
  const change = (node: FakeDomNode, value: string) =>
    act(async () => {
      invokeReactProp(node, "onChange", { target: { value } });
    });
  const primary = () =>
    container
      .queryAll((node) => node.tagName === "FOOTER")[0]!
      .queryAll(
        (node) =>
          node.tagName === "BUTTON" &&
          (node.getAttribute("class") ?? "").includes("cw-domain-primary"),
      )[0]!;

  return {
    container,
    render,
    byTestId,
    byClass,
    steps,
    click,
    change,
    primary,
    text: (id: string) => byTestId(id)[0]?.textContent ?? "",
    locale: (value: "zh-CN" | "en-US") => act(async () => setLocale(value)),
    step: (n: 1 | 2 | 3, delay = 0) => click(steps()[n - 1]!, delay),
    script: (value: string) =>
      change(container.queryAll((n) => n.tagName === "TEXTAREA")[0]!, value),
  };
}

async function withStudio(run: (ui: ReturnType<typeof studioControls>) => Promise<void>) {
  await withFakeDom(async (container) => {
    const root = createRoot(container as unknown as Element);
    try {
      await run(studioControls(container, root));
    } finally {
      await act(async () => root.unmount());
    }
  });
}

function projectResponse(projectId: string, name: string, sourceId?: string, file = "script.md") {
  const source = {
    id: sourceId,
    projectId,
    revision: 1,
    kind: "text",
    name: file,
    fingerprint: `sha256:${"a".repeat(64)}`,
    metadata: { mimeType: file.endsWith(".md") ? "text/markdown" : "text/plain", size: 64 },
    provenance: { source: "manual" },
  };
  return Response.json({
    snapshot: {
      project: { id: projectId, revision: 1, name },
      eventCursor: sourceId ? 2 : 1,
      assets: sourceId ? [source] : [],
      canvasItems: [],
      editorDocuments: [],
      generationSpecs: [],
      references: [],
      results: [],
      jobs: [],
    },
    edges: [],
  });
}

const streamHeaders = { "Content-Type": "application/x-ndjson" };

function draftEvents(...events: unknown[]) {
  const body = events.map((event) => JSON.stringify(event) + "\n").join("");
  return new Response(body, { headers: streamHeaders });
}

function liveDraft() {
  let controller: ReadableStreamDefaultController<Uint8Array>;
  const encoder = new TextEncoder();
  return {
    response() {
      const stream = new ReadableStream<Uint8Array>({
        start(streamController) {
          controller = streamController;
        },
      });
      return new Response(stream, { headers: streamHeaders });
    },
    push(event: unknown) {
      assert.ok(controller, "Expected active NDJSON ReadableStream controller");
      controller.enqueue(encoder.encode(JSON.stringify(event) + "\n"));
    },
    close() {
      controller.close();
    },
  };
}

function flashModel(flashId: string) {
  return {
    id: flashId,
    kind: "agent" as const,
    modelId: "deepseek-flash",
    url: "https://api.deepseek.com/v1",
    connectionType: "api" as const,
    protocol: "openai" as const,
    authMode: "bearer" as const,
    proxyMode: "direct" as const,
    videoAdapter: "auto" as const,
    videoCapabilities: null,
    inputModalities: ["text" as const],
    storageReady: false,
    availability: {
      configId: flashId,
      modelId: "deepseek-flash",
      identity: "id_flash",
      autoCheck: false,
      status: "available" as const,
      reasonCode: "ok",
      checkedAt: null,
      expiresAt: null,
      revision: "r1",
      operations: [],
    },
    inputRules: {
      profile: "deepseek-flash",
      allowedKinds: ["text" as const],
      maxImages: 0,
      maxVideos: 0,
      maxAudios: 0,
      imageBytes: 0,
      videoBytes: 0,
      requestBytes: 1024 * 1024,
      videoModes: [],
    },
  };
}

test("switching projects aborts the old draft and changing language preserves the chosen style", async (ctx) => {
  const pidA = "11111111-1111-4111-8111-111111111111";
  const pidB = "22222222-2222-4222-8222-222222222222";
  let abortedProjectA = false;
  let resolveProjectADraft: (() => void) | null = null;

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes(pidA) && url.endsWith("/storyboard/draft/stream")) {
      init?.signal?.addEventListener("abort", () => {
        abortedProjectA = true;
      });
      await new Promise<void>((resolve) => {
        resolveProjectADraft = resolve;
      });
      return Response.json({
        projectId: pidA,
        sourceAssetId: pidA,
        sourceAssetIds: [pidA],
        storyboard: {
          title: "Stale Project A Storyboard",
          overview: "Should never leak to B",
          scenes: [
            {
              title: "A Scene",
              shots: [
                {
                  number: "1",
                  durationMs: 4000,
                  text: "Stale A",
                  sources: [{ assetId: pidA }],
                },
              ],
            },
          ],
        },
        timingWarnings: [],
      });
    }
    return Response.json({ detail: "Not Found" }, { status: 404 });
  });

  await withStudio(async (ui) => {
    await ui.render(pidA, "Project A", { projectInstallVersion: 1 });

    assert.equal(ui.byClass("cw-drama-style-chip").length, 0);
    await ui.script("## 场1 夜 候车厅\n林夏：你好。");
    await ui.click("drama-advanced-toggle");
    assert.equal(ui.container.queryAll((n) => n.tagName === "TEXTAREA").length, 1);

    await ui.locale("en-US");
    await wait(350);
    const draftAfterLocaleSwitch = readLocalWorkingDraft(pidA);
    assert.equal(draftAfterLocaleSwitch?.storyboard.style?.stylePreset ?? "none", "none");
    assert.equal(draftAfterLocaleSwitch?.storyboard.style?.stylePrompt ?? "", "");

    const stepButtonsEn = ui.steps();
    assert.equal(stepButtonsEn.length, 3);
    let breakdownPromise: Promise<unknown> | undefined;
    await act(async () => {
      breakdownPromise = invokeReactProp(stepButtonsEn[1]!, "onClick", {}) as
        | Promise<unknown>
        | undefined;
    });
    await ui.render(pidB, "Project B", { projectInstallVersion: 2 });
    assert.equal(abortedProjectA, true);
    resolveProjectADraft?.();
    await act(async () => {
      await breakdownPromise;
    });

    const draftB = readLocalWorkingDraft(pidB);
    assert.notEqual(draftB?.storyboard.title, "Stale Project A Storyboard");
  });
});

test("a model refresh keeps unsaved text and a typed title survives reopening before breakdown", async () => {
  const pid = crypto.randomUUID();
  await withStudio(async (ui) => {
    const render = () => ui.render(pid, "Project");
    await render();
    await ui.script("First.");
    await settle(330);
    await ui.script("Second.");
    await ui.change(ui.byClass("cw-drama-title-inline")[0]!, "New title");
    await render();
    await ui.render("other", "Other");
    await render();
    assert.equal(readLocalWorkingDraft(pid)?.scriptText, "Second.");
    assert.equal(ui.byClass("cw-drama-title-inline")[0]!.value, "New title");
  });
});

test("imported script edits survive immediate reopen, append and reanalysis with matching sources", async (ctx) => {
  const [pid, uploaded, appended, revised, mixed] = Array.from({ length: 5 }, () => crypto.randomUUID());
  const { fingerprint } = await import("../../../apps/web/src/backend/generation.ts");
  const original = "Ada: Red.";
  const edit = "Ada: 青!  ";
  const extra = "Bo: Green.";
  const requests: Array<{ assetIds?: string[]; text?: string }> = [];
  const client = creationClient(pid);
  const files = new Map<string, File>([[uploaded, new File(["doc"], "one.docx")], [appended, new File([extra], "two.txt")]]);
  const catalog = await Promise.all([...files].map(async ([id, file]) => ({
    id, name: file.name, kind: id === uploaded ? "file" : "text", available: true,
    fingerprint: await fingerprint(file),
  })));
  ctx.mock.method(client, "blob", async (id: string) => files.get(id));
  const write = ctx.mock.method(client, "writeText", async () => ({ assetId: mixed }));
  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/reference-catalog")) return Response.json(catalog);
    if (url.endsWith("/" + uploaded + "/text")) return Response.json({ text: original });
    if (url.endsWith("/storyboard/draft/stream")) {
      const { text, assetIds } = JSON.parse(String(init?.body));
      requests.push({ text, assetIds });
      const ids = assetIds ?? [text === edit ? crypto.randomUUID() : revised];
      const sources = ids.map((assetId: string) => ({ assetId, locator: "L1" }));
      const shot = { number: "01", durationMs: 4000, text: text ?? original, sources };
      return draftEvents({ type: "complete", response: {
        projectId: pid, sourceAssetId: ids[0], sourceAssetIds: ids, timingWarnings: [],
        storyboard: { title: "A", overview: "", scenes: [{ title: "A", shots: [shot] }] },
      }});
    }
    return projectResponse(pid, "A", revised);
  });
  await withStudio(async (ui) => {
    const open = () => ui.render(pid, "A");
    const close = () => ui.render("other", "Other");
    const upload = (id: string) => act(async () => {
      const input = ui.container.queryAll((n) => n.getAttribute("accept")?.includes(".docx") ?? false)[0]!;
      invokeReactProp(input, "onChange", { target: { files: [files.get(id)] } });
      await wait(30);
    });
    await open();
    await upload(uploaded);
    await ui.step(2, 30);
    assert.deepEqual(requests[0], { assetIds: [uploaded], text: undefined });
    await ui.step(1);
    await ui.script(edit);
    await open();
    await close();
    assert.equal(readLocalWorkingDraft(pid)?.scriptText, edit);
    await open();
    await ui.step(2, 30);
    assert.deepEqual(requests[1], { text: edit, assetIds: undefined });
    await ui.step(1);
    await upload(appended);
    await ui.step(2, 30);
    await close();
    const saved = readLocalWorkingDraft(pid)!;
    assert.deepEqual(requests[2], { text: edit + "\n\n" + extra, assetIds: undefined });
    assert.deepEqual(saved.attachments?.map((file) => file.assetId), [uploaded, appended]);
    assert.deepEqual(saved.sourceAssetIds, [revised]);
    assert.equal(saved.storyboard.scenes[0]?.shots[0]?.sources[0]?.assetId, revised);

    writeLocalWorkingDraft(pid, { ...saved, attachments: [{ ...saved.attachments![0]!, extractedText: "" }] });
    await open();
    await ui.script(edit);
    await ui.step(2, 30);
    assert.equal(write.mock.calls[0]?.arguments[1], edit);
    assert.deepEqual(requests[3], { assetIds: [mixed, uploaded], text: undefined });
  });
});

test("locked subjects show voice overrides and changing the script invalidates the draft", async (ctx) => {
  const pid = "88888888-8888-4888-8888-888888888888";
  const srcId = "99999999-9999-4999-8999-999999999999";
  const subjId = "aaaaaaaa-1111-4111-8111-111111111111";
  const previewVer = "bbbbbbbb-2222-4222-8222-222222222222";

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return Response.json({
        projectId: pid,
        sourceAssetId: srcId,
        sourceAssetIds: [srcId],
        storyboard: {
          title: "Gate Check",
          overview: "Overview",
          assets: [
            {
              key: "char_1",
              kind: "character",
              name: "林夏",
              description: "主角",
              existingSubjectItemId: subjId,
              preset: "three-view",
              defaultVoiceName: "alloy",
            },
          ],
          scenes: [
            {
              title: "场1",
              shots: [
                {
                  number: "01",
                  shotKey: "s01_sh001",
                  durationMs: 2000,
                  text: "林夏：这是一句非常长非常长的台词预计朗读时长肯定超过两秒钟的时间。",
                  sources: [{ assetId: srcId, locator: "L1" }],
                  speakerKey: "char_1",
                  characterKeys: ["char_1"],
                  dialogue: "这是一句非常长非常长的台词预计朗读时长肯定超过两秒钟的时间。",
                },
              ],
            },
          ],
        },
        timingWarnings: [
          {
            shotIndex: 1,
            sceneIndex: 1,
            sceneTitle: "场1",
            shotNumber: "01",
            shotKey: "s01_sh001",
            speakerKey: "char_1",
            dialogue: "这是一句非常长非常长的台词预计朗读时长肯定超过两秒钟的时间。",
            durationMs: 2000,
            estimatedDurationMs: 8500,
            recommendedDurationMs: 8500,
            overflowMs: 6500,
          },
        ],
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      const sh = body?.storyboard?.scenes?.[0]?.shots?.[0];
      const hasOverflow = Boolean(sh?.dialogue?.trim()) && (sh?.durationMs ?? 4000) < 8000;
      return Response.json({
        version: previewVer,
        projectId: pid,
        eventCursor: 2,
        mode: "workbench_workflow",
        workflowId: "wf_gate_01",
        title: "Gate Check",
        overview: "Overview",
        sources: [],
        shotCount: 1,
        durationMs: sh?.durationMs ?? 2000,
        scenes: [],
        timingWarnings: hasOverflow
          ? [
              {
                shotIndex: 1,
                sceneIndex: 1,
                sceneTitle: "场1",
                shotNumber: "01",
                shotKey: "s01_sh001",
                dialogue: sh.dialogue,
                durationMs: sh.durationMs,
                estimatedDurationMs: 8500,
                recommendedDurationMs: 8500,
                overflowMs: 6500,
              },
            ]
          : [],
        plannedNodes: {
          totalOperations: 4,
          subjectCount: 0,
          imageDraftCount: 1,
          videoDraftCount: 1,
          audioDraftCount: sh?.dialogue?.trim() ? 1 : 0,
          mediaJobsSubmitted: 0,
        },
        resolvedCapabilities: {
          imageModel: {
            status: "unconfigured",
            modelConfigId: null,
            modelId: null,
            requestedAspectRatio: "9:16",
            effectiveAspectRatio: "9:16",
            effectiveTurnaroundAspectRatio: "16:9",
            maxReferenceImages: 2,
          },
          videoModel: {
            status: "unconfigured",
            modelConfigId: null,
            modelId: null,
            requestedAspectRatio: "9:16",
            effectiveAspectRatio: "9:16",
            durationMode: "exact",
          },
          speechModel: {
            status: "disabled",
            modelConfigId: null,
            modelId: null,
          },
          truncatedShotCount: 1,
        },
      });
    }
    return projectResponse(pid, "Gate", srcId);
  });

  await withStudio(async (ui) => {
    const lockedSubjectNode = {
      id: subjId,
      type: "subject" as const,
      position: { x: 0, y: 0 },
      width: 320,
      height: 180,
      locked: true,
      data: {
        kind: "subject" as const,
        title: "林夏共享主体",
        prompt: "",
        subject: {
          description: "共享主体",
          category: "character",
          auxiliaries: [],
          defaultSpeechVoice: {
            modelConfigId: "11111111-2222-4333-8444-555555555555",
            voiceName: "nova",
            voiceSelection: null,
          },
        },
      },
    };

    await ui.render(pid, "Gate Check", {
      canvasNodes: [lockedSubjectNode],
      lockedNodeIds: new Set([subjId]),
    });

    await ui.script("林夏：这是一句很长的台词。");

    assert.equal(ui.steps().length, 3);
    await ui.step(2, 40);
    const notes = ui.byClass("cw-drama-voice-note").map((n) => n.textContent);
    assert.equal(notes.length >= 2, true);
    await ui.click("drama-asset-settings-toggle");
    assert.equal(ui.byClass("cw-drama-card-settings").length, 1);

    await ui.step(3, 30);
    await settle(300);

    assert.equal(ui.primary().disabled, false);

    const extendMiniBtn = ui.byClass("cw-drama-extend-mini")[0];
    assert.ok(extendMiniBtn);
    await ui.click(extendMiniBtn);
    assert.equal(ui.byClass("cw-drama-extend-mini").length, 0);

    await ui.click("drama-shot-edit-toggle");
    assert.equal(ui.byClass("cw-drama-shot-editor").length, 1);

    await ui.step(1);

    await ui.script("林夏：改稿后的新台词！");
    const alerts = ui.container.queryAll((n) => n.getAttribute("role") === "status");
    assert.equal(alerts.length >= 1, true);
  });
});

test("retrying uncertain placement validates its receipt and reuses the original operation ID", async (ctx) => {
  const pid = "33333333-3333-4333-8333-333333333333";
  const srcId = "44444444-4444-4444-8444-444444444444";
  const previewVer = "55555555-5555-4555-8555-555555555555";
  const placeOpIds: string[] = [];
  let localFallbackCalls = 0;
  let backendPlacedCalls = 0;

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/commands")) {
      if (body?.type !== "asset.writeText") localFallbackCalls++;
      return Response.json({
        commandId: body?.commandId ?? crypto.randomUUID(),
        projectId: pid,
        status: "applied",
        eventCursor: 2,
        changed: [{ objectType: "asset", id: srcId, revision: 1 }],
        issues: [],
      });
    }
    if (url.endsWith("/storyboard/draft/stream")) {
      return Response.json({
        projectId: pid,
        sourceAssetId: srcId,
        sourceAssetIds: [srcId],
        storyboard: {
          title: "Replay Pilot",
          overview: "Overview",
          scenes: [
            {
              title: "Scene 1",
              shots: [
                {
                  number: "01",
                  shotKey: "s01_sh001",
                  durationMs: 4000,
                  text: "Nova: Ready.",
                  sources: [{ assetId: srcId, locator: "L1" }],
                  dialogue: "Ready.",
                },
              ],
            },
          ],
        },
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      return Response.json({
        version: placeOpIds.length ? crypto.randomUUID() : previewVer,
        projectId: pid,
        eventCursor: 2,
        mode: "workbench_workflow",
        workflowId: "wf_replay_01",
        title: "Replay Pilot",
        overview: "Overview",
        sources: [],
        shotCount: 1,
        durationMs: 4000,
        scenes: [],
        timingWarnings: [],
        plannedNodes: {
          totalOperations: 4,
          subjectCount: 0,
          imageDraftCount: 1,
          videoDraftCount: 1,
          audioDraftCount: 1,
          mediaJobsSubmitted: 0,
        },
      });
    }
    if (url.endsWith("/storyboard/place")) {
      assert.equal(body.confirmedVersion, previewVer);
      placeOpIds.push(String(body?.operationId));
      if (placeOpIds.length === 1) throw new TypeError("Failed to fetch");
      if (placeOpIds.length === 2) return new Response("{");
      if (placeOpIds.length === 3) return new Response("", { status: 500 });
      if (placeOpIds.length === 4) return Response.json({});
      return Response.json({
        commandId: body?.operationId,
        projectId: pid,
        status: "applied",
        eventCursor: 3,
        changed: [
          {
            objectType: "canvas_item",
            id: "77777777-7777-4777-8777-777777777777",
            revision: 1,
          },
        ],
        issues: [],
        mode: "workbench_workflow",
        workflowId: "wf_replay_01",
        assetPlacements: [],
        shotPlacements: [],
      });
    }
    return projectResponse(pid, "Replay", srcId);
  });

  await withStudio(async (ui) => {
    await ui.render(pid, "Replay Pilot", {
      onBackendPlaced: async () => {
        backendPlacedCalls += 1;
      },
    });

    await ui.script("Nova: Ready.");

    await ui.step(3, 30);

    await settle(320);

    assert.equal(ui.primary().disabled, false);

    await ui.click(ui.primary(), 30);
    assert.equal(localFallbackCalls, 0);
    assert.equal(backendPlacedCalls, 0);
    assert.equal(placeOpIds.length, 1);
    const pendingAfterDrop = readPendingPlaceOperation(pid);
    assert.equal(pendingAfterDrop?.status, "uncertain");
    assert.equal(pendingAfterDrop?.operationId, placeOpIds[0]);

    await ui.step(2);
    await ui.step(3);
    await settle(350);
    for (let retry = 1; retry <= 4; retry++) {
      await ui.click(ui.primary(), 30);
      assert.equal(placeOpIds[retry], placeOpIds[0]);
    }
    assert.equal(localFallbackCalls, 0);
    assert.equal(backendPlacedCalls, 1);
    assert.equal(readPendingPlaceOperation(pid), null);
  });
});

test("the director excludes CLI models, prefers fast HTTP models, and cancels pending breakdowns", async (ctx) => {
  const pid = "88888888-8888-4888-8888-888888888888";
  const srcId = "99999999-9999-4999-8999-999999999999";
  const proModelId = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
  const flashModelId = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
  const harnessModelId = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";

  const httpAgent = {
    kind: "agent",
    url: "https://api.deepseek.com/v1",
    connectionType: "api",
    protocol: "openai",
    inputRules: {
      profile: "openai-chat",
      allowedKinds: [],
      maxImages: 0,
      maxVideos: 0,
      maxAudios: 0,
      videoModes: [],
    },
  };
  const agentModelsFixture = [
    { ...httpAgent, id: proModelId, modelId: "deepseek-v4-pro" },
    { ...httpAgent, id: flashModelId, modelId: "deepseek-flash" },
    {
      ...httpAgent,
      id: harnessModelId,
      url: "harness://codex",
      modelId: "codex-cli",
      connectionType: "harness",
    },
  ];

  const draftRequests: Array<{
    parseMode?: string;
    llmModelConfigId?: string;
  }> = [];
  let holdFirstRequest = true;
  let firstSignalAborted = false;

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      draftRequests.push({
        parseMode: body?.parseMode,
        llmModelConfigId: body?.llmModelConfigId,
      });
      if (holdFirstRequest) {
        holdFirstRequest = false;
        return await new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            firstSignalAborted = true;
            reject(new DOMException("Aborted", "AbortError"));
          });
        });
      }
      return Response.json({
        projectId: pid,
        sourceAssetId: srcId,
        sourceAssetIds: [srcId],
        storyboard: {
          title: "末班列车",
          overview: "候车厅对峙。",
          assets: [
            {
              key: "char_linxia",
              kind: "character",
              name: "林夏",
              description: "25岁女性，深灰风衣，微湿短发",
              preset: "three-view",
              voicePrompt: "25岁清冷克制女声，语速偏缓",
            },
            {
              key: "scene_station",
              kind: "scene",
              name: "候车厅",
              description: "90年代旧火车站候车厅",
              preset: "none",
            },
          ],
          scenes: [
            {
              title: "第1场 夜 内 候车厅",
              shots: [
                {
                  number: "01",
                  shotKey: "s01_sh001",
                  durationMs: 4500,
                  text: "画面：竖屏9:16近景，林夏推过旧车票\n对白：林夏：等下一班天亮的列车。",
                  sources: [{ assetId: srcId, locator: "L2" }],
                  sceneKey: "scene_station",
                  characterKeys: ["char_linxia"],
                  visualPrompt: "竖屏9:16近景，林夏指尖抵住旧车票起点定格",
                  motionPrompt: "镜头缓慢推近，林夏将车票推过木桌落定",
                  speakerKey: "char_linxia",
                  dialogue: "等下一班天亮的列车。",
                },
              ],
            },
          ],
        },
        timingWarnings: [],
        breakdownMeta: {
          engine: "llm",
          modelConfigId: proModelId,
          modelName: "deepseek-v4-pro",
          harnessValidated: true,
          repairAttempts: 1,
          notes: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      return Response.json({
        version: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
        projectId: pid,
        eventCursor: 1,
        mode: "workbench_workflow",
        workflowId: "wf_llm_01",
        title: "末班列车",
        overview: "候车厅对峙。",
        sources: [],
        shotCount: 1,
        durationMs: 4500,
        scenes: [],
        timingWarnings: [],
        plannedNodes: {
          totalOperations: 5,
          subjectCount: 1,
          imageDraftCount: 2,
          videoDraftCount: 1,
          audioDraftCount: 1,
          mediaJobsSubmitted: 0,
        },
      });
    }
    return projectResponse(pid, "LLM Test");
  });

  await withStudio(async (ui) => {
    await ui.render(pid, "末班列车", { models: agentModelsFixture as never });

    await ui.click("drama-advanced-toggle");
    const llmSelect = ui.byClass("cw-drama-llm-select")[0]!;
    assert.ok(llmSelect);
    assert.equal(llmSelect.options.length, 2);
    assert.equal(llmSelect.options[0]!.getAttribute("value"), flashModelId);
    assert.equal(llmSelect.options[1]!.getAttribute("value"), proModelId);

    await ui.script("## 场1 候车厅\n林夏：等下一班天亮的列车。");

    await ui.step(2, 15);
    assert.equal(draftRequests.length, 1);
    assert.equal(draftRequests[0]!.parseMode, "llm");
    assert.equal(draftRequests[0]!.llmModelConfigId, flashModelId);

    const vfxStage = ui.byTestId("drama-vfx-stage")[0];
    assert.ok(vfxStage, "Expected Viewfinder Breakdown stage while LLM runs");
    assert.equal(
      vfxStage.queryAll((n) => (n.getAttribute("class") ?? "").includes("cw-vf-laser-beam")).length,
      0,
    );
    assert.equal(
      vfxStage.queryAll((n) => n.getAttribute("data-testid") === "drama-live-pct").length,
      0,
    );
    assert.equal(
      vfxStage.queryAll((n) => (n.getAttribute("class") ?? "").includes("cw-flow-engine-orb"))
        .length,
      1,
    );
    const cancelBtn = vfxStage.queryAll((n) => n.tagName === "BUTTON")[0]!;
    await ui.click(cancelBtn, 15);
    assert.equal(firstSignalAborted, true);
    assert.equal(ui.byTestId("drama-vfx-stage").length, 0);

    const llmSelectAfterCancel = ui.byClass("cw-drama-llm-select")[0]!;
    await ui.change(llmSelectAfterCancel, proModelId);
    await ui.step(2, 30);
    assert.equal(draftRequests.length, 2);
    assert.equal(draftRequests[1]!.parseMode, "llm");
    assert.equal(draftRequests[1]!.llmModelConfigId, proModelId);

    const verifiedBadges = ui.byClass("is-verified");
    assert.equal(verifiedBadges.length >= 1, true);
    assert.equal(verifiedBadges[0]!.textContent.includes("deepseek-v4-pro"), true);
    const voiceProfile = ui.byClass("cw-drama-voice-profile")[0];
    assert.ok(voiceProfile);
    assert.equal(voiceProfile.textContent.includes("25岁清冷克制女声"), true);

    await ui.step(3, 30);
    assert.equal(
      ui.byClass("is-verified").some((b) => b.textContent.includes("deepseek-v4-pro")),
      true,
    );
  });
});

test("progress and live shots follow stream events through completion", async (ctx) => {
  const pid = "99999999-8888-4777-8666-555555555555";
  const srcId = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
  const flashModelId = "12121212-3434-4567-89ab-cdef01234567";
  const stream = liveDraft();

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/storyboard/draft/stream")) {
      return stream.response();
    }
    return projectResponse(pid, "Live Stream Modal Test");
  });

  assert.equal(computePhysicalBreakdownProgress(null, false), null);

  await withStudio(async (ui) => {
    await ui.render(pid, "末班列车", {
      models: [flashModel(flashModelId)],
    });

    await ui.script("## 场1 车站候车厅\n△ 林夏推过旧车票。\n陈舟：那你呢？\n林夏：等天亮的列车。");

    await ui.step(2, 15);

    assert.equal(ui.byTestId("drama-live-pct").length, 0);
    assert.equal(ui.byTestId("drama-live-shot-card").length, 0);
    assert.equal(ui.byTestId("drama-live-reel-waiting").length, 1);

    await act(async () => {
      stream.push({
        type: "anchoring_done",
        parseMode: "llm",
        modelName: "deepseek-flash",
        inputMode: "narrative_script",
        totalSegments: 4,
        charCount: 112,
        segments: [
          { id: "seg_001", locator: "L1", kind: "scene_heading", preview: "场1 车站候车厅" },
          { id: "seg_002", locator: "L2", kind: "action", preview: "林夏推过旧车票。" },
          { id: "seg_003", locator: "L3", kind: "dialogue", preview: "陈舟：那你呢？" },
          { id: "seg_004", locator: "L4", kind: "dialogue", preview: "林夏：等天亮的列车。" },
        ],
      });
      await wait(15);
    });

    const getPctText = () => ui.byTestId("drama-live-pct")[0]?.textContent;
    assert.equal(getPctText(), "8%");

    await act(async () => {
      stream.push({
        type: "llm_delta",
        attempt: 1,
        currentPhase: "staging_shots",
        receivedChars: 310,
        receivedTokens: 95,
        totalSegments: 4,
        coveredSegmentIndex: 2,
        activeSegmentId: "seg_002",
        latestAssets: [
          { key: "char_01", kind: "character", name: "林夏" },
          { key: "scene_01", kind: "scene", name: "车站候车厅" },
        ],
        latestShots: [
          {
            number: "01",
            sceneTitle: "场1 车站候车厅",
            durationMs: 3800,
            visualSnippet: "竖屏9:16中景，林夏右手将旧车票推过木桌起点定格",
            dialogueSnippet: null,
            segmentIds: ["seg_001", "seg_002"],
          },
        ],
      });
      await wait(15);
    });

    const frozenPct = getPctText();
    assert.equal(frozenPct, "55%");

    await settle(180);
    assert.equal(getPctText(), "55%");

    const liveAssetsText = ui.text("drama-live-assets");
    assert.equal(liveAssetsText.includes("林夏"), true);
    assert.equal(liveAssetsText.includes("车站候车厅"), true);

    const liveShotCards = ui.byTestId("drama-live-shot-card");
    assert.equal(liveShotCards.length, 1);
    assert.equal(liveShotCards[0]!.textContent.includes("林夏右手将旧车票推过木桌"), true);

    const activeCursorNodes = ui.container.queryAll(
      (n) => n.getAttribute("data-active-cursor") === "true",
    );
    assert.equal(activeCursorNodes.length, 1);
    assert.equal(activeCursorNodes[0]!.getAttribute("data-segment-id"), "seg_002");

    const telemetryText = ui.text("drama-live-telemetry");
    assert.match(telemetryText, /2\s*(?:位定妆|anchors)/);
    assert.match(telemetryText, /1\s*(?:镜|shots)/);

    await act(async () => {
      stream.push({
        type: "verifying",
        attempt: 1,
        verified: true,
        receivedChars: 720,
        receivedTokens: 215,
        assetsClosed: 2,
        shotsCount: 2,
        locatorsMapped: 4,
        timingWarningsCount: 0,
      });
      await wait(15);
    });
    assert.equal(getPctText(), "97%");

    await act(async () => {
      stream.push({
        type: "complete",
        response: {
          projectId: pid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            title: "末班列车",
            overview: "候车厅推票对峙。",
            assets: [
              {
                key: "char_01",
                kind: "character",
                name: "林夏",
                description: "25岁女性，深灰风衣",
                preset: "three-view",
              },
              {
                key: "scene_01",
                kind: "scene",
                name: "车站候车厅",
                description: "旧车站候车厅",
                preset: "none",
              },
            ],
            scenes: [
              {
                title: "场1 车站候车厅",
                shots: [
                  {
                    number: "01",
                    shotKey: "s01_01",
                    durationMs: 3800,
                    text: "画面：林夏推过旧车票",
                    sources: [{ assetId: srcId, locator: "L2" }],
                    sceneKey: "scene_01",
                    characterKeys: ["char_01"],
                    visualPrompt: "竖屏9:16中景，林夏右手将旧车票推过木桌起点定格",
                    motionPrompt: "缓推桌面特写",
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
          breakdownMeta: {
            engine: "llm",
            modelConfigId: flashModelId,
            modelName: "deepseek-flash",
            harnessValidated: true,
            repairAttempts: 0,
            notes: [],
          },
        },
      });
      stream.close();
      await wait(30);
    });

    assert.equal(ui.byTestId("drama-vfx-stage").length, 0);
    assert.equal(ui.byClass("cw-drama-asset-card").length, 2);
  });
});

test("registration clears blockers and rebreaking preserves shot data until a manual edit", async (ctx) => {
  const pid = "77777777-6666-4555-8444-333333333333";
  const srcId = "66666666-5555-4444-8333-222222222222";
  let rebreakCalls = 0;
  let finishRebreak!: () => void;
  const delayedResponse = new Promise<void>((resolve) => { finishRebreak = resolve; });
  const previewModes: string[] = [];
  const previews: DramaStoryboard[] = [];
  const rebreaks: DramaStoryboard[] = [];
  const placements: DramaStoryboard[] = [];
  const state = {
    isEnsemble: true,
    baseStateLabel: "Initial",
    stateEffectiveShots: { changed: "1-1-02" },
  };
  const directing = {
    beatGroupId: "clip-A",
    beatKind: "action",
    dominantSubjectKey: "char_01",
    characterKeys: ["char_01"],
    subjectRefs: [{ assetKey: "@char_01", stateKey: "1-1" }],
    propKeys: ["prop_01"],
    propStateRefs: [{ assetKey: "@prop_01", stateKey: "sealed" }],
    pinnedAssetRevisions: { char_01: 3, prop_01: 2 },
    propTransitions: [
      { assetKey: "@prop_01", location: "held", holderRef: "@char_01", detail: "left hand" },
    ],
    blockingPosition: "left",
    facingDirection: "downstage",
    shotProse: "Opening action.",
    clipSceneBlocking: "Two positions.\nOne axis.",
    clipAudioDirection: "Ambience and movement.",
  };
  const expectedBeatSources = ["R3", "R4"].map((locator) => ({ assetId: srcId, locator }));
  const continuityIssues = [
    ["l5_cross_clip_severed_reaction", "反应与同一主体的发言被拆开。"],
    ["l5_cross_clip_jump_cut", "相邻片段的主导主体与景别重复。"],
    ["l5_silent_reaction_duration", "无对白微反应超过时长上限。"],
    ["l5_prop_location_conflict", "物件位置与上镜落点不符。"],
  ].map(([code, message]) => ({
    id: code,
    code,
    message,
    severity: "blocker",
    shotId: "1-1-02",
    chain: code === "l5_prop_location_conflict" ? "chain2_asset" : "chain3_timing",
  }));

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;

    if (url.endsWith("/commands")) {
      return Response.json({
        commandId: body?.commandId ?? crypto.randomUUID(),
        projectId: pid,
        status: "applied",
        eventCursor: 2,
        changed: [{ objectType: "asset", id: srcId, revision: 1 }],
        issues: [],
      });
    }

    if (url.endsWith("/storyboard/draft/stream")) {
      const responseObj = {
        projectId: pid,
        sourceAssetId: srcId,
        sourceAssetIds: [srcId],
        totalDurationMs: 5000,
        formattedDuration: "00:05",
        storyboard: {
          title: "1-1 海岛观测站",
          overview: "共 1 场、2 镜",
          idsFrozen: true,
          expectedBeatSources,
          style: { maxClipDurationMs: 8000, maxReferenceImages: 2 },
          l1Constitution: {
            aspectRatio: "9:16",
            minClipDurationSec: 4,
            maxClipDurationSec: 8,
            maxReferenceImages: 2,
            targetEpisodeDurationSec: 149,
            visualToneTerms: ["35mm浅景深"],
            narrativeArc: "3s钩子 -> 反转",
            positiveNorms: "纯摄影画面无烧录字幕",
            compiledText: "1) 硬约束：9:16，单镜4-15s；2) 35mm浅景深",
          },
          l3Segments: [
            {
              id: "1-1-seg1",
              sceneId: "1-1",
              sceneTitle: "1-1 海岛观测站",
              function: "钩子",
              event: "林恩与记者在门前核对数据",
              emotionCurve: "冷酷->压迫",
              budgetSec: 10,
              shotIds: ["1-1-01", "1-1-02"],
            },
          ],
          assets: [
            {
              ...state,
              key: "char_01",
              kind: "character",
              name: "林恩",
              description: "三十岁领队",
              anchor: "短发，戴眼镜",
              baseOutfit: "蓝色外套",
              stateOutfits: { "1-1": "戴黑皮手套", "1-2-03+": "脱去手套裸露双手" },
            },
            {
              key: "scene_01",
              kind: "scene",
              name: "海岛观测站",
              description: "白色圆顶观测站",
              anchor: "白色圆顶观测站",
              spatialTopology: "东面有门，西侧有桌",
            },
            {
              key: "prop_01",
              kind: "prop",
              name: "盒子",
              description: "浅色纸盒",
              stateVariants: { sealed: "Tied with string" },
              stateEffectiveShots: { sealed: "1-1-01" },
              revision: 2,
            },
          ],
          scenes: [
            {
              sceneId: "1-1",
              title: "1-1 海岛观测站",
              shots: [
                {
                  ...directing,
                  number: "1-1-01",
                  shotKey: "s01_sh001",
                  sceneId: "1-1",
                  segmentId: "1-1-seg1",
                  durationMs: 2000,
                  startTimecode: "00:00",
                  compileClipDurationMs: 4000,
                  shotSizeAndAngle: "特写·贴地侧拍",
                  cameraMove: "固定",
                  firstFrame: "晨光落在刻度线上",
                  actionAndLanding: "探针移向刻度线",
                  text: "画面：晨光落在刻度线上",
                  sources: [{ assetId: srcId, locator: "R3" }],
                  sceneKey: "scene_01",
                  screenText: "Opening",
                },
                {
                  number: "1-1-02",
                  beatGroupId: directing.beatGroupId,
                  shotProse: "Second action.",
                  shotKey: "s01_sh002",
                  sceneId: "1-1",
                  segmentId: "1-1-seg1",
                  durationMs: 3000,
                  startTimecode: "00:02",
                  compileClipDurationMs: 4000,
                  shotSizeAndAngle: "中全景·侧拍",
                  cameraMove: "横移至门前",
                  firstFrame: "@char_01 背着工具包，记者在一旁",
                  actionAndLanding: "@char_01 打开记录本",
                  text: "画面：林恩记录潮位",
                  sources: [{ assetId: srcId, locator: "R4" }],
                  sceneKey: "scene_01",
                  characterKeys: ["char_01"],
                  counterpartRefs: ["@unregistered:记者"],
                  overlayContinueFromPrev: true,
                },
              ],
            },
          ],
        },
        timingWarnings: [],
        l5Checklist: {
          passed: false,
          blockerCount: 1,
          warningCount: 0,
          fastCutTrimShotCount: 2,
          twoSecondFastCutCount: 1,
          speechOverflowShotIds: [],
          unregisteredCharacterNames: ["记者"],
          items: [
            {
              id: "l5_unreg_reporter",
              chain: "chain2_asset",
              severity: "blocker",
              code: "l2_unregistered_asset_ref",
              shotId: "1-1-02",
              assetKey: "记者",
              message: "角色「记者」在分镜中出现，但尚未在 L2 建卡登记。",
              actionKind: "register_l2_character",
              actionParams: { assetName: "记者", shotIds: ["1-1-02"] },
            },
          ],
        },
        blastRadius: {
          staleShotCount: 1,
          affectedAssetKeys: ["char_01"],
          staleShots: [],
        },
        breakdownMeta: {
          engine: "rule",
          modelName: null,
          harnessValidated: true,
          repairAttempts: 0,
          notes: [],
        },
      };
      return draftEvents(
        {
          type: "anchoring_done",
          parseMode: "rule",
          inputMode: "shot_table",
          totalSegments: 2,
          charCount: 120,
          segments: [
            { id: "seg_001", locator: "R3", kind: "shot_row", preview: "1-1-01" },
            { id: "seg_002", locator: "R4", kind: "shot_row", preview: "1-1-02" },
          ],
        },
        {
          type: "l2_assets_ready",
          attempt: 1,
          assets: [{ key: "char_01", kind: "character", name: "林恩" }],
        },
        {
          type: "l3_segments_ready",
          attempt: 1,
          segments: [
            {
              id: "1-1-seg1",
              sceneId: "1-1",
              function: "钩子",
              event: "林恩与记者在门前核对数据",
              budgetSec: 10,
            },
          ],
        },
        {
          type: "l4_segment_progress",
          attempt: 1,
          completedSegments: 1,
          totalL3Segments: 1,
          shotsReady: 2,
        },
        {
          type: "l5_gate_report",
          l5Checklist: responseObj.l5Checklist,
        },
        { type: "complete", response: responseObj },
      );
    }

    if (url.endsWith("/storyboard/preview")) {
      previewModes.push(String(body?.mode));
      previews.push(body.storyboard);
      const hasReporterAsset = (body?.storyboard?.assets ?? []).some(
        (a: { name?: string }) => a.name === "记者",
      );
      return Response.json({
        version: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
        projectId: pid,
        eventCursor: 2,
        mode: body?.mode ?? "progressive_workflow",
        progressivePlacement: true,
        workflowId: "wf_l1l5_01",
        title: "1-1 海岛观测站",
        overview: "共 1 场、2 镜",
        sources: [],
        shotCount: body?.storyboard?.scenes?.[0]?.shots?.length ?? 2,
        durationMs: 5000,
        scenes: [],
        timingWarnings: [],
        l5Checklist: {
          passed: hasReporterAsset,
          blockerCount: hasReporterAsset ? 0 : 1 + continuityIssues.length,
          warningCount: 0,
          fastCutTrimShotCount: 2,
          twoSecondFastCutCount: 1,
          speechOverflowShotIds: [],
          unregisteredCharacterNames: hasReporterAsset ? [] : ["记者"],
          items: hasReporterAsset
            ? []
            : [
                ...continuityIssues,
                {
                  id: "l5_unreg_reporter",
                  chain: "chain2_asset",
                  severity: "blocker",
                  code: "l2_unregistered_asset_ref",
                  shotId: "1-1-02",
                  assetKey: "记者",
                  message: "角色「记者」尚未在 L2 建卡登记。",
                  actionKind: "register_l2_character",
                  actionParams: { name: "记者", shotKeys: ["s01_sh002"] },
                },
              ],
        },
        blastRadius: {
          staleShotCount: 1,
          affectedAssetKeys: ["char_01"],
          staleShots: [],
        },
        plannedNodes: {
          totalOperations: 5,
          subjectCount: 2,
          imageDraftCount: 2,
          videoDraftCount: 0,
          audioDraftCount: 0,
          mediaJobsSubmitted: 0,
        },
      });
    }

    if (url.endsWith("/storyboard/rebreak-segment")) {
      rebreakCalls += 1;
      await delayedResponse;
      const incoming = body.storyboard;
      rebreaks.push(incoming);
      const updated = {
        ...incoming,
        scenes: [
          {
            ...incoming.scenes[0],
            shots: [
              ...incoming.scenes[0].shots,
              {
                number: "1-1-02a",
                shotKey: "seg_1-1-seg1_1-1-02a",
                sceneId: "1-1",
                segmentId: "1-1-seg1",
                durationMs: 2000,
                shotSizeAndAngle: "特写·记录本",
                cameraMove: "固定",
                firstFrame: "手里拿着记录本",
                actionAndLanding: "纸页翻到末尾",
                text: "画面：手里拿着记录本",
                sources: [{ assetId: srcId, locator: "R4" }],
              },
            ],
          },
        ],
      };
      return Response.json({
        projectId: pid,
        segmentId: body.segmentId,
        storyboard: updated,
        totalDurationMs: 10000,
        formattedDuration: "00:10",
        timingWarnings: [],
        l5Checklist: {
          passed: true,
          blockerCount: 0,
          warningCount: 0,
          fastCutTrimShotCount: 2,
          twoSecondFastCutCount: 2,
          speechOverflowShotIds: [],
          unregisteredCharacterNames: [],
          items: [],
        },
        blastRadius: {
          staleShotCount: 0,
          affectedAssetKeys: [],
          staleShots: [],
        },
        breakdownMeta: {
          engine: "rule",
          modelName: null,
          harnessValidated: true,
          repairAttempts: 0,
          notes: [],
        },
      });
    }

    if (url.endsWith("/storyboard/place")) {
      placements.push(body.storyboard);
      return Response.json({ projectId: pid, workflowId: "wf_l1l5_01", status: "applied" });
    }
    return projectResponse(pid, "L1-L5 UI Test", srcId, "table.tsv");
  });

  await withStudio(async (ui) => {
    await ui.render(pid, "观测站");

    await ui.script("镜号\t起始时码\t镜长（秒）\n1-1-01\t00:00\t2");

    await ui.step(2, 30);
    const stateStrips = ui.byTestId("drama-l2-states");
    assert.equal(stateStrips.length >= 1, true);
    assert.equal(stateStrips[0]!.textContent.includes("脱去手套裸露双手"), true);

    await ui.step(3, 30);
    await settle(300);
    assert.equal(previewModes[0], "text_only");
    for (const { code, message } of continuityIssues) {
      const issue = ui.container.queryAll((n) => n.getAttribute("data-l5-code") === code)[0];
      assert.ok(issue?.textContent.includes(message));
    }
    assert.equal(ui.byTestId("drama-10col-table").length, 1);
    assert.equal(ui.byTestId("drama-blast-radius").length, 1);

    const getTimecodes = () => ui.byTestId("drama-shot-timecode").map((n) => n.textContent);
    assert.deepEqual(getTimecodes(), ["00:00", "00:02"]);

    const durInputs = ui.byTestId("drama-inline-duration-input");
    await ui.change(durInputs[0]!, "5");
    assert.deepEqual(getTimecodes(), ["00:00", "00:05"]);
    assert.equal(ui.byTestId("drama-episode-timecode-bar")[0]!.textContent.includes("00:08"), true);

    assert.equal(ui.primary().disabled, true);

    await ui.click("drama-l5-register-asset-btn");
    await settle(300);
    assert.equal(ui.primary().disabled, false);

    await ui.click("drama-rebreak-segment-btn");
    await ui.click("drama-rebreak-confirm-btn", 40);
    assert.equal(rebreakCalls, 1);
    assert.equal(ui.primary().disabled, true);
    assert.ok(ui.byClass("cw-drama-step-btn").every((step) => step.disabled));
    assert.ok(ui.byTestId("drama-inline-duration-input").every((field) => field.disabled));
    await act(async () => finishRebreak());
    assert.deepEqual(getTimecodes(), ["00:00", "00:05", "00:08"]);
    await settle(300);
    for (const draft of [previews[0]!, rebreaks[0]!, previews.at(-1)!]) {
      assert.deepEqual(draft.expectedBeatSources, expectedBeatSources);
      assert.equal(draft.style?.maxReferenceImages, 2);
      assert.equal(draft.style?.maxClipDurationMs, 8000);
      assert.equal(draft.l1Constitution?.maxReferenceImages, 2);
      const asset = draft.assets![0]!;
      assert.deepEqual(asset, { ...asset, ...state });
      const prop = draft.assets!.find((a) => a.key === "prop_01")!;
      assert.equal(prop.revision, 2);
      assert.deepEqual(prop.stateEffectiveShots, { sealed: "1-1-01" });
      assert.deepEqual(prop.stateVariants, { sealed: "Tied with string" });
      const first = draft.scenes[0]!.shots[0]!;
      assert.deepEqual(first, { ...first, ...directing });
      assert.equal(first.shotKey, "s01_sh001");
      assert.equal(first.overlayText, "Opening");
      assert.equal(draft.scenes[0]!.shots[1]!.shotProse, "Second action.");
    }

    const toggles = ui.byTestId("drama-shot-edit-toggle");
    await ui.click(toggles[1]!);
    const editor = ui.container.queryAll(
      (n) => n.getAttribute("class") === "cw-drama-shot-editor",
    )[0]!;
    const motion = editor.queryAll((n) => n.tagName === "TEXTAREA")[1]!;
    await ui.change(motion, "Updated action.");
    await settle(300);
    const edited = previews.at(-1)!;
    const [first, second] = edited.scenes[0]!.shots;
    assert.equal(first!.shotProse, directing.shotProse);
    assert.deepEqual(first!.propTransitions, directing.propTransitions);
    assert.deepEqual(first!.propStateRefs, directing.propStateRefs);
    assert.deepEqual(first!.pinnedAssetRevisions, directing.pinnedAssetRevisions);
    assert.equal(first!.clipSceneBlocking, undefined);
    assert.equal(first!.clipAudioDirection, undefined);
    assert.equal(second!.shotProse, undefined);
    assert.equal(second!.actionAndLanding, "Updated action.");
    assert.equal(second!.beatGroupId, directing.beatGroupId);
    await ui.click(ui.primary(), 30);
    assert.deepEqual(placements, [edited]);
  });
});

test("live cards and the storyboard display asset names instead of internal IDs", async (ctx) => {
  const pid = "88888888-7777-4666-8555-444444444444";
  const srcId = "99999999-8888-4777-8666-555555555555";
  const flashId = "aaaaaaaa-9999-4888-8777-666666666666";

  const stream = liveDraft();

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/storyboard/draft/stream")) {
      return stream.response();
    }
    if (url.endsWith("/storyboard/preview")) {
      return Response.json({
        version: "bbbbbbbb-aaaa-4999-8888-777777777777",
        projectId: pid,
        eventCursor: 2,
        mode: "progressive_workflow",
        progressivePlacement: true,
        workflowId: "wf_telecine_01",
        title: "观测站",
        overview: "共 1 场 1 镜",
        sources: [],
        shotCount: 1,
        durationMs: 3500,
        scenes: [],
        timingWarnings: [],
        plannedNodes: {
          totalOperations: 4,
          subjectCount: 2,
          imageDraftCount: 1,
          videoDraftCount: 0,
          audioDraftCount: 0,
          mediaJobsSubmitted: 0,
        },
      });
    }
    return projectResponse(pid, "Telecine Test", srcId, "script.txt");
  });

  await withStudio(async (ui) => {
    await ui.render(pid, "观测站", { models: [flashModel(flashId)] });

    await ui.script("场 1-1 观测站\n林恩（冷酷）：水位上升了！");

    await ui.step(2, 20);

    await act(async () => {
      stream.push({
        type: "anchoring_done",
        parseMode: "llm",
        modelName: "deepseek-flash",
        inputMode: "narrative_screenplay",
        totalSegments: 2,
        charCount: 30,
        segments: [
          { id: "seg_001", locator: "L1", kind: "scene_heading", preview: "场 1-1 观测站" },
          { id: "seg_002", locator: "L2", kind: "dialogue", preview: "林恩：水位上升了！" },
        ],
      });
      stream.push({
        type: "llm_delta",
        attempt: 1,
        currentPhase: "staging_shots",
        receivedChars: 480,
        receivedTokens: 140,
        totalSegments: 2,
        coveredSegmentIndex: 1,
        activeSegmentId: "seg_002",
        latestAssets: [
          { key: "char_01", kind: "character", name: "林恩" },
          { key: "char_02", kind: "character", name: "队员们" },
          { key: "scene_01", kind: "scene", name: "海岛观测站" },
          { key: "prop_01", kind: "prop", name: "测量仪" },
        ],
        latestL3Segments: [
          {
            id: "1-1-seg1",
            sceneId: "1-1",
            function: "钩子",
            event: "林恩开始记录潮位",
            budgetSec: 10,
          },
        ],
        latestShots: [
          {
            number: "1-1-01",
            sceneTitle: "场 1-1 观测站",
            shotSizeAndAngle: "中全景·仰拍",
            durationMs: 6000,
            visualSnippet: "@scene_01 内，@char_01 凝视 @prop_01 定格",
            segmentIds: ["seg_001"],
          },
        ],
        streamingPreview: {
          kind: "shot",
          number: "1-1-02",
          shotSizeAndAngle: "近景·平视",
          visualText: "@scene_01 旋梯旁，@char_01 抬手看表",
          dialogueText: "水位上升了！",
        },
      });
      await wait(25);
    });

    assert.equal(
      ui.container.queryAll((n) =>
        (n.getAttribute("class") ?? "").split(/\s+/).includes("cw-drama-fullpage"),
      ).length,
      1,
    );
    assert.equal(ui.byTestId("drama-back-to-canvas").length, 1);
    const stageText = ui.text("drama-vfx-stage");
    assert.equal(stageText.includes("REC"), false);
    assert.equal(stageText.includes("tok/s"), false);
    assert.equal(stageText.includes("00:00:"), false);
    assert.equal(ui.byClass("cw-drama-inline-ref-pill").length, 0);

    const assetsZoneText = ui.text("drama-live-assets");
    assert.equal(assetsZoneText.includes("林恩"), true);
    assert.equal(assetsZoneText.includes("海岛观测站"), true);
    assert.match(assetsZoneText, /另识别\s*2\s*项|2 prop & secondary/);

    const shotCardText = ui.text("drama-live-shot-card");
    assert.equal(shotCardText.includes("海岛观测站内，林恩凝视测量仪定格"), true);
    assert.equal(shotCardText.includes("@scene_01"), false);
    assert.equal(shotCardText.includes("@char_01"), false);

    const devCardText = ui.text("drama-live-developing-card");
    assert.equal(devCardText.includes("1-1-02"), true);
    assert.equal(devCardText.includes("海岛观测站"), true);
    assert.equal(devCardText.includes("@scene_01"), false);

    await act(async () => {
      stream.push({
        type: "complete",
        response: {
          projectId: pid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            title: "观测站",
            overview: "共 1 场 1 镜",
            assets: [
              { key: "char_01", kind: "character", name: "林恩", description: "领队" },
              { key: "char_02", kind: "character", name: "队员们", description: "群演队员" },
              { key: "scene_01", kind: "scene", name: "海岛观测站", description: "大厅" },
              { key: "prop_01", kind: "prop", name: "测量仪", description: "仪器" },
            ],
            scenes: [
              {
                sceneId: "1-1",
                title: "场 1-1 观测站",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    durationMs: 6000,
                    characterKeys: ["char_01"],
                    sceneKey: "scene_01",
                    propKeys: ["prop_01"],
                    firstFrame: "@scene_01 内，@char_01 凝视前方定格",
                    actionAndLanding: "@char_01 合上记录本",
                    text: "画面：测量室",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
          breakdownMeta: {
            engine: "llm",
            modelConfigId: flashId,
            modelName: "deepseek-flash",
            harnessValidated: true,
            repairAttempts: 0,
            notes: [],
          },
        },
      });
      stream.close();
      await wait(30);
    });

    assert.equal(ui.byTestId("drama-secondary-assets-toggle").length, 1);
    assert.equal(ui.byClass("cw-drama-asset-card").length, 2);

    await ui.step(3, 30);
    const tableText = ui.text("drama-10col-table");
    assert.equal(tableText.includes("海岛观测站"), true);
    assert.equal(tableText.includes("林恩"), true);
    assert.equal(tableText.includes("@scene_01"), false);
    assert.equal(tableText.includes("@char_01"), false);
  });
});

function durationChecklist(actualSec: number, targetSec = 60) {
  const over = targetSec > 0 && actualSec > targetSec * 1.2;
  return {
    passed: true,
    qualityPassed: !over,
    blockerCount: 0,
    warningCount: over ? 1 : 0,
    fastCutTrimShotCount: 0,
    twoSecondFastCutCount: 0,
    targetDurationSec: targetSec,
    actualDurationSec: actualSec,
    episodeOverBudget: over,
    overBudgetPct: over ? Math.round(((actualSec - targetSec) / targetSec) * 1000) / 10 : 0,
    excessSec: over ? Math.round((actualSec - targetSec) * 10) / 10 : 0,
    speechOverflowShotIds: [],
    unregisteredCharacterNames: [],
    items: [],
  };
}

function durationPreview(
  storyboard: DramaStoryboard,
  context: { version: string; projectId: string; eventCursor: number },
  trimProposals: unknown[] = [],
) {
  const shots = storyboard.scenes.flatMap((scene) => scene.shots);
  const totalMs = shots.reduce((total, shot) => total + shot.durationMs, 0);
  const checklist = durationChecklist(
    Math.round(totalMs / 100) / 10,
    storyboard.style?.targetEpisodeDurationSec ?? 60,
  );
  return Response.json({
    ...context,
    title: storyboard.title,
    overview: "",
    sources: [],
    shotCount: shots.length,
    durationMs: totalMs,
    scenes: [],
    timingWarnings: [],
    l5Checklist: {
      ...checklist,
      trimProposals: checklist.episodeOverBudget ? trimProposals : [],
    },
  });
}

test("readback and verification failures stay visible when reviewing a trim proposal", async (ctx) => {
  const pid = "99999999-8888-4777-8666-555555555555";
  const srcId = "aaaaaaaa-8888-4777-8666-555555555555";
  const flashId = "bbbbbbbb-8888-4777-8666-555555555555";
  let capturedDraftStyle: Record<string, unknown> | null = null;
  let previewCallCount = 0;
  const deleteProposal = {
    id: "trim_del_03",
    action: "delete",
    shotNumbers: ["1-1-03"],
    segmentId: "1-1-seg1",
    currentSec: 24,
    proposedSec: 0,
    savedSec: 24,
    reason: "镜 1-1-03 为无对白纯空镜（24.0s），可直接删减。",
    narrativeImpact: "不损失任何口播对白与主线因果，预计省下 24.0s。",
  };

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/api/session")) {
      return Response.json({ sessionId: "cccccccc-8888-4777-8666-555555555555" });
    }
    if (url.endsWith("/storyboard/draft/stream")) {
      const reqJson = JSON.parse(String(init?.body ?? "{}")) as {
        style?: Record<string, unknown>;
      };
      capturedDraftStyle = reqJson.style ?? null;
      return draftEvents({
        type: "complete",
        response: {
          projectId: pid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            title: "双层核验测试剧",
            overview: "共 1 场 3 镜",
            assets: [
              {
                key: "char_01",
                kind: "character",
                name: "沈岚",
                description: "女刑警",
              },
              {
                key: "scene_01",
                kind: "scene",
                name: "审讯室",
                description: "冷光审讯室",
              },
            ],
            l1Constitution: {
              aspectRatio: "9:16",
              minClipDurationSec: 4,
              maxClipDurationSec: 15,
              targetEpisodeDurationSec: 60,
              visualToneTerms: [],
              narrativeArc: "冲突->反转",
              positiveNorms: "1. 严守 9:16",
              compiledText: "1. 严守 9:16；目标时长 60s",
            },
            l3Segments: [
              {
                id: "1-1-seg1",
                sceneId: "1-1",
                sceneTitle: "场1 审讯室",
                function: "conflict",
                event: "沈岚追问证物去向",
                emotionCurve: "压迫->僵持",
                budgetSec: 60,
                shotIds: ["1-1-01", "1-1-02", "1-1-03"],
              },
            ],
            scenes: [
              {
                sceneId: "1-1",
                title: "场1 审讯室",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s1_1",
                    durationMs: 32000,
                    characterKeys: ["char_01"],
                    sceneKey: "scene_01",
                    firstFrame: "@scene_01 内，@char_01 凝视桌面定格",
                    actionAndLanding: "@char_01 推过证物袋落定",
                    dialogue: "昨晚十一点你在哪里？",
                    text: "画面：审讯室",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                  {
                    number: "1-1-02",
                    shotKey: "s1_2",
                    durationMs: 28000,
                    characterKeys: ["char_01"],
                    sceneKey: "scene_01",
                    firstFrame: "@scene_01 铁桌旁，@char_01 抱臂静立",
                    actionAndLanding: "@char_01 微倾身体盯视对面",
                    dialogue: null,
                    text: "画面：反应空镜",
                    sources: [{ assetId: srcId, locator: "L2" }],
                  },
                  {
                    number: "1-1-03",
                    shotKey: "s1_3",
                    durationMs: 24000,
                    characterKeys: ["char_01"],
                    sceneKey: "scene_01",
                    firstFrame: "@scene_01 挂钟特写定格",
                    actionAndLanding: "秒针走过整点落定",
                    dialogue: null,
                    text: "画面：挂钟过渡",
                    sources: [{ assetId: srcId, locator: "L3" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
          readbackVerification: {
            passed: false,
            stage: "draft",
            checkedCounts: { scenes: 1, shots: 3, assets: 2 },
            discrepancies: [
              {
                code: "draft_unknown_asset_ref",
                targetId: "1-1-03",
                expected: "registered L2 key",
                actual: "@prop_99",
                message: "回读核验：镜头 1-1-03 引用了未持久化的资产键 @prop_99。",
              },
            ],
            summary: "分镜草稿回读核验发现 1 处不一致。",
          },
          l5Checklist: {
            ...durationChecklist(84),
            warningCount: 2,
            missingDialogueCount: 1,

            items: [
              {
                id: "l5_missing_dlg",
                chain: "chain1_narrative",
                severity: "warning",
                code: "l5_missing_spoken_dialogue",
                message: "剧本第 L4 句台词（沈岚：「监控已经拍下了一切。」）未在当前分镜中覆盖。",
              },
              {
                id: "l5_over_budget",
                chain: "chain3_timing",
                severity: "warning",
                code: "l5_episode_over_budget",
                message:
                  "当前全集总时长 84.0s 超出单集目标时长 60s 的 +20% 上限（+40.0%，超出 24.0s）。",
              },
            ],
            trimProposals: [deleteProposal],
          },
          breakdownMeta: {
            engine: "llm",
            modelConfigId: flashId,
            modelName: "deepseek-flash",
            harnessValidated: false,
            repairAttempts: 1,
            notes: [
              "模型输出仍余 1 项未闭合台词核验项，已如实保留原稿供核查修改，未做后台假文本伪造。",
            ],
          },
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      previewCallCount += 1;
      const { storyboard } = JSON.parse(String(init?.body));
      return durationPreview(
        storyboard,
        { version: "dddddddd-8888-4777-8666-555555555555", projectId: pid, eventCursor: 1 },
        [{ ...deleteProposal, narrativeImpact: "预计省下 24.0s。" }],
      );
    }
    return projectResponse(pid, "双层核验测试剧", srcId, "script.txt");
  });

  await withStudio(async (ui) => {
    const notifications: string[] = [];
    await ui.render(pid, "双层核验测试剧", {
      models: [flashModel(flashId)],
      onNotify: (msg) => notifications.push(msg),
    });
    await ui.locale("zh-CN");

    const targetBtns = ui.container.queryAll((n) => n.getAttribute("data-target-sec") === "60");
    assert.equal(targetBtns.length, 1);
    await ui.click(targetBtns[0]!);

    await ui.script("## 场1 审讯室\n沈岚：昨晚十一点你在哪里？\n沈岚：监控已经拍下了一切。");

    await ui.step(3, 260);

    assert.equal(capturedDraftStyle?.stylePreset, "none");
    assert.equal(capturedDraftStyle?.stylePrompt, "");
    assert.equal(capturedDraftStyle?.targetEpisodeDurationSec, 60);

    const layer1Text = ui.text("drama-layer1-readback");
    assert.equal(layer1Text.includes("产物回读发现 1 处持久化差异"), true);
    assert.equal(layer1Text.includes("@prop_99"), true);

    const unverifiedText = ui.text("drama-unverified-draft-notice");
    assert.equal(unverifiedText.includes("未闭合核验项"), true);

    const boundaryText = ui.text("drama-human-ai-boundary");
    assert.equal(boundaryText.includes("我检文字层，你检画面层"), true);
    assert.equal(boundaryText.includes("视觉质量"), true);

    const trimBoxBefore = ui.byTestId("drama-trim-proposals");
    assert.equal(trimBoxBefore.length, 1);
    assert.equal((trimBoxBefore[0]?.textContent ?? "").includes("+40%"), true);

    await ui.click("drama-adopt-trim-btn", 320);

    assert.equal(previewCallCount >= 1, true);
    assert.equal(
      notifications.some((m) => m.includes("1-1-03")),
      true,
    );
    assert.equal(ui.byTestId("drama-trim-proposals").length, 0);
  });
});

test("duration readback tracks trims, edits, tightening and a switch to natural duration", async (ctx) => {
  const pid = "12345678-8888-4777-8666-555555555555";
  const srcId = "22345678-8888-4777-8666-555555555555";
  const lastPreviewTargets: Array<number | null | undefined> = [];
  const tighten = (number: string, savedSec: number, targetDurationMs: number) => ({
    id: "trim-tighten-" + number,
    action: "tighten",
    shotNumbers: [number],
    savedSec,
    targetDurationMs,
    reason: "收紧 " + number + " 尾音留白",
    narrativeImpact: "原句保留",
  });

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/api/session")) {
      return Response.json({ sessionId: "32345678-8888-4777-8666-555555555555" });
    }
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: pid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            title: "极简收紧同步验证",
            overview: "共 2 场 3 镜",
            style: {
              aspectRatio: "9:16",
              stylePreset: "none",
              stylePrompt: "",
              targetEpisodeDurationSec: 60,
            },
            assets: [
              { key: "char_01", kind: "character", name: "林夏", description: "女主" },
              { key: "scene_01", kind: "scene", name: "候车厅", description: "车站大厅" },
            ],
            scenes: [
              {
                sceneId: "1-1",
                title: "场 1-1 夜 内 候车厅",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s1_1",
                    durationMs: 31000,
                    characterKeys: ["char_01"],
                    sceneKey: "scene_01",
                    firstFrame: "@scene_01 内，@char_01 望向检票口定格",
                    actionAndLanding: "@char_01 递出车票落定",
                    dialogue:
                      "今天这班末班列车一旦错过我们就再也回不去南城老家了，你现在立刻拿着这张车票进站上车，不要再管我了，听明白了吗？",
                    text: "画面：候车厅",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                  {
                    number: "1-1-02",
                    shotKey: "s1_2",
                    durationMs: 28000,
                    characterKeys: ["char_01"],
                    sceneKey: "scene_01",
                    firstFrame: "@scene_01 长椅旁，@char_01 低头收伞定格",
                    actionAndLanding: "@char_01 转身走向雨夜玻璃门落定",
                    dialogue:
                      "三年前在站台没能对你说出口的那句抱歉，今晚总算可以当面还给你了，往后的路你要自己好好走下去，千万别回头看。",
                    text: "画面：长椅旁",
                    sources: [{ assetId: srcId, locator: "L2" }],
                  },
                ],
              },
              {
                sceneId: "1-2",
                title: "场 1-2 夜 外 站台",
                shots: [
                  {
                    number: "1-2-01",
                    shotKey: "s2_1",
                    durationMs: 26000,
                    characterKeys: ["char_01"],
                    sceneKey: "scene_01",
                    firstFrame: "@scene_01 站台尽头，@char_01 驻足回望定格",
                    actionAndLanding: "@char_01 挥手告别落定",
                    dialogue:
                      "列车马上就要发车了，等明年春天花开的时候我们一定会在南城重逢，答应我一定要平安抵达终点站，保重身体！",
                    text: "画面：站台",
                    sources: [{ assetId: srcId, locator: "L3" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
          readbackVerification: {
            passed: true,
            stage: "draft",
            checkedCounts: { scenes: 2, shots: 3, assets: 2 },
            discrepancies: [],
            summary: "旧静态回读摘要 01:10（不应被直接陈旧展示）",
          },
          l5Checklist: {
            ...durationChecklist(85),
            spokenDialogueFloorSec: 49.5,
            totalTightenableSec: 35.5,

            items: [
              {
                id: "c3-episode-over-budget",
                chain: "chain3_timing",
                severity: "warning",
                code: "l1_episode_duration_over_budget",
                message: "全集总时长 85.0s 超出目标 60s。",
              },
            ],
            trimProposals: [
              tighten("1-1-01", 14, 17000),
              tighten("1-1-02", 11.5, 16500),
              tighten("1-2-01", 10, 16000),
            ],
          },
          breakdownMeta: {
            engine: "rule",
            harnessValidated: true,
            repairAttempts: 0,
            notes: [],
          },
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      const { storyboard }: { storyboard: DramaStoryboard } = JSON.parse(String(init?.body));
      lastPreviewTargets.push(storyboard.style?.targetEpisodeDurationSec);
      return durationPreview(storyboard, {
        version: "42345678-8888-4777-8666-555555555555",
        projectId: pid,
        eventCursor: 2,
      });
    }
    return projectResponse(pid, "极简收紧同步验证", srcId, "script.txt");
  });

  await withStudio(async (ui) => {
    await ui.render(pid, "极简收紧同步验证");

    assert.equal(
      ui.container.queryAll((n) => n.getAttribute("data-target-sec") === "240").length,
      1,
    );
    assert.equal(ui.container.queryAll((n) => n.getAttribute("data-target-sec") === "0").length, 1);
    const target60 = ui.container.queryAll((n) => n.getAttribute("data-target-sec") === "60")[0]!;
    await ui.click(target60);

    await ui.script("## 场1 候车厅\n林夏：测试剧本正文。");

    await ui.step(3, 40);

    assert.equal(ui.byTestId("drama-l5-checklist").length, 0);
    const row1Bar = () => ui.byTestId("drama-episode-timecode-bar")[0]!;
    assert.equal(row1Bar().textContent.includes("01:25"), true);

    await ui.click("drama-verify-details-toggle");
    const layer1TextBefore = ui.text("drama-layer1-readback");
    assert.equal(layer1TextBefore.includes("01:25"), true);
    assert.equal(layer1TextBefore.includes("01:10"), false);

    await ui.click("drama-adopt-trim-btn");
    assert.equal(row1Bar().textContent.includes("01:11"), true);
    assert.equal(ui.text("drama-layer1-readback").includes("01:11"), true);

    const durInputs = ui.byTestId("drama-inline-duration-input");
    await ui.change(durInputs[2]!, "35");
    assert.equal(row1Bar().textContent.includes("01:20"), true);

    const tightenAllBtn = ui.byTestId("drama-tighten-all-btn")[0];
    assert.ok(tightenAllBtn, "Expected 1-click tighten-all button when slack exists");
    await ui.click(tightenAllBtn);
    assert.equal(ui.byTestId("drama-tighten-all-btn").length, 0);
    assert.equal(ui.byTestId("drama-tightened-feedback").length, 1);

    const targetSelect = ui.byTestId("drama-adjust-target-duration")[0]!;
    await ui.change(targetSelect, "0");
    await settle(320);
    assert.equal(lastPreviewTargets.at(-1), 0);
  });
});

test("model changes refresh the reference budget and placement starts no jobs", async (ctx) => {
  const pid = "88888888-1111-4222-8333-999999999999";
  const museImageId = "7f3d8d36-3126-4b67-8b34-988d5b294e4d";
  const anchor1Id = "aaaaaaaa-0001-4000-8000-000000000001";
  const anchor2Id = "aaaaaaaa-0002-4000-8000-000000000002";
  const anchor3Id = "aaaaaaaa-0003-4000-8000-000000000003";
  const srcId = "dddddddd-1111-4222-8333-eeeeeeeeeeee";

  const museImageModel = {
    id: museImageId,
    name: "Meta: Muse Image 2",
    kind: "image" as const,
    protocol: "openrouter" as const,
    connectionType: "api" as const,
    modelId: "meta/muse-image-2",
    url: "https://openrouter.ai/api/v1",
    hasKey: true,
    proxyMode: "direct" as const,
    availability: { status: "available" as const },
    inputRules: {
      profile: "openrouter-image",
      allowedKinds: ["text", "image"] as const,
      maxImages: 10,
      maxVideos: 0,
      maxAudios: 0,
      imageBytes: 20 * 1024 * 1024,
      videoBytes: 0,
      requestBytes: 64 * 1024 * 1024,
      videoModes: [] as const,
    },
  };

  const previewImageModelIds: Array<string | null | undefined> = [];
  const unexpectedWrites: string[] = [];
  let placeCalls = 0;

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return Response.json({
        projectId: pid,
        storyboard: {
          title: "Studio preview",
          overview: "Test",
          assets: [
            {
              key: "char_1",
              kind: "character",
              name: "Nova",
              description: "Lead",
            },
            {
              key: "scene_1",
              kind: "scene",
              name: "Hall",
              description: "Main hall",
            },
            { key: "prop_1", kind: "prop", name: "Key", description: "Iron" },
            { key: "prop_10", kind: "prop", name: "Mug", description: "Glass" },
          ],
          scenes: [
            {
              sceneId: "1-1",
              title: "Scene 1 Hall",
              shots: [
                {
                  number: "1-1-01",
                  shotKey: "s1_01",
                  durationMs: 4000,
                  text: "Nova: Ready.",
                  sources: [{ assetId: srcId, locator: "L1" }],
                  characterKeys: ["char_1"],
                  sceneKey: "scene_1",
                  speakerKey: "char_1",
                  dialogue: "Ready.",
                  propKeys: ["prop_10"],
                  propTransitions: [
                    { assetKey: "@prop_1", location: "held", holderRef: "@char_1" },
                  ],
                },
              ],
            },
          ],
        },
        sources: [
          {
            assetId: srcId,
            name: "script.md",
            revision: 1,
            fingerprint: `sha256:${"a".repeat(64)}`,
          },
        ],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      previewImageModelIds.push(body?.storyboard?.style?.imageModelConfigId ?? null);
      return Response.json({
        version: "bbbbbbbb-1111-4222-8333-cccccccccccc",
        mode: "progressive_workflow",
        title: "Pilot",
        l5Checklist: {
          items: [{ severity: body.storyboard.style.imageModelConfigId ? "warning" : "blocker", code: "l5_prop_location_conflict", message: "Check continuity" }],
        },
        progressivePlacement: true,
        resolvedCapabilities: { videoModel: { directReferenceVideo: true } },
        clipPlans: [
          {
            sceneIndex: 1,
            subShotNumbers: ["1-1-01"],
            attachedReferenceKeys: ["char_1", "scene_1", "prop_1"],
            droppedReferenceKeys: ["prop_10"],
          },
        ],
        overview: "Test",
        shotCount: 1,
        durationMs: 4000,
        formattedDuration: "00:04",
        plannedNodes: {
          imageDraftCount: 3,
          videoDraftCount: 0,
          audioDraftCount: 0,
          mediaJobsSubmitted: 0,
        },
      });
    }
    if (url.endsWith("/storyboard/place")) {
      placeCalls += 1;
      return Response.json({
        commandId: body?.operationId,
        projectId: pid,
        status: "applied",
        mode: "progressive_workflow",
        workflowId: "wf_dual_cta",
        eventCursor: 10,
        placedItemIds: [anchor1Id, anchor2Id, anchor3Id],
        assetPlacements: [
          {
            key: "char_1",
            kind: "character",
            name: "Nova",
            anchorImageItemId: anchor1Id,
            referenceItemId: anchor1Id,
            subjectItemId: null,
            preset: "three-view",
          },
          {
            key: "scene_1",
            kind: "scene",
            name: "Hall",
            anchorImageItemId: anchor2Id,
            referenceItemId: anchor2Id,
            subjectItemId: null,
            preset: "none",
          },
          {
            key: "prop_1",
            kind: "prop",
            name: "Key",
            anchorImageItemId: anchor3Id,
            referenceItemId: anchor3Id,
            subjectItemId: null,
            preset: "none",
          },
        ],
        shotPlacements: [],
      });
    }
    if (url.endsWith("/commands") && body?.type === "asset.writeText") {
      return Response.json({
        commandId: body.commandId,
        status: "applied",
        eventCursor: 2,
        changed: [
          {
            objectType: "asset",
            id: srcId,
            revision: 1,
          },
        ],
      });
    }
    if (init?.method === "POST") unexpectedWrites.push(url);
    return projectResponse(pid, "Pilot", srcId);
  });

  await withStudio(async (ui) => {
    const renderModal = (models: unknown[]) =>
      ui.render(pid, "Studio preview", {
        models: models as never,
        onBackendPlaced: async () => {},
      });
    await renderModal([]);

    await ui.script("## Scene 1 Hall\nNova: Ready.");

    await ui.step(3, 40);
    await settle(550);

    const draftOnlyBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
    assert.equal(draftOnlyBtn().disabled, true);

    await renderModal([museImageModel]);
    await settle(360);
    assert.equal(previewImageModelIds.includes(museImageId), true);
    const refBadge = ui.byClass("cw-drama-cast-micro")[0]!;
    const [attached, dropped] = (refBadge.getAttribute("title") ?? "").split("\n");
    assert.match(attached!, /Nova, Hall, Key/);
    assert.doesNotMatch(attached!, /Mug/);
    assert.match(dropped!, /Mug/);
    assert.equal(draftOnlyBtn().disabled, false);
    await ui.click(draftOnlyBtn(), 40);
    assert.equal(placeCalls, 1);
    assert.deepEqual(unexpectedWrites, []);
  });
});

test("model selection respects availability and preserves deliberate user choices", () => {
  const baseImageRules = {
    profile: "openai-images",
    allowedKinds: ["text", "image"],
    maxImages: 4,
    maxVideos: 0,
    maxAudios: 0,
    videoModes: [],
  };
  const makeAvailability = (
    configId: string,
    modelId: string,
    status: "available" | "unknown" | "unavailable",
    reasonCode: string,
  ) => ({
    configId,
    modelId,
    identity: `id:${configId}`,
    autoCheck: false,
    status,
    reasonCode,
    checkedAt: Date.now(),
    expiresAt: Date.now() + 600_000,
    revision: `rev:${configId}:${status}`,
    operations: [],
  });

  const cloudId = "11111111-1111-4111-8111-111111111111";
  const localId = "22222222-2222-4222-8222-222222222222";
  const makeCloud = (status: "available" | "unknown" | "unavailable", reasonCode: string) => ({
    id: cloudId,
    kind: "image" as const,
    url: "https://api.example.com/v1",
    modelId: "cloud-image-alpha",
    connectionType: "api" as const,
    protocol: "openrouter" as const,
    authMode: "bearer" as const,
    proxyMode: "system" as const,
    storageReady: true,
    inputRules: baseImageRules,
    availability: makeAvailability(cloudId, "cloud-image-alpha", status, reasonCode),
  });
  const makeLocal = (status: "available" | "unknown" | "unavailable", reasonCode: string) => ({
    id: localId,
    kind: "image" as const,
    url: "http://127.0.0.1:18099/v1",
    modelId: "local-image-beta",
    connectionType: "self_hosted" as const,
    protocol: "openai" as const,
    authMode: "none" as const,
    proxyMode: "direct" as const,
    storageReady: true,
    inputRules: baseImageRules,
    availability: makeAvailability(localId, "local-image-beta", status, reasonCode),
  });

  assert.equal(
    resolveDefaultModelConfigId("image", [
      makeCloud("unavailable", "quota_exceeded"),
      makeLocal("unknown", "not_checked"),
    ] as never),
    localId,
  );

  assert.equal(
    resolveDefaultModelConfigId("image", [
      makeLocal("unavailable", "connection_failed"),
      makeCloud("available", "supported"),
    ] as never),
    cloudId,
  );

  const bothAvailableLocalFirst = [
    makeLocal("available", "supported"),
    makeCloud("available", "supported"),
  ] as never;
  assert.equal(
    resolveDefaultModelConfigId("image", bothAvailableLocalFirst, {
      explicitId: cloudId,
    }),
    cloudId,
  );
  assert.equal(
    resolveDefaultModelConfigId("image", bothAvailableLocalFirst, {
      projectNodes: [
        {
          type: "image",
          data: { settings: { modelConfigId: cloudId } },
        },
      ],
    }),
    cloudId,
  );
  assert.equal(
    resolveDefaultModelConfigId("image", [
      makeCloud("available", "supported"),
      makeLocal("available", "supported"),
    ] as never),
    cloudId,
  );
  assert.equal(resolveDefaultModelConfigId("image", bothAvailableLocalFirst), localId);

  const modelsAfter402 = [
    makeCloud("unavailable", "quota_exceeded"),
    makeLocal("available", "supported"),
  ] as never;
  const baseInitialStyle = {
    aspectRatio: "9:16" as const,
    stylePreset: "none" as const,
    stylePrompt: "",
    imageModelConfigId: localId,
    videoModelConfigId: null,
    speechModelConfigId: null,
  };
  const restoredStyle = {
    cachedStyle: { ...baseInitialStyle, imageModelConfigId: cloudId },
    initialStyle: baseInitialStyle,
    hasCachedScenes: true,
    serviceModels: modelsAfter402,
  };
  const healedStaleDraft = sanitizeRestoredDramaStyleModelIds({
    ...restoredStyle,
    userChangedModelFields: {},
  });
  assert.equal(healedStaleDraft.style?.imageModelConfigId, localId);
  assert.deepEqual(healedStaleDraft.restoredUserChangedFields, {});

  const preservedUserChoice = sanitizeRestoredDramaStyleModelIds({
    ...restoredStyle,
    userChangedModelFields: { imageModelConfigId: true },
  });
  assert.equal(preservedUserChoice.style?.imageModelConfigId, cloudId);
  assert.deepEqual(preservedUserChoice.restoredUserChangedFields, {
    imageModelConfigId: true,
  });

  const deferredWhileCatalogLoading = sanitizeRestoredDramaStyleModelIds({
    cachedStyle: { ...baseInitialStyle, imageModelConfigId: cloudId },
    initialStyle: { ...baseInitialStyle, imageModelConfigId: null },
    hasCachedScenes: true,
    userChangedModelFields: { imageModelConfigId: true },
    serviceModels: [],
  });
  assert.equal(
    deferredWhileCatalogLoading.style?.imageModelConfigId,
    cloudId,
  );
  assert.deepEqual(deferredWhileCatalogLoading.restoredUserChangedFields, {
    imageModelConfigId: true,
  });
});

test("computeBreakdownSceneProgress tracks active scene in no-heading fallback instead of jumping to total", () => {
  const displaySegments = [
    { id: "seg_001", locator: "L1", kind: "action", preview: "Rain falls." },
    { id: "seg_002", locator: "L2", kind: "action", preview: "Door opens." },
    { id: "seg_003", locator: "L3", kind: "action", preview: "Roof chase." },
  ];
  const liveL3Segments = [
    { id: "1-1-seg1", sceneId: "1-1", function: "setup", event: "A", budgetSec: 8 },
    { id: "1-2-seg1", sceneId: "1-2", function: "conflict", event: "B", budgetSec: 8 },
    { id: "1-3-seg1", sceneId: "1-3", function: "climax", event: "C", budgetSec: 8 },
  ];
  const onFirstShot = computeBreakdownSceneProgress({
    displaySegments,
    liveL3Segments,
    liveShots: [
      {
        number: "1-1-01",
        sceneTitle: "Scene 1",
        durationMs: 4000,
        visualSnippet: "Rain",
        segmentIds: ["1-1-seg1"],
        segmentId: "1-1-seg1",
      },
    ],
    activeSegmentCursorIndex: 0,
    coveredSegmentIndex: 1,
    vfxCompleting: false,
    liveStage: "staging_shots",
  });
  assert.deepEqual(onFirstShot, { current: 1, total: 3 });

  const onSecondScene = computeBreakdownSceneProgress({
    displaySegments,
    liveL3Segments,
    liveShots: [
      {
        number: "1-2-01",
        sceneTitle: "Scene 2",
        durationMs: 4000,
        visualSnippet: "Door",
        segmentIds: ["1-2-seg1"],
        segmentId: "1-2-seg1",
      },
    ],
    activeSegmentCursorIndex: 1,
    coveredSegmentIndex: 2,
    vfxCompleting: false,
    liveStage: "staging_shots",
  });
  assert.deepEqual(onSecondScene, { current: 2, total: 3 });

  const onComplete = computeBreakdownSceneProgress({
    displaySegments,
    liveL3Segments,
    liveShots: [],
    activeSegmentCursorIndex: 0,
    coveredSegmentIndex: 3,
    vfxCompleting: false,
    liveStage: "complete",
  });
  assert.deepEqual(onComplete, { current: 3, total: 3 });
});

test("cached draft model selection survives mount before model catalog loads", async (ctx) => {
  const pid = "aaaaaaaa-1111-4111-8111-111111111111";
  const srcId = "bbbbbbbb-2222-4222-8222-222222222222";
  const defaultImgId = "cccccccc-3333-4333-8333-333333333333";
  const chosenImgId = "dddddddd-4444-4444-8444-444444444444";

  const makeImageModel = (id: string, modelId: string) => ({
    id,
    kind: "image" as const,
    url: "https://api.example.com/v1",
    modelId,
    connectionType: "api" as const,
    protocol: "openai" as const,
    authMode: "bearer" as const,
    proxyMode: "direct" as const,
    storageReady: true,
    inputRules: {
      profile: "openai-images",
      allowedKinds: ["text", "image"],
      maxImages: 4,
      maxVideos: 0,
      maxAudios: 0,
      videoModes: [],
    },
    availability: {
      configId: id,
      modelId,
      identity: `id:${id}`,
      autoCheck: false,
      status: "available" as const,
      reasonCode: "supported",
      checkedAt: Date.now(),
      expiresAt: Date.now() + 600_000,
      revision: "r1",
      operations: [],
    },
  });

  ctx.mock.method(globalThis, "fetch", async () => projectResponse(pid, "Deferred Catalog", srcId));

  await withStudio(async (ui) => {
    writeLocalWorkingDraft(pid, {
      storyboard: {
        title: "Delayed Catalog Episode",
        overview: "One shot.",
        style: {
          aspectRatio: "9:16",
          stylePreset: "none",
          stylePrompt: "",
          imageModelConfigId: chosenImgId,
          videoModelConfigId: null,
          speechModelConfigId: null,
        },
        assets: [],
        scenes: [
          {
            sceneId: "1-1",
            title: "Scene 1",
            shots: [
              {
                number: "1-1-01",
                shotKey: "s01_01",
                sceneId: "1-1",
                durationMs: 4000,
                text: "Opening shot.",
                sources: [{ assetId: srcId, locator: "L1" }],
              },
            ],
          },
        ],
      },
      scriptText: "## Scene 1\nOpening shot.",
      scriptEditedSinceUpload: false,
      analyzedScriptSig: JSON.stringify(["## Scene 1\nOpening shot.", []]),
      attachments: [],
      sourceAssetIds: [srcId],
      parseMode: "rule",
      llmModelConfigId: null,
      userEditedTitle: true,
      userChangedModelFields: { imageModelConfigId: true },
      updatedAt: new Date().toISOString(),
    });

    await ui.render(pid, "Deferred Catalog", { models: [] });
    await settle(360);
    const savedBeforeCatalog = readLocalWorkingDraft(pid);
    assert.equal(savedBeforeCatalog?.storyboard.style?.imageModelConfigId, chosenImgId);
    assert.equal(savedBeforeCatalog?.userChangedModelFields?.imageModelConfigId, true);

    await ui.render(pid, "Deferred Catalog", {
      models: [
        makeImageModel(defaultImgId, "default-image"),
        makeImageModel(chosenImgId, "chosen-image"),
      ] as never,
    });
    await settle(360);
    const savedAfterCatalog = readLocalWorkingDraft(pid);
    assert.equal(savedAfterCatalog?.storyboard.style?.imageModelConfigId, chosenImgId);
    assert.equal(savedAfterCatalog?.userChangedModelFields?.imageModelConfigId, true);
  });
});

test("deleting a non-last scene or shot then adding produces unique identifiers", async (ctx) => {
  const pid = "eeeeeeee-1111-4111-8111-111111111111";
  const srcId = "ffffffff-2222-4222-8222-222222222222";

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/storyboard/preview")) {
      return Response.json({
        version: "12345678-1234-4234-8234-123456789012",
        operationId: "12345678-1234-4234-8234-123456789012",
        projectId: pid,
        eventCursor: 2,
        mode: "workbench_workflow",
        workflowId: "wf_ids",
        title: "Unique IDs",
        overview: "Three scenes.",
        sources: [],
        shotCount: 3,
        durationMs: 12000,
        scenes: [],
        timingWarnings: [],
      });
    }
    return projectResponse(pid, "Unique IDs", srcId);
  });

  await withStudio(async (ui) => {
    writeLocalWorkingDraft(pid, {
      storyboard: {
        episodeId: "1",
        title: "Unique IDs",
        overview: "Three scenes.",
        idsFrozen: false,
        assets: [],
        scenes: [
          {
            sceneId: "1-1",
            title: "Scene 1",
            shots: [
              {
                number: "1-1-01",
                shotKey: "s01_01",
                sceneId: "1-1",
                durationMs: 4000,
                text: "Shot 1",
                sources: [{ assetId: srcId, locator: "L1" }],
              },
              {
                number: "1-1-02",
                shotKey: "s01_02",
                sceneId: "1-1",
                durationMs: 4000,
                text: "Shot 2",
                sources: [{ assetId: srcId, locator: "L2" }],
              },
              {
                number: "1-1-03",
                shotKey: "s01_03",
                sceneId: "1-1",
                durationMs: 4000,
                text: "Shot 3",
                sources: [{ assetId: srcId, locator: "L3" }],
              },
            ],
          },
          {
            sceneId: "1-2",
            title: "Scene 2",
            shots: [
              {
                number: "1-2-01",
                shotKey: "s02_01",
                sceneId: "1-2",
                durationMs: 4000,
                text: "Scene 2 Shot 1",
                sources: [{ assetId: srcId, locator: "L4" }],
              },
            ],
          },
          {
            sceneId: "1-3",
            title: "Scene 3",
            shots: [
              {
                number: "1-3-01",
                shotKey: "s03_01",
                sceneId: "1-3",
                durationMs: 4000,
                text: "Scene 3 Shot 1",
                sources: [{ assetId: srcId, locator: "L5" }],
              },
            ],
          },
        ],
      },
      scriptText: "## Scene 1\nShot 1\n## Scene 2\nShot 2\n## Scene 3\nShot 3",
      scriptEditedSinceUpload: false,
      analyzedScriptSig: JSON.stringify([
        "## Scene 1\nShot 1\n## Scene 2\nShot 2\n## Scene 3\nShot 3",
        [],
      ]),
      attachments: [],
      sourceAssetIds: [srcId],
      parseMode: "rule",
      llmModelConfigId: null,
      userEditedTitle: true,
      updatedAt: new Date().toISOString(),
    });

    await ui.render(pid, "Unique IDs");
    await ui.step(3, 30);

    const deleteShotBtns = ui.container.queryAll(
      (n) =>
        n.tagName === "BUTTON" &&
        (n.getAttribute("aria-label") ?? "").includes("1-1-02"),
    );
    assert.equal(deleteShotBtns.length >= 1, true);
    await ui.click(deleteShotBtns[0]!, 20);

    const addShotBtns = ui.container.queryAll(
      (n) =>
        n.tagName === "BUTTON" &&
        ((n.textContent ?? "").includes("添加镜头") ||
          (n.textContent ?? "").includes("Add Shot")),
    );
    assert.equal(addShotBtns.length >= 1, true);
    await ui.click(addShotBtns[0]!, 20);

    const deleteSceneBtns = ui.container.queryAll(
      (n) =>
        n.tagName === "BUTTON" &&
        ((n.getAttribute("aria-label") ?? "").includes("删除场次") ||
          (n.getAttribute("aria-label") ?? "").includes("Delete Scene") ||
          (n.textContent ?? "").includes("删除场次") ||
          (n.textContent ?? "").includes("Delete Scene")),
    );
    assert.equal(deleteSceneBtns.length >= 2, true);
    await ui.click(deleteSceneBtns[1]!, 20);

    const addSceneBtn = ui.container.queryAll(
      (n) =>
        n.tagName === "BUTTON" &&
        ((n.textContent ?? "").includes("添加场次") ||
          (n.textContent ?? "").includes("新增场次") ||
          (n.textContent ?? "").includes("Add Scene")),
    )[0]!;
    assert.ok(addSceneBtn);
    await ui.click(addSceneBtn, 20);

    await settle(350);
    const updated = readLocalWorkingDraft(pid)?.storyboard;
    assert.ok(updated);
    const sceneIds = updated.scenes.map((s) => s.sceneId);
    assert.equal(new Set(sceneIds).size, sceneIds.length);
    assert.deepEqual(sceneIds, ["1-1", "1-3", "1-4"]);

    const allShotNums = updated.scenes.flatMap((s) => s.shots.map((sh) => sh.number));
    assert.equal(new Set(allShotNums).size, allShotNums.length);
    assert.deepEqual(
      updated.scenes[0]!.shots.map((sh) => sh.number),
      ["1-1-01", "1-1-03", "1-1-04"],
    );
  });
});

test("disabled sessionStorage blocks non-recoverable placement and replays server-committed identity without duplicates", async (ctx) => {
  const pid = "13579bdf-2468-4135-8246-13579bdf2468";
  const srcId = "2468ace0-1357-4246-8135-2468ace01357";
  const previewVer1 = "aaaaaaaa-0000-4000-8000-000000000001";
  const previewVer2 = "aaaaaaaa-0000-4000-8000-000000000002";
  const serverOpId = "bbbbbbbb-0000-4000-8000-000000000001";

  let allowServerRecoverableOp = false;
  let serverCommitted = false;
  let dropFirstPlaceResponse = true;
  const placePayloadOps: Array<{
    operationId: string;
    confirmedVersion: string;
    mode: string;
  }> = [];
  const previewPayloadModes: string[] = [];
  let appliedPlacements = 0;

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: pid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Quota Safe Episode",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      assert.equal(body.mode, "text_only");
      previewPayloadModes.push(String(body.mode));
      return Response.json({
        version: serverCommitted ? previewVer2 : previewVer1,
        ...(allowServerRecoverableOp ? { operationId: serverOpId } : {}),
        ...(serverCommitted
          ? {
              committedPlacement: {
                operationId: serverOpId,
                confirmedVersion: previewVer1,
              },
            }
          : {}),
        projectId: pid,
        eventCursor: serverCommitted ? 3 : 2,
        mode: body.mode,
        workflowId: "wf_quota",
        title: "Quota Safe Episode",
        overview: "One shot.",
        sources: [],
        shotCount: 1,
        durationMs: 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/place")) {
      assert.equal(body.mode, "text_only");
      placePayloadOps.push({
        operationId: body.operationId,
        confirmedVersion: body.confirmedVersion,
        mode: body.mode,
      });
      if (!serverCommitted) {
        serverCommitted = true;
        appliedPlacements += 1;
      } else {
        assert.equal(body.operationId, serverOpId);
        assert.equal(body.confirmedVersion, previewVer1);
      }
      if (dropFirstPlaceResponse) {
        dropFirstPlaceResponse = false;
        throw new TypeError("Failed to fetch");
      }
      return Response.json({
        commandId: body.operationId,
        projectId: pid,
        status: "applied",
        eventCursor: 3,
        placedItemIds: ["item-1"],
      });
    }
    return projectResponse(pid, "Quota Safe", srcId);
  });

  await withStudio(async (ui) => {
    const rawStorage = globalThis.sessionStorage;
    Object.defineProperty(globalThis, "sessionStorage", {
      configurable: true,
      value: {
        getItem: () => null,
        setItem: () => {
          throw new DOMException("Quota exceeded", "QuotaExceededError");
        },
        removeItem: () => {},
        clear: () => {},
        key: () => null,
        length: 0,
      },
    });
    try {
      await ui.render(pid, "Quota Safe", {
        onBackendPlaced: async () => {},
      });
      await ui.script("## Scene 1\nHero enters.");
      await ui.step(3, 40);
      await settle(320);

      const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
      assert.equal(placeBtn().disabled, false);
      await ui.click(placeBtn(), 40);
      assert.equal(placePayloadOps.length, 0);
      assert.equal(ui.byClass("cw-drama-top-error").length, 1);

      allowServerRecoverableOp = true;
      await ui.step(2, 20);
      await ui.step(3, 40);
      await settle(320);
      await ui.click(placeBtn(), 40);
      assert.equal(placePayloadOps.length, 1);
      assert.equal(appliedPlacements, 1);
      assert.equal(placePayloadOps[0]!.operationId, serverOpId);
    } finally {
      Object.defineProperty(globalThis, "sessionStorage", {
        configurable: true,
        value: rawStorage,
      });
    }
  });

  await withStudio(async (ui) => {
    const rawStorage = globalThis.sessionStorage;
    Object.defineProperty(globalThis, "sessionStorage", {
      configurable: true,
      value: {
        getItem: () => null,
        setItem: () => {
          throw new DOMException("Quota exceeded", "QuotaExceededError");
        },
        removeItem: () => {},
        clear: () => {},
        key: () => null,
        length: 0,
      },
    });
    try {
      let placedCountOnReopen = 0;
      await ui.render(pid, "Quota Safe", {
        onBackendPlaced: async () => {
          placedCountOnReopen += 1;
        },
      });
      await ui.script("## Scene 1\nHero enters.");
      await ui.step(3, 40);
      await settle(320);

      const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
      await ui.click(placeBtn(), 40);
      assert.equal(placePayloadOps.length, 2);
      assert.deepEqual(
        placePayloadOps.map((op) => op.mode),
        ["text_only", "text_only"],
      );
      assert.equal(
        previewPayloadModes.every((mode) => mode === "text_only"),
        true,
      );
      assert.equal(appliedPlacements, 1);
      assert.equal(placedCountOnReopen, 1);
    } finally {
      Object.defineProperty(globalThis, "sessionStorage", {
        configurable: true,
        value: rawStorage,
      });
    }
  });
});

test("railSafeFitPadding reserves left rail clearance on narrow and placement fitView viewports", () => {
  const makeHost = (flowWidth: number, railRight: number | null) => ({
    getBoundingClientRect: () => ({ left: 0, right: flowWidth, width: flowWidth }),
    querySelector: (selector: string) => {
      if (selector === ".react-flow") {
        return {
          getBoundingClientRect: () => ({ left: 0, right: flowWidth, width: flowWidth }),
        };
      }
      if (selector === ".cw-rail" && railRight !== null) {
        return {
          getBoundingClientRect: () => ({ left: 16, right: railRight, width: railRight - 16 }),
        };
      }
      return null;
    },
  });

  assert.deepEqual(railSafeFitPadding(makeHost(1120, 176), 0.22), {
    top: 0.22,
    right: 0.22,
    bottom: 0.22,
    left: "196px",
  });
  assert.equal(railSafeFitPadding(makeHost(2400, 130), 0.28), 0.28);
  assert.equal(railSafeFitPadding(makeHost(1120, null), 0.22), 0.22);
  assert.equal(railSafeFitPadding(null, 0.25), 0.25);
});

test("default placement mode matches backend direct-reference video rules and upgrades when catalog loads", async (ctx) => {
  const baseImageModel = {
    id: "11111111-1111-4111-8111-111111111111",
    kind: "image" as const,
    protocol: "openai" as const,
    connectionType: "api" as const,
    modelId: "flux-image",
    url: "https://api.example.com/v1",
    authMode: "bearer" as const,
    inputRules: {
      profile: "openai-images",
      allowedKinds: ["text", "image"],
      maxImages: 4,
      maxVideos: 0,
      maxAudios: 0,
      videoModes: [],
    },
  };
  const mixedFirstFrameAndRefVideo = {
    id: "22222222-2222-4222-8222-222222222222",
    kind: "video" as const,
    protocol: "vllm_omni" as const,
    connectionType: "self_hosted" as const,
    modelId: "MiniMax-H3-Dual",
    url: "http://127.0.0.1:18997/v1",
    authMode: "none" as const,
    inputRules: {
      profile: "fasth3-dual",
      allowedKinds: ["text", "image"],
      maxImages: 4,
      maxVideos: 0,
      maxAudios: 0,
      videoModes: ["first_frame" as const, "reference" as const],
      frameRoles: ["first_frame" as const, "last_frame" as const],
      audioReferenceStandalone: false,
    },
  };
  const framelessRefVideo = {
    ...mixedFirstFrameAndRefVideo,
    id: "33333333-3333-4333-8333-333333333333",
    modelId: "Ref-Only-Video",
    inputRules: {
      ...mixedFirstFrameAndRefVideo.inputRules,
      videoModes: ["reference" as const],
      frameRoles: [],
    },
  };
  const standaloneAudioRefVideo = {
    ...mixedFirstFrameAndRefVideo,
    id: "44444444-4444-4444-8444-444444444444",
    modelId: "Native-Audio-Ref-Video",
    inputRules: {
      ...mixedFirstFrameAndRefVideo.inputRules,
      allowedKinds: ["text", "image", "audio"],
      generateAudioOptions: [true, false],
      audioReferenceStandalone: true,
    },
  };

  assert.equal(isDirectReferenceVideoRules(undefined), false);
  assert.equal(isDirectReferenceVideoRules(mixedFirstFrameAndRefVideo.inputRules), false);
  assert.equal(isDirectReferenceVideoRules(framelessRefVideo.inputRules), true);
  assert.equal(isDirectReferenceVideoRules(standaloneAudioRefVideo.inputRules), true);

  assert.equal(
    resolveDefaultDramaPlaceMode({ imageModels: [], videoModels: [] }),
    "text_only",
  );
  assert.equal(
    resolveDefaultDramaPlaceMode({
      imageModels: [baseImageModel],
      videoModels: [],
    }),
    "workbench_workflow",
  );
  assert.equal(
    resolveDefaultDramaPlaceMode({
      imageModels: [baseImageModel],
      videoModels: [mixedFirstFrameAndRefVideo],
      activeVideoModel: mixedFirstFrameAndRefVideo,
    }),
    "workbench_workflow",
  );
  assert.equal(
    resolveDefaultDramaPlaceMode({
      imageModels: [baseImageModel],
      videoModels: [framelessRefVideo],
      activeVideoModel: framelessRefVideo,
    }),
    "progressive_workflow",
  );
  assert.equal(
    resolveDefaultDramaPlaceMode({
      imageModels: [],
      videoModels: [standaloneAudioRefVideo],
      activeVideoModel: standaloneAudioRefVideo,
    }),
    "progressive_workflow",
  );

  const pid = "99999999-1234-4234-8234-999999999999";
  const srcId = "88888888-1234-4234-8234-888888888888";
  const observedModes: string[] = [];

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: pid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Mode Matrix",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      observedModes.push(String(body?.mode));
      return Response.json({
        version: "cccccccc-1234-4234-8234-cccccccccccc",
        projectId: pid,
        eventCursor: 2,
        mode: body?.mode ?? "text_only",
        workflowId: "wf_modes",
        title: "Mode Matrix",
        overview: "One shot.",
        sources: [],
        shotCount: 1,
        durationMs: 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    return projectResponse(pid, "Mode Matrix", srcId);
  });

  await withStudio(async (ui) => {
    await ui.render(pid, "Mode Matrix", { models: [] });
    await ui.script("## Scene 1\nHero enters.");
    await ui.step(3, 40);
    await settle(320);
    assert.equal(observedModes.at(-1), "text_only");

    await ui.render(pid, "Mode Matrix", {
      models: [baseImageModel, mixedFirstFrameAndRefVideo] as never,
    });
    await settle(340);
    assert.equal(observedModes.at(-1), "workbench_workflow");

    await ui.render(pid, "Mode Matrix", {
      models: [baseImageModel, framelessRefVideo] as never,
    });
    await settle(340);
    assert.equal(observedModes.at(-1), "progressive_workflow");
  });

  const lostPid = "77777777-1234-4234-8234-777777777777";
  const lostPreviewVer1 = "dddddddd-0000-4000-8000-000000000001";
  const lostPreviewVer2 = "dddddddd-0000-4000-8000-000000000002";
  let lostResponseOnce = true;
  let lostCommitted = false;
  let lostAppliedCount = 0;
  let completedCallbacks = 0;
  const lostPreviewModes: string[] = [];
  const lostPlaceAttempts: Array<{
    operationId: string;
    confirmedVersion: string;
    mode: string;
  }> = [];

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: lostPid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Late Catalog Recovery",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      lostPreviewModes.push(String(body?.mode));
      return Response.json({
        version: lostCommitted ? lostPreviewVer2 : lostPreviewVer1,
        projectId: lostPid,
        eventCursor: lostCommitted ? 3 : 2,
        mode: body?.mode ?? "text_only",
        workflowId: "wf_late_catalog",
        title: "Late Catalog Recovery",
        overview: "One shot.",
        sources: [],
        shotCount: 1,
        durationMs: 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/place")) {
      lostPlaceAttempts.push({
        operationId: body.operationId,
        confirmedVersion: body.confirmedVersion,
        mode: body.mode,
      });
      if (!lostCommitted) {
        lostCommitted = true;
        lostAppliedCount += 1;
      } else {
        assert.equal(body.operationId, lostPlaceAttempts[0]!.operationId);
        assert.equal(body.confirmedVersion, lostPreviewVer1);
        assert.equal(body.mode, "text_only");
      }
      if (lostResponseOnce) {
        lostResponseOnce = false;
        throw new TypeError("Failed to fetch");
      }
      return Response.json({
        commandId: body.operationId,
        projectId: lostPid,
        status: "applied",
        eventCursor: 3,
        placedItemIds: ["item-text-1"],
      });
    }
    return projectResponse(lostPid, "Late Catalog Recovery", srcId);
  });

  await withStudio(async (ui) => {
    await ui.render(lostPid, "Late Catalog Recovery", {
      models: [],
      onBackendPlaced: async () => {
        completedCallbacks += 1;
      },
    });
    await ui.script("## Scene 1\nHero enters.");
    await ui.step(3, 40);
    await settle(320);
    assert.deepEqual(lostPreviewModes, ["text_only"]);

    const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
    await ui.click(placeBtn(), 40);
    assert.equal(lostPlaceAttempts.length, 1);
    assert.equal(lostPlaceAttempts[0]!.mode, "text_only");
    assert.equal(lostAppliedCount, 1);

    await ui.render(lostPid, "Late Catalog Recovery", {
      models: [baseImageModel, mixedFirstFrameAndRefVideo] as never,
      onBackendPlaced: async () => {
        completedCallbacks += 1;
      },
    });
    await settle(360);
    assert.deepEqual(lostPreviewModes, ["text_only"]);

    const footer = ui.container.queryAll((n) => n.tagName === "FOOTER")[0]!;
    const optionsToggle = footer.queryAll((n) =>
      (n.getAttribute("class") ?? "").includes("cw-drama-advanced-toggle"),
    )[0]!;
    await ui.click(optionsToggle, 20);
    const modeSwitchGroup = footer.queryAll((n) =>
      (n.getAttribute("class") ?? "").includes("cw-workspace-mode-switch"),
    )[0]!;
    const modeButtons = modeSwitchGroup.queryAll((n) => n.tagName === "BUTTON");
    assert.equal(modeButtons.length, 3);
    assert.equal(
      modeButtons.every((btn) => btn.disabled),
      true,
    );
    await ui.click(modeButtons[1]!, 40);
    await settle(300);
    assert.deepEqual(lostPreviewModes, ["text_only"]);

    await ui.click(placeBtn(), 40);
    assert.equal(lostPlaceAttempts.length, 2);
    assert.equal(
      lostPlaceAttempts[1]!.operationId,
      lostPlaceAttempts[0]!.operationId,
    );
    assert.equal(lostPlaceAttempts[1]!.confirmedVersion, lostPreviewVer1);
    assert.equal(lostPlaceAttempts[1]!.mode, "text_only");
    assert.equal(lostAppliedCount, 1);
    assert.equal(completedCallbacks, 1);
    assert.equal(readPendingPlaceOperation(lostPid), null);
  });

  const editUnlockPid = "66666666-1234-4234-8234-666666666666";
  let editDropOnce = true;
  let editServerCursor = 2;
  let editAppliedBatches = 0;
  const editCommittedByOp = new Map<
    string,
    {
      confirmedVersion: string;
      mode: string;
      storyboardJson: string;
      eventCursor: number;
    }
  >();
  const editPreviewCalls: Array<{
    version: string;
    mode: string;
    imageModelConfigId: string | null | undefined;
    videoModelConfigId: string | null | undefined;
  }> = [];
  const editPlaceCalls: Array<{
    operationId: string;
    confirmedVersion: string;
    mode: string;
    shotCount: number;
  }> = [];

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: editUnlockPid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Edit Unlocks Pending Mode",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      const nextVer = `eeeeeeee-0000-4000-8000-${String(editPreviewCalls.length + 1).padStart(12, "0")}`;
      editPreviewCalls.push({
        version: nextVer,
        mode: String(body?.mode),
        imageModelConfigId: body?.storyboard?.style?.imageModelConfigId,
        videoModelConfigId: body?.storyboard?.style?.videoModelConfigId,
      });
      const sbJson = JSON.stringify(body?.storyboard);
      let serverCommitted: { operationId: string; confirmedVersion: string } | undefined;
      for (const [opId, rec] of editCommittedByOp.entries()) {
        if (
          rec.mode === body?.mode &&
          rec.storyboardJson === sbJson &&
          rec.eventCursor === editServerCursor
        ) {
          serverCommitted = {
            operationId: opId,
            confirmedVersion: rec.confirmedVersion,
          };
        }
      }
      return Response.json({
        version: nextVer,
        operationId: serverCommitted?.operationId ?? nextVer,
        ...(serverCommitted ? { committedPlacement: serverCommitted } : {}),
        projectId: editUnlockPid,
        eventCursor: editServerCursor,
        mode: body?.mode ?? "text_only",
        workflowId: "wf_edit_unlock",
        title: "Edit Unlocks Pending Mode",
        overview: "One shot.",
        sources: [],
        shotCount: body?.storyboard?.scenes?.[0]?.shots?.length ?? 1,
        durationMs: 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/place")) {
      editPlaceCalls.push({
        operationId: body.operationId,
        confirmedVersion: body.confirmedVersion,
        mode: body.mode,
        shotCount: body?.storyboard?.scenes?.[0]?.shots?.length ?? 0,
      });
      const existing = editCommittedByOp.get(body.operationId);
      if (existing) {
        assert.equal(body.confirmedVersion, existing.confirmedVersion);
        assert.equal(body.mode, existing.mode);
        assert.equal(JSON.stringify(body.storyboard), existing.storyboardJson);
      } else {
        editServerCursor += 1;
        editAppliedBatches += 1;
        editCommittedByOp.set(body.operationId, {
          confirmedVersion: body.confirmedVersion,
          mode: body.mode,
          storyboardJson: JSON.stringify(body.storyboard),
          eventCursor: editServerCursor,
        });
      }
      if (editDropOnce) {
        editDropOnce = false;
        throw new TypeError("Failed to fetch");
      }
      return Response.json({
        commandId: body.operationId,
        projectId: editUnlockPid,
        status: "applied",
        eventCursor: existing?.eventCursor ?? editServerCursor,
        placedItemIds: ["item-edited-1"],
      });
    }
    return projectResponse(editUnlockPid, "Edit Unlocks Pending Mode", srcId);
  });

  await withStudio(async (ui) => {
    await ui.render(editUnlockPid, "Edit Unlocks Pending Mode", {
      models: [],
      onBackendPlaced: async () => {},
    });
    await ui.script("## Scene 1\nHero enters.");
    await ui.step(3, 40);
    await settle(320);

    const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
    await ui.click(placeBtn(), 40);
    assert.equal(editPlaceCalls.length, 1);
    assert.equal(editPlaceCalls[0]!.mode, "text_only");
    assert.equal(editAppliedBatches, 1);
    assert.equal(readPendingPlaceOperation(editUnlockPid)?.status, "uncertain");

    await ui.render(editUnlockPid, "Edit Unlocks Pending Mode", {
      models: [baseImageModel, mixedFirstFrameAndRefVideo] as never,
      onBackendPlaced: async () => {},
    });
    await settle(340);

    const footer = ui.container.queryAll((n) => n.tagName === "FOOTER")[0]!;
    const optionsToggle = footer.queryAll((n) =>
      (n.getAttribute("class") ?? "").includes("cw-drama-advanced-toggle"),
    )[0]!;
    await ui.click(optionsToggle, 20);
    const getModeButtons = () =>
      footer
        .queryAll((n) =>
          (n.getAttribute("class") ?? "").includes("cw-workspace-mode-switch"),
        )[0]!
        .queryAll((n) => n.tagName === "BUTTON");
    assert.equal(
      getModeButtons().every((btn) => btn.disabled),
      true,
    );

    const addShotBtn = ui.container.queryAll(
      (n) =>
        n.tagName === "BUTTON" &&
        ((n.textContent ?? "").includes("添加镜头") ||
          (n.textContent ?? "").includes("Add Shot")),
    )[0]!;
    assert.ok(addShotBtn);
    await ui.click(addShotBtn, 40);
    await settle(360);

    assert.equal(
      readPendingPlaceOperation(editUnlockPid)?.operationId,
      editPlaceCalls[0]!.operationId,
    );
    assert.equal(
      getModeButtons().every((btn) => !btn.disabled),
      true,
    );
    assert.equal(editPreviewCalls.at(-1)?.mode, "workbench_workflow");
    assert.equal(
      editPreviewCalls.at(-1)?.imageModelConfigId,
      baseImageModel.id,
    );
    assert.equal(
      editPreviewCalls.at(-1)?.videoModelConfigId,
      mixedFirstFrameAndRefVideo.id,
    );

    await ui.click(getModeButtons()[0]!, 40);
    await settle(360);
    assert.equal(editPreviewCalls.at(-1)?.mode, "progressive_workflow");

    editServerCursor += 1;

    const deleteAddedShotBtn = ui.container.queryAll(
      (n) =>
        n.tagName === "BUTTON" &&
        (n.getAttribute("aria-label") ?? "").includes("1-1-02"),
    )[0]!;
    assert.ok(deleteAddedShotBtn);
    await ui.click(deleteAddedShotBtn, 40);
    await settle(360);

    assert.equal(editPreviewCalls.at(-1)?.mode, "text_only");
    assert.equal(
      getModeButtons().every((btn) => btn.disabled),
      true,
    );

    await ui.click(placeBtn(), 40);
    assert.equal(editPlaceCalls.length, 2);
    assert.equal(
      editPlaceCalls[1]!.operationId,
      editPlaceCalls[0]!.operationId,
    );
    assert.equal(
      editPlaceCalls[1]!.confirmedVersion,
      editPlaceCalls[0]!.confirmedVersion,
    );
    assert.equal(editPlaceCalls[1]!.mode, "text_only");
    assert.equal(editPlaceCalls[1]!.shotCount, 1);
    assert.equal(editAppliedBatches, 1);
    assert.equal(readPendingPlaceOperation(editUnlockPid), null);
  });

  const revertPid = "55555555-1234-4234-8234-555555555555";
  let revertDropOnce = true;
  let revertServerCursor = 2;
  let revertAppliedBatches = 0;
  const revertCommittedByOp = new Map<
    string,
    {
      confirmedVersion: string;
      mode: string;
      storyboardJson: string;
      eventCursor: number;
    }
  >();
  const revertPreviewCalls: Array<{
    version: string;
    mode: string;
    eventCursor: number;
    hasServerCommitted: boolean;
  }> = [];
  const revertPlaceCalls: Array<{
    operationId: string;
    confirmedVersion: string;
    mode: string;
  }> = [];

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: revertPid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Edit Revert Cursor Drift Recovery",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      const nextVer = `ffffffff-0000-4000-8000-${String(revertPreviewCalls.length + 1).padStart(12, "0")}`;
      const sbJson = JSON.stringify(body?.storyboard);
      let serverCommitted: { operationId: string; confirmedVersion: string } | undefined;
      for (const [opId, rec] of revertCommittedByOp.entries()) {
        if (
          rec.mode === body?.mode &&
          rec.storyboardJson === sbJson &&
          rec.eventCursor === revertServerCursor
        ) {
          serverCommitted = {
            operationId: opId,
            confirmedVersion: rec.confirmedVersion,
          };
        }
      }
      revertPreviewCalls.push({
        version: nextVer,
        mode: String(body?.mode),
        eventCursor: revertServerCursor,
        hasServerCommitted: Boolean(serverCommitted),
      });
      return Response.json({
        version: nextVer,
        operationId: serverCommitted?.operationId ?? nextVer,
        ...(serverCommitted ? { committedPlacement: serverCommitted } : {}),
        projectId: revertPid,
        eventCursor: revertServerCursor,
        mode: body?.mode ?? "workbench_workflow",
        workflowId: "wf_revert_cursor",
        title: "Edit Revert Cursor Drift Recovery",
        overview: "One shot.",
        sources: [],
        shotCount: body?.storyboard?.scenes?.[0]?.shots?.length ?? 1,
        durationMs: body?.storyboard?.scenes?.[0]?.shots?.[0]?.durationMs ?? 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/place")) {
      revertPlaceCalls.push({
        operationId: body.operationId,
        confirmedVersion: body.confirmedVersion,
        mode: body.mode,
      });
      const existing = revertCommittedByOp.get(body.operationId);
      if (existing) {
        assert.equal(body.confirmedVersion, existing.confirmedVersion);
        assert.equal(body.mode, existing.mode);
        assert.equal(JSON.stringify(body.storyboard), existing.storyboardJson);
      } else {
        revertServerCursor += 1;
        revertAppliedBatches += 1;
        revertCommittedByOp.set(body.operationId, {
          confirmedVersion: body.confirmedVersion,
          mode: body.mode,
          storyboardJson: JSON.stringify(body.storyboard),
          eventCursor: revertServerCursor,
        });
      }
      if (revertDropOnce) {
        revertDropOnce = false;
        throw new TypeError("Failed to fetch");
      }
      return Response.json({
        commandId: body.operationId,
        projectId: revertPid,
        status: "applied",
        eventCursor: existing?.eventCursor ?? revertServerCursor,
        placedItemIds: ["item-workbench-1"],
      });
    }
    return projectResponse(revertPid, "Edit Revert Cursor Drift Recovery", srcId);
  });

  await withStudio(async (ui) => {
    let placedCallbacks = 0;
    await ui.render(revertPid, "Edit Revert Cursor Drift Recovery", {
      models: [baseImageModel] as never,
      onBackendPlaced: async () => {
        placedCallbacks += 1;
      },
    });
    await ui.script("## Scene 1\nHero enters.");
    await ui.step(3, 40);
    await settle(320);
    assert.equal(revertPreviewCalls.at(-1)?.mode, "workbench_workflow");

    const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
    await ui.click(placeBtn(), 40);
    assert.equal(revertPlaceCalls.length, 1);
    assert.equal(revertAppliedBatches, 1);
    assert.equal(revertServerCursor, 3);
    const firstCommittedOpId = revertPlaceCalls[0]!.operationId;
    const firstConfirmedVer = revertPlaceCalls[0]!.confirmedVersion;
    assert.equal(
      readPendingPlaceOperation(revertPid)?.operationId,
      firstCommittedOpId,
    );

    await ui.render(revertPid, "Edit Revert Cursor Drift Recovery", {
      models: [baseImageModel, mixedFirstFrameAndRefVideo] as never,
      onBackendPlaced: async () => {
        placedCallbacks += 1;
      },
    });
    await settle(340);

    const footer = ui.container.queryAll((n) => n.tagName === "FOOTER")[0]!;
    const optionsToggle = footer.queryAll((n) =>
      (n.getAttribute("class") ?? "").includes("cw-drama-advanced-toggle"),
    )[0]!;
    await ui.click(optionsToggle, 20);
    const getModeButtons = () =>
      footer
        .queryAll((n) =>
          (n.getAttribute("class") ?? "").includes("cw-workspace-mode-switch"),
        )[0]!
        .queryAll((n) => n.tagName === "BUTTON");
    assert.equal(
      getModeButtons().every((btn) => btn.disabled),
      true,
    );

    const durationInput = () =>
      ui.byTestId("drama-inline-duration-input")[0]!;
    await ui.change(durationInput(), "6");
    await settle(360);
    assert.equal(
      getModeButtons().every((btn) => !btn.disabled),
      true,
    );
    assert.equal(
      readPendingPlaceOperation(revertPid)?.operationId,
      firstCommittedOpId,
    );

    await ui.click(getModeButtons()[0]!, 40);
    await settle(360);
    assert.equal(revertPreviewCalls.at(-1)?.mode, "progressive_workflow");

    revertServerCursor = 4;

    await ui.change(durationInput(), "4");
    await settle(360);
    assert.equal(revertPreviewCalls.at(-1)?.mode, "workbench_workflow");
    assert.equal(revertPreviewCalls.at(-1)?.eventCursor, 4);
    assert.equal(revertPreviewCalls.at(-1)?.hasServerCommitted, false);
    assert.equal(
      getModeButtons().every((btn) => btn.disabled),
      true,
    );

    await ui.click(placeBtn(), 40);
    assert.equal(revertPlaceCalls.length, 2);
    assert.equal(revertPlaceCalls[1]!.operationId, firstCommittedOpId);
    assert.equal(revertPlaceCalls[1]!.confirmedVersion, firstConfirmedVer);
    assert.equal(revertPlaceCalls[1]!.mode, "workbench_workflow");
    assert.equal(revertAppliedBatches, 1);
    assert.equal(placedCallbacks, 1);
    assert.equal(readPendingPlaceOperation(revertPid), null);
  });

  const styleEditPid = "44444444-1234-4234-8234-444444444444";
  let styleDropOnce = true;
  const stylePlaceCalls: Array<{
    operationId: string;
    targetEpisodeDurationSec: number | null | undefined;
  }> = [];

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: styleEditPid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Non-Model Style Edit Unlocks",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      const ver = crypto.randomUUID();
      return Response.json({
        version: ver,
        operationId: ver,
        projectId: styleEditPid,
        eventCursor: 2,
        mode: body?.mode ?? "text_only",
        workflowId: "wf_style_edit",
        title: "Non-Model Style Edit Unlocks",
        overview: "One shot.",
        sources: [],
        shotCount: 1,
        durationMs: 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/place")) {
      stylePlaceCalls.push({
        operationId: body.operationId,
        targetEpisodeDurationSec:
          body?.storyboard?.style?.targetEpisodeDurationSec,
      });
      if (styleDropOnce) {
        styleDropOnce = false;
        throw new TypeError("Failed to fetch");
      }
      return Response.json({
        commandId: body.operationId,
        projectId: styleEditPid,
        status: "applied",
        eventCursor: 3,
        placedItemIds: ["item-style-1"],
      });
    }
    return projectResponse(styleEditPid, "Non-Model Style Edit Unlocks", srcId);
  });

  await withStudio(async (ui) => {
    await ui.render(styleEditPid, "Non-Model Style Edit Unlocks", {
      models: [],
      onBackendPlaced: async () => {},
    });
    await ui.script("## Scene 1\nHero enters.");
    await ui.step(3, 40);
    await settle(320);

    const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
    await ui.click(placeBtn(), 40);
    assert.equal(stylePlaceCalls.length, 1);
    assert.equal(stylePlaceCalls[0]!.targetEpisodeDurationSec, 90);

    const footer = ui.container.queryAll((n) => n.tagName === "FOOTER")[0]!;
    const optionsToggle = footer.queryAll((n) =>
      (n.getAttribute("class") ?? "").includes("cw-drama-advanced-toggle"),
    )[0]!;
    await ui.click(optionsToggle, 20);
    const getModeButtons = () =>
      footer
        .queryAll((n) =>
          (n.getAttribute("class") ?? "").includes("cw-workspace-mode-switch"),
        )[0]!
        .queryAll((n) => n.tagName === "BUTTON");
    assert.equal(
      getModeButtons().every((btn) => btn.disabled),
      true,
    );

    const targetSelect = ui.byTestId("drama-adjust-target-duration")[0]!;
    await ui.change(targetSelect, "0");
    await settle(360);
    assert.equal(
      getModeButtons().every((btn) => !btn.disabled),
      true,
    );

    await ui.click(placeBtn(), 40);
    assert.equal(stylePlaceCalls.length, 2);
    assert.notEqual(
      stylePlaceCalls[1]!.operationId,
      stylePlaceCalls[0]!.operationId,
    );
    assert.equal(stylePlaceCalls[1]!.targetEpisodeDurationSec, 0);
    assert.deepEqual(
      readPendingPlaceOperations(styleEditPid).map((item) => item.operationId),
      [stylePlaceCalls[0]!.operationId],
    );
  });

  const capPid = "33333333-1234-4234-8234-333333333333";
  let capServerCursor = 2;
  let capDropResponses = true;
  const capAppliedByDuration = new Map<number, number>();
  const capCommittedByOp = new Map<
    string,
    {
      confirmedVersion: string;
      mode: string;
      storyboardJson: string;
      durationMs: number;
      eventCursor: number;
    }
  >();
  const capPlaceCalls: Array<{
    operationId: string;
    confirmedVersion: string;
    durationMs: number;
  }> = [];

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: capPid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Pending Capacity Guard",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      const nextVer = crypto.randomUUID();
      const sbJson = JSON.stringify(body?.storyboard);
      let serverCommitted: { operationId: string; confirmedVersion: string } | undefined;
      for (const [opId, rec] of capCommittedByOp.entries()) {
        if (
          rec.mode === body?.mode &&
          rec.storyboardJson === sbJson &&
          rec.eventCursor === capServerCursor
        ) {
          serverCommitted = {
            operationId: opId,
            confirmedVersion: rec.confirmedVersion,
          };
        }
      }
      return Response.json({
        version: nextVer,
        operationId: serverCommitted?.operationId ?? nextVer,
        ...(serverCommitted ? { committedPlacement: serverCommitted } : {}),
        projectId: capPid,
        eventCursor: capServerCursor,
        mode: body?.mode ?? "workbench_workflow",
        workflowId: "wf_cap_guard",
        title: "Pending Capacity Guard",
        overview: "One shot.",
        sources: [],
        shotCount: 1,
        durationMs: body?.storyboard?.scenes?.[0]?.shots?.[0]?.durationMs ?? 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/place")) {
      const durationMs =
        body?.storyboard?.scenes?.[0]?.shots?.[0]?.durationMs ?? 4000;
      capPlaceCalls.push({
        operationId: body.operationId,
        confirmedVersion: body.confirmedVersion,
        durationMs,
      });
      const existing = capCommittedByOp.get(body.operationId);
      if (existing) {
        assert.equal(body.confirmedVersion, existing.confirmedVersion);
        assert.equal(body.mode, existing.mode);
        assert.equal(JSON.stringify(body.storyboard), existing.storyboardJson);
      } else {
        capServerCursor += 1;
        capAppliedByDuration.set(
          durationMs,
          (capAppliedByDuration.get(durationMs) ?? 0) + 1,
        );
        capCommittedByOp.set(body.operationId, {
          confirmedVersion: body.confirmedVersion,
          mode: body.mode,
          storyboardJson: JSON.stringify(body.storyboard),
          durationMs,
          eventCursor: capServerCursor,
        });
      }
      if (capDropResponses) {
        throw new TypeError("Failed to fetch");
      }
      return Response.json({
        commandId: body.operationId,
        projectId: capPid,
        status: "applied",
        eventCursor: existing?.eventCursor ?? capServerCursor,
        placedItemIds: ["item-cap-1"],
      });
    }
    return projectResponse(capPid, "Pending Capacity Guard", srcId);
  });

  await withStudio(async (ui) => {
    let capCompleted = 0;
    await ui.render(capPid, "Pending Capacity Guard", {
      models: [baseImageModel, mixedFirstFrameAndRefVideo] as never,
      onBackendPlaced: async () => {
        capCompleted += 1;
      },
    });
    await ui.script("## Scene 1\nHero enters.");
    await ui.step(3, 40);
    await settle(320);

    const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
    const durationInput = () =>
      ui.byTestId("drama-inline-duration-input")[0]!;

    for (let idx = 0; idx < MAX_PENDING_PLACE_OPERATIONS; idx += 1) {
      const sec = 4 + idx;
      if (idx > 0) {
        await ui.change(durationInput(), String(sec));
        await settle(340);
      }
      await ui.click(placeBtn(), 40);
    }

    assert.equal(capPlaceCalls.length, MAX_PENDING_PLACE_OPERATIONS);
    const firstCapOpId = capPlaceCalls[0]!.operationId;
    const firstCapVer = capPlaceCalls[0]!.confirmedVersion;
    assert.equal(capAppliedByDuration.get(4000), 1);
    assert.equal(
      readPendingPlaceOperations(capPid).length,
      MAX_PENDING_PLACE_OPERATIONS,
    );
    assert.equal(
      readPendingPlaceOperations(capPid)[0]!.operationId,
      firstCapOpId,
    );

    const ninthSec = 4 + MAX_PENDING_PLACE_OPERATIONS;
    await ui.change(durationInput(), String(ninthSec));
    await settle(340);
    await ui.click(placeBtn(), 40);

    assert.equal(capPlaceCalls.length, MAX_PENDING_PLACE_OPERATIONS);
    const capErrText = ui.byClass("cw-drama-top-error")[0]?.textContent ?? "";
    assert.equal(capErrText.includes(String(MAX_PENDING_PLACE_OPERATIONS)), true);
    assert.equal(
      readPendingPlaceOperations(capPid).length,
      MAX_PENDING_PLACE_OPERATIONS,
    );
    assert.equal(
      readPendingPlaceOperations(capPid)[0]!.operationId,
      firstCapOpId,
    );

    capServerCursor += 5;
    capDropResponses = false;

    await ui.change(durationInput(), "4");
    await settle(360);
    await ui.click(placeBtn(), 40);

    assert.equal(capPlaceCalls.length, MAX_PENDING_PLACE_OPERATIONS + 1);
    assert.equal(capPlaceCalls.at(-1)!.operationId, firstCapOpId);
    assert.equal(capPlaceCalls.at(-1)!.confirmedVersion, firstCapVer);
    assert.equal(capPlaceCalls.at(-1)!.durationMs, 4000);
    assert.equal(capAppliedByDuration.get(4000), 1);
    assert.equal(capCompleted, 1);
    assert.equal(
      readPendingPlaceOperations(capPid).length,
      MAX_PENDING_PLACE_OPERATIONS - 1,
    );
    assert.equal(
      readPendingPlaceOperations(capPid).some(
        (item) => item.operationId === firstCapOpId,
      ),
      false,
    );
  });

  const belowCapStoragePid = "22222222-1234-4234-8234-222222222222";
  const belowCapPlaceCalls: string[] = [];

  ctx.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (url.endsWith("/storyboard/draft/stream")) {
      return draftEvents({
        type: "complete",
        response: {
          projectId: belowCapStoragePid,
          sourceAssetId: srcId,
          sourceAssetIds: [srcId],
          storyboard: {
            episodeId: "1",
            title: "Below Capacity Storage Failure",
            overview: "One shot.",
            assets: [],
            scenes: [
              {
                sceneId: "1-1",
                title: "Scene 1",
                shots: [
                  {
                    number: "1-1-01",
                    shotKey: "s01_01",
                    sceneId: "1-1",
                    durationMs: 4000,
                    text: "Hero enters.",
                    sources: [{ assetId: srcId, locator: "L1" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
        },
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      const nextVer = crypto.randomUUID();
      return Response.json({
        version: nextVer,
        operationId: nextVer,
        projectId: belowCapStoragePid,
        eventCursor: 2,
        mode: body?.mode ?? "workbench_workflow",
        workflowId: "wf_below_cap_storage",
        title: "Below Capacity Storage Failure",
        overview: "One shot.",
        sources: [],
        shotCount: 1,
        durationMs: body?.storyboard?.scenes?.[0]?.shots?.[0]?.durationMs ?? 4000,
        scenes: [],
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/place")) {
      belowCapPlaceCalls.push(String(body.operationId));
      throw new TypeError("Failed to fetch");
    }
    return projectResponse(
      belowCapStoragePid,
      "Below Capacity Storage Failure",
      srcId,
    );
  });

  await withStudio(async (ui) => {
    await ui.render(belowCapStoragePid, "Below Capacity Storage Failure", {
      models: [baseImageModel, mixedFirstFrameAndRefVideo] as never,
      onBackendPlaced: async () => {},
    });
    await ui.script("## Scene 1\nHero enters.");
    await ui.step(3, 40);
    await settle(320);

    const placeBtn = () => ui.byTestId("drama-place-draft-only")[0]!;
    const durationInput = () =>
      ui.byTestId("drama-inline-duration-input")[0]!;

    await ui.click(placeBtn(), 40);
    assert.equal(belowCapPlaceCalls.length, 1);
    assert.equal(readPendingPlaceOperations(belowCapStoragePid).length, 1);

    const rawStorage = globalThis.sessionStorage;
    Object.defineProperty(globalThis, "sessionStorage", {
      configurable: true,
      value: {
        getItem: (key: string) => rawStorage.getItem(key),
        setItem: () => {
          throw new DOMException("Quota exceeded", "QuotaExceededError");
        },
        removeItem: (key: string) => rawStorage.removeItem(key),
        clear: () => rawStorage.clear(),
        key: (index: number) => rawStorage.key(index),
        get length() {
          return rawStorage.length;
        },
      },
    });
    try {
      await ui.change(durationInput(), "6");
      await settle(340);
      await ui.click(placeBtn(), 40);

      assert.equal(belowCapPlaceCalls.length, 1);
      const storageErrText =
        ui.byClass("cw-drama-top-error")[0]?.textContent ?? "";
      assert.equal(storageErrText.length > 0, true);
      assert.equal(
        storageErrText.includes(String(MAX_PENDING_PLACE_OPERATIONS)),
        false,
      );
      assert.equal(
        storageErrText.includes("无法持久化") ||
          storageErrText.includes("could not persist"),
        true,
      );
      assert.deepEqual(
        readPendingPlaceOperations(belowCapStoragePid).map(
          (item) => item.operationId,
        ),
        [belowCapPlaceCalls[0]!],
      );
    } finally {
      Object.defineProperty(globalThis, "sessionStorage", {
        configurable: true,
        value: rawStorage,
      });
    }
  });
});
