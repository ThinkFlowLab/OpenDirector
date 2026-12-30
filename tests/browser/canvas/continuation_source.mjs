import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { launchBrowser } from "../engine.mjs";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const shots = process.env.CREATION_SCREENSHOTS;
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
async function call(path, body) {
  const response = await fetch(api + path, { headers, ...(body ? { method: "POST", body: JSON.stringify(body) } : {}) });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
async function until(read, check, what) {
  for (let attempt = 0; attempt < 300; attempt++) {
    const value = await read();
    if (check(value)) return value;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw Error(`timed out waiting for ${what}`);
}
const copy = {
  "zh-CN": {
    saved: "已保存到本机", files: "选择本地素材文件", picker: "接续来源", choose: "选择上一段视频",
    hop: "接续：Hop 1", pinned: "接续（已固定）：", blocker: "请在“接续来源”中选择上一段视频。",
  },
  "en-US": {
    saved: "Saved on this device", files: "Choose local asset files", picker: "Continue from", choose: "Choose the previous clip",
    hop: "Continue from: Hop 1", pinned: "Continue from (pinned): ", blocker: "Choose the previous clip under Continue from.",
  },
};
const clipBytes = (color) => execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", `color=c=${color}:s=128x72:r=24`, "-t", "3",
  "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"]);
assert.equal((await call("/api/creation-test-health")).isolated, true);
const [model] = await call("/api/model-configs/batch", {
  kind: "video", url: "http://127.0.0.1:9/v1", modelIds: ["MiniMaxAI/MiniMax-H3"], apiKey: "",
  connectionType: "self_hosted", protocol: "vllm_omni", authMode: "none", capabilityAutoCheck: false,
  videoAdapter: "minimax_h3",
  videoInputs: { source: "manual", interface: "h3", modes: ["text", "first", "video", "continuation"] },
});
assert.equal(model.inputRules.profile, "vllm-omni-h3");
assert.equal(model.inputRules.maxContinuationVideos, 3);
const projectId = crypto.randomUUID();
await call(`/api/creation/projects/${projectId}/commands`, {
  commandId: crypto.randomUUID(), projectId, type: "project.create", payload: { name: `Continuation source ${projectId}` },
});
const browser = await launchBrowser();
const page = await browser.newPage({ locale: "zh-CN", viewport: { width: 1440, height: 900 } });
await page.addInitScript(() => {
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  if (!localStorage.getItem("opendirector.locale.v1")) localStorage.setItem("opendirector.locale.v1", "zh-CN");
});
page.setDefaultTimeout(15000);
const snapshot = () => call(`/api/creation/projects/${projectId}`);
const shot = async (name) => shots && (await page.screenshot({ path: `${shots}/${name}.png` }));
const loaded = async (locale) => {
  await page.getByText(copy[locale].saved, { exact: true }).waitFor();
  await page.waitForTimeout(500);
};
const open = async (itemId) => {
  await page.keyboard.press("Escape");
  await page.locator(".cw-workspace").focus();
  await page.keyboard.press("Shift+1");
  await page.waitForTimeout(300);
  await page.locator(`.react-flow__node[data-id="${itemId}"]`).click({ position: { x: 40, y: 20 } });
  await page.locator(".cw-run-button").waitFor();
};
const picker = (locale) => page.getByLabel(copy[locale].picker, { exact: true });
const pickerState = (locale) => picker(locale).evaluate((node) => ({
  value: node.value,
  selected: node.selectedOptions[0]?.textContent,
  title: node.title,
  options: [...node.options].map((option) => option.textContent),
  oneLine: getComputedStyle(node).whiteSpace === "nowrap",
}));
const pickerBeside = (locale) => picker(locale).evaluate((node) => {
  const select = node.getBoundingClientRect();
  const options = [...node.options].map((option) => option.getBoundingClientRect()).filter((rect) => rect.width);
  const left = Math.min(...options.map((rect) => rect.left)), right = Math.max(...options.map((rect) => rect.right));
  const top = Math.min(...options.map((rect) => rect.top)), bottom = Math.max(...options.map((rect) => rect.bottom));
  return left < select.right && right > select.left && (top >= select.bottom - 2 || bottom <= select.top + 2)
    && Math.min(Math.abs(top - select.bottom), Math.abs(select.top - bottom)) < 16;
});
const runTooltip = async () => {
  await page.mouse.move(0, 0);
  await page.locator(".cw-run-button").hover();
  await page.locator('[role="tooltip"]').first().waitFor();
  return (await page.locator('[role="tooltip"]').allTextContents()).join(" ");
};
const roles = async (specId) => Object.fromEntries((await snapshot()).references
  .filter((ref) => ref.active && ref.targetSpecId === specId)
  .map((ref) => [ref.source.id ?? `pinned:${ref.source.assetId}`, ref.role]));
