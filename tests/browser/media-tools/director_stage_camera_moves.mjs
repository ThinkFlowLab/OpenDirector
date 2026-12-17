/** Minimal durable push/pull flow. No model service; real shared renderer and storage. */
import assert from "node:assert/strict";
import { pythonExecutable } from "../host.mjs";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);
const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
const L =
  locale === "zh-CN"
    ? {
        open: "进入导演台",
        cameras: "机位",
        target: "目标相机",
        push: "推近",
        pull: "拉远",
        dialog: "相机运镜",
        start: "开始（秒）",
        position: "起始位置",
        lookAt: "起始目标",
        fov: "起始视野（度）",
        pick: "捕获对象位置",
        resample: "重新采样起始构图",
        review: "检查构图替换",
        replace: "替换构图",
        play: "播放预览",
        pause: "暂停预览",
        close: "关闭运镜预览",
        undo: "撤销",
        playhead: "舞台播放位置",
        next: "下一步",
        back: "上一步",
        composition: "起始构图",
        distance: "移动距离（米）",
        apply: "应用运镜",
        cancel: "取消",
        dynamic: "动态",
        delete: "删除运镜",
        time: "预览时间（秒）",
        preview: "导演预览来源",
        saved: "已应用",
        applyEdits: "应用编辑",
      }
    : {
        open: "Open director stage",
        cameras: "Cameras",
        target: "Destination camera",
        push: "Push in",
        pull: "Pull out",
        dialog: "Camera movement",
        start: "Start (s)",
        position: "Starting position",
        lookAt: "Starting target",
        fov: "Starting field of view (deg)",
        pick: "Capture object position",
        resample: "Resample starting composition",
        review: "Review composition replacement",
        replace: "Replace composition",
        play: "Play preview",
        pause: "Pause preview",
        close: "Close movement preview",
        undo: "Undo",
        playhead: "Stage playhead",
        next: "Next",
        back: "Back",
        composition: "Starting composition",
        distance: "Travel distance (m)",
        apply: "Apply movement",
        cancel: "Cancel",
        dynamic: "Dynamic",
        delete: "Delete movement",
        time: "Preview time (s)",
        preview: "Director preview source",
        saved: "applied",
        applyEdits: "Apply edits",
      };
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8051";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5251";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};
async function call(path, body) {
  const response = await fetch(api + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
assert.equal((await call("/api/creation-test-health")).isolated, true);
const pid = crypto.randomUUID(),
  did = crypto.randomUUID(),
  itemId = crypto.randomUUID();
async function command(type, payload) {
  const receipt = await call(`/api/creation/projects/${pid}/commands`, {
    commandId: crypto.randomUUID(),
    projectId: pid,
    type,
    payload,
  });
  assert.equal(receipt.status, "applied", JSON.stringify(receipt));
  return receipt;
}
await command("project.create", {
  name: `Movement ${locale} ${pid.slice(0, 8)}`,
});
const pose =
  process.env.DIRECTOR_STAGE_GEOMETRY_ROLLED_INVALID === "1"
    ? {
        position: { x: 5, y: 3.5, z: 7 },
        target: { x: 5, y: 3.5, z: 6.5 },
        fov: 45,
        roll: Math.PI / 6,
      }
    : process.env.DIRECTOR_STAGE_DOLLY_ONLY === "1"
      ? {
          position: { x: 0, y: 2, z: 10 },
          target: { x: 0, y: 2, z: 0 },
          fov: 45,
        }
      : process.env.DIRECTOR_STAGE_ROLL_ONLY === "1"
        ? {
            position: { x: 0, y: 2, z: 10 },
            target: { x: 0, y: 2, z: 0 },
            fov: 45,
            roll: Math.PI / 6,
          }
        : {
            position: { x: 5, y: 3.5, z: 7 },
            target: { x: 0, y: 1, z: 0 },
            fov: 45,
          };
const setupSession = crypto.randomUUID();
headers["X-OpenDirector-Session"] = setupSession;
await call(`/api/creation/projects/${pid}/open`, {});
await command("creation.batch", {
  operations: [
    {
      type: "editor.create",
      payload: {
        document: {
          id: did,
          projectId: pid,
          kind: "director",
          inputConnections: [],
          data: {
            background: "#151923",
            duration: 6,
            fps: 30,
            aspectRatio: "16:9",
            activeCameraId: "camera-1",
            cameraSource: "camera",
            shots: [],
            cameras: [
              {
                id: "camera-1",
                name: "A",
                aspectRatio: "4:3",
                pose,
                ...(process.env.DIRECTOR_STAGE_REPLACEMENT_ONLY === "1"
                  ? {
                      channels: {
                        position: [
                          {
                            id: "before",
                            time: 0,
                            value: { ...pose.position, x: 9 },
                          },
                          {
                            id: "bound",
                            time: 0.5,
                            value: pose.position,
                            transition: {
                              kind: "bezier",
                              controlPoints: [0.2, 0.7, 0.6, 0.9],
                            },
                          },
                          {
                            id: "after",
                            time: 5,
                            value: { ...pose.position, x: 3 },
                          },
                        ],
                        target: [],
                        roll: [],
                        focalLength: [],
                      },
                    }
                  : {}),
                keyframes: [],
              },
              {
                id: "camera-2",
                name: "B",
                pose,
                keyframes: [],
                channels: {
                  position: [],
                  target: [],
                  roll: [],
                  focalLength: [
                    { id: "wide", time: 0, value: 45 },
                    { id: "tight", time: 4, value: 65 },
                  ],
                },
              },
            ],
            objects: [
              ...(process.env.DIRECTOR_STAGE_DOLLY_ONLY === "1"
                ? [
                    {
                      id: "anchor-plane",
                      kind: "box",
                      name: "Anchor plane",
                      color: "#00ff00",
                      position: { x: 0, y: 2, z: 0 },
                      rotation: { x: 0, y: 0, z: 0 },
                      scale: { x: 1, y: 2, z: 0.02 },
                      keyframes: [],
                      motionClips: [],
                    },
                    {
                      id: "background-plane",
                      kind: "box",
                      name: "Background at another depth",
                      color: "#ff00ff",
                      position: { x: 3, y: 2, z: -10 },
                      rotation: { x: 0, y: 0, z: 0 },
                      scale: { x: 2, y: 3, z: 0.02 },
                      keyframes: [],
                      motionClips: [],
                    },
                  ]
                : []),
              ...(process.env.DIRECTOR_STAGE_ROLL_ONLY === "1"
                ? [
                    {
                      id: "horizontal",
                      kind: "box",
                      name: "Horizontal reference",
                      color: "#00ff00",
                      position: { x: 0, y: 2, z: 0 },
                      rotation: { x: 0, y: 0, z: 0 },
                      scale: { x: 5, y: 0.06, z: 0.06 },
                      keyframes: [],
                      motionClips: [],
                    },
                  ]
                : []),
              {
                id: "person",
                kind: "person",
                name: "Performer",
                color: "#7ee7f0",
                position: { x: -1.2, y: 0, z: 0 },
                rotation: { x: 0, y: 0, z: 0 },
                scale: { x: 1, y: 1, z: 1 },
                keyframes: [],
                motionClips: [
                  {
                    id: "wave",
                    start: 0,
                    duration: 6,
                    motion: { preset: "wave", speed: 1, amount: 1 },
                  },
                ],
              },
              {
                id: "box",
                kind: "box",
                name: "Cube",
                color: "#ea9650",
                position: { x: 0, y: 1, z: 0 },
                rotation: { x: 0, y: 0, z: 0 },
                scale: { x: 1, y: 1, z: 1 },
                keyframes: [0, 4].map((time) => ({
                  id: `box-${time}`,
                  time,
                  value: {
                    position: { x: time, y: 1, z: 0 },
                    rotation: { x: 0, y: 0, z: 0 },
                    scale: { x: 1, y: 1, z: 1 },
                  },
                })),
                motionClips: [],
              },
            ],
          },
        },
      },
    },
    {
      type: "canvas.show",
      payload: {
        item: {
          id: itemId,
          projectId: pid,
          kind: "external",
          title: "Stage",
          binding: { role: "editor", objectRef: { id: did, kind: "director" } },
        },
      },
    },
  ],
});
await fetch(`${api}/api/creation/sessions/${setupSession}`, {
  method: "DELETE",
  headers,
});
delete headers["X-OpenDirector-Session"];
const state = () => call(`/api/creation/projects/${pid}`);
const doc = (s) => s.editorDocuments.find((d) => d.id === did);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: [
    "--no-sandbox",
    "--enable-unsafe-swiftshader",
    "--use-angle=swiftshader",
    ...(process.env.CAMERA_MOVE_CDP
      ? [`--remote-debugging-port=${process.env.CAMERA_MOVE_CDP}`]
      : []),
  ],
});
const page = await browser.newPage({
  locale,
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 1,
});
page.setDefaultTimeout(20000);
await page.addInitScript((value) => {
  localStorage.setItem("opendirector.locale.v1", value);
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
}, locale);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const out =
  process.env.CREATION_SCREENSHOTS ?? `test-results/camera-moves/${locale}`;
