import { useLayoutEffect, useRef, useState, type SyntheticEvent } from "react";
import { ApiError, errorMessage } from "../../backend/api.ts";
import {
  H3_PARTITIONS,
  H3_PROFILES,
  H3_SAMPLERS,
  H3_TASKS,
  applyPrefill,
  choosePartition,
  weightsForProfile,
  h3WeightsDraft,
  h3WeightsFromDraft,
  partitionTasks,
  presetKey,
  profileDraft,
  warningKey,
  type H3WeightPreset,
  type H3WeightsDraft,
} from "../../backend/h3Weights.ts";
import { readH3WeightPreset, type ModelConfigInput } from "../../backend/models.ts";
import type { VideoAdapter } from "../../backend/rules.ts";
import type { VideoWeights } from "../../contracts/generated.ts";
import { useT } from "../../i18n/I18nProvider.tsx";
import type { H3WeightsEdit } from "./editorValidity.ts";

function draftError(draft: H3WeightsDraft) {
  try {
    h3WeightsFromDraft(draft);
    return "";
  } catch (failure) {
    return errorMessage(failure);
  }
}

export function H3WeightsEditor({
  connection,
  modelId,
  adapter,
  savedProfile,
  value,
  edit: { weightDraft: draft = h3WeightsDraft(value), readIssue: issue } = {},
  onEdit,
  onChange,
}: {
  connection: ModelConfigInput;
  modelId: string;
  adapter: VideoAdapter;
  savedProfile?: string;
  value: VideoWeights | null | undefined;
  edit?: H3WeightsEdit;
  onEdit: (patch: H3WeightsEdit) => void;
  onChange: (weights: VideoWeights | null) => void;
}) {
  const t = useT();
  const context = JSON.stringify([connection.kind, connection.protocol, connection.connectionType, connection.url, modelId, adapter, connection.videoInputs?.interface]);
  const request = JSON.stringify([context, value ?? null]);
  const [lookup, setLookup] = useState<{ context: string; result: H3WeightPreset } | null>(null);
  const preset = lookup?.context === context ? lookup.result : null;
  const [inputError, setError] = useState(() => draftError(draft));
  const readError = issue?.request === request ? issue.message : "";
  const error = inputError || (issue?.refused ? readError : "");
  const [filling, setFilling] = useState(false);
  const [open, setOpen] = useState(() => Boolean(value || inputError));
  const [attempt, setAttempt] = useState(0);
  const readId = useRef(0);
  const read = (weights: VideoWeights | null) =>
    readH3WeightPreset({ ...connection, modelId, videoAdapter: adapter, videoWeights: weights });
  const readFailed = (failure: unknown) => {
    const refused = failure instanceof ApiError && failure.status === 422;
    if (!preset || !H3_PROFILES.has(preset.profile)) setOpen(true);
    const message = t(refused ? "models.weights.readRefused" : "models.weights.readFailed", { reason: errorMessage(failure) });
    if (refused || !issue?.refused || !readError) onEdit({ readIssue: { request, message, refused } });
    return refused;
  };
  const received = (result: H3WeightPreset) => {
    setLookup({ context, result });
    if (issue) onEdit({ readIssue: null });
  };
  useLayoutEffect(() => {
    const id = ++readId.current;
    setFilling(false);
    const timer = setTimeout(() => {
      if (id !== readId.current) return;
      void read(value ?? null)
        .then((result) => {
          if (id === readId.current) received(result);
        })
        .catch(async (failure) => {
          if (id !== readId.current) return;
          const refused = readFailed(failure);
          if (!refused || !value || preset || adapter === "standard") return;
          const rules = await read(null).catch(() => null);
          if (id === readId.current && rules && H3_PROFILES.has(rules.profile)) setLookup({ context, result: rules });
        });
    }, 250);
    return () => {
      readId.current += 1;
      clearTimeout(timer);
    };
  }, [request, attempt]);
  const profile = adapter === "standard" ? "standard-video" : preset?.profile;
  const selectedProfile = adapter === "h3" || adapter === "fasth3" || adapter === "fasth3_dual" ? "fasth3-omni" : profile;
  const shown = Boolean(profile && H3_PROFILES.has(profile));
  const mayUseWeights =
    adapter === "auto" ? Boolean(value || inputError || !savedProfile || H3_PROFILES.has(savedProfile)) : adapter !== "standard";
  const retry = !shown && mayUseWeights && Boolean(error || readError);
  const failed = (failure: unknown) => setError(errorMessage(failure));
  const update = (next: H3WeightsDraft) => {
    onEdit({ weightDraft: next });
    try {
      const weights = weightsForProfile(selectedProfile ?? "", h3WeightsFromDraft(next));
      if (JSON.stringify(weights) !== JSON.stringify(value ?? null)) onChange(weights);
      setError("");
    } catch (failure) {
      failed(failure);
    }
  };
  useLayoutEffect(() => {
    if (!selectedProfile) return;
    const next = profileDraft(selectedProfile, draft);
    if (next !== draft) update(next);
  }, [selectedProfile]);
  const unresolved = !profile && mayUseWeights && value;
  const reading = filling || Boolean(unresolved && !readError);
  const message = (shown || retry ? error : "") || (unresolved ? readError : "");
  const readingLabel = t("models.weights.reading");
  useLayoutEffect(() => {
    onEdit({ weightError: reading ? readingLabel : message });
    if (reading) return () => onEdit({ weightError: message });
  }, [reading, readingLabel, message]);
  const toggle = (event: SyntheticEvent<HTMLDetailsElement>) => setOpen(event.currentTarget.open);
  if (retry)
    return (
      <details className="cw-h3-weights" open={open} onToggle={toggle}>
        <summary>{t("models.weights.heading")}</summary>
        <p role="alert" className="cw-model-feedback">
          {error || readError}
        </p>
        <div className="cw-capability-actions">
          <button
            type="button"
            className="cw-settings-button"
            onClick={() => setAttempt((count) => count + 1)}
          >
            {t("models.weights.retry")}
          </button>
        </div>
      </details>
    );
  if (!preset || !shown) return null;
  const fast = preset.profile === "fasth3-omni";
  const patch = (changes: Partial<H3WeightsDraft>) => update({ ...draft, ...changes });
  const lora = (index: number, changes: Partial<H3WeightsDraft["lora"][number]>) =>
    patch({ lora: draft.lora.map((item, row) => (row === index ? { ...item, ...changes } : item)) });
  const fill = async () => {
    let weights: VideoWeights | null;
    try {
      weights = h3WeightsFromDraft(draft);
    } catch (failure) {
      failed(failure);
      return;
    }
    const id = ++readId.current;
    setFilling(true);
    try {
      const current = await read(weights);
      if (id !== readId.current) return;
      received(current);
      update(applyPrefill(draft, current.prefill));
    } catch (failure) {
      if (id === readId.current) readFailed(failure);
    } finally {
      if (id === readId.current) setFilling(false);
    }
  };
  const number = (key: "steps" | "flowShift" | "audioFlowShift", label: string) => (
    <label className="cw-domain-field">
      {label}
      <input
        inputMode="decimal"
        value={draft[key]}
        disabled={filling}
        placeholder={t("models.weights.serverDefault")}
        onChange={(event) => patch({ [key]: event.target.value })}
      />
    </label>
  );
  return (
    <details className="cw-h3-weights" open={open} onToggle={toggle}>
      <summary>{t("models.weights.heading")}</summary>
      <p className="cw-capability-help">{t(fast ? "models.weights.fastHelp" : "models.weights.help")}</p>
      {!fast && (
        <>
          <label className="cw-domain-field">
            {t("models.weights.partition")}
            <select
              value={draft.partition}
              disabled={filling}
              onChange={(event) => update(choosePartition(draft, event.target.value as H3WeightsDraft["partition"]))}
            >
              <option value="">{t("models.weights.partitionUnset")}</option>
              {H3_PARTITIONS.map((partition) => (
                <option key={partition} value={partition}>
                  {t(`models.weights.partition.${partition}` as const)}
                </option>
              ))}
            </select>
          </label>
          <fieldset className="cw-h3-weights-tasks">
            <legend>{t("models.weights.tasks")}</legend>
            {H3_TASKS.map((task) => (
              <label key={task} className="cw-domain-checkbox">
                <input
                  type="checkbox"
                  checked={draft.tasks.includes(task)}
                  disabled={filling || (!draft.tasks.includes(task) && !partitionTasks(draft.partition).includes(task))}
                  onChange={(event) =>
                    patch({
                      tasks: event.target.checked
                        ? [...draft.tasks, task]
                        : draft.tasks.filter((item) => item !== task),
                    })
                  }
                />
                {t(`models.weights.task.${task}` as const)}
              </label>
            ))}
          </fieldset>
        </>
      )}
      {draft.lora.map((item, index) => (
        <div key={index} className="cw-h3-weights-lora">
          <label className="cw-domain-field">
            {t("models.weights.loraName")}
            <input value={item.name} disabled={filling} onChange={(event) => lora(index, { name: event.target.value })} />
          </label>
          <label className="cw-domain-field">
            {t("models.weights.loraPath")}
            <input
              value={item.path}
              disabled={filling}
              placeholder="/models/pika_h3_flex_turbo_4step_ref2va.safetensors"
              onChange={(event) => lora(index, { path: event.target.value })}
            />
          </label>
          <label className="cw-domain-field">
            {t("models.weights.loraScale")}
            <input
              inputMode="decimal"
              value={item.scale}
              disabled={filling}
              onChange={(event) => lora(index, { scale: event.target.value })}
            />
          </label>
          <button
            type="button"
            className="cw-settings-button"
            aria-label={t("models.weights.removeLora", { index: index + 1 })}
            disabled={filling}
            onClick={() => patch({ lora: draft.lora.filter((_, row) => row !== index) })}
          >
            {t("models.weights.remove")}
          </button>
        </div>
      ))}
      <div className="cw-capability-actions">
        {!draft.lora.length && (
          <button
            type="button"
            className="cw-settings-button"
            disabled={filling}
            onClick={() => patch({ lora: [{ name: "", path: "", scale: "1" }] })}
          >
            {t("models.weights.addLora")}
          </button>
        )}
        {!fast && (
          <button type="button" className="cw-settings-button" disabled={filling} onClick={() => void fill()}>
            {t("models.weights.fill")}
          </button>
        )}
      </div>
      {!fast && (
        <>
          <label className="cw-domain-checkbox">
            <input
              type="checkbox"
              checked={draft.merged}
              disabled={filling}
              onChange={(event) => patch({ merged: event.target.checked })}
            />
            {t("models.weights.merged")}
          </label>
          {number("steps", t("models.weights.steps"))}
          {number("flowShift", t("models.weights.flowShift"))}
          {number("audioFlowShift", t("models.weights.audioFlowShift"))}
          <label className="cw-domain-field">
            {t("models.weights.sampler")}
            <select
              value={draft.sampler}
              disabled={filling}
              onChange={(event) => patch({ sampler: event.target.value as H3WeightsDraft["sampler"] })}
            >
              <option value="">{t("models.weights.serverDefault")}</option>
              {H3_SAMPLERS.map((sampler) => (
                <option key={sampler} value={sampler}>
                  {sampler}
                </option>
              ))}
            </select>
          </label>
          {preset.preset && (
            <p className="cw-model-note">
              {t("models.weights.detected", { name: t(presetKey(preset.preset)) })}
            </p>
          )}
        </>
      )}
      {preset.warnings.length > 0 && (
        <ul className="cw-h3-weights-warnings" aria-label={t("models.weights.warnings")}>
          {preset.warnings.map((code) => (
            <li key={code}>{t(warningKey(code))}</li>
          ))}
        </ul>
      )}
      {(error || readError) && (
        <p role="alert" className="cw-model-feedback">
          {error || readError}
        </p>
      )}
    </details>
  );
}
