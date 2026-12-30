import assert from "node:assert/strict";
import { makeSubjectStageFile } from "./director_stage_fixture.mjs";
import {
  stageLabels,
  base,
  createStageProject,
  launchStageBrowser,
} from "../support/directorStage.mjs";

const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
assert.ok(["en-US", "zh-CN"].includes(locale), `Unsupported DIRECTOR_STAGE_LOCALE: ${locale}`);
const L = stageLabels(locale, {
  subject: ["Subject", "主体"],
  cameraRow: ["Camera 1", "机位 1"],
  rotation: ["Rotation", "旋转"],
  scale: ["Scale", "缩放"],
  camera: ["Camera", "机位"],
  target: ["Target", "目标"],
  focal: ["Focal length", "焦距"],
  focalTitle: ["Focal length (35mm film, 16:9 equivalent)", "焦距（35mm 胶片，16:9 等效）"],
  fov: ["Vertical field of view", "垂直视角"],
  fovTitle: ["Vertical field of view 45°", "垂直视角 45°"],
  lightPosition: ["Key light position ", "主光位置"],
  metres: ["m", "m"],
  degrees: ["°", "°"],
  millimetres: ["mm", "mm"],
  seconds: ["s", "秒"],
  fps: ["FPS", "FPS"],
});

const { projectId } = await createStageProject("Director Stage units");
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

const readField = (label) =>
  page.evaluate((label) => {
    const row = document.querySelector(`[data-stage-drag-value="${label}"]`);
    if (!(row instanceof HTMLElement)) return null;
    const input = row.querySelector("input");
    const area = row.querySelector(".cw-stage-drag-value-number");
    const labelBox = row.querySelector(".cw-stage-drag-value-label");
    const unit = row.querySelector(".cw-stage-unit");
    const style = getComputedStyle(input);
    const context = document.createElement("canvas").getContext("2d");
    context.font = style.font;
    const areaBox = area.getBoundingClientRect();
    return {
      value: input.value,
      unit: unit?.textContent ?? null,
      valuetext: row.getAttribute("aria-valuetext"),
      align: row.dataset.valueAlign,
      clearOfLabel: labelBox.getBoundingClientRect().right <= areaBox.left + 0.5,
      clearOfUnit:
        areaBox.right <= (unit?.getBoundingClientRect().left ?? areaBox.right) + 0.5,
      text: context.measureText(input.value).width,
      room:
        area.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight),
      scrolled: input.scrollLeft !== 0,
    };
  }, label);

const expectUnit = async (label, unit, align = "start") => {
  const field = await readField(label);
  assert.ok(field, `${label} is on screen`);
  const read = unit === "°" ? `${field.value}°` : `${field.value} ${unit}`;
  assert.equal(field.unit, unit, `${label}: the unit`);
  assert.equal(field.valuetext, read, `${label}: the slider's text`);
  assert.equal(
    field.align,
    align,
    `${label}: the number is at the ${align} of its room`,
  );
  assert.ok(field.clearOfLabel, `${label}: the number starts after its label`);
  assert.ok(field.clearOfUnit, `${label}: the number ends before its unit`);
  return field;
};
const expectNoUnit = async (label) => {
  const field = await readField(label);
  assert.ok(field, `${label} is on screen`);
  assert.equal(field.unit, null, `${label} is a ratio and carries no unit`);
  assert.equal(field.valuetext, field.value, `${label} reads its value alone`);
  assert.equal(field.align, "start", `${label}: the number follows its axis letter`);
  assert.ok(field.clearOfLabel, `${label}: the number starts after its label`);
};
const fieldValue = (label) =>
  page.evaluate(
    (label) =>
      document.querySelector(`[data-stage-drag-value="${label}"] input`)?.value ?? null,
    label,
  );
const waitForFieldValue = (label, value) =>
  page.waitForFunction(
    ({ label, value }) =>
      document.querySelector(`[data-stage-drag-value="${label}"] input`)?.value ===
      value,
    { label, value },
  );
