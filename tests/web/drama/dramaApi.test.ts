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
  diffStoryboard,
  draftStoryboardFromScript,
  dramaStoryboardPaths,
  expandStoryboardShots,
  extractScriptFileText,
  formatDramaTimecodeMmSs,
  isOfflineFallbackError,
  isPreviewExpiredError,
  isUncertainWriteError,
  nextPatchShotNumber,
  placeStoryboard,
  previewStoryboard,
  queryCommandReceipt,
  readPendingPlaceOperation,
  rebreakStoryboardSegment,
  sanitizeStoryboardForBackend,
  ScriptFileFormatError,
  streamStoryboardFromScript,
  syncStoryboardTimeline,
  withDerivedDramaTimecodes,
  writePendingPlaceOperation,
} from "../../../apps/web/src/features/drama/dramaApi.ts";
import type { DramaDraftStreamEvent } from "../../../apps/web/src/features/drama/dramaTypes.ts";
import {
  autoOptimizeStoryboardTiming,
  computeShotTightenFloorMs,
  countConflictingShots,
  resolveMaxVideoClipDurationMs,
} from "../../../apps/web/src/features/drama/dramaPresets.ts";

test("dramaStoryboardPaths builds canonical /creation/projects/{id}/storyboard/* routes", () => {
  const paths = dramaStoryboardPaths("proj_123");
  assert.deepEqual(paths, {
    draft: "/creation/projects/proj_123/storyboard/draft",
    draftStream: "/creation/projects/proj_123/storyboard/draft/stream",
    preview: "/creation/projects/proj_123/storyboard/preview",
    place: "/creation/projects/proj_123/storyboard/place",
    diff: "/creation/projects/proj_123/storyboard/diff",
    syncTimeline: "/creation/projects/proj_123/storyboard/sync-timeline",
    rebreakSegment: "/creation/projects/proj_123/storyboard/rebreak-segment",
    expandShots: "/creation/projects/proj_123/storyboard/expand-shots",
    unpackClip: "/creation/projects/proj_123/storyboard/unpack-clip",
    bindModels: "/creation/projects/proj_123/storyboard/bind-models",
    renderCut: "/creation/projects/proj_123/storyboard/render-cut",
  });
});

test("autoOptimizeStoryboardTiming lengthens short spoken shots, splits long monologues at punctuation, tightens empty slack, and adapts natural target duration", () => {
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

  const longMonologue =
    "今天在这间灯火通明的大厅里，我终于看清了你们所有人藏在笑脸背后的算计与谎言。" +
    "从这一刻起，属于我母亲的那份观测站契约和每一张设计原稿，我都会亲手一件一件全部拿回来！" +
    "谁也别想再用廉价的借口阻拦我离开这里。";

  const rawSb = {
    episodeId: "1",
    title: "测试短剧",
    overview: "测试概览",
    style: {
      aspectRatio: "9:16" as const,
      stylePreset: "none",
      stylePrompt: "",
      targetEpisodeDurationSec: 18,
    },
    assets: [],
    l3Segments: [
      {
        id: "1-1-seg1",
        sceneId: "1-1",
        sceneTitle: "大厅",
        function: "conflict",
        event: "主角当众摊牌",
        emotionCurve: "压抑->爆发",
        budgetSec: 20,
        shotIds: ["1-1-01", "1-1-02", "1-1-03"],
      },
    ],
    scenes: [
      {
        sceneId: "1-1",
        title: "大厅",
        shots: [
          {
            number: "1-1-01",
            durationMs: 2000,
            text: "短镜长台词",
            dialogue: "这封契约明明写着我的名字，你们凭什么私自销毁？",
            dialogueSpec: {
              speakerRef: "@char_01",
              deliveryMode: "on_screen" as const,
              line: "这封契约明明写着我的名字，你们凭什么私自销毁？",
            },
            sources: [{ assetId: "a1", locator: "L1" }],
          },
          {
            number: "1-1-02",
            durationMs: 4000,
            text: "超长独白镜",
            dialogue: longMonologue,
            dialogueSpec: {
              speakerRef: "@char_01",
              deliveryMode: "on_screen" as const,
              line: longMonologue,
            },
            sources: [{ assetId: "a1", locator: "L2" }],
          },
          {
            number: "1-1-03",
            durationMs: 8500,
            text: "纯空镜",
            dialogue: null,
            sources: [{ assetId: "a1", locator: "L3" }],
          },
        ],
      },
    ],
  };

  const res = autoOptimizeStoryboardTiming(rawSb, {
    maxClipDurationMs: 15000,
    adaptTargetToNaturalFloor: true,
  });
  const outShots = res.storyboard.scenes[0]!.shots;
  assert.equal(res.lengthenedCount >= 1, true);
  assert.equal(res.splitShotCount, 1);
  assert.equal(res.tightenedCount, 1);
  assert.equal(res.adaptedToNaturalDuration, true);
  assert.equal(res.storyboard.style?.targetEpisodeDurationSec, 0);

  assert.equal(outShots[0]!.number, "1-1-01");
  assert.equal(outShots[0]!.durationMs >= 6500, true);

  assert.equal(outShots[1]!.number, "1-1-02");
  const monologue = outShots.slice(1, -1);
  assert.equal(
    monologue.map((sh) => sh.dialogueSpec?.line).join(""),
    longMonologue,
  );
  assert.ok(monologue.every((sh) => sh.durationMs <= 15000));
  assert.deepEqual(
    res.storyboard.l3Segments![0]!.shotIds,
    outShots.map((sh) => sh.number),
  );

  const lastShot = outShots[outShots.length - 1]!;
  assert.equal(lastShot.number, "1-1-03");
  assert.equal(lastShot.durationMs, 2500);
});

