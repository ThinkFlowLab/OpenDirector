import type { MessageKey } from "../i18n/types.ts";

export interface ArtifactVersion {
  role?: string | null;
  variant?: string | null;
  track?: string | null;
}

const ROLES: Record<string, MessageKey> = {
  audio_track: "canvasNodes.version.artifact.audio_track",
  subtitle: "canvasNodes.version.artifact.subtitle",
  dubbed_video: "canvasNodes.version.artifact.dubbed_video",
};

export function artifactRoleKey(version: ArtifactVersion): MessageKey | null {
  return version.role && version.role !== "primary"
    ? (ROLES[version.role] ?? null)
    : null;
}

const DETAILS: Record<string, MessageKey> = {
  "speaker": "canvasNodes.version.artifact.speaker",
  "sfx": "canvasNodes.version.artifact.sfx",
  "bgm": "canvasNodes.version.artifact.bgm",
  "composite": "canvasNodes.version.artifact.composite",
  "target_srt": "canvasNodes.version.artifact.target_subtitle",
  "target_jsonl": "canvasNodes.version.artifact.target_jsonl",
  "source_srt": "canvasNodes.version.artifact.source_subtitle",
  "source_jsonl": "canvasNodes.version.artifact.source_jsonl",
};

export function artifactDetail(version: ArtifactVersion): string {
  return version.track ?? version.variant ?? "";
}

/** Localized name for a known provider track or subtitle scope, raw text otherwise. */
export function artifactDetailKey(version: ArtifactVersion): MessageKey | null {
  if (version.track) {
    return DETAILS[version.track.split(":", 1)[0]] ?? null;
  }
  return version.variant ? (DETAILS[version.variant] ?? null) : null;
}

export function adoptableVersion(version: ArtifactVersion): boolean {
  return !version.role || version.role === "primary";
}
