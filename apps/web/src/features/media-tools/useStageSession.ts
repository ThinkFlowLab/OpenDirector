import { createStageDraftController, type StageDraftEffects } from "./stageDraftController.ts";
import { useState } from "react";
import type { CanvasNode } from "../providers/model";
import {
  createLocalStage, type LocalStageDocument,
  parseLocalStageValue,
  normalizeLegacyDefaultPersonName,
} from "./stageDocument";
import { createDirectorStageViewState, stageViewActions } from "./directorStageViewState";
import { createStageHistory } from "./stageHistory";

import { useI18n } from "../../i18n/I18nProvider.tsx";

export function useStageSession(
  data: Pick<CanvasNode["data"], "localStage" | "stills">,
  prepareAssets: (stage: LocalStageDocument) => LocalStageDocument,
) {
  const { t } = useI18n();
  const [draft] = useState(() => {
    const initial = data.localStage ? parseLocalStageValue(data.localStage, t) : createLocalStage(t);
    const stage = normalizeLegacyDefaultPersonName(initial, t("editors.stage.defaultPersonName"));
    return createStageDraftController(createStageHistory(prepareAssets(stage)), data.stills ?? []);
  });
  const [stage, setStage] = useState(draft.stage);
  const [viewState, setView] = useState(() =>
    createDirectorStageViewState(stage.objects[0]?.id ?? null, draft.previewSource),
  );
  const view = stageViewActions(setView);
  const [error, setError] = useState("");
  const [assetNotice, setAssetNotice] = useState("");
  const [durationNotice, setDurationNotice] = useState("");
  const present: StageDraftEffects["present"] = (change) => {
    setError("");
    setAssetNotice("");
    setStage(change.present);
    if (change.kind === "install") view.restoreSelection(change.present);
  };
  const [showPlacementHelp] = useState(() => {
    let seen = false;
    try {
      seen = localStorage.getItem("opendirector.stageHelp.v1") === "seen";
    } catch {}
    return () => {
      if (seen) return;
      seen = true;
      try {
        localStorage.setItem("opendirector.stageHelp.v1", "seen");
      } catch {}
      view.setHelpOpen(true);
    };
  });
  const { selection, interactionMode } = viewState;
  const selected = selection?.kind === "object" ? selection.objectId : null;
  const selectedCameraId = selection?.kind === "camera" ? selection.cameraId : null;
  const viewfinder = interactionMode.kind === "viewfinder";
  const pendingPlacement = interactionMode.kind === "placement" ? interactionMode : null;
  const pendingKind = pendingPlacement?.objectKind ?? null;
  const pendingCameraPreset = interactionMode.kind === "cameraPreset" ? interactionMode.preset : null;
  const cancelPlacement = pendingPlacement ? () => view.setPendingKind(null)
    : pendingCameraPreset ? () => view.setPendingCameraPreset(null) : undefined;
  return {
    stage, draft, view, showPlacementHelp, cancelPlacement,
    viewState: { ...viewState, selected, selectedCameraId, viewfinder, pendingPlacement, pendingKind, pendingCameraPreset },
    error, setError, assetNotice, setAssetNotice, durationNotice, setDurationNotice,
    effects: { present, durationChanged: () => setDurationNotice(""), previewSourceChanged: view.setPreviewSourceView },
  };
}
