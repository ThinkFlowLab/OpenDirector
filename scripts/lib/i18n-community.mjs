import { readFile, readdir, writeFile } from "node:fs/promises";
import { join, relative } from "node:path";
import { pathToFileURL } from "node:url";
import { existsSync } from "node:fs";
import { execFileSync } from "node:child_process";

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

export function entryCompatibilityProblems({ locale, sourceEntry, entry }) {
  const source = validateEntryShape(sourceEntry, SOURCE_LOCALE);
  const actual = validateEntryShape(entry, locale);
  const problems = [];
  if (source.kind === "invalid" || actual.kind === "invalid") return problems;
  if (source.kind === "string") {
    if (actual.kind !== "string") {
      problems.push("must be a text message like en-US");
      return problems;
    }
    if (!sameSet(source.placeholders, actual.placeholders)) {
      problems.push(
        `placeholders are ${showSet(actual.placeholders)}, en-US has ${showSet(source.placeholders)}`,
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
          `placeholders are ${showSet(actual.placeholders)}, en-US has ${showSet(sourceOther.placeholders)}`,
        );
      }
    } else {
      problems.push("must be a plural object like en-US");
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
      `${form}: placeholders are ${showSet(placeholders)}, en-US has ${showSet(expected)}`,
    );
  }
  return problems;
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
  for (const problem of entryCompatibilityProblems({ locale, sourceEntry, entry })) {
    problems.push(`${key}: ${problem}`);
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

function isPluralEntry(value) {
  if (!isPlainObject(value)) return false;
  const keys = Object.keys(value);
  return (
    keys.length > 0 &&
    keys.every((key) => PLURAL_CATEGORIES.includes(key) && typeof value[key] === "string")
  );
}

export function flattenMessages(messages, prefix = "") {
  const flat = {};
  if (!isPlainObject(messages)) return flat;
  for (const [key, value] of Object.entries(messages)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "string" || isPluralEntry(value)) {
      flat[path] = value;
    } else if (isPlainObject(value)) {
      Object.assign(flat, flattenMessages(value, path));
    }
  }
  return flat;
}

export function validateCommunityLocaleData({
  locale,
  sourceCatalog,
  catalog,
  metadata,
  coreKeys = new Set(),
  criticalKeys = new Set(),
  includeMissing = true,
}) {
  const problems = [];
  const missing = [];
  const outdated = [];
  const retired = [];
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
    const shape = validateEntryShape(catalog[key], locale);
    if (shape.problems.length) {
      for (const problem of shape.problems) problems.push(`${locale}: ${key}: ${problem}`);
      continue;
    }
    if (!Object.hasOwn(sourceCatalog, key)) {
      retired.push(key);
      continue;
    }
    const expected = sourceFingerprint(sourceCatalog[key]);
    const stale = fingerprints[key] !== expected;
    const compatibility = entryCompatibilityProblems({
      locale,
      sourceEntry: sourceCatalog[key],
      entry: catalog[key],
    });
    if (compatibility.length) {
      if (stale) {
        outdated.push({ key, critical: criticalKeys.has(key) });
      } else {
        for (const problem of compatibility) {
          problems.push(`${locale}: ${key}: ${problem}`);
        }
      }
      continue;
    }
    if (stale) outdated.push({ key, critical: criticalKeys.has(key) });
  }
  if (includeMissing) {
    for (const key of Object.keys(sourceCatalog).sort()) {
      if (Object.hasOwn(catalog, key)) continue;
      if (coreKeys.has(key)) {
        problems.push(`${locale}: missing core key ${key}`);
      } else {
        missing.push(key);
      }
    }
  } else {
    for (const key of coreKeys) {
      if (Object.hasOwn(sourceCatalog, key) && !Object.hasOwn(catalog, key)) {
        problems.push(`${locale}: missing core key ${key}`);
      }
    }
  }
  return { problems, missing, outdated, retired };
}

export async function loadCommunityMetadata(path) {
  return JSON.parse(await readFile(path, "utf8"));
}

