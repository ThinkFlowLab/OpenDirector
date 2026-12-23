import assert from "node:assert/strict";
import {once} from "node:events";
import {createServer} from "node:http";
import {mkdir} from "node:fs/promises";
import {spawnSync} from "node:child_process";
import {launchBrowser} from "./engine.mjs";

const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const web = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const evidence = process.env.CREATION_BROWSER_EVIDENCE;
async function call(path, body, method = body === undefined ? "GET" : "POST") {
  const response = await fetch(api + path, {method, headers: {"X-OpenDirector-Request": "1", "Content-Type": "application/json"},
    ...(body === undefined ? {} : {body: JSON.stringify(body)})});
  assert.ok(response.ok, await response.clone().text());
  return response.status === 204 ? null : response.json();
}
async function until(read, matches) {
  const deadline = Date.now() + 30000;
  while (true) {
    const value = await read();
    if (matches(value)) return value;
    assert.ok(Date.now() < deadline, typeof value === "string"
      ? `Expected visible state, received ${JSON.stringify(value)}` : "Expected saved spend state did not arrive");
    await new Promise(resolve => setTimeout(resolve, 100));
  }
}
async function confirmPipelinePlan(page, path) {
  await page.evaluate(async path => {
    const {headers, json, responseError} = await import("/src/backend/api.ts");
    const post = async (route, value) => {
      const response = await fetch(path + "/assistant/" + route, {
        ...json("POST", value), headers: {...headers, "Content-Type": "application/json"}});
      if (!response.ok) throw await responseError(response);
      await response.text();
    };
    const current = async () => (await fetch(path + "/assistant", {headers})).json();
    const {conversationId, modelSelections} = await current();
    await post("turns", {id: crypto.randomUUID(), conversationId, modelSelections, runtime: "default",
      mode: "ask", text: "Plan a paid pipeline"});
    const {tasks} = await current();
    const task = tasks.at(-1);
    if (!task?.taskId) throw new Error("The assistant did not save a plan");
    await post(`tasks/${task.taskId}/confirm-plan`, {planRevision: task.planRevision});
  }, path);
}
const health = await call("/api/creation-test-health");
assert.ok(health.isolated && health.httpGenerationFixture && health.assistantFixture);
const picture = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=1024x1024",
  "-frames:v", "1", "-threads", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"]);
const clip = spawnSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "testsrc=size=96x64:rate=24", "-t", "1",
  "-pix_fmt", "yuv420p", "-f", "mp4", "-movflags", "frag_keyframe+empty_moov", "pipe:1"]);
