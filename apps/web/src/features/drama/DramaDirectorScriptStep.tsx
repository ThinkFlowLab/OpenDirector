import { useMemo } from "react";
import { modelLabel, type ModelConfig } from "../../backend/rules.ts";
import { useT } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import { buildConsistentShotText } from "./dramaApi.ts";
import { DramaInlineAssetText } from "./DramaBreakdownStage.tsx";
import {
  DRAMA_TARGET_DURATION_OPTIONS,
  isShotDurationConflict,
  MIN_SHOT_DURATION_MS,
  recommendedShotDurationMs,
} from "./dramaPresets.ts";
import type {
  DramaAnchorReconciliationReport,
  DramaArtifactReadbackReport,
  DramaAssetSpec,
  DramaBreakdownMeta,
  DramaClipPlan,
  DramaDialogueDeliveryMode,
  DramaL3Segment,
  DramaL5GateChecklist,
  DramaL5GateIssue,
  DramaScene,
  DramaShot,
  DramaStoryboard,
  DramaStoryboardBlastRadius,
  DramaStoryboardTrimProposal,
  DramaStyleSpec,
} from "./dramaTypes.ts";

export interface DramaDirectorScriptStepProps {
  readOnly: boolean;
  showVfxStage: boolean;
  storyboard: DramaStoryboard;
  style: DramaStyleSpec;
  assets: readonly DramaAssetSpec[];
  assetByKey: ReadonlyMap<string, DramaAssetSpec>;
  characterAssets: readonly DramaAssetSpec[];
  sceneAssets: readonly DramaAssetSpec[];
  propAssets: readonly DramaAssetSpec[];
  activeSceneTab: number | "all";
  totalShots: number;
  formattedTotalTimecode: string;
  breakdownBadgeText: string | null;
  isFullyQualityVerified: boolean;
  breakdownMeta: DramaBreakdownMeta | null;
  selectedLlmModel: ModelConfig | null;
  effectiveTargetDurationSec: number;
  effectiveActualDurationSec: number;
  effectiveConflictCount: number;
  hasScriptInput: boolean;
  liveBlockerCount: number;
  liveWarningCount: number;
  isEpisodeOverBudget: boolean;
  effectiveOverBudgetPct: number;
  effectiveExcessSec: number;
  liveSpokenFloorSec: number;
  formattedSpokenFloorTimecode: string;
  lastTightenedSec: number | null;
  liveTightenableTotalSavedSec: number;
  showL5Drawer: boolean;
  draftReadbackReport: DramaArtifactReadbackReport | null;
  liveLayer1SummaryText: string;
  effectiveTrimProposals: readonly DramaStoryboardTrimProposal[];
  showAllTrimProposals: boolean;
  filteredL5Items: readonly DramaL5GateIssue[];
  effectiveBlastRadius: DramaStoryboardBlastRadius | null;
  isScriptModifiedSinceBreakdown: boolean;
  hasMatchingUncertainPlace: boolean;
  previewExpiredBanner: boolean;
  clipPlans: readonly DramaClipPlan[];
  anchorReconciliation: DramaAnchorReconciliationReport | null | undefined;
  rebreakTargetSegId: string | null;
  rebreakNote: string;
  rebreakingSegId: string | null;
  expandedShotIds: ReadonlySet<string>;
  effectiveL5Checklist: DramaL5GateChecklist | null;
  onSetActiveSceneTab: (tab: number | "all") => void;
  onAdjustTargetDurationSec: (targetSec: number, notifyUser?: boolean) => void;
  onFixAllOverflows: () => void;
  onReanalyzeScript: () => void;
  onAddScene: () => void;
  onTightenAllSlack: () => void;
  onToggleL5Drawer: () => void;
  onToggleShowAllTrimProposals: () => void;
  onAdoptTrimProposal: (proposal: DramaStoryboardTrimProposal) => void;
  onRegisterUnregisteredL2Asset: (issue: DramaL5GateIssue) => void;
  onApplyL5DurationSuggestion: (issue: DramaL5GateIssue) => void;
  onUpdateScene: (
    sceneIndex: number,
    updater: (scene: DramaScene) => DramaScene,
  ) => void;
  onDeleteScene: (sceneIndex: number) => void;
  onAddShotToScene: (sceneIndex: number) => void;
  onDeleteShotFromScene: (sceneIndex: number, shotIndex: number) => void;
  onUpdateShot: (
    sceneIndex: number,
    shotIndex: number,
    patch: Partial<DramaShot>,
  ) => void;
  onToggleShotEditor: (shotUid: string) => void;
  onSetRebreakTargetSegId: (segId: string | null) => void;
  onSetRebreakNote: (note: string) => void;
  onRebreakSegment: (segment: DramaL3Segment) => void;
}

