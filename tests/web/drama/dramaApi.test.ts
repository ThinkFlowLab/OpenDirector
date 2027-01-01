import assert from "node:assert/strict";
import test from "node:test";
import { ApiError } from "../../../apps/web/src/backend/api.ts";
import { createZip } from "../../../apps/web/src/features/library/zipArchive.ts";
import {
  buildConsistentShotText,
  buildLocalDramaStoryboard,
  classifyScriptFileName,
  clearPendingPlaceOperation,
  computeCompileClipDurationMs,
  computeQuickDramaScriptStats,
  dramaStoryboardPaths,
  extractScriptFileText,
  formatDramaTimecodeMmSs,
  isOfflineFallbackError,
  isPreviewExpiredError,
  isUncertainWriteError,
  MAX_PENDING_PLACE_OPERATIONS,
  mergePendingPlaceOperations,
  nextPatchShotNumber,
  placeStoryboard,
  previewStoryboard,
  readPendingPlaceOperation,
  readPendingPlaceOperations,
  rebreakStoryboardSegment,
  sanitizeStoryboardForBackend,
  ScriptFileFormatError,
  streamStoryboardFromScript,
  withDerivedDramaTimecodes,
  writePendingPlaceOperation,
} from "../../../apps/web/src/features/drama/dramaApi.ts";
import type { DramaDraftStreamEvent } from "../../../apps/web/src/features/drama/dramaTypes.ts";
import {
  editDramaShots,
  countConflictingShots,
  resolveMaxVideoClipDurationMs,
} from "../../../apps/web/src/features/drama/dramaPresets.ts";

test("dramaStoryboardPaths builds canonical /creation/projects/{id}/storyboard/* routes", () => {
  const paths = dramaStoryboardPaths("proj_123");
  assert.deepEqual(paths, {
    draftStream: "/creation/projects/proj_123/storyboard/draft/stream",
    preview: "/creation/projects/proj_123/storyboard/preview",
    place: "/creation/projects/proj_123/storyboard/place",
    rebreakSegment: "/creation/projects/proj_123/storyboard/rebreak-segment",
  });
});

test("video timing honors model limits and falls back when capabilities are missing", () => {
  assert.equal(
    resolveMaxVideoClipDurationMs({
      modelName: "long-clip-video",
      videoCapabilities: { maxDurationSeconds: 30 },
    }),
    30000,
  );
  assert.equal(
    resolveMaxVideoClipDurationMs({ modelName: "generic-video" }),
    15000,
  );
});

test("classifyScriptFileName and extractScriptFileText reject legacy .doc/.xls with clear error codes", async () => {
  assert.deepEqual(classifyScriptFileName("episode1.doc"), {
    supported: false,
    code: "legacy_doc",
  });
  assert.deepEqual(classifyScriptFileName("shots.XLS"), {
    supported: false,
    code: "legacy_xls",
  });
  assert.deepEqual(classifyScriptFileName("notes.pdf"), {
    supported: false,
    code: "unsupported_format",
  });
  assert.deepEqual(classifyScriptFileName("script.markdown"), {
    supported: true,
    format: "md",
  });

  await assert.rejects(
    () => extractScriptFileText(new File(["binary"], "old_script.doc")),
    (err: unknown) =>
      err instanceof ScriptFileFormatError &&
      err.code === "legacy_doc" &&
      err.fileName === "old_script.doc",
  );

  await assert.rejects(
    () => extractScriptFileText(new File(["binary"], "old_sheet.xls")),
    (err: unknown) =>
      err instanceof ScriptFileFormatError &&
      err.code === "legacy_xls" &&
      err.fileName === "old_sheet.xls",
  );
});

test("plain script imports preserve bytes and oversized documents never reach extraction", async () => {
  for (const ext of ["txt", "md", "csv", "tsv", "docx", "xlsx"]) {
    const office = ext === "docx" || ext === "xlsx";
    const file = new File(["  One,二\n"], "story." + ext);
    if (!office) assert.equal((await extractScriptFileText(file)).text, "  One,二\n");
    Object.defineProperty(file, "size", { value: (office ? 8 * 1024 : 64) * 1024 + 1 });
    let read = false;
    file.text = async () => { read = true; return "unreachable"; };
    await assert.rejects(extractScriptFileText(file, {
      projectId: "p", register: async () => { read = true; return undefined; },
    }));
    assert.equal(read, false);
  }
});

test("Office scripts use bounded registered document reads, never renderer ZIP inflation", async (ctx) => {
  const assetId = crypto.randomUUID();
  const options = { projectId: "p", register: async () => assetId };
  const path = "/api/creation/projects/p/assets/" + assetId + "/text";
  const responses = [
    [path, Response.json({ text: "#1\nAda: Yes!", skippedTables: 0 })],
    [path + "?canvas=true", Response.json("| Ada | Yes! |")],
    [path, Response.json({ detail: "document too large" }, { status: 413 })],
  ] as const;
  let calls = 0;
  ctx.mock.method(globalThis, "fetch", async (url: string) => {
    const [expected, result] = responses[calls++]!;
    assert.equal(url, expected);
    return result;
  });
  const doc = new File(["doc"], "story.docx");
  const sheet = new File(["sheet"], "story.xlsx");
  assert.equal((await extractScriptFileText(doc, options)).text, "#1\nAda: Yes!");
  assert.equal((await extractScriptFileText(sheet, options)).text, "| Ada | Yes! |");
  const zip = await createZip([
    { path: "word/document.xml", data: new Uint8Array(9 * 1024 * 1024), compress: true },
  ]);
  const packed = new File([zip], "large.docx");
  assert.ok(packed.size < 64 * 1024);
  const read = ctx.mock.method(packed, "arrayBuffer");
  await assert.rejects(extractScriptFileText(packed, options), ApiError);
  assert.equal(read.mock.callCount(), 0);
  assert.equal(calls, 3);
});

