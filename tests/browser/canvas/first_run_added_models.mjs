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
    payload: { name: `First-run added models ${projectId.slice(0, 8)}` },
  }),
});
assert.ok(create.ok, await create.text());

const browser = await launchBrowser();
const configuredIds = [];
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript(() => {
    if (localStorage.getItem("opendirector.locale.v1") === null)
      localStorage.setItem("opendirector.locale.v1", "en-US");
  });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const defaultAgent = {
    id: "default", label: "Default", group: "default", modelSource: "settings",
    modelOverride: false, available: true, status: "ready",
  };
  await page.route("**/assistant/runtimes/default/status", (route) => route.fulfill({ json: defaultAgent }));
  const languageModel = `first-run-added-models-${projectId.slice(0, 8)}`;
  const addedLanguageModels = ["first-run-added-a", "first-run-added-b"].map((name) => `${name}-${projectId.slice(0, 8)}`);
  const freshLanguageModels = ["first-run-fresh-a", "first-run-fresh-b"].map((name) => `${name}-${projectId.slice(0, 8)}`);
  let discoveredModels = addedLanguageModels;
  let blockedModel;
  await page.route(/\/api\/model-configs$/, async (route) => {
    const response = await route.fetch();
    const configs = await response.json();
    const models = configs.filter((item) => item.modelId === languageModel || addedLanguageModels.includes(item.modelId) || freshLanguageModels.includes(item.modelId));
    if (blockedModel !== undefined) {
      const index = models.findIndex((item) => item.modelId === blockedModel);
      if (index >= 0) models[index] = {
        ...models[index],
        availability: {
          ...models[index].availability,
          operations: models[index].availability.operations.map((operation) => {
            if (operation.profile !== "text_response") return operation;
            const blocked = { ...operation, status: "unavailable", reasonCode: "execution_paused", checkedAt: null, expiresAt: null };
            delete blocked.declaration;
            delete blocked.execution;
            return blocked;
          }),
        },
      };
    }
    await route.fulfill({ response, json: models });
  });
  await page.route("**/api/model-configs/discover", (route) => route.fulfill({ json: { models: discoveredModels } }));

  const url = `${base}/ai-tool/ai-canvas/${projectId}`;
  const welcome = page.locator("dialog.cw-welcome");
  const welcomeTitle = welcome.getByRole("heading", { name: "Welcome to OpenDirector" });
  const assistantTitle = welcome.getByRole("heading", { name: "Connect an LLM" });
  const configureLanguage = welcome.getByRole("button", { name: "Set up a language model", exact: true });
  const serviceUrl = welcome.getByLabel("Service URL (Base URL)");
  const manualModelId = "Model ID (the service's served-model-name)";
  await page.goto(`${url}?setup=welcome&from=onboarding`);
  await welcomeTitle.waitFor();
  await welcome.getByRole("button", { name: "Get started", exact: true }).click();
  await assistantTitle.waitFor();
  await configureLanguage.click();
  await serviceUrl.fill("http://127.0.0.1:12345/v1");
  await welcome.getByRole("button", { name: "Add manually" }).click();
  await welcome.getByLabel(manualModelId, { exact: true }).fill(languageModel);
  await welcome.getByRole("button", { name: "Add", exact: true }).click();
  const firstSave = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await welcome.getByRole("button", { name: "Save and continue", exact: true }).click();
  const firstReceipt = await firstSave;
  assert.ok(firstReceipt.ok(), await firstReceipt.text());
  const [savedLanguage] = await firstReceipt.json();
  configuredIds.push(savedLanguage.id);
  await welcome.getByRole("heading", { name: "Choose an existing harness" }).waitFor();
  await welcome.getByRole("button", { name: "Continue", exact: true }).click();
  await welcome.getByRole("heading", { name: "Choose how to create" }).waitFor();

  await welcome.getByRole("button", { name: "Back", exact: true }).click();
  await welcome.getByRole("heading", { name: "Choose an existing harness" }).waitFor();
  await welcome.getByRole("button", { name: "Back", exact: true }).click();
  await assistantTitle.waitFor();
  await configureLanguage.click();
  await welcome.getByRole("button", { name: "Add a language model", exact: true }).click();
  await serviceUrl.fill("http://127.0.0.1:12345/v1");
  await welcome.getByRole("button", { name: "Fetch models", exact: true }).click();
  for (const model of addedLanguageModels) await welcome.getByRole("checkbox", { name: model, exact: true }).check();
  const addingLanguages = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await welcome.getByRole("button", { name: "Save and continue", exact: true }).click();
  const addingReceipt = await addingLanguages;
  assert.ok(addingReceipt.ok(), await addingReceipt.text());
  const addedLanguages = await addingReceipt.json();
  assert.equal(addedLanguages.length, 2);
  configuredIds.push(...addedLanguages.map((item) => item.id));
  await welcome.getByRole("heading", { name: "Set up a language model" }).waitFor();
  await welcome.getByText("Added 2 language models. Pick one to continue to step 2.").waitFor();
  assert.equal(await welcome.getByText("New · pick to continue", { exact: true }).count(), 2);
  assert.equal(await page.evaluate(() => document.activeElement?.getAttribute("data-first-run-agent")), addedLanguages[0].id);
  const addedOption = welcome.getByRole("button").filter({ hasText: addedLanguages[0].modelId });
  await addedOption.waitFor();
  assert.equal(await welcome.getByRole("heading", { name: "Choose how to create" }).count(), 0);
  const beforePick = await (await page.request.get(base + projectPath + "/assistant", { headers })).json();
  assert.equal(beforePick.modelSelections.agent, savedLanguage.id);
  await addedOption.click();
  await welcome.getByRole("heading", { name: "Choose an existing harness" }).waitFor();
  await welcome.getByRole("button", { name: "Continue", exact: true }).click();
  await welcome.getByRole("heading", { name: "Choose how to create" }).waitFor();
  const afterPick = await (await page.request.get(base + projectPath + "/assistant", { headers })).json();
  assert.equal(afterPick.modelSelections.agent, addedLanguages[0].id);

  blockedModel = addedLanguages[1].modelId;
  await page.goto(`${url}?setup=welcome&from=onboarding`);
  await welcomeTitle.waitFor();
  await welcome.getByRole("button", { name: "Get started", exact: true }).click();
  await assistantTitle.waitFor();
  await configureLanguage.click();
  const blocked = welcome.getByRole("listitem").filter({ hasText: addedLanguages[1].modelId });
  await blocked.getByText("Service paused").waitFor();
  await blocked.getByRole("button", { name: "Edit service", exact: true }).click();
  await welcome.getByRole("form", { name: "Edit service" }).waitFor();
  blockedModel = undefined;
  const editingModels = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await welcome.getByRole("button", { name: "Save and continue", exact: true }).click();
  const editingReceipt = await editingModels;
  assert.ok(editingReceipt.ok(), await editingReceipt.text());
  configuredIds.push(...(await editingReceipt.json()).map((model) => model.id));
  await welcome.getByRole("heading", { name: "Set up a language model" }).waitFor();
  assert.equal(await welcome.getByText(/Added \d+ language models/).count(), 0);
  assert.equal(await welcome.getByText("New · pick to continue", { exact: true }).count(), 0);

  blockedModel = addedLanguages[1].modelId;
  await page.goto(`${url}?setup=welcome&from=onboarding`);
  await welcomeTitle.waitFor();
  await welcome.getByRole("button", { name: "Get started", exact: true }).click();
  await assistantTitle.waitFor();
  await configureLanguage.click();
  const stillPaused = welcome.getByRole("listitem").filter({ hasText: addedLanguages[1].modelId });
  await stillPaused.getByText("Service paused").waitFor();
  await welcome.getByRole("button", { name: "Add a language model", exact: true }).click();
  discoveredModels = freshLanguageModels;
  await serviceUrl.fill("http://127.0.0.1:12345/v1");
  await welcome.getByRole("button", { name: "Fetch models", exact: true }).click();
  for (const model of freshLanguageModels) await welcome.getByRole("checkbox", { name: model, exact: true }).check();
  const freshSave = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await welcome.getByRole("button", { name: "Save and continue", exact: true }).click();
  const freshReceipt = await freshSave;
  assert.ok(freshReceipt.ok(), await freshReceipt.text());
  configuredIds.push(...(await freshReceipt.json()).map((item) => item.id));
  await welcome.getByRole("heading", { name: "Set up a language model" }).waitFor();
  await welcome.getByText("Added 2 language models. Pick one to continue to step 2.").waitFor();
  assert.equal(await welcome.getByText("New · pick to continue", { exact: true }).count(), 2);
  await stillPaused.getByText("Service paused").waitFor();
  await stillPaused.getByRole("button", { name: "Edit service", exact: true }).click();
  await welcome.getByRole("form", { name: "Edit service" }).waitFor();
  blockedModel = undefined;
  const staleEdit = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await welcome.getByRole("button", { name: "Save and continue", exact: true }).click();
  assert.ok((await staleEdit).ok());
  await welcome.getByRole("heading", { name: "Set up a language model" }).waitFor();
  assert.equal(await welcome.getByText(/Added \d+ language models/).count(), 0);
  assert.equal(await welcome.getByText("New · pick to continue", { exact: true }).count(), 0);

  blockedModel = savedLanguage.modelId;
  await page.goto(`${url}?setup=welcome&from=onboarding`);
  await welcomeTitle.waitFor();
  await welcome.getByRole("button", { name: "Get started", exact: true }).click();
  await assistantTitle.waitFor();
  await configureLanguage.click();
  const singlePaused = welcome.getByRole("listitem").filter({ hasText: savedLanguage.modelId });
  await singlePaused.getByText("Service paused").waitFor();
  await singlePaused.getByRole("button", { name: "Edit service", exact: true }).click();
  await welcome.getByRole("form", { name: "Edit service" }).waitFor();
  blockedModel = undefined;
  const singleEdit = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch"));
  await welcome.getByRole("button", { name: "Save and continue", exact: true }).click();
  assert.ok((await singleEdit).ok());
  await welcome.getByRole("heading", { name: "Set up a language model" }).waitFor();
  assert.equal(await welcome.getByRole("heading", { name: "Choose how to create" }).count(), 0);
  assert.equal(await welcome.getByText(/Added \d+ language models/).count(), 0);
  assert.equal(await welcome.getByText("New · pick to continue", { exact: true }).count(), 0);
  const afterSingleEdit = await (await page.request.get(base + projectPath + "/assistant", { headers })).json();
  assert.equal(afterSingleEdit.modelSelections.agent, addedLanguages[0].id);
  assert.deepEqual(errors, []);
  console.log("First-run multi-model guidance and edit path passed");
} finally {
  await browser.close();
  for (const id of configuredIds) await fetch(base + "/api/model-configs/" + id, { method: "DELETE", headers });
}
