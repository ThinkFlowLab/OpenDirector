/** Ordinary degenerate up survives save/reopen and real Storyboard video rendering. */
import assert from "node:assert/strict";
import { probeMp4 } from "./director_stage_fixture.mjs";
import { mkdir, writeFile } from "node:fs/promises";
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const pid = crypto.randomUUID(),
  did = crypto.randomUUID(),
  item = crypto.randomUUID(),
  session = crypto.randomUUID();
const root = "/api/creation/projects/" + pid;
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};
async function call(path, body, useSession = false) {
  const r = await fetch(api + path, {
    headers: {
      ...headers,
      ...(useSession ? { "X-OpenDirector-Session": session } : {}),
    },
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(r.ok, await r.clone().text());
  return r.json();
}
async function send(type, payload, useSession = true) {
  const result = await call(
    root + "/commands",
    { projectId: pid, commandId: crypto.randomUUID(), type, payload },
    useSession,
  );
  assert.equal(result.status, "applied", JSON.stringify(result));
}
const vector = (x, y, z) => ({ x, y, z });
const rig = (id, position, target) => ({
  id,
  name: id,
  aspectRatio: "16:9",
  pose: { position, target, fov: 45 },
  keyframes: [],
});
const box = (id, color, x, z) => ({
  id,
  name: id,
  kind: "box",
  color,
  visible: true,
  locked: false,
  opacity: 1,
  position: vector(x, 0, z),
  rotation: vector(0, 0, 0),
  scale: vector(2, 2, 2),
  keyframes: [],
  motionClips: [],
});
const key = (id, time, value) => ({ id, time, value });
const cameras = [
  {
    ...rig("zero", vector(0, 1, 5), vector(0, 1, 0)),
    channels: { up: [key("zero", 0, vector(0, 0, 0))] },
  },
  {
    ...rig("opposed", vector(0, 1, 5), vector(0, 1, 0)),
    channels: {
      up: [key("a", 0, vector(0, 1, 0)), key("b", 2, vector(0, -1, 0))],
    },
  },
  {
    ...rig("huge", vector(0, 1, 5), vector(0, 1, 0)),
    channels: { up: [key("huge", 0, vector(1e308, 1, 0))] },
  },
];
const shots = [
  { id: "zero", cameraId: "zero", start: 0, duration: 1 },
  { id: "midpoint", cameraId: "opposed", start: 1, duration: 1 },
  { id: "huge", cameraId: "huge", start: 2, duration: 1 },
];
assert.equal((await call("/api/creation-test-health")).isolated, true);
await send(
  "project.create",
  { name: "Ordinary up MP4 " + pid.slice(0, 8) },
  false,
);
await call(root + "/open", {}, true);
await send("creation.batch", {
  operations: [
    {
      type: "editor.create",
      payload: {
        document: {
          id: did,
          projectId: pid,
          revision: 1,
          kind: "director",
          inputConnections: [],
          data: {
            background: "#151923",
            grid: false,
            duration: 3,
            fps: 24,
            aspectRatio: "16:9",
            cameraSource: "camera",
            activeCameraId: "zero",
            cameras,
            shots,
            objects: [
              box("green-marker", "#00ff00", -1.5, 0),
              box("magenta-marker", "#ff00ff", 1.5, 0),
            ],
          },
        },
      },
    },
    {
      type: "canvas.show",
      payload: {
        item: {
          id: item,
          projectId: pid,
          kind: "external",
          title: "Cut verification",
          position: { x: 0, y: 0 },
          width: 340,
          height: 180,
          zIndex: 0,
          locked: false,
          parentId: null,
          binding: {
            role: "editor",
            objectRef: {
              objectType: "editor_document",
              id: did,
              kind: "director",
            },
          },
        },
      },
    },
  ],
});
const originalCameras = (await call(root)).editorDocuments.find(
  (d) => d.id === did,
).data.cameras;
assert.ok(
  (
    await fetch(api + "/api/creation/sessions/" + session, {
      method: "DELETE",
      headers,
    })
  ).ok,
);
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.CHROMIUM_PATH,
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
const evidence =
  process.env.CREATION_SCREENSHOTS ??
  join(tmpdir(), "director-camera-up-rendering");
await mkdir(evidence, { recursive: true });
try {
  const page = await browser.newPage({
    locale: "en-US",
    viewport: { width: 1700, height: 1100 },
  });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    if (!localStorage.getItem("opendirector.locale.v1"))
      localStorage.setItem("opendirector.locale.v1", "en-US");
  });
  const open = async () => {
    await page.getByText("Saved on this device", { exact: true }).waitFor();
    await page.locator('.react-flow__node[data-id="' + item + '"]').click();
    await page
      .getByRole("button", { name: "Open Director Stage", exact: true })
      .click();
  };
  await page.goto(base + "/ai-tool/ai-canvas/" + pid + "?creation=unified");
  await open();
  // An ordinary editor change must persist while retaining unusual up keys.
  await page.getByRole("tab", { name: "Cameras", exact: true }).click();
  await page
    .locator(".cw-stage-camera-tree-row")
    .getByRole("button", { name: "zero", exact: true })
    .click();
  await page.getByLabel("Camera name", { exact: true }).fill("Edited zero");
  await page.getByRole("button", { name: "Apply edits", exact: true }).click();
  await page.locator(".cw-stage-console").waitFor({ state: "detached" });
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  const saved = (await call(root)).editorDocuments.find((d) => d.id === did);
  assert.equal(saved.data.cameras[0].name, "Edited zero");
  for (const [i, camera] of originalCameras.entries())
    assert.deepEqual(saved.data.cameras[i].channels.up, camera.channels.up);
  // A new store/process opens the persisted project, independently of API caches.
  const health = await call("/api/creation-test-health");
  const disk = JSON.parse(
    execFileSync(
      process.env.PYTHON ?? "python",
      [
        "-c",
        `
import sys
from pathlib import Path
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.creation_projects import CreationProjects
store = CreationProjects(LocalProjects(Path(sys.argv[1])))
print(store.snapshot(sys.argv[2]).model_dump_json(by_alias=True))
`,
        health.root,
        pid,
      ],
      {
        encoding: "utf8",
        env: { ...process.env, PYTHONPATH: "packages/core/src:apps/api/src" },
      },
    ),
  );
  for (const [i, camera] of originalCameras.entries())
    assert.deepEqual(
      disk.editorDocuments.find((d) => d.id === did).data.cameras[i].channels
        .up,
      camera.channels.up,
    );
  await page.reload();
  await open();
  await page.evaluate(() =>
    localStorage.setItem("opendirector.locale.v1", "zh-CN"),
  );
  await page.reload();
  await page.getByText("已保存到本机", { exact: true }).waitFor();
  await page.locator('.react-flow__node[data-id="' + item + '"]').click();
  await page.getByRole("button", { name: "进入导演台", exact: true }).click();
  await page.getByRole("button", { name: "动态", exact: true }).click();
  await page.screenshot({ path: join(evidence, "zh-preview.png") });
  await page.evaluate(() =>
    localStorage.setItem("opendirector.locale.v1", "en-US"),
  );
  await page.reload();
  await open();
  await page.getByRole("button", { name: "Dynamic", exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelectorAll(
        '.cw-stage-storyboard-block[data-thumbnail-state="ready"] img',
      ).length === 3,
  );
  await page
    .getByRole("button", { name: "Live preview Edited zero", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Exit split view", exact: true })
    .waitFor();
  await page.screenshot({ path: join(evidence, "split-preview.png") });
  await page
    .getByRole("button", { name: "Exit split view", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Render preview MP4", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "Export video" });
  await dialog
    .getByLabel("Camera source")
    .selectOption({ label: "Storyboard" });
  await dialog.getByLabel("Frame rate").selectOption("24");
  await dialog.getByRole("button", { name: "Export", exact: true }).click();
  const downloadButton = page.getByRole("button", {
    name: "Download preview MP4",
    exact: true,
  });
  await downloadButton.waitFor({ timeout: 180000 });
  const download = page.waitForEvent("download");
  await downloadButton.click();
  const path = join(evidence, "storyboard.mp4");
  await (await download).saveAs(path);
  const { duration, stream } = probeMp4(path);
  assert.ok(Math.abs(duration - 3) < 0.00002);
  assert.equal(stream.r_frame_rate, "24/1");
  assert.equal(Number(stream.nb_read_frames), 72);
  // Decode real pixels, including the zero interpolated up at exact frame 24.
  const width = 320,
    height = 180,
    bytes = width * height * 3;
  const rgb = execFileSync(
    "ffmpeg",
    [
      "-v",
      "error",
      "-i",
      path,
      "-vf",
      `scale=${width}:${height}`,
      "-f",
      "rawvideo",
      "-pix_fmt",
      "rgb24",
      "pipe:1",
    ],
    { maxBuffer: bytes * 74 },
  );
  const marks = [];
  for (let frame = 0; frame < 72; frame++) {
    let gx = 0,
      gy = 0,
      green = 0,
      mx = 0,
      my = 0,
      magenta = 0;
    for (let pixel = 0; pixel < width * height; pixel++) {
      const at = frame * bytes + pixel * 3,
        [r, g, b] = rgb.subarray(at, at + 3);
      if (g > 80 && g > r * 1.6 && g > b * 1.6) {
        gx += pixel % width;
        gy += Math.floor(pixel / width);
        green++;
      }
      if (r > 80 && b > 80 && r > g * 1.6 && b > g * 1.6) {
        mx += pixel % width;
        my += Math.floor(pixel / width);
        magenta++;
      }
    }
    assert.ok(
      green > 30 && magenta > 30,
      `visible scene at frame ${frame}, green ${green}, magenta ${magenta}`,
    );
    marks.push({
      gx: gx / green,
      gy: gy / green,
      mx: mx / magenta,
      my: my / magenta,
    });
  }
  assert.ok(marks[0].gx < marks[0].mx, "zero up uses world Y");
  assert.ok(
    Math.abs(marks[24].gx - marks[0].gx) < 2,
    "opposed midpoint uses the same world Y fallback",
  );
  assert.ok(
    marks[25].gx > marks[25].mx,
    "nonzero negative up keeps authored orientation",
  );
  assert.ok(
    Math.abs(marks[48].gy - marks[48].my) > 40,
    "huge up preserves horizontal authored up direction",
  );
  await writeFile(
    join(evidence, "decoded.json"),
    JSON.stringify({ duration, stream, marks, errors }, null, 2),
  );
  await page.screenshot({ path: join(evidence, "rendered.png") });
  assert.deepEqual(errors, []);
  await page
    .getByRole("button", { name: "Add preview video to canvas", exact: true })
    .click();
  let snapshot;
  for (let i = 0; i < 100; i++) {
    snapshot = await call(root);
    if (
      snapshot.assets.some(
        (a) => a.kind === "video" && a.provenance.source === "rendered",
      )
    )
      break;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  const asset = snapshot.assets.find(
    (a) => a.kind === "video" && a.provenance.source === "rendered",
  );
  assert.ok(asset, "the browser publishes a rendered video asset");
  const render = asset.provenance.directorRender;
  assert.equal(render.sourceEditorId, did);
  assert.ok(render.acceptedProjectCursor < snapshot.eventCursor);
  const editable = snapshot.editorDocuments.find((d) => d.id === did);
  assert.equal(render.sourceEditorRevision, editable.revision);
  assert.equal(render.plan.cameraSource, "storyboard");
  assert.equal(render.plan.frameRate, 24);
  assert.equal(render.plan.durationSeconds, 3);
  const execution = snapshot.editorDocuments.find(
    (d) => d.id === asset.provenance.editorDocumentId,
  );
  assert.deepEqual(execution.data.shots, shots);
  assert.deepEqual(editable.data.shots, shots);
  assert.equal(editable.data.duration, 3);
  await page.reload();
  await open();
  assert.deepEqual(
    (await call(root)).editorDocuments.find((d) => d.id === did).data.shots,
    shots,
  );
} finally {
  await browser.close();
  console.log(`Ordinary up browser/video evidence: ${evidence}`);
}
