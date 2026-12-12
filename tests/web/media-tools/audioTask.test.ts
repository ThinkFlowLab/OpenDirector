import assert from "node:assert/strict";
import test from "node:test";
import {
  DUBBING_LANGUAGES,
  audioTaskParameters,
  authoredSubtitle,
  chosenAudioTask,
  declaredAudioTasks,
  dubbingSubtitles,
  quotedSpeech,
  repairedSubtitle,
  retitleDubbingLanguage,
  subtitleAssetLanguage,
  subtitleChoices,
  subtitleForLanguage,
  subtitleForTargetLanguage,
  subtitleMenuRows,
} from "../../../apps/web/src/features/media-tools/audioTask.ts";
import { serviceAudioSettings, backendBlocker, type ModelConfig } from "../../../apps/web/src/backend/rules.ts";
import { setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";

const seedAudio = (
  tasks: (
    | "text2audio"
    | "separation"
    | "dubbing"
  )[],
): ModelConfig => ({
  id: crypto.randomUUID(),
  kind: "audio",
  url: "http://127.0.0.1:8010/v1",
  modelId: "doubao-seed-audio-1-5-261128",
  connectionType: "self_hosted",
  protocol: "volcengine",
  authMode: "none",
  inputRules: {
    profile: "seed-audio",
    allowedKinds: ["image", "audio", "video"],
    maxImages: 1,
    maxVideos: 1,
    maxAudios: 6,
    videoModes: [],
    audioTasks: tasks,
    outputFormats: ["mp3", "wav"],
  },
});

const dubbing = {
  mode: "audio" as const,
  model: "",
  aspectRatio: "auto",
  durationSeconds: 0,
  resolution: "auto",
  prompt: "Dub the speech into the target language.",
  audioCreationType: "audio" as const,
  audioMode: "unified" as const,
  audioTask: "dubbing" as const,
};

test("a model only offers the operations it publishes, in its own order", () => {
  assert.deepEqual(declaredAudioTasks(["dubbing", "text2audio", "unknown"]), [
    "dubbing",
    "text2audio",
  ]);
  assert.deepEqual(declaredAudioTasks(undefined), []);
  assert.equal(chosenAudioTask({}, ["separation", "dubbing"]), "separation");
  assert.equal(chosenAudioTask({ audioTask: "dubbing" }, ["separation"]), "separation");
  assert.equal(chosenAudioTask({ audioTask: "dubbing" }, []), "text2audio");
  assert.equal(chosenAudioTask({ audioTask: "dubbing" }), "dubbing");
});

test("a persisted operation the model does not publish falls back to speech", () => {
  assert.equal(
    chosenAudioTask({ audioTask: "reference" } as never),
    "text2audio",
  );
});

test("only dubbing asks the provider for a language and a subtitle", () => {
  assert.deepEqual(
    audioTaskParameters({ audioTask: "text2audio", targetLanguage: "en" }),
    {},
  );
  assert.deepEqual(
    audioTaskParameters({ audioTask: "separation", subtitleAssetId: "a" }),
    { taskType: "separation" },
  );
  assert.deepEqual(
    audioTaskParameters({
      audioTask: "dubbing",
      targetLanguage: "en",
      sourceLanguage: "zh",
      subtitleAssetId: "subtitle",
    }),
    {
      taskType: "dubbing",
      targetLanguage: "en",
      sourceLanguage: "zh",
      subtitleAssetId: "subtitle",
    },
  );
  assert.deepEqual(audioTaskParameters({ audioTask: "dubbing", targetLanguage: "xx" }), {
    taskType: "dubbing",
    targetLanguage: "en",
  });
  assert.deepEqual(audioTaskParameters({ audioTask: "dubbing" }), {
    taskType: "dubbing",
    targetLanguage: "en",
  });
  assert.deepEqual(
    audioTaskParameters({ audioTask: "dubbing", sourceLanguage: "en" }),
    { taskType: "dubbing", targetLanguage: "zh", sourceLanguage: "en" },
  );
});

test("a public video link rides with speech or dubbing but never separation", () => {
  const link = "https://cdn.example/clip.mp4";
  assert.deepEqual(
    audioTaskParameters({
      audioTask: "text2audio",
      videoUrl: ` ${link} `,
      outputVideo: true,
    }),
    { outputVideo: true, videoUrl: link },
  );
  assert.deepEqual(
    audioTaskParameters({ audioTask: "dubbing", videoUrl: link }),
    { taskType: "dubbing", targetLanguage: "en", videoUrl: link },
  );
  assert.deepEqual(
    audioTaskParameters({ audioTask: "separation", videoUrl: link }),
    { taskType: "separation" },
  );
  assert.deepEqual(
    audioTaskParameters({ audioTask: "text2audio", videoUrl: "ftp://cdn.example/a" }),
    {},
  );
});

test("a playable re-voice is requested only for speech", () => {
  assert.deepEqual(
    audioTaskParameters({ audioTask: "text2audio", outputVideo: true }),
    { outputVideo: true },
  );
  assert.deepEqual(
    audioTaskParameters({ audioTask: "dubbing", outputVideo: true }),
    { taskType: "dubbing", targetLanguage: "en" },
  );
  assert.deepEqual(
    audioTaskParameters({ audioTask: "text2audio" }),
    {},
  );
});

test("a project offers only its subtitle files for dubbing", () => {
  assert.deepEqual(
    subtitleChoices([
      { id: "1", name: "lines.srt", kind: "text", mimeType: "application/x-subrip" },
      { id: "2", name: "notes.txt", kind: "text", mimeType: "text/plain" },
      { id: "3", name: "clip.mp4", kind: "video", mimeType: "video/mp4" },
    ]),
    [{ id: "1", name: "lines.srt", label: "lines.srt" }],
  );
});

test("duplicate subtitle files collapse to one entry per label", () => {
  const prompt =
    "用视频里人物的声音，朗读以下旁白：“大家好，欢迎来到OpenDirector的课堂。”";
  const assets = [
    {
      id: "1",
      name: `${prompt} -subtitle-target_srt.srt`,
      kind: "text",
      mimeType: "application/x-subrip",
    },
    {
      id: "2",
      name: `${prompt} -subtitle-target_srt.jsonl`,
      kind: "text",
      mimeType: "application/x-subrip",
    },
    {
      id: "3",
      name: `${prompt} -subtitle-target_srt.srt`,
      kind: "text",
      mimeType: "application/x-subrip",
    },
  ];
  assert.deepEqual(subtitleChoices(assets), [
    {
      id: "3",
      name: `${prompt} -subtitle-target_srt.srt`,
      label: "target_srt.srt",
    },
  ]);
  assert.equal(subtitleChoices(assets, "1")[0].id, "1");
});

test("the same subtitle label in another language stays selectable", () => {
  const prompt = "用视频里人物的声音，朗读以下旁白。";
  const choices = subtitleChoices([
    {
      id: "ja",
      name: `${prompt} -subtitle-target_srt.srt`,
      kind: "text",
      mimeType: "application/x-subrip",
      language: "ja",
    },
    {
      id: "ko",
      name: `${prompt} -subtitle-target_srt.srt`,
      kind: "text",
      mimeType: "application/x-subrip",
      language: "ko",
    },
  ]);
  assert.deepEqual(choices, [
    {
      id: "ja",
      name: `${prompt} -subtitle-target_srt.srt`,
      label: "target_srt.srt",
      language: "ja",
    },
    {
      id: "ko",
      name: `${prompt} -subtitle-target_srt.srt`,
      label: "target_srt.srt",
      language: "ko",
    },
  ]);
});

test("a subtitle knows the language of the dubbing run that wrote it", () => {
  const prompt = "保持视频中的音色和情绪，将视频里的语音翻译为日语。";
  const job = {
    id: "job",
    execution: {
      kind: "audio",
      targetLanguage: "ja",
      sourceLanguage: "zh",
    },
  };
  assert.equal(
    subtitleAssetLanguage(
      {
        name: `${prompt}-subtitle-target_srt.srt`,
        provenance: { jobId: "job" },
      },
      [job],
    ),
    "ja",
  );
  assert.equal(
    subtitleAssetLanguage(
      {
        name: `${prompt}-subtitle-source_srt.srt`,
        provenance: { jobId: "job" },
      },
      [job],
    ),
    "zh",
  );
  assert.equal(
    subtitleAssetLanguage(
      {
        name: `${prompt}-subtitle-target_jsonl.jsonl`,
        provenance: { jobId: "job" },
      },
      [job],
    ),
    "ja",
  );
  assert.equal(
    subtitleAssetLanguage(
      {
        name: `${prompt}-subtitle-source_jsonl.jsonl`,
        provenance: { jobId: "job" },
      },
      [job],
    ),
    "zh",
  );
  assert.equal(subtitleAssetLanguage({ name: "approved-en.srt" }), "en");
  assert.equal(subtitleAssetLanguage({ name: "notes-zh-CN.srt" }), "zh");
  assert.equal(subtitleAssetLanguage({ name: "lines.srt" }), undefined);
});

test("the picker marks a source transcript so it is not mistaken for the target", () => {
  const prompt = "将视频里的语音翻译为日语。";
  const [source, target] = subtitleChoices([
    {
      id: "s",
      name: `${prompt}-subtitle-source_srt.srt`,
      kind: "text",
      mimeType: "application/x-subrip",
      language: "zh",
    },
    {
      id: "t",
      name: `${prompt}-subtitle-target_srt.srt`,
      kind: "text",
      mimeType: "application/x-subrip",
      language: "ja",
    },
  ]);
  assert.equal(source.source, true);
  assert.equal(source.language, "zh");
  assert.equal(target.source, undefined);
  assert.equal(target.language, "ja");
});

test("an imported subtitle counts as the user's own file", () => {
  assert.equal(authoredSubtitle("imported"), true);
  assert.equal(authoredSubtitle("upload"), true);
  assert.equal(authoredSubtitle("generated"), false);
  assert.equal(authoredSubtitle(undefined), false);
});

test("every subtitle file stays selectable beside the language rows", () => {
  const choices = [
    {
      id: "en-old",
      name: "take-one-en.srt",
      label: "take-one-en.srt",
      language: "en" as const,
      authored: true,
    },
    {
      id: "en-new",
      name: "take-two-en.srt",
      label: "take-two-en.srt",
      language: "en" as const,
      authored: true,
    },
    { id: "plain", name: "lines.srt", label: "lines.srt", authored: true },
    {
      id: "ja",
      name: "target_srt.srt",
      label: "target_srt.srt",
      language: "ja" as const,
    },
  ];
  const rows = subtitleMenuRows(choices);
  assert.deepEqual(
    rows.slice(0, DUBBING_LANGUAGES.length).map((row) => row.value),
    [...DUBBING_LANGUAGES],
  );
  assert.equal(rows.find((row) => row.value === "en")?.choice?.id, "en-new");
  assert.equal(rows.find((row) => row.value === "ja")?.choice?.id, "ja");
  assert.deepEqual(
    rows
      .slice(DUBBING_LANGUAGES.length)
      .map((row) => [row.value, row.choice?.id]),
    [
      ["asset:en-old", "en-old"],
      ["asset:plain", "plain"],
    ],
  );
});

test("dubbing keeps the user's own subtitles and drops a generated source transcript", () => {
  const choices = [
    { id: "en", name: "approved-en.srt", label: "approved-en.srt", language: "en" as const, authored: true },
    { id: "unknown", name: "script.srt", label: "script.srt", authored: true },
    { id: "target", name: "target_srt.srt", label: "target_srt.srt", language: "ja" as const },
    { id: "source", name: "source_srt.srt", label: "source_srt.srt", source: true },
    { id: "source-en", name: "source_srt.srt", label: "source_srt.srt", language: "en" as const, source: true },
  ];
  assert.deepEqual(
    dubbingSubtitles(choices).map((choice) => choice.id),
    ["en", "unknown", "target"],
  );
});

test("changing the dubbing language finds a subtitle in that language", () => {
  const choices = [
    { id: "en", name: "approved-en.srt", label: "approved-en.srt", language: "en" as const, authored: true },
    { id: "ja", name: "target_srt.srt", label: "target_srt.srt", language: "ja" as const },
    { id: "ja-new", name: "target_srt.srt", label: "target_srt.srt", language: "ja" as const },
    { id: "unknown", name: "script.srt", label: "script.srt", authored: true },
  ];
  assert.equal(subtitleForLanguage(choices, "ja")?.id, "ja-new");
  assert.equal(
    subtitleForLanguage(
      [
        { id: "ja-upload", name: "approved-ja.srt", label: "approved-ja.srt", language: "ja" as const, authored: true },
        { id: "ja-run", name: "target_srt.srt", label: "target_srt.srt", language: "ja" as const },
      ],
      "ja",
    )?.id,
    "ja-upload",
  );
  assert.equal(subtitleForLanguage(choices, "ko"), undefined);
  assert.equal(subtitleForLanguage(choices, undefined), undefined);
});

test("a target language change carries the subtitle with it", () => {
  const choices = [
    { id: "en", name: "approved-en.srt", label: "approved-en.srt", language: "en" as const, authored: true },
    { id: "ja", name: "target_srt.srt", label: "target_srt.srt", language: "ja" as const },
    { id: "unknown", name: "approved-script.srt", label: "approved-script.srt", authored: true },
    { id: "generated", name: "source_srt.srt", label: "source_srt.srt" },
  ];
  const en = choices[0];
  assert.equal(subtitleForTargetLanguage(choices, en, "en"), en);
  assert.equal(subtitleForTargetLanguage(choices, en, "ja")?.id, "ja");
  assert.equal(subtitleForTargetLanguage(choices, undefined, "ja")?.id, "ja");
  assert.equal(subtitleForTargetLanguage(choices, en, "ko"), undefined);
  assert.equal(subtitleForTargetLanguage(choices, choices[2], "ja"), choices[2]);
  assert.equal(subtitleForTargetLanguage(choices, choices[3], "ja")?.id, "ja");
  assert.equal(subtitleForTargetLanguage(choices, choices[3], "ko"), undefined);
});

test("opening the panel repairs a stale generated subtitle but not a user's file", () => {
  const choices = [
    { id: "en", name: "approved-en.srt", label: "approved-en.srt", language: "en" as const, authored: true },
    { id: "ja", name: "target_srt.srt", label: "target_srt.srt", language: "ja" as const },
    { id: "source", name: "source_srt.srt", label: "source_srt.srt", source: true },
    { id: "script", name: "my-script.srt", label: "my-script.srt", authored: true },
  ];
  assert.equal(repairedSubtitle(choices, choices[1], "en")?.id, "en");
  assert.equal(repairedSubtitle(choices, choices[1], "ko"), undefined);
  assert.equal(repairedSubtitle(choices, choices[2], "ja")?.id, "ja");
  assert.equal(repairedSubtitle(choices, choices[1], "ja"), choices[1]);
  assert.equal(repairedSubtitle(choices, choices[3], "ja"), choices[3]);
});

test("a generated source transcript stays out of selection after the name changes", () => {
  const choices = [
    { id: "en", name: "approved-en.srt", label: "approved-en.srt", language: "en" as const, authored: true },
    { id: "renamed", name: "take.srt", label: "take.srt", language: "en" as const, source: true },
  ];
  assert.equal(subtitleForLanguage(choices, "en")?.id, "en");
  assert.equal(subtitleForTargetLanguage(choices, choices[1], "en")?.id, "en");
  assert.equal(repairedSubtitle(choices, choices[1], "en")?.id, "en");
  const [authored] = subtitleChoices([
    {
      id: "a",
      name: "client-source_srt.srt",
      kind: "text",
      mimeType: "application/x-subrip",
      language: "en",
      authored: true,
    },
  ]);
  assert.equal(authored.source, undefined);
  const [generated] = subtitleChoices([
    {
      id: "b",
      name: "renamed.srt",
      kind: "text",
      mimeType: "application/x-subrip",
      language: "en",
      source: true,
    },
  ]);
  assert.equal(generated.source, true);
});

test("switching to a model without dubbing drops the language it collected", () => {
  const settings = { ...dubbing, targetLanguage: "en", subtitleAssetId: "subtitle" };
  const kept = serviceAudioSettings(settings, seedAudio(["text2audio", "dubbing"]));
  assert.equal(kept.audioTask, "dubbing");
  assert.equal(kept.targetLanguage, "en");
  assert.equal(kept.subtitleAssetId, "subtitle");
  const dropped = serviceAudioSettings(settings, seedAudio(["text2audio"]));
  assert.equal(dropped.audioTask, "text2audio");
  assert.equal(dropped.targetLanguage, undefined);
  assert.equal(dropped.subtitleAssetId, undefined);
});

test("dubbing fills the language it has to translate into", () => {
  setActiveLocale("zh-CN");
  const model = seedAudio(["text2audio", "dubbing"]);
  const link = "https://cdn.example/clip.mp4";
  const settings = serviceAudioSettings(
    { ...dubbing, modelConfigId: model.id, videoUrl: link },
    model,
  );
  assert.equal(settings.targetLanguage, "en");
  assert.equal(backendBlocker(settings, [], [model]), null);
  const fromEnglish = serviceAudioSettings(
    {
      ...dubbing,
      sourceLanguage: "en",
      modelConfigId: model.id,
      videoUrl: link,
    },
    model,
  );
  assert.equal(fromEnglish.targetLanguage, "zh");
  assert.equal(fromEnglish.sourceLanguage, "en");
  setActiveLocale("zh-CN");
});

test("a dubbing title follows the language it now produces", () => {
  assert.equal(
    retitleDubbingLanguage("⑩ 同源多语种 · 日语", "日语", "阿拉伯语"),
    "⑩ 同源多语种 · 阿拉伯语",
  );
  assert.equal(
    retitleDubbingLanguage("Dubbing · Japanese  ", "Japanese", "Arabic"),
    "Dubbing · Arabic  ",
  );
  assert.equal(
    retitleDubbingLanguage("Dubbing · Japanese", "Japanese", "Arabic"),
    "Dubbing · Arabic",
  );
  assert.equal(
    retitleDubbingLanguage("⑫ 按字幕重配音 · 英语（审定 SRT）", "英语", "英语"),
    "⑫ 按字幕重配音 · 英语（审定 SRT）",
  );
  assert.equal(
    retitleDubbingLanguage("⑩ 同源多语种", "日语", "阿拉伯语"),
    "⑩ 同源多语种",
  );
  assert.equal(retitleDubbingLanguage("", "日语", "阿拉伯语"), "");
});

test("quoted speech is separated from the delivery instruction", () => {
  assert.equal(
    quotedSpeech(
      "参考样音中的女声音色，跟随画面的节奏说：“欢迎来到课堂。”语速自然。",
    ),
    "欢迎来到课堂。",
  );
  assert.equal(quotedSpeech('Say "Hello there." warmly.'), "Hello there.");
  assert.equal(
    quotedSpeech("说：“第一句。”然后停顿，再说：“第二句。”"),
    "第一句。\n第二句。",
  );
  assert.equal(quotedSpeech("跟着画面配一段动效声。"), null);
  assert.equal(quotedSpeech(undefined), null);
});