test("local drafts preserve source, dialogue overrides, voice and locale on serialization", () => {
  const srcUuid = "11111111-1111-4111-8111-111111111111";
  const unrelatedDocUuid = "99999999-9999-4999-8999-999999999999";
  const imgUuid = "22222222-2222-4222-8222-222222222222";
  const script = `## 场1 夜 内 车站候车厅
出场：林夏、陈舟
道具：旧纸质车票、黑色长柄伞
【车站广播：开往南城的末班列车即将检票】
△ 暴雨敲打高窗，林夏把旧纸质车票推过木桌。
陈舟（怔住）：那你呢？
林夏（低头）：三年前那趟车我没能上车，今天这班末班车如果连你也错过了，我们两个人就真的再也没有回头路可走了。`;

  const storyboard = buildLocalDramaStoryboard({
    scriptText: script,
    title: "第 1 集",
    sourceAssetIds: ["local-script"],
    existingAssets: [
      {
        key: "char_1",
        kind: "character",
        name: "林夏",
        description: "黑色风衣女主角",
        existingSubjectItemId: "non-uuid-subject",
        existingAsset: { assetId: imgUuid },
        preset: "four-view",
        defaultVoiceName: "voice_lib_01",
        defaultVoiceSelection: {
          connectionId: "conn-tts-1",
          voiceId: "voice_lib_01",
          name: "温柔女声",
          source: "uploaded",
          hasReferenceAudio: true,
          embeddingDim: 256,
          refText: "测试参考文本",
        },
      },
    ],
  });

  assert.equal(countConflictingShots(storyboard), 1);
  const ticketProp = storyboard.assets?.find((a) => a.name === "旧纸质车票");
  assert.ok(ticketProp);
  assert.ok(
    storyboard.scenes[0]!.shots.some((sh) =>
      sh.propKeys?.includes(ticketProp.key),
    ),
  );

  const sanitizedNoFallback = sanitizeStoryboardForBackend(storyboard, {
    fallbackSourceAssetId: null,
    projectAssets: [
      {
        id: unrelatedDocUuid,
        projectId: srcUuid,
        revision: 1,
        kind: "text",
        name: "unrelated-readme.md",
        fingerprint: `sha256:${"f".repeat(64)}`,
        metadata: {
          mimeType: "text/markdown",
          size: 42,
          width: null,
          height: null,
          durationSeconds: null,
        },
        provenance: { source: "upload" },
      } as unknown as import("../../../apps/web/src/contracts/generated.ts").Asset,
    ],
  });
  assert.notEqual(
    sanitizedNoFallback.scenes[0]!.shots[0]!.sources[0]?.assetId,
    unrelatedDocUuid,
  );

  storyboard.scenes[0]!.shots[0]!.dialogue = "";
  storyboard.scenes[0]!.shots[0]!.text = buildConsistentShotText(
    storyboard.scenes[0]!.shots[0]!,
    storyboard.assets ?? [],
  );
  storyboard.scenes[0]!.shots[0]!.sources = [
    { assetId: "local-script", locator: "L1", excerpt: "UI preview only" },
  ];
  storyboard.style = {
    aspectRatio: "9:16",
    stylePreset: "urban-realistic",
    stylePrompt: "35mm",
    imageModelConfigId: "harness:non-uuid",
  };

  const sanitized = sanitizeStoryboardForBackend(storyboard, {
    fallbackSourceAssetId: srcUuid,
    projectAssets: [
      {
        id: imgUuid,
        projectId: srcUuid,
        revision: 2,
        kind: "image",
        name: "ref.png",
        fingerprint: `sha256:${"a".repeat(64)}`,
        metadata: {
          mimeType: "image/png",
          size: 1024,
          width: 512,
          height: 512,
          durationSeconds: null,
        },
        provenance: { source: "upload" },
      } as unknown as import("../../../apps/web/src/contracts/generated.ts").Asset,
    ],
  });

  assert.equal(sanitized.style?.imageModelConfigId, "harness:non-uuid");
  assert.equal(sanitized.scenes[0]!.shots[0]!.sources[0]?.assetId, srcUuid);
  assert.equal(sanitized.scenes[0]!.shots[0]!.dialogue, "");
  assert.equal(sanitized.scenes[0]!.shots[0]!.text.includes("那你呢"), false);
  const sanitizedLinxia = sanitized.assets?.find((a) => a.name === "林夏");
  assert.equal(sanitizedLinxia?.existingSubjectItemId, null);
  assert.deepEqual(sanitizedLinxia?.existingAsset, {
    assetId: imgUuid,
    revision: 2,
    fingerprint: `sha256:${"a".repeat(64)}`,
    kind: "image",
  });
  assert.deepEqual(sanitizedLinxia?.defaultVoiceSelection, {
    connectionId: "conn-tts-1",
    voiceId: "voice_lib_01",
    name: "温柔女声",
    source: "uploaded",
    hasReferenceAudio: true,
    embeddingDim: 256,
    refText: "测试参考文本",
  });
});

