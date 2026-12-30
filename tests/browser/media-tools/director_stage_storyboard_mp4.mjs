import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { probeMp4 } from "./director_stage_fixture.mjs";
import {
  api, base, buttonNamed, call, createStageProject, headers, launchStageBrowser,
  pollStageState, stageDoc, stageLabels,
} from "../support/directorStage.mjs";

const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
const interactive = process.argv.includes("--edit");
const L = stageLabels(locale, {
  add: ["Add camera to Storyboard", "向分镜添加机位"],
  chooser: ["Choose a camera for the Storyboard", "选择要添加到分镜的机位"],
  renderMp4: ["Render preview MP4", "合成预演 MP4"],
  exportSourceLabel: ["Camera source", "机位来源"],
  exportSourceStoryboard: ["Storyboard", "分镜编排"],
  exportVideo: ["Export video", "导出视频"],
  exportFps: ["Frame rate", "帧率"],
  exportConfirm: ["Export", "导出"],
  exportNote: ["Uses hard cuts and ends at the last Storyboard block.", "按分镜块硬切，导出到最后一个分镜块结束。"],
  downloadMp4: ["Download preview MP4", "下载预演 MP4"],
  publishMp4: ["Add preview video to canvas", "将预演视频加入画布"],
});
const { projectId, state } = await createStageProject("Storyboard MP4");
const root = `/api/creation/projects/${projectId}`;
const documentId = crypto.randomUUID();
const itemId = crypto.randomUUID();
const fps = interactive ? 24 : 25;
const duration = interactive ? 6 : 0.713;
const initialShots = interactive ? [] : [
  { id: "green-first", cameraId: "green", start: 0, duration: 0.201 },
  { id: "magenta-middle", cameraId: "magenta", start: 0.201, duration: 0.301 },
  { id: "green-return", cameraId: "green", start: 0.502, duration: 0.211 },
];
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

async function seedScene() {
  const session = crypto.randomUUID();
  const auth = { "X-OpenDirector-Session": session };
  const data = {
    background: "#151923", grid: false, fps: 30, aspectRatio: "16:9",
    duration: interactive ? 6 : 2, cameraSource: "camera", activeCameraId: "magenta",
    cameras, shots: initialShots,
    objects: [box("green-marker", "#00ff00", 0, 0), box("magenta-marker", "#ff00ff", 8, 5)],
  };
  const document = { id: documentId, projectId, revision: 1, kind: "director", inputConnections: [], data };
  const item = {
    id: itemId, projectId, kind: "external", title: "Cut verification",
    binding: { role: "editor", objectRef: { id: documentId, kind: "director" } },
  };
  await call(root + "/open", {}, auth);
  try {
    const result = await call(root + "/commands", {
      projectId, commandId: crypto.randomUUID(), type: "creation.batch",
      payload: { operations: [
        { type: "editor.create", payload: { document } },
        { type: "canvas.show", payload: { item } },
      ] },
    }, auth);
    assert.equal(result.status, "applied", JSON.stringify(result.issues));
  } finally {
    const closed = await fetch(`${api}/api/creation/sessions/${session}`, { method: "DELETE", headers });
    assert.ok(closed.ok);
  }
}

function verifyCuts(file) {
  const { duration: seconds, stream, colors } = probeMp4(file);
  const frames = Math.ceil(fps * duration);
  assert.equal(stream.codec_name, "h264");
  assert.ok(Math.abs(seconds - duration) < 0.00002, `duration ${seconds}`);
  assert.equal(stream.r_frame_rate, `${fps}/1`);
  assert.equal(Number(stream.nb_read_frames), frames);
  assert.equal(colors.length, frames);
  for (const [index, [r, g, b]] of colors.entries()) {
    const green = interactive ? index < 48 : index < 6 || index >= 13;
    assert.ok(green ? g > r && g > b : r > g && b > g, `wrong camera at frame ${index}: ${colors[index]}`);
  }
}

