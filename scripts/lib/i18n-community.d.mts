export const OFFICIAL_LOCALES: string[];
export const SOURCE_LOCALE: string;
export const PLURAL_CATEGORIES: string[];
export function canonicalSource(entry: unknown): string;
export function sourceFingerprint(entry: unknown): string;
export function validateCommunityLocaleData(input: {
  locale: string;
  sourceCatalog: Record<string, unknown>;
  catalog: Record<string, unknown>;
  metadata: unknown;
  coreKeys: Set<string>;
  criticalKeys: Set<string>;
}): {
  problems: string[];
  missing: string[];
  outdated: { key: string; critical: boolean }[];
};
export function validateOfficialCatalog(input: {
  locale: string;
  sourceCatalog: Record<string, unknown>;
  catalog: Record<string, unknown>;
}): string[];
