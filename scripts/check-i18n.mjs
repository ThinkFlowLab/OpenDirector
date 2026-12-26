#!/usr/bin/env node
/**
 * Guards the bilingual catalogs, community locales, and the translation backlog.
 *
 * - zh-CN and en-US are official and must cover the same keys.
 * - Every locale must use valid placeholders, plural types, and plural forms.
 * - Community locales use en-US as their source; missing non-core keys and
 *   outdated fingerprints are reported without blocking feature PRs.
 * - A source file may not gain new Chinese UI lines. Existing counts live in
 *   scripts/i18n-baseline.json and should only go down.
 *
 * Usage:
 *   node scripts/check-i18n.mjs            check
 *   node scripts/check-i18n.mjs --update   refresh the backlog baseline
 */
import { readFile, readdir, writeFile } from "node:fs/promises";
import { join, relative } from "node:path";
import {
  discoverCommunityLocales,
  discoverJsonCommunityLocales,
  flattenMessages,
  loadApiCommunityData,
  loadCatalogDir,
  loadCommunityMetadata,
  loadCoreKeys,
  loadCriticalKeys,
  loadDesktopBuiltInLocales,
  loadDesktopCommunityData,
  loadOfficialCatalogs,
  OFFICIAL_LOCALES,
  validateCommunityLocaleData,
  validateOfficialCatalog,
} from "./lib/i18n-community.mjs";

const root = process.cwd();
const catalogRoot = join(root, "apps", "web", "src", "i18n", "messages");
const baselineFile = join(root, "scripts", "i18n-baseline.json");
const sourceRoots = [join(root, "apps", "web", "src")];
// toolText.ts, toolTaskText.ts, toolReasonText.ts, providerPresets.ts,
// modelDescriptions.ts, creationPreviewText.ts, assistantToolText.ts and
// generationFailureText.ts are translation tables for data, not UI copy.
const skip = [
  /[\\/]i18n[\\/]messages[\\/]/,
  /[\\/]toolText\.ts$/,
  /[\\/]toolTextAr\.ts$/,
  /[\\/]toolTaskText\.ts$/,
  /[\\/]toolReasonText\.ts$/,
  /[\\/]toolReasonTextAr\.ts$/,
  /[\\/]providerPresets\.ts$/,
  /[\\/]modelDescriptions\.ts$/,
  /[\\/]modelDescriptionsAr\.ts$/,
  /[\\/]creationPreviewText\.ts$/,
  /[\\/]assistantToolText\.ts$/,
  /[\\/]capabilityErrorText\.ts$/,
  /[\\/]generationFailureText\.ts$/,
  /\.test\./,
];
const cjk = /[\u3400-\u9fff]/;

async function walk(dir, out = []) {
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === "node_modules" || entry.name === "dist") continue;
      await walk(path, out);
    } else if (/\.(ts|tsx)$/.test(entry.name)) out.push(path);
  }
  return out;
}

const problems = [];
const communityNotices = [];
const catalogs = await loadOfficialCatalogs(root);
const zhDir = join(catalogRoot, "zh-CN");
const enDir = join(catalogRoot, "en-US");
const zhFiles = (await readdir(zhDir)).filter((name) => name.endsWith(".ts"));
const enFiles = new Set(
  (await readdir(enDir)).filter((name) => name.endsWith(".ts")),
);
for (const file of zhFiles) {
  if (!enFiles.has(file)) problems.push(`missing English catalog: en-US/${file}`);
}
for (const file of enFiles) {
  if (!zhFiles.includes(file)) problems.push(`missing Chinese catalog: zh-CN/${file}`);
}

const coreKeys = await loadCoreKeys(root);
const criticalKeys = await loadCriticalKeys(root);
const enUS = catalogs["en-US"];
const zhCN = catalogs["zh-CN"];
const keyCount = Object.keys(enUS).length;
for (const key of coreKeys) {
  if (!Object.hasOwn(enUS, key)) {
    problems.push(`scripts/i18n-core-keys.json: unknown core key ${key}`);
  }
}
for (const key of criticalKeys) {
  if (!Object.hasOwn(enUS, key)) {
    problems.push(`apps/web/src/i18n/community/critical-keys.json: unknown key ${key}`);
  }
}
problems.push(
  ...validateOfficialCatalog({
    locale: "en-US",
    sourceCatalog: enUS,
    catalog: enUS,
  }),
);
problems.push(
  ...validateOfficialCatalog({
    locale: "zh-CN",
    sourceCatalog: enUS,
    catalog: zhCN,
  }),
);

