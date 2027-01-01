import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";
import { readSuppressedSessionDeletes, releasePageSession, suppressSessionDelete, trackPageHeader } from "../support/desktopSession.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5180";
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
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
const health = await api("/creation-test-health");
assert.equal(health.isolated, true);
const projectId = crypto.randomUUID();
const root = `/creation/projects/${projectId}`;
await api(root + "/commands", {
  projectId,
  commandId: crypto.randomUUID(),
  type: "project.create",
  payload: { name: `Desktop session switch ${projectId.slice(0, 8)}` },
});
const browser = await launchBrowser();
let page;
const openStatuses = [];
try {
  page = await browser.newPage({ locale: "en-US", viewport: { width: 1720, height: 900 } });
  page.setDefaultTimeout(15000);
  await page.route(/\/assistant\/runtimes(?:\?.*)?$/, (route) =>
    route.fulfill({ json: [{
      id: "default", label: "Default", group: "default", modelSource: "settings",
      available: true, status: "ready", modelOverride: false, supportsSkills: true,
    }] }),
  );
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  });
  const readPageHeader = trackPageHeader(page);
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}`);
  await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
  assert.equal(await page.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "edit");

  page.on("response", (response) => {
    if (response.url().endsWith(`${root}/open-canvas`)) openStatuses.push(response.status());
  });
  await page.addInitScript(() => {
    window.opendirectorDesktop = { registerSession() {}, setLocale() {}, setExporting() {} };
    const markDesktop = () => {
      document.documentElement.dataset.desktopChrome = "";
      document.documentElement.dataset.desktopPlatform = "darwin";
    };
    if (document.documentElement) markDesktop();
    else window.addEventListener("DOMContentLoaded", markDesktop, { once: true });
  });
  const pageHeader = readPageHeader();
  const session = await releasePageSession({ page, base, pageHeader });
  const sessionPath = await suppressSessionDelete(page, session);
  await page.reload();
  await page.locator('.cw-workspace[data-desktop-sidebar="closed"][aria-busy="false"]').waitFor();
  const suppressedDeletes = await readSuppressedSessionDeletes(page);
  assert.equal(suppressedDeletes.length, 1, "old page keepalive session release must be suppressed during reload");
  assert.deepEqual(suppressedDeletes[0], {
    method: "DELETE",
    path: sessionPath,
    keepalive: true,
    pageHeader,
  });
  assert.deepEqual(openStatuses.filter(status => status === 409), [], "desktop reload must not hit 409 session_expired");
  assert.equal(openStatuses.at(-1), 200, "desktop reload opens the canvas");
  assert.equal(await page.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "edit");
  await page.reload();
  await page.locator('.cw-workspace[data-desktop-sidebar="closed"][aria-busy="false"]').waitFor();
  assert.equal(await page.getByTestId("canvas-workspace").getAttribute("data-edit-mode"), "edit");
  assert.deepEqual(openStatuses, [200, 200]);
  console.log("PASS desktop session switch: explicit release and suppressed keepalive keep open-canvas edit-ready");
} catch (error) {
  console.error(error);
  console.error({ openStatuses });
  if (page) {
    try {
      console.error((await page.locator("body").innerText()).slice(-4000));
    } catch (evidenceError) {
      console.error("Unable to read failure text", evidenceError);
    }
  }
  throw error;
} finally {
  await browser.close();
}
