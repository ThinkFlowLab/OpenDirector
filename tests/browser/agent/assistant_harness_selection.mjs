import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
const projectId = crypto.randomUUID();
const path = `/api/creation/projects/${projectId}`;

async function api(url, body, requestHeaders = headers) {
  const response = await fetch(base + url, {
    headers: requestHeaders, method: body ? "POST" : "GET", body: body && JSON.stringify(body),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}

assert.ok((await api("/api/creation-test-health")).isolated);
await api(path + "/commands", {
  projectId, commandId: crypto.randomUUID(), type: "project.create",
  payload: { name: `Harness selection ${projectId.slice(0, 8)}` },
});
const apiModel = (await api("/api/model-configs")).find(model => model.modelId === "fixture-image");
assert.ok(apiModel);
const harnessModel = {
  ...apiModel, id: crypto.randomUUID(), modelId: "codex-image", connectionType: "harness",
  protocol: "harness_cli", url: "harness://codex",
};
const codex = {
  id: "codex", label: "Codex", group: "harness", modelSource: "cli", modelOverride: true,
  available: true, status: "ready",
};
const readinessPath = "/assistant/runtimes/codex/status";
const catalogPath = "/api/harness-generation?runtime=codex";

const browser = await launchBrowser();
const verification = Promise.withResolvers();
const slowProbe = Promise.withResolvers();
const freeSlot = Promise.withResolvers();
let statusPause, catalogPause;
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  page.setDefaultTimeout(15000);
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.locale.v1", "en-US");
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  });
  const defaultRuntime = { ...codex, id: "default", label: "Default", group: "default", modelSource: "settings", modelOverride: false };
  const deepseek = { ...codex, id: "deepseek", label: "DeepSeek Harness", status: "checking" };
  const workbuddy = { ...codex, id: "workbuddy", label: "WorkBuddy", status: "checking" };
  const claude = { ...deepseek, id: "claude", label: "Claude" };
  const pi = { ...deepseek, id: "pi", label: "Pi" };
  const started = new Set();
  page.on("request", request => {
    const match = request.url().match(/runtimes\/(deepseek|claude|pi|workbuddy)\/status$/);
    if (match) started.add(match[1]);
  });
  const pendingDrafts = new Set();
  let lastDraftTraffic = 0;
  page.on("request", request => {
    if (request.method() === "PUT" && request.url().endsWith("/assistant/draft")) {
      pendingDrafts.add(request);
      lastDraftTraffic = Date.now();
    }
  });
  const finishDraft = request => {
    if (pendingDrafts.delete(request)) lastDraftTraffic = Date.now();
  };
  page.on("requestfinished", finishDraft);
  page.on("requestfailed", finishDraft);
  let deepseekRequests = 0;
  await page.route(/\/assistant\/runtimes\?probe=false$/, route =>
    route.fulfill({ json: [defaultRuntime, codex, deepseek, claude, pi, workbuddy] }));
  for (const item of [claude, pi]) {
    await page.route(`**/assistant/runtimes/${item.id}/status`, async route => {
      await freeSlot.promise;
      await route.fulfill({ json: { ...item, status: "needs_login" } });
    });
  }
  await page.route("**/assistant/runtimes/deepseek/status", async route => {
    deepseekRequests++;
    await slowProbe.promise;
    await route.fulfill({ json: { ...deepseek, status: "needs_login" } });
  });
  await page.route("**/assistant/runtimes/workbuddy/status", route =>
    route.fulfill({ json: { ...workbuddy, status: "needs_login" } }));
  await page.route("**/assistant/runtimes/default/status", route => route.fulfill({ json: defaultRuntime }));
  await page.route("**/assistant/runtimes/codex/status", async route => {
    if (statusPause) await statusPause.promise;
    await route.fulfill({ json: codex });
  });
  await page.route("**/assistant/runtimes/codex/models", route => route.fulfill({ json: [] }));
  let verified = true;
  await page.route(/\/api\/harness-generation(?:\?runtime=codex|\/verify)?$/, async route => {
    if (route.request().url().endsWith("/verify")) await verification.promise;
    const scoped = new URL(route.request().url()).searchParams.get("runtime") === "codex";
    if (scoped && catalogPause) await catalogPause.promise;
    const available = !scoped || verified;
    await route.fulfill({ json: {
      adapters: { codex: ["image"] },
      connections: [{ runtime: "codex", capabilities: ["image"], verified: available ? ["image"] : [] }],
      models: available ? [harnessModel] : [],
    } });
  });

  const warmStatus = page.waitForResponse("**/assistant/runtimes/workbuddy/status");
  const firstGroup = Promise.all(["deepseek", "claude"].map(id =>
    page.waitForRequest(`**/assistant/runtimes/${id}/status`)));
  await page.goto(`${base}/projects/${projectId}`);
  const clientPartition = await page.evaluate(() => localStorage.getItem("opendirector.clientPartition.v1"));
  assert.ok(clientPartition);
  const readAssistant = () => api(path + "/assistant", undefined, {
    ...headers, "X-OpenDirector-Client-Partition": clientPartition,
  });
  async function expectSaved(id) {
    for (let retry = 0; retry < 80; retry++) {
      if ((await readAssistant()).modelSelections.image === id) return;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.fail(`No saved image selection for ${id}`);
  }

  const chatToggle = page.getByRole("button", { name: "Chat with AI", exact: true });
  if (await chatToggle.getAttribute("aria-expanded") === "false") await chatToggle.click();
  await firstGroup;
  assert.equal(started.size, 2, "Additional probes wait for a free readiness slot");
  const waitForCleanDraft = async () => {
    const deadline = Date.now() + 15000;
    while (pendingDrafts.size || Date.now() - lastDraftTraffic < 500) {
      assert.ok(Date.now() < deadline, "The previously saved draft must settle before a readiness-only check");
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  };
  const draftFields = async () => {
    const value = await readAssistant();
    return Object.fromEntries(["conversationId", "draft", "draftContent", "assets", "thinking",
      "builtinModelThinking", "modelSelections", "automaticImageSelection", "runtime", "runtimeModel", "harnessModels", "skills"]
      .map(key => [key, value[key]]));
  };
  const agentButton = page.getByRole("button", { name: /^Agent: / });
  const harnessRow = label => page.getByRole("menuitemradio").filter({ hasText: label });
  const withoutDraftWrite = async update => {
    await waitForCleanDraft();
    const before = await draftFields();
    const writes = [];
    const observeDraft = request => {
      if (request.method() === "PUT" && request.url().endsWith("/assistant/draft")) writes.push(request.postDataJSON());
    };
    page.on("request", observeDraft);
    try {
      await update();
      await page.waitForTimeout(500);
      assert.deepEqual(await draftFields(), before);
      assert.deepEqual(writes, [], "Read-only background readiness must not PUT a clean assistant draft");
    } finally {
      page.off("request", observeDraft);
    }
  };
  await expectSaved(apiModel.id);
  assert.ok((await readAssistant()).modelSelections.agent);
  await withoutDraftWrite(async () => {
    freeSlot.resolve();
    await warmStatus;
    assert.equal(started.size, 4, "The free slot drains the queue while DeepSeek is pending");
    await agentButton.click();
    await harnessRow("WorkBuddy").getByText("Not signed in").waitFor();
  });
  await page.keyboard.press("Escape");
  await page.getByRole("menuitemradio").first().waitFor({ state: "hidden" });

  const editor = page.locator("#canvas-assistant").getByRole("textbox", { name: "Message content", exact: true });
  const draftText = "Save this while readiness is pending";
  const errors = page.locator("#canvas-assistant .cw-assistant-error").filter({ hasText: "Could not save the draft." });
  const retryRequests = [];
  const draftRoute = "**/assistant/draft";
  await page.route(draftRoute, async route => {
    retryRequests.push(route.request().postDataJSON().draft);
    if (retryRequests.length === 1) return route.fulfill({ status: 503, json: { detail: "Unavailable" } });
    await route.continue();
  });
  await editor.fill(draftText);
  await errors.waitFor();
  assert.equal((await readAssistant()).draft, "");
  await errors.getByRole("button", { name: "Retry", exact: true }).click();
  await errors.waitFor({ state: "hidden" });
  await waitForCleanDraft();
  assert.deepEqual(retryRequests, [draftText, draftText]);
  assert.equal((await readAssistant()).draft, draftText);
  await page.unroute(draftRoute);

  await agentButton.click();
  await withoutDraftWrite(async () => {
    slowProbe.resolve();
    await harnessRow("DeepSeek Harness").getByText("Not signed in").waitFor();
  });
  assert.equal(deepseekRequests, 1, "A faster sibling must not restart the pending CLI");
  console.log("Background readiness completed without draft writes; dirty draft failure and explicit retry preserved input");
  await page.getByRole("menuitemradio").filter({ hasText: "Codex" }).click();

  const picker = page.getByRole("button", { name: "Model settings: Multimodal", exact: true });
  const codexOption = page.getByRole("option", { name: "Codex · Image generation", exact: true });
  const apiOption = page.getByRole("option", { name: apiModel.modelId, exact: true });
  await picker.click();
  await expectSaved(apiModel.id);
  assert.equal((await readAssistant()).automaticImageSelection, true);
  await codexOption.click();
  await expectSaved(harnessModel.id);
  assert.equal((await readAssistant()).automaticImageSelection, false);

  const settings = page.locator("#settings-dialog");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await settings.getByRole("button", { name: "Model connections", exact: true }).click();
  await settings.getByRole("tab", { name: "External Harness" }).click();
  const pendingVerification = page.waitForRequest(request => request.url().endsWith("/verify"));
  await settings.getByRole("button", { name: "Verify Image generation again" }).click();
  assert.equal((await pendingVerification).postDataJSON().force, true);
  await settings.locator(".cw-settings-close").click();
  await picker.click();
  await apiOption.waitFor();
  assert.equal(await codexOption.count(), 0, "Do not offer Codex while re-verifying image generation");
  assert.equal(await apiOption.getAttribute("aria-selected"), "false");
  await page.getByText("Checking…", { exact: true }).waitFor();
  assert.equal((await readAssistant()).modelSelections.image, harnessModel.id);
  verification.resolve();
  await page.getByRole("option", { name: "Codex · Image generation", selected: true }).waitFor();

  const addImage = page.getByRole("toolbar", { name: "Canvas creation tools" })
    .getByRole("button", { name: "Add Image", exact: true });
  const imageSources = async () => (await api(path)).generationSpecs
    .filter(spec => spec.kind === "image").map(spec => spec.modelConfigId);
  const expectedSources = [];
  for (const afterRefresh of [true, false]) {
    verified = afterRefresh;
    statusPause = Promise.withResolvers();
    catalogPause = Promise.withResolvers();
    const pendingStatus = page.waitForRequest(request => request.url().endsWith(readinessPath));
    await page.reload({ waitUntil: "domcontentloaded" });
    await pendingStatus;
    await picker.click();
    await apiOption.waitFor();
    assert.equal(await apiOption.getAttribute("aria-selected"), "false");
    assert.equal(await codexOption.count(), 0);
    assert.equal((await readAssistant()).modelSelections.image, harnessModel.id);

    const pendingCatalog = page.waitForRequest(request => request.url().endsWith(catalogPath));
    statusPause.resolve();
    await pendingCatalog;
    assert.equal(await codexOption.count(), 0, "The pending scoped catalog cannot expose a stale Codex choice");
    assert.equal(await apiOption.getAttribute("aria-selected"), "false");
    await page.keyboard.press("Escape");
    await addImage.click();
    await page.locator(".cw-toast").getByText("Checking…", { exact: true }).waitFor();
    assert.deepEqual((await imageSources()).sort(), [...expectedSources].sort(), "Do not persist a fallback while the source is being checked");

    catalogPause.resolve();
    await picker.click();
    if (verified) {
      await page.getByRole("option", { name: "Codex · Image generation", selected: true }).waitFor();
    } else {
      await page.getByText("The selected model is unavailable. Choose a model again or check model connections.").waitFor();
      assert.equal(await codexOption.count(), 0);
      assert.equal(await apiOption.getAttribute("aria-selected"), "false");
    }
    assert.equal((await readAssistant()).modelSelections.image, harnessModel.id);
    await page.keyboard.press("Escape");
    await addImage.click();
    expectedSources.push(verified ? harnessModel.id : apiModel.id);
    for (let retry = 0; retry < 80 && (await imageSources()).length < expectedSources.length; retry++) {
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.deepEqual((await imageSources()).sort(), [...expectedSources].sort());
  }

  await picker.click();
  await apiOption.click();
  await expectSaved(apiModel.id);
  assert.equal((await readAssistant()).automaticImageSelection, false);
  verified = true;
  await page.route("**/api/model-configs", async route => {
    const response = await route.fetch();
    await route.fulfill({ json: (await response.json()).filter(model => model.kind !== "image") });
  });
  await page.evaluate((client) => {
    localStorage.clear();
    localStorage.setItem("opendirector.clientPartition.v1", client);
  }, clientPartition);
  await page.reload();
  await picker.click();
  await codexOption.waitFor();
  await page.getByText("The selected model is unavailable. Choose a model again or check model connections.").waitFor();
  assert.equal(await codexOption.getAttribute("aria-selected"), "false");
  assert.equal((await readAssistant()).modelSelections.image, apiModel.id);
  console.log("Assistant kept manual image sources across refresh, verification and removal of the selected API model");
} finally {
  freeSlot.resolve();
  slowProbe.resolve();
  verification.resolve();
  statusPause?.resolve();
  catalogPause?.resolve();
  await browser.close();
}
