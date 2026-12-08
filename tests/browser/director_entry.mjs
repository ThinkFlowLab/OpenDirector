import assert from "node:assert/strict";
import { mkdir, mkdtemp, writeFile, rename, cp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { addCanvasNode } from "./canvas_creation.mjs";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const out = await mkdtemp(join(tmpdir(), "director-entry-"));
console.log(JSON.stringify({ artifactsDirectory: out }));
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
async function renderedDifference(page, before, after) {
  return page.evaluate(
    async ([a, b]) => {
      const pixels = async (source) => {
        const image = new Image();
        image.src = source;
        await image.decode();
        const canvas = document.createElement("canvas");
        canvas.width = image.width;
        canvas.height = image.height;
        const context = canvas.getContext("2d");
        context.drawImage(image, 0, 0);
        return context.getImageData(0, 0, image.width, image.height).data;
      };
      const x = await pixels(a),
        y = await pixels(b);
      if (x.length !== y.length) return Infinity;
      let error = 0;
      for (let i = 0; i < x.length; i++) error += Math.abs(x[i] - y[i]);
      return error / x.length;
    },
    [before, after].map(
      (data) => `data:image/png;base64,${data.toString("base64")}`,
    ),
  );
}
const results = [];
try {
  for (const locale of ["en-US", "zh-CN"]) {
    const page = await browser.newPage({
      locale,
      recordVideo: { dir: out },
      viewport: { width: 1600, height: 1050 },
    });
    page.setDefaultTimeout(20000);
    await page.addInitScript((locale) => {
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", locale);
    }, locale);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const headers = { "X-OpenDirector-Request": "1" };
    const request = async (path, data) => {
      const response = data
        ? await page.request.post(base + path, { headers, data })
        : await page.request.get(base + path, { headers });
      assert.ok(response.ok(), await response.text());
      return response.json();
    };
    assert.equal((await request("/api/creation-test-health")).isolated, true);
    const id = crypto.randomUUID();
    await request(`/api/creation/projects/${id}/commands`, {
      projectId: id,
      commandId: crypto.randomUUID(),
      type: "project.create",
      payload: { name: `Director entry ${locale} ${id.slice(0, 6)}` },
    });
    const read = () => request(`/api/creation/projects/${id}`);
    const poll = async (fn) => {
      for (let n = 0; n < 150; n++) {
        const s = await read();
        if (fn(s)) return s;
        await page.waitForTimeout(100);
      }
      throw Error("Timed out waiting for authoritative project state");
    };
    const en = locale === "en-US";
    await page.goto(`${base}/ai-tool/ai-canvas/${id}`);
    await page
      .getByText(en ? "Saved on this device" : "已保存到本机", { exact: true })
      .waitFor();
    const collapse = page.getByRole("button", {
      name: /^(Collapse AI chat|收起 AI 对话)$/,
    });
    if (await collapse.isVisible()) await collapse.click();
    assert.equal((await read()).canvasItems.length, 0);
    const transform = () =>
      page.locator(".react-flow__viewport").getAttribute("style");
    const region = await page.locator(".cw-canvas-region").boundingBox();
    const x = region.x + region.width / 2,
      y = region.y + region.height - 180;
    const beforePan = await transform();
    await page.mouse.move(x, y);
    await page.mouse.down({ button: "middle" });
    await page.mouse.move(x + 90, y + 40, { steps: 8 });
    await page.mouse.up({ button: "middle" });
    await page.waitForTimeout(250);
    assert.notEqual(await transform(), beforePan);
    const beforeZoom = await transform();
    await page.keyboard.down("Control");
    await page.mouse.wheel(0, -200);
    await page.keyboard.up("Control");
    await page.waitForTimeout(300);
    assert.notEqual(await transform(), beforeZoom);
    const ids = [];
    for (const title of ["Blocking A", "Blocking B"]) {
      await addCanvasNode(page, en ? "Director Stage" : "导演台");
      const s = await poll((s) => s.canvasItems.length === ids.length + 1);
      const item = s.canvasItems.find((i) => !ids.includes(i.id));
      ids.push(item.id);
      const node = page.locator(`.react-flow__node[data-id="${item.id}"]`);
      await node.locator(".cw-node-title").dblclick();
      await node.locator(".cw-node-title-input").fill(title);
      await node.locator(".cw-node-title-input").press("Enter");
      await poll(
        (s) => s.canvasItems.find((i) => i.id === item.id)?.title === title,
      );
      if (ids.length === 1) {
        const h = await node.locator(".cw-node-type").boundingBox();
        await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2);
        await page.mouse.down();
        await page.mouse.move(h.x - 520, h.y + 100, { steps: 12 });
        await page.mouse.up();
        await poll(
          (s) =>
            s.canvasItems.find((i) => i.id === item.id).position.x !==
            item.position.x,
        );
      }
    }
    await page.locator(".cw-workspace").focus();
    await page.keyboard.press("Shift+1");
    await page.waitForTimeout(400);
    const card = page.locator(`.react-flow__node[data-id="${ids[0]}"]`);
    const beforeMove = await read();
    const initial = beforeMove.canvasItems.find(
      (i) => i.id === ids[0],
    ).position;
    const box = await card.locator(".cw-node-type").boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + 115, box.y + 65, { steps: 12 });
    await page.mouse.up();
    const moved = await poll(
      (s) =>
        JSON.stringify(s.canvasItems.find((i) => i.id === ids[0]).position) !==
        JSON.stringify(initial),
    );
    const finalPosition = moved.canvasItems.find(
      (i) => i.id === ids[0],
    ).position;
    await page.locator(".cw-workspace").focus();
    await page.keyboard.press(
      process.platform === "darwin" ? "Meta+z" : "Control+z",
    );
    await poll(
      (s) =>
        JSON.stringify(s.canvasItems.find((i) => i.id === ids[0]).position) ===
        JSON.stringify(initial),
    );
    await page.keyboard.press(
      process.platform === "darwin" ? "Meta+Shift+z" : "Control+Shift+z",
    );
    await poll(
      (s) =>
        JSON.stringify(s.canvasItems.find((i) => i.id === ids[0]).position) ===
        JSON.stringify(finalPosition),
    );
    const associations = (await read()).canvasItems.map((i) => ({
      id: i.id,
      title: i.title,
      position: i.position,
      editorId: i.binding.objectRef.id,
    }));
    assert.equal(new Set(associations.map((i) => i.editorId)).size, 2);
    const open = async (itemId) => {
      const n = page.locator(`.react-flow__node[data-id="${itemId}"]`);
      await n.locator(".cw-card-stage-summary").dblclick();
      await page.locator(".cw-stage-viewport canvas").waitFor();
      await page
        .getByRole("button", {
          name: en ? "Apply edits" : "应用编辑",
          exact: true,
        })
        .waitFor();
    };
    console.log(locale, "opening stage");
    await open(ids[0]);
    assert.equal(await page.locator(".cw-stage-object-list button").count(), 0);
    const outputBefore = (await read()).editorDocuments;
    console.log(locale, "orbit test");
    const viewport = page.locator(".cw-stage-viewport canvas");
    const vb = await viewport.boundingBox();
    const pixelsBefore = await viewport.screenshot();
    const preview = page.locator(".cw-stage-preview-image canvas");
    const previewBefore = await preview.screenshot();
    await writeFile(`${out}/before-orbit-${locale}.png`, pixelsBefore);
    await page.mouse.move(vb.x + vb.width / 2, vb.y + vb.height / 2);
    await page.mouse.down();
    await page.mouse.move(
      vb.x + vb.width / 2 + 120,
      vb.y + vb.height / 2 + 45,
      { steps: 12 },
    );
    await page.mouse.up();
    assert.ok(
      !(await viewport.screenshot()).equals(pixelsBefore),
      "orbit must change the actual rendered scene",
    );
    const undo = page
      .locator(".cw-stage-dialog")
      .getByRole("button", { name: en ? "Undo" : "撤销", exact: true });
    assert.equal(await undo.isDisabled(), true);
    assert.ok(
      (await renderedDifference(
        page,
        previewBefore,
        await preview.screenshot(),
      )) < 0.2,
      "orbit must leave the output preview unchanged",
    );
    await page
      .getByRole("button", {
        name: en ? "Show output camera" : "查看输出机位",
        exact: true,
      })
      .click();
    const restored = await viewport.screenshot({
      path: `${out}/restored-view-${locale}.png`,
    });
    assert.ok(
      (await renderedDifference(page, pixelsBefore, restored)) < 0.2,
      "output camera must restore the same rendered view",
    );
    await page.mouse.move(vb.x + vb.width / 2, vb.y + vb.height / 2);
    await page.mouse.down();
    await page.mouse.move(vb.x + vb.width / 2 + 80, vb.y + vb.height / 2 + 30, {
      steps: 8,
    });
    await page.mouse.up();
    await page
      .getByRole("tab", {
        name: en ? "Dynamic preview" : "动态预演",
        exact: true,
      })
      .click();
    await page
      .getByRole("button", {
        name: en ? "Use view as output camera" : "将当前视角设为输出机位",
        exact: true,
      })
      .click();
    assert.equal(await undo.isEnabled(), true);
    await undo.click();
    assert.equal(await undo.isDisabled(), true);
    await page
      .getByRole("tab", {
        name: en ? "Static preview" : "静态预演",
        exact: true,
      })
      .click();
    console.log(locale, "adding person");
    await page
      .getByRole("button", { name: en ? "+ Person" : "+ 人物", exact: true })
      .click();
    await page.screenshot({ path: `${out}/working-${locale}.png` });
    assert.equal(await page.locator(".cw-stage-object-list button").count(), 1);
    const positionX = page.getByLabel(en ? "Position X" : "位置 X", {
      exact: true,
    });
    const bodyBox = await page.locator(".cw-stage-viewport").boundingBox();
    const startX = bodyBox.x + bodyBox.width / 2 + 75;
    const startY = bodyBox.y + bodyBox.height * 0.625 + 22;
    await page.mouse.move(startX, startY);
    await page.mouse.down();
    await page.mouse.move(startX + 65, startY + 17, { steps: 10 });
    await page.mouse.up();
    await page.screenshot({ path: `${out}/gizmo-${locale}.png` });
    const movedX = Number(await positionX.inputValue());
    assert.ok(movedX > 0.2, "real X-handle drag must update the position");
    await page.mouse.move(startX + 60, startY + 15);
    await page.mouse.down();
    await page.mouse.move(startX + 95, startY + 24, { steps: 8 });
    await page.keyboard.press("Escape");
    await page.mouse.up();
    assert.ok(await page.locator(".cw-stage-dialog").isVisible());
    assert.equal(Number(await positionX.inputValue()), movedX);
    await undo.click();
    assert.equal(Number(await positionX.inputValue()), 0);
    assert.equal(await page.locator(".cw-stage-object-list button").count(), 1);
    await undo.click();
    assert.equal(await page.locator(".cw-stage-object-list button").count(), 0);
    const redo = page
      .locator(".cw-stage-dialog")
      .getByRole("button", { name: en ? "Redo" : "重做", exact: true });
    await redo.click();
    await redo.click();
    assert.equal(Number(await positionX.inputValue()), movedX);

    const refuse = async (route) => {
      const body = route.request().postDataJSON();
      if (body.payload?.operations?.some((op) => op.type === "editor.save"))
        return route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({ detail: "fixture: stage save refused" }),
        });
      return route.continue();
    };
    await page.route("**/commands", refuse);
    await page
      .getByRole("button", {
        name: en ? "Apply edits" : "应用编辑",
        exact: true,
      })
      .click();
    await page
      .getByRole("alert")
      .filter({ hasText: "fixture: stage save refused" })
      .waitFor();
    assert.deepEqual((await read()).editorDocuments, outputBefore);
    await page.unroute("**/commands", refuse);
    await page
      .getByRole("button", {
        name: en ? "Apply edits" : "应用编辑",
        exact: true,
      })
      .click();
    await page.locator(".cw-stage-dialog").waitFor({ state: "hidden" });
    const persisted = await poll((s) =>
      s.editorDocuments.some(
        (d) => d.id === associations[0].editorId && d.data.objects.length === 1,
      ),
    );
    const scene = persisted.editorDocuments.find(
      (d) => d.id === associations[0].editorId,
    );
    assert.deepEqual(
      scene.data.cameras,
      outputBefore.find((d) => d.id === scene.id).data.cameras,
      "editor orbit must not change output cameras",
    );
    const personId = scene.data.objects[0].id;
    console.log(locale, "reloading");
    await page.reload();
    await page
      .getByText(en ? "Saved on this device" : "已保存到本机", { exact: true })
      .waitFor();
    await page.locator(".cw-workspace").focus();
    await page.keyboard.press("Shift+1");
    await page.waitForTimeout(400);
    assert.deepEqual(
      (await read()).canvasItems.map((i) => ({
        id: i.id,
        title: i.title,
        position: i.position,
        editorId: i.binding.objectRef.id,
      })),
      associations,
    );
    await page.screenshot({ path: `${out}/canvas-${locale}.png` });
    await open(ids[0]);
    assert.equal(await page.locator(".cw-stage-object-list button").count(), 1);
    assert.equal(
      (await read()).editorDocuments.find((d) => d.id === scene.id).data
        .objects[0].id,
      personId,
    );
    await page.screenshot({ path: `${out}/stage-${locale}.png` });
    if (!en) {
      await page.setViewportSize({width:1919,height:946});
      await page.getByLabel('位置 X',{exact:true}).fill('0.358');
      await page.getByLabel('位置 Z',{exact:true}).fill('1.204');
      await page.screenshot({path:`${out}/visual-final.png`});
      await page.setViewportSize({width:1600,height:1050});
    }
    await page
      .getByRole("button", {
        name: en ? "Close editor" : "关闭编辑器",
        exact: true,
      })
      .click();
    await open(ids[1]);
    assert.equal(await page.locator(".cw-stage-object-list button").count(), 0);
    await page
      .getByRole("tab", { name: en ? "Box" : "方块", exact: true })
      .click();
    await page
      .getByLabel(en ? "Search assets" : "搜索素材", { exact: true })
      .fill("unmatched");
    assert.equal(await page.locator(".cw-stage-asset-card").count(), 0);
    await page
      .getByLabel(en ? "Search assets" : "搜索素材", { exact: true })
      .fill("");
    await page
      .getByRole("button", { name: en ? "+ Box" : "+ 方块", exact: true })
      .click();
    assert.equal(await page.locator(".cw-stage-object-list button").count(), 1);
    await page
      .getByRole("button", {
        name: en ? "Close editor" : "关闭编辑器",
        exact: true,
      })
      .click();
    assert.deepEqual(errors, []);
    await writeFile(
      `${out}/project-${locale}.json`,
      JSON.stringify(await read(), null, 2),
    );
    results.push({
      locale,
      projectId: id,
      associations,
      personId,
      passed: true,
    });
    const video = page.video();
    await page.close();
    await rename(await video.path(), `${out}/workflow-${locale}.webm`);
  }
  await writeFile(`${out}/results.json`, JSON.stringify(results, null, 2));
  console.log(JSON.stringify(results, null, 2));
} finally {
  await browser.close();
  if (process.env.DIRECTOR_ENTRY_ARTIFACTS) {
    const destination = process.env.DIRECTOR_ENTRY_ARTIFACTS;
    await mkdir(destination, { recursive: true });
    await cp(out, join(destination, basename(out)), { recursive: true });
  }
}
