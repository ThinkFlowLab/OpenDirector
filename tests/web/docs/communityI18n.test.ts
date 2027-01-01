import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import {
  getCommunityLocale,
  directionForLocale,
  isCriticalMessage,
  listCommunityLocales,
  registerCommunityLocale,
  supportedLocales,
  unregisterCommunityLocale,
} from "../../../apps/web/src/i18n/community.ts";
import { sourceFingerprint } from "../../../apps/web/src/i18n/fingerprint.ts";
import {
  applyDocumentLocale,
  detectLocale,
  isLocale,
  LOCALE_KEY,
} from "../../../apps/web/src/i18n/locale.ts";
import {
  getActiveLocale,
  setActiveLocale,
  translate,
} from "../../../apps/web/src/i18n/messages.ts";
import { enUS } from "../../../apps/web/src/i18n/messages/en-US/index.ts";
import {
  sourceFingerprint as scriptFingerprint,
  validateCommunityLocaleData,
} from "../../../scripts/lib/i18n-community.mjs";

function fixtureDefinition() {
  const messages = {
    "timeline.track.video": "مسار الفيديو",
    "canvasNodes.kind.timeline": "مسار قديم",
    "errors.generationFailure.permission": "صلاحية قديمة",
    "canvas.project.deletePermanentNote": "حذف دائم",
    "canvas.project.deleteAction": "حذف قديم",
    "canvas.rail.add": "أضف {label} {extra}",
    "assistant.reply.showEarlier": { one: "قديم {count}", other: "قديم {count}" },
    "errors.mask.recognized": {
      zero: "لم يتم التعرف على كائنات",
      one: "تم التعرف على {count} كائن",
      two: "تم التعرف على {count} كائنين",
      few: "تم التعرف على {count} كائنات",
      many: "تم التعرف على {count} كائناً",
      other: "تم التعرف على {count} كائن",
    },
  };
  return {
    locale: "ar-EG",
    direction: "rtl" as const,
    displayName: "العربية",
    messages,
    sourceFingerprints: {
      "timeline.track.video": sourceFingerprint(enUS["timeline.track.video"]),
      "canvasNode.kind.timeline": "stale",
      "canvasNodes.kind.timeline": "stale",
      "errors.generationFailure.permission": "stale",
      "canvas.project.deletePermanentNote": sourceFingerprint(
        enUS["canvas.project.deletePermanentNote"],
      ),
      "canvas.project.deleteAction": "stale",
      "canvas.rail.add": "stale",
      "assistant.reply.showEarlier": "stale",
      "errors.mask.recognized": sourceFingerprint(enUS["errors.mask.recognized"]),
    },
  };
}

