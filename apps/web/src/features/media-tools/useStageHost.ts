import { useEditorCommit } from "./useEditorCommit";
import { useState } from "react";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { CanvasNode } from "../providers/model";
import type { Asset, AssetRef } from "../../contracts/generated.ts";
import { parseLocalStageValue as projectStage, type LocalStageDocument as ProjectStage } from "./stageDocument";
import { sameLocalStage, type LocalStageDocument } from "./stageConsoleDocument";
import type { StageDraftController } from "./stageDraftController";
import type { LinkedMediaResult } from "../canvas/linkedResults";

export type PublishStageOutput = (result: LinkedMediaResult) => Promise<boolean>;

export interface DirectorStageProps {
  projectId: string;
  node: CanvasNode;
  onApply: (stage: ProjectStage, screenshot?: string) => Promise<true>;
  onClose: () => void;
  onPrepareRender: (stage: ProjectStage) => Promise<PublishStageOutput>;
  isRegisteredAsset: (asset: AssetRef) => boolean;
  backgroundAssets: readonly Asset[];
  resolveAssetUrl: (asset: AssetRef) => Promise<string>;
  onImportBackground: (file: File) => Promise<AssetRef>;
}

export function useStageHost(
  host: Pick<DirectorStageProps, "onApply" | "onClose" | "onPrepareRender">,
  draft: Pick<StageDraftController, "stage">,
) {
  const { t } = useI18n();
  const commit = useEditorCommit(host.onClose);
  const [confirming, setConfirming] = useState(false);
  const [saved, setSaved] = useState(draft.stage);
  const onPrepareRender = async (stage: LocalStageDocument, cameraId: string) => {
    const output = projectStage({ ...stage, cameraSource: "camera", activeCameraId: cameraId }, t);
    const publish = await host.onPrepareRender(output);
    setSaved(stage);
    return publish;
  };
  const closeActions = (captureCover: () => string | undefined) => {
    const dirty = !sameLocalStage(saved, draft.stage);
    const applyEdits = () => commit.apply(() => host.onApply(projectStage(draft.stage, t), captureCover()));
    const keepEditing = () => setConfirming(false);
    return {
      dirty, applyEdits, saved,
      applyUnlock: (unlocked: LocalStageDocument) => commit.apply(() => host.onApply(projectStage(unlocked, t))),
      requestClose: () => {
        if (dirty && !commit.saving) setConfirming(true);
        else commit.close();
      },
      confirmation: confirming && {
        keepEditing, discard: commit.close, canSave: !commit.saving,
        save: () => {
          keepEditing();
          return applyEdits();
        },
      },
    };
  };
  return { closeActions, saving: commit.saving, saveError: commit.error, onPrepareRender };
}
