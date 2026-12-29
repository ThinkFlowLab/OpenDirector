import { useEffect, useRef, useState } from "react";
import { creationClient } from "../../backend/creationClient.ts";
import type { ModelConfig } from "../../backend/rules.ts";
import type { VoiceRecord } from "../../backend/voices.ts";
import type { Asset } from "../../contracts/generated.ts";
import { useT } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import type { CanvasNode } from "../providers/model.ts";
import { isValidUuid } from "./dramaApi.ts";
import type { AssetFilter } from "./dramaStreamTelemetry.ts";
import type {
  DramaArtifactReadbackReport,
  DramaAssetKind,
  DramaAssetPreset,
  DramaAssetReference,
  DramaAssetSpec,
  DramaBreakdownMeta,
  DramaL5GateChecklist,
  DramaVoiceSelection,
} from "./dramaTypes.ts";

function AssetThumbnail({
  projectId,
  assetId,
  alt,
}: {
  projectId: string;
  assetId?: string | null;
  alt: string;
}) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!assetId) {
      setUrl(null);
      return;
    }
    const controller = new AbortController();
    creationClient(projectId)
      .thumbnailUrl(assetId, controller.signal, "image")
      .then((resolved) => {
        if (!controller.signal.aborted) setUrl(resolved);
      })
      .catch(() => {
        if (!controller.signal.aborted) setUrl(null);
      });
    return () => controller.abort();
  }, [projectId, assetId]);

  if (!url) {
    return <CanvasIcon name="image" size={20} />;
  }
  return <img src={url} alt={alt} draggable={false} />;
}

export interface DramaAssetRegistryStepProps {
  projectId: string;
  readOnly: boolean;
  assets: readonly DramaAssetSpec[];
  characterAssets: readonly DramaAssetSpec[];
  sceneAssets: readonly DramaAssetSpec[];
  propAssets: readonly DramaAssetSpec[];
  visibleAssets: readonly DramaAssetSpec[];
  partitionedAssets: {
    coreAnchors: DramaAssetSpec[];
    secondaryAssets: DramaAssetSpec[];
  };
  assetFilter: AssetFilter;
  showSecondaryAssets: boolean;
  expandedAssetKeys: ReadonlySet<string>;
  uploadingRefKey: string | null;
  canvasSubjects: readonly CanvasNode[];
  lockedNodeIds?: ReadonlySet<string>;
  projectImageAssets: readonly Asset[];
  modelVoices: readonly VoiceRecord[];
  selectedSpeechModel: ModelConfig | undefined;
  knownVoiceOptions: {
    modelVoices: ReadonlyArray<{ id: string; label: string }>;
    seedOptions: ReadonlyArray<{ id: string; label: string }>;
    openAiOptions: ReadonlyArray<{ id: string; label: string }>;
  };
  allKnownVoiceIds: ReadonlySet<string>;
  breakdownBadgeText: string | null;
  isFullyQualityVerified: boolean;
  breakdownMeta: DramaBreakdownMeta | null;
  draftReadbackReport: DramaArtifactReadbackReport | null;
  effectiveL5Checklist: DramaL5GateChecklist | null;
  liveBlockerCount: number;
  liveWarningCount: number;
  isEpisodeOverBudget: boolean;
  effectiveTargetDurationSec: number;
  effectiveActualDurationSec: number;
  onSetAssetFilter: (filter: AssetFilter) => void;
  onToggleSecondaryAssets: () => void;
  onToggleAssetSettings: (assetKey: string) => void;
  onAddAsset: (kind: DramaAssetKind) => void;
  onUpdateAsset: (assetKey: string, patch: Partial<DramaAssetSpec>) => void;
  onRemoveAsset: (assetKey: string) => void;
  onUploadAssetRef: (assetKey: string, file: File) => void;
  onResolveProjectImageAssetRef: (assetId: string) => DramaAssetReference;
}

