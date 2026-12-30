import type { StageStillItem } from "../providers/model.ts";
import { parseLocalStageValue, sameLocalStage, type LocalStageDocument } from "./stageDocument.ts";
import { tNow } from "../../i18n/messages.ts";

export interface StageHistory {
  past: LocalStageDocument[];
  present: LocalStageDocument;
  future: LocalStageDocument[];
  limit: number;
}
export const createStageHistory = (
  present: LocalStageDocument,
  limit = 80,
): StageHistory => {
  if (!Number.isSafeInteger(limit) || limit < 1)
    throw new Error(tNow("errors.history.limit"));
  return { past: [], present: parseLocalStageValue(present), future: [], limit };
};
export function commitStageHistory(
  history: StageHistory,
  value: LocalStageDocument,
): StageHistory {
  const present = parseLocalStageValue(value);
  if (sameLocalStage(history.present, present)) {
    const enriched = present.objects.some((object, index) =>
      object.thumbnailCapture && !history.present.objects[index]?.thumbnailCapture);
    return enriched ? { ...history, present } : history;
  }
  return {
    ...history,
    past: [...history.past, history.present].slice(-history.limit),
    present,
    future: [],
  };
}
export function navigateStageHistory(
  history: StageHistory,
  direction: "undo" | "redo",
): StageHistory {
  if (direction === "undo") {
    const present = history.past.at(-1);
    return present
      ? { ...history, past: history.past.slice(0, -1), present, future: [history.present, ...history.future] }
      : history;
  }
  const present = history.future[0];
  return present
    ? {
        ...history,
        past: [...history.past, history.present].slice(-history.limit),
        present,
        future: history.future.slice(1),
      }
    : history;
}

export function createStageCommittedBaseline(stage: LocalStageDocument, stills: StageStillItem[]) {
  return {
    get stage() { return stage; },
    get stills() { return stills; },
    acknowledge(saved: LocalStageDocument, savedStills = stills) {
      stage = saved;
      stills = savedStills;
    },
    isDirty(draft: LocalStageDocument, items: StageStillItem[]) {
      return items.length !== stills.length || items.some((item, index) =>
        item.capture !== stills[index]?.capture || item.asset?.assetId !== stills[index]?.asset?.assetId
      ) || !sameLocalStage(stage, draft);
    },
  };
}
