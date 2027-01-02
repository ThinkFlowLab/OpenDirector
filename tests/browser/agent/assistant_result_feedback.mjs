import test from "node:test";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { launchBrowser } from "../engine.mjs";

test("assistant_result_feedback", async () => {
  const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5180";
  const evidence = process.env.EVIDENCE_DIR;
  if (evidence) await mkdir(evidence, { recursive: true });
  const setupSession = crypto.randomUUID();
  let clientPartition = "";
  async function api(path, { body, method = body ? "POST" : "GET", session = setupSession } = {}) {
    const response = await fetch(base + "/api" + path, {
      method,
      headers: {
        "X-OpenDirector-Request": "1", "X-OpenDirector-Session": session,
        "X-OpenDirector-Client-Partition": clientPartition,
        "Content-Type": "application/json",
      },
      ...(body && { body: JSON.stringify(body) }),
    });
    assert.ok(response.ok, await response.clone().text());
    return response.status === 204 ? null : response.json();
  }
  async function until(read, matches, label) {
    const deadline = Date.now() + 20000;
    for (;;) {
      const value = await read();
      if (matches(value)) return value;
      assert.ok(Date.now() < deadline, label);
      await new Promise(resolve => setTimeout(resolve, 80));
    }
  }
  const health = await api("/creation-test-health");
  assert.ok(health.isolated && health.assistantFixture);
  const model = (await api("/model-configs")).find(item => item.modelId === "fixture-image");
  assert.ok(model);
  const projectId = crypto.randomUUID(), specId = crypto.randomUUID(), itemId = crypto.randomUUID();
  const root = `/creation/projects/${projectId}`;
  const command = (type, payload, expectedVersions = [], session = setupSession) => api(root + "/commands", {
    body: { commandId: crypto.randomUUID(), projectId, type, payload, expectedVersions }, session,
  });
  await command("project.create", { name: `Result feedback ${projectId.slice(0, 8)}` });
  await api(root + "/open", { body: {} });
  assert.equal((await command("creation.batch", { operations: [
    { type: "generationSpec.create", payload: { spec: {
      id: specId, projectId, kind: "image", purpose: "generation", modelConfigId: model.id, prompt: "A purple frame",
    } } },
    { type: "canvas.show", payload: { item: {
      id: itemId, projectId, kind: "image", title: "Feedback source",
      position: { x: 420, y: 260 }, binding: { role: "generation", objectRef: { id: specId } },
    } } },
  ] })).status, "applied");
  await api(`/creation/sessions/${setupSession}`, { method: "DELETE" });

  const browser = await launchBrowser();
  let context;
  let video;
  try {
    context = await browser.newContext({
      locale: "en-US", viewport: { width: 1440, height: 1000 },
      ...(evidence ? { recordVideo: { dir: evidence, size: { width: 1440, height: 1000 } } } : {}),
    });
    const page = await context.newPage();
    video = page.video();
    page.setDefaultTimeout(20000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.addInitScript(() => {
      if (!localStorage.getItem("opendirector.modelSetup.v1"))
        localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", "en-US");
    });
    await page.goto(`${base}/ai-tool/ai-canvas/${projectId}`);
    await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
    clientPartition = await page.evaluate(() =>
      localStorage.getItem("opendirector.clientPartition.v1") ?? "");
    const mode = key => page.getByTestId(`workspace-mode-${key}`);
    await mode("agent").click();
    const assistant = page.locator("#canvas-assistant");
    const editor = assistant.getByRole("textbox", { name: "Message content", exact: true });
    const conversation = () => api(root + "/assistant");
    await until(conversation, c => !!c.modelSelections.agent, "The Agent model must be ready");
    const cardFor = result => assistant.locator(`.cw-chat-result[data-result-id="${result.id}"]`);
    const cardReason = card => card.locator(".cw-chat-result-reason");
    const turnFeedback = (turnId) => api(`${root}/assistant/turns/${turnId}/result-feedback`);
    const snapshotResult = (snapshot, resultId) => snapshot.results.find(item => item.id === resultId);
    async function sendPrompt(prompt, expectedResults) {
      const before = await conversation();
      await api("/creation-test-gate", { body: { open: false } });
      await editor.fill(prompt);
      await assistant.getByRole("button", { name: "Send message", exact: true }).click();
      const turn = await until(conversation,
        c => c.messages.length === before.messages.length + 2 && c.messages.at(-1)?.status === "complete",
        "The Agent reply must finish");
      const turnId = turn.messages.at(-2).id;
      assert.equal((await api(root)).results.length, expectedResults - 1);
      await api("/creation-test-gate", { body: { open: true } });
      const snapshot = await until(() => api(root), s => s.results.length === expectedResults,
        "The generated result must commit");
      const result = snapshot.results.at(-1);
      const card = cardFor(result);
      await card.waitFor();
      return { turnId, result, card, snapshot };
    }
    async function waitFeedback(resultId, decision, code, detail) {
      return until(() => api(root), snapshot => {
        const feedback = snapshotResult(snapshot, resultId)?.feedback;
        return feedback?.decision === decision &&
          (code === undefined ? feedback.reason == null : feedback.reason?.code === code &&
            (detail === undefined || feedback.reason?.detail === detail));
      }, `Result ${resultId} must record ${decision} feedback`);
    }
    async function setLocale(locale) {
      const current = await page.locator("html").getAttribute("lang");
      if (current === locale) return;
      await page.getByRole("button", { name: current === "zh-CN" ? "设置" : "Settings", exact: true }).click();
      const dialog = page.locator("#settings-dialog");
      await dialog.getByRole("button", { name: current === "zh-CN" ? "通用" : "General", exact: true }).click();
      await page.locator("#settings-language").selectOption(locale);
      await page.locator(".cw-settings-close").click();
      await until(() => page.locator("html").getAttribute("lang"), value => value === locale,
        "The interface language must change");
    }

    const first = await sendPrompt("Result card: candidate_only", 1);
    const { result: r1, card: c1, turnId: t1 } = first;
    assert.equal((await api(root)).generationSpecs[0].currentResultId, null);
    assert.equal(await c1.getAttribute("data-result-status"), "candidate");

    const preview = await context.newPage();
    try {
      await preview.goto(page.url());
      const workspace = preview.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"][aria-busy="false"]');
      await workspace.waitFor();
      await preview.getByTestId("workspace-mode-agent").click();
      const readOnlyCard = preview.locator(`.cw-chat-result[data-result-id="${r1.id}"]`);
      await readOnlyCard.waitFor();
      assert.ok(await readOnlyCard.getByRole("combobox", { name: "Reason (optional)" }).isDisabled());
      assert.ok(await readOnlyCard.getByRole("button", { name: "Adopt", exact: true }).isDisabled());
      assert.ok(await readOnlyCard.getByRole("button", { name: "Reject", exact: true }).isDisabled());
    } finally {
      await preview.close();
    }

    let injected = false;
    const commandPath = `**/api${root}/commands`;
    await page.route(commandPath, async route => {
      if (injected) return route.continue();
      injected = true;
      const body = route.request().postDataJSON();
      await route.fulfill({ json: {
        commandId: body.commandId, projectId, status: "rejected",
        eventCursor: (await api(root)).eventCursor, changed: [],
        issues: [{ code: "invalid_input", message: "Injected result rejection" }],
      } });
    });
    const c1Reject = c1.getByRole("button", { name: "Reject", exact: true });
    await c1Reject.click();
    await c1.getByRole("alert").waitFor();
    assert.match(await c1.getByRole("alert").textContent(), /Injected result rejection/);
    assert.equal(snapshotResult(await api(root), r1.id).feedback ?? null, null);
    assert.equal(await c1.getAttribute("data-result-status"), "candidate");
    await page.unroute(commandPath);
    await c1Reject.click();
    await waitFeedback(r1.id, "rejected", undefined);
    await until(() => c1.getAttribute("data-result-status"), status => status === "rejected",
      "Rejecting a candidate must update its card");
    assert.equal(await cardReason(c1).count(), 0);
    const f1 = await turnFeedback(t1);
    assert.equal(f1.turnId, t1);
    assert.equal(f1.summary.decision, "rejected");
    assert.equal(f1.summary.resultId, r1.id);
    assert.equal(f1.summary.jobId, r1.jobId);
    assert.equal(f1.summary.reason ?? null, null);

    await setLocale("zh-CN");
    assert.match(await c1.textContent(), /已否决/);
    assert.equal(await c1.getByRole("button", { name: "采纳", exact: true }).count(), 1);
    assert.equal(await c1.getByRole("button", { name: "否决", exact: true }).count(), 1);
    assert.deepEqual(
      (await c1.getByRole("combobox", { name: "原因（可选）" }).locator("option").allTextContents()).map(text => text.trim()),
      ["不填写原因", "忽略指令", "质量不佳", "内容重复", "文字错误", "画面模糊", "无法生成", "速度太慢", "忽略参考内容", "其他"],
    );
    if (evidence) await page.screenshot({ path: join(evidence, "result-feedback-zh.png") });
    await setLocale("en-US");

    const second = await sendPrompt("Result card: candidate_only", 2);
    const { result: r2, card: c2, turnId: t2 } = second;
    assert.equal(await c2.getAttribute("data-result-status"), "candidate");
    assert.deepEqual(
      (await c2.getByRole("combobox", { name: "Reason (optional)" }).locator("option").allTextContents()).map(text => text.trim()),
      ["No reason", "Ignored instruction", "Poor quality", "Duplicate content", "Text error", "Blurry", "Unable to generate", "Too slow", "Ignored reference", "Other"],
    );
    await c2.getByRole("combobox", { name: "Reason (optional)" }).selectOption("other");
    await c2.getByRole("textbox", { name: "Describe the reason", exact: true }).fill("Hidden Other detail");
    await c2.getByRole("combobox", { name: "Reason (optional)" }).selectOption("poor_quality");
    assert.equal(await c2.getByRole("textbox", { name: "Describe the reason", exact: true }).count(), 0);
    await c2.getByRole("combobox", { name: "Reason (optional)" }).selectOption("other");
    assert.equal(await c2.getByRole("textbox", { name: "Describe the reason", exact: true }).inputValue(), "");
    await c2.getByRole("combobox", { name: "Reason (optional)" }).selectOption("poor_quality");
    let r2Command;
    const capturePath = `**/api${root}/commands`;
    await page.route(capturePath, async route => {
      r2Command = route.request().postDataJSON();
      await route.continue();
    });
    await c2.getByRole("button", { name: "Reject", exact: true }).click();
    await waitFeedback(r2.id, "rejected", "poor_quality");
    await page.unroute(capturePath);
    assert.equal(r2Command.type, "result.reject");
    assert.deepEqual(r2Command.payload.reason, { code: "poor_quality" });
    const storedR2 = snapshotResult(await api(root), r2.id);
    assert.equal(storedR2.feedback.decision, "rejected");
    assert.equal(storedR2.feedback.reason.code, "poor_quality");
    assert.equal(storedR2.feedback.reason.detail ?? null, null);
    await until(() => c2.getAttribute("data-result-status"), status => status === "rejected",
      "The reasoned rejection must update its card");
    await cardReason(c2).waitFor();
    assert.equal((await cardReason(c2).textContent()).trim(), "Reason: Poor quality");
    assert.equal(await c2.getByRole("combobox", { name: "Reason (optional)" }).inputValue(), "");
    await setLocale("zh-CN");
    assert.equal((await cardReason(c2).textContent()).trim(), "原因：质量不佳");
    await setLocale("en-US");
    const f2 = await turnFeedback(t2);
    assert.equal(f2.summary.decision, "rejected");
    assert.equal(f2.summary.resultId, r2.id);
    assert.equal(f2.summary.reason.code, "poor_quality");
    assert.equal(f2.summary.reason.detail ?? null, null);

    const third = await sendPrompt("Result card: candidate_only", 3);
    const { result: r3, card: c3, turnId: t3 } = third;
    await c3.getByRole("combobox", { name: "Reason (optional)" }).selectOption("other");
    await c3.getByRole("textbox", { name: "Describe the reason", exact: true }).fill("Wrong style");
    await c3.getByRole("button", { name: "Reject", exact: true }).click();
    await waitFeedback(r3.id, "rejected", "other", "Wrong style");
    await until(() => c3.getAttribute("data-result-status"), status => status === "rejected",
      "The custom reason rejection must update its card");
    await cardReason(c3).waitFor();
    assert.equal((await cardReason(c3).textContent()).trim(), "Reason: Other · Wrong style");
    const f3 = await turnFeedback(t3);
    assert.equal(f3.summary.decision, "rejected");
    assert.equal(f3.summary.reason.code, "other");
    assert.equal(f3.summary.reason.detail, "Wrong style");
    if (evidence) await page.screenshot({ path: join(evidence, "result-feedback-en.png") });

    const fourth = await sendPrompt("Result card: if_current", 4);
    const { result: r4, card: c4, turnId: t4 } = fourth;
    assert.equal((await api(root)).generationSpecs[0].currentResultId, r4.id);
    assert.equal(await c4.getAttribute("data-result-status"), "current");
    await c4.getByRole("button", { name: "View on canvas", exact: true }).click();
    const node = page.locator(`.react-flow__node[data-id="${itemId}"]`);
    await node.locator("img.cw-image-preview").waitFor();
    const hash = await node.locator("img.cw-image-preview").evaluate(async image => {
      await image.decode();
      const bytes = await (await fetch(image.currentSrc)).arrayBuffer();
      return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
        value => value.toString(16).padStart(2, "0")).join("");
    });
    assert.equal("sha256:" + hash, r4.asset.fingerprint);
    await mode("agent").click();
    await c4.getByRole("combobox", { name: "Reason (optional)" }).selectOption("unable_to_generate");
    await c4.getByRole("button", { name: "Reject", exact: true }).click();
    await waitFeedback(r4.id, "rejected", "unable_to_generate");
    await until(() => c4.getAttribute("data-result-status"), status => status === "rejected",
      "Rejecting the adopted result must update its card");
    const afterReject = await api(root);
    assert.equal(afterReject.generationSpecs[0].currentResultId, null);
    assert.equal((await cardReason(c4).textContent()).trim(), "Reason: Unable to generate");
    await mode("canvas").click();
    await until(() => node.locator("img.cw-image-preview").count(), count => count === 0,
      "Rejecting the adopted result must clear the canvas image");
    assert.ok(await node.locator(".cw-node-placeholder").count() > 0);
    const f4 = await turnFeedback(t4);
    assert.equal(f4.summary.decision, "rejected");
    assert.equal(f4.summary.reason.code, "unable_to_generate");
    await mode("agent").click();

    const fifth = await sendPrompt("Result card: candidate_only", 5);
    const { result: r5, card: c5, turnId: t5 } = fifth;
    assert.equal(await c5.getAttribute("data-result-status"), "candidate");
    await c5.getByRole("button", { name: "Adopt", exact: true }).click();
    await until(() => api(root), snapshot => snapshot.generationSpecs[0].currentResultId === r5.id &&
      snapshotResult(snapshot, r5.id)?.feedback == null, "One-click adopt must select the result");
    await until(() => c5.getAttribute("data-result-status"), status => status === "current",
      "Adopting a candidate must update its card");
    assert.equal(await cardReason(c5).count(), 0);
    const f5 = await turnFeedback(t5);
    assert.equal(f5.summary.decision, "adopted");
    assert.equal(f5.summary.resultId, r5.id);
    assert.equal(f5.summary.reason ?? null, null);

    const sixth = await sendPrompt("Result card: candidate_only", 6);
    const { result: r6, card: c6, turnId: t6 } = sixth;
    await c6.getByRole("combobox", { name: "Reason (optional)" }).selectOption("other");
    await c6.getByRole("textbox", { name: "Describe the reason", exact: true }).fill("Picked for final cut");
    await c6.getByRole("button", { name: "Adopt", exact: true }).click();
    await waitFeedback(r6.id, "adopted", "other", "Picked for final cut");
    await until(() => c6.getAttribute("data-result-status"), status => status === "current",
      "Adopting with a reason must update its card");
    await cardReason(c6).waitFor();
    assert.equal((await cardReason(c6).textContent()).trim(), "Reason: Other · Picked for final cut");
    const f6 = await turnFeedback(t6);
    assert.equal(f6.summary.decision, "adopted");
    assert.equal(f6.summary.reason.code, "other");
    assert.equal(f6.summary.reason.detail, "Picked for final cut");
    if (evidence) await page.screenshot({ path: join(evidence, "result-feedback-adopted.png") });
    await c5.getByRole("button", { name: "Adopt", exact: true }).click();
    await until(() => api(root), snapshot => snapshot.generationSpecs[0].currentResultId === r5.id,
      "Adopting an earlier candidate must change the current result");
    await c6.getByRole("combobox", { name: "Reason (optional)" }).selectOption("");
    await c6.getByRole("button", { name: "Adopt", exact: true }).click();
    await until(() => api(root), snapshot => snapshot.generationSpecs[0].currentResultId === r6.id,
      "Reasonless re-adoption must restore the result as current");
    await until(() => cardReason(c6).count(), count => count === 0,
      "Reasonless re-adoption must not display the earlier adoption reason");
    const storedAfter = snapshotResult(await api(root), r6.id);
    assert.equal(storedAfter.feedback.decision, "adopted");
    assert.equal(storedAfter.feedback.reason.code, "other");
    assert.equal(storedAfter.feedback.reason.detail, "Picked for final cut");
    const f6Final = await turnFeedback(t6);
    assert.equal(f6Final.summary.decision, "adopted");
    assert.equal(f6Final.summary.resultId, r6.id);
    assert.equal(f6Final.summary.reason ?? null, null);
    assert.equal(f6Final.results.find(row => row.resultId === r6.id)?.reason ?? null, null);
    assert.deepEqual(errors, []);

    const chats = await conversation();
    await page.goto(`${base}/?${new URLSearchParams({
      traceProject: projectId, conversation: chats.conversationId, turn: t2, runtime: "default",
    })}`);
    const traceFeedback = page.locator(".cw-trace-feedback");
    await traceFeedback.waitFor();
    assert.equal((await traceFeedback.locator("h2").textContent()).trim(), "Result feedback");
    const summary = traceFeedback.locator(".cw-trace-feedback-summary");
    assert.equal(await summary.getAttribute("data-decision"), "rejected");
    assert.match(await summary.textContent(), /Poor quality/);
    assert.match(await summary.textContent(), new RegExp(r2.id));
    assert.match(await summary.textContent(), new RegExp(r2.jobId));
    assert.doesNotMatch(await traceFeedback.textContent(), /Hidden Other detail/);
    await context.close();
    context = undefined;

    if (evidence && video) {
      const source = await video.path();
      const target = join(evidence, "assistant_result_feedback.mp4");
      execFileSync("ffmpeg", [
        "-y", "-i", source, "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", target,
      ], { stdio: "ignore" });
      console.log("Evidence recording:", target);
    }
    console.log("PASS result feedback: unreasoned, fixed, custom and adopted reasons, read-only, bilingual, canvas sync and turn feedback");
  } finally {
    if (context) await context.close();
    await browser.close();
  }
});
