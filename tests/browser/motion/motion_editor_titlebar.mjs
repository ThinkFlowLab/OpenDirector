import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { addCanvasNode } from "../canvas_creation.mjs";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const headers = { "X-OpenDirector-Request": "1", "Content-Type": "application/json" };
const viewport = { width: 1400, height: 900 };
const minimumViewport = { width: 800, height: 900 };
const outerMargin = 18;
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

  const shot = async (name, detail = false) => {
    if (!evidenceDir) return;
    mkdirSync(evidenceDir, { recursive: true });
    const width = page.viewportSize().width;
    const clipWidth = Math.min(560, width);
    await page.screenshot({
      path: join(evidenceDir, `${evidencePrefix}-${name}.png`),
      ...(detail
        ? { clip: { x: width - clipWidth, y: 0, width: clipWidth, height: 130 } }
        : {}),
    });
  };

  const setViewport = async (width) => {
    await page.setViewportSize({ width, height: viewport.height });
    await page.waitForFunction((expected) => innerWidth === expected, width);
    await page.waitForTimeout(150);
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

  const readGeometry = () => page.evaluate(() => {
    const overlay = document.querySelector(".cw-motion-overlay.is-m2-shell");
    const header = document.querySelector(".cw-m2-header");
    const buttons = [...document.querySelectorAll(".cw-m2-header-actions button")];
    const rect = (element) => {
      if (!element) return null;
      const box = element.getBoundingClientRect();
      return { left: box.left, top: box.top, right: box.right, bottom: box.bottom, width: box.width, height: box.height };
    };
    return {
      width: innerWidth,
      height: innerHeight,
      paddingRight: Number.parseFloat(getComputedStyle(overlay).paddingRight),
      headerPaddingRight: Number.parseFloat(getComputedStyle(header).paddingRight),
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
      cards: {
        left: rect(document.querySelector(".cw-m2-left-card")),
        preview: rect(document.querySelector(".cw-m2-preview-card")),
        timeline: rect(document.querySelector(".cw-m2-track-card")),
      },
    };
  });

  const assertButtons = (geometry, context, options) => {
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
      if (options.expectEnabled) {
        assert.equal(button.disabled, false, `${context}: ${button.selector} should be enabled on the populated editor`);
      }
      if (options.titlebarRegion) {
        const region = options.titlebarRegion;
        const overlaps =
          button.right > region.left &&
          button.left < region.right &&
          button.bottom > region.top &&
          button.top < region.bottom;
        assert.ok(
          !overlaps,
          `${context}: ${button.selector} intersects the simulated Windows titlebar overlay ${JSON.stringify(region)}: ${JSON.stringify(button)}`,
        );
      }
    }
    const close = geometry.buttons.find((button) => button.selector === "close");
    assert.ok(
      Math.abs(close.right - options.expectedCloseRight) <= 1,
      `${context}: close button right edge should be ${options.expectedCloseRight}, got ${close.right}`,
    );
  };

  const assertCardsFullWidth = (geometry, context) => {
    for (const [name, card] of Object.entries(geometry.cards)) {
      assert.ok(card && card.width > 0 && card.height > 0, `${context}: ${name} card is not visible: ${JSON.stringify(card)}`);
    }
    assert.ok(
      Math.abs(geometry.cards.left.left - outerMargin) <= 1,
      `${context}: left card should start at ${outerMargin}px, got ${geometry.cards.left.left}`,
    );
    assert.ok(
      Math.abs(geometry.cards.preview.right - (geometry.width - outerMargin)) <= 1,
      `${context}: preview card should reach ${geometry.width - outerMargin}px, got ${geometry.cards.preview.right}`,
    );
    assert.ok(
      Math.abs(geometry.cards.timeline.right - (geometry.width - outerMargin)) <= 1,
      `${context}: timeline card should reach ${geometry.width - outerMargin}px, got ${geometry.cards.timeline.right}`,
    );
  };

  const assertNormalWin32 = (geometry, context) => {
    assert.ok(
      Math.abs(geometry.paddingRight - outerMargin) <= 0.5,
      `${context}: overlay padding-right should stay ${outerMargin}px, got ${geometry.paddingRight}px`,
    );
    const expectedHeaderPadding = simulatedOverlay.width - outerMargin;
    assert.ok(
      Math.abs(geometry.headerPaddingRight - expectedHeaderPadding) <= 0.5,
      `${context}: header should reserve ${expectedHeaderPadding}px inside the 18px overlay padding, got ${geometry.headerPaddingRight}px`,
    );
    assertButtons(geometry, context, {
      titlebarRegion: {
        left: geometry.width - simulatedOverlay.width,
        top: 0,
        right: geometry.width,
        bottom: simulatedOverlay.height,
      },
      expectedCloseRight: geometry.width - simulatedOverlay.width,
      expectEnabled: true,
    });
    assertCardsFullWidth(geometry, context);
  };

  const assertRestoredLayout = (geometry, context) => {
    assert.ok(
      Math.abs(geometry.paddingRight - outerMargin) <= 0.5,
      `${context}: overlay padding-right should be ${outerMargin}px, got ${geometry.paddingRight}px`,
    );
    assert.ok(
      Math.abs(geometry.headerPaddingRight) <= 0.01,
      `${context}: header should not add Windows titlebar padding, got ${geometry.headerPaddingRight}px`,
    );
    assertButtons(geometry, context, {
      expectedCloseRight: geometry.width - outerMargin,
      expectEnabled: true,
    });
    assertCardsFullWidth(geometry, context);
  };

  let overlay = await openEditor();
  await overlay.getByRole("button", {
    name: "加载全元素可交互汇报样板",
    exact: true,
  }).click();
  await overlay.locator(".cw-motion-web-iframe").waitFor();
  await overlay.locator('[data-motion-export-canvas="true"]:not([disabled])').waitFor();
  await overlay.locator('[data-motion-download-mp4="true"]:not([disabled])').waitFor();
  await overlay.locator('[data-motion-save="true"][data-motion-dirty="true"]').waitFor();

  const geometry1400 = await readGeometry();
  await shot("normal-1400-full");
  await shot("normal-1400-header", true);

  await setViewport(minimumViewport.width);
  const geometry800 = await readGeometry();
  await shot("normal-800-full");
  await shot("normal-800-header", true);

  assertNormalWin32(geometry1400, "normal win32 1400x900");
  assertNormalWin32(geometry800, "normal win32 800x900");

  await setViewport(viewport.width);
  await page.evaluate(() => {
    document.documentElement.dataset.desktopFullscreen = "true";
  });
  await page.waitForFunction(() => {
    const header = document.querySelector(".cw-m2-header");
    const element = document.querySelector(".cw-motion-overlay.is-m2-shell");
    return header && element &&
      Math.abs(Number.parseFloat(getComputedStyle(header).paddingRight)) < 0.01 &&
      Math.abs(Number.parseFloat(getComputedStyle(element).paddingRight) - 18) < 0.01;
  });
  const fullscreenGeometry = await readGeometry();
  await shot("fullscreen-1400-full");
  await shot("fullscreen-1400-header", true);
  assertRestoredLayout(fullscreenGeometry, "fullscreen win32 1400x900");

  await page.evaluate(() => {
    delete document.documentElement.dataset.desktopFullscreen;
  });
  await page.waitForFunction(() => {
    const header = document.querySelector(".cw-m2-header");
    return header && Math.abs(Number.parseFloat(getComputedStyle(header).paddingRight) - 138) < 0.01;
  });
  assertNormalWin32(await readGeometry(), "win32 after leaving fullscreen");

  await page.evaluate(() => {
    document.documentElement.dataset.desktopPlatform = "darwin";
  });
  await page.waitForFunction(() => {
    const header = document.querySelector(".cw-m2-header");
    return header && Math.abs(Number.parseFloat(getComputedStyle(header).paddingRight)) < 0.01;
  });
  assertRestoredLayout(await readGeometry(), "non-Windows desktop 1400x900");
  await shot("non-windows-1400-full");
  await shot("non-windows-1400-header", true);
  await page.evaluate(() => {
    document.documentElement.dataset.desktopPlatform = "win32";
  });
  await page.waitForFunction(() => {
    const header = document.querySelector(".cw-m2-header");
    return header && Math.abs(Number.parseFloat(getComputedStyle(header).paddingRight) - 138) < 0.01;
  });

  await overlay.locator('[data-motion-close="true"]').click();
  const unsavedDialog = overlay.locator('[data-motion-unsaved-dialog="true"]');
  await unsavedDialog.waitFor();
  await overlay.locator('[data-motion-unsaved-discard="true"]').click();
  await overlay.waitFor({ state: "hidden" });
  await page.locator(".cw-workspace").waitFor({ state: "visible" });

  assert.deepEqual(errors, []);
  console.log(
    "PASS motion_editor_titlebar.mjs (win32 header reservation at 1400/800, fullscreen toggle, non-Windows layout, close and unsaved confirmation)",
  );
} finally {
  await browser.close();
}
