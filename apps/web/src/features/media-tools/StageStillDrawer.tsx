import { useState } from "react";
import { StageDialog } from "./StageShell";
import type { useStageStills } from "./useStageStills";
import type { LocalStageDocument } from "./stageDocument";
import { AssetMedia } from "../library/useAssetMedia.tsx";
import { useI18n } from "../../i18n/I18nProvider.tsx";

type Props = ReturnType<typeof useStageStills>["drawer"] & {
  rendering: boolean;
  aspectRatio: LocalStageDocument["aspectRatio"];
};

export function StageStillDrawer({
  rendering, aspectRatio, close, stills, selectedStills, selectAll, toggleStill, stillName,
  deleteSelectedStills, downloadSelectedStills, addSelectedStillsToCanvas,
}: Props) {
  const { t } = useI18n();
  const [previewId, setPreviewId] = useState<string | null>(null);
  const index = stills.findIndex(item => item.id === previewId);
  const preview = stills[index];
  const closePreview = () => setPreviewId(null);
  return <>
    <section inert={rendering} className="cw-stage-drawer" aria-label={t("editors.stage.ui.shotMaterials")}>
      <header className="cw-stage-drawer-head">
        <h4>{t("editors.stage.ui.shotMaterials")}</h4>
        <span className="cw-stage-drawer-count">{stills.length}</span>
        <button aria-label={t("editors.stage.ui.closeDrawer")} onClick={close}>
          ×
        </button>
      </header>
      <div className="cw-stage-drawer-toolbar">
        <label>
          <input
            type="checkbox" disabled={!stills.length}
            checked={!!stills.length && selectedStills.size === stills.length}
            onChange={(event) => selectAll(event.target.checked)}
          />
          {t("editors.stage.ui.selectAllStills")}
        </label>
        <span>
          {t("editors.stage.ui.selectedStillsCount", { count: selectedStills.size })}
        </span>
      </div>
      <ul className="cw-stage-drawer-list">
        {stills.map((item, index) => {
          const name = stillName(index);
          const src = item.capture ?? item.src;
          return (
            <li key={item.id}>
              <div className="cw-stage-drawer-item">
                <input
                  type="checkbox" checked={selectedStills.has(item.id)}
                  onChange={() => toggleStill(item.id)} aria-label={name}
                />
                <button
                  className="cw-stage-drawer-preview" onClick={() => setPreviewId(item.id)}
                  disabled={!src} aria-label={t("editors.stage.ui.previewStill", { name })}
                >
                  {src ? (
                    <AssetMedia as="img" src={src} alt="" />
                  ) : (
                    <span className="cw-stage-drawer-missing">{t("editors.stage.ui.stillMissing")}</span>
                  )}
                  <span className="cw-stage-drawer-caption">
                    <span>{name}</span>
                    <span>{aspectRatio}</span>
                  </span>
                </button>
              </div>
            </li>
          );
        })}
        {!stills.length && <li className="cw-stage-drawer-empty">{t("editors.stage.ui.stillEmpty")}</li>}
      </ul>
      <footer className="cw-stage-drawer-actions">
        <button disabled={!selectedStills.size} onClick={deleteSelectedStills}>
          {t("editors.stage.ui.deleteSelectedStills")}
        </button>
        <button disabled={!selectedStills.size} onClick={() => void downloadSelectedStills()}>
          {t("editors.stage.ui.downloadSelectedStills")}
        </button>
        <button
          className="cw-stage-drawer-primary" disabled={!selectedStills.size}
          onClick={() => void addSelectedStillsToCanvas()}
        >
          {t("editors.stage.ui.addStillsToCanvas")}
        </button>
      </footer>
    </section>
    {preview && (
      <StageDialog label={stillName(index)} close={closePreview}>
        <figure>
          <AssetMedia as="img" src={preview.capture ?? preview.src} alt={stillName(index)} />
          <figcaption>
            <span>{stillName(index)} · {aspectRatio}</span>
            <button onClick={closePreview}>{t("editors.stage.ui.closePreview")}</button>
          </figcaption>
        </figure>
      </StageDialog>
    )}
  </>;
}
