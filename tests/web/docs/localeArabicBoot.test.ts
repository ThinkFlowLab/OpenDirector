import test from "node:test";
import assert from "node:assert/strict";

test("index.html boot script applies saved Arabic lang/dir before React mounts", async () => {
  const { readFile } = await import("node:fs/promises");
  const html = await readFile(new URL("../../../apps/web/index.html", import.meta.url), "utf8");
  const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script\s*>/gi)].map((m) => m[1]);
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