assert.equal(picture.status, 0);
assert.equal(clip.status, 0);
const requests = [];
const service = createServer(async (req, res) => {
  for await (const _ of req) {}
  requests.push(req.url);
  res.setHeader("Content-Type", "application/json");
  if (req.url === "/v1/images/generations") {
    res.end(JSON.stringify({data: [{b64_json: picture.stdout.toString("base64")}]}));
  } else if (req.url === "/v1/videos/segmentations") {
    res.end(JSON.stringify({width: 96, height: 64, num_frames: 24, fps: 24, objects: [],
      frames: Array.from({length: 24}, (_, frame_index) => ({frame_index, instances: []}))}));
  } else res.writeHead(400).end(JSON.stringify({error: {code: "invalid_request_error"}}));
});
service.listen(0, "127.0.0.1");
await once(service, "listening");
const url = `http://127.0.0.1:${service.address().port}/v1`;
const browser = await launchBrowser();
const added = [];
let restored;
if (evidence) await mkdir(evidence, {recursive: true});
try {
  const previous = (await call("/api/model-configs")).find(c => c.modelId === "facebook/sam3");
  if (previous) {
    assert.equal(previous.authMode, "none");
    restored = previous;
    await call(`/api/model-configs/${previous.id}`, {kind: previous.kind, modelId: previous.modelId, url,
      protocol: previous.protocol, authMode: "none", connectionType: "self_hosted", capabilityAutoCheck: false}, "PATCH");
    await call(`/api/model-configs/${previous.id}/price`, {rate: "0.40", unit: "request", currency: "USD"}, "PUT");
  }
  for (const [kind, modelId, protocol, rate] of [
    ["image", "spend-agent-image", "openai", "0.40"],
    ...(!previous ? [["vision", "facebook/sam3", "vllm_omni", "0.40"]] : []),
    ["video", "depth-anything/DA3-LARGE-1.1", "vllm_omni_depth", "0.40"],
    ["video", "jetjodh/sam-3d-body-dinov3", "vllm_omni_bodies", "0.40"],
  ]) {
    const config = await call("/api/model-configs", {kind, modelId, protocol, url,
      authMode: "none", connectionType: "self_hosted", capabilityAutoCheck: false});
    added.push(config);
    await call(`/api/model-configs/${config.id}/price`, {rate, unit: "request", currency: "USD"}, "PUT");
  }
  for (const locale of ["zh-CN", "en-US"]) for (const operation of ["pipeline", "tool"]) {
    const pid = crypto.randomUUID(), path = `/api/creation/projects/${pid}`, en = locale === "en-US";
    await call(path + "/commands", {projectId: pid, commandId: crypto.randomUUID(), type: "project.create",
      payload: {name: `${en ? "Assistant spending" : "助手费用"} ${pid.slice(0, 8)}`}});
    const page = await browser.newPage({locale, viewport: {width: 1480, height: 940},
      ...(evidence ? {recordVideo: {dir: evidence, size: {width: 1480, height: 940}}} : {})});
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.addInitScript(locale => {
      localStorage.setItem("opendirector.locale.v1", locale);
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    }, locale);
    await page.goto(`${web}/ai-tool/ai-canvas/${pid}`);
    await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
    await page.evaluate(async ({pid, operation, modelId}) => {
      const {creationClient, objectVersion} = await import("/src/backend/creationClient.ts");
      const client = creationClient(pid);
      await client.command("spend.policy", {threshold: "0.50", currency: "USD"}, [objectVersion("project", client.snapshot.project)]);
      if (operation !== "pipeline") return;
      const groupId = crypto.randomUUID();
      await client.command("canvas.show", {item: {id: groupId, projectId: pid, kind: "group", title: "Two images"}});
      for (let index = 0; index < 2; index++) {
        const specId = crypto.randomUUID();
        await client.command("canvas.createGeneration", {
          positionSpace: "parent",
          spec: {id: specId, projectId: pid, kind: "image", purpose: "generation", modelConfigId: modelId,
            prompt: "Blue", parameters: {size: "1024x1024"}},
          item: {id: crypto.randomUUID(), projectId: pid, kind: "image", parentId: groupId,
            position: {x: index * 400, y: 0}, binding: {role: "generation", objectRef: {id: specId}}},
        }, [objectVersion("canvas_item", client.snapshot.canvasItems.find(item => item.id === groupId))]);
      }
    }, {pid, operation, modelId: added[0].id});
    if (operation === "tool") {
      await page.getByLabel(en ? "Choose local asset files" : "选择本地素材文件", {exact: true})
        .setInputFiles({name: "source.mp4", mimeType: "video/mp4", buffer: clip.stdout});
      await until(() => call(path), s => s.assets.some(a => a.kind === "video"));
    }
    await page.getByTestId("workspace-mode-agent").click();
    const assistant = page.locator("#canvas-assistant");
    const editor = assistant.getByRole("textbox", {name: en ? "Message content" : "消息内容", exact: true});
    const readConversation = () => page.evaluate(async projectId => {
      const {conversation} = await import("/src/backend/chat.ts");
      return (await conversation(projectId)).conversation;
    }, pid);
    await until(readConversation, c => !!c.modelSelections.agent);
    const before = requests.length;
    const send = assistant.getByRole("button", {name: en ? "Send message" : "发送消息", exact: true});
    const dialog = page.locator("dialog.cw-spend-dialog[open]");
    const quote = assistant.getByText(en ? /Awaiting cost approval/ : /费用待确认/);
    const preview = operation === "pipeline" ? (en ? "USD 0.80" : "0.80 美元") : (en ? "Unknown price" : "价格未知");
    const reply = assistant.locator("article.cw-assistant-message.is-assistant").last();
    async function requestReview(afterPlan = false) {
      if (afterPlan) {
        await confirmPipelinePlan(page, path);
      } else {
        await editor.fill(`Spend review: ${operation}`);
        await send.click();
      }
      await dialog.waitFor();
      const pending = await call(path);
      const review = pending.spendRequests.find(r => r.status === "pending");
      const conversation = await until(readConversation, c => c.messages.at(-1)?.status === "complete");
      if (afterPlan) {
        assert.deepEqual(conversation.messages.slice(-3).map(m => m.role), ["user", "assistant", "assistant"]);
        assert.equal(review.agentRunId, conversation.messages.at(-1).turnId);
        assert.notEqual(review.agentRunId, conversation.messages.at(-3).id);
      } else {
        assert.equal(review.agentRunId, conversation.messages.at(-2).id);
      }
      assert.equal(pending.jobs.length, 0);
      assert.equal(pending.spendCalls?.length ?? 0, 0);
      assert.equal(requests.length, before);
      await page.keyboard.press("Escape");
      await dialog.waitFor({state: "hidden"});
      if (afterPlan) {
        await page.reload();
        await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
      }
      await reply.getByText(en ? /Awaiting cost approval/ : /费用待确认/).filter({hasText: preview}).waitFor();
      assert.equal(await quote.count(), 1);
      return review.agentRunId;
    }
    if (operation === "pipeline") {
      await requestReview();
      await page.locator(".cw-spend-toggle").click();
      await dialog.locator(".cw-spend-cancel").click();
      await quote.waitFor({state: "hidden"});
      const cancelled = await call(path);
      assert.equal(cancelled.spendRequests[0].status, "cancelled");
      assert.equal(cancelled.jobs.length, 0);
      assert.equal(cancelled.spendCalls?.length ?? 0, 0);
      assert.equal(requests.length, before);
    }
    const turnId = await requestReview(operation === "pipeline");
    if (evidence) await page.screenshot({path: `${evidence}/spend-agent-pending-${operation}-${locale}.png`});
    const draft = en ? "Keep this draft" : "保留此草稿";
    await editor.fill(draft);
    await page.locator(".cw-spend-toggle").click();
    await dialog.locator(".cw-spend-confirm").click();
    const final = await until(() => call(path), s => s.spendCalls?.length > 0 &&
      s.spendCalls.every(c => !["reserved", "submitted"].includes(c.state)) &&
      s.jobs.every(j => j.status === "succeeded"));
    const status = await call(path + "/queries", {projectId: pid, queryId: crypto.randomUUID(), type: "spend.status", agentRunId: turnId});
    assert.equal(Number(status.turn.settled), operation === "pipeline" ? 0.8 : 0.4);
    assert.equal(Number(status.turn.held), 0);
    assert.equal(status.turn.callCount, final.spendCalls.length);
    assert.equal(final.jobs.length, operation === "pipeline" ? 2 : 0);
    if (operation === "tool") {
      const tasks = await call(path + "/tool-tasks");
      assert.equal(tasks.tasks[0].status, "failed");
      assert.equal(final.spendCalls.filter(c => c.releaseReason === "rejected").length, 1);
      await page.getByText(en ? /Generation failed for “3D blockout”/ : /「三维白模」生成失败/).waitFor();
    } else {
      assert.ok(final.jobs.every(j => j.status === "succeeded" && j.asset));
    }
    const turnSpend = reply.locator(".cw-spend-estimate");
    const amount = operation === "pipeline" ? "0.80" : "0.40";
    const settled = en ? `Spent so far USD ${amount} · Reserved for tasks USD 0.00`
      : `已用金额 ${amount} 美元 · 任务占用 0.00 美元`;
    async function checkSettlement() {
      await quote.waitFor({state: "hidden"});
      await turnSpend.locator("summary").click();
      await until(() => turnSpend.innerText(), text => text.replace(/\s+/g, " ").includes(settled));
      assert.equal(await assistant.locator(".cw-spend-estimate").count(), 1);
    }
    await checkSettlement();
    assert.equal(await editor.innerText(), draft);
    await until(readConversation, value => value.draft === draft);
    if (evidence) await page.screenshot({path: `${evidence}/spend-agent-${operation}-${locale}.png`});
    await page.reload();
    await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
    await checkSettlement();
    await until(() => editor.innerText(), text => text.replaceAll("\u200b", "") === draft);
    assert.deepEqual((await call(path)).spendCalls, final.spendCalls);
    assert.equal(requests.length - before, 2);
    assert.deepEqual(requests.slice(before), operation === "pipeline"
      ? ["/v1/images/generations", "/v1/images/generations"]
      : ["/v1/videos/segmentations", "/v1/videos/depth"]);
    assert.deepEqual(errors, []);
    const recording = page.video();
    await page.close();
    if (evidence) await recording.saveAs(`${evidence}/spend-agent-${operation}-${locale}.webm`);
    console.log(locale, operation, "human approval, original-turn costs, saved calls and draft after reload");
  }
} finally {
  await browser.close();
  service.close();
  for (const config of added) await call(`/api/model-configs/${config.id}`, undefined, "DELETE");
  if (restored) {
    await call(`/api/model-configs/${restored.id}`, {kind: restored.kind, url: restored.url, modelId: restored.modelId,
      protocol: restored.protocol, connectionType: restored.connectionType, authMode: "none", capabilityAutoCheck: restored.capabilityAutoCheck}, "PATCH");
    await call(`/api/model-configs/${restored.id}/price`, restored.price ?? null, "PUT");
  }
}
