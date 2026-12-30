import type { StageStoryboardThumbnailShot } from "./stageStoryboardThumbnail";
import type { StageDraftController, StageDraftEffects } from "./stageDraftController.ts";
import { useMemo, useRef, useState } from "react";
import type { StageStillItem } from "../providers/model";
import { parseLocalStageValue, stageStoryboardBlockAt, type LocalStageDocument, type StageShot } from "./stageDocument";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import {
  readStageStoryboard, stageStoryboardIssueMessageKey, packStageStoryboard, sameStageStoryboard,
  appendStoryboardBlock, prepareStoryboardEdit, type StageCutEdit,
} from "./stageStoryboard.ts";
import type { DirectorStageProps } from "./useStageHost";

type Commands = Pick<DirectorStageProps, "onApply" | "onAppendStoryboard" | "onEditStoryboard"> & {
  draft: Pick<StageDraftController, "stage" | "gestureActive" | "committed" | "commit">;
  draftEffects: StageDraftEffects;
  getTime: () => number;
  isActive: () => boolean;
  stills: StageStillItem[];
  selectStoryboardBlock: (id: string, cameraId: string) => void;
  setPlayhead: (time: number) => void;
  setTime: (time: number) => void;
  pauseAt: (time: number) => void;
  sceneRevision: number;
  selectedBlockId: string | null;
  photograph: (cameraId: string, start: number) => StageStoryboardThumbnailShot;
  setDurationNotice: (message: string) => void;
  setError: (message: string) => void;
};
type StoryboardInteraction = {
  writing: "append" | "edit" | null;
  preview: StageShot[] | null;
  dragging: boolean;
};

