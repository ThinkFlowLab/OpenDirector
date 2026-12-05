/** Director Stage units acceptance: a value with a physical unit carries it
 * after its number, in the inspector and on the timeline, and a
 * dimensionless one carries none. The three-across rows keep every value in
 * range whole at the default rail width; in a narrower rail a value too long
 * for its room is cut at its end and keeps its sign. The number is still
 * edited from a click on the axis letter and dragged from the unit.
 * DIRECTOR_STAGE_LOCALE reruns the flow in another UI language. */
import assert from "node:assert/strict";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);

const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
const L = {
  "en-US": {
    saved: "Saved on this device",
    addNode: "Add node",
    stage: "Director Stage",
    apply: "Apply edits",
    subject: "Subject",
    cameraRow: "Camera 1",
    keyLight: "Key light",
    dynamic: "Dynamic",
    position: "Position",
    rotation: "Rotation",
    scale: "Scale",
    camera: "Camera",
    target: "Target",
    focal: "Focal length",
    focalTitle: "Focal length (35mm film, 16:9 equivalent)",
    fov: "Vertical field of view",
    fovTitle: "Vertical field of view 45°",
    // The light's rows are named "<light> position <axis>", with the space.
    lightPosition: "Key light position ",
    metres: "m",
    degrees: "°",
    millimetres: "mm",
    seconds: "s",
    fps: "FPS",
  },
  "zh-CN": {
    saved: "已保存到本机",
    addNode: "添加节点",
    stage: "导演台",
    apply: "应用编辑",
    subject: "主体",
    cameraRow: "机位 1",
    keyLight: "主光",
    dynamic: "动态",
    position: "位置",
    rotation: "旋转",
    scale: "缩放",
    camera: "机位",
    target: "目标",
    focal: "焦距",
    focalTitle: "焦距（35mm 胶片，16:9 等效）",
    fov: "垂直视角",
    fovTitle: "垂直视角 45°",
    lightPosition: "主光位置",
    metres: "m",
    degrees: "°",
    millimetres: "mm",
    seconds: "秒",
    fps: "FPS",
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
    ...(body
      ? { method: "POST", body: JSON.stringify(body) }
      : {}),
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
  payload: { name: `Director Stage units ${projectId.slice(0, 8)}` },
});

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
});
await page.addInitScript((value) => {
  localStorage.setItem("opendirector.locale.v1", value);
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
}, locale);
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

/** What one numeric field shows: its unit, the text its slider role
 * reads, and the number's width against the room between the label and the
 * unit. A null for a field that is not on screen. */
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
      // The number starts after the label and ends before the unit.
      clearOfLabel: labelBox.getBoundingClientRect().right <= areaBox.left + 0.5,
      clearOfUnit:
        areaBox.right <= (unit?.getBoundingClientRect().left ?? areaBox.right) + 0.5,
      text: context.measureText(input.value).width,
      room:
        area.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight),
      // Which end of a number too long for its room is on screen: a number
      // that starts at its left edge shows its sign and leading digits.
      scrolled: input.scrollLeft !== 0,
    };
  }, label);

