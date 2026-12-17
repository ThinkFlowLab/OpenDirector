/**
 * V1 visual-alignment evidence for the Director Stage workbench shell.
 *
 * The assertions intentionally cover geometry and computed surface colors,
 * while the PNG is the human comparison artifact against the local Jiemeng
 * screenshots. DIRECTOR_STAGE_LOCALE reruns the journey in another UI language
 * and writes its pictures under a name ending in that language.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);

const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
const L = {
  "en-US": {
    saved: "Saved on this device",
    addStage: "Add Director Stage",
    apply: "Apply edits",
    openStage: "Open Director Stage",
    helpTitle: "Director console controls",
    closeHelp: "Close help",
    viewSettings: "View settings",
    viewSettingsRail: "View settings overlay",
    person: "Person 1",
    staticMode: "Static",
    dynamicMode: "Dynamic",
    assetSearch: "Search assets",
    brand: "3D Director Stage",
    charactersTab: "Characters",
    camerasTab: "Cameras",
    addCamera: "Add camera",
    position: "Position",
    frontMedium: "Front medium",
    editCamera: "Edit camera",
    previewSource: "Director preview source",
    cameraPreview: "Camera preview",
    moveCameraPreview: "Move camera preview",
    viewfinder: "Viewfinder",
  },
  "zh-CN": {
    saved: "已保存到本机",
    addStage: "添加导演台",
    apply: "应用编辑",
    openStage: "打开导演台",
    helpTitle: "导演台操作",
    closeHelp: "关闭帮助",
    viewSettings: "视图设置",
    viewSettingsRail: "视图设置浮层",
    person: "人物 1",
    staticMode: "静态",
    dynamicMode: "动态",
    assetSearch: "搜索素材",
    brand: "3D导演台",
    charactersTab: "角色",
    camerasTab: "机位",
    addCamera: "添加机位",
    position: "位置",
    frontMedium: "正面中景",
    editCamera: "编辑机位",
    previewSource: "导演预览来源",
    cameraPreview: "机位预览",
    moveCameraPreview: "移动机位预览",
    viewfinder: "取景器",
  },
}[locale];
assert.ok(L, `Unsupported DIRECTOR_STAGE_LOCALE: ${locale}`);

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};

async function call(pathname, body) {
  const response = await fetch(api + pathname, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, `${response.status}: ${await response.clone().text()}`);
  return response.json();
}

assert.equal((await call("/api/creation-test-health")).isolated, true);

/** The view every stage opens with. The viewport camera is the director's own and
 * never a stage camera, so a point of the stage is put on screen from here. */