test("buildLocalDramaStoryboard preserves contiguous CSV scene order A -> B -> A and multi-speaker attribution", () => {
  const csv = [
    "Scene,Shot,Speaker,Dialogue,Visual,Props",
    'Scene 1 Lobby,01,Alice / Bob,"Alice: Wait here! | Bob: No way.",Alice grabs the brass key,brass key',
    "Scene 2 Corridor,02,Bob,Run for the stairs!,Dim hallway,",
    "Scene 1 Lobby,03,Alice,He came back through the lobby.,Lobby wide shot,brass key",
  ].join("\n");

  const built = buildLocalDramaStoryboard({
    scriptText: csv,
    title: "Hotel Loop",
  });

  assert.deepEqual(
    built.scenes.map((s) => s.title),
    ["Scene 1 Lobby", "Scene 2 Corridor", "Scene 1 Lobby"],
  );
  const shot1 = built.scenes[0]!.shots[0]!;
  assert.equal(shot1.characterKeys?.length, 2);
  assert.equal(shot1.propKeys?.length, 1);
  assert.equal(/[\u3400-\u9fff]/.test(built.overview), false);
});

test("dramaApi strictly separates business 404s from offline fallback and preserves placement identity", async (t) => {
  const calls: Array<{
    url: string;
    method: string;
    headers: Record<string, string>;
    body?: Record<string, unknown>;
  }> = [];
  const originalFetch = globalThis.fetch;
  const originalSessionStorage = globalThis.sessionStorage;
  const memStore = new Map<string, string>();
  globalThis.sessionStorage = {
    getItem: (k: string) => memStore.get(k) ?? null,
    setItem: (k: string, v: string) => {
      memStore.set(k, v);
    },
    removeItem: (k: string) => {
      memStore.delete(k);
    },
    clear: () => memStore.clear(),
    key: (i: number) => [...memStore.keys()][i] ?? null,
    get length() {
      return memStore.size;
    },
  } as Storage;

  t.after(() => {
    globalThis.fetch = originalFetch;
    globalThis.sessionStorage = originalSessionStorage;
  });

  const projectId = "33333333-3333-4333-8333-333333333333";
  const sourceAssetId = "44444444-4444-4444-8444-444444444444";
  const previewVersion = "55555555-5555-4555-8555-555555555555";
  const fixedOpId = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";

  for (const [status, code, offline] of [
    [404, "project_not_found", false],
    [404, "asset_missing", false],
    [409, "preview_expired", false],
    [404, "operation_rejected", true],
  ] as const) {
    assert.equal(
      isOfflineFallbackError(new ApiError(code, status, code)),
      offline,
      code,
    );
  }
  for (const [status, code] of [
    [0, "network_error"],
    [504, "timeout"],
  ] as const) {
    assert.equal(
      isUncertainWriteError(new ApiError(code, status, code)),
      true,
      code,
    );
  }

  const secondOpId = "99999999-8888-4777-8666-555555555555";
  assert.equal(
    writePendingPlaceOperation(projectId, {
      operationId: fixedOpId,
      confirmedVersion: previewVersion,
      mode: "workbench_workflow",
      storyboardKey: "key-1",
      status: "uncertain",
    }),
    true,
  );
  assert.equal(
    writePendingPlaceOperation(projectId, {
      operationId: secondOpId,
      confirmedVersion: previewVersion,
      mode: "progressive_workflow",
      storyboardKey: "key-2",
      status: "uncertain",
    }),
    true,
  );
  assert.equal(readPendingPlaceOperations(projectId).length, 2);
  assert.equal(readPendingPlaceOperation(projectId, "key-1")?.operationId, fixedOpId);
  assert.equal(readPendingPlaceOperation(projectId, "key-2")?.operationId, secondOpId);
  clearPendingPlaceOperation(projectId, secondOpId);
  assert.equal(readPendingPlaceOperations(projectId).length, 1);
  assert.equal(readPendingPlaceOperation(projectId)?.operationId, fixedOpId);
  clearPendingPlaceOperation(projectId);
  assert.equal(readPendingPlaceOperation(projectId), null);

  for (let idx = 1; idx <= MAX_PENDING_PLACE_OPERATIONS; idx += 1) {
    assert.equal(
      writePendingPlaceOperation(projectId, {
        operationId: `00000000-0000-4000-8000-${String(idx).padStart(12, "0")}`,
        confirmedVersion: previewVersion,
        mode: "workbench_workflow",
        storyboardKey: `cap-key-${idx}`,
        status: "uncertain",
      }),
      true,
    );
  }
  assert.equal(
    writePendingPlaceOperation(projectId, {
      operationId: "00000000-0000-4000-8000-000000000099",
      confirmedVersion: previewVersion,
      mode: "workbench_workflow",
      storyboardKey: "cap-key-9",
      status: "uncertain",
    }),
    false,
  );
  assert.equal(
    readPendingPlaceOperations(projectId).length,
    MAX_PENDING_PLACE_OPERATIONS,
  );
  assert.equal(
    readPendingPlaceOperation(projectId, "cap-key-1")?.operationId,
    "00000000-0000-4000-8000-000000000001",
  );
  assert.equal(
    writePendingPlaceOperation(projectId, {
      operationId: "00000000-0000-4000-8000-000000000001",
      confirmedVersion: previewVersion,
      mode: "workbench_workflow",
      storyboardKey: "cap-key-1",
      status: "submitting",
    }),
    true,
  );
  clearPendingPlaceOperation(
    projectId,
    "00000000-0000-4000-8000-000000000001",
  );
  assert.equal(
    writePendingPlaceOperation(projectId, {
      operationId: "00000000-0000-4000-8000-000000000099",
      confirmedVersion: previewVersion,
      mode: "workbench_workflow",
      storyboardKey: "cap-key-9",
      status: "uncertain",
    }),
    true,
  );
  clearPendingPlaceOperation(projectId);
  assert.equal(readPendingPlaceOperation(projectId), null);

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({
      url: String(input),
      method: init?.method ?? "GET",
      headers: (init?.headers as Record<string, string>) ?? {},
      body: init?.body ? JSON.parse(String(init.body)) : undefined,
    });
    return Response.json({ detail: "Not Found" }, { status: 404 });
  }) as typeof fetch;

  const offlineDraft = await streamStoryboardFromScript(projectId, {
    parseMode: "rule",
    text: "## Scene 1 INT. LAB - NIGHT\nCast: Nova\nNova: Systems online.",
    title: "Lab Pilot",
  });
  assert.equal(offlineDraft.source, "local");
  assert.equal(calls[0]?.headers["X-OpenDirector-Request"], "1");
  assert.ok(calls[0]?.headers["Accept-Language"]);

  globalThis.fetch = (async () =>
    Response.json(
      {
        detail: "Missing project",
        code: "project_not_found",
      },
      { status: 404 },
    )) as typeof fetch;
  await assert.rejects(
    () =>
      streamStoryboardFromScript(projectId, {
        text: "Nova: Systems online.",
      }),
    (err: unknown) =>
      err instanceof ApiError && err.code === "project_not_found",
  );

  calls.length = 0;
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const reqHeaders = (init?.headers as Record<string, string>) ?? {};
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, headers: reqHeaders, body });

    if (url.endsWith("/storyboard/draft/stream")) {
      return Response.json({
        projectId,
        sourceAssetId,
        sourceAssetIds: [sourceAssetId],
        storyboard: sanitizeStoryboardForBackend(
          offlineDraft.response.storyboard,
          { fallbackSourceAssetId: sourceAssetId },
        ),
        timingWarnings: [],
      });
    }
    if (url.endsWith("/storyboard/preview")) {
      return Response.json({
        version: previewVersion,
        projectId,
        eventCursor: 10,
        mode: body?.mode,
        workflowId: "wf_abc123def456",
        title: "Lab Pilot",
        overview: "Lab Pilot overview",
        sources: [
          {
            assetId: sourceAssetId,
            name: "Lab Pilot.md",
            revision: 1,
            fingerprint: `sha256:${"b".repeat(64)}`,
          },
        ],
        shotCount: 1,
        durationMs: 4000,
        scenes: [],
        timingWarnings: [],
        plannedNodes: {
          totalOperations: 8,
          subjectCount: 1,
          imageDraftCount: 3,
          videoDraftCount: 1,
          audioDraftCount: 0,
          mediaJobsSubmitted: 0,
        },
      });
    }
    if (url.endsWith("/storyboard/place")) {
      return Response.json({
        commandId: body?.operationId,
        projectId,
        status: "applied",
        eventCursor: 11,
        changed: [
          {
            objectType: "canvas_item",
            id: "77777777-7777-4777-8777-777777777777",
            revision: 1,
          },
        ],
        issues: [],
        mode: body?.mode,
        workflowId: "wf_abc123def456",
        assetPlacements: [],
        shotPlacements: [],
      });
    }
    throw new Error(url);
  }) as typeof fetch;

  const liveDraft = await streamStoryboardFromScript(projectId, {
    text: "Nova: Systems online.",
    title: "Lab Pilot",
  });
  assert.equal(liveDraft.source, "backend");

  const preview = await previewStoryboard(projectId, {
    storyboard: liveDraft.response.storyboard,
    mode: "workbench_workflow",
  });
  assert.equal(
    isPreviewExpiredError(new ApiError("Expired", 409, "preview_expired")),
    true,
  );

  const placed = await placeStoryboard(projectId, {
    confirmedVersion: preview.version,
    mode: "workbench_workflow",
    storyboard: liveDraft.response.storyboard,
    operationId: fixedOpId,
  });
  assert.equal(placed.commandId, fixedOpId);
  assert.equal(placed.workflowId, "wf_abc123def456");
});

