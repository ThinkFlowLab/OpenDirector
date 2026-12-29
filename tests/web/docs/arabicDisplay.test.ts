import assert from "node:assert/strict";
import { test } from "node:test";
import type { GenerationFailure } from "../../../apps/web/src/contracts/generated.ts";
import type { ModelConfig } from "../../../apps/web/src/backend/rules.ts";
import { assistantToolText } from "../../../apps/web/src/features/assistant/assistantToolText.ts";
import { PREVIEW_LABEL_KEYS } from "../../../apps/web/src/features/canvas/creationPreviewText.ts";
import { generationFailureMessage } from "../../../apps/web/src/features/canvas/generationFailureText.ts";
import { toolReasonText } from "../../../apps/web/src/features/media-tools/toolReasonText.ts";
import { toolTaskError, toolTaskPhase } from "../../../apps/web/src/features/media-tools/toolTaskText.ts";
import { translateToolText } from "../../../apps/web/src/features/media-tools/toolText.ts";
import { capabilityErrorText } from "../../../apps/web/src/features/providers/capabilityErrorText.ts";
import { modelDescription } from "../../../apps/web/src/features/providers/modelDescriptions.ts";
import { providerLabel, providerNameForBailian, providerOptions } from "../../../apps/web/src/features/providers/providerPresets.ts";
import { getActiveLocale, setActiveLocale, translate } from "../../../apps/web/src/i18n/messages.ts";

const CJK = /[\u3400-\u9fff]/;
const ARABIC = /[\u0600-\u06ff]/;

function assertArabic(value: string | undefined) {
  assert.equal(typeof value, "string");
  assert.match(value!, ARABIC);
  assert.doesNotMatch(value!, CJK);
}

function assertNoCjk(value: string | undefined) {
  if (value === undefined) return;
  assert.doesNotMatch(value, CJK);
}

function failure(patch: Partial<GenerationFailure>): GenerationFailure {
  return {
    category: "input",
    stage: "submit",
    message: "生成服务拒绝了输入内容或参数。",
    suggestion: "请检查生成要求、参数和模型支持范围。",
    providerCode: null,
    requestId: null,
    httpStatus: 400,
    providerStatus: null,
    ...patch,
  };
}

