import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { execFile, spawnSync } from "node:child_process";
import { launchBrowser } from "./engine.mjs";

const web = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
async function call(path, payload, method = payload ? "POST" : "GET") {
  const response = await fetch(api + path, {
    method, headers: { "X-OpenDirector-Request": "1", "Content-Type": "application/json" },
    ...(payload ? { body: JSON.stringify(payload) } : {}),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.status === 204 ? null : response.json();
}
async function until(read, matches) {
  const deadline = Date.now() + 45000;
  let value;
  do {
    value = await read();
    if (matches(value)) return value;
    await new Promise(resolve => setTimeout(resolve, 100));
  } while (Date.now() < deadline);
  throw Error("Timed out waiting for project state: " + JSON.stringify(value.jobs?.map(j => [j.status, j.errorDetails])));
}
assert.ok((await call("/api/creation-test-health")).httpGenerationFixture);
const picture = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=1024x1024",
  "-frames:v", "1", "-threads", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"]);
assert.equal(picture.status, 0);
const posts = [];
const transcriptions = [];
const service = createServer(async (req, res) => {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  if (req.url === "/v1/audio/transcriptions") {
    const body = await new Request("http://localhost/", {
      method: "POST", headers: { "content-type": req.headers["content-type"] }, body: Buffer.concat(chunks),
    }).formData();
    transcriptions.push(body.get("model"));
    res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ text: "Hello there." }));
    return;
  }
  if (req.url !== "/v1/images/generations") { res.writeHead(404).end(); return; }
  posts.push(JSON.parse(Buffer.concat(chunks)));
  res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ data: [{ b64_json: picture.stdout.toString("base64") }] }));
});
service.listen(0, "127.0.0.1");
await once(service, "listening");
const browser = await launchBrowser();
let model, translator, video;
async function checkTranscription(page, locale, evidence) {
  const en = locale === "en-US", pid = crypto.randomUUID(), path = `/api/creation/projects/${pid}`;
  const services = [];
  try {
    for (const [modelId, rate] of [["OpenMOSS-Team/MOSS-Transcribe-Diarize", "0"], ["Qwen/Qwen3-ASR-0.6B", "0.40"]]) {
      const config = await call("/api/model-configs", {kind: "audio", modelId, url: `http://127.0.0.1:${service.address().port}/v1`,
        authMode: "none", connectionType: "self_hosted", protocol: "vllm_omni_asr", capabilityAutoCheck: false});
      services.push(config);
      await call(`/api/model-configs/${config.id}/price`, {unit: "request", rate, currency: "USD"}, "PUT");
    }
    const [free, selected] = services;
    const audio = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "1", "-f", "wav", "pipe:1"]);
    assert.equal(audio.status, 0);
    await call(path + "/commands", {type: "project.create", commandId: crypto.randomUUID(), projectId: pid,
      payload: {name: "Transcription " + pid.slice(0, 8)}});
    await page.addInitScript(value => {
      localStorage.setItem("opendirector.locale.v1", value);
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    }, locale);
    await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
    await page.getByLabel(en ? "Choose local asset files" : "选择本地素材文件", {exact: true})
      .setInputFiles({name: "speech.wav", mimeType: "audio/wav", buffer: audio.stdout});
    const source = await until(() => call(path), s => s.canvasItems.length === 1);
    await page.locator(`.react-flow__node[data-id="${source.canvasItems[0].id}"]`).click();
    await page.getByRole("button", {name: en ? "Audio tools" : "音频工具", exact: true}).click();
    await page.getByRole("menuitem", {name: en ? "Transcribe speech" : "语音转录", exact: true}).click();
    const panel = page.locator(".cw-node-task-panel");
    const estimate = page.locator(".cw-node-action-dock .cw-spend-estimate summary");
    await panel.locator("select").selectOption(free.id);
    await estimate.filter({hasText: "0.00"}).waitFor({timeout: 10000});
    const quote = page.waitForResponse(r => r.url().endsWith(path + "/tool-tasks/quote") &&
      r.request().postDataJSON().parameters.transcriptionModelConfigId === selected.id);
    await panel.locator("select").selectOption(selected.id);
    assert.equal(await estimate.filter({hasText: "0.00"}).count(), 0);
    const response = await quote;
    assert.equal(response.request().postDataJSON().modelConfigIds["audio.transcribe"], selected.id);
    assert.equal(Number((await response.json()).amount), 0.40);
    await estimate.filter({hasText: "0.40"}).waitFor();
    assert.equal((await call(path)).editorDocuments.length, 0);
    if (evidence) await page.screenshot({path: `${evidence}/transcription-price-${locale}.png`});
    const before = transcriptions.length;
    await panel.locator(".cw-node-task-primary").click();
    const saved = await until(() => call(path), s => s.spendCalls?.[0]?.state === "completed");
    assert.deepEqual(transcriptions.slice(before), [selected.modelId]);
    assert.equal(saved.spendCalls.length, 1);
    assert.equal(saved.spendCalls[0].line.modelConfigId, selected.id);
    assert.equal(Number(saved.spendCalls[0].calculated), 0.40);
    const {tasks: [task]} = await until(() => call(path + "/tool-tasks"), s => s.tasks[0]?.status === "succeeded");
    assert.equal(task.outputs.length, 1);
    assert.equal(task.outputs[0].kind, "text");
    console.log(locale, "transcription", selected.modelId, "USD 0.40", task.status, task.outputs[0].id);
  } finally {
    for (const config of services) await call(`/api/model-configs/${config.id}`, null, "DELETE");
  }
}