test("Community i18n — fingerprint and fallback resolution", () => {
  assert.equal(sourceFingerprint("Hello {name}"), "80018fa4ae83dda7");
  assert.equal(
    sourceFingerprint({ one: "1 {count}", other: "{count} items" }),
    "cec33224793906ba",
  );
  assert.equal(sourceFingerprint("Hello {name}"), scriptFingerprint("Hello {name}"));
  assert.notEqual(
    sourceFingerprint({ one: "1 {count}", other: "{count} items" }),
    sourceFingerprint({ one: "1 {count}", other: "{count} objects" }),
  );
  assert.deepEqual(listCommunityLocales(), []);
  const originalLocale = getActiveLocale();
  registerCommunityLocale(fixtureDefinition());
  try {
    assert.equal(getCommunityLocale("ar-EG")?.direction, "rtl");
    assert.equal(directionForLocale("ar-EG"), "rtl");
    assert.equal(directionForLocale("zh-CN"), "ltr");
    assert.equal(isLocale("ar-EG"), true);
    assert.deepEqual(supportedLocales(), ["zh-CN", "en-US", "ar-EG"]);
    assert.equal(isCriticalMessage("errors.generationFailure.permission"), true);
    assert.equal(isCriticalMessage("timeline.track.video"), false);

    assert.equal(translate("ar-EG", "timeline.track.video"), "مسار الفيديو");
    assert.equal(translate("ar-EG", "canvasNodes.kind.timeline"), "مسار قديم");
    assert.equal(
      translate("ar-EG", "errors.generationFailure.permission"),
      enUS["errors.generationFailure.permission"],
    );
    assert.equal(
      translate("ar-EG", "canvas.project.deletePermanentNote"),
      "حذف دائم",
    );
    assert.equal(
      translate("ar-EG", "canvas.project.deleteAction"),
      enUS["canvas.project.deleteAction"],
    );
    assert.equal(translate("ar-EG", "canvas.rail.add", { label: "مسار" }), "Add مسار");
    assert.doesNotMatch(translate("ar-EG", "canvas.rail.add", { label: "مسار" }), /\{extra\}/);
    assert.equal(translate("ar-EG", "common.settings"), enUS["common.settings"]);
    assert.equal(translate("ar-EG", "assistant.reply.showEarlier", { count: 1 }), "Show 1 earlier call");
    assert.equal(translate("ar-EG", "assistant.reply.showEarlier", { count: 2 }), "Show 2 earlier calls");
    assert.equal(
      translate("ar-EG", "errors.mask.recognized", { count: 1 }),
      "تم التعرف على 1 كائن",
    );
    assert.equal(
      translate("ar-EG", "errors.mask.recognized", { count: 2 }),
      "تم التعرف على 2 كائنين",
    );
    assert.equal(translate("ar-EG", "common.settings"), "Settings");
    setActiveLocale("ar-EG");
    assert.equal(getActiveLocale(), "ar-EG");
    assert.equal(translate("ar-EG", "timeline.track.video"), "مسار الفيديو");
  } finally {
    setActiveLocale(originalLocale);
    unregisterCommunityLocale("ar-EG");
  }
  assert.equal(isLocale("ar-EG"), false);
  assert.deepEqual(listCommunityLocales(), []);
  registerCommunityLocale({ locale: "fr-FR", direction: "ltr", messages: {}, sourceFingerprints: {} });
  try {
    assert.equal(translate("fr-FR", "assistant.reply.showEarlier", { count: 0 }), "Show 0 earlier calls");
    assert.equal(translate("fr-FR", "assistant.reply.showEarlier", { count: 1 }), "Show 1 earlier call");
  } finally {
    unregisterCommunityLocale("fr-FR");
  }
});

