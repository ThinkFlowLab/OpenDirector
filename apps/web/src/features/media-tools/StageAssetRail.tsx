import type { useStageCameras } from "./useStageCameras";
import type {
  DirectorStageInteractionMode, DirectorStageLeftTab,
} from "./directorStageViewState";
import {
  renderStageObjectThumbnailNow, StageObjectPreview, createStageObjectTemplate,
} from "./stageObjectAssets";
import { CAMERA_MOVE_PRESETS, type CameraMoveClip } from "./stageCameraMoves.ts";
import { STAGE_CAMERA_PRESET_IDS } from "./stageCameraPresets.ts";
import { StagePanelHeading, StagePanelSearch } from "./DirectorStageChrome";
import { useEffect, useMemo, useState } from "react";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import type { Asset, AssetRef } from "../../contracts/generated.ts";
import type { StageObject, StageAssetRole } from "./stageDocument";
import { assetReference } from "../../backend/creationClient.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import {
  isCharacter, isProp, StageAssetTabIcon, titles,
  type StageBackgroundFilter,
} from "./stageAssetCatalog";

const BUILTIN_KINDS = {
  characters: ["person"],
  cameras: [],
  background: [],
  objects: [
    "simplePerson",
    "box",
    "sphere",
    "cylinder",
    "cone",
    "pyramid",
    "torus",
    "plane",
    "capsule",
    "disk",
    "arc",
    "halfCylinder",
  ],
} as const satisfies Record<DirectorStageLeftTab, readonly StageObject["kind"][]>;

function StageBackgroundImageIcon() {
  return (
    <svg viewBox="0 0 20 20" aria-hidden="true">
      <rect x="2.5" y="3" width="15" height="14" rx="2" />
      <circle cx="7" cy="7.5" r="1.25" />
      <path d="m4.5 15 4-4 2.5 2.25 1.75-1.75 2.75 2.75" />
    </svg>
  );
}

function StageBackgroundPreview({ asset, resolveAssetUrl }: {
  asset: AssetRef;
  resolveAssetUrl: (asset: AssetRef) => Promise<string>;
}) {
  const [source, setSource] = useState("");
  const { assetId, revision, fingerprint, kind } = asset;
  useEffect(() => {
    let active = true;
    setSource("");
    void resolveAssetUrl({ assetId, revision, fingerprint, kind })
      .then((url) => {
        if (active) setSource(url);
      })
      .catch(() => {
        if (active) setSource("");
      });
    return () => {
      active = false;
    };
  }, [assetId, revision, fingerprint, kind, resolveAssetUrl]);
  return (
    <span className="cw-stage-background-card-preview">
      {source ? (
        <img src={source} alt="" />
      ) : (
        <span className="cw-stage-background-card-placeholder">
          <StageBackgroundImageIcon />
        </span>
      )}
    </span>
  );
}

