import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
async function call(path, body, method = body ? "POST" : "GET") {
  const response = await fetch(api + path, { method, headers, ...(body ? { body: JSON.stringify(body) } : {}) });
  assert.ok(response.ok, await response.clone().text());
  return response.status === 204 ? null : response.json();
}
async function until(read, accepts, label) {
  const deadline = Date.now() + 30000;
  let value;
  do {
    value = await read();
    if (accepts(value)) return value;
    await new Promise((resolve) => setTimeout(resolve, 150));
  } while (Date.now() < deadline);
  throw Error(`${label}: ${JSON.stringify(value)}`);
}
assert.equal((await call("/api/creation-test-health")).httpGenerationFixture, true);

const pika = "/models/pika/pika_h3_flex_turbo_4step_ref2va.safetensors";
const flashgen = "/models/minimax_h3_t2va_flashgen_4step_v1.0_768p_bf16.safetensors";
const scratch = await mkdtemp(join(tmpdir(), "opendirector-h3-weights-"));
const clip = join(scratch, "clip.mp4");
const made = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x48:d=0.5", "-pix_fmt", "yuv420p", clip]);
assert.equal(made.status, 0, made.stderr.toString());
const picture = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "color=c=red:s=320x320", "-frames:v", "1",
  "-f", "image2pipe", "-c:v", "png", "pipe:1"]);
assert.equal(picture.status, 0, picture.stderr.toString());
const fake = spawn(process.env.PYTHON ?? "python", ["tests/support/fake_omni_h3.py", "--video", clip, "--lora-path", pika,
  "--steps", "4", "--flow-shift", "12", "--audio-flow-shift", "3"], { stdio: ["ignore", "pipe", "inherit"] });
const [line] = await once(createInterface({ input: fake.stdout }), "line");
const omni = `http://127.0.0.1:${line.split(" ")[1]}`;
const posts = async () => (await (await fetch(`${omni}/_log`)).json()).posts;

