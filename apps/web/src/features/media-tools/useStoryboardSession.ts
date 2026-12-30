import type { StageDraftController, StageDraftEffects } from "./stageDraftController.ts";
import { useRef, useState } from "react";
import type { StageStillItem } from "../providers/model";
import { parseLocalStageValue, type LocalStageDocument } from "./stageDocument";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import {
  prepareStoryboardEdit, type StageCutEdit,
} from "./stageStoryboard.ts";
import type { DirectorStageProps } from "./useStageHost";

type Commands = Pick<DirectorStageProps, "onEditStoryboard"> & {
  draft: Pick<StageDraftController, "stage" | "committed" | "commit">;
  draftEffects: StageDraftEffects;
  isActive: () => boolean;
  stills: StageStillItem[];
  setDurationNotice: (message: string) => void;
  setError: (message: string) => void;
};
export function useStoryboardSession(stage: LocalStageDocument, saving: boolean, rendering: boolean) {
  const { t } = useI18n();
  const [pending, setPending] = useState(false);
  const live = useRef(false);
  const writing = () => live.current;
  const canChangeShots = !rendering && !saving && !pending;
  function commands({
    draft, draftEffects, isActive, stills, onEditStoryboard, setDurationNotice, setError,
  }: Commands) {
    const commitStoryboardEdit = async (operation: StageCutEdit) => {
      if (writing() || !canChangeShots) return;
      const before = draft.stage.shots;
      live.current = true;
      setPending(true);
      setError("");
      try {
        const { submitted, accept } = prepareStoryboardEdit(draft, operation, draft.committed.isDirty(draft.stage, stills));
        const draftData = submitted ? { localStage: parseLocalStageValue(submitted, t), stills } : undefined;
        const receipt = await onEditStoryboard({ ...operation, before, draft: draftData });
        if (!isActive()) return;
        if (accept(receipt, stills, draftEffects) && receipt.durationChange) {
          const { requestedDuration, appliedDuration, clampReason } = receipt.durationChange;
          setDurationNotice(
            clampReason === "storyboard_end"
              ? t("editors.stage.ui.stageDurationClamped", {
                  requested: requestedDuration,
                  applied: appliedDuration,
                })
              : "",
          );
        }
      } catch (reason) {
        if (isActive()) setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
      } finally {
        live.current = false;
        if (isActive()) setPending(false);
      }
    };

    const setDuration = (duration: number) => {
      if (Number.isFinite(duration) && duration > 0 && duration !== draft.stage.duration)
        void commitStoryboardEdit({ type: "setDuration", duration });
    };
    const canDeleteCamera = () => canChangeShots && draft.stage.cameras.length > 1;
    return {
      canDeleteCamera: canDeleteCamera(),
      deleteCamera: (cameraId: string) => {
        if (!canDeleteCamera()) return;
        void commitStoryboardEdit({ type: "deleteCamera", cameraId });
      },
      timeline: {
        canChangeShots,
        setDuration,
      },
    };
  }
  return {
    commands,
    emptyReason: stage.shots.length ? null : t("editors.stage.ui.storyboardEmpty"),
    writing,
  };
}

export type StoryboardTimeline = ReturnType<ReturnType<typeof useStoryboardSession>["commands"]>["timeline"];