test("ambiguous breakdown responses never submit a second text or model request", async (ctx) => {
  const fetch = ctx.mock.method(globalThis, "fetch", async () => new Response(""));
  for (const parseMode of ["llm", "auto"] as const) {
    for (const reply of ["", "{}", null]) {
      fetch.mock.mockImplementation(async () => {
        if (reply === null) throw new TypeError("Network lost");
        return new Response(reply);
      });
      const previous = fetch.mock.callCount();
      await assert.rejects(streamStoryboardFromScript("project", { text: "Wind.", parseMode }));
      assert.equal(fetch.mock.callCount(), previous + 1);
    }
  }
});

test("streamStoryboardFromScript reads multi-chunk NDJSON streams and cancels ReadableStream on abort", async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  const projectId = "11111111-1111-4111-8111-111111111111";
  const sourceAssetId = "22222222-2222-4222-8222-222222222222";
  const encoder = new TextEncoder();

  const ndjsonLines =
    [
      JSON.stringify({
        type: "anchoring_done",
        parseMode: "llm",
        modelName: "deepseek-flash",
        inputMode: "narrative_script",
        totalSegments: 3,
        charCount: 96,
        segments: [
          {
            id: "seg_001",
            locator: "L1",
            kind: "scene_heading",
            preview: "场1 候车厅",
          },
          {
            id: "seg_002",
            locator: "L2",
            kind: "action",
            preview: "林夏推过旧车票",
          },
          {
            id: "seg_003",
            locator: "L3",
            kind: "dialogue",
            preview: "陈舟：那你呢？",
          },
        ],
      }),
      JSON.stringify({
        type: "llm_delta",
        attempt: 1,
        currentPhase: "extracting_assets",
        receivedChars: 140,
        receivedTokens: 42,
        totalSegments: 3,
        coveredSegmentIndex: 0,
        activeSegmentId: null,
        latestAssets: [{ key: "char_01", kind: "character", name: "林夏" }],
        latestShots: [],
      }),
      JSON.stringify({
        type: "llm_delta",
        attempt: 1,
        currentPhase: "staging_shots",
        receivedChars: 420,
        receivedTokens: 128,
        totalSegments: 3,
        coveredSegmentIndex: 2,
        activeSegmentId: "seg_002",
        latestAssets: [
          { key: "char_01", kind: "character", name: "林夏" },
          { key: "scene_01", kind: "scene", name: "候车厅" },
        ],
        latestShots: [
          {
            number: "01",
            sceneTitle: "场1 候车厅",
            durationMs: 3500,
            visualSnippet: "竖屏9:16中景，林夏手指按住桌面旧车票定格",
            dialogueSnippet: null,
            segmentIds: ["seg_001", "seg_002"],
          },
        ],
      }),
      JSON.stringify({
        type: "verifying",
        attempt: 1,
        verified: true,
        receivedChars: 610,
        receivedTokens: 185,
        assetsClosed: 2,
        shotsCount: 1,
        locatorsMapped: 2,
        timingWarningsCount: 0,
      }),
      JSON.stringify({
        type: "complete",
        response: {
          projectId,
          sourceAssetId,
          sourceAssetIds: [sourceAssetId],
          storyboard: {
            title: "末班车",
            overview: "候车厅推票。",
            scenes: [
              {
                title: "场1 候车厅",
                shots: [
                  {
                    number: "01",
                    durationMs: 3500,
                    text: "画面：林夏推过旧车票",
                    sources: [{ assetId: sourceAssetId, locator: "L2" }],
                  },
                ],
              },
            ],
          },
          timingWarnings: [],
          breakdownMeta: {
            engine: "llm",
            modelName: "deepseek-flash",
            harnessValidated: true,
            repairAttempts: 0,
            notes: [],
          },
        },
      }),
    ].join("\n") + "\n";

  let readerCancelled = false;
  let mode: "normal" | "hang" = "normal";

  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = String(input);
    assert.equal(url.endsWith("/storyboard/draft/stream"), true);
    if (mode === "hang") {
      const hanging = new ReadableStream<Uint8Array>({
        start(ctrl) {
          ctrl.enqueue(encoder.encode(ndjsonLines.split("\n")[0]! + "\n"));
        },
        cancel() {
          readerCancelled = true;
        },
      });
      return new Response(hanging, {
        status: 200,
        headers: { "Content-Type": "application/x-ndjson" },
      });
    }
    const allBytes = encoder.encode(ndjsonLines);
    const stream = new ReadableStream<Uint8Array>({
      start(ctrl) {
        for (let i = 0; i < allBytes.length; i += 29) {
          ctrl.enqueue(allBytes.slice(i, i + 29));
        }
        ctrl.close();
      },
    });
    return new Response(stream, {
      status: 200,
      headers: { "Content-Type": "application/x-ndjson" },
    });
  }) as typeof fetch;

  const receivedEvents: DramaDraftStreamEvent[] = [];
  const res = await streamStoryboardFromScript(
    projectId,
    { text: "场1 候车厅\n林夏推过旧车票", parseMode: "llm" },
    { onEvent: (ev) => receivedEvents.push(ev) },
  );
  assert.equal(res.source, "backend");
  assert.deepEqual(
    receivedEvents.map((e) => e.type),
    ["anchoring_done", "llm_delta", "llm_delta", "verifying", "complete"],
  );
  assert.equal(res.response.storyboard.title, "末班车");

  mode = "hang";
  const abortCtrl = new AbortController();
  const hangPromise = streamStoryboardFromScript(
    projectId,
    { text: "场1 候车厅", parseMode: "llm" },
    {
      onEvent: (ev) => {
        if (ev.type === "anchoring_done") {
          abortCtrl.abort();
        }
      },
    },
    abortCtrl.signal,
  );
  await assert.rejects(hangPromise);
  assert.equal(readerCancelled, true);
});

