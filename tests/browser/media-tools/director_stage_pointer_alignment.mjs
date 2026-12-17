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
async function call(path, body) {
  const response = await fetch(api + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(
    response.ok,
    `${response.status}: ${await response.clone().text()}`,
  );
  return response.json();
}

assert.equal((await call("/api/creation-test-health")).isolated, true);
const projectId = crypto.randomUUID();
await call(`/api/creation/projects/${projectId}/commands`, {
  commandId: crypto.randomUUID(),
  projectId,
  type: "project.create",
  payload: { name: `Pointer alignment ${projectId.slice(0, 8)}` },
});
const state = () => call(`/api/creation/projects/${projectId}`);
const stageDoc = (snapshot) =>
  snapshot.editorDocuments.find((candidate) => candidate.kind === "director");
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
  deviceScaleFactor: 2,
});
page.setDefaultTimeout(20000);
await page.addInitScript(() =>
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed"),
);
const until = async (predicate, label) => {
  const deadline = Date.now() + 20000;
  let snapshot;
  while (Date.now() < deadline) {
    snapshot = await state();
    if (predicate(snapshot)) return snapshot;
    await page.waitForTimeout(100);
  }
  throw new Error(`Timeout: ${label}; snapshot: ${JSON.stringify(snapshot)}`);
};
const sub3 = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const cross3 = (a, b) => ({
  x: a.y * b.z - a.z * b.y,
  y: a.z * b.x - a.x * b.z,
  z: a.x * b.y - a.y * b.x,
});
const normalize3 = (a) => {
  const length = Math.hypot(a.x, a.y, a.z);
  return { x: a.x / length, y: a.y / length, z: a.z / length };
};
const camera = {
  eye: { x: 8, y: 6, z: 10 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};
const groundPointAt = (box, xFraction, yFraction) => {
  const forward = normalize3(sub3(camera.target, camera.eye));
  const right = normalize3(cross3(forward, { x: 0, y: 1, z: 0 }));
  const up = normalize3(cross3(right, forward));
  const nx = xFraction * 2 - 1;
  const ny = 1 - yFraction * 2;
  const halfHeight = Math.tan((camera.fov * Math.PI) / 360);
  const halfWidth = halfHeight * (box.width / box.height);
  const direction = normalize3({
    x: forward.x + right.x * halfWidth * nx + up.x * halfHeight * ny,
    y: forward.y + right.y * halfWidth * nx + up.y * halfHeight * ny,
    z: forward.z + right.z * halfWidth * nx + up.z * halfHeight * ny,
  });
  const distance = -camera.eye.y / direction.y;
  return {
    x: camera.eye.x + direction.x * distance,
    z: camera.eye.z + direction.z * distance,
  };
};
const projectPointAt = (box, point) => {
  const forward = normalize3(sub3(camera.target, camera.eye));
  const right = normalize3(cross3(forward, { x: 0, y: 1, z: 0 }));
  const up = normalize3(cross3(right, forward));
  const view = sub3(point, camera.eye);
  const depth = view.x * forward.x + view.y * forward.y + view.z * forward.z;
  const halfHeight = depth * Math.tan((camera.fov * Math.PI) / 360);
  const halfWidth = halfHeight * (box.width / box.height);
  return {
    x:
      box.x +
      (((view.x * right.x + view.y * right.y + view.z * right.z) / halfWidth +
        1) *
        box.width) /
        2,
    y:
      box.y +
      ((1 - (view.x * up.x + view.y * up.y + view.z * up.z) / halfHeight) *
        box.height) /
        2,
  };
};
/** Lets the current frame paint before a pointer gesture, so the transform
 * handles are drawn where the gesture expects them. */
const settle = () =>
  page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );

