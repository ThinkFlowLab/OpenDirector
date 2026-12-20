import assert from "node:assert/strict";
import {
  buttonNamed,
  base,
  createStageProject,
  launchStageBrowser,
  pollStageState,
} from "../support/directorStage.mjs";

const { projectId, state } = await createStageProject("Director Stage layout");
const browser = await launchStageBrowser();
const page = await browser.newPage({
  locale: "en-US",
  viewport: { width: 1700, height: 1100 },
});
await page.addInitScript(() => {
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  localStorage.setItem("opendirector.locale.v1", "en-US");
});
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const stageDocument = (snapshot) =>
  snapshot.editorDocuments.find((candidate) => candidate.kind === "director");
const until = pollStageState(state);

const value = (locator) => locator.getAttribute("aria-valuenow");
const numericValue = async (locator) => Number(await value(locator));
const drag = async (locator, dx, dy) => {
  const box = await locator.boundingBox();
  assert.ok(box);
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx, y + dy, { steps: 5 });
  await page.mouse.up();
};

let itemId;
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  const addStage = buttonNamed(page, "Add Director Stage");
  if (await addStage.count()) {
    await addStage.click();
  } else {
    await buttonNamed(page, "Add node").click();
    await page.getByRole("menuitem", { name: "Director Stage", exact: true }).click();
  }
  await buttonNamed(page, "Apply edits").waitFor();
  const created = await until(
    (snapshot) => stageDocument(snapshot)?.kind === "director",
    "created director document",
  );
  itemId = created.canvasItems.find((item) => item.kind === "external").id;

  const left = page.getByTestId("director-stage-left-resizer");
  const right = page.getByTestId("director-stage-right-resizer");
  assert.equal(await numericValue(left), 184);
  assert.equal(await numericValue(right), 153);

  await left.focus();
  await left.press("ArrowRight");
  assert.equal(await numericValue(left), 192);
  await right.focus();
  await right.press("ArrowLeft");
  assert.equal(await numericValue(right), 161);

  const leftBeforeDrag = await numericValue(left);
  await drag(left, 40, 0);
  assert.ok(
    (await numericValue(left)) > leftBeforeDrag,
    "left panel grows when its separator moves right",
  );

  const rightBeforeDrag = await numericValue(right);
  await drag(right, -40, 0);
  assert.ok(
    (await numericValue(right)) > rightBeforeDrag,
    "right panel grows when its separator moves left",
  );

  await buttonNamed(page
    .getByRole("group", { name: "Preview mode", exact: true }), "Dynamic")
    .click();
  const timeline = page.getByTestId("director-stage-timeline-resizer");
  await timeline.waitFor();
  assert.equal(await numericValue(timeline), 176);
  await timeline.focus();
  await timeline.press("ArrowUp");
  assert.equal(await numericValue(timeline), 184);
  const timelineBeforeDrag = await numericValue(timeline);
  await drag(timeline, 0, -32);
  assert.ok(
    (await numericValue(timeline)) > timelineBeforeDrag,
    "timeline grows when its top edge moves upward",
  );

  const leftPanel = page.locator(".cw-stage-left");
  const rightPanel = page.locator(".cw-stage-right");
  const footer = page.locator(".cw-stage-bottom");
  const consoleBox = await page.locator(".cw-stage-console").boundingBox();
  const leftPanelBox = await leftPanel.boundingBox();
  const rightPanelBox = await rightPanel.boundingBox();
  const leftResizerBox = await left.boundingBox();
  const rightResizerBox = await right.boundingBox();
  const footerBox = await footer.boundingBox();
  assert.ok(
    consoleBox &&
      leftPanelBox &&
      rightPanelBox &&
      leftResizerBox &&
      rightResizerBox &&
      footerBox,
  );
  assert.ok(
    Math.abs(leftPanelBox.y + leftPanelBox.height - footerBox.y) < 2,
    "left panel ends at the dynamic timeline",
  );
  assert.ok(
    Math.abs(rightPanelBox.y + rightPanelBox.height - footerBox.y) < 2,
    "right panel ends at the dynamic timeline",
  );
  assert.ok(
    Math.abs(leftResizerBox.y + leftResizerBox.height - footerBox.y) < 2,
    "left separator highlight ends at the dynamic timeline",
  );
  assert.ok(
    Math.abs(rightResizerBox.y + rightResizerBox.height - footerBox.y) < 2,
    "right separator highlight ends at the dynamic timeline",
  );
  assert.ok(Math.abs(leftPanelBox.width - await numericValue(left)) < 1,
    "scaled left rail agrees with its physical resize width");
  assert.ok(Math.abs(rightPanelBox.width - await numericValue(right)) < 1,
    "scaled right rail agrees with its physical resize width");
  assert.ok(Math.abs(leftResizerBox.x + leftResizerBox.width / 2 - leftPanelBox.width) < 1,
    "left handle stays on the scaled rail edge");
  assert.ok(Math.abs(rightResizerBox.x + rightResizerBox.width / 2 - rightPanelBox.x) < 1,
    "right handle stays on the scaled rail edge");
  assert.ok((await leftPanel.boundingBox()).width > 184);
  assert.ok((await rightPanel.boundingBox()).width > 153);
  assert.ok((await footer.boundingBox()).height > 176);

  assert.deepEqual(
    stageDocument(await state()).data,
    stageDocument(created).data,
    "resizing panels and switching preview mode do not persist document edits",
  );

  await buttonNamed(page, "Apply edits").click();
  await buttonNamed(page, "Apply edits").waitFor({ state: "detached" });
  const afterLayout = await state();
  assert.equal(stageDocument(afterLayout).id, stageDocument(created).id);
  const { stills: _appliedStills, ...appliedStage } =
    stageDocument(afterLayout).data;
  const { stills: _initialStills, ...initialStage } =
    stageDocument(created).data;
  assert.deepEqual(
    appliedStage,
    initialStage,
    "layout resizing does not alter the persisted authored stage",
  );
  await buttonNamed(page
    .locator(`.react-flow__node[data-id="${itemId}"]`), "Open director stage")
    .click();
  await buttonNamed(page, "Apply edits").waitFor();
  assert.equal(
    await numericValue(page.getByTestId("director-stage-left-resizer")),
    184,
  );
  assert.equal(
    await numericValue(page.getByTestId("director-stage-right-resizer")),
    153,
  );

  const inspector = page.locator(".cw-stage-inspector");
  for (const width of [1000, 640]) {
    await page.setViewportSize({ width, height: 900 });
    const gap = await inspector.evaluate((element) => getComputedStyle(element).rowGap);
    assert.equal(gap, "12px", `inspector spacing at ${width}px`);
  }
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
      "left and right panel keyboard resizing",
      "left and right panel pointer resizing",
      "dynamic timeline keyboard and pointer resizing",
      "layout geometry follows the announced values",
      "layout resets on editor reopen and is not persisted",
      "no page errors",
    ],
  }),
);
