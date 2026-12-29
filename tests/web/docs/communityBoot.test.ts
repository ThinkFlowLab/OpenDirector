import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { runInNewContext } from "node:vm";
import {
  registerCommunityLocale,
  unregisterCommunityLocale,
} from "../../../apps/web/src/i18n/community.ts";
import {
  applyDocumentLocale,
  detectLocale,
  LOCALE_KEY,
} from "../../../apps/web/src/i18n/locale.ts";
import {
  COMMUNITY_LOCALE_PLACEHOLDER,
  communityLocaleMetaPlugin,
  injectCommunityLocaleBootMeta,
  readCommunityLocaleBootMeta,
} from "../../../vite.community-locale-meta.ts";

const ENGLISH_TITLE = "OpenDirector · Creation Canvas";
const ENGLISH_DESCRIPTION =
  "A local creation canvas for organizing assets, editing images, arranging timelines and previewing scenes.";

function localeScript(html: string): string {
  const lower = html.toLowerCase();
  let cursor = 0;
  while (cursor < lower.length) {
    const open = lower.indexOf("<script", cursor);
    if (open === -1) break;
    const openEnd = lower.indexOf(">", open + 7);
    if (openEnd === -1) break;
    const close = lower.indexOf("</script", openEnd + 1);
    if (close === -1) break;
    const script = html.slice(openEnd + 1, close);
    if (script.includes("opendirector.locale.v1")) return script;
    cursor = close + 8;
  }
  assert.fail("locale boot script not found");
}

function runBoot(
  html: string,
  options: { saved: string | null; language: string },
): { lang: string; dir: string; locale: string; title: string; description: string } {
  const description = {
    content: "中文默认描述",
    setAttribute(_name: string, value: string) {
      this.content = value;
    },
  };
  const document = {
    documentElement: {
      lang: "zh-CN",
      dir: "ltr",
      dataset: {} as Record<string, string>,
    },
    title: "OpenDirector · 创作画布",
    querySelector(selector: string) {
      return selector === 'meta[name="description"]' ? description : null;
    },
  };
  runInNewContext(localeScript(html), {
    document,
    localStorage: { getItem: () => options.saved },
    navigator: { languages: [options.language] },
  });
  return {
    lang: document.documentElement.lang,
    dir: document.documentElement.dir,
    locale: document.documentElement.dataset.locale,
    title: document.title,
    description: description.content,
  };
}

