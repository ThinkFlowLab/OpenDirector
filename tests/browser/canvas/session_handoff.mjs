/** Explicit editing handoff saves drafts and canvas changes before transfer. */
import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };

async function call(path, body) {
  const response = await fetch(api + path, {
    headers,
    ...(body === undefined ? {} : { method: "POST", body: JSON.stringify(body) }),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
async function read(path, partition = "") {
  const response = await fetch(api + path, {
    headers: partition ? { ...headers, "X-OpenDirector-Client-Partition": partition } : headers,
  });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
async function until(readValue, matches, label, timeout = 15000) {
  const deadline = Date.now() + timeout;
  for (;;) {
    const value = await readValue();
    if (matches(value)) return value;
    assert.ok(Date.now() < deadline, `${label}: ${JSON.stringify(value)}`);
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}
async function createProject(name) {
  const id = crypto.randomUUID();
  await call(`/api/creation/projects/${id}/commands`, {
    projectId: id, commandId: crypto.randomUUID(), type: "project.create", payload: { name },
  });
  return { id };
}
async function addTextNode(page, projectId) {
  const itemId = crypto.randomUUID(), specId = crypto.randomUUID();
  const session = await page.evaluate(async () => (await import("/src/backend/api.ts")).sessionId);
  const response = await fetch(`${api}/api/creation/projects/${projectId}/commands`, {
    method: "POST",
    headers: { ...headers, "X-OpenDirector-Session": session },
    body: JSON.stringify({
      projectId,
      commandId: crypto.randomUUID(),
      type: "creation.batch",
      payload: { operations: [
        { type: "generationSpec.create", payload: { spec: { id: specId, projectId, kind: "text", purpose: "draft" } } },
        { type: "canvas.show", payload: { item: { id: itemId, projectId, kind: "text", title: "Handoff node",
          position: { x: 200, y: 100 }, binding: { role: "empty", draftSpec: { id: specId } } } } },
      ] },
    }),
  });
  assert.ok(response.ok, await response.clone().text());
  const batch = await response.json();
  assert.equal(batch.status, "applied", JSON.stringify(batch));
  await page.locator(`.react-flow__node[data-id="${itemId}"]`).waitFor();
  return itemId;
}

const browser = await launchBrowser();
try {
  for (const locale of ["en-US", "zh-CN"]) {
    const copy = locale === "zh-CN" ? {
      open: "在新标签页打开",
      request: "在此编辑",
      mode: "预览模式",
      saved: "已保存到本机",
      chat: "与 AI 对话",
      editorLabel: "消息内容",
      preparing: "正在保存当前修改，准备交接编辑权…",
      saveFailed: "另一个窗口保存失败",
      keptFailed: "保存失败，未交接编辑权",
      busy: "另一个窗口正在编辑或操作中",
      keptBusy: "由于当前窗口仍在编辑或拖动",
    } : {
      open: "Open in new tab",
      request: "Edit in this window",
      mode: "Preview mode",
      saved: "Saved on this device",
      chat: "Chat with AI",
      editorLabel: "Message content",
      preparing: "Saving your current changes before handing over editing…",
      saveFailed: "The other window could not save its changes",
      keptFailed: "Saving failed, so editing was not handed over",
      busy: "The other window is busy editing or dragging",
      keptBusy: "Editing was not handed over because this window was still editing or dragging",
    };
    const context = await browser.newContext({ locale, viewport: { width: 1280, height: 840 } });
    await context.addInitScript((value) => {
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", value);
      localStorage.setItem("opendirector.theme.v1", value === "en-US" ? "dark" : "light");
    }, locale);

    const assistantEditor = async (page, editable = true) => {
      const toggle = page.locator(".cw-chat-button");
      if (await toggle.getAttribute("aria-expanded") === "false") await toggle.click();
      const panel = page.locator("#canvas-assistant");
      await panel.waitFor({ state: "visible" });
      const editor = panel.getByRole("textbox", { name: copy.editorLabel, exact: true });
      await editor.waitFor();
      if (editable)
        await until(() => editor.getAttribute("aria-disabled"), (value) => value !== "true",
          "assistant composer must be ready", 20000);
      return { panel, editor };
    };
    const renameNode = async (page, currentTitle, nextTitle) => {
      const title = page.locator(".cw-node-title").filter({ hasText: currentTitle });
      await title.waitFor();
      await title.dblclick();
      const input = page.locator(".cw-node-title-input");
      await input.fill(nextTitle);
      await input.press("Enter");
    };
    const openEditor = async (url) => {
      const page = await context.newPage();
      page.setDefaultTimeout(20000);
      await page.goto(url);
      await page.getByText(copy.saved, { exact: true }).waitFor({ state: "attached" });
      await page.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      const { panel, editor } = await assistantEditor(page);
      return { page, panel, editor };
    };
    const partitionFor = (page) => page.evaluate(() => localStorage.getItem("opendirector.clientPartition.v1") ?? "");
    const openPreview = async (page) => {
      await page.locator(".cw-project-chevron").click();
      const row = page.locator(".cw-project-row").filter({ has: page.locator('[aria-checked="true"]') });
      await row.hover();
      const popup = context.waitForEvent("page", { timeout: 20000 });
      await row.getByTitle(copy.open, { exact: true }).click();
      const preview = await popup;
      await page.keyboard.press("Escape");
      preview.setDefaultTimeout(20000);
      const root = preview.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]');
      await root.getByText(copy.mode, { exact: true }).waitFor();
      return { page: preview, root };
    };

    try {
      // 1. Unsaved draft and canvas changes save before B takes ownership, even while requests are in flight.
      const first = await createProject(`Handoff save ${locale} ${crypto.randomUUID().slice(0, 8)}`);
      let { page: a, editor: editorA } = await openEditor(`${base}/projects/${first.id}`);
      const partition = await partitionFor(a);
      first.itemId = await addTextNode(a, first.id);
      const preview1 = await openPreview(a);
      const draftText = locale === "zh-CN" ? "第二句正在保存，天亮了我们就出发。" : "Second sentence saved before handoff.";
      const editedTitle = locale === "zh-CN" ? "交接前修改的节点" : "Edited before handoff";
      await renameNode(a, "Handoff node", editedTitle);
      await editorA.fill(draftText);
      const releaseCanvas = Promise.withResolvers(), releaseDraft = Promise.withResolvers();
      const canvasSeen = Promise.withResolvers(), draftSeen = Promise.withResolvers();
      const holdCanvas = async (route) => {
        if (route.request().method() === "POST" && (route.request().postData() ?? "").includes(editedTitle)) {
          canvasSeen.resolve();
          await releaseCanvas.promise;
        }
        await route.continue().catch(() => {});
      };
      const holdDraft = async (route) => {
        if (route.request().method() === "PUT" && (route.request().postData() ?? "").includes(draftText)) {
          draftSeen.resolve();
          await releaseDraft.promise;
        }
        await route.continue().catch(() => {});
      };
      const canvasPattern = `**/creation/projects/${first.id}/commands`;
      const draftPattern = `**/creation/projects/${first.id}/assistant/draft`;
      await context.route(canvasPattern, holdCanvas);
      await context.route(draftPattern, holdDraft);
      try {
        const requestButton = preview1.root.getByRole("button", { name: copy.request });
        await requestButton.click();
        await Promise.all([canvasSeen.promise, draftSeen.promise]);
        await preview1.root.getByText(copy.preparing, { exact: true }).waitFor();
        const preparing = preview1.root.locator(".cw-handoff-status");
        for (const viewport of [{ width: 1280, height: 840 }, { width: 1440, height: 900 }]) {
          await preview1.page.setViewportSize(viewport);
          await preview1.page.evaluate(() => new Promise(requestAnimationFrame));
          const preparingMetrics = await preparing.evaluate((element) => {
            const text = element.querySelector("span") ?? element;
            const style = getComputedStyle(text);
            return {
              text: element.textContent,
              title: element.getAttribute("title"),
              scrollWidth: text.scrollWidth,
              clientWidth: text.clientWidth,
              textOverflow: style.textOverflow,
              visible: element.getBoundingClientRect().width > 0,
            };
          });
          assert.equal(preparingMetrics.text, copy.preparing);
          assert.equal(preparingMetrics.title, copy.preparing);
          assert.equal(preparingMetrics.visible, true);
          assert.equal(preparingMetrics.textOverflow, "ellipsis");
          assert.ok(preparingMetrics.scrollWidth <= preparingMetrics.clientWidth + 1,
            `${locale} @ ${viewport.width}x${viewport.height}: handoff preparing text must be fully readable, not clipped: ${JSON.stringify(preparingMetrics)}`);
        }
        await preview1.page.setViewportSize({ width: 1280, height: 840 });
        assert.equal(await a.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "edit");
        assert.equal(await preview1.page.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "preview");
        await preview1.page.waitForTimeout(150);
        assert.equal(await preview1.page.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "preview",
          `${locale}: transfer must wait for the old window's saves`);
      } finally {
        releaseCanvas.resolve();
        releaseDraft.resolve();
        await context.unroute(canvasPattern, holdCanvas);
        await context.unroute(draftPattern, holdDraft);
      }
      await preview1.page.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').waitFor();
      const firstChat = await read(`/api/creation/projects/${first.id}/assistant`, partition);
      assert.equal(firstChat.draft, draftText, `${locale}: draft must be persisted before B edits`);
      const savedProject = await read(`/api/creation/projects/${first.id}`);
      assert.equal(savedProject.canvasItems.find((item) => item.id === first.itemId).title, editedTitle);
      await preview1.page.reload();
      await preview1.page.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      await preview1.page.locator(".cw-node-title").filter({ hasText: editedTitle }).waitFor();
      const { editor: editorB } = await assistantEditor(preview1.page);
      await until(() => editorB.textContent(), (text) => (text ?? "").includes(draftText),
        "draft must remain after reload in the new editor");

      // 2. Dragging in A rejects the transfer without losing either side, and a retry succeeds.
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').getByRole("button", { name: copy.request }).click();
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      await preview1.page.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').waitFor();
      const canvasBox = await a.locator(".cw-canvas-region").boundingBox();
      await a.mouse.move(canvasBox.x + canvasBox.width * 0.5, canvasBox.y + canvasBox.height * 0.75);
      await a.mouse.down();
      await until(() => a.getByTestId("canvas-workspace").getAttribute("data-canvas-interacting"),
        (value) => value === "true", "canvas interaction must be active");
      const busyButton = preview1.root.getByRole("button", { name: copy.request });
      await busyButton.click();
      const busyAlert = preview1.root.getByRole("alert");
      await busyAlert.waitFor();
      assert.ok((await busyAlert.innerText()).includes(copy.busy));
      assert.equal(await a.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "edit");
      await a.locator(".cw-toast").filter({ hasText: copy.keptBusy }).waitFor();
      await a.mouse.up();
      await until(() => a.getByTestId("canvas-workspace").getAttribute("data-canvas-interacting"),
        (value) => value !== "true", "canvas interaction must end");
      await busyButton.click();
      await preview1.page.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').waitFor();

      // 3. Save failure keeps A editing with local recovery; retry after reload transfers both changes.
      await a.getByRole("button", { name: copy.request }).click();
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      await preview1.page.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').waitFor();
      ({ editor: editorA } = await assistantEditor(a));
      const failedDraft = locale === "zh-CN" ? "保存失败也要保留这句台词" : "Keep this draft even when saving fails";
      const failedTitle = locale === "zh-CN" ? "保存失败也要保留画布" : "Canvas kept after save failure";
      let failDraft = true;
      const failDraftRoute = async (route) => {
        if (route.request().method() === "PUT" && (route.request().postData() ?? "").includes(failedDraft) && failDraft)
          return route.fulfill({ status: 503, json: { detail: "simulated draft failure" } });
        return route.continue();
      };
      const failCanvasRoute = async (route) => {
        if (route.request().method() === "POST" && (route.request().postData() ?? "").includes(failedTitle) && failDraft)
          return route.fulfill({ status: 503, json: { detail: "simulated canvas failure" } });
        return route.continue();
      };
      await context.route(draftPattern, failDraftRoute);
      await context.route(canvasPattern, failCanvasRoute);
      await editorA.fill(failedDraft);
      await renameNode(a, editedTitle, failedTitle);
      await a.waitForTimeout(60);
      const failButton = preview1.root.getByRole("button", { name: copy.request });
      await failButton.click();
      const failAlert = preview1.root.getByRole("alert");
      await failAlert.waitFor();
      assert.ok((await failAlert.innerText()).includes(copy.saveFailed),
        `${locale}: B must see the save failure reason: ${await failAlert.innerText()}`);
      assert.equal(await a.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "edit");
      await a.locator(".cw-toast").filter({ hasText: copy.keptFailed }).waitFor();
      await a.reload();
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      await a.locator(".cw-node-title").filter({ hasText: failedTitle }).waitFor();
      ({ editor: editorA } = await assistantEditor(a));
      await until(() => editorA.textContent(), (text) => (text ?? "").includes(failedDraft),
        "draft must be restored after reload following a failed handoff");
      failDraft = false;
      await context.unroute(draftPattern, failDraftRoute);
      await context.unroute(canvasPattern, failCanvasRoute);
      await failButton.click();
      await preview1.page.locator('[data-testid="canvas-workspace"][data-edit-mode="edit"]').waitFor();
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').waitFor();
      await until(() => read(`/api/creation/projects/${first.id}/assistant`, partition),
        (value) => value.draft === failedDraft, "retry after failure must save the draft");
      const retriedProject = await read(`/api/creation/projects/${first.id}`);
      assert.equal(retriedProject.canvasItems.find((item) => item.id === first.itemId).title, failedTitle);

      // 4. A late write after another window takes over returns 409 and keeps local input for preview reload.
      const late = await createProject(`Handoff late ${locale} ${crypto.randomUUID().slice(0, 8)}`);
      a = (await openEditor(`${base}/projects/${late.id}`)).page;
      await addTextNode(a, late.id);
      const lateEditor = (await assistantEditor(a)).editor;
      const lateDraft = locale === "zh-CN" ? "旧窗口还没保存的输入" : "Late draft from the old window";
      const lateTitle = locale === "zh-CN" ? "旧窗口本地画布" : "Late canvas title";
      const latePattern = `**/creation/projects/${late.id}/assistant/draft`;
      const lateCanvasPattern = `**/creation/projects/${late.id}/commands`;
      const releaseLate = Promise.withResolvers(), lateSeen = Promise.withResolvers();
      const releaseLateCanvas = Promise.withResolvers(), lateCanvasSeen = Promise.withResolvers();
      let lateStatus = 0, lateCanvasStatus = 0;
      const holdLate = async (route) => {
        if (route.request().method() === "PUT" && (route.request().postData() ?? "").includes(lateDraft)) {
          lateSeen.resolve();
          await releaseLate.promise;
        }
        const response = await route.fetch();
        if (route.request().method() === "PUT" && (route.request().postData() ?? "").includes(lateDraft))
          lateStatus = response.status();
        await route.fulfill({ response });
      };
      const holdLateCanvas = async (route) => {
        if (route.request().method() === "POST" && (route.request().postData() ?? "").includes(lateTitle)) {
          lateCanvasSeen.resolve();
          await releaseLateCanvas.promise;
        }
        const response = await route.fetch();
        if (route.request().method() === "POST" && (route.request().postData() ?? "").includes(lateTitle))
          lateCanvasStatus = response.status();
        await route.fulfill({ response });
      };
      await context.route(latePattern, holdLate);
      await context.route(lateCanvasPattern, holdLateCanvas);
      await lateEditor.fill(lateDraft);
      await renameNode(a, "Handoff node", lateTitle);
      await Promise.all([lateSeen.promise, lateCanvasSeen.promise]);
      const lateSessionResponse = await fetch(`${api}/api/creation/projects/${late.id}/edit-session`, {
        method: "POST",
        headers: { "X-OpenDirector-Request": "1", "X-OpenDirector-Session": crypto.randomUUID() },
      });
      assert.ok(lateSessionResponse.ok);
      assert.equal((await lateSessionResponse.json()).mode, "edit");
      releaseLate.resolve();
      releaseLateCanvas.resolve();
      await until(() => lateStatus, (status) => status === 409, "old draft request must be rejected with 409");
      await until(() => lateCanvasStatus, (status) => status === 409, "old canvas request must be rejected with 409");
      await context.unroute(latePattern, holdLate);
      await context.unroute(lateCanvasPattern, holdLateCanvas);
      const latePreview = a.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]');
      await latePreview.waitFor();
      await a.locator(".cw-node-title").filter({ hasText: lateTitle }).waitFor();
      const lateEditorInPreview = (await assistantEditor(a, false)).editor;
      await until(() => lateEditorInPreview.textContent(), (text) => (text ?? "").includes(lateDraft),
        "preview must keep the old window's unsaved draft");
      const lateServerChat = await read(`/api/creation/projects/${late.id}/assistant`, partition);
      assert.ok(!lateServerChat.draft.includes(lateDraft), "rejected old write must not overwrite server content");
      await a.reload();
      await a.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').waitFor();
      await a.locator(".cw-node-title").filter({ hasText: lateTitle }).waitFor();
      const reloadedLateEditor = (await assistantEditor(a, false)).editor;
      await until(() => reloadedLateEditor.textContent(), (text) => (text ?? "").includes(lateDraft),
        "preview reload must restore the locally kept draft");

      // Another browser partition must read only the server's saved content.
      const otherPartition = await browser.newContext({ locale, viewport: { width: 1280, height: 840 } });
      await otherPartition.addInitScript((value) => {
        localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
        localStorage.setItem("opendirector.locale.v1", value);
      }, locale);
      try {
        const otherPage = await otherPartition.newPage();
        otherPage.setDefaultTimeout(20000);
        await otherPage.goto(`${base}/projects/${late.id}`);
        await otherPage.locator('[data-testid="canvas-workspace"][data-edit-mode="preview"]').waitFor();
        await otherPage.locator(".cw-node-title").filter({ hasText: "Handoff node" }).waitFor();
        const otherEditor = (await assistantEditor(otherPage, false)).editor;
        await otherPage.waitForTimeout(300);
        assert.ok(!((await otherEditor.textContent()) ?? "").includes(lateDraft),
          `${locale}: another browser partition must not read this partition's draft`);
      } finally {
        await otherPartition.close();
      }
      console.log(`PASS ${locale}: save-before-handoff, busy, failure recovery, late 409 and partition isolation`);
    } finally {
      await context.close();
    }
  }
} finally {
  await browser.close();
}