const coloredPixelsNear = async (screenshot, center, radius) =>
  page.evaluate(
    ({ dataUrl, center, radius }) =>
      new Promise((resolve, reject) => {
        const image = new Image();
        image.onload = () => {
          const canvas = document.createElement("canvas");
          canvas.width = image.naturalWidth;
          canvas.height = image.naturalHeight;
          const context = canvas.getContext("2d");
          if (!context) return reject(new Error("2D canvas is unavailable"));
          context.drawImage(image, 0, 0);
          const pixels = context.getImageData(
            0,
            0,
            canvas.width,
            canvas.height,
          ).data;
          const scale = canvas.width / window.innerWidth;
          const x = center.x * scale;
          const y = center.y * scale;
          const r = radius * scale;
          let count = 0;
          for (
            let py = Math.max(0, Math.floor(y - r));
            py < Math.min(canvas.height, Math.ceil(y + r));
            py += 2
          ) {
            for (
              let px = Math.max(0, Math.floor(x - r));
              px < Math.min(canvas.width, Math.ceil(x + r));
              px += 2
            ) {
              const offset = (py * canvas.width + px) * 4;
              const red = pixels[offset];
              const green = pixels[offset + 1];
              const blue = pixels[offset + 2];
              if (
                (red > 180 && green < 80 && blue < 80) ||
                (green > 180 && red < 80 && blue < 80) ||
                (blue > 180 && red < 80 && green < 100)
              )
                count++;
            }
          }
          resolve(count);
        };
        image.onerror = () => reject(new Error("screenshot decode failed"));
        image.src = dataUrl;
      }),
    {
      dataUrl: `data:image/png;base64,${screenshot.toString("base64")}`,
      center,
      radius,
    },
  );

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await page
    .getByRole("button", { name: "Add Director Stage", exact: true })
    .click();
  await page.getByRole("button", { name: "Apply edits", exact: true }).waitFor();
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
      await page
        .getByRole("dialog", { name: "Director console controls" })
        .getByRole("button", { name: "Close help", exact: true })
        .click();
  }
  const first = groundPointAt(box, ...clicks[0]);
  const firstCenter = projectPointAt(box, { x: first.x, y: 0.9, z: first.z });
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
  const handleCenter = projectPointAt(box, { x: first.x, y: 0, z: first.z });
  const handleAhead = projectPointAt(box, { x: first.x + 1, y: 0, z: first.z });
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
  await page
    .locator(".cw-stage-console")
    .getByRole("button", { name: "Undo", exact: true })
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
  // How far the selected subject stands above the ground is drawn in DOM over
  // the WebGL frame. At 2x it has to land where the frame lands, follow the
  // drag while the pointer is still down, and take no pointer itself.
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

  // The Y arrow runs up from where the X arrow starts.
  const liftAhead = projectPointAt(box, { x: first.x, y: 1, z: first.z });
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
    // Read before the pointer is let go: nothing is saved yet, and the readout
    // has to be on the drag's live transform all the same.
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
  // The feet of a person placed on the ground sit a few centimetres above its
  // origin, which is what the position field shows.
  assert.ok(
    Math.abs(metres(lifted.text) - (afterLift - beforeLift)) < 0.02,
    `the readout is the height above the ground (${lifted.text}; the field moved from ${beforeLift} to ${afterLift})`,
  );
  assert.equal(lifted.aria, `Height above ground ${metres(lifted.text).toFixed(2)} m`);

  // Geometry in CSS pixels, where the frame's own projection puts the ground
  // point and the subject's lowest point.
  const height = metres(lifted.text);
  const ground = projectPointAt(box, { x: first.x, y: 0, z: first.z });
  const feet = projectPointAt(box, { x: first.x, y: height, z: first.z });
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
  // ELEVATION_SHOT names a file for a picture of the readout at 2x.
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

  // The viewfinder shows a camera's picture; the readout belongs to the
  // orbit view and comes back with it.
  const viewfinderButton = page.getByRole("button", {
    name: "Viewfinder",
    exact: true,
  });
  await viewfinderButton.click();
  await page.locator(".cw-stage-fovbar").waitFor();
  await waitForElevation(false);
  await viewfinderButton.click();
  await page.locator(".cw-stage-fovbar").waitFor({ state: "detached" });
  await waitForElevation(true);

  // An export shows its progress in place of the gizmo and the readout, and
  // gives the readout back when it ends, here by being cancelled. Sixty frames
  // a second keep it running long enough to be seen and cancelled.
  await page
    .getByRole("button", { name: "Render preview MP4", exact: true })
    .click();
  const exportDialog = page.getByRole("dialog", { name: "Export video" });
  await exportDialog.waitFor();
  await exportDialog.getByLabel("Frame rate").selectOption("60");
  await exportDialog
    .getByRole("button", { name: "Export", exact: true })
    .click();
  const rendering = page.locator(".cw-render-status");
  await rendering.waitFor();
  await waitForElevation(false);
  await rendering
    .getByRole("button", { name: "Cancel rendering", exact: true })
    .click();
  await rendering.waitFor({ state: "detached" });
  await waitForElevation(true);

  await page
    .locator(".cw-stage-console")
    .getByRole("button", { name: "Undo", exact: true })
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
    projectPointAt(box, { x: first.x, y: 0, z: first.z }),
    box.width * 0.24,
  );
  assert.ok(
    gizmoPixels > 100,
    `the rendered gizmo is in the selected object's viewport region (colored pixels ${gizmoPixels})`,
  );
  await page.getByRole("button", { name: "Apply edits", exact: true }).click();
  await page
    .getByRole("button", { name: "Apply edits", exact: true })
    .waitFor({ state: "detached" });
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