test("L1-L5 helpers: cascading MM:SS timecodes, dual-track clip clamping, frozen a/b patch IDs, .tsv import, and L1-L5 sanitization", async () => {
  assert.equal(formatDramaTimecodeMmSs(149000), "02:29");
  assert.equal(computeCompileClipDurationMs(2000), 4000);
  assert.equal(computeCompileClipDurationMs(3000), 4000);
  assert.equal(computeCompileClipDurationMs(5000), 5000);

  assert.equal(nextPatchShotNumber(["1-1-06"], "1-1-06", "1-1"), "1-1-06a");
  assert.equal(
    nextPatchShotNumber(["1-1-06", "1-1-06a"], "1-1-06", "1-1"),
    "1-1-06b",
  );

  const tsvFile = new File(["镜号\t起始时码\n1-1-01\t00:00"], "table.tsv", {
    type: "text/tab-separated-values",
  });
  const tsvExtracted = await extractScriptFileText(tsvFile);
  assert.equal(tsvExtracted.format, "tsv");
  assert.match(tsvExtracted.text, /1-1-01/);

  const srcId = "11111111-1111-4111-8111-111111111111";
  const derived = withDerivedDramaTimecodes({
    title: "观测站",
    overview: "概览",
    idsFrozen: true,
    l1Constitution: {
      aspectRatio: "9:16",
      minClipDurationSec: 4,
      maxClipDurationSec: 15,
      targetEpisodeDurationSec: 149,
      visualToneTerms: ["35mm浅景深"],
      narrativeArc: "3s钩子 -> 反转",
      positiveNorms: "纯摄影画面无字幕水印",
      compiledText: "1) 硬约束：画幅 9:16，单镜 4-15s",
    },
    l3Segments: [
      {
        id: "1-1-seg1",
        sceneId: "1-1",
        sceneTitle: "1-1 海岛观测站",
        function: "钩子",
        event: "队员在测量区布置仪器",
        emotionCurve: "冷峻->爆发",
        budgetSec: 12,
        shotIds: ["1-1-01", "1-1-02"],
      },
    ],
    assets: [
      {
        key: "char_01",
        kind: "character",
        name: "林恩",
        description: "观测员",
        anchor: "三十岁，短发",
        baseOutfit: "蓝色外套",
        stateOutfits: { "1-1": "戴黑皮手套", "1-2-03+": "脱去手套裸露双手" },
        revision: 2,
      },
    ],
    scenes: [
      {
        sceneId: "1-1",
        title: "1-1 海岛观测站",
        shots: [
          {
            number: "1-1-01",
            durationMs: 2000,
            text: "画面：探针移动",
            sources: [{ assetId: srcId, locator: "R3" }],
            shotSizeAndAngle: "特写·贴地侧拍",
            cameraMove: "固定",
            firstFrame: "晨光落在刻度线上",
            actionAndLanding: "探针移向刻度线",
            overlayText: "海岛，六月。",
          },
          {
            number: "1-1-02",
            durationMs: 3000,
            text: "画面：队员集合",
            sources: [{ assetId: srcId, locator: "R4" }],
            overlayText: "海岛，六月。",
            overlayContinueFromPrev: true,
            dialogueSpec: {
              speakerRef: "@char_01",
              speakerLabel: "林恩",
              deliveryMode: "off_screen",
              isContinuation: true,
              line: "可以读数了。",
            },
            dialogue: "可以读数了。",
          },
        ],
      },
    ],
  });

  assert.equal(derived.scenes[0]!.shots[0]!.startTimecode, "00:00");
  assert.equal(derived.scenes[0]!.shots[0]!.compileClipDurationMs, 4000);
  assert.equal(derived.scenes[0]!.shots[1]!.startTimecode, "00:02");
  assert.equal(derived.scenes[0]!.shots[1]!.compileClipDurationMs, 4000);

  const sanitized = sanitizeStoryboardForBackend(derived, {
    fallbackSourceAssetId: srcId,
  });
  assert.equal(sanitized.idsFrozen, true);
  assert.equal(Boolean(sanitized.l1Constitution?.compiledText), true);
  assert.equal(sanitized.l3Segments?.length, 1);
  assert.equal(
    sanitized.assets?.[0]?.stateOutfits?.["1-2-03+"],
    "脱去手套裸露双手",
  );
  assert.equal(sanitized.assets?.[0]?.revision, 2);
  assert.equal(
    sanitized.scenes[0]!.shots[1]!.dialogueSpec?.deliveryMode,
    "off_screen",
  );
  assert.equal(sanitized.scenes[0]!.shots[1]!.overlayContinueFromPrev, true);

  assert.equal(typeof rebreakStoryboardSegment, "function");
});

