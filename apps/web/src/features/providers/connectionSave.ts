import type { ConnectionSaveRequest } from "../../backend/models.ts";
import { connectionSaveChoice } from "./connectionType.ts";

export type ConnectionSaveDraft = Omit<ConnectionSaveRequest, "providerId"> & {
  providerId: string | null;
};

export function connectionSaveDraft(input: {
  url: string;
  apiKey: string;
  connectionType: ConnectionSaveRequest["connectionType"];
  selfHostedOptIn: boolean;
  authMode: ConnectionSaveRequest["authMode"];
  proxyMode: ConnectionSaveRequest["proxyMode"];
  capabilityAutoCheck: boolean;
  providerId: string | null;
  entries: ConnectionSaveRequest["entries"];
}): ConnectionSaveDraft {
  return {
    url: input.url,
    apiKey: input.apiKey,
    connectionType: input.connectionType,
    selfHostedOptIn: connectionSaveChoice(input),
    authMode: input.authMode,
    proxyMode: input.proxyMode,
    capabilityAutoCheck: input.capabilityAutoCheck,
    providerId: input.providerId,
    entries: input.entries,
  };
}

export function connectionSaveAttempt(
  draft: ConnectionSaveDraft,
  submitted?: { signature: string; request: ConnectionSaveRequest },
): { signature: string; request: ConnectionSaveRequest } {
  const signature = JSON.stringify(draft);
  if (submitted && submitted.signature === signature) return submitted;
  return {
    signature,
    request: {
      ...draft,
      providerId: draft.providerId || undefined,
      requestId: crypto.randomUUID(),
      previousRequestId: submitted?.request.requestId,
    },
  };
}
