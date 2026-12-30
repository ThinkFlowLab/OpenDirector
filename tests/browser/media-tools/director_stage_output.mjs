import assert from "node:assert/strict";
import { makeSubjectStageFile } from "./director_stage_fixture.mjs";
import {
  buttonNamed,
  base,
  createStageProject,
  launchStageBrowser,
  pollStageState,
  api,
  headers,
  call,
} from "../support/directorStage.mjs";

const { projectId, state } = await createStageProject("Director output");
const browser = await launchStageBrowser();
const page = await browser.newPage({
  locale: "en-US",
  viewport: { width: 1700, height: 1100 },
  ...(process.env.CREATION_DEVICE_SCALE_FACTOR
    ? {
        deviceScaleFactor: Number(process.env.CREATION_DEVICE_SCALE_FACTOR),
      }
    : {}),
});
await page.addInitScript(() => {
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  localStorage.setItem("opendirector.locale.v1", "en-US");
});
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const until = pollStageState(state);

const stageDoc = (snapshot) =>
  snapshot.editorDocuments.find((candidate) => candidate.kind === "director");
const imageAssets = (snapshot) =>
  snapshot.assets.filter((asset) => asset.kind === "image");
const browserSessions = new Set();
page.on("request", (request) => {
  const value = request.headers()["x-opendirector-session"];
  if (value) browserSessions.add(value);
});
const apply = async () => {
  await buttonNamed(page, "Apply edits").click();
  await buttonNamed(page, "Apply edits").waitFor({ state: "detached" });
};
const openStage = async (itemId) => {
  await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
  await buttonNamed(page, "Open Director Stage").click();
  await buttonNamed(page, "Apply edits").waitFor();
};