const copy = {
  "en-US": { settings: "Settings", models: "Model connections", video: "Video model", manage: "Manage", save: "Save service",
    output: "Output settings", heading: "H3 weights (LoRA and sampling)", add: "Add adapter", name: "Adapter name",
    path: "File path on the server", fill: "Fill from file name", steps: "Steps (num_inference_steps)", flow: "Flow shift",
    audio: "Audio flow shift", partition: "Server partition (--task-type)", detected: "Detected: Pika Flex Turbo",
    warning: /dedicated server whose --task-type matches the file/, label: "MiniMax-H3 · pika-4step · 4 steps",
    saved: "Saved on this device", adapter: "Video interface", fast: "FastH3 sampling follows the service or input settings. Only an ordinary LoRA can be declared here.",
    custom: "Custom output specs (off follows the adapter preset)", seconds: "Spec 1 durations", scale: "Scale",
    family: /FastH3 loads ordinary LoRA adapters only, so saving this acceleration file is refused/,
    length: /name can have at most 200 characters/, refused: /^Saving would be refused: The request is invalid/,
    unread: /could not be read: down/, retry: "Read again",
    mismatch: "The declared partition differs from the one this file was trained for." },
  "zh-CN": { settings: "设置", models: "模型接入", video: "视频模型", manage: "管理", save: "保存服务",
    output: "输出规格", heading: "H3 权重（LoRA 与采样）", add: "添加 LoRA", name: "LoRA 名称",
    path: "服务端文件路径", fill: "按文件名填写", steps: "步数（num_inference_steps）", flow: "流偏移",
    audio: "音频流偏移", partition: "服务分区（--task-type）", detected: "识别为：Pika Flex Turbo",
    warning: /--task-type 与文件一致/, label: "MiniMax-H3 · pika-4step · 4 步", saved: "已保存到本机", adapter: "视频接口类型",
    fast: "FastH3 的采样由服务或输入设置决定，这里只能填写一个普通 LoRA。", custom: "自定义输出规格（关闭时跟随适配预设）", seconds: "规格 1 时长",
    scale: "强度", family: /这个加速 LoRA 文件无法保存/, length: /LoRA 名称最多 200 个字符/,
    refused: /^保存会被拒绝：请求字段无效/, unread: /无法读取这套权重的预设和规则：down/, retry: "重新读取",
    mismatch: "声明的分区与这个文件训练时使用的分区不同。" },
};
const browser = await launchBrowser();
const evidence = [];
try {
  for (const locale of ["en-US", "zh-CN"]) {
    const labels = copy[locale];
    const url = `${omni}/v1`;
    const [config] = await call("/api/model-configs/batch", { kind: "video", url, modelIds: ["MiniMaxAI/MiniMax-H3"], apiKey: "",
      protocol: "vllm_omni", connectionType: "self_hosted", authMode: "none", capabilityAutoCheck: false });
    const page = await browser.newPage({ locale, viewport: { width: 1500, height: 1100 } });
    const capture = async (target, name, reveal) => {
      if (!process.env.CREATION_SCREENSHOTS) return;
      await mkdir(process.env.CREATION_SCREENSHOTS, { recursive: true });
      if (reveal) await reveal.evaluate((element) => element.scrollIntoView({ block: "end" }));
      await target.screenshot({ path: join(process.env.CREATION_SCREENSHOTS, `h3-weights-${name}-${locale}.png`) });
    };
    const dialog = page.locator("dialog.cw-settings-dialog");
    page.setDefaultTimeout(15000);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => {
      const session = request.headers()["x-opendirector-session"];
      if (session) headers["X-OpenDirector-Session"] = session;
    });
    await page.addInitScript((locale) => {
      localStorage.setItem("opendirector.locale.v1", locale);
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    }, locale);
    const projectId = crypto.randomUUID(), project = `/api/creation/projects/${projectId}`;
    await call(project + "/commands", { type: "project.create", projectId, commandId: crypto.randomUUID(),
      payload: { name: `H3 weights ${locale}` } });
    await page.goto(`${base}/ai-tool/ai-canvas/${projectId}`);
    await page.getByText(labels.saved, { exact: true }).waitFor();

    const openService = async () => {
      await page.getByRole("button", { name: labels.settings, exact: true }).click();
      await page.getByRole("button", { name: labels.models, exact: true }).click();
      await page.locator(".cw-model-setup-row").filter({ hasText: labels.video }).getByRole("button").click();
      await page.locator(".cw-model-service").filter({ hasText: url }).getByRole("button", { name: labels.manage, exact: true }).click();
      await page.locator(".cw-model-row-toggle").first().click();
      await page.locator("details.cw-model-capability-card > summary").filter({ hasText: labels.output }).click();
    };
    const unavailable = (route) => route.fulfill({ status: 503, contentType: "application/json",
      body: JSON.stringify({ code: "operation_rejected", detail: "down" }) });
    await page.route("**/api/model-configs/h3-weights", unavailable);
    await openService();
    const weights = page.locator("details.cw-h3-weights");
    await weights.getByRole("alert").filter({ hasText: labels.unread }).waitFor();
    await capture(dialog, "undeclared-read-failed", weights);
    await page.unroute("**/api/model-configs/h3-weights", unavailable);
    await weights.getByRole("button", { name: labels.retry, exact: true }).click();
    await weights.locator("summary").filter({ hasText: labels.heading }).waitFor();
    assert.equal(await weights.getByLabel(labels.steps, { exact: true }).inputValue(), "");
    const partition = weights.locator("label").filter({ hasText: labels.partition }).locator("select");
    const tasks = weights.locator(".cw-h3-weights-tasks input");
    const ticks = () => tasks.evaluateAll((boxes) => boxes.map((box) => [box.checked, box.disabled]));
    await tasks.nth(0).check();
    await partition.selectOption("ref2va");
    assert.deepEqual(await ticks(), [[false, true], [false, true], [false, false]], "a partition change drops the tasks it does not serve");
    assert.equal(await weights.getByRole("alert").count(), 0);
    await capture(dialog, "partition", weights.locator(".cw-h3-weights-tasks"));
    await partition.selectOption("");
    assert.equal(await weights.evaluate((section) => section.open), true, "emptying the declaration keeps the section open");
    await weights.getByRole("button", { name: labels.add, exact: true }).click();
    await weights.getByLabel(labels.name, { exact: true }).fill("pika-4step");
    await weights.getByLabel(labels.path, { exact: true }).fill(pika);
    await weights.getByRole("button", { name: labels.fill, exact: true }).click();
    await until(() => weights.getByLabel(labels.steps, { exact: true }).inputValue(), (value) => value === "4", "filled steps");
    await weights.getByText(labels.detected, { exact: true }).waitFor();
    assert.equal(await weights.getByRole("button", { name: labels.add, exact: true }).count(), 0);
    assert.equal(await weights.getByLabel(labels.flow, { exact: true }).inputValue(), "12");
    assert.equal(await weights.getByLabel(labels.audio, { exact: true }).inputValue(), "3");
    assert.equal(await partition.inputValue(), "ref2va");
    await weights.getByText(labels.warning).waitFor();
    const save = page.getByRole("button", { name: labels.save, exact: true });
    const card = page.locator("details.cw-model-capability-card");
    const toggle = page.locator(".cw-model-row-toggle").first();
    const closeOptions = async () => {
      const options = page.locator("dialog.od-capability-dialog");
      await options.locator(".od-dialog-actions button").click();
      await options.waitFor({ state: "detached" });
    };
    const reopen = async () => {
      await toggle.click();
      await card.locator(":scope > summary").click();
      await weights.waitFor();
    };
    const retry = weights.getByRole("button", { name: labels.retry, exact: true });
    const closeDuringRead = async (start, status) => {
      let pending;
      await page.route("**/api/model-configs/h3-weights", (route) => { pending = route; }, { times: 1 });
      await start();
      const route = await until(() => pending, Boolean, "rechecking a failed declaration");
      const late = page.waitForResponse((response) => response.request() === route.request());
      try {
        await closeOptions();
        await card.waitFor({ state: "detached" });
        assert.equal(await save.isEnabled(), false, "closing during revalidation keeps the previous error");
      } finally {
        await route.continue();
      }
      assert.equal((await late).status(), status);
      assert.equal(await save.isEnabled(), false, "a late read cannot validate a hidden draft");
    };
    const custom = card.getByLabel(labels.custom, { exact: true });
    const seconds = card.getByLabel(labels.seconds, { exact: true });
    const capabilityAlert = card.locator(":scope > fieldset > p[role=alert]");
    const steps = weights.getByLabel(labels.steps, { exact: true });
    const name = weights.getByLabel(labels.name, { exact: true });
    const alert = () => weights.getByRole("alert").innerText().catch(() => "");
    await name.fill("n".repeat(201));
    await weights.getByRole("alert").filter({ hasText: labels.length }).waitFor();
    await until(() => save.isEnabled(), (enabled) => !enabled, "a name too long for the declaration blocks the save");
    await capture(dialog, "length", weights.getByRole("alert"));
    await name.fill("pika\t4step");
    await until(alert, (text) => labels.refused.test(text), "the preset read refuses the name");
    await weights.getByText(labels.detected, { exact: true }).waitFor();
    assert.equal(await save.isEnabled(), false, "a refused read keeps the save blocked");
    await capture(dialog, "refused", weights.getByRole("alert"));
    await closeOptions();
    await weights.waitFor({ state: "detached" });
    assert.equal(await save.isEnabled(), false, "hiding a refused declaration cannot enable saving");
    await closeDuringRead(reopen, 422);
    const rules = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/h3-weights")
      && response.request().postDataJSON().videoWeights === null);
    await reopen();
    assert.equal((await rules).status(), 200);
    assert.equal(await name.inputValue(), "pika\t4step", "reopening preserves the rejected input for correction");
    await weights.getByRole("alert").filter({ hasText: labels.refused }).waitFor();
    assert.equal(await save.isEnabled(), false, "reading the profile alone cannot clear the refusal");
    await capture(dialog, "refused-reopened", weights.getByRole("alert"));
    await name.fill("pika-4step");
    await weights.getByRole("alert").waitFor({ state: "detached" });
    await weights.getByText(labels.detected, { exact: true }).waitFor();
    await until(() => save.isEnabled(), Boolean, "the read accepts the name again");
    await page.route("**/api/model-configs/h3-weights", unavailable);
    await steps.fill("8");
    await weights.getByRole("alert").filter({ hasText: labels.unread }).waitFor();
    await weights.getByText(labels.warning).waitFor();
    assert.equal(await save.isEnabled(), true, "an unavailable read does not block the save");
    await capture(dialog, "unavailable", weights.getByRole("alert"));
    await page.unroute("**/api/model-configs/h3-weights", unavailable);
    await steps.fill("4");
    await weights.getByRole("alert").waitFor({ state: "detached" });
    await steps.fill("4.5");
    await weights.getByRole("alert").waitFor();
    await until(() => save.isEnabled(), (enabled) => !enabled, "invalid steps block the save");
    await custom.check();
    assert.equal(await save.isEnabled(), false, "a valid capabilities edit kept the weights error");
    const durations = await seconds.inputValue();
    await seconds.fill("x");
    await capabilityAlert.waitFor();
    await steps.fill("4");
    await weights.getByRole("alert").waitFor({ state: "detached" });
    assert.equal(await save.isEnabled(), false, "a valid weights edit kept the capabilities error");
    await seconds.fill(durations);
    await capabilityAlert.waitFor({ state: "detached" });
    await custom.uncheck();
    await until(() => save.isEnabled(), Boolean, "both editors valid");
    const layout = await weights.evaluate((section) => {
      const body = section.closest(".cw-model-option-details");
      const panel = section.closest(".od-capability-dialog");
      const box = section.getBoundingClientRect(), frame = body.getBoundingClientRect();
      const done = panel.querySelector(".od-dialog-actions button").getBoundingClientRect();
      return { fits: box.left >= frame.left - 1 && box.right <= frame.right + 1,
        reachable: body.scrollWidth <= body.clientWidth + 1 && done.bottom <= innerHeight && done.top >= frame.bottom - 1 };
    });
    assert.deepEqual(layout, { fits: true, reachable: true });
    await capture(weights, "settings");
    await closeOptions();
    await save.click();
    const declared = { partition: "ref2va", lora: [{ name: "pika-4step", path: pika, scale: 1 }],
      numInferenceSteps: 4, flowShift: 12, audioFlowShift: 3 };
    const saved = await until(() => call("/api/model-configs"), (list) =>
      list.find((item) => item.id === config.id)?.videoWeights, "saved weights");
    assert.deepEqual(saved.find((item) => item.id === config.id).videoWeights, declared);
    assert.deepEqual(saved.find((item) => item.id === config.id).inputRules.videoModes, ["reference", "continuation"]);
    await page.keyboard.press("Escape");
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await page.route("**/api/model-configs/h3-weights", unavailable);
    await openService();
    await weights.getByRole("alert").filter({ hasText: labels.unread }).waitFor();
    assert.equal(await save.isEnabled(), false, "retry an unresolved saved declaration even on the first read");
    await capture(dialog, "first-read-failed", weights);
    await page.unroute("**/api/model-configs/h3-weights", unavailable);
    await closeDuringRead(() => retry.click(), 200);
    await reopen();
    await until(() => weights.getByLabel(labels.steps, { exact: true }).inputValue(), (value) => value === "4", "reopened steps");
    assert.equal(await weights.getByLabel(labels.path, { exact: true }).inputValue(), pika);
    assert.equal(await partition.inputValue(), "ref2va");
    assert.deepEqual(await tasks.evaluateAll((boxes) => boxes.map((box) => box.disabled)),
      [true, true, false], "the ref2va partition offers only its own task");
    const holdFill = async () => {
      let pending;
      await page.route("**/api/model-configs/h3-weights", (route) => { pending = route; }, { times: 1 });
      await weights.getByRole("button", { name: labels.fill, exact: true }).click();
      return until(() => pending, Boolean, "pending preset fill");
    };
    const editedRead = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/h3-weights")
      && response.request().postDataJSON().videoWeights?.numInferenceSteps === 6);
    await steps.fill("6");
    await editedRead;
    const collapsed = await holdFill();
    try {
      await closeOptions();
      await weights.waitFor({ state: "detached" });
      assert.equal(await save.isEnabled(), true, "closing the row releases a cancelled fill");
    } finally {
      await collapsed.continue();
    }
    await reopen();
    assert.equal(await steps.inputValue(), "6", "the cancelled fill cannot overwrite the last valid draft");
    const held = await holdFill();
    try {
      await until(() => steps.isDisabled(), Boolean, "preset fields are locked for the pending request");
      assert.equal(await save.isEnabled(), false, "the form cannot save an earlier draft while a preset is being applied");
    } finally {
      await held.continue();
    }
    await until(() => save.isEnabled(), Boolean, "saving resumes once the preset has been applied");
    await tasks.nth(2).check();
    await weights.getByLabel(labels.steps, { exact: true }).fill("8");
    await weights.getByRole("button", { name: labels.fill, exact: true }).click();
    await until(() => weights.getByLabel(labels.steps, { exact: true }).inputValue(), (value) => value === "4", "refilled steps");
    assert.deepEqual(await tasks.evaluateAll((boxes) => boxes.map((box) => box.checked)), [false, false, true],
      "a prefill for the same partition keeps the task the user ticked");
    await capture(weights, "reopened");
    await weights.getByLabel(labels.path, { exact: true }).fill(flashgen);
    await steps.fill("8");
    await weights.getByRole("button", { name: labels.fill, exact: true }).click();
    await until(() => steps.inputValue(), (value) => value === "4", "FlashGen steps");
    await weights.getByText(labels.mismatch, { exact: true }).waitFor();
    assert.deepEqual(await ticks(), [[false, true], [false, true], [true, false]], "a fill on Ref2VA ticks no task outside it");
    assert.equal(await weights.getByRole("alert").count(), 0);
    assert.equal(await save.isEnabled(), true);
    await capture(dialog, "flashgen-ref2va", weights.locator(".cw-h3-weights-warnings"));
    await closeOptions();
    await page.keyboard.press("Escape");

    await page.getByLabel(locale === "en-US" ? "Choose local asset files" : "选择本地素材文件", { exact: true })
      .setInputFiles({ name: "subject.png", mimeType: "image/png", buffer: picture.stdout });
    const uploaded = await until(() => call(project), (s) => s.canvasItems.length === 1, "uploaded image");
    const target = await page.evaluate(async ({ projectId, configId, sourceId }) => {
      const { creationClient } = await import("/src/backend/creationClient.ts");
      const client = creationClient(projectId);
      await client.refresh();
      const specId = crypto.randomUUID(), itemId = crypto.randomUUID();
      const receipt = await client.command("canvas.createGeneration", {
        spec: { id: specId, projectId, kind: "video", purpose: "generation", modelConfigId: configId,
          prompt: "The subject turns to the camera", parameters: { videoMode: "reference", durationSeconds: 5 } },
        item: { id: itemId, projectId, kind: "video", position: { x: 420, y: 0 }, binding: { role: "generation", objectRef: { id: specId } } },
        references: [{ id: crypto.randomUUID(), projectId, targetSpecId: specId, role: "reference", order: 0,
          binding: "follow_current", source: { id: sourceId } }],
      });
      if (receipt.status !== "applied") throw Error(JSON.stringify(receipt));
      return { specId, itemId };
    }, { projectId, configId: config.id, sourceId: uploaded.canvasItems[0].id });
    const composer = page.locator(".cw-generation-composer");
    await page.locator(".cw-workspace").focus();
    await page.keyboard.press("Shift+1");
    await page.locator(`.react-flow__node[data-id="${target.itemId}"]`).click();
    await composer.waitFor();
    await composer.getByText(labels.label).first().waitFor();
    const before = (await posts()).length;
    await composer.locator("button.cw-run-button").click();
    const done = await until(() => call(project), (s) => s.jobs.some((job) => job.inputSnapshot.spec.id === target.specId
      && ["succeeded", "failed"].includes(job.status)), "weighted job");
    const job = done.jobs.find((item) => item.inputSnapshot.spec.id === target.specId);
    assert.equal(job.status, "succeeded", JSON.stringify(job.errorDetails));
    const sent = (await posts()).slice(before);
    assert.equal(sent.length, 1);
    const { fields } = sent[0];
    assert.deepEqual(JSON.parse(fields.lora), { name: "pika-4step", path: pika, scale: 1 });
    assert.equal(fields.num_inference_steps, "4");
    assert.equal(fields.flow_shift, "12.0");
    assert.deepEqual(JSON.parse(fields.extra_params), { task: "ref2va", audio_flow_shift: 3 });
    assert.deepEqual(job.adapterParameters.h3Weights, { id: job.adapterParameters.h3Weights.id, ...declared });
    assert.equal(job.execution.numInferenceSteps, 4);
    await page.locator(`.react-flow__node[data-id="${target.itemId}"] video.cw-video-preview`).waitFor();
    await capture(page, "run");
    await openService();
    await page.locator("details.cw-h3-weights").waitFor();
    const delayed = await holdFill();
    await page.getByRole("combobox", { name: labels.adapter, exact: true }).selectOption("fasth3");
    await weights.getByText(labels.fast, { exact: true }).waitFor();
    const stale = page.waitForResponse((response) => response.request() === delayed.request());
    await delayed.continue();
    await (await stale).finished();
    const family = page.locator("details.cw-h3-weights").getByText(labels.family);
    await family.waitFor();
    assert.equal(await steps.count(), 0, "a late native preset cannot reopen FastH3 sampling fields");
    await page.locator("details.cw-h3-weights").getByLabel(labels.path, { exact: true }).fill("/models/ink_style.safetensors");
    await family.waitFor({ state: "detached" });
    await closeOptions();
    await page.getByRole("button", { name: labels.save, exact: true }).click();
    const fast = await until(() => call("/api/model-configs"), (list) =>
      list.find((item) => item.id === config.id)?.videoAdapter === "fasth3", "FastH3 adapter");
    assert.deepEqual(fast.find((item) => item.id === config.id).videoWeights,
      { lora: [{ name: "pika-4step", path: "/models/ink_style.safetensors", scale: 1 }] });
    await page.keyboard.press("Escape");
    await openService();
    const adapter = page.getByRole("combobox", { name: labels.adapter, exact: true });
    await weights.waitFor();
    await page.route("**/api/model-configs/h3-weights", unavailable);
    await adapter.selectOption("minimax_h3");
    await weights.getByRole("alert").filter({ hasText: labels.unread }).waitFor();
    assert.equal(await weights.getByText(labels.fast, { exact: true }).count(), 0, "a failed read cannot show the previous adapter");
    assert.equal(await save.isEnabled(), false, "retry the adapter change before saving the previous declaration");
    await page.unroute("**/api/model-configs/h3-weights", unavailable);
    await weights.getByRole("button", { name: labels.retry, exact: true }).click();
    await weights.getByLabel(labels.steps, { exact: true }).fill("4.5");
    await weights.getByRole("alert").waitFor();
    const editedPath = "/models/new_ink.safetensors";
    await weights.getByLabel(labels.path, { exact: true }).fill(editedPath);
    await weights.getByLabel(labels.scale, { exact: true }).fill("-1");
    await adapter.selectOption("fasth3");
    await weights.getByText(labels.fast, { exact: true }).waitFor();
    assert.equal(await weights.getByLabel(labels.path, { exact: true }).inputValue(), editedPath);
    assert.equal(await weights.getByLabel(labels.scale, { exact: true }).inputValue(), "-1");
    assert.equal(await save.isEnabled(), false);
    await weights.getByRole("alert").waitFor();
    await weights.getByLabel(labels.scale, { exact: true }).fill("2");
    await until(() => save.isEnabled(), Boolean, "a field FastH3 hides keeps no error");
    assert.equal(await weights.getByRole("alert").count(), 0);
    await closeOptions();
    await save.click();
    const edited = await until(() => call("/api/model-configs"), (list) =>
      list.find((item) => item.id === config.id)?.videoWeights?.lora?.[0]?.path === editedPath, "saved adapter edits");
    assert.deepEqual(edited.find((item) => item.id === config.id).videoWeights,
      { lora: [{ name: "pika-4step", path: editedPath, scale: 2 }] });
    await page.keyboard.press("Escape");
    await openService();
    await page.locator("details.cw-h3-weights").waitFor();
    assert.equal(await weights.getByLabel(labels.path, { exact: true }).inputValue(), editedPath);
    assert.equal(await weights.getByLabel(labels.scale, { exact: true }).inputValue(), "2");
    await page.route("**/api/model-configs/h3-weights", unavailable);
    const failedRead = page.waitForResponse((response) =>
      response.url().endsWith("/api/model-configs/h3-weights") && response.status() === 503);
    await page.getByRole("combobox", { name: labels.adapter, exact: true }).selectOption("standard");
    await failedRead;
    await page.locator("details.cw-h3-weights").waitFor({ state: "detached" });
    await page.unroute("**/api/model-configs/h3-weights", unavailable);
    await closeOptions();
    await page.getByRole("button", { name: labels.save, exact: true }).click();
    const cleared = await until(() => call("/api/model-configs"), (list) =>
      list.find((item) => item.id === config.id)?.videoAdapter === "standard", "adapter change");
    assert.equal("videoWeights" in cleared.find((item) => item.id === config.id), false);
    await page.keyboard.press("Escape");
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await openService();
    assert.equal(await adapter.inputValue(), "standard");
    await adapter.selectOption("minimax_h3");
    await weights.waitFor();
    if (!await weights.evaluate((element) => element.open)) await weights.locator("summary").click();
    await steps.fill("6");
    await page.route("**/api/model-configs/h3-weights", unavailable);
    await adapter.selectOption("auto");
    await weights.getByRole("alert").filter({ hasText: labels.unread }).waitFor();
    assert.equal(await save.isEnabled(), false, "the saved standard profile cannot override an unsaved H3 declaration");
    await page.unroute("**/api/model-configs/h3-weights", unavailable);
    await retry.click();
    assert.equal(await steps.inputValue(), "6");
    await until(() => save.isEnabled(), Boolean, "auto detected H3 after retry");
    await closeOptions();
    await page.keyboard.press("Escape");
    const fixed = { partition: "ref2va", tasks: ["ref2va"], numInferenceSteps: 6, flowShift: 12, audioFlowShift: 3 };
    const rows = await call("/api/model-configs/batch", {
      kind: "video", url, configId: config.id, modelIds: [config.modelId, "sample-a", "sample-b", "sample-c", "sample-d"],
      connectionType: "self_hosted", protocol: "vllm_omni", authMode: "none", apiKey: "", capabilityAutoCheck: false,
      modelOptions: { [config.modelId]: { videoAdapter: "minimax_h3", videoWeights: fixed } },
    });
    assert.equal(rows[0].id, config.id);
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    let loading;
    await page.route("**/api/model-configs/h3-weights", (route) => { loading = route; }, { times: 1 });
    await openService();
    const lookup = await until(() => loading, Boolean, "initial lookup for a saved declaration");
    const search = page.locator(".cw-model-search input");
    try {
      assert.equal(await save.isEnabled(), false);
      await closeOptions();
      await search.fill("sample-a");
      await toggle.waitFor();
      assert.equal(await save.isEnabled(), true, "filtering out a pending row releases only its loading state");
    } finally {
      await lookup.continue();
    }
    await search.fill("");
    await reopen();
    assert.equal(await steps.inputValue(), "6");
    for (const hide of ["collapse", "filter"]) {
      await steps.fill("6.5");
      await weights.getByRole("alert").waitFor();
      assert.equal(await save.isEnabled(), false);
      await closeOptions();
      if (hide === "filter") await search.fill("sample-a");
      await card.waitFor({ state: "detached" });
      assert.equal(await save.isEnabled(), false);
      assert.ok((await dialog.locator(".cw-model-save-status").innerText()).includes(config.modelId));
      if (hide === "filter") await search.fill("");
      await reopen();
      await steps.waitFor();
      assert.equal(await steps.inputValue(), "6.5", hide + " must keep the invalid text");
      assert.equal(await save.isEnabled(), false);
      await weights.getByRole("alert").waitFor();
      await capture(dialog, "invalid-" + hide, steps);
      await steps.fill("6");
      await until(() => save.isEnabled(), Boolean, "correcting the restored draft unlocks Save");
    }
    await closeOptions();
    const [corrected] = await Promise.all([
      page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch")
        && response.request().method() === "POST"),
      save.click(),
    ]);
    assert.ok(corrected.ok(), await corrected.text());
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await openService();
    await steps.waitFor();
    assert.equal(await steps.inputValue(), "6");
    const reloaded = (await call("/api/model-configs")).find((row) => row.id === config.id);
    assert.deepEqual(reloaded.videoWeights, fixed);
    await custom.check();
    await seconds.fill("x");
    await capabilityAlert.waitFor();
    const withError = await holdFill();
    try {
      await closeOptions();
      await weights.waitFor({ state: "detached" });
      assert.equal(await save.isEnabled(), false, "clearing a pending fill preserves the output editor error");
    } finally {
      await withError.continue();
    }
    await reopen();
    await steps.waitFor();
    assert.equal(await custom.isChecked(), true);
    assert.equal(await seconds.inputValue(), "x", "the output editor also retains invalid text");
    await capabilityAlert.waitFor();
    assert.equal(await save.isEnabled(), false, "a weight lookup cannot discard an output error on reopen");
    await seconds.fill(durations);
    await until(() => save.isEnabled(), Boolean, "the output correction enables Save");
    await closeOptions();
    await search.fill("sample-a");
    await card.waitFor({ state: "detached" });
    await search.fill("");
    await reopen();
    await steps.waitFor();
    assert.equal(await custom.isChecked(), true);
    assert.equal(await seconds.inputValue(), durations, "filtering keeps the valid unsaved output draft");
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await openService();
    await steps.waitFor();
    let readSwitch;
    await page.route("**/api/model-configs/h3-weights", (route) => { readSwitch = route; }, { times: 1 });
    const fastAdapter = locale === "en-US" ? "fasth3" : "h3";
    await adapter.selectOption(fastAdapter);
    const pendingSwitch = await until(() => readSwitch, Boolean, "FastH3 lookup");
    try {
      await closeOptions();
      if (locale === "zh-CN") await search.fill("sample-a");
      await card.waitFor({ state: "detached" });
      assert.equal(await save.isEnabled(), true);
      const [savedSwitch] = await Promise.all([
        page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch")
          && response.request().method() === "POST"),
        save.click(),
      ]);
      assert.equal(savedSwitch.request().postDataJSON().modelOptions[config.modelId].videoWeights, null,
        "switching to FastH3 must clear sampling before its preset resolves");
      assert.ok(savedSwitch.ok(), await savedSwitch.text());
    } finally {
      await pendingSwitch.continue();
    }
    const switched = (await call("/api/model-configs")).find((item) => item.id === config.id);
    assert.equal(switched.videoAdapter, fastAdapter);
    assert.equal("videoWeights" in switched, false);
    assert.deepEqual(errors, []);
    evidence.push({ locale, config: config.id, job: job.id, lora: fields.lora, steps: fields.num_inference_steps,
      flowShift: fields.flow_shift, extra: fields.extra_params });
    for (const row of rows) await call(`/api/model-configs/${row.id}`, null, "DELETE");

    const modelId = config.modelId;
    const inputs = { interface: "h3", source: "manual", sampling: "default", modes: ["image", "continuation"] };
    const shared = await call("/api/model-configs/connections", {
      url, connectionType: "self_hosted", authMode: "none", apiKey: "",
      entries: [
        { kind: "agent", protocol: "openai", modelIds: [modelId], modelOptions: { [modelId]: { inputModalities: ["text", "image"] } } },
        { kind: "video", protocol: "vllm_omni", modelIds: [modelId],
          modelOptions: { [modelId]: { videoAdapter: "minimax_h3", videoInputs: inputs, videoWeights: fixed } } },
      ],
    });
    const peers = (await call("/api/model-configs")).filter((row) => row.providerId === shared.providerId);
    assert.deepEqual(peers.map((row) => row.kind), ["agent", "video"]);
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await page.route("**/api/model-configs/h3-weights", unavailable, { times: 1 });
    const firstRead = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/h3-weights")
      && response.status() === 503);
    await openService();
    const request = (await firstRead).request().postDataJSON();
    assert.deepEqual(request.videoWeights, fixed, "the same model ID in the agent row cannot shadow the video declaration");
    await retry.waitFor();
    assert.equal(await save.isEnabled(), false);
    await retry.click();
    assert.equal(await steps.inputValue(), "6");
    await closeOptions();
    const [videoSave] = await Promise.all([
      page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch") && response.request().method() === "POST"),
      save.click(),
    ]);
    assert.ok(videoSave.ok(), await videoSave.text());
    const after = await call("/api/model-configs");
    assert.deepEqual(videoSave.request().postDataJSON().modelOptions[modelId].videoInputs, inputs);
    const video = after.find((row) => row.id === peers[1].id);
    assert.deepEqual(video.videoWeights, fixed);
    assert.deepEqual(video.inputRules.videoInputs, inputs);
    assert.deepEqual(after.find((row) => row.id === peers[0].id).inputModalities, ["text", "image"]);
    assert.deepEqual(errors, []);
    const addManual = async (id) => {
      await dialog.locator(".cw-model-picker-actions button[aria-expanded]").click();
      const field = dialog.locator(".cw-model-manual input");
      await field.fill(id);
      await field.press("Enter");
    };
    const showWeights = async (row) => {
      await row.locator(".cw-model-row-toggle").click();
      await row.locator("details.cw-model-capability-card > summary").click();
      const section = row.locator("details.cw-h3-weights");
      await section.waitFor();
      if (!await section.evaluate((el) => el.open)) await section.locator("summary").click();
    };
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await openService();
    await steps.waitFor();
    await closeOptions();
    const alias = "new-video-alias";
    await addManual(alias);
    const aliasRow = dialog.locator(".cw-model-option").filter({ hasText: alias });
    await showWeights(aliasRow);
    assert.equal(await aliasRow.getByRole("combobox", { name: labels.adapter, exact: true }).inputValue(), "minimax_h3");
    await aliasRow.getByLabel(labels.steps, { exact: true }).fill("6");
    await closeOptions();
    const [aliasSave] = await Promise.all([
      page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch") && response.request().method() === "POST"),
      save.click(),
    ]);
    assert.equal(aliasSave.request().postDataJSON().modelOptions[alias].videoAdapter, "minimax_h3");
    assert.ok(aliasSave.ok(), await aliasSave.text());
    const withAlias = (await call("/api/model-configs")).filter((row) => row.providerId === shared.providerId);
    const added = withAlias.find((row) => row.modelId === alias);
    assert.equal(added.videoAdapter, "minimax_h3");
    assert.equal(added.videoWeights.numInferenceSteps, 6);
    assert.deepEqual(withAlias.find((row) => row.id === peers[1].id).videoWeights, fixed);
    for (const row of withAlias) await call(`/api/model-configs/${row.id}`, null, "DELETE");

    const [original] = await call("/api/model-configs/batch", {
      kind: "video", url, modelIds: [modelId], connectionType: "self_hosted", protocol: "vllm_omni",
      authMode: "none", apiKey: "", capabilityAutoCheck: false,
      modelOptions: { [modelId]: { videoAdapter: "minimax_h3", videoWeights: fixed, videoInputs: inputs,
        videoCapabilities: { outputs: [{ resolution: "480P", width: 832, height: 480, durations: [4, 5] }],
          defaultResolution: "480P", defaultDuration: 4, dimensionStep: 32 } } },
    });
    assert.ok(original.videoCapabilities);
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await openService();
    assert.equal(await steps.inputValue(), "6");
    assert.equal(await custom.isChecked(), true);
    await closeOptions();
    await addManual(alias);
    await dialog.locator(".cw-model-option").filter({ hasText: modelId })
      .locator(':scope > label > input[type="checkbox"]').uncheck();
    await aliasRow.locator(".cw-model-row-toggle").click();
    await aliasRow.locator("details.cw-model-capability-card > summary").click();
    if (locale === "en-US") {
      await weights.waitFor();
      if (!await weights.evaluate((el) => el.open)) await weights.locator("summary").click();
      assert.equal(await steps.inputValue(), "");
      assert.equal(await custom.isChecked(), false);
    } else {
      await adapter.selectOption("standard");
    }
    await closeOptions();
    const [replacementSave] = await Promise.all([
      page.waitForResponse((response) => response.url().endsWith("/api/model-configs/batch") && response.request().method() === "POST"),
      save.click(),
    ]);
    assert.ok(replacementSave.ok(), await replacementSave.text());
    const replacement = (await call("/api/model-configs")).find((row) => row.id === original.id);
    assert.equal(replacement.modelId, alias);
    assert.equal(replacement.videoWeights ?? null, null);
    assert.equal(replacement.videoCapabilities ?? null, null);
    const picked = replacementSave.request().postDataJSON().modelOptions[alias];
    assert.equal(picked.videoWeights, null);
    assert.equal(picked.videoCapabilities, null);
    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    await openService();
    assert.equal(await custom.isChecked(), false);
    if (locale === "en-US") {
      await weights.waitFor();
      if (!await weights.evaluate((el) => el.open)) await weights.locator("summary").click();
      assert.equal(await steps.inputValue(), "");
      assert.ok(replacement.inputRules.videoModes.includes("first_frame"));
    } else {
      assert.equal(await adapter.inputValue(), "standard");
    }
    await closeOptions();
    assert.deepEqual(errors, []);
    await call(`/api/model-configs/${original.id}`, null, "DELETE");

    const [anchor] = await call("/api/model-configs/batch", {
      kind: "video", url, modelIds: ["existing-ref"], connectionType: "self_hosted", protocol: "vllm_omni",
      authMode: "none", apiKey: "", capabilityAutoCheck: false,
      modelOptions: { "existing-ref": { videoAdapter: "minimax_h3", videoWeights: fixed } },
    });

    await page.reload();
    await page.getByText(labels.saved, { exact: true }).waitFor();
    const zh = locale === "zh-CN";
    const button = (name) => dialog.getByRole("button", { name, exact: true });
    await page.getByRole("button", { name: labels.settings, exact: true }).click();
    await button(labels.models).click();
    await dialog.locator(".cw-model-setup-row").filter({ hasText: labels.video }).getByRole("button").first().click();
    const addTitle = zh ? "添加服务" : "Add service";
    if (!await dialog.getByRole("form", { name: addTitle, exact: true }).isVisible()) await button(addTitle).first().click();
    await dialog.getByLabel(zh ? "服务地址（Base URL）" : "Service URL (Base URL)").fill(url);
    await dialog.getByRole("checkbox", { name: zh ? "无需密钥" : "No key required" }).check();
    const other = button(zh ? "同时配置其他模态" : "Configure other modalities too");
    assert.equal(await other.isEnabled(), true, "a connection can start without selected models");
    await addManual(modelId);
    await showWeights(dialog.locator(".cw-model-option").filter({ hasText: modelId }));
    const six = page.waitForResponse((response) => response.url().endsWith("/api/model-configs/h3-weights")
      && response.request().postDataJSON().videoWeights?.numInferenceSteps === 6);
    await steps.fill("6");
    await six;
    const filling = await holdFill();
    try {
      assert.equal(await other.isEnabled(), false, "a pending preset also blocks the multi-modal form");
    } finally {
      await filling.continue();
    }
    await until(() => other.isEnabled(), Boolean, "handoff after fill");
    await steps.fill("6.5");
    await weights.getByRole("alert").waitFor();
    await weights.getByLabel(labels.flow, { exact: true }).fill("12");
    await closeOptions();
    assert.equal(await save.isEnabled(), false);
    assert.equal(await other.isEnabled(), false, "another form cannot submit the last valid weights");
    await reopen();
    assert.equal(await steps.inputValue(), "6.5");
    await steps.fill("6");
    await custom.check();
    await seconds.fill("x");
    await capabilityAlert.waitFor();
    assert.equal(await other.isEnabled(), false, "invalid output specifications also block the handoff");
    await custom.uncheck();
    await partition.selectOption("fl2va");
    await closeOptions();
    await other.click();
    const multi = dialog.getByRole("form", { name: zh ? "添加连接" : "Add a connection", exact: true });
    const retryConnection = button(zh ? "重试失败的模态" : "Retry failed modalities");
    const submitConnection = async (action) => {
      const [response] = await Promise.all([
        page.waitForResponse((item) => item.url().endsWith("/api/model-configs/connections") && item.request().method() === "POST"),
        action.click(),
      ]);
      return { status: response.status(), body: response.request().postDataJSON(), receipt: await response.json() };
    };
    const backToVideo = async () => {
      await button(zh ? "返回添加服务" : "Back to the service form").click();
      await showWeights(dialog.locator(".cw-model-option").filter({ hasText: modelId }));
    };
    if (zh) {
      const agent = multi.getByRole("region", { name: "对话 Agent", exact: true });
      await multi.getByRole("checkbox", { name: "对话 Agent", exact: true }).check();
      await agent.getByRole("button", { name: "手动添加", exact: true }).click();
      await agent.locator(".cw-model-manual input").fill("test-chat");
      await agent.getByRole("button", { name: "添加", exact: true }).click();
    }
    const rejected = await submitConnection(button(zh ? "保存连接" : "Save connection"));
    const entry = rejected.body.entries.find((item) => item.kind === "video");
    assert.deepEqual(entry.modelOptions[modelId].videoWeights, { partition: "fl2va", numInferenceSteps: 6, flowShift: 12 });
    assert.equal(rejected.status, zh ? 200 : 400);
    const refusals = zh ? rejected.receipt.rejected : rejected.receipt.details.rejected;
    assert.equal(refusals[0].code, "h3_partition_conflict");
    await retryConnection.waitFor();
    await backToVideo();
    await partition.selectOption("ref2va");
    await closeOptions();
    await other.click();
    let committed;
    await page.route("**/api/model-configs/connections", async (route) => {
      const real = await route.fetch();
      committed = await real.json();
      await route.fulfill({ status: 503, json: { detail: "Response lost" } });
    }, { times: 1 });
    const lost = await submitConnection(retryConnection);
    const correctedWeights = { partition: "ref2va", numInferenceSteps: 6, flowShift: 12 };
    assert.deepEqual(lost.body.entries.map((item) => item.kind), ["video"]);
    assert.deepEqual(lost.body.entries[0].modelOptions[modelId].videoWeights, correctedWeights);
    assert.equal(lost.status, 503);
    assert.ok(committed.providerId);
    if (zh) assert.equal(committed.providerId, rejected.receipt.providerId);
    await backToVideo();
    if (zh) {
      await weights.getByLabel(labels.audio, { exact: true }).fill("3");
      correctedWeights.audioFlowShift = 3;
    }
    await closeOptions();
    await other.click();
    const recovered = await submitConnection(retryConnection);
    assert.equal(recovered.status, 200);
    assert.equal(recovered.receipt.providerId, committed.providerId);
    if (zh) assert.notEqual(recovered.body.requestId, lost.body.requestId);
    else assert.equal(recovered.body.requestId, lost.body.requestId);
    const all = await call("/api/model-configs");
    const linked = all.filter((row) => row.providerId === committed.providerId);
    assert.deepEqual(all.find((row) => row.id === anchor.id).videoWeights, fixed);
    const matches = all.filter((row) => row.url === url && row.kind === "video" && row.modelId === modelId);
    assert.equal(matches.length, 1);
    assert.equal(matches[0].providerId, committed.providerId);
    assert.deepEqual(matches[0].videoWeights, correctedWeights);
    if (zh) assert.equal(linked.find((row) => row.kind === "agent").id, rejected.receipt.saved[0].id);
    await call(`/api/model-configs/${anchor.id}`, null, "DELETE");
    assert.deepEqual(errors, []);
    await page.close();
    for (const row of linked) await call(`/api/model-configs/${row.id}`, null, "DELETE");
  }
  if (process.env.CREATION_SCREENSHOTS)
    await writeFile(join(process.env.CREATION_SCREENSHOTS, "h3-weights.json"), JSON.stringify(evidence, null, 2));
  console.log(JSON.stringify(evidence));
} finally {
  await browser.close();
  fake.kill();
  await rm(scratch, { recursive: true, force: true });
}
