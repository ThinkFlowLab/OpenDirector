import { projectToViewport } from "../support/directorStageProjection.mjs";
import assert from "node:assert/strict";
import {
  stageLabels,
  buttonNamed,
  base,
  createStageProject,
  launchStageBrowser,
  pollStageState,
} from "../support/directorStage.mjs";

const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
assert.ok(["en-US", "zh-CN"].includes(locale), `Unsupported DIRECTOR_STAGE_LOCALE: ${locale}`);
const L = stageLabels(locale, {
  copyCamera: ["Duplicate as new camera", "复制为新机位"],
  camera2: ["Camera 2", "摄像机 2"],
  rotationY: ["Rotation Y", "旋转 Y"],
  presetNeedsSubject: [
    "The stage has no character or object yet. Add one before placing a camera preset.",
    "舞台上还没有角色或物体，添加后才能按预设置放机位。",
  ],
  presetHint: [
    "Click a character or object in the viewport to place a new camera with this preset · Esc cancels.",
    "点击画面中的角色或物体，按此预设放置新的机位 · Esc 取消。",
  ],
});

const { projectId, state } = await createStageProject("Director Stage camera preset");

const director = (snapshot) => {
  const item = snapshot.canvasItems.find(
    (candidate) => candidate.visible && candidate.kind === "external",
  );
  return snapshot.editorDocuments.find(
    (candidate) => candidate.id === item?.binding?.objectRef?.id,
  );
};

const browser = await launchStageBrowser();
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

const until = pollStageState(state, { page });

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText(L.saved, { exact: true }).waitFor();
  await buttonNamed(page, L.addStage).click();
  await buttonNamed(page, L.apply).click();
  await buttonNamed(page, L.apply).waitFor({ state: "detached" });
  await buttonNamed(page, L.openStage).click();
  await buttonNamed(page, L.apply).waitFor();
  const scene = page.locator(".cw-stage-scene");
  await scene.locator("canvas:not(.cw-stage-pipcanvas)").waitFor();

  const camerasTab = page.getByRole("tab", { name: L.cameras, exact: true });
  await camerasTab.click();
  assert.equal(
    await buttonNamed(page, L.addCamera).count(),
    0,
    "the left camera panel does not duplicate the right-side camera controls",
  );
  assert.equal(
    await page.locator(".cw-stage-camera-list").count(),
    0,
    "the left camera panel does not render a second camera list",
  );
  assert.equal(
    await buttonNamed(page, L.copyCamera).count(),
    0,
    "the inspector offers no other way to add a camera",
  );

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
    await buttonNamed(help, L.closeHelp).click();
  }
  await page.waitForFunction(
    (label) => {
      const field = document.querySelector(`[aria-label="${label}"]`);
      return field instanceof HTMLInputElement && field.value !== "";
    },
    L.positionX,
  );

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

  const preset = buttonNamed(page, L.frontMedium);
  await preset.click();
  assert.equal(await preset.getAttribute("aria-pressed"), "true");
  await page.getByText(L.presetHint, { exact: false }).waitFor();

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

  await buttonNamed(page, L.apply).click();
  await buttonNamed(page, L.apply).waitFor({ state: "detached" });
  const snapshot = await until(
    (value) => director(value)?.data.cameras.length === 2,
    "camera preset placement persisted",
  );
  const document = director(snapshot);
  assert.ok(document);
  const [original, placed] = document.data.cameras;
  assert.deepEqual(original.pose, {
    position: { x: 5, y: 3.5, z: 7 },
    target: { x: 0, y: 1, z: 0 },
    fov: 45,
    roll: 0,
  });
  assert.ok(placed);
  assert.equal(placed.id, placedId);
  assert.equal(placed.name, L.camera2);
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
