import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { base, buttonNamed, createStageProject, launchStageBrowser, pollStageState, stageDoc } from "../support/directorStage.mjs";
import styles from "../fixtures/director_stage_shell.json" with { type: "json" };

const output =
  process.env.DIRECTOR_STAGE_SHELL_OUTPUT ??
  fs.mkdtempSync(path.join(os.tmpdir(), "director-stage-shell-"));
fs.mkdirSync(output, { recursive: true });
const actual = {};
const browser = await launchStageBrowser();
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
      const { projectId, state: readProject } = await createStageProject("Director shell");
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
      const checkReopen = locale === "en-US" && width === 1700;
      const initial = checkReopen
        ? await pollStageState(readProject)(stageDoc, "created director document")
        : null;
      const left = page.getByTestId("director-stage-left-resizer");
      const right = page.getByTestId("director-stage-right-resizer");
      assert.equal(await value(left), 184);
      assert.equal(await value(right), 153);
      const capture = async (state, leftWidth, rightWidth, timelineHeight) => {
        await page.locator(".cw-stage-console").focus();
        await page.mouse.move(width / 2, height / 2);
        const key = `${locale}-${width}x${height}-${state}`;
        const bottom = height - timelineHeight;
        const rightX = width - rightWidth;
        const boxes = {
          shell: [0, 0, width, height],
          topbar: [0, 0, width, 38],
          left: [0, 38, leftWidth, bottom - 38],
          right: [rightX, 38, rightWidth, bottom - 38],
          leftHandle: [leftWidth - 6, 38, 12, bottom - 38],
          rightHandle: [rightX - 6, 38, 12, bottom - 38],
          gizmo: [leftWidth + 12, 50, 34, 164],
          viewInfo: [rightX - 12, bottom - 12, zh ? 32 : 30],
          timelineHandle: timelineHeight ? [0, bottom - 5, width, 12] : null,
          bottom: timelineHeight ? [0, bottom, width, timelineHeight] : null,
          transport: timelineHeight ? [0, bottom + 1, width, 27] : null,
        };
        const snapshot = await page.evaluate(async ({ selectors, fields }) => {
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          return Object.fromEntries(Object.entries(selectors).map(([name, selector]) => {
            const element = document.querySelector(selector);
            if (!element) return [name, null];
            const rect = element.getBoundingClientRect();
            const style = getComputedStyle(element);
            const box = name === "viewInfo"
              ? [rect.right, rect.bottom, rect.height]
              : [rect.x, rect.y, rect.width, rect.height];
            return [name, {
              box: box.map(v => Math.round(v * 1000) / 1000),
              style: Object.fromEntries(fields.map(field => [field, style[field]])),
            }];
          }));
        }, { selectors, fields: Object.keys(styles.defaults) });
        for (const [name, box] of Object.entries(boxes)) {
          const expected = box && { box, style: { ...styles.defaults, ...styles[name] } };
          assert.deepEqual(snapshot[name], expected, `${key} ${name}`);
        }
        actual[key] = snapshot;
        await page.screenshot({ path: path.join(output, `${key}.png`) });
      };
      await page.getByRole("dialog").filter({ has: left }).waitFor();
      const zh = locale === "zh-CN";
      await page.getByRole("group", { name: zh ? "预览变换操作轴" : "Preview transform handles" }).waitFor();
      await capture("static", 184, 153, 0);
      await page.getByRole("button", { name: L.dynamic, exact: true }).click();
      const timeline = page.getByTestId("director-stage-timeline-resizer");
      await timeline.waitFor();
      assert.equal(await value(timeline), 176);
      for (const [control, label, orientation, min, max] of [
        [left, zh ? "导演台左侧面板宽度" : "Left Director Stage panel width", "vertical", 170, 420],
        [right, zh ? "导演台右侧面板宽度" : "Right Director Stage panel width", "vertical", 146, 345],
        [timeline, zh ? "导演台时间轴高度" : "Director Stage timeline height", "horizontal", 140, 460],
      ]) {
        await control.and(page.getByRole("separator", { name: label, exact: true })).waitFor();
        assert.equal(await control.getAttribute("aria-orientation"), orientation);
        assert.equal(await control.getAttribute("aria-valuemin"), String(min));
        assert.equal(await control.getAttribute("aria-valuemax"), String(max));
        assert.equal(await control.getAttribute("tabindex"), "0");
      }
      await capture("dynamic", 184, 153, 176);
      for (const [control, direction, expectedValue] of [
        [left, "ArrowRight", 224],
        [right, "ArrowLeft", 193],
        [timeline, "ArrowUp", 216],
      ]) {
        await control.focus();
        await control.press(direction);
        assert.equal(await value(control), expectedValue - 32);
        await control.press(`Shift+${direction}`);
        assert.equal(await value(control), expectedValue);
      }
      await capture("resized", 224, 193, 216);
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
      const split = page.getByTestId("director-stage-tree-resizer");
      const tree = page.locator(".cw-stage-right-tree-panel");
      const inspector = page.locator(".cw-stage-inspector");
      const top = await tree.boundingBox();
      const bottom = await inspector.boundingBox();
      const handle = await split.boundingBox({ timeout: 2000 });
      const x = handle.x + handle.width / 2;
      const y = handle.y + handle.height / 2;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x, y + 80, { steps: 8 });
      await page.mouse.up();
      assert.ok(Math.abs((await tree.boundingBox()).height - top.height - 80) < 2);
      assert.ok(Math.abs((await inspector.boundingBox()).height - bottom.height + 80) < 2);
      await split.press("ArrowUp");
      assert.ok((await tree.boundingBox()).height < top.height + 78);
      await page.mouse.move(x, y + 72);
      await page.mouse.down();
      await page.mouse.move(x, 0);
      assert.ok(Math.abs((await tree.boundingBox()).height - 110) < 2);
      await page.mouse.move(x, height);
      await page.mouse.up();
      assert.ok(Math.abs((await inspector.boundingBox()).height - 110) < 2);
      if (initial) {
        const original = stageDoc(initial);
        assert.deepEqual(stageDoc(await readProject()).data, original.data);
        const apply = buttonNamed(page, L.apply);
        await apply.click();
        await apply.waitFor({ state: "detached" });
        const saved = stageDoc(await readProject());
        assert.equal(saved.id, original.id);
        const authored = ({ stills, ...data }) => data;
        assert.deepEqual(authored(saved.data), authored(original.data));
        const item = initial.canvasItems.find(item => item.kind === "external");
        const node = page.locator(`.react-flow__node[data-id="${item.id}"]`);
        await buttonNamed(node, "Open director stage").click();
        await apply.waitFor();
        assert.equal(await value(left), 184);
        assert.equal(await value(right), 153);
        for (const width of [1000, 640]) {
          await page.setViewportSize({ width, height: 900 });
          const gap = await inspector.evaluate(element => getComputedStyle(element).rowGap);
          assert.equal(gap, "12px", `inspector spacing at ${width}px`);
        }
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
  }
  fs.writeFileSync(
    path.join(output, "geometry.json"),
    JSON.stringify(actual, null, 2) + "\n",
  );
  console.log(
    JSON.stringify({
      passed: true,
      snapshots: Object.keys(actual).length,
      output,
    }),
  );
} finally {
  await browser.close();
}