test("speaker counts ignore annotations and repeated cast names across scenes", () => {
  const sampleThreeSceneScript = [
    "【第1集】",
    "场 1-1 内 夜 观测站",
    "出场人物：林恩·贝克（领队），米娅·戴维（向导），记者，队员们",
    "【字幕】海岛，六月",
    "林恩（平静）：出发了。",
    "米娅（疑惑）：去哪？",
    "林恩（轻声）：山顶。",
    "场 1-2 外 晨 悬崖",
    "出场人物：林恩，记者，米娅，青禾（气象员）",
    "记者（低声）：还远吗？",
    "米娅（平静）：快了。",
    "青禾（开心）：看云！",
    "【第2集】",
    "场 2-1 外 晨 悬崖",
    "出场人物：林恩，青禾，米娅，记者，四个队员",
    "林恩（轻声）：天亮了。",
    "青禾（微笑）：风停了。",
  ].join("\n");

  const stats = computeQuickDramaScriptStats(sampleThreeSceneScript);
  assert.ok(stats);
  assert.equal(stats.scenes, 3);
  assert.equal(stats.lines, 8);
  assert.equal(stats.characters, 5);

  const localSb = buildLocalDramaStoryboard({
    scriptText: sampleThreeSceneScript,
  });
  const charNames = (localSb.assets ?? [])
    .filter((a) => a.kind === "character")
    .map((a) => a.name);
  assert.equal(charNames.length, 5);
  assert.equal(
    charNames.some((n) => n.includes("气象员") || n.includes("字幕")),
    false,
  );
});

test("detaching an exact prop survives serialization, a text edit and reattachment", () => {
  const keys = ["prop_1", "prop_10"];
  const shot = {
    number: "01", text: "A", durationMs: 3000, sources: [],
    beatKind: "action" as const, dominantSubjectKey: "prop_10",
    propKeys: keys, propStateRefs: keys.map((k) => ({ assetKey: "@" + k + "@v3" })),
    propTransitions: keys.map((k) => ({ assetKey: "@" + k, location: "ground" as const })),
  };
  const edited = editDramaShots([shot], 0, { propKeys: ["prop_10"] });
  const updated = editDramaShots(edited, 0, { actionAndLanding: "A small correction." });
  const sent = sanitizeStoryboardForBackend({
    title: "A", overview: "A", scenes: [{ title: "A", shots: updated }],
    assets: keys.map((key) => ({ key, name: key, kind: "prop", description: "" })),
  }, { fallbackSourceAssetId: "11111111-1111-4111-8111-111111111111" });
  const saved = sent.scenes[0]!.shots[0]!;
  assert.deepEqual(saved.propKeys, ["prop_10"]);
  assert.deepEqual(saved.propStateRefs, shot.propStateRefs.slice(1));
  assert.deepEqual(saved.propTransitions, shot.propTransitions.slice(1));
  assert.equal(saved.beatKind, shot.beatKind);
  assert.equal(saved.dominantSubjectKey, shot.dominantSubjectKey);
  assert.deepEqual(saved.excludedPropKeys, ["prop_1"]);
  assert.equal(editDramaShots([saved], 0, { propKeys: keys })[0]!.excludedPropKeys, undefined);
});

