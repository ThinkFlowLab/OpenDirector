import { transformTools } from "./useStageObjectTools";
import { StageToolButton } from "./DirectorStageChrome";
import type { useStageViewport } from "./useStageViewport";
import type { StageObject, StageSampleObject } from "./stageConsoleDocument";
import type {
  DirectorStageViewFlag, DirectorStageGizmo, DirectorStageViewFlags,
} from "./directorStageViewState";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { titles } from "./stageAssetCatalog";

type Props = ReturnType<typeof useStageViewport>["tools"] & {
  rendering: boolean;
  activeGizmo: DirectorStageGizmo;
  setGizmo: (gizmo: DirectorStageGizmo) => void;
  object: Pick<StageSampleObject, "locked" | "keyframes"> | undefined;
  dropSelectedToGround: () => void;
  viewMenu: boolean;
  toggleViewMenu: () => void;
  setViewMenu: (open: boolean) => void;
  viewFlags: DirectorStageViewFlags;
  setViewFlag: (flag: DirectorStageViewFlag, enabled: boolean) => void;
  duplicateObject: () => void;
  removeObject: () => void;
  pendingKind: StageObject["kind"] | null;
};
export function StageViewTools({
  rendering, mount, activeGizmo, setGizmo, object,
  dropSelectedToGround, viewMenu, toggleViewMenu, setViewMenu, viewFlags,
  setViewFlag, fovControl, actionBarRef, duplicateObject, removeObject,
  pendingKind,
}: Props) {
  const { t } = useI18n();
  return (
    <>
      <div
        inert={rendering} className="cw-stage-scene" ref={mount}
        role="img" aria-label={t("editors.stage.ui.stageAria")}
      />
      <div
        inert={rendering} className="cw-stage-gizmo" role="group"
        aria-label={t("editors.stage.ui.gizmoModeAria")}
      >
        <StageToolButton
          icon="cursor" data-tool="select" label={t("editors.stage.ui.gizmoSelect")}
          aria-pressed={activeGizmo === "select"} onClick={() => setGizmo("select")}
        />
        {transformTools.map(({ id, icon, label }) => (
          <StageToolButton
            key={id} icon={icon} data-tool={id} label={t(label)}
            aria-pressed={activeGizmo === id} onClick={() => setGizmo(id)}
          />
        ))}
        <StageToolButton
          icon="arrowDown" data-tool="drop-ground" label={t("editors.stage.ui.gizmoDropGround")}
          disabled={!object || object.locked} onClick={dropSelectedToGround}
        />
        <div className="cw-stage-view-settings-anchor">
          <StageToolButton
            icon="grid" label={t("editors.stage.ui.viewSettings")}
            aria-label={t("editors.stage.ui.viewSettingsRail")}
            aria-expanded={viewMenu} onClick={() => toggleViewMenu()}
          />
          {viewMenu && (
            <div
              className="cw-stage-viewmenu"
              role="dialog"
              aria-label={t("editors.stage.ui.viewSettings")}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  event.stopPropagation();
                  event.preventDefault();
                  setViewMenu(false);
                }
              }}
            >
              {(
                [
                  ["ground", "viewGround"],
                  ["grid", "viewGrid"],
                  ["motionPaths", "viewMotionPaths"],
                  ["objectNames", "viewObjectNames"],
                  ["heightGuides", "viewHeightGuides"],
                  ["aspectMask", "aspectMask"],
                  ["viewIndicator", "viewIndicator"],
                ] as const
              ).map(([flag, label]) => (
                <label key={flag}>
                  <input
                    type="checkbox" checked={viewFlags[flag]}
                    onChange={(event) => setViewFlag(flag, event.target.checked)}
                  />
                  {t(`editors.stage.ui.${label}` as never)}
                </label>
              ))}
            </div>
          )}
        </div>
        {object?.keyframes.length ? (
          <span className="cw-domain-note">{t("editors.stage.ui.gizmoAnimatedHint")}</span>
        ) : null}
      </div>
      {fovControl && (
        <div inert={rendering} className="cw-stage-fovbar">
          <label>
            {t("editors.stage.ui.viewfinderFov")}
            <input
              type="range" min={20} max={110}
              step={1} defaultValue={fovControl.value}
              onInput={(event) => fovControl.preview(event.currentTarget.valueAsNumber)}
              onPointerUp={fovControl.commit} onKeyUp={fovControl.commit}
            />
          </label>
        </div>
      )}
      {viewFlags.aspectMask && <div className="cw-stage-mask" aria-hidden="true" />}
      {object && (
        <div inert={rendering} className="cw-stage-actionbar" ref={actionBarRef}>
          <button onClick={duplicateObject}>{t("editors.stage.ui.duplicateObject")}</button>
          <button disabled={object?.locked} onClick={removeObject}>
            {t("editors.stage.ui.deleteObject")}
          </button>
        </div>
      )}
      {pendingKind && (
        <div className="cw-stage-placehint" role="status">
          {t("editors.stage.ui.placeHint", { name: t(titles[pendingKind]) })}
        </div>
      )}
    </>
  );
}