test("Community boot metadata — plugin injection and pre-React document state", async () => {
  const localesDir = await mkdtemp(join(tmpdir(), "od-boot-meta-"));
  try {
    await writeFile(
      join(localesDir, "ar-EG.json"),
      `${JSON.stringify({
        locale: "ar-EG",
        direction: "rtl",
        displayName: "العربية",
        title: "OpenDirector · استوديو",
        description: "وصف عربي",
      }, null, 2)}\n`,
    );
    await writeFile(
      join(localesDir, "en-GB.json"),
      `${JSON.stringify({ locale: "en-GB", direction: "ltr" }, null, 2)}\n`,
    );
    await writeFile(join(localesDir, "broken.json"), "{\n");
    await writeFile(
      join(localesDir, "skip.json"),
      `${JSON.stringify({ direction: "rtl" })}\n`,
    );
    const meta = readCommunityLocaleBootMeta(localesDir);
    assert.deepEqual(meta.map((entry) => entry.locale), ["ar-EG", "en-GB"]);
    assert.equal(meta[0].direction, "rtl");

    const rawHtml = await readFile(resolve("apps/web/index.html"), "utf8");
    const plugin = communityLocaleMetaPlugin(localesDir);
    const hook = plugin.transformIndexHtml as {
      handler: (html: string) => string;
    };
    const html = hook.handler(rawHtml);
    assert.equal(html.includes(COMMUNITY_LOCALE_PLACEHOLDER), false);
    assert.match(html, /"locale":"ar-EG"/);

    const arabic = runBoot(html, { saved: "ar-EG", language: "en-US" });
    assert.deepEqual(arabic, {
      lang: "ar-EG",
      dir: "rtl",
      locale: "ar-EG",
      title: "OpenDirector · استوديو",
      description: "وصف عربي",
    });

    const englishGb = runBoot(html, { saved: "en-GB", language: "ar-EG" });
    assert.deepEqual(englishGb, {
      lang: "en-GB",
      dir: "ltr",
      locale: "en-GB",
      title: ENGLISH_TITLE,
      description: ENGLISH_DESCRIPTION,
    });

    const invalidSaved = runBoot(html, { saved: "not-a-locale", language: "en-US" });
    assert.deepEqual(invalidSaved, {
      lang: "en-US",
      dir: "ltr",
      locale: "en-US",
      title: ENGLISH_TITLE,
      description: ENGLISH_DESCRIPTION,
    });

    const invalidSavedBrowserArabic = runBoot(html, {
      saved: "not-a-locale",
      language: "ar-EG",
    });
    assert.equal(invalidSavedBrowserArabic.lang, "ar-EG");
    assert.equal(invalidSavedBrowserArabic.dir, "rtl");

    const noMetadata = injectCommunityLocaleBootMeta(rawHtml, []);
    const removedLocale = runBoot(noMetadata, { saved: "ar-EG", language: "en-US" });
    assert.deepEqual(removedLocale, {
      lang: "en-US",
      dir: "ltr",
      locale: "en-US",
      title: ENGLISH_TITLE,
      description: ENGLISH_DESCRIPTION,
    });

    const escaped = injectCommunityLocaleBootMeta(rawHtml, [
      {
        locale: "x-Test",
        direction: "ltr",
        title: "</script><script>alert(1)</script>",
      },
    ]);
    assert.equal(
      escaped.split("</script>").length,
      rawHtml.split("</script>").length,
    );
    assert.equal(
      runBoot(escaped, { saved: "x-Test", language: "en-US" }).title,
      "</script><script>alert(1)</script>",
    );
  } finally {
    await rm(localesDir, { recursive: true, force: true });
  }
});

function runReactLocale(options: {
  saved: string | null;
  language: string;
}): { lang: string; dir: string; locale: string } {
  const previousNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const previousDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const documentElement = {
    lang: "",
    dir: "",
    dataset: {} as Record<string, string>,
  };
  Object.defineProperty(globalThis, "navigator", {
    value: { languages: [options.language] },
    configurable: true,
  });
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (key: string) => (key === LOCALE_KEY ? options.saved : null),
    },
    configurable: true,
  });
  Object.defineProperty(globalThis, "document", {
    value: { documentElement },
    configurable: true,
  });
  try {
    const locale = detectLocale();
    applyDocumentLocale(locale);
    return {
      lang: documentElement.lang,
      dir: documentElement.dir,
      locale: documentElement.dataset.locale,
    };
  } finally {
    if (previousNavigator) Object.defineProperty(globalThis, "navigator", previousNavigator);
    else delete (globalThis as { navigator?: unknown }).navigator;
    if (previousStorage) Object.defineProperty(globalThis, "localStorage", previousStorage);
    else delete (globalThis as { localStorage?: unknown }).localStorage;
    if (previousDocument) Object.defineProperty(globalThis, "document", previousDocument);
    else delete (globalThis as { document?: unknown }).document;
  }
}

