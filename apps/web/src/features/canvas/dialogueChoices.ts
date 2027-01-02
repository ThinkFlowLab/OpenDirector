import type { SpeechDelivery } from "../../contracts/generated.ts";

import { chineseChoices } from "../../i18n/messages/zh-CN/dialogueChoices.ts";
import { englishChoices } from "../../i18n/messages/en-US/dialogueChoices.ts";

type Emotion = NonNullable<SpeechDelivery["emotion"]>;

export function dialogueChoices(line: string, emotion: Emotion) {
  const text = line.trim();
  if (!text || /[*_`~＊＿]/u.test(line) || /[\r\n<>\[\]【】“”「」『』()（）{}"]/u.test(line)) return [];
  if (/^[^:：]{1,64}[:：](?![0-9])/u.test(text)) return [];
  const stem = text.replace(/[。.!！…?？]+$/u, "");
  if (!stem || /[。！？!?]|\.\s/u.test(stem)) return [];
  if (/\p{Script=Han}/u.test(text) && !/[\p{Script=Hiragana}\p{Script=Katakana}]/u.test(text))
    return chineseChoices(text, emotion);
  if (/^[A-Za-z]/.test(text) && !/[^\p{Script=Latin}\p{Script=Common}]/u.test(text))
    return englishChoices(text, emotion);
  return [];
}