test("Community i18n — validation flags malformed/stale shapes and core keys", () => {
  const sourceCatalog = {
    greeting: "Hello {name}",
    critical: "Delete permanently",
    items: {
      one: "{count} item",
      other: "{count} items",
    },
    mutable: "Hello {name}",
    coreOnly: "Core message",
    optional: "Optional message",
    retiredMalformed: "Retired",
    stringToPlural: "Plain text",
    pluralToString: {
      one: "{count} item",
      other: "{count} items",
    },
  };
  const catalog = {
    greeting: "مرحبا {{name}}",
    critical: "حذف {{count}}",
    items: {
      zero: "لا عناصر",
      one: "{count} عنصر",
      two: "{count} عنصران",
      few: "{count} عناصر",
      many: "{count} عنصراً",
      other: "{count} عنصر",
    },
    mutable: "مرحبا {nom}",
    optional: "اختياري",
    retired: "قديم",
    retiredMalformed: "{{bad}}",
    stringToPlural: {
      zero: "قديم",
      one: "قديم",
      two: "قديم",
      few: "قديم",
      many: "قديم",
      other: "قديم",
    },
    pluralToString: "قديم {count}",
  };
  const metadata = {
    locale: "ar-EG",
    direction: "rtl",
    sourceLocale: "en-US",
    sourceFingerprints: {
      greeting: "stale",
      critical: "stale",
      items: "stale",
      mutable: "stale",
      optional: "stale",
      retired: "stale",
      retiredMalformed: "stale",
      stringToPlural: "stale",
      pluralToString: "stale",
    },
  };
  const result = validateCommunityLocaleData({
    locale: "ar-EG",
    sourceCatalog,
    catalog,
    metadata,
    coreKeys: new Set(["greeting", "coreOnly"]),
    criticalKeys: new Set(["critical"]),
  });
  assert.ok(result.problems.some((problem) => problem.includes("greeting: unsupported brace syntax")));
  assert.ok(result.problems.some((problem) => problem.includes("critical: unsupported brace syntax")));
  assert.ok(result.problems.some((problem) => problem.includes("retiredMalformed: unsupported brace syntax")));
  assert.ok(result.problems.some((problem) => problem.includes("missing core key coreOnly")));
  assert.ok(!result.problems.some((problem) => problem.includes("mutable:")));
  assert.ok(!result.problems.some((problem) => problem.includes("stringToPlural:")));
  assert.ok(!result.problems.some((problem) => problem.includes("pluralToString:")));
  assert.deepEqual(result.outdated, [
    { key: "items", critical: false },
    { key: "mutable", critical: false },
    { key: "optional", critical: false },
    { key: "pluralToString", critical: false },
    { key: "stringToPlural", critical: false },
  ]);
  assert.deepEqual(result.retired, ["retired"]);
  assert.deepEqual(result.missing, []);

  const staleSource = {
    greeting: "Hello {name}",
    items: { one: "{count} item", other: "{count} items" },
    mutable: "Hello {name}",
    optional: "Optional",
    retiredMalformed: "Retired",
    stringToPlural: "Plain text",
    pluralToString: { one: "{count} item", other: "{count} items" },
  };
  const staleCatalog = {
    greeting: "مرحبا {name}",
    items: {
      zero: "لا عناصر",
      one: "{count} عنصر",
      two: "{count} عنصران",
      few: "{count} عناصر",
      many: "{count} عنصراً",
      other: "{count} عنصر",
    },
    mutable: "مرحبا {name}",
    optional: "اختياري",
    retiredMalformed: "قديم",
    stringToPlural: "قديم",
    pluralToString: "قديم",
  };
  const staleMetadata = {
    ...metadata,
    sourceFingerprints: {
      greeting: "stale",
      items: "stale",
      mutable: "stale",
      optional: "stale",
      retiredMalformed: "stale",
      stringToPlural: "stale",
      pluralToString: "stale",
    },
  };
  const staleResult = validateCommunityLocaleData({
    locale: "ar-EG",
    sourceCatalog: staleSource,
    catalog: staleCatalog,
    metadata: staleMetadata,
    coreKeys: new Set(),
    criticalKeys: new Set(),
  });
  assert.deepEqual(staleResult.problems, []);
  assert.deepEqual(staleResult.missing, []);
  assert.deepEqual(staleResult.outdated, [
    { key: "greeting", critical: false },
    { key: "items", critical: false },
    { key: "mutable", critical: false },
    { key: "optional", critical: false },
    { key: "pluralToString", critical: false },
    { key: "retiredMalformed", critical: false },
    { key: "stringToPlural", critical: false },
  ]);

  const changedSource = { ...staleSource, greeting: "Hello {other}" };
  const changed = validateCommunityLocaleData({
    locale: "ar-EG",
    sourceCatalog: changedSource,
    catalog: staleCatalog,
    metadata: staleMetadata,
    coreKeys: new Set(),
    criticalKeys: new Set(),
  });
  assert.ok(changed.outdated.some(({ key }) => key === "greeting"));
  assert.deepEqual(changed.problems, []);

  const current = validateCommunityLocaleData({
    locale: "ar-EG",
    sourceCatalog: changedSource,
    catalog: staleCatalog,
    metadata: {
      ...staleMetadata,
      sourceFingerprints: {
        ...staleMetadata.sourceFingerprints,
        greeting: scriptFingerprint(changedSource.greeting),
      },
    },
    coreKeys: new Set(),
    criticalKeys: new Set(),
  });
  assert.ok(current.problems.some((problem) => problem.includes("greeting: placeholders are")));

  const models = validateCommunityLocaleData({
    locale: "ar-EG",
    sourceCatalog: { "models.service.name": "Model service", "common.optional": "Optional" },
    catalog: { "common.optional": "اختياري" },
    metadata: {
      locale: "ar-EG",
      direction: "rtl",
      sourceLocale: "en-US",
      sourceFingerprints: { "common.optional": "stale" },
    },
    coreKeys: new Set(["models.service.name"]),
    criticalKeys: new Set(),
  });
  assert.ok(models.problems.some((problem) => problem.includes("missing core key models.service.name")));
});

