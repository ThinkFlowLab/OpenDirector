/** Director Stage camera-preset placement acceptance.
 * A preset is an armed interaction: the next viewport click on a scene object
 * creates a new camera around that object's position and local facing.
 * A new stage opens without a subject, so the journey brings its own: until a
 * character has been placed every preset is disabled and the Cameras tab says
 * why. Placing a camera is also the only way the interface adds one.
 * DIRECTOR_STAGE_LOCALE runs the same flow in another UI language.
 */
import assert from "node:assert/strict";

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
    charactersTab: "Characters",
    cameras: "Cameras",
    addCamera: "Add camera",
    copyCamera: "Duplicate as new camera",
    editCamera: "Edit camera",
    previewSource: "Director preview source",
    frontMedium: "Front medium",
    camera2: "Camera 2",
    positionX: "Position X",
    positionY: "Position Y",
    positionZ: "Position Z",
    rotationY: "Rotation Y",
    presetNeedsSubject:
      "The stage has no character or object yet. Add one before placing a camera preset.",
    presetHint:
      "Click a character or object in the viewport to place a new camera with this preset · Esc cancels.",
    helpTitle: "Director console controls",
    closeHelp: "Close help",
  },
  "zh-CN": {
    saved: "已保存到本机",
    addStage: "添加导演台",
    apply: "应用编辑",
    openStage: "打开导演台",
    charactersTab: "角色",
    cameras: "机位",
    addCamera: "添加机位",
    copyCamera: "复制为新机位",
    editCamera: "编辑机位",
    previewSource: "导演预览来源",
    frontMedium: "正面中景",
    camera2: "摄像机 2",
    positionX: "位置 X",
    positionY: "位置 Y",
    positionZ: "位置 Z",
    rotationY: "旋转 Y",
    presetNeedsSubject: "舞台上还没有角色或物体，添加后才能按预设置放机位。",
    presetHint: "点击画面中的角色或物体，按此预设放置新的机位 · Esc 取消。",
    helpTitle: "导演台操作",
    closeHelp: "关闭帮助",
  },
}[locale];
assert.ok(L, `Unsupported DIRECTOR_STAGE_LOCALE: ${locale}`);

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};

async function call(path, body) {
  const response = await fetch(api + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, `${response.status}: ${await response.clone().text()}`);
  return response.json();
}

assert.equal((await call("/api/creation-test-health")).isolated, true);
const projectId = crypto.randomUUID();
await call(`/api/creation/projects/${projectId}/commands`, {
  commandId: crypto.randomUUID(),
  projectId,
  type: "project.create",
  payload: { name: `Director Stage camera preset ${projectId.slice(0, 8)}` },
});

const state = () => call(`/api/creation/projects/${projectId}`);
const director = (snapshot) => {
  const item = snapshot.canvasItems.find(
    (candidate) => candidate.visible && candidate.kind === "external",
  );
  return snapshot.editorDocuments.find(
    (candidate) => candidate.id === item?.binding?.objectRef?.id,
  );
};

