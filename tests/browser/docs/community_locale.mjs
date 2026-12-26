import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";
import { sourceFingerprint } from "../../../scripts/lib/i18n-community.mjs";
import { enUS } from "../../../apps/web/src/i18n/messages/en-US/index.ts";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const projectId = crypto.randomUUID();
const response = await fetch(`${api}/api/creation/projects/${projectId}/commands`, {
  method: "POST",
  headers: {
    "X-OpenDirector-Request": "1",
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    commandId: crypto.randomUUID(),
    projectId,
    type: "project.create",
    payload: { name: `Community locale ${projectId.slice(0, 8)}` },
  }),
});
assert.ok(response.ok, `${response.status}: ${await response.text()}`);

const fixture = {
  locale: "ar-EG",
  direction: "rtl",
  displayName: "العربية",
  messages: {
    "canvas.workspace.save.saved": "تم الحفظ على هذا الجهاز",
    "canvas.kind.timeline": "مسار قديم",
    "canvas.project.deletePermanentNote": "نص حذف قديم",
    "errors.generationFailure.permission": "نص صلاحية قديم",
  },
  sourceFingerprints: {
    "canvas.workspace.save.saved": sourceFingerprint(enUS["canvas.workspace.save.saved"]),
    "canvas.kind.timeline": "stale",
    "canvas.project.deletePermanentNote": "stale",
    "errors.generationFailure.permission": "stale",
  },
};

const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "en-US", viewport: { width: 1440, height: 1000 } });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  });
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor({ timeout: 15000 });
  await page.evaluate((definition) => {
    window.__opendirectorI18n.registerCommunityLocale(definition);
  }, fixture);
  await page.evaluate(() => {
    localStorage.setItem("opendirector.locale.v1", "ar-EG");
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: "opendirector.locale.v1",
        newValue: "ar-EG",
      }),
    );
  });
  await page.locator('html[lang="ar-EG"]').waitFor({ state: "attached" });
  await page.waitForFunction(() => document.documentElement.dir === "rtl");
  assert.equal(await page.locator("html").getAttribute("dir"), "rtl");
  await page.getByText("تم الحفظ على هذا الجهاز", { exact: true }).waitFor();
  assert.equal(await page.title(), enUS["app.title"]);

  const railTimeline = page.locator('.cw-rail [data-node-kind="timeline"]');
  await railTimeline.waitFor();
  assert.equal(await railTimeline.innerText(), "مسار قديم");
  assert.equal(await railTimeline.getAttribute("aria-label"), "Add مسار قديم");

  const runtime = await page.evaluate(async () => {
    const messages = await import("/src/i18n/messages.ts");
    return {
      locale: messages.getActiveLocale(),
      missing: messages.translate("ar-EG", "common.settings"),
      oldNonCritical: messages.translate("ar-EG", "canvas.kind.timeline"),
      criticalDelete: messages.translate("ar-EG", "canvas.project.deletePermanentNote"),
      criticalPermission: messages.translate("ar-EG", "errors.generationFailure.permission"),
      pluralFallback: messages.translate("ar-EG", "assistant.reply.showEarlier", { count: 2 }),
    };
  });
  assert.equal(runtime.locale, "ar-EG");
  assert.equal(runtime.missing, enUS["common.settings"]);
  assert.equal(runtime.oldNonCritical, "مسار قديم");
  assert.equal(runtime.criticalDelete, enUS["canvas.project.deletePermanentNote"]);
  assert.equal(runtime.criticalPermission, enUS["errors.generationFailure.permission"]);
  assert.equal(runtime.pluralFallback, "Show 2 earlier calls");

  await railTimeline.click();
  const node = page.locator(".react-flow__node-timeline");
  await node.waitFor();
  const heading = node.locator(".cw-node-heading");
  const before = await node.boundingBox();
  const start = await heading.boundingBox();
  assert.ok(before && start);
  await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2);
  await page.mouse.down();
  await page.mouse.move(start.x + start.width / 2 + 120, start.y + start.height / 2 + 65, { steps: 8 });
  await page.mouse.up();
  await page.waitForFunction(
    ({ x, y }) => {
      const element = document.querySelector(".react-flow__node-timeline");
      if (!element) return false;
      const box = element.getBoundingClientRect();
      return Math.abs(box.x - x) > 30 || Math.abs(box.y - y) > 20;
    },
    { x: before.x, y: before.y },
  );

  await node.locator(".cw-card-open").click();
  const dialog = page.locator(".cw-timeline-dialog");
  await dialog.waitFor();
  const zoom = dialog.locator('.cw-timeline-zoom input[type="range"]');
  await zoom.waitFor();
  assert.equal(await zoom.getAttribute("aria-label"), enUS["timeline.toolbar.zoom"]);
  const output = dialog.locator(".cw-timeline-zoom output");
  const beforeZoom = await output.innerText();
  const beforeValue = Number(await zoom.inputValue());
  await zoom.evaluate((element, next) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    setter.call(element, String(next));
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  }, beforeValue + 1);
  await page.waitForFunction(
    (previous) => document.querySelector(".cw-timeline-zoom output")?.textContent !== previous,
    beforeZoom,
  );
  assert.notEqual(await output.innerText(), beforeZoom);
  assert.equal(await dialog.isVisible(), true);
  assert.equal(await page.locator("html").getAttribute("dir"), "rtl");
  assert.equal(await page.locator("html").getAttribute("lang"), "ar-EG");
  assert.deepEqual(errors, []);
  console.log("Browser community locale RTL checks passed");
} finally {
  await browser.close();
}
