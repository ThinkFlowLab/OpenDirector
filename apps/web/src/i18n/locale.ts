/** Locale preference is a browser preference, not project business data. */
import {
  directionForLocale,
  isCommunityLocale,
  listCommunityLocales,
} from "./community.ts";
import type { Locale } from "./types.ts";

export const LOCALE_KEY = "opendirector.locale.v1";
export const DEFAULT_LOCALE: Locale = "zh-CN";

export function isLocale(value: unknown): value is Locale {
  return (
    value === "zh-CN" ||
    value === "en-US" ||
    isCommunityLocale(value)
  );
}

function compareLocaleCodes(left: string, right: string): number {
  const leftKey = left.toLowerCase();
  const rightKey = right.toLowerCase();
  if (leftKey !== rightKey) return leftKey < rightKey ? -1 : 1;
  if (left === right) return 0;
  return left < right ? -1 : 1;
}

function sortedCommunityLocaleCodes(): Locale[] {
  return listCommunityLocales()
    .map((definition) => definition.locale)
    .sort(compareLocaleCodes);
}

function browserLanguage(): string {
  if (typeof navigator === "undefined") return "";
  return navigator.languages?.[0] ?? navigator.language ?? "";
}

function exactLocale(language: string): Locale | undefined {
  const wanted = language.trim().replaceAll("_", "-").toLowerCase();
  if (!wanted) return undefined;
  const candidates: Locale[] = [
    "zh-CN",
    "en-US",
    ...sortedCommunityLocaleCodes(),
  ];
  return candidates.find((code) => code.toLowerCase() === wanted);
}

function matchLanguage(language: string): Locale | undefined {
  const exact = exactLocale(language);
  if (exact) return exact;
  const wanted = language.trim().replaceAll("_", "-").toLowerCase();
  if (!wanted) return undefined;
  const primary = wanted.split("-")[0];
  if (primary === "zh") return "zh-CN";
  if (primary === "en") return "en-US";
  for (const locale of sortedCommunityLocaleCodes()) {
    if (String(locale).toLowerCase().split("-")[0] === primary) return locale;
  }
  return undefined;
}

export function detectLocale(): Locale {
  try {
    const saved = localStorage.getItem(LOCALE_KEY);
    if (isLocale(saved)) return saved;
  } catch {
    // Private mode can reject storage; detection still works.
  }
  return matchLanguage(browserLanguage()) ?? "en-US";
}

export function writeLocale(locale: Locale): void {
  try {
    localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    // A rejected preference must not prevent the current session from switching.
  }
}

export function applyDocumentLocale(locale: Locale): void {
  if (typeof document === "undefined") return;
  document.documentElement.lang = locale;
  document.documentElement.dataset.locale = locale;
  document.documentElement.dir = directionForLocale(locale);
}
