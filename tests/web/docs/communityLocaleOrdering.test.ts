import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { join, resolve } from "node:path";
import {
  registerCommunityLocale,
  unregisterCommunityLocale,
} from "../../../apps/web/src/i18n/community.ts";
import { detectLocale, LOCALE_KEY } from "../../../apps/web/src/i18n/locale.ts";

const ROOT = resolve(".");
const desktopLocaleUrl = new URL("../../../apps/desktop/src/locale.mjs", import.meta.url).href;
const desktopCommunityUrl = new URL(
  "../../../apps/desktop/src/community-locale.mjs",
  import.meta.url,
).href;

const INPUTS = ["fr-BE", "fr", "fr-CA", "fr-FR", "fr_CA", "en-US", "en-GB", "zh-Hant"];
const EXPECTED: Record<string, string> = {
  "fr-BE": "fr-CA",
  fr: "fr-CA",
  "fr-CA": "fr-CA",
  "fr-FR": "fr-FR",
  fr_CA: "fr-CA",
  "en-US": "en-US",
  "en-GB": "en-US",
  "zh-Hant": "zh-CN",
};

function detectWebLocale(language: string): string {
  const previousNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "navigator", {
    value: { languages: [language] },
    configurable: true,
  });
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (key: string) => (key === LOCALE_KEY ? null : null),
      setItem: () => undefined,
    },
    configurable: true,
  });
  try {
    return detectLocale();
  } finally {
    if (previousNavigator) Object.defineProperty(globalThis, "navigator", previousNavigator);
    else delete (globalThis as { navigator?: unknown }).navigator;
    if (previousStorage) Object.defineProperty(globalThis, "localStorage", previousStorage);
    else delete (globalThis as { localStorage?: unknown }).localStorage;
  }
}

function desktopLocaleSelections(order: string[]): Record<string, string> {
  const script = `
    import { localeFor } from ${JSON.stringify(desktopLocaleUrl)};
    import {
      registerCommunityLocale,
      unregisterCommunityLocale,
    } from ${JSON.stringify(desktopCommunityUrl)};
    const order = JSON.parse(process.env.ORDER ?? "[]");
    const inputs = JSON.parse(process.env.INPUTS ?? "[]");
    for (const locale of order) {
      registerCommunityLocale({ locale, direction: "ltr", messages: {}, sourceFingerprints: {} });
    }
    const result = Object.fromEntries(inputs.map((input) => [input, localeFor(input)]));
    for (const locale of order) unregisterCommunityLocale(locale);
    console.log(JSON.stringify(result));
  `;
  const output = execFileSync(process.execPath, ["--input-type=module", "-e", script], {
    cwd: ROOT,
    encoding: "utf8",
    env: {
      ...process.env,
      ORDER: JSON.stringify(order),
      INPUTS: JSON.stringify(INPUTS),
    },
    timeout: 10_000,
  });
  return JSON.parse(output);
}

function apiLocaleSelections(order: string[]): Record<string, string> {
  const script = `
import json
import sys
from opendirector_api.community_i18n import (
    clear_community_locales,
    locale_for_language,
    register_community_locale,
)
clear_community_locales()
for code in sys.argv[1:]:
    register_community_locale(code, direction='ltr', messages={}, source_fingerprints={})
print(json.dumps({value: locale_for_language(value) for value in ${
    JSON.stringify(INPUTS)
}}))
`;
  const pythonPath = [
    join(ROOT, "packages", "core", "src"),
    join(ROOT, "apps", "api", "src"),
    process.env.PYTHONPATH,
  ]
    .filter(Boolean)
    .join(":");
  const candidates = [
    process.env.PYTHON,
    process.env.VIRTUAL_ENV ? join(process.env.VIRTUAL_ENV, "bin", "python") : null,
    join(ROOT, ".venv", "bin", "python"),
    "python3",
    "python",
  ].filter(Boolean) as string[];
  let lastError: unknown;
  for (const candidate of candidates) {
    try {
      const output = execFileSync(candidate, ["-c", script, ...order], {
        cwd: ROOT,
        encoding: "utf8",
        env: { ...process.env, PYTHONPATH: pythonPath },
        timeout: 10_000,
      });
      return JSON.parse(output);
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError;
}

test("Community locale ordering — Web, API and Desktop select the same locale for reversed same-primary candidates", () => {
  const orders = [
    ["fr-FR", "fr-CA"],
    ["fr-CA", "fr-FR"],
  ];
  try {
    for (const order of orders) {
      unregisterCommunityLocale("fr-CA");
      unregisterCommunityLocale("fr-FR");
      for (const locale of order) {
        registerCommunityLocale({
          locale,
          direction: "ltr",
          messages: {},
          sourceFingerprints: {},
        });
      }
      const web = Object.fromEntries(INPUTS.map((input) => [input, detectWebLocale(input)]));
      const desktop = desktopLocaleSelections(order);
      const api = apiLocaleSelections(order);
      for (const input of INPUTS) {
        assert.equal(web[input], EXPECTED[input], `Web ${order.join(" -> ")} / ${input}`);
        assert.equal(desktop[input], EXPECTED[input], `Desktop ${order.join(" -> ")} / ${input}`);
        assert.equal(api[input], EXPECTED[input], `API ${order.join(" -> ")} / ${input}`);
      }
      assert.deepEqual(web, desktop);
      assert.deepEqual(web, api);
    }
  } finally {
    unregisterCommunityLocale("fr-CA");
    unregisterCommunityLocale("fr-FR");
  }
});