export function useStoryboardSession(stage: LocalStageDocument, saving: boolean, rendering: boolean) {
  const { t } = useI18n();
  const [storyboardChooserOpen, setStoryboardChooserOpen] = useState(false);
  const [interaction, setInteraction] = useState<StoryboardInteraction>({
    writing: null, preview: null, dragging: false,
  });
  const live = useRef(interaction);
  const update = (patch: Partial<StoryboardInteraction>) => {
    live.current = { ...live.current, ...patch };
    setInteraction(live.current);
  };
  const writing = () => live.current.writing !== null;
  const busy = ({ writing, preview, dragging }: StoryboardInteraction) =>
    writing === "edit" || preview !== null || dragging;
  const storyboardBusy = busy(interaction);
  const storyboardAppending = interaction.writing === "append";
  const isIdle = (state: StoryboardInteraction) => !rendering && !state.writing && !busy(state);

  const previewStage = useMemo(
    () => interaction.preview ? { ...stage, shots: interaction.preview } : stage,
    [stage, interaction.preview],
  );
  const storyboard = useMemo(() => readStageStoryboard(stage), [stage]);
  const storyboardAddReason = storyboard.cannotAppendReason
    ? t(stageStoryboardIssueMessageKey(storyboard.cannotAppendReason))
    : storyboardBusy
      ? t("editors.stage.ui.storyboardEditing")
      : storyboardAppending
        ? t("editors.stage.ui.storyboardAdding")
        : saving
          ? t("canvas.workspace.error.editorSaving")
          : undefined;
  const closeChooser = () => setStoryboardChooserOpen(false);
  const canEditDraft = !rendering && !interaction.writing;
  const canChangeShots = isIdle(interaction) && !saving;
  const canEditCuts =
    canEditDraft &&
    !saving &&
    (!storyboard.cannotAppendReason || storyboard.cannotAppendReason === "storyboard_exhausted");

  function commands({
    draft, draftEffects, getTime, isActive, stills,
    onApply, onAppendStoryboard, onEditStoryboard, selectStoryboardBlock, setPlayhead,
    setTime, pauseAt, setDurationNotice, setError, photograph, sceneRevision, selectedBlockId,
  }: Commands) {
    const appendStoryboardCamera = async (cameraId: string) => {
      setStoryboardChooserOpen(false);
      if (!isIdle(live.current) || draft.gestureActive || saving) return;
      update({ writing: "append" });
      setError("");
      try {
        const draftDirty = draft.committed.isDirty(draft.stage, stills);
        if (draftDirty) {
          const saved = draft.stage;
          await onApply(parseLocalStageValue(saved, t), stills);
          draft.committed.acknowledge(saved, stills);
        }
        const block = await onAppendStoryboard({
          cameraId,
          blockId: crypto.randomUUID(),
          savedDraft: draftDirty,
        });
        if (!isActive()) return;
        appendStoryboardBlock(draft, block, t, draftEffects);
        selectStoryboardBlock(block.id, block.cameraId);
        setPlayhead(block.start);
      } catch (reason) {
        if (isActive()) setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
      } finally {
        if (isActive()) update({ writing: null });
      }
    };
    const commitStoryboardEdit = async (
      operation: StageCutEdit,
      block: StageShot | undefined,
      before: readonly StageShot[],
    ) => {
      if (writing() || !sameStageStoryboard(draft.stage.shots, before)) {
        update({ preview: null });
        return;
      }
      update({ writing: "edit" });
      setError("");
      const landing =
        operation.type === "reorder" && block
          ? packStageStoryboard(before, operation.blockIds).find((shot) => shot.id === block.id)?.start
          : undefined;
      const playheadBefore = landing === undefined ? undefined : getTime();
      if (landing !== undefined) {
        pauseAt(landing);
      }
      try {
        const { submitted, accept } = prepareStoryboardEdit(draft, operation, draft.committed.isDirty(draft.stage, stills));
        const draftData = submitted ? { localStage: parseLocalStageValue(submitted, t), stills } : undefined;
        const receipt = await onEditStoryboard({ ...operation, before, draft: draftData });
        if (!isActive()) return;
        const matched = accept(receipt, stills, draftEffects);
        if (matched) {
          if (operation.type === "reorder" && block) {
            selectStoryboardBlock(block.id, block.cameraId);
            const stored = receipt.shots.find((shot) => shot.id === block.id);
            if (stored && landing !== undefined && stored.start !== landing && getTime() === landing)
              setTime(stored.start);
          }
          if (receipt.durationChange) {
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
        } else if (playheadBefore !== undefined) {
          setTime(playheadBefore);
        }
      } catch (reason) {
        if (isActive()) {
          setError(stageErrorMessage(reason, () => t("editors.stage.ui.editFailed")));
          if (playheadBefore !== undefined) setTime(playheadBefore);
        }
      } finally {
        if (isActive()) update({ writing: null, preview: null });
      }
    };

    const setDuration = (duration: number) => {
      if (Number.isFinite(duration) && duration > 0 && duration !== draft.stage.duration)
        void commitStoryboardEdit({ type: "setDuration", duration }, undefined, draft.stage.shots);
    };
    const canDeleteCamera = () => canChangeShots && isIdle(live.current) && draft.stage.cameras.length > 1;
    return {
      canDeleteCamera: canDeleteCamera(),
      deleteCamera: (cameraId: string) => {
        if (!canDeleteCamera()) return;
        void commitStoryboardEdit({ type: "deleteCamera", cameraId }, undefined, draft.stage.shots);
      },
      timeline: {
        canChangeShots,
        canAppend: canChangeShots && storyboard.canAppend,
        addReason: storyboardAddReason,
        chooserOpen: storyboardChooserOpen,
        closeChooser,
        toggleChooser: () => setStoryboardChooserOpen((open) => !open),
        activeBlockAt: (time: number) => stageStoryboardBlockAt(previewStage, time)?.id ?? null,
        track: {
          sceneRevision, selectedBlockId,
          thumbnail: (cameraId: string, start: number): StageStoryboardThumbnailShot =>
            live.current.preview ? { kind: "wait" } : photograph(cameraId, start),
          displayedShots: interaction.preview,
          editable: canEditCuts,
          onSelect: selectStoryboardBlock,
          onDraggingChange: (dragging: boolean) => update({ dragging }),
          onPreview: (preview: StageShot[] | null) => update({ preview }),
          onCommit: commitStoryboardEdit,
        },
        appendCamera: appendStoryboardCamera,
        setDuration,
      },
    };
  }
  return {
    commands,
    end: stage.shots.length ? storyboard.end : null,
    emptyReason: stage.shots.length ? null : t("editors.stage.ui.storyboardEmpty"),
    dismissChooser: storyboardChooserOpen ? closeChooser : undefined,
    previewStage,
    writing,
    blocked: {
      replace: writing,
      history: () => busy(live.current),
      gesture: () => live.current.writing === "append",
    },
  };
}

export type StoryboardTimeline = ReturnType<ReturnType<typeof useStoryboardSession>["commands"]>["timeline"];
