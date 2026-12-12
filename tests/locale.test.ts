import test from "node:test";
import assert from "node:assert/strict";
import { detectLocale, LOCALE_KEY } from "../../../apps/web/src/i18n/locale.ts";

function withBrowser(languages: string[], saved?: string) {
  const navigatorDescriptor = Object.getOwnPropertyDescriptor(
    globalThis,
    "navigator",
  );
  const storageDescriptor = Object.getOwnPropertyDescriptor(
    globalThis,
    "localStorage",
  );
  Object.defineProperty(globalThis, "navigator", {
    value: { languages },
    configurable: true,
  });
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (key: string) => (key === LOCALE_KEY ? (saved ?? null) : null),
      setItem: () => undefined,
    },
    configurable: true,
  });
  return () => {
    if (navigatorDescriptor)
      Object.defineProperty(globalThis, "navigator", navigatorDescriptor);
    else delete (globalThis as { navigator?: unknown }).navigator;
    if (storageDescriptor)
      Object.defineProperty(globalThis, "localStorage", storageDescriptor);
    else delete (globalThis as { localStorage?: unknown }).localStorage;
  };
}

test("saved preference wins over the browser language", () => {
  const restore = withBrowser(["zh-CN"], "en-US");
  try {
    assert.equal(detectLocale(), "en-US");
  } finally {
    restore();
  }
});

test("Chinese browsers default to Chinese and other languages to English", () => {
  let restore = withBrowser(["zh-CN"]);
  try {
    assert.equal(detectLocale(), "zh-CN");
  } finally {
    restore();
  }
  restore = withBrowser(["en-GB"]);
  try {
    assert.equal(detectLocale(), "en-US");
  } finally {
    restore();
  }
  restore = withBrowser(["ja-JP"]);
  try {
    assert.equal(detectLocale(), "en-US");
  } finally {
    restore();
  }
});

test("an invalid saved value falls back to browser detection", () => {
  const restore = withBrowser(["zh-Hant"], "fr-FR");
  try {
    assert.equal(detectLocale(), "zh-CN");
  } finally {
    restore();
  }
});

test("index.html boot script applies saved Arabic lang/dir before React mounts", async () => {
  const { readFile } = await import("node:fs/promises");
  const html = await readFile(new URL("../../../apps/web/index.html", import.meta.url), "utf8");
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  const boot = scripts.find((s) => s.includes("opendirector.locale.v1"));
  assert.ok(boot, "locale boot script present");
  const documentElement: Record<string, unknown> = { dataset: {} };
  const run = new Function("localStorage", "navigator", "document", boot);
  run(
    { getItem: () => "ar-EG" },
    { languages: ["en-US"], language: "en-US" },
    { documentElement, title: "", querySelector: () => null },
  );
  assert.equal(documentElement.lang, "ar-EG");
  assert.equal(documentElement.dir, "rtl");
  assert.equal((documentElement.dataset as Record<string, unknown>).locale, "ar-EG");
});
