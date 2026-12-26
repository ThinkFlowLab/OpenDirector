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

function compatible(source: MessageEntry, translation: MessageEntry): boolean {
  if (typeof source === "string") return typeof translation === "string";
  if (typeof translation === "string") return true;
  return Object.hasOwn(translation, "other");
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
  if (!compatible(sourceEntry, translation)) return undefined;
  const expected = sourceFingerprint(sourceEntry);
  if (definition.sourceFingerprints[key] !== expected && critical.has(key)) {
    return undefined;
  }
  return translation;
}

for (const definition of builtInCommunityLocales) {
  registerCommunityLocale(definition);
}

type CommunityGlobal = {
  registerCommunityLocale: typeof registerCommunityLocale;
  unregisterCommunityLocale: typeof unregisterCommunityLocale;
  listCommunityLocales: typeof listCommunityLocales;
};
const dev = (import.meta as ImportMeta & { env?: { DEV?: boolean } }).env?.DEV;
if (dev && typeof window !== "undefined") {
  (window as Window & { __opendirectorI18n?: CommunityGlobal }).__opendirectorI18n = {
    registerCommunityLocale,
    unregisterCommunityLocale,
    listCommunityLocales,
  };
}