test("Arabic plurals use zero one two few many and other forms", () => {
  assert.equal(translate("ar-EG", "common.count.items", { count: 0 }), "لا عناصر");
  assert.equal(translate("ar-EG", "common.count.items", { count: 1 }), "عنصر واحد");
  assert.equal(translate("ar-EG", "common.count.items", { count: 2 }), "عنصران");
  assert.equal(
    translate("ar-EG", "common.count.items", { count: 3 }),
    "\u20683\u2069 عناصر",
  );
  assert.equal(
    translate("ar-EG", "common.count.items", { count: 11 }),
    "\u206811\u2069 عنصرًا",
  );
  assert.equal(
    translate("ar-EG", "common.count.items", { count: 100 }),
    "\u2068100\u2069 عنصر",
  );
  assert.equal(
    translate("ar-EG", "common.count.items", { count: 1234567 }),
    "\u20681,234,567\u2069 عنصرًا",
  );
  assert.equal(
    translate("ar-EG", "assistant.reply.showEarlier", { count: 2 }),
    "عرض استدعاءين سابقين",
  );
  assert.equal(
    translate("ar-EG", "library.selected", { count: 3 }),
    "تم تحديد \u20683\u2069 عناصر",
  );
  assert.equal(
    translate("ar-EG", "errors.refs.connected"),
    "متصل",
  );
  assert.equal(translate("ar-EG", "settings.workspace"), "مجلد بيانات المشاريع");
  assert.equal(
    translate("ar-EG", "settings.workspaceHint"),
    "تعيش المشاريع والأصول وبيانات المشروع هنا. تقع بيئات الاستدلال افتراضيًا في المجلد الفرعي .opendirector/local-inference. اختر مجلدًا خاصًا موثوقًا. التبديل يحفظ المشروع الحالي ويحدّث قائمة المشاريع. تبقى إعدادات التطبيق وبيانات الاعتماد في مكانها.",
  );
  assert.equal(
    translate("ar-EG", "settings.folderUnavailable"),
    "المجلد المحدد غير متاح",
  );
  assert.equal(translate("ar-EG", "settings.workspaceChoose"), "اختر مجلدًا");
  assert.equal(
    translate("ar-EG", "settings.workspaceReset"),
    "مسح التحديد",
  );
  assert.equal(
    translate("ar-EG", "settings.folderConflict"),
    "تعذّر تحديث التحديد. أعد التشغيل وتحقق من المجلد وأذوناته.",
  );
  assert.equal(
    translate("ar-EG", "settings.folderRecovery"),
    "أعد توصيل القرص أو تحقق من الأذونات، ثم أعد التشغيل. يمكنك أيضًا اختيار مجلد آخر أو مسح التحديد وإعادة التشغيل لاستخدام مجلد البيئة أو المجلد الافتراضي. تبقى الملفات الحالية في مكانها.",
  );
  assert.equal(translate("ar-EG", "settings.folderPath"), "المجلد الحالي");
  assert.equal(translate("ar-EG", "settings.folderPlaces"), "المواقع");
  assert.equal(translate("ar-EG", "settings.folderHidden"), "إظهار المجلدات المخفية");
  assert.equal(translate("ar-EG", "settings.folderSelect"), "اختيار هذا المجلد");
  assert.equal(translate("ar-EG", "settings.hfHome"), "مجلد النماذج المحلية");
  assert.equal(translate("ar-EG", "settings.diskUnavailable"), "مساحة القرص غير متاحة");
  assert.equal(
    translate("ar-EG", "settings.storageChange"),
    "تغيير مواقع التخزين",
  );
  assert.equal(translate("ar-EG", "settings.storageBack"), "العودة إلى الإعداد");
  assert.equal(
    translate("ar-EG", "settings.storageExplain"),
    "لتغيير ذاكرة التخزين المؤقت اختر النماذج المحلية. تبدّل بيانات المشروع قائمة المشاريع وبيئة الاستدلال الافتراضية. يُعاد التحقق من المساحة تلقائيًا. تبقى الملفات الحالية في مكانها.",
  );
  assert.equal(translate("ar-EG", "firstRun.harnessHint"), "اختر مساعدًا لاستخدام إعداده الحالي.");
  assert.equal(translate("ar-EG", "firstRun.checkAgain"), "تحقق مرة أخرى");
  assert.equal(translate("ar-EG", "firstRun.dshMissing"), "لم يُعثر على أمر dsh");
  assert.equal(
    translate("ar-EG", "firstRun.dshLogin"),
    "سجّل الدخول إلى DeepSeek Harness، ثم عد إلى هنا للتحقق مرة أخرى.",
  );
  assert.equal(
    translate("ar-EG", "assistant.failure.dsh.workspace"),
    "رُفض الوصول إلى مساحة العمل. لم يبدأ DeepSeek Harness ولم يُرسل أي توليد. تحقق من أذونات القراءة والكتابة لهذا الحساب على هذا المجلد فقط، ثم اختر «تعديل وإعادة إرسال».",
  );
  assert.equal(
    translate("ar-EG", "assistant.failure.dsh.launch"),
    "حظر النظام تشغيل dsh قبل إرسال أي توليد. تحقق مما إذا كان هذا الحساب يستطيع تشغيل dsh في هذا المجلد، ثم اختر «تعديل وإعادة إرسال».",
  );
  assert.equal(
    translate("ar-EG", "assistant.failure.dsh.sandbox"),
    "تعذّر على إحدى أدوات DeepSeek Harness استخدام مساحة العمل. تحقق من توفر بيئة العزل وأذونات القراءة والكتابة لهذا المجلد، وراجع المهام الحالية قبل اختيار «تعديل وإعادة إرسال» لتجنب التكرار.",
  );
  assert.equal(
    translate("ar-EG", "localModels.disk.recheck"),
    "إعادة التحقق من المساحة",
  );
  assert.equal(
    translate("ar-EG", "localModels.disk.short", { amount: "2 GiB" }),
    "ينقص \u20682 GiB\u2069. حرّر مساحة وتحقق مرة أخرى.",
  );
  assert.equal(
    translate("ar-EG", "generation.frame.projectImages"),
    "صور المشروع",
  );
  assert.equal(
    translate("ar-EG", "errors.mask.recognized", { count: 1 }),
    "تم التعرف على عنصر واحد. عدّله بالتحديد السريع أو الفرشاة أو الممحاة.",
  );
  assert.equal(
    translate("ar-EG", "errors.mask.recognized", { count: 5 }),
    "تم التعرف على \u20685\u2069 عناصر. عدّلها بالتحديد السريع أو الفرشاة أو الممحاة.",
  );
  assert.equal(
    translate("ar-EG", "models.service.willEnableCurrent", {
      count: 1,
      model: "model-a",
    }),
    "سيتم تفعيل \u20681\u2069 نموذج؛ المتابعة باستخدام \u2068model-a\u2069",
  );
  assert.equal(
    translate("ar-EG", "models.service.willEnableCurrent", {
      count: 2,
      model: "model-b",
    }),
    "سيتم تفعيل نموذجين؛ المتابعة باستخدام \u2068model-b\u2069",
  );
  assert.equal(
    translate("ar-EG", "models.service.willEnableCurrent", {
      count: 5,
      model: "model-c",
    }),
    "سيتم تفعيل \u20685\u2069 نماذج؛ المتابعة باستخدام \u2068model-c\u2069",
  );
  assert.equal(
    translate("ar-EG", "models.service.willEnableCurrent", {
      count: 11,
      model: "model-d",
    }),
    "سيتم تفعيل \u206811\u2069 نموذجًا؛ المتابعة باستخدام \u2068model-d\u2069",
  );
  assert.equal(
    translate("ar-EG", "models.service.willEnableCurrent", {
      count: 100,
      model: "model-e",
    }),
    "سيتم تفعيل \u2068100\u2069 نموذج؛ المتابعة باستخدام \u2068model-e\u2069",
  );
  assert.equal(
    translate("en-US", "errors.mask.recognized", { count: 2 }),
    "Recognized 2 objects. Adjust them with quick select, the brush, or the eraser.",
  );
});

