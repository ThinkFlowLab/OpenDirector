import { json, request, responseError, sessionFetch, type ApiError } from "../../backend/api.ts";
import type {
  SkillDetail,
  SkillList,
  SkillMutationReceipt,
  SkillPreviewResult,
} from "../../contracts/generated.ts";
import type { Translate } from "../../i18n/I18nProvider";
import type { MessageKey } from "../../i18n/types";

export type {
  SkillContract,
  SkillContractResource,
  SkillDetail,
  SkillList,
  SkillMetadata,
  SkillMutationReceipt,
  SkillPreviewResult,
  SkillResource,
  SkillResourceContent,
  SkillSummary,
  SkillVersionRecord,
} from "../../contracts/generated.ts";

export type SkillSourceFilter = "all" | "builtin" | "user" | "project" | "workspace";

export const SKILLS_CHANGED_EVENT = "opendirector:skills-changed";

export function notifySkillsChanged() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(SKILLS_CHANGED_EVENT));
}

export function subscribeSkillsChanged(listener: () => void) {
  if (typeof window === "undefined") return () => {};
  window.addEventListener(SKILLS_CHANGED_EVENT, listener);
  return () => window.removeEventListener(SKILLS_CHANGED_EVENT, listener);
}

function queryString(params: Record<string, string | number | undefined | null>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  const text = search.toString();
  return text ? `?${text}` : "";
}

export type SkillListQuery = {
  source?: SkillSourceFilter;
  layer?: string;
  projectId?: string;
  search?: string;
  limit?: number;
  cursor?: string | null;
};

export function skillListPath(options: SkillListQuery = {}) {
  return `/library/skills${queryString({
    source:
      options.source && options.source !== "all" && options.source !== "workspace"
        ? options.source
        : undefined,
    layer:
      options.layer ??
      (options.source === "workspace" ? "workspace" : options.source === "project" ? "project" : undefined),
    projectId: options.projectId,
    search: options.search,
    limit: options.limit,
    cursor: options.cursor ?? undefined,
  })}`;
}

export function listSkills(options: SkillListQuery = {}, signal?: AbortSignal) {
  return request<SkillList>(skillListPath(options), { signal });
}

export async function fetchSkillPage(
  options: SkillListQuery,
  onStale?: () => void,
  load: (query: SkillListQuery) => Promise<SkillList> = listSkills,
) {
  try {
    return { page: await load(options), retried: false };
  } catch (reason) {
    if (!onStale || (reason as Partial<ApiError> | null)?.code !== "skill_cursor_stale") throw reason;
    onStale();
    return { page: await load({ ...options, cursor: null }), retried: true };
  }
}

export type SkillDocumentInput = {
  content: string;
  encoding: "utf8" | "base64";
  format: "auto" | "text" | "zip";
};

export function previewSkill(
  input: SkillDocumentInput & { projectId?: string | null; skillId?: string | null },
  signal?: AbortSignal,
) {
  return request<SkillPreviewResult>(
    `/library/skills/preview${queryString({ projectId: input.projectId, skillId: input.skillId })}`,
    { ...json("POST", input), signal },
  );
}

export function importSkill(
  input: SkillDocumentInput & {
    operationId: string;
    skillId?: string | null;
    expectedVersion?: number | null;
  },
  signal?: AbortSignal,
) {
  return request<SkillMutationReceipt>(
    `/library/skills/import${queryString({
      operationId: input.operationId,
      skillId: input.skillId,
      expectedVersion: input.expectedVersion,
    })}`,
    { ...json("POST", input), signal },
  );
}

export function getSkill(
  skillId: string,
  options: { version?: number | null; projectId?: string | null } = {},
  signal?: AbortSignal,
) {
  return request<SkillDetail>(
    `/library/skills/${encodeURIComponent(skillId)}${queryString({
      version: options.version,
      projectId: options.projectId,
    })}`,
    { signal },
  );
}

export function trustSkill(
  skillId: string,
  input: {
    operationId: string;
    expectedVersion: number;
    documentFingerprint: string;
    projectId?: string | null;
  },
) {
  return request<SkillMutationReceipt>(
    `/library/skills/${encodeURIComponent(skillId)}/trust`,
    json("POST", input),
  );
}

export function deleteSkill(
  skillId: string,
  input: { operationId: string; expectedVersion: number },
) {
  return request<SkillMutationReceipt>(
    `/library/skills/${encodeURIComponent(skillId)}`,
    { ...json("DELETE", input) },
  );
}

function exportFilename(header: string | null, fallback: string) {
  if (!header) return fallback;
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header)?.[1];
  if (utf8) {
    try {
      return decodeURIComponent(utf8);
    } catch {}
  }
  return /filename="([^"]+)"/i.exec(header)?.[1] ?? fallback;
}

export async function exportSkill(
  skillId: string,
  options: { version?: number | null; projectId?: string | null } = {},
) {
  const response = await sessionFetch(
    `/library/skills/${encodeURIComponent(skillId)}/export${queryString({
      version: options.version,
      projectId: options.projectId,
    })}`,
  );
  if (!response.ok) throw await responseError(response);
  const blob = await response.blob();
  return {
    blob,
    filename: exportFilename(response.headers.get("content-disposition"), "skill.zip"),
  };
}

export function downloadSkillExport(file: { blob: Blob; filename: string }) {
  const url = URL.createObjectURL(file.blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = file.filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

const SKILL_ERROR_KEYS: Record<string, MessageKey> = {
  skill_cursor_stale: "library.skills.error.cursorStale",
  skill_version_conflict: "library.skills.error.versionConflict",
  skill_name_conflict: "library.skills.error.nameConflict",
  skill_builtin_name_conflict: "library.skills.error.builtinNameConflict",
  skill_name_changed: "library.skills.error.nameChanged",
  skill_read_only: "library.skills.error.readOnly",
  skill_stale: "library.skills.error.skillStale",
  skill_script_untrusted: "library.skills.error.scriptUntrusted",
  skill_trust_not_required: "library.skills.error.trustNotRequired",
  skill_not_found: "library.skills.error.notFound",
  skill_version_not_found: "library.skills.error.versionNotFound",
  skill_contract_invalid: "library.skills.error.contractInvalid",
  skill_format_invalid: "library.skills.error.formatInvalid",
  skill_too_large: "library.skills.error.tooLarge",
  skill_export_unsupported: "library.skills.error.exportUnsupported",
  skill_operation_conflict: "library.skills.error.operationConflict",
  skill_source_stale: "library.skills.error.sourceStale",
};

export function skillErrorText(error: unknown, t: Translate) {
  const code = (error as Partial<ApiError> | null)?.code;
  if (code && code in SKILL_ERROR_KEYS) return t(SKILL_ERROR_KEYS[code]);
  return error instanceof Error ? error.message : t("library.skills.error.failed");
}

export function previewUpdateTarget(preview: SkillPreviewResult) {
  if (preview.target) return { id: preview.target.id, version: preview.target.version };
  const match = preview.matches.find((item) => item.source === "user" && !item.readOnly);
  return match ? { id: match.id, version: match.version } : null;
}

export function skillVersionOptions(detail: SkillDetail) {
  const versions = [...detail.versions];
  if (!versions.includes(detail.version)) versions.push(detail.version);
  return versions.sort((left, right) => right - left);
}

export function latestSkillVersion(detail: SkillDetail) {
  return skillVersionOptions(detail)[0];
}
