import assert from "node:assert/strict";
import {
  base,
  createStageProject,
  launchStageBrowser,
  pollStageState,
} from "../support/directorStage.mjs";

const { projectId, state } = await createStageProject("Stage delivery");
const browser = await launchStageBrowser();
const page = await browser.newPage({
  locale: "en-US",
  viewport: { width: 1700, height: 1100 },
});
await page.addInitScript(() =>
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed"),
);
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));

const until = pollStageState(state, { page, includeSnapshot: false });

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Add Director Stage", exact: true }).click();
  await page.getByRole("button", { name: "Apply edits", exact: true }).waitFor();
  await page.getByRole("button", { name: "Dynamic", exact: true }).click();
  const duration = page.getByLabel("Stage duration", { exact: true });
  await duration.fill("1");
  await duration.press("Enter");
  await until((snapshot) => snapshot.editorDocuments.some((d) => d.kind === "director" && d.data.duration === 1), "duration saved");
  await page.getByRole("button", { name: "Apply edits", exact: true }).click();
  await page.getByRole("button", { name: "Apply edits", exact: true }).waitFor({ state: "detached" });
  const applied = await until(
    (snapshot) => snapshot.editorDocuments.some((d) => d.kind === "director"),
    "stage saved",
  );
  const itemId = applied.canvasItems.find((i) => i.kind === "external").id;
  const documentId = applied.editorDocuments.find((d) => d.kind === "director").id;
  await page.getByRole("button", { name: "Add Director Stage", exact: true }).waitFor();

  await page.evaluate(
    ([projectId, itemId]) => {
      sessionStorage.setItem(
        `opendirector.editor.delivery:${projectId}:${itemId}`,
        JSON.stringify({
          id: crypto.randomUUID(),
          key: JSON.stringify({ title: "Director Stage 1" }),
          data: { title: "Director Stage 1" },
          plan: {
            operations: [
              {
                type: "editor.save",
                payload: {
                  document: {
                    id: crypto.randomUUID(),
                    projectId,
                    kind: "director",
                    data: { legacyJunk: true },
                  },
                },
              },
            ],
            versions: [],
          },
        }),
      );
    },
    [projectId, itemId],
  );
  await page.reload();
  await page.getByText("Saved on this device", { exact: true }).waitFor();

  await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
  await page.getByRole("button", { name: "Open Director Stage", exact: true }).click();
  await page.getByRole("button", { name: "Apply edits", exact: true }).waitFor();

  const render = page.getByRole("button", { name: "Render preview MP4", exact: true });
  const exportVideo = async () => {
    await render.click();
    await page.getByRole("dialog", { name: "Export video" })
      .getByRole("button", { name: "Export", exact: true }).click();
  };
  const rejection = page.waitForResponse((response) =>
    response.url().endsWith("/commands") && response.request().postData()?.includes("legacyJunk"),
  );
  await exportVideo();
  assert.equal((await rejection).status(), 422);
  const alert = page.getByRole("alert");
  await alert.waitFor();
  assert.equal(await page.evaluate(
    key => sessionStorage.getItem(key),
    `opendirector.editor.delivery:${projectId}:${itemId}`,
  ), null);
  assert.equal(await render.isDisabled(), false, "editor stays operable");
  await exportVideo();
  await page
    .getByText("Preview MP4 complete · 1280×720 · 30 fps", { exact: true })
    .waitFor({ timeout: 240000 });

  await page.getByRole("button", { name: "Apply edits", exact: true }).click();
  await page.getByRole("button", { name: "Apply edits", exact: true }).waitFor({ state: "detached" });
  await page
    .getByRole("button", { name: "Add Director Stage", exact: true })
    .waitFor();
  await until(
    (snapshot) =>
      snapshot.editorDocuments.some(
        (d) => d.id === documentId && d.revision >= 2,
      ),
    "stage committed after recovery",
  );

  assert.deepEqual(errors, []);
  console.log(
    JSON.stringify({
      passed: true,
      projectId,
      itemId,
      documentId,
      checks: [
        "a refused stored delivery costs at most one attempt",
        "the retry replans instead of replaying the refused operations",
        "preview MP4 renders and apply recovers",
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
