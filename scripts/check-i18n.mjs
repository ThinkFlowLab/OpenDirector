#!/usr/bin/env node
/**
 * Guards the bilingual catalogs and the remaining translation backlog.
 *
 * - zh-CN is canonical: every key must exist in en-US, and vice versa.
 * - A source file may not gain new Chinese UI lines. Existing counts live in
 *   scripts/i18n-baseline.json and should only go down.
 *
 * Usage:
 *   node scripts/check-i18n.mjs            check
 *   node scripts/check-i18n.mjs --update   refresh the backlog baseline
 */
import { readFile, readdir, writeFile } from "node:fs/promises";
import { join, relative } from "node:path";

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

function keysOf(text) {
  const keys = new Set();
  for (const match of text.matchAll(/^\s*"([^"]+)"\s*:/gm)) keys.add(match[1]);
  return keys;
}

const placeholdersOf = (text) =>
  new Set([...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]));

function entriesOf(text) {
  const entries = new Map();
  const matches = [...text.matchAll(/^\s*"([^"]+)"\s*:/gm)];
  matches.forEach((match, index) => {
    const start = match.index + match[0].length;
    const end =
      index + 1 < matches.length ? matches[index + 1].index : text.length;
    const segment = text.slice(start, end);
    let forms = null;
    let formValues = null;
    if (segment.trimStart().startsWith("{")) {
      forms = new Map();
      formValues = new Map();
      for (const form of segment.matchAll(
        /\b(zero|one|two|few|many|other)\s*:\s*"((?:[^"\\]|\\.)*)"/g,
      )) {
        forms.set(form[1], placeholdersOf(form[2]));
        formValues.set(form[1], form[2]);
      }
    }
    // Placeholders and script checks read the parsed string values only, so
    // comments, plural keys, and escape sequences in the raw segment cannot
    // leak into the comparison.
    const values = formValues
      ? [...formValues.values()]
      : [...segment.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((m) => m[1]);
    const valueText = values
      .join(" ")
      .replace(/\\[nrtbfv'"\\]/g, " ")
      .replace(/\{(\w+)\}/g, "");
    const placeholders = forms
      ? new Set([...forms.values()].flatMap((set) => [...set]))
      : placeholdersOf(segment);
    entries.set(match[1], {
      placeholders,
      forms,
      formValues,
      hasArabic: /[\u0600-\u06FF]/.test(valueText),
      hasLatin: /[A-Za-z]/.test(valueText),
    });
  });
  return entries;
}

const sameSet = (a, b) =>
  a.size === b.size && [...a].every((item) => b.has(item));
const showSet = (set) =>
  [...set]
    .sort()
    .map((name) => `{${name}}`)
    .join(" ") || "(none)";

const zhDir = join(catalogRoot, "zh-CN");
const enDir = join(catalogRoot, "en-US");
const arDir = join(catalogRoot, "ar-EG");
const zhFiles = (await readdir(zhDir)).filter((name) => name.endsWith(".ts"));
const enFiles = new Set(
  (await readdir(enDir)).filter((name) => name.endsWith(".ts")),
);
const arFiles = new Set(
  (await readdir(arDir)).filter((name) => name.endsWith(".ts")),
);
// Values that stay Latin in every locale: key combinations, product and
// protocol names, field identifiers, and the language's own name.
const localeInvariantKeys = new Set([
  "canvas.workspace.help.toolsKeys",
  "canvas.workspace.help.clipboardKeys",
  "canvas.workspace.help.clipboardKeysPc",
  "canvas.workspace.help.groupKeys",
  "canvas.workspace.help.groupKeysPc",
  "common.english",
  "common.englishShort",
  "errors.backend.selectionFile",
  "errors.backend.toolSelectionFile",
  "generation.voice.demo",
  "models.localH3.liteName",
  "models.localH3.liteModelName",
  "models.localH3.checkVram",
  "models.localH3.checkRam",
  "models.protocolName.volcengine",
  "models.service.storageAccessKey",
  "models.service.storageSecretKey",
  "models.service.storageBucket",
  "models.service.storageRegion",
  "models.protocolOption.volcengine",
  "models.protocolOption.higgsfieldOpen",
  "models.protocolOption.opendevMagi",
  "models.protocolOption.volcengineAudio",
  "timeline.text.defaultFont",
  "tools.localMedia.crop.edge.x",
  "tools.localMedia.crop.edge.y",
  "tools.localMedia.crop.edge.width",
  "tools.localMedia.crop.edge.height",
  "updates.installed",
]);