mkdirSync(out, { recursive: true });
const text =
  locale === "zh-CN"
    ? {
        target: "选择地面位置后预览运镜",
        distance: "机位距离",
        amplitude: "运动幅度",
        duration: "时长（秒）",
        replace: "重新放置",
        controls: "草稿相机几何控制",
        view: "导演视角",
        previewTime: "预览时间（秒）",
      }
    : {
        target: "Place a look-at point to preview the movement",
        distance: "Camera distance",
        amplitude: "Movement amplitude",
        duration: "Duration (s)",
        replace: "Place again",
        controls: "Draft camera geometry controls",
        view: "Director view",
        previewTime: "Preview time (s)",
      };
const dialog = page.getByRole("dialog", { name: L.dialog, exact: true });
const saved = async () => doc(await state());
const until = async (predicate) => {
  for (let n = 0; n < 200; n++) {
    const value = await state();
    if (predicate(value)) return value;
    await page.waitForTimeout(50);
  }
  throw new Error("Authoritative state did not settle");
};
const next = async () => {
  const step = Number(await dialog.getAttribute("data-step"));
  await dialog.getByRole("button", { name: new RegExp(L.next) }).click();
  await page.waitForFunction(
    (step) =>
      Number(
        document
          .querySelector(".cw-stage-move-editor")
          ?.getAttribute("data-step"),
      ) ===
      step + 1,
    step,
  );
};
const cancel = () =>
  dialog.getByRole("button", { name: new RegExp(L.cancel) }).click();