test("stream reader cancels on error frames and malformed NDJSON, invalid IDs are preserved, and storage failures return false", async (t) => {
  const originalFetch = globalThis.fetch;
  const originalSessionStorage = globalThis.sessionStorage;
  t.after(() => {
    globalThis.fetch = originalFetch;
    globalThis.sessionStorage = originalSessionStorage;
  });

  const projectId = "11111111-1111-4111-8111-111111111111";
  const validSourceId = "22222222-2222-4222-8222-222222222222";
  const encoder = new TextEncoder();

  for (const badChunk of [
    JSON.stringify({
      type: "error",
      status: 502,
      code: "storyboard_stream_failed",
      detail: "Upstream stream failed",
    }) + "\n",
    "{malformed-ndjson\n",
  ]) {
    let cancelled = false;
    globalThis.fetch = (async () => {
      const stream = new ReadableStream<Uint8Array>({
        start(ctrl) {
          ctrl.enqueue(encoder.encode(badChunk));
        },
        cancel() {
          cancelled = true;
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "Content-Type": "application/x-ndjson" },
      });
    }) as typeof fetch;

    await assert.rejects(() =>
      streamStoryboardFromScript(projectId, {
        text: "Scene 1\nAda: Check cancellation.",
        parseMode: "llm",
      }),
    );
    assert.equal(cancelled, true);
  }

  const forwardedBodies: Array<Record<string, unknown>> = [];
  globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
    forwardedBodies.push(
      init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {},
    );
    return Response.json(
      { detail: "Invalid UUID", code: "invalid_input" },
      { status: 422 },
    );
  }) as typeof fetch;

  await assert.rejects(
    () =>
      streamStoryboardFromScript(projectId, {
        assetIds: [validSourceId, "malformed-source"],
        parseMode: "rule",
      }),
    (err: unknown) => err instanceof ApiError && err.status === 422,
  );
  assert.deepEqual(forwardedBodies[0]?.assetIds, [
    validSourceId,
    "malformed-source",
  ]);

  await assert.rejects(
    () =>
      streamStoryboardFromScript(projectId, {
        assetId: "malformed-primary",
        text: "Scene 1\nAda: Conflict.",
        llmModelConfigId: "malformed-llm",
        style: {
          aspectRatio: "9:16",
          stylePreset: "none",
          stylePrompt: "",
          videoModelConfigId: "malformed-video",
        },
        parseMode: "rule",
      }),
    (err: unknown) => err instanceof ApiError && err.status === 422,
  );
  assert.equal(forwardedBodies[1]?.assetId, "malformed-primary");
  assert.equal(forwardedBodies[1]?.text, "Scene 1\nAda: Conflict.");
  assert.equal(forwardedBodies[1]?.llmModelConfigId, "malformed-llm");
  assert.equal(
    (forwardedBodies[1]?.style as Record<string, unknown>)?.videoModelConfigId,
    "malformed-video",
  );

  globalThis.fetch = (async () => {
    throw new TypeError("Failed to fetch");
  }) as typeof fetch;
  await assert.rejects(() =>
    streamStoryboardFromScript(projectId, {
      assetId: "malformed-offline-id",
      text: "Scene 1\nAda: Must not fall back offline.",
      parseMode: "rule",
    }),
  );

  const mixedBoard = sanitizeStoryboardForBackend(
    {
      title: "Source Check",
      overview: "Mixed valid and invalid sources.",
      assets: [
        {
          key: "prop_cup",
          kind: "prop",
          name: "Cup",
          description: "Porcelain cup",
        },
      ],
      scenes: [
        {
          title: "Scene 1",
          shots: [
            {
              number: "01",
              durationMs: 3000,
              text: "Cup on table.",
              sources: [
                { assetId: validSourceId, locator: "L1", excerpt: "First line" },
                { assetId: "bad-source-uuid", locator: "L2" },
              ],
              foreshadowingTag: {
                role: "plant",
                pairId: "cup-clue",
                assetKey: "@prop_cup",
              },
            },
          ],
        },
      ],
    },
    { fallbackSourceAssetId: validSourceId },
  );
  assert.deepEqual(mixedBoard.scenes[0]!.shots[0]!.sources, [
    { assetId: validSourceId, locator: "L1", excerpt: "First line" },
    { assetId: "bad-source-uuid", locator: "L2" },
  ]);
  assert.deepEqual(mixedBoard.scenes[0]!.shots[0]!.foreshadowingTag, {
    role: "plant",
    pairId: "cup-clue",
    assetKey: "@prop_cup",
  });

  globalThis.sessionStorage = {
    getItem: () => null,
    setItem: () => {
      throw new DOMException("Quota exceeded", "QuotaExceededError");
    },
    removeItem: () => {},
    clear: () => {},
    key: () => null,
    length: 0,
  } as Storage;
  assert.equal(
    writePendingPlaceOperation(projectId, {
      operationId: validSourceId,
      confirmedVersion: projectId,
      mode: "workbench_workflow",
      storyboardKey: "k",
      status: "submitting",
    }),
    false,
  );
});

