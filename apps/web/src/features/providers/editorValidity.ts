import type { H3WeightsDraft } from "../../backend/h3Weights.ts";
import type { VideoCapabilityDraft } from "./VideoCapabilitiesEditor";

export interface H3WeightsEdit {
  weightDraft?: H3WeightsDraft;
  readIssue?: { request: string; message: string; refused: boolean } | null;
  weightError?: string;
}

export interface ModelEdit extends H3WeightsEdit {
  outputDraft?: VideoCapabilityDraft;
  outputError?: string;
}

export function patchModelEdit(edits: ReadonlyMap<string, ModelEdit>, id: string, patch: ModelEdit) {
  return new Map(edits).set(id, { ...edits.get(id), ...patch });
}

export function modelEditError(edits: ReadonlyMap<string, ModelEdit>, selected: readonly string[]) {
  for (const id of selected) {
    const edit = edits.get(id);
    const message = edit?.outputError || edit?.weightError;
    if (message) return `${id} · ${message}`;
  }
  return "";
}