async function checkEditorEstimates(page, locale) {
  const en = locale === "en-US";
  const movie = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=384x224:r=24:d=4",
    "-c:v", "libx264", "-threads", "1", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"]);
  assert.equal(movie.status, 0);
  const files = [
    {name: "photo.png", mimeType: "image/png", buffer: picture.stdout},
    {name: "movie.mp4", mimeType: "video/mp4", buffer: movie.stdout},
  ];
  for (const file of files) {
    const pid = crypto.randomUUID(), path = `/api/creation/projects/${pid}`;
    await call(path + "/commands", {type: "project.create", commandId: crypto.randomUUID(), projectId: pid,
      payload: {name: "Editor " + pid.slice(0, 8)}});
    await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
    await page.getByLabel(en ? "Choose local asset files" : "选择本地素材文件", {exact: true}).setInputFiles(file);
    const uploaded = await until(() => call(path), s => s.canvasItems.length === 1 && s.assets.length > 0);
    await page.locator(`.react-flow__node[data-id="${uploaded.canvasItems[0].id}"]`).click({position: {x: 40, y: 60}});
    const image = file.mimeType === "image/png";
    if (image) {
      await page.getByRole("button", {name: en ? "Smart edit" : "智能改图", exact: true}).click();
    } else {
      await page.getByRole("button", {name: en ? "Enhance & audio" : "增强与音频", exact: true}).click();
      await page.getByRole("menuitem", {name: en ? "Video edit" : "视频编辑", exact: true}).click();
    }
    const dock = page.locator(".cw-node-action-dock"), prompt = dock.locator("textarea").first();
    const estimate = dock.locator(".cw-spend-estimate");
    await prompt.fill("person");
    await estimate.waitFor();
    const before = await until(() => call(path), s => s.editorDocuments.some(e => e.data.parameters?.prompt === "person"));
    const gate = Promise.withResolvers();
    await page.route("**" + path + "/commands", async route => {
      await gate.promise;
      await route.continue();
    });
    try {
      const refreshed = page.waitForResponse(response => {
        if (!response.url().endsWith(path + "/tool-tasks/quote") || !response.ok()) return false;
        const input = response.request().postDataJSON();
        return image ? input.modelConfigIds?.["image.edit"] === model.id : input.parameters.prompt === "白色帆船";
      });
      if (image) {
        const models = dock.locator("select").filter({has: page.locator(`option[value="${model.id}"]`)});
        await models.selectOption(model.id);
        await refreshed;
        await estimate.locator("summary").filter({hasText: "0.40"}).click();
        await estimate.getByText(model.modelId, {exact: false}).waitFor();
        assert.equal(await models.inputValue(), model.id);
      } else {
        await prompt.fill("白色帆船");
        await refreshed;
        await estimate.locator("summary").click();
        await estimate.getByText(en ? "Prompt translation" : "提示词翻译", {exact: false}).waitFor();
        assert.equal(await prompt.inputValue(), "白色帆船");
      }
      assert.deepEqual((await call(path)).editorDocuments, before.editorDocuments);
    } finally {
      gate.resolve();
      await page.unrouteAll({behavior: "wait"});
    }
    await until(() => call(path), s => s.editorDocuments.some(e => image
      ? e.data.parameters?.imageModelConfigId === model.id
      : e.data.parameters?.prompt === "白色帆船"));
  }
}

