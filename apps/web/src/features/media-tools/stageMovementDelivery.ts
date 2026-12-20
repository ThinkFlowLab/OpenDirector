import type { LocalStageDocument } from "./stageDocument.ts";
import type { StageHistory } from "./stageHistory.ts";
import type { StageStillItem } from "../providers/model.ts";

type MovementCompletion =
  | { kind: "history"; direction: "undo" | "redo" }
  | { kind: "saved" | "converted"; afterClose?: () => void };

export interface StageMovementDelivery {
  stage: LocalStageDocument;
  stills: StageStillItem[];
  checkDraft?: () => void;
  history: () => StageHistory;
  completion: MovementCompletion;
}

interface StageMovementDeliveryEffects {
  recordCommitted: (stage: LocalStageDocument, stills: StageStillItem[]) => void;
  installHistory: (history: StageHistory, direction?: "undo" | "redo") => void;
  closeDraft: () => void;
  notify: (notice: "saved" | "converted") => void;
}

export function completeStageMovementDelivery(
  delivery: StageMovementDelivery,
  effects: StageMovementDeliveryEffects,
): void {
  effects.recordCommitted(delivery.stage, delivery.stills);
  delivery.checkDraft?.();
  const next = delivery.history();
  const completion = delivery.completion;
  effects.installHistory(next, completion.kind === "history" ? completion.direction : undefined);
  if (completion.kind === "history") return;
  effects.closeDraft();
  completion.afterClose?.();
  effects.notify(completion.kind);
}
