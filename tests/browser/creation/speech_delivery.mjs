import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { launchBrowser } from "../engine.mjs";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8042";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5192";
const evidence = process.env.DELIVERY_EVIDENCE ?? "/tmp/opendirector-delivery-evidence";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
async function call(path, body) {
  const response = await fetch(api + path, { headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}) });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
async function until(check) {
  for (let n = 0; n < 150; n++) {
    if (await check()) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("Saved project state did not match");
}
assert.equal((await call("/api/creation-test-health")).isolated, true);
const models = await call("/api/model-configs");
const model = models.find((m) => m.kind === "audio");
assert.ok(model);
await mkdir(evidence, { recursive: true });
const browser = await launchBrowser();
try {
  for (const locale of ["en-US", "zh-CN"]) {
    const id = crypto.randomUUID(), doc = crypto.randomUUID(), subject = crypto.randomUUID();
    const specs = [crypto.randomUUID(), crypto.randomUUID()];
    const items = [crypto.randomUUID(), crypto.randomUUID()];
    const command = (type, payload) => call(`/api/creation/projects/${id}/commands`, {
      commandId: crypto.randomUUID(), projectId: id, type, payload,
    });
    await command("project.create", { name: `Delivery acceptance ${locale} ${id.slice(0, 8)}` });
    const session = crypto.randomUUID();
    headers["X-OpenDirector-Session"] = session;
    await call(`/api/creation/projects/${id}/open`, {});
    await command("creation.batch", { operations: [
      { type: "editor.create", payload: { document: { id: doc, projectId: id, kind: "subject",
        data: { defaultSpeechInstructions: "Warm and unhurried." } } } },
      { type: "canvas.show", payload: { item: { id: subject, projectId: id, kind: "subject", title: "Green shirt",
        position: { x: 30, y: 30 }, binding: { role: "editor", objectRef: { id: doc, kind: "subject" } } } } },
      ...specs.flatMap((sid, i) => [
        { type: "generationSpec.create", payload: { spec: { id: sid, projectId: id, kind: "audio",
          modelConfigId: model.id, prompt: "Hello, everyone.", parameters: { speechSubjectId: subject, voice: "alloy" } } } },
        { type: "canvas.show", payload: { item: { id: items[i], projectId: id, kind: "audio", title: `Line ${i + 1}`,
          position: { x: 420 + i * 420, y: 30 }, binding: { role: "empty", draftSpec: { id: sid } } } } },
      ]),
    ] });
    const state = () => call(`/api/creation/projects/${id}`);
    const line = async (i) => (await state()).generationSpecs.find((s) => s.id === specs[i]).parameters;
    const page = await browser.newPage({ viewport: { width: 1700, height: 1100 } });
    page.setDefaultTimeout(20000);
    await page.addInitScript(({ locale, session }) => {
      sessionStorage.setItem("opendirector.session.v1", session);
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", locale);
    }, { locale, session });
    await page.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (["http:", "https:"].includes(url.protocol) && url.hostname !== "127.0.0.1" && url.hostname !== "localhost")
        return route.abort();
      return route.continue();
    });
    const zh = locale === "zh-CN";
    const names = zh ? { mode: "这句的演绎方式", directions: "这句的演绎说明", defaults: "角色默认演绎说明", save: "保存角色说明" }
      : { mode: "Delivery for this line", directions: "Line delivery directions", defaults: "Character delivery directions", save: "Save character directions" };
    const select = async (i) => {
      await page.locator(`.react-flow__node[data-id="${items[i]}"]`).click({ position: { x: 20, y: 40 } });
      await page.getByLabel(names.mode, { exact: true }).waitFor().catch(async (error) => {
        await page.screenshot({ path: `${evidence}/failure.png`, fullPage: true });
        console.log((await page.locator("body").innerText()).slice(-5500));
        throw error;
      });
    };
    await page.goto(`${base}/ai-tool/ai-canvas/${id}?creation=unified`, { waitUntil: "domcontentloaded" });
    await select(0);
    assert.equal(await page.getByLabel(names.directions, { exact: true }).inputValue(), "Warm and unhurried.");
    await page.getByLabel(names.defaults, { exact: true }).fill("Gentle and reflective.");
    await page.getByRole("button", { name: names.save, exact: true }).click();
    await until(async () => (await state()).editorDocuments.find((d) => d.id === doc).data.defaultSpeechInstructions === "Gentle and reflective.");
    assert.equal((await line(0)).deliveryInstructions, "Warm and unhurried.");
    assert.equal((await line(1)).deliveryInstructions, "Warm and unhurried.");
    await select(1);
    await page.getByLabel(names.mode, { exact: true }).selectOption("override");
    await page.getByLabel(names.directions, { exact: true }).fill("Urgent, but clear.");
    await until(async () => (await line(1)).deliveryInstructions === "Urgent, but clear.");
    await page.reload({ waitUntil: "domcontentloaded" });
    await select(1);
    assert.equal(await page.getByLabel(names.mode, { exact: true }).inputValue(), "override");
    assert.equal(await page.getByLabel(names.directions, { exact: true }).inputValue(), "Urgent, but clear.");
    await page.screenshot({ path: `${evidence}/${locale}-override.png`, fullPage: true });
    await page.getByLabel(names.mode, { exact: true }).selectOption("none");
    await until(async () => (await line(1)).deliveryMode === "none" && !(await line(1)).deliveryInstructions);
    await page.reload({ waitUntil: "domcontentloaded" });
    await select(1);
    assert.equal(await page.getByLabel(names.mode, { exact: true }).inputValue(), "none");
    assert.equal((await line(0)).deliveryInstructions, "Warm and unhurried.");
    await page.getByLabel(names.mode, { exact: true }).selectOption("inherit");
    await until(async () => (await line(1)).deliveryInstructions === "Gentle and reflective.");
    assert.equal((await state()).jobs.length, 0);
    await page.close();
    console.log(JSON.stringify({ locale, project: id, savedAndReopened: true, realTTSCalls: 0 }));
  }
} finally { await browser.close(); }
