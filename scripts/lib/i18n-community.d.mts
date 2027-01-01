export const OFFICIAL_LOCALES: string[];
export const SOURCE_LOCALE: string;
export const PLURAL_CATEGORIES: string[];
export function canonicalSource(entry: unknown): string;
export function sourceFingerprint(entry: unknown): string;
export function pluralCategories(locale: string): string[] | null;
export function templateInfo(template: string): {
  placeholders: Set<string>;
  problems: string[];
};
export function validateEntryShape(entry: unknown, locale: string): {
  kind: "string" | "plural" | "invalid";
  placeholders: Set<string>;
  forms: Map<string, Set<string>> | null;
  problems: string[];
};
export function entryCompatibilityProblems(input: {
  locale: string;
  sourceEntry: unknown;
  entry: unknown;
}): string[];
export function validateEntryPair(input: {
  locale: string;
  key: string;
  sourceEntry: unknown;
  entry: unknown;
}): string[];
export function validateCommunityLocaleData(input: {
  locale: string;
  sourceCatalog: Record<string, unknown>;
  catalog: Record<string, unknown>;
  metadata: unknown;
  coreKeys?: Set<string>;
  criticalKeys?: Set<string>;
  includeMissing?: boolean;
}): {
  problems: string[];
  missing: string[];
  outdated: { key: string; critical: boolean }[];
  retired: string[];
};
export function validateOfficialCatalog(input: {
  locale: string;
  sourceCatalog: Record<string, unknown>;
  catalog: Record<string, unknown>;
}): string[];
export function flattenMessages(
  messages: Record<string, unknown>,
  prefix?: string,
): Record<string, unknown>;
export function loadCatalogDir(dir: string): Promise<Record<string, unknown>>;
export function loadOfficialCatalogs(root: string): Promise<Record<string, Record<string, unknown>>>;
export function discoverCommunityLocales(root: string): Promise<Array<{
  locale: string;
  catalogDir: string;
  metadataPath: string;
}>>;
export function discoverJsonCommunityLocales(dir: string): Promise<Array<{
  path: string;
  data: Record<string, unknown> | null;
  error?: string;
}>>;
export function loadCoreKeys(root: string): Promise<Set<string>>;
export function loadCriticalKeys(root: string): Promise<Set<string>>;
export function loadCommunityMetadata(path: string): Promise<unknown>;
export function loadDesktopCommunityData(root: string): Promise<{
  sourceCatalog: Record<string, unknown>;
  criticalKeys: Set<string>;
} | null>;
export function loadDesktopBuiltInLocales(root: string): Promise<Array<Record<string, unknown>>>;
export function loadWebBuiltInLocales(root: string): Promise<Array<Record<string, unknown>>>;
export function loadApiCommunityData(root: string): Promise<{
  sourceCatalog: Record<string, unknown>;
  criticalKeys: Set<string>;
} | null>;
export function refreshCommunityFingerprints(
  root: string,
  locale: string,
  requestedKeys?: string[],
): Promise<string[]>;
