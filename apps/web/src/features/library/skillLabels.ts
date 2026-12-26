import type { Translate } from "../../i18n/I18nProvider.ts";
import type { MessageKey } from "../../i18n/types.ts";
import type { SkillContract } from "../../contracts/generated.ts";

export type SkillSourceValue = "builtin" | "user" | "project" | "workspace";

const SOURCE_KEYS: Record<SkillSourceValue, MessageKey> = {
  builtin: "library.skills.source.builtin",
  user: "library.skills.source.user",
  project: "library.skills.source.project",
  workspace: "library.skills.source.workspace",
};

const TRUST_KEYS: Record<string, MessageKey> = {
  builtin: "library.skills.badge.script.builtin",
  confirmed: "library.skills.badge.script.confirmed",
  untrusted: "library.skills.badge.script.untrusted",
};

export function skillSourceLabel(value: string, t: Translate) {
  return t(SOURCE_KEYS[value as SkillSourceValue] ?? "library.skills.source.user");
}

export function skillLayerLabel(value: string, t: Translate) {
  return skillSourceLabel(value, t);
}

export function skillTrustLabel(value: string, t: Translate) {
  return t(TRUST_KEYS[value] ?? "library.skills.badge.script.untrusted");
}

export function skillSurfaceLabel(value: "selectable" | "dependency", t: Translate) {
  return t(value === "selectable" ? "library.skills.surface.selectable" : "library.skills.surface.dependency");
}

export function localizedSkillText(
  contract: SkillContract | null | undefined,
  field: "displayName" | "description",
  locale: string,
  fallback: string,
) {
  const values = contract?.[field];
  if (!values) return fallback;
  return values[locale] ?? values["en-US"] ?? fallback;
}
