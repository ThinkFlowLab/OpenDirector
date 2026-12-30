import { groundPointAt, projectToViewport } from "../support/directorStageProjection.mjs";
import assert from "node:assert/strict";
import {
  buttonNamed,
  countStagePixels,
  base,
  createStageProject,
  launchStageBrowser,
  pollStageState,
} from "../support/directorStage.mjs";

const { projectId, state } = await createStageProject("Pointer alignment");
const stageDoc = (snapshot) =>
  snapshot.editorDocuments.find((candidate) => candidate.kind === "director");
const browser = await launchStageBrowser();
const page = await browser.newPage({
  locale: "en-US",
  viewport: { width: 1700, height: 1100 },
  deviceScaleFactor: 2,
});
page.setDefaultTimeout(20000);
await page.addInitScript(() =>
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed"),
);
const until = pollStageState(state, { page });
const settle = () =>
  page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );

const coloredPixelsNear = (screenshot, center, radius) =>
  countStagePixels(page, screenshot, center, radius, "colored");

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await buttonNamed(page, "Add Director Stage").click();
  await buttonNamed(page, "Apply edits").waitFor();
  const box = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(box);
  const clicks = [
    [0.37, 0.53],
    [0.58, 0.59],
    [0.69, 0.66],
  ];
  for (const [x, y] of clicks) {
    await page
      .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
      .first()
      .click();
    await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
    if (
      await page
        .getByRole("dialog", { name: "Director console controls" })
        .count()
    )
      await buttonNamed(page
        .getByRole("dialog", { name: "Director console controls" }), "Close help")
        .click();
  }
  const first = groundPointAt(box, ...clicks[0]);
  const firstCenter = projectToViewport({ x: first.x, y: 0.9, z: first.z }, box);
  await page.mouse.click(firstCenter.x, firstCenter.y);
  assert.equal(
    await page
      .locator(".cw-stage-right-tree .cw-stage-tree-row")
      .filter({ hasText: "Person 1" })
      .locator("button")
      .first()
      .getAttribute("aria-selected"),
    "true",
    "clicking the visible object center selects the object under the cursor",
  );
  await page.waitForTimeout(500);
  const handleCenter = projectToViewport({ x: first.x, y: 0, z: first.z }, box);
  const handleAhead = projectToViewport({ x: first.x + 1, y: 0, z: first.z }, box);
  const handleDirection = {
    x: handleAhead.x - handleCenter.x,
    y: handleAhead.y - handleCenter.y,
  };
  const handleLength = Math.hypot(handleDirection.x, handleDirection.y);
  const handleStart = {
    x: handleCenter.x + (handleDirection.x / handleLength) * box.width * 0.03,
    y: handleCenter.y + (handleDirection.y / handleLength) * box.width * 0.03,
  };
  const beforeDrag = Number(
    await page.getByLabel("Position X", { exact: true }).inputValue(),
  );
  let afterDrag = beforeDrag;
  for (let attempt = 0; attempt < 3 && afterDrag === beforeDrag; attempt++) {
    await settle();
    await page.mouse.move(handleStart.x, handleStart.y);
    await page.mouse.down();
    await page.mouse.move(
      handleStart.x + (handleDirection.x / handleLength) * box.width * 0.08,
      handleStart.y + (handleDirection.y / handleLength) * box.width * 0.08,
      { steps: 12 },
    );
    await page.mouse.up();
    await page.waitForTimeout(150);
    afterDrag = Number(
      await page.getByLabel("Position X", { exact: true }).inputValue(),
    );
  }
  assert.ok(
    afterDrag > beforeDrag + 0.1,
    `the visible X gizmo follows Person 1 after selection (before ${beforeDrag}, after ${afterDrag})`,
  );
  await buttonNamed(page
    .locator(".cw-stage-console"), "Undo")
    .click();
  await page.waitForFunction(
    ({ label, value }) => {
      const field = document.querySelector(`[aria-label="${label}"]`);
      return (
        field instanceof HTMLInputElement &&
        Math.abs(Number(field.value) - value) < 0.01
      );
    },
    { label: "Position X", value: beforeDrag },
  );
  const positionY = page.getByLabel("Position Y", { exact: true });
  const readElevation = () =>
    page.evaluate(() => {
      const layer = document.querySelector(".cw-stage-elevation");
      const label = document.querySelector(".cw-stage-elevation-value");
      const ring = document.querySelector(".cw-stage-elevation-ring");
      const rect = (element) => {
        if (!element) return null;
        const bounds = element.getBoundingClientRect();
        return { x: bounds.x, y: bounds.y, width: bounds.width, height: bounds.height };
      };
      return {
        shown:
          layer instanceof HTMLElement &&
          getComputedStyle(layer).display !== "none",
        text: (label?.textContent ?? "").trim(),
        aria: label?.getAttribute("aria-label") ?? null,
        layer: rect(layer),
        label: rect(label),
        ring: rect(ring),
        lines: [...document.querySelectorAll(".cw-stage-elevation-line")].map(
          (line) => ({
            shown: getComputedStyle(line).display !== "none",
            from: {
              x: Number(line.getAttribute("x1")),
              y: Number(line.getAttribute("y1")),
            },
            to: {
              x: Number(line.getAttribute("x2")),
              y: Number(line.getAttribute("y2")),
            },
          }),
        ),
      };
    });
  const waitForElevation = (shown) =>
    page.waitForFunction(
      (shown) => {
        const layer = document.querySelector(".cw-stage-elevation");
        return (
          layer instanceof HTMLElement &&
          (getComputedStyle(layer).display !== "none") === shown
        );
      },
      shown,
    );
  const metres = (text) => Number(text.replace(/[^\d.]/g, ""));
  const near = (actual, expected, tolerance, what) =>
    assert.ok(
      Math.hypot(actual.x - expected.x, actual.y - expected.y) <= tolerance,
      `${what}: (${actual.x.toFixed(1)}, ${actual.y.toFixed(1)}) against (${expected.x.toFixed(1)}, ${expected.y.toFixed(1)})`,
    );
  await waitForElevation(false);

  const liftAhead = projectToViewport({ x: first.x, y: 1, z: first.z }, box);
  const liftDirection = { x: liftAhead.x - handleCenter.x, y: liftAhead.y - handleCenter.y };
  const liftLength = Math.hypot(liftDirection.x, liftDirection.y);
  const liftStart = {
    x: handleCenter.x + (liftDirection.x / liftLength) * box.width * 0.03,
    y: handleCenter.y + (liftDirection.y / liftLength) * box.width * 0.03,
  };
  const liftBy = {
    x: (liftDirection.x / liftLength) * box.width * 0.08,
    y: (liftDirection.y / liftLength) * box.width * 0.08,
  };
  const beforeLift = Number(await positionY.inputValue());
  const lift = async () => {
    await settle();
    await page.mouse.move(liftStart.x, liftStart.y);
    await page.mouse.down();
    await page.mouse.move(liftStart.x + liftBy.x, liftStart.y + liftBy.y, {
      steps: 12,
    });
    const live = await readElevation();
    await page.mouse.up();
    await page.waitForTimeout(150);
    return { live, after: Number(await positionY.inputValue()) };
  };
  let liftResult = await lift();
  for (let attempt = 0; attempt < 2 && liftResult.after === beforeLift; attempt++)
    liftResult = await lift();
  const during = liftResult.live;
  const afterLift = liftResult.after;
  assert.ok(afterLift > beforeLift + 0.1, `the visible Y gizmo lifts Person 1 (before ${beforeLift}, after ${afterLift})`);
  assert.ok(during.shown && metres(during.text) > 0.1, `the readout follows the lift while the pointer is down (${JSON.stringify(during.text)})`);

  await page.waitForFunction(
    ({ height }) =>
      document.querySelector(".cw-stage-elevation-value")?.textContent?.trim() ===
      `${height} m`,
    { height: metres(during.text).toFixed(2) },
  );
  const lifted = await readElevation();
  assert.ok(
    Math.abs(metres(lifted.text) - (afterLift - beforeLift)) < 0.02,
    `the readout is the height above the ground (${lifted.text}; the field moved from ${beforeLift} to ${afterLift})`,
  );
  assert.equal(lifted.aria, `Height above ground ${metres(lifted.text).toFixed(2)} m`);

  const height = metres(lifted.text);
  const ground = projectToViewport({ x: first.x, y: 0, z: first.z }, box);
  const feet = projectToViewport({ x: first.x, y: height, z: first.z }, box);
  const origin = { x: lifted.layer.x, y: lifted.layer.y };
  const at = (point) => ({ x: point.x + origin.x, y: point.y + origin.y });
  assert.equal(lifted.lines.length, 2);
  assert.ok(lifted.lines[0].shown && lifted.lines[1].shown, "a long line frames its value");
  near(at(lifted.lines[0].from), ground, 5, "the line starts on the ground under the subject");
  near(at(lifted.lines[1].to), feet, 5, "the line ends at the subject's lowest point");
  const gapMiddle = at({
    x: (lifted.lines[0].to.x + lifted.lines[1].from.x) / 2,
    y: (lifted.lines[0].to.y + lifted.lines[1].from.y) / 2,
  });
  const labelMiddle = {
    x: lifted.label.x + lifted.label.width / 2,
    y: lifted.label.y + lifted.label.height / 2,
  };
  const lineMiddle = {
    x: (at(lifted.lines[0].from).x + at(lifted.lines[1].to).x) / 2,
    y: (at(lifted.lines[0].from).y + at(lifted.lines[1].to).y) / 2,
  };
  near(gapMiddle, labelMiddle, 1.5, "the value sits in the line's gap");
  near(labelMiddle, lineMiddle, 5.5, "the value sits halfway along the line");
  const gap = Math.hypot(
    lifted.lines[1].from.x - lifted.lines[0].to.x,
    lifted.lines[1].from.y - lifted.lines[0].to.y,
  );
  assert.ok(
    Math.abs(gap - (lifted.label.height + 6)) < 1.5,
    `the gap is the value's height and a little air (${gap} for a value ${lifted.label.height} high)`,
  );
  near(
    { x: lifted.ring.x + lifted.ring.width / 2, y: lifted.ring.y + lifted.ring.height / 2 },
    ground,
    5,
    "the ring marks where the subject would land",
  );
  assert.ok(
    Math.abs(lifted.ring.width - 12) < 1,
    `the ring keeps a twelve-pixel diameter (${lifted.ring.width})`,
  );
  const under = await page.evaluate(
    ({ x, y }) => {
      const hit = document.elementFromPoint(x, y);
      return { tag: hit?.tagName ?? null, over: Boolean(hit?.closest(".cw-stage-scene")) };
    },
    labelMiddle,
  );
  assert.deepEqual(
    under,
    { tag: "CANVAS", over: true },
    "the readout takes no pointer: the frame is what lies under the value",
  );
  if (process.env.ELEVATION_SHOT)
    await page.screenshot({
      path: process.env.ELEVATION_SHOT,
      clip: {
        x: ground.x - box.width * 0.12,
        y: feet.y - box.height * 0.12,
        width: box.width * 0.24,
        height: box.height * 0.36,
      },
    });

  const viewfinderButton = buttonNamed(page, "Viewfinder");
  await viewfinderButton.click();
  await page.locator(".cw-stage-fovbar").waitFor();
  await waitForElevation(false);
  await viewfinderButton.click();
  await page.locator(".cw-stage-fovbar").waitFor({ state: "detached" });
  await waitForElevation(true);

  await buttonNamed(page, "Render preview MP4").click();
  const exportDialog = page.getByRole("dialog", { name: "Export video" });
  await exportDialog.waitFor();
  await exportDialog.getByLabel("Frame rate").selectOption("60");
  await buttonNamed(exportDialog, "Export").click();
  const rendering = page.locator(".cw-render-status");
  await rendering.waitFor();
  await waitForElevation(false);
  await buttonNamed(rendering, "Cancel rendering").click();
  await rendering.waitFor({ state: "detached" });
  await waitForElevation(true);

  await buttonNamed(page
    .locator(".cw-stage-console"), "Undo")
    .click();
  await page.waitForFunction(
    ({ label, value }) => {
      const field = document.querySelector(`[aria-label="${label}"]`);
      return (
        field instanceof HTMLInputElement &&
        Math.abs(Number(field.value) - value) < 0.01
      );
    },
    { label: "Position Y", value: beforeLift },
  );
  await waitForElevation(false);

  const screenshot = await page.screenshot();
  const gizmoPixels = await coloredPixelsNear(
    screenshot,
    projectToViewport({ x: first.x, y: 0, z: first.z }, box),
    box.width * 0.24,
  );
  assert.ok(
    gizmoPixels > 100,
    `the rendered gizmo is in the selected object's viewport region (colored pixels ${gizmoPixels})`,
  );
  await buttonNamed(page, "Apply edits").click();
  await buttonNamed(page, "Apply edits").waitFor({ state: "detached" });
  const snapshot = await until(
    (candidate) => (stageDoc(candidate)?.data.objects ?? []).length === 3,
    "three placed people",
  );
  const objects = stageDoc(snapshot).data.objects;
  for (const [index, [x, y]] of clicks.entries()) {
    const expected = groundPointAt(box, x, y);
    const actual = objects[index].position;
    const distance = Math.hypot(actual.x - expected.x, actual.z - expected.z);
    assert.ok(
      distance < 0.05,
      `click ${index} landed at (${actual.x}, ${actual.z}), expected (${expected.x}, ${expected.z}), error ${distance}`,
    );
  }
  console.log(
    JSON.stringify({
      passed: true,
      projectId,
      objects,
      checks: [
        "the readout follows a Y drag while the pointer is down and reads the height above the ground after it",
        "at 2x the line, its value and the ring land where the frame's projection puts them",
        "the readout takes no pointer, leaves with the viewfinder, and comes back after an export",
      ],
    }),
  );
} finally {
  await browser.close();
}