const DIRECTOR_VIEW = {
  eye: { x: 8, y: 6, z: 10 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};
const DIRECTOR_BASIS = (() => {
  const sub = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
  const cross = (a, b) => ({
    x: a.y * b.z - a.z * b.y,
    y: a.z * b.x - a.x * b.z,
    z: a.x * b.y - a.y * b.x,
  });
  const dot = (a, b) => a.x * b.x + a.y * b.y + a.z * b.z;
  const unit = (a) => {
    const length = Math.hypot(a.x, a.y, a.z);
    return { x: a.x / length, y: a.y / length, z: a.z / length };
  };
  const forward = unit(sub(DIRECTOR_VIEW.target, DIRECTOR_VIEW.eye));
  const right = unit(cross(forward, { x: 0, y: 1, z: 0 }));
  return { sub, dot, forward, right, up: cross(right, forward) };
})();
/** Where a point of the stage lies on screen in the director view, inside the box
 * of the viewport. */
const directorViewPoint = (point, box) => {
  const view = DIRECTOR_BASIS.sub(point, DIRECTOR_VIEW.eye);
  const halfHeight =
    DIRECTOR_BASIS.dot(view, DIRECTOR_BASIS.forward) *
    Math.tan((DIRECTOR_VIEW.fov * Math.PI) / 360);
  return {
    x: box.x + ((DIRECTOR_BASIS.dot(view, DIRECTOR_BASIS.right) / (halfHeight * (box.width / box.height)) + 1) / 2) * box.width,
    y: box.y + ((1 - DIRECTOR_BASIS.dot(view, DIRECTOR_BASIS.up) / halfHeight) / 2) * box.height,
  };
};

const projectId = crypto.randomUUID();
await call(`/api/creation/projects/${projectId}/commands`, {
  commandId: crypto.randomUUID(),
  projectId,
  type: "project.create",
  payload: { name: `Stage visual ${projectId.slice(0, 8)}` },
});

const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
const viewportWidth = Number(process.env.VISUAL_WIDTH ?? 1700);
const viewportHeight = Number(process.env.VISUAL_HEIGHT ?? 1100);
const page = await browser.newPage({
  locale,
  viewport: { width: viewportWidth, height: viewportHeight },
});
page.setDefaultTimeout(20000);
await page.addInitScript((value) => {
  localStorage.setItem("opendirector.locale.v1", value);
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
}, locale);
/** Send one command the way an external caller does, in the session the page holds
 * the project with: a project is open in one session at a time. */
let browserSession;
page.on("request", (request) => {
  browserSession = request.headers()["x-opendirector-session"] ?? browserSession;
});
const send = async (type, payload) => {
  const response = await fetch(
    `${api}/api/creation/projects/${projectId}/commands`,
    {
      method: "POST",
      headers: {
        ...headers,
        ...(browserSession ? { "X-OpenDirector-Session": browserSession } : {}),
      },
      body: JSON.stringify({
        commandId: crypto.randomUUID(),
        projectId,
        type,
        payload,
      }),
    },
  );
  assert.ok(
    response.ok,
    `${type}: ${response.status}: ${await response.clone().text()}`,
  );
  return response.json();
};

const outputDirectory = path.resolve(process.env.DIRECTOR_STAGE_VISUAL_OUTPUT ?? "artifacts/director-stage/visual");
fs.mkdirSync(outputDirectory, { recursive: true });
/** The English pictures keep the names they have always had; another language's
 * end with its code. */
const picture = (name) =>
  path.join(
    outputDirectory,
    `v${name}-${viewportWidth}x${viewportHeight}${locale === "en-US" ? "" : `.${locale}`}.png`,
  );
const screenshotPath = picture("1-stage-shell");
const dynamicScreenshotPath = picture("2-stage-dynamic");
const viewSettingsScreenshotPath = picture("5-stage-view-settings");
const pipScreenshotPath = picture("5-stage-pip");
const viewfinderScreenshotPath = picture("5-stage-shoot");

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText(L.saved, { exact: true }).waitFor();
  await page.getByRole("button", { name: L.addStage, exact: true }).click();
  const apply = page.getByRole("button", { name: L.apply, exact: true });
  await apply.click();
  await apply.waitFor({ state: "detached" });
  await page.getByRole("button", { name: L.openStage, exact: true }).click();
  await apply.waitFor();
  await page
    .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
    .first()
    .click();
  await page.locator(".cw-stage-placehint").waitFor();
  const scene = page.locator(".cw-stage-scene");
  const sceneBox = await scene.boundingBox();
  assert.ok(sceneBox);
  await page.mouse.click(
    sceneBox.x + sceneBox.width * 0.62,
    sceneBox.y + sceneBox.height * 0.55,
  );
  const help = page.getByRole("dialog", { name: L.helpTitle });
  if (await help.count()) {
    await help.getByRole("button", { name: L.closeHelp, exact: true }).click();
  }

  const shell = page.locator(".cw-stage-console");
  const topbar = page.locator(".cw-stage-topbar");
  const left = page.locator(".cw-stage-left");
  const right = page.locator(".cw-stage-right");
  const bottom = page.locator(".cw-stage-bottom");
  const staticMode = page.getByRole("button", { name: L.staticMode, exact: true });
  const dynamicMode = page.getByRole("button", { name: L.dynamicMode, exact: true });
  const brand = page.locator(".cw-stage-identity h2");
  const assetSearch = page.locator(".cw-stage-asset-search input");
  const objectGrid = page.locator(".cw-stage-object-grid");
  await shell.waitFor();

  const [shellBox, topbarBox, leftBox, rightBox] = await Promise.all(
    [shell, topbar, left, right].map((locator) => locator.boundingBox()),
  );
  assert.ok(shellBox && topbarBox && leftBox && rightBox);
  assert.equal(shellBox.x, 0);
  assert.equal(shellBox.y, 0);
  assert.equal(shellBox.width, viewportWidth);
  assert.equal(shellBox.height, viewportHeight);
  assert.ok(Math.abs(topbarBox.height - 38) <= 1);
  assert.equal(leftBox.x, 0);
  assert.ok(Math.abs(leftBox.width - 184) <= 1);
  assert.ok(Math.abs(leftBox.y - 38) <= 1);
  assert.equal(rightBox.x + rightBox.width, viewportWidth);
  assert.ok(Math.abs(rightBox.width - 153) <= 1);
  assert.ok(Math.abs(rightBox.y - 38) <= 1);
  assert.equal(
    await topbar.getByRole("button", { name: L.viewSettings, exact: true }).count(),
    0,
  );
  const rightTree = page.locator(".cw-stage-right-tree-panel");
  const treeSearch = rightTree.locator(".cw-stage-tree-search input");
  const inspector = page.locator(".cw-stage-inspector");
  const inspectorScroll = inspector.locator(".cw-stage-inspector-scroll");
  await Promise.all([rightTree.waitFor(), treeSearch.waitFor(), inspector.waitFor()]);
  const [rightTreeBox, inspectorBox, inspectorScrollBox] = await Promise.all([
    rightTree.boundingBox(),
    inspector.boundingBox(),
    inspectorScroll.boundingBox(),
  ]);
  assert.ok(rightTreeBox && inspectorBox && inspectorScrollBox);
  assert.ok(Math.abs(rightTreeBox.x - (rightBox.x + 1)) <= 1);
  assert.ok(
    Math.abs(rightTreeBox.x + rightTreeBox.width - (rightBox.x + rightBox.width)) <= 1,
  );
  assert.ok(rightTreeBox.height <= Math.ceil(rightBox.height * 0.42));
  assert.ok(rightTreeBox.height < rightBox.height);
  assert.ok(Math.abs(inspectorBox.y - (rightTreeBox.y + rightTreeBox.height)) <= 1);
  assert.ok(
    Math.abs(inspectorBox.height - (rightBox.height - rightTreeBox.height)) <= 1,
  );
  assert.equal(
    await right.evaluate((element) => getComputedStyle(element).overflowY),
    "hidden",
  );
  assert.equal(
    await inspectorScroll.evaluate((element) => getComputedStyle(element).overflowY),
    "auto",
  );
  await treeSearch.fill(L.person);
  const filteredRows = rightTree.locator(".cw-stage-tree-row");
  assert.ok((await filteredRows.count()) >= 1);
  assert.equal(
    await filteredRows.filter({ hasText: L.person }).count(),
    await filteredRows.count(),
  );
  await treeSearch.fill("");
  assert.equal(await staticMode.getAttribute("aria-pressed"), "true");
  assert.equal(await dynamicMode.getAttribute("aria-pressed"), "false");
  assert.equal(await bottom.count(), 0);
  const viewInfo = page.locator(".cw-stage-viewinfo");
  await viewInfo.waitFor();
  const staticSceneBox = await scene.boundingBox();
  const staticViewInfoBox = await viewInfo.boundingBox();
  assert.ok(staticSceneBox && staticViewInfoBox);
  assert.equal(await shell.getAttribute("data-preview-mode"), "static");
  assert.ok(
    Math.abs(
      staticViewInfoBox.y +
        staticViewInfoBox.height -
        (staticSceneBox.y + staticSceneBox.height - 12),
    ) <= 1,
  );
  await dynamicMode.click();
  await bottom.waitFor();
  const timeOutput = bottom.locator(".cw-stage-transport > output").first();
  await timeOutput.waitFor();
  const timeAtModeSwitch = await timeOutput.textContent();
  await page.waitForTimeout(350);
  assert.equal(
    await timeOutput.textContent(),
    timeAtModeSwitch,
    "switching to dynamic mode must not start playback",
  );
  const bottomBox = await bottom.boundingBox();
  assert.ok(bottomBox);
  assert.equal(bottomBox.x, 0);
  assert.equal(bottomBox.width, viewportWidth);
  assert.ok(Math.abs(bottomBox.height - 176) <= 1);
  const dynamicViewInfoBox = await viewInfo.boundingBox();
  assert.ok(dynamicViewInfoBox);
  assert.equal(await shell.getAttribute("data-preview-mode"), "dynamic");
  assert.ok(
    Math.abs(
      dynamicViewInfoBox.y +
        dynamicViewInfoBox.height -
        (bottomBox.y - 12),
    ) <= 1,
  );
  assert.equal(await dynamicMode.getAttribute("aria-pressed"), "true");
  assert.equal(await staticMode.getAttribute("aria-pressed"), "false");
  await page.screenshot({ path: dynamicScreenshotPath, fullPage: false });
  const gizmoRail = page.locator(".cw-stage-gizmo");
  const gizmoBox = await gizmoRail.boundingBox();
  assert.ok(gizmoBox);
  assert.ok(Math.abs(gizmoBox.x - (leftBox.width + 12)) <= 1);
  assert.ok(Math.abs(gizmoBox.width - 34) <= 1);
  assert.ok(Math.abs(gizmoBox.y - 50) <= 1);

  const viewSettingsButton = gizmoRail.getByRole("button", {
    name: L.viewSettingsRail,
    exact: true,
  });
  await viewSettingsButton.click();
  const viewMenu = page.getByRole("dialog", {
    name: L.viewSettings,
    exact: true,
  });
  await viewMenu.waitFor();
  const viewMenuBox = await viewMenu.boundingBox();
  const viewSettingsButtonBox = await viewSettingsButton.boundingBox();
  assert.ok(viewMenuBox);
  assert.ok(viewSettingsButtonBox);
  const viewButtonCenterY =
    viewSettingsButtonBox.y + viewSettingsButtonBox.height / 2;
  const viewMenuCenterY = viewMenuBox.y + viewMenuBox.height / 2;
  assert.ok(
    Math.abs(viewMenuCenterY - viewButtonCenterY) <= 1,
    `view settings menu is centered on its button (${viewMenuCenterY} vs ${viewButtonCenterY})`,
  );
  assert.ok(
    viewMenuBox.x >= viewSettingsButtonBox.x + viewSettingsButtonBox.width - 1,
    `view settings menu opens beside its button (${viewMenuBox.x} vs ${viewSettingsButtonBox.x + viewSettingsButtonBox.width})`,
  );
  assert.ok(viewMenuBox.width >= 200);
  await page.screenshot({ path: viewSettingsScreenshotPath, fullPage: false });
  await viewSettingsButton.click();
  await viewMenu.waitFor({ state: "detached" });
  await viewSettingsButton.click();
  await viewMenu.waitFor();
  const sceneForDismiss = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(sceneForDismiss);
  await page.mouse.click(
    sceneForDismiss.x + sceneForDismiss.width / 2,
    sceneForDismiss.y + sceneForDismiss.height / 2,
  );
  await viewMenu.waitFor({ state: "detached" });

  // The right object tree is the source for camera selection. The left camera
  // tab keeps presets and moves, but no longer duplicates the camera list. A camera
  // is added by placing a preset on a subject: the preset is armed, then the
  // subject is clicked where the director's view shows it.
  await page.getByRole("tab", { name: L.camerasTab, exact: true }).click();
  const cameraTree = page.locator(".cw-stage-tree").first();
  assert.equal(
    await page.getByRole("button", { name: L.addCamera, exact: true }).count(),
    0,
  );
  assert.equal(await page.locator(".cw-stage-camera-list").count(), 0);
  // The subject the preset is placed on: the person this journey placed, selected
  // by its row in the tree so that the inspector shows where it stands.
  await rightTree.getByRole("button", { name: L.person, exact: true }).click();
  const subjectAxis = (axis) =>
    page.getByLabel(`${L.position} ${axis}`, { exact: true }).inputValue();
  const subject = {
    x: Number(await subjectAxis("X")),
    y: Number(await subjectAxis("Y")),
    z: Number(await subjectAxis("Z")),
  };
  const preset = page.getByRole("button", { name: L.frontMedium, exact: true });
  await preset.click();
  assert.equal(await preset.getAttribute("aria-pressed"), "true");
  const subjectBox = await scene.boundingBox();
  assert.ok(subjectBox);
  const subjectPoint = directorViewPoint(
    { x: subject.x, y: subject.y + 0.9, z: subject.z },
    subjectBox,
  );
  await page.mouse.click(subjectPoint.x, subjectPoint.y);
  assert.equal(await preset.getAttribute("aria-pressed"), "false");
  assert.equal(
    await cameraTree.locator(".cw-stage-camera-tree-row").count(),
    2,
  );
  assert.equal(
    await cameraTree.locator(".cw-stage-camera-tree-row-child").count(),
    2,
  );
  const editCamera = page.getByRole("combobox", {
    name: L.editCamera,
    exact: true,
  });
  const secondCameraId = await editCamera.inputValue();
  assert.ok(secondCameraId, "the placed camera is the one the inspector edits");

  const cameraPreviewButton = page.getByRole("button", {
    name: L.cameraPreview,
    exact: true,
  });
  assert.equal(await cameraPreviewButton.getAttribute("aria-expanded"), "true");
  const pipFrame = page.locator(".cw-stage-pipframe");
  const pipCanvas = page.locator(".cw-stage-pipcanvas");
  await pipFrame.waitFor();
  await pipCanvas.waitFor({ state: "visible" });
  // The open frame carries the preview-source selector, the same element the
  // inspector shows, under the same name. It shows the camera that was placed.
  const inspectorSource = page
    .locator(".cw-stage-inspector")
    .getByRole("combobox", { name: L.previewSource, exact: true });
  const previewCamera = pipFrame.getByRole("combobox", {
    name: L.previewSource,
    exact: true,
  });
  await previewCamera.waitFor();
  assert.equal(
    await inspectorSource.count(),
    1,
    "the inspector's selector carries the same name",
  );
  assert.equal(await previewCamera.inputValue(), `camera:${secondCameraId}`);
  assert.equal(await previewCamera.locator("option").count(), 3);
  // The selector's second option is the camera the stage opened with.
  const firstCameraOption = await previewCamera
    .locator("option")
    .nth(1)
    .getAttribute("value");
  assert.notEqual(firstCameraOption, `camera:${secondCameraId}`);
  assert.equal(await editCamera.inputValue(), secondCameraId);
  const frameSignature = () =>
    pipCanvas.evaluate((canvas) => {
      const context = canvas.getContext("2d");
      if (!context || !canvas.width || !canvas.height) return "empty";
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
      let hash = 2166136261;
      for (let index = 0; index < pixels.length; index += 97)
        hash = Math.imul(hash ^ pixels[index], 16777619);
      return `${canvas.width}x${canvas.height}:${hash >>> 0}`;
    });
  await page.waitForTimeout(250);
  const cameraTwoFrame = await frameSignature();
  await previewCamera.selectOption(firstCameraOption);
  // One choice: the inspector's selector follows the frame's.
  assert.equal(await inspectorSource.inputValue(), firstCameraOption);
  assert.equal(await editCamera.inputValue(), secondCameraId);
  await page.waitForTimeout(250);
  const cameraOneFrame = await frameSignature();
  assert.notEqual(
    cameraOneFrame,
    cameraTwoFrame,
    "switching the preview camera changes the rendered preview pixels",
  );
  /** Of a canvas, the pixels that are the transform handles' red, green or blue.
   * The stage itself is grey and white, so it has none of them. */
  const handlePixels = (locator) =>
    locator.evaluate(
      (element) =>
        new Promise((resolve, reject) => {
          const image = new Image();
          image.onload = () => {
            const copy = document.createElement("canvas");
            copy.width = image.naturalWidth;
            copy.height = image.naturalHeight;
            const context = copy.getContext("2d");
            context.drawImage(image, 0, 0);
            const { data } = context.getImageData(0, 0, copy.width, copy.height);
            const found = { red: 0, green: 0, blue: 0 };
            for (let offset = 0; offset < data.length; offset += 4) {
              const [red, green, blue] = [
                data[offset],
                data[offset + 1],
                data[offset + 2],
              ];
              if (red > 190 && green < 90 && blue < 90) found.red += 1;
              if (green > 190 && red < 90 && blue < 90) found.green += 1;
              if (blue > 190 && red < 90 && green < 120) found.blue += 1;
            }
            resolve(found);
          };
          image.onerror = () => reject(new Error("the picture did not decode"));
          image.src = element.toDataURL();
        }),
    );
  // The placed camera is still selected, so its translate handles stand in the
  // scene, and from the first camera they are in view. The preview shows the stage
  // as that camera sees it, without them.
  const handles = {
    director: await handlePixels(
      scene.locator("canvas:not(.cw-stage-pipcanvas)").first(),
    ),
    preview: await handlePixels(pipCanvas),
  };
  assert.ok(
    handles.director.red > 0 &&
      handles.director.green > 0 &&
      handles.director.blue > 0,
    `the director's view shows the selected camera's handles: ${JSON.stringify(handles.director)}`,
  );
  assert.deepEqual(
    handles.preview,
    { red: 0, green: 0, blue: 0 },
    "the camera preview shows no transform handles",
  );
  const pipBox = await pipFrame.boundingBox();
  const pipCanvasBox = await pipCanvas.boundingBox();
  assert.ok(pipBox && pipCanvasBox);
  assert.ok(Math.abs(pipBox.x + pipBox.width - (viewportWidth - rightBox.width - 16)) <= 1);
  assert.ok(Math.abs(pipBox.y - 54) <= 1);
  assert.ok(Math.abs(pipBox.width - 264) <= 1);
  assert.ok(Math.abs(pipCanvasBox.x - pipBox.x) <= 1);
  assert.ok(Math.abs(pipCanvasBox.y - pipBox.y) <= 1);
  assert.ok(Math.abs(pipCanvasBox.width - pipBox.width) <= 1);
  assert.ok(Math.abs(pipCanvasBox.height - pipBox.height) <= 1);
  // The selector fits in the frame's bar: it neither covers the drag handle nor
  // the collapse toggle, and it stays inside the frame.
  const [grabBox, toggleBox, selectorBox] = await Promise.all(
    [
      pipFrame.getByRole("button", { name: L.moveCameraPreview }),
      cameraPreviewButton,
      previewCamera,
    ].map((locator) => locator.boundingBox()),
  );
  assert.ok(grabBox && toggleBox && selectorBox);
  const apart = (a, b) =>
    a.x + a.width <= b.x + 1 || b.x + b.width <= a.x + 1 || a.y + a.height <= b.y + 1 || b.y + b.height <= a.y + 1;
  assert.ok(apart(selectorBox, grabBox), `the selector leaves the drag handle clear: ${JSON.stringify({ selectorBox, grabBox })}`);
  assert.ok(apart(selectorBox, toggleBox), `the selector leaves the collapse toggle clear: ${JSON.stringify({ selectorBox, toggleBox })}`);
  assert.ok(
    selectorBox.x >= pipBox.x - 1 &&
      selectorBox.y >= pipBox.y - 1 &&
      selectorBox.x + selectorBox.width <= pipBox.x + pipBox.width + 1 &&
      selectorBox.y + selectorBox.height <= pipBox.y + pipBox.height + 1,
    `the selector stays inside the frame: ${JSON.stringify({ selectorBox, pipBox })}`,
  );
  await page.waitForTimeout(250);
  await page.screenshot({ path: pipScreenshotPath, fullPage: false });
  // Collapsed, the frame stays as its label and toggle and carries is-collapsed.
  await cameraPreviewButton.click();
  await pipCanvas.waitFor({ state: "hidden" });
  assert.equal(await cameraPreviewButton.getAttribute("aria-expanded"), "false");
  assert.match(await pipFrame.getAttribute("class"), /\bis-collapsed\b/);
  await pipFrame.getByText(L.cameraPreview, { exact: true }).waitFor();
  await cameraPreviewButton.press("Enter");
  await pipCanvas.waitFor({ state: "visible" });
  assert.doesNotMatch(await pipFrame.getAttribute("class"), /\bis-collapsed\b/);
  assert.equal(await cameraPreviewButton.getAttribute("aria-expanded"), "true");

  const previewHandle = pipFrame.getByRole("button", { name: L.moveCameraPreview });
  const handleBox = await previewHandle.boundingBox();
  assert.ok(handleBox);
  await page.mouse.move(handleBox.x + handleBox.width / 2, handleBox.y + handleBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(0, viewportHeight, { steps: 8 });
  await page.mouse.up();
  const movedFrame = await pipFrame.boundingBox();
  assert.ok(movedFrame);
  assert.ok(movedFrame.x >= leftBox.x + leftBox.width);
  assert.ok(movedFrame.y + movedFrame.height <= bottomBox.y);
  assert.ok(movedFrame.x < pipBox.x && movedFrame.y > pipBox.y);
  const expandedToggle = await cameraPreviewButton.boundingBox();
  assert.ok(expandedToggle);
  await cameraPreviewButton.click();
  await pipCanvas.waitFor({ state: "hidden" });
  await pipFrame.getByText(L.cameraPreview, { exact: true }).waitFor();
  const collapsedToggle = await cameraPreviewButton.boundingBox();
  assert.ok(collapsedToggle);
  assert.equal(collapsedToggle.x, expandedToggle.x);
  assert.equal(collapsedToggle.y, expandedToggle.y);
  await cameraPreviewButton.press("Enter");
  await pipCanvas.waitFor({ state: "visible" });

  const viewfinderButton = page.getByRole("button", {
    name: L.viewfinder,
    exact: true,
  });
  await viewfinderButton.click();
  await page.locator(".cw-stage-fovbar").waitFor();
  assert.equal(await left.isVisible(), false);
  assert.equal(await right.isVisible(), false);
  assert.equal(await bottom.isVisible(), false);
  const sceneFrame = await scene.evaluate((element) => {
    const { outlineWidth, outlineStyle } = getComputedStyle(element);
    return { outlineWidth, outlineStyle };
  });
  assert.deepEqual(sceneFrame, { outlineWidth: "1px", outlineStyle: "solid" });
  await page.screenshot({ path: viewfinderScreenshotPath, fullPage: false });
  await viewfinderButton.click();
  await page.locator(".cw-stage-fovbar").waitFor({ state: "detached" });
  await page.getByRole("tab", { name: L.charactersTab, exact: true }).click();
  await cameraPreviewButton.click();
  await pipCanvas.waitFor({ state: "hidden" });
  assert.equal(await cameraPreviewButton.getAttribute("aria-expanded"), "false");
  await cameraPreviewButton.press("Enter");
  await pipCanvas.waitFor({ state: "visible" });
  await staticMode.click();
  await bottom.waitFor({ state: "detached" });
  assert.equal(await brand.textContent(), L.brand);
  assert.equal(
    await assetSearch.getAttribute("placeholder"),
    L.assetSearch,
  );
  assert.equal(await objectGrid.evaluate((element) => getComputedStyle(element).display), "grid");
  assert.equal(
    await objectGrid.evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length),
    2,
  );
  const objectCards = objectGrid.locator("button");
  const objectPreviews = objectGrid.locator(".cw-stage-object-preview");
  assert.equal(await objectPreviews.count(), await objectCards.count());
  const firstPreview = objectPreviews.first();
  await firstPreview.locator("img").waitFor({ state: "visible" });
  assert.equal(await firstPreview.getAttribute("data-thumbnail-state"), "ready");
  const thumbnail = firstPreview.locator("img");
  assert.equal(await thumbnail.count(), 1);
  // Builtin template previews render to data URLs; imported models keep
  // their blob: preview URLs. Both must be real, loadable sources.
  assert.match(await thumbnail.getAttribute("src"), /^(blob|data):/);
  assert.ok(await thumbnail.evaluate((element) => element.naturalWidth > 0 && element.naturalHeight > 0));
  assert.equal(
    await firstPreview.getAttribute("data-stage-object-kind"),
    "person",
  );

  const [consoleBackground, leftBackground, rightBackground] =
    await Promise.all(
      [shell, left, right].map((locator) =>
        locator.evaluate((element) => getComputedStyle(element).backgroundColor),
      ),
    );
  assert.equal(consoleBackground, "rgb(11, 11, 11)");
  assert.equal(leftBackground, "rgb(26, 26, 26)");
  assert.equal(rightBackground, "rgb(26, 26, 26)");

  await page.screenshot({ path: screenshotPath, fullPage: false });

  // ─── A camera's own aspect ratio shapes its preview; the Storyboard takes the
  // stage's. The interface has no field for a camera's own aspect, so a second
  // Director Stage is stored the way an Agent stores one, with three cameras that
  // differ only in it. Its one block is cut by the tall camera.
  await apply.click();
  await apply.waitFor({ state: "detached" });
  const stored = (await call(`/api/creation/projects/${projectId}`))
    .editorDocuments.find((document) => document.kind === "director");
  assert.ok(stored, "the journey's stage is stored");
  const { schemaVersion, ...source } = structuredClone(stored);
  const WIDE = "cam-wide";
  const TALL = "cam-tall";
  const SQUARE = "cam-square";
  const shapeCamera = (id, name, aspectRatio) => ({
    id,
    name,
    aspectRatio,
    pose: {
      position: { x: 0, y: 1, z: 5 },
      target: { x: 0, y: 1, z: 0 },
      fov: 45,
    },
    keyframes: [],
    channels: { position: [], target: [], roll: [], focalLength: [] },
  });
  const shapeDocumentId = crypto.randomUUID();
  const shapeItemId = crypto.randomUUID();
  await send("editor.create", {
    document: {
      ...source,
      id: shapeDocumentId,
      revision: 1,
      inputConnections: [],
      data: {
        ...source.data,
        aspectRatio: "16:9",
        cameraSource: "storyboard",
        activeCameraId: WIDE,
        shots: [{ id: "tall-shot", cameraId: TALL, start: 0, duration: 2 }],
        cameras: [
          shapeCamera(WIDE, "Wide", "16:9"),
          shapeCamera(TALL, "Tall", "9:16"),
          shapeCamera(SQUARE, "Square", "1:1"),
        ],
      },
    },
  });
  await send("canvas.show", {
    item: {
      id: shapeItemId,
      projectId,
      kind: "external",
      title: "Shapes",
      position: { x: 2040, y: 262 },
      width: 340,
      height: 180,
      zIndex: 0,
      locked: false,
      parentId: null,
      binding: {
        role: "editor",
        objectRef: {
          objectType: "editor_document",
          id: shapeDocumentId,
          kind: "director",
        },
      },
    },
  });
  const shapeNode = page.locator(`.react-flow__node[data-id="${shapeItemId}"]`);
  await shapeNode.waitFor();
  await shapeNode.click();
  await page.getByRole("button", { name: L.openStage, exact: true }).click();
  await apply.waitFor();
  const shapeFrame = page.locator(".cw-stage-pipframe");
  const shapeSource = shapeFrame.getByRole("combobox", {
    name: L.previewSource,
    exact: true,
  });
  await shapeFrame.waitFor();
  /** The frame is laid out at the aspect of what it shows. */
  const frameShows = async (ratio, what) => {
    await page.waitForTimeout(250);
    const box = await shapeFrame.boundingBox();
    assert.ok(box, what);
    assert.ok(
      Math.abs(box.width / box.height - ratio) <= 0.02,
      `${what}: the frame is ${box.width}x${box.height}`,
    );
  };
  assert.equal(await shapeSource.inputValue(), "storyboard");
  await frameShows(16 / 9, "the Storyboard takes the stage's shape, not its block's camera's");
  for (const [camera, ratio, what] of [
    [TALL, 9 / 16, "a camera with an aspect of its own shapes the frame"],
    [SQUARE, 1, "each camera shapes the frame by its own aspect"],
    [WIDE, 16 / 9, "a camera without a difference takes the stage's shape"],
    ["storyboard", 16 / 9, "back on the Storyboard the frame takes the stage's shape"],
  ]) {
    await shapeSource.selectOption(
      camera === "storyboard" ? camera : `camera:${camera}`,
    );
    await frameShows(ratio, what);
  }
} finally {
  await browser.close();
}

console.log(
  JSON.stringify({
    passed: true,
    screenshot: screenshotPath,
    checks: [
      "fullscreen shell bounds",
      "38px top bar",
      "184px left rail",
      "153px right rail",
      "static mode hides the timeline",
      "dynamic mode shows a 176px bottom timeline",
      "viewport tool rail, view settings, PiP, and shoot overlays are anchored",
      "neutral dark workbench surfaces",
      "right rail object-tree search and independent inspector scroll",
    ],
  }),
);