type Props = {
  leftTab: DirectorStageLeftTab;
  objects: readonly StageObject[];
  backgroundAssetId?: string;
  backgroundAssets: readonly Asset[];
  setLeftTab: (tab: DirectorStageLeftTab) => void;
  chooseModel: (role: StageAssetRole) => void;
  assetNotice: string;
  pendingPlacement: Extract<DirectorStageInteractionMode, { kind: "placement" }> | null;
  setPendingKind: (objectKind: StageObject["kind"] | null, sourceObjectId?: string | null) => void;
  cameraShelf: React.ReactNode;
  backgroundImporting: boolean;
  pickBackground: () => void;
  backgroundNotice: string;
  chooseBackground: (asset: AssetRef) => void;
  resolveAssetUrl: (asset: AssetRef) => Promise<string>;
};
export function StageAssetRail({
  leftTab, objects, backgroundAssetId, backgroundAssets, setLeftTab,
  chooseModel, assetNotice, pendingPlacement, setPendingKind, cameraShelf,
  backgroundImporting, pickBackground, backgroundNotice, chooseBackground, resolveAssetUrl,
}: Props) {
  const { t } = useI18n();
  const [assetQuery, setAssetQuery] = useState("");
  const [backgroundFilter, setBackgroundFilter] = useState<StageBackgroundFilter>("all");
  const builtinKinds = BUILTIN_KINDS[leftTab];
  const builtinPlacementTemplates = useMemo(() => {
    const templates = new Map<StageObject["kind"], StageObject>();
    for (const kind of builtinKinds) {
      const template = createStageObjectTemplate(kind, t(titles[kind]), `placement:${kind}`);
      const thumbnailCapture = renderStageObjectThumbnailNow(template);
      templates.set(kind, thumbnailCapture ? { ...template, thumbnailCapture } : template);
    }
    return templates;
  }, [builtinKinds, t]);
  const existingBuiltinCards = new Map<StageObject["kind"], StageObject>();
  for (const item of objects) {
    if (!existingBuiltinCards.has(item.kind) && item.kind !== "gltf")
      existingBuiltinCards.set(item.kind, item);
  }
  const placementCards = [
    ...builtinKinds.map((kind) => existingBuiltinCards.get(kind) ?? builtinPlacementTemplates.get(kind)!),
    ...objects.filter(
      (item) => item.kind === "gltf" && (leftTab === "characters" ? isCharacter(item) : isProp(item)),
    ),
  ];
  const visibleBackgroundAssets = useMemo(() => {
    const query = assetQuery.trim().toLocaleLowerCase();
    return backgroundAssets.filter((asset) => {
      const width = asset.metadata.width;
      const height = asset.metadata.height;
      const panoramic =
        typeof width === "number" && typeof height === "number" && height > 0 && width / height >= 1.8;
      return (
        (!query || asset.name.toLocaleLowerCase().includes(query)) &&
        (backgroundFilter === "all" || (backgroundFilter === "panoramic" ? panoramic : !panoramic))
      );
    });
  }, [assetQuery, backgroundAssets, backgroundFilter]);
  return (
    <aside className="cw-stage-left">
      <StagePanelHeading icon={<CanvasIcon name="rail-stage" />}>
        {t("editors.stage.ui.assetLibrary")}
      </StagePanelHeading>
      <div className="cw-stage-tabs" role="tablist">
        {(["characters", "objects", "cameras", "background"] as const).map((tab) => {
          const label = t(`editors.stage.ui.tab${tab[0]!.toUpperCase()}${tab.slice(1)}` as never);
          return (
            <button
              key={tab} role="tab" aria-label={label}
              title={label} aria-selected={leftTab === tab} onClick={() => setLeftTab(tab)}
            >
              <span className="cw-stage-tab-icon" aria-hidden="true">
                <StageAssetTabIcon tab={tab} />
              </span>
              <span className="cw-stage-visually-hidden">{label}</span>
            </button>
          );
        })}
      </div>
      <StagePanelSearch
        className="cw-stage-asset-search" type="search" label={t("editors.stage.ui.assetSearchAria")}
        placeholder={t("editors.stage.ui.assetSearchPlaceholder")} value={assetQuery}
        onChange={setAssetQuery}
      />
      {(leftTab === "characters" || leftTab === "objects") && (
        <>
          <button
            className="cw-stage-import-button"
            onClick={() => chooseModel(leftTab === "characters" ? "character" : "scene")}
          >
            + {t("editors.stage.ui.importAsset")}
          </button>
          {assetNotice && (
            <p className="cw-domain-note" role="status">
              {assetNotice}
            </p>
          )}
          <div className="cw-stage-object-grid">
            {placementCards
              .filter((item) => item.name.toLocaleLowerCase().includes(assetQuery.trim().toLocaleLowerCase()))
              .map((item) => {
                const sourceObjectId = objects.some((candidate) => candidate.id === item.id) ? item.id : null;
                const armed =
                  pendingPlacement?.objectKind === item.kind &&
                  pendingPlacement.sourceObjectId === sourceObjectId;
                return (
                  <button
                    key={`${item.id}:placement`}
                    data-stage-placement-kind={item.kind}
                    aria-pressed={armed}
                    onClick={() => setPendingKind(armed ? null : item.kind, armed ? null : sourceObjectId)}
                  >
                    <StageObjectPreview
                      object={item}
                      portrait={
                        item.kind === "person"
                          ? builtinPlacementTemplates.get("person")?.thumbnailCapture
                          : undefined
                      }
                    />
                    <span className="cw-stage-object-card-name">
                      <span className="cw-stage-object-color" style={{ background: item.color }} />
                      {item.name}
                    </span>
                  </button>
                );
              })}
          </div>
          <p className="cw-domain-note" role="status">
            {t("editors.stage.ui.assetPlacementHint")}
          </p>
        </>
      )}
      {leftTab === "cameras" && cameraShelf}
      {leftTab === "background" && (
        <div className="cw-stage-background-library">
          <div
            className="cw-stage-background-filters" role="group"
            aria-label={t("editors.stage.ui.backgroundFilters")}
          >
            {(["all", "panoramic", "flat"] as const).map((filter) => (
              <button
                key={filter} type="button" aria-pressed={backgroundFilter === filter}
                onClick={() => setBackgroundFilter(filter)}
              >
                {t(`editors.stage.ui.backgroundFilter.${filter}` as never)}
              </button>
            ))}
          </div>
          <section className="cw-stage-background-section">
            <h4>{t("editors.stage.ui.backgroundMine")}</h4>
            <button
              type="button" className="cw-stage-background-add" disabled={backgroundImporting}
              onClick={pickBackground}
            >
              <span aria-hidden="true">＋</span>
              {backgroundImporting
                ? t("editors.stage.ui.backgroundImporting")
                : t("editors.stage.ui.backgroundAdd")}
            </button>
            {backgroundNotice && (
              <p className="cw-stage-background-notice" role="status">
                {backgroundNotice}
              </p>
            )}
          </section>
          <section className="cw-stage-background-section is-canvas-images">
            <h4>{t("editors.stage.ui.backgroundCanvasImages")}</h4>
            {visibleBackgroundAssets.length ? (
              <div className="cw-stage-background-grid">
                {visibleBackgroundAssets.map((asset) => (
                  <button
                    key={asset.id} type="button" className="cw-stage-background-card"
                    aria-pressed={backgroundAssetId === asset.id}
                    onClick={() => chooseBackground(assetReference(asset))}
                  >
                    <StageBackgroundPreview asset={assetReference(asset)} resolveAssetUrl={resolveAssetUrl} />
                    <span>{asset.name}</span>
                  </button>
                ))}
              </div>
            ) : (
              <div className="cw-stage-background-empty">
                <span className="cw-stage-background-empty-icon">
                  <StageBackgroundImageIcon />
                </span>
                <p>
                  {backgroundAssets.length
                    ? t("editors.stage.ui.backgroundNoMatches")
                    : t("editors.stage.ui.backgroundEmpty")}
                </p>
              </div>
            )}
          </section>
        </div>
      )}
    </aside>
  );
}