export async function loadDesktopCommunityData(root) {
  const localePath = join(root, "apps", "desktop", "src", "locale.mjs");
  const migrationPath = join(root, "apps", "desktop", "src", "migration-locale.mjs");
  if (!existsSync(localePath) || !existsSync(migrationPath)) return null;
  const localeModule = await import(pathToFileURL(localePath).href);
  const migrationModule = await import(pathToFileURL(migrationPath).href);
  return {
    sourceCatalog: {
      ...flattenMessages(localeModule.messages?.[SOURCE_LOCALE]),
      ...flattenMessages(migrationModule.migrationMessages?.[SOURCE_LOCALE], "migration"),
    },
    criticalKeys: new Set([
      ...(localeModule.DESKTOP_CRITICAL_KEYS ?? []),
      ...(migrationModule.MIGRATION_CRITICAL_KEYS ?? []),
    ]),
  };
}

export async function loadWebBuiltInLocales(root) {
  const indexPath = join(root, "apps", "web", "src", "i18n", "community", "index.ts");
  if (!existsSync(indexPath)) return [];
  const module = await import(pathToFileURL(indexPath).href);
  return Array.isArray(module.builtInCommunityLocales) ? module.builtInCommunityLocales : [];
}

export async function loadDesktopBuiltInLocales(root) {
  const indexPath = join(root, "apps", "desktop", "src", "community", "index.mjs");
  if (!existsSync(indexPath)) return [];
  const module = await import(pathToFileURL(indexPath).href);
  return Array.isArray(module.builtInCommunityLocales) ? module.builtInCommunityLocales : [];
}

export async function discoverJsonCommunityLocales(dir) {
  if (!existsSync(dir)) return [];
  const entries = await readdir(dir, { withFileTypes: true });
  const result = [];
  for (const entry of entries.sort((a, b) => a.name.localeCompare(b.name))) {
    if (!entry.isFile() || !entry.name.endsWith(".json")) continue;
    const path = join(dir, entry.name);
    try {
      const data = JSON.parse(await readFile(path, "utf8"));
      result.push({ path, data });
    } catch (error) {
      result.push({ path, data: null, error: error.message });
    }
  }
  return result;
}

export async function loadApiCommunityData(root) {
  const script = join(root, "scripts", "api_i18n_source.py");
  if (!existsSync(script)) return null;
  const candidates = [
    process.env.PYTHON,
    process.env.VIRTUAL_ENV
      ? join(process.env.VIRTUAL_ENV, "bin", "python")
      : null,
    join(root, ".venv", "bin", "python"),
    "python3",
    "python",
  ].filter(Boolean);
  const pythonPath = [
    join(root, "packages", "core", "src"),
    join(root, "apps", "api", "src"),
    process.env.PYTHONPATH,
  ]
    .filter(Boolean)
    .join(":");
  let lastError = null;
  for (const candidate of candidates) {
    try {
      const output = execFileSync(candidate, [script], {
        cwd: root,
        env: { ...process.env, PYTHONPATH: pythonPath },
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
      });
      const data = JSON.parse(output);
      return {
        sourceCatalog: data.source ?? {},
        criticalKeys: new Set(data.critical ?? []),
      };
    } catch (error) {
      lastError = error;
    }
  }
  throw new Error(
    `Failed to load API i18n source catalog: ${lastError?.stderr?.toString().trim() || lastError?.message || "unknown error"}`,
  );
}

async function writeJson(path, value) {
  await writeFile(path, `${JSON.stringify(value, null, 2)}\n`, "utf8");
}

function planFingerprintsFor({
  sourceCatalog,
  catalog,
  metadata,
  requestedKeys,
  changed,
}) {
  const flatCatalog = flattenMessages(catalog);
  const targetKeys = requestedKeys.length
    ? [...new Set(requestedKeys)].sort().filter(
        (key) => Object.hasOwn(sourceCatalog, key) && Object.hasOwn(flatCatalog, key),
      )
    : Object.keys(flatCatalog)
        .filter((key) => Object.hasOwn(sourceCatalog, key))
        .sort();
  const existingFingerprints = isPlainObject(metadata.sourceFingerprints)
    ? metadata.sourceFingerprints
    : {};
  const next = requestedKeys.length ? { ...existingFingerprints } : {};
  for (const key of targetKeys) {
    const fingerprint = sourceFingerprint(sourceCatalog[key]);
    if (next[key] !== fingerprint) {
      changed.add(key);
    }
    next[key] = fingerprint;
  }
  if (!requestedKeys.length) {
    for (const key of Object.keys(existingFingerprints)) {
      if (!Object.hasOwn(next, key)) {
        changed.add(key);
      }
    }
  }
  const sorted = Object.fromEntries(
    Object.keys(next)
      .sort()
      .map((key) => [key, next[key]]),
  );
  return sorted;
}