for (const discovered of await discoverCommunityLocales(root)) {
  const { locale, catalogDir, metadataPath } = discovered;
  let catalog;
  let metadata;
  try {
    catalog = await loadCatalogDir(catalogDir);
  } catch (error) {
    if (error.code === "ERR_MODULE_NOT_FOUND" || error.code === "ENOENT") {
      problems.push(`${locale}: missing catalog ${relative(root, catalogDir)}/index.ts`);
      continue;
    }
    throw error;
  }
  try {
    metadata = await loadCommunityMetadata(metadataPath);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    problems.push(`${locale}: missing metadata ${relative(root, metadataPath)}`);
    metadata = null;
  }
  const result = validateCommunityLocaleData({
    locale,
    sourceCatalog: enUS,
    catalog,
    metadata,
    coreKeys,
    criticalKeys,
  });
  problems.push(...result.problems);
  communityNotices.push({
    surface: "web",
    locale,
    missing: result.missing,
    outdated: result.outdated,
    retired: result.retired,
  });
}

let desktopSource = null;
let desktopBuiltIns = [];
try {
  desktopSource = await loadDesktopCommunityData(root);
  desktopBuiltIns = await loadDesktopBuiltInLocales(root);
} catch (error) {
  problems.push(`desktop community: failed to load built-in locales: ${error.message}`);
}
if (desktopBuiltIns.length && !desktopSource) {
  problems.push("desktop community: cannot load desktop en-US source catalog");
}
for (const definition of desktopBuiltIns) {
  const locale = String(definition?.locale ?? "");
  if (OFFICIAL_LOCALES.includes(locale)) {
    problems.push(`desktop community: official locale ${locale} cannot be registered as community`);
    continue;
  }
  const metadata =
    definition && definition.sourceLocale === undefined
      ? { ...definition, sourceLocale: "en-US" }
      : definition;
  const result = validateCommunityLocaleData({
    locale,
    sourceCatalog: desktopSource?.sourceCatalog ?? {},
    catalog: flattenMessages(definition?.messages ?? {}),
    metadata,
    coreKeys: new Set(),
    criticalKeys: desktopSource?.criticalKeys ?? new Set(),
    includeMissing: false,
  });
  problems.push(...result.problems.map((problem) => `desktop community ${problem}`));
  communityNotices.push({
    surface: "desktop built-in",
    locale,
    missing: [],
    outdated: result.outdated,
    retired: result.retired,
  });
}

const desktopCommunityDir = join(root, "apps", "desktop", "src", "community", "locales");
const builtInLocales = new Set(desktopBuiltIns.map((definition) => definition?.locale));
for (const { path, data, error } of await discoverJsonCommunityLocales(desktopCommunityDir)) {
  const fileLocale = path.split(/[\\/]/).pop().replace(/\.json$/, "");
  if (!data) {
    problems.push(`desktop community ${fileLocale}: invalid JSON: ${error}`);
    continue;
  }
  const locale = typeof data.locale === "string" ? data.locale : fileLocale;
  if (OFFICIAL_LOCALES.includes(locale)) {
    problems.push(`desktop community: official locale ${locale} cannot be registered as community`);
    continue;
  }
  if (builtInLocales.has(locale)) continue;
  if (!desktopSource) {
    problems.push(`desktop community ${locale}: cannot load desktop en-US source catalog`);
    continue;
  }
  const result = validateCommunityLocaleData({
    locale,
    sourceCatalog: desktopSource.sourceCatalog,
    catalog: flattenMessages(data.messages ?? {}),
    metadata: data,
    coreKeys: new Set(),
    criticalKeys: desktopSource.criticalKeys,
    includeMissing: false,
  });
  problems.push(...result.problems.map((problem) => `desktop community ${problem}`));
  communityNotices.push({
    surface: "desktop",
    locale,
    missing: [],
    outdated: result.outdated,
    retired: result.retired,
  });
}