test("Community i18n — locale detection exact match before primary fallback and RTL", () => {
  registerCommunityLocale(fixtureDefinition());
  registerCommunityLocale({ locale: "en-GB", direction: "ltr", messages: {}, sourceFingerprints: {} });
  registerCommunityLocale({ locale: "zh-TW", direction: "ltr", messages: {}, sourceFingerprints: {} });
  const previousNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const previousDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const storage: Record<string, string | null> = {};
  const navigatorValue = { languages: ["ar-EG"] };
  Object.defineProperty(globalThis, "navigator", {
    value: navigatorValue,
    configurable: true,
  });
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (key: string) => storage[key] ?? null,
      setItem: (key: string, value: string) => { storage[key] = value; },
    },
    configurable: true,
  });
  const documentElement = { lang: "", dataset: {} as Record<string, string>, dir: "" };
  Object.defineProperty(globalThis, "document", {
    value: { documentElement },
    configurable: true,
  });
  try {
    const detect = (language: string) => {
      navigatorValue.languages = [language];
      return detectLocale();
    };
    assert.equal(detect("en-US"), "en-US");
    assert.equal(detect("zh-CN"), "zh-CN");
    assert.equal(detect("en-GB"), "en-GB");
    assert.equal(detect("zh-TW"), "zh-TW");
    assert.equal(detect("en-AU"), "en-US");
    assert.equal(detect("zh-Hant"), "zh-CN");
    assert.equal(detect("ar-EG"), "ar-EG");
    assert.equal(detect("ar"), "ar-EG");
    storage[LOCALE_KEY] = "zh-CN";
    assert.equal(detect("ar-EG"), "zh-CN");
    storage[LOCALE_KEY] = "ar-EG";
    assert.equal(detect("en-US"), "ar-EG");
    storage[LOCALE_KEY] = "not-a-locale";
    assert.equal(detect("en-US"), "en-US");
    storage[LOCALE_KEY] = null;
    applyDocumentLocale("ar-EG");
    assert.equal(documentElement.lang, "ar-EG");
    assert.equal(documentElement.dataset.locale, "ar-EG");
    assert.equal(documentElement.dir, "rtl");
  } finally {
    unregisterCommunityLocale("ar-EG");
    unregisterCommunityLocale("en-GB");
    unregisterCommunityLocale("zh-TW");
    if (previousNavigator) Object.defineProperty(globalThis, "navigator", previousNavigator);
    else delete (globalThis as { navigator?: unknown }).navigator;
    if (previousStorage) Object.defineProperty(globalThis, "localStorage", previousStorage);
    else delete (globalThis as { localStorage?: unknown }).localStorage;
    if (previousDocument) Object.defineProperty(globalThis, "document", previousDocument);
    else delete (globalThis as { document?: unknown }).document;
  }
});


test("Community i18n — refresh CLI updates and confirms selected fingerprints", async () => {
  const root = await mkdtemp(join(tmpdir(), "od-i18n-refresh-"));
  try {
    for (const locale of ["zh-CN", "en-US"]) {
      await mkdir(join(root, "apps", "web", "src", "i18n", "messages", locale), { recursive: true });
    }
    await mkdir(join(root, "apps", "web", "src", "i18n", "community", "locales"), { recursive: true });
    await mkdir(join(root, "apps", "web", "src", "i18n", "messages", "ar-Test"), { recursive: true });
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "en-US", "index.ts"),
      'export const enUS = { greeting: "Hello {name}", plural: { one: "{count} item", other: "{count} items" } };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "zh-CN", "index.ts"),
      'export const zhCN = { greeting: "你好 {name}", plural: { one: "{count} 项", other: "{count} 项" } };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "ar-Test", "index.ts"),
      'export const arTest = { greeting: "مرحبا {name}", plural: { one: "{count}", other: "{count}" } };\n',
    );
    const metadataPath = join(root, "apps", "web", "src", "i18n", "community", "locales", "ar-Test.json");
    await writeFile(
      metadataPath,
      `${JSON.stringify({
        locale: "ar-Test",
        direction: "rtl",
        displayName: "Test",
        sourceLocale: "en-US",
        sourceFingerprints: {},
      }, null, 2)}\n`,
    );
    const script = resolve("scripts/refresh-i18n-fingerprints.mjs");
    const output = execFileSync(process.execPath, [script, "ar-Test", "greeting"], {
      cwd: root,
      encoding: "utf8",
    });
    assert.match(output, /refreshed 1 fingerprint/);
    let metadata = JSON.parse(await readFile(metadataPath, "utf8"));
    assert.equal(metadata.sourceFingerprints.greeting, sourceFingerprint("Hello {name}"));
    assert.equal(metadata.sourceFingerprints.plural, undefined);
    execFileSync(process.execPath, [script, "ar-Test", "plural"], { cwd: root, encoding: "utf8" });
    metadata = JSON.parse(await readFile(metadataPath, "utf8"));
    assert.equal(
      metadata.sourceFingerprints.plural,
      sourceFingerprint({ one: "{count} item", other: "{count} items" }),
    );
    assert.equal(metadata.sourceFingerprints.greeting, sourceFingerprint("Hello {name}"));
    assert.equal(metadata.direction, "rtl");
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});