export function DramaDirectorScriptStep({
  readOnly,
  showVfxStage,
  storyboard,
  style,
  assets,
  assetByKey,
  characterAssets,
  sceneAssets,
  propAssets,
  activeSceneTab,
  totalShots,
  formattedTotalTimecode,
  breakdownBadgeText,
  isFullyQualityVerified,
  breakdownMeta,
  selectedLlmModel,
  effectiveTargetDurationSec,
  effectiveActualDurationSec,
  effectiveConflictCount,
  hasScriptInput,
  liveBlockerCount,
  liveWarningCount,
  isEpisodeOverBudget,
  effectiveOverBudgetPct,
  effectiveExcessSec,
  liveSpokenFloorSec,
  formattedSpokenFloorTimecode,
  lastTightenedSec,
  liveTightenableTotalSavedSec,
  showL5Drawer,
  draftReadbackReport,
  liveLayer1SummaryText,
  effectiveTrimProposals,
  showAllTrimProposals,
  filteredL5Items,
  effectiveBlastRadius,
  isScriptModifiedSinceBreakdown,
  hasMatchingUncertainPlace,
  previewExpiredBanner,
  clipPlans,
  anchorReconciliation,
  rebreakTargetSegId,
  rebreakNote,
  rebreakingSegId,
  expandedShotIds,
  onSetActiveSceneTab,
  onAdjustTargetDurationSec,
  onFixAllOverflows,
  onReanalyzeScript,
  onAddScene,
  onTightenAllSlack,
  onToggleL5Drawer,
  onToggleShowAllTrimProposals,
  onAdoptTrimProposal,
  onRegisterUnregisteredL2Asset,
  onApplyL5DurationSuggestion,
  onUpdateScene,
  onDeleteScene,
  onAddShotToScene,
  onDeleteShotFromScene,
  onUpdateShot,
  onToggleShotEditor,
  onSetRebreakTargetSegId,
  onSetRebreakNote,
  onRebreakSegment,
}: DramaDirectorScriptStepProps) {
  const t = useT();
  const missingAnchors = anchorReconciliation?.missingAnchors ?? [];
  const clipReferences = useMemo(() => {
    const byShot = new Map<string, { names: string[]; title: string }>();
    const assetName = (key: string) => assetByKey.get(key)?.name || key;
    for (const clip of clipPlans) {
      const names = clip.attachedReferenceKeys.map(assetName);
      const lines = [
        t("drama.step3.clipReferences", { names: names.join(", ") || "0" }),
      ];
      if (clip.droppedReferenceKeys.length) {
        lines.push(
          t("drama.step3.droppedReferences", {
            names: clip.droppedReferenceKeys.map(assetName).join(", "),
          }),
        );
      }
      const badge = { names, title: lines.join("\n") };
      for (const number of clip.subShotNumbers) {
        byShot.set(`${clip.sceneIndex}:${number}`, badge);
      }
    }
    return byShot;
  }, [clipPlans, assetByKey, t]);

  return (
    <>

      <div
        className="cw-drama-step3-row1"
        data-testid="drama-episode-timecode-bar"
      >
        <div
          className="cw-drama-scene-tabs"
          role="tablist"
          data-testid="drama-scene-tabs"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeSceneTab === "all"}
            className={`cw-drama-tab-btn${activeSceneTab === "all" ? " is-active" : ""}`}
            onClick={() => onSetActiveSceneTab("all")}
          >
            {t("drama.step3.allScenesPill", { count: totalShots })}
          </button>
          {storyboard.scenes.map((sc, scIdx) => {
            const cleanTitle = sc.title
              .replace(/^#+\s*/, "")
              .replace(
                /^(?:scene\s*\d+(?:-\d+)?|\u7b2c\s*[\d\u4e00-\u9fa5]+\s*\u573a|\u573a(?:\u666f)?\s*\d+(?:-\d+)?)\s*[:\uff1a\u00b7\-—]?\s*/iu,
                "",
              )
              .replace(
                /^(?:(?:\u65e5|\u591c|\u6668|\u660f|\u5185|\u5916|\u5185\u666f|\u5916\u666f|int\.?|ext\.?|day|night)\s*)+/iu,
                "",
              )
              .trim();
            const shortTitle = cleanTitle || sc.title;
            const scPrefix = sc.sceneId
              ? shortTitle.startsWith(sc.sceneId)
                ? shortTitle
                : `${sc.sceneId} ${shortTitle}`
              : shortTitle;
            return (
              <button
                key={sc.sceneId ?? scIdx}
                type="button"
                role="tab"
                title={sc.title}
                aria-selected={activeSceneTab === scIdx}
                className={`cw-drama-tab-btn${activeSceneTab === scIdx ? " is-active" : ""}`}
                onClick={() => onSetActiveSceneTab(scIdx)}
              >
                <span className="cw-drama-tab-label">{scPrefix}</span>
                <span>({sc.shots.length})</span>
              </button>
            );
          })}
        </div>

        <div className="cw-drama-step3-row1-right">
          <span className="cw-drama-episode-headline">
            {t("drama.step3.compactSummary", {
              shots: totalShots,
              timecode: formattedTotalTimecode,
            })}
          </span>
          {clipPlans.length > 0 && clipPlans.length < totalShots && (
            <span
              className="cw-drama-l2-rev-pill"
              data-testid="drama-clip-plan-badge"
            >
              {t("drama.step3.clipPlanBadge", {
                clips: clipPlans.length,
                shots: totalShots,
              })}
            </span>
          )}
          {breakdownBadgeText && (
            <span
              className={`cw-drama-breakdown-badge cw-drama-badge-compact${isFullyQualityVerified && !isEpisodeOverBudget ? " is-verified" : ""}`}
              role="status"
              title={breakdownBadgeText}
            >
              <CanvasIcon
                name={breakdownMeta?.engine === "llm" ? "sparkle" : "check"}
                size={11}
              />
              <span>
                {breakdownMeta?.modelName ||
                  (selectedLlmModel
                    ? modelLabel(selectedLlmModel)
                    : breakdownBadgeText)}
              </span>
            </span>
          )}
          <label className="cw-drama-target-select-wrap">
            <span>{t("drama.step3.targetLabel")}</span>
            <select
              className="cw-drama-target-select"
              data-testid="drama-adjust-target-duration"
              aria-label={t("drama.step3.targetLabel")}
              disabled={readOnly}
              value={String(effectiveTargetDurationSec)}
              onChange={(event) =>
                onAdjustTargetDurationSec(
                  Number.parseInt(event.target.value, 10) || 0,
                  true,
                )
              }
            >
              {DRAMA_TARGET_DURATION_OPTIONS.map((secOpt) => (
                <option key={secOpt} value={String(secOpt)}>
                  {secOpt <= 0
                    ? t("drama.step1.targetDurationNaturalLong")
                    : `${secOpt}s`}
                </option>
              ))}
            </select>
          </label>
          {effectiveConflictCount > 0 && (
            <button
              type="button"
              disabled={readOnly}
              onClick={onFixAllOverflows}
            >
              <CanvasIcon name="trim" size={12} />
              {t("drama.step3.fixOverflowShort", {
                count: effectiveConflictCount,
              })}
            </button>
          )}
          {hasScriptInput && (
            <button
              type="button"
              disabled={readOnly || showVfxStage}
              onClick={onReanalyzeScript}
            >
              <CanvasIcon name="sparkle" size={11} />
              {t("drama.step3.reanalyzeShort")}
            </button>
          )}
          <button type="button" disabled={readOnly} onClick={onAddScene}>
            <CanvasIcon name="plus" size={11} />
            {t("drama.step3.addSceneShort")}
          </button>
        </div>
      </div>

      <section
        className={`cw-drama-verify-compact${liveBlockerCount > 0 || draftReadbackReport?.passed === false ? " has-blocker" : isEpisodeOverBudget || liveWarningCount > 0 || breakdownMeta?.harnessValidated === false ? " is-attention" : " is-pass"}`}
        data-testid="drama-two-layer-verification"
      >
        <div className="cw-drama-verify-compact-bar">
          <div className="cw-drama-verify-compact-left">
            <span className="cw-drama-verify-icon" aria-hidden="true">
              <CanvasIcon
                name={
                  liveBlockerCount > 0 || draftReadbackReport?.passed === false
                    ? "close"
                    : "check"
                }
                size={12}
              />
            </span>

            {draftReadbackReport && !draftReadbackReport.passed ? (
              <strong className="cw-drama-verify-headline is-danger">
                {t("drama.verify.layer1Fail", {
                  count: draftReadbackReport.discrepancies.length,
                })}
              </strong>
            ) : liveBlockerCount > 0 ? (
              <strong className="cw-drama-verify-headline is-danger">
                {t("drama.verify.barHoldIssues", {
                  blockers: liveBlockerCount,
                  warnings: liveWarningCount,
                })}
              </strong>
            ) : isEpisodeOverBudget ? (
              <span className="cw-drama-verify-headline">
                <strong>
                  {t("drama.verify.barOverBudget", {
                    actual: formattedTotalTimecode,
                    target: effectiveTargetDurationSec,
                  })}
                </strong>
                {liveSpokenFloorSec > effectiveTargetDurationSec &&
                  effectiveTargetDurationSec > 0 && (
                    <span className="cw-drama-verify-subnote">
                      {" · "}
                      {t("drama.verify.barSpokenFloor", {
                        floor: formattedSpokenFloorTimecode,
                      })}
                    </span>
                  )}
              </span>
            ) : breakdownMeta?.engine === "llm" &&
              !breakdownMeta.harnessValidated ? (
              <span className="cw-drama-verify-headline">
                {t("drama.verify.barHoldWarningsOnly", {
                  warnings: Math.max(1, liveWarningCount),
                })}
              </span>
            ) : liveWarningCount > 0 ? (
              <span className="cw-drama-verify-headline">
                {t("drama.verify.barHoldWarningsOnly", {
                  warnings: liveWarningCount,
                })}
              </span>
            ) : (
              <span className="cw-drama-verify-headline">
                {t("drama.verify.barPass")}
              </span>
            )}

            {lastTightenedSec !== null && lastTightenedSec > 0 && (
              <span
                className="cw-drama-tightened-pill"
                data-testid="drama-tightened-feedback"
              >
                <CanvasIcon name="check" size={10} />
                <span>
                  {t("drama.verify.tightenedBadge", {
                    seconds: lastTightenedSec,
                  })}
                </span>
              </span>
            )}
          </div>

          <div className="cw-drama-verify-compact-actions">
            {liveTightenableTotalSavedSec >= 1.5 &&
              (isEpisodeOverBudget || liveWarningCount > 0) && (
                <button
                  type="button"
                  className="cw-domain-primary cw-drama-bar-cta"
                  data-testid="drama-tighten-all-btn"
                  disabled={readOnly}
                  onClick={onTightenAllSlack}
                >
                  <CanvasIcon name="trim" size={11} />
                  <span>
                    {t("drama.verify.tightenAllBtn", {
                      seconds: liveTightenableTotalSavedSec,
                    })}
                  </span>
                </button>
              )}

            {isEpisodeOverBudget && (
              <button
                type="button"
                className="cw-drama-bar-btn"
                data-testid="drama-set-natural-duration-btn"
                disabled={readOnly}
                onClick={() => onAdjustTargetDurationSec(0, true)}
              >
                <span>{t("drama.verify.setNaturalBtn")}</span>
              </button>
            )}

            <button
              type="button"
              className="cw-drama-advanced-toggle cw-drama-details-toggle"
              data-testid="drama-verify-details-toggle"
              aria-expanded={showL5Drawer}
              onClick={onToggleL5Drawer}
            >
              <span>{t("drama.verify.detailsToggle")}</span>
              <span>{showL5Drawer ? "▴" : "▾"}</span>
            </button>
          </div>
        </div>

        {showL5Drawer && (
          <div className="cw-drama-verify-drawer" data-testid="drama-l5-checklist">
            <div
              className={`cw-drama-layer1-bar${draftReadbackReport ? (draftReadbackReport.passed ? " is-pass" : " is-fail") : ""}`}
              data-testid="drama-layer1-readback"
            >
              <div className="cw-drama-layer1-head">
                <span className="cw-drama-layer-badge">
                  <CanvasIcon
                    name={
                      draftReadbackReport && !draftReadbackReport.passed
                        ? "close"
                        : "check"
                    }
                    size={11}
                  />
                  <strong>
                    {draftReadbackReport
                      ? draftReadbackReport.passed
                        ? t("drama.verify.layer1Pass")
                        : t("drama.verify.layer1Fail", {
                            count: draftReadbackReport.discrepancies.length,
                          })
                      : t("drama.verify.layer1Pending")}
                  </strong>
                </span>
                <span className="cw-drama-layer1-summary">
                  {liveLayer1SummaryText}
                </span>
              </div>
              {draftReadbackReport &&
                !draftReadbackReport.passed &&
                draftReadbackReport.discrepancies.length > 0 && (
                  <ul className="cw-drama-readback-issues">
                    {draftReadbackReport.discrepancies.map((d, idx) => (
                      <li key={`${d.code}_${idx}`}>{d.message}</li>
                    ))}
                  </ul>
                )}
            </div>

            {breakdownMeta?.engine === "llm" &&
              !breakdownMeta.harnessValidated && (
                <div
                  className="cw-drama-unverified-notice"
                  data-testid="drama-unverified-draft-notice"
                  role="status"
                >
                  <strong>{t("drama.verify.unverifiedNotice")}</strong>
                  {(breakdownMeta.notes ?? []).map((note, idx) => (
                    <span key={idx}>{note}</span>
                  ))}
                </div>
              )}

            {isEpisodeOverBudget && (
              <div
                className="cw-drama-trim-box"
                data-testid="drama-trim-proposals"
              >
                <div className="cw-drama-trim-heading">
                  {t("drama.verify.overBudgetHeading", {
                    pct: effectiveOverBudgetPct,
                    actual: effectiveActualDurationSec,
                    target: effectiveTargetDurationSec,
                    excess: effectiveExcessSec,
                  })}
                </div>
                {effectiveTrimProposals.length > 0 && (
                  <div className="cw-drama-trim-list">
                    {(showAllTrimProposals
                      ? effectiveTrimProposals
                      : effectiveTrimProposals.slice(0, 4)
                    ).map((proposal) => (
                      <div
                        key={proposal.id}
                        className="cw-drama-trim-card"
                        data-proposal-id={proposal.id}
                      >
                        <div className="cw-drama-trim-card-main">
                          <div className="cw-drama-trim-tags">
                            <span className="cw-drama-trim-action-tag">
                              {t(
                                `drama.verify.trimAction.${proposal.action}` as MessageKey,
                              )}
                            </span>
                            <span className="cw-drama-shot-num">
                              {t("drama.verify.trimShotsLabel", {
                                shots: proposal.shotNumbers.join(" + "),
                              })}
                            </span>
                            <span className="cw-drama-trim-save-pill">
                              {t("drama.verify.trimSavedPill", {
                                seconds: proposal.savedSec,
                              })}
                            </span>
                          </div>
                          <p className="cw-drama-trim-reason">
                            {proposal.reason}
                          </p>
                          <small className="cw-drama-trim-impact">
                            {proposal.narrativeImpact}
                          </small>
                        </div>
                        <button
                          type="button"
                          className="cw-domain-primary cw-drama-adopt-trim-btn"
                          data-testid="drama-adopt-trim-btn"
                          disabled={readOnly}
                          onClick={() => onAdoptTrimProposal(proposal)}
                        >
                          <CanvasIcon name="trim" size={12} />
                          <span>{t("drama.verify.adoptTrimBtn")}</span>
                        </button>
                      </div>
                    ))}
                    {effectiveTrimProposals.length > 4 && (
                      <button
                        type="button"
                        className="cw-drama-advanced-toggle"
                        onClick={onToggleShowAllTrimProposals}
                      >
                        <span>
                          {showAllTrimProposals
                            ? "▴"
                            : `+${effectiveTrimProposals.length - 4}`}
                        </span>
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}

            {filteredL5Items.length > 0 && (
              <div className="cw-drama-l5-list">
                {filteredL5Items.map((issue) => {
                  const unregName =
                    issue.code === "l2_unregistered_asset_ref"
                      ? String(
                          issue.actionParams?.name ??
                            issue.actionParams?.assetName ??
                            issue.assetKey ??
                            "",
                        ).trim()
                      : "";
                  const unregShotCount = Array.isArray(
                    issue.actionParams?.shotIds,
                  )
                    ? issue.actionParams.shotIds.length
                    : 1;
                  const rawRecMs =
                    typeof issue.actionParams?.recommendedDurationMs ===
                    "number"
                      ? issue.actionParams.recommendedDurationMs
                      : null;
                  const recSec =
                    rawRecMs !== null
                      ? Math.round(rawRecMs / 100) / 10
                      : typeof issue.actionParams?.recommendedSec === "number"
                        ? issue.actionParams.recommendedSec
                        : null;
                  return (
                    <div
                      key={issue.id}
                      className={`cw-drama-l5-row${issue.severity === "blocker" ? " is-blocker" : ""}`}
                      data-l5-code={issue.code}
                    >
                      <div className="cw-drama-l5-row-main">
                        {issue.auditPass && (
                          <span className="cw-drama-l2-rev-pill">
                            {t(
                              `drama.l5.pass.${issue.auditPass}` as MessageKey,
                            )}
                          </span>
                        )}
                        <span className="cw-drama-l5-chain">
                          {t(`drama.l5.chain.${issue.chain}` as MessageKey)}
                        </span>
                        {issue.shotId && (
                          <span className="cw-drama-shot-num">
                            {issue.shotId}
                          </span>
                        )}
                        <span className="cw-drama-l5-msg">{issue.message}</span>
                      </div>
                      <div className="cw-drama-l5-row-actions">
                        {unregName && (
                          <button
                            type="button"
                            className="cw-domain-primary"
                            data-testid="drama-l5-register-asset-btn"
                            disabled={readOnly}
                            onClick={() => onRegisterUnregisteredL2Asset(issue)}
                          >
                            <CanvasIcon name="plus" size={11} />
                            {t("drama.l5.registerAssetBtn", {
                              name: unregName,
                              count: unregShotCount,
                            })}
                          </button>
                        )}
                        {recSec !== null && issue.shotId && (
                          <button
                            type="button"
                            disabled={readOnly}
                            onClick={() => onApplyL5DurationSuggestion(issue)}
                          >
                            {t("drama.l5.applyDurationBtn", {
                              seconds: recSec,
                            })}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <div
              className="cw-drama-boundary-card"
              data-testid="drama-human-ai-boundary"
            >
              <span className="cw-drama-boundary-tag">
                {t("drama.verify.boundaryTitle")}
              </span>
              <p>{t("drama.verify.boundaryBody")}</p>
            </div>
          </div>
        )}
      </section>

      {missingAnchors.length > 0 && (
        <div
          className="cw-drama-banner"
          data-testid="drama-missing-anchors-banner"
          role="status"
        >
          <span>
            {t("drama.step3.missingAnchorsNotice", {
              count: missingAnchors.length,
              names: missingAnchors
                .slice(0, 5)
                .map((m) => m.assetName || m.name || m.assetKey)
                .join(", "),
            })}
          </span>
        </div>
      )}

      {effectiveBlastRadius && effectiveBlastRadius.staleShotCount > 0 && (
        <div
          className="cw-drama-banner"
          data-testid="drama-blast-radius"
          role="status"
        >
          <span>
            {t("drama.blast.banner", {
              assets:
                effectiveBlastRadius.affectedAssetKeys.join(", ") || "@L2",
              count: effectiveBlastRadius.staleShotCount,
            })}
          </span>
        </div>
      )}

      {isScriptModifiedSinceBreakdown && (
        <div className="cw-drama-banner is-danger" role="alert">
          <span>{t("drama.import.scriptModifiedNotice")}</span>
          <button
            type="button"
            className="cw-domain-primary"
            disabled={readOnly || showVfxStage || !hasScriptInput}
            onClick={onReanalyzeScript}
          >
            <CanvasIcon name="sparkle" size={13} />
            {t("drama.import.reanalyzeNow")}
          </button>
        </div>
      )}

      {hasMatchingUncertainPlace && (
        <div className="cw-drama-banner is-danger" role="status">
          <span>{t("drama.gate.placeUncertainNotice")}</span>
        </div>
      )}

      {previewExpiredBanner && (
        <div className="cw-drama-banner is-danger" role="alert">
          <span>{t("drama.gate.previewExpiredNotice")}</span>
        </div>
      )}

      {storyboard.scenes.length === 0 ? (
        <div className="cw-drama-empty">{t("drama.shots.empty")}</div>
      ) : (
        storyboard.scenes.map((scene, sceneIndex) => {
          if (activeSceneTab !== "all" && activeSceneTab !== sceneIndex) {
            return null;
          }
          const sceneL3Map = new Map(
            (storyboard.l3Segments ?? []).map((seg) => [seg.id, seg]),
          );
          const shotGroups: Array<{
            segment: DramaL3Segment | null;
            items: Array<{ shot: DramaShot; shotIndex: number }>;
          }> = [];
          scene.shots.forEach((shot, shotIndex) => {
            const matchedSeg = shot.segmentId
              ? (sceneL3Map.get(shot.segmentId) ?? null)
              : null;
            const lastGrp = shotGroups.at(-1);
            if (
              lastGrp &&
              (lastGrp.segment?.id ?? null) === (matchedSeg?.id ?? null)
            ) {
              lastGrp.items.push({ shot, shotIndex });
            } else {
              shotGroups.push({
                segment: matchedSeg,
                items: [{ shot, shotIndex }],
              });
            }
          });

          return (
            <section
              key={scene.sceneId ?? sceneIndex}
              className="cw-drama-scene-block"
            >
              <div className="cw-drama-scene-header">
                <div className="cw-drama-scene-title-wrap">
                  {scene.sceneId && (
                    <span className="cw-drama-l2-id-pill">{scene.sceneId}</span>
                  )}
                  <input
                    className="cw-drama-scene-title-input"
                    value={scene.title}
                    disabled={readOnly}
                    placeholder={t("drama.shots.sceneTitlePlaceholder")}
                    onChange={(event) =>
                      onUpdateScene(sceneIndex, (sc) => ({
                        ...sc,
                        title: event.target.value,
                      }))
                    }
                  />
                </div>
                <div className="cw-drama-toolbar-actions">
                  <button
                    type="button"
                    disabled={readOnly}
                    onClick={() => onAddShotToScene(sceneIndex)}
                  >
                    <CanvasIcon name="plus" size={12} />
                    {t("drama.shots.addShot")}
                  </button>
                  <button
                    type="button"
                    className="cw-drama-icon-btn"
                    disabled={readOnly}
                    aria-label={t("drama.shots.deleteScene")}
                    onClick={() => onDeleteScene(sceneIndex)}
                  >
                    <CanvasIcon name="close" size={12} />
                  </button>
                </div>
              </div>

              <div
                className="cw-drama-10col-wrap"
                data-testid="drama-10col-table"
              >
                <div className="cw-drama-10col-head" aria-hidden="true">
                  <span>{t("drama.table.col.shot")}</span>
                  <span>{t("drama.table.col.start")}</span>
                  <span>{t("drama.table.col.dur")}</span>
                  <span>{t("drama.table.col.framing")}</span>
                  <span>{t("drama.table.col.move")}</span>
                  <span>{t("drama.table.col.firstFrame")}</span>
                  <span>{t("drama.table.col.action")}</span>
                  <span>{t("drama.table.col.dialogue")}</span>
                  <span>{t("drama.table.col.sound")}</span>
                  <span>{t("drama.table.col.overlay")}</span>
                  <span>{t("drama.table.col.actions")}</span>
                </div>

                {shotGroups.map((group, grpIdx) => {
                  const seg = group.segment;
                  const segActualSec =
                    Math.round(
                      group.items.reduce(
                        (sum, entry) => sum + entry.shot.durationMs,
                        0,
                      ) / 100,
                    ) / 10;
                  const isRebreakOpen =
                    Boolean(seg) && rebreakTargetSegId === seg?.id;
                  const isRebreakingThis =
                    Boolean(seg) && rebreakingSegId === seg?.id;

                  return (
                    <div
                      key={seg?.id ?? `grp_${grpIdx}`}
                      className="cw-drama-seg-group"
                    >
                      {seg && (
                        <div
                          className="cw-drama-l3-header"
                          data-testid="drama-l3-segment-header"
                        >
                          <div className="cw-drama-l3-left">
                            <span className="cw-drama-l3-fn">
                              {seg.function}
                            </span>
                            <strong className="cw-drama-l3-event">
                              {seg.event}
                            </strong>
                            {seg.emotionCurve && (
                              <span className="cw-drama-l3-curve">
                                {seg.emotionCurve}
                              </span>
                            )}
                          </div>
                          <div className="cw-drama-l3-right">
                            <span className="cw-drama-l3-budget">
                              {t("drama.l3.budgetMeta", {
                                budget: seg.budgetSec,
                                actual: segActualSec,
                                shots: group.items.length,
                              })}
                            </span>
                            <button
                              type="button"
                              data-testid="drama-rebreak-segment-btn"
                              disabled={readOnly || Boolean(rebreakingSegId)}
                              onClick={() => {
                                if (isRebreakOpen) {
                                  onSetRebreakTargetSegId(null);
                                } else {
                                  onSetRebreakTargetSegId(seg.id);
                                  onSetRebreakNote("");
                                }
                              }}
                            >
                              <CanvasIcon name="sparkle" size={11} />
                              {isRebreakingThis
                                ? t("drama.l3.rebreaking")
                                : t("drama.l3.rebreakBtn")}
                            </button>
                          </div>
                        </div>
                      )}

                      {seg && isRebreakOpen && (
                        <div className="cw-drama-rebreak-bar">
                          <input
                            value={rebreakNote}
                            disabled={readOnly || isRebreakingThis}
                            placeholder={t("drama.l3.rebreakNotePlaceholder")}
                            onChange={(event) =>
                              onSetRebreakNote(event.target.value)
                            }
                          />
                          <button
                            type="button"
                            className="cw-domain-primary"
                            data-testid="drama-rebreak-confirm-btn"
                            disabled={readOnly || isRebreakingThis}
                            onClick={() => onRebreakSegment(seg)}
                          >
                            {isRebreakingThis
                              ? t("drama.l3.rebreaking")
                              : t("drama.l3.rebreakConfirm")}
                          </button>
                        </div>
                      )}

                      <div className="cw-drama-shot-list">
                        {group.items.map(({ shot, shotIndex }) => {
                          const shotUid =
                            shot.shotKey ?? `${sceneIndex}-${shotIndex}`;
                          const isEditing = expandedShotIds.has(shotUid);
                          const conflict = isShotDurationConflict(shot);
                          const suggestedMs = recommendedShotDurationMs(shot);
                          const currentSec =
                            Math.round(shot.durationMs / 100) / 10;
                          const suggestedSec =
                            Math.round(suggestedMs / 100) / 10;
                          const clipSec = Math.round(
                            (shot.compileClipDurationMs ??
                              Math.max(4000, shot.durationMs)) / 1000,
                          );
                          const minModelClipMs = storyboard.l1Constitution
                            ?.minClipDurationSec
                            ? storyboard.l1Constitution.minClipDurationSec *
                              1000
                            : (style.minClipDurationMs ?? 4000);
                          const isFastCutTrim =
                            shot.durationMs < minModelClipMs;
                          const speakerName =
                            shot.dialogueSpec?.speakerLabel ||
                            (shot.speakerKey
                              ? assetByKey.get(shot.speakerKey)?.name ||
                                shot.speakerKey
                              : "");
                          const firstFrameDisplay =
                            shot.firstFrame?.trim() ||
                            shot.visualPrompt?.trim() ||
                            shot.text
                              ?.split(/\r?\n/)
                              .find((ln) => ln.trim()) ||
                            "";
                          const actionDisplay =
                            shot.actionAndLanding?.trim() ||
                            (shot.motionPrompt?.trim() &&
                            shot.motionPrompt.trim() !== firstFrameDisplay
                              ? shot.motionPrompt.trim()
                              : "");
                          const soundDisplay =
                            shot.soundAndEdit?.trim() ||
                            shot.soundCue?.trim() ||
                            "";
                          const overlayDisplay =
                            shot.overlayText?.trim() ||
                            shot.screenText?.trim() ||
                            "";
                          const deliveryMode: DramaDialogueDeliveryMode =
                            shot.dialogueSpec?.deliveryMode ?? "on_screen";
                          const clip = clipReferences.get(
                            `${sceneIndex + 1}:${shot.number}`,
                          );
                          const linkedTagNames = clip?.names ?? [
                            ...(shot.sceneKey ? [shot.sceneKey] : []),
                            ...(shot.characterKeys ?? []),
                            ...(shot.propKeys ?? []),
                          ].map((key) => assetByKey.get(key)?.name || key);

                          return (
                            <div
                              key={shotUid}
                              className={`cw-drama-shot-card cw-drama-10col-card${conflict ? " is-conflict" : ""}`}
                              data-shot-conflict={conflict || undefined}
                              data-shot-number={shot.number}
                            >
                              <div className="cw-drama-10col-row">

                                <div className="cw-10c-cell is-num">
                                  <span className="cw-drama-shot-num">
                                    {shot.number}
                                  </span>
                                </div>

                                <div
                                  className="cw-10c-cell is-tc"
                                  data-testid="drama-shot-timecode"
                                >
                                  {shot.startTimecode ?? "00:00"}
                                </div>

                                <div className="cw-10c-cell is-dur">
                                  <div className="cw-10c-dur-inline">
                                    <input
                                      type="number"
                                      min={0.5}
                                      max={30}
                                      step={0.5}
                                      data-testid="drama-inline-duration-input"
                                      aria-label={`${shot.number} ${t("drama.table.col.dur")}`}
                                      className={`cw-10c-dur-input${conflict ? " is-conflict" : ""}`}
                                      value={currentSec}
                                      disabled={readOnly}
                                      onChange={(event) => {
                                        const parsed = Number.parseFloat(
                                          event.target.value,
                                        );
                                        if (
                                          Number.isFinite(parsed) &&
                                          parsed > 0
                                        ) {
                                          onUpdateShot(sceneIndex, shotIndex, {
                                            durationMs: Math.max(
                                              MIN_SHOT_DURATION_MS,
                                              Math.round(parsed * 1000),
                                            ),
                                          });
                                        }
                                      }}
                                    />
                                    <span className="cw-10c-unit">s</span>
                                  </div>
                                  {isFastCutTrim && (
                                    <span className="cw-10c-fastcut">
                                      {t("drama.table.fastCutTrimTag", {
                                        clipSec,
                                        editSec: currentSec,
                                      })}
                                    </span>
                                  )}
                                  {conflict && (
                                    <button
                                      type="button"
                                      className="cw-drama-extend-mini"
                                      disabled={readOnly}
                                      onClick={() =>
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          durationMs: suggestedMs,
                                        })
                                      }
                                    >
                                      {t("drama.shots.extendOneButton", {
                                        seconds: suggestedSec,
                                      })}
                                    </button>
                                  )}
                                </div>

                                <div className="cw-10c-cell">
                                  {shot.shotSizeAndAngle || "—"}
                                </div>

                                <div className="cw-10c-cell">
                                  {shot.cameraMove || "—"}
                                </div>

                                <div className="cw-10c-cell is-prose">
                                  {firstFrameDisplay ? (
                                    <DramaInlineAssetText
                                      text={firstFrameDisplay}
                                      assets={assets}
                                    />
                                  ) : (
                                    t("drama.shotlist.emptyVisual")
                                  )}
                                </div>

                                <div className="cw-10c-cell is-prose">
                                  {actionDisplay ? (
                                    <DramaInlineAssetText
                                      text={actionDisplay}
                                      assets={assets}
                                    />
                                  ) : (
                                    "—"
                                  )}
                                </div>

                                <div className="cw-10c-cell is-prose">
                                  {shot.dialogue?.trim() ? (
                                    <div className="cw-10c-dlg">
                                      <div className="cw-10c-dlg-head">
                                        {speakerName && (
                                          <strong>{speakerName}</strong>
                                        )}
                                        {deliveryMode !== "on_screen" && (
                                          <span className="cw-shot-tag">
                                            {t(
                                              `drama.table.delivery.${deliveryMode}` as MessageKey,
                                            )}
                                          </span>
                                        )}
                                        {shot.dialogueSpec?.isContinuation && (
                                          <span className="cw-shot-tag">
                                            {t("drama.table.continuationTag")}
                                          </span>
                                        )}
                                      </div>
                                      <span>“{shot.dialogue}”</span>
                                    </div>
                                  ) : (
                                    "—"
                                  )}
                                </div>

                                <div className="cw-10c-cell">
                                  {soundDisplay || "—"}
                                </div>

                                <div className="cw-10c-cell">
                                  {shot.overlayContinueFromPrev ? (
                                    <span className="cw-10c-overlay-cont">
                                      {t("drama.table.continueOverlayBadge")}
                                    </span>
                                  ) : overlayDisplay ? (
                                    <span>{overlayDisplay}</span>
                                  ) : (
                                    "—"
                                  )}
                                </div>

                                <div className="cw-10c-cell is-actions">
                                  {(clip || linkedTagNames.length > 0) && (
                                    <span
                                      className="cw-drama-cast-micro"
                                      title={
                                        clip?.title ?? linkedTagNames.join(", ")
                                      }
                                    >
                                      {linkedTagNames[0] ?? "0"}
                                      {linkedTagNames.length > 1
                                        ? ` +${linkedTagNames.length - 1}`
                                        : ""}
                                    </span>
                                  )}
                                  <button
                                    type="button"
                                    data-testid="drama-shot-edit-toggle"
                                    aria-expanded={isEditing}
                                    onClick={() => onToggleShotEditor(shotUid)}
                                  >
                                    {isEditing
                                      ? t("drama.shotlist.doneBtn")
                                      : t("drama.shotlist.editBtn")}
                                  </button>
                                  <button
                                    type="button"
                                    className="cw-drama-icon-btn"
                                    disabled={readOnly}
                                    aria-label={t("drama.shots.deleteShot", {
                                      number: shot.number,
                                    })}
                                    onClick={() =>
                                      onDeleteShotFromScene(
                                        sceneIndex,
                                        shotIndex,
                                      )
                                    }
                                  >
                                    <CanvasIcon name="close" size={12} />
                                  </button>
                                </div>
                              </div>

                              {isEditing && (
                                <div className="cw-drama-shot-editor">
                                  <div className="cw-drama-shot-col">
                                    <input
                                      aria-label={t("drama.shots.col.number")}
                                      key={shot.number}
                                      defaultValue={shot.number}
                                      disabled={
                                        readOnly ||
                                        Boolean(storyboard.idsFrozen)
                                      }
                                      onBlur={(event) => {
                                        const number =
                                          event.currentTarget.value.trim();
                                        event.currentTarget.value =
                                          number || shot.number;
                                        if (number && number !== shot.number) {
                                          onUpdateShot(sceneIndex, shotIndex, {
                                            number,
                                          });
                                        }
                                      }}
                                    />
                                    <div className="cw-drama-duration-box">
                                      <input
                                        type="number"
                                        min={0.5}
                                        max={60}
                                        step={0.5}
                                        aria-label={t(
                                          "drama.shots.durationUnit",
                                        )}
                                        value={currentSec}
                                        disabled={readOnly}
                                        onChange={(event) => {
                                          const parsed = Number.parseFloat(
                                            event.target.value,
                                          );
                                          if (
                                            Number.isFinite(parsed) &&
                                            parsed > 0
                                          ) {
                                            onUpdateShot(
                                              sceneIndex,
                                              shotIndex,
                                              {
                                                durationMs: Math.max(
                                                  MIN_SHOT_DURATION_MS,
                                                  Math.round(parsed * 1000),
                                                ),
                                              },
                                            );
                                          }
                                        }}
                                      />
                                      <span>
                                        {t("drama.shots.durationUnit")}
                                      </span>
                                    </div>
                                    <input
                                      aria-label={t("drama.table.col.framing")}
                                      value={shot.shotSizeAndAngle ?? ""}
                                      disabled={readOnly}
                                      placeholder={t("drama.table.col.framing")}
                                      onChange={(event) =>
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          shotSizeAndAngle:
                                            event.target.value || null,
                                        })
                                      }
                                    />
                                    <input
                                      aria-label={t("drama.table.col.move")}
                                      value={shot.cameraMove ?? ""}
                                      disabled={readOnly}
                                      placeholder={t("drama.table.col.move")}
                                      onChange={(event) =>
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          cameraMove:
                                            event.target.value || null,
                                        })
                                      }
                                    />
                                  </div>

                                  <div className="cw-drama-shot-col">
                                    <textarea
                                      rows={2}
                                      aria-label={t("drama.shots.visualLabel")}
                                      value={
                                        shot.firstFrame ??
                                        shot.visualPrompt ??
                                        ""
                                      }
                                      disabled={readOnly}
                                      placeholder={t(
                                        "drama.shots.visualPlaceholder",
                                      )}
                                      onChange={(event) => {
                                        const nextVisual = event.target.value;
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          firstFrame: nextVisual,
                                          visualPrompt: nextVisual,
                                          text: buildConsistentShotText(
                                            {
                                              ...shot,
                                              visualPrompt: nextVisual,
                                              text: "",
                                            },
                                            assets,
                                          ),
                                        });
                                      }}
                                    />
                                    <textarea
                                      rows={2}
                                      aria-label={t("drama.shots.motionLabel")}
                                      value={
                                        shot.actionAndLanding ??
                                        shot.motionPrompt ??
                                        ""
                                      }
                                      disabled={readOnly}
                                      placeholder={t(
                                        "drama.shots.motionPlaceholder",
                                      )}
                                      onChange={(event) => {
                                        const nextAct =
                                          event.target.value || null;
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          actionAndLanding: nextAct,
                                          motionPrompt: nextAct,
                                        });
                                      }}
                                    />
                                  </div>

                                  <div className="cw-drama-shot-col">
                                    <div className="cw-10c-dlg-selects">
                                      <select
                                        aria-label={t(
                                          "drama.shots.col.dialogue",
                                        )}
                                        disabled={readOnly}
                                        value={shot.speakerKey ?? ""}
                                        onChange={(event) => {
                                          const nextSpeaker =
                                            event.target.value || null;
                                          const nextChars = nextSpeaker
                                            ? [
                                                ...new Set([
                                                  ...(shot.characterKeys ?? []),
                                                  nextSpeaker,
                                                ]),
                                              ]
                                            : shot.characterKeys;
                                          onUpdateShot(sceneIndex, shotIndex, {
                                            speakerKey: nextSpeaker,
                                            characterKeys: nextChars,
                                            dialogueSpec: shot.dialogueSpec
                                              ? {
                                                  ...shot.dialogueSpec,
                                                  speakerRef: nextSpeaker
                                                    ? `@${nextSpeaker}`
                                                    : null,
                                                  speakerLabel: nextSpeaker
                                                    ? assetByKey.get(nextSpeaker)?.name
                                                    : null,
                                                  rawCell: null,
                                                }
                                              : undefined,
                                            text: buildConsistentShotText(
                                              {
                                                ...shot,
                                                speakerKey: nextSpeaker,
                                              },
                                              assets,
                                            ),
                                          });
                                        }}
                                      >
                                        <option value="">
                                          {t("drama.shots.speakerNone")}
                                        </option>
                                        {characterAssets.map((c) => (
                                          <option key={c.key} value={c.key}>
                                            {c.name || c.key}
                                          </option>
                                        ))}
                                      </select>
                                      <select
                                        disabled={readOnly}
                                        value={deliveryMode}
                                        onChange={(event) => {
                                          const nextDm = event.target
                                            .value as DramaDialogueDeliveryMode;
                                          onUpdateShot(sceneIndex, shotIndex, {
                                            dialogueSpec: {
                                              speakerRef:
                                                shot.dialogueSpec?.speakerRef ??
                                                (shot.speakerKey
                                                  ? `@${shot.speakerKey}`
                                                  : null),
                                              speakerLabel:
                                                shot.dialogueSpec
                                                  ?.speakerLabel ??
                                                (speakerName || null),
                                              emotionTone:
                                                shot.dialogueSpec
                                                  ?.emotionTone ?? null,
                                              deliveryMode: nextDm,
                                              isContinuation:
                                                shot.dialogueSpec
                                                  ?.isContinuation ?? false,
                                              line: shot.dialogue ?? "",
                                            },
                                          });
                                        }}
                                      >
                                        <option value="on_screen">
                                          {t("drama.table.delivery.on_screen")}
                                        </option>
                                        <option value="off_screen">
                                          {t("drama.table.delivery.off_screen")}
                                        </option>
                                        <option value="voiceover">
                                          {t("drama.table.delivery.voiceover")}
                                        </option>
                                      </select>
                                    </div>
                                    <textarea
                                      rows={2}
                                      value={shot.dialogue ?? ""}
                                      disabled={readOnly}
                                      placeholder={t(
                                        "drama.shots.dialoguePlaceholder",
                                      )}
                                      onChange={(event) => {
                                        const nextDialogue = event.target.value;
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          dialogue: nextDialogue,
                                          dialogueSpec: shot.dialogueSpec
                                            ? {
                                                ...shot.dialogueSpec,
                                                line: nextDialogue,
                                                rawCell: null,
                                              }
                                            : undefined,
                                          text: buildConsistentShotText(
                                            {
                                              ...shot,
                                              dialogue: nextDialogue,
                                            },
                                            assets,
                                          ),
                                        });
                                      }}
                                    />
                                    <input
                                      value={
                                        shot.soundAndEdit ?? shot.soundCue ?? ""
                                      }
                                      disabled={readOnly}
                                      placeholder={t(
                                        "drama.shots.soundPlaceholder",
                                      )}
                                      onChange={(event) => {
                                        const nextSound =
                                          event.target.value || null;
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          soundAndEdit: nextSound,
                                          soundCue: nextSound,
                                          text: buildConsistentShotText(
                                            {
                                              ...shot,
                                              soundCue: nextSound,
                                            },
                                            assets,
                                          ),
                                        });
                                      }}
                                    />
                                  </div>

                                  <div className="cw-drama-shot-col">
                                    <input
                                      value={
                                        shot.overlayText ??
                                        shot.screenText ??
                                        ""
                                      }
                                      disabled={readOnly}
                                      placeholder={t(
                                        "drama.table.overlayPlaceholder",
                                      )}
                                      onChange={(event) => {
                                        const val = event.target.value || null;
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          overlayText: val,
                                          screenText: val,
                                        });
                                      }}
                                    />
                                    <label className="cw-domain-checkbox">
                                      <input
                                        type="checkbox"
                                        checked={Boolean(
                                          shot.overlayContinueFromPrev,
                                        )}
                                        disabled={readOnly}
                                        onChange={(event) =>
                                          onUpdateShot(sceneIndex, shotIndex, {
                                            overlayContinueFromPrev:
                                              event.target.checked,
                                          })
                                        }
                                      />
                                      <span>
                                        {t(
                                          "drama.table.continueOverlayToggle",
                                        )}
                                      </span>
                                    </label>
                                    <select
                                      aria-label={t("drama.assets.kind.scene")}
                                      disabled={readOnly}
                                      value={shot.sceneKey ?? ""}
                                      onChange={(event) =>
                                        onUpdateShot(sceneIndex, shotIndex, {
                                          sceneKey: event.target.value || null,
                                        })
                                      }
                                    >
                                      <option value="">
                                        {t("drama.shots.sceneSelectNone")}
                                      </option>
                                      {sceneAssets.map((sc) => (
                                        <option key={sc.key} value={sc.key}>
                                          {sc.name || sc.key}
                                        </option>
                                      ))}
                                    </select>
                                    {(characterAssets.length > 0 ||
                                      propAssets.length > 0) && (
                                      <div className="cw-drama-chip-selector">
                                        {characterAssets.map((ch) => {
                                          const linked = (
                                            shot.characterKeys ?? []
                                          ).includes(ch.key);
                                          return (
                                            <button
                                              key={ch.key}
                                              type="button"
                                              disabled={readOnly}
                                              aria-pressed={linked}
                                              className={`cw-drama-asset-pill${linked ? " is-linked" : ""}`}
                                              onClick={() => {
                                                const current =
                                                  shot.characterKeys ?? [];
                                                const next = linked
                                                  ? current.filter(
                                                      (k) => k !== ch.key,
                                                    )
                                                  : [...current, ch.key];
                                                onUpdateShot(
                                                  sceneIndex,
                                                  shotIndex,
                                                  {
                                                    characterKeys: next,
                                                  },
                                                );
                                              }}
                                            >
                                              {ch.name || ch.key}
                                            </button>
                                          );
                                        })}
                                        {propAssets.map((pr) => {
                                          const linked = (
                                            shot.propKeys ?? []
                                          ).includes(pr.key);
                                          return (
                                            <button
                                              key={pr.key}
                                              type="button"
                                              disabled={readOnly}
                                              aria-pressed={linked}
                                              className={`cw-drama-asset-pill${linked ? " is-linked" : ""}`}
                                              onClick={() => {
                                                const current =
                                                  shot.propKeys ?? [];
                                                const next = linked
                                                  ? current.filter(
                                                      (k) => k !== pr.key,
                                                    )
                                                  : [...current, pr.key];
                                                onUpdateShot(
                                                  sceneIndex,
                                                  shotIndex,
                                                  {
                                                    propKeys: next,
                                                  },
                                                );
                                              }}
                                            >
                                              {pr.name || pr.key}
                                            </button>
                                          );
                                        })}
                                      </div>
                                    )}
                                  </div>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          );
        })
      )}
    </>
  );
}
