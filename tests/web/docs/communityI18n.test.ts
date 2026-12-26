import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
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
    assert.equal(translate("ar-EG", "common.settings"), enUS["common.settings"]);
    assert.equal(translate("ar-EG", "assistant.reply.showEarlier", { count: 1 }), "Show 1 earlier call");
    assert.equal(translate("ar-EG", "assistant.reply.showEarlier", { count: 2 }), "Show 2 earlier calls");
    assert.match(translate("ar-EG", "errors.mask.recognized", { count: 1 }), /\{count\}|1/);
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
});

test("Community i18n — validation flags placeholders, plurals, and core keys", () => {
  const sourceCatalog = {
    greeting: "Hello {name}",
    items: { one: "{count} item", other: "{count} items" },
    critical: "Delete permanently",
    coreOnly: "Core message",
    optional: "Optional message",
  };
  const catalog = {
    greeting: "مرحبا {nom}",
    items: { zero: "لا عناصر", one: "{count} عنصر", two: "{count} عنصران", few: "{count} عناصر", many: "{count} عنصراً", other: "{count} عنصر" },
    critical: "حذف {{count}}",
    optional: "اختياري",
  };
  const metadata = {
    locale: "ar-EG",
    direction: "rtl",
    sourceLocale: "en-US",
    sourceFingerprints: {
      greeting: scriptFingerprint(sourceCatalog.greeting),
      items: scriptFingerprint(sourceCatalog.items),
      optional: "stale",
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
  assert.ok(result.problems.some((problem) => problem.includes("{nom}")));
  assert.ok(result.problems.some((problem) => problem.includes("unsupported brace syntax")));
  assert.ok(result.problems.some((problem) => problem.includes("missing core key coreOnly")));
  assert.deepEqual(result.outdated, [
    { key: "critical", critical: true },
    { key: "optional", critical: false },
  ]);
  assert.deepEqual(result.missing, []);
  const { optional: _omitted, ...withoutOptional } = catalog;
  const missing = validateCommunityLocaleData({
    locale: "ar-EG",
    sourceCatalog,
    catalog: withoutOptional,
    metadata,
    coreKeys: new Set(["greeting"]),
    criticalKeys: new Set(["critical"]),
  });
  assert.deepEqual(missing.missing, ["coreOnly", "optional"]);
});

test("Community i18n — locale detection and RTL document direction", () => {
  registerCommunityLocale(fixtureDefinition());
  const previousNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const previousDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const storage: Record<string, string | null> = {};
  Object.defineProperty(globalThis, "navigator", {
    value: { languages: ["ar-EG"] },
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
    assert.equal(detectLocale(), "ar-EG");
    storage[LOCALE_KEY] = "zh-CN";
    assert.equal(detectLocale(), "zh-CN");
    storage[LOCALE_KEY] = "ar-EG";
    assert.equal(detectLocale(), "ar-EG");
    applyDocumentLocale("ar-EG");
    assert.equal(documentElement.lang, "ar-EG");
    assert.equal(documentElement.dataset.locale, "ar-EG");
    assert.equal(documentElement.dir, "rtl");
  } finally {
    unregisterCommunityLocale("ar-EG");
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
