import { useId, useState, type FormEvent } from "react";
import { errorMessage } from "../backend/api.ts";
import {
  MODEL_KINDS,
  type BackendModels,
  type ConnectionKind,
  type ConnectionSaveReceipt,
  type ModelOptions,
} from "../backend/models.ts";
import type { ModelConfig } from "../backend/rules.ts";
import { useT } from "../i18n/I18nProvider";
import type { MessageKey } from "../i18n/types";
import { CanvasIcon } from "./CanvasIcon";
import { PROTOCOL_OPTIONS, protocolLabel } from "./modelProtocols";
import { serviceProtocol } from "./providerPresets";

type Protocol = NonNullable<ModelConfig["protocol"]>;
type KindState = {
  enabled: boolean;
  protocol: Protocol;
  protocolChosen: boolean;
  models: string[];
  selected: string[];
  error: string;
  fetched: boolean;
};
export type ConnectionKindDraft = {
  enabled: boolean;
  protocol?: Protocol;
  models?: string[];
  selected?: string[];
};
export type ConnectionDraft = {
  url?: string;
  apiKey?: string;
  connectionType?: "api" | "self_hosted";
  authMode?: "none" | "bearer";
  proxyMode?: "system" | "direct";
  capabilityAutoCheck?: boolean;
};

const REJECT_REASONS: Record<string, MessageKey> = {
  invalid_input: "models.connection.rejectReason.invalidInput",
  connection_entry_invalid: "models.connection.rejectReason.invalidInput",
  bigmodel_video_model: "models.connection.rejectReason.invalidInput",
  bigmodel_video_output: "models.connection.rejectReason.invalidInput",
  kling_model: "models.connection.rejectReason.invalidInput",
  kling_mode: "models.connection.rejectReason.invalidInput",
  kling_aspect: "models.connection.rejectReason.invalidInput",
  kling_prompt: "models.connection.rejectReason.invalidInput",
  kling_output: "models.connection.rejectReason.invalidInput",
  higgsfield_model: "models.connection.rejectReason.invalidInput",
  higgsfield_mode: "models.connection.rejectReason.invalidInput",
  higgsfield_parameters: "models.connection.rejectReason.invalidInput",
  higgsfield_output: "models.connection.rejectReason.invalidInput",
  minimax_speech_model: "models.connection.rejectReason.invalidInput",
  model_storage_invalid: "models.connection.rejectReason.invalidInput",
  model_storage_incomplete: "models.connection.rejectReason.invalidInput",
  not_found: "models.connection.rejectReason.notFound",
  model_list_http_error: "models.connection.rejectReason.serviceRejected",
};
const DISCOVERY_REASONS: Record<string, MessageKey> = {
  not_found: "models.connection.discoveryNotFound",
  model_list_http_error: "models.connection.discoveryRejected",
};

function supportedProtocol(
  kind: ConnectionKind,
  protocol: ModelConfig["protocol"] | undefined,
): Protocol | undefined {
  return protocol && PROTOCOL_OPTIONS[kind].some(([value]) => value === protocol)
    ? protocol
    : undefined;
}

function initialKindStates(
  draft: Partial<Record<ConnectionKind, ConnectionKindDraft>> | undefined,
  url: string,
  models: ModelConfig[],
): Record<ConnectionKind, KindState> {
  const state = {} as Record<ConnectionKind, KindState>;
  for (const { id } of MODEL_KINDS) {
    const value = draft?.[id];
    state[id] = {
      enabled: value?.enabled ?? (!draft && id === "agent"),
      protocol:
        value?.protocol ??
        supportedProtocol(id, serviceProtocol(models, id, url)) ??
        PROTOCOL_OPTIONS[id][0][0],
      protocolChosen: Boolean(value?.protocol),
      models: value?.models ?? [],
      selected: value?.selected ?? [],
      error: "",
      fetched: Boolean(value?.models?.length),
    };
  }
  return state;
}

