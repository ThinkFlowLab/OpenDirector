import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
const health = await fetch(base + "/api/creation-test-health", { headers });
assert.ok(health.ok && (await health.json()).isolated, "Requires an isolated creation API");

const projectId = crypto.randomUUID();
const projectPath = `/api/creation/projects/${projectId}`;
const create = await fetch(base + projectPath + "/commands", {
  method: "POST", headers,
  body: JSON.stringify({
    projectId, commandId: crypto.randomUUID(), type: "project.create",
    payload: { name: `First-run image reference ${projectId.slice(0, 8)}` },
  }),
});
assert.ok(create.ok, await create.text());

const snapshot = async () => {
  const response = await fetch(base + projectPath, { headers });
  if (!response.ok) assert.fail(await response.text());
  return response.json();
};
const until = async (read, matches, label) => {
  const deadline = Date.now() + 20000;
  while (true) {
    const value = await read();
    if (matches(value)) return value;
    assert.ok(Date.now() < deadline, `${label}: ${JSON.stringify(value)}`);
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
};

const browser = await launchBrowser();
try {
  const page = await browser.newPage({
    locale: "en-US",
    viewport: { width: 1280, height: 800 },
  });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const defaultAgent = {
    id: "default", label: "Default", group: "default", modelSource: "settings",
    modelOverride: false, available: true, status: "ready",
  };
  await page.route("**/assistant/runtimes/default/status", (route) =>
    route.fulfill({ json: defaultAgent }));
  await page.route(/\/api\/model-configs$/, async (route) => {
    const response = await route.fetch();
    const configs = await response.json();
    await route.fulfill({
      response,
      json: configs.filter((item) => item.modelId === "fixture-agent" || item.modelId === "fixture-image"),
    });
  });
  const assistantRead = Promise.withResolvers();
  let holdAssistant = false;
  await page.route(`**${projectPath}/assistant`, async (route) => {
    if (holdAssistant && route.request().method() === "GET") {
      holdAssistant = false;
      await assistantRead.promise;
    }
    await route.continue();
  });

  const url = `${base}/ai-tool/ai-canvas/${projectId}`;
  const welcome = page.locator("dialog.cw-welcome");
  await page.goto(`${url}?setup=welcome&from=onboarding`);
  await welcome.getByRole("heading", { name: "Welcome to OpenDirector" }).waitFor();
  await welcome.getByRole("button", { name: "Get started", exact: true }).click();
  await welcome.getByRole("heading", { name: "Connect an LLM" }).waitFor();
  await welcome.getByRole("button", { name: "Set up a language model", exact: true }).click();
  await welcome.getByRole("button", { name: /^fixture-agent/ }).click();
  await welcome.getByRole("heading", { name: "Choose how to create" }).waitFor();
  await welcome.getByRole("button", { name: "Create on canvas", exact: true }).click();
  await welcome.getByRole("heading", { name: "How would you like to start your canvas?" }).waitFor();
  await welcome.getByRole("checkbox", { name: "Generate an image" }).check();
  const start = welcome.getByRole("button", { name: "Start creating", exact: true });
  await start.waitFor();
  assert.ok(await start.isEnabled());
  holdAssistant = true;
  await start.click();
  await welcome.waitFor({ state: "hidden" });

  const node = page.locator(".react-flow__node").first();
  await node.waitFor();
  const composer = page.locator(".cw-composer-dock");
  await composer.waitFor();
  const prompt = composer.locator('[contenteditable="true"]').first();
  await prompt.waitFor();
  await page.waitForFunction(() => {
    const active = document.activeElement;
    return Boolean(active?.closest(".cw-composer-dock") && active.matches('[contenteditable="true"]'));
  });
  assert.equal(await prompt.getAttribute("aria-label"), "Prompt");
  assert.ok(await prompt.evaluate((element) => element === document.activeElement),
    "the first-run node prompt owns focus before the chat loads");

  const panel = page.locator("#canvas-assistant");
  await panel.waitFor();
  assert.equal(await panel.locator("[data-pending-references]").count(), 0,
    "the first-run node selection is not staged as a chat reference");
  assert.equal(await panel.locator(".cw-pending-reference.is-invalid").count(), 0);
  assert.equal(await panel.getByText(/There is no saved asset yet/).count(), 0);

  assistantRead.resolve();
  const chatEditor = panel.locator(".cw-chat-reference-editor");
  await panel.locator('.cw-chat-reference-editor[contenteditable="true"]').waitFor();
  await page.waitForTimeout(250);
  assert.ok(await prompt.evaluate((element) => element === document.activeElement),
    "a loading chat must not steal focus from the node prompt");
  assert.equal(await chatEditor.evaluate((element) => element === document.activeElement), false);
  assert.equal(await panel.locator("[data-pending-references]").count(), 0);
  assert.equal(await panel.locator(".cw-pending-reference.is-invalid").count(), 0);
  assert.equal(await panel.getByText(/There is no saved asset yet/).count(), 0);

  await chatEditor.click();
  await chatEditor.pressSequentially("@");
  const picker = page.getByRole("dialog", { name: "Reference project assets", exact: true });
  await picker.waitFor();
  const emptyOption = picker.getByRole("option").filter({ hasText: "Image" }).first();
  await emptyOption.waitFor();
  assert.equal(await emptyOption.getAttribute("aria-disabled"), "true");
  assert.match(await emptyOption.innerText(), /There is no saved asset yet/);
  await page.keyboard.press("Escape");
  await picker.waitFor({ state: "hidden" });
  await chatEditor.fill("");

  await prompt.fill("A quiet harbor at dawn");
  const generate = composer.getByRole("button", { name: "Generate", exact: true });
  await generate.waitFor();
  await until(() => generate.isEnabled(), Boolean, "generate button enabled");
  await generate.click();
  const finished = await until(snapshot, (value) =>
    value.jobs.some((job) => job.status === "succeeded") || value.jobs.some((job) => job.status === "failed"),
    "fixture image generation completes");
  const job = finished.jobs.find((entry) => entry.status === "succeeded");
  assert.ok(job, `fixture image generation failed: ${JSON.stringify(finished.jobs)}`);
  assert.ok(job.asset || job.outputAssetId || job.resultAssetId || job.deliveredAssetId || job.assetId,
    `completed job must carry its produced asset: ${JSON.stringify(job)}`);
  await page.waitForFunction(() => {
    const root = document.querySelector(".react-flow__node");
    return Boolean(root && root.querySelector("img"));
  }, null, { timeout: 20000 });

  await chatEditor.click();
  await chatEditor.pressSequentially("@");
  await picker.waitFor();
  const filledOption = picker.getByRole("option").filter({ hasText: "Image" }).first();
  await filledOption.waitFor();
  assert.notEqual(await filledOption.getAttribute("aria-disabled"), "true");
  await filledOption.click();
  await picker.waitFor({ state: "hidden" });
  const chip = chatEditor.locator("[data-reference]");
  await chip.waitFor();
  const reference = JSON.parse(await chip.getAttribute("data-reference"));
  assert.match(reference.name, /^Image/);
  assert.deepEqual(errors, []);
  console.log("First-run image canvas keeps node prompt focus, avoids automatic pending errors, and references only after generation");
} finally {
  await browser.close();
}
