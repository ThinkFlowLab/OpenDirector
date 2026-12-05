/** Decode the actual Storyboard MP4 and check cut timing and frozen provenance. */
import assert from "node:assert/strict";
import { probeMp4 } from "./director_stage_fixture.mjs";
import { mkdtemp, rm } from "node:fs/promises";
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
const cameras = [
  rig("green", vector(0, 1, 5), vector(0, 1, 0)),
  rig("magenta", vector(4, 1, 5), vector(8, 1, 5)),
];
const shots = [
  { id: "green-first", cameraId: "green", start: 0, duration: 0.201 },
  { id: "magenta-middle", cameraId: "magenta", start: 0.201, duration: 0.301 },
  { id: "green-return", cameraId: "green", start: 0.502, duration: 0.211 },
];
assert.equal((await call("/api/creation-test-health")).isolated, true);
await send(
  "project.create",
  { name: "Ticket 06 MP4 " + pid.slice(0, 8) },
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
            duration: 2,
            fps: 30,
            aspectRatio: "16:9",
            cameraSource: "camera",
            activeCameraId: "magenta",
            cameras,
            shots,
            objects: [
              box("green-marker", "#00ff00", 0, 0),
              box("magenta-marker", "#ff00ff", 8, 5),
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
const evidence = await mkdtemp(join(tmpdir(), "director-storyboard-mp4-"));
try {
  const page = await browser.newPage({
    locale: "en-US",
    viewport: { width: 1700, height: 1100 },
  });
  page.on("pageerror", (e) => console.error(e.message));
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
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
  await page.getByRole("button", { name: "Dynamic", exact: true }).click();
  await page
    .getByRole("button", { name: "Render preview MP4", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "Export video" });
  await dialog
    .getByLabel("Camera source")
    .selectOption({ label: "Storyboard" });
  await dialog.getByLabel("Frame rate").selectOption("25");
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
  const { duration, stream, colors } = probeMp4(path);
  console.log({
    duration,
    streamDuration: stream.duration,
    fps: stream.r_frame_rate,
    average: stream.avg_frame_rate,
    frames: stream.nb_read_frames,
    colors,
  });
  assert.ok(Math.abs(duration - 0.713) < 0.00002);
  assert.equal(stream.r_frame_rate, "25/1");
  assert.equal(Number(stream.nb_read_frames), 18);
  assert.equal(colors.length, 18);
  for (const [index, [r, g, b]] of colors.entries()) {
    assert.ok(
      index < 6 || index >= 13 ? g > r && g > b : r > g && b > g,
      "wrong camera at frame " + index,
    );
  }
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
  assert.equal(render.plan.frameRate, 25);
  assert.equal(render.plan.durationSeconds, 0.713);
  const execution = snapshot.editorDocuments.find(
    (d) => d.id === asset.provenance.editorDocumentId,
  );
  assert.deepEqual(execution.data.shots, shots);
  assert.deepEqual(editable.data.shots, shots);
  assert.equal(editable.data.duration, 2);
  await page.reload();
  await open();
  assert.deepEqual(
    (await call(root)).editorDocuments.find((d) => d.id === did).data.shots,
    shots,
  );
} finally {
  await browser.close();
  await rm(evidence, { recursive: true, force: true });
}
