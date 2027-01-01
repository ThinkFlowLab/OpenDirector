/** Pure message lookup used by React and non-React modules. */
import { enUS } from "./messages/en-US/index.ts";
import { zhCN } from "./messages/zh-CN/index.ts";
import {
  resolveCommunityEntry,
} from "./community.ts";
import { DEFAULT_LOCALE } from "./locale.ts";
import type {
  Locale,
  MessageDescriptor,
  MessageEntry,
  MessageKey,
  MessageParams,
} from "./types.ts";

export type { Locale, MessageDescriptor, MessageKey, MessageParams } from "./types.ts";

export const catalogs: Record<string, Record<string, MessageEntry>> = {
  "zh-CN": zhCN,
  "en-US": enUS,
};

let activeLocale: Locale = DEFAULT_LOCALE;

export function setActiveLocale(locale: Locale): void {
  activeLocale = locale;
}

export function getActiveLocale(): Locale {
  return activeLocale;
}

function interpolate(template: string, params?: MessageParams): string {
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    params[name] === undefined ? match : String(params[name]),
  );
}

const enUsCatalog: Record<string, MessageEntry> = enUS;
const zhCnCatalog: Record<string, MessageEntry> = zhCN;

type ResolvedEntry = {
  entry: MessageEntry;
  pluralLocale: Locale;
};

function sourceEntryFor(key: string): ResolvedEntry | undefined {
  if (Object.hasOwn(enUsCatalog, key)) {
    return { entry: enUsCatalog[key], pluralLocale: "en-US" };
  }
  if (Object.hasOwn(zhCnCatalog, key)) {
    return { entry: zhCnCatalog[key], pluralLocale: "zh-CN" };
  }
  return undefined;
}

function entryFor(locale: Locale, key: string): ResolvedEntry | undefined {
  if (locale === "zh-CN" || locale === "en-US") {
    const catalog = catalogs[locale];
    if (catalog && Object.hasOwn(catalog, key)) {
      return { entry: catalog[key], pluralLocale: locale };
    }
    return sourceEntryFor(key);
  }
  const source = sourceEntryFor(key);
  if (source === undefined) return undefined;
  const community = resolveCommunityEntry(locale, key, source.entry);
  if (community !== undefined) {
    return { entry: community, pluralLocale: locale };
  }
  return source;
}

export function hasMessage(key: string): key is MessageKey {
  return Object.hasOwn(zhCN, key);
}

/** Resolve one message. Unknown keys fall back to the key itself so gaps are visible. */
export function translate(
  locale: Locale,
  key: MessageKey,
  params?: MessageParams,
): string {
  const resolved = entryFor(locale, key);
  if (resolved === undefined) return key;
  return renderEntry(resolved.pluralLocale, resolved.entry, params);
}

/**
 * Backend errors and generated status values arrive as plain strings. Prefer a
 * local translation when the key is known; otherwise the caller keeps `detail`.
 */
export function translateDynamic(
  locale: Locale,
  key: string,
  params?: MessageParams,
): string | undefined {
  if (!hasMessage(key)) return undefined;
  return translate(locale, key, params);
}

export function translateDescriptor(
  locale: Locale,
  descriptor: MessageDescriptor,
): string {
  return translate(locale, descriptor.key, descriptor.params);
}

function renderEntry(
  locale: Locale,
  entry: MessageEntry,
  params?: MessageParams,
): string {
  if (typeof entry === "string") return interpolate(entry, params);
  const count = Number(params?.count);
  let category = "other";
  if (Number.isFinite(count)) {
    try {
      category = new Intl.PluralRules(locale).select(count);
    } catch {
      category = new Intl.PluralRules("en-US").select(count);
    }
  }
  const template =
    entry[category as keyof typeof entry] ?? entry.other;
  return interpolate(template, params);
}

/** For event handlers and non-React utilities that cannot call `useI18n`. */
export function tNow(
  key: MessageKey,
  params?: MessageParams,
): string {
  return translate(activeLocale, key, params);
}

export function descriptor(
  key: MessageKey,
  params?: MessageParams,
): MessageDescriptor {
  return params ? { key, params } : { key };
}
