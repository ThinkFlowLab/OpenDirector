import type { ModelConfigInput } from "../../backend/models.ts";
import type { ModelConfig } from "../../backend/rules.ts";
import type { MessageKey } from "../../i18n/types.ts";
import { PROVIDER_PRESETS } from "./providerPresets.ts";

/** The two connection types the backend stores for every model service. */
export type ConnectionType = ModelConfigInput["connectionType"];

/** Both choices offered in the connection form, with the labels they already have. */
export const CONNECTION_TYPE_OPTIONS: readonly {
  value: ConnectionType;
  labelKey: MessageKey;
}[] = [
  { value: "api", labelKey: "models.service.providerApi" },
  { value: "self_hosted", labelKey: "models.service.selfHosted" },
];

/**
 * The type a new connection starts with. The chosen preset decides it, and an
 * unknown or missing preset is a provider API: an address alone is no evidence
 * of a self-hosted deployment.
 */
export function presetConnectionType(presetId: string | undefined): ConnectionType {
  return PROVIDER_PRESETS.find((preset) => preset.id === presetId)?.connectionType ?? "api";
}

/** A draft opens on the stored type of a saved connection and on the preset type of a new one. */
export function initialConnectionType(
  existing: Pick<ModelConfig, "connectionType"> | undefined,
  presetId: string,
): ConnectionType {
  return existing ? savedConnectionType(existing) : presetConnectionType(presetId);
}

/**
 * The type a save writes. The selected value is stored as it is; a value the
 * backend does not accept is stored as a provider API, never as self-hosted.
 */
export function savedConnectionType(value: { connectionType?: string | null }): ConnectionType {
  return value.connectionType === "self_hosted" ? "self_hosted" : "api";
}