test("silent reaction caps survive clip boundaries, timecode derivation and backend serialization", () => {
  for (const [action, speech, audio] of [
    ["瞥向一侧。", "留下吧。", "闭唇无声，仅保留环境声。"],
    ["A glance to one side.", "Stay.", "Lips closed, ambience only."],
  ]) {
    const reaction = {
      durationMs: 4000,
      sources: [],
      text: action,
      beatKind: "reaction" as const,
      dominantSubjectKey: "char_01",
      beatGroupId: "a",
    };
    const transition = {
      assetKey: "@prop_01",
      location: "held" as const,
      holderRef: "@char_01",
      detail: "left",
    };
    const optimized = autoOptimizeStoryboardTiming({
      title: "A",
      overview: "A",
      style: {
        aspectRatio: "16:9",
        stylePreset: "animation",
        stylePrompt: "",
        minClipDurationMs: 4000,
      },
      assets: [
        { key: "char_01", kind: "character", name: "A", description: "" },
        { key: "prop_01", kind: "prop", name: "B", description: "" },
      ],
      scenes: [
        {
          title: "A",
          shots: [
            {
              ...reaction,
              number: "01",
              durationMs: 900,
              clipAudioDirection: audio,
            },
            { ...reaction, number: "02", durationMs: 1600 },
            { ...reaction, number: "03" },
            {
              ...reaction,
              number: "04",
              beatGroupId: "b",
              dialogueSpec: { line: speech, speakerRef: "@char_01" },
            },
            {
              ...reaction,
              number: "05",
              beatGroupId: "b",
              beatKind: "action",
              propTransitions: [transition],
            },
            { ...reaction, number: "06", beatGroupId: "c", beatKind: "hold" },
            {
              ...reaction,
              number: "07",
              beatGroupId: "c",
              propTransitions: [transition],
            },
          ],
        },
      ],
    });
    const sent = sanitizeStoryboardForBackend(
      withDerivedDramaTimecodes(optimized.storyboard),
      {
        fallbackSourceAssetId: "11111111-1111-4111-8111-111111111111",
      },
    );
    const shots = sent.scenes[0]!.shots;
    assert.deepEqual(
      shots.map((s) => s.durationMs),
      [1200, 1600, 2000, 4000, 4000, 4000, 4000],
    );
    assert.equal(optimized.lengthenedCount, 1);
    assert.equal(optimized.tightenedCount, 1);
    assert.equal(optimized.savedSlackSec, 2);
    assert.equal(shots[0]!.compileClipDurationMs, 4000);
    assert.equal(shots[0]!.clipAudioDirection, audio);
    assert.equal(shots[2]!.beatKind, "reaction");
    assert.equal(shots[2]!.dominantSubjectKey, shots[3]!.dominantSubjectKey);
    assert.equal(shots[2]!.dominantSubjectKey, "char_01");
    assert.equal(shots[2]!.beatGroupId, "a");
    assert.equal(shots[3]!.beatGroupId, "b");
    assert.deepEqual(shots[4]!.propTransitions, [transition]);
  }
});

