import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
const health = await fetch(base + "/api/creation-test-health", { headers });
assert.ok(health.ok && (await health.json()).isolated, "Requires an isolated creation API");

async function createProject(label) {
  const id = crypto.randomUUID();
  const response = await fetch(base + `/api/creation/projects/${id}/commands`, {
    method: "POST", headers,
    body: JSON.stringify({
      projectId: id, commandId: crypto.randomUUID(), type: "project.create",
      payload: { name: `${label} ${id.slice(0, 8)}` },
    }),
  });
  assert.ok(response.ok, await response.text());
  return id;
}

async function until(read, accept, label) {
  const deadline = Date.now() + 15000;
  for (;;) {
    const value = await read();
    if (accept(value)) return value;
    assert.ok(Date.now() < deadline, `${label}: ${JSON.stringify(value)}`);
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

const defaultAgent = {
  id: "default", label: "Default", group: "default", modelSource: "settings",
  modelOverride: false, available: true, status: "ready",
};
const copy = {
  "en-US": {
    start: "Get started",
    configure: "Set up a language model",
    add: "Add a language model",
    url: "Service URL (Base URL)",
    fetch: "Fetch models",
    refresh: "Refresh list",
    save: "Save and continue",
    cancel: "Cancel",
    current: "Current",
    aria: (model) => `Use ${model} as the current model`,
    hint: (model) => `After saving, ${model} will connect the assistant as the current model and continue to Harness setup.`,
    enabled: (count) => `Will enable ${count} models`,
    harness: "Choose an existing harness",
  },
  "zh-CN": {
    start: "开始设置",
    configure: "配置语言模型",
    add: "添加语言模型",
    url: "服务地址（Base URL）",
    fetch: "获取模型",
    refresh: "刷新列表",
    save: "保存并继续",
    cancel: "取消",
    current: "当前",
    aria: (model) => `将 ${model} 设为当前模型`,
    hint: (model) => `保存后将使用 ${model} 作为当前模型连接助手并继续配置 Harness。`,
    enabled: (count) => `将启用 ${count} 个模型`,
    harness: "选择已有 Harness",
  },
};

const browser = await launchBrowser();
const configuredIds = [];
try {
  async function openWizard(locale, serviceUrl, models, prefix) {
    const page = await browser.newPage({ locale, viewport: { width: 1440, height: 1000 } });
    page.setDefaultTimeout(15000);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript((language) => {
      localStorage.setItem("opendirector.locale.v1", language);
    }, locale);
    await page.route("**/assistant/runtimes/default/status", (route) => route.fulfill({ json: defaultAgent }));
    await page.route(/\/assistant\/runtimes\?probe=false$/, (route) => route.fulfill({ json: [] }));
    await page.route(/\/api\/model-configs$/, async (route) => {
      const response = await route.fetch();
      const configs = await response.json();
      await route.fulfill({ response, json: configs.filter((item) => item.url.startsWith(prefix)) });
    });
    await page.route("**/api/model-configs/discover", (route) => {
      const request = route.request().postDataJSON();
      return route.fulfill({ json: { models: request.url === serviceUrl ? models : [] } });
    });

    const projectId = await createProject("First-run current model");
    const projectPath = `/api/creation/projects/${projectId}`;
    const url = `${base}/ai-tool/ai-canvas/${projectId}`;
    const welcome = page.locator("dialog.cw-welcome");
    await page.goto(`${url}?setup=welcome&from=onboarding`);
    await welcome.getByRole("heading", { name: locale === "zh-CN" ? "欢迎使用 OpenDirector" : "Welcome to OpenDirector" }).waitFor();
    await welcome.getByRole("button", { name: copy[locale].start, exact: true }).click();
    await welcome.getByRole("heading", { name: locale === "zh-CN" ? "连接LLM" : "Connect an LLM" }).waitFor();
    await welcome.getByRole("button", { name: copy[locale].configure, exact: true }).click();
    const urlInput = welcome.getByLabel(copy[locale].url, { exact: true });
    const addButton = welcome.getByRole("button", { name: copy[locale].add, exact: true });
    await Promise.race([urlInput.waitFor(), addButton.waitFor()]);
    if (await addButton.isVisible()) await addButton.click();
    await urlInput.fill(serviceUrl);
    const picker = welcome.locator(".cw-model-picker");
    const discovery = page.waitForResponse((response) =>
      response.url().endsWith("/api/model-configs/discover") && response.request().method() === "POST");
    await welcome.getByRole("button", { name: copy[locale].fetch, exact: true }).click();
    await discovery;
    await until(
      () => picker.locator(".cw-model-option").count(),
      (count) => count === models.length,
      "discovered model rows",
    );
    return { page, welcome, picker, url, errors, projectId, projectPath };
  }

  const twoModels = ["first-run-two-a", "first-run-two-b"];
  const twoUrl = "http://127.0.0.1:12450/v1";
  const two = await openWizard("en-US", twoUrl, twoModels, "http://127.0.0.1:12450/");
  const { page, welcome, picker } = two;
  assert.equal(await picker.locator(".cw-model-option").count(), 2);
  assert.equal(await picker.getByRole("radio").count(), 2, "only selected rows offer a current-model radio");
  assert.equal(await picker.locator(".cw-model-current").count(), 2);
  assert.deepEqual(
    await picker.locator(".cw-model-current span").allInnerTexts(),
    ["Current", "Current"],
    "the visible radio labels are localized",
  );
  const firstRadio = picker.getByRole("radio", { name: copy["en-US"].aria(twoModels[0]) });
  const secondRadio = picker.getByRole("radio", { name: copy["en-US"].aria(twoModels[1]) });
  assert.equal(await firstRadio.isChecked(), true, "the first selected model is current by default");
  assert.equal(await secondRadio.isChecked(), false);
  const hint = welcome.locator(".cw-model-current-hint");
  assert.equal(await hint.innerText(), copy["en-US"].hint(twoModels[0]));
  const status = welcome.locator(".cw-model-save-status");
  assert.ok((await status.innerText()).includes(copy["en-US"].enabled(2)));
  assert.ok((await status.innerText()).includes(copy["en-US"].hint(twoModels[0])));

  await secondRadio.check();
  assert.equal(await secondRadio.isChecked(), true);
  assert.equal(await firstRadio.isChecked(), false);
  assert.equal(await hint.innerText(), copy["en-US"].hint(twoModels[1]));

  const rowOf = (id) => picker.getByRole("checkbox", { name: id, exact: true });
  await rowOf(twoModels[1]).uncheck();
  assert.equal(await picker.getByRole("radio").count(), 1);
  assert.equal(await firstRadio.isChecked(), true, "deselecting the current model falls back to the first remaining selected model");
  assert.equal(await hint.innerText(), copy["en-US"].hint(twoModels[0]));

  await rowOf(twoModels[1]).check();
  assert.equal(await picker.getByRole("radio").count(), 2);
  assert.equal(await firstRadio.isChecked(), true, "re-selecting a model keeps the current selection valid");
  await secondRadio.check();
  assert.equal(await secondRadio.isChecked(), true);

  const refreshed = two.page.waitForResponse((response) =>
    response.url().endsWith("/api/model-configs/discover") && response.request().method() === "POST");
  await welcome.getByRole("button", { name: copy["en-US"].refresh, exact: true }).click();
  await refreshed;
  await until(() => firstRadio.isChecked(), (checked) => checked === true, "current model resets after discovery");
  assert.equal(await secondRadio.isChecked(), false);
  assert.equal(await rowOf(twoModels[1]).isChecked(), true, "discovery keeps the edited selection");
  assert.equal(await hint.innerText(), copy["en-US"].hint(twoModels[0]));
  await secondRadio.check();
  assert.equal(await hint.innerText(), copy["en-US"].hint(twoModels[1]));

  const twoBatch = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await welcome.getByRole("button", { name: copy["en-US"].save, exact: true }).click();
  const twoReceipt = await twoBatch;
  assert.ok(twoReceipt.ok(), await twoReceipt.text());
  assert.deepEqual(twoReceipt.request().postDataJSON().modelIds, twoModels);
  const twoSaved = await twoReceipt.json();
  configuredIds.push(...twoSaved.map((item) => item.id));
  const savedSecond = twoSaved.find((item) => item.modelId === twoModels[1]);
  assert.equal(twoSaved.length, 2);
  await welcome.getByRole("heading", { name: copy["en-US"].harness }).waitFor();
  assert.equal(await welcome.getByRole("heading", { name: copy["en-US"].configure }).count(), 0,
    "saving with two models no longer stops on the language model list");
  const twoAssistant = await two.page.request.get(base + two.projectPath + "/assistant", { headers });
  assert.ok(twoAssistant.ok(), await twoAssistant.text());
  assert.equal((await twoAssistant.json()).modelSelections.agent, savedSecond.id,
    "the chosen current model is persisted by saved config id");
  assert.notEqual((await twoAssistant.json()).modelSelections.agent, savedSecond.modelId);
  assert.deepEqual(two.errors, []);
  await page.close();

  const thirtyModels = Array.from({ length: 30 }, (_, index) =>
    `first-run-thirty-${String(index + 1).padStart(2, "0")}`);
  const thirtyUrl = "http://127.0.0.1:12460/v1";
  const thirty = await openWizard("zh-CN", thirtyUrl, thirtyModels, "http://127.0.0.1:12460/");
  const zhPage = thirty.page;
  const zhWelcome = thirty.welcome;
  const zhPicker = thirty.picker;
  assert.equal(await zhPicker.locator(".cw-model-option").count(), 30);
  assert.equal(await zhPicker.getByRole("radio").count(), 30,
    "all thirty selected rows expose a current-model radio");
  assert.deepEqual(
    await zhPicker.locator(".cw-model-current span").allInnerTexts(),
    thirtyModels.map(() => "当前"),
  );
  const zhFirst = zhPicker.getByRole("radio", { name: copy["zh-CN"].aria(thirtyModels[0]) });
  const zhLast = zhPicker.getByRole("radio", { name: copy["zh-CN"].aria(thirtyModels[29]) });
  assert.equal(await zhFirst.isChecked(), true, "the first of thirty selected models is current by default");
  const zhHint = zhWelcome.locator(".cw-model-current-hint");
  assert.equal(await zhHint.innerText(), copy["zh-CN"].hint(thirtyModels[0]));
  const zhStatus = zhWelcome.locator(".cw-model-save-status");
  assert.ok((await zhStatus.innerText()).includes(copy["zh-CN"].enabled(30)));
  assert.ok((await zhStatus.innerText()).includes(copy["zh-CN"].hint(thirtyModels[0])));
  const listWindow = await zhPicker.locator(".cw-model-options").evaluate((element) => {
    const style = getComputedStyle(element);
    return {
      overflowY: style.overflowY,
      clientHeight: element.clientHeight,
      scrollHeight: element.scrollHeight,
    };
  });
  assert.match(listWindow.overflowY, /auto|scroll/);
  assert.ok(listWindow.scrollHeight > listWindow.clientHeight, "the dense list stays scrollable");
  const rowHeights = await zhPicker.locator(".cw-model-option").evaluateAll((rows) =>
    rows.map((row) => Math.round(row.getBoundingClientRect().height)));
  assert.ok(rowHeights.every((height) => height <= 48),
    `selected rows keep one compact line with the current control: ${rowHeights}`);
  await zhLast.scrollIntoViewIfNeeded();
  await zhLast.check();
  assert.equal(await zhLast.isChecked(), true);
  assert.equal(await zhFirst.isChecked(), false);
  assert.equal(await zhHint.innerText(), copy["zh-CN"].hint(thirtyModels[29]));

  const thirtyBatch = zhPage.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await zhWelcome.getByRole("button", { name: copy["zh-CN"].save, exact: true }).click();
  const thirtyReceipt = await thirtyBatch;
  assert.ok(thirtyReceipt.ok(), await thirtyReceipt.text());
  assert.deepEqual(thirtyReceipt.request().postDataJSON().modelIds, thirtyModels);
  const thirtySaved = await thirtyReceipt.json();
  configuredIds.push(...thirtySaved.map((item) => item.id));
  const savedLast = thirtySaved.find((item) => item.modelId === thirtyModels[29]);
  const savedFirst = thirtySaved.find((item) => item.modelId === thirtyModels[0]);
  assert.equal(thirtySaved.length, 30);
  await zhWelcome.getByRole("heading", { name: copy["zh-CN"].harness }).waitFor();
  const thirtyAssistant = await zhPage.request.get(base + thirty.projectPath + "/assistant", { headers });
  assert.ok(thirtyAssistant.ok(), await thirtyAssistant.text());
  const thirtySelection = (await thirtyAssistant.json()).modelSelections.agent;
  assert.equal(thirtySelection, savedLast.id, "the selected current model becomes the assistant default");
  assert.notEqual(thirtySelection, savedLast.modelId);
  assert.notEqual(thirtySelection, savedFirst.id);
  const persisted = await zhPage.request.get(base + "/api/model-configs", { headers });
  assert.ok(persisted.ok(), await persisted.text());
  const persistedIds = new Set((await persisted.json()).map((item) => item.id));
  assert.ok(thirtySaved.every((item) => persistedIds.has(item.id)), "all thirty saved models remain persisted");

  await zhPage.goto(`${base}/ai-tool/ai-canvas/${thirty.projectId}?setup=models`);
  const settings = zhPage.locator("#settings-dialog");
  await settings.waitFor();
  await settings.locator(".cw-model-setup-row").filter({ hasText: "文本模型" })
    .getByRole("button").click();
  await settings.getByRole("button", { name: "添加服务", exact: true }).click();
  const settingsForm = settings.locator("form.cw-model-editor");
  await settingsForm.getByLabel(copy["zh-CN"].url, { exact: true }).fill("http://127.0.0.1:12470/v1");
  const settingsDiscovery = zhPage.waitForResponse((response) =>
    response.url().endsWith("/api/model-configs/discover") && response.request().method() === "POST");
  await settingsForm.getByRole("button", { name: copy["zh-CN"].fetch, exact: true }).click();
  await settingsDiscovery;
  await until(
    () => settings.locator(".cw-model-picker").locator(".cw-model-picker-status").innerText(),
    (text) => text.includes("服务未返回模型"),
    "settings discovery responded",
  );
  assert.equal(await settings.locator('input[type="radio"]').count(), 0,
    "the settings model form must not show the current-model radio");
  assert.equal(await settings.locator(".cw-model-current").count(), 0);
  assert.equal(await settings.locator(".cw-model-current-hint").count(), 0,
    "the settings model form must not show the first-run current-model hint");
  assert.deepEqual(thirty.errors, []);
  console.log("Browser first-run current model selection, localization, persistence and settings regression passed");
  await zhPage.close();
} finally {
  await browser.close();
  for (const id of configuredIds) await fetch(base + "/api/model-configs/" + id, { method: "DELETE", headers });
}
