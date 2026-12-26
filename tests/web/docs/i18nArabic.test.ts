import assert from "node:assert/strict";
import { test } from "node:test";
import { execFile } from "node:child_process";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";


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
    const script = fileURLToPath(
      new URL("../../../scripts/check-i18n.mjs", import.meta.url),
    );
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
