import { readFile, readdir, writeFile } from "node:fs/promises";
import { join, relative } from "node:path";
import { pathToFileURL } from "node:url";

export const OFFICIAL_LOCALES = ["zh-CN", "en-US"];
export const SOURCE_LOCALE = "en-US";
export const PLURAL_CATEGORIES = [
  "zero",
  "one",
  "two",
  "few",
  "many",
  "other",
];

const encoder = new TextEncoder();

export function canonicalSource(entry) {
  if (typeof entry === "string") return `s:${JSON.stringify(entry)}`;
  const sorted = {};
  for (const key of Object.keys(entry).sort()) sorted[key] = entry[key];
  return `p:${JSON.stringify(sorted)}`;
}

export function sourceFingerprint(entry) {
  const canonical = canonicalSource(entry);
  let hash = 0xcbf29ce484222325n;
  for (const byte of encoder.encode(canonical)) {
    hash ^= BigInt(byte);
    hash = (hash * 0x100000001b3n) & 0xffffffffffffffffn;
  }
  return hash.toString(16).padStart(16, "0");
}

export function pluralCategories(locale) {
  try {
    return [...new Intl.PluralRules(locale).resolvedOptions().pluralCategories].sort();
  } catch {
    return null;
  }
}

export function templateInfo(template) {
  const placeholders = new Set(
    [...template.matchAll(/\{([A-Za-z_]\w*)\}/g)].map((match) => match[1]),
  );
  const problems = [];
  if (/\{\{|\}\}/.test(template) || /\{[A-Za-z_]\w*\s*,/.test(template)) {
    problems.push("unsupported brace syntax");
  }
  const stripped = template.replace(/\{[A-Za-z_]\w*\}/g, "");
  if (/[{}]/.test(stripped)) problems.push("malformed placeholder braces");
  return { placeholders, problems };
}

export function sameSet(a, b) {
  return a.size === b.size && [...a].every((item) => b.has(item));
}

export function showSet(set) {
  return (
    [...set]
      .sort()
      .map((name) => `{${name}}`)
      .join(" ") || "(none)"
  );
}

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function validateEntryShape(entry, locale) {
  const problems = [];
  if (typeof entry === "string") {
    const info = templateInfo(entry);
    for (const problem of info.problems) problems.push(problem);
    return { kind: "string", placeholders: info.placeholders, forms: null, problems };
  }
  if (!isPlainObject(entry)) {
    return {
      kind: "invalid",
      placeholders: new Set(),
      forms: null,
      problems: ["entry must be a string or plural object"],
    };
  }
  const forms = new Map();
  for (const [form, value] of Object.entries(entry)) {
    if (!PLURAL_CATEGORIES.includes(form)) {
      problems.push(`unknown plural form "${form}"`);
      continue;
    }
    if (typeof value !== "string") {
      problems.push(`plural form "${form}" must be a string`);
      continue;
    }
    const info = templateInfo(value);
    for (const problem of info.problems) {
      problems.push(`plural form "${form}" ${problem}`);
    }
    forms.set(form, info.placeholders);
  }
  const categories = pluralCategories(locale);
  if (!categories) {
    problems.push(`unsupported locale "${locale}"`);
  } else {
    for (const category of categories) {
      if (!forms.has(category)) {
        problems.push(`missing plural form "${category}"`);
      }
    }
    if (!forms.has("other")) problems.push('missing plural form "other"');
  }
  return { kind: "plural", placeholders: new Set(), forms, problems };
}

export function validateEntryPair({ locale, key, sourceEntry, entry }) {
  const problems = [];
  const source = validateEntryShape(sourceEntry, SOURCE_LOCALE);
  if (source.kind === "invalid") {
    for (const problem of source.problems) problems.push(`${key}: ${problem}`);
    return problems;
  }
  const actual = validateEntryShape(entry, locale);
  for (const problem of actual.problems) problems.push(`${key}: ${problem}`);
  if (actual.kind === "invalid") return problems;
  if (source.kind === "string") {
    if (actual.kind !== "string") {
      problems.push(`${key}: must be a text message like en-US`);
      return problems;
    }
    if (!sameSet(source.placeholders, actual.placeholders)) {
      problems.push(
        `${key}: placeholders are ${showSet(actual.placeholders)}, en-US has ${showSet(source.placeholders)}`,
      );
    }
    return problems;
  }
  const categories = pluralCategories(locale) ?? [];
  if (actual.kind === "string") {
    if (categories.length === 1 && categories[0] === "other") {
      const sourceOther = templateInfo(sourceEntry.other ?? "");
      if (!sameSet(sourceOther.placeholders, actual.placeholders)) {
        problems.push(
          `${key}: placeholders are ${showSet(actual.placeholders)}, en-US has ${showSet(sourceOther.placeholders)}`,
        );
      }
    } else {
      problems.push(`${key}: must be a plural object like en-US`);
    }
    return problems;
  }
  for (const [form, placeholders] of actual.forms) {
    const sourceText = sourceEntry[form] ?? sourceEntry.other ?? "";
    const expected = templateInfo(sourceText).placeholders;
    if (sameSet(expected, placeholders)) continue;
    const withoutCount = new Set([...expected].filter((name) => name !== "count"));
    if (
      (form === "zero" || form === "one" || form === "two") &&
      sameSet(withoutCount, placeholders)
    ) {
      continue;
    }
    problems.push(
      `${key}.${form}: placeholders are ${showSet(placeholders)}, en-US has ${showSet(expected)}`,
    );
  }
  return problems;
}

export async function loadCatalogDir(dir) {
  const url = pathToFileURL(join(dir, "index.ts")).href;
  const module = await import(url);
  if (isPlainObject(module.default)) return module.default;
  const catalogs = Object.values(module).filter(isPlainObject);
  if (catalogs.length === 1) return catalogs[0];
  throw new Error(`${relative(process.cwd(), dir)}/index.ts must export one catalog object or a default export`);
}

export async function loadOfficialCatalogs(root) {
  const rootDir = join(root, "apps", "web", "src", "i18n", "messages");
  return {
    "zh-CN": await loadCatalogDir(join(rootDir, "zh-CN")),
    "en-US": await loadCatalogDir(join(rootDir, "en-US")),
  };
}

export async function discoverCommunityLocales(root) {
  const messagesRoot = join(root, "apps", "web", "src", "i18n", "messages");
  const metadataRoot = join(root, "apps", "web", "src", "i18n", "community", "locales");
  const locales = new Map();
  for (const entry of await readdir(messagesRoot, { withFileTypes: true })) {
    if (!entry.isDirectory() || OFFICIAL_LOCALES.includes(entry.name)) continue;
    locales.set(entry.name, {
      locale: entry.name,
      catalogDir: join(messagesRoot, entry.name),
      metadataPath: join(metadataRoot, `${entry.name}.json`),
    });
  }
  try {
    for (const entry of await readdir(metadataRoot, { withFileTypes: true })) {
      if (!entry.isFile() || !entry.name.endsWith(".json")) continue;
      const locale = entry.name.slice(0, -".json".length);
      if (OFFICIAL_LOCALES.includes(locale)) continue;
      const existing = locales.get(locale);
      if (existing) continue;
      locales.set(locale, {
        locale,
        catalogDir: join(messagesRoot, locale),
        metadataPath: join(metadataRoot, entry.name),
      });
    }
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }
  return [...locales.values()].sort((a, b) => a.locale.localeCompare(b.locale));
}

export async function loadCoreKeys(root) {
  const value = JSON.parse(await readFile(join(root, "scripts", "i18n-core-keys.json"), "utf8"));
  if (!Array.isArray(value)) throw new Error("scripts/i18n-core-keys.json must be an array");
  return new Set(value);
}

export async function loadCriticalKeys(root) {
  const value = JSON.parse(
    await readFile(join(root, "apps", "web", "src", "i18n", "community", "critical-keys.json"), "utf8"),
  );
  if (!Array.isArray(value)) {
    throw new Error("apps/web/src/i18n/community/critical-keys.json must be an array");
  }
  return new Set(value);
}

export function validateOfficialCatalog({ locale, sourceCatalog, catalog }) {
  const problems = [];
  for (const key of Object.keys(sourceCatalog).sort()) {
    if (!Object.hasOwn(catalog, key)) {
      if (locale === SOURCE_LOCALE) continue;
      problems.push(`${locale}: missing key ${key}`);
      continue;
    }
    const entryProblems = validateEntryPair({
      locale,
      key,
      sourceEntry: sourceCatalog[key],
      entry: catalog[key],
    });
    for (const problem of entryProblems) problems.push(`${locale}: ${problem}`);
  }
  if (locale !== SOURCE_LOCALE) {
    for (const key of Object.keys(catalog).sort()) {
      if (!Object.hasOwn(sourceCatalog, key)) {
        problems.push(`${locale}: extra key ${key}`);
      }
    }
  }
  return problems;
}

export function validateCommunityLocaleData({
  locale,
  sourceCatalog,
  catalog,
  metadata,
  coreKeys,
  criticalKeys,
}) {
  const problems = [];
  const missing = [];
  const outdated = [];
  if (!metadata || typeof metadata !== "object" || Array.isArray(metadata)) {
    problems.push(`${locale}: missing or invalid community metadata`);
  } else {
    if (metadata.locale !== locale) {
      problems.push(`${locale}: metadata locale must be "${locale}"`);
    }
    if (metadata.sourceLocale !== SOURCE_LOCALE) {
      problems.push(`${locale}: metadata sourceLocale must be "${SOURCE_LOCALE}"`);
    }
    if (metadata.direction !== "ltr" && metadata.direction !== "rtl") {
      problems.push(`${locale}: metadata direction must be "ltr" or "rtl"`);
    }
    if (!metadata.sourceFingerprints || typeof metadata.sourceFingerprints !== "object") {
      problems.push(`${locale}: metadata sourceFingerprints must be an object`);
    }
  }
  const fingerprints = isPlainObject(metadata?.sourceFingerprints)
    ? metadata.sourceFingerprints
    : {};
  for (const key of Object.keys(catalog).sort()) {
    if (!Object.hasOwn(sourceCatalog, key)) {
      problems.push(`${locale}: extra key ${key}`);
      continue;
    }
    const entryProblems = validateEntryPair({
      locale,
      key,
      sourceEntry: sourceCatalog[key],
      entry: catalog[key],
    });
    for (const problem of entryProblems) problems.push(`${locale}: ${problem}`);
    const expected = sourceFingerprint(sourceCatalog[key]);
    if (fingerprints[key] !== expected) {
      outdated.push({ key, critical: criticalKeys.has(key) });
    }
  }
  for (const key of Object.keys(sourceCatalog).sort()) {
    if (Object.hasOwn(catalog, key)) continue;
    if (coreKeys.has(key)) {
      problems.push(`${locale}: missing core key ${key}`);
    } else {
      missing.push(key);
    }
  }
  return { problems, missing, outdated };
}

export async function loadCommunityMetadata(path) {
  return JSON.parse(await readFile(path, "utf8"));
}

export async function refreshCommunityFingerprints(root, locale, requestedKeys = []) {
  if (OFFICIAL_LOCALES.includes(locale)) {
    throw new Error(`Official locale ${locale} uses the source catalog and needs no fingerprints`);
  }
  const metadataPath = join(
    root,
    "apps",
    "web",
    "src",
    "i18n",
    "community",
    "locales",
    `${locale}.json`,
  );
  const metadata = JSON.parse(await readFile(metadataPath, "utf8"));
  const source = (await loadOfficialCatalogs(root))[SOURCE_LOCALE];
  const catalogDir = join(root, "apps", "web", "src", "i18n", "messages", locale);
  const catalog = await loadCatalogDir(catalogDir);
  for (const key of requestedKeys) {
    if (!Object.hasOwn(source, key)) throw new Error(`Unknown en-US key: ${key}`);
    if (!Object.hasOwn(catalog, key)) throw new Error(`Missing ${locale} translation: ${key}`);
  }
  const targetKeys = requestedKeys.length
    ? [...new Set(requestedKeys)].sort()
    : Object.keys(catalog)
        .filter((key) => Object.hasOwn(source, key))
        .sort();
  const next = requestedKeys.length
    ? { ...(isPlainObject(metadata.sourceFingerprints) ? metadata.sourceFingerprints : {}) }
    : {};
  const changed = [];
  for (const key of targetKeys) {
    const fingerprint = sourceFingerprint(source[key]);
    if (next[key] !== fingerprint) changed.push(key);
    next[key] = fingerprint;
  }
  if (!requestedKeys.length) {
    for (const key of Object.keys(isPlainObject(metadata.sourceFingerprints) ? metadata.sourceFingerprints : {})) {
      if (!Object.hasOwn(next, key)) changed.push(key);
    }
  }
  const sorted = Object.fromEntries(
    Object.keys(next)
      .sort()
      .map((key) => [key, next[key]]),
  );
  await writeFile(
    metadataPath,
    `${JSON.stringify({ ...metadata, sourceFingerprints: sorted }, null, 2)}\n`,
    "utf8",
  );
  return changed.sort();
}