test("mergePendingPlaceOperations and writePendingPlaceOperation agree on overlapping aliases", (t) => {
  const originalSessionStorage = globalThis.sessionStorage;
  const memStore = new Map<string, string>();
  globalThis.sessionStorage = {
    getItem: (key: string) => memStore.get(key) ?? null,
    setItem: (key: string, value: string) => {
      memStore.set(key, value);
    },
    removeItem: (key: string) => {
      memStore.delete(key);
    },
    clear: () => {
      memStore.clear();
    },
    key: (index: number) => Array.from(memStore.keys())[index] ?? null,
    get length() {
      return memStore.size;
    },
  } as Storage;
  t.after(() => {
    globalThis.sessionStorage = originalSessionStorage;
  });

  const projectId = "12121212-1212-4121-8121-121212121212";
  const version = "34343434-3434-4343-8343-343434343434";
  const entryA = {
    operationId: "aaaaaaaa-0000-4000-8000-000000000001",
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: "sk-a",
    sanitizedKey: "san-a",
    status: "uncertain" as const,
  };
  const entryB = {
    operationId: "bbbbbbbb-0000-4000-8000-000000000002",
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: "sk-b",
    sanitizedKey: "san-b",
    status: "uncertain" as const,
  };
  const entryC = {
    operationId: "cccccccc-0000-4000-8000-000000000003",
    confirmedVersion: version,
    mode: "progressive_workflow" as const,
    storyboardKey: "sk-c",
    sanitizedKey: "san-c",
    status: "uncertain" as const,
  };
  const bridgeAB = {
    operationId: "dddddddd-0000-4000-8000-000000000004",
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: "sk-a",
    sanitizedKey: "san-b",
    status: "submitting" as const,
  };

  assert.equal(writePendingPlaceOperation(projectId, entryA), true);
  assert.equal(writePendingPlaceOperation(projectId, entryB), true);
  assert.equal(writePendingPlaceOperation(projectId, entryC), true);
  assert.equal(writePendingPlaceOperation(projectId, bridgeAB), true);

  const mergedTwoKeys = mergePendingPlaceOperations([
    entryA,
    entryB,
    entryC,
    bridgeAB,
  ]);
  const storedTwoKeys = readPendingPlaceOperations(projectId);
  assert.deepEqual(mergedTwoKeys, [entryC, bridgeAB]);
  assert.deepEqual(storedTwoKeys, mergedTwoKeys);

  clearPendingPlaceOperation(projectId);
  const entry1 = {
    operationId: "eeeeeeee-0000-4000-8000-000000000001",
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: "sk-1",
    sanitizedKey: "san-1",
    status: "uncertain" as const,
  };
  const entry2 = {
    operationId: "eeeeeeee-0000-4000-8000-000000000002",
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: "sk-2",
    sanitizedKey: "san-2",
    status: "uncertain" as const,
  };
  const entry3 = {
    operationId: "eeeeeeee-0000-4000-8000-000000000003",
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: "sk-3",
    sanitizedKey: "san-3",
    status: "uncertain" as const,
  };
  const bridgeAllThree = {
    operationId: entry1.operationId,
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: entry2.storyboardKey,
    sanitizedKey: entry3.sanitizedKey,
    status: "submitting" as const,
  };

  assert.equal(writePendingPlaceOperation(projectId, entry1), true);
  assert.equal(writePendingPlaceOperation(projectId, entry2), true);
  assert.equal(writePendingPlaceOperation(projectId, entry3), true);
  assert.equal(writePendingPlaceOperation(projectId, bridgeAllThree), true);

  const mergedThreeKeys = mergePendingPlaceOperations([
    entry1,
    entry2,
    entry3,
    bridgeAllThree,
  ]);
  const storedThreeKeys = readPendingPlaceOperations(projectId);
  assert.deepEqual(mergedThreeKeys, [bridgeAllThree]);
  assert.deepEqual(storedThreeKeys, mergedThreeKeys);

  clearPendingPlaceOperation(projectId);
  const fullPool = Array.from({ length: MAX_PENDING_PLACE_OPERATIONS }, (_, idx) => ({
    operationId: `ffffffff-0000-4000-8000-${String(idx + 1).padStart(12, "0")}`,
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: `full-sk-${idx + 1}`,
    sanitizedKey: `full-san-${idx + 1}`,
    status: "uncertain" as const,
  }));
  for (const item of fullPool) {
    assert.equal(writePendingPlaceOperation(projectId, item), true);
  }
  const bridgeAtCap = {
    operationId: "ffffffff-0000-4000-8000-000000000099",
    confirmedVersion: version,
    mode: "workbench_workflow" as const,
    storyboardKey: "full-sk-1",
    sanitizedKey: "full-san-2",
    status: "submitting" as const,
  };
  assert.equal(writePendingPlaceOperation(projectId, bridgeAtCap), true);
  const mergedAtCap = mergePendingPlaceOperations([...fullPool, bridgeAtCap]);
  const storedAtCap = readPendingPlaceOperations(projectId);
  assert.equal(mergedAtCap.length, MAX_PENDING_PLACE_OPERATIONS - 1);
  assert.deepEqual(storedAtCap, mergedAtCap);

  memStore.set(
    `opendirector.drama.pendingPlace.v1:${projectId}`,
    JSON.stringify([entryA, entryB, entryC, bridgeAB]),
  );
  assert.deepEqual(readPendingPlaceOperations(projectId), [entryC, bridgeAB]);
});
