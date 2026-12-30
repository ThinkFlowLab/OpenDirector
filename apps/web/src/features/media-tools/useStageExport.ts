import { downloadFile, downloadFilename } from "../library/assets";
import type { stageCapture } from "./stageCaptureLayers";
import { useRef, useState } from "react";
import type { StageStillItem } from "../providers/model";
import type { DirectorOutputPlanInput } from "../../contracts/generated.ts";
import { stageOutputSize, type StagePreviewSource } from "./stageDocument";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { withMediaDuration } from "./editorMedia";
import { mediaBlobDataUrl } from "./localMediaRuntime";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { stageExportPlan } from "./stageStoryboard.ts";
import type { DirectorStageProps, PublishStageOutput } from "./useStageHost";
import type { StageDraftController } from "./stageDraftController";

export function stageOutputAvailability({ ready, canReplaceDraft, stillSaving }: {
  ready: boolean;
  canReplaceDraft: boolean;
  stillSaving: boolean;
}) {
  return { canExport: ready && canReplaceDraft, canCapture: ready && !stillSaving };
}

type ExportSettings = { source: StagePreviewSource; clarity: number; fps: number; simplifyPeople: boolean };

type Props = {
  resolvedPreviewSource: StagePreviewSource;
  prepareVideo: ReturnType<typeof stageCapture>["prepareVideo"];
  draft: Pick<StageDraftController, "stage">;
  title: string;
  pause: () => void;
  setError: React.Dispatch<React.SetStateAction<string>>;
  onPrepareRender: DirectorStageProps["onPrepareRender"];
  stills: StageStillItem[];
  isActive: () => boolean;
};
export function useStageExport({
  resolvedPreviewSource, prepareVideo, draft, title,
  pause, setError, onPrepareRender, stills, isActive,
}: Props) {
  const { t } = useI18n();
  const exporting = useRef<AbortController | null>(null);
  const [rendered, setRendered] = useState<{
    blob: Blob;
    width: number;
    height: number;
    fps: number;
    publish: PublishStageOutput;
    inserted: boolean;
  } | null>(null);
  const [renderProgress, setRenderProgress] = useState<number | null>(null);
  const invalidateRender = () => setRendered(null);
  const [dialog, setDialog] = useState<(ExportSettings & { open: boolean }) | null>(null);
  const openExport = () => {
    const { shots, activeCameraId, fps } = draft.stage;
    const source: StagePreviewSource = shots.length
      ? { kind: "storyboard" }
      : resolvedPreviewSource.kind === "camera" ? resolvedPreviewSource : { kind: "camera", cameraId: activeCameraId };
    setDialog({ open: true, source, clarity: dialog?.clarity ?? 1280, fps: dialog?.fps ?? fps, simplifyPeople: false });
  };
  const closeExport = () => setDialog(current => current && { ...current, open: false });
  const updateSettings = (patch: Partial<ExportSettings>) =>
    setDialog(current => current?.open ? { ...current, ...patch } : current);
  const renderVideo = async () => {
    if (!dialog?.open) return;
    const { source, clarity, fps, simplifyPeople } = dialog;
    closeExport();
    const controller = new AbortController();
    exporting.current?.abort();
    exporting.current = controller;
    const basis = draft.stage;
    pause();
    setError("");
    invalidateRender();
    setRenderProgress(0);
    try {
      const plan = stageExportPlan(basis, source, t);
      const exportStage = plan.stage;
      const size = stageOutputSize(exportStage.aspectRatio, clarity);
      const encode = prepareVideo(plan);
      const directorPlan = {
        cameraSource: source.kind,
        ...(source.kind === "storyboard" ? {} : { cameraId: source.cameraId }),
        width: size.width,
        height: size.height,
        durationSeconds: plan.duration,
        frameRate: fps,
        simplifyPeople,
      } satisfies DirectorOutputPlanInput;
      const publish = await onPrepareRender(exportStage, stills, directorPlan);
      controller.signal.throwIfAborted();
      const blob = await encode({ size, fps, simplifyPeople, signal: controller.signal, progress: setRenderProgress });
      if (isActive() && !controller.signal.aborted && draft.stage === basis) {
        setRendered({ blob, ...size, fps, publish, inserted: false });
      }
    } catch (reason) {
      if (isActive() && !controller.signal.aborted)
        setError(stageErrorMessage(reason, () => t("editors.stage.ui.exportFailed")));
    } finally {
      if (isActive() && exporting.current === controller) setRenderProgress(null);
    }
  };
  const insertRender = async () => {
    if (!rendered || rendered.inserted) return;
    const controller = new AbortController();
    exporting.current = controller;
    setRenderProgress(1);
    try {
      const src = await mediaBlobDataUrl(rendered.blob, controller.signal);
      const media = await withMediaDuration({ id: "rendered", kind: "video", title, src }, controller.signal);
      if (isActive() && !controller.signal.aborted) {
        const inserted = await rendered.publish({
          kind: "video",
          src,
          mimeType: "video/mp4",
          title: t("editors.stage.ui.motionTitle", { title }),
          media: { width: media.width, height: media.height, durationSeconds: media.durationSeconds },
        });
        if (isActive() && inserted)
          setRendered((current) => (current === rendered ? { ...current, inserted } : current));
      }
    } catch (reason) {
      if (isActive() && !controller.signal.aborted)
        setError(stageErrorMessage(reason, () => t("editors.stage.ui.addCanvasFailed")));
    } finally {
      if (isActive()) setRenderProgress(null);
    }
  };
  return {
    openExport,
    form: dialog?.open ? {
      settings: dialog, closeExport, updateSettings, renderVideo,
      canSimplifyPeople: draft.stage.objects.some(item => item.kind === "person"),
    } : null,
    result: rendered && {
      description: t("editors.stage.ui.renderDone", {
        width: rendered.width, height: rendered.height, fps: rendered.fps,
      }),
      inserted: rendered.inserted,
      insertRender,
      downloadRender: () => downloadFile(
        rendered.blob,
        downloadFilename(`${title}-${t("editors.stage.ui.previewSuffix")}`, "video/mp4"),
      ),
    },
    cancelExport: () => exporting.current?.abort(),
    rendering: renderProgress !== null, renderProgress,
    invalidateRender,
  };
}
