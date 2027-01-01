import { useRef } from "react";
import { modelLabel, type ModelConfig } from "../../backend/rules.ts";
import { useT } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import type { SettingsModelKind } from "../providers/ModelServiceForm.tsx";
import {
  DRAMA_ASPECT_RATIOS,
  DRAMA_TARGET_DURATION_OPTIONS,
} from "./dramaPresets.ts";
import type {
  DramaL1Constitution,
  DramaParseMode,
  DramaScriptAttachment,
  DramaStyleSpec,
  DramaUserChangedModelFields,
} from "./dramaTypes.ts";

export interface DramaScriptInputStepProps {
  formId: string;
  readOnly: boolean;
  fileBanner: string;
  isScriptModifiedSinceBreakdown: boolean;
  dragOver: boolean;
  importingFile: boolean;
  title: string;
  scriptText: string;
  attachments: readonly DramaScriptAttachment[];
  quickScriptStats: {
    scenes: number;
    characters: number;
    lines: number;
    seconds: number;
  } | null;
  style: DramaStyleSpec;
  effectiveTargetDurationSec: number;
  showAdvanced: boolean;
  effectiveParseMode: "llm" | "rule";
  agentModels: readonly ModelConfig[];
  llmModelConfigId: string;
  imageModels: readonly ModelConfig[];
  videoModels: readonly ModelConfig[];
  speechModels: readonly ModelConfig[];
  l1Constitution: DramaL1Constitution | null | undefined;
  showL1Drawer: boolean;
  onSetDragOver: (dragOver: boolean) => void;
  onScriptFiles: (files: File[]) => void;
  onChangeTitle: (nextTitle: string) => void;
  onFillSample: () => void;
  onRemoveAttachment: (attachmentId: string) => void;
  onChangeScriptText: (nextText: string) => void;
  onUpdateStyle: (patch: Partial<DramaStyleSpec>) => void;
  onAdjustTargetDurationSec: (targetSec: number, notifyUser?: boolean) => void;
  onToggleAdvanced: () => void;
  onSelectParseMode: (mode: DramaParseMode) => void;
  onChangeLlmModelConfigId: (id: string) => void;
  onOpenModelSettings?: (kind: SettingsModelKind) => void;
  onChangeStyleModelField: (
    field: keyof DramaUserChangedModelFields,
    id: string | null,
  ) => void;
  onToggleL1Drawer: () => void;
  onChangeL1CompiledText: (compiledText: string) => void;
}

