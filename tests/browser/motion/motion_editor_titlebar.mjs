import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { addCanvasNode } from "../canvas_creation.mjs";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
const viewport = { width: 1400, height: 900 };
const simulatedOverlay = { width: 156, height: 48 };
const evidenceDir = process.env.MOTION_TITLEBAR_EVIDENCE_DIR;
const evidencePrefix = process.env.MOTION_TITLEBAR_EVIDENCE_PREFIX ?? "motion-titlebar";

const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "zh-CN", viewport });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    if (window !== window.top) return;
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    window.opendirectorDesktop = { registerSession() {}, setLocale() {} };
    const markDesktop = () => {
      document.documentElement.dataset.desktopPlatform = "win32";
      document.documentElement.dataset.desktopChrome = "";
    };
    if (document.documentElement) markDesktop();
    else window.addEventListener("DOMContentLoaded", markDesktop, { once: true });
  });

  const health = await (
    await page.request.get(`${base}/api/creation-test-health`, { headers })
  ).json();
  assert.equal(health.isolated, true);

  const projectId = crypto.randomUUID();
  const createResp = await page.request.post(
    `${base}/api/creation/projects/${projectId}/commands`,
    {
      headers,
      data: {
        commandId: crypto.randomUUID(),
        projectId,
        type: "project.create",
        payload: { name: `Motion Titlebar ${projectId.slice(0, 8)}` },
      },
    },
  );
  assert.ok(createResp.ok(), `project.create failed: ${await createResp.text()}`);

  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}`);
  await page.getByText("已保存到本机", { exact: true }).waitFor();
  await addCanvasNode(page, "动效动画");
  await page.locator('.cw-composer-dock[data-node-kind="motion"]').waitFor();

  const shot = async (name, clip) => {
    if (!evidenceDir) return;
    mkdirSync(evidenceDir, { recursive: true });
    await page.screenshot({
      path: join(evidenceDir, `${evidencePrefix}-${name}.png`),
      ...(clip ? { clip } : {}),
    });
  };

  const openEditor = async () => {
    const openBtn = page.getByRole("button", { name: "编辑动效", exact: true }).first();
    await openBtn.waitFor();
    await openBtn.click();
    const overlay = page.locator(".cw-motion-overlay.is-m2-shell");
    await overlay.waitFor();
    await overlay.locator('[data-motion-form="editor"] textarea').first().waitFor();
    await page.waitForTimeout(150);
    return overlay;
  };

  const closeEditor = async (overlay) => {
    await overlay.locator('[data-motion-close="true"]').click();
    await overlay.waitFor({ state: "hidden" });
    await page.locator(".cw-workspace").waitFor({ state: "visible" });
  };

  const readGeometry = () => page.evaluate(() => {
    const overlay = document.querySelector(".cw-motion-overlay.is-m2-shell");
    const buttons = [...document.querySelectorAll(".cw-m2-header-actions button")];
    const rect = (element) => {
      const box = element.getBoundingClientRect();
      return { left: box.left, top: box.top, right: box.right, bottom: box.bottom, width: box.width, height: box.height };
    };
    return {
      width: innerWidth,
      height: innerHeight,
      paddingRight: Number.parseFloat(getComputedStyle(overlay).paddingRight),
      buttons: buttons.map((button) => ({
        selector: button.getAttribute("data-motion-close") === "true" ? "close"
          : button.getAttribute("data-motion-save") === "true" ? "save"
            : button.getAttribute("data-motion-download-mp4") === "true" ? "download"
              : button.getAttribute("data-motion-export-canvas") === "true" ? "exportCanvas"
                : button.getAttribute("data-motion-advanced-toggle") === "true" ? "advanced"
                  : button.getAttribute("aria-label") ?? "button",
        disabled: button.disabled,
        ...rect(button),
      })),
    };
  });

  const assertButtonsClear = (geometry, context, titlebarRegion) => {
    assert.equal(geometry.buttons.length, 5, `${context}: expected all five editor header actions`);
    for (const button of geometry.buttons) {
      assert.ok(
        button.width > 0 && button.height > 0,
        `${context}: ${button.selector} has no visible box: ${JSON.stringify(button)}`,
      );
      assert.ok(
        button.left >= 0 && button.top >= 0 && button.right <= geometry.width && button.bottom <= geometry.height,
        `${context}: ${button.selector} is outside the ${geometry.width}x${geometry.height} viewport: ${JSON.stringify(button)}`,
      );
      if (titlebarRegion) {
        const overlaps =
          button.right > titlebarRegion.left &&
          button.left < titlebarRegion.right &&
          button.bottom > titlebarRegion.top &&
          button.top < titlebarRegion.bottom;
        assert.ok(
          !overlaps,
          `${context}: ${button.selector} intersects the simulated Windows titlebar overlay ${JSON.stringify(titlebarRegion)}: ${JSON.stringify(button)}`,
        );
      }
    }
  };

  let overlay = await openEditor();
  let geometry = await readGeometry();
  await shot("normal-full");
  await shot("normal-header", {
    x: viewport.width - 560,
    y: 0,
    width: 560,
    height: 130,
  });
  assert.ok(
    Math.abs(geometry.paddingRight - simulatedOverlay.width) <= 0.5,
    `normal window should reserve ${simulatedOverlay.width}px on the right, got ${geometry.paddingRight}px`,
  );
  assertButtonsClear(geometry, "normal window", {
    left: geometry.width - simulatedOverlay.width,
    top: 0,
    right: geometry.width,
    bottom: simulatedOverlay.height,
  });
  const normalClose = geometry.buttons.find((button) => button.selector === "close");
  assert.ok(
    Math.abs(normalClose.right - (geometry.width - simulatedOverlay.width)) <= 1,
    `close button should sit before the titlebar overlay, got right=${normalClose.right}`,
  );
  await closeEditor(overlay);

  overlay = await openEditor();
  await page.evaluate(() => {
    document.documentElement.dataset.desktopFullscreen = "true";
  });
  await page.waitForFunction(() => {
    const element = document.querySelector(".cw-motion-overlay.is-m2-shell");
    return element && Math.abs(Number.parseFloat(getComputedStyle(element).paddingRight) - 18) < 0.01;
  });
  geometry = await readGeometry();
  await shot("fullscreen-full");
  await shot("fullscreen-header", {
    x: viewport.width - 560,
    y: 0,
    width: 560,
    height: 130,
  });
  assert.ok(
    Math.abs(geometry.paddingRight - 18) <= 0.01,
    `fullscreen should restore the 18px right padding, got ${geometry.paddingRight}px`,
  );
  assertButtonsClear(geometry, "fullscreen");
  const fullscreenClose = geometry.buttons.find((button) => button.selector === "close");
  assert.ok(
    Math.abs(fullscreenClose.right - (geometry.width - 18)) <= 1,
    `fullscreen close button should use the 18px margin, got right=${fullscreenClose.right}`,
  );
  await closeEditor(overlay);
  await page.evaluate(() => {
    delete document.documentElement.dataset.desktopFullscreen;
  });

  overlay = await openEditor();
  geometry = await readGeometry();
  assert.ok(
    Math.abs(geometry.paddingRight - simulatedOverlay.width) <= 0.5,
    `leaving fullscreen should restore ${simulatedOverlay.width}px right padding, got ${geometry.paddingRight}px`,
  );
  await overlay.getByRole("button", {
    name: "加载全元素可交互汇报样板",
    exact: true,
  }).click();
  await overlay.locator(".cw-motion-web-iframe").waitFor();
  await overlay.locator('[data-motion-save="true"][data-motion-dirty="true"]').waitFor();
  await overlay.locator('[data-motion-close="true"]').click();
  const unsavedDialog = overlay.locator('[data-motion-unsaved-dialog="true"]');
  await unsavedDialog.waitFor();
  await overlay.locator('[data-motion-unsaved-discard="true"]').click();
  await overlay.waitFor({ state: "hidden" });
  await page.locator(".cw-workspace").waitFor({ state: "visible" });

  assert.deepEqual(errors, []);
  console.log(
    "PASS motion_editor_titlebar.mjs (win32 titlebar reservation, fullscreen 18px, close and unsaved confirmation)",
  );
} finally {
  await browser.close();
}
