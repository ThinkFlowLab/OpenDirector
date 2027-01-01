import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { launchBrowser } from "../engine.mjs";

const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8077";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5277";
const output = process.env.PERFORMANCE_EVIDENCE;
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
async function call(path, post = false) {
  const response = await fetch(api + path, { headers, ...(post ? { method: "POST" } : {}) });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
async function until(read, matches) {
  const deadline = Date.now() + 15000;
  for (;;) {
    const value = await read();
    if (matches(value)) return value;
    assert.ok(Date.now() < deadline, JSON.stringify(value));
    await new Promise(resolve => setTimeout(resolve, 100));
  }
}
const health = await call("/api/audio-performance-test-health");
assert.equal(health.isolated, true);
assert.equal(health.provider, "httpx-mock");
assert.equal(health.replayExistingGpuResult, false);
if (output) await mkdir(output, { recursive: true });
const browser = await launchBrowser();
try {
  for (const locale of ["en-US", "zh-CN"]) {
    const seed = await call("/api/audio-performance-test-seed", true);
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 },
      ...(output ? { recordVideo: { dir: output, size: { width: 1440, height: 1000 } } } : {}) });
    try {
      await context.addInitScript(({ locale, session }) => {
        localStorage.setItem("opendirector.locale.v1", locale);
        localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
        sessionStorage.setItem("opendirector.session.v1", session);
      }, { locale, session: seed.session });
      const page = await context.newPage();
      await page.route("**/*", route => {
        const url = new URL(route.request().url());
        if (["http:", "https:"].includes(url.protocol) && !["127.0.0.1", "localhost"].includes(url.hostname))
          return route.abort();
        return route.continue();
      });
      page.setDefaultTimeout(15000);
      const labels = locale === "zh-CN" ? {
        enable: "使用已确认配音驱动整个镜头", video: "原视频（需已连接）", audio: "已确认配音（需已连接）",
        speaker: "说话人物：位置、衣着和外貌", listeners: "其他人物及其倾听反应", directions: "整场表情、动作和情境说明",
      } : { enable: "Drive the whole shot with approved dialogue", video: "Source shot (connect first)", audio: "Approved dialogue (connect first)",
        speaker: "Speaker: position, clothing and appearance", listeners: "Other people and their silent reactions",
        directions: "Whole-shot expressions, actions and scene directions" };
      const open = async () => {
        await page.locator(`[data-testid="canvas-workspace"][aria-busy="false"]`).waitFor();
        await page.locator(`.react-flow__node[data-id="${seed.target}"]`).click({ position: { x: 20, y: 40 } });
        await page.locator(".cw-audio-performance").waitFor();
      };
      const parameters = async () => (await call(`/api/creation/projects/${seed.project}`)).generationSpecs.find(spec => spec.id === seed.spec).parameters;
      await page.goto(base + "/ai-tool/ai-canvas/" + seed.project + "?creation=unified");
      await open();
      await page.getByLabel(labels.enable, { exact: true }).check();
      await page.getByRole("combobox", { name: labels.video, exact: true }).selectOption(seed.assets[0]);
      await page.getByRole("combobox", { name: labels.audio, exact: true }).selectOption(seed.assets[1]);
      await page.getByRole("textbox", { name: labels.speaker, exact: true }).fill("Foreground green shirt");
      await page.getByRole("textbox", { name: labels.listeners, exact: true }).fill("Silent attentive listeners");
      await page.getByRole("textbox", { name: labels.directions, exact: true }).fill("Surprised, then relieved");
      const saved = await until(parameters, value => value.audioPerformance?.directions === "Surprised, then relieved");
      assert.equal(saved.videoMode, "reference");
      assert.equal(saved.generateAudio, true);
      assert.equal(saved.autoDuration ?? false, false);
      assert.equal(saved.resolution, "480P");
      assert.equal(saved.aspectRatio, "16:9");
      assert.equal(saved.audioPerformance.sourceAssetId, seed.assets[0]);
      assert.equal(saved.audioPerformance.dialogueAssetId, seed.assets[1]);
      await page.reload({ waitUntil: "domcontentloaded" });
      await open();
      assert.ok(await page.getByLabel(labels.enable, { exact: true }).isChecked());
      assert.equal(await page.getByRole("textbox", { name: labels.directions, exact: true }).inputValue(), "Surprised, then relieved");
      await page.getByRole("textbox", { name: labels.directions, exact: true }).fill("Quietly relieved");
      await until(parameters, value => value.audioPerformance?.directions === "Quietly relieved");
      await page.reload({ waitUntil: "domcontentloaded" });
      await open();
      assert.equal(await page.getByRole("textbox", { name: labels.directions, exact: true }).inputValue(), "Quietly relieved");
      assert.equal(await page.getByRole("combobox", { name: labels.video, exact: true }).inputValue(), seed.assets[0]);
      assert.equal(await page.getByRole("combobox", { name: labels.audio, exact: true }).inputValue(), seed.assets[1]);
      if (output) await page.screenshot({ path: output + "/performance-reopen-" + locale + ".png" });
      console.log("PASS", locale, "enable defaults, source/dialogue settings, save, cold reload and later edit");
    } finally {
      await context.close();
    }
  }
  assert.deepEqual((await call("/api/audio-performance-test-health")).calls, []);
} finally {
  await browser.close();
}
