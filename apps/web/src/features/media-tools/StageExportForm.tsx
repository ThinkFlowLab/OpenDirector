import { stageOutputSize, STAGE_FPS, type LocalStageDocument } from "./stageDocument";
import type { useStageExport } from "./useStageExport";
import { useI18n } from "../../i18n/I18nProvider.tsx";

type Props = NonNullable<ReturnType<typeof useStageExport>["form"]> & {
  stage: Pick<LocalStageDocument, "cameras" | "aspectRatio" | "duration">;
  storyboardEnd: number | null;
};

const formatClock = (seconds: number) => {
  const tenths = Math.max(0, Math.round(seconds * 10));
  const minutes = Math.floor(tenths / 600);
  const rest = tenths - minutes * 600;
  return `${String(minutes).padStart(2, "0")}:${String(Math.floor(rest / 10)).padStart(2, "0")}.${rest % 10}`;
};
export function StageExportForm({
  settings: { source: exportSource, fps: exportFps, clarity: exportClarity, simplifyPeople },
  closeExport, renderVideo, updateSettings, canSimplifyPeople,
  stage: { cameras, aspectRatio, duration }, storyboardEnd,
}: Props) {
  const { t } = useI18n();
  const exportSize = stageOutputSize(aspectRatio, exportClarity);
  return (
    <form
      className="cw-stage-export"
      onSubmit={(event) => {
        event.preventDefault();
        void renderVideo();
      }}
    >
      <header className="cw-stage-export-head">
        <h4>{t("editors.stage.ui.exportVideo")}</h4>
        <button type="button" aria-label={t("editors.stage.ui.exportCancel")} onClick={closeExport}>
          ×
        </button>
      </header>
      <p className="cw-domain-note">{t("editors.stage.ui.exportSubtitle")}</p>
      <label className="cw-stage-export-field">
        {t("editors.stage.ui.exportSourceLabel")}
        <select
          autoFocus
          value={exportSource.kind === "storyboard" ? "storyboard" : `camera:${exportSource.cameraId}`}
          onChange={({ target }) => updateSettings({
            source: target.value === "storyboard"
              ? { kind: "storyboard" }
              : { kind: "camera", cameraId: target.value.slice("camera:".length) },
          })}
        >
          {storyboardEnd !== null ? (
            <option value="storyboard">{t("editors.stage.ui.exportSourceStoryboard")}</option>
          ) : null}
          {cameras.map((camera) => (
            <option key={camera.id} value={`camera:${camera.id}`}>
              {camera.name}
            </option>
          ))}
        </select>
      </label>
      <div className="cw-stage-export-grid">
        <span>
          {t("editors.stage.ui.exportAspectLabel")}: {aspectRatio} · {exportSize.width} × {exportSize.height}
        </span>
        <span>
          {t("editors.stage.ui.exportDurationLabel")}:{" "}
          {formatClock(exportSource.kind === "storyboard" ? (storyboardEnd ?? 0) : duration)}
        </span>
      </div>
      <label className="cw-stage-export-field">
        {t("editors.stage.ui.exportClarityLabel")}
        <select value={exportClarity} onChange={(event) => updateSettings({ clarity: Number(event.target.value) })}>
          <option value={1280}>{t("editors.stage.ui.exportClarityStandard")}</option>
          <option value={1920}>{t("editors.stage.ui.exportClarityHigh")}</option>
        </select>
      </label>
      <label className="cw-stage-export-field">
        {t("editors.stage.ui.exportFpsLabel")}
        <select
          name="stage-fps"
          value={exportFps}
          onChange={(event) => updateSettings({ fps: Number(event.target.value) })}
        >
          {STAGE_FPS.map((fps) => (
            <option key={fps} value={fps}>
              {t("editors.stage.ui.exportFpsOption", { fps })}
            </option>
          ))}
        </select>
      </label>
      {canSimplifyPeople && (
        <label>
          <input
            type="checkbox" name="simplifyPeople" checked={simplifyPeople}
            onChange={event => updateSettings({ simplifyPeople: event.target.checked })}
          />
          {t("editors.stage.ui.simplifyPeople")}
        </label>
      )}
      <p className="cw-domain-note">
        {exportSource.kind === "storyboard"
          ? t("editors.stage.ui.exportNoteStoryboard")
          : t("editors.stage.ui.exportNoteCamera", {
              name: cameras.find((camera) => camera.id === exportSource.cameraId)?.name ?? "",
            })}
        <br />
        {t("editors.stage.ui.exportNoteClean")}
      </p>
      <footer className="cw-stage-export-actions">
        <button type="button" onClick={closeExport}>
          {t("editors.stage.ui.exportCancel")}
        </button>
        <button
          type="submit"
          className="cw-stage-drawer-primary"
          disabled={exportSource.kind === "storyboard" && storyboardEnd === null}
        >
          {t("editors.stage.ui.exportConfirm")}
        </button>
      </footer>
    </form>
  );
}

export function StageVideoResult({ description, inserted, insertRender, downloadRender, locked }:
  NonNullable<ReturnType<typeof useStageExport>["result"]> & { locked: boolean }
) {
  const { t } = useI18n();
  return (
    <div className="cw-render-status" role="status">
      <span>{description}</span>
      <button onClick={downloadRender}>{t("editors.stage.ui.downloadMp4")}</button>
      <button disabled={locked || inserted} onClick={insertRender}>
        {t(inserted ? "editors.stage.ui.addedToCanvas" : "editors.stage.ui.addToCanvas")}
      </button>
    </div>
  );
}
