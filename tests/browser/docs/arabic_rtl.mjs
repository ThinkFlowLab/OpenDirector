import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { launchBrowser } from "../engine.mjs";
import { executable, pythonExecutable, sourcePythonPath } from "../host.mjs";

// Arabic (ar-EG) browser gate: a cold start with a stored Arabic preference
// must paint Arabic RTL on the first frame, the long-timeline viewport must
// keep its LTR time axis with a stable pointer-zoom anchor, and switching
// away and back must persist through reloads.
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const seedSession = crypto.randomUUID();
const projectId = crypto.randomUUID();
const itemId = crypto.randomUUID();
const editorId = crypto.randomUUID();

async function call(path, body) {
  const response = await fetch(`${api}${path}`, {
    headers: {
      "X-OpenDirector-Request": "1",
      "Content-Type": "application/json",
      "X-OpenDirector-Session": seedSession,
    },
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, `${response.status}: ${await response.text()}`);
  return response.json();
}

const command = (type, payload) =>
  call(`/api/creation/projects/${projectId}/commands`, {
    commandId: crypto.randomUUID(),
    projectId,
    type,
    payload,
  });

assert.equal(
  (await command("project.create", { name: `Arabic RTL ${projectId}` }))
    .status,
  "applied",
);
await call(`/api/creation/projects/${projectId}/open`, {});

// Seed a long timeline (30 two-second clips = 60s) through the same CLI
// timeline creation the timeline workflow uses.
const evidence = await mkdtemp(join(tmpdir(), "opendirector-arabic-rtl-"));
const mediaPath = join(evidence, "red.mp4");
execFileSync(
  executable("ffmpeg"),
  [
    "-v",
    "error",
    "-y",
    "-f",
    "lavfi",
    "-i",
    "color=red:s=128x96:r=20",
    "-t",
    "2",
    "-threads",
    "1",
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    mediaPath,
  ],
  { maxBuffer: 20 * 1024 * 1024 },
);
const media = {
  id: "red",
  kind: "video",
  title: "red",
  src: "data:video/mp4;base64," + (await readFile(mediaPath)).toString("base64"),
  mimeType: "video/mp4",
  durationSeconds: 2,
  width: 128,
  height: 96,
};
const timelineInput = {
  itemId,
  title: "Arabic RTL timeline",
  position: { x: 150, y: 150 },
  document: {
    id: editorId,
    projectId,
    kind: "timeline",
    data: {
      fps: 20,
      width: 128,
      height: 96,
      tracks: [
        {
          id: "visual",
          kind: "visual",
          title: "Visual",
          muted: false,
          clips: Array.from({ length: 30 }, (_, index) => ({
            id: `clip-${index}`,
            resource: media,
            inPoint: 0,
            outPoint: 2,
            speed: 1,
            volume: 1,
            muted: false,
          })),
        },
      ],
    },
  },
};
const createdTimeline = JSON.parse(
  execFileSync(
    pythonExecutable(),
    [
      "-m",
      "opendirector.cli",
      "--url",
      api,
      "--project",
      projectId,
      "--session",
      seedSession,
      "timeline",
      "create",
      "--file",
      "-",
    ],
    {
      input: JSON.stringify({ payload: timelineInput }),
      encoding: "utf8",
      env: {
        ...process.env,
        PYTHONPATH: sourcePythonPath(),
        OPENDIRECTOR_AGENT_SOCKET: "",
        OPENDIRECTOR_AGENT_HOST: "",
      },
      timeout: 30000,
      windowsHide: true,
    },
  ),
);
assert.equal(createdTimeline.status, "applied");
const released = await fetch(`${api}/api/creation/sessions/${seedSession}`, {
  method: "DELETE",
  headers: { "X-OpenDirector-Request": "1" },
});
assert.ok(released.ok, await released.text());

const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "ar-EG" });
  // Cold start: the stored Arabic preference must apply before first paint,
  // and the first-run model setup welcome must not cover the canvas.
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.locale.v1", "ar-EG");
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  });
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page
    .getByText("محفوظ على هذا الجهاز", { exact: true })
    .waitFor({ timeout: 15000 });
  assert.equal(await page.locator("html").getAttribute("lang"), "ar-EG");
  assert.equal(await page.locator("html").getAttribute("dir"), "rtl");

  // Open the long timeline and exercise scroll + pointer zoom under RTL.
  const item = page.locator(`.react-flow__node[data-id="${itemId}"]`);
  await item.getByRole("button", { name: "فتح الخط الزمني", exact: true }).click();
  const dialog = page.locator(".cw-timeline-dialog");
  await dialog.waitFor({ timeout: 15000 });
  await dialog.locator(".cw-timeline-clip").first().waitFor();
  const viewport = dialog.locator(".cw-timeline-scroll");
  assert.equal(
    await viewport.getAttribute("dir"),
    "ltr",
    "the timeline time axis stays LTR inside the RTL page",
  );
  const box = await viewport.boundingBox();
  assert.ok(box);
  const scrolled = await viewport.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
    return {
      scrollLeft: element.scrollLeft,
      scrollWidth: element.scrollWidth,
      clientWidth: element.clientWidth,
    };
  });
  assert.ok(
    scrolled.scrollWidth > scrolled.clientWidth,
    "the 60s timeline overflows the viewport",
  );
  assert.ok(scrolled.scrollLeft > 0, "the timeline scrolls far right");
  // Anchor on a clip near the middle of the viewport, zoom with Ctrl+wheel,
  // and require the same clip to stay under the pointer.
  const anchor = await viewport.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + 40;
    const clip = document
      .elementsFromPoint(x, y)
      .find((node) => node.classList?.contains("cw-timeline-clip"));
    if (!clip) return null;
    const clipRect = clip.getBoundingClientRect();
    return {
      x: clipRect.left + clipRect.width / 2,
      y,
      center: clipRect.left + clipRect.width / 2,
      index: [...element.querySelectorAll(".cw-timeline-clip")].indexOf(clip),
    };
  });
  assert.ok(anchor, "a clip sits under the viewport center after scrolling");
  await page.mouse.move(anchor.x, anchor.y);
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -800);
  await page.keyboard.up("Control");
  await page.waitForTimeout(300);
  const after = await viewport.evaluate((element, index) => {
    const clip = element.querySelectorAll(".cw-timeline-clip")[index];
    const clipRect = clip.getBoundingClientRect();
    return {
      center: clipRect.left + clipRect.width / 2,
      scrollWidth: element.scrollWidth,
      scrollLeft: element.scrollLeft,
    };
  }, anchor.index);
  assert.notEqual(
    after.scrollWidth,
    scrolled.scrollWidth,
    "Ctrl+wheel zoom changes the timeline scale",
  );
  assert.ok(after.scrollLeft >= 0, "scrollLeft never goes negative");
  assert.ok(
    Math.abs(after.center - anchor.center) <= 3,
    `pointer zoom keeps the anchor clip in place (${anchor.center} -> ${after.center})`,
  );
  await dialog.getByRole("button", { name: "إغلاق", exact: true }).click().catch(async () => {
    await page.keyboard.press("Escape");
  });
  await dialog.waitFor({ state: "hidden" });

  // Switching away and back persists through reloads (reopen).
  await page.evaluate(() =>
    localStorage.setItem("opendirector.locale.v1", "en-US"),
  );
  await page.reload();
  await page
    .getByText("Saved on this device", { exact: true })
    .waitFor({ timeout: 15000 });
  assert.equal(await page.locator("html").getAttribute("lang"), "en-US");
  assert.equal(await page.locator("html").getAttribute("dir"), "ltr");
  await page.evaluate(() =>
    localStorage.setItem("opendirector.locale.v1", "zh-CN"),
  );
  await page.reload();
  await page
    .getByText("已保存到本机", { exact: true })
    .waitFor({ timeout: 15000 });
  assert.equal(await page.locator("html").getAttribute("lang"), "zh-CN");
  await page.evaluate(() =>
    localStorage.setItem("opendirector.locale.v1", "ar-EG"),
  );
  await page.reload();
  await page
    .getByText("محفوظ على هذا الجهاز", { exact: true })
    .waitFor({ timeout: 15000 });
  assert.equal(await page.locator("html").getAttribute("lang"), "ar-EG");
  assert.equal(await page.locator("html").getAttribute("dir"), "rtl");
  console.log("Arabic RTL browser checks passed");
} finally {
  await browser.close();
}