export function DramaAssetRegistryStep({
  projectId,
  readOnly,
  assets,
  characterAssets,
  sceneAssets,
  propAssets,
  visibleAssets,
  partitionedAssets,
  assetFilter,
  showSecondaryAssets,
  expandedAssetKeys,
  uploadingRefKey,
  canvasSubjects,
  lockedNodeIds,
  projectImageAssets,
  modelVoices,
  selectedSpeechModel,
  knownVoiceOptions,
  allKnownVoiceIds,
  breakdownBadgeText,
  isFullyQualityVerified,
  breakdownMeta,
  draftReadbackReport,
  effectiveL5Checklist,
  liveBlockerCount,
  liveWarningCount,
  isEpisodeOverBudget,
  effectiveTargetDurationSec,
  effectiveActualDurationSec,
  onSetAssetFilter,
  onToggleSecondaryAssets,
  onToggleAssetSettings,
  onAddAsset,
  onUpdateAsset,
  onRemoveAsset,
  onUploadAssetRef,
  onResolveProjectImageAssetRef,
}: DramaAssetRegistryStepProps) {
  const t = useT();
  const refImageInput = useRef<HTMLInputElement>(null);
  const pendingRefAssetKey = useRef<string | null>(null);

  const renderAssetCard = (asset: DramaAssetSpec) => {
    const isSettingsOpen = expandedAssetKeys.has(asset.key);
    const linkedSubject = canvasSubjects.find(
      (s) => s.id === asset.existingSubjectItemId,
    );
    const isSubjectLocked = Boolean(
      linkedSubject &&
        (linkedSubject.locked || lockedNodeIds?.has(linkedSubject.id)),
    );
    const subjectInheritedVoice =
      linkedSubject?.data.subject?.defaultSpeechVoice?.voiceName;
    const subjectInheritedVoiceSelection =
      linkedSubject?.data.subject?.defaultSpeechVoice?.voiceSelection;
    const currentVoice = asset.defaultVoiceName ?? "";
    const isVoiceOverridingSubject = Boolean(
      linkedSubject &&
        currentVoice &&
        ((subjectInheritedVoice && currentVoice !== subjectInheritedVoice) ||
          (!subjectInheritedVoice && isSubjectLocked)),
    );
    const isCustomVoice =
      Boolean(currentVoice) && !allKnownVoiceIds.has(currentVoice);

    const stateEntries =
      asset.kind === "character"
        ? Object.entries(asset.stateOutfits ?? {})
        : asset.kind === "scene"
          ? Object.entries(asset.timeStates ?? {})
          : Object.entries(asset.stateVariants ?? {});

    return (
      <article
        key={asset.key}
        className="cw-drama-asset-card"
        data-asset-key={asset.key}
      >
        <div className="cw-drama-card-main">
          <div className="cw-drama-card-info">
            <div className="cw-drama-card-title-row">
              <span className="cw-drama-kind-tag">
                <CanvasIcon
                  name={
                    asset.kind === "character"
                      ? "subject"
                      : asset.kind === "scene"
                        ? "image"
                        : "product"
                  }
                  size={11}
                />
                {t(`drama.assets.kind.${asset.kind}` as MessageKey)}
              </span>
              <span className="cw-drama-l2-id-pill">@{asset.key}</span>
              <span className="cw-drama-l2-rev-pill">
                {t("drama.l2.revBadge", {
                  rev: asset.revision ?? 1,
                })}
              </span>
              <input
                className="cw-drama-card-name-input"
                aria-label={t("drama.assets.nameLabel")}
                value={asset.name}
                disabled={readOnly}
                placeholder={t(
                  `drama.assets.namePlaceholder.${asset.kind}` as MessageKey,
                )}
                onChange={(event) =>
                  onUpdateAsset(asset.key, { name: event.target.value })
                }
              />
            </div>

            <textarea
              rows={2}
              className="cw-drama-card-desc"
              aria-label={t("drama.assets.descLabel")}
              value={asset.anchor || asset.description}
              disabled={readOnly}
              placeholder={t(
                `drama.assets.descPlaceholder.${asset.kind}` as MessageKey,
              )}
              onChange={(event) =>
                onUpdateAsset(asset.key, {
                  description: event.target.value,
                  anchor: event.target.value,
                })
              }
            />

            {(asset.baseOutfit ||
              asset.spatialTopology ||
              stateEntries.length > 0) && (
              <div
                className="cw-drama-l2-state-strip"
                data-testid="drama-l2-states"
              >
                {asset.baseOutfit && (
                  <span className="cw-drama-l2-state-chip">
                    {asset.baseOutfit}
                  </span>
                )}
                {asset.spatialTopology && (
                  <span className="cw-drama-l2-state-chip">
                    {asset.spatialTopology}
                  </span>
                )}
                {stateEntries.map(([stKey, stVal]) => (
                  <span
                    key={stKey}
                    className="cw-drama-l2-state-chip is-variant"
                  >
                    <strong>{stKey}</strong>: {stVal}
                  </span>
                ))}
              </div>
            )}

            {asset.voicePrompt && (
              <div className="cw-drama-voice-profile">
                {t("drama.card.voiceShort", {
                  profile: asset.voicePrompt,
                })}
              </div>
            )}
            {isSubjectLocked && (
              <span className="cw-drama-voice-note">
                {t("drama.assets.subjectLockedBadge")}
              </span>
            )}
            {isVoiceOverridingSubject && (
              <span className="cw-drama-voice-note">
                {t("drama.assets.voiceOverrideBadge")}
              </span>
            )}
          </div>

          <div className="cw-drama-card-side">
            <div className="cw-drama-card-side-top">
              <button
                type="button"
                data-testid="drama-asset-settings-toggle"
                className={`cw-drama-card-gear-btn${isSettingsOpen ? " is-open" : ""}`}
                aria-expanded={isSettingsOpen}
                onClick={() => onToggleAssetSettings(asset.key)}
              >
                {t("drama.card.settingsToggle")} {isSettingsOpen ? "▴" : "▾"}
              </button>
              <button
                type="button"
                className="cw-drama-icon-btn"
                disabled={readOnly}
                aria-label={t("drama.assets.remove", {
                  name: asset.name || asset.key,
                })}
                onClick={() => onRemoveAsset(asset.key)}
              >
                <CanvasIcon name="close" size={12} />
              </button>
            </div>

            {asset.existingAsset ? (
              <div className="cw-drama-thumb-slot">
                <AssetThumbnail
                  projectId={projectId}
                  assetId={asset.existingAsset.assetId}
                  alt={asset.name || asset.key}
                />
                <button
                  type="button"
                  className="cw-drama-thumb-clear"
                  disabled={readOnly}
                  aria-label={t("drama.assets.clearRef")}
                  onClick={() =>
                    onUpdateAsset(asset.key, { existingAsset: null })
                  }
                >
                  <CanvasIcon name="close" size={10} />
                </button>
              </div>
            ) : (
              <button
                type="button"
                className="cw-drama-upload-mini"
                disabled={readOnly || uploadingRefKey === asset.key}
                onClick={() => {
                  pendingRefAssetKey.current = asset.key;
                  refImageInput.current?.click();
                }}
              >
                <CanvasIcon name="upload" size={13} />
                <span>
                  {uploadingRefKey === asset.key
                    ? t("drama.assets.uploadingRef")
                    : t("drama.assets.refImageLabel")}
                </span>
              </button>
            )}
          </div>
        </div>

        {isSettingsOpen && (
          <div className="cw-drama-card-settings">
            {asset.kind === "character" && (
              <div className="cw-drama-field">
                <label>{t("drama.l2.baseOutfitLabel")}</label>
                <input
                  disabled={readOnly}
                  value={asset.baseOutfit ?? ""}
                  onChange={(event) =>
                    onUpdateAsset(asset.key, {
                      baseOutfit: event.target.value,
                    })
                  }
                />
              </div>
            )}
            {asset.kind === "scene" && (
              <div className="cw-drama-field">
                <label>{t("drama.l2.spatialLabel")}</label>
                <input
                  disabled={readOnly}
                  value={asset.spatialTopology ?? ""}
                  onChange={(event) =>
                    onUpdateAsset(asset.key, {
                      spatialTopology: event.target.value,
                    })
                  }
                />
              </div>
            )}
            {asset.kind === "character" && (
              <div className="cw-drama-field">
                <label>{t("drama.assets.subjectLabel")}</label>
                <select
                  disabled={readOnly}
                  value={asset.existingSubjectItemId ?? ""}
                  onChange={(event) => {
                    const subjectId = event.target.value || null;
                    const chosen = canvasSubjects.find(
                      (s) => s.id === subjectId,
                    );
                    const inheritedVoice =
                      chosen?.data.subject?.defaultSpeechVoice?.voiceName;
                    const inheritedSelection =
                      chosen?.data.subject?.defaultSpeechVoice?.voiceSelection;
                    const subjectMainAssetId =
                      chosen?.data.subject?.main?.assetId;
                    onUpdateAsset(asset.key, {
                      existingSubjectItemId: subjectId,
                      ...(subjectMainAssetId &&
                      !asset.existingAsset &&
                      isValidUuid(subjectMainAssetId)
                        ? {
                            existingAsset:
                              onResolveProjectImageAssetRef(subjectMainAssetId),
                          }
                        : {}),
                      ...(inheritedVoice && !asset.defaultVoiceName
                        ? {
                            defaultVoiceName: inheritedVoice,
                            defaultVoiceSelection: inheritedSelection
                              ? {
                                  connectionId: inheritedSelection.connectionId,
                                  voiceId: inheritedSelection.voiceId,
                                  name: inheritedSelection.name,
                                  source: inheritedSelection.source,
                                  hasReferenceAudio:
                                    inheritedSelection.hasReferenceAudio,
                                  embeddingDim:
                                    inheritedSelection.embeddingDim ?? null,
                                  refText: inheritedSelection.refText ?? null,
                                }
                              : null,
                          }
                        : {}),
                    });
                  }}
                >
                  <option value="">{t("drama.assets.subjectNone")}</option>
                  {canvasSubjects.length > 0 && (
                    <optgroup label={t("drama.assets.subjectCanvasGroup")}>
                      {canvasSubjects.map((subj) => (
                        <option key={subj.id} value={subj.id}>
                          {subj.data.title}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
              </div>
            )}

            <div className="cw-drama-field">
              <label>{t("drama.assets.presetLabel")}</label>
              <select
                disabled={readOnly}
                value={asset.preset ?? "none"}
                onChange={(event) =>
                  onUpdateAsset(asset.key, {
                    preset: event.target.value as DramaAssetPreset,
                  })
                }
              >
                <option value="three-view">
                  {t("drama.assets.preset.three-view")}
                </option>
                <option value="four-view">
                  {t("drama.assets.preset.four-view")}
                </option>
                <option value="none">{t("drama.assets.preset.none")}</option>
              </select>
            </div>

            {projectImageAssets.length > 0 && (
              <div className="cw-drama-field">
                <label>{t("drama.assets.projectImages")}</label>
                <select
                  aria-label={t("drama.assets.projectImages")}
                  disabled={readOnly}
                  value={asset.existingAsset?.assetId ?? ""}
                  onChange={(event) =>
                    onUpdateAsset(asset.key, {
                      existingAsset: event.target.value
                        ? onResolveProjectImageAssetRef(event.target.value)
                        : null,
                    })
                  }
                >
                  <option value="">{t("drama.assets.projectImages")}</option>
                  {projectImageAssets.map((img) => (
                    <option key={img.id} value={img.id}>
                      {img.name}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {asset.kind === "character" && (
              <div className="cw-drama-field">
                <label>{t("drama.assets.voiceLabel")}</label>
                <select
                  aria-label={t("drama.assets.voiceLabel")}
                  disabled={readOnly}
                  value={isCustomVoice ? "__custom__" : currentVoice}
                  onChange={(event) => {
                    const val = event.target.value;
                    if (val === "__custom__") {
                      if (!isCustomVoice) {
                        onUpdateAsset(asset.key, {
                          defaultVoiceName: "custom_voice",
                          defaultVoiceSelection: null,
                        });
                      }
                    } else {
                      const matchedVoice = modelVoices.find(
                        (v) => v.voiceId === val,
                      );
                      const connectionId =
                        selectedSpeechModel?.inputRules.voiceLibrary
                          ?.connectionId;
                      const nextVoiceSelection: DramaVoiceSelection | null =
                        matchedVoice && connectionId
                          ? {
                              connectionId,
                              voiceId: matchedVoice.voiceId,
                              name: matchedVoice.name || matchedVoice.voiceId,
                              source: matchedVoice.source,
                              hasReferenceAudio:
                                matchedVoice.hasReferenceAudio,
                              embeddingDim: matchedVoice.embeddingDim ?? null,
                              refText: matchedVoice.refText ?? null,
                            }
                          : val &&
                              subjectInheritedVoiceSelection &&
                              val === subjectInheritedVoiceSelection.voiceId
                            ? {
                                connectionId:
                                  subjectInheritedVoiceSelection.connectionId,
                                voiceId: subjectInheritedVoiceSelection.voiceId,
                                name: subjectInheritedVoiceSelection.name,
                                source: subjectInheritedVoiceSelection.source,
                                hasReferenceAudio:
                                  subjectInheritedVoiceSelection.hasReferenceAudio,
                                embeddingDim:
                                  subjectInheritedVoiceSelection.embeddingDim ??
                                  null,
                                refText:
                                  subjectInheritedVoiceSelection.refText ??
                                  null,
                              }
                            : null;
                      onUpdateAsset(asset.key, {
                        defaultVoiceName: val || null,
                        defaultVoiceSelection: nextVoiceSelection,
                      });
                    }
                  }}
                >
                  <option value="">{t("drama.assets.voiceNone")}</option>
                  {knownVoiceOptions.modelVoices.length > 0 && (
                    <optgroup label={t("drama.assets.voiceGroupModel")}>
                      {knownVoiceOptions.modelVoices.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  <optgroup label={t("drama.assets.voiceGroupSeed")}>
                    {knownVoiceOptions.seedOptions.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label={t("drama.assets.voiceGroupOpenAI")}>
                    {knownVoiceOptions.openAiOptions.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </optgroup>
                  <option value="__custom__">
                    {t("drama.assets.voiceCustomOption")}
                  </option>
                </select>
                {isCustomVoice && (
                  <input
                    value={currentVoice}
                    disabled={readOnly}
                    placeholder={t("drama.assets.voiceCustomPlaceholder")}
                    onChange={(event) =>
                      onUpdateAsset(asset.key, {
                        defaultVoiceName: event.target.value || null,
                        defaultVoiceSelection: null,
                      })
                    }
                  />
                )}
                {subjectInheritedVoice &&
                  currentVoice === subjectInheritedVoice && (
                    <span className="cw-drama-voice-note">
                      {t("drama.assets.voiceInherited", {
                        voice: subjectInheritedVoice,
                      })}
                    </span>
                  )}
              </div>
            )}
          </div>
        )}
      </article>
    );
  };

  return (
    <>
      <div className="cw-drama-toolbar">
        <div className="cw-drama-toolbar-left">
          <div className="cw-drama-filter-tabs" role="tablist">
            {(
              [
                ["all", assets.length],
                ["character", characterAssets.length],
                ["scene", sceneAssets.length],
                ["prop", propAssets.length],
              ] as const
            ).map(([kind, count]) => (
              <button
                key={kind}
                type="button"
                role="tab"
                aria-selected={assetFilter === kind}
                className={`cw-drama-tab-btn${assetFilter === kind ? " is-active" : ""}`}
                onClick={() => onSetAssetFilter(kind)}
              >
                {t(`drama.assets.tab.${kind}` as MessageKey, { count })}
              </button>
            ))}
          </div>
          {breakdownBadgeText && (
            <span
              className={`cw-drama-breakdown-badge${isFullyQualityVerified ? " is-verified" : ""}`}
              role="status"
            >
              <CanvasIcon
                name={breakdownMeta?.engine === "llm" ? "sparkle" : "check"}
                size={12}
              />
              <span>{breakdownBadgeText}</span>
            </span>
          )}
        </div>

        <div className="cw-drama-toolbar-actions">
          {(["character", "scene", "prop"] as const).map((kind) => (
            <button
              key={kind}
              type="button"
              disabled={readOnly}
              onClick={() => onAddAsset(kind)}
            >
              <CanvasIcon name="plus" size={12} />
              {t(`drama.assets.kind.${kind}` as MessageKey)}
            </button>
          ))}
        </div>
      </div>

      <div
        className="cw-drama-verify-strip"
        data-testid="drama-step2-verify-strip"
      >
        <div className="cw-drama-verify-pills">
          <span
            className={`cw-drama-verify-chip${draftReadbackReport ? (draftReadbackReport.passed ? " is-pass" : " is-fail") : ""}`}
          >
            <CanvasIcon
              name={
                draftReadbackReport && !draftReadbackReport.passed
                  ? "close"
                  : "check"
              }
              size={11}
            />
            <span>
              {draftReadbackReport
                ? draftReadbackReport.passed
                  ? t("drama.verify.layer1Pass")
                  : t("drama.verify.layer1Fail", {
                      count: draftReadbackReport.discrepancies.length,
                    })
                : t("drama.verify.layer1Pending")}
            </span>
          </span>
          {effectiveL5Checklist && (
            <span
              className={`cw-drama-verify-chip${liveBlockerCount === 0 && !isEpisodeOverBudget && breakdownMeta?.harnessValidated !== false ? " is-pass" : " is-warn"}`}
            >
              <span>
                {liveBlockerCount === 0 &&
                liveWarningCount === 0 &&
                !isEpisodeOverBudget
                  ? effectiveTargetDurationSec <= 0
                    ? t("drama.verify.layer2PassNatural", {
                        actual: effectiveActualDurationSec,
                      })
                    : t("drama.verify.layer2Pass", {
                        actual: effectiveActualDurationSec,
                        target: effectiveTargetDurationSec,
                      })
                  : effectiveTargetDurationSec <= 0
                    ? t("drama.verify.layer2HoldNatural", {
                        blockers: liveBlockerCount,
                        warnings: liveWarningCount,
                        actual: effectiveActualDurationSec,
                      })
                    : t("drama.verify.layer2Hold", {
                        blockers: liveBlockerCount,
                        warnings: liveWarningCount,
                        actual: effectiveActualDurationSec,
                        target: effectiveTargetDurationSec,
                      })}
              </span>
            </span>
          )}
        </div>
        <p className="cw-drama-boundary-inline">
          <strong>{t("drama.verify.boundaryTitle")}: </strong>
          {t("drama.verify.boundaryBody")}
        </p>
      </div>

      <input
        ref={refImageInput}
        type="file"
        hidden
        accept="image/*,.heic,.heif"
        onChange={(event) => {
          const file = event.target.files?.[0];
          const targetKey = pendingRefAssetKey.current;
          event.target.value = "";
          pendingRefAssetKey.current = null;
          if (file && targetKey) onUploadAssetRef(targetKey, file);
        }}
      />

      {visibleAssets.length === 0 ? (
        <div className="cw-drama-empty">{t("drama.assets.empty")}</div>
      ) : assetFilter === "all" &&
        partitionedAssets.secondaryAssets.length > 0 &&
        partitionedAssets.coreAnchors.length > 0 ? (
        <div className="cw-drama-assets-partitioned">
          <div className="cw-drama-core-assets-head">
            <strong>
              {t("drama.assets.coreSectionTitle", {
                count: partitionedAssets.coreAnchors.length,
              })}
            </strong>
            <span>{t("drama.assets.coreSectionHint")}</span>
          </div>
          <div className="cw-drama-asset-grid">
            {partitionedAssets.coreAnchors.map(renderAssetCard)}
          </div>

          <div className="cw-drama-secondary-assets-box">
            <button
              type="button"
              className="cw-drama-secondary-toggle"
              data-testid="drama-secondary-assets-toggle"
              aria-expanded={showSecondaryAssets}
              onClick={onToggleSecondaryAssets}
            >
              <span>
                {t("drama.assets.secondarySectionToggle", {
                  count: partitionedAssets.secondaryAssets.length,
                })}
              </span>
              <span>{showSecondaryAssets ? "▴" : "▾"}</span>
            </button>
            {showSecondaryAssets && (
              <div className="cw-drama-asset-grid is-secondary">
                {partitionedAssets.secondaryAssets.map(renderAssetCard)}
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="cw-drama-asset-grid">
          {visibleAssets.map(renderAssetCard)}
        </div>
      )}
    </>
  );
}