test("Community boot metadata — saved locale policy and browser fallback match React", async () => {
  const rawHtml = await readFile(resolve("apps/web/index.html"), "utf8");
  const meta = [
    {
      locale: "ar-EG",
      direction: "rtl" as const,
      title: "OpenDirector · استوديو",
      description: "وصف عربي",
    },
    { locale: "en-GB", direction: "ltr" as const },
    {
      locale: "fr-FR",
      direction: "ltr" as const,
      title: "OpenDirector · Studio",
      description: "Description française",
    },
  ];
  for (const entry of meta) {
    registerCommunityLocale({
      locale: entry.locale,
      direction: entry.direction,
      messages: {},
      sourceFingerprints: {},
    });
  }
  try {
    const html = injectCommunityLocaleBootMeta(rawHtml, meta);
    const cases: Array<{
      name: string;
      saved: string | null;
      language: string;
      expected: string;
      dir: "ltr" | "rtl";
    }> = [
      { name: "saved zh-CN", saved: "zh-CN", language: "en-US", expected: "zh-CN", dir: "ltr" },
      { name: "saved en-US", saved: "en-US", language: "zh-CN", expected: "en-US", dir: "ltr" },
      { name: "saved RTL community", saved: "ar-EG", language: "en-US", expected: "ar-EG", dir: "rtl" },
      { name: "saved LTR community", saved: "fr-FR", language: "zh-CN", expected: "fr-FR", dir: "ltr" },
      { name: "non-canonical underscore saved", saved: "fr_fr", language: "zh-CN", expected: "zh-CN", dir: "ltr" },
      { name: "non-canonical lower-case saved", saved: "en-us", language: "ar-EG", expected: "ar-EG", dir: "rtl" },
      { name: "saved with surrounding whitespace", saved: " en-US ", language: "zh-CN", expected: "zh-CN", dir: "ltr" },
      { name: "prototype constructor key", saved: "constructor", language: "zh-CN", expected: "zh-CN", dir: "ltr" },
      { name: "prototype __proto__ key", saved: "__proto__", language: "ar-EG", expected: "ar-EG", dir: "rtl" },
      { name: "prototype toString key", saved: "toString", language: "en-US", expected: "en-US", dir: "ltr" },
      { name: "unknown saved locale", saved: "not-a-locale", language: "zh-CN", expected: "zh-CN", dir: "ltr" },
      { name: "browser exact community", saved: null, language: "ar-EG", expected: "ar-EG", dir: "rtl" },
      { name: "browser primary community", saved: null, language: "ar-SA", expected: "ar-EG", dir: "rtl" },
      { name: "browser exact official", saved: null, language: "zh-CN", expected: "zh-CN", dir: "ltr" },
      { name: "browser Chinese primary fallback", saved: null, language: "zh-Hant", expected: "zh-CN", dir: "ltr" },
      { name: "browser English fallback", saved: null, language: "en-AU", expected: "en-US", dir: "ltr" },
      { name: "browser unknown language", saved: null, language: "ja-JP", expected: "en-US", dir: "ltr" },
    ];
    for (const item of cases) {
      const boot = runBoot(html, { saved: item.saved, language: item.language });
      const react = runReactLocale({ saved: item.saved, language: item.language });
      assert.deepEqual(
        { lang: boot.lang, dir: boot.dir, locale: boot.locale },
        react,
        `${item.name}: boot and React document locale must match`,
      );
      assert.deepEqual(
        react,
        { lang: item.expected, dir: item.dir, locale: item.expected },
        `${item.name}: expected locale`,
      );
    }

    const prototypeSaved = runBoot(html, { saved: "constructor", language: "ar-EG" });
    assert.deepEqual(prototypeSaved, {
      lang: "ar-EG",
      dir: "rtl",
      locale: "ar-EG",
      title: "OpenDirector · استوديو",
      description: "وصف عربي",
    });
    const rejectedNonCanonical = runBoot(html, { saved: "fr_fr", language: "zh-CN" });
    assert.deepEqual(rejectedNonCanonical, {
      lang: "zh-CN",
      dir: "ltr",
      locale: "zh-CN",
      title: "OpenDirector · 创作画布",
      description: "中文默认描述",
    });
    const rejectedNonCanonicalEnglish = runBoot(html, { saved: "fr_fr", language: "en-US" });
    assert.deepEqual(rejectedNonCanonicalEnglish, {
      lang: "en-US",
      dir: "ltr",
      locale: "en-US",
      title: ENGLISH_TITLE,
      description: ENGLISH_DESCRIPTION,
    });
  } finally {
    for (const entry of meta) unregisterCommunityLocale(entry.locale);
  }
});