export async function refreshCommunityFingerprints(root, locale, requestedKeys = []) {
  if (OFFICIAL_LOCALES.includes(locale)) {
    throw new Error(`Official locale ${locale} uses the source catalog and needs no fingerprints`);
  }
  const changed = new Set();
  const uniqueRequested = [...new Set(requestedKeys)].sort();
  const webMetadataPath = join(
    root,
    "apps",
    "web",
    "src",
    "i18n",
    "community",
    "locales",
    `${locale}.json`,
  );
  const desktopPath = join(
    root,
    "apps",
    "desktop",
    "src",
    "community",
    "locales",
    `${locale}.json`,
  );
  const apiPath = join(
    root,
    "apps",
    "api",
    "src",
    "opendirector_api",
    "community_locales",
    `${locale}.json`,
  );
  const surfaces = [];
  if (existsSync(webMetadataPath)) {
    surfaces.push({
      path: webMetadataPath,
      metadata: JSON.parse(await readFile(webMetadataPath, "utf8")),
      sourceCatalog: (await loadOfficialCatalogs(root))[SOURCE_LOCALE],
      catalog: await loadCatalogDir(join(root, "apps", "web", "src", "i18n", "messages", locale)),
    });
  }
  if (existsSync(desktopPath)) {
    const data = await loadDesktopCommunityData(root);
    if (!data) throw new Error("Cannot load desktop en-US source catalog");
    const metadata = JSON.parse(await readFile(desktopPath, "utf8"));
    surfaces.push({
      path: desktopPath,
      metadata,
      sourceCatalog: data.sourceCatalog,
      catalog: metadata.messages ?? {},
    });
  }
  if (existsSync(apiPath)) {
    const data = await loadApiCommunityData(root);
    if (!data) throw new Error("Cannot load API en-US source catalog");
    const metadata = JSON.parse(await readFile(apiPath, "utf8"));
    surfaces.push({
      path: apiPath,
      metadata,
      sourceCatalog: data.sourceCatalog,
      catalog: metadata.messages ?? {},
    });
  }
  if (!surfaces.length) {
    throw new Error(`No community catalogs found for ${locale}`);
  }
  if (uniqueRequested.length) {
    const sourceKeys = new Set(
      surfaces.flatMap((surface) => Object.keys(surface.sourceCatalog)),
    );
    const catalogKeys = new Set(
      surfaces.flatMap((surface) => Object.keys(flattenMessages(surface.catalog))),
    );
    for (const key of uniqueRequested) {
      if (!sourceKeys.has(key)) throw new Error(`Unknown en-US key: ${key}`);
      if (!catalogKeys.has(key)) throw new Error(`Missing ${locale} translation: ${key}`);
    }
  }
  const writes = [];
  for (const surface of surfaces) {
    if (
      uniqueRequested.length &&
      !uniqueRequested.some(
        (key) =>
          Object.hasOwn(surface.sourceCatalog, key) &&
          Object.hasOwn(flattenMessages(surface.catalog), key),
      )
    ) {
      continue;
    }
    const sourceFingerprints = planFingerprintsFor({
      sourceCatalog: surface.sourceCatalog,
      catalog: surface.catalog,
      metadata: surface.metadata,
      requestedKeys: uniqueRequested,
      changed,
    });
    writes.push({
      path: surface.path,
      value: { ...surface.metadata, sourceFingerprints },
    });
  }
  for (const write of writes) {
    await writeJson(write.path, write.value);
  }
  return [...changed].sort();
}