test("Arabic display tables do not leak Chinese", () => {
  const previous = getActiveLocale();
  setActiveLocale("ar-EG");
  try {
    assertArabic(translateToolText("ar-EG", "视频压缩"));
    assertArabic(translateToolText("ar-EG", "压缩档位"));
    assertArabic(toolReasonText("需要接入具备「图像编辑、视频局部重绘」能力的模型。"));
    assertArabic(toolReasonText("接入图像分割模型后可自动识别选区；仍可手动画选区。"));
    assertArabic(toolReasonText("服务未开放图片编辑。", undefined, "operation_disabled"));
    assertArabic(assistantToolText("本轮工具入口已关闭。"));
    assertArabic(assistantToolText("新的中文错误"));
    assertArabic(
      assistantToolText(
        "工具调用标识被用于不同输入。",
        undefined,
        "command_conflict",
      ),
    );
    assertArabic(
      assistantToolText("Cannot parse this file.", undefined, "docx_invalid"),
    );
    assertArabic(
      assistantToolText(
        "The DOCX body text is too long.",
        undefined,
        "docx_text_limit",
      ),
    );
    assertArabic(
      assistantToolText("Cannot read this workbook.", undefined, "xlsx_invalid"),
    );
    assertArabic(
      assistantToolText("No readable cells.", undefined, "xlsx_empty"),
    );
    assertArabic(
      assistantToolText("Workbook exceeds the read limit.", undefined, "xlsx_limit"),
    );
    assertArabic(
      assistantToolText("Cannot decode this CSV.", undefined, "csv_encoding"),
    );
    assertArabic(
      assistantToolText("Invalid CSV.", undefined, "csv_invalid"),
    );
    assertArabic(
      assistantToolText("This CSV has no readable content.", undefined, "csv_empty"),
    );
    assertArabic(
      assistantToolText("The CSV exceeds 64 KiB.", undefined, "csv_limit"),
    );
    assertArabic(translate("ar-EG", "assistant.failure.budget"));
    assertArabic(translate("ar-EG", "generation.klingDraft.generate"));
    assertArabic(translate("ar-EG", "generation.klingDraft.confirm"));
    assertArabic(translate("ar-EG", "generation.klingPreview.frameRatio"));
    assertArabic(translate("ar-EG", "generation.optimize.doneVideoOmitted"));
    assert.equal(translate("ar-EG", "generation.picker.current"), "الحالي");
    assert.equal(
      translate("ar-EG", "generation.picker.currentAria", { id: "model-a" }),
      "استخدام \u2068model-a\u2069 كنموذج حالي",
    );
    assert.equal(
      translate("ar-EG", "trace.export.partialItem", {
        turn: 3,
        source: "model.jsonl",
        size: "≥ 12 MiB",
      }),
      "الدور \u20683\u2069 \u2068model.jsonl\u2069 (\u2068≥ 12 MiB\u2069)",
    );
    assert.equal(
      translate("ar-EG", "trace.export.partial", {
        count: 2,
        limit: 64,
        sources: "الدور \u20683\u2069 \u2068model.jsonl\u2069 (\u2068≥ 12 MiB\u2069)",
      }),
      "حُفظ الأرشيف دون \u20682\u2069 من المصادر التي لم تتسع لها ميزانية الأرشيف المتبقية (حد \u206864\u2069 MiB يشمل بيانات ZIP الإضافية): \u2068الدور \u20683\u2069 \u2068model.jsonl\u2069 (\u2068≥ 12 MiB\u2069)\u2069. يسجّل manifest.json كل مصدر مستبعَد؛ والحجم المعروض مع ≥ حد أدنى فقط.",
    );
    assert.equal(
      translate("ar-EG", "trace.export.partial", {
        count: 2,
        limit: 64,
        sources:
          "الدور \u20683\u2069 \u2068model.jsonl\u2069 (\u2068≥ 12 MiB\u2069); الدور \u20685\u2069 \u2068codex\u2069 (\u2068≥ 20 MiB\u2069)",
      }),
      "حُفظ الأرشيف دون \u20682\u2069 من المصادر التي لم تتسع لها ميزانية الأرشيف المتبقية (حد \u206864\u2069 MiB يشمل بيانات ZIP الإضافية): \u2068الدور \u20683\u2069 \u2068model.jsonl\u2069 (\u2068≥ 12 MiB\u2069); الدور \u20685\u2069 \u2068codex\u2069 (\u2068≥ 20 MiB\u2069)\u2069. يسجّل manifest.json كل مصدر مستبعَد؛ والحجم المعروض مع ≥ حد أدنى فقط.",
    );
    assertArabic(translate("ar-EG", "models.service.klingPreviewReferences"));
    assert.equal(
      translate("ar-EG", "models.connection.title"),
      "إضافة اتصال",
    );
    assert.equal(
      translate("ar-EG", "models.connection.savedKinds", { count: 0 }),
      "لم يُحفظ أي وسيط",
    );
    assert.equal(
      translate("ar-EG", "models.connection.savedKinds", { count: 1 }),
      "تم حفظ وسيط واحد",
    );
    assert.equal(
      translate("ar-EG", "models.connection.savedKinds", { count: 2 }),
      "تم حفظ وسيطين",
    );
    assertArabic(
      translate("ar-EG", "models.connection.savedKinds", { count: 3 }),
    );
    assertArabic(
      translate("ar-EG", "models.connection.savedKinds", { count: 11 }),
    );
    assertArabic(
      translate("ar-EG", "models.connection.savedKinds", { count: 100 }),
    );
    assertArabic(
      translate("ar-EG", "models.connection.rejected", {
        kind: "الفيديو",
        reason: translate(
          "ar-EG",
          "models.connection.rejectReason.requestFailed",
        ),
      }),
    );
    assertArabic(translate("ar-EG", "models.protocolOption.asr"));
    assertArabic(
      modelDescription({ protocol: "kling_video", modelId: "kling-4.5-preview" }),
    );
    assertArabic(
      modelDescription({
        protocol: "higgsfield_open",
        modelId: "kling-video/v4.5-preview",
      }),
    );
    assertArabic(capabilityErrorText("该模型不支持文字回复。"));
    assertArabic(capabilityErrorText("最多支持 4 张图片，当前为 5 张。"));
    assertArabic(capabilityErrorText("请添加图片。"));
    assertArabic(capabilityErrorText("图片尺寸不符合服务要求。"));
    assertArabic(generationFailureMessage(failure({})));
    assertArabic(
      generationFailureMessage(
        failure({ message: "供应商判定提示词或参考图片违反内容政策，已拒绝生成。" }),
      ),
    );
    assertArabic(
      generationFailureMessage(
        failure({
          category: "local",
          stage: "download",
          httpStatus: 413,
          message: "生成视频超限 / Generated video exceeds the limit (1 MiB; 2097152 bytes).",
          videoSaveLimit: { limitBytes: 1024 * 1024, bytes: 2 * 1024 * 1024, sizeKind: "total" },
        }),
      ),
    );
    assertArabic(
      generationFailureMessage(
        failure({
          category: "local",
          stage: "download",
          httpStatus: 413,
          message: "生成视频超限 / Generated video exceeds the limit (1 MiB; 2097152 bytes).",
          videoSaveLimit: { limitBytes: 1024 * 1024, bytes: 1024 * 1024 + 1, sizeKind: "received" },
        }),
      ),
    );
    assertArabic(
      generationFailureMessage(
        failure({
          category: "local",
          stage: "download",
          httpStatus: 413,
          message: "生成视频超限 / Generated video exceeds the limit (1 MiB; 2097152 bytes).",
        }),
      ),
    );
    assertArabic(toolTaskPhase("准备素材"));
    assertArabic(toolTaskPhase("正在增强细节（2/4）"));
    assertArabic(toolTaskPhase("正在渲染结构参考"));
    assertArabic(toolTaskError("服务重启，任务已中断，请重新提交。"));
    assertArabic(toolTaskError("新的中文错误"));
    assertArabic(
      toolTaskError("后端文案已更新", undefined, {
        code: "tool_structure_reference_duration",
      }),
    );
    assertArabic(modelDescription({ protocol: "minimax_video_v2", modelId: "MiniMax-H3" }));
    assertArabic(modelDescription({ protocol: "kling_video", modelId: "kling-4.0-flash" }));
    assertArabic(providerLabel({ protocol: "comfyui", kind: "video" } as ModelConfig));
    for (const kind of ["video", "image", "audio", "agent"] as const) {
      for (const option of providerOptions(kind)) {
        assertNoCjk(option.name);
        assertNoCjk(option.group);
        assertNoCjk(option.optionLabel);
      }
    }
    assert.match(
      providerOptions("video").find((option) => option.id === "bigmodel-video")?.name ?? "",
      ARABIC,
    );
    for (const key of Object.values(PREVIEW_LABEL_KEYS)) {
      assertArabic(translate("ar-EG", key));
    }
  } finally {
    setActiveLocale(previous);
  }
});

