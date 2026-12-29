import assert from "node:assert/strict";
import { launchBrowser } from "./engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const headers = { "X-OpenDirector-Request": "1" };
const health = await fetch(`${base}/api/creation-test-health`, { headers });
assert.ok(health.ok && (await health.json()).isolated, "Requires an isolated creation API");

const picture = {
  name: "replace-probe.png",
  mimeType: "image/png",
  buffer: Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAAQUlEQVR42u3OMQEAAAgDoJnc6BpjDyQgdWXm5wEECBAgQIAAAQIECBAgQIAAAQIECBAgQIAAAQIECBAgQIAAgW8LPAABAV/9nQ0AAAAASUVORK5CYII=",
    "base64",
  ),
};

const replacement = {
  name: "replace-probe-2.png",
  mimeType: "image/png",
  buffer: Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAACXBIWXMAAAABAAAAAQBPJcTWAAAAb0lEQVR4nO3PAQkAAAyEwO8feiyGCMIF0G0nxxc0IMcXNCDHFzQgxxc0IMcXNCDHFzQgxxc0IMcXNCDHFzQgxxc0IMcXNCDHFzQgxxc0IMcXNCDHFzQgxxc0IMcXNCDHFzQgxxc0IMcXNCDHFzSg9sFe4OIMD8UiAAAAAElFTkSuQmCC",
    "base64",
  ),
};

