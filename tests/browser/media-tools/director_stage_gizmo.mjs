import { projectToViewport } from "../support/directorStageProjection.mjs";
import assert from "node:assert/strict";
import { makeSubjectStageFile } from "./director_stage_fixture.mjs";
import {
  stageLabels,
  buttonNamed,
  countStagePixels,
  base,
  createStageProject,
  launchStageBrowser,
  pollStageState,
} from "../support/directorStage.mjs";

const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
assert.ok(["en-US", "zh-CN"].includes(locale), `Unsupported DIRECTOR_STAGE_LOCALE: ${locale}`);
const L = stageLabels(locale, {
  camera: ["Camera 1", "Camera 1"],
  viewpoint: ["Viewpoint", "视点"],
  cameraX: ["Camera X", "机位 X"],
  targetX: ["Target X", "目标 X"],
  object: ["Subject", "Subject"],
  rotationX: ["Rotation X", "旋转 X"],
  scaleX: ["Scale X", "缩放 X"],
  unitMetres: ["m", "m"],
  unitDegrees: ["°", "°"],
  selectGizmo: ["Select", "选择"],
  dropGround: ["Drop to ground", "落到地面"],
  elevationUnit: [" m", " 米"],
  elevationValue: ["{height} m", "{height} 米"],
  elevationAria: ["Height above ground {height} m", "离地高度 {height} 米"],
});

const { projectId, state } = await createStageProject("Director Stage gizmo");
const browser = await launchStageBrowser();
const page = await browser.newPage({
  locale,
  viewport: { width: 1700, height: 1100 },
});
await page.addInitScript((value) => {
  localStorage.setItem("opendirector.locale.v1", value);
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
}, locale);
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const until = pollStageState(state, { page });

const director = (snapshot, itemId) => {
  const item = snapshot.canvasItems.find((candidate) => candidate.id === itemId);
  const document = snapshot.editorDocuments.find(
    (candidate) => candidate.id === item?.binding?.objectRef?.id,
  );
  return { item, document };
};

const keyframeCount = (document) =>
  document.data.objects.reduce(
    (count, object) => count + object.keyframes.length,
    0,
  ) +
  document.data.cameras.reduce(
    (count, camera) => count + camera.keyframes.length,
    0,
  );

const xHandlePoint = async () => {
  const box = await page
    .locator(".cw-stage-scene")
    .boundingBox();
  assert.ok(box, "stage viewport is visible");
  const center = projectToViewport({ x: 0, y: 0, z: 0 }, box);
  const ahead = projectToViewport({ x: 1, y: 0, z: 0 }, box);
  const direction = { x: ahead.x - center.x, y: ahead.y - center.y };
  const length = Math.hypot(direction.x, direction.y);
  return {
    from: {
      x: center.x + (direction.x / length) * box.width * 0.03,
      y: center.y + (direction.y / length) * box.width * 0.03,
    },
    by: box.width * 0.11,
    direction: { x: direction.x / length, y: direction.y / length },
  };
};

const positionX = () => page.getByLabel(L.positionX, { exact: true });

const settle = () =>
  page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );

const pressAndDrag = async (from, to) => {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 12 });
  await page.mouse.up();
};

const dragUntilMoved = async (observed, gesture) => {
  const before = await observed();
  for (let attempt = 0; attempt < 3; attempt++) {
    await settle();
    await gesture();
    await page.waitForTimeout(150);
    if ((await observed()) !== before) return;
  }
};

const dragXHandle = async () =>
  dragUntilMoved(
    () => positionX().inputValue().then(Number),
    async () => {
      const { from, by, direction } = await xHandlePoint();
      await pressAndDrag(from, {
        x: from.x + direction.x * by,
        y: from.y + direction.y * by,
      });
    },
  );

