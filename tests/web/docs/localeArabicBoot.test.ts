import test from "node:test";
import assert from "node:assert/strict";

function scriptBodies(html: string): string[] {
  const lower = html.toLowerCase();
  const bodies: string[] = [];
  let from = 0;
  for (;;) {
    const open = lower.indexOf("<script", from);
    if (open < 0) return bodies;
    const tagEnd = html.indexOf(">", open);
    if (tagEnd < 0) return bodies;
    const close = lower.indexOf("</script", tagEnd + 1);
    if (close < 0) return bodies;
    bodies.push(html.slice(tagEnd + 1, close));
    const closeEnd = html.indexOf(">", close);
    from = closeEnd < 0 ? html.length : closeEnd + 1;
  }
}

async function bootScript(): Promise<string> {
  const { readFile } = await import("node:fs/promises");
  const html = await readFile(
    new URL("../../../apps/web/index.html", import.meta.url),
    "utf8",
  );
  const boot = scriptBodies(html).find((s) => s.includes("opendirector.locale.v1"));
  assert.ok(boot, "locale boot script present");
  return boot;
}

test("index.html boot script applies saved Arabic lang/dir before React mounts", async () => {
  const boot = await bootScript();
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

test("index.html boot script detects Arabic from navigator languages", async () => {
  const boot = await bootScript();
  const run = new Function("localStorage", "navigator", "document", boot);
  const detect = (languages: string[]) => {
    const documentElement: Record<string, unknown> = { dataset: {} };
    run(
      { getItem: () => null },
      { languages, language: languages[0] },
      { documentElement, title: "", querySelector: () => null },
    );
    return documentElement;
  };
  assert.equal(detect(["ar-EG"]).lang, "ar-EG");
  assert.equal(detect(["ar-EG"]).dir, "rtl");
  assert.equal(detect(["ar"]).lang, "ar-EG");
  assert.equal(detect(["arn-CL"]).lang, "en-US");
  assert.equal(detect(["arn-CL"]).dir, "ltr");
  assert.equal(detect(["zh-TW"]).lang, "zh-CN");
});