/** A field carries its unit and reads it after its value, with the number
 * clear of the label and of the unit. The three-across rows start the number
 * after its axis letter; a row of its own ends it at the unit. */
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
/** A field whose value is a ratio carries no unit. */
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
  await page.getByRole("button", { name: L.addNode, exact: true }).click();
  await page.getByRole("menuitem", { name: L.stage, exact: true }).click();
  await page.getByRole("button", { name: L.apply, exact: true }).waitFor();
  await page
    .locator(".cw-stage-scene canvas:not(.cw-stage-pipcanvas)")
    .waitFor();

  // One subject seated on the ground, with a five-character value and the
  // longest one the position range allows, so the three-across rows are
  // measured at their tightest.
  await page
    .locator('input[type="file"][accept^="application/json"]')
    .setInputFiles({
      name: "seed.stage.json",
      mimeType: "application/json",
      buffer: Buffer.from(
        JSON.stringify({
          format: "opendirector-local-stage",
          version: 2,
          background: "#151923",
          grid: true,
          duration: 6,
          fps: 30,
          aspectRatio: "16:9",
          activeCameraId: "camera-1",
          cameraSource: "camera",
          shots: [],
          cameras: [
            {
              id: "camera-1",
              name: L.cameraRow,
              pose: {
                position: { x: 5, y: 3.5, z: 7 },
                target: { x: 0, y: 1, z: 0 },
                fov: 45,
              },
              keyframes: [],
            },
          ],
          objects: [
            {
              id: "seed-subject",
              kind: "person",
              name: L.subject,
              color: "#a09af9",
              position: { x: -0.05, y: -0.05, z: -19.99 },
              rotation: { x: 0, y: 0.6, z: 0 },
              scale: { x: 1.2, y: 1, z: 1 },
              visible: true,
              locked: false,
              opacity: 1,
              keyframes: [],
              motionClips: [],
            },
          ],
        }),
      ),
    });
  await waitForFieldValue(`${L.position} Z`, "-19.99");

  // The subject's transform: metres, degrees, and nothing for a ratio.
  const axes = ["X", "Y", "Z"];
  const positions = [];
  for (const axis of axes)
    positions.push(await expectUnit(`${L.position} ${axis}`, L.metres));
  assert.deepEqual(
    positions.map((field) => field.value),
    ["-0.05", "-0.05", "-19.99"],
  );
  for (const axis of axes) await expectUnit(`${L.rotation} ${axis}`, L.degrees);
  for (const axis of axes) await expectNoUnit(`${L.scale} ${axis}`);

  // Every value in range is whole in the rail's default width.
  assert.ok(Math.abs((await railWidth()) - 232) <= 1, "the right rail opens at 232 px");
  for (const field of positions)
    assert.ok(
      field.text <= field.room,
      `${field.value} is shown whole (${field.text} px of text in ${field.room} px)`,
    );

  // The number is still edited where the pointer lands. The axis letter and
  // the unit pass the pointer to the row, so a click there puts the caret
  // in the number and a drag there moves it.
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

  // A camera: position and target in metres, focal length in millimetres and
  // field of view in degrees. The titles above the rows keep what the rows no
  // longer repeat.
  await page.locator(".cw-stage-right-tree").getByRole("button", { name: L.cameraRow, exact: true }).click();
  for (const axis of axes) await expectUnit(`${L.camera} ${axis}`, L.metres);
  for (const axis of axes) await expectUnit(`${L.target} ${axis}`, L.metres);
  const focal = await expectUnit(L.focal, L.millimetres, "end");
  const fov = await expectUnit(L.fov, L.degrees, "end");
  assert.equal(focal.value, "23.76");
  assert.equal(fov.value, "45");
  await page.getByText(L.focalTitle, { exact: true }).waitFor();
  await page.getByText(L.fovTitle, { exact: true }).waitFor();

  // A light's position, in metres, under the light's own name.
  const scene = await page.locator(".cw-stage-scene").boundingBox();
  assert.ok(scene);
  await page.mouse.click(scene.x + scene.width * 0.15, scene.y + scene.height * 0.5);
  await page.getByText(L.keyLight, { exact: true }).first().click();
  for (const axis of axes) await expectUnit(`${L.lightPosition}${axis}`, L.metres);

  // Narrower than its default, the rail gives the longest value less room
  // than it needs. What is cut is the number's end: it is not scrolled, so
  // its sign and leading digits are what show, and the label stays clear.
  // The tree's row, not the subject's name tag over the viewport.
  await page
    .locator(".cw-stage-right-tree .cw-stage-tree-row")
    .filter({ hasText: L.subject })
    .locator("button")
    .first()
    .click();
  await waitForFieldValue(positionZ, "-19.99");
  const right = page.getByTestId("director-stage-right-resizer");
  await right.focus();
  await right.press("ArrowRight");
  await right.press("ArrowRight");
  const narrow = await readField(positionZ);
  assert.ok((await railWidth()) < 225, "the right rail narrowed");
  assert.ok(narrow.text > narrow.room, `the longest value no longer fits (${narrow.text} px in ${narrow.room} px)`);
  assert.equal(narrow.scrolled, false, "a cut number shows its start, where its sign is");
  assert.ok(narrow.clearOfLabel, "a cut number still starts after its label");
  assert.ok(narrow.clearOfUnit, "a cut number still ends before its unit");
  await right.press("ArrowLeft");
  await right.press("ArrowLeft");
  await right.press("ArrowLeft");
  await right.press("ArrowLeft");
  const wide = await readField(positionZ);
  assert.ok(wide.text <= wide.room, `a wider rail shows the longest value whole (${wide.text} px in ${wide.room} px)`);

  // The timeline: seconds on the duration, a frame rate in FPS.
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
      // The unit follows its field and stands level with it.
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
      "every value in range is whole in the default rail width; a narrower rail cuts the end and keeps the sign",
      "a click on the axis letter and a drag from the unit still edit the number",
      "no page errors",
    ],
  }),
);
