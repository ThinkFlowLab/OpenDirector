import assert from "node:assert/strict";
import { runStageJourney, stageDoc } from "../support/directorStage.mjs";

await runStageJourney("Delivery", async ({ page, projectId, itemId, state, until }) => {
  await page.getByRole("button", { name: "Dynamic", exact: true }).click();
  const duration = page.getByLabel("Stage duration", { exact: true });
  await duration.fill("1");
  await duration.press("Enter");
  await until((snapshot) => snapshot.editorDocuments.some((d) => d.kind === "director" && d.data.duration === 1), "duration saved");
  await page.getByRole("button", { name: "Apply edits", exact: true }).click();
  await page.getByRole("button", { name: "Apply edits", exact: true }).waitFor({ state: "detached" });
  const documentId = stageDoc(await state()).id;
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

});