test("every canvas tool title and description is Arabic in ar-EG", async () => {
  const { CANVAS_TOOLS } = await import(
    "../../../apps/web/src/features/media-tools/toolCatalog.ts"
  );
  const { translateTool } = await import(
    "../../../apps/web/src/features/media-tools/toolText.ts"
  );
  for (const tool of CANVAS_TOOLS) {
    const arabic = translateTool("ar-EG", tool);
    const english = translateTool("en-US", tool);
    assertArabic(arabic.title);
    assertArabic(arabic.description);
    assert.notEqual(arabic.title, english.title, tool.id);
    assert.notEqual(arabic.description, english.description, tool.id);
  }
  const transcribe = CANVAS_TOOLS.find((tool) => tool.id === "audio-transcribe");
  assert.ok(transcribe);
  const arabicTranscribe = translateTool("ar-EG", transcribe);
  assert.equal(arabicTranscribe.title, "تفريغ الكلام");
  assert.equal(
    arabicTranscribe.description,
    "تفريغ الصوت أو الفيديو إلى نص. يحفظ MOSS-Transcribe-Diarize أيضًا الطوابع الزمنية وتسميات المتحدثين.",
  );
});

test("converged toolbar group labels resolve to Arabic values", () => {
  assert.equal(translate("ar-EG", "canvas.selection.edit.motion"), "تحرير الحركة");
  assert.equal(
    translate("ar-EG", "canvas.selection.section.imageAi"),
    "تحرير بالذكاء الاصطناعي",
  );
  assert.equal(
    translate("ar-EG", "canvas.selection.section.localTools"),
    "تحرير وتكوين",
  );
  assert.equal(
    translate("ar-EG", "canvas.selection.video.enhanceAndAudio"),
    "التحسين والصوت",
  );
  assert.equal(translate("ar-EG", "canvas.selection.audio.tools"), "أدوات الصوت");
  assert.equal(
    translate("ar-EG", "canvas.selection.group.pipelineActions"),
    "خط المعالجة",
  );
  assert.equal(
    translate("ar-EG", "canvas.selection.group.appearance"),
    "التخطيط والمظهر",
  );
});

