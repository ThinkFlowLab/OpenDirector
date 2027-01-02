import type { SpeechDelivery } from "../../contracts/generated.ts";

import { chineseChoices } from "../../i18n/messages/zh-CN/dialogueChoices.ts";
import { englishChoices } from "../../i18n/messages/en-US/dialogueChoices.ts";

type Emotion = NonNullable<SpeechDelivery["emotion"]>;

// Keep multi-line dialogue, quoted speech, cues and markup intact.
export function dialogueChoices(line: string, emotion: Emotion) {
  const text = line.trim();
  if (!text || /[\r\n<>\[\]【】“”「」『』()（）{}"]/u.test(line)) return [];
  const stem = text.replace(/[。.!！…?？]+$/u, "");
  if (!stem || /[。！？!?]|\.\s/u.test(stem)) return [];
  if (/\p{Script=Han}/u.test(text) && !/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(text))
    return chineseChoices(text, emotion);
  if (/^[A-Za-z]/.test(text) && !/[^\p{Script=Latin}\p{Script=Common}]/u.test(text))
    return englishChoices(text, emotion);
  return [];
}
