import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { drama as enDrama } from "../../../apps/web/src/i18n/messages/en-US/drama.ts";
import { drama as zhDrama } from "../../../apps/web/src/i18n/messages/zh-CN/drama.ts";

const readSource = (relative: string) =>
  readFileSync(new URL(relative, import.meta.url), "utf8");

const studioCss = readSource(
  "../../../apps/web/src/features/drama/short-drama-studio.css",
);
const breakdownSource = readSource(
  "../../../apps/web/src/features/drama/DramaBreakdownStage.tsx",
);
const toolRailSource = readSource(
  "../../../apps/web/src/features/canvas/CanvasToolRail.tsx",
);

const LEGACY_PURPLE_TOKENS = [
  "#18151d",
  "#a78bd4",
  "#694a80",
  "#0c0c0e",
  "#201c27",
  "#e8e1ed",
  "#bb9ce0",
  "#bfa2ed",
  "#141118",
  "#1c1823",
  "#282233",
  "#21182d",
  "#43344c",
  "#141016",
  "#f2e6fb",
  "#e0cff5",
  "187, 156, 224",
  "232, 225, 237",
  "224, 207, 245",
  "242, 230, 251",
  "61, 107, 214",
];

function ruleBlock(source: string, selector: string) {
  const start = source.indexOf(selector);
  assert.notEqual(start, -1, `Missing selector ${selector}`);
  const open = source.indexOf("{", start);
  const close = source.indexOf("}", open);
  assert.ok(open !== -1 && close > open, `Unclosed selector ${selector}`);
  return source.slice(open + 1, close);
}

test("Short Drama Studio styles use the neutral dark-gray palette instead of the legacy purple theme", () => {
  const dark = ruleBlock(studioCss, ".cw-domain-dialog.cw-drama-dialog {");
  for (const declaration of [
    "--drama-bg: #111215;",
    "--drama-surface: #181a1f;",
    "--drama-text: #ececef;",
    "--drama-primary-bg: #ececef;",
    "--drama-primary-fg: #111215;",
  ]) {
    assert.ok(
      dark.includes(declaration),
      `Dark studio palette is missing ${declaration}`,
    );
  }
  assert.match(
    studioCss,
    /\.cw-drama-fullpage-overlay\s*\{[^}]*background:\s*#111215;/,
  );
});

test("Short Drama Studio styles use the neutral light palette instead of the purple/sky theme", () => {
  const light = ruleBlock(
    studioCss,
    ':root[data-theme="light"] .cw-domain-dialog.cw-drama-dialog {',
  );
  for (const declaration of [
    "--drama-bg: #f6f7f9;",
    "--drama-surface: #ffffff;",
    "--drama-text: #181a1f;",
    "--drama-primary-bg: #181a1f;",
    "--drama-primary-fg: #ffffff;",
  ]) {
    assert.ok(
      light.includes(declaration),
      `Light studio palette is missing ${declaration}`,
    );
  }
  assert.match(
    studioCss,
    /:root\[data-theme="light"\] \.cw-drama-fullpage-overlay\s*\{[^}]*background:\s*#f6f7f9;/,
  );
});

test("Short Drama Studio styles and breakdown flow contain no legacy purple theme tokens", () => {
  for (const token of LEGACY_PURPLE_TOKENS) {
    assert.equal(
      studioCss.toLowerCase().includes(token),
      false,
      `short-drama-studio.css still contains legacy theme token ${token}`,
    );
    assert.equal(
      breakdownSource.toLowerCase().includes(token),
      false,
      `DramaBreakdownStage.tsx still contains legacy theme token ${token}`,
    );
  }
});

test("DramaBreakdownStage uses neutral slate and ice-blue flow accents", () => {
  assert.ok(breakdownSource.includes("rgba(226, 232, 240,"));
  assert.ok(breakdownSource.includes("rgba(186, 230, 253,"));
  assert.ok(breakdownSource.includes("rgba(125, 211, 252,"));
  assert.ok(breakdownSource.includes("rgba(2, 132, 199,"));
  assert.ok(breakdownSource.includes("computeBreakdownSceneProgress"));
});

test("Canvas rail and studio titles keep the aligned zh-CN/en-US Short Drama Studio naming", () => {
  assert.equal(zhDrama["drama.entry.rail"], "短剧工作室");
  assert.equal(enDrama["drama.entry.rail"], "Drama Studio");
  assert.equal(zhDrama["drama.modal.title"], "短剧工作室");
  assert.equal(enDrama["drama.modal.title"], "Short Drama Studio");
  assert.ok(toolRailSource.includes('t("drama.entry.rail")'));
  assert.ok(toolRailSource.includes('data-testid="rail-open-drama-studio"'));
});
