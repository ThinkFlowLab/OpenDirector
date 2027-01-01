import { checkBadge } from "../brand_badge.mjs";
/** Provider presets, independent model cards and explicit save without inference. */
import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};
async function call(path, body, method = "POST") {
  const response = await fetch(api + path, {
    headers,
    ...(body || method === "DELETE" ? { method: body ? "POST" : method, ...(body ? { body: JSON.stringify(body) } : {}) } : {}),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.status === 204 ? null : response.json();
}
assert.equal((await call("/api/creation-test-health")).isolated, true);
const browser = await launchBrowser();
const page = await browser.newPage({ locale: "en-US", viewport: { width: 1500, height: 1000 } });
await page.addInitScript(() => {
  try { localStorage.setItem("opendirector.modelSetup.v1", "dismissed"); } catch {}
});
page.setDefaultTimeout(15000);
async function checkProviderLogos() {
  const options = page.getByRole("listbox", { name: "Provider", exact: true }).getByRole("option");
  await options.first().waitFor();
  for (const option of await options.all()) {
    const logo = option.locator(".cw-model-logo[data-badge]");
    assert.equal(await logo.count(), 1, await option.getAttribute("data-option-id"));
    await checkBadge(logo, await logo.getAttribute("data-badge"));
  }
}

const calls = [];
const initialModelIds = new Set(
  (await call("/api/model-configs")).map((model) => model.id),
);
const adaptedVideoId = `video-gen-${crypto.randomUUID().slice(0, 8)}`;
const adaptedVideo = await call("/api/model-configs", {
  kind: "video",
  url: "http://127.0.0.1:8000/v1",
  modelId: adaptedVideoId,
  apiKey: "",
  connectionType: "self_hosted",
  protocol: "vllm_omni",
  authMode: "none",
  videoAdapter: "fasth3",
});
assert.equal(adaptedVideo.videoAdapter, "fasth3");
page.on("request", (request) => calls.push(request.url()));
try {
  const projectId = crypto.randomUUID();
  await call(`/api/creation/projects/${projectId}/commands`, {
    commandId: crypto.randomUUID(),
    projectId,
    type: "project.create",
    payload: { name: `Provider UI ${projectId}` },
  });
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Model connections", exact: true }).click();
  await page.locator(".cw-model-setup-row").filter({ hasText: "Image model" }).getByRole("button").click();
  const modelCategories = page.getByRole("navigation", { name: "Model categories", exact: true });
  for (const [category, stageCount, defaultStage, endpoints] of [
    ["Image", 2, "OpenAI-compatible API (including gpt-image and vLLM-Omni Z-Image-Turbo)", "Endpoints: /images/generations, /images/edits"],
    ["Audio", 4, "OpenAI-compatible speech synthesis (including vLLM-Omni TTS)", "Endpoints: /audio/speech"],
    ["Chat", 0, null, null],
  ]) {
    await modelCategories.getByRole("button", { name: category, exact: true }).click();
    await page.getByRole("button", { name: "Add service", exact: true }).click();
    await page.getByRole("combobox", { name: "Provider", exact: true }).click();
    await checkProviderLogos();
    assert.equal(await page.getByRole("listbox", { name: "Provider", exact: true }).getByRole("option").first().getAttribute("aria-label"), "OpenAI compatible");
    assert.equal(await page.getByRole("option", { name: "Custom service", exact: true }).count(), 0);
    await page.getByRole("option", { name: "vLLM-Omni local service", exact: true }).click();
    assert.equal(await page.getByText("API protocol", { exact: true }).count(), 0);
    assert.equal(
      await page.getByLabel("Service URL (Base URL)", { exact: true }).inputValue(),
      "http://127.0.0.1:8000/v1",
    );
    const stage = page.getByRole("combobox", { name: "Stage", exact: true });
    if (stageCount) {
      assert.equal(await stage.locator("option").count(), stageCount);
      assert.equal(await stage.locator("option:checked").innerText(), defaultStage);
      assert.equal(await page.getByText(endpoints, { exact: true }).count(), 1);
    } else {
      assert.equal(await stage.count(), 0);
    }
    if (category === "Chat") {
      await page
        .getByText("OpenAI-compatible API (including vLLM) · Endpoints: /chat/completions", {
          exact: true,
        })
        .waitFor();
    }
    if (category === "Audio") {
      await stage.selectOption({ label: "vLLM-Omni speech recognition API" });
      await page.getByText("Endpoints: /audio/transcriptions", { exact: true }).waitFor();
      await page
        .getByText(
          "Speech recognition models are used by audio transcription tools; they do not generate audio themselves. This stage requires an ASR server that implements /audio/transcriptions, not the default vLLM-Omni server at http://127.0.0.1:8000.",
          { exact: true },
        )
        .waitFor();
    }
    await page.screenshot({ path: `/tmp/provider-${category}.png` });
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
  }

  const addModel = async (id) => {
    await page.getByRole("button", { name: "Add manually", exact: true }).click();
    await page
      .getByLabel("Model ID (the service's served-model-name)", { exact: true })
      .fill(id);
    await page
      .locator(".cw-model-manual")
      .getByRole("button", { name: "Add", exact: true })
      .click();
  };

  await modelCategories.getByRole("button", { name: "Image", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "vLLM-Omni local service", exact: true }).click();
  await addModel("omni-image");
  assert.equal(await page.getByRole("checkbox", { name: "omni-image", exact: true }).isChecked(), true);
  await page
    .getByRole("combobox", { name: "Stage", exact: true })
    .selectOption({ label: "vLLM-Omni segmentation API (SAM 3)" });
  assert.equal(
    await page.getByRole("checkbox", { name: "omni-image", exact: true }).isChecked(),
    false,
  );
  assert.equal(await page.getByRole("button", { name: "Save service", exact: true }).isDisabled(), true);
  await page
    .getByRole("combobox", { name: "Stage", exact: true })
    .selectOption({ label: "OpenAI-compatible API (including gpt-image and vLLM-Omni Z-Image-Turbo)" });
  await page.getByRole("checkbox", { name: "omni-image", exact: true }).check();
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const savedImage = (await call("/api/model-configs")).filter(
    (model) => model.modelId === "omni-image",
  );
  assert.equal(savedImage.length, 1);
  assert.equal(savedImage[0].presetId, "vllm-omni-local");
  assert.equal(savedImage[0].protocol, "openai");
  const savedService = page.locator(".cw-model-service").filter({ hasText: "127.0.0.1:8000" });
  await savedService.waitFor();
  assert.match(await savedService.innerText(), /vLLM-Omni local service/);

  const generic = await call("/api/model-configs", {
    kind: "image",
    url: "http://127.0.0.1:8000/v1",
    modelId: "generic-loopback",
    apiKey: "",
    connectionType: "self_hosted",
    protocol: "openai",
    authMode: "none",
  });
  assert.equal("presetId" in generic, false);

  await page.reload();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Model connections", exact: true }).click();
  await page.locator(".cw-model-setup-row").filter({ hasText: "Image model" }).getByRole("button").click();
  const reopenedService = page.locator(".cw-model-service").filter({ hasText: "omni-image" });
  await reopenedService.waitFor();
  assert.match(await reopenedService.innerText(), /vLLM-Omni local service/);
  await reopenedService.getByRole("button", { name: "Manage", exact: true }).click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "vLLM-Omni local service",
  );
  assert.equal(
    await page.getByRole("combobox", { name: "Stage", exact: true }).locator("option:checked").innerText(),
    "OpenAI-compatible API (including gpt-image and vLLM-Omni Z-Image-Turbo)",
  );
  assert.equal(
    await page.getByLabel("Service URL (Base URL)", { exact: true }).inputValue(),
    "http://127.0.0.1:8000/v1",
  );
  assert.equal(await page.getByRole("checkbox", { name: "omni-image", exact: true }).isChecked(), true);
  await page.getByRole("button", { name: "Cancel", exact: true }).click();

  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "vLLM-Omni local service", exact: true }).click();
  await page
    .getByRole("button", { name: "Reuse saved connection · generic-loopback", exact: true })
    .click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "OpenAI compatible",
  );
  assert.equal(await page.getByRole("combobox", { name: "Stage", exact: true }).count(), 0);
  assert.equal(
    await page.getByLabel("Service URL (Base URL)", { exact: true }).inputValue(),
    "http://127.0.0.1:8000/v1",
  );
  assert.equal(
    await page.getByRole("checkbox", { name: "generic-loopback", exact: true }).isChecked(),
    true,
  );
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const reusedGeneric = (await call("/api/model-configs")).filter(
    (model) => model.modelId === "generic-loopback",
  );
  assert.equal(reusedGeneric.length, 1);
  assert.equal(reusedGeneric[0].protocol, "openai");
  assert.equal("presetId" in reusedGeneric[0], false);

  await page.reload();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Model connections", exact: true }).click();
  await page.locator(".cw-model-setup-row").filter({ hasText: "Image model" }).getByRole("button").click();
  const genericService = page.locator(".cw-model-service").filter({ hasText: "generic-loopback" });
  await genericService.waitFor();
  assert.match(await genericService.innerText(), /OpenAI compatible/);
  await genericService.getByRole("button", { name: "Manage", exact: true }).click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "OpenAI compatible",
  );
  assert.equal(await page.getByRole("combobox", { name: "Stage", exact: true }).count(), 0);
  assert.equal(
    await page.getByLabel("Service URL (Base URL)", { exact: true }).inputValue(),
    "http://127.0.0.1:8000/v1",
  );
  assert.equal(
    await page.getByRole("checkbox", { name: "generic-loopback", exact: true }).isChecked(),
    true,
  );
  await page.getByRole("button", { name: "Cancel", exact: true }).click();

  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "OpenAI compatible", exact: true }).click();
  await page.getByLabel("Service URL (Base URL)", { exact: true }).fill("http://127.0.0.1:8000/v1");
  await page.getByRole("checkbox", { name: "No key required", exact: true }).check();
  await addModel("generic-api-loopback");
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const genericApi = (await call("/api/model-configs")).filter(
    (model) => model.modelId === "generic-api-loopback",
  );
  assert.equal(genericApi.length, 1);
  assert.equal(genericApi[0].connectionType, "api");
  assert.equal(genericApi[0].protocol, "openai");
  assert.equal("presetId" in genericApi[0], false);
  await page.reload();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Model connections", exact: true }).click();
  await page.locator(".cw-model-setup-row").filter({ hasText: "Image model" }).getByRole("button").click();
  const genericApiService = page.locator(".cw-model-service").filter({ hasText: "generic-api-loopback" });
  await genericApiService.waitFor();
  assert.match(await genericApiService.innerText(), /OpenAI compatible/);
  await genericApiService.getByRole("button", { name: "Manage", exact: true }).click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "OpenAI compatible",
  );
  assert.equal(await page.getByRole("combobox", { name: "Stage", exact: true }).count(), 0);
  assert.equal(
    await page.getByLabel("Service URL (Base URL)", { exact: true }).inputValue(),
    "http://127.0.0.1:8000/v1",
  );
  await page.getByRole("checkbox", { name: "generic-api-loopback", exact: true }).waitFor();
  assert.equal(await page.getByRole("checkbox", { name: "generic-api-loopback", exact: true }).isChecked(), true);
  await page.getByRole("button", { name: "Cancel", exact: true }).click();

  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "OpenAI compatible", exact: true }).click();
  await page
    .getByLabel("Service URL (Base URL)", { exact: true })
    .fill("http://127.0.0.1:8000/v1");
  await page
    .getByRole("button", { name: "Reuse saved connection · omni-image", exact: true })
    .click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "vLLM-Omni local service",
  );
  assert.equal(
    await page.getByRole("combobox", { name: "Stage", exact: true }).locator("option:checked").innerText(),
    "OpenAI-compatible API (including gpt-image and vLLM-Omni Z-Image-Turbo)",
  );
  assert.equal(
    await page.getByRole("checkbox", { name: "omni-image", exact: true }).isChecked(),
    true,
  );
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const omniAfterReuse = (await call("/api/model-configs")).filter(
    (model) => model.modelId === "omni-image",
  );
  assert.equal(omniAfterReuse.length, 1);
  assert.equal(omniAfterReuse[0].presetId, "vllm-omni-local");
  assert.equal(omniAfterReuse[0].protocol, "openai");

  await modelCategories.getByRole("button", { name: "Audio", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "vLLM-Omni local service", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Stage", exact: true })
    .selectOption({ label: "vLLM-Omni speech recognition API" });
  await addModel("omni-asr");
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const savedAsr = (await call("/api/model-configs")).filter(
    (model) => model.modelId === "omni-asr",
  );
  assert.equal(savedAsr.length, 1);
  assert.equal(savedAsr[0].presetId, "vllm-omni-local");
  assert.equal(savedAsr[0].protocol, "vllm_omni_asr");
  await page.reload();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Model connections", exact: true }).click();
  await page.locator(".cw-model-setup-row").filter({ hasText: "Image model" }).getByRole("button").click();
  await modelCategories.getByRole("button", { name: "Audio", exact: true }).click();
  const reopenedAsr = page.locator(".cw-model-service").filter({ hasText: "omni-asr" });
  await reopenedAsr.waitFor();
  await reopenedAsr.getByRole("button", { name: "Manage", exact: true }).click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "vLLM-Omni local service",
  );
  assert.equal(
    await page.getByRole("combobox", { name: "Stage", exact: true }).locator("option:checked").innerText(),
    "vLLM-Omni speech recognition API",
  );
  await page
    .getByText("Endpoints: /audio/transcriptions", { exact: true })
    .waitFor();
  await page
    .getByText(
      "Speech recognition models are used by audio transcription tools; they do not generate audio themselves. This stage requires an ASR server that implements /audio/transcriptions, not the default vLLM-Omni server at http://127.0.0.1:8000.",
      { exact: true },
    )
    .waitFor();
  assert.equal(
    await page.getByRole("checkbox", { name: "omni-asr", exact: true }).isChecked(),
    true,
  );
  await page.getByRole("button", { name: "Cancel", exact: true }).click();

  const legacy = await call("/api/model-configs", {
    kind: "video",
    url: "http://127.0.0.1:8000/v1",
    modelId: "legacy-omni-video",
    apiKey: "",
    connectionType: "self_hosted",
    protocol: "vllm_omni",
    authMode: "none",
    presetId: "vllm-omni-video",
  });
  await page.reload();
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Model connections", exact: true }).click();
  await page.locator(".cw-model-setup-row").filter({ hasText: "Image model" }).getByRole("button").click();
  await modelCategories.getByRole("button", { name: "Video", exact: true }).click();
  const legacyService = page.locator(".cw-model-service").filter({ hasText: "legacy-omni-video" });
  await legacyService.waitFor();
  assert.match(await legacyService.innerText(), /vLLM-Omni local service/);
  await legacyService.getByRole("button", { name: "Manage", exact: true }).click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "vLLM-Omni local service",
  );
  assert.equal(
    await page.getByRole("combobox", { name: "Stage", exact: true }).locator("option:checked").innerText(),
    "Async /videos API (including vLLM-Omni)",
  );
  assert.equal(
    await page
      .locator(".cw-model-option")
      .filter({ hasText: "legacy-omni-video" })
      .getByRole("checkbox")
      .isChecked(),
    true,
  );
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const migratedLegacy = (await call("/api/model-configs")).find(
    (model) => model.id === legacy.id,
  );
  assert.equal(migratedLegacy.presetId, "vllm-omni-local");
  assert.equal(migratedLegacy.protocol, "vllm_omni");
  assert.equal(migratedLegacy.modelId, "legacy-omni-video");

  await modelCategories.getByRole("button", { name: "Audio", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "Volcano Ark / Content Generation", exact: true }).click();
  await page.getByLabel("API Key", { exact: true }).fill("fixture-only");
  const storageDetails = page
    .locator("details.cw-model-connection-details")
    .filter({ hasText: "Object storage" });
  assert.equal(await storageDetails.getAttribute("open"), null);
  assert.equal(await storageDetails.locator("fieldset").isVisible(), false);
  assert.equal(await storageDetails.locator("fieldset input").count(), 4);
  assert.equal(
    await page.getByRole("button", { name: "Save service", exact: true }).isEnabled(),
    true,
  );
  await storageDetails.locator("summary").click();
  assert.equal(await storageDetails.locator("fieldset").isVisible(), true);
  assert.equal(await storageDetails.locator("fieldset input").count(), 4);
  await page.getByRole("button", { name: "Cancel", exact: true }).click();

  await modelCategories.getByRole("button", { name: "Video", exact: true }).click();
  const adaptedService = page.locator(".cw-model-service").filter({ hasText: adaptedVideoId });
  await adaptedService.waitFor();
  await adaptedService.getByRole("button", { name: "Manage", exact: true }).click();
  assert.equal(
    await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(),
    "vLLM-Omni local service",
  );
  assert.equal(
    await page.getByRole("combobox", { name: "Stage", exact: true }).locator("option:checked").innerText(),
    "Async /videos API (including vLLM-Omni)",
  );
  await page
    .getByRole("combobox", { name: "Stage", exact: true })
    .selectOption({ label: "vLLM-Omni depth API (Video Depth Anything, Depth Anything 3)" });
  assert.equal(
    await page.getByRole("checkbox", { name: adaptedVideoId, exact: true }).count(),
    0,
  );
  await addModel(adaptedVideoId);
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const changedVideo = (await call("/api/model-configs")).find(
    (model) => model.id === adaptedVideo.id,
  );
  assert.equal(changedVideo.protocol, "vllm_omni_depth");
  assert.equal(changedVideo.videoAdapter, "auto");
  assert.equal(changedVideo.videoCapabilities, null);
  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  assert.equal(await page.getByRole("option", { name: "Custom service", exact: true }).count(), 0);
  const omniGroup = page.getByRole("group", { name: "vLLM-Omni compatible", exact: true });
  assert.equal(await omniGroup.getByRole("option").count(), 1);
  await checkProviderLogos();
  assert.equal(await omniGroup.getByRole("option").first().getAttribute("aria-label"), "vLLM-Omni local service");
  await page.getByRole("option", { name: "vLLM-Omni local service", exact: true }).click();
  assert.equal(await page.getByText("API protocol", { exact: true }).count(), 0);
  assert.equal(await page.getByRole("combobox", { name: "Provider", exact: true }).innerText(), "vLLM-Omni local service");
  const videoStage = page.getByRole("combobox", { name: "Stage", exact: true });
  assert.equal(await videoStage.locator("option").count(), 4);
  for (const [label, endpoints] of [
    ["Async /videos API (including vLLM-Omni)", "Endpoints: /videos"],
    ["vLLM-Omni segmentation API (SAM 3)", "Endpoints: /images/segmentations, /videos/segmentations"],
    ["vLLM-Omni depth API (Video Depth Anything, Depth Anything 3)", "Endpoints: /videos/depth"],
    ["vLLM-Omni 3D body API (SAM 3D Body)", "Endpoints: /videos/bodies"],
  ]) {
    await videoStage.selectOption({ label });
    assert.equal(await page.getByText(endpoints, { exact: true }).count(), 1);
  }
  await videoStage.selectOption({ label: "Async /videos API (including vLLM-Omni)" });
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("textbox", { name: "Search Provider" }).fill("MiniMax");
  assert.equal(await page.getByRole("listbox", { name: "Provider", exact: true }).getByRole("option").count(), 1);
  await page.keyboard.press("Escape");
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.screenshot({ path: "/tmp/provider-picker-dark.png" });
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
  await page.waitForFunction(() => {
    const button = document.querySelector(".cw-provider-trigger");
    return Number(getComputedStyle(button).color.match(/\d+/)[0]) < 100;
  });
  await page.screenshot({ path: "/tmp/provider-picker-light.png" });
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  await page.getByRole("option", { name: "MiniMax official video", exact: true }).click();
  assert.equal(
    await page.getByLabel("Service URL (Base URL)", { exact: true }).inputValue(),
    "https://api.minimax.cn/v2",
  );
  assert.equal(
    await page.locator(".cw-model-connection-details").getAttribute("open"),
    null,
  );
  for (const name of ["MiniMax-H3", "MiniMax-H3-Highspeed", "MiniMax-H3-Lite", "MiniMax-H3-Max"]) {
    assert.equal(await page.getByRole("checkbox", { name, exact: true }).isChecked(), true);
  }
  await page.getByLabel("API Key", { exact: true }).fill("fixture-only");
  const discoveryPath = "/api/model-configs/discover";
  const discoveryEndpoint = `**${discoveryPath}`;
  await page.route(discoveryEndpoint, route => route.fulfill({
    json: { models: ["fixture-text-only"] },
  }));
  const discoveryStart = calls.length;
  try {
    await page.getByRole("button", { name: "Load supported models", exact: true }).click();
    await page.getByRole("status").getByText("4 preset models loaded", { exact: true }).waitFor();
    assert.ok(!calls.slice(discoveryStart).some(url => url.endsWith(discoveryPath)), "Loading a native video preset must not discover remote models");
    assert.equal(await page.locator(".cw-model-option").count(), 4);
    assert.equal(await page.getByRole("checkbox", { name: "MiniMax-H3", exact: true }).isChecked(), true);
  } finally {
    await page.unroute(discoveryEndpoint);
  }
  await page.locator(".cw-model-row-toggle").first().click();
  await page.locator(".cw-model-row-test").first().waitFor();
  await page.locator(".cw-model-editor .cw-model-availability").first().waitFor();
  await page
    .getByText("Text-to-video / first-last frame / multimodal references", { exact: true }).first()
    .waitFor();
  const logo = page.locator(".cw-model-option .cw-model-logo[data-badge]").first();
  await checkBadge(logo, "MM");
  await page.screenshot({ path: "/tmp/provider-settings-video.png" });
  await logo.locator("img").dispatchEvent("error");
  await logo.locator("img").waitFor({ state: "detached" });
  assert.equal(await logo.evaluate(el => getComputedStyle(el, "::before").content), '"MM"');
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  await modelCategories.getByRole("button", { name: "Chat", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "DeepSeek", exact: true }).click();
  await page.getByLabel("API Key", { exact: true }).fill("fixture-only");
  for (const model of ["text-card", "image-card"]) {
    await page.getByRole("button", { name: "Add manually", exact: true }).click();
    await page
      .getByLabel("Model ID (the service's served-model-name)", { exact: true })
      .fill(model);
    await page
      .locator(".cw-model-manual")
      .getByRole("button", { name: "Add", exact: true })
      .click();
  }
  const card = page
    .locator(".cw-model-option")
    .filter({ hasText: "image-card" });
  const textCard = page.locator(".cw-model-option").filter({ hasText: "text-card" });
  await textCard.locator(".cw-model-row-toggle").click();
  await textCard.getByRole("checkbox", { name: "Image understanding", exact: true }).uncheck();
  await card.locator(".cw-model-row-toggle").click();
  await card.getByRole("checkbox", { name: "Image understanding", exact: true }).check();
  await page.screenshot({ path: "/tmp/provider-settings-agent.png" });
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const models = await call("/api/model-configs");
  assert.deepEqual(
    models.find((model) => model.modelId === "image-card").inputModalities,
    ["text", "image"],
  );
  assert.deepEqual(
    models.find((model) => model.modelId === "text-card").inputModalities,
    ["text"],
  );
  assert.ok(
    !calls.some((url) => url.includes("test-agent")),
    "save must not run inference",
  );
  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "DeepSeek", exact: true }).click();
  await page.getByRole("button", { name: /Reuse saved connection/ }).click();
  assert.equal(
    await page.getByLabel("API Key", { exact: true }).inputValue(),
    "",
  );
  assert.equal(
    await page
      .getByRole("checkbox", { name: "image-card", exact: true })
      .isChecked(),
    true,
  );
  await page.getByRole("button", { name: "Save service", exact: true }).click();
  await page.getByRole("button", { name: "Add service", exact: true }).waitFor();
  const reused = await call("/api/model-configs");
  assert.deepEqual(
    reused.map((model) => model.id).sort(),
    models.map((model) => model.id).sort(),
  );
  assert.deepEqual(
    reused.find((model) => model.modelId === "image-card").inputModalities,
    ["text", "image"],
  );
  await page.getByRole("button", { name: "Add service", exact: true }).click();
  await page.getByRole("combobox", { name: "Provider", exact: true }).click();
  await page.getByRole("option", { name: "DeepSeek", exact: true }).click();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  assert.equal((await call("/api/model-configs")).length, models.length);
  await page.getByRole("button", { name: "Close settings", exact: true }).click();
  const chatToggle = page.locator(".cw-chat-button");
  if (await chatToggle.getAttribute("aria-expanded") === "false") await chatToggle.click();
  await page.getByRole("button", { name: "Model settings: Multimodal", exact: true }).click();
  const picker = page.getByRole("dialog", { name: "Model settings", exact: true });
  await picker.getByRole("tab", { name: /Video/ }).click();
  const modelLogo = picker.getByRole("option", { name: /^MiniMax-H3(?:\s|$)/ }).first().locator(".cw-model-logo[data-badge]");
  await checkBadge(modelLogo, "MM");
  await page.screenshot({ path: "/tmp/assistant-model-logos.png" });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /^Agent:/ }).click();
  for (const name of ["OpenCode", "Codex", "Claude Code", "Pi", "Antigravity"]) {
    const row = page.getByRole("menuitemradio").filter({ has: page.locator("strong", { hasText: new RegExp(`^${name}$`) }) });
    const icon = row.locator("img.cw-brand-mono");
    await icon.waitFor();
    await icon.evaluate((image) => image.decode());
    assert.ok(await icon.evaluate((image) => image.naturalWidth > 0));
  }
  await page.screenshot({ path: "/tmp/harness-logos-fixed.png" });

  const setupPage = await browser.newPage({ locale: "en-US", viewport: { width: 1280, height: 800 } });
  setupPage.setDefaultTimeout(15000);
  await setupPage.addInitScript(() => {
    localStorage.setItem("opendirector.locale.v1", "en-US");
  });
  await setupPage.route("**/assistant/runtimes/default/status", (route) => route.fulfill({
    json: { id: "default", label: "Default", group: "default", modelSource: "settings", modelOverride: false, available: true, status: "ready" },
  }));
  await setupPage.route(/\/api\/model-configs$/, async (route) => {
    const response = await route.fetch();
    const configs = await response.json();
    await route.fulfill({
      response,
      json: configs.filter((item) => ["fixture-agent", "fixture-image", "omni-image"].includes(item.modelId)),
    });
  });
  const setupProjectId = crypto.randomUUID();
  await call(`/api/creation/projects/${setupProjectId}/commands`, {
    commandId: crypto.randomUUID(), projectId: setupProjectId,
    type: "project.create", payload: { name: `Setup reuse ${setupProjectId.slice(0, 8)}` },
  });
  await setupPage.goto(`${base}/ai-tool/ai-canvas/${setupProjectId}?setup=welcome&from=onboarding`);
  const setupWelcome = setupPage.locator("dialog.cw-welcome");
  await setupWelcome.getByRole("heading", { name: "Welcome to OpenDirector" }).waitFor();
  await setupWelcome.getByRole("button", { name: "Get started", exact: true }).click();
  await setupWelcome.getByRole("heading", { name: "Connect an LLM" }).waitFor();
  await setupWelcome.getByRole("button", { name: "Set up a language model", exact: true }).click();
  await setupWelcome.getByRole("button", { name: /^fixture-agent/ }).click();
  await setupWelcome.getByRole("heading", { name: "Choose how to create" }).waitFor();
  await setupWelcome.getByRole("button", { name: "Create on canvas", exact: true }).click();
  await setupWelcome.getByRole("heading", { name: "How would you like to start your canvas?" }).waitFor();
  await setupWelcome.getByRole("checkbox", { name: "Generate an image" }).check();
  await setupWelcome.getByRole("button", { name: "Start creating", exact: true }).waitFor();
  await setupWelcome.getByRole("button", { name: "Add a model", exact: true }).click();
  const setupForm = setupWelcome.locator("form.cw-model-editor");
  await setupForm.waitFor();
  await setupWelcome.getByRole("button", { name: "Reuse saved connection · omni-image", exact: true }).click();
  const stageFieldset = setupForm.locator("fieldset.cw-provider-stage");
  await stageFieldset.waitFor();
  assert.equal(await stageFieldset.evaluate((element) => element.disabled), true);
  await setupPage.close();
  console.log(
    JSON.stringify({
      passed: true,
      checks: [
        "provider presets",
        "provider logos",
        "native video preset load feedback without discovery",
        "official capability card",
        "independent model modalities",
        "save without inference",
        "explicit connection reuse",
        "cancel without mutation",
        "saved local preset and stage survive reload",
        "stage change clears the model selection",
        "reusing a same-URL generic connection keeps the OpenAI-compatible identity after reload",
        "reusing a local-service connection restores its preset and stage",
        "chat endpoint note is shown for the single local-service stage",
        "saved speech-recognition stage survives reload",
        "legacy vLLM-Omni preset identity maps to the local service and stage",
        "changing Stage on a saved adapted video connection resets adapter and capabilities",
        "a generic OpenAI API connection on the local URL stays OpenAI compatible",
        "setup reuse keeps the Stage control locked",
      ],
    }),
  );
} catch (error) {
  console.error("Browser state:", await page.locator("body").innerText().catch(() => "unavailable"));
  await page.screenshot({ path: "/tmp/provider-settings-failure.png" }).catch(() => {});
  throw error;
} finally {
  await browser.close();
  for (const model of await call("/api/model-configs").catch(() => [])) {
    if (!initialModelIds.has(model.id))
      await call(`/api/model-configs/${model.id}`, undefined, "DELETE").catch(
        () => {},
      );
  }
}
