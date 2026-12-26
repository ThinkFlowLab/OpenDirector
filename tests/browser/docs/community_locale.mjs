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
    "canvas.project.deleteAction": "حذف قديم",
    "errors.generationFailure.permission": "نص صلاحية قديم",
    "canvas.rail.add": "أضف {label} {extra}",
  },
  sourceFingerprints: {
    "canvas.workspace.save.saved": sourceFingerprint(enUS["canvas.workspace.save.saved"]),
    "canvas.kind.timeline": "stale",
    "canvas.project.deletePermanentNote": "stale",
    "canvas.project.deleteAction": "stale",
    "errors.generationFailure.permission": "stale",
    "canvas.rail.add": "stale",
  },
};

function contains(box, outer) {
  return (
    box &&
    outer &&
    box.x >= outer.x - 1 &&
    box.y >= outer.y - 1 &&
    box.x + box.width <= outer.x + outer.width + 1 &&
    box.y + box.height <= outer.y + outer.height + 1
  );
}

const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "en-US", viewport: { width: 1440, height: 1000 } });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    localStorage.setItem("opendirector.locale.v1", "not-a-locale");
  });
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor({ timeout: 15000 });
  // A stale or invalid saved locale must not leak into lang/dir/title before React mounts.
  assert.equal(await page.locator("html").getAttribute("lang"), "en-US");
  assert.equal(await page.locator("html").getAttribute("dir"), "ltr");
  assert.equal(await page.title(), enUS["app.title"]);
  assert.equal(
    await page.locator('meta[name="description"]').getAttribute("content"),
    enUS["app.description"],
  );

  await page.evaluate(async (definition) => {
    const community = await import("/src/i18n/community.ts");
    community.registerCommunityLocale(definition);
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
  assert.equal(
    await page.evaluate(() => getComputedStyle(document.documentElement).direction),
    "rtl",
  );

  // Visible per-message fallback: compatible stale translation stays, missing and
  // incompatible stale messages fall back to English on the same page.
  const railTimeline = page.locator('.cw-rail [data-node-kind="timeline"]');
  await railTimeline.waitFor();
  assert.equal(await railTimeline.innerText(), "مسار قديم");
  assert.equal(await railTimeline.getAttribute("aria-label"), "Add مسار قديم");
  const railImage = page.locator('.cw-rail [data-node-kind="image"]');
  assert.equal(await railImage.innerText(), enUS["canvas.kind.image"]);
  assert.equal(await railImage.getAttribute("aria-label"), `Add ${enUS["canvas.kind.image"]}`);

  const toggleButtons = page.locator(".cw-language-toggle button");
  assert.deepEqual(await toggleButtons.allTextContents(), ["中文", "EN", "العربية"]);
  const activeLanguage = page.locator('.cw-language-toggle button[aria-pressed="true"]');
  assert.equal(await activeLanguage.innerText(), "العربية");
  assert.match(await activeLanguage.getAttribute("class"), /\bis-active\b/);

  const geometry = await page.evaluate(() => {
    const box = (selector) => {
      const element = document.querySelector(selector);
      if (!element) return null;
      const rect = element.getBoundingClientRect();
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
    };
    return {
      topbar: box(".cw-topbar"),
      heading: box(".cw-project-heading"),
      selector: box(".cw-project-selector"),
      toggle: box(".cw-language-toggle"),
      saveStatus: box(".cw-save-status"),
      canvas: box(".cw-canvas-region"),
      rail: box(".cw-rail"),
      overflow: document.documentElement.scrollWidth - window.innerWidth,
    };
  });
  assert.ok(geometry.canvas && geometry.rail && geometry.toggle && geometry.heading);
  assert.ok(geometry.rail.x > geometry.canvas.x + geometry.canvas.width / 2);
  assert.ok(geometry.rail.x + geometry.rail.width <= geometry.canvas.x + geometry.canvas.width + 1);
  assert.ok(contains(geometry.toggle, geometry.heading));
  assert.ok(geometry.selector.x >= geometry.toggle.x + geometry.toggle.width - 1);
  assert.ok(geometry.saveStatus.x + geometry.saveStatus.width <= geometry.toggle.x + 1);
  assert.ok(geometry.overflow <= 1);

  // The topbar language switch must support community locales in both directions.
  await page.locator(".cw-language-toggle button", { hasText: "EN" }).click();
  await page.locator('html[lang="en-US"][dir="ltr"]').waitFor({ state: "attached" });
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await page.locator(".cw-language-toggle button", { hasText: "العربية" }).click();
  await page.locator('html[lang="ar-EG"][dir="rtl"]').waitFor({ state: "attached" });
  await page.getByText("تم الحفظ على هذا الجهاز", { exact: true }).waitFor();

  // Critical delete actions are visibly replaced by English, and the RTL popup
  // stays inside the viewport instead of opening past the right edge.
  await page.locator(".cw-project-chevron").click();
  const dropdown = page.locator(".cw-project-dropdown");
  await dropdown.waitFor();
  const dropdownBox = await dropdown.boundingBox();
  assert.ok(dropdownBox && dropdownBox.x >= 0 && dropdownBox.x + dropdownBox.width <= 1440);
  await page.locator(".cw-project-row").first().hover();
  await page.locator(".cw-project-more").first().click();
  const actions = page.locator(".cw-project-actions");
  await actions.waitFor();
  const actionsBox = await actions.boundingBox();
  assert.ok(actionsBox && actionsBox.x >= 0 && actionsBox.x + actionsBox.width <= 1440);
  const danger = actions.locator(".cw-danger");
  assert.equal((await danger.innerText()).trim(), enUS["canvas.project.deleteAction"]);
  await danger.click();
  const deleteDialog = page.locator(".cw-project-dialog[open]");
  await deleteDialog.waitFor();
  assert.equal(
    await deleteDialog.locator('p[role="note"]').innerText(),
    enUS["canvas.project.deletePermanentNote"],
  );
  assert.ok(contains(await deleteDialog.boundingBox(), { x: 0, y: 0, width: 1440, height: 1000 }));
  await deleteDialog.locator('button[type="button"]').first().click();
  await deleteDialog.waitFor({ state: "hidden" });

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

  // Canvas dragging must move in the pointer direction under RTL.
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
  await page.waitForTimeout(400);
  const after = await node.boundingBox();
  assert.ok(after);
  assert.ok(Math.abs(after.x - before.x - 120) <= 12, `canvas dx ${after.x - before.x}`);
  assert.ok(Math.abs(after.y - before.y - 65) <= 12, `canvas dy ${after.y - before.y}`);

  await node.locator(".cw-card-open").click();
  const dialog = page.locator(".cw-timeline-dialog");
  await dialog.waitFor();
  const zoom = dialog.locator('.cw-timeline-zoom input[type="range"]');
  await zoom.waitFor();
  assert.equal(await zoom.getAttribute("aria-label"), enUS["timeline.toolbar.zoom"]);

  const png =
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nWQAAAAASUVORK5CYII=";
  const timeline = {
    fps: 20,
    width: 128,
    height: 96,
    importedAssets: [],
    tracks: [
      {
        id: "visual",
        kind: "visual",
        title: "Visual",
        muted: false,
        clips: [
          {
            id: "image-clip",
            resource: {
              id: "img",
              kind: "image",
              title: "Slide",
              src: png,
              mimeType: "image/png",
              width: 1,
              height: 1,
            },
            inPoint: 0,
            outPoint: 1,
            speed: 1,
            volume: 1,
            muted: false,
          },
        ],
      },
      {
        id: "audio",
        kind: "audio",
        title: "Audio",
        muted: false,
        clips: [
          {
            id: "audio-clip",
            resource: {
              id: "aud",
              kind: "audio",
              title: "Tone",
              src: "data:audio/wav;base64,AA==",
              mimeType: "audio/wav",
              durationSeconds: 5,
            },
            inPoint: 0,
            outPoint: 1,
            speed: 1,
            volume: 1,
            muted: false,
            start: 0.5,
          },
        ],
      },
    ],
  };
  await page.getByLabel("Import timeline JSON", { exact: true }).setInputFiles({
    name: "edit.timeline.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify({
        format: "opendirector-editable-timeline",
        version: 1,
        timeUnit: "seconds",
        timeline,
      }),
    ),
  });
  await page.locator(".cw-timeline-clip").first().waitFor();

  const timelineGeometry = await page.evaluate(() => {
    const box = (selector) => {
      const element = document.querySelector(selector);
      if (!element) return null;
      const rect = element.getBoundingClientRect();
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
    };
    return {
      dialog: box(".cw-timeline-dialog"),
      library: box(".cw-timeline-library"),
      inspector: box(".cw-timeline-inspector"),
      zoom: box(".cw-timeline-zoom"),
      scroll: box(".cw-timeline-scroll"),
      label: box(".cw-timeline-track-label"),
      lane: box(".cw-timeline-track-lane"),
      direction: getComputedStyle(document.querySelector(".cw-timeline-scroll")).direction,
    };
  });
  assert.ok(contains(timelineGeometry.zoom, timelineGeometry.dialog));
  assert.ok(contains(timelineGeometry.library, timelineGeometry.dialog));
  assert.ok(contains(timelineGeometry.inspector, timelineGeometry.dialog));
  assert.ok(timelineGeometry.library.x > timelineGeometry.inspector.x);
  assert.equal(timelineGeometry.direction, "ltr");
  assert.ok(timelineGeometry.label.x + timelineGeometry.label.width <= timelineGeometry.lane.x + 1);

  // Dragging the audio clip right must move it right on the time axis.
  const audioClip = dialog.locator(".cw-timeline-clip.audio");
  const clipBefore = await audioClip.boundingBox();
  assert.ok(clipBefore);
  await page.mouse.move(clipBefore.x + clipBefore.width / 2, clipBefore.y + clipBefore.height / 2);
  await page.mouse.down();
  await page.mouse.move(
    clipBefore.x + clipBefore.width / 2 + 100,
    clipBefore.y + clipBefore.height / 2,
    { steps: 8 },
  );
  await page.mouse.up();
  await page.waitForTimeout(300);
  const clipAfter = await audioClip.boundingBox();
  assert.ok(clipAfter);
  assert.ok(clipAfter.x - clipBefore.x > 40, `clip dx ${clipAfter.x - clipBefore.x}`);
  assert.ok(Math.abs(clipAfter.y - clipBefore.y) <= 3);

  // Zooming with Ctrl+wheel must keep the time under the pointer anchored.
  await zoom.evaluate((element, value) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    setter.call(element, String(value));
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  }, Math.log2(500));
  await page.waitForTimeout(200);
  await page.evaluate(() => {
    document.querySelector(".cw-timeline-scroll").scrollLeft = 150;
  });
  await page.waitForTimeout(100);
  const scrollBox = await dialog.locator(".cw-timeline-scroll").boundingBox();
  assert.ok(scrollBox);
  const pointerX = Math.round(scrollBox.x + scrollBox.width * 0.65);
  const pointerY = Math.round(scrollBox.y + scrollBox.height * 0.5);
  const zoomBefore = await page.evaluate((clientX) => {
    const scroll = document.querySelector(".cw-timeline-scroll");
    const rect = scroll.getBoundingClientRect();
    const pps = Number.parseFloat(
      document.querySelector(".cw-timeline-zoom output")?.textContent ?? "",
    );
    const x = clientX - rect.left - 169;
    return {
      pps,
      x,
      anchor: (scroll.scrollLeft + x) / pps,
      scrollWidth: scroll.scrollWidth,
      clientWidth: scroll.clientWidth,
      scrollLeft: scroll.scrollLeft,
    };
  }, pointerX);
  assert.ok(zoomBefore.scrollWidth > zoomBefore.clientWidth);
  await page.mouse.move(pointerX, pointerY);
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -40);
  await page.keyboard.up("Control");
  await page.waitForTimeout(400);
  const zoomAfter = await page.evaluate((clientX) => {
    const scroll = document.querySelector(".cw-timeline-scroll");
    const rect = scroll.getBoundingClientRect();
    const output = document.querySelector(".cw-timeline-zoom output")?.textContent ?? "";
    const pps = Number.parseFloat(output);
    const x = clientX - rect.left - 169;
    return {
      pps,
      x,
      scrollLeft: scroll.scrollLeft,
      scrollWidth: scroll.scrollWidth,
      output,
    };
  }, pointerX);
  assert.ok(zoomAfter.pps > zoomBefore.pps);
  assert.ok(zoomAfter.scrollWidth > zoomBefore.scrollWidth);
  assert.equal(zoomAfter.output, `${Math.round(zoomAfter.pps)} px/s`);
  const expectedScrollLeft = zoomBefore.anchor * zoomAfter.pps - zoomAfter.x;
  assert.ok(
    Math.abs(zoomAfter.scrollLeft - expectedScrollLeft) <= 5,
    `zoom anchor drift ${zoomAfter.scrollLeft - expectedScrollLeft}`,
  );

  assert.equal(await dialog.isVisible(), true);
  assert.equal(await page.locator("html").getAttribute("dir"), "rtl");
  assert.equal(await page.locator("html").getAttribute("lang"), "ar-EG");
  assert.deepEqual(errors, []);
  console.log("Browser community locale RTL checks passed");
} finally {
  await browser.close();
}
