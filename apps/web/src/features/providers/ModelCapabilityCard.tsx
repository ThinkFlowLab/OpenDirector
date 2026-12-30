import type { VideoSuggestion } from "./videoInputPlans";
import { VideoInputsEditor } from "./VideoInputsEditor";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { errorMessage } from "../../backend/api.ts";
import {
  readModelCapabilities,
  type ModelConfigInput,
  type ModelOptions,
} from "../../backend/models.ts";
import type { ModelConfig, VideoCapabilities } from "../../backend/rules.ts";
import { createVideoCapabilities } from "../../backend/videoCapabilities.ts";
import {
  VideoCapabilitiesEditor,
  capabilityDraft,
  type VideoCapabilityDraft,
} from "./VideoCapabilitiesEditor";
import { useT } from "../../i18n/I18nProvider.tsx";
import { H3WeightsEditor } from "./H3WeightsEditor";
import type { ModelEdit } from "./editorValidity.ts";

export function ModelCapabilityCard({
  modelId,
  connection,
  configId,
  saved,
  options, recommendation, refresh,
  edit,
  onEdit,
  disabled,
  onChange,
  compact = false,
}: {
  modelId: string;
  connection: ModelConfigInput;
  configId?: string;
  saved?: ModelConfig;
  options: ModelOptions;
  recommendation?: VideoSuggestion;
  refresh?: (restore?: boolean) => void;
  edit?: ModelEdit;
  onEdit: (patch: ModelEdit) => void;
  disabled: boolean;
  compact?: boolean;
  onChange: (patch: ModelOptions) => void;
}) {
  const t = useT();
  const draft = edit?.outputDraft ?? capabilityDraft(
    options.videoCapabilities ?? saved?.videoCapabilities ?? saved?.inputRules.videoCapabilities,
    Boolean(options.videoCapabilities ?? saved?.videoCapabilities),
  );
  const [loadError, setLoadError] = useState("");
  const error = edit?.outputError || loadError;
  const [loading, setLoading] = useState(false);
  const loadId = useRef(0);
  useLayoutEffect(() => () => {
    loadId.current += 1;
  }, []);
  const adapter =
    options.videoAdapter ??
    saved?.videoAdapter ??
    connection.videoAdapter ??
    "auto";
  const omni = connection.kind === "video" && connection.protocol === "vllm_omni";
  const officialPreview = connection.protocol === "kling_video" && modelId === "kling-4.5-preview";
  const muse = connection.protocol === "higgsfield_open" && modelId === "meta/muse-video-2.0";
  const klingPreview = connection.protocol === "higgsfield_open" && modelId === "kling-video/v4.5-preview";
  const official = [
    "minimax_video_v2",
    "happywan_video",
    "runninghub",
    "kling_video",
    "bigmodel_video",
    "higgsfield_open",
    "sandai_magi",
    "opendev_magi",
  ].includes(connection.protocol);
  const nativeKey = `${connection.protocol}:${modelId}`;
  const [native, setNative] = useState<{
    key: string;
    capabilities: VideoCapabilities;
  } | null>(null);
  useEffect(() => {
    if (!official) return;
    let active = true;
    setNative(null);
    setLoadError("");
    void readModelCapabilities({ ...connection, modelId }, configId, "preset")
      .then((result) => {
        if (active && result.videoCapabilities)
          setNative({ key: nativeKey, capabilities: result.videoCapabilities });
      })
      .catch((failure) => {
        if (active) setLoadError(errorMessage(failure));
      });
    return () => {
      active = false;
    };
  }, [official, nativeKey, configId]);
  const nativeCapabilities =
    native?.key === nativeKey ? native.capabilities : undefined;
  const nativeDurations =
    nativeCapabilities?.outputs.flatMap((output) => output.durations) ?? [];
  const video =
    connection.kind === "video" &&
    !["vllm_omni_segmentation", "vllm_omni_depth", "vllm_omni_bodies"].includes(
      connection.protocol,
    );
  const updateDraft = (next: VideoCapabilityDraft) => {
    setLoadError("");
    try {
      const capabilities = next.custom
        ? createVideoCapabilities(
            next.outputs,
            next.defaultResolution,
            Number(next.defaultDuration),
            next.dimensionStep,
            adapter,
            connection.protocol,
          )
        : null;
      onChange({
        videoCapabilities: capabilities,
        videoAdapter: adapter,
      });
      onEdit({ outputDraft: next, outputError: "" });
    } catch (failure) {
      onEdit({ outputDraft: next, outputError: errorMessage(failure) });
    }
  };
  const load = async (source: "preset" | "service") => {
    const id = ++loadId.current;
    setLoading(true);
    try {
      const result = await readModelCapabilities(
        { ...connection, modelId, videoAdapter: adapter },
        configId,
        source,
      );
      if (id !== loadId.current) return;
      if (!result.videoCapabilities)
        throw new Error(t("models.service.noCapabilityOutput"));
      updateDraft(
        capabilityDraft(result.videoCapabilities, source === "service"),
      );
    } catch (failure) {
      if (id === loadId.current) setLoadError(errorMessage(failure));
    } finally {
      if (id === loadId.current) setLoading(false);
    }
  };
  if (connection.kind !== "agent" && !video) return null;
  const inputModalities = options.inputModalities ??
    saved?.inputModalities ?? ["text"];
  const agentInputs = connection.kind === "agent" && (
    <>
      <div className="cw-model-modalities">
        {compact && (
          <span className="cw-model-modality-label">
            {t("models.service.capabilities")}
          </span>
        )}
        <label>
          <input type="checkbox" checked disabled />
          {t("models.service.textInput")}
        </label>
        {(["image", "video", "audio"] as const).map((kind) => (
          <label key={kind}>
            <input
              type="checkbox"
              checked={inputModalities.includes(kind)}
              onChange={(event) =>
                onChange({
                  inputModalities: event.target.checked
                    ? [...inputModalities, kind]
                    : inputModalities.filter((input) => input !== kind),
                })
              }
            />
            {t(`models.service.${kind}Input`)}
          </label>
        ))}
      </div>
      {!compact && (
        <p className="cw-model-note">{t("models.service.mediaInputNote")}</p>
      )}
    </>
  );
  const officialFacts = official && (
    <div className="cw-model-capability-facts">
      <span>
        {t(
          connection.protocol === "bigmodel_video"
            ? "models.service.bigmodelVideoSummary"
            : connection.protocol === "sandai_magi"
              ? "models.service.sandMagiSummary"
            : connection.protocol === "opendev_magi"
              ? "models.service.opendevMagiSummary"
              : officialPreview
              ? "models.service.klingOfficialPreviewSummary"
              : klingPreview
              ? "models.service.klingPreviewSummary"
              : muse
              ? "models.service.museSummary"
              : connection.protocol === "higgsfield_open"
              ? "models.service.higgsfieldSummary"
              : connection.protocol === "happywan_video"
                ? "models.service.happywanSummary"
                : connection.protocol === "runninghub"
                ? "models.service.runninghubSummary"
                : connection.protocol === "kling_video"
                ? modelId === "kling-4.0-flash"
                  ? "models.service.klingFlashSummary"
                  : "models.service.klingSummary"
                : "models.service.officialSummary",
        )}
      </span>
      {nativeCapabilities ? (
        <>
          <span>
            {nativeCapabilities.outputs
              .map((output) => output.resolution)
              .join(" / ")}
          </span>
          <span>
            {t("models.service.secondsRange", {
              min: Math.min(...nativeDurations),
              max: Math.max(...nativeDurations),
            })}
          </span>
        </>
      ) : (
        !error && <span>{t("models.service.loadingNative")}</span>
      )}
      <small>
        {t(
          connection.protocol === "bigmodel_video"
            ? "models.service.bigmodelVideoReferences"
            : connection.protocol === "sandai_magi"
              ? "models.service.sandMagiReferences"
            : connection.protocol === "opendev_magi"
              ? "models.service.opendevMagiReferences"
              : officialPreview
              ? "models.service.klingOfficialPreviewReferences"
              : klingPreview
              ? "models.service.klingPreviewReferences"
              : muse
              ? "models.service.museReferences"
              : connection.protocol === "higgsfield_open"
              ? "models.service.higgsfieldReferences"
              : connection.protocol === "happywan_video"
                ? "models.service.happywanReferences"
                : connection.protocol === "runninghub"
                ? "models.service.runninghubReferences"
                : connection.protocol === "kling_video"
                ? "models.service.klingReferences"
                : "models.service.officialReferences",
        )}
      </small>
    </div>
  );
  if (compact && (connection.kind === "agent" || official)) {
    return (
      <div className="cw-model-capability-card is-compact">
        <fieldset disabled={disabled || loading}>
          {agentInputs || officialFacts}
          {error && (
            <p role="alert" className="cw-model-feedback">
              {error}
            </p>
          )}
        </fieldset>
      </div>
    );
  }
  return (
    <>
    {omni && <VideoInputsEditor id={modelId} options={options} recommendation={recommendation}
      saved={saved}
      refresh={restore => refresh?.(restore)} disabled={disabled || loading}
      change={(patch) => {
        if (!patch.videoAdapter || patch.videoAdapter === adapter) {
          onChange(patch);
          return;
        }
        setLoadError("");
        onChange({
          ...patch,
          videoCapabilities: null,
          ...(patch.videoAdapter === "standard" ? { videoWeights: null } : {}),
        });
        onEdit({ outputDraft: { ...draft, custom: false }, outputError: "" });
      }} />}
    <details
      className="cw-model-capability-card"
      open={official ? true : undefined}
    >
      <summary>
        {connection.kind === "agent"
          ? t("models.service.capabilities")
          : t(omni ? "models.service.advancedVideo" : "models.service.referenceOutput")}
      </summary>
      <fieldset disabled={disabled || loading}>
        {connection.kind === "agent" ? (
          agentInputs
        ) : official ? (
          officialFacts
        ) : (
          <>
            <div className="cw-capability-actions">
              <button
                type="button"
                className="cw-settings-button"
                onClick={() => void load("preset")}
              >
                {t("models.service.loadPreset")}
              </button>
              <button
                type="button"
                className="cw-settings-button"
                onClick={() => void load("service")}
              >
                {t("models.service.readService")}
              </button>
            </div>
            <VideoCapabilitiesEditor
              value={draft}
              adapter={adapter}
              protocol={connection.protocol}
              onChange={(next) => updateDraft(next)}
            />
            {connection.protocol === "vllm_omni" && (
              <H3WeightsEditor
                connection={{ ...connection, videoInputs: options.videoInputs }}
                modelId={modelId}
                adapter={adapter}
                savedProfile={saved?.inputRules.profile}
                edit={edit}
                onEdit={onEdit}
                value={"videoWeights" in options ? options.videoWeights : saved?.videoWeights}
                onChange={(videoWeights) => onChange({ videoWeights })}
              />
            )}
          </>
        )}
        {error && (
          <p role="alert" className="cw-model-feedback">
            {error}
          </p>
        )}
      </fieldset>
    </details>
    </>
  );
}