export function DramaScriptInputStep({
  formId,
  readOnly,
  fileBanner,
  isScriptModifiedSinceBreakdown,
  dragOver,
  importingFile,
  title,
  scriptText,
  attachments,
  quickScriptStats,
  style,
  effectiveTargetDurationSec,
  showAdvanced,
  effectiveParseMode,
  agentModels,
  llmModelConfigId,
  imageModels,
  videoModels,
  speechModels,
  l1Constitution,
  showL1Drawer,
  onSetDragOver,
  onScriptFiles,
  onChangeTitle,
  onFillSample,
  onRemoveAttachment,
  onChangeScriptText,
  onUpdateStyle,
  onAdjustTargetDurationSec,
  onToggleAdvanced,
  onSelectParseMode,
  onChangeLlmModelConfigId,
  onOpenModelSettings,
  onChangeStyleModelField,
  onToggleL1Drawer,
  onChangeL1CompiledText,
}: DramaScriptInputStepProps) {
  const t = useT();
  const scriptFileInput = useRef<HTMLInputElement>(null);

  return (
    <>
      {fileBanner && (
        <div className="cw-drama-banner is-danger" role="alert">
          <span>{fileBanner}</span>
        </div>
      )}

      {isScriptModifiedSinceBreakdown && (
        <div className="cw-drama-banner is-danger" role="status">
          <span>{t("drama.import.scriptModifiedNotice")}</span>
        </div>
      )}

      <div
        className={`cw-drama-script-card${dragOver ? " is-dragover" : ""}`}
        onDragOver={(event) => {
          if (event.dataTransfer.types.includes("Files")) {
            event.preventDefault();
            if (!readOnly) onSetDragOver(true);
          }
        }}
        onDragLeave={(event) => {
          if (
            !event.currentTarget.contains(event.relatedTarget as Node | null)
          ) {
            onSetDragOver(false);
          }
        }}
        onDrop={(event) => {
          if (event.dataTransfer.files.length) {
            event.preventDefault();
            onSetDragOver(false);
            onScriptFiles([...event.dataTransfer.files]);
          }
        }}
      >
        <div className="cw-drama-script-head">
          <input
            id={`${formId}-title`}
            className="cw-drama-title-inline"
            aria-label={t("drama.import.titleLabel")}
            value={title}
            disabled={readOnly}
            placeholder={t("drama.step1.titleAutoPlaceholder")}
            onChange={(event) => onChangeTitle(event.target.value)}
          />
          <div className="cw-drama-script-head-actions">
            <button
              type="button"
              disabled={readOnly || importingFile}
              onClick={() => scriptFileInput.current?.click()}
            >
              <CanvasIcon name="upload" size={13} />
              {importingFile
                ? t("drama.import.uploading")
                : t("drama.step1.uploadBtn")}
            </button>
            <button
              type="button"
              disabled={readOnly}
              onClick={onFillSample}
            >
              <CanvasIcon name="sparkle" size={13} />
              {t("drama.step1.sampleBtn")}
            </button>
          </div>
          <input
            ref={scriptFileInput}
            type="file"
            hidden
            accept=".txt,.md,.markdown,.docx,.xlsx,.csv,.tsv,.doc,.xls"
            onChange={(event) => {
              const files = event.target.files ? [...event.target.files] : [];
              event.target.value = "";
              if (files.length) onScriptFiles(files);
            }}
          />
        </div>

        {attachments.length > 0 && (
          <div
            className="cw-drama-attachments"
            aria-label={t("drama.import.attachedFiles")}
          >
            {attachments.map((att) => (
              <span key={att.id} className="cw-drama-attachment-chip">
                <CanvasIcon name="file" size={13} />
                <span>{att.name}</span>
                <small>{att.format}</small>
                <button
                  type="button"
                  className="cw-drama-icon-btn"
                  aria-label={t("drama.import.removeFile", {
                    name: att.name,
                  })}
                  disabled={readOnly}
                  onClick={() => onRemoveAttachment(att.id)}
                >
                  <CanvasIcon name="close" size={11} />
                </button>
              </span>
            ))}
          </div>
        )}

        <textarea
          id={`${formId}-script`}
          className="cw-drama-script-textarea"
          aria-label={t("drama.import.scriptLabel")}
          value={scriptText}
          disabled={readOnly}
          placeholder={t("drama.import.scriptPlaceholder")}
          onChange={(event) => onChangeScriptText(event.target.value)}
        />

        <div className="cw-drama-script-foot">
          <span>
            {quickScriptStats
              ? t("drama.import.stats", quickScriptStats)
              : t("drama.import.formatsBadge")}
          </span>
          {quickScriptStats && <span>{t("drama.import.formatsBadge")}</span>}
        </div>
      </div>

      <div className="cw-drama-compact-controls cw-drama-step1-meta-bar">
        <div className="cw-drama-inline-row">
          <span className="cw-drama-inline-label">
            {t("drama.step1.ratioLabel")}
          </span>
          <div
            className="cw-drama-pill-row"
            role="radiogroup"
            aria-label={t("drama.style.ratioHeading")}
          >
            {DRAMA_ASPECT_RATIOS.map((option) => {
              const selected = style.aspectRatio === option.value;
              return (
                <button
                  key={option.value}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={readOnly}
                  className={`cw-drama-ratio-pill${selected ? " is-selected" : ""}`}
                  onClick={() => onUpdateStyle({ aspectRatio: option.value })}
                >
                  <span
                    className="cw-drama-ratio-mini"
                    style={{
                      width: `${Math.round(option.frameWidth * 0.52)}px`,
                      height: `${Math.round(option.frameHeight * 0.52)}px`,
                    }}
                    aria-hidden="true"
                  />
                  <span>
                    {t(
                      `drama.step1.ratioShort.${option.value}` as MessageKey,
                    )}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="cw-drama-inline-row">
          <span className="cw-drama-inline-label">
            {t("drama.step1.targetDurationLabel")}
          </span>
          <div
            className="cw-drama-pill-row"
            role="radiogroup"
            data-testid="drama-target-duration-group"
            aria-label={t("drama.step1.targetDurationLabel")}
          >
            {DRAMA_TARGET_DURATION_OPTIONS.map((secOption) => {
              const selected = effectiveTargetDurationSec === secOption;
              return (
                <button
                  key={secOption}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={readOnly}
                  data-target-sec={secOption}
                  className={`cw-drama-ratio-pill${selected ? " is-selected" : ""}`}
                  onClick={() => onAdjustTargetDurationSec(secOption, false)}
                >
                  <span>
                    {secOption <= 0
                      ? t("drama.step1.targetDurationNatural")
                      : t("drama.step1.targetDurationOption", {
                          seconds: secOption,
                        })}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      <div className="cw-drama-advanced-wrap">
        <div className="cw-drama-advanced-bar">
          <button
            type="button"
            className="cw-drama-advanced-toggle"
            data-testid="drama-advanced-toggle"
            aria-expanded={showAdvanced}
            onClick={onToggleAdvanced}
          >
            <CanvasIcon name="settings" size={12} />
            <span>{t("drama.step1.advancedToggle")}</span>
            <span>{showAdvanced ? "▴" : "▾"}</span>
          </button>
        </div>

        {showAdvanced && (
          <div className="cw-drama-advanced-drawer">
            <div className="cw-drama-llm-row">
              <div className="cw-drama-llm-left">
                <span className="cw-drama-inline-label">
                  {t("drama.llm.barLabel")}
                </span>
                <div
                  className="cw-workspace-mode-switch"
                  role="group"
                  aria-label={t("drama.llm.barLabel")}
                >
                  <button
                    type="button"
                    aria-pressed={effectiveParseMode === "llm"}
                    disabled={readOnly || agentModels.length === 0}
                    onClick={() => onSelectParseMode("llm")}
                  >
                    {t("drama.llm.modeAi")}
                  </button>
                  <button
                    type="button"
                    aria-pressed={effectiveParseMode === "rule"}
                    disabled={readOnly}
                    onClick={() => onSelectParseMode("rule")}
                  >
                    {t("drama.llm.modeRule")}
                  </button>
                </div>
              </div>

              <div className="cw-drama-llm-right">
                {agentModels.length > 0 && effectiveParseMode === "llm" && (
                  <select
                    className="cw-drama-llm-select"
                    aria-label={t("drama.llm.modelSelectAria")}
                    disabled={readOnly}
                    value={llmModelConfigId}
                    onChange={(event) =>
                      onChangeLlmModelConfigId(event.target.value)
                    }
                  >
                    {agentModels.map((cfg) => (
                      <option key={cfg.id} value={cfg.id}>
                        {modelLabel(cfg)}
                      </option>
                    ))}
                  </select>
                )}
                {onOpenModelSettings && (
                  <button
                    type="button"
                    onClick={() => onOpenModelSettings("agent")}
                  >
                    <CanvasIcon name="settings" size={12} />
                    {t("drama.llm.configureBtn")}
                  </button>
                )}
              </div>
            </div>

            <div className="cw-drama-models-compact-grid">
              {(
                [
                  {
                    field: "imageModelConfigId" as const,
                    labelKey: "drama.style.imageModel" as MessageKey,
                    options: imageModels,
                  },
                  {
                    field: "videoModelConfigId" as const,
                    labelKey: "drama.style.videoModel" as MessageKey,
                    options: videoModels,
                  },
                  {
                    field: "speechModelConfigId" as const,
                    labelKey: "drama.style.speechModel" as MessageKey,
                    options: speechModels,
                  },
                ] as const
              ).map((entry) => (
                <div key={entry.field} className="cw-drama-field">
                  <label>{t(entry.labelKey)}</label>
                  <select
                    aria-label={t(entry.labelKey)}
                    disabled={readOnly}
                    value={style[entry.field] ?? ""}
                    onChange={(event) =>
                      onChangeStyleModelField(
                        entry.field,
                        event.target.value || null,
                      )
                    }
                  >
                    <option value="">
                      {entry.options.length > 0
                        ? t("drama.style.modelAuto")
                        : t("drama.style.modelUnconfigured")}
                    </option>
                    {entry.options.map((cfg) => (
                      <option key={cfg.id} value={cfg.id}>
                        {modelLabel(cfg)}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
            </div>
          </div>
        )}

        {l1Constitution && (
          <div className="cw-drama-l1-wrap">
            <button
              type="button"
              className="cw-drama-advanced-toggle"
              data-testid="drama-l1-toggle"
              aria-expanded={showL1Drawer}
              onClick={onToggleL1Drawer}
            >
              <CanvasIcon name="file" size={12} />
              <span>{t("drama.l1.toggle")}</span>
              <span className="cw-drama-l2-rev-pill">
                {t("drama.l1.charCount", {
                  count: l1Constitution.compiledText.length,
                })}
              </span>
              <span>{showL1Drawer ? "▴" : "▾"}</span>
            </button>
            {showL1Drawer && (
              <div className="cw-drama-l1-drawer">
                <div className="cw-drama-label-row">
                  <label htmlFor={`${formId}-l1-text`}>
                    {t("drama.l1.title")}
                  </label>
                  <span className="cw-drama-footer-summary">
                    {t("drama.l1.charCount", {
                      count: l1Constitution.compiledText.length,
                    })}
                  </span>
                </div>
                <textarea
                  id={`${formId}-l1-text`}
                  rows={3}
                  maxLength={300}
                  disabled={readOnly}
                  value={l1Constitution.compiledText}
                  onChange={(event) =>
                    onChangeL1CompiledText(event.target.value.slice(0, 300))
                  }
                />
              </div>
            )}
          </div>
        )}
      </div>
    </>
  );
}
