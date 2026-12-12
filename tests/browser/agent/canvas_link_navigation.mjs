import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const evidence = process.env.EVIDENCE_DIR;
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };

async function call(path, body) {
  const response = await fetch(api + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}

const browser = await launchBrowser();
const page = await browser.newPage({
  locale: "en-US",
  viewport: { width: 1600, height: 1000 },
  ...(evidence ? { recordVideo: { dir: evidence, size: { width: 1600, height: 1000 } } } : {}),
});
await page.addInitScript(() => {
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  localStorage.setItem("opendirector.locale.v1", "en-US");
});
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const shot = async (name) => {
  if (evidence) await page.screenshot({ path: `${evidence}/${name}.png` });
};

const health = await (
  await page.request.get(base + "/api/creation-test-health", {
    headers: { "X-OpenDirector-Request": "1" },
  })
).json();
assert.equal(health.isolated, true, "Never use real projects or model endpoints");
assert.equal(health.assistantFixture, true, "Requires creation_server.py --assistant-fixture");

const bootstrap = (url) => url.origin === new URL(base).origin && url.pathname === "/";
await page.route(bootstrap, (route) =>
  route.fulfill({ contentType: "text/html", body: "<html><body></body></html>" }),
);
await page.goto(base + "/");

const fixture = await page.evaluate(async () => {
  const { createDocument, createNode } = await import("/src/features/providers/model.ts");
  const { importWorkspaceDocument } = await import("/src/backend/workspace.ts");
  const { releaseBackendProject } = await import("/src/backend/projects.ts");
  const { creationClient, objectVersion } = await import("/src/backend/creationClient.ts");
  const destinationNode = createNode("text", { x: 120, y: 140 }, { title: "Destination item" });
  const destination = await importWorkspaceDocument({
    ...createDocument("Destination project"),
    nodes: [destinationNode],
    hiddenNodes: [],
    edges: [],
  });
  await releaseBackendProject();
  const first = createNode("text", { x: 120, y: 140 }, { title: "Finished note" });
  const saved = await importWorkspaceDocument({
    ...createDocument("Canvas links"),
    nodes: [first],
    hiddenNodes: [],
    edges: [],
  });
  const client = creationClient(saved.id);
  await client.command("asset.writeText", { name: "notes.md", text: "v1" });
  const asset = client.snapshot.assets.find((candidate) => candidate.name === "notes.md");
  const item = client.snapshot.canvasItems.find((candidate) => candidate.id === first.id);
  await client.command(
    "canvas.materialize",
    {
      itemId: item.id,
      asset: { assetId: asset.id, revision: asset.revision, fingerprint: asset.fingerprint, kind: asset.kind },
    },
    [objectVersion("canvas_item", item)],
  );
  await releaseBackendProject();
  return {
    id: saved.id,
    itemId: item.id,
    assetId: asset.id,
    destinationId: destination.id,
    destinationItemId: destinationNode.id,
  };
});
await page.unroute(bootstrap);

const url = `${base}/ai-tool/ai-canvas/${fixture.id}?creation=unified`;
const node = page.locator(`.react-flow__node[data-id="${fixture.itemId}"]`);
const panel = page.locator(".cw-assistant-panel:not([hidden])");
const actions = panel.getByRole("group", { name: "Canvas link actions" });
const visible = async () =>
  (await call(`/api/creation/projects/${fixture.id}`)).canvasItems.find(
    (candidate) => candidate.id === fixture.itemId,
  ).visible;
const send = async (text) => {
  await openChat();
  await panel.getByText("fixture-agent").first().waitFor();
  const before = await panel.locator(".cw-chat-markdown a, .cw-chat-markdown canvas-reference").count();
  const composer = panel.locator("[contenteditable=true]").first();
  await composer.fill(text);
  await panel.getByRole("button", { name: "Send message" }).click();
  await page.waitForFunction(
    (count) => document.querySelectorAll(".cw-assistant-panel .cw-chat-markdown a, .cw-assistant-panel .cw-chat-markdown canvas-reference").length > count,
    before,
  );
};
const selected = (id) =>
  page.waitForFunction(
    (target) => document.querySelectorAll(`.react-flow__node.selected[data-id="${target}"]`).length === 1,
    id,
  );

const lastLink = () => panel.getByText("Linked item", { exact: true }).last();
const openChat = async () => {
  if (!(await page.locator(".cw-assistant-panel").first().isVisible())) {
    await page.locator(".cw-chat-button").click();
  }
  await panel.waitFor();
};

try {
  await page.goto(url);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await openChat();
  await send("Canvas link: notes.md");
  await shot("01-reply-link-en");

  await lastLink().click();
  await selected(fixture.itemId);
  assert.equal(await visible(), true, "navigation must not change visibility");
  assert.equal(await actions.count(), 0, "a visible target needs no extra action");
  await shot("02-navigation-en");

  await page.reload();
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await openChat();
  await lastLink().waitFor();
  await lastLink().click();
  await selected(fixture.itemId);
  assert.equal(await visible(), true, "a reloaded reply keeps a working link");
  await shot("02b-navigation-after-reload-en");

  await page.evaluate(async ({ projectId, itemId }) => {
    const { creationClient, objectVersion } = await import("/src/backend/creationClient.ts");
    const client = creationClient(projectId);
    await client.refresh();
    const item = client.snapshot.canvasItems.find((candidate) => candidate.id === itemId);
    await client.command("canvas.hide", { itemId }, [objectVersion("canvas_item", item)]);
  }, { projectId: fixture.id, itemId: fixture.itemId });

  assert.equal(await node.count(), 0, "the target starts hidden");
  await lastLink().click();
  await actions.waitFor();
  assert.equal(await actions.getByRole("status").innerText(), "This link points to a hidden canvas item.");
  assert.equal(await node.count(), 0, "a navigation click must leave the target hidden");
  assert.equal(await visible(), false);
  await shot("03-hidden-hint-en");

  await actions.getByRole("button", { name: "Show it on the canvas" }).click();
  await node.waitFor();
  assert.equal(await visible(), true, "the explicit reveal applies canvas.show");
  await openChat();
  assert.equal(await lastLink().count(), 1, "the conversation survives a reveal");
  await shot("04-revealed-en");

  await page.evaluate(async ({ projectId, assetId }) => {
    const { createNode } = await import("/src/features/providers/model.ts");
    const { creationClient, objectVersion } = await import("/src/backend/creationClient.ts");
    const client = creationClient(projectId);
    await client.refresh();
    const asset = client.snapshot.assets.find((candidate) => candidate.id === assetId);
    const copy = createNode("text", { x: 620, y: 140 }, { title: "Second copy" });
    await client.command("canvas.show", {
      item: {
        id: copy.id,
        projectId,
        kind: "text",
        title: copy.data.title,
        position: copy.position,
        width: copy.width,
        height: copy.height,
        binding: { role: "empty" },
      },
    });
    const item = client.snapshot.canvasItems.find((candidate) => candidate.id === copy.id);
    await client.command(
      "canvas.materialize",
      {
        itemId: item.id,
        asset: { assetId: asset.id, revision: asset.revision, fingerprint: asset.fingerprint, kind: asset.kind },
      },
      [objectVersion("canvas_item", item)],
    );
  }, { projectId: fixture.id, assetId: fixture.assetId });

  await send("Canvas link: notes.md");
  await lastLink().click();
  await actions.waitFor();
  const options = actions.getByRole("button");
  assert.equal(await options.count(), 3, "an ambiguous link offers the asset and every canvas target");
  await shot("05-ambiguous-en");

  await actions.getByRole("button", { name: "Second copy" }).click();
  await page.waitForFunction(() => document.querySelectorAll(".react-flow__node.selected").length === 1);

  const removedNodeId = crypto.randomUUID();
  const conversationRoute = `**/api/creation/projects/${fixture.id}/assistant`;
  await page.route(conversationRoute, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const message of body.messages ?? []) {
      if (message.role !== "assistant" || !message.canvasLinks?.length) continue;
      message.canvasLinks = message.canvasLinks.map((link) => ({
        ...link,
        status: "focused",
        nodeId: removedNodeId,
        assetId: null,
        projectId: null,
        candidates: null,
        action: null,
      }));
    }
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await openChat();
  await lastLink().click();
  await actions.waitFor();
  assert.equal(
    await actions.getByRole("status").innerText(),
    "This linked item is not in the project.",
    "a removed target reports Missing without asking for a reveal",
  );
  assert.equal(await actions.getByRole("button").count(), 0);
  await shot("08-missing-en");
  await page.unroute(conversationRoute);
  await page.reload();
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await openChat();
  await lastLink().waitFor();

  await page.evaluate(async ({ projectId }) => {
    const { creationClient } = await import("/src/backend/creationClient.ts");
    const client = creationClient(projectId);
    await client.refresh();
    await client.command("asset.writeText", { name: "unplaced.md", text: "draft" });
  }, { projectId: fixture.id });

  await send("Canvas link: unplaced.md");
  await lastLink().click();
  await actions.waitFor();
  assert.equal(
    await actions.getByRole("status").innerText(),
    "This item is not on the canvas yet.",
  );
  await shot("05b-materialize-hint-en");
  const nodesBefore = await page.locator(".react-flow__node").count();
  await actions.getByRole("button", { name: "Add it to the canvas" }).click();
  await page.waitForFunction(
    (count) => document.querySelectorAll(".react-flow__node").length > count,
    nodesBefore,
  );
  await openChat();
  await shot("05c-materialized-en");

  await send("Canvas link: notes.md");
  await lastLink().click();
  await actions.waitFor();
  await actions.getByRole("button", { name: "Second copy" }).click();
  await page.waitForFunction(() => document.querySelectorAll(".react-flow__node.selected").length === 1);
  assert.equal(await actions.count(), 0);

  await page.evaluate(async ({ projectId }) => {
    const { createNode } = await import("/src/features/providers/model.ts");
    const { creationClient, objectVersion } = await import("/src/backend/creationClient.ts");
    const client = creationClient(projectId);
    await client.refresh();
    for (const [title, hide] of [["Same title", false], ["Same title", true]]) {
      const copy = createNode("text", { x: 420, y: 520 }, { title });
      await client.command("canvas.show", {
        item: {
          id: copy.id,
          projectId,
          kind: "text",
          title: copy.data.title,
          position: copy.position,
          width: copy.width,
          height: copy.height,
          binding: { role: "empty" },
        },
      });
      if (!hide) continue;
      await client.refresh();
      const item = client.snapshot.canvasItems.find((candidate) => candidate.id === copy.id);
      await client.command("canvas.hide", { itemId: copy.id }, [objectVersion("canvas_item", item)]);
    }
  }, { projectId: fixture.id });

  const crossProject = `project:${fixture.destinationId}/canvas:${fixture.destinationItemId}`;
  await send(`Canvas link: ${crossProject}`);
  await lastLink().click();
  await actions.waitFor();
  assert.equal(
    await actions.getByRole("status").innerText(),
    `This link points to another project. · ${fixture.destinationId}`,
  );
  await shot("07a-open-project-hint-en");
  const popup = page.waitForEvent("popup");
  await actions.getByRole("button", { name: "Open project" }).click();
  const opened = await popup;
  await opened.waitForLoadState("domcontentloaded");
  await opened.getByText("Saved on this device", { exact: true }).waitFor();
  await opened
    .locator(`.react-flow__node.selected[data-id="${fixture.destinationItemId}"]`)
    .waitFor();
  const destinationUrl = new URL(opened.url());
  assert.equal(destinationUrl.pathname, `/projects/${fixture.destinationId}`);
  assert.equal(
    destinationUrl.searchParams.get("focus"),
    null,
    "the routed focus is consumed once",
  );
  if (evidence) await opened.screenshot({ path: `${evidence}/07-open-project-en.png` });
  await opened.close();

  assert.deepEqual(errors, [], "the flow must not raise page errors");
  const chineseProject = await page.evaluate(async () => {
    const { createDocument, createNode } = await import("/src/features/providers/model.ts");
    const { importWorkspaceDocument } = await import("/src/backend/workspace.ts");
    const { releaseBackendProject } = await import("/src/backend/projects.ts");
    const { creationClient, objectVersion } = await import("/src/backend/creationClient.ts");
    const nodes = [
      createNode("text", { x: 120, y: 140 }, { title: "Finished note" }),
      createNode("text", { x: 620, y: 140 }, { title: "Second copy" }),
    ];
    const saved = await importWorkspaceDocument({
      ...createDocument("Canvas links zh"),
      nodes,
      hiddenNodes: [],
      edges: [],
    });
    const client = creationClient(saved.id);
    await client.command("asset.writeText", { name: "notes.md", text: "v1" });
    const asset = client.snapshot.assets.find((candidate) => candidate.name === "notes.md");
    for (const node of nodes) {
      const item = client.snapshot.canvasItems.find((candidate) => candidate.id === node.id);
      await client.command(
        "canvas.materialize",
        {
          itemId: item.id,
          asset: { assetId: asset.id, revision: asset.revision, fingerprint: asset.fingerprint, kind: asset.kind },
        },
        [objectVersion("canvas_item", item)],
      );
    }
    await releaseBackendProject();
    return saved.id;
  });
  const recording = page.video();
  await page.close();
  if (evidence && recording) await recording.saveAs(`${evidence}/canvas-links-en.webm`);

  const chinese = await browser.newPage({ locale: "zh-CN", viewport: { width: 1600, height: 1000 } });
  try {
    await chinese.addInitScript(() => {
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", "zh-CN");
    });
    chinese.setDefaultTimeout(20000);
    await chinese.goto(`${base}/ai-tool/ai-canvas/${chineseProject}?creation=unified`);
    await chinese.getByText("已保存到本机", { exact: true }).waitFor();
    if (!(await chinese.locator(".cw-assistant-panel").first().isVisible())) {
      await chinese.locator(".cw-chat-button").click();
    }
    const chinesePanel = chinese.locator(".cw-assistant-panel:not([hidden])");
    await chinesePanel.waitFor();
    await chinesePanel.getByText("fixture-agent").first().waitFor();
    const chineseComposer = chinesePanel.locator("[contenteditable=true]").first();
    await chineseComposer.fill("Canvas link: notes.md");
    await chinesePanel.getByRole("button", { name: "发送消息" }).click();
    await chinese.getByText("Linked item", { exact: true }).waitFor();
    await chinese.waitForTimeout(800);
    await chinese.getByText("Linked item", { exact: true }).last().click();
    const chineseActions = chinesePanel.getByRole("group", { name: "画布链接操作" });
    await chineseActions.waitFor();
    assert.equal(await chineseActions.getByRole("status").innerText(), "该链接匹配多个画布对象。");
    assert.equal(await chineseActions.getByRole("button").count(), 3);
    if (evidence) await chinese.screenshot({ path: `${evidence}/06-ambiguous-zh-CN.png` });
  } finally {
    await chinese.close();
  }
} finally {
  await browser.close();
}