const dragXHandleAt = async (position) =>
  dragUntilMoved(
    () => fieldNumber(L.positionX),
    async () => {
      const box = await page.locator(".cw-stage-scene").boundingBox();
      assert.ok(box, "stage viewport is visible");
      const center = projectToViewport(position, box);
      const ahead = projectToViewport({ x: position.x + 1, y: position.y, z: position.z }, box);
      const dx = ahead.x - center.x,
        dy = ahead.y - center.y;
      const length = Math.hypot(dx, dy);
      const from = {
        x: center.x + (dx / length) * box.width * 0.03,
        y: center.y + (dy / length) * box.width * 0.03,
      };
      const by = box.width * 0.11;
      await pressAndDrag(from, {
        x: from.x + (dx / length) * by,
        y: from.y + (dy / length) * by,
      });
    },
  );

const fieldNumber = (label) =>
  page.getByLabel(label, { exact: true }).inputValue().then(Number);

const brightPixelsNear = (screenshot, center, radius) =>
  countStagePixels(page, screenshot, center, radius, "bright");

const waitForFieldValue = (label, value) =>
  page.waitForFunction(
    ({ label, value }) => {
      const field = document.querySelector(`[aria-label="${label}"]`);
      return (
        field instanceof HTMLInputElement &&
        Math.abs(Number(field.value) - value) < 0.01
      );
    },
    { label, value },
  );

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText(L.saved, { exact: true }).waitFor();

  const addStage = buttonNamed(page, L.addStage);
  await addStage.waitFor();
  await addStage.click();
  await buttonNamed(page, L.apply).waitFor();

  await page.locator(".cw-stage-scene canvas:not(.cw-stage-pipcanvas)").waitFor();
  const selectGizmo = page.locator('.cw-stage-gizmo button[data-tool="select"]');
  const moveGizmo = page.locator('.cw-stage-gizmo button[data-tool="translate"]');
  const rotateGizmo = page.locator('.cw-stage-gizmo button[data-tool="rotate"]');
  const scaleGizmo = page.locator('.cw-stage-gizmo button[data-tool="scale"]');
  const dropGround = page.locator('.cw-stage-gizmo button[data-tool="drop-ground"]');
  assert.equal((await selectGizmo.textContent()).trim(), L.selectGizmo);
  assert.equal((await dropGround.textContent()).trim(), L.dropGround);
  assert.equal(await selectGizmo.getAttribute("aria-pressed"), "false");
  assert.equal(await moveGizmo.getAttribute("aria-pressed"), "true");
  assert.equal(await rotateGizmo.getAttribute("aria-pressed"), "false");
  assert.equal(await scaleGizmo.getAttribute("aria-pressed"), "false");
  await rotateGizmo.click();
  assert.equal(await moveGizmo.getAttribute("aria-pressed"), "false");
  assert.equal(await rotateGizmo.getAttribute("aria-pressed"), "true");
  assert.equal(await scaleGizmo.getAttribute("aria-pressed"), "false");
  await moveGizmo.click();
  await selectGizmo.click();
  assert.equal(await selectGizmo.getAttribute("aria-pressed"), "true");
  assert.equal(await moveGizmo.getAttribute("aria-pressed"), "false");
  await moveGizmo.click();
  const viewportMetrics = await page.evaluate(() => {
    const canvas = document.querySelector(
      ".cw-stage-scene canvas:not(.cw-stage-pipcanvas)",
    );
    const rect = canvas?.getBoundingClientRect();
    return canvas instanceof HTMLCanvasElement && rect
      ? {
          width: rect.width,
          height: rect.height,
          bufferWidth: canvas.width / window.devicePixelRatio,
          bufferHeight: canvas.height / window.devicePixelRatio,
        }
      : null;
  });
  assert.ok(viewportMetrics, "the stage canvas has a measurable viewport");
  assert.ok(
    Math.abs(viewportMetrics.bufferWidth - viewportMetrics.width) < 1 &&
      Math.abs(viewportMetrics.bufferHeight - viewportMetrics.height) < 1,
    `the WebGL buffer follows the visible viewport (${JSON.stringify(viewportMetrics)})`,
  );

  await page
    .locator('input[type="file"][accept^="application/json"]')
    .setInputFiles(makeSubjectStageFile());
  await waitForFieldValue(L.positionY, 0);

  const positionY = page.getByLabel(L.positionY, { exact: true });

  const elevationValue = page.locator(".cw-stage-elevation-value");
  const elevationText = () => elevationValue.textContent().then((text) => text.trim());
  const elevationNumber = async () => {
    const text = await elevationText();
    assert.ok(
      text.endsWith(L.elevationUnit),
      `the readout names its unit (${text})`,
    );
    const value = text.slice(0, -L.elevationUnit.length);
    assert.ok(/^\d+\.\d\d$/.test(value), `the readout keeps two decimals (${text})`);
    return Number(value);
  };
  const waitForElevation = (shown) =>
    page.waitForFunction(
      (shown) => {
        const layer = document.querySelector(".cw-stage-elevation");
        const label = document.querySelector(".cw-stage-elevation-value");
        return (
          layer instanceof HTMLElement &&
          label instanceof HTMLElement &&
          (getComputedStyle(layer).display !== "none" &&
            getComputedStyle(label).display !== "none") === shown
        );
      },
      shown,
    );
  await waitForElevation(true);
  const seated = await elevationNumber();
  assert.ok(
    seated > 0.03 && seated < 0.06,
    `a subject seated by its origin reads the height of its feet (${seated})`,
  );
  assert.equal(await elevationText(), L.elevationValue.replace("{height}", seated.toFixed(2)));
  assert.equal(
    await elevationValue.getAttribute("aria-label"),
    L.elevationAria.replace("{height}", seated.toFixed(2)),
  );

  const numberRow = (label) =>
    page.locator(`[data-stage-drag-value="${label}"]`);
  assert.equal(
    await numberRow(L.positionX).locator(".cw-stage-unit").textContent(),
    L.unitMetres,
    "a position carries metres",
  );
  assert.equal(
    await numberRow(L.positionX).getAttribute("aria-valuetext"),
    `${await numberRow(L.positionX).locator("input").inputValue()} ${L.unitMetres}`,
    "the position's slider reads its unit",
  );
  assert.equal(
    await numberRow(L.rotationX).locator(".cw-stage-unit").textContent(),
    L.unitDegrees,
    "a rotation carries degrees",
  );
  assert.equal(
    await numberRow(L.rotationX).getAttribute("aria-valuetext"),
    `0${L.unitDegrees}`,
  );
  assert.equal(
    await numberRow(L.scaleX).locator(".cw-stage-unit").count(),
    0,
    "a scale is a ratio and carries no unit",
  );

  const stageBox = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(stageBox, "stage viewport is visible for underground placement");
  const undergroundCenter = projectToViewport({ x: 0, y: -0.45, z: 0 }, stageBox);
  const baseline = await page.locator(".cw-stage-scene").screenshot();
  const baselinePixels = await brightPixelsNear(
    baseline,
    undergroundCenter,
    Math.min(stageBox.width, stageBox.height) * 0.02,
  );
  await positionY.fill("-1");
  await waitForFieldValue(L.positionY, -1);
  await waitForElevation(false);
  await dropGround.click();
  const groundedY = await page.waitForFunction(
    (label) => {
      const field = document.querySelector(`[aria-label="${label}"]`);
      if (!(field instanceof HTMLInputElement)) return false;
      const value = Number(field.value);
      return Number.isFinite(value) && value < -0.01 ? value : false;
    },
    L.positionY,
  );
  assert.ok(
    Number(groundedY) < -0.01,
    `drop-to-ground uses the rendered bottom (got ${groundedY})`,
  );
  assert.equal(await dropGround.isDisabled(), false);
  await positionY.fill("-1");
  await waitForFieldValue(L.positionY, -1);
  await page.waitForTimeout(200);
  const underground = await page.locator(".cw-stage-scene").screenshot();
  const undergroundPixels = await brightPixelsNear(
    underground,
    undergroundCenter,
    Math.min(stageBox.width, stageBox.height) * 0.02,
  );
  assert.ok(
    undergroundPixels > baselinePixels + 12,
    `the below-ground portion remains visible (${baselinePixels} -> ${undergroundPixels} bright pixels)`,
  );
  await positionY.fill("0");
  await waitForFieldValue(L.positionY, 0);
  await waitForElevation(true);
  assert.ok(
    Math.abs((await elevationNumber()) - seated) < 0.006,
    "the readout comes back with the lift",
  );
  await dropGround.click();
  await waitForElevation(false);
  const lift = 1.26;
  await positionY.fill(String(lift));
  await waitForFieldValue(L.positionY, lift);
  await waitForElevation(true);
  const lifted = await elevationNumber();
  assert.ok(
    Math.abs(lifted - lift - seated) < 0.011,
    `a lifted subject reads its height above the ground (${lifted}, lifted ${lift} from the ground with feet ${seated})`,
  );
  assert.equal(await elevationText(), L.elevationValue.replace("{height}", lifted.toFixed(2)));
  assert.equal(
    await elevationValue.getAttribute("aria-label"),
    L.elevationAria.replace("{height}", lifted.toFixed(2)),
  );
  await dropGround.click();
  await waitForElevation(false);
  await positionY.fill("0");
  await waitForFieldValue(L.positionY, 0);
  await waitForElevation(true);
  await page.waitForTimeout(150);

  const cameraBox = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(cameraBox, "stage viewport is visible for camera selection");
  const cameraEndpoint = projectToViewport({ x: 5, y: 3.5, z: 7 }, cameraBox);
  await page.mouse.click(cameraEndpoint.x, cameraEndpoint.y);
  await page.waitForFunction(() =>
    document.querySelector(
      ".cw-stage-camera-tree-row:not(.cw-stage-camera-tree-row-child) button[aria-selected=\"true\"]",
    ) !== null,
  );
  assert.match(
    await page
      .locator(
        ".cw-stage-camera-tree-row:not(.cw-stage-camera-tree-row-child) button[aria-selected=\"true\"]",
      )
      .textContent(),
    new RegExp(L.camera),
    "clicking the camera body selects its camera endpoint",
  );

  const stageTree = page.locator(".cw-stage-tree");
  await buttonNamed(stageTree, L.camera).click();
  assert.equal(await moveGizmo.getAttribute("aria-pressed"), "true");
  await rotateGizmo.click();
  assert.equal(await moveGizmo.getAttribute("aria-pressed"), "true");
  assert.equal(await rotateGizmo.getAttribute("aria-pressed"), "false");
  await buttonNamed(stageTree, L.viewpoint).click();
  assert.equal(await moveGizmo.getAttribute("aria-pressed"), "true");

  const directorReadout = page.locator(".cw-stage-viewreadout");
  await directorReadout.waitFor();
  const beforeViewpointMove = await directorReadout.textContent();
  await page.getByLabel(L.targetX, { exact: true }).fill("2");
  await page.waitForTimeout(120);
  assert.equal(
    await directorReadout.textContent(),
    beforeViewpointMove,
    "viewpoint edits do not move the director view",
  );
  await page.getByLabel(L.targetX, { exact: true }).fill("0");
  await buttonNamed(stageTree, L.object).click();
  await moveGizmo.click();

  await dragXHandle();
  const dragged = Number(await positionX().inputValue());
  assert.ok(
    dragged > 0.5,
    `gizmo drag moved the subject along X (got ${dragged})`,
  );

  const modalUndo = buttonNamed(page
    .locator(".cw-stage-console"), L.undo);
  await modalUndo.click();
  await page.waitForFunction(
    (label) => {
      const field = document.querySelector(`[aria-label="${label}"]`);
      return field instanceof HTMLInputElement &&
        Math.abs(Number(field.value)) < 0.01;
    },
    L.positionX,
  );
  const undone = Number(await positionX().inputValue());
  assert.ok(Math.abs(undone) < 0.01, `undo restored X (got ${undone})`);

  await buttonNamed(page, L.apply).click();
  const appliedUndo = await until((snapshot) => {
    const result = director(snapshot, snapshot.canvasItems.find(
      (candidate) => candidate.visible && candidate.kind === "external",
    )?.id);
    return (
      result.document?.kind === "director" &&
      result.document.data.objects.length === 1 &&
      keyframeCount(result.document) === 2
    );
  }, "stage document persisted after undo apply");
  const undoItemId = appliedUndo.canvasItems.find(
    (candidate) => candidate.visible && candidate.kind === "external",
  ).id;
  const undoDocument = director(appliedUndo, undoItemId).document;
  assert.equal(undoDocument.data.objects[0].keyframes.length, 1);
  assert.equal(
    undoDocument.data.cameras[0].keyframes.length,
    1,
    "the camera holds the viewpoint's frame and no other",
  );
  assert.ok(
    Math.abs(undoDocument.data.objects[0].position.x) < 0.01,
    "undo apply persisted the original X",
  );

  await page.locator(`.react-flow__node[data-id="${undoItemId}"]`).click();
  await buttonNamed(page, L.openStage).click();
  await buttonNamed(page, L.apply).waitFor();
  await rotateGizmo.click();
  const ringBox = await page.locator(".cw-stage-scene").boundingBox();
  const ringCenter = {
    x: ringBox.x + ringBox.width / 2,
    y: ringBox.y + ringBox.height * 0.625,
  };
  const radial = { x: -0.5, y: -0.866 };
  const ringPx = Math.min(ringBox.width, ringBox.height) * 0.053;
  const grab = {
    x: ringCenter.x + radial.x * ringPx,
    y: ringCenter.y + radial.y * ringPx,
  };
  await dragUntilMoved(
    () => fieldNumber(L.rotationX),
    () =>
      pressAndDrag(grab, {
        x: grab.x + 0.866 * 80,
        y: grab.y - 0.5 * 80,
      }),
  );
  const turned = Number(
    await page.getByLabel(L.rotationX, { exact: true }).inputValue(),
  );
  assert.ok(
    Math.abs(turned) > 30,
    `rotate drag turned the subject (got ${turned})`,
  );
  assert.ok(
    Math.abs(Number(await positionX().inputValue())) < 0.01,
    "rotation left the placement position unchanged",
  );

  await moveGizmo.click();
  await dragXHandle();
  const draggedAgain = Number(await positionX().inputValue());
  assert.ok(
    draggedAgain > 0.5,
    `second gizmo drag moved the subject along X (got ${draggedAgain})`,
  );

  const previewMode = page.getByRole("group", { name: L.previewMode, exact: true });
  await buttonNamed(previewMode, L.dynamicPreview).click();
  await page.getByTestId("director-stage-timeline").waitFor();
  await page.getByRole("slider", { name: L.playhead, exact: true }).press("Home");
  await buttonNamed(page, L.recordKeyframe).click();
  await page.locator(".cw-stage-track-point.is-keyframe").first().waitFor();
  const posedPosition = {
    x: await fieldNumber(L.positionX),
    y: await fieldNumber(L.positionY),
    z: await fieldNumber(L.positionZ),
  };
  await dragXHandleAt(posedPosition);
  const posedDragged = await fieldNumber(L.positionX);
  assert.ok(
    posedDragged > posedPosition.x + 0.1,
    `drag on the keyframed subject moved the pose along X (got ${posedDragged})`,
  );
  await modalUndo.click();
  await waitForFieldValue(L.positionX, posedPosition.x);
  await buttonNamed(page
    .locator(".cw-stage-console"), L.redo)
    .click();
  await waitForFieldValue(L.positionX, posedDragged);

  await buttonNamed(stageTree, L.camera).click();
  const beforeOrbitCameraX = await fieldNumber(L.cameraX);
  const beforeOrbitTargetX = await fieldNumber(L.targetX);
  const beforeOrbitReadout = await page
    .locator(".cw-stage-viewreadout")
    .textContent();
  const orbitBox = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(orbitBox, "stage viewport is visible for orbit regression");
  const orbitY = orbitBox.y + orbitBox.height * 0.3;
  await page.mouse.move(orbitBox.x + orbitBox.width * 0.6, orbitY);
  await page.mouse.down();
  await page.mouse.move(orbitBox.x + orbitBox.width * 0.5, orbitY, {
    steps: 8,
  });
  await page.mouse.up();
  await page.waitForTimeout(100);
  assert.ok(
    Math.abs((await fieldNumber(L.cameraX)) - beforeOrbitCameraX) < 0.01,
    "orbiting leaves the camera endpoint unchanged",
  );
  assert.ok(
    Math.abs((await fieldNumber(L.targetX)) - beforeOrbitTargetX) < 0.01,
    "orbiting leaves the viewpoint endpoint unchanged",
  );
  assert.notEqual(
    await page.locator(".cw-stage-viewreadout").textContent(),
    beforeOrbitReadout,
    "the drag turned the director's view",
  );

  await buttonNamed(page, L.apply).click();
  const applied = await until((snapshot) => {
    const result = director(snapshot, undoItemId);
    return (
      result.document?.kind === "director" &&
      result.document.data.objects[0].position.x > 0.5 &&
      Math.abs(result.document.data.objects[0].rotation.x) > 0.5 &&
      result.document.data.objects[0].keyframes.length === 1
    );
  }, "dragged placement, rotation and pose keyframe persisted after apply");
  const document = director(applied, undoItemId).document;
  const subject = document.data.objects[0];
  assert.equal(subject.keyframes.length, 1);
  assert.ok(
    Math.abs(subject.keyframes[0].time) < 1e-9,
    "pose frame sits at the playhead time",
  );
  assert.ok(
    Math.abs(subject.keyframes[0].value.position.x - subject.position.x) <
      0.01,
    "pose keyframe holds the dragged position",
  );
  assert.ok(
    Math.abs(subject.position.x - posedDragged) < 0.01,
    "base transform carries the dragged pose",
  );
  const pose = document.data.cameras[0].pose;
  assert.deepEqual(pose, {
    position: { x: 5, y: 3.5, z: 7 },
    target: { x: 0, y: 1, z: 0 },
    fov: 45,
    roll: 0,
  });
  assert.equal(
    document.data.cameras[0].keyframes.length,
    1,
    "drags authored no camera keyframes beyond the recorded frame",
  );

  await buttonNamed(page, L.apply).waitFor({ state: "detached" });
  assert.deepEqual(errors, []);
  console.log(
    JSON.stringify({
      passed: true,
      projectId,
      itemId: undoItemId,
      checks: [
        "translate drag moves the selected subject",
        "one undo restores the placement",
        "rotate ring turns the subject in place",
        "placement and rotation persist as base transforms",
        "drags author no keyframes beyond the recorded frame",
        "dragging after a recorded keyframe poses at the playhead",
        "one undo reverts the pose drag",
        "camera and viewpoint selections force translate-only gizmos",
        "orbiting the director view does not edit camera endpoints",
        "dragging leaves the camera pose untouched",
        "no page errors",
      ],
    }),
  );
} catch (error) {
  console.error((await page.locator("body").innerText()).slice(-2500));
  throw error;
} finally {
  await browser.close();
}
