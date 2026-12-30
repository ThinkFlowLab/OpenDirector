import type { StageDraftEffects, StageDraftController, StageMutation, StageReplay } from "./stageDraftController.ts";
import { useState } from "react";
import { storedStagePreviewSource, type StagePreviewSource, type LocalStageDocument } from "./stageDocument";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { StageValueEdits } from "./stageEditorTypes";

type Props = {
  effects: StageDraftEffects;
  pauseAndClamp: (duration?: number) => void;
  pauseAt: (time: number) => void;
  setSelected: (id: string | null) => void;
  invalidateRender: () => void;
  setError: React.Dispatch<React.SetStateAction<string>>;
  replay: StageReplay;
  draft: Pick<StageDraftController,
    "edit" | "beginValueDrag" | "previewValueEdit" | "commitValueEdit" | "cancelValueDrag" | "history" | "navigate" | "choosePreviewSource">;
  rendering: boolean;
  blocked: {
    replace: () => boolean;
    history: () => boolean;
    gesture: () => boolean;
  };
  conflict: boolean;
  saving: boolean;
  locked: boolean;
  isTransforming: () => boolean;
};
export function useStageEdits({
  effects, pauseAndClamp, pauseAt, setSelected, invalidateRender, setError, replay, draft,
  rendering, blocked, conflict, saving, locked, isTransforming,
}: Props) {
  const { t } = useI18n();
  const draftEffects: StageDraftEffects = {
    ...effects,
    present: (change) => {
      effects.present(change);
      pauseAndClamp(change.kind === "preview" ? undefined : change.present.duration);
      invalidateRender();
    },
  };
  const [historyBusy, setHistoryBusy] = useState(false);
  const guardEdit =
    <T>(apply: (operation: StageMutation) => T) =>
    (operation: StageMutation) => {
      try {
        return apply(operation);
      } catch (reason) {
        setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
        return false;
      }
    };
  const edit = guardEdit((operation) => draft.edit(operation, historyBusy, draftEffects));
  const beginValueDrag = () => draft.beginValueDrag(blocked.gesture());
  const previewValueEdit = guardEdit((operation) =>
    draft.previewValueEdit(operation, blocked.gesture(), historyBusy, draftEffects),
  );
  const commitValueEdit = guardEdit((operation) =>
    draft.commitValueEdit(operation, historyBusy, draftEffects),
  );
  const cancelValueDrag = () => draft.cancelValueDrag(draftEffects);
  const bindValue: StageValueEdits["bindValue"] = (change) => ({
    onDragStart: beginValueDrag,
    onDragCancel: cancelValueDrag,
    onPreview: (value) => previewValueEdit((current) => change(current, value)),
    onCommit: (value) => commitValueEdit((current) => change(current, value)),
  });
  const canReplace = () => !rendering && !historyBusy && !blocked.replace();
  const canReplaceDraft = canReplace();
  const replaceDraft = (next: LocalStageDocument) => {
    if (!canReplace() || !edit(() => next)) return;
    pauseAt(0);
    setSelected(next.objects[0]?.id ?? null);
    draft.choosePreviewSource(storedStagePreviewSource(next), draftEffects);
  };
  const canApply = canReplaceDraft && !saving && !locked && !conflict;
  const canNavigate = (direction: "undo" | "redo") =>
    canReplace() && !conflict && !blocked.history() &&
    (direction === "undo" ? draft.history.past : draft.history.future).length > 0;
  const navigate = (direction: "undo" | "redo") => {
    if (!canNavigate(direction) || isTransforming()) return;
    const pending = draft.navigate(direction, draftEffects, replay);
    if (!pending) return;
    setHistoryBusy(true);
    void pending
      .catch(error => setError(stageErrorMessage(error, () => String(error))))
      .finally(() => setHistoryBusy(false));
  };
  return {
    draftEffects, edit, bindValue, navigate, replaceDraft,
    choosePreviewSource: (source: StagePreviewSource) => draft.choosePreviewSource(source, draftEffects),
    canApply, canReplaceDraft, canNavigate,
  };
}
