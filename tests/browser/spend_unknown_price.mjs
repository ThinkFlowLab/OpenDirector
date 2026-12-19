import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { mkdir, writeFile } from "node:fs/promises";
import { spawnSync } from "node:child_process";
import { launchBrowser } from "./engine.mjs";

const web = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const evidence = process.env.CREATION_BROWSER_EVIDENCE;
async function call(path, payload, method = payload === undefined ? "GET" : "POST") {
  const response = await fetch(api + path, { method,
    headers: { "X-OpenDirector-Request": "1", "Content-Type": "application/json" },
    ...(payload === undefined ? {} : { body: JSON.stringify(payload) }),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.status === 204 ? null : response.json();
}
async function until(read, matches) {
  const deadline = Date.now() + 45000;
  while (true) {
    const value = await read();
    if (matches(value)) return value;
    assert.ok(Date.now() < deadline, JSON.stringify(value));
    await new Promise(resolve => setTimeout(resolve, 100));
  }
}
assert.equal((await call("/api/creation-test-health")).httpGenerationFixture, true);
const picture = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=1024x1024",
  "-frames:v", "1", "-threads", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"]);
assert.equal(picture.status, 0);
const clip = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "testsrc=size=96x64:rate=24", "-t", "1",
  "-pix_fmt", "yuv420p", "-f", "mp4", "-movflags", "frag_keyframe+empty_moov", "pipe:1"]);