const railWidth = () =>
  page
    .locator(".cw-stage-right")
    .evaluate((element) => element.getBoundingClientRect().width);

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText(L.saved, { exact: true }).waitFor();
  await page.getByRole("button", { name: L.addStage, exact: true }).click();
  await page.getByRole("button", { name: L.apply, exact: true }).waitFor();
  await page
    .locator(".cw-stage-scene canvas:not(.cw-stage-pipcanvas)")
    .waitFor();

  await page
    .locator('input[type="file"][accept^="application/json"]')
    .setInputFiles(
      makeSubjectStageFile({
        cameraName: L.cameraRow,
        subjectName: L.subject,
        position: { x: -0.05, y: -0.05, z: -19.99 },
        rotation: { x: 0, y: 0.6, z: 0 },
        scale: { x: 1.2, y: 1, z: 1 },
      }),
    );
  await waitForFieldValue(`${L.position} Z`, "-19.99");

  const axes = ["X", "Y", "Z"];
  const right = page.getByTestId("director-stage-right-resizer");
  assert.ok(Math.abs((await railWidth()) - 153) <= 1);
  for (const key of ["Shift+ArrowLeft", "Shift+ArrowLeft", "ArrowLeft", "ArrowLeft"])
    await right.press(key);
  const positions = [];
  for (const axis of axes)
    positions.push(await expectUnit(`${L.position} ${axis}`, L.metres));
  assert.deepEqual(
    positions.map((field) => field.value),
    ["-0.05", "-0.05", "-19.99"],
  );
  for (const axis of axes) await expectUnit(`${L.rotation} ${axis}`, L.degrees);
  for (const axis of axes) await expectNoUnit(`${L.scale} ${axis}`);

  assert.ok(Math.abs((await railWidth()) - 233) <= 1, "the resized rail reaches 233 px");
  for (const field of positions)
    assert.ok(
      field.text <= field.room,
      `${field.value} is shown whole (${field.text} px of text in ${field.room} px)`,
    );

  const positionZ = `${L.position} Z`;
  const row = page.locator(`[data-stage-drag-value="${positionZ}"]`);
  const letter = await row.locator(".cw-stage-drag-value-label").boundingBox();
  assert.ok(letter);
  await page.mouse.click(letter.x + letter.width / 2, letter.y + letter.height / 2);
  assert.equal(
    await page.evaluate(
      (label) =>
        document.activeElement ===
        document.querySelector(`[data-stage-drag-value="${label}"] input`),
      positionZ,
    ),
    true,
    "a click on the axis letter puts the caret in the number",
  );
  const box = await row.locator(".cw-stage-unit").boundingBox();
  assert.ok(box);
  const dragFromBox = async (pixels) => {
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + pixels, box.y + box.height / 2, {
      steps: 4,
    });
    await page.mouse.up();
  };
  await dragFromBox(16);
  await waitForFieldValue(positionZ, "-19.97");
  await dragFromBox(-16);
  await waitForFieldValue(positionZ, "-19.99");

  await page.locator(".cw-stage-right-tree").getByRole("button", { name: L.cameraRow, exact: true }).click();
  for (const axis of axes) await expectUnit(`${L.camera} ${axis}`, L.metres);
  for (const axis of axes) await expectUnit(`${L.target} ${axis}`, L.metres);
  const focal = await expectUnit(L.focal, L.millimetres, "end");
  const fov = await expectUnit(L.fov, L.degrees, "end");
  assert.equal(focal.value, (12 / Math.tan(Math.PI / 8)).toFixed(2));
  assert.equal(fov.value, "45");
  await page.getByText(L.focalTitle, { exact: true }).waitFor();
  await page.getByText(L.fovTitle, { exact: true }).waitFor();

  const scene = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(scene);
  await page.mouse.click(scene.x + scene.width * 0.15, scene.y + scene.height * 0.5);
  await page.getByText(L.keyLight, { exact: true }).first().click();
  for (const axis of axes) await expectUnit(`${L.lightPosition}${axis}`, L.metres);

  await page
    .locator(".cw-stage-right-tree .cw-stage-tree-row")
    .filter({ hasText: L.subject })
    .locator("button")
    .first()
    .click();
  await waitForFieldValue(positionZ, "-19.99");
  await right.focus();
  for (let i = 0; i < 3; i++) await right.press("Shift+ArrowRight");
  const narrow = await readField(positionZ);
  assert.ok(Math.abs((await railWidth()) - 146) <= 1, "the right rail reached its minimum");
  assert.ok(narrow.text > narrow.room, `the longest value no longer fits (${narrow.text} px in ${narrow.room} px)`);
  assert.equal(narrow.scrolled, false, "a cut number shows its start, where its sign is");
  assert.ok(narrow.clearOfLabel, "a cut number still starts after its label");
  assert.ok(narrow.clearOfUnit, "a cut number still ends before its unit");
  for (let i = 0; i < 3; i++) await right.press("Shift+ArrowLeft");
  const wide = await readField(positionZ);
  assert.ok(wide.text <= wide.room, `a wider rail shows the longest value whole (${wide.text} px in ${wide.room} px)`);

  await page.getByRole("button", { name: L.dynamic, exact: true }).click();
  const transport = page.locator(".cw-stage-transport");
  await transport.waitFor();
  const transportUnits = await transport.evaluate((element) => {
    const input = element.querySelector(".cw-stage-duration-control input");
    const unit = element.querySelector(".cw-stage-duration-control .cw-stage-unit");
    const inputBox = input?.getBoundingClientRect();
    const unitBox = unit?.getBoundingClientRect();
    return {
      fps: element.querySelector(".cw-stage-transport-meta .cw-stage-unit")?.textContent ?? null,
      seconds: unit?.textContent ?? null,
      afterField: Boolean(
        inputBox && unitBox && unitBox.left >= inputBox.right &&
          unitBox.top < inputBox.bottom && unitBox.bottom > inputBox.top,
      ),
    };
  });
  assert.deepEqual(
    transportUnits,
    { fps: L.fps, seconds: L.seconds, afterField: true },
    "the timeline names the unit of the frame rate and of the duration",
  );

  assert.deepEqual(errors, []);
} catch (error) {
  console.error((await page.locator("body").innerText()).slice(-2000));
  throw error;
} finally {
  await browser.close();
}

console.log(
  JSON.stringify({
    passed: true,
    projectId,
    checks: [
      "positions, camera positions and targets, and light positions carry metres",
      "rotation and the field of view carry degrees",
      "the focal length carries millimetres, the timeline seconds and FPS",
      "scale, a ratio, carries no unit",
      "the resized rail shows every value in range; a narrower rail cuts the end and keeps the sign",
      "a click on the axis letter and a drag from the unit still edit the number",
      "no page errors",
    ],
  }),
);
