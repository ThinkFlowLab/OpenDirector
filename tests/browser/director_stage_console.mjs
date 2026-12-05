/** Console-phase acceptance: controls cheat-sheet, split live preview and
 * transform sliders over the fullscreen console. */
import assert from "node:assert/strict";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};

async function call(path, body, extra = {}) {
  const response = await fetch(api + path, {
    headers: { ...headers, ...extra },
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
  payload: { name: `Console ${projectId.slice(0, 8)}` },
});
const state = () => call(`/api/creation/projects/${projectId}`);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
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

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const until = async (predicate, label) => {
  const deadline = Date.now() + 20000;
  let snapshot;
  while (Date.now() < deadline) {
    snapshot = await state();
    if (predicate(snapshot)) return snapshot;
    await sleep(100);
  }
  throw new Error(`Timeout: ${label}; snapshot: ${JSON.stringify(snapshot)}`);
};
const stageDoc = (snapshot) =>
  snapshot.editorDocuments.find((candidate) => candidate.kind === "director");

let itemId;
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await page
    .getByRole("button", { name: "Add Director Stage", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Apply edits", exact: true })
    .waitFor();
  const created = await until(
    (snapshot) => stageDoc(snapshot)?.kind === "director",
    "created director document",
  );
  itemId = created.canvasItems.find((item) => item.kind === "external").id;

  // The first completed placement opens the console controls once: arm,
  // land the click, then the panel appears.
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
  await firstHelp
    .getByRole("button", { name: "Close help", exact: true })
    .click();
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
  // A second placement does not reopen it: the marker is one-shot.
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
  // The top-bar entry reopens the same panel; Escape owns the close.
  await page
    .getByRole("button", { name: "Shortcuts", exact: true })
    .click();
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
    await page.getByRole("button", { name: "Apply edits", exact: true }).count(),
    1,
    "the editor itself stays open",
  );

  // Transform values use the compact Jiemeng-style drag rows and pair with
  // exact inputs. Groups can collapse without losing their current values.
  await page
    .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
    .first()
    .click();
  const positionGroup = page.getByRole("button", {
    name: "Position",
    exact: true,
  });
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
    await page.getByRole("button", { name: "Rotation", exact: true }).count(),
    1,
    "rotation groups do not append a redundant degrees suffix",
  );
  assert.equal(
    await page
      .getByRole("button", { name: "Rotation (degrees)", exact: true })
      .count(),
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
  await page
    .getByRole("button", { name: "Apply edits", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Apply edits", exact: true })
    .waitFor({ state: "detached" });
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

  // Select a camera in the object tree before editing its inspector. The
  // property panel follows the selected scene object rather than the asset
  // library tab.
  await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
  await page
    .getByRole("button", { name: "Open Director Stage", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Apply edits", exact: true })
    .waitFor();
  await page
    .getByRole("tab", { name: "Cameras", exact: true })
    .click();
  await page
    .getByRole("treeitem")
    .getByRole("button", { name: "Camera 1", exact: true })
    .click();
  assert.equal(
    await page.getByLabel("Camera name", { exact: true }).inputValue(),
    "Camera 1",
    "the inspector follows the camera selected in the tree",
  );
  // A camera is added by placing a preset on a subject: the preset is armed, the
  // subject is clicked where the director's view shows it, and the new camera is
  // the one selected. Selecting in the tree moves nothing else.
  await page
    .getByRole("treeitem")
    .getByRole("button", { name: "Person 1", exact: true })
    .click();
  const subjectAxis = (axis) =>
    page.getByLabel(`Position ${axis}`, { exact: true }).inputValue();
  const subject = {
    x: Number(await subjectAxis("X")),
    y: Number(await subjectAxis("Y")),
    z: Number(await subjectAxis("Z")),
  };
  const preset = page.getByRole("button", {
    name: "Front medium",
    exact: true,
  });
  await preset.click();
  assert.equal(await preset.getAttribute("aria-pressed"), "true");
  const sceneBox = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(sceneBox);
  const subjectPoint = directorViewPoint(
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
  const cameraPreview = page.getByRole("button", { name: "Camera preview", exact: true });
  assert.equal(await cameraPreview.getAttribute("aria-expanded"), "true");
  // The camera preview shows the camera that was placed: its selector is the same
  // element the inspector shows.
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

  // The preview selection is editor-local: the moved object stays as saved.
  await page
    .getByRole("button", { name: "Apply edits", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Apply edits", exact: true })
    .waitFor({ state: "detached" });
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
