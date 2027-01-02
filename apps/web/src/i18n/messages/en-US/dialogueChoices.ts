import type { SpeechDelivery } from "../../../contracts/generated.ts";

type Emotion = NonNullable<SpeechDelivery["emotion"]>;

const openings: Record<Emotion, string[]> = {
    surprised: ["Wait, what?", "Oh wow!", "I can't believe it."],
    happy: ["Great news!", "I'm so glad!", "Guess what!"],
    sad: ["Oh…", "It hurts to say this.", "I wish it were different."],
    angry: ["Enough!", "Let me repeat that.", "Listen to me!"],
    fearful: ["W-wait…", "I'm scared.", "Oh no…"],
    disgusted: ["Ugh.", "That's disgusting.", "I can't stand it."],
    calm: ["Well…", "Here's the thing.", "Let me explain."],
    fluent: ["You know what?", "By the way,", "Here's the thing."],
    whisper: ["Shh…", "Between us…", "Keep your voice down."],
};

export function englishChoices(line: string, emotion: Emotion) {
  return openings[emotion].map(opening => `${opening} ${line}`);
}