const checks = [];
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await loaded("zh-CN");
  await page.getByLabel(copy["zh-CN"].files, { exact: true }).setInputFiles({
    name: "motion.mp4", mimeType: "video/mp4", buffer: clipBytes("orange"),
  });
  const material = (await until(snapshot, (value) => value.canvasItems.some((item) => item.kind === "video"
    && value.assets.some((asset) => asset.id === item.binding.objectRef?.assetId)), "the imported clip")).canvasItems
    .find((item) => item.kind === "video");
  const created = await page.evaluate(async ({ projectId, modelId }) => {
    const { creationClient } = await import("/src/backend/creationClient.ts");
    const client = creationClient(projectId);
    await client.refresh();
    const make = async (title, x, parameters, references) => {
      const specId = crypto.randomUUID(), itemId = crypto.randomUUID();
      const receipt = await client.command("canvas.createGeneration", {
        spec: { id: specId, projectId, kind: "video", purpose: "generation", modelConfigId: modelId,
          prompt: `${title}: the keeper climbs the stairs`, parameters },
        item: { id: itemId, projectId, kind: "video", title, position: { x, y: 0 },
          binding: { role: "generation", objectRef: { id: specId } } },
        references: references.map((reference, order) => ({ id: crypto.randomUUID(), projectId, targetSpecId: specId,
          order, ...reference })),
      });
      if (receipt.status !== "applied") throw Error(JSON.stringify(receipt));
      return { specId, itemId };
    };
    return { hop1: await make("Hop 1", 0, { videoMode: "first_frame", durationSeconds: 4 }, []) };
  }, { projectId, modelId: model.id });
  await page.reload();
  await loaded("zh-CN");
  await open(created.hop1.itemId);
  await page.locator(".cw-run-button").click();
  const generated = await until(snapshot, (value) => value.generationSpecs
    .find((spec) => spec.id === created.hop1.specId)?.currentResultId, "Hop 1 to generate");
  const result = generated.results.find((item) => item.id === generated.generationSpecs
    .find((spec) => spec.id === created.hop1.specId).currentResultId);
  const nodes = await page.evaluate(async ({ projectId, modelId, hop1, materialId, clip }) => {
    const { creationClient } = await import("/src/backend/creationClient.ts");
    const client = creationClient(projectId);
    await client.refresh();
    const make = async (title, x, references) => {
      const specId = crypto.randomUUID(), itemId = crypto.randomUUID();
      const receipt = await client.command("canvas.createGeneration", {
        spec: { id: specId, projectId, kind: "video", purpose: "generation", modelConfigId: modelId,
          prompt: `${title}: the keeper follows the motion of Video 1`,
          parameters: { videoMode: "continuation", durationSeconds: 5 } },
        item: { id: itemId, projectId, kind: "video", title, position: { x, y: 0 },
          binding: { role: "generation", objectRef: { id: specId } } },
        references: references.map((reference, order) => ({ id: crypto.randomUUID(), projectId, targetSpecId: specId,
          order, ...reference })),
      });
      if (receipt.status !== "applied") throw Error(JSON.stringify(receipt));
      return { specId, itemId };
    };
    const follow = (id, role) => ({ binding: "follow_current", role, source: { objectType: "canvas_item", id } });
    return {
      hop2: await make("Hop 2", 500, [follow(hop1, "continuation"), follow(materialId, "continuation")]),
      agent: await make("Agent hop", 1000, [{ binding: "pinned", role: "continuation", source: clip },
        follow(materialId, "reference")]),
    };
  }, { projectId, modelId: model.id, hop1: created.hop1.itemId, materialId: material.id, clip: result.asset });
  await page.reload();
  await loaded("zh-CN");

  await open(nodes.hop2.itemId);
  let state = await pickerState("zh-CN");
  assert.equal(state.value, "");
  assert.equal(state.selected, copy["zh-CN"].choose);
  assert.deepEqual(state.options.slice(1).sort(), [copy["zh-CN"].hop, "接续：motion.mp4"].sort());
  assert.equal(await page.locator(".cw-run-button").isDisabled(), true);
  assert.match(await runTooltip(), new RegExp(copy["zh-CN"].blocker));
  await shot("zh-CN-blocked");
  checks.push("zh-CN: two connected videos show the picker and block the run until a source is chosen");

  await picker("zh-CN").selectOption({ label: copy["zh-CN"].hop });
  await until(() => roles(nodes.hop2.specId), (value) => value[created.hop1.itemId] === "continuation"
    && value[material.id] === "reference", "the saved reference roles");
  await page.waitForFunction(() => !document.querySelector(".cw-run-button")?.disabled);
  assert.doesNotMatch(await runTooltip(), new RegExp(copy["zh-CN"].blocker));
  state = await pickerState("zh-CN");
  assert.equal(state.title, copy["zh-CN"].hop);
  await shot("zh-CN-chosen");
  checks.push("zh-CN: choosing Hop 1 saves it as the continuation and the motion clip as a reference video; run enabled");

  await page.reload();
  await loaded("zh-CN");
  await open(nodes.hop2.itemId);
  state = await pickerState("zh-CN");
  assert.equal(state.selected, copy["zh-CN"].hop);
  assert.equal(await page.locator(".cw-run-button").isDisabled(), false);
  await shot("zh-CN-reloaded");
  checks.push("zh-CN: the choice is kept after a reload");

  await open(nodes.agent.itemId);
  state = await pickerState("zh-CN");
  assert.ok(state.selected.startsWith(copy["zh-CN"].pinned), state.selected);
  assert.equal(state.title, state.selected);
  assert.equal(state.oneLine, true);
  assert.ok(state.options.includes("接续：motion.mp4"), JSON.stringify(state.options));
  assert.equal(await page.locator(".cw-run-button").isDisabled(), false);
  await shot("zh-CN-pinned");
  await picker("zh-CN").click();
  await page.waitForTimeout(300);
  await shot("zh-CN-pinned-open");
  assert.equal(await pickerBeside("zh-CN"), true);
  await page.keyboard.press("Escape");
  checks.push("zh-CN: an agent-pinned clip is labelled pinned first, kept selected, with its full label as the tooltip and its list beside the picker");

  await page.evaluate(() => localStorage.setItem("opendirector.locale.v1", "en-US"));
  await page.reload();
  await loaded("en-US");
  await open(nodes.hop2.itemId);
  assert.equal((await pickerState("en-US")).selected, copy["en-US"].hop);
  await shot("en-US-reloaded");
  await open(nodes.agent.itemId);
  state = await pickerState("en-US");
  assert.ok(state.selected.startsWith(copy["en-US"].pinned), state.selected);
  assert.equal(state.title, state.selected);
  await shot("en-US-pinned");
  await picker("en-US").click();
  await page.waitForTimeout(300);
  await shot("en-US-pinned-open");
  assert.equal(await pickerBeside("en-US"), true);
  await page.keyboard.press("Escape");
  const final = await roles(nodes.agent.specId);
  assert.deepEqual(Object.values(final).sort(), ["continuation", "reference"]);
  assert.equal(final[material.id], "reference");
  checks.push("en-US: the saved choice and the pinned clip read back in English; the longer pinned label still opens beside the picker");
  await page.keyboard.press("Escape");
  const more = ["blue", "green", "violet"];
  for (const color of more) {
    const name = `reference-${color}.mp4`;
    await page.getByLabel(copy["en-US"].files, { exact: true }).setInputFiles({
      name, mimeType: "video/mp4", buffer: clipBytes(color),
    });
    await until(snapshot, (state) => state.canvasItems.some((item) => state.assets.some((asset) =>
      asset.id === item.binding.objectRef?.assetId && asset.name === name)), name);
  }
  await page.evaluate(async (projectId) => {
    const { creationClient, objectVersion } = await import("/src/backend/creationClient.ts");
    const client = creationClient(projectId);
    await client.refresh();
    const clips = client.snapshot.canvasItems.filter((item) => item.binding.role === "material");
    const moved = await client.command("canvas.move", {
      items: clips.map((item, index) => ({ itemId: item.id, position: { x: 550 * index, y: 550 } })),
    }, clips.map((item) => objectVersion("canvas_item", item)));
    if (moved.status !== "applied") throw Error(JSON.stringify(moved));
  }, projectId);
  await page.reload();
  await loaded("en-US");
  await open(nodes.agent.itemId);
  const prompt = page.getByRole("textbox", { name: "Prompt", exact: true });
  for (const [index, color] of more.entries()) {
    await prompt.press(process.platform === "darwin" ? "Meta+ArrowDown" : "Control+End");
    await prompt.press("Space");
    await prompt.press("@");
    const options = page.locator(".cw-reference-mention-list").getByRole("option");
    await options.first().waitFor();
    await shot(`editor-${color}`);
    const option = options.filter({ hasText: `reference-${color}` }).first();
    await option.waitFor();
    if (index === 2) {
      assert.equal(await option.getAttribute("aria-disabled"), "true", await option.innerText());
      await prompt.press("Escape");
      await prompt.press("Backspace");
      break;
    }
    assert.equal(await option.getAttribute("aria-disabled"), "false", await option.innerText());
    await option.click();
    await until(() => roles(nodes.agent.specId), (saved) =>
      Object.values(saved).filter((role) => role === "reference").length === index + 2, `saved reference ${color}`);
  }
  await loaded("en-US");
  await page.reload();
  await loaded("en-US");
  await open(nodes.agent.itemId);
  assert.ok((await pickerState("en-US")).selected.startsWith(copy["en-US"].pinned));
  assert.deepEqual(Object.values(await roles(nodes.agent.specId)).sort(), ["continuation", "reference", "reference", "reference"]);
  await shot("en-US-three-references");
  const pin = page.locator(".cw-reference-thumbnail").filter({ has: page.locator('.cw-reference-chip[title*="pinned version"]') });
  await pin.hover();
  await pin.locator(".cw-reference-remove").click();
  await until(() => roles(nodes.agent.specId), (saved) => Object.keys(saved).length === 3, "pin removal");
  assert.equal((await pickerState("en-US")).value, "");
  assert.equal(await page.locator(".cw-run-button").isDisabled(), true);
  await loaded("en-US");
  await page.reload();
  await loaded("en-US");
  await open(nodes.agent.itemId);
  assert.equal((await pickerState("en-US")).value, "");
  checks.push("The editor allows three video references next to a pin, rejects the fourth and clears a removed pin after reload.");
  await open(nodes.hop2.itemId);
  const ordinary = page.locator(".cw-reference-thumbnail").filter({ hasText: "motion.mp4" });
  await ordinary.hover();
  await ordinary.locator(".cw-reference-remove").click();
  await until(() => roles(nodes.hop2.specId), (saved) =>
    saved[created.hop1.itemId] === "continuation" && Object.keys(saved).length === 1, "last ordinary clip removed");
  await loaded("en-US");
  await page.reload();
  await loaded("en-US");
  await open(nodes.hop2.itemId);
  await prompt.press(process.platform === "darwin" ? "Meta+ArrowDown" : "Control+End");
  await prompt.press("Space");
  await prompt.press("@");
  await page.locator(".cw-reference-mention-list").getByRole("option").filter({ hasText: "reference-blue" }).first().click();
  await until(() => roles(nodes.hop2.specId), (saved) => Object.keys(saved).length === 2, "replacement clip added");
  assert.equal((await pickerState("en-US")).selected, copy["en-US"].hop);
  const saved = await roles(nodes.hop2.specId);
  assert.equal(saved[created.hop1.itemId], "continuation");
  assert.equal(Object.values(saved).filter((v) => v === "reference").length, 1);
  assert.equal(saved[material.id], undefined);
  assert.equal(await page.locator(".cw-run-button").isDisabled(), false);
  await shot("continuation-after-replacement");
  checks.push("Removing the last ordinary video, reloading and adding a new video preserves the chosen continuation.");
  console.log(JSON.stringify({ passed: true, checks }));
} catch (error) {
  await shot("continuation-failure");
  throw error;
} finally {
  await browser.close();
}
