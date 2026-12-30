import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";

const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);

export const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
export const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
export const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};

export async function call(path, body, extra = {}, label) {
  const response = await fetch(api + path, {
    headers: { ...headers, ...extra },
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  const prefix = label === undefined ? "" : `${label}: `;
  assert.ok(response.ok, `${prefix}${response.status}: ${await response.clone().text()}`);
  return response.json();
}

export async function createStageProject(name) {
  assert.equal((await call("/api/creation-test-health")).isolated, true);
  const projectId = crypto.randomUUID();
  const path = `/api/creation/projects/${projectId}`;
  await call(`${path}/commands`, {
    commandId: crypto.randomUUID(),
    projectId,
    type: "project.create",
    payload: { name: `${name} ${projectId.slice(0, 8)}` },
  });
  return { projectId, state: () => call(path) };
}

export function launchStageBrowser() {
  return chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM_PATH
      ? { executablePath: process.env.CHROMIUM_PATH }
      : {}),
    args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
  });
}

export function pollStageState(state, { page, includeSnapshot = true } = {}) {
  return async (predicate, label) => {
    const deadline = Date.now() + 20_000;
    let snapshot;
    while (Date.now() < deadline) {
      snapshot = await state();
      if (predicate(snapshot)) return snapshot;
      if (page) await page.waitForTimeout(100);
      else await sleep(100);
    }
    const detail = includeSnapshot ? `; snapshot: ${JSON.stringify(snapshot)}` : "";
    throw new Error(`Timeout: ${label}${detail}`);
  };
}

export function buttonNamed(root, name) {
  return root.getByRole("button", { name, exact: true });
}

const commonLabels = {
  saved: ["Saved on this device", "已保存到本机"],
  addStage: ["Add Director Stage", "添加导演台"],
  apply: ["Apply edits", "应用编辑"],
  playhead: ["Stage playhead", "舞台播放位置"],
  previewMode: ["Preview mode", "预演模式"],
  dynamicPreview: ["Dynamic", "动态"],
  positionX: ["Position X", "位置 X"],
  recordKeyframe: ["Record a keyframe here", "在此记录关键帧"],
  undo: ["Undo", "撤销"],
  redo: ["Redo", "重做"],
  openStage: ["Open Director Stage", "打开导演台"],
  keyLight: ["Key light", "主光"],
  positionY: ["Position Y", "位置 Y"],
  positionZ: ["Position Z", "位置 Z"],
  helpTitle: ["Director console controls", "导演台操作"],
  closeHelp: ["Close help", "关闭帮助"],
  charactersTab: ["Characters", "角色"],
  addCamera: ["Add camera", "添加机位"],
  position: ["Position", "位置"],
  frontMedium: ["Front medium", "正面中景"],
  editCamera: ["Edit camera", "编辑机位"],
  previewSource: ["Director preview source", "导演预览来源"],
  cameras: ["Cameras", "机位"],
  dynamic: ["Dynamic", "动态"],
};

export function stageLabels(locale, labels) {
  const language = locale === "zh-CN" ? 1 : 0;
  return Object.fromEntries(
    Object.entries({ ...commonLabels, ...labels }).map(([key, pair]) => [key, pair[language]]),
  );
}

export function countStagePixels(page, screenshot, center, radius, mode) {
  return page.evaluate(
    ({ dataUrl, center, radius, mode }) =>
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
          const bright = mode === "bright";
          const stride = bright ? 1 : 2;
          let count = 0;
          for (
            let py = Math.max(0, Math.floor(y - r));
            py < Math.min(canvas.height, Math.ceil(y + r));
            py += stride
          ) {
            for (
              let px = Math.max(0, Math.floor(x - r));
              px < Math.min(canvas.width, Math.ceil(x + r));
              px += stride
            ) {
              const offset = (py * canvas.width + px) * 4;
              const red = pixels[offset];
              const green = pixels[offset + 1];
              const blue = pixels[offset + 2];
              const matches = bright
                ? Math.max(red, green, blue) > 160
                : (red > 180 && green < 80 && blue < 80) ||
                  (green > 180 && red < 80 && blue < 80) ||
                  (blue > 180 && red < 80 && green < 100);
              if (matches) count++;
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
      mode,
    },
  );
}

export const stageDoc = snapshot => snapshot.editorDocuments.find(doc => doc.kind === "director");

export async function runStageJourney(name, exercise) {
  const { projectId, state } = await createStageProject(name);
  const browser = await launchStageBrowser();
  const page = await browser.newPage({ locale: "en-US", viewport: { width: 1700, height: 1100 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.setDefaultTimeout(20000);
  try {
    await page.addInitScript(() => {
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.locale.v1", "en-US");
    });
    await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
    await page.getByText("Saved on this device", { exact: true }).waitFor();
    await buttonNamed(page, "Add Director Stage").click();
    await buttonNamed(page, "Apply edits").waitFor();
    const until = pollStageState(state, { page });
    const created = await until(stageDoc, "created director document");
    const itemId = created.canvasItems.find(item => item.kind === "external").id;
    await exercise({ page, projectId, itemId, state, until });
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ passed: true, name, projectId, itemId }));
  } catch (error) {
    console.error((await page.locator("body").innerText()).slice(-2500));
    throw error;
  } finally {
    await browser.close();
  }
}