export function ModelConnectionForm({
  catalog,
  onClose,
  onSaved,
  initial,
  initialKinds,
}: {
  catalog: BackendModels;
  onClose: () => void;
  onSaved?: (receipt: ConnectionSaveReceipt) => void;
  initial?: ConnectionDraft;
  initialKinds?: Partial<Record<ConnectionKind, ConnectionKindDraft>>;
}) {
  const t = useT();
  const fieldId = useId();
  const [url, setUrl] = useState(initial?.url ?? "");
  const [apiKey, setApiKey] = useState(initial?.apiKey ?? "");
  const [showKey, setShowKey] = useState(false);
  const [authMode, setAuthMode] = useState<"none" | "bearer">(initial?.authMode ?? "bearer");
  const [connectionType, setConnectionType] = useState<"api" | "self_hosted">(initial?.connectionType ?? "api");
  const [proxyMode, setProxyMode] = useState<"system" | "direct">(initial?.proxyMode ?? "direct");
  const [capabilityAutoCheck, setCapabilityAutoCheck] = useState(initial?.capabilityAutoCheck ?? true);
  const [kinds, setKinds] = useState(() =>
    initialKindStates(initialKinds, initial?.url ?? "", catalog.models),
  );
  const [discovering, setDiscovering] = useState(false);
  const [discoveryError, setDiscoveryError] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState<ConnectionSaveReceipt | null>(null);
  const enabled = (Object.keys(kinds) as ConnectionKind[]).filter((kind) => kinds[kind].enabled);
  const retrying = new Set(receipt?.rejected.map((item) => item.kind) ?? []);
  const selectedCount = enabled
    .filter((kind) => !retrying.size || retrying.has(kind))
    .reduce((total, kind) => total + kinds[kind].selected.length, 0);
  const locked = busy || discovering;
  const update = (kind: ConnectionKind, patch: Partial<KindState>) =>
    setKinds((current) => ({ ...current, [kind]: { ...current[kind], ...patch } }));
  const resetDiscovery = () =>
    setKinds((current) => {
      const next = {} as Record<ConnectionKind, KindState>;
      for (const kind of Object.keys(current) as ConnectionKind[])
        next[kind] = { ...current[kind], models: [], selected: [], error: "", fetched: false };
      return next;
    });

  const discover = async () => {
    if (locked || !enabled.length) return;
    setDiscovering(true);
    setDiscoveryError("");
    setError("");
    try {
      const { results } = await catalog.discoverConnectionModels({
        url,
        apiKey: authMode === "none" ? "" : apiKey,
        connectionType,
        authMode,
        proxyMode,
        kinds: enabled.map((kind) => ({ kind, protocol: kinds[kind].protocol })),
      });
      setKinds((current) => {
        const next = { ...current };
        for (const result of results) {
          const state = next[result.kind];
          if (!state) continue;
          next[result.kind] = {
            ...state,
            models: result.models,
            selected: result.error ? [] : result.models.filter((id) => state.selected.includes(id)),
            error: result.error?.code ?? "",
            fetched: !result.error,
          };
        }
        return next;
      });
      if (results.every((result) => result.error)) setDiscoveryError(t("models.connection.discoveryFailed"));
    } catch (failure) {
      setDiscoveryError(errorMessage(failure));
    } finally {
      setDiscovering(false);
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (locked) return;
    const entries = enabled
      .filter((kind) => kinds[kind].selected.length && (!retrying.size || retrying.has(kind)))
      .map((kind) => {
        const modelIds = kinds[kind].selected;
        const modelOptions: Record<string, ModelOptions> | undefined =
          kind === "agent"
            ? Object.fromEntries(
                modelIds.map((id) => [id, { inputModalities: ["text", "image"] }]),
              )
            : undefined;
        return {
          kind,
          protocol: kinds[kind].protocol,
          modelIds,
          ...(modelOptions ? { modelOptions } : {}),
        };
      });
    if (!entries.length) {
      setError(t("models.connection.selectAtLeastOne"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const saved = await catalog.saveConnection({
        url,
        apiKey: authMode === "none" ? "" : apiKey,
        connectionType,
        authMode,
        proxyMode,
        capabilityAutoCheck,
        providerId: receipt?.providerId,
        entries,
      });
      setReceipt(saved);
      if (!saved.rejected.length) onSaved?.(saved);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="cw-model-editor cw-connection-editor"
      aria-label={t("models.connection.title")}
      autoComplete="off"
      onSubmit={(event) => void submit(event)}
    >
      <header className="cw-model-editor-header">
        <button type="button" className="cw-settings-button cw-settings-button-icon"
          aria-label={t("models.connection.back")} onClick={onClose} disabled={locked}>
          <CanvasIcon name="back" size={18} />
        </button>
        <div>
          <h3>{t("models.connection.title")}</h3>
          <p>{t("models.connection.subtitle")}</p>
        </div>
      </header>
      <div className="cw-model-editor-scroll">
        <p className="cw-model-note">{t("models.connection.hint")}</p>
        <fieldset className="cw-model-connection" aria-label={t("models.service.connectionInfo")} disabled={locked}>
          <div className="cw-model-connection-field">
            <label>
              {t("models.service.url")}
              <input type="url" required maxLength={2048} value={url}
                placeholder={t("models.service.urlPlaceholder")}
                onChange={(event) => {
                  const next = event.target.value;
                  resetDiscovery();
                  setUrl(next);
                  setKinds((current) => {
                    let changed = false;
                    const matched = { ...current };
                    for (const kind of Object.keys(current) as ConnectionKind[]) {
                      if (current[kind].protocolChosen) continue;
                      const protocol =
                        supportedProtocol(
                          kind,
                          serviceProtocol(catalog.models, kind, next),
                        ) ?? PROTOCOL_OPTIONS[kind][0][0];
                      if (protocol !== current[kind].protocol) {
                        matched[kind] = { ...current[kind], protocol };
                        changed = true;
                      }
                    }
                    return changed ? matched : current;
                  });
                }} />
            </label>
          </div>
          <div className="cw-model-connection-field">
            <label>
              {t("models.service.connectionType")}
              <select
                value={connectionType}
                onChange={(event) => {
                  resetDiscovery();
                  setConnectionType(event.currentTarget.value as "api" | "self_hosted");
                }}
              >
                <option value="api">{t("models.service.providerApi")}</option>
                <option value="self_hosted">{t("models.service.selfHosted")}</option>
              </select>
            </label>
          </div>
          <div className="cw-model-connection-field">
            <label>
              {t("models.service.proxyMode")}
              <select value={proxyMode} onChange={(event) => {
                resetDiscovery();
                setProxyMode(event.currentTarget.value as "system" | "direct");
              }}>
                <option value="system">{t("models.service.proxySystem")}</option>
                <option value="direct">{t("models.service.proxyDirect")}</option>
              </select>
            </label>
          </div>
          <div className="cw-model-connection-field">
            <label>
              <input type="checkbox" checked={capabilityAutoCheck}
                onChange={(event) => setCapabilityAutoCheck(event.target.checked)} />
              {t("availability.autoCheck")}
            </label>
          </div>
        </fieldset>
        <fieldset className="cw-model-connection cw-provider-key" disabled={locked}>
          <div className="cw-model-key-heading">
            <label htmlFor={`${fieldId}-key`}>API Key</label>
            <label className="cw-model-no-auth">
              <input type="checkbox" checked={authMode === "none"}
                onChange={(event) => {
                  resetDiscovery();
                  setAuthMode(event.currentTarget.checked ? "none" : "bearer");
                }} />
              {t("models.service.noKey")}
            </label>
          </div>
          <div className="cw-model-key-input">
            <input id={`${fieldId}-key`} type={showKey ? "text" : "password"}
              disabled={authMode === "none"} required={authMode === "bearer"}
              maxLength={8192} value={authMode === "none" ? "" : apiKey} autoComplete="off" spellCheck={false}
              placeholder={authMode === "none" ? t("models.service.noAuthPlaceholder") : t("models.service.apiKeyPlaceholder")}
              onChange={(event) => {
                resetDiscovery();
                setApiKey(event.target.value);
              }} />
            <button type="button" disabled={authMode === "none"}
              aria-label={showKey ? t("models.service.hideKey") : t("models.service.showKey")}
              onClick={() => setShowKey(!showKey)}>
              {showKey ? t("models.service.hide") : t("models.service.show")}
            </button>
          </div>
        </fieldset>
        <fieldset className="cw-connection-kinds" aria-label={t("models.connection.kindsLabel")} disabled={locked}>
          <legend>{t("models.connection.kindsLabel")}</legend>
          {MODEL_KINDS.map((spec) => {
            const state = kinds[spec.id];
            const kindLabel = t(spec.labelKey);
            return (
              <section key={spec.id} className="cw-connection-kind" aria-label={kindLabel}>
                <div className="cw-connection-kind-top">
                  <label className="cw-connection-kind-toggle">
                    <input type="checkbox" checked={state.enabled}
                      onChange={(event) => update(spec.id, { enabled: event.currentTarget.checked })} />
                    <strong>{kindLabel}</strong>
                  </label>
                  {state.enabled && (PROTOCOL_OPTIONS[spec.id].length > 1 ? (
                    <label className="cw-connection-kind-protocol">
                      {t("models.connection.protocol")}
                      <select value={state.protocol}
                        onChange={(event) => update(spec.id, { protocol: event.currentTarget.value as Protocol, protocolChosen: true, models: [], selected: [], fetched: false, error: "" })}>
                        {PROTOCOL_OPTIONS[spec.id].map(([protocol]) => (
                          <option key={protocol} value={protocol}>{t(protocolLabel(spec.id, protocol))}</option>
                        ))}
                      </select>
                    </label>
                  ) : (
                    <span className="cw-connection-kind-protocol">
                      {t("models.connection.protocol")}
                      <span className="cw-connection-kind-protocol-value">
                        {t(protocolLabel(spec.id, state.protocol))}
                      </span>
                    </span>
                  ))}
                  {state.enabled && state.fetched && (
                    <span className="cw-connection-kind-count">
                      {t("models.connection.kindSelected", { count: state.selected.length })}
                    </span>
                  )}
                </div>
                {state.enabled && state.error && (
                  <p className="cw-model-feedback" role="alert">
                    {t(DISCOVERY_REASONS[state.error] ?? "models.connection.discoveryError")}
                  </p>
                )}
                {state.enabled && state.models.length > 0 && (
                  <div className="cw-connection-kind-models" role="group" aria-label={t("models.connection.modelsFor", { kind: kindLabel })}>
                    {state.models.map((id) => (
                      <label key={id} className="cw-connection-model">
                        <input type="checkbox" checked={state.selected.includes(id)}
                          onChange={(event) => update(spec.id, {
                            selected: event.currentTarget.checked
                              ? [...state.selected, id]
                              : state.selected.filter((item) => item !== id),
                          })} />
                        {id}
                      </label>
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </fieldset>
        {discoveryError && <p className="cw-model-feedback" role="alert">{discoveryError}</p>}
        {receipt && (
          <div className="cw-connection-receipt" role="status">
            <p>{t("models.connection.savedKinds", {
              count: new Set(receipt.saved.map((item) => item.kind)).size,
            })}</p>
            {receipt.rejected.length > 0 && (
              <ul>
                {receipt.rejected.map((item) => (
                  <li key={item.kind}>{t("models.connection.rejected", {
                    kind: t(MODEL_KINDS.find((spec) => spec.id === item.kind)?.labelKey ?? "models.category.agent"),
                    reason: t(REJECT_REASONS[item.code] ?? "models.connection.rejectReason.generic"),
                  })}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
      <footer className="cw-model-editor-footer">
        <p className="cw-model-note" role="status">
          {selectedCount
            ? t("models.service.willEnable", { count: selectedCount })
            : t("models.connection.selectAtLeastOne")}
        </p>
        <button type="button" className="cw-settings-button" disabled={locked} onClick={onClose}>
          {t("models.service.cancel")}
        </button>
        <button type="button" className="cw-settings-button" disabled={locked || !enabled.length}
          onClick={() => void discover()}>
          {t("models.connection.discover")}
        </button>
        <button type="submit" className="cw-settings-button cw-settings-button-primary"
          disabled={locked || selectedCount === 0}>
          {receipt?.rejected.length ? t("models.connection.retryFailed") : t("models.connection.save")}
        </button>
        {error && <p className="cw-model-feedback" role="alert">{error}</p>}
      </footer>
    </form>
  );
}