const apiCommunityDir = join(
  root,
  "apps",
  "api",
  "src",
  "opendirector_api",
  "community_locales",
);
const apiCatalogs = await discoverJsonCommunityLocales(apiCommunityDir);
if (apiCatalogs.length) {
  let apiSource = null;
  try {
    apiSource = await loadApiCommunityData(root);
  } catch (error) {
    problems.push(error.message);
  }
  if (!apiSource) {
    if (!problems.some((problem) => problem.startsWith("Failed to load API"))) {
      problems.push("api community: cannot load API en-US source catalog");
    }
  } else {
    for (const { path, data, error } of apiCatalogs) {
      const fileLocale = path.split(/[\\/]/).pop().replace(/\.json$/, "");
      if (!data) {
        problems.push(`api community ${fileLocale}: invalid JSON: ${error}`);
        continue;
      }
      const locale = typeof data.locale === "string" ? data.locale : fileLocale;
      if (OFFICIAL_LOCALES.includes(locale)) {
        problems.push(`api community: official locale ${locale} cannot be registered as community`);
        continue;
      }
      const result = validateCommunityLocaleData({
        locale,
        sourceCatalog: apiSource.sourceCatalog,
        catalog: flattenMessages(data.messages ?? {}),
        metadata: data,
        coreKeys: new Set(),
        criticalKeys: apiSource.criticalKeys,
        includeMissing: false,
      });
      problems.push(...result.problems.map((problem) => `api community ${problem}`));
      communityNotices.push({
        surface: "api",
        locale,
        missing: [],
        outdated: result.outdated,
        retired: result.retired,
      });
    }
  }
}

const counts = {};
let total = 0;
for (const dir of sourceRoots) {
  for (const file of await walk(dir)) {
    if (skip.some((pattern) => pattern.test(file))) continue;
    const lines = (await readFile(file, "utf8")).split(/\r?\n/);
    const count = lines.filter((line) => cjk.test(line)).length;
    if (!count) continue;
    counts[relative(root, file).replaceAll("\\", "/")] = count;
    total += count;
  }
}

if (process.argv.includes("--update")) {
  await writeFile(
    baselineFile,
    `${JSON.stringify({ total, counts }, null, 2)}\n`,
    "utf8",
  );
  console.log(
    `baseline updated: ${total} Chinese lines in ${Object.keys(counts).length} files`,
  );
  process.exit(problems.length ? 1 : 0);
}

let baseline = { total: 0, counts: {} };
try {
  baseline = JSON.parse(await readFile(baselineFile, "utf8"));
} catch {
  problems.push("scripts/i18n-baseline.json is missing; run with --update");
}

for (const [file, count] of Object.entries(counts)) {
  const allowed = baseline.counts?.[file] ?? 0;
  if (count > allowed)
    problems.push(
      `${file}: ${allowed} -> ${count} Chinese lines (translate them or update deliberately)`,
    );
}

for (const { surface, locale, missing, outdated, retired } of communityNotices) {
  const label = surface === "web" ? locale : `${surface} ${locale}`;
  if (missing.length) {
    console.log(`community ${label}: ${missing.length} missing key(s) (non-blocking)`);
    for (const key of missing) console.log(`  missing ${key}`);
  }
  if (outdated.length) {
    console.log(
      `community ${label}: ${outdated.length} outdated fingerprint(s) awaiting confirmation (non-blocking)`,
    );
    for (const { key, critical } of outdated) {
      console.log(
        `  outdated ${key}${critical ? " (critical: falls back to en-US at runtime)" : ""}`,
      );
    }
  }
  if (retired.length) {
    console.log(
      `community ${label}: ${retired.length} retired key(s) kept for cleanup (non-blocking)`,
    );
    for (const key of retired) console.log(`  retired ${key}`);
  }
}

console.log(
  `i18n: ${keyCount} keys, ${problems.length} problem(s), ${total} Chinese source lines (baseline ${baseline.total ?? 0})`,
);
for (const problem of problems) console.error(`- ${problem}`);
process.exit(problems.length ? 1 : 0);
