import { useState } from "react";
import type { stageCapture } from "./stageCaptureLayers";
import type { StageStillItem } from "../providers/model";
import { parseLocalStageValue, stageOutputSize } from "./stageDocument";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { downloadFile } from "../library/assets";
import { fetchMediaSource } from "../../backend/creationClient.ts";
import { mediaBlobDataUrl } from "./localMediaRuntime";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { DirectorStageProps } from "./useStageHost";
import type { StageDraftController } from "./stageDraftController";

export function useStageStills({
  capture, draft, isActive,
  title, setAssetNotice, setError, onPrepareRender,
}: {
  capture: ReturnType<typeof stageCapture>["captureStill"];
  draft: Pick<StageDraftController, "stage" | "committed">;
  isActive: () => boolean;
  title: string;
  setAssetNotice: (notice: string) => void;
  setError: (message: string) => void;
  onPrepareRender: DirectorStageProps["onPrepareRender"];
}) {
  const { t } = useI18n();
  const [stills, setStills] = useState<StageStillItem[]>(() => [...draft.committed.stills]);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedStills, setSelected] = useState(new Set<string>());
  const toggleStill = (id: string) => setSelected(current => {
    const next = new Set(current);
    if (!next.delete(id)) next.add(id);
    return next;
  });
  const [stillSaving, setStillSaving] = useState(false);
  const captureStill = async () => {
    if (stillSaving) return;
    setStillSaving(true);
    try {
      await new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
      if (!isActive()) return;
      const image = capture("still");
      setStills((current) => [...current, { id: crypto.randomUUID(), capture: image }]);
      setAssetNotice(t("editors.stage.ui.stillCaptured"));
    } catch (reason) {
      setError(stageErrorMessage(reason, () => t("editors.stage.ui.screenshotFailed")));
    } finally {
      setStillSaving(false);
    }
  };
  const stillName = (index: number) =>
    t("editors.stage.ui.stillName", { number: String(index + 1).padStart(2, "0") });
  const selectedStillItems = stills.filter((item) => selectedStills.has(item.id));
  const deleteSelectedStills = () => {
    setStills((current) => current.filter((item) => !selectedStills.has(item.id)));
    setSelected(new Set());
  };
  const downloadSelectedStills = async () => {
    for (const item of selectedStillItems) {
      const name = `${stillName(stills.indexOf(item))}.png`;
      try {
        if (item.capture) downloadFile(item.capture, name);
        else if (item.src) downloadFile(await (await fetchMediaSource(item.src)).blob(), name);
      } catch {
        setError(t("editors.stage.ui.stillDownloadFailed"));
      }
    }
  };
  const addSelectedStillsToCanvas = async () => {
    let added = 0;
    try {
      const stage = parseLocalStageValue(draft.stage, t);
      const outputSize = stageOutputSize(stage.aspectRatio);
      const publisher = await onPrepareRender(stage, stills);
      for (const item of selectedStillItems) {
        try {
          const abort = AbortSignal.timeout(30_000);
          const src = item.capture
            ? item.capture
            : item.src
              ? await mediaBlobDataUrl(
                  await (await fetchMediaSource(item.src, { signal: abort })).blob(),
                  abort,
                )
              : undefined;
          if (!src) continue;
          if (
            await publisher({
              kind: "image",
              src,
              mimeType: "image/png",
              title: `${title} · ${stillName(stills.indexOf(item))}`,
              media: { width: outputSize.width, height: outputSize.height },
            })
          )
            added += 1;
        } catch (reason) {
          setError(stageErrorMessage(reason, () => t("editors.stage.ui.addCanvasFailed")));
        }
      }
      setAssetNotice(t("editors.stage.ui.stillsAddedToCanvas", { count: added }));
    } catch (reason) {
      setError(stageErrorMessage(reason, () => t("editors.stage.ui.addCanvasFailed")));
    }
  };
  const saveStills = () => {
    if (stills.length || draft.committed.stills.length) return stills;
    const image = capture("cover");
    return image ? [{ id: crypto.randomUUID(), capture: image }] : stills;
  };
  return {
    stills, saveStills, captureStill, stillSaving, drawerOpen,
    toggleDrawer: () => setDrawerOpen(open => !open),
    drawer: {
      stills, selectedStills, stillName, toggleStill,
      close: () => setDrawerOpen(false),
      selectAll: (all: boolean) => setSelected(new Set(all ? stills.map(item => item.id) : [])),
      deleteSelectedStills, downloadSelectedStills, addSelectedStillsToCanvas,
    },
  };
}
