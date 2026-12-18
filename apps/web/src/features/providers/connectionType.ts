import type { ModelConfigInput } from "../../backend/models.ts";
import type { ModelConfig } from "../../backend/rules.ts";
import type { MessageKey } from "../../i18n/types.ts";
import { PROVIDER_PRESETS } from "./providerPresets.ts";

export type ConnectionType = ModelConfigInput["connectionType"];

export const CONNECTION_TYPE_OPTIONS: readonly {
  value: ConnectionType;
  labelKey: MessageKey;
}[] = [
  { value: "api", labelKey: "models.service.providerApi" },
  { value: "self_hosted", labelKey: "models.service.selfHosted" },
];

export function presetConnectionType(presetId: string | undefined): ConnectionType {
  return PROVIDER_PRESETS.find((preset) => preset.id === presetId)?.connectionType ?? "api";
}

export function initialConnectionType(
  existing: Pick<ModelConfig, "connectionType"> | undefined,
  presetId: string,
): ConnectionType {
  return existing ? savedConnectionType(existing) : presetConnectionType(presetId);
}

export function savedConnectionType(value: { connectionType?: string | null }): ConnectionType {
  return value.connectionType === "self_hosted" ? "self_hosted" : "api";
}