export function StageCameraShelf({
  canUseView, addFromView, hasSubjects, pendingCameraPreset, armCameraPreset,
  startMovement,
}: ReturnType<typeof useStageCameras>["shelf"] & {
  startMovement: (preset: CameraMoveClip["presetId"]) => void;
}) {
  const { t } = useI18n();
  return (
    <>
      <h4>{t("cameraMove.placement")}</h4>
      <button type="button" className="cw-stage-from-view" disabled={!canUseView} onClick={addFromView}>
        {t("editors.stage.ui.cameraFromView")}
      </button>
      {!hasSubjects && (
        <p className="cw-domain-note" role="status">
          {t("editors.stage.ui.cameraPresetNeedsSubject")}
        </p>
      )}
      <div className="cw-stage-preset-grid" data-stage-preset="camera">
        {STAGE_CAMERA_PRESET_IDS.map((preset) => (
          <button
            key={preset} aria-pressed={pendingCameraPreset === preset} disabled={!hasSubjects}
            onClick={() => armCameraPreset(preset)}
          >
            {t(`editors.stage.ui.preset.${preset}` as never)}
          </button>
        ))}
      </div>
      <h4>{t("editors.stage.ui.cameraMoves")}</h4>
      <div className="cw-stage-preset-grid" data-stage-preset="moves">
        {CAMERA_MOVE_PRESETS.map(({ id: preset }) => (
          <button key={preset} onClick={() => startMovement(preset)}>
            {t(`cameraMove.${preset}`)}
          </button>
        ))}
      </div>
      <p className="cw-domain-note" role="status">
        {pendingCameraPreset
          ? t("editors.stage.ui.cameraPresetPlacementHint")
          : t("editors.stage.ui.cameraHint")}
      </p>
    </>
  );
}
