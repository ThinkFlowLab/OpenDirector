import assert from "node:assert/strict";
import { makeAnimatedGlb } from "./director_stage_fixture.mjs";
import { buttonNamed, runStageJourney, stageDoc } from "../support/directorStage.mjs";

await runStageJourney("Animation", async ({ page, until }) => {
  await buttonNamed(page, "Dynamic").click();
  await page.getByLabel("Stage duration", { exact: true }).fill("2");
  await page.getByLabel("Stage duration", { exact: true }).press("Enter");
  await until((snapshot) => stageDoc(snapshot)?.data.duration === 2, "stage duration saved");
  await page
    .locator('input[type="file"][accept*=".glb"]')
    .setInputFiles({
      name: "walker.glb",
      mimeType: "model/gltf-binary",
      buffer: makeAnimatedGlb(),
    });
  await page
    .getByText("Imported walker · 1 animation clips", { exact: true })
    .waitFor();
  await buttonNamed(page
    .getByRole("tree"), "walker")
    .waitFor();

  const playhead = page.getByRole("slider", { name: "Stage playhead", exact: true });
  const viewport = page.getByRole("img", {
    name: "Interactive 3D director stage",
    exact: true,
  });
  await viewport.waitFor();
  const pixelDiff = async (a, b) =>
    page.evaluate(async ([aSrc, bSrc]) => {
      const load = (src) =>
        new Promise((resolve, reject) => {
          const image = new Image();
          image.onload = () => resolve(image);
          image.onerror = reject;
          image.src = src;
        });
      const [first, second] = [await load(aSrc), await load(bSrc)];
      const canvas = document.createElement("canvas");
      canvas.width = first.width;
      canvas.height = first.height;
      const context = canvas.getContext("2d", { willReadFrequently: true });
      context.drawImage(first, 0, 0);
      const left = context.getImageData(0, 0, canvas.width, canvas.height).data;
      context.clearRect(0, 0, canvas.width, canvas.height);
      context.drawImage(second, 0, 0);
      const right = context.getImageData(0, 0, canvas.width, canvas.height).data;
      let max = 0,
        total = 0;
      for (let i = 0; i < left.length; i += 4) {
        const channel = Math.max(
          Math.abs(left[i] - right[i]),
          Math.abs(left[i + 1] - right[i + 1]),
          Math.abs(left[i + 2] - right[i + 2]),
        );
        max = Math.max(max, channel);
        total += channel;
      }
      return { max, mean: total / (left.length / 4) };
    }, [
      `data:image/png;base64,${a.toString("base64")}`,
      `data:image/png;base64,${b.toString("base64")}`,
    ]);

  await playhead.fill("1");
  await buttonNamed(page, "Add motion at playhead").click();
  await page.getByLabel("Motion 1", { exact: true }).waitFor();
  await playhead.fill("0.1");
  await page.waitForTimeout(200);
  const rest = await viewport.screenshot();
  await playhead.fill("1.5");
  await page.waitForTimeout(200);
  const animated = await viewport.screenshot();
  await playhead.fill("0.1");
  await page.waitForTimeout(200);
  const restored = await viewport.screenshot();
  const animatedDiff = await pixelDiff(restored, animated);
  assert.ok(
    animatedDiff.mean > 0.2,
    `playhead scrub animates the imported model (mean=${animatedDiff.mean})`,
  );
  const restoreDiff = await pixelDiff(restored, rest);
  assert.ok(
    restoreDiff.mean < 0.1 && restoreDiff.max <= 8,
    `leaving the motion clip restores the authored rest pose (mean=${restoreDiff.mean}, max=${restoreDiff.max})`,
  );

  await buttonNamed(page, "Render preview MP4").click();
  await buttonNamed(page
    .getByRole("dialog", { name: "Export video" }), "Export")
    .click();
  await page
    .getByText("Preview MP4 complete · 1280×720 · 30 fps", { exact: true })
    .waitFor({ timeout: 240000 });
  await buttonNamed(page, "Apply edits").click();
  await buttonNamed(page, "Apply edits").waitFor({ state: "detached" });

  const committed = await until((snapshot) => {
    const document = stageDoc(snapshot);
    const imported = document?.data.objects.find(
      (object) => object.kind === "gltf",
    );
    return (
      imported?.animationNames?.length === 1 &&
      imported?.motionClips?.length === 1
    );
  }, "committed animated stage document");
  const document = stageDoc(committed);
  const imported = document.data.objects.find((object) => object.kind === "gltf");
  assert.deepEqual(imported.animationNames, ["Walk"]);
  assert.equal(imported.hasAnimation, true);
  assert.equal(document.data.duration, 3);
  assert.deepEqual(
    { start: imported.motionClips[0].start, duration: imported.motionClips[0].duration },
    { start: 1, duration: 2 },
  );
  assert.equal(imported.motionClips[0].motion.preset, "walk");
  assert.ok(
    committed.assets.some((asset) => asset.id === imported.asset.assetId),
    "the animated model registers as a project asset",
  );

  await buttonNamed(page, "Apply edits").waitFor({ state: "detached" });
});