await seedScene();
const browser = await launchStageBrowser();
const evidence = await mkdtemp(join(tmpdir(), "director-storyboard-mp4-"));
try {
  const page = await browser.newPage({ locale, viewport: { width: 1700, height: 1100 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.addInitScript(language => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    localStorage.setItem("opendirector.locale.v1", language);
  }, locale);
  const until = pollStageState(state);
  const open = async () => {
    await page.getByText(L.saved, { exact: true }).waitFor();
    await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
    await buttonNamed(page, L.openStage).click();
    await buttonNamed(page, L.dynamicPreview).click();
  };
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await open();
  if (interactive) {
    const chooser = page.getByRole("dialog", { name: L.chooser });
    for (const [index, camera] of ["green", "magenta", "magenta"].entries()) {
      await buttonNamed(page, L.add).click();
      await buttonNamed(chooser, camera).click();
      await until(snapshot => stageDoc(snapshot).data.shots.length === index + 1, `append ${camera}`);
    }
    const apply = buttonNamed(page, L.apply);
    await apply.click();
    await apply.waitFor({ state: "detached" });
    await page.reload();
    await open();
    const blocks = page.getByTestId("director-stage-storyboard-block");
    await blocks.first().click();
    await blocks.last().hover();
    await page.getByRole("slider", { name: L.playhead, exact: true }).fill("3");
    await page.getByRole("combobox", { name: L.previewSource, exact: true }).first().selectOption("camera:green");
  }
  const before = stageDoc(await state());
  const shots = before.data.shots;
  if (interactive) {
    assert.deepEqual(shots.map(s => [s.cameraId, s.start, s.duration]), [
      ["green", 0, 2], ["magenta", 2, 2], ["magenta", 4, 2],
    ]);
  } else assert.deepEqual(shots, initialShots);
  await buttonNamed(page, L.renderMp4).click();
  const dialog = page.getByRole("dialog", { name: L.exportVideo });
  await dialog.getByLabel(L.exportSourceLabel).selectOption({ label: L.exportSourceStoryboard });
  await dialog.getByLabel(L.exportFps).selectOption(String(fps));
  assert.ok((await dialog.innerText()).includes(L.exportNote));
  await buttonNamed(dialog, L.exportConfirm).click();
  const download = buttonNamed(page, L.downloadMp4);
  await download.waitFor({ timeout: 180000 });
  const downloaded = page.waitForEvent("download");
  await download.click();
  const file = join(evidence, "storyboard.mp4");
  await (await downloaded).saveAs(file);
  verifyCuts(file);
  await buttonNamed(page, L.publishMp4).click();
  const video = snapshot => snapshot.assets.find(a => a.kind === "video" && a.provenance.source === "rendered");
  const published = await until(video, "published Storyboard MP4");
  const { id, provenance } = video(published);
  const render = provenance.directorRender;
  assert.equal(render.sourceEditorId, documentId);
  const editable = published.editorDocuments.find(d => d.id === documentId);
  assert.equal(render.sourceEditorRevision, editable.revision);
  assert.deepEqual(editable.data.shots, shots);
  assert.equal(editable.data.duration, before.data.duration);
  if (interactive) assert.deepEqual(editable, before);
  assert.ok(render.acceptedProjectCursor < published.eventCursor);
  assert.equal(render.plan.cameraSource, "storyboard");
  assert.equal(render.plan.frameRate, fps);
  assert.equal(render.plan.durationSeconds, duration);
  const execution = published.editorDocuments.find(d => d.id === provenance.editorDocumentId);
  assert.deepEqual(execution.data.shots, shots);
  const bytes = await fetch(`${api}${root}/assets/${id}/content`, { headers });
  assert.ok(bytes.ok);
  assert.ok((await readFile(file)).equals(Buffer.from(await bytes.arrayBuffer())), "published MP4 matches download");
  await page.reload();
  await open();
  assert.deepEqual((await state()).editorDocuments.find(d => d.id === documentId), editable);
  assert.deepEqual(errors, []);
  console.log({ locale, projectId, duration, fps, frames: Math.ceil(fps * duration) });
} finally {
  await browser.close();
  await rm(evidence, { recursive: true, force: true });
}
