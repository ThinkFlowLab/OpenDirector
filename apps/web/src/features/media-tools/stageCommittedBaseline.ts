import type { StageStillItem } from "../providers/model.ts";
import { sameLocalStage, type LocalStageDocument } from "./stageDocument.ts";

export interface StageCommittedBaseline {
  readonly stage: LocalStageDocument;
  readonly stills: StageStillItem[];
  recordStage: (stage: LocalStageDocument) => void;
  recordStills: (stills: StageStillItem[]) => void;
  isDirty: (stage: LocalStageDocument, stills: StageStillItem[]) => boolean;
}

/** Retains the exact acknowledged values; callers choose their commit boundary.
 * Before the first stage acknowledgment, comparisons use the mount-time stage. */
export function createStageCommittedBaseline(
  loadedStage: LocalStageDocument,
  initialStills: StageStillItem[],
): StageCommittedBaseline {
  let committedStage: LocalStageDocument | null = null;
  let committedStills = initialStills;
  return {
    get stage() {
      return committedStage ?? loadedStage;
    },
    get stills() {
      return committedStills;
    },
    recordStage(stage) {
      committedStage = stage;
    },
    recordStills(stills) {
      committedStills = stills;
    },
    isDirty(stage, stills) {
      const stillsDirty =
        stills.length !== committedStills.length ||
        stills.some(
          (item, index) =>
            item.capture !== committedStills[index]?.capture ||
            item.asset?.assetId !== committedStills[index]?.asset?.assetId,
        );
      const stageBaseline = committedStage ?? loadedStage;
      return stillsDirty || !sameLocalStage(stageBaseline, stage);
    },
  };
}
