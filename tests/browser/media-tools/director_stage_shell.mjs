import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { isDeepStrictEqual } from "node:util";

const differences = (value, base) =>
  Object.fromEntries(Object.entries(value).filter(([key, item]) => item !== base[key]));

function formatGroup(name, fields) {
  const rows = Object.entries(fields).map(
    ([key, value]) => `      ${JSON.stringify(key)}: ${JSON.stringify(value)}`,
  );
  return `    ${JSON.stringify(name)}: {\n${rows.join(",\n")}\n    }`;
}

function serializeBaseline(snapshots) {
  const elements = {};
  const cases = [];
  let defaults;
  for (const [key, snapshot] of Object.entries(snapshots)) {
    const rows = {};
    for (const [name, element] of Object.entries(snapshot)) {
      if (element === null) {
        rows[name] = null;
        continue;
      }
      defaults ??= { style: element.style, attrs: element.attrs };
      const base = (elements[name] ??= element);
      const row = (rows[name] = {});
      for (const field of ["box", "style", "attrs"]) {
        if (!isDeepStrictEqual(element[field], base[field]))
          row[field] = differences(element[field], base[field]);
      }
      if (element.parent !== base.parent) row.parent = element.parent;
    }
    cases.push(formatGroup(key, rows));
  }
  const definitions = Object.entries(elements).map(([name, base]) =>
    formatGroup(name, {
      box: base.box,
      style: differences(base.style, defaults.style),
      attrs: differences(base.attrs, defaults.attrs),
      parent: base.parent,
    }),
  );
  const shared = JSON.stringify(defaults, null, 2).replaceAll("\n", "\n  ");
  const text = `{\n  "defaults": ${shared},\n  "elements": {\n${definitions.join(",\n")}\n  },\n  "cases": {\n${cases.join(",\n")}\n  }\n}\n`;
  assert.deepEqual(parseBaseline(text), snapshots);
  return text;
}

function parseBaseline(text) {
  const { defaults, elements, cases } = JSON.parse(text);
  for (const snapshot of Object.values(cases)) {
    for (const [name, row] of Object.entries(snapshot)) {
      if (row === null) continue;
      const base = elements[name];
      snapshot[name] = {
        box: { ...base.box, ...row.box },
        style: { ...defaults.style, ...base.style, ...row.style },
        attrs: { ...defaults.attrs, ...base.attrs, ...row.attrs },
        parent: Object.hasOwn(row, "parent") ? row.parent : base.parent,
      };
    }
  }
  return cases;
}

const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const output =
  process.env.DIRECTOR_STAGE_SHELL_OUTPUT ??
  fs.mkdtempSync(path.join(os.tmpdir(), "director-stage-shell-"));
fs.mkdirSync(output, { recursive: true });
const baselinePath = new URL(
  "../fixtures/director_stage_shell.json",
  import.meta.url,
);
const recording = process.env.DIRECTOR_STAGE_RECORD_SHELL === "1";
const expected = recording
  ? {}
  : parseBaseline(fs.readFileSync(baselinePath, "utf8"));
