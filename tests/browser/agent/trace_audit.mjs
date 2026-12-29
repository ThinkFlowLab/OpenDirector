import assert from "node:assert/strict";
import { mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const headers = {
  "X-OpenDirector-Request": "1",
  "X-OpenDirector-Session": crypto.randomUUID(),
  "Content-Type": "application/json",
};
async function api(path, body) {
  const response = await fetch(base + "/api" + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, path + ": " + await response.clone().text());
  return response.json();
}
const health = await api("/creation-test-health");
assert.equal(health.isolated, true);
assert.equal(health.assistantFixture, true);
await api("/creation-test-assistant-gate", { open: true });

const unique = crypto.randomUUID().slice(0, 8);
const projectId = crypto.randomUUID();
await api(`/creation/projects/${projectId}/commands`, {
  projectId,
  commandId: crypto.randomUUID(),
  type: "project.create",
  payload: { name: `Trace audit ${unique}` },
});
await api(`/creation/projects/${projectId}/open`, {});
const assistant = `/creation/projects/${projectId}/assistant`;
const turns = [];
for (const text of ["Audit turn", "Missing audit turn", "Corrupt audit turn", "Truncated audit turn"]) {
  const id = crypto.randomUUID();
  const response = await fetch(base + "/api" + assistant + "/turns", {
    method: "POST",
    headers,
    body: JSON.stringify({ id, text, runtime: "codex" }),
  });
  assert.equal(response.status, 200, await response.clone().text());
  await response.text();
  turns.push(id);
}
const conversationId = (await api(assistant)).conversationId;
const indexed = await api(`${assistant}/conversations/${conversationId}/trace`);
assert.deepEqual(indexed.turns.map((turn) => [turn.id, turn.status]), turns.map((id) => [id, "complete"]));

const projects = join(health.root, "projects");
let directory;
for (const name of await readdir(projects)) {
  try {
    const info = JSON.parse(await readFile(join(projects, name, "project.json"), "utf8"));
    if (info.id === projectId) directory = join(projects, name);
  } catch {}
}
assert.ok(directory, "project directory must exist under the isolated root");
const timing = join(directory, "agent-runs", "timing");
await mkdir(timing, { recursive: true });
const secret = `SENTINEL_USER_TEXT_${unique}`;
await writeFile(join(timing, `${turns[0]}.json`), JSON.stringify({
  summary: { calls: 0, measured: 0, turnSeconds: 1.2, callSeconds: 0, spawnSeconds: 0, workSeconds: 0, decomposed: 0, p50Seconds: null, p90Seconds: null },
  calls: [],
  memory: {
    mode: "shadow",
    envelope: { version: "v2", bytes: 812, sections: ["rules"], dropped: 1, injected: true },
    cards: [{ assetId: "asset-1", title: secret }],
    cardCount: 2,
    observations: [
      { status: "accepted", reason: "observation_accepted", assetRef: { assetId: "asset-1" }, fingerprint: "sha256:abc" },
      { status: "rejected", reason: "observation_asset_mismatch", assetRef: { assetId: "asset-2" }, fingerprint: "sha256:def" },
    ],
    observationCounts: { accepted: 1, rejected: 1 },
    activeObservations: 1,
    capability: {
      reason: "image_input_ready",
      modelSupportsImage: true,
      runtimeSupportsImage: true,
      policyEnabled: true,
      transport: "model-gateway",
      transportVersion: "inline-chat-v1",
    },
    model: "vision-agent",
    runtime: "default",
    snapshotSource: "full-render",
    fallback: { attachment: null, memory: "snapshot_fallback" },
    fallbackReason: null,
  },
  attachment: {
    enabled: true,
    reason: "image_input_ready",
    capability: { reason: "image_input_ready" },
    candidateCount: 2,
    candidates: [
      { assetId: "asset-1", status: "selected", reason: null, mimeType: "image/jpeg", bytes: 1917 },
      { assetId: "asset-2", status: "omitted", reason: "image_attachment_budget", mimeType: "image/png", bytes: 2400 },
    ],
    omitted: [{ assetId: "asset-2", status: "omitted", reason: "image_attachment_budget", mimeType: "image/png", bytes: 2400 }],
    selected: [{ assetId: "asset-1", revision: 1, fingerprint: "sha256:abc", mimeType: "image/jpeg", bytes: 1917 }],
    selectedCount: 1,
    totalBytes: 1917,
    truncated: false,
    model: "vision-agent",
    runtime: "default",
    fallbackReason: null,
  },
  ignored: { userText: secret },
}), "utf8");
await rm(join(timing, `${turns[1]}.json`), { force: true });
await writeFile(join(timing, `${turns[2]}.json`), "{not json", "utf8");
await writeFile(join(timing, `${turns[3]}.json`), JSON.stringify({
  memory: {
    mode: "auto",
    envelope: { version: "v2", bytes: 1200, sections: ["rules"], dropped: 2, injected: true },
    capability: { reason: "image_input_ready", modelSupportsImage: true, runtimeSupportsImage: true, policyEnabled: true },
    model: "vision-agent",
    runtime: "default",
    snapshotSource: "context-index",
    fallback: { memory: null },
    cardCount: 5,
    activeObservations: 2,
    observationCounts: { accepted: 2, rejected: 0 },
    observations: [],
    truncated: true,
  },
  attachment: {
    enabled: true,
    reason: "image_attachment_limit",
    candidateCount: 5,
    candidates: [],
    selectedCount: 1,
    totalBytes: 1800,
    truncated: true,
  },
}), "utf8");

const seeded = await api(`${assistant}/turns/${turns[0]}/audit`);
assert.deepEqual(Object.keys(seeded).sort(), ["attachment", "memory"]);
assert.equal(seeded.memory.mode, "shadow");
assert.equal(seeded.attachment.selectedCount, 1);
assert.equal(seeded.memory.cards, undefined);
assert.equal(seeded.attachment.selected, undefined);
assert.equal(seeded.memory.capability.transport, undefined);
assert.ok(!JSON.stringify(seeded).includes(secret), "audit API must not return stored user text");
assert.ok(!JSON.stringify(seeded).includes("data:image"), "audit API must not return data URIs");
assert.deepEqual(await api(`${assistant}/turns/${turns[1]}/audit`), {});
assert.deepEqual(await api(`${assistant}/turns/${turns[2]}/audit`), {});
const truncated = await api(`${assistant}/turns/${turns[3]}/audit`);
assert.equal(truncated.memory.truncated, true);
assert.equal(truncated.attachment.reason, "image_attachment_limit");

const copy = {
  "en-US": {
    title: "Memory and attachments audit",
    lines: [
      "Memory", "Mode: Shadow", "Envelope v2 · 812 B · 1 dropped", "Model: vision-agent", "Runtime: default",
      "Capability: Image input ready · model yes · runtime yes · policy yes",
      "Snapshot: full render", "Memory fallback: Memory snapshot fell back to full render",
      "Observations: 1 accepted, 1 rejected, 1 active, 2 cards",
      "asset-1 · Accepted · Observation accepted",
      "asset-2 · Rejected · Observation asset reference does not match",
      "Image attachments",
      "Reason: Image input ready · Selected 1 · 1917 B · 2 candidates",
      "asset-1 · Selected · image/jpeg · 1917 B",
      "asset-2 · Omitted · Image attachments exceeded the turn budget · image/png · 2400 B",
    ],
    truncated: ["Mode: Auto", "Reason: Attachment count limit reached · Selected 1 · 1800 B · 5 candidates", "Audit lists were truncated."],
  },
  "zh-CN": {
    title: "记忆与附件审计",
    lines: [
      "记忆", "模式：影子", "信封 v2 · 812 字节 · 丢弃 1", "模型：vision-agent", "运行时：default",
      "能力协商：图片输入已就绪 · 模型 是 · 运行时 是 · 策略 是",
      "快照：完整渲染", "记忆降级：记忆快照降级为完整渲染",
      "观察：接受 1，拒绝 1，活跃 1，卡片 2",
      "asset-1 · 已接受 · 观察已接受",
      "asset-2 · 已拒绝 · 观察素材引用不匹配",
      "图片附件",
      "原因：图片输入已就绪 · 已选 1 · 1917 字节 · 候选 2",
      "asset-1 · 已选 · image/jpeg · 1917 B",
      "asset-2 · 已省略 · 图片附件超出本轮预算 · image/png · 2400 B",
    ],
    truncated: ["模式：自动", "原因：附件数量已达上限 · 已选 1 · 1800 字节 · 候选 5", "审计列表已截断。"],
  },
};
const runtimes = [{
  id: "default", label: "Default", group: "default", modelSource: "settings",
  available: true, status: "ready", modelOverride: false, supportsSkills: true,
}];
const traceUrl = (turn) => `${base}/?${new URLSearchParams({
  traceProject: projectId, conversation: conversationId, turn, runtime: "opencode",
})}`;
const browser = await launchBrowser();
try {
  for (const locale of ["en-US", "zh-CN"]) {
    const words = copy[locale];
    const page = await browser.newPage({ locale, viewport: { width: 1440, height: 1000 } });
    page.setDefaultTimeout(15000);
    page.on("pageerror", (error) => assert.fail(error.message));
    await page.route(/\/assistant\/runtimes(?:\?.*)?$/, (route) => route.fulfill({ json: runtimes }));
    await page.addInitScript(([id, current]) => {
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", current);
      localStorage.setItem("opendirector.lastUnifiedFilesystemProject", id);
    }, [projectId, locale]);
    await page.goto(traceUrl(turns[0]));
    const audit = page.locator(`#turn-${turns[0]} .cw-trace-audit`);
    await audit.waitFor();
    assert.equal(await audit.locator("h2").textContent(), words.title);
    const text = await audit.innerText();
    for (const line of words.lines) assert.ok(text.includes(line), `${locale} audit missing ${line}\n${text}`);
    assert.ok(!text.includes(secret), "audit UI must not render stored user text");
    assert.ok(!(await page.locator("body").innerText()).includes(secret), "page must not render stored user text");
    async function openTurn(number) {
      const id = turns[number - 1];
      const statuses = [];
      const listener = (response) => {
        if (response.url().includes(`/turns/${id}/audit`)) statuses.push(response.status());
      };
      page.on("response", listener);
      await page.locator(".cw-trace-turnnav").getByRole("button", { name: String(number), exact: true }).click();
      await page.waitForFunction((target) => document.querySelector(`#turn-${target}`)?.open === true, id);
      const deadline = Date.now() + 10000;
      while (statuses.length === 0 && Date.now() < deadline)
        await new Promise((resolve) => setTimeout(resolve, 50));
      page.off("response", listener);
      assert.deepEqual(statuses, [200]);
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      return page.locator(`#turn-${id} .cw-trace-audit`);
    }
    assert.equal(await (await openTurn(2)).count(), 0);
    assert.equal(await (await openTurn(3)).count(), 0);
    const truncated = await openTurn(4);
    await truncated.waitFor();
    const truncatedText = await truncated.innerText();
    for (const line of words.truncated)
      assert.ok(truncatedText.includes(line), `${locale} truncated audit missing ${line}\n${truncatedText}`);
    await page.close();

    const single = await browser.newPage({ locale, viewport: { width: 1440, height: 1000 } });
    single.setDefaultTimeout(5000);
    single.on("pageerror", (error) => assert.fail(error.message));
    await single.addInitScript(([id, current]) => {
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", current);
      localStorage.setItem("opendirector.lastUnifiedFilesystemProject", id);
    }, [projectId, locale]);
    await single.route(/\/assistant\/traces\/[^/]+\/conversation$/, (route) => route.fulfill({ status: 404 }));
    let evidenceRequests = 0;
    let evidenceMode = "queued";
    let heldRoute;
    const failedEvidence = [];
    single.on("requestfailed", (request) => {
      if (request.url().endsWith("/evidence")) failedEvidence.push(request);
    });
    const evidence = (status, turn = turns[0], standalone = false) => {
      const job = { jobId: "pending-job", originTurnId: turn, status,
        phase: status === "queued" ? "queued" : status === "running" ? "poll" : "complete",
        failure: null, evidence: null, cancelRequested: false, remoteCancellation: "not_requested",
        adopted: false, asset: null, results: [] };
      return { turnId: turn, head: "head", coverage: "partial", gaps: standalone ? ["history"] : [],
        standaloneJobs: standalone ? [job] : [], operations: standalone ? [] : [{
          commandId: "command", commandType: "generation.submit", receiptStatus: "accepted",
          callIds: [], assetIds: [], missingJobIds: [], sources: ["job"], jobs: [job],
        }] };
    };
    await single.route(/\/turns\/[^/]+\/evidence$/, (route) => {
      evidenceRequests += 1;
      assert.equal(route.request().method(), "GET");
      const turn = decodeURIComponent(new URL(route.request().url()).pathname.split("/").at(-2));
      if (evidenceMode === "error") return route.fulfill({ status: 503, body: "busy" });
      if (evidenceMode === "conflict") return route.fulfill({ status: 409, body: "busy" });
      if (evidenceMode === "missing") return route.fulfill({ status: 404, body: "missing" });
      if (evidenceMode === "disconnect") return route.abort("failed");
      if (evidenceMode === "invalid") return route.fulfill({ json: [] });
      if (evidenceMode === "gap") return route.fulfill({ json: {
        turnId: turn, head: "head", coverage: "partial", gaps: ["conversation"], standaloneJobs: [], operations: [],
      } });
      if (evidenceMode === "conflicting") {
        const data = evidence("succeeded", turn);
        data.operations[0].jobs.push({ ...data.operations[0].jobs[0], status: "queued", phase: "queued" });
        return route.fulfill({ json: data });
      }
      if (evidenceMode === "replay" || evidenceMode === "replayDone") {
        const data = evidence(evidenceMode === "replay" ? "queued" : "succeeded", turn);
        data.operations[0].jobs[0].originTurnId = turns[1];
        return route.fulfill({ json: data });
      }
      if (evidenceMode === "held") { heldRoute = route; return; }
      if (evidenceMode === "empty") return route.fulfill({ json: {
        turnId: turn, head: "head", coverage: "partial", gaps: [], standaloneJobs: [], operations: [],
      } });
      return route.fulfill({ json: evidence(evidenceMode, turn, evidenceMode === "running") });
    });
    const waitForRequests = async (count) => {
      const deadline = Date.now() + 5000;
      while (evidenceRequests < count && Date.now() < deadline)
        await new Promise((resolve) => setTimeout(resolve, 20));
      assert.equal(evidenceRequests, count);
      await new Promise((resolve) => setTimeout(resolve, 50));
    };
    const advanceToRequest = async (ms) => {
      const count = evidenceRequests + 1;
      await single.clock.runFor(ms);
      await waitForRequests(count);
    };
    const showQueued = async () => {
      evidenceMode = "queued";
      await panel.locator("button").click();
      await panel.getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor();
    };
    const unavailable = () => panel.getByText(locale === "zh-CN" ? "暂时无法查询执行证据" : "Evidence unavailable", { exact: false });
    const completed = () => panel.getByText(locale === "zh-CN" ? "已完成" : "Completed", { exact: true });
    const singleUrl = (project, turn) => `${base}/?${new URLSearchParams({ traceProject: project, turn, runtime: "opencode" })}`;
    await single.clock.install();
    await single.goto(singleUrl(projectId, turns[0]));
    const panel = single.locator(".cw-trace-evidence");
    await panel.getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor().catch(async (error) => {
      console.error("Evidence requests:", evidenceRequests, "Page:", await single.locator("body").innerText());
      throw error;
    });
    await single.clock.pauseAt(new Date(Date.now() + 1000));
    evidenceMode = "error";
    const initialRequests = evidenceRequests;
    await advanceToRequest(5000);
    await unavailable().waitFor();
    evidenceMode = "succeeded";
    await advanceToRequest(11000);
    await completed().waitFor();
    assert.equal(evidenceRequests, initialRequests + 2);
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, initialRequests + 2);

    await showQueued();
    evidenceMode = "conflict";
    await advanceToRequest(5000);
    await unavailable().waitFor();
    evidenceMode = "error";
    let count = evidenceRequests;
    await single.clock.runFor(9999);
    assert.equal(evidenceRequests, count);
    await advanceToRequest(1);
    evidenceMode = "disconnect";
    count = evidenceRequests;
    await single.clock.runFor(19999);
    assert.equal(evidenceRequests, count);
    await advanceToRequest(1);
    evidenceMode = "running";
    count = evidenceRequests;
    await single.clock.runFor(39999);
    assert.equal(evidenceRequests, count);
    await advanceToRequest(1);
    await panel.getByText(locale === "zh-CN" ? "运行中" : "Running", { exact: true }).waitFor();
    evidenceMode = "error";
    await advanceToRequest(5000);
    await unavailable().waitFor();
    evidenceMode = "succeeded";
    count = evidenceRequests;
    await single.clock.runFor(9999);
    assert.equal(evidenceRequests, count);
    await advanceToRequest(1);
    await completed().waitFor();

    await showQueued();
    count = evidenceRequests;
    await single.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, value: true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, count);
    evidenceMode = "conflict";
    await single.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, value: false });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await waitForRequests(count + 1);
    await unavailable().waitFor();
    evidenceMode = "succeeded";
    await advanceToRequest(10000);
    await completed().waitFor();

    evidenceMode = "replay";
    await panel.locator("button").click();
    await panel.getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor();
    evidenceMode = "gap";
    await advanceToRequest(5000);
    await panel.getByText(locale === "zh-CN" ? "无法核实已保存的工具调用" : "Saved tool activity could not be verified", { exact: false }).waitFor();
    evidenceMode = "replayDone";
    await advanceToRequest(10000);
    await completed().waitFor();
    count = evidenceRequests;
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, count);

    evidenceMode = "conflicting";
    await panel.locator("button").click();
    await panel.getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor();
    evidenceMode = "succeeded";
    await advanceToRequest(5000);
    await completed().waitFor();

    await showQueued();
    evidenceMode = "invalid";
    await advanceToRequest(5000);
    await panel.getByText(locale === "zh-CN" ? "证据响应格式异常" : "Invalid evidence response", { exact: false }).waitFor();
    evidenceMode = "succeeded";
    await advanceToRequest(10000);
    await completed().waitFor();
    await showQueued();
    evidenceMode = "missing";
    await advanceToRequest(5000);
    await unavailable().waitFor();
    count = evidenceRequests;
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, count);
    evidenceMode = "empty";
    await panel.locator("button").click();
    await panel.getByText(locale === "zh-CN" ? "未找到关联操作" : "No linked operations", { exact: false }).waitFor();
    count = evidenceRequests;
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, count);

    await showQueued();
    evidenceMode = "held";
    count = evidenceRequests;
    await panel.locator("button").click();
    await waitForRequests(count + 1);
    const oldRoute = heldRoute;
    const failedBefore = failedEvidence.length;
    evidenceMode = "succeeded";
    await panel.locator("button").click();
    await completed().waitFor();
    await oldRoute.fulfill({ json: evidence("queued") }).catch(() => {});
    await new Promise((resolve) => setTimeout(resolve, 50));
    assert.ok(failedEvidence.length > failedBefore, "refresh must abort its previous in-flight read");
    await completed().waitFor();
    count = evidenceRequests;
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, count);

    await showQueued();
    evidenceMode = "held";
    count = evidenceRequests;
    await panel.locator("button").click();
    await waitForRequests(count + 1);
    const abandonedRoute = heldRoute;
    const failedAtNavigation = failedEvidence.length;
    const otherProject = crypto.randomUUID();
    evidenceMode = "error";
    await single.goto(singleUrl(otherProject, turns[0]));
    await unavailable().waitFor();
    await abandonedRoute.fulfill({ json: evidence("queued") }).catch(() => {});
    await new Promise((resolve) => setTimeout(resolve, 50));
    assert.ok(failedEvidence.length > failedAtNavigation, "navigation must abort the old in-flight read");
    evidenceMode = "empty";
    await advanceToRequest(10000);
    await panel.getByText(locale === "zh-CN" ? "未找到关联操作" : "No linked operations", { exact: false }).waitFor();
    count = evidenceRequests;
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, count, "another project must not inherit the old pending state");

    await showQueued();
    evidenceMode = "error";
    await single.goto(singleUrl(otherProject, turns[1]));
    await unavailable().waitFor();
    evidenceMode = "empty";
    await advanceToRequest(10000);
    await panel.getByText(locale === "zh-CN" ? "未找到关联操作" : "No linked operations", { exact: false }).waitFor();
    count = evidenceRequests;
    await single.clock.runFor(60000);
    assert.equal(evidenceRequests, count, "another turn must not inherit the old pending state");
    await single.close();

    const conversationPage = await browser.newPage({ locale, viewport: { width: 1440, height: 1000 } });
    conversationPage.setDefaultTimeout(5000);
    await conversationPage.addInitScript((current) => localStorage.setItem("opendirector.locale.v1", current), locale);
    let conversationReads = 0;
    let conversationMode = "queued";
    await conversationPage.route(/\/turns\/[^/]+\/evidence$/, (route) => {
      conversationReads += 1;
      assert.equal(route.request().method(), "GET");
      if (conversationMode === "error") return route.fulfill({ status: 503, body: "busy" });
      return route.fulfill({ json: evidence(conversationMode) });
    });
    await conversationPage.clock.install();
    await conversationPage.goto(traceUrl(turns[0]));
    const conversationPanel = conversationPage.locator(`#turn-${turns[0]} .cw-trace-evidence`);
    await conversationPanel.getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor();
    await conversationPage.clock.pauseAt(new Date(Date.now() + 1000));
    await conversationPage.locator(`#turn-${turns[0]} > summary`).click();
    await conversationPage.waitForFunction((id) => !document.getElementById(`turn-${id}`).open, turns[0]);
    await conversationPage.waitForFunction(() => document.querySelector(".cw-trace-turnnav button")?.getAttribute("aria-pressed") === "false");
    await new Promise((resolve) => setTimeout(resolve, 50));
    const closedReads = conversationReads;
    await conversationPage.clock.runFor(60000);
    assert.equal(conversationReads, closedReads, "a collapsed turn must pause evidence reads");
    await conversationPage.locator(`#turn-${turns[0]} > summary`).click();
    const reopenedDeadline = Date.now() + 5000;
    while (conversationReads === closedReads && Date.now() < reopenedDeadline)
      await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(conversationReads, closedReads + 1);
    await new Promise((resolve) => setTimeout(resolve, 50));
    conversationMode = "error";
    await conversationPage.clock.runFor(5000);
    await conversationPanel.getByText(locale === "zh-CN" ? "暂时无法查询执行证据" : "Evidence unavailable", { exact: false }).waitFor();
    conversationMode = "succeeded";
    await conversationPage.clock.runFor(11000);
    await conversationPanel.getByText(locale === "zh-CN" ? "已完成" : "Completed", { exact: true }).waitFor();
    const settledReads = conversationReads;
    await conversationPage.clock.runFor(60000);
    await new Promise((resolve) => setTimeout(resolve, 50));
    assert.equal(conversationReads, settledReads, "a completed turn with a completed Job must stop polling");
    await conversationPage.close();

    const streamingPage = await browser.newPage({ locale, viewport: { width: 1440, height: 1000 } });
    streamingPage.setDefaultTimeout(5000);
    await streamingPage.addInitScript((current) => localStorage.setItem("opendirector.locale.v1", current), locale);
    let turnStatus = "streaming";
    let indexMode = "normal";
    let streamEvidence = "empty";
    let streamReads = 0;
    let heldStreamRoute;
    await streamingPage.route(new RegExp(`/conversations/${conversationId}/trace$`), (route) => {
      if (indexMode === "error") return route.fulfill({ status: 503, body: "busy" });
      if (indexMode === "disconnect") return route.abort("failed");
      return route.fulfill({ json: {
        ...indexed, turns: indexed.turns.map((item) => item.id === turns[0] ? { ...item, status: turnStatus } : item),
      } });
    });
    await streamingPage.route(/\/turns\/[^/]+\/evidence$/, (route) => {
      streamReads += 1;
      if (streamEvidence === "empty") return route.fulfill({ json: {
        turnId: turns[0], head: "head", coverage: "partial", gaps: [], standaloneJobs: [], operations: [],
      } });
      if (streamEvidence === "held") { heldStreamRoute = route; return; }
      if (streamEvidence === "error") return route.fulfill({ status: 503, body: "busy" });
      return route.fulfill({ json: evidence(streamEvidence) });
    });
    await streamingPage.clock.install();
    await streamingPage.goto(traceUrl(turns[0]));
    const streamingPanel = streamingPage.locator(`#turn-${turns[0]} .cw-trace-evidence`);
    await streamingPanel.getByText(locale === "zh-CN" ? "未找到关联操作" : "No linked operations", { exact: false }).waitFor();
    await streamingPage.clock.pauseAt(new Date(Date.now() + 1000));
    streamEvidence = "queued";
    await streamingPage.clock.runFor(5000);
    await streamingPanel.getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor();
    const readsBeforeFinish = streamReads;
    turnStatus = "complete";
    await streamingPage.clock.runFor(2000);
    await streamingPage.locator(`#turn-${turns[0]} .is-turn-complete`).waitFor();
    const deadline = Date.now() + 5000;
    while (streamReads === readsBeforeFinish && Date.now() < deadline)
      await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(streamReads, readsBeforeFinish + 1);
    await new Promise((resolve) => setTimeout(resolve, 50));
    streamEvidence = "succeeded";
    await streamingPage.clock.runFor(5000);
    await streamingPanel.getByText(locale === "zh-CN" ? "已完成" : "Completed", { exact: true }).waitFor();
    const streamSettledReads = streamReads;
    await streamingPage.clock.runFor(60000);
    await new Promise((resolve) => setTimeout(resolve, 50));
    assert.equal(streamReads, streamSettledReads, "the finished turn must stop after its pending Job completes");

    turnStatus = "streaming";
    streamEvidence = "empty";
    await streamingPage.goto(traceUrl(turns[0]));
    await streamingPanel.getByText(locale === "zh-CN" ? "未找到关联操作" : "No linked operations", { exact: false }).waitFor();
    streamEvidence = "held";
    await streamingPage.clock.runFor(5000);
    const heldDeadline = Date.now() + 5000;
    while (!heldStreamRoute && Date.now() < heldDeadline)
      await new Promise((resolve) => setTimeout(resolve, 20));
    assert.ok(heldStreamRoute, "the queued Job read must be in flight when the turn ends");
    turnStatus = "complete";
    streamEvidence = "error";
    await streamingPage.clock.runFor(2000);
    await streamingPanel.getByText(locale === "zh-CN" ? "暂时无法查询执行证据" : "Evidence unavailable", { exact: false }).waitFor();
    await heldStreamRoute.fulfill({ json: evidence("queued") }).catch(() => {});
    streamEvidence = "succeeded";
    await streamingPage.clock.runFor(10000);
    await streamingPanel.getByText(locale === "zh-CN" ? "已完成" : "Completed", { exact: true }).waitFor();

    turnStatus = "streaming";
    streamEvidence = "queued";
    indexMode = "normal";
    await streamingPage.goto(traceUrl(turns[0]));
    await streamingPanel.getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor();
    indexMode = "error";
    const failedIndex = streamingPage.waitForResponse((response) => response.url().endsWith(`/conversations/${conversationId}/trace`)
      && response.status() === 503);
    await streamingPage.clock.runFor(2000);
    await failedIndex;
    await new Promise((resolve) => setTimeout(resolve, 50));
    indexMode = "disconnect";
    const disconnectedIndex = streamingPage.waitForEvent("requestfailed", {
      predicate: (request) => request.url().endsWith(`/conversations/${conversationId}/trace`),
    });
    await streamingPage.clock.runFor(4000);
    await disconnectedIndex;
    await new Promise((resolve) => setTimeout(resolve, 50));
    turnStatus = "complete";
    indexMode = "normal";
    await streamingPage.clock.runFor(8000);
    await streamingPage.locator(`#turn-${turns[0]} .is-turn-complete`).waitFor();
    await new Promise((resolve) => setTimeout(resolve, 50));
    streamEvidence = "succeeded";
    await streamingPage.clock.runFor(5000);
    await streamingPanel.getByText(locale === "zh-CN" ? "已完成" : "Completed", { exact: true }).waitFor();
    const afterIndexRecovery = streamReads;
    await streamingPage.clock.runFor(60000);
    await new Promise((resolve) => setTimeout(resolve, 50));
    assert.equal(streamReads, afterIndexRecovery, "a transient index error must not keep the turn live forever");

    turnStatus = "streaming";
    streamEvidence = "queued";
    indexMode = "error";
    const initialIndexError = streamingPage.waitForResponse((response) => response.url().endsWith(`/conversations/${conversationId}/trace`)
      && response.status() === 503);
    await streamingPage.goto(`${traceUrl(turns[0])}&live=1`);
    await initialIndexError;
    await streamingPage.locator(".cw-trace-evidence").getByText(locale === "zh-CN" ? "排队中" : "Queued", { exact: true }).waitFor();
    await new Promise((resolve) => setTimeout(resolve, 50));
    indexMode = "normal";
    await streamingPage.clock.runFor(4000);
    await streamingPage.locator(`#turn-${turns[0]} .is-turn-streaming`).waitFor();
    turnStatus = "complete";
    await streamingPage.clock.runFor(2000);
    await streamingPage.locator(`#turn-${turns[0]} .is-turn-complete`).waitFor();
    await new Promise((resolve) => setTimeout(resolve, 50));
    streamEvidence = "succeeded";
    await streamingPage.clock.runFor(5000);
    await streamingPanel.getByText(locale === "zh-CN" ? "已完成" : "Completed", { exact: true }).waitFor();
    const afterInitialRecovery = streamReads;
    await streamingPage.clock.runFor(60000);
    await new Promise((resolve) => setTimeout(resolve, 50));
    assert.equal(streamReads, afterInitialRecovery, "the initial index failure must recover and stop after completion");
    await streamingPage.close();
  }
} finally {
  await browser.close();
}
