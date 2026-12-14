/** Pure message lookup used by React and non-React modules. */
import { arEG } from "./messages/ar-EG/index.ts";
import { enUS } from "./messages/en-US/index.ts";
import { zhCN } from "./messages/zh-CN/index.ts";
import { DEFAULT_LOCALE } from "./locale.ts";
import type {
  Locale,
  MessageDescriptor,
  MessageEntry,
  MessageKey,
  MessageParams,
} from "./types.ts";

export type { Locale, MessageDescriptor, MessageKey, MessageParams } from "./types.ts";

export const catalogs: Record<Locale, Record<string, MessageEntry>> = {
  "zh-CN": zhCN,
  "en-US": enUS,
  "ar-EG": arEG,
};

let activeLocale: Locale = DEFAULT_LOCALE;

export function setActiveLocale(locale: Locale): void {
  activeLocale = locale;
}

export function getActiveLocale(): Locale {
  return activeLocale;
}

function interpolate(
  template: string,
  params?: MessageParams,
  locale: Locale = activeLocale,
): string {
  if (!params) return template;
  // Interpolated values (model ids, file names, URLs) are usually Latin
  // text; isolate them so bidi reordering cannot move trailing digits or
  // punctuation across the Arabic sentence around them.
  const isolate = locale === "ar-EG";
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params[name];
    if (value === undefined) return match;
    const text =
      typeof value === "number" && locale === "ar-EG"
        ? // Egyptian Arabic uses Latin digits; group thousands only.
          new Intl.NumberFormat("ar-EG-u-nu-latn").format(value)
        : String(value);
    return isolate ? `\u2068${text}\u2069` : text;
  });
}

function entryFor(locale: Locale, key: string): MessageEntry | undefined {
  // Arabic falls back to English before the Chinese canonical catalog, so a
  // runtime gap never leaks Chinese into the Arabic UI.
  return (
    catalogs[locale][key] ??
    (locale === "ar-EG" ? catalogs["en-US"][key] : undefined) ??
    catalogs[DEFAULT_LOCALE][key]
  );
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
  const entry = entryFor(locale, key);
  if (entry === undefined) return key;
  return renderEntry(locale, entry, params);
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
  if (typeof entry === "string") return interpolate(entry, params, locale);
  const count = Number(params?.count);
  const category = Number.isFinite(count)
    ? new Intl.PluralRules(locale).select(count)
    : "other";
  const template =
    entry[category as keyof typeof entry] ?? entry.other;
  return interpolate(template, params, locale);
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
