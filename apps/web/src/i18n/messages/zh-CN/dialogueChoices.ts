import type { SpeechDelivery } from "../../../contracts/generated.ts";

// The language follows the spoken text, independently of the editor locale.
export function chineseChoices(text: string, emotion: NonNullable<SpeechDelivery["emotion"]>) {
  const stem = text.replace(/[。.!！…]+$/u, "");
  const question = /[?？]$/.test(text);
  const stop = question ? "" : "。";
  const emphasis = question ? "" : "！";
  const pause = stem.replace(/[，,]/u, "……");
  const parts = /^([^，,]+)[，,]\s*(.+)$/u.exec(stem);
  if (emotion === "surprised" && parts && !question) {
    const [, setup, news] = parts;
    const reveal = /^(?:是|有|就|都|要|能|会|由|在|还)/u.test(news)
      ? `${setup}，竟然${news}！` : `没想到，${stem}！`;
    return [`等等，${pause}？！`, reveal, `${setup}？天哪，${news}！`];
  }
  switch (emotion) {
    case "surprised": return [`等等，${stem}${question ? "" : "？！"}`, `没想到，${stem}${emphasis}`, `天哪！${stem}${stop}`];
    case "happy": return [`太好了！${stem}${stop}`, `真开心，${stem}${emphasis}`, `跟你说个好消息，${stem}${stop}`];
    case "sad": return [`唉……${pause}${stop}`, `说起来有点难过，${stem}${stop}`, `我都不知道该怎么说了……${stem}${stop}`];
    case "angry": return [`够了！${stem}${emphasis}`, `我再说一遍，${stem}${emphasis}`, `你听好了，${stem}${stop}`];
    case "fearful": return [`等、等一下……${pause}${stop}`, `我有点害怕……${stem}${stop}`, `怎么办……${stem}${stop}`];
    case "disgusted": return [`啧，${stem}${stop}`, `真让人反胃……${stem}${stop}`, `一想到就难受，${stem}${stop}`];
    case "calm": return [`是这样的，${stem}${stop}`, `简单来说，${stem}${stop}`, `我想说的是，${stem}${stop}`];
    case "fluent": return [`说起来，${stem}${stop}`, `对了，${stem}${stop}`, `你知道吗？${stem}${stop}`];
    case "whisper": return [`嘘……${pause}${stop}`, `悄悄告诉你，${stem}${stop}`, `小声点……${stem}${stop}`];
  }
}