/** The view every stage opens with: the director's own, never a stage camera. */
const DEFAULT_CAMERA = {
  eye: { x: 8, y: 6, z: 10 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};
const sub3 = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const cross3 = (a, b) => ({
  x: a.y * b.z - a.z * b.y,
  y: a.z * b.x - a.x * b.z,
  z: a.x * b.y - a.y * b.x,
});
const dot3 = (a, b) => a.x * b.x + a.y * b.y + a.z * b.z;
const normalize3 = (a) => {
  const length = Math.hypot(a.x, a.y, a.z);
  return { x: a.x / length, y: a.y / length, z: a.z / length };
};
const VIEW_BASIS = (() => {
  const forward = normalize3(sub3(DEFAULT_CAMERA.target, DEFAULT_CAMERA.eye));
  const right = normalize3(cross3(forward, { x: 0, y: 1, z: 0 }));
  return { forward, right, up: normalize3(cross3(right, forward)) };
})();
const projectToViewport = (point, box) => {
  const view = sub3(point, DEFAULT_CAMERA.eye);
  const depth = dot3(view, VIEW_BASIS.forward);
  const halfHeight = depth * Math.tan((DEFAULT_CAMERA.fov * Math.PI) / 360);
  const halfWidth = halfHeight * (box.width / box.height);
  return {
    x: box.x + ((dot3(view, VIEW_BASIS.right) / halfWidth + 1) / 2) * box.width,
    y: box.y + ((1 - dot3(view, VIEW_BASIS.up) / halfHeight) / 2) * box.height,
  };
};

const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
const page = await browser.newPage({
  locale,
  viewport: { width: 1700, height: 1100 },
  deviceScaleFactor: 2,
});
page.setDefaultTimeout(20_000);
await page.addInitScript((value) => {
  localStorage.setItem("opendirector.locale.v1", value);
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
}, locale);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const until = async (predicate, label) => {
  const deadline = Date.now() + 20_000;
  let snapshot;
  while (Date.now() < deadline) {
    snapshot = await state();
    if (predicate(snapshot)) return snapshot;
    await page.waitForTimeout(100);
  }
  throw new Error(`Timeout: ${label}; snapshot: ${JSON.stringify(snapshot)}`);
};

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText(L.saved, { exact: true }).waitFor();
  await page.getByRole("button", { name: L.addStage, exact: true }).click();
  await page.getByRole("button", { name: L.apply, exact: true }).click();
  await page
    .getByRole("button", { name: L.apply, exact: true })
    .waitFor({ state: "detached" });
  await page.getByRole("button", { name: L.openStage, exact: true }).click();
  await page.getByRole("button", { name: L.apply, exact: true }).waitFor();
  const scene = page.locator(".cw-stage-scene");
  await scene.locator("canvas:not(.cw-stage-pipcanvas)").waitFor();

  // Placing a preset is the only way a camera is added: the Cameras tab holds the
  // presets alone, with neither an add button nor a second camera list, and the
  // inspector has no duplicate button.
  const camerasTab = page.getByRole("tab", { name: L.cameras, exact: true });
  await camerasTab.click();
  assert.equal(
    await page.getByRole("button", { name: L.addCamera, exact: true }).count(),
    0,
    "the left camera panel does not duplicate the right-side camera controls",
  );
  assert.equal(
    await page.locator(".cw-stage-camera-list").count(),
    0,
    "the left camera panel does not render a second camera list",
  );
  assert.equal(
    await page.getByRole("button", { name: L.copyCamera, exact: true }).count(),
    0,
    "the inspector offers no other way to add a camera",
  );

  // A new stage has no subject for a preset to be placed on: every preset is
  // disabled until one is placed, and the tab says why.
  const presetButtons = page.locator(
    '.cw-stage-preset-grid[data-stage-preset="camera"] button',
  );
  const presets = await presetButtons.all();
  assert.ok(presets.length > 1, "the Cameras tab offers several presets");
  for (const button of presets)
    assert.equal(
      await button.isDisabled(),
      true,
      `a preset is disabled on a stage without a subject: ${await button.textContent()}`,
    );
  assert.equal(
    await page.getByText(L.presetNeedsSubject, { exact: true }).isVisible(),
    true,
    "the Cameras tab says why no preset can be placed",
  );

  // Place a character. The first placement opens the console's help once.
  await page
    .getByRole("tab", { name: L.charactersTab, exact: true })
    .click();
  await page
    .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
    .first()
    .click();
  const sceneBox = await scene.boundingBox();
  assert.ok(sceneBox, "stage viewport is visible to place a subject");
  await page.mouse.click(
    sceneBox.x + sceneBox.width * 0.45,
    sceneBox.y + sceneBox.height * 0.7,
  );
  const help = page.getByRole("dialog", { name: L.helpTitle, exact: true });
  if (await help.count()) {
    await help.getByRole("button", { name: L.closeHelp, exact: true }).click();
  }
  await page.waitForFunction(
    (label) => {
      const field = document.querySelector(`[aria-label="${label}"]`);
      return field instanceof HTMLInputElement && field.value !== "";
    },
    L.positionX,
  );

  // Seat the subject exactly where the expectations below are written: at the
  // origin, turned a quarter to its left, so the assertion proves that the
  // preset uses the object's local facing instead of world-space offsets.
  const fill = async (label, value) => {
    const field = page.getByLabel(label, { exact: true });
    await field.fill(value);
    await page.waitForFunction(
      ({ label, value }) => {
        const field = document.querySelector(`[aria-label="${label}"]`);
        return (
          field instanceof HTMLInputElement &&
          Math.abs(Number(field.value) - Number(value)) < 0.01
        );
      },
      { label, value },
    );
  };
  await fill(L.positionX, "0");
  await fill(L.positionY, "0");
  await fill(L.positionZ, "0");
  await fill(L.rotationY, "90");

  // With a subject on the stage every preset can be placed again, and the
  // reason is gone.
  await camerasTab.click();
  for (const button of presets)
    assert.equal(
      await button.isDisabled(),
      false,
      `a preset is enabled once the stage has a subject: ${await button.textContent()}`,
    );
  assert.equal(
    await page.getByText(L.presetNeedsSubject, { exact: true }).count(),
    0,
    "the reason goes once the stage has a subject",
  );

  const preset = page.getByRole("button", {
    name: L.frontMedium,
    exact: true,
  });
  await preset.click();
  assert.equal(await preset.getAttribute("aria-pressed"), "true");
  await page.getByText(L.presetHint, { exact: false }).waitFor();

  // A click where no subject lies does not consume the armed preset, and Escape
  // takes it back.
  await page.mouse.click(
    sceneBox.x + sceneBox.width * 0.3,
    sceneBox.y + sceneBox.height * 0.78,
  );
  assert.equal(
    await preset.getAttribute("aria-pressed"),
    "true",
    "a click on empty space leaves the preset armed",
  );
  await page.keyboard.press("Escape");
  assert.equal(
    await preset.getAttribute("aria-pressed"),
    "false",
    "Escape cancels an armed preset",
  );
  await preset.click();
  assert.equal(await preset.getAttribute("aria-pressed"), "true");

  const objectPoint = projectToViewport({ x: 0, y: 0.9, z: 0 }, sceneBox);
  await page.mouse.click(objectPoint.x, objectPoint.y);
  assert.equal(await preset.getAttribute("aria-pressed"), "false");

  // The new camera is selected, and the preview shows it.
  const cameraRows = page.locator(
    ".cw-stage-camera-tree-row:not(.cw-stage-camera-tree-row-child)",
  );
  await cameraRows.filter({ hasText: L.camera2 }).waitFor();
  assert.equal(await cameraRows.count(), 2, "preset click adds a second camera");
  assert.equal(
    await cameraRows.filter({ hasText: L.camera2 }).getByRole("button").first()
      .getAttribute("aria-selected"),
    "true",
    "the placed camera is the one selected in the scene tree",
  );
  const placedId = await page
    .getByRole("combobox", { name: L.editCamera, exact: true })
    .inputValue();
  assert.notEqual(placedId, "camera-1");
  assert.equal(
    await page
      .locator(".cw-stage-pipframe")
      .getByRole("combobox", { name: L.previewSource, exact: true })
      .inputValue(),
    `camera:${placedId}`,
    "the camera preview shows the camera that was placed",
  );

  await page.getByRole("button", { name: L.apply, exact: true }).click();
  await page
    .getByRole("button", { name: L.apply, exact: true })
    .waitFor({ state: "detached" });
  const snapshot = await until(
    (value) => director(value)?.data.cameras.length === 2,
    "camera preset placement persisted",
  );
  const document = director(snapshot);
  assert.ok(document);
  const [original, placed] = document.data.cameras;
  // The server's camera contract carries roll always, as the backend's own model
  // form of the pose, zero included.
  assert.deepEqual(original.pose, {
    position: { x: 5, y: 3.5, z: 7 },
    target: { x: 0, y: 1, z: 0 },
    fov: 45,
    roll: 0,
  });
  assert.ok(placed);
  assert.equal(placed.id, placedId);
  assert.equal(placed.name, L.camera2);
  // Front medium stands three subject heights in front of the person and 0.08 of
  // that height above the subject's centre. The mannequin measures 1.81 m, so its
  // centre is 0.905 m up and the camera sits 5.43 m out and 1.0498 m up. Turned a
  // quarter, "in front" is the +X side.
  assert.ok(
    Math.abs(placed.pose.position.x - 5.43) < 0.01,
    `front medium distance follows the subject height: ${JSON.stringify(placed.pose)}`,
  );
  assert.ok(
    Math.abs(placed.pose.position.y - 1.0498) < 0.01,
    `front medium height follows the subject height: ${JSON.stringify(placed.pose)}`,
  );
  assert.ok(Math.abs(placed.pose.position.z) < 0.01);
  assert.ok(Math.abs(placed.pose.target.x) < 0.01);
  assert.ok(
    Math.abs(placed.pose.target.y - 1.0498) < 0.01,
    `the camera looks at the subject centre: ${JSON.stringify(placed.pose)}`,
  );
  assert.ok(Math.abs(placed.pose.target.z) < 0.01);
  assert.equal(placed.pose.fov, 35);
  assert.equal(placed.pose.roll, 0);
  assert.equal(document.data.activeCameraId, placed.id);
  assert.equal(document.data.cameraSource, "camera");
  assert.deepEqual(errors, []);
  console.log(
    JSON.stringify({
      passed: true,
      projectId,
      cameraId: placed.id,
      checks: [
        "the Cameras tab offers presets only: no add button, no second list, no duplicate",
        "every preset is disabled, with the reason shown, on a stage without a subject",
        "placing a subject enables the presets again and takes the reason away",
        "a click on empty space leaves an armed preset armed",
        "Escape cancels an armed preset",
        "preset arms a two-step placement instead of editing the active camera",
        "clicking a scene object creates a new camera",
        "camera offset follows the object's local Y rotation",
        "the placed camera is selected and the camera preview shows it",
        "the original camera remains unchanged",
        "placement persists after apply as the active camera",
        "no page errors",
      ],
    }),
  );
} catch (error) {
  console.error((await page.locator("body").innerText()).slice(-3000));
  throw error;
} finally {
  await browser.close();
}
