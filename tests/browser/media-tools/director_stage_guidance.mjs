/** Opening movement guidance keeps the director's view and device-pixel detail. */
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? "playwright-core");
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
const zh = locale === "zh-CN";
const out = process.env.CREATION_SCREENSHOTS ?? `test-results/director-guidance/${locale}`;
mkdirSync(out, { recursive: true });
const pid = crypto.randomUUID(), did = crypto.randomUUID(), item = crypto.randomUUID();
const session = crypto.randomUUID();
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
async function call(path, body) {
  const response = await fetch(api + path, { headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}) });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
async function send(type, payload) {
  const result = await call(`/api/creation/projects/${pid}/commands`, {
    projectId: pid, commandId: crypto.randomUUID(), type, payload,
  });
  assert.equal(result.status, "applied", JSON.stringify(result));
}
const vector = (x, y, z) => ({ x, y, z });
assert.equal((await call("/api/creation-test-health")).isolated, true);
await send("project.create", { name: `Guidance ${locale}` });
headers["X-OpenDirector-Session"] = session;
await call(`/api/creation/projects/${pid}/open`, {});
await send("creation.batch", { operations: [
  { type: "editor.create", payload: { document: {
    id: did, projectId: pid, revision: 1, kind: "director", inputConnections: [],
    data: { background: "#151923", duration: 6, fps: 30, aspectRatio: "16:9", grid: true,
      cameraSource: "camera", activeCameraId: "camera-1",
      cameras: [{ id: "camera-1", name: "Camera 1", aspectRatio: "16:9",
        pose: { position: vector(0, 2, 6), target: vector(0, 1, 0), fov: 45 }, keyframes: [] }],
      objects: [{ id: "marker", name: "Marker", kind: "box", color: "#ff18e0",
        position: vector(0, 0, 0), rotation: vector(0, 0, 0), scale: vector(1, 1, 1),
        visible: true, locked: false, opacity: 1, keyframes: [], motionClips: [] }],
    },
  } } },
  { type: "canvas.show", payload: { item: { id: item, projectId: pid, kind: "external",
    title: "Guidance", binding: { role: "editor", objectRef: { id: did, kind: "director" } } } } },
] });
await fetch(`${api}/api/creation/sessions/${session}`, { method: "DELETE", headers });
delete headers["X-OpenDirector-Session"];
const saved = async () => (await call(`/api/creation/projects/${pid}`)).editorDocuments.find(d => d.id === did);
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROMIUM_PATH,
  args: ["--no-sandbox", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"] });
try {
  const page = await browser.newPage({ locale, viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 2 });
  page.setDefaultTimeout(60000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.addInitScript(locale => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    localStorage.setItem("opendirector.locale.v1", locale);
  }, locale);
  await page.goto(`${base}/ai-tool/ai-canvas/${pid}?creation=unified`);
  await page.locator(`.react-flow__node[data-id="${item}"]`).click();
  await page.getByRole("button", { name: zh ? "进入导演台" : "Open Director Stage", exact: true }).click();
  const scene = page.locator(".cw-stage-scene > canvas").first();
  await scene.waitFor();
  await page.getByRole("button", { name: zh ? "动态" : "Dynamic", exact: true }).click();
  await page.getByRole("tab", { name: zh ? "机位" : "Cameras", exact: true }).click();
  assert.equal(await page.getByRole("button", { name: /Live preview |实时预览 / }).count(), 0);
  const pip = page.locator(".cw-stage-pip-toggle");
  if (await pip.getAttribute("aria-expanded") === "true") await pip.click();
  const bounds = await scene.boundingBox();
  await page.mouse.move(bounds.x + bounds.width * .65, bounds.y + bounds.height * .55);
  await page.mouse.down();
  await page.mouse.move(bounds.x + bounds.width * .69, bounds.y + bounds.height * .58, { steps: 5 });
  await page.mouse.up();
  // Compare rendered landmarks rather than relying on private React/Three state.
  const pixels = async selector => page.locator(selector).first().evaluate(async element => {
    if (element instanceof HTMLImageElement) await element.decode();
    const width = element instanceof HTMLImageElement ? element.naturalWidth : element.width;
    const height = element instanceof HTMLImageElement ? element.naturalHeight : element.height;
    const buffer = document.createElement("canvas");
    buffer.width = width; buffer.height = height;
    const context = buffer.getContext("2d");
    context.drawImage(element, 0, 0);
    const values = context.getImageData(0, 0, width, height).data;
    let x0 = width, y0 = height, x1 = -1, y1 = -1, count = 0;
    for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4, r = values[i], g = values[i + 1], b = values[i + 2];
      if (r > 150 && b > 140 && g < 100) {
        count++; x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
      }
    }
    return { width, height, box: [x0, y0, x1, y1], count };
  });
  const before = await pixels(".cw-stage-scene > canvas"), documentBefore = await saved();
  assert.ok(before.count > 100, "the actual scene landmark is visible");
  await page.screenshot({ path: `${out}/before.png` });
  await page.getByRole("button", { name: zh ? "推近" : "Push in", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: zh ? "相机运镜" : "Camera movement", exact: true });
  await dialog.locator("[data-move-geometry] canvas").waitFor();
  const image = "[data-move-geometry] img";
  await page.waitForFunction(() => document.querySelector("[data-move-geometry] img")?.naturalWidth > 0);
  const after = await pixels(image);
  assert.deepEqual([after.width, after.height], [before.width, before.height], "device-pixel resolution is retained");
  for (let i = 0; i < 4; i++) assert.ok(Math.abs(after.box[i] - before.box[i]) <= 1, `landmark keeps its exact projection: ${before.box} vs ${after.box}`);
  await page.screenshot({ path: `${out}/guidance.png` });
  assert.equal(await page.locator(".cw-stage-split-tabs,.cw-stage-split-divider").count(), 0);
  await dialog.getByRole("button", { name: /Cancel|取消/ }).click();
  await page.waitForFunction(() => !document.querySelector(".cw-stage-move-editor"));
  const restored = await pixels(".cw-stage-scene > canvas");
  assert.deepEqual(restored.box, before.box, "cancelling restores the original director view");
  assert.deepEqual((await saved()).data, documentBefore.data, "guidance and cancellation do not write project content");
  const fromView = page.getByRole("button", { name: zh ? "从当前视角创建机位" : "Camera from current view", exact: true });
  await fromView.click();
  assert.equal(await page.locator(".cw-stage-camera-tree-row").count(), 2);
  if (await pip.getAttribute("aria-expanded") === "false") await pip.click();
  const cameraChoice = await page.locator(".cw-stage-pip-controls select").inputValue();
  assert.match(cameraChoice, /^camera:/);
  assert.notEqual(cameraChoice, "camera:camera-1");
  await page.locator(".cw-stage-playhead-slider").fill("2");
  const pathPanel = page.locator(".cw-stage-record-path");
  await pathPanel.locator("summary").click();
  await page.getByRole("button", { name: zh ? "记录位置和视点" : "Position and target", exact: true }).click();
  const draw = page.getByRole("button", { name: zh ? "绘制路径" : "Draw path", exact: true });
  await draw.click({timeout:4000});
  const map = page.locator(".cw-stage-path-map");
  const cancel = pathPanel.getByRole("button", { name: zh ? "取消" : "Cancel", exact: true });
  const apply = pathPanel.getByRole("button", { name: zh ? "应用路径" : "Apply path", exact: true });
  const left = await cancel.boundingBox(), right = await apply.boundingBox();
  assert.ok(left && right && right.x - left.x - left.width >= 4);
  assert.equal(await draw.count(), 0);
  await map.scrollIntoViewIfNeeded();
  const rect = await map.boundingBox();
  const point = (x,y) => [rect.x + x * rect.width, rect.y + y * rect.height];
  await page.mouse.click(...point(.2,.6));
  await page.mouse.click(...point(.6,.8));
  await page.mouse.move(...point(.6,.8));
  await page.mouse.down();
  await page.mouse.move(...point(.8,.7), {steps:4});
  await page.mouse.up();
  await apply.click();
  const marker = page.locator(".cw-stage-tree-row").getByRole("button", { name: "Marker", exact: true });
  const viewfinder = page.getByRole("button", { name: zh ? "取景器" : "Viewfinder", exact: true });
  const outputAspect = page.getByLabel(zh ? "导演输出画幅" : "Director output aspect", { exact: true });
  const settle = () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  const sizes = [];
  for (const [ratio, expected] of [["16:9", 16 / 9], ["9:16", 9 / 16]]) {
    await outputAspect.selectOption(ratio);
    await viewfinder.click();
    await settle();
    const frame = await scene.boundingBox();
    const image = await pixels(".cw-stage-scene > canvas");
    assert.ok(Math.abs(frame.width / frame.height - expected) < .002, ratio + " viewfinder bounds");
    assert.ok(Math.abs(image.width / image.height - expected) < .002, ratio + " render buffer");
    assert.ok(image.count > 100);
    const [left, top, right, bottom] = image.box;
    sizes.push((right - left) / (bottom - top));
    if (ratio === "9:16") {
      await page.screenshot({ path: `${out}/portrait.png` });
      await page.mouse.click(frame.x + frame.width * (left + right) / (2 * image.width),
        frame.y + frame.height * (top + bottom) / (2 * image.height));
    }
    await viewfinder.click();
  }
  assert.ok(Math.abs(sizes[0] - sizes[1]) < .02, "switching output aspect preserves marker proportions");
  assert.equal(await marker.getAttribute("aria-selected"), "true", "portrait picking matches the visible frame");
  const stateButton = name => page.locator(".cw-stage-object-state").getByRole("button", { name, exact: true });
  await stateButton(zh ? "隐藏" : "Hide").click();
  await settle();
  assert.equal(await page.locator(".cw-stage-actionbar").isVisible(), false);
  await stateButton(zh ? "显示" : "Show").click();
  const opacity = page.locator(`[data-stage-drag-value="${zh ? "不透明度" : "Opacity"}"]`);
  await opacity.press("Shift+ArrowLeft");
  assert.equal(await opacity.getAttribute("aria-valuenow"), "90");
  await page.screenshot({ path: `${out}/object-state.png` });
  await stateButton(zh ? "锁定" : "Lock").click();
  assert.ok(await stateButton(zh ? "隐藏" : "Hide").isDisabled());
  await page.getByRole("button", { name: zh ? "应用编辑" : "Apply edits", exact: true }).click();
  await scene.waitFor({ state: "detached" });
  const updated = (await saved()).data;
  assert.equal(updated.aspectRatio, "9:16");
  assert.equal(updated.cameras[1].id, cameraChoice.slice("camera:".length));
  const recorded = updated.cameras[1];
  for (const channel of ["position", "target"])
    assert.deepEqual(recorded.channels[channel][0].value, recorded.pose[channel]);
  assert.deepEqual(recorded.channels.position.map(key => key.time), [2, 3.5, 5]);
  assert.deepEqual(recorded.channels.target.map(key => key.time), [2]);
  assert.ok(recorded.channels.position[2].value.x > recorded.channels.position[1].value.x);
  assert.equal(updated.objects[0].opacity, .9);
  assert.equal(updated.objects[0].locked, true);
  await page.getByRole("button", { name: zh ? "进入导演台" : "Open Director Stage", exact: true }).click();
  await marker.click();
  await stateButton(zh ? "解锁并应用编辑" : "Unlock and apply edits").click();
  await scene.waitFor({ state: "detached" });
  assert.equal((await saved()).data.objects[0].locked, false);
  await page.getByRole("button", { name: zh ? "进入导演台" : "Open Director Stage", exact: true }).click();
  await scene.waitFor();
  const models = page.locator('input[type=file][accept*=".glb"]');
  const addStatic = async (name, buffer) => {
    await models.setInputFiles({ name, mimeType:"application/octet-stream", buffer });
    await page.locator(".cw-stage-tree-row").getByRole("button", { name: name.split(".")[0], exact:true }).waitFor({timeout:8000});
  };
  await addStatic("Pyramid.obj", process.env.STAGE_OBJ ? readFileSync(process.env.STAGE_OBJ)
    : Buffer.from("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"));
  if (process.env.STAGE_FBX) await addStatic("Rig.fbx", readFileSync(process.env.STAGE_FBX));
  await page.getByRole("button", { name: zh ? "应用编辑" : "Apply edits", exact: true }).click();
  await scene.waitFor({state:"detached"});
  const imported = (await saved()).data.objects.filter(o => o.kind === "gltf");
  assert.equal(imported.length, process.env.STAGE_FBX ? 2 : 1);
  for (const model of imported) {
    assert.equal(model.format, "glb");
    assert.ok(model.asset.assetId);
    assert.equal(model.hasAnimation, false);
    const response = await fetch(api + `/api/creation/projects/${pid}/assets/${model.asset.assetId}/content`, {headers});
    assert.equal(Buffer.from(await response.arrayBuffer()).toString("ascii",0,4),"glTF");
  }
  await page.getByRole("button", { name: zh ? "进入导演台" : "Open Director Stage", exact: true }).click();
  await page.locator(".cw-stage-tree-row").getByRole("button", { name:"Pyramid", exact:true }).waitFor();
  assert.deepEqual(errors, []);
  writeFileSync(`${out}/report.json`, JSON.stringify({ passed: true, locale, before, after, restored }, null, 2));
  console.log(JSON.stringify({ passed: true, locale, before, after }));
} finally {
  await browser.close();
}