test("Community i18n — refresh CLI confirms desktop and API catalogs", async () => {
  const root = await mkdtemp(join(tmpdir(), "od-i18n-refresh-surfaces-"));
  try {
    await mkdir(join(root, "apps", "desktop", "src", "community", "locales"), { recursive: true });
    await mkdir(join(root, "apps", "api", "src", "opendirector_api", "community_locales"), { recursive: true });
    await mkdir(join(root, "scripts"), { recursive: true });
    await writeFile(
      join(root, "apps", "desktop", "src", "locale.mjs"),
      'export const messages = { "en-US": { retry: "Retry", desktopGreeting: "Hello {name}" }, "zh-CN": { retry: "重试", desktopGreeting: "你好 {name}" } };\nexport const DESKTOP_CRITICAL_KEYS = new Set();\n',
    );
    await writeFile(
      join(root, "apps", "desktop", "src", "migration-locale.mjs"),
      'export const migrationMessages = { "en-US": { retry: "Retry unresolved projects", migrationGreeting: "Hi {name}" }, "zh-CN": { retry: "重试未完成项", migrationGreeting: "嗨 {name}" } };\nexport const MIGRATION_CRITICAL_KEYS = new Set(["migration.retry"]);\n',
    );
    const desktopPath = join(root, "apps", "desktop", "src", "community", "locales", "ar-Test.json");
    await writeFile(
      desktopPath,
      `${JSON.stringify({
        locale: "ar-Test",
        direction: "rtl",
        sourceLocale: "en-US",
        sourceFingerprints: {},
        messages: {
          retry: "إعادة سطح المكتب",
          desktopGreeting: "مرحبا {name}",
          migration: {
            retry: "إعادة الترحيل",
            migrationGreeting: "أهلا {name}",
          },
        },
      }, null, 2)}\n`,
    );
    await writeFile(
      join(root, "scripts", "api_i18n_source.py"),
      'import json\nprint(json.dumps({"source": {"apiGreeting": "Hello {name}", "apiOnly": "Only"}, "critical": ["apiGreeting"]}))\n',
    );
    const apiPath = join(root, "apps", "api", "src", "opendirector_api", "community_locales", "ar-Test.json");
    await writeFile(
      apiPath,
      `${JSON.stringify({
        locale: "ar-Test",
        direction: "rtl",
        sourceLocale: "en-US",
        sourceFingerprints: {},
        messages: { apiGreeting: "مرحبا {name}" },
      }, null, 2)}\n`,
    );
    const script = resolve("scripts/refresh-i18n-fingerprints.mjs");
    const output = execFileSync(process.execPath, [script, "ar-Test"], {
      cwd: root,
      encoding: "utf8",
    });
    assert.match(output, /refreshed 5 fingerprint/);
    const desktop = JSON.parse(await readFile(desktopPath, "utf8"));
    assert.equal(desktop.sourceFingerprints.retry, sourceFingerprint("Retry"));
    assert.equal(
      desktop.sourceFingerprints["migration.retry"],
      sourceFingerprint("Retry unresolved projects"),
    );
    assert.notEqual(
      desktop.sourceFingerprints.retry,
      desktop.sourceFingerprints["migration.retry"],
    );
    assert.equal(desktop.sourceFingerprints.desktopGreeting, sourceFingerprint("Hello {name}"));
    assert.equal(
      desktop.sourceFingerprints["migration.migrationGreeting"],
      sourceFingerprint("Hi {name}"),
    );
    const api = JSON.parse(await readFile(apiPath, "utf8"));
    assert.equal(api.sourceFingerprints.apiGreeting, sourceFingerprint("Hello {name}"));
    assert.equal(api.sourceFingerprints.apiOnly, undefined);
    assert.equal(desktop.direction, "rtl");
    assert.equal(api.direction, "rtl");
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("Community i18n — selected refresh skips disjoint surfaces and writes nothing on error", async () => {
  const root = await mkdtemp(join(tmpdir(), "od-i18n-refresh-multi-"));
  try {
    for (const locale of ["zh-CN", "en-US"]) {
      await mkdir(join(root, "apps", "web", "src", "i18n", "messages", locale), { recursive: true });
    }
    await mkdir(join(root, "apps", "web", "src", "i18n", "messages", "ar-Test"), { recursive: true });
    await mkdir(join(root, "apps", "web", "src", "i18n", "community", "locales"), { recursive: true });
    await mkdir(join(root, "apps", "desktop", "src", "community", "locales"), { recursive: true });
    await mkdir(join(root, "apps", "api", "src", "opendirector_api", "community_locales"), { recursive: true });
    await mkdir(join(root, "scripts"), { recursive: true });
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "en-US", "index.ts"),
      'export const enUS = { webKey: "Hello web {name}", sourceOnly: "Source only {name}" };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "zh-CN", "index.ts"),
      'export const zhCN = { webKey: "你好 {name}", sourceOnly: "仅源 {name}" };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "ar-Test", "index.ts"),
      'export const arTest = { webKey: "مرحبا {name}" };\n',
    );
    const webMetadataPath = join(root, "apps", "web", "src", "i18n", "community", "locales", "ar-Test.json");
    const webMetadata = {
      locale: "ar-Test",
      direction: "rtl",
      displayName: "Test",
      sourceLocale: "en-US",
      sourceFingerprints: {},
    };
    await writeFile(webMetadataPath, `${JSON.stringify(webMetadata, null, 2)}\n`);
    await writeFile(
      join(root, "apps", "desktop", "src", "locale.mjs"),
      'export const messages = { "en-US": { desktopKey: "Desktop surface" }, "zh-CN": { desktopKey: "桌面" } };\nexport const DESKTOP_CRITICAL_KEYS = new Set();\n',
    );
    await writeFile(
      join(root, "apps", "desktop", "src", "migration-locale.mjs"),
      'export const migrationMessages = { "en-US": {}, "zh-CN": {} };\nexport const MIGRATION_CRITICAL_KEYS = new Set();\n',
    );
    const desktopPath = join(root, "apps", "desktop", "src", "community", "locales", "ar-Test.json");
    await writeFile(
      desktopPath,
      `${JSON.stringify({
        locale: "ar-Test",
        direction: "rtl",
        sourceLocale: "en-US",
        sourceFingerprints: {},
        messages: { desktopKey: "سطح المكتب" },
      }, null, 2)}\n`,
    );
    await writeFile(
      join(root, "scripts", "api_i18n_source.py"),
      'import json\nprint(json.dumps({"source": {"apiKey": "API surface"}, "critical": []}))\n',
    );
    const apiPath = join(root, "apps", "api", "src", "opendirector_api", "community_locales", "ar-Test.json");
    await writeFile(
      apiPath,
      `${JSON.stringify({
        locale: "ar-Test",
        direction: "rtl",
        sourceLocale: "en-US",
        sourceFingerprints: {},
        messages: { apiKey: "واجهة API" },
      }, null, 2)}\n`,
    );
    const script = resolve("scripts/refresh-i18n-fingerprints.mjs");
    const beforeError = {
      web: await readFile(webMetadataPath, "utf8"),
      desktop: await readFile(desktopPath, "utf8"),
      api: await readFile(apiPath, "utf8"),
    };
    const missing = spawnSync(process.execPath, [script, "ar-Test", "not-a-key"], {
      cwd: root,
      encoding: "utf8",
    });
    assert.notEqual(missing.status, 0);
    assert.match(missing.stderr, /Unknown en-US key: not-a-key/);
    assert.equal(await readFile(webMetadataPath, "utf8"), beforeError.web);
    assert.equal(await readFile(desktopPath, "utf8"), beforeError.desktop);
    assert.equal(await readFile(apiPath, "utf8"), beforeError.api);

    const sourceOnly = spawnSync(process.execPath, [script, "ar-Test", "sourceOnly"], {
      cwd: root,
      encoding: "utf8",
    });
    assert.notEqual(sourceOnly.status, 0);
    assert.match(sourceOnly.stderr, /Missing ar-Test translation: sourceOnly/);
    assert.equal(await readFile(webMetadataPath, "utf8"), beforeError.web);

    const webOnly = execFileSync(process.execPath, [script, "ar-Test", "webKey"], {
      cwd: root,
      encoding: "utf8",
    });
    assert.match(webOnly, /refreshed 1 fingerprint/);
    const webAfter = JSON.parse(await readFile(webMetadataPath, "utf8"));
    assert.equal(webAfter.sourceFingerprints.webKey, sourceFingerprint("Hello web {name}"));
    assert.equal(await readFile(desktopPath, "utf8"), beforeError.desktop);
    assert.equal(await readFile(apiPath, "utf8"), beforeError.api);
    const webText = await readFile(webMetadataPath, "utf8");

    const output = execFileSync(
      process.execPath,
      [script, "ar-Test", "desktopKey", "apiKey"],
      { cwd: root, encoding: "utf8" },
    );
    assert.match(output, /refreshed 2 fingerprint/);
    assert.equal(await readFile(webMetadataPath, "utf8"), webText);
    const desktopAfter = JSON.parse(await readFile(desktopPath, "utf8"));
    assert.equal(desktopAfter.sourceFingerprints.desktopKey, sourceFingerprint("Desktop surface"));
    assert.equal(desktopAfter.sourceFingerprints.webKey, undefined);
    const apiAfter = JSON.parse(await readFile(apiPath, "utf8"));
    assert.equal(apiAfter.sourceFingerprints.apiKey, sourceFingerprint("API surface"));
    assert.equal(apiAfter.sourceFingerprints.webKey, undefined);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("Community i18n — check:i18n validates desktop/API catalogs and core model keys", async () => {
  const root = await mkdtemp(join(tmpdir(), "od-i18n-check-"));
  try {
    for (const locale of ["zh-CN", "en-US"]) {
      await mkdir(join(root, "apps", "web", "src", "i18n", "messages", locale), { recursive: true });
    }
    await mkdir(join(root, "apps", "web", "src", "i18n", "messages", "ar-Test"), { recursive: true });
    await mkdir(join(root, "apps", "web", "src", "i18n", "community", "locales"), { recursive: true });
    await mkdir(join(root, "apps", "desktop", "src", "community"), { recursive: true });
    await mkdir(join(root, "apps", "api", "src", "opendirector_api", "community_locales"), { recursive: true });
    await mkdir(join(root, "scripts"), { recursive: true });
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "en-US", "index.ts"),
      'export const enUS = { "models.service.name": "Model service", "common.optional": "Optional", greeting: "Hello {name}" };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "zh-CN", "index.ts"),
      'export const zhCN = { "models.service.name": "模型服务", "common.optional": "可选", greeting: "你好 {name}" };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "ar-Test", "index.ts"),
      'export const arTest = { greeting: "مرحبا {nom}", retired: "قديم" };\n',
    );
    const webMetadata = {
      locale: "ar-Test",
      direction: "rtl",
      displayName: "Test",
      sourceLocale: "en-US",
      sourceFingerprints: { greeting: "stale", retired: "stale" },
    };
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "community", "locales", "ar-Test.json"),
      `${JSON.stringify(webMetadata, null, 2)}\n`,
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "community", "index.ts"),
      `export const builtInCommunityLocales = [{ locale: "ar-Test", direction: "rtl", displayName: "Test", messages: { greeting: "مرحبا {nom}", retired: "قديم" }, sourceFingerprints: { greeting: "stale", retired: "stale" } }];\n`,
    );
    await writeFile(
      join(root, "apps", "desktop", "src", "locale.mjs"),
      'export const messages = { "en-US": { desktopGreeting: "Hello {name}", retry: "Retry" }, "zh-CN": { desktopGreeting: "你好 {name}", retry: "重试" } };\nexport const DESKTOP_CRITICAL_KEYS = new Set();\n',
    );
    await writeFile(
      join(root, "apps", "desktop", "src", "migration-locale.mjs"),
      'export const migrationMessages = { "en-US": { migrationGreeting: "Hi {name}", retry: "Retry unresolved projects" }, "zh-CN": { migrationGreeting: "嗨 {name}", retry: "重试未完成项" } };\nexport const MIGRATION_CRITICAL_KEYS = new Set(["migration.retry"]);\n',
    );
    await writeFile(
      join(root, "apps", "desktop", "src", "community", "index.mjs"),
      'export const builtInCommunityLocales = [{ locale: "ar-D", direction: "rtl", sourceLocale: "en-US", messages: { desktopGreeting: "أهلا {{name}}" }, sourceFingerprints: { desktopGreeting: "stale" } }];\n',
    );
    await writeFile(
      join(root, "scripts", "api_i18n_source.py"),
      'import json\nprint(json.dumps({"source": {"apiGreeting": "Hello {name}"}, "critical": ["apiGreeting"]}))\n',
    );
    await writeFile(
      join(root, "apps", "api", "src", "opendirector_api", "community_locales", "ar-Test.json"),
      `${JSON.stringify({
        locale: "ar-Test",
        direction: "rtl",
        sourceLocale: "en-US",
        sourceFingerprints: { apiGreeting: "stale" },
        messages: { apiGreeting: "مرحبا {{name}}" },
      }, null, 2)}\n`,
    );
    await writeFile(
      join(root, "scripts", "i18n-baseline.json"),
      `${JSON.stringify({ total: 0, counts: {} }, null, 2)}\n`,
    );
    await writeFile(
      join(root, "scripts", "i18n-core-keys.json"),
      `${JSON.stringify(["models.service.name"])}\n`,
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "community", "critical-keys.json"),
      `${JSON.stringify([])}\n`,
    );
    const result = spawnSync(process.execPath, [resolve("scripts/check-i18n.mjs")], {
      cwd: root,
      encoding: "utf8",
      env: process.env,
    });
    assert.notEqual(result.status, 0);
    const output = `${result.stdout}\n${result.stderr}`;
    assert.match(output, /missing core key models\.service\.name/);
    assert.match(output, /desktop community ar-D: desktopGreeting: unsupported brace syntax/);
    assert.match(output, /api community ar-Test: apiGreeting: unsupported brace syntax/);
    assert.match(output, /outdated greeting/);
    assert.match(output, /retired retired/);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("Community i18n — check:i18n rejects inconsistent web registrations", async () => {
  const root = await mkdtemp(join(tmpdir(), "od-i18n-web-registration-"));
  const runCheck = () =>
    spawnSync(process.execPath, [resolve("scripts/check-i18n.mjs")], {
      cwd: root,
      encoding: "utf8",
      env: process.env,
    });
  try {
    for (const locale of ["zh-CN", "en-US"]) {
      await mkdir(join(root, "apps", "web", "src", "i18n", "messages", locale), { recursive: true });
    }
    await mkdir(join(root, "apps", "web", "src", "i18n", "messages", "ar-Test"), { recursive: true });
    await mkdir(join(root, "apps", "web", "src", "i18n", "community", "locales"), { recursive: true });
    await mkdir(join(root, "scripts"), { recursive: true });
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "en-US", "index.ts"),
      'export const enUS = { greeting: "Hello {name}" };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "zh-CN", "index.ts"),
      'export const zhCN = { greeting: "你好 {name}" };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "messages", "ar-Test", "index.ts"),
      'export const arTest = { greeting: "مرحبا {name}" };\n',
    );
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "community", "locales", "ar-Test.json"),
      `${JSON.stringify({
        locale: "ar-Test",
        direction: "rtl",
        displayName: "Test",
        sourceLocale: "en-US",
        sourceFingerprints: { greeting: sourceFingerprint("Hello {name}") },
      }, null, 2)}\n`,
    );
    await writeFile(
      join(root, "scripts", "i18n-baseline.json"),
      `${JSON.stringify({ total: 0, counts: {} }, null, 2)}\n`,
    );
    await writeFile(join(root, "scripts", "i18n-core-keys.json"), "[]\n");
    await writeFile(
      join(root, "apps", "web", "src", "i18n", "community", "critical-keys.json"),
      "[]\n",
    );
    const indexPath = join(root, "apps", "web", "src", "i18n", "community", "index.ts");
    const writeBuiltIns = (value: string) =>
      writeFile(indexPath, `export const builtInCommunityLocales = ${value};\n`);

    await writeBuiltIns(
      '[{ locale: "ar-Test", direction: "ltr", displayName: "Test", messages: { greeting: "مرحبا {name}" }, sourceFingerprints: { greeting: "' +
        sourceFingerprint("Hello {name}") +
        '" } }]',
    );
    const directionMismatch = runCheck();
    assert.notEqual(directionMismatch.status, 0);
    assert.match(
      `${directionMismatch.stdout}\n${directionMismatch.stderr}`,
      /built-in direction does not match metadata/,
    );

    await writeBuiltIns(
      '[{ locale: "ar-Test", direction: "rtl", displayName: "Test", messages: { greeting: "غير مطابق" }, sourceFingerprints: { greeting: "' +
        sourceFingerprint("Hello {name}") +
        '" } }]',
    );
    const messageMismatch = runCheck();
    assert.notEqual(messageMismatch.status, 0);
    assert.match(
      `${messageMismatch.stdout}\n${messageMismatch.stderr}`,
      /built-in messages do not match catalog/,
    );

    await writeBuiltIns("[]");
    const orphan = runCheck();
    assert.notEqual(orphan.status, 0);
    assert.match(
      `${orphan.stdout}\n${orphan.stderr}`,
      /catalog\/metadata is not registered in community\/index\.ts/,
    );

    await writeBuiltIns(
      '[{ locale: "ar-Missing", direction: "rtl", messages: {}, sourceFingerprints: {} }]',
    );
    const missing = runCheck();
    assert.notEqual(missing.status, 0);
    const missingOutput = `${missing.stdout}\n${missing.stderr}`;
    assert.match(missingOutput, /ar-Missing: built-in locale has no catalog/);
    assert.match(missingOutput, /ar-Missing: built-in locale has no metadata/);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