test("5s continuations preserve pauses, source state selectors and untouched clip directions through serialization", () => {
  const opening = {
    number: "1-1-01",
    durationMs: 3000,
    text: "Opening",
    sources: [],
    beatGroupId: "clip-a",
    clipSceneBlocking: "Original blocking",
    clipAudioDirection: "Original audio",
  };
  const stateEffectiveShots = { later: "1-1-03", nextScene: "1-2" };
  for (const dialogue of [
    "  We watched the stars for hours...  Then the first one disappeared into the morning. ",
    "  如果这一次我们看见那颗星星……  就把它永远珍藏在这里吧！ ",
  ]) {
    const optimized = autoOptimizeStoryboardTiming({
      title: "Night",
      overview: "Night",
      idsFrozen: true,
      style: {
        aspectRatio: "9:16",
        stylePreset: "animation",
        stylePrompt: "",
        maxClipDurationMs: 5000,
      },
      assets: [
        {
          kind: "scene",
          name: "Sky",
          key: "sky",
          description: "",
          stateEffectiveShots,
        },
        { kind: "character", name: "Ann", key: "char_01", description: "" },
        { kind: "prop", name: "Cover", key: "prop_01", description: "" },
      ],
      scenes: [
        {
          title: "Sky",
          shots: [
            opening,
            {
              number: "1-1-02",
              durationMs: 5000,
              text: dialogue,
              dialogue,
              dialogueSpec: { speakerRef: "@char_01", line: dialogue },
              beatGroupId: "clip-a",
              firstFrame: "Still sky",
              beatKind: "action",
              propTransitions: [{ assetKey: "@prop_01", location: "removed" }],
              shotProse: "Obsolete full action",
              sources: [],
            },
            { ...opening, number: "1-1-03", beatGroupId: "clip-b" },
          ],
        },
      ],
    });
    const sent = sanitizeStoryboardForBackend(optimized.storyboard, {
      fallbackSourceAssetId: "11111111-1111-4111-8111-111111111111",
    });
    const shots = sent.scenes[0]!.shots;
    assert.deepEqual(
      shots.map((s) => s.number),
      ["1-1-01", "1-1-02", "1-1-02a", "1-1-03"],
    );
    assert.deepEqual(sent.assets![0]?.stateEffectiveShots, stateEffectiveShots);
    assert.equal(shots[0]?.clipSceneBlocking, undefined);
    assert.equal(shots[0]?.clipAudioDirection, undefined);
    assert.equal(shots[3]?.clipSceneBlocking, opening.clipSceneBlocking);
    assert.equal(shots[3]?.clipAudioDirection, opening.clipAudioDirection);
    const parts = shots.slice(1, 3);
    assert.equal(parts.map((s) => s.dialogueSpec?.line).join(""), dialogue);
    assert.equal(parts.map((s) => s.dialogue).join(""), dialogue);
    assert.match(parts[0]!.dialogue!, /(?:\.\.\.|……)  $/u);
    assert.equal(parts[1]!.dialogueSpec?.isContinuation, true);
    assert.equal(parts[0]!.propTransitions?.[0]?.location, "removed");
    assert.equal(parts[1]!.propTransitions, undefined);
    assert.equal(parts[1]!.beatKind, undefined);
    for (const shot of parts) {
      assert.equal(shot.dialogueSpec?.speakerRef, "@char_01");
      assert.equal(shot.shotProse, undefined);
      assert.ok(
        shot.durationMs <= 5000 &&
          shot.durationMs >= computeShotTightenFloorMs(shot),
      );
    }
  }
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

test("extractScriptFileText extracts text from .txt, .md, .csv, .docx, and .xlsx files", async () => {
  const mdFile = new File(["## 场1 夜 内 候车厅\n林夏：你来了。"], "ep1.md", {
    type: "text/markdown",
  });
  const mdRes = await extractScriptFileText(mdFile);
  assert.equal(mdRes.format, "md");
  assert.match(mdRes.text, /候车厅/);

  const encoder = new TextEncoder();
  const docxXml = `<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>## 场1 夜 内 咖啡馆</w:t></w:r></w:p>
        <w:p><w:r><w:t>出场：苏晴、陆远</w:t></w:r></w:p>
        <w:p><w:r><w:t>苏晴：好久不见 &amp; 别来无恙。</w:t></w:r></w:p>
      </w:body>
    </w:document>`;
  const docxBlob = await createZip([
    {
      path: "word/document.xml",
      data: encoder.encode(docxXml),
      compress: true,
    },
  ]);
  const docxFile = new File([docxBlob], "episode.docx", {
    type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  });
  const docxRes = await extractScriptFileText(docxFile);
  assert.equal(docxRes.format, "docx");
  assert.equal(
    docxRes.text,
    "## 场1 夜 内 咖啡馆\n出场：苏晴、陆远\n苏晴：好久不见 & 别来无恙。",
  );

  const sharedXml = `<?xml version="1.0" encoding="UTF-8"?>
    <sst><si><t>镜号</t></si><si><t>角色</t></si><si><t>台词</t></si><si><t>1-1</t></si><si><t>林夏</t></si><si><t>快上车！</t></si></sst>`;
  const sheetXml = `<?xml version="1.0" encoding="UTF-8"?>
    <worksheet><sheetData>
      <row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c></row>
      <row r="2"><c r="A2" t="s"><v>3</v></c><c r="B2" t="s"><v>4</v></c><c r="C2" t="s"><v>5</v></c></row>
    </sheetData></worksheet>`;
  const xlsxBlob = await createZip([
    { path: "xl/sharedStrings.xml", data: encoder.encode(sharedXml) },
    { path: "xl/worksheets/sheet1.xml", data: encoder.encode(sheetXml) },
  ]);
  const xlsxFile = new File([xlsxBlob], "shots.xlsx", {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  const xlsxRes = await extractScriptFileText(xlsxFile);
  assert.equal(xlsxRes.format, "xlsx");
  assert.equal(xlsxRes.text, "镜号,角色,台词\n1-1,林夏,快上车！");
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

  assert.equal(sanitized.style?.imageModelConfigId, null);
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

test("dramaApi strictly separates business 404s from offline fallback and supports receipt.get replay", async (t) => {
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
  const timelineItemId = "66666666-6666-4666-8666-666666666666";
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

  writePendingPlaceOperation(projectId, {
    operationId: fixedOpId,
    confirmedVersion: previewVersion,
    mode: "workbench_workflow",
    storyboardKey: "key-1",
    status: "uncertain",
  });
  assert.equal(readPendingPlaceOperation(projectId)?.operationId, fixedOpId);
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

  const offlineDraft = await draftStoryboardFromScript(projectId, {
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
      draftStoryboardFromScript(projectId, {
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

    if (url.endsWith("/queries") && body?.type === "receipt.get") {
      return Response.json({
        commandId: body.objectId,
        status: "applied",
        eventCursor: 11,
        changed: [
          {
            objectType: "canvas_item",
            id: "77777777-7777-4777-8777-777777777777",
            revision: 1,
          },
        ],
      });
    }
    if (url.endsWith("/storyboard/draft")) {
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
    if (url.endsWith("/storyboard/diff")) {
      return Response.json({
        projectId,
        eventCursor: 11,
        changes: [],
      });
    }
    return Response.json({
      status: "applied",
      projectId,
      eventCursor: 12,
      timelineItemId,
      timelineEditorId: "88888888-8888-4888-8888-888888888888",
      timelineRevision: 1,
      aspectRatio: "9:16",
      width: 1080,
      height: 1920,
      fps: 24,
      durationSeconds: 4.0,
      visualClipCount: 1,
      videoClipCount: 0,
      animaticImageClipCount: 1,
      audioClipCount: 0,
      subtitleOverlayCount: 1,
      shots: [],
    });
  }) as typeof fetch;

  const receiptCheck = await queryCommandReceipt(projectId, fixedOpId);
  assert.equal(receiptCheck?.commandId, fixedOpId);

  const liveDraft = await draftStoryboardFromScript(projectId, {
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

  const diff = await diffStoryboard(projectId, {
    version: preview.version,
    changes: [
      {
        itemId: "77777777-7777-4777-8777-777777777777",
        text: "Updated shot text",
      },
    ],
  });
  assert.equal(diff.eventCursor, 11);

  const synced = await syncStoryboardTimeline(projectId, {
    workflowId: placed.workflowId,
    aspectRatio: "9:16",
    timelineItemId,
  });
  assert.equal(synced.status, "applied");
  assert.equal(synced.width, 1080);
  assert.equal(synced.height, 1920);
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
  assert.equal(typeof expandStoryboardShots, "function");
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
