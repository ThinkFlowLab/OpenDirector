import type { ResultFeedbackReason } from "../../contracts/generated.ts";
import type { AssistantResult } from "./assistantResults.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";

export const RESULT_FEEDBACK_CODES = [
  "ignored_instruction",
  "poor_quality",
  "duplicate_content",
  "text_error",
  "blurry",
  "unable_to_generate",
  "too_slow",
  "ignored_reference",
  "other",
] as const satisfies readonly ResultFeedbackReason["code"][];

export const RESULT_FEEDBACK_KEYS: Record<ResultFeedbackReason["code"], MessageKey> = {
  ignored_instruction: "assistant.result.reason.ignored_instruction",
  poor_quality: "assistant.result.reason.poor_quality",
  duplicate_content: "assistant.result.reason.duplicate_content",
  text_error: "assistant.result.reason.text_error",
  blurry: "assistant.result.reason.blurry",
  unable_to_generate: "assistant.result.reason.unable_to_generate",
  too_slow: "assistant.result.reason.too_slow",
  ignored_reference: "assistant.result.reason.ignored_reference",
  other: "assistant.result.reason.other",
};

export function resultFeedbackReasonLabel(reason: ResultFeedbackReason | null | undefined, t: Translate) {
  if (!reason) return null;
  const label = t(RESULT_FEEDBACK_KEYS[reason.code]);
  return reason.detail ? `${label} · ${reason.detail}` : label;
}

export function resultFeedbackAvailable(
  result: Pick<AssistantResult, "role" | "resultId" | "specId">,
) {
  return result.role === "primary" && result.resultId !== null && result.specId !== null;
}
