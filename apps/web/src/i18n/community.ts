import { builtInCommunityLocales } from "./community/index.ts";
import criticalKeys from "./community/critical-keys.json" with { type: "json" };
import { sourceFingerprint } from "./fingerprint.ts";
import type {
  Locale,
  MessageEntry,
  MessageKey,
  TextDirection,
} from "./types.ts";

export type CommunityLocaleDefinition = {
  locale: Locale;
  direction: TextDirection;
  displayName?: string;
  messages: Record<string, MessageEntry>;
  sourceFingerprints: Record<string, string>;
};

const registry = new Map<string, CommunityLocaleDefinition>();
const critical = new Set<string>(criticalKeys as string[]);

export function registerCommunityLocale(
  definition: CommunityLocaleDefinition,
): void {
  if (
    !definition ||
    typeof definition.locale !== "string" ||
    !definition.locale ||
    definition.locale === "zh-CN" ||
    definition.locale === "en-US"
  ) {
    throw new Error("Community locale must use a non-official locale code");
  }
  if (definition.direction !== "ltr" && definition.direction !== "rtl") {
    throw new Error(`Invalid direction for ${definition.locale}`);
  }
  if (!definition.messages || typeof definition.messages !== "object") {
    throw new Error(`Missing messages for ${definition.locale}`);
  }
  registry.set(definition.locale, {
    ...definition,
    sourceFingerprints: definition.sourceFingerprints ?? {},
  });
}

export function unregisterCommunityLocale(locale: string): boolean {
  return registry.delete(locale);
}

export function getCommunityLocale(
  locale: string,
): CommunityLocaleDefinition | undefined {
  return registry.get(locale);
}

export function listCommunityLocales(): CommunityLocaleDefinition[] {
  return [...registry.values()];
}

export function isCommunityLocale(locale: unknown): locale is Locale {
  return typeof locale === "string" && registry.has(locale);
}

export function directionForLocale(locale: Locale): TextDirection {
  return registry.get(locale)?.direction ?? "ltr";
}

export function supportedLocales(): Locale[] {
  return ["zh-CN", "en-US", ...registry.keys()];
}

export function communityLocaleLabel(locale: Locale): string | undefined {
  return registry.get(locale)?.displayName ?? (registry.has(locale) ? locale : undefined);
}

export function isCriticalMessage(key: MessageKey | string): boolean {
  return critical.has(key);
}

const PLURAL_FORMS = ["zero", "one", "two", "few", "many", "other"];

function pluralCategories(locale: string): string[] | null {
  try {
    return [...new Intl.PluralRules(locale).resolvedOptions().pluralCategories].sort();
  } catch {
    return null;
  }
}

function placeholdersOf(template: string): Set<string> | null {
  if (/\{\{|\}\}/.test(template) || /\{[A-Za-z_]\w*\s*,/.test(template)) return null;
  const stripped = template.replace(/\{[A-Za-z_]\w*\}/g, "");
  if (/[{}]/.test(stripped)) return null;
  return new Set([...template.matchAll(/\{([A-Za-z_]\w*)\}/g)].map((match) => match[1]));
}

function samePlaceholders(a: Set<string>, b: Set<string>): boolean {
  return a.size === b.size && [...a].every((item) => b.has(item));
}

function placeholdersCompatible(sourceText: string, translationText: string): boolean {
  const source = placeholdersOf(sourceText);
  const translation = placeholdersOf(translationText);
  return Boolean(source && translation && samePlaceholders(source, translation));
}

export function entryCompatibleWithSource(
  sourceEntry: MessageEntry,
  translation: MessageEntry,
  locale: Locale,
): boolean {
  if (typeof sourceEntry === "string") {
    return typeof translation === "string" &&
      placeholdersCompatible(sourceEntry, translation);
  }
  if (!sourceEntry || typeof sourceEntry !== "object") return false;
  const sourceRecord = sourceEntry as Record<string, string | undefined>;
  if (typeof translation === "string") {
    const categories = pluralCategories(locale) ?? [];
    if (!(categories.length === 1 && categories[0] === "other")) return false;
    return placeholdersCompatible(String(sourceRecord.other ?? ""), translation);
  }
  if (!translation || typeof translation !== "object") return false;
  const categories = pluralCategories(locale) ?? [];
  for (const category of categories) {
    if (!Object.hasOwn(translation, category)) return false;
  }
  for (const [form, value] of Object.entries(translation)) {
    if (!PLURAL_FORMS.includes(form) || typeof value !== "string") return false;
    const sourceText = String(sourceRecord[form] ?? sourceRecord.other ?? "");
    const sourcePlaceholders = placeholdersOf(sourceText);
    const actualPlaceholders = placeholdersOf(value);
    if (!sourcePlaceholders || !actualPlaceholders) return false;
    if (samePlaceholders(sourcePlaceholders, actualPlaceholders)) continue;
    if (form === "zero" || form === "one" || form === "two") {
      const withoutCount = new Set([...sourcePlaceholders].filter((name) => name !== "count"));
      if (samePlaceholders(withoutCount, actualPlaceholders)) continue;
    }
    return false;
  }
  return true;
}

export function resolveCommunityEntry(
  locale: Locale,
  key: string,
  sourceEntry: MessageEntry | undefined,
): MessageEntry | undefined {
  const definition = registry.get(locale);
  if (!definition || !Object.hasOwn(definition.messages, key)) return undefined;
  const translation = definition.messages[key];
  if (translation === undefined) return undefined;
  if (sourceEntry === undefined) return translation;
  if (!entryCompatibleWithSource(sourceEntry, translation, locale)) return undefined;
  const expected = sourceFingerprint(sourceEntry);
  if (definition.sourceFingerprints[key] !== expected && critical.has(key)) {
    return undefined;
  }
  return translation;
}

for (const definition of builtInCommunityLocales) {
  registerCommunityLocale(definition);
}