async function checkToolEstimate(page, locale, evidence) {
  const en = locale === "en-US", pid = crypto.randomUUID(), path = `/api/creation/projects/${pid}`;
  page.setDefaultTimeout(20000);
  await page.addInitScript(locale => {
    localStorage.setItem("opendirector.locale.v1", locale);
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  }, locale);
  await call(path + "/commands", {type: "project.create", commandId: crypto.randomUUID(), projectId: pid,
    payload: {name: "Tool estimate " + pid.slice(0, 8)}});
  await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
  await page.getByLabel(en ? "Choose local asset files" : "选择本地素材文件", {exact: true})
    .setInputFiles({name: "source.png", mimeType: "image/png", buffer: picture.stdout});
  const uploaded = await until(() => call(path), s => s.canvasItems.length === 1);
  const sourceId = uploaded.canvasItems[0].id;
  const other = await page.evaluate(async ({pid, modelId}) => {
    const {creationClient} = await import("/src/backend/creationClient.ts");
    const specId = crypto.randomUUID(), itemId = crypto.randomUUID();
    await creationClient(pid).command("canvas.createGeneration", {
      spec: {id: specId, projectId: pid, kind: "image", purpose: "generation", modelConfigId: modelId,
        prompt: "Blue", parameters: {size: "1024x1024"}},
      item: {id: itemId, projectId: pid, kind: "image", position: {x: 700, y: 500},
        binding: {role: "generation", objectRef: {id: specId}}},
    });
    return itemId;
  }, {pid, modelId: model.id});
  await page.locator(".cw-workspace").focus();
  await page.keyboard.press("Shift+Digit1");
  await page.locator(`.react-flow__node[data-id="${sourceId}"]`).click();
  await page.getByRole("button", {name: en ? "Tools" : "工具", exact: true}).click();
  await page.getByRole("menuitem", {name: en ? "Motion poster" : "动态海报", exact: true}).click();
  const panel = page.locator(".cw-node-task-panel"), estimate = page.locator(".cw-node-action-dock .cw-spend-estimate");
  const save = async prompt => {
    await panel.locator("textarea").fill(prompt);
    await panel.locator(".cw-node-task-more").click();
    await page.getByRole("menuitem", {name: en ? "Save parameters" : "保存参数", exact: true}).click();
  };
  const translation = estimate.getByText(en ? "Prompt translation" : "提示词翻译", {exact: false});
  await panel.locator("textarea").fill("让灯光动起来");
  await estimate.locator("summary").click();
  await translation.waitFor();
  assert.equal((await call(path)).editorDocuments.length, 0);
  await save("Animate the light");
  await estimate.getByText(en ? /Project total.*0\.20/ : /工程预计合计.*0\.20/).waitFor();
  const before = await until(() => call(path), snapshot => {
    const source = snapshot.canvasItems.find(item => item.id === sourceId);
    return snapshot.editorDocuments.some(doc => doc.data?.parameters?.prompt === "Animate the light"
      && source.editors.some(editor => editor.id === doc.id));
  });
  const callsBefore = posts.length;
  const submit = async count => {
    const receipt = await page.evaluate(async ({pid, other}) => {
      const {creationClient} = await import("/src/backend/creationClient.ts");
      return creationClient(pid).submit(other, "if_current");
    }, {pid, other});
    assert.equal(receipt.status, "accepted");
    return until(() => call(path), s => s.jobs.length === count && s.jobs.every(j => j.status === "succeeded"));
  };
  const first = await submit(1);
  await estimate.getByText(en ? /Project total.*0\.60/ : /工程预计合计.*0\.60/).waitFor();
  assert.equal(first.project.revision, before.project.revision);
  assert.ok(first.eventCursor > before.eventCursor);
  assert.equal(first.canvasItems.find(i => i.id === sourceId).revision, before.canvasItems.find(i => i.id === sourceId).revision);
  let release, delayed, delayedStatus, delivered = false, captureNext = true;
  const gate = new Promise(resolve => { release = resolve; });
  const quotePath = "**" + path + "/tool-tasks/quote";
  await page.route(quotePath, async route => {
    if (!captureNext || route.request().postDataJSON().parameters.prompt !== "Animate the stars") return route.continue();
    captureNext = false;
    const response = await route.fetch();
    delayedStatus = response.status();
    delayed = await response.json();
    await gate;
    await route.fulfill({response});
    delivered = true;
  });
  try {
    await panel.locator("textarea").fill("Animate the stars");
    await until(async () => ({delayed}), value => Boolean(value.delayed));
    assert.equal(delayedStatus, 200, JSON.stringify(delayed));
    assert.equal(Number(delayed.projectAfter), 0.6);
    const selections = await panel.locator("select").evaluateAll(nodes => nodes.map(node => node.value));
    const saved = await call(path);
    assert.deepEqual(saved.editorDocuments, before.editorDocuments);
    await panel.locator("textarea").fill("让星星闪烁");
    await estimate.locator("summary").click();
    await translation.waitFor();
    release();
    await until(async () => ({delivered}), value => value.delivered);
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await translation.isVisible(), true);
    assert.equal(await panel.locator("textarea").inputValue(), "让星星闪烁");
    await panel.locator("textarea").fill("Animate a new star");
    await estimate.getByText(en ? /Project total.*0\.60/ : /工程预计合计.*0\.60/).waitFor();
    assert.equal(await translation.count(), 0);
    const final = await submit(2);
    await estimate.getByText(en ? /Project total.*1\.00/ : /工程预计合计.*1\.00/).waitFor();
    assert.equal(await panel.locator("textarea").inputValue(), "Animate a new star");
    assert.deepEqual(await panel.locator("select").evaluateAll(nodes => nodes.map(node => node.value)), selections);
    assert.deepEqual(final.editorDocuments, saved.editorDocuments);
    assert.deepEqual(final.canvasItems.find(i => i.id === sourceId).binding, saved.canvasItems.find(i => i.id === sourceId).binding);
    for (const job of final.jobs) {
      const asset = final.assets.find(asset => asset.id === job.asset.assetId);
      assert.equal(asset.kind, "image");
      assert.deepEqual([asset.metadata.width, asset.metadata.height], [1024, 1024]);
    }
    assert.equal(final.spendCalls.length, 2);
    assert.ok(final.spendCalls.every(c => c.state === "completed" && Number(c.calculated) === 0.4));
    assert.equal(posts.length - callsBefore, 2);
    assert.ok(posts.slice(callsBefore).every(p => p.prompt === "Blue" && p.n === 1));
    if (evidence) await page.screenshot({path: `${evidence}/tool-estimate-refresh-${locale}.png`});
    console.log(locale, "tool total 0.20 -> 0.60 -> 1.00; late English quote ignored while the translation was visible");
    console.log(JSON.stringify({case: "tool-estimate-refresh", locale, projectId: pid,
      eventCursors: [before.eventCursor, first.eventCursor, final.eventCursor], projectRevision: final.project.revision,
      displayed: await estimate.innerText(), delayedTotal: delayed.projectAfter, selections,
      editor: final.editorDocuments[0], calls: final.spendCalls.map(c => ({id: c.id, ownerId: c.ownerId, state: c.state, amount: c.calculated})),
      outputs: final.jobs.map(j => ({jobId: j.id, asset: j.asset, prompt: j.inputSnapshot.spec.prompt}))}));
  } finally {
    release();
    await page.unroute(quotePath);
  }
}
try {
  model = await call("/api/model-configs", { kind: "image", modelId: "review-image", url: `http://127.0.0.1:${service.address().port}/v1`,
    authMode: "none", connectionType: "api", protocol: "openai", capabilityAutoCheck: false });
  translator = await call("/api/model-configs", { kind: "agent", modelId: "review-translation", url: `http://127.0.0.1:${service.address().port}/v1`,
    authMode: "none", connectionType: "api", protocol: "openai", capabilityAutoCheck: false });
  video = await call("/api/model-configs", {kind: "video", modelId: "MiniMaxAI/MiniMax-H3", url: `http://127.0.0.1:${service.address().port}/v1`,
    authMode: "none", connectionType: "self_hosted", protocol: "vllm_omni", capabilityAutoCheck: false});
  await call(`/api/model-configs/${video.id}/price`, {unit: "request", rate: "0.20", currency: "USD"}, "PUT");
  for (const locale of ["zh-CN", "en-US"]) {
    const en = locale === "en-US", pid = crypto.randomUUID(), path = `/api/creation/projects/${pid}`;
    await call(path + "/commands", { type: "project.create", commandId: crypto.randomUUID(), projectId: pid, payload: { name: "Spend " + pid.slice(0, 8) } });
    const evidence = process.env.CREATION_BROWSER_EVIDENCE;
    const viewport = {width: 1480, height: 940};
    const pageOptions = {locale, viewport, ...(evidence ? {recordVideo: {dir: evidence, size: viewport}} : {})};
    const page = await browser.newPage(pageOptions);
    page.setDefaultTimeout(20000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.addInitScript(locale => {
      localStorage.setItem("opendirector.locale.v1", locale);
      localStorage.setItem("opendirector.theme.v1", locale === "en-US" ? "light" : "dark");
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    }, locale);
    await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
    await page.getByRole("button", {name: en ? "Settings" : "设置", exact: true}).click();
    await page.getByRole("button", {name: en ? "Model connections" : "模型接入", exact: true}).click();
    await page.locator(".cw-model-setup-row").filter({hasText: en ? "Image model" : "图片模型"}).getByRole("button").click();
    for (const [connection, rate] of [[model, "0.40"], [translator, "0.03"]]) {
      const label = en ? "Unit price" : "单价";
      const helper = connection.id === translator.id;
      if (helper) await page.locator(".cw-model-categories").getByRole("button", {name: en ? "Chat" : "对话", exact: true}).click();
      const serviceCard = page.locator(".cw-model-service").filter({has: page.locator(".cw-model-chip", {hasText: connection.modelId})});
      await serviceCard.locator("summary").filter({hasText: helper ? (en ? "Media tool call price" : "媒体工具调用单价") : label}).click();
      const form = serviceCard.locator(".cw-spend-form").filter({hasText: connection.modelId});
      await form.getByLabel(label, {exact: true}).fill(rate);
      await form.getByRole("button", {name: en ? "Save" : "保存", exact: true}).click();
      await form.getByRole("status").filter({hasText: en ? "Saved" : "已保存"}).waitFor();
      const saved = (await call("/api/model-configs")).find(value => value.id === connection.id);
      assert.equal(Number(saved.price.rate), Number(rate));
      assert.equal(saved.price.unit, "request");
      assert.equal(saved.price.currency, "USD");
    }
    await page.getByRole("button", {name: en ? "Close settings" : "关闭设置", exact: true}).click();
    const toggle = page.locator(".cw-spend-toggle");
    assert.equal(await page.locator(".cw-top-actions .cw-spend-toggle").count(), 1);
    const dialog = page.locator("dialog.cw-spend-dialog[open]");
    const closeDialog = () => dialog.locator(".cw-spend-close").click();
    const collapsed = page.locator('.cw-spend-toggle[aria-expanded="false"]');
    assert.equal(await toggle.innerText(), "");
    const size = await toggle.boundingBox();
    const settingsSize = await page.getByRole("button", {name: en ? "Settings" : "设置", exact: true}).boundingBox();
    assert.deepEqual([size.width, size.height], [settingsSize.width, settingsSize.height]);
    await toggle.click();
    await page.getByText(en ? "Spending controls" : "费用设置", { exact: true }).click();
    await page.getByLabel(en ? "Confirm above" : "单批确认阈值").fill("1");
    await page.getByRole("button", { name: en ? "Save" : "保存", exact: true }).click();
    await until(() => call(path), s => Number(s.project.spendPolicy?.threshold) === 1);
    await closeDialog();
    const itemId = await page.evaluate(async ({ pid, modelId }) => {
      const { creationClient } = await import("/src/backend/creationClient.ts");
      const specId = crypto.randomUUID(), itemId = crypto.randomUUID();
      await creationClient(pid).command("canvas.createGeneration", {
        spec: { id: specId, projectId: pid, kind: "image", purpose: "generation", modelConfigId: modelId, prompt: "Blue", parameters: { size: "1024x1024" } },
        item: { id: itemId, projectId: pid, kind: "image", position: { x: 0, y: 0 }, binding: { role: "generation", objectRef: { id: specId } } },
      });
      return itemId;
    }, { pid, modelId: model.id });
    await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
    const composer = page.locator(".cw-generation-composer");
    let releaseQuote;
    const waitForRelease = new Promise(resolve => { releaseQuote = resolve; });
    const quotePath = "**" + path + "/queries";
    const isBatchQuote = request => {
      const body = request.postDataJSON();
      return body?.type === "generation.quote" && body.count === 3;
    };
    await page.route(quotePath, async route => {
      if (!isBatchQuote(route.request())) return route.continue();
      const response = await route.fetch();
      await waitForRelease;
      await route.fulfill({response});
    });
    const pendingQuote = page.waitForRequest(request => request.url().endsWith(path + "/queries") && isBatchQuote(request));
    await composer.locator(".cw-parameter-trigger").click();
    await page.locator(".cw-count-options").getByRole("button", { name: "3", exact: true }).click();
    await composer.locator(".cw-parameter-trigger").click();
    await pendingQuote;
    const run = composer.locator("button.cw-run-button");
    await run.click({trial: true});
    const initial = await run.boundingBox();
    await page.mouse.move(initial.x + initial.width / 2, initial.y + initial.height / 2);
    const before = posts.length;
    await page.mouse.down();
    releaseQuote();
    await composer.locator(".cw-spend-estimate summary").filter({ hasText: "1.20" }).waitFor();
    const quoted = await run.boundingBox();
    await page.mouse.up();
    const movement = Math.hypot(quoted.x - initial.x, quoted.y - initial.y);
    assert.ok(movement <= 1, `Run moved by ${movement}px as the quote arrived`);
    await page.unroute(quotePath);
    await dialog.waitFor();
    await toggle.locator(".cw-spend-dot").waitFor();
    if (process.env.CREATION_SCREENSHOTS && await composer.isVisible())
      await composer.screenshot({path: `${process.env.CREATION_SCREENSHOTS}/spend-composer-${locale}.png`});
    const pending = await call(path);
    assert.equal(pending.jobs.length, 0);
    assert.equal(pending.spendCalls?.length ?? 0, 0);
    assert.equal(posts.length, before);
    const controls = dialog;
    const canvasCard = dialog.locator(".cw-spend-card");
    await canvasCard.waitFor();
    assert.equal(await page.locator("dialog:modal").count(), 1);
    assert.equal(await dialog.locator(".cw-spend-close").evaluate(el => el === document.activeElement), true);
    await page.keyboard.press("Shift+Tab");
    assert.equal(await dialog.evaluate(el => document.activeElement === document.body || el.contains(document.activeElement)), true);
    await page.keyboard.press("Tab");
    assert.equal(await dialog.evaluate(el => el.contains(document.activeElement)), true);
    await page.keyboard.press("Escape");
    await collapsed.waitFor();
    await page.getByTestId("workspace-mode-agent").click();
    await page.locator('.cw-workspace[data-workspace-mode="agent"]').waitFor();
    assert.equal(await toggle.evaluate(el => Boolean(el.closest('[inert], [aria-hidden="true"]'))), false);
    await toggle.focus();
    await page.keyboard.press("Enter");
    await canvasCard.waitFor();
    assert.equal((await call(path)).spendRequests.at(-1).status, "pending");
    if (evidence) await page.screenshot({path: `${evidence}/spend-pending-chat-${locale}.png`});
    await page.keyboard.press("Escape");
    await page.setViewportSize({width: 390, height: 844});
    await toggle.click();
    await canvasCard.waitFor();
    const narrowBounds = await dialog.boundingBox();
    assert.ok(narrowBounds.x >= 0 && narrowBounds.x + narrowBounds.width <= 390);
    if (evidence) await page.screenshot({path: `${evidence}/spend-pending-narrow-${locale}.png`});
    await page.keyboard.press("Escape");
    await page.setViewportSize({width: 1480, height: 940});
    await page.getByTestId("workspace-mode-canvas").click();
    await page.locator('.cw-workspace[data-workspace-mode="canvas"]').waitFor();
    await toggle.click();
    await closeDialog();
    await collapsed.waitFor();
    assert.equal(await toggle.evaluate(el => el === document.activeElement), true);
    await page.evaluate(async pid => {
      const { creationClient } = await import("/src/backend/creationClient.ts");
      await creationClient(pid).refresh();
    }, pid);
    await collapsed.waitFor();
    const assistant = page.locator("#canvas-assistant");
    if (!await assistant.isVisible()) await page.locator(".cw-chat-button").click();
    await assistant.locator(".cw-assistant-welcome").waitFor();
    assert.equal(await assistant.locator(".cw-spend-card, .cw-spend-panel").count(), 0);
    if (process.env.CREATION_SCREENSHOTS) await page.screenshot({path: `${process.env.CREATION_SCREENSHOTS}/spend-chat-${locale}.png`});
    assert.equal((await call(path)).spendRequests.at(-1).status, "pending");
    assert.equal(posts.length, before);
    await composer.locator(".cw-parameter-trigger").click();
    await page.locator(".cw-count-options").waitFor();
    await page.evaluate(pid => window.dispatchEvent(new CustomEvent("opendirector:spend-review", {detail: pid})), pid);
    await canvasCard.waitFor();
    await page.keyboard.press("Escape");
    await collapsed.waitFor();
    await page.locator(".cw-count-options").waitFor();
    await composer.locator(".cw-parameter-trigger").click();
    await toggle.click();
    await canvasCard.locator(".cw-spend-confirm").click();
    await collapsed.waitFor();
    await page.locator(".cw-toast-stack").getByText(en ? "Batch submitted." : "本批任务已提交。", {exact: true}).waitFor();
    const completed = await until(() => call(path), s => s.jobs.length === 3 && s.jobs.every(j => j.status === "succeeded"));
    assert.equal(completed.spendCalls.length, 3);
    assert.equal(new Set(completed.jobs.map(job => job.id)).size, 3);
    assert.equal(posts.length - before, 3);
    assert.ok(posts.slice(before).every(post => post.prompt === "Blue" && post.n === 1));
    assert.ok(completed.spendCalls.every(c => c.state === "completed" && Number(c.calculated) === 0.4));
    await toggle.click();
    const cap = controls.getByLabel(en ? "Project cap" : "工程上限", {exact: true});
    if (!await cap.isVisible()) await controls.getByText(en ? "Spending controls" : "费用设置", {exact:true}).click();
    await cap.fill("2");
    await controls.getByRole("button", {name: en ? "Save" : "保存", exact: true}).click();
    await until(() => call(path), s => Number(s.project.spendPolicy?.cap) === 2);
    await closeDialog();
    await page.getByRole("button", {name: en ? "Settings" : "设置", exact: true}).click();
    const second = () => page.evaluate(async ({pid, itemId}) => {
      const {creationClient} = await import("/src/backend/creationClient.ts");
      return creationClient(pid).submit(itemId, "if_current", crypto.randomUUID(), undefined, undefined, 3);
    }, {pid, itemId});
    assert.equal((await second()).status, "awaiting_confirmation");
    await page.locator("dialog.cw-spend-dialog:not([open])").waitFor({state: "attached"});
    assert.equal(await page.locator("dialog:modal").count(), 1);
    await page.getByRole("button", {name: en ? "Close settings" : "关闭设置", exact: true}).click();
    const card = dialog.locator(".cw-spend-card");
    await card.getByText(en ? "Generate 3 images" : "生成 3 张图片", {exact: true}).waitFor();
    assert.match(await card.locator(".cw-spend-unit").innerText(), /0\.40.*review-image/);
    assert.match(await card.locator(".cw-spend-amount").innerText(), /1\.20/);
    assert.match(await card.locator(".cw-spend-reason").innerText(), /0\.80.*0\.40/);
    const sizes = await card.evaluate(el => {
      const size = selector => getComputedStyle(el.querySelector(selector)).fontSize;
      return {
        title: size(".cw-spend-title"), amount: size(".cw-spend-amount"),
        unit: size(".cw-spend-unit"), reason: size(".cw-spend-reason"),
        balance: size(".cw-spend-metric strong"), action: size(".cw-spend-confirm"),
      };
    });
    assert.equal(sizes.title, sizes.amount);
    assert.deepEqual([sizes.unit, sizes.reason, sizes.balance], Array(3).fill(sizes.action));
    await card.getByRole("button", {name: en ? /Spent so far/ : /已用金额/}).hover();
    const tooltip = dialog.getByRole("tooltip");
    await tooltip.waitFor();
    assert.match(await tooltip.innerText(), /3.*1\.20/);
    const tip = await tooltip.boundingBox();
    assert.ok(tip.x >= 0 && tip.y >= 0 && tip.x + tip.width <= 1480 && tip.y + tip.height <= 940);
    await card.locator(".cw-spend-title").hover();
    await tooltip.waitFor({state: "hidden"});
    const third = await second();
    assert.equal(third.status, "awaiting_confirmation");
    assert.equal(await page.locator("dialog:modal").count(), 1);
    await card.locator(".cw-spend-cancel").click();
    await until(() => call(path), s => s.spendRequests.at(-2).status === "cancelled");
    assert.equal(posts.length - before, 3);
    const current = dialog.locator(`[data-spend-request="${third.spendRequestId}"]`);
    const raise = current.getByRole("button", {name: en ? /Raise.*2\.40.*generate/i : /将上限提高到.*2\.40.*并生成/});
    await raise.waitFor();
    assert.equal(await current.getByRole("spinbutton").count(), 0);
    if (process.env.CREATION_SCREENSHOTS) {
      await page.screenshot({path: `${process.env.CREATION_SCREENSHOTS}/spend-review-${locale}.png`});
      await dialog.screenshot({path: `${process.env.CREATION_SCREENSHOTS}/spend-card-${locale}.png`});
    }
    await page.setViewportSize({width: 360, height: 740});
    const bounds = await dialog.boundingBox();
    assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 360 && bounds.y >= 0 && bounds.y + bounds.height <= 740);
    assert.equal(await dialog.evaluate(el => el.scrollWidth > el.clientWidth), false);
    await raise.scrollIntoViewIfNeeded();
    if (process.env.CREATION_SCREENSHOTS) await page.screenshot({path: `${process.env.CREATION_SCREENSHOTS}/spend-narrow-${locale}.png`});
    await page.setViewportSize({width: 1480, height: 940});
    await raise.click();
    await collapsed.waitFor();
    assert.equal(await assistant.locator(".cw-spend-card, .cw-spend-panel").count(), 0);
    const raised = await until(() => call(path), s => s.jobs.length === 6 && s.jobs.every(j => j.status === "succeeded"));
    assert.equal(Number(raised.project.spendPolicy.cap), 2.4);
    assert.equal(raised.spendCalls.length, 6);
    assert.equal(posts.length - before, 6);
    assert.deepEqual(errors, []);
    console.log(locale, `Run moved ${movement}px; icon matches toolbar, automatic modal, focus, dismiss/reopen, unchanged new chat, queued review, narrow layout, USD 2.40 cap and six settled calls`);
    const grouped = crypto.randomUUID(), groupPath = `/api/creation/projects/${grouped}`;
    await call(groupPath + "/commands", {type: "project.create", commandId: crypto.randomUUID(), projectId: grouped, payload: {name: "Workflow " + grouped.slice(0, 8)}});
    await page.goto(`${web}/ai-tool/ai-canvas/${grouped}`);
    await page.locator(".cw-spend-toggle").waitFor();
    const groupId = await page.evaluate(async ({pid, modelId}) => {
      const {creationClient, objectVersion} = await import("/src/backend/creationClient.ts");
      const client = creationClient(pid), groupId = crypto.randomUUID();
      await client.command("canvas.show", {item: {id: groupId, projectId: pid, kind: "group", title: "Workflow", width: 820, height: 420, position: {x: 0, y: 0}}});
      for (const [i, prompt] of ["First panel", "Second panel"].entries()) {
        const specId = crypto.randomUUID();
        const parent = client.snapshot.canvasItems.find(item => item.id === groupId);
        await client.command("canvas.createGeneration", {
          positionSpace: "parent",
          spec: {id: specId, projectId: pid, kind: "image", purpose: "generation", modelConfigId: modelId, prompt, parameters: {size: "1024x1024"}},
          item: {id: crypto.randomUUID(), projectId: pid, kind: "image", parentId: groupId, position: {x: 60 + i * 360, y: 80},
            binding: {role: "generation", objectRef: {id: specId}}},
        }, [objectVersion("canvas_item", parent)]);
      }
      return groupId;
    }, {pid: grouped, modelId: model.id});
    const groupNode = page.locator(`.react-flow__node[data-id="${groupId}"]`);
    await page.locator(".cw-workspace").focus();
    await page.keyboard.press("Shift+Digit1");
    await groupNode.click({position: {x: 12, y: 14}});
    await page.locator(".cw-group-estimate summary").filter({hasText: "0.80"}).click();
    assert.match(await page.locator(".cw-group-estimate summary").innerText(), en ? /Project total.*0\.80/ : /工程预计合计.*0\.80/);
    assert.equal(await page.locator(".cw-group-estimate li").count(), 2);
    if (process.env.CREATION_SCREENSHOTS) await page.screenshot({path: `${process.env.CREATION_SCREENSHOTS}/spend-workflow-${locale}.png`});
    assert.equal((await call(groupPath)).jobs.length, 0);
    assert.equal(posts.length - before, 6);
    await page.evaluate(async pid => {
      const {creationClient, objectVersion} = await import("/src/backend/creationClient.ts");
      const client = creationClient(pid);
      await client.command("spend.policy", {threshold: "0.60", currency: "USD"}, [objectVersion("project", client.snapshot.project)]);
    }, grouped);
    await page.getByRole("button", {name: en ? "Run pipeline" : "运行流水线", exact: true}).click();
    const groupPending = await until(() => call(groupPath), s => s.spendRequests?.some(r => r.status === "pending"));
    assert.equal(groupPending.spendRequests.at(-1).groupItems.length, 2);
    assert.equal(groupPending.jobs.length, 0);
    await dialog.waitFor();
    await canvasCard.locator(".cw-spend-cancel").click();
    await collapsed.waitFor();
    await until(() => call(groupPath), s => s.spendRequests.at(-1).status === "cancelled");
    assert.equal(posts.length - before, 6);
    assert.deepEqual(errors, []);
    console.log(locale, "two-step workflow preview USD 0.80, entire workflow cancelled with zero calls");
    if (en) {
      const session = await page.evaluate(() => sessionStorage.getItem("opendirector.session.v1"));
      const cli = (args, input) => new Promise((resolve, reject) => {
        const child = execFile(process.env.PYTHON ?? "python", ["-m", "opendirector.cli", "--url", api, "--project", grouped,
          "--session", session, ...args], {encoding: "utf8", timeout: 20000}, (error, stdout, stderr) => {
          if (error) reject(new Error(stderr || stdout || error.message));
          else resolve(stdout);
        });
        child.stdin.end(JSON.stringify(input));
      }).then(JSON.parse);
      const saved = await call(groupPath);
      const spec = saved.generationSpecs[0], item = saved.canvasItems.find(i => i.binding.objectRef?.id === spec.id);
      const quote = await cli(["query", "generation.quote", "--file", "-"], {specId: spec.id, originItemId: item.id, count: 3});
      assert.equal(Number(quote.amount), 1.2);
      const body = {expectedVersions: [{objectType:"canvas_item", id:item.id, revision:item.revision}, {objectType:"generation_spec", id:spec.id, revision:spec.revision}],
        payload:{specId:spec.id, expectedSpecRevision:spec.revision, originItemId:item.id, batchId:crypto.randomUUID(), batchCount:3}};
      const args = ["--operation-id", crypto.randomUUID(), "generation", "submit", "--file", "-"];
      const waiting = await cli(args, body);
      assert.equal(waiting.status, "awaiting_confirmation");
      assert.equal((await cli(args, body)).spendRequestId, waiting.spendRequestId);
      assert.ok(waiting.reviewUrl.endsWith(`/ai-tool/ai-canvas/${grouped}?spendReview=${waiting.spendRequestId}`));
      await page.evaluate(async () => (await import("/src/backend/projects.ts")).releaseBackendProject());
      await page.goto("about:blank");
      const reviewPath = new URL(waiting.reviewUrl, web);
      const reviewPage = await browser.newPage(pageOptions);
      await reviewPage.goto(web + reviewPath.pathname + reviewPath.search);
      const selector = `dialog.cw-spend-dialog[open] [data-spend-request="${waiting.spendRequestId}"]`;
      const welcome = reviewPage.locator("dialog.cw-welcome[open]");
      const estimate = reviewPage.locator(selector).locator(".cw-spend-amount").filter({hasText: /USD\s1\.20/});
      await estimate.waitFor();
      if (evidence) await reviewPage.screenshot({path: `${evidence}/cli-review-en-US.png`});
      assert.equal(await welcome.count(), 0, "Existing projects with models open the requested review directly");
      await reviewPage.evaluate(async () => (await import("/src/backend/projects.ts")).releaseBackendProject());
      reviewPath.searchParams.set("setup", "welcome");
      await reviewPage.goto(web + reviewPath.pathname + reviewPath.search);
      await welcome.waitFor();
      assert.equal(await reviewPage.locator(selector).count(), 0, "Review waits until initial setup finishes");
      await welcome.getByRole("button", {name: "Get started", exact: true}).click();
      await welcome.getByRole("button", {name: "Set up a language model", exact: true}).click();
      await welcome.getByRole("button", {name: "review-translation Use this saved language model", exact: true}).click();
      await welcome.getByRole("heading", {name: "Choose how to create", exact: true}).waitFor();
      assert.equal(await reviewPage.locator(selector).count(), 0);
      await welcome.getByRole("button", {name: "Create on canvas", exact: true}).click();
      await welcome.getByRole("checkbox", {name: "Generate an image", exact: true}).check();
      const imagePicker = welcome.getByRole("combobox", {name: "Choose a text-to-image model", exact: true});
      if (await imagePicker.count()) await imagePicker.selectOption(model.id);
      await welcome.getByRole("button", {name: "Start creating", exact: true}).click();
      await welcome.waitFor({state: "hidden"});
      await estimate.waitFor();
      await reviewPage.locator(selector).getByRole("button", {name: "Cancel generation"}).click();
      await until(() => call(groupPath), s => s.spendRequests.at(-1).status === "cancelled");
      await reviewPage.locator(selector).waitFor({state: "hidden"});
      const reviewRecording = reviewPage.video();
      await reviewPage.close();
      if (evidence) await reviewRecording.saveAs(`${evidence}/cli-review-en-US.webm`);
      assert.equal((await call(groupPath)).jobs.length, 0);
      assert.equal(posts.length - before, 6);
      console.log("Standalone CLI over HTTP: USD 1.20, replayed request, browser cancellation and zero calls");
    }
    const toolPage = await browser.newPage(pageOptions);
    try {
      await checkTranscription(toolPage, locale, evidence);
      await checkToolEstimate(toolPage, locale, evidence);
      await checkEditorEstimates(toolPage, locale);
    } finally {
      const toolRecording = toolPage.video();
      await toolPage.close();
      if (evidence) await toolRecording.saveAs(`${evidence}/tool-estimate-refresh-${locale}.webm`);
    }
    await page.addInitScript(() => {
      window.opendirectorDesktop = {registerSession() {}, setLocale() {}, setExporting() {}};
      const mark = () => {
        document.documentElement.dataset.desktopChrome = "";
        document.documentElement.dataset.desktopPlatform = "win32";
      };
      if (document.documentElement) mark();
      else window.addEventListener("DOMContentLoaded", mark, {once: true});
    });
    await page.reload();
    await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
    await page.locator('.cw-workspace[aria-busy="false"][data-desktop-sidebar="closed"]').waitFor();
    await page.locator('.od-caption-actions button[aria-expanded="false"]').click();
    await page.locator('.cw-workspace[data-desktop-sidebar="open"]').waitFor();
    for (const mode of ["canvas", "agent"]) {
      await page.getByTestId(`workspace-mode-${mode}`).click();
      assert.equal(await toggle.count(), 1);
      await toggle.click();
      await dialog.waitFor();
      if (evidence) await page.screenshot({path: `${evidence}/spend-desktop-${mode}-${locale}.png`});
      await page.keyboard.press("Escape");
      assert.equal(await toggle.evaluate(el => el === document.activeElement), true);
    }
    const recording = page.video();
    await page.close();
    if (evidence) await recording.saveAs(`${evidence}/spend-review-${locale}.webm`);
  }
} catch (error) {
  if (process.env.CREATION_SCREENSHOTS) for (const [index, page] of browser.contexts().flatMap(c => c.pages()).entries())
    await page.screenshot({path: `${process.env.CREATION_SCREENSHOTS}/spend-failure-${index}.png`});
  throw error;
} finally {
  await browser.close();
  service.close();
  for (const connection of [model, translator, video]) {
    if (connection) await call(`/api/model-configs/${connection.id}`, null, "DELETE");
  }
}
