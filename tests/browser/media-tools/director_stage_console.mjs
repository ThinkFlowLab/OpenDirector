import { projectToViewport } from "../support/directorStageProjection.mjs";
import assert from "node:assert/strict";
import {
  buttonNamed,
  base,
  createStageProject,
  launchStageBrowser,
  pollStageState,
} from "../support/directorStage.mjs";

const { projectId, state } = await createStageProject("Console");
const browser = await launchStageBrowser();
const page = await browser.newPage({
  locale: "en-US",
  viewport: { width: 1700, height: 1100 },
});
await page.addInitScript(() =>
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed"),
);
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const until = pollStageState(state);
const stageDoc = (snapshot) =>
  snapshot.editorDocuments.find((candidate) => candidate.kind === "director");

let itemId;
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await buttonNamed(page, "Add Director Stage").click();
  await buttonNamed(page, "Apply edits").waitFor();
  const created = await until(
    (snapshot) => stageDoc(snapshot)?.kind === "director",
    "created director document",
  );
  itemId = created.canvasItems.find((item) => item.kind === "external").id;

  const scene = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(scene);
  await page
    .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
    .first()
    .click();
  await page.mouse.click(
    scene.x + scene.width * 0.55,
    scene.y + scene.height * 0.5,
  );
  const firstHelp = page.getByRole("dialog", { name: "Director console controls" });
  await firstHelp.getByText("Left-drag · orbit").waitFor();
  await buttonNamed(firstHelp, "Close help").click();
  assert.equal(
    await page
      .getByRole("dialog", { name: "Director console controls" })
      .count(),
    0,
  );
  const objectHeading = page.locator(
    ".cw-stage-right-tree-panel > .cw-stage-panel-heading",
  );
  const propertiesHeading = page.locator(
    ".cw-stage-inspector > .cw-stage-panel-heading",
  );
  const objectHeadingBox = await objectHeading.boundingBox();
  const propertiesHeadingBox = await propertiesHeading.boundingBox();
  assert.ok(objectHeadingBox && propertiesHeadingBox);
  assert.ok(
    Math.abs(objectHeadingBox.x - propertiesHeadingBox.x) <= 1,
    `object and properties headings share the same left edge: ${JSON.stringify({ objectHeadingBox, propertiesHeadingBox })}`,
  );
  const objectIconBox = await objectHeading
    .locator(".cw-stage-panel-icon")
    .boundingBox();
  const propertiesIconBox = await propertiesHeading
    .locator(".cw-stage-panel-icon")
    .boundingBox();
  assert.ok(objectIconBox && propertiesIconBox);
  assert.ok(
    Math.abs(
      objectIconBox.x -
        objectHeadingBox.x -
        (propertiesIconBox.x - propertiesHeadingBox.x),
    ) <= 1 &&
      Math.abs(objectIconBox.width - propertiesIconBox.width) <= 1 &&
      Math.abs(objectIconBox.height - propertiesIconBox.height) <= 1 &&
      Math.abs(
        objectIconBox.y -
          objectHeadingBox.y -
          (propertiesIconBox.y - propertiesHeadingBox.y),
      ) <= 1,
    `object and properties icons align: ${JSON.stringify({ objectIconBox, propertiesIconBox })}`,
  );
  await page
    .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
    .first()
    .click();
  await page.mouse.click(
    scene.x + scene.width * 0.45,
    scene.y + scene.height * 0.5,
  );
  await page.waitForTimeout(300);
  assert.equal(
    await page
      .getByRole("dialog", { name: "Director console controls" })
      .count(),
    0,
  );
  await buttonNamed(page, "Shortcuts").click();
  const reopened = page.getByRole("dialog", { name: "Director console controls" });
  await reopened.waitFor();
  await reopened.hover();
  await page.keyboard.press("Escape");
  assert.equal(
    await page
      .getByRole("dialog", { name: "Director console controls" })
      .count(),
    0,
    "Escape closes the help panel without guard-closing the editor",
  );
  assert.equal(
    await buttonNamed(page, "Apply edits").count(),
    1,
    "the editor itself stays open",
  );

  await page
    .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
    .first()
    .click();
  const positionGroup = buttonNamed(page, "Position");
  await positionGroup.waitFor();
  assert.equal(
    await positionGroup.getAttribute("aria-expanded"),
    "true",
    "position group starts expanded",
  );
  await positionGroup.click();
  assert.equal(
    await page.getByLabel("Position X", { exact: true }).count(),
    0,
    "position group collapses its controls",
  );
  await positionGroup.click();

  const positionSlider = page.getByRole("slider", {
    name: "Position X slider",
    exact: true,
  });
  await positionSlider.waitFor();
  assert.equal(
    await buttonNamed(page, "Rotation").count(),
    1,
    "rotation groups do not append a redundant degrees suffix",
  );
  assert.equal(
    await buttonNamed(page, "Rotation (degrees)").count(),
    0,
    "rotation groups omit the old degrees suffix",
  );
  assert.equal(
    await positionSlider.evaluate((element) => getComputedStyle(element).cursor),
    "ew-resize",
    "position value uses a horizontal drag cursor",
  );
  const positionInput = page.getByLabel("Position X", { exact: true });
  assert.equal(
    await positionInput.getAttribute("step"),
    "0.01",
    "drag values expose hundredth precision",
  );
  assert.equal(
    await positionSlider.getAttribute("aria-valuemin"),
    "-20",
    "position values expose a lower bound",
  );
  assert.equal(
    await positionSlider.getAttribute("aria-valuemax"),
    "20",
    "position values expose an upper bound",
  );
  assert.equal(
    await positionSlider
      .locator(".cw-stage-drag-value-label")
      .getAttribute("title"),
    "Position X",
    "the compact axis label keeps the complete field name available",
  );
  const numberBox = positionSlider.locator(".cw-stage-drag-value-number");
  assert.equal(
    await numberBox.evaluate((element) => getComputedStyle(element).minWidth),
    "0px",
    "the numeric value owns a shrinkable layout box",
  );
  assert.equal(
    await positionInput.evaluate((element) => getComputedStyle(element).textAlign),
    "left",
    "a three-across row starts its number after the axis letter, as a column",
  );
  const sliderBox = await positionSlider.boundingBox();
  assert.ok(sliderBox, "position drag row is visible");
  await positionInput.fill("-19.99");
  assert.equal(
    await positionInput.inputValue(),
    "-19.99",
    "long signed values keep both decimal places",
  );
  const longValueBox = await positionInput.boundingBox();
  assert.ok(longValueBox, "long numeric value remains measurable");
  assert.ok(
    longValueBox.x + longValueBox.width <= sliderBox?.x + sliderBox?.width + 1,
    "long numeric values stay inside the drag row",
  );
  await positionInput.fill("12345.67");
  assert.equal(
    await positionInput.inputValue(),
    "20",
    "values above the upper bound are clamped",
  );
  await positionInput.fill("-12345.67");
  assert.equal(
    await positionInput.inputValue(),
    "-20",
    "values below the lower bound are clamped",
  );
  await positionInput.fill("0.01");
  assert.equal(
    await positionInput.inputValue(),
    "0.01",
    "exact input accepts two decimal places",
  );
  const initialPositionX = Number(await positionInput.inputValue());
  const inputBox = await positionInput.boundingBox();
  assert.ok(inputBox, "position exact input is visible");
  const [letterBox, unitBox] = await Promise.all([
    positionSlider.locator(".cw-stage-drag-value-label").boundingBox(),
    positionSlider.locator(".cw-stage-unit").boundingBox(),
  ]);
  assert.ok(letterBox && unitBox, "the axis letter and the unit are on screen");
  assert.ok(
    Math.abs(sliderBox.height - inputBox.height) <= 2 &&
      Math.abs(sliderBox.y - inputBox.y) <= 1 &&
      inputBox.x >= letterBox.x + letterBox.width - 1 &&
      inputBox.x + inputBox.width <= unitBox.x + 1 &&
      inputBox.x >= sliderBox.x - 1 &&
      inputBox.x + inputBox.width <= sliderBox.x + sliderBox.width + 1,
    `the exact input is the row's own height over the room between the axis letter and the unit, instead of producing a second-sized box: ${JSON.stringify({ inputBox, sliderBox, letterBox, unitBox })}`,
  );
  assert.equal(
    await positionInput.evaluate((element) => getComputedStyle(element).outlineStyle),
    "none",
    "dragging the exact input does not render an inner focus outline",
  );
  await page.evaluate(() => {
    window.__stageNativeDragStarts = 0;
    document.addEventListener(
      "dragstart",
      () => {
        window.__stageNativeDragStarts += 1;
      },
      true,
    );
  });
  const dragY = inputBox.y + inputBox.height / 2;
  await page.mouse.move(inputBox.x + inputBox.width / 2, dragY);
  await page.mouse.down();
  await page.mouse.move(inputBox.x + inputBox.width / 2 + 48, dragY, {
    steps: 8,
  });
  await page.mouse.up();
  const draggedPositionX = Number(await positionInput.inputValue());
  assert.ok(
    draggedPositionX > initialPositionX,
    "dragging the value row updates the exact input immediately",
  );
  assert.equal(
    await page.evaluate(() => window.__stageNativeDragStarts),
    0,
    "dragging the input does not create a native duplicate drag box",
  );
  assert.equal(
    draggedPositionX,
    Number((initialPositionX + 0.06).toFixed(2)),
    "dragging uses hundredth increments",
  );
  await buttonNamed(page, "Apply edits").click();
  await buttonNamed(page, "Apply edits").waitFor({ state: "detached" });
  const saved = await until(
    (snapshot) =>
      stageDoc(snapshot)?.data.objects.some(
        (object) => Math.abs(object.position.x - draggedPositionX) < 1e-6,
      ),
    "slider-driven position persists",
  );
  const movedId = saved.editorDocuments
    .find((doc) => doc.kind === "director")
    .data.objects.find(
      (object) => Math.abs(object.position.x - draggedPositionX) < 1e-6,
    ).id;

  await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
  await buttonNamed(page, "Open Director Stage").click();
  await buttonNamed(page, "Apply edits").waitFor();
  await page
    .getByRole("tab", { name: "Cameras", exact: true })
    .click();
  await buttonNamed(page
    .getByRole("treeitem"), "Camera 1")
    .click();
  assert.equal(
    await page.getByLabel("Camera name", { exact: true }).inputValue(),
    "Camera 1",
    "the inspector follows the camera selected in the tree",
  );
  await buttonNamed(page
    .getByRole("treeitem"), "Person 1")
    .click();
  const subjectAxis = (axis) =>
    page.getByLabel(`Position ${axis}`, { exact: true }).inputValue();
  const subject = {
    x: Number(await subjectAxis("X")),
    y: Number(await subjectAxis("Y")),
    z: Number(await subjectAxis("Z")),
  };
  const preset = buttonNamed(page, "Front medium");
  await preset.click();
  assert.equal(await preset.getAttribute("aria-pressed"), "true");
  const sceneBox = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(sceneBox);
  const subjectPoint = projectToViewport(
    { x: subject.x, y: subject.y + 0.9, z: subject.z },
    sceneBox,
  );
  await page.mouse.click(subjectPoint.x, subjectPoint.y);
  assert.equal(await preset.getAttribute("aria-pressed"), "false");
  assert.equal(
    await page.getByLabel("Camera name", { exact: true }).inputValue(),
    "Camera 2",
    "placing a preset selects the new camera in the inspector",
  );
  const cameraPreview = buttonNamed(page, "Camera preview");
  assert.equal(await cameraPreview.getAttribute("aria-expanded"), "true");
  assert.equal(
    await page.locator(".cw-stage-pipframe select").inputValue(),
    `camera:${await page
      .getByRole("combobox", { name: "Edit camera", exact: true })
      .inputValue()}`,
    "the camera preview shows the placed camera",
  );
  await cameraPreview.click();
  assert.equal(await cameraPreview.getAttribute("aria-expanded"), "false");
  await cameraPreview.click();
  assert.equal(await cameraPreview.getAttribute("aria-expanded"), "true");

  await buttonNamed(page, "Apply edits").click();
  await buttonNamed(page, "Apply edits").waitFor({ state: "detached" });
  const final = await state();
  assert.ok(
    final.editorDocuments
      .find((doc) => doc.kind === "director")
      .data.objects.some((object) => object.id === movedId),
    "the slider-moved object survives",
  );
  assert.deepEqual(errors, []);
} catch (error) {
  console.error((await page.locator("body").innerText()).slice(-2500));
  throw error;
} finally {
  await browser.close();
}
console.log(
  JSON.stringify({
    passed: true,
    projectId,
    itemId,
    checks: [
      "first object add opens the console controls once",
      "the top-bar shortcuts entry reopens the panel",
      "Escape closes the help panel without closing the editor",
      "transform sliders drive the exact inputs and persist",
      "a tree row selects a camera and the inspector follows",
      "a preset places a second camera and selects it",
      "the camera preview shows the placed camera and collapses and expands in place",
      "no page errors",
    ],
  }),
);
