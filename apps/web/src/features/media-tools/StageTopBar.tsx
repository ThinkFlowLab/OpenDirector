import { StageDialog } from "./StageShell";
import { StageToolButton } from "./DirectorStageChrome";
import type { DirectorStagePreviewMode } from "./directorStageViewState";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { StageAssetTabIcon } from "./stageAssetCatalog";

export function StageTopBar({
  consoleId, children, viewfinder, toggleViewfinder, aspectMask,
  toggleAspectMask, requestClose, canApply, applyEdits,
}: {
  consoleId: string;
  children: React.ReactNode;
  viewfinder: boolean;
  toggleViewfinder: () => void;
  aspectMask: boolean;
  toggleAspectMask: () => void;
  requestClose: () => void;
  canApply: boolean;
  applyEdits: () => void;
}) {
  const { t } = useI18n();
  return (
    <header className="cw-stage-topbar">
      <div className="cw-stage-identity">
        <h2 id={consoleId}>{t("editors.stage.ui.brand")}</h2>
      </div>
      {children}
      <StageToolButton
        icon="expand" label={t("editors.stage.ui.viewfinder")}
        aria-pressed={viewfinder} onClick={toggleViewfinder}
      />
      <StageToolButton
        icon="crop" label={t("editors.stage.ui.aspectMask")}
        aria-pressed={aspectMask} onClick={toggleAspectMask}
      />
      <div className="cw-stage-topactions">
        <button onClick={requestClose}>{t("common.cancel")}</button>
        <button className="cw-domain-primary" disabled={!canApply} onClick={applyEdits}>
          {t("editors.modal.apply")}
        </button>
        <button onClick={requestClose} aria-label={t("editors.modal.closeAria")}>
          ×
        </button>
      </div>
    </header>
  );
}

export function StageDraftTools({
  toggleHelp, canNavigate, canReplaceDraft, rendering, navigate,
  importDraft, downloadDraft, dirty,
}: {
  toggleHelp: () => void;
  canNavigate: (direction: "undo" | "redo") => boolean;
  canReplaceDraft: boolean;
  rendering: boolean;
  navigate: (direction: "undo" | "redo") => void;
  importDraft: () => void;
  downloadDraft: () => void;
  dirty: boolean;
}) {
  const { t } = useI18n();
  return (
    <div className="cw-stage-toolbar">
      <StageToolButton icon="help" label={t("editors.stage.ui.shortcuts")} onClick={() => toggleHelp()} />
      {(["undo", "redo"] as const).map((action) => (
        <StageToolButton
          key={action} icon={action}
          label={t(action === "undo" ? "editors.stage.ui.undo" : "editors.stage.ui.redo")}
          disabled={!canNavigate(action)} onClick={() => navigate(action)}
        />
      ))}
      <StageToolButton
        icon="download" label={t("editors.stage.ui.importJson")}
        disabled={!canReplaceDraft} onClick={importDraft}
      />
      <StageToolButton
        icon="upload" label={t("editors.stage.ui.exportJson")}
        disabled={rendering} onClick={downloadDraft}
      />
      <span className={`cw-stage-chip${dirty ? " is-unsaved" : ""}`} aria-live="polite">
        {t(dirty ? "editors.stage.ui.unsavedChip" : "editors.stage.ui.savedChip")}
      </span>
    </div>
  );
}

export function StageOutputTools({
  previewMode, canSelectStatic, choosePreviewMode, canExport, openExport,
  canCapture, stillSaving, captureStill, stillCount, drawerOpen,
  toggleDrawer,
}: {
  previewMode: DirectorStagePreviewMode;
  canSelectStatic: boolean;
  choosePreviewMode: (mode: DirectorStagePreviewMode) => void;
  canExport: boolean;
  openExport: () => void;
  canCapture: boolean;
  stillSaving: boolean;
  captureStill: () => Promise<void>;
  stillCount: number;
  drawerOpen: boolean;
  toggleDrawer: () => void;
}) {
  const { t } = useI18n();
  return (
    <>
      <div className="cw-stage-preview-mode" role="group" aria-label={t("editors.stage.ui.previewMode")}>
        {(["static", "dynamic"] as const).map((mode) => (
          <button
            key={mode} type="button" aria-pressed={previewMode === mode}
            disabled={mode === "static" && !canSelectStatic} onClick={() => choosePreviewMode(mode)}
          >
            {t(
              mode === "static"
                ? "editors.stage.ui.previewModeStatic"
                : "editors.stage.ui.previewModeDynamic",
            )}
          </button>
        ))}
      </div>
      <button
        className="cw-stage-render-action" title={t("editors.stage.ui.renderMp4")}
        aria-label={t("editors.stage.ui.renderMp4")} disabled={!canExport} onClick={openExport}
      >
        {t("editors.stage.ui.renderMp4")}
      </button>
      <button
        className="cw-stage-topbar-icon"
        title={t(stillSaving ? "editors.stage.ui.stillSaving" : "editors.stage.ui.screenshot")}
        aria-label={t("editors.stage.ui.screenshot")}
        disabled={!canCapture}
        onClick={() => void captureStill()}
      >
        <StageAssetTabIcon tab="cameras" />
      </button>
      <button
        className="cw-stage-topbar-icon"
        title={t("editors.stage.ui.shotMaterials") + (stillCount ? ` (${stillCount})` : "")}
        aria-label={t("editors.stage.ui.shotMaterials")}
        aria-expanded={drawerOpen}
        onClick={() => toggleDrawer()}
      >
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M5 2.5h7a1.5 1.5 0 0 1 1.5 1.5v7" />
          <rect x="2" y="5" width="9" height="8.5" rx="1.25" />
          <path d="m3.5 11.5 2.3-2.4 1.4 1.3 1.1-1 1.2 1.2M8.4 7.1h.01" />
        </svg>
      </button>
    </>
  );
}

export function StageSaveAlert({ conflict, error, downloadDraft, requestClose }: {
  conflict: boolean;
  error: string;
  downloadDraft: () => void;
  requestClose: () => void;
}) {
  const { t } = useI18n();
  if (!conflict && !error) return null;
  return (
    <div className={`cw-stage-error${conflict ? " is-recovery" : ""}`} role="alert">
      <p>{conflict ? t("cameraMove.appliedDraftRetained") : error}</p>
      {conflict && (
        <div className="cw-stage-recovery-actions">
          <button onClick={downloadDraft}>{t("cameraMove.downloadDraft")}</button>
          <button onClick={requestClose}>{t("cameraMove.inspectConfirmed")}</button>
        </div>
      )}
    </div>
  );
}

export function StageCloseDialog({ keepEditing, discard, canSave, save }: {
  keepEditing: () => void;
  discard: () => void;
  canSave: boolean;
  save: () => void;
}) {
  const { t } = useI18n();
  return (
    <StageDialog className="cw-stage-confirm" label={t("editors.stage.ui.unsavedTitle")} close={keepEditing}>
      <div>
        <h3>{t("editors.stage.ui.unsavedTitle")}</h3>
        <button onClick={keepEditing}>{t("editors.stage.ui.keepEditing")}</button>
        <button onClick={discard}>{t("editors.stage.ui.discardClose")}</button>
        <button className="cw-domain-primary" disabled={!canSave} onClick={save}>
          {t("editors.stage.ui.saveClose")}
        </button>
      </div>
    </StageDialog>
  );
}
