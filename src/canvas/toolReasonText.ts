/** Translate backend tool availability reasons without touching capability ids. */
import type { Translate } from "../../i18n/I18nProvider.tsx";
import { getActiveLocale } from "../../i18n/messages.ts";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";
import { capabilityErrorText } from "../providers/capabilityErrorText.ts";
import { availabilityReason } from "../../backend/availability.ts";

const CAPABILITY: Record<string, string> = {
  对话: "chat",
  文生图: "text-to-image",
  "图生图/图片编辑": "image editing",
  图像编辑: "image editing",
  主体抠图: "subject cutout",
  文生视频: "text-to-video",
  首帧生视频: "first-frame to video",
  语音合成: "speech synthesis",
  音乐生成: "music generation",
  音乐扒谱: "music transcription",
  图像分割: "image segmentation",
  视频局部重绘: "video inpainting",
  视频抠像: "video matting",
  音轨分离: "audio separation",
  深度动作捕捉: "depth motion capture",
  相机与场景估计: "camera and scene estimation",
  三维人体重建: "3D body reconstruction",
};

const CAPABILITY_AR: Record<string, string> = {
  对话: "محادثة",
  文生图: "نص إلى صورة",
  "图生图/图片编辑": "تحرير الصور",
  图像编辑: "تحرير الصور",
  主体抠图: "قصّ العنصر",
  文生视频: "نص إلى فيديو",
  首帧生视频: "إطار أول إلى فيديو",
  语音合成: "تركيب الكلام",
  音乐生成: "توليد الموسيقى",
  音乐扒谱: "نسخ الموسيقى",
  图像分割: "تقسيم الصور",
  视频局部重绘: "إعادة رسم الفيديو",
  视频抠像: "مفاتيح الفيديو",
  音轨分离: "فصل الصوت",
  深度动作捕捉: "التقاط حركة العمق",
  相机与场景估计: "تقدير الكاميرا والمشهد",
  三维人体重建: "إعادة بناء الجسم ثلاثي الأبعاد",
};

const NEED = /^需要接入具备「(.+)」能力的模型。$/;

export function toolReasonText(
  text: string | undefined,
  t: Translate = defaultTranslate,
  reasonCode?: string,
): string | undefined {
  const locale = getActiveLocale();
  if (!text || locale === "zh-CN" || !/[\u3400-\u9fff]/.test(text))
    return text;
  const capability = capabilityErrorText(text, t);
  if (capability) return capability;
  if (reasonCode) return availabilityReason(reasonCode);
  if (text.startsWith("接入图像分割模型")) {
    return t("errors.tools.needSelectionModel");
  }
  const match = NEED.exec(text);
  if (!match) return t("errors.tools.needCapabilities", { capabilities: "—" });
  const arabic = locale === "ar-EG";
  const capabilities = match[1]!
    .split("、")
    .map((label) =>
      arabic
        ? (CAPABILITY_AR[label] ?? "قدرة نموذج مطلوبة")
        : (CAPABILITY[label] ?? "required model capability"),
    )
    .join(arabic ? "، " : ", ");
  return t("errors.tools.needCapabilities", { capabilities });
}