assert.equal(clip.status, 0);
const posts = [];
const requests = [];
const service = createServer(async (req, res) => {
  requests.push({method: req.method, path: req.url});
  if (req.url !== "/v1/images/generations") { res.writeHead(404).end(); return; }
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  posts.push(JSON.parse(Buffer.concat(chunks)));
  res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({ data: [{ b64_json: picture.stdout.toString("base64") }] }));
});
service.listen(0, "127.0.0.1");
await once(service, "listening");
if (evidence) await mkdir(evidence, { recursive: true });
const browser = await launchBrowser();
let model;
const blockoutModels = [];
const previousPrices = [];
try {
  model = await call("/api/model-configs", { kind: "image", modelId: "review-unpriced", url: `http://127.0.0.1:${service.address().port}/v1`,
    authMode: "none", connectionType: "self_hosted", protocol: "openai", capabilityAutoCheck: false });
  for (const connection of (await call("/api/model-configs")).filter(c => c.modelId === "facebook/sam3")) {
    previousPrices.push({id: connection.id, price: connection.price ?? null});
    await call(`/api/model-configs/${connection.id}/price`, {currency: "USD", unit: "request", rate: "0"}, "PUT");
  }
  for (const [kind, modelId, protocol, rate] of [
    ["vision", "facebook/sam3", "vllm_omni", "0"],
    ["video", "depth-anything/DA3-LARGE-1.1", "vllm_omni_depth", "0"],
    ["video", "jetjodh/sam-3d-body-dinov3", "vllm_omni_bodies", "0.40"],
  ]) {
    const connection = await call("/api/model-configs", {kind, modelId, protocol, authMode: "none",
      url: `http://127.0.0.1:${service.address().port}/v1`, connectionType: "self_hosted", capabilityAutoCheck: false});
    blockoutModels.push(connection);
    await call(`/api/model-configs/${connection.id}/price`, {currency: "USD", unit: "request", rate}, "PUT");
  }
  for (const locale of ["zh-CN", "en-US"]) {
    const en = locale === "en-US";
    await call(`/api/model-configs/${model.id}/price`, null, "PUT");
    const page = await browser.newPage({ locale, viewport: { width: 1480, height: 940 },
      ...(evidence ? { recordVideo: { dir: evidence, size: { width: 1480, height: 940 } } } : {}),
    });
    page.setDefaultTimeout(20000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.addInitScript(locale => {
      localStorage.setItem("opendirector.locale.v1", locale);
      localStorage.setItem("opendirector.theme.v1", locale === "en-US" ? "light" : "dark");
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    }, locale);
    const openProject = async (name, cap) => {
      const pid = crypto.randomUUID(), path = `/api/creation/projects/${pid}`;
      await call(path + "/commands", { type: "project.create", commandId: crypto.randomUUID(), projectId: pid, payload: { name: `${name} ${pid.slice(0, 8)}` } });
      await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
      await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
      await page.waitForFunction(async pid => {
        const {creationClient} = await import("/src/backend/creationClient.ts");
        return creationClient(pid).snapshot?.project.id === pid;
      }, pid);
      const itemId = await page.evaluate(async ({ pid, modelId, cap }) => {
        const { creationClient, objectVersion } = await import("/src/backend/creationClient.ts");
        const client = creationClient(pid), specId = crypto.randomUUID(), itemId = crypto.randomUUID();
        await client.command("spend.policy", { threshold: "1", cap, currency: "USD" }, [objectVersion("project", client.snapshot.project)]);
        await client.command("canvas.createGeneration", {
          spec: { id: specId, projectId: pid, kind: "image", purpose: "generation", modelConfigId: modelId, prompt: "Blue", parameters: { size: "1024x1024" } },
          item: { id: itemId, projectId: pid, kind: "image", position: { x: 0, y: 0 }, binding: { role: "generation", objectRef: { id: specId } } },
        });
        return itemId;
      }, { pid, modelId: model.id, cap });
      await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
      return { pid, path, itemId };
    };
    const composer = page.locator(".cw-generation-composer");
    const dialog = page.locator("dialog.cw-spend-dialog[open]");
    const save = async name => { if (evidence) await page.screenshot({ path: `${evidence}/${name}-${locale}.png` }); };
    const unknown = await openProject(en ? "Unknown price review" : "未知价格确认", null);
    const before = posts.length;
    await composer.locator(".cw-spend-estimate summary").filter({ hasText: en ? "Unknown price" : "价格未知" }).waitFor();
    await composer.locator("button.cw-run-button").click();
    await dialog.locator(".cw-spend-card").waitFor();
    await save("unknown-confirmation");
    const pending = await call(unknown.path);
    assert.equal(pending.jobs.length, 0);
    assert.equal(pending.spendCalls?.length ?? 0, 0);
    assert.equal(posts.length, before);
    assert.equal(pending.spendRequests.at(-1).quote.lines[0].source, "unknown");
    await dialog.locator(".cw-spend-cancel").click();
    await until(() => call(unknown.path), value => value.spendRequests.at(-1).status === "cancelled");
    await dialog.waitFor({ state: "hidden" });
    assert.equal(posts.length, before);
    assert.equal((await call(unknown.path)).generationSpecs[0].prompt, "Blue");
    await save("unknown-cancelled");
    await composer.locator("button.cw-run-button").click();
    await dialog.locator(".cw-spend-confirm").click();
    await dialog.waitFor({ state: "hidden" });
    const generated = await until(() => call(unknown.path), value => value.jobs.length === 1 && value.jobs[0].status === "succeeded");
    assert.equal(posts.length - before, 1);
    assert.equal(generated.spendCalls[0].line.amount, null);
    assert.equal(generated.spendCalls[0].calculated, null);
    await page.locator(".cw-spend-toggle").click();
    await dialog.getByText(en ? "Spend history" : "费用记录", { exact: true }).click();
    await dialog.locator(".cw-spend-lines").filter({ hasText: model.modelId }).waitFor();
    await dialog.locator(".cw-spend-lines").filter({ hasText: en ? "Completed" : "已完成" }).waitFor();
    await save("unknown-history");
    await dialog.locator(".cw-spend-close").click();
    await page.getByRole("button", { name: en ? "Settings" : "设置", exact: true }).click();
    await page.getByRole("button", { name: en ? "Model connections" : "模型接入", exact: true }).click();
    await page.locator(".cw-model-setup-row").filter({ hasText: en ? "Image model" : "图片模型" }).getByRole("button").click();
    const card = page.locator(".cw-model-service").filter({ has: page.locator(".cw-model-chip", { hasText: model.modelId }) });
    await card.locator("summary").filter({ hasText: en ? "Unit price" : "单价" }).click();
    const form = card.locator(".cw-spend-form").filter({ hasText: model.modelId });
    await form.getByLabel(en ? "Unit price" : "单价", { exact: true }).fill("0");
    await form.getByRole("button", { name: en ? "Save" : "保存", exact: true }).click();
    await form.getByRole("status").waitFor();
    await save("explicit-zero-price");
    await page.getByRole("button", { name: en ? "Close settings" : "关闭设置", exact: true }).click();
    const free = await openProject(en ? "Confirmed free generation" : "明确免费生成", "1");
    await composer.locator(".cw-spend-estimate summary").filter({ hasText: /0\.00/ }).waitFor();
    await composer.locator("button.cw-run-button").click();
    const freeResult = await until(() => call(free.path), value => value.jobs.length === 1 && value.jobs[0].status === "succeeded");
    assert.equal(posts.length - before, 2);
    assert.equal(await dialog.count(), 0);
    assert.equal(freeResult.spendCalls[0].calculated, "0");
    assert.equal(freeResult.spendCalls[0].line.source, "connection");
    await page.locator(".cw-spend-toggle").click();
    await dialog.getByText(en ? "Spend history" : "费用记录", { exact: true }).click();
    await dialog.locator(".cw-spend-lines").filter({ hasText: en ? "Calculated 0" : "按用量计算 0" }).waitFor();
    await save("free-history");
    await page.reload();
    await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
    assert.deepEqual((await call(free.path)).spendCalls, freeResult.spendCalls);
    await page.goto(`${web}/ai-tool/ai-canvas/${unknown.pid}`);
    await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
    assert.deepEqual((await call(unknown.path)).spendCalls, generated.spendCalls);
    await page.locator(".cw-spend-toggle").click();
    await dialog.getByText(en ? "Spend history" : "费用记录", { exact: true }).click();
    await save("unknown-history-reopened");
    assert.deepEqual(errors, []);
    if (evidence) await writeFile(`${evidence}/receipt-${locale}.json`, JSON.stringify({
      unknown: {confirmationRequired: true, cancelledWithoutGeneration: true,
        completedCalls: 1, unitPrice: null, calculated: null, preservedAfterReload: true},
      free: {completedCalls: 1, unitPrice: "0", calculated: "0", preservedAfterReload: true},
      generationRequests: 2,
    }, null, 2));
    const pid = crypto.randomUUID(), path = `/api/creation/projects/${pid}`;
    await call(path + "/commands", {type: "project.create", commandId: crypto.randomUUID(), projectId: pid,
      payload: {name: `${en ? "Variable call count" : "调用次数未知"} ${pid.slice(0, 8)}`}});
    await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
    await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
    await page.waitForFunction(async pid => {
      const {creationClient} = await import("/src/backend/creationClient.ts");
      return creationClient(pid).snapshot?.project.id === pid;
    }, pid);
    await page.evaluate(async pid => {
      const {creationClient, objectVersion} = await import("/src/backend/creationClient.ts");
      const client = creationClient(pid);
      await client.command("spend.policy", {cap: "1", currency: "USD"}, [objectVersion("project", client.snapshot.project)]);
    }, pid);
    await page.getByLabel(en ? "Choose local asset files" : "选择本地素材文件", {exact: true})
      .setInputFiles({name: "source.mp4", mimeType: "video/mp4", buffer: clip.stdout});
    const loaded = await until(() => call(path), s => s.assets.some(a => a.kind === "video") && s.canvasItems.some(i => i.kind === "video"));
    const source = loaded.canvasItems.find(i => i.kind === "video");
    await page.locator(`.react-flow__node[data-id="${source.id}"]`).click();
    const toolbar = page.locator(".cw-selection-toolbar");
    const structure = toolbar.getByRole("button", {name: en ? "Subject & structure" : "主体与结构", exact: true});
    const more = toolbar.getByRole("button", {name: en ? "More" : "更多", exact: true});
    await structure.or(more).first().click();
    await page.getByRole("menuitem", {name: en ? "3D blockout" : "三维白模", exact: true}).click();
    await page.locator(".cw-spend-estimate").filter({hasText: en ? "Unknown price" : "价格未知"}).waitFor();
    const beforeBlockout = requests.filter(r => r.method === "POST").length;
    await page.locator("button.cw-va-primary").click();
    await dialog.getByText(en
      ? "The number of calls or billable units is unknown, so the project cap cannot be guaranteed. Cancel this action or choose a confirmed no-charge service."
      : "调用次数或计费用量尚未确定，无法保证工程上限。请取消本次操作，或选用已明确免费的服务。", {exact: true}).waitFor();
    await save("variable-call-cap");
    const pendingBlockout = (await call(path)).spendRequests.at(-1);
    assert.equal(pendingBlockout.quote.lines.find(l => l.operation === "video.body_capture").amount, null);
    assert.ok(pendingBlockout.quote.lines.filter(l => l.operation !== "video.body_capture").every(l => l.amount === "0"));
    assert.equal((await call(path + "/tool-tasks")).tasks.length, 0);
    assert.equal(requests.filter(r => r.method === "POST").length, beforeBlockout);
    await dialog.locator(".cw-spend-cancel").click();
    await until(() => call(path), s => s.spendRequests.at(-1).status === "cancelled");
    assert.equal((await call(path)).assets.length, loaded.assets.length);
    assert.deepEqual(errors, []);
    const recording = page.video();
    await page.close();
    if (evidence) await recording.saveAs(`${evidence}/unknown-and-free-${locale}.webm`);
    if (evidence) await writeFile(`${evidence}/variable-call-${locale}.json`, JSON.stringify({
      unknownCallCount: true, blockedByProjectCap: true, cancelled: true,
      generationRequests: 0, sourcePreserved: true,
    }, null, 2));
    console.log(locale, "unknown-price approval, cancellation, explicit zero and history passed; unknown call count blocks submission under a project cap");
  }
} finally {
  await browser.close();
  service.close();
  if (model) await call(`/api/model-configs/${model.id}`, undefined, "DELETE");
  for (const connection of blockoutModels) await call(`/api/model-configs/${connection.id}`, undefined, "DELETE");
  for (const connection of previousPrices) await call(`/api/model-configs/${connection.id}/price`, connection.price, "PUT");
}
