import assert from "node:assert/strict";
import { launchBrowser } from "./engine.mjs";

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
    payload: { name: `Connection journey ${projectId.slice(0, 8)}` },
  }),
});
assert.ok(create.ok, await create.text());

const suffix = projectId.slice(0, 8);
const chatModels = [`connection-chat-a-${suffix}`, `connection-chat-b-${suffix}`];
const imageModel = `connection-image-${suffix}`;
const rejectedVideoModel = `cogvideox-unknown-${suffix}`;
const retriedVideoModel = "MiniMax-H3";
const connectionUrl = `http://127.0.0.1:12345/v1/${suffix}`;
const before = await (await fetch(base + "/api/model-configs", { headers })).json();
const createdIds = [];
const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "en-US", viewport: { width: 1440, height: 1000 } });
  await page.addInitScript(() => {
    try { localStorage.setItem("opendirector.modelSetup.v1", "dismissed"); } catch {}
  });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  let discoveryCalls = 0;
  await page.route("**/api/model-configs/discover-many", async (route) => {
    discoveryCalls += 1;
    const { kinds } = route.request().postDataJSON();
    return route.fulfill({
      json: {
        results: kinds.map(({ kind, protocol }) => kind === "video"
          ? { kind, protocol, error: null,
              models: protocol === "bigmodel_video" ? [rejectedVideoModel] : [retriedVideoModel] }
          : { kind, protocol, models: kind === "agent" ? chatModels : [imageModel], error: null }),
      },
    });
  });

  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?setup=models`);
  const dialog = page.locator("dialog");
  await dialog.getByRole("button", { name: "Add a connection (multi-modal)", exact: true }).click();
  const form = dialog.getByRole("form", { name: "Add a connection" });
  await form.getByLabel("Service URL (Base URL)").fill(connectionUrl);
  await form.getByRole("checkbox", { name: "No key required" }).check();
  await form.getByRole("checkbox", { name: "Image generation", exact: true }).check();
  await form.getByRole("checkbox", { name: "Video generation", exact: true }).check();
  const protocolLabels = (name) => form.getByRole("region", { name })
    .getByRole("combobox", { name: "Protocol" }).locator("option").allInnerTexts();
  assert.deepEqual(await protocolLabels("Image generation"), [
    "OpenAI-compatible API (including gpt-image and vLLM-Omni Z-Image-Turbo)",
    "Volcengine Ark / Agent Plan",
    "vLLM-Omni segmentation API (SAM 3)",
  ]);
  const videoLabels = await protocolLabels("Video generation");
  assert.equal(new Set(videoLabels).size, videoLabels.length, "video protocol labels are distinct");
  assert.ok(videoLabels.includes("vLLM-Omni 3D body API (SAM 3D Body)"));
  await form.getByRole("checkbox", { name: "Audio generation", exact: true }).check();
  assert.deepEqual(await protocolLabels("Audio generation"), [
    "OpenAI-compatible speech synthesis (including vLLM-Omni TTS)",
    "Volcengine Speech / Agent Plan",
    "vLLM-Omni music generation (MiniMax Music 3, YuE2)",
    "vLLM-Omni transcription API (SheetSage2)",
  ]);
  await form.getByRole("checkbox", { name: "Audio generation", exact: true }).uncheck();
  const videoRegion = form.getByRole("region", { name: "Video generation" });
  await videoRegion.getByRole("combobox", { name: "Protocol" })
    .selectOption({ label: "Zhipu BigModel video API (CogVideoX-3)" });
  await form.getByRole("button", { name: "Fetch models", exact: true }).click();
  await form.getByRole("checkbox", { name: chatModels[0], exact: true }).waitFor();
  assert.equal(discoveryCalls, 1);
  assert.equal(await form.getByRole("checkbox", { name: imageModel, exact: true }).count(), 1);
  assert.equal(await form.getByRole("checkbox", { name: rejectedVideoModel, exact: true }).count(), 1);

  await form.getByRole("checkbox", { name: chatModels[0], exact: true }).check();
  await form.getByRole("checkbox", { name: chatModels[1], exact: true }).check();
  await form.getByRole("checkbox", { name: imageModel, exact: true }).check();
  await form.getByRole("checkbox", { name: rejectedVideoModel, exact: true }).check();
  await form.getByRole("button", { name: "Save connection", exact: true }).click();
  await form.getByText("Saved 2 modalities", { exact: true }).waitFor();
  await form.getByText("Video generation was not saved", { exact: false }).waitFor();
  assert.ok(await form.getByRole("button", { name: "Retry failed modalities", exact: true }).isVisible());

  const partial = await (await fetch(base + "/api/model-configs", { headers })).json();
  const added = partial.filter((item) => chatModels.includes(item.modelId) || item.modelId === imageModel);
  assert.deepEqual([...new Set(added.map((item) => item.kind))].sort(), ["agent", "image"]);
  assert.equal(added.filter((item) => item.kind === "agent").length, 2);
  assert.equal(new Set(added.map((item) => item.providerId)).size, 1);
  assert.ok(added.every((item) => item.providerId));
  const providerId = added[0].providerId;
  createdIds.push(...added.map((item) => item.id));

  await videoRegion.getByRole("combobox", { name: "Protocol" })
    .selectOption({ label: "MiniMax official video V2" });
  await form.getByRole("button", { name: "Fetch models", exact: true }).click();
  await form.getByRole("checkbox", { name: retriedVideoModel, exact: true }).check();
  const retryRequest = page.waitForRequest(
    (request) =>
      request.method() === "POST" &&
      request.url().endsWith("/api/model-configs/connections"),
  );
  await form.getByRole("button", { name: "Retry failed modalities", exact: true }).click();
  const retried = (await retryRequest).postDataJSON();
  assert.deepEqual(retried.entries.map((entry) => entry.kind), ["video"]);
  assert.equal(retried.providerId, providerId);
  await form.waitFor({ state: "hidden" });

  const listed = await (await fetch(base + "/api/model-configs", { headers })).json();
  const connection = listed.filter((item) => item.providerId === providerId);
  assert.deepEqual([...new Set(connection.map((item) => item.kind))].sort(), ["agent", "image", "video"]);
  createdIds.push(...connection.map((item) => item.id));

  assert.deepEqual(errors, []);

  const videoRow = dialog.locator(".cw-model-setup-row").filter({ hasText: "Video model" });
  await videoRow.getByRole("button").first().click();
  const service = dialog.locator(".cw-model-service").filter({ hasText: connectionUrl });
  for (const [category, modelId] of [["Video", retriedVideoModel], ["Chat", chatModels[0]], ["Image", imageModel]]) {
    await dialog.getByRole("button", { name: category, exact: true }).click();
    await service.first().waitFor();
    assert.equal(await service.count(), 1);
    const row = await service.first().innerText();
    assert.ok(row.includes(modelId), row);
  }
  console.log("Multimodal connection saved two modalities, then retried only the rejected one");
} finally {
  await browser.close();
  for (const id of createdIds) await fetch(base + "/api/model-configs/" + id, { method: "DELETE", headers });
  for (let attempt = 0; attempt < 10; attempt += 1) {
    const after = await (await fetch(base + "/api/model-configs", { headers })).json();
    const ours = after.filter((row) => row.url === connectionUrl);
    if (!ours.length) break;
    for (const item of ours) await fetch(base + "/api/model-configs/" + item.id, { method: "DELETE", headers });
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  const remaining = await (await fetch(base + "/api/model-configs", { headers })).json();
  assert.deepEqual(remaining.filter((item) => item.url === connectionUrl), []);
}