const timelineId = crypto.randomUUID();
const clipId = crypto.randomUUID();
let firstStill, secondStill, videoRef, videoAsset, itemId;
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await buttonNamed(page, "Add Director Stage").click();
  await buttonNamed(page, "Apply edits").waitFor();
  const created = await until(
    (snapshot) => stageDoc(snapshot)?.kind === "director",
    "created director document",
  );
  itemId = created.canvasItems.find((item) => item.kind === "external").id;
  await page
    .locator('input[type="file"][accept^="application/json"]')
    .setInputFiles(makeSubjectStageFile());
  await page.getByLabel("Position X", { exact: true }).waitFor();
  await buttonNamed(page, "Dynamic").click();
  await page.getByLabel("Stage duration", { exact: true }).fill("1");
  await page.getByLabel("Stage duration", { exact: true }).press("Enter");
  await until((snapshot) => stageDoc(snapshot)?.data.duration === 1, "stage duration saved");

  const capture = buttonNamed(page, "Capture camera still");
  const readyDeadline = Date.now() + 20000;
  while (!(await capture.isEnabled())) {
    if (Date.now() > readyDeadline) throw new Error("stage renderer not ready");
    await page.waitForTimeout(100);
  }
  await apply();

  const captured = await until(
    (snapshot) => stageDoc(snapshot)?.data.stills?.length === 1,
    "first apply registers a captured still",
  );
  firstStill = stageDoc(captured).data.stills[0];
  assert.equal(firstStill.kind, "image");
  const firstImage = captured.assets.find(
    (asset) => asset.id === firstStill.assetId,
  );
  assert.ok(firstImage, "the still is a real project asset");
  assert.equal(firstImage.metadata.mimeType, "image/png");
  assert.equal(firstImage.metadata.width, 1280);
  assert.equal(firstImage.metadata.height, 720);

  await openStage(itemId);
  const viewfinder = buttonNamed(page, "Viewfinder");
  await viewfinder.click();
  assert.equal(await viewfinder.getAttribute("aria-pressed"), "true");
  await page.waitForTimeout(150);
  assert.equal(
    await page.locator(".cw-stage-gizmo").isVisible(),
    false,
    "viewfinder hides director gizmos",
  );
  assert.equal(
    await page.locator(".cw-stage-names").evaluateAll((elements) =>
      elements.every((element) => getComputedStyle(element).display === "none"),
    ),
    true,
    "viewfinder hides director labels",
  );
  await viewfinder.click();
  assert.equal(await viewfinder.getAttribute("aria-pressed"), "false");
  await page
    .getByRole("button", { name: /^Shot materials/, exact: false })
    .click();
  const drawer = page.getByRole("region", { name: "Shot materials" });
  await drawer.getByText("Capture_01", { exact: true }).waitFor();
  await drawer.getByText("16:9", { exact: true }).waitFor();
  await buttonNamed(drawer, "Preview Capture_01").click();
  const lightbox = page.getByRole("dialog", { name: "Capture_01" });
  await lightbox.locator("img").waitFor();
  await buttonNamed(lightbox, "Close preview").click();
  await drawer.getByLabel("Capture_01", { exact: true }).check();
  await drawer.getByText("1 selected", { exact: true }).waitFor();
  await buttonNamed(drawer, "Add to canvas").click();
  await page
    .getByText("Added 1 still(s) to canvas.", { exact: true })
    .waitFor({ timeout: 60000 });
  const stillPublished = await until(
    (snapshot) =>
      snapshot.canvasItems.some(
        (item) => item.kind === "image" && item.binding.role === "material",
      ),
    "the pinned still publishes an image node",
  );
  const stillItem = stillPublished.canvasItems.find(
    (item) => item.kind === "image" && item.binding.role === "material",
  );
  assert.equal(
    stillItem.binding.objectRef.fingerprint,
    firstStill.fingerprint,
  );
  const assetsBeforeApply = imageAssets(await state()).length;
  await apply();
  const unchanged = await until(
    (snapshot) => stageDoc(snapshot)?.data.stills?.length === 1,
    "apply without capture keeps the pinned still",
  );
  assert.equal(imageAssets(unchanged).length, assetsBeforeApply);
  assert.deepEqual(
    stageDoc(unchanged).data.stills.map((still) => still.assetId),
    [firstStill.assetId],
  );

  await openStage(itemId);
  await page.getByLabel("Position X", { exact: true }).fill("2");
  await capture.click();
  await page
    .getByText(
      "Still captured. Applying registers it as a project image asset.",
      { exact: true },
    )
    .waitFor();
  await apply();
  const recaptured = await until(
    (snapshot) =>
      imageAssets(snapshot).length === imageAssets(unchanged).length + 1,
    "an explicit capture registers a second still",
  );
  const stillList = stageDoc(recaptured).data.stills;
  assert.equal(stillList.length, 2);
  secondStill = stillList[1];
  assert.notEqual(secondStill.assetId, firstStill.assetId);
  assert.ok(
    recaptured.assets.some((asset) => asset.id === firstStill.assetId),
    "the earlier still stays registered instead of being overwritten",
  );

  await openStage(itemId);
  await page
    .getByRole("button", { name: /^Shot materials/, exact: false })
    .click();
  const deleteDrawer = page.getByRole("region", { name: "Shot materials" });
  await deleteDrawer.getByText("Capture_02", { exact: true }).waitFor();
  await deleteDrawer.getByLabel("Capture_01", { exact: true }).check();
  await buttonNamed(deleteDrawer, "Delete selected").click();
  await apply();
  const deleted = await until(
    (snapshot) => stageDoc(snapshot)?.data.stills?.length === 1,
    "a drawer deletion removes only the selected pin",
  );
  assert.equal(stageDoc(deleted).data.stills[0].assetId, secondStill.assetId);
  assert.ok(
    deleted.assets.some((asset) => asset.id === firstStill.assetId),
    "the deleted still's asset stays registered",
  );

  await openStage(itemId);
  await buttonNamed(page, "Render preview MP4").click();
  const exportDialog = page.getByRole("dialog", { name: "Export video" });
  await exportDialog
    .getByText("Pick one camera to export the full dynamic preview.", {
      exact: true,
    })
    .waitFor();
  assert.equal(
    await exportDialog.getByRole("option", { name: "Storyboard" }).count(),
    0,
  );
  await exportDialog.getByText("00:01.0").waitFor();
  await exportDialog.getByLabel("Frame rate").selectOption("25");
  await buttonNamed(exportDialog, "Export").click();
  await page
    .getByText("Preview MP4 complete · 1280×720 · 25 fps", { exact: true })
    .waitFor({ timeout: 240000 });
  await buttonNamed(page, "Add preview video to canvas").click();
  const published = await until(
    (snapshot) =>
      snapshot.canvasItems.some(
        (item) => item.kind === "video" && item.binding.role === "material",
      ),
    "the preview MP4 publishes an output node",
  );
  const outputItem = published.canvasItems.find(
    (item) => item.kind === "video" && item.binding.role === "material",
  );
  videoRef = outputItem.binding.objectRef;
  videoAsset = published.assets.find((asset) => asset.id === videoRef.assetId);
  assert.ok(videoAsset, "the MP4 output pins a real project asset");
  assert.equal(videoAsset.kind, "video");
  assert.equal(videoAsset.metadata.mimeType, "video/mp4");
  assert.ok(videoAsset.metadata.durationSeconds >= 0.9);

  await buttonNamed(page, "Render preview MP4").click();
  const secondDialog = page.getByRole("dialog", { name: "Export video" });
  await secondDialog.getByText("00:01.0").waitFor();
  assert.equal(
    await secondDialog.getByRole("option", { name: "Storyboard" }).count(),
    0,
  );
  assert.equal(await secondDialog.getByLabel("Frame rate").inputValue(), "25");
  await buttonNamed(secondDialog, "Export").click();
  await page
    .getByText("Preview MP4 complete · 1280×720 · 25 fps", { exact: true })
    .waitFor({ timeout: 240000 });
  await buttonNamed(page, "Add preview video to canvas").click();
  await until(
    (snapshot) =>
      snapshot.canvasItems.filter(
        (item) => item.kind === "video" && item.binding.role === "material",
      ).length === 2,
    "the second export publishes another output node",
  );

  const previousImages = (await state()).canvasItems.filter(item => item.kind === "image");
  for (const [count, x] of [[2, "-1"], [3, "1"]]) {
    await page.getByLabel("Position X", { exact: true }).fill(x);
    await page.getByLabel("Position X", { exact: true }).press("Enter");
    await capture.click();
    await page.getByTitle(`Shot materials (${count})`, { exact: true }).waitFor();
  }
  await page.getByRole("button", { name: /^Shot materials/ }).click();
  const lateDrawer = page.getByRole("region", { name: "Shot materials" });
  for (const name of ["Capture_02", "Capture_03"])
    await lateDrawer.getByLabel(name, { exact: true }).check();
  await buttonNamed(lateDrawer, "Add to canvas").click();
  await page.getByText(/Added \d+ still\(s\) to canvas\./).waitFor({ timeout: 60000 });
  const afterBatch = await state();
  const images = afterBatch.canvasItems.filter(item => item.kind === "image");
  assert.equal(images.length, previousImages.length + 2);
  assert.equal(stageDoc(afterBatch).data.stills.length, 3);

  await page.reload({ waitUntil: "domcontentloaded" });
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  const reopened = await state();
  assert.equal(stageDoc(reopened).data.stills[0].assetId, secondStill.assetId);
  assert.ok(
    reopened.canvasItems.some((item) => item.id === outputItem.id),
    "the published output node survives reload",
  );
  await openStage(itemId);
  await apply();
  assert.deepEqual(errors, []);
} catch (error) {
  console.error((await page.locator("body").innerText()).slice(-2500));
  throw error;
} finally {
  await browser.close();
}