const actual = {};
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};
async function call(route, body) {
  const response = await fetch(api + route, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(
    response.ok,
    `${route}: ${response.status}: ${await response.clone().text()}`,
  );
  return response.json();
}
assert.equal((await call("/api/creation-test-health")).isolated, true);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
const copy = {
  "en-US": {
    saved: "Saved on this device",
    add: "Add Director Stage",
    menu: "Add node",
    stage: "Director Stage",
    apply: "Apply edits",
    dynamic: "Dynamic",
  },
  "zh-CN": {
    saved: "已保存到本机",
    add: "添加导演台",
    menu: "添加节点",
    stage: "导演台",
    apply: "应用编辑",
    dynamic: "动态",
  },
};
const selectors = {
  shell: ".cw-stage-console",
  topbar: ".cw-stage-topbar",
  left: ".cw-stage-left",
  right: ".cw-stage-right",
  leftHandle: '[data-testid="director-stage-left-resizer"]',
  rightHandle: '[data-testid="director-stage-right-resizer"]',
  timelineHandle: '[data-testid="director-stage-timeline-resizer"]',
  bottom: ".cw-stage-bottom",
  gizmo: ".cw-stage-gizmo",
  transport: ".cw-stage-transport",
  viewInfo: ".cw-stage-viewinfo",
};
const value = async (locator) =>
  Number(await locator.getAttribute("aria-valuenow"));
try {
  for (const locale of ["en-US", "zh-CN"]) {
    for (const [width, height] of [
      [1700, 1100],
      [1920, 1080],
    ]) {
      const L = copy[locale];
      const projectId = crypto.randomUUID();
      await call(`/api/creation/projects/${projectId}/commands`, {
        commandId: crypto.randomUUID(),
        projectId,
        type: "project.create",
        payload: { name: `Director shell ${projectId.slice(0, 8)}` },
      });
      const page = await browser.newPage({
        locale,
        viewport: { width, height },
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") console.error(m.text());
      });
      page.setDefaultTimeout(20000);
      await page.addInitScript((language) => {
        localStorage.setItem("opendirector.locale.v1", language);
        localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      }, locale);
      await page.goto(
        `${base}/ai-tool/ai-canvas/${projectId}?creation=unified`,
      );
      await page.getByText(L.saved, { exact: true }).waitFor();
      const add = page.getByRole("button", { name: L.add, exact: true });
      if (await add.count()) await add.click();
      else {
        await page.getByRole("button", { name: L.menu, exact: true }).click();
        await page
          .getByRole("menuitem", { name: L.stage, exact: true })
          .click();
      }
      await page.getByRole("button", { name: L.apply, exact: true }).waitFor();
      await page.evaluate(() => document.fonts.ready);
      await page
        .locator('.cw-stage-object-preview[data-thumbnail-state="ready"]')
        .first()
        .waitFor();
      const left = page.getByTestId("director-stage-left-resizer");
      const right = page.getByTestId("director-stage-right-resizer");
      assert.equal(await value(left), 184);
      assert.equal(await value(right), 153);
      const capture = async (state) => {
        await page.locator(".cw-stage-console").focus();
        await page.mouse.move(width / 2, height / 2);
        await page.evaluate(
          () =>
            new Promise((resolve) =>
              requestAnimationFrame(() => requestAnimationFrame(resolve)),
            ),
        );
        const key = `${locale}-${width}x${height}-${state}`;
        const snapshot = await page.evaluate((selectors) => {
          const round = (v) => Math.round(v * 1000) / 1000;
          return Object.fromEntries(
            Object.entries(selectors).map(([name, selector]) => {
              const element = document.querySelector(selector);
              if (!element) return [name, null];
              const box = element.getBoundingClientRect(),
                style = getComputedStyle(element),
                geometry =
                  name === "viewInfo"
                    ? {
                        right: round(box.right),
                        bottom: round(box.bottom),
                        height: round(box.height),
                      }
                    : {
                        x: round(box.x),
                        y: round(box.y),
                        width: round(box.width),
                        height: round(box.height),
                      };
              return [
                name,
                {
                  box: geometry,
                  style: Object.fromEntries(
                    [
                      "display",
                      "position",
                      "backgroundColor",
                      "color",
                      "fontFamily",
                      "fontSize",
                      "fontWeight",
                      "lineHeight",
                      "zoom",
                      "gap",
                      "padding",
                      "borderWidth",
                      "overflowX",
                      "overflowY",
                    ].map((k) => [k, style[k]]),
                  ),
                  attrs: Object.fromEntries(
                    [
                      "class",
                      "role",
                      "aria-orientation",
                      "aria-label",
                      "aria-valuemin",
                      "aria-valuemax",
                      "aria-valuenow",
                      "tabindex",
                    ].map((k) => [k, element.getAttribute(k)]),
                  ),
                  parent: element.parentElement.className,
                },
              ];
            }),
          );
        }, selectors);
        actual[key] = snapshot;
        if (!recording) assert.deepEqual(snapshot, expected[key], key);
        await page.screenshot({ path: path.join(output, `${key}.png`) });
      };
      await capture("static");
      await page.getByRole("button", { name: L.dynamic, exact: true }).click();
      const timeline = page.getByTestId("director-stage-timeline-resizer");
      await timeline.waitFor();
      assert.equal(await value(timeline), 176);
      await capture("dynamic");
      for (const [control, direction, expectedValue] of [
        [left, "ArrowRight", 224],
        [right, "ArrowLeft", 193],
        [timeline, "ArrowUp", 216],
      ]) {
        await control.focus();
        await control.press(direction);
        await control.press(`Shift+${direction}`);
        assert.equal(await value(control), expectedValue);
      }
      await capture("resized");
      for (const [control, dx, dy] of [
        [left, 40, 0],
        [right, -40, 0],
        [timeline, 0, -32],
      ]) {
        const box = await control.boundingBox(),
          before = await value(control);
        assert.ok(box);
        const x = box.x + box.width / 2,
          y = box.y + box.height / 2;
        await page.mouse.move(x, y);
        await page.mouse.down();
        await page.mouse.move(x + dx, y + dy, { steps: 5 });
        assert.ok(
          (await value(control)) > before,
          "pointer grows the selected panel",
        );
        await control.dispatchEvent("pointercancel", { pointerId: 1 });
        const cancelled = await value(control);
        await page.mouse.move(x + dx * 2, y + dy * 2);
        assert.equal(
          await value(control),
          cancelled,
          "cancelled gesture stops resizing",
        );
        await page.mouse.up();
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
  }
  if (recording) {
    fs.mkdirSync(new URL("../fixtures", import.meta.url), { recursive: true });
    fs.writeFileSync(baselinePath, serializeBaseline(actual));
  } else assert.deepEqual(Object.keys(actual), Object.keys(expected));
  fs.writeFileSync(
    path.join(output, "geometry.json"),
    JSON.stringify(actual, null, 2) + "\n",
  );
  console.log(
    JSON.stringify({
      passed: true,
      snapshots: Object.keys(actual).length,
      output,
      recording,
    }),
  );
} finally {
  await browser.close();
}