test("Model Studio multi-modal labels resolve to Arabic values", () => {
  assert.equal(
    translate("ar-EG", "models.protocolOption.bailianImage"),
    "واجهة توليد صور Alibaba Cloud Model Studio",
  );
  assert.equal(
    translate("ar-EG", "models.protocolOption.bailianAudio"),
    "واجهة تركيب كلام Alibaba Cloud Model Studio",
  );
  assertArabic(
    translate("ar-EG", "models.connection.rejectReason.bailianConnection"),
  );
  assertArabic(
    translate("ar-EG", "models.service.bailianWorkspaceUrl", {
      region: "بكين",
      regionCode: "cn-beijing",
    }),
  );
  assertArabic(
    translate("ar-EG", "models.service.bailianCanonicalDetected", {
      region: "بكين",
    }),
  );
});


test("Model Studio provider display name carries no Chinese under Arabic", () => {
  const previous = getActiveLocale();
  setActiveLocale("ar-EG");
  try {
    for (const [url, expected] of [
      [
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "Alibaba Cloud Model Studio (بكين)",
      ],
      [
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        "Alibaba Cloud Model Studio (سنغافورة)",
      ],
      [
        "https://ws-example.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1",
        "Alibaba Cloud Model Studio (سنغافورة)",
      ],
    ] as const) {
      const name = providerNameForBailian(url);
      assert.equal(name, expected, url);
      assert.doesNotMatch(name, CJK, url);
    }
  } finally {
    setActiveLocale(previous);
  }
});