const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "en-US", viewport: { width: 1440, height: 900 } });
  await page.addInitScript(() => {
    try { localStorage.setItem("opendirector.modelSetup.v1", "dismissed"); } catch {}
  });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));

  const seed = await browser.newPage({ locale: "en-US" });
  await seed.route((url) => url.pathname === "/", (route) =>
    route.fulfill({ contentType: "text/html", body: "<html><body></body></html>" }));
  await seed.goto(`${base}/`);
  const project = await seed.evaluate(async () => {
    const { createDocument, createNode } = await import("/src/features/providers/model.ts");
    const { importWorkspaceDocument } = await import("/src/backend/workspace.ts");
    const { releaseBackendProject } = await import("/src/backend/projects.ts");
    const document = createDocument(`Media replace ${crypto.randomUUID().slice(0, 8)}`);
    const node = createNode("image", { x: 120, y: 120 }, { title: "Empty image" });
    document.nodes = [node];
    const saved = await importWorkspaceDocument(document);
    await releaseBackendProject();
    return { id: saved.id, node: node.id };
  });
  await seed.close();
  const nodeId = project.node;

  await page.goto(`${base}/ai-tool/ai-canvas/${project.id}`);
  await page.waitForFunction(() => {
    const workspace = document.querySelector(".cw-workspace");
    return workspace?.getAttribute("aria-busy") === "false" && !workspace.inert;
  });

  const node = page.locator(`.react-flow__node[data-id="${nodeId}"]`);
  await node.waitFor();
  await node.hover();
  const uploads = [];
  page.on("request", (request) => {
    if (request.method() === "PUT" && request.url().includes("/uploads/")) uploads.push(request.url());
  });
  let acknowledge;
  const reloaded = new Promise((resolve) => { acknowledge = resolve; });
  const commands = `**/api/creation/projects/${project.id}/commands`;
  await page.route(commands, async (route) => {
    const response = await route.fetch();
    const state = await (await fetch(`${base}/api/creation/projects/${project.id}`, { headers })).json();
    if (state.canvasItems.find((entry) => entry.id === nodeId)?.binding?.role === "material") await reloaded;
    await route.fulfill({ response }).catch(() => {});
  });
  const chooser = page.waitForEvent("filechooser");
  await node.getByRole("button", { name: /Upload image/i }).click();
  await (await chooser).setFiles(picture);
  let item = null;
  for (let attempt = 0; attempt < 120; attempt += 1) {
    const response = await fetch(`${base}/api/creation/projects/${project.id}`, { headers });
    const state = await response.json();
    item = state.canvasItems.find((entry) => entry.id === nodeId);
    if (item?.binding?.role === "material" && item?.binding?.objectRef?.assetId) break;
    await page.waitForTimeout(100);
  }
  assert.equal(uploads.length, 1, "replacing node media must upload its bytes exactly once, not keep a page-local preview");

  const snapshot = await (await fetch(`${base}/api/creation/projects/${project.id}`, { headers })).json();
  item = snapshot.canvasItems.find((entry) => entry.id === nodeId);
  assert.equal(item.binding.role, "material");
  const assetId = item.binding.objectRef.assetId;
  const asset = snapshot.assets.find((entry) => entry.id === assetId);
  assert.ok(asset, "the replaced media must be registered as an asset");
  assert.equal(asset.name, picture.name);

  const loading = new Set();
  page.on("request", (request) => loading.add(request));
  for (const event of ["requestfinished", "requestfailed"]) page.on(event, (request) => loading.delete(request));
  await page.reload({ waitUntil: "commit" });
  acknowledge();
  await page.waitForFunction(() => {
    const workspace = document.querySelector(".cw-workspace");
    return workspace?.getAttribute("aria-busy") === "false" && !workspace.inert;
  }).catch(async (error) => {
    console.error("reload did not finish:", await page.locator("body").innerText(), errors,
      [...loading].map((request) => `${request.method()} ${request.url()}`));
    throw error;
  });
  await page.unroute(commands);
  await page.waitForFunction((id) => {
    const image = document.querySelector(`.react-flow__node[data-id="${id}"] img`);
    return Boolean(image && image.complete && image.naturalWidth > 0);
  }, nodeId, { timeout: 20000 });
  assert.equal(await node.locator(".cw-placeholder-upload").count(), 0);
  assert.equal(await page.locator("dialog.cw-conflicts").count(), 0,
    "reloading before the save is acknowledged must not report a conflict with the same asset");
  const recovered = await (await fetch(`${base}/api/creation/projects/${project.id}`, { headers })).json();
  assert.equal(recovered.canvasItems.find((entry) => entry.id === nodeId).binding.objectRef.assetId, assetId);
  assert.equal(recovered.assets.length, snapshot.assets.length);
  assert.equal(uploads.length, 1, "reloading must not upload the same bytes again");
  assert.deepEqual(errors, []);

  await node.click({ button: "right" });
  const secondChooser = page.waitForEvent("filechooser");
  await page.getByRole("menuitem", { name: "Replace asset" }).click();
  await (await secondChooser).setFiles(replacement);
  let replaced = null;
  for (let attempt = 0; attempt < 120; attempt += 1) {
    const response = await fetch(`${base}/api/creation/projects/${project.id}`, { headers });
    const state = await response.json();
    const current = state.canvasItems.find((entry) => entry.id === nodeId);
    if (
      current?.binding?.role === "material" &&
      current.binding.objectRef?.assetId &&
      current.binding.objectRef.assetId !== assetId
    ) {
      replaced = state;
      break;
    }
    await page.waitForTimeout(100);
  }
  assert.ok(replaced, "replacing a registered asset must bind a new asset");
  assert.equal(uploads.length, 2, "each replacement uploads its bytes exactly once");
  const replacedItem = replaced.canvasItems.find((entry) => entry.id === nodeId);
  const replacedAsset = replaced.assets.find((entry) => entry.id === replacedItem.binding.objectRef.assetId);
  assert.equal(replacedAsset.name, replacement.name);

  await page.reload();
  await page.waitForFunction(() => {
    const workspace = document.querySelector(".cw-workspace");
    return workspace?.getAttribute("aria-busy") === "false" && !workspace.inert;
  });
  await page.waitForFunction((id) => {
    const image = document.querySelector(`.react-flow__node[data-id="${id}"] img`);
    return Boolean(image && image.complete && image.naturalWidth > 0);
  }, nodeId, { timeout: 20000 });
  const persisted = await (await fetch(`${base}/api/creation/projects/${project.id}`, { headers })).json();
  assert.equal(
    persisted.canvasItems.find((entry) => entry.id === nodeId).binding.objectRef.assetId,
    replacedItem.binding.objectRef.assetId,
  );
  assert.deepEqual(errors, []);

  const failing = await browser.newPage({ locale: "en-US", viewport: { width: 1440, height: 900 } });
  await failing.addInitScript(() => {
    try { localStorage.setItem("opendirector.modelSetup.v1", "dismissed"); } catch {}
  });
  failing.setDefaultTimeout(20000);
  const seedFailure = await browser.newPage({ locale: "en-US" });
  await seedFailure.route((url) => url.pathname === "/", (route) =>
    route.fulfill({ contentType: "text/html", body: "<html><body></body></html>" }));
  await seedFailure.goto(`${base}/`);
  const failureProject = await seedFailure.evaluate(async () => {
    const { createDocument, createNode } = await import("/src/features/providers/model.ts");
    const { importWorkspaceDocument } = await import("/src/backend/workspace.ts");
    const { releaseBackendProject } = await import("/src/backend/projects.ts");
    const document = createDocument(`Media failure ${crypto.randomUUID().slice(0, 8)}`);
    const node = createNode("image", { x: 120, y: 120 }, { title: "Empty image" });
    document.nodes = [node];
    const saved = await importWorkspaceDocument(document);
    await releaseBackendProject();
    return { id: saved.id, node: node.id };
  });
  await seedFailure.close();
  await failing.goto(`${base}/ai-tool/ai-canvas/${failureProject.id}`);
  await failing.waitForFunction(() => {
    const workspace = document.querySelector(".cw-workspace");
    return workspace?.getAttribute("aria-busy") === "false" && !workspace.inert;
  });
  const failingNode = failing.locator(`.react-flow__node[data-id="${failureProject.node}"]`);
  await failingNode.waitFor();
  await failingNode.hover();
  await failing.route("**/uploads/**", (route) =>
    route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "fixture upload failure" }) }));
  const failingChooser = failing.waitForEvent("filechooser");
  await failingNode.getByRole("button", { name: /Upload image/i }).click();
  await (await failingChooser).setFiles(picture);
  await failing.locator(".cw-toast [role=status], .cw-toast [role=alert]")
    .filter({ hasText: "fixture upload failure" }).waitFor();
  const failedSnapshot = await (await fetch(`${base}/api/creation/projects/${failureProject.id}`, { headers })).json();
  const failedItem = failedSnapshot.canvasItems.find((entry) => entry.id === failureProject.node);
  assert.ok(!failedItem.binding?.objectRef?.assetId, "a failed upload must not bind an asset");
  await failing.close();
  console.log("Replacing node media uploads and keeps the saved asset");
} finally {
  await browser.close();
}