for (const id of browserSessions) {
  const response = await fetch(`${api}/api/creation/sessions/${id}`, {
    method: "DELETE",
    headers,
  });
  assert.ok(
    response.ok,
    `release ${id}: ${response.status} ${await response.text()}`,
  );
}
const sessionId = crypto.randomUUID();
const session = { "X-OpenDirector-Session": sessionId };
await call(`/api/creation/projects/${projectId}/open`, {}, session);
const resource = {
  asset: videoRef,
  title: "Director shot",
  durationSeconds: videoAsset.metadata.durationSeconds,
};
await call(
  `/api/creation/projects/${projectId}/commands`,
  {
    commandId: crypto.randomUUID(),
    projectId,
    type: "creation.batch",
    payload: {
    operations: [
      {
        type: "editor.create",
        payload: {
          document: {
            id: timelineId,
            projectId,
            revision: 1,
            kind: "timeline",
            inputConnections: [],
            data: {
              fps: 30,
              width: 1280,
              height: 720,
              importedAssets: [resource],
              tracks: [
                {
                  id: "visual",
                  kind: "visual",
                  title: "Visual",
                  clips: [
                    {
                      id: clipId,
                      resource,
                      inPoint: 0,
                      outPoint: videoAsset.metadata.durationSeconds,
                    },
                  ],
                },
              ],
            },
          },
        },
      },
      {
        type: "canvas.show",
        payload: {
          item: {
            id: crypto.randomUUID(),
            projectId,
            kind: "timeline",
            title: "Director timeline",
            binding: {
              role: "editor",
              objectRef: { id: timelineId, kind: "timeline" },
            },
          },
        },
      },
    ],
    },
  },
  session,
);
await fetch(`${api}/api/creation/sessions/${sessionId}`, { method: "DELETE" });
const final = await until(
  (snapshot) => snapshot.editorDocuments.some((doc) => doc.id === timelineId),
  "timeline referencing the director output",
);
const timeline = final.editorDocuments.find((doc) => doc.id === timelineId);
assert.equal(
  timeline.data.tracks[0].clips[0].resource.asset.assetId,
  videoAsset.id,
);
console.log(
  JSON.stringify({
    passed: true,
    projectId,
    itemId,
    stillAssetIds: [firstStill.assetId, secondStill.assetId],
    videoAssetId: videoAsset.id,
    timelineId,
    checks: [
      "first apply auto-captures a 1280x720 still asset",
      "the drawer previews, selects and publishes the pinned still to the canvas",
      "viewfinder hides director-only DOM overlays",
      "an explicit capture appends a second still and keeps the old one registered",
      "a drawer deletion removes only the selected pin",
      "the export dialog offers per-camera sources and a linked duration",
      "the export dialog renders at the chosen frame rate",
      "a second export from the same session renders and publishes again",
      "captures made after a render still publish through a fresh prepare",
      "preview MP4 publishes an output node with a real video asset",
      "timeline clip references the published assetId",
      "stage, stills, output and timeline survive reload",
      "no page errors",
    ],
  }),
);
