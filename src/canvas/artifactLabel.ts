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

export function artifactDetail(version: ArtifactVersion): string {
  return version.track ?? version.variant ?? "";
}

export function adoptableVersion(version: ArtifactVersion): boolean {
  return !version.role || version.role === "primary";
}