test("assistant question labels resolve to Arabic values", () => {
  assert.equal(translate("ar-EG", "assistant.question.submit"), "إرسال الإجابة");
  assert.equal(
    translate("ar-EG", "assistant.question.stepOf", { current: 2, total: 5 }),
    "\u20682\u2069 من \u20685\u2069",
  );
  assert.equal(
    translate("ar-EG", "assistant.question.conflictNotice"),
    "أُرسلت إجابة مختلفة في علامة تبويب أخرى. راجع الإجابة المحفوظة قبل المتابعة.",
  );
  assert.equal(
    translate("ar-EG", "assistant.question.invalidatedNotice"),
    "لم يعد هذا السؤال صالحًا. تحقق من حالة المهمة الحالية قبل المتابعة.",
  );
  assertArabic(translate("ar-EG", "assistant.question.continuationPlanMissing"));
});

test("Muse labels resolve to Arabic values", () => {
  assert.equal(translate("ar-EG", "generation.mode.museReference"), "نص / مراجع");
  assertArabic(translate("ar-EG", "errors.rules.museEditAudio"));
  assertArabic(translate("ar-EG", "models.service.museReferences"));
});

test("Home, handoff and terminal keys resolve in Arabic", () => {
  assert.equal(translate("ar-EG", "home.title"), "الرئيسية");
  assert.equal(translate("ar-EG", "home.heading"), "ماذا تريد أن تصوّر اليوم؟");
  assert.equal(translate("ar-EG", "home.create"), "إنشاء");
  assert.equal(translate("ar-EG", "home.continue"), "متابعة التحرير");
  assert.equal(translate("ar-EG", "canvas.workspace.handoff.promptNotSaved"), "لم يُحفظ الموجّه");
  assert.equal(translate("ar-EG", "assistant.reply.terminal"), "أمر الطرفية");
  assertArabic(translate("ar-EG", "assistant.draft.unapplied"));
  assertArabic(translate("ar-EG", "generation.reference.editBeforeUpload"));
});

test("Home interpolated keys and Arabic label resolve in Arabic", () => {
  assertArabic(translate("ar-EG", "common.arabic"));
  assertArabic(translate("ar-EG", "home.unreadable", { count: 3 }));
  assert.match(translate("ar-EG", "home.rename", { name: "مشروع" }), /مشروع/);
});