const problems = [];
let keyCount = 0;

for (const file of zhFiles) {
  if (!enFiles.has(file)) {
    problems.push(`missing English catalog: en-US/${file}`);
    continue;
  }
  if (!arFiles.has(file))
    problems.push(`missing Arabic catalog: ar-EG/${file}`);
  const zh = keysOf(await readFile(join(zhDir, file), "utf8"));
  const en = entriesOf(await readFile(join(enDir, file), "utf8"));
  const ar = arFiles.has(file)
    ? entriesOf(await readFile(join(arDir, file), "utf8"))
    : new Map();
  keyCount += zh.size;
  for (const key of zh) {
    if (!en.has(key)) problems.push(`en-US/${file}: missing key ${key}`);
    if (arFiles.has(file) && !ar.has(key))
      problems.push(`ar-EG/${file}: missing key ${key}`);
  }
  for (const key of en.keys()) {
    if (!zh.has(key)) problems.push(`zh-CN/${file}: missing key ${key}`);
  }
  for (const key of ar.keys()) {
    if (!zh.has(key)) problems.push(`ar-EG/${file}: extra key ${key}`);
  }
  for (const [key, enEntry] of en) {
    const arEntry = ar.get(key);
    if (!arEntry) continue;
    if (!sameSet(enEntry.placeholders, arEntry.placeholders))
      problems.push(
        `ar-EG/${file}: placeholders for ${key} are ${showSet(arEntry.placeholders)}, en-US has ${showSet(enEntry.placeholders)}`,
      );
    if (
      enEntry.hasLatin &&
      !arEntry.hasArabic &&
      !localeInvariantKeys.has(key)
    )
      problems.push(`ar-EG/${file}: ${key} contains no Arabic text`);
    if (enEntry.forms && !arEntry.forms)
      problems.push(
        `ar-EG/${file}: ${key} must be a plural object like en-US`,
      );
    if (enEntry.forms && arEntry.forms) {
      // Arabic CLDR categories: zero, one, two, few, many, other.
      for (const form of ["zero", "one", "two", "few", "many", "other"]) {
        if (!arEntry.forms.has(form)) {
          problems.push(
            `ar-EG/${file}: ${key} is missing plural form "${form}"`,
          );
          continue;
        }
        const expected =
          enEntry.forms.get(form) ?? enEntry.forms.get("other") ?? new Set();
        const actual = arEntry.forms.get(form);
        const withoutCount = new Set(
          [...expected].filter((n) => n !== "count"),
        );
        if (
          !sameSet(expected, actual) &&
          !(
            (form === "zero" || form === "one" || form === "two") &&
            sameSet(withoutCount, actual)
          )
        )
          problems.push(
            `ar-EG/${file}: placeholders for ${key}.${form} are ${showSet(actual)}, en-US has ${showSet(expected)}`,
          );
        const arFormText = (arEntry.formValues?.get(form) ?? "")
          .replace(/\\[nrtbfv'"\\]/g, " ")
          .replace(/\{(\w+)\}/g, "");
        const enFormText = (
          enEntry.formValues?.get(form) ??
          enEntry.formValues?.get("other") ??
          ""
        )
          .replace(/\\[nrtbfv'"\\]/g, " ")
          .replace(/\{(\w+)\}/g, "");
        if (
          /[A-Za-z]/.test(enFormText) &&
          !/[\u0600-\u06FF]/.test(arFormText) &&
          !localeInvariantKeys.has(key)
        )
          problems.push(
            `ar-EG/${file}: ${key}.${form} contains no Arabic text`,
          );
      }
    }
  }
}
for (const file of enFiles) {
  if (!zhFiles.includes(file))
    problems.push(`missing Chinese catalog: zh-CN/${file}`);
}
for (const file of arFiles) {
  if (!zhFiles.includes(file))
    problems.push(`ar-EG/${file}: no matching zh-CN catalog`);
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

console.log(
  `i18n: ${keyCount} keys, ${problems.length} problem(s), ${total} Chinese source lines (baseline ${baseline.total ?? 0})`,
);
for (const problem of problems) console.error(`- ${problem}`);
process.exit(problems.length ? 1 : 0);