let initialLayout;
async function snapshot(name) {
  await page
    .locator(".cw-stage-console")
    .screenshot({ path: `${out}/${name}.png` });
  const layout = await page.evaluate(() => {
    const rect = (selector) => {
      const r = document.querySelector(selector).getBoundingClientRect();
      return { x: r.x, y: r.y, width: r.width, height: r.height };
    };
    return {
      left: rect(".cw-stage-left"),
      right: rect(".cw-stage-right"),
      bottom: rect(".cw-stage-bottom"),
      wizard: rect(".cw-stage-move-backdrop"),
      review: document.querySelector('.cw-stage-move-backdrop').dataset.step === "3",
      reviewBottom: document.querySelector('.cw-stage-console').getBoundingClientRect().bottom -
        Number(document.querySelector('[data-testid="director-stage-timeline-resizer"]').getAttribute('aria-valuemin')),
    };
  });
  assert.deepEqual(
    { left: layout.left, right: layout.right, bottom: layout.bottom },
    initialLayout,
    "wizard preserves panel and timeline geometry",
  );
  assert.ok(layout.wizard.x >= layout.left.x + layout.left.width);
  assert.ok(layout.wizard.x + layout.wizard.width <= layout.right.x);
  if (layout.review) assert.ok(Math.abs(layout.wizard.y + layout.wizard.height - layout.reviewBottom) < 1);
  else assert.ok(layout.wizard.y + layout.wizard.height <= layout.bottom.y);
}
async function checkMovementClipBounds(kind) {
  const bounds = await page.locator(`[data-track-kind="${kind}"] [data-camera-move-id]`)
    .evaluateAll(clips => clips.map(clip => ({
      clip: clip.getBoundingClientRect().toJSON(),
      lane: clip.closest('.cw-stage-move-lane').getBoundingClientRect().toJSON(),
      row: clip.closest('.cw-stage-track-row').getBoundingClientRect().toJSON(),
    })));
  assert.ok(bounds.length, `${kind} has a movement clip to measure`);
  for (const {clip, lane, row} of bounds) {
    assert.ok(clip.top >= row.top - .5 && clip.bottom <= row.bottom + .5,
      'movement clip stays inside its track row');
    assert.ok(Math.abs(clip.top - lane.top) < .5 && Math.abs(clip.bottom - lane.bottom) < .5,
      'movement clip fills its lane vertically');
  }
}
async function checkReviewTimelineLayering() {
  const handle = page.getByTestId("director-stage-timeline-resizer");
  const original = Number(await handle.getAttribute("aria-valuenow"));
  const minimum = Number(await handle.getAttribute("aria-valuemin"));
  const maximum = Number(await handle.getAttribute("aria-valuemax"));
  const measure = () => dialog.evaluate(root => {
    const rect = selector => root.querySelector(selector).getBoundingClientRect().toJSON();
    const wizard = root.closest('.cw-stage-move-backdrop').getBoundingClientRect();
    const console = root.closest('.cw-stage-console').getBoundingClientRect();
    const timeline = document.querySelector('.cw-stage-bottom').getBoundingClientRect();
    const overlapY = timeline.top + 10;
    return {
      panel: rect('.cw-stage-move-panel'),
      preview: rect('.cw-stage-move-previews'),
      bottomInset: console.bottom - wizard.bottom,
      timelineHeight: timeline.height,
      covered: overlapY >= wizard.bottom ||
        !!document.elementFromPoint(wizard.left + wizard.width / 2, overlapY)?.closest('.cw-stage-move-backdrop'),
    };
  });
  const baseline = await measure();
  for (const height of [minimum, maximum, original]) {
    const bounds = await handle.boundingBox();
    const console = await page.locator('.cw-stage-console').boundingBox();
    // The middle is intentionally behind the floating review. Use the exposed
    // end of the existing separator, outside the wizard's side boundary.
    const x = console.x + 18;
    await page.mouse.move(x, bounds.y + 8);
    await page.mouse.down();
    await page.mouse.move(x, console.y + console.height - height, { steps: 6 });
    await page.mouse.up();
    const next = await measure();
    assert.equal(Number(await handle.getAttribute('aria-valuenow')), height);
    assert.ok(Math.abs(next.timelineHeight - height) < 1);
    assert.ok(Math.abs(next.bottomInset - minimum) < 1,
      'review stays anchored to the lowest timeline position');
    assert.deepEqual(next.panel, baseline.panel, 'timeline dragging cannot resize the review card');
    assert.deepEqual(next.preview, baseline.preview, 'timeline dragging cannot squeeze either preview');
    assert.ok(next.covered, 'overlapping timeline remains below the review layer');
  }
}
async function checkResponsiveLayout(step) {
  const originalViewport = page.viewportSize();
  const originalWidths = await page.evaluate(() =>
    ["left", "right"].map((side) =>
      Number(
        document
          .querySelector(`[data-testid="director-stage-${side}-resizer"]`)
          .getAttribute("aria-valuenow"),
      ),
    ),
  );
  const resize = async (side, requested) => {
    const handle = page.getByTestId(`director-stage-${side}-resizer`);
    const box = await handle.boundingBox();
    const width = page.viewportSize().width;
    const other = Number(
      await page
        .getByTestId(
          `director-stage-${side === "left" ? "right" : "left"}-resizer`,
        )
        .getAttribute("aria-valuenow"),
    );
    const limits = side === "left" ? [170, 420] : [146, 345];
    const expected = Math.max(
      limits[0],
      Math.min(
        limits[1],
        requested,
        width - other - Math.min(700, width - 316),
      ),
    );
    await page.mouse.move(box.x + box.width / 2, box.y + 60);
    await page.mouse.down();
    await page.mouse.move(
      side === "left" ? requested + 14 : width - requested - 14,
      box.y + 60,
      { steps: 4 },
    );
    await page.mouse.up();
    assert.ok(
      Math.abs(Number(await handle.getAttribute("aria-valuenow")) - expected) <
        1,
      `${side} separator remains draggable above the wizard`,
    );
  };
  for (const viewport of [
    { width: 1280, height: 800 },
    { width: 1440, height: 900 },
  ]) {
    await page.setViewportSize(viewport);
    let stableHeight, stablePreviewHeight;
    for (const [left, right] of [
      [196, 232],
      [300, 360],
      [420, 460],
      [180, 220],
    ]) {
      await resize("left", left);
      await resize("right", right);
      const layout = await dialog.evaluate((root) => {
        const panel = root.querySelector(".cw-stage-move-panel");
        const preview =
          root.querySelector(".cw-stage-move-monitor") ??
          root.querySelector(".cw-stage-move-previews");
        const elements = [...panel.querySelector("header").children];
        const overlaps = elements.flatMap((a, i) =>
          elements
            .slice(i + 1)
            .filter((b) => {
              const x = a.getBoundingClientRect(),
                y = b.getBoundingClientRect();
              return (
                Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 &&
                Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1
              );
            })
            .map((b) => [a.textContent, b.textContent]),
        );
        const fields = [...panel.querySelectorAll("input,button")].filter(
          (e) => e.getClientRects().length,
        );
        const clipped = fields
          .filter((e) => {
            const r = e.getBoundingClientRect(),
              p = panel.getBoundingClientRect();
            return (
              r.left < p.left - 1 ||
              r.right > p.right + 1 ||
              r.top < p.top - 1 ||
              r.bottom > p.bottom + 1
            );
          })
          .map((e) => e.getAttribute("aria-label") ?? e.textContent);
        return {
          height: panel.getBoundingClientRect().height,
          previewHeight: preview.getBoundingClientRect().height,
          previewWidth: preview.getBoundingClientRect().width,
          setupWidthShare: panel.getBoundingClientRect().width / root.getBoundingClientRect().width,
          setupMonitorOnRight: preview.getBoundingClientRect().left >= panel.getBoundingClientRect().right,
          overlaps,
          clipped,
          setupNumberPaintedFonts: root.dataset.step === "3" ? [] :
            [...panel.querySelectorAll('input[type="number"]')]
              .map((e) => parseFloat(getComputedStyle(e).fontSize) *
                e.getBoundingClientRect().width / parseFloat(getComputedStyle(e).width)),
          clippedSetupValues: root.dataset.step === "3" ? [] :
            [...panel.querySelectorAll('input[type="number"]')]
              .filter((e) => e.scrollWidth > e.clientWidth + 1)
              .map((e) => e.getAttribute("aria-label")),
          review: root.dataset.step !== "3" ? null : (() => {
            const p = panel.getBoundingClientRect();
            const frame = root.querySelector(".cw-stage-move-frame").getBoundingClientRect();
            const picture = root.querySelector('.cw-stage-move-frame img');
            const [w, h] = root.querySelector('figure:last-child figcaption span').textContent.trim().split(":").map(Number);
            return {
              controlHeights: [...root.querySelectorAll('.cw-stage-move-timing-fields .cw-stage-drag-value, .cw-stage-move-amplitude')].map(e => e.getBoundingClientRect().height),
              pictureShare: preview.getBoundingClientRect().height / p.height,
              frameRatio: frame.width / frame.height,
              expectedRatio: w / h,
              imageReady: picture?.naturalWidth > 0,
              imageWidth: picture?.getBoundingClientRect().width,
              frameWidth: frame.width,
              frameHeight: frame.height,
              verticalOverflow: panel.scrollHeight - panel.clientHeight,
            };
          })(),
          overflow: panel.scrollWidth - panel.clientWidth,
        };
      });
      stableHeight ??= layout.height;
      stablePreviewHeight ??= layout.previewHeight;
      assert.ok(
        Math.abs(layout.height - stableHeight) < 1,
        "sidebar resizing preserves panel height",
      );
      if (step === 3) {
        assert.ok(
          Math.abs(layout.previewHeight - stablePreviewHeight) < 1,
          "sidebar resizing preserves the dual-preview height",
        );
        assert.ok(layout.review.controlHeights.length === 3 && layout.review.controlHeights.every(height => Math.abs(height - 24) < .5),
          "timing values and amplitude retain the same compact actual height");
        assert.ok(layout.review.pictureShare >= .67 && layout.review.pictureShare <= .80,
          "smaller review controls leave at least two thirds of the card for both pictures");
        assert.ok(Math.abs(layout.review.frameRatio - layout.review.expectedRatio) < .02,
          "camera frame follows the actual output aspect");
        assert.ok(layout.review.imageReady && Math.abs(layout.review.imageWidth - layout.review.frameWidth) < 1,
          "the rendered camera picture fills its frame");
        assert.ok(layout.review.frameWidth > 230 && layout.review.frameHeight > 130,
          "the actual camera image remains readable on a laptop");
        assert.ok(layout.review.verticalOverflow <= 1, "review never scrolls its pictures out of view");
      } else {
        assert.ok(
          layout.setupWidthShare > 0.45 && layout.setupWidthShare < 0.65,
          "the setup card keeps its share of the central workspace",
        );
        assert.ok(layout.setupMonitorOnRight, "the monitor stays beside the setup card");
        assert.ok(
          Math.abs(layout.previewWidth / layout.previewHeight - 16 / 9) < 0.02,
          "the setup monitor preserves its picture aspect ratio",
        );
      }
      assert.deepEqual(layout.overlaps, [], "header elements remain separate");
      assert.deepEqual(
        layout.clipped,
        [],
        "all controls stay inside the panel",
      );
      assert.ok(
        layout.setupNumberPaintedFonts.every((font) => Math.abs(font - 10.5) < 0.2),
        "setup numeric typography paints at the chosen 10.5px size",
      );
      assert.deepEqual(layout.clippedSetupValues, [], "setup decimal values remain fully visible");
      assert.ok(layout.overflow <= 1, "the panel has no horizontal overflow");
      assert.ok(layout.previewWidth >= 220, "preview keeps a readable width");
    }
    for (const [side, forward, backward] of [
      ["left", "ArrowRight", "ArrowLeft"],
      ["right", "ArrowLeft", "ArrowRight"],
    ]) {
      const handle = page.getByTestId(`director-stage-${side}-resizer`);
      const before = Number(await handle.getAttribute("aria-valuenow"));
      await handle.focus();
      await handle.press(forward);
      assert.equal(
        Number(await handle.getAttribute("aria-valuenow")),
        before + 8,
      );
      await handle.press(backward);
      assert.equal(Number(await handle.getAttribute("aria-valuenow")), before);
    }
    await page.locator(".cw-stage-console").screenshot({
      timeout: 60000,
      path: `${out}/responsive-step${step}-${viewport.width}.png`,
    });
  }
  await page.setViewportSize(originalViewport);
  await resize("left", originalWidths[0]);
  await resize("right", originalWidths[1]);
}
async function place() {
  const surface = dialog.locator("[data-move-geometry] canvas");
  await surface.waitFor();
  const bounds = await surface.boundingBox();
  const x = bounds.x + bounds.width * 0.46,
    y = bounds.y + bounds.height * 0.65;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, y - 75, { steps: 10 });
  await page.mouse.up();
  await dialog.getByRole("button", { name: new RegExp(L.next) }).waitFor();
  await dialog.locator('img[data-move-view="camera"]').waitFor();
}
async function rotateBearing() {
  await page.waitForFunction(
    () =>
      document
        .querySelector(".cw-stage-move-monitor")
        ?.getAttribute("aria-busy") === "false",
  );
  const canvas = dialog.locator("[data-move-geometry] canvas");
  const bounds = await canvas.boundingBox();
  const points = JSON.parse(
    execFileSync(
      pythonExecutable(),
      [
        "-c",
        `
import io,json,sys
from PIL import Image
image=Image.open(io.BytesIO(sys.stdin.buffer.read())).convert('RGB')
points=[(x,y) for y in range(image.height) for x in range(image.width) if (lambda p:p[1]>180 and 70<p[0]<170 and p[2]<140)(image.getpixel((x,y)))]
assert points, 'green bearing arc is visible'
green=set(points)
# The solid diamond has a thicker interior than the arc. Start on its center.
center=max(points,key=lambda p:sum((p[0]+dx,p[1]+dy) in green for dx in range(-3,4) for dy in range(-3,4)))
assert sum((center[0]+dx,center[1]+dy) in green for dx in range(-2,3) for dy in range(-2,3)) >= 20, 'solid green diamond is visible'
print(json.dumps([center,min(points)]))
`,
      ],
      { input: await canvas.screenshot() },
    ).toString(),
  );
  const before = await dialog
    .locator('img[data-move-view="camera"]')
    .getAttribute("src");
  await page.mouse.move(bounds.x + points[0][0], bounds.y + points[0][1]);
  await page.mouse.down();
  await page.mouse.move(bounds.x + points[1][0], bounds.y + points[1][1], {
    steps: 12,
  });
  await page.mouse.up();
  await page.waitForFunction(
    (before) =>
      document
        .querySelector(".cw-stage-move-monitor img")
        ?.getAttribute("src") !== before,
    before,
  );
}
async function dragClip(edge, dx) {
  const clip = page.locator(
    '[data-track-kind="camera-move-draft"] [data-camera-move-id]',
  );
  const bounds = await clip.boundingBox();
  const x =
    edge === "left"
      ? bounds.x + 3
      : edge === "right"
        ? bounds.x + bounds.width - 3
        : bounds.x + bounds.width / 2;
  await page.mouse.move(x, bounds.y + bounds.height / 2);
  await page.mouse.down();
  await page.mouse.move(x + dx, bounds.y + bounds.height / 2, { steps: 15 });
  await page.mouse.up();
}
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${pid}?creation=unified`);
  await page.getByRole("button", { name: L.open, exact: true }).click();
  await page.getByRole("button", { name: L.dynamic, exact: true }).click();
  await page.getByRole("tab", { name: L.cameras, exact: true }).click();
  initialLayout = await page.evaluate(() =>
    Object.fromEntries(
      ["left", "right", "bottom"].map((name) => {
        const r = document
          .querySelector(`.cw-stage-${name}`)
          .getBoundingClientRect();
        return [name, { x: r.x, y: r.y, width: r.width, height: r.height }];
      }),
    ),
  );
  const before = await saved();
  assert.equal(
    await page.getByLabel(L.target, { exact: true }).count(),
    0,
    "no destination-camera selector",
  );
  assert.equal(
    await page
      .getByRole("button", {
        name: locale === "zh-CN" ? "螺旋上升" : "Spiral rise",
        exact: true,
      })
      .count(),
    0,
  );
  await page.getByRole("button", { name: L.push, exact: true }).click();
  await dialog.locator("[data-move-geometry] canvas").waitFor();
  assert.equal(await dialog.locator('img[data-move-view="camera"]').count(), 0);
  assert.equal(
    await dialog.getByRole("spinbutton").count(),
    0,
    "step one uses the gizmo without extra fields",
  );
  assert.equal(await dialog.getByRole("textbox").count(), 0, "no Agent input");
  await snapshot("step1-unplaced");
  await place();
  await snapshot("step1-placed");
  await checkResponsiveLayout(1);
  const geometry = dialog.locator("[data-move-geometry] canvas");
  await geometry.focus();
  await page.keyboard.press("ArrowRight");
  assert.deepEqual(
    await saved(),
    before,
    "placement and gizmo edits remain drafts",
  );
  await next();
  assert.equal(await dialog.getByRole("spinbutton").count(), 1);
  await dialog
    .getByRole("spinbutton", { name: text.distance, exact: true })
    .fill("4.42");
  await rotateBearing();
  assert.ok(
    Math.abs(
      Number(
        await dialog
          .getByRole("spinbutton", { name: text.distance, exact: true })
          .inputValue(),
      ) - 4.42,
    ) < 0.001,
  );
  await snapshot("step2-bearing");
  await checkResponsiveLayout(2);
  await next();
  assert.equal(
    await dialog.locator(".cw-stage-move-previews figure").count(),
    2,
  );
  const start = dialog.getByRole("spinbutton", { name: L.start, exact: true });
  const duration = dialog.getByRole("spinbutton", {
    name: text.duration,
    exact: true,
  });
  await start.fill("1");
  await duration.fill("2");
  await dialog
    .getByRole("slider", { name: text.amplitude, exact: true })
    .fill("3");
  await checkMovementClipBounds("camera-move-draft");
  await snapshot("step3-timing");
  await checkReviewTimelineLayering();
  await checkResponsiveLayout(3);
  await dragClip("move", -1000);
  assert.equal(Number(await start.inputValue()), 0, "body drag clamps at zero");
  assert.equal(
    await dialog.getByRole("alert").count(),
    0,
    "zero boundary needs no warning",
  );
  await start.fill("1");
  await dragClip("left", -1000);
  assert.equal(
    Number(await start.inputValue()),
    0,
    "left handle also clamps at zero",
  );
  assert.equal(Number(await duration.inputValue()), 3);
  await dragClip("right", 1000);
  assert.ok(
    Number(await duration.inputValue()) <= 4.32 + 1e-6,
    "push-in handle stops before its look-at point",
  );
  await duration.fill("2");
  assert.equal(
    await dialog.locator(".cw-stage-move-preview-transport").count(),
    0,
  );
  assert.equal(await page.locator(".cw-stage-playhead-slider").count(), 0);
  assert.equal(await page.locator(".cw-stage-transport-play").count(), 0);
  assert.equal(
    await page
      .locator(
        '[data-testid="director-stage-timeline"] [data-track-kind="camera-move-draft"] [data-camera-move-id]',
      )
      .count(),
    1,
  );
  await page.evaluate(() => {
    window.loopSamples = [];
    window.loopProbe = setInterval(
      () =>
        window.loopSamples.push(
          Number(
            document.querySelector(".cw-stage-move-previews")?.dataset
              .previewTime,
          ),
        ),
      80,
    );
  });
  await page.waitForFunction(() =>
    window.loopSamples.some((n, i, a) => i && n < a[i - 1] - 0.5),
  );
  await page.evaluate(() => clearInterval(window.loopProbe));
  assert.deepEqual(
    await saved(),
    before,
    "preview, time dragging and playback do not save",
  );
  await cancel();
  assert.deepEqual(await saved(), before, "cancel leaves no camera or recipe");
  // Re-enter and verify atomic creation, persistence, editable recipe and no easing.
  await page.getByRole("button", { name: L.push, exact: true }).click();
  await place();
  await next();
  await next();
  await dialog
    .getByRole("slider", { name: text.amplitude, exact: true })
    .fill("3");
  await dialog
    .getByRole("spinbutton", { name: text.duration, exact: true })
    .fill("2");
  await dialog.getByRole("button", { name: new RegExp(L.apply) }).click();
  await dialog.waitFor({ state: "hidden" });
  const applied = doc(
    await until(
      (s) => doc(s).data.cameras.length === before.data.cameras.length + 1,
    ),
  );
  const camera = applied.data.cameras.at(-1),
    clip = camera.moveClips[0];
  await checkMovementClipBounds("camera-moves");
  assert.equal(camera.moveClips.length, 1);
  assert.equal(clip.parameters.distance, 2);
  assert.equal(clip.duration, 2);
  assert.ok(
    Math.abs(clip.startingPose.position.y - clip.startingPose.target.y) < 1e-10,
  );
  assert.ok(clip.startingPose.target.y > 0);
  assert.equal("easing" in clip, false);
  assert.equal(clip.presetId, "push-in");
  assert.deepEqual(
    applied.data.cameras.slice(0, -1).map(({ keyframes, ...camera }) => camera),
    before.data.cameras.map(({ keyframes, ...camera }) => camera),
    "existing authoritative camera channels and framing are untouched",
  );
  const samples = await page.evaluate(
    async ({ data, id }) => {
      const { sampleStageCamera } =
        await import("/src/features/media-tools/stageDocument.ts");
      return [0, 0.5, 1, 1.5, 2].map((time) =>
        sampleStageCamera(data, id, time),
      );
    },
    { data: applied.data, id: camera.id },
  );
  for (let i = 1; i < samples.length; i++)
    assert.ok(
      Math.abs(
        Math.hypot(
          ...["x", "y", "z"].map(
            (a) => samples[i].position[a] - samples[i - 1].position[a],
          ),
        ) - 0.5,
      ) < 1e-8,
    );
  await page.locator(`[data-camera-move-id="${clip.id}"]`).click();
  await next();
  await next();
  assert.equal(
    Number(
      await dialog
        .getByRole("spinbutton", { name: text.duration, exact: true })
        .inputValue(),
    ),
    2,
  );
  await cancel();
  await page.reload();
  await page.getByRole("button", { name: L.open, exact: true }).click();
  await page.getByRole("tab", { name: L.cameras, exact: true }).click();
  assert.deepEqual(
    (await saved()).data.cameras.at(-1),
    camera,
    "reopening retains camera, recipe and parameters",
  );
  // Each remaining preset shares the same scene-first steps and cancels cleanly.
  const catalog = await page.evaluate(async () => {
    const { CAMERA_MOVE_PRESETS } =
      await import("/src/features/media-tools/stageCameraMoves.ts");
    return CAMERA_MOVE_PRESETS;
  });
  for (const preset of catalog) {
    if (preset.id === "push-in") continue;
    await page
      .getByRole("button", { name: preset.names[locale], exact: true })
      .click();
    await place();
    await next();
    await next();
    assert.equal(
      await dialog.getByRole("combobox").count(),
      0,
      "no extra path or direction selection",
    );
    assert.equal(
      await dialog
        .getByRole("slider", { name: text.amplitude, exact: true })
        .getAttribute("min"),
      "0.1",
    );
    assert.equal(
      await dialog
        .getByRole("slider", { name: text.amplitude, exact: true })
        .getAttribute("max"),
      "3",
    );
    const issues = await dialog.getByRole("alert").allTextContents();
    assert.deepEqual(issues, [], `${preset.id}: ${issues}`);
    await cancel();
  }
  assert.deepEqual((await saved()).data.cameras.at(-1), camera);
  assert.deepEqual(errors, []);
  writeFileSync(
    `${out}/report.json`,
    JSON.stringify(
      {
        locale,
        projectId: pid,
        documentId: did,
        presets: catalog.map((p) => p.id),
        camera,
        uniformSamples: samples,
        checks: [
          "three-step central viewport layout",
          "side panels and Dynamic timeline keep their bounds",
          "green diamond bearing drag",
          "temporary clip in the shared timeline",
          "automatic looping without duplicate transport",
          "gizmo",
          "temporary camera",
          "negative-time clamping",
          "uniform speed",
          "atomic apply",
          "cancel",
          "reopen",
        ],
        errors,
      },
      null,
      2,
    ),
  );
  console.log(
    JSON.stringify({ locale, pid, did, presets: catalog.length, out }),
  );
} catch (error) {
  await page.screenshot({ path: `${out}/failure.png` }).catch(() => {});
  writeFileSync(
    `${out}/failure.json`,
    JSON.stringify(
      {
        error: String(error),
        text: await page.locator("body").innerText(),
        errors,
      },
      null,
      2,
    ),
  );
  throw error;
} finally {
  await browser.close();
}
