import { createStageDeliveryGuard } from "./stageErrorMessage.ts";
import { useEditorCommit } from "./useEditorCommit";
import { useState } from "react";

import { useI18n } from "../../i18n/I18nProvider.tsx";
import { tNow } from "../../i18n/messages.ts";
import type { StageDraftController } from "./stageDraftController";
import type { CameraMoveRequest, CameraMovePreflight } from "./stageCameraMoves.ts";
import type { CanvasNode, CanvasNodeData, StageStillItem } from "../providers/model";
import type { Asset, AssetRef, DirectorOutputPlanInput } from "../../contracts/generated.ts";
import { parseLocalStageValue, type LocalStageDocument, type StageShot } from "./stageDocument";

import type { LinkedMediaResult } from "../canvas/linkedResults";
import type { StageCutEdit, StageCutReceipt } from "./stageStoryboard.ts";

export type PublishStageOutput = (result: LinkedMediaResult) => Promise<boolean>;

export interface DirectorStageProps {
  projectId: string;
  onPreviewCameraMove: (input: CameraMoveRequest) => Promise<CameraMovePreflight>;
  onApplyCameraMove: (
    input: CameraMoveRequest,
  ) => Promise<{ stage: LocalStageDocument; before: LocalStageDocument; commandId?: string }>;
  node: CanvasNode;
  onApply: (stage: LocalStageDocument, stills?: StageStillItem[]) => Promise<true>;
  onClose: () => void;
  onPrepareRender: (
    stage: LocalStageDocument,
    stills?: StageStillItem[],
    directorPlan?: DirectorOutputPlanInput,
  ) => Promise<PublishStageOutput>;
  onAppendStoryboard: (input: {
    cameraId: string;
    blockId: string;
    savedDraft?: boolean;
  }) => Promise<StageShot>;
  onEditStoryboard: (
    input: StageCutEdit & {
      before: readonly StageShot[];
      draft?: Pick<CanvasNodeData, "localStage" | "stills">;
    },
  ) => Promise<StageCutReceipt>;
  isRegisteredAsset: (asset: AssetRef) => boolean;
  backgroundAssets: readonly Asset[];
  resolveAssetUrl: (asset: AssetRef) => Promise<string>;
  onImportBackground: (file: File) => Promise<AssetRef>;
}

export function useStageHost(
  host: Pick<DirectorStageProps,
    "onApply" | "onClose" | "onPrepareRender" | "onAppendStoryboard" | "onEditStoryboard" | "onApplyCameraMove">,
  draft: Pick<StageDraftController, "stage" | "committed">,
) {
  const { t } = useI18n();
  const commit = useEditorCommit(host.onClose);
  const [confirming, setConfirming] = useState(false);
  const [movementConflict, setMovementConflict] = useState(false);
  const [{ deliver, retainDraft }] = useState(() => createStageDeliveryGuard(
    () => setMovementConflict(true),
    () => new Error(tNow("cameraMove.appliedDraftRetained")),
  ));
  const guarded = <A extends unknown[], R>(perform: (...args: A) => Promise<R>) =>
    (...args: A) => deliver(() => perform(...args));
  const prepare = guarded(host.onPrepareRender);
  const onPrepareRender: DirectorStageProps["onPrepareRender"] = async (stage, stills, plan) => {
    const publish = await prepare(stage, stills, plan);
    draft.committed.acknowledge(stage, stills);
    return publish;
  };
  const onApply = guarded(host.onApply);
  const closeActions = (stills: StageStillItem[], saveStills: () => StageStillItem[], writing: () => boolean) => {
    const dirty = draft.committed.isDirty(draft.stage, stills);
    const applyEdits = () => commit.apply(() => onApply(parseLocalStageValue(draft.stage, t), saveStills()));
    const keepEditing = () => setConfirming(false);
    return {
      dirty, applyEdits,
      applyUnlock: (unlocked: LocalStageDocument) => commit.apply(() => onApply(unlocked, stills)),
      requestClose: () => {
        if (writing()) return;
        if (dirty && !commit.saving) setConfirming(true);
        else commit.close();
      },
      confirmation: confirming && {
        keepEditing, discard: commit.close, canSave: !movementConflict && !commit.saving,
        save: () => {
          keepEditing();
          return applyEdits();
        },
      },
    };
  };
  return {
    closeActions, saving: commit.saving, saveError: commit.error,
    movementConflict,
    retainDraft,
    onApply,
    onPrepareRender,
    onAppendStoryboard: guarded(host.onAppendStoryboard),
    onEditStoryboard: guarded(host.onEditStoryboard),
    onApplyCameraMove: guarded(host.onApplyCameraMove),
  };
}
