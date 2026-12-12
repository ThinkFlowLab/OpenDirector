import assert from "node:assert/strict";
import { test } from "node:test";
import { translate } from "../../../apps/web/src/i18n/messages.ts";
import { zhCN } from "../../../apps/web/src/i18n/messages/zh-CN/index.ts";
import { enUS } from "../../../apps/web/src/i18n/messages/en-US/index.ts";
import { isLocale } from "../../../apps/web/src/i18n/locale.ts";

import { arEG } from "../../../apps/web/src/i18n/messages/ar-EG/index.ts";
import { execFile } from "node:child_process";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

test("all catalogs expose exactly the same keys", () => {
  assert.deepEqual(Object.keys(enUS).sort(), Object.keys(zhCN).sort());
  assert.deepEqual(Object.keys(arEG).sort(), Object.keys(zhCN).sort());
});

test("translates stable keys in both locales", () => {
  assert.equal(translate("zh-CN", "timeline.track.video"), "画面轨");
  assert.equal(translate("en-US", "timeline.track.video"), "Video track");
  assert.equal(translate("ar-EG", "timeline.track.video"), "مسار الفيديو");
});

test("interpolates named parameters", () => {
  assert.equal(
    translate("zh-CN", "timeline.track.audioNumber", { number: 3 }),
    "音频轨 3",
  );
  assert.equal(
    translate("en-US", "timeline.track.audioNumber", { number: 3 }),
    "Audio track 3",
  );
});

test("selects English plurals by count", () => {
  assert.equal(
    translate("en-US", "assistant.reply.showEarlier", { count: 1 }),
    "Show 1 earlier call",
  );
  assert.equal(
    translate("en-US", "assistant.reply.showEarlier", { count: 2 }),
    "Show 2 earlier calls",
  );
});

test("recognizes supported locale values only", () => {
  assert.equal(isLocale("zh-CN"), true);
  assert.equal(isLocale("en-US"), true);
  assert.equal(isLocale("ar-EG"), true);
  assert.equal(isLocale("en"), false);
  assert.equal(isLocale(null), false);
});

const runCheckI18n = promisify(execFile);

async function checkI18nFixture(arCatalog: string) {
  const root = await mkdtemp(join(tmpdir(), "od-i18n-"));
  try {
    for (const [locale, body] of [
      ["zh-CN", '"a.one": "甲 {name}",\n  "a.two": "乙"'],
      ["en-US", '"a.one": "A {name}",\n  "a.two": "B"'],
      ["ar-EG", arCatalog],
    ] as const) {
      const dir = join(root, "apps", "web", "src", "i18n", "messages", locale);
      await mkdir(dir, { recursive: true });
      await writeFile(
        join(dir, "common.ts"),
        `export const common = {\n  ${body},\n};\n`,
      );
    }
    await mkdir(join(root, "scripts"), { recursive: true });
    await writeFile(
      join(root, "scripts", "i18n-baseline.json"),
      JSON.stringify({ total: 0, counts: {} }),
    );
    const script = new URL("../../../scripts/check-i18n.mjs", import.meta.url)
      .pathname;
    return await runCheckI18n(process.execPath, [script], { cwd: root });
  } finally {
    await rm(root, { recursive: true, force: true });
  }
}

test("check-i18n passes a complete Arabic catalog", async () => {
  const { stdout } = await checkI18nFixture(
    '"a.one": "أ {name}",\n  "a.two": "ب"',
  );
  assert.match(stdout, /0 problem/);
});

test("check-i18n fails when an Arabic key or placeholder is missing", async () => {
  await assert.rejects(
    checkI18nFixture('"a.one": "أ"'),
    (error: { stderr?: string }) => {
      assert.match(error.stderr ?? "", /ar-EG\/common\.ts: missing key a\.two/);
      assert.match(error.stderr ?? "", /placeholders for a\.one/);
      return true;
    },
  );
});
