/** Director Stage acceptance for Storyboard creation, presentation and preview.
 *
 * Runs only against an isolated creation server with real project storage and model
 * stubs (no real model is called). One project is created through the isolated API.
 * It covers the camera chooser above `+`, the add through the shared
 * `director.storyboard.append` command, block selection, the playhead, undo and redo,
 * save and reopen, and the same inputs through the HTTP command endpoint. Preview
 * checks compare rendered frames and exercise thumbnail refresh and narrow blocks.
 * A drag to another place is followed with real pointer gestures: the cursors, the one
 * block that is carried, everything that stays still meanwhile, the line that says where
 * the block would be let in, at the end of the Storyboard when it would be last, what
 * each way of ending the drag leaves, where the playhead goes once the block is let go,
 * and what a save the server refuses puts back.
 * DIRECTOR_STAGE_LOCALE reruns the flow in another UI language (default en-US). */
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { makePanelGlb, makePng, probeMp4 } from "./director_stage_fixture.mjs";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);

const verifyMp4 = process.argv.includes("--verify-mp4");
const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
/** Where the Director Stage window is written as PNGs for a visual check, when a
 * directory is named for it. Nothing is written without it. */
const screenshotDir = process.env.DIRECTOR_STAGE_STORYBOARD_SCREENSHOT_DIR;
const L = {
  "en-US": {
    saved: "Saved on this device",
    addStage: "Add Director Stage",
    apply: "Apply edits",
    closeEditor: "Close editor",
    collapseAssistant: "Collapse AI chat",
    discardClose: "Discard and close",
    timeline: "Director Stage timeline tracks",
    previewMode: "Preview mode",
    dynamicPreview: "Dynamic",
    playhead: "Stage playhead",
    stageDuration: "Stage duration",
    durationClamped: "Requested 3 s. Applied 5 s to keep all Storyboard blocks.",
    cameraName: "Camera name",
    defaultCamera: "Camera 1",
    secondCamera: "Camera 2",
    renamedCamera: "Wide",
    camerasTab: "Cameras",
    presetFrontMedium: "Front medium",
    charactersTab: "Characters",
    helpTitle: "Director console controls",
    closeHelp: "Close help",
    openStage: "Open Director Stage",
    undo: "Undo",
    redo: "Redo",
    storyboardAdd: "Add camera to Storyboard",
    storyboardChooser: "Choose a camera for the Storyboard",
    storyboardSearch: "Search cameras",
    storyboardSearchEmpty: "No camera matches this search.",
    storyboardAdding: "Adding a Storyboard block…",
    storyboardEditing: "Editing the Storyboard…",
    storyboardBlock: "Storyboard block {name} from {start} to {end} seconds",
    reasonExhausted:
      "No main-timeline time remains for another Storyboard block.",
    reasonLeadingGap:
      "The Storyboard must start at 0; the first block cannot begin later.",
    reasonInternalGap:
      "Storyboard blocks cannot leave gaps; start each block where the previous one ends.",
    revisionConflict:
      "This item changed since it was loaded. Reload it and try again.",
    // The preview source.
    previewSource: "Director preview source",
    previewStoryboard: "Storyboard",
    storyboardEmpty: "Add a Storyboard block first.",
    editCamera: "Edit camera",
    renamedAway: "Reverse",
    onMarker: "On marker",
    away: "Away",
    position: "Position",
    recordKeyframe: "Record a keyframe here",
    pause: "Pause",
    renderMp4: "Render preview MP4",
    exportSourceLabel: "Camera source",
    exportSourceStoryboard: "Storyboard",
    exportVideo: "Export video",
    exportFps: "Frame rate",
    exportConfirm: "Export",
    exportNote: "Uses hard cuts and ends at the last Storyboard block.",
    downloadMp4: "Download preview MP4",
    publishMp4: "Add preview video to canvas",
    exportCancel: "Cancel",
    splitPreview: "Live preview {name}",
    splitExit: "Exit split view",
    viewfinder: "Viewfinder",
    viewfinderFov: "Viewfinder FOV",
    cameraPreview: "Camera preview",
    deleteCamera: "Delete current camera",
    deleteBlock: "Delete Storyboard block",
    playAction: "Play motion and keyframes",
    shotMaterials: "Shot materials",
    closeDrawer: "Collapse shot materials",
    cameraShort: "Camera",
    target: "Target",
    focal: "Focal length",
    screenshot: "Capture camera still",
    deleteSelectedStills: "Delete selected",
    stillEmpty: "No shot materials yet; captures land here automatically.",
    // What a load puts into the scene.
    objectsTab: "Objects",
    backgroundTab: "Background",
    onModel: "On the model",
    backgroundAdd: "Add background",
    backgroundAsset: "Background image",
    backgroundImported: "Added background “{name}”",
    backgroundUnavailable:
      "Background image unavailable; using the background color fallback.",
    modelLoadFailed:
      "Could not load “{name}”. The file may be corrupt or reference external resources.",
  },
  "zh-CN": {
    saved: "已保存到本机",
    addStage: "添加导演台",
    apply: "应用编辑",
    closeEditor: "关闭编辑器",
    collapseAssistant: "收起 AI 对话",
    discardClose: "直接关闭",
    timeline: "导演舞台时间线轨道",
    previewMode: "预演模式",
    dynamicPreview: "动态",
    playhead: "舞台播放位置",
    stageDuration: "舞台总时长",
    durationClamped: "请求时长 3 秒。为保留全部分镜块，实际应用 5 秒。",
    cameraName: "机位名称",
    defaultCamera: "摄像机 1",
    secondCamera: "摄像机 2",
    renamedCamera: "广角",
    camerasTab: "机位",
    presetFrontMedium: "正面中景",
    charactersTab: "角色",
    helpTitle: "导演台操作",
    closeHelp: "关闭帮助",
    openStage: "打开导演台",
    undo: "撤销",
    redo: "重做",
    storyboardAdd: "向分镜添加机位",
    storyboardChooser: "选择要添加到分镜的机位",
    storyboardSearch: "搜索机位",
    storyboardSearchEmpty: "没有匹配的机位。",
    storyboardAdding: "正在添加分镜块…",
    storyboardEditing: "正在编辑分镜…",
    storyboardBlock: "分镜块 {name}，{start} 秒到 {end} 秒",
    reasonExhausted: "主时间轴已没有可用时长，无法再添加分镜块。",
    reasonLeadingGap: "分镜必须从 0 秒开始，第一个分镜块之前不能留空。",
    reasonInternalGap: "分镜块之间不能留有空隙，请让每个分镜块从前一个分镜块结束的位置开始。",
    // The backend raises this conflict with an English sentence as its Chinese copy
    // (validate_command); the journey asserts what the page shows today.
    revisionConflict: "Object changed; reread before modifying",
    // The preview source.
    previewSource: "导演预览来源",
    previewStoryboard: "分镜",
    storyboardEmpty: "请先添加分镜块。",
    editCamera: "编辑机位",
    renamedAway: "反打",
    onMarker: "看向标记",
    away: "看向别处",
    position: "位置",
    recordKeyframe: "在此记录关键帧",
    pause: "暂停",
    renderMp4: "合成预演 MP4",
    exportSourceLabel: "机位来源",
    exportSourceStoryboard: "分镜编排",
    exportVideo: "导出视频",
    exportFps: "帧率",
    exportConfirm: "导出",
    exportNote: "按分镜块硬切，导出到最后一个分镜块结束。",
    downloadMp4: "下载预演 MP4",
    publishMp4: "将预演视频加入画布",
    exportCancel: "取消",
    splitPreview: "实时预览 {name}",
    splitExit: "退出分屏",
    viewfinder: "取景器",
    viewfinderFov: "取景器 FOV",
    cameraPreview: "机位预览",
    deleteCamera: "删除当前机位",
    deleteBlock: "删除分镜块",
    playAction: "播放动作与关键帧",
    shotMaterials: "镜头素材",
    closeDrawer: "收起镜头素材",
    cameraShort: "机位",
    target: "目标",
    focal: "焦距",
    screenshot: "捕获镜头定格",
    deleteSelectedStills: "删除选中照片",
    stillEmpty: "暂无镜头素材，拍摄后自动入库。",
    // 加载给场景带来的内容。
    objectsTab: "物体",
    backgroundTab: "背景",
    onModel: "看向模型",
    backgroundAdd: "添加背景",
    backgroundAsset: "背景图片",
    backgroundImported: "已添加背景「{name}」",
    backgroundUnavailable: "背景图片不可用，已回退到背景颜色。",
    modelLoadFailed: "无法加载「{name}」。文件可能损坏，或引用了外部资源。",
  },
}[locale];
assert.ok(L, `Unsupported DIRECTOR_STAGE_LOCALE: ${locale}`);

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};

/** Fill a catalog sentence's `{name}` placeholders. */
const text = (template, values) =>
  template.replace(/\{(\w+)\}/g, (_, key) => values[key]);

async function call(path, body, extraHeaders) {
  const response = await fetch(api + path, {
    headers: { ...headers, ...extraHeaders },
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(
    response.ok,
    `${path}: ${response.status}: ${await response.clone().text()}`,
  );
  return response.json();
}

assert.equal((await call("/api/creation-test-health")).isolated, true);

const projectId = crypto.randomUUID();
await call(`/api/creation/projects/${projectId}/commands`, {
  commandId: crypto.randomUUID(),
  projectId,
  type: "project.create",
  payload: { name: `Director Stage storyboard ${projectId.slice(0, 8)}` },
});

const state = () => call(`/api/creation/projects/${projectId}`);

/** Send one command the way an external caller does; a rejection is a result, not a failure. */
async function send(type, payload, expectedVersions) {
  const response = await fetch(
    `${api}/api/creation/projects/${projectId}/commands`,
    {
      method: "POST",
      headers: {
        ...headers,
        ...(browserSession ? { "X-OpenDirector-Session": browserSession } : {}),
      },
      body: JSON.stringify({
        commandId: crypto.randomUUID(),
        projectId,
        type,
        payload,
        ...(expectedVersions ? { expectedVersions } : {}),
      }),
    },
  );
  assert.ok(
    response.ok,
    `${type}: ${response.status}: ${await response.clone().text()}`,
  );
  return response.json();
}

const agentTool = (tool, input) =>
  call(
    "/api/creation-test-agent-storyboard",
    { projectId, tool, input },
    { "X-OpenDirector-Session": browserSession },
  );
const agentCommand = (type, payload, expectedVersions) =>
  agentTool("execute_command", { type, payload, expectedVersions });

const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
const page = await browser.newPage({
  locale,
  viewport: { width: 1700, height: 1100 },
});
await page.addInitScript((value) => {
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  localStorage.setItem("opendirector.locale.v1", value);
}, locale);
/** Work that asks for idle time can be held back, so a step can see a block wait for
 * its thumbnail before the picture is made. A held callback runs when it is let in.
 * With nothing held, every call reaches the browser as it was. */
await page.addInitScript(() => {
  const request = window.requestIdleCallback?.bind(window);
  const cancel = window.cancelIdleCallback?.bind(window);
  const held = [];
  window.__storyboardHoldIdle = false;
  window.requestIdleCallback = (callback, options) => {
    if (!window.__storyboardHoldIdle)
      return request
        ? request(callback, options)
        : window.setTimeout(callback, 0);
    const at = held.length;
    held.push(() =>
      (request ?? ((task) => window.setTimeout(task, 0)))(callback, options),
    );
    // Negative, so a held callback is never mistaken for the browser's own.
    return -at - 1;
  };
  window.cancelIdleCallback = (id) => {
    if (id >= 0) cancel?.(id);
    else held[-id - 1] = null;
  };
  window.__storyboardReleaseIdle = () => {
    // Let in what was held, and hold nothing more: work that follows asks on its own.
    window.__storyboardHoldIdle = false;
    for (const run of held.splice(0)) run?.();
  };
});
/** An imported model's bytes reach the open editor as a `blob:` URL, which no network
 * hold can reach: the document's projection has already fetched them. While
 * `__storyboardHoldModel` is set, a read of a `blob:` URL waits until
 * `__storyboardReleaseModel()` is called; with `__storyboardFailModel` set first, the
 * read fails instead. With nothing held, every call reaches the browser as it was. */
await page.addInitScript(() => {
  const read = window.fetch;
  const held = [];
  window.__storyboardHoldModel = false;
  window.__storyboardFailModel = false;
  window.__storyboardModelReads = 0;
  window.fetch = (input, init) => {
    const url = typeof input === "string" ? input : input.url;
    if (!window.__storyboardHoldModel || !url.startsWith("blob:"))
      return read(input, init);
    window.__storyboardModelReads += 1;
    return new Promise((resolve, reject) => {
      held.push(() =>
        window.__storyboardFailModel
          ? reject(new TypeError("Failed to fetch"))
          : resolve(read(input, init)),
      );
    });
  };
  window.__storyboardReleaseModel = () => {
    window.__storyboardHoldModel = false;
    for (const go of held.splice(0)) go();
  };
});
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
/** The session the page holds the project with. A command sent while the page is
 * open must name that same session: a project is open in one session at a time. */
let browserSession;
page.on("request", (request) => {
  browserSession = request.headers()["x-opendirector-session"] ?? browserSession;
});

const until = async (predicate, label) => {
  const deadline = Date.now() + 20000;
  let snapshot;
  while (Date.now() < deadline) {
    snapshot = await state();
    if (predicate(snapshot)) return snapshot;
    await page.waitForTimeout(100);
  }
  const stored = snapshot.editorDocuments
    .filter((document) => document.kind === "director")
    .map((document) => storedBlocks(document));
  throw new Error(`Timeout: ${label}; stored Storyboards: ${JSON.stringify(stored)}`);
};

/** The Director Stage bound to one canvas item: the item and its stored document. */
const director = (snapshot, itemId) => {
  const item = snapshot.canvasItems.find(
    (candidate) =>
      candidate.id === itemId ||
      (itemId === undefined &&
        candidate.visible &&
        candidate.kind === "external"),
  );
  const document = item
    ? snapshot.editorDocuments.find(
        (candidate) => candidate.id === item.binding?.objectRef?.id,
      )
    : undefined;
  return { item, document };
};

/** (camera, start, duration) per block: what a reader of the stored Storyboard sees. */
const storedBlocks = (document) =>
  (document.data.shots ?? []).map((shot) => [
    shot.cameraId,
    shot.start,
    shot.duration,
  ]);
const storedIds = (document) => (document.data.shots ?? []).map((shot) => shot.id);
/** The view every stage opens with. The viewport camera is the director's own and
 * never a stage camera, so a point of the stage is put on screen from here rather
 * than from the document. */
const DIRECTOR_VIEW = {
  eye: { x: 8, y: 6, z: 10 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};
const difference = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const cross = (a, b) => ({
  x: a.y * b.z - a.z * b.y,
  y: a.z * b.x - a.x * b.z,
  z: a.x * b.y - a.y * b.x,
});
const dot = (a, b) => a.x * b.x + a.y * b.y + a.z * b.z;
const unit = (a) => {
  const length = Math.hypot(a.x, a.y, a.z);
  return { x: a.x / length, y: a.y / length, z: a.z / length };
};
const DIRECTOR_BASIS = (() => {
  const forward = unit(difference(DIRECTOR_VIEW.target, DIRECTOR_VIEW.eye));
  const right = unit(cross(forward, { x: 0, y: 1, z: 0 }));
  return { forward, right, up: cross(right, forward) };
})();
/** Where a point of the stage lies on screen in the director view, inside the box
 * of the viewport canvas. */
const directorViewPoint = (point, box) => {
  const view = difference(point, DIRECTOR_VIEW.eye);
  const halfHeight =
    dot(view, DIRECTOR_BASIS.forward) * Math.tan((DIRECTOR_VIEW.fov * Math.PI) / 360);
  return {
    x: box.x + ((dot(view, DIRECTOR_BASIS.right) / (halfHeight * (box.width / box.height)) + 1) / 2) * box.width,
    y: box.y + ((1 - dot(view, DIRECTOR_BASIS.up) / halfHeight) / 2) * box.height,
  };
};
/** The version a command must name for a stored document. */
const version = (document) => ({
  objectType: "editor_document",
  id: document.id,
  revision: document.revision,
});
/** A stored document as a command payload: the same content without output-only fields. */
const payloadOf = (document) => {
  const { schemaVersion, ...payload } = structuredClone(document);
  return payload;
};
/** Holds back the reply to every command of one type until it is let go, so the page
 * is seen while such a command is in flight. `reached` comes true once one has
 * arrived here and waits, `release()` lets its reply go on, and `released` comes true
 * once it has. The route stays until the caller removes it. */
const holdReplies = async (type) => {
  let release, reportReached, reportReleased;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  const reached = new Promise((resolve) => {
    reportReached = resolve;
  });
  const released = new Promise((resolve) => {
    reportReleased = resolve;
  });
  await page.route("**/commands", async (route) => {
    if (route.request().postDataJSON()?.type !== type) return route.continue();
    reportReached();
    await gate;
    await route.continue();
    reportReleased();
  });
  return { reached, release, released };
};

try {
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page.getByText(L.saved, { exact: true }).waitFor();

  const addStage = page.getByRole("button", {
    name: locale === "zh-CN" ? "添加节点" : "Add node", exact: true,
  });
  await addStage.waitFor();
  await addStage.click();
  await page.getByRole("menuitem", {
    name: locale === "zh-CN" ? "导演台" : "Director Stage", exact: true,
  }).click();
  const apply = page.getByRole("button", { name: L.apply, exact: true });
  await apply.waitFor();
  const created = director(
    await until(
      (snapshot) => director(snapshot).document?.kind === "director",
      "created Director Stage",
    ),
  );
  const itemId = created.item.id;
  const documentId = created.document.id;
  assert.deepEqual(
    created.document.data.shots ?? [],
    [],
    "a new stage has an empty Storyboard",
  );
  const [firstCamera, ...rest] = created.document.data.cameras;
  assert.equal(rest.length, 0, "a new stage holds exactly the default camera");
  assert.equal(firstCamera.name, L.defaultCamera);

  // A second camera comes from a preset, the only way the interface adds one. A new
  // stage has no subject to place it on, so a character is placed first; the first
  // placement opens the console's help once. Applying the placed camera makes the
  // persisted active camera the second one, so a later block click on the first
  // camera can be told apart from a write of the active camera.
  const sceneViewport = page.locator(".cw-stage-scene");
  await page
    .locator('.cw-stage-object-grid button[data-stage-placement-kind="person"]')
    .first()
    .click();
  const stageBox = await sceneViewport.boundingBox();
  assert.ok(stageBox, "the stage viewport is visible to place a character");
  await page.mouse.click(
    stageBox.x + stageBox.width * 0.4,
    stageBox.y + stageBox.height * 0.6,
  );
  const firstHelp = page.getByRole("dialog", { name: L.helpTitle, exact: true });
  if (await firstHelp.count())
    await firstHelp
      .getByRole("button", { name: L.closeHelp, exact: true })
      .click();
  const subjectAxis = (axis) =>
    page
      .getByLabel(`${L.position} ${axis}`, { exact: true })
      .inputValue()
      .then(Number);
  await page.getByLabel(`${L.position} X`, { exact: true }).waitFor();
  const subject = {
    x: await subjectAxis("X"),
    y: await subjectAxis("Y"),
    z: await subjectAxis("Z"),
  };
  await page.getByRole("tab", { name: L.camerasTab, exact: true }).click();
  const preset = page.getByRole("button", {
    name: L.presetFrontMedium,
    exact: true,
  });
  await preset.click();
  assert.equal(
    await preset.getAttribute("aria-pressed"),
    "true",
    "the preset is armed until a subject is clicked",
  );
  // The character's body, a little above where it stands.
  const subjectPoint = directorViewPoint(
    { x: subject.x, y: subject.y + 0.9, z: subject.z },
    stageBox,
  );
  await page.mouse.click(subjectPoint.x, subjectPoint.y);
  assert.equal(
    await preset.getAttribute("aria-pressed"),
    "false",
    "the click on the character placed the camera",
  );
  await apply.click();
  await apply.waitFor({ state: "detached" });
  const withCameras = director(
    await until(
      (snapshot) => director(snapshot, itemId).document?.data.cameras.length === 2,
      "second camera persisted",
    ),
    itemId,
  );
  const secondCamera = withCameras.document.data.cameras[1];
  assert.equal(secondCamera.name, L.secondCamera);
  const activeCameraId = withCameras.document.data.activeCameraId;
  const cameraSource = withCameras.document.data.cameraSource;
  assert.equal(activeCameraId, secondCamera.id);
  assert.equal(cameraSource, "camera");

  await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
  await page.getByRole("button", { name: L.openStage, exact: true }).click();
  await apply.waitFor();
  const previewMode = page.getByRole("group", {
    name: L.previewMode,
    exact: true,
  });
  const dynamicPreview = previewMode.getByRole("button", {
    name: L.dynamicPreview,
    exact: true,
  });
  await dynamicPreview.click();
  const timeline = page.getByTestId("director-stage-timeline");
  /** With DIRECTOR_STAGE_STORYBOARD_SCREENSHOT_DIR set, writes the timeline at twice
   * its size, so a block can be looked at, as `<name>-<locale>.png`. Does nothing
   * without it. Precedent: DIRECTOR_STAGE_SCREENSHOT in director_stage_entry.mjs. */
  const shootTimeline = async (name) => {
    if (!screenshotDir) return;
    await mkdir(screenshotDir, { recursive: true });
    const box = await timeline.boundingBox();
    const session = await page.context().newCDPSession(page);
    try {
      const { data } = await session.send("Page.captureScreenshot", {
        format: "png",
        clip: {
          x: box.x,
          y: box.y - 4,
          width: box.width,
          height: Math.min(box.height, 150),
          scale: 2,
        },
        captureBeyondViewport: true,
      });
      await writeFile(
        join(screenshotDir, `${name}-${locale}.png`),
        Buffer.from(data, "base64"),
      );
    } finally {
      await session.detach();
    }
  };
  /** The whole Director Stage window, as the user sees it. */
  const shootWindow = async (name) => {
    if (!screenshotDir) return;
    await mkdir(screenshotDir, { recursive: true });
    await page.screenshot({
      path: join(screenshotDir, `${name}-${locale}.png`),
    });
  };
  /** The pixels of a screenshot of a box: rows of [red, green, blue]. */
  const pixels = async (clip) => {
    const png = await page.screenshot({ clip });
    return page.evaluate(async (base64) => {
      const image = new Image();
      image.src = `data:image/png;base64,${base64}`;
      await image.decode();
      const canvas = document.createElement("canvas");
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      const context = canvas.getContext("2d");
      context.drawImage(image, 0, 0);
      const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
      return Array.from({ length: canvas.height }, (_, y) =>
        Array.from({ length: canvas.width }, (_, x) => {
          const offset = (y * canvas.width + x) * 4;
          return [data[offset], data[offset + 1], data[offset + 2]];
        }),
      );
    }, png.toString("base64"));
  };
  await timeline.waitFor();
  assert.equal(await timeline.getAttribute("aria-label"), L.timeline);

  const shotsRow = timeline.locator(
    '.cw-stage-track-row[data-track-kind="shots"]',
  );
  const add = shotsRow.getByRole("button", { name: L.storyboardAdd, exact: true });
  const chooser = page.getByRole("dialog", {
    name: L.storyboardChooser,
    exact: true,
  });
  const search = chooser.getByLabel(L.storyboardSearch, { exact: true });
  const options = chooser.getByRole("button");
  const blocks = shotsRow.getByTestId("director-stage-storyboard-block");
  const playhead = () =>
    page.getByRole("slider", { name: L.playhead, exact: true }).inputValue();
  const inspectorCamera = () =>
    page.getByLabel(L.cameraName, { exact: true }).inputValue();
  const durationInput = page.getByLabel(L.stageDuration, { exact: true });
  const deleteCamera = page.getByRole("button", { name: L.deleteCamera, exact: true });
  const deleteBlock = shotsRow.getByTestId("director-stage-storyboard-delete-block");
  /** The line that says where a carried block would be let in. */
  const markers = shotsRow.getByTestId("director-stage-storyboard-insert-marker");
  /** What the timeline shows for each Storyboard block. */
  const blockStates = () =>
    blocks.evaluateAll((elements) =>
      elements.map((element) => ({
        id: element.dataset.blockId,
        name: element.textContent,
        selected: element.getAttribute("aria-pressed"),
        label: element.getAttribute("aria-label"),
      })),
    );
  const resizeHandle = (index, edge) =>
    blocks.nth(index)
      .getByTestId("director-stage-storyboard-resize-handle")
      .and(page.locator(`[data-edge="${edge}"]`));
  const center = async (locator) => {
    await locator.waitFor();
    const box = await locator.boundingBox();
    assert.ok(box, "the gesture target is visible");
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };
  /** The surface that holds the blocks and, during a gesture, the pointer. */
  const surface = shotsRow.locator(".cw-stage-storyboard-blocks");
  /** The cursor of an element, as the pointer sees it over that element. */
  const cursorOf = (locator) =>
    locator.evaluate((element) => getComputedStyle(element).cursor);
  /** The cursor the pointer shows over the page at one point. */
  const cursorShownAt = (x, y) =>
    page.evaluate(
      ([x, y]) => getComputedStyle(document.elementFromPoint(x, y)).cursor,
      [x, y],
    );
  /** The pointer travels to one point in small steps, then a frame is allowed to
   * answer it. */
  const moveInFrames = async (x, y) => {
    await page.mouse.move(x, y, { steps: 4 });
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(resolve)));
  };
  const openChooser = async () => {
    await add.click();
    await chooser.waitFor();
  };
  const assertChooserClosed = async (how) => {
    await chooser.waitFor({ state: "detached" });
    assert.equal(await add.getAttribute("aria-expanded"), "false", how);
    await apply.waitFor();
  };

  // The chooser opens above `+`, left edges aligned, with a small vertical gap.
  assert.equal(await add.isEnabled(), true);
  assert.equal(await blocks.count(), 0);
  await openChooser();
  assert.equal(await add.getAttribute("aria-expanded"), "true");
  const addBox = await add.boundingBox();
  const chooserBox = await chooser.boundingBox();
  assert.ok(addBox && chooserBox);
  assert.ok(
    Math.abs(chooserBox.x - addBox.x) <= 1,
    `left edges aligned: chooser ${chooserBox.x}, + ${addBox.x}`,
  );
  const gap = addBox.y - (chooserBox.y + chooserBox.height);
  assert.ok(gap >= 1 && gap <= 12, `a small vertical gap above +: ${gap}`);
  // Nothing clips or covers it: the chooser itself is what the pointer would hit.
  assert.equal(
    await chooser.evaluate((element) => {
      const bounds = element.getBoundingClientRect();
      return [
        [bounds.left + 2, bounds.top + 2],
        [bounds.left + bounds.width - 2, bounds.top + 2],
        [bounds.left + 2, bounds.bottom - 2],
        [bounds.left + bounds.width / 2, bounds.top + bounds.height / 2],
      ].every(([x, y]) => element.contains(document.elementFromPoint(x, y)));
    }),
    true,
    "the chooser is neither clipped nor covered",
  );
  // Every existing camera, the default one first.
  assert.deepEqual(await options.allTextContents(), [
    L.defaultCamera,
    L.secondCamera,
  ]);

  // Name search narrows the list and says when nothing matches.
  await search.fill("2");
  assert.deepEqual(await options.allTextContents(), [L.secondCamera]);
  await search.fill("no-such-camera");
  assert.equal(await options.count(), 0);
  await chooser.getByText(L.storyboardSearchEmpty, { exact: true }).waitFor();
  await search.fill("");
  assert.deepEqual(await options.allTextContents(), [
    L.defaultCamera,
    L.secondCamera,
  ]);

  // Escape closes the chooser and leaves the editor open.
  await search.press("Escape");
  await assertChooserClosed("Escape");

  // A pointer-down outside closes it.
  await openChooser();
  await page.mouse.click(700, 420);
  await assertChooserClosed("outside pointer-down");

  // Pressing `+` again closes it; it still opens afterwards.
  await openChooser();
  await add.click();
  await assertChooserClosed("`+` pressed again");
  await openChooser();
  await add.click();
  await assertChooserClosed("`+` pressed again");

  const playheadSlider = page.getByRole("slider", {
    name: L.playhead,
    exact: true,
  });
  /** Wait until the project holds `count` Storyboard blocks and return the document. */
  const persisted = async (count, label) =>
    director(
      await until(
        (snapshot) =>
          (director(snapshot, itemId).document?.data.shots ?? []).length === count,
        label,
      ),
      itemId,
    ).document;
  /** The persisted document, once the timeline also shows the blocks. */
  const stored = async (count, label) => {
    const document = await persisted(count, label);
    await blocks.nth(count - 1).waitFor();
    return document;
  };

  // First add. The chosen camera becomes a block through the shared command while
  // the editor stays open and "Apply edits" is never pressed. The block is selected,
  // the playhead jumps to its start, its camera is the selected camera, and neither
  // the persisted active camera nor the preview source is written.
  await playheadSlider.fill("1.5");
  assert.equal(await playhead(), "1.5");
  const beforeFirst = director(await state(), itemId).document;
  await openChooser();
  await chooser.getByRole("button", { name: L.defaultCamera, exact: true }).click();
  const first = await stored(1, "first Storyboard block persisted");
  assert.deepEqual(
    storedBlocks(first),
    [[firstCamera.id, 0, 2]],
    "a new block lasts two seconds",
  );
  assert.ok(
    first.revision > beforeFirst.revision,
    "the document moved to a new revision",
  );
  assert.deepEqual(await blockStates(), [
    {
      id: storedIds(first)[0],
      name: L.defaultCamera,
      selected: "true",
      label: text(L.storyboardBlock, {
        name: L.defaultCamera,
        start: "0.00",
        end: "2.00",
      }),
    },
  ]);
  assert.equal(
    await playhead(),
    "0",
    "the playhead moves to the new block's start",
  );
  assert.equal(await inspectorCamera(), L.defaultCamera);
  assert.equal(first.data.activeCameraId, activeCameraId);
  assert.equal(
    first.data.cameraSource,
    cameraSource,
    "the add does not write the active camera or the preview source",
  );

  // The same camera again is another block with its own identity, not a longer one.
  // The append's reply is held back once to see the state while the command is in
  // flight: `+` is disabled, names why, and a press opens no chooser.
  const appendReply = await holdReplies("director.storyboard.append");
  await openChooser();
  await chooser
    .getByRole("button", { name: L.defaultCamera, exact: true })
    .click();
  await appendReply.reached;
  await page.waitForFunction(
    () =>
      document.querySelector(".cw-stage-storyboard-add")?.disabled === true,
  );
  assert.equal(await add.getAttribute("title"), L.storyboardAdding);
  // While that command is in flight the track cannot be edited. Its blocks still
  // select, and say so with the ordinary pointer rather than a grab.
  const heldBlock = await center(blocks.nth(0));
  await page.mouse.move(heldBlock.x, heldBlock.y);
  assert.equal(
    await cursorShownAt(heldBlock.x, heldBlock.y),
    "pointer",
    "a block that cannot be edited keeps the pointer",
  );
  const busyBox = await add.boundingBox();
  await page.mouse.click(
    busyBox.x + busyBox.width / 2,
    busyBox.y + busyBox.height / 2,
  );
  assert.equal(await chooser.count(), 0, "no second command starts");
  appendReply.release();
  await appendReply.released;
  await page.unroute("**/commands");
  const second = await stored(2, "second Storyboard block persisted");
  assert.equal(await add.isEnabled(), true, "`+` is usable again once the command landed");
  const [firstId, secondId] = storedIds(second);
  assert.notEqual(secondId, firstId);
  assert.deepEqual(
    storedBlocks(second),
    [
      [firstCamera.id, 0, 2],
      [firstCamera.id, 2, 2],
    ],
  );
  assert.deepEqual(
    (await blockStates()).map((block) => [block.name, block.selected]),
    [
      [L.defaultCamera, "false"],
      [L.defaultCamera, "true"],
    ],
    "the new block is the selected one",
  );
  assert.equal(await playhead(), "2");
  assert.equal(await inspectorCamera(), L.defaultCamera);
  assert.equal(second.data.activeCameraId, activeCameraId);
  assert.equal(second.data.cameraSource, cameraSource);

  // An ordinary click selects the block and its camera only: the playhead keeps its
  // time, nothing is written, and the persisted active camera stays the second one.
  await playheadSlider.fill("1");
  await blocks.nth(0).click();
  assert.deepEqual(
    (await blockStates()).map((block) => block.selected),
    ["true", "false"],
  );
  assert.equal(await inspectorCamera(), L.defaultCamera);
  assert.equal(
    await playhead(),
    "1",
    "an ordinary click does not move the playhead",
  );
  const afterClick = director(await state(), itemId).document;
  assert.equal(
    afterClick.revision,
    second.revision,
    "an ordinary click writes nothing",
  );
  assert.equal(afterClick.data.activeCameraId, activeCameraId);
  assert.equal(afterClick.data.cameraSource, cameraSource);

  // The body of an editable block is where a drag to another place begins, and says so
  // with an open hand. A handle beside a boundary resizes, and keeps its own cursor.
  const bodyPoint = await center(blocks.nth(0));
  await page.mouse.move(bodyPoint.x, bodyPoint.y);
  assert.equal(
    await cursorShownAt(bodyPoint.x, bodyPoint.y),
    "grab",
    "the body of an editable block offers a grab",
  );
  const handlePoint = await center(resizeHandle(0, "right"));
  await page.mouse.move(handlePoint.x, handlePoint.y);
  assert.equal(
    await cursorShownAt(handlePoint.x, handlePoint.y),
    "ew-resize",
    "a boundary handle keeps its resize cursor",
  );
  // With nothing in progress, the controls that would change the Storyboard are usable.
  assert.equal(await add.isEnabled(), true);
  assert.equal(await add.getAttribute("title"), L.storyboardAdd);
  assert.equal(await durationInput.isEnabled(), true);
  assert.equal(await deleteCamera.isEnabled(), true);

  // From the press on, the pointer is a closed hand: over the block, and over the
  // surface, which owns the pointer once it moves, wherever the pointer goes.
  await page.mouse.move(bodyPoint.x, bodyPoint.y);
  await page.mouse.down();
  assert.equal(
    await cursorShownAt(bodyPoint.x, bodyPoint.y),
    "grabbing",
    "the pressed block closes the hand",
  );
  assert.equal(
    await cursorOf(surface),
    "grabbing",
    "the surface closes the hand from the press",
  );
  await moveInFrames(bodyPoint.x + 40, bodyPoint.y);
  assert.equal(
    await cursorShownAt(bodyPoint.x + 40, bodyPoint.y),
    "grabbing",
    "the hand stays closed while the pointer moves over the block",
  );
  // Away from the track, the cursor is whatever the surface says: while it holds the
  // pointer, the page's own element under the pointer is not the one the pointer shows.
  const surfaceBox = await surface.boundingBox();
  const away = { x: bodyPoint.x + 40, y: surfaceBox.y - 200 };
  await moveInFrames(away.x, away.y);
  assert.equal(await cursorOf(surface), "grabbing", "the hand stays closed outside the track");
  await moveInFrames(bodyPoint.x + 40, bodyPoint.y);
  // A drag in progress is one more thing the controls that would change the Storyboard
  // wait for, and `+` names the reason it gives while an edit is in flight.
  assert.equal(await add.isDisabled(), true, "`+` waits while a block is carried");
  assert.equal(await add.getAttribute("title"), L.storyboardEditing);
  assert.equal(
    await deleteCamera.isDisabled(),
    true,
    "deleting the camera waits while a block is carried",
  );
  assert.equal(
    await durationInput.isDisabled(),
    true,
    "the main duration waits while a block is carried",
  );
  await page.keyboard.press("Escape");
  await page.mouse.up();
  assert.equal(await add.isEnabled(), true, "`+` is back once the drag is over");
  assert.equal(await add.getAttribute("title"), L.storyboardAdd);
  assert.equal(await deleteCamera.isEnabled(), true);
  assert.equal(await durationInput.isEnabled(), true);
  await page.mouse.move(700, 420);

  // A rejection leaves the draft as it is and names the reason. While the editor is
  // open, the same document is changed through the HTTP command endpoint, as an Agent
  // would change it. The next add from the timeline carries the version the editor
  // knows and is refused as a conflict instead of overwriting that change.
  const reopenEditor = async () => {
    await page.locator(`.react-flow__node[data-id="${itemId}"]`).click();
    await page.getByRole("button", { name: L.openStage, exact: true }).click();
    await apply.waitFor();
    await dynamicPreview.click();
    await timeline.waitFor();
  };
  const beforeConflict = director(await state(), itemId).document;
  assert.equal(
    (
      await send(
        "director.apply",
        {
          document: {
            ...payloadOf(beforeConflict),
            data: { ...beforeConflict.data, duration: 8 },
          },
        },
        [version(beforeConflict)],
      )
    ).status,
    "applied",
  );
  await openChooser();
  await chooser.getByRole("button", { name: L.defaultCamera, exact: true }).click();
  await page.locator(".cw-stage-error").filter({ hasText: L.revisionConflict }).waitFor();
  assert.equal(await chooser.count(), 0, "the chooser closed on the choice");
  assert.equal(await blocks.count(), 2, "the refused add leaves the draft as it is");
  assert.equal(await add.isEnabled(), true, "`+` is usable again after the refusal");
  const afterConflict = director(await state(), itemId).document;
  assert.equal(afterConflict.data.duration, 8, "the external change stays");
  assert.deepEqual(
    storedIds(afterConflict),
    [firstId, secondId],
    "nothing was written by the refused add",
  );
  // The editor still holds the version from before that change, so it is reopened to
  // read the document again.
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });
  await reopenEditor();
  assert.equal(await blocks.count(), 2);

  // A draft with unsaved changes is committed before the add. The unsaved draft also
  // shortens the main timeline to leave one second, so the same add shows the tail
  // fill: the new block takes what is left instead of two seconds.
  // Both blocks reference the first camera, so the second camera is picked in the tree.
  await page
    .locator(".cw-stage-right-tree")
    .getByRole("button", { name: L.secondCamera, exact: true })
    .click();
  assert.equal(await inspectorCamera(), L.secondCamera);
  const cameraNameInput = page.getByLabel(L.cameraName, { exact: true });
  await cameraNameInput.fill(L.renamedCamera);
  await durationInput.fill("5");
  const unsaved = director(await state(), itemId).document;
  assert.equal(
    unsaved.data.cameras[1].name,
    L.secondCamera,
    "the draft edit is not saved yet",
  );
  assert.equal(unsaved.data.duration, 8);
  await durationInput.press("Enter");
  await until(
    (snapshot) => director(snapshot, itemId).document?.data.duration === 5,
    "requested main timeline duration persisted",
  );
  await openChooser();
  const acceptedAppend = page.waitForResponse((response) =>
    response.url().endsWith("/commands") && response.request().method() === "POST" &&
    response.request().postDataJSON().type === "director.storyboard.append");
  await chooser
    .getByRole("button", { name: L.renamedCamera, exact: true })
    .click();
  const [uiAppend] = (await (await acceptedAppend).json()).directorStoryboard ?? [];
  const third = await stored(3, "third Storyboard block persisted");
  assert.equal(
    third.data.cameras[1].name,
    L.renamedCamera,
    "the unsaved draft was committed first",
  );
  assert.equal(third.data.duration, 5);
  assert.deepEqual(
    storedBlocks(third),
    [
      [firstCamera.id, 0, 2],
      [firstCamera.id, 2, 2],
      [secondCamera.id, 4, 1],
    ],
    "with one second left the new block lasts one second",
  );
  await durationInput.fill("3");
  await durationInput.press("Enter");
  await page.getByText(L.durationClamped, { exact: true }).waitFor();
  assert.equal(await durationInput.inputValue(), "5");
  assert.deepEqual(
    director(await state(), itemId).document,
    third,
    "a no-op clamp preserves the saved edit list and animation",
  );
  const thirdId = storedIds(third)[2];
  assert.equal(third.data.activeCameraId, activeCameraId);
  assert.equal(third.data.cameraSource, cameraSource);
  assert.deepEqual(
    (await blockStates()).map((block) => [block.id, block.name, block.selected]),
    [
      [firstId, L.defaultCamera, "false"],
      [secondId, L.defaultCamera, "false"],
      [thirdId, L.renamedCamera, "true"],
    ],
  );
  assert.equal(await playhead(), "4");
  assert.equal(await inspectorCamera(), L.renamedCamera);

  // No positive time remains: `+` is disabled and names the reason where a pointer
  // can read it and where assistive technology reads it, and a press opens nothing.
  assert.equal(await add.isEnabled(), false);
  assert.equal(await add.getAttribute("title"), L.reasonExhausted);
  const reasonId = await add.getAttribute("aria-describedby");
  assert.ok(reasonId, "the disabled `+` points at its reason");
  assert.equal(
    (await page.locator(`[id="${reasonId}"]`).textContent()).trim(),
    L.reasonExhausted,
  );
  const disabledBox = await add.boundingBox();
  await page.mouse.click(
    disabledBox.x + disabledBox.width / 2,
    disabledBox.y + disabledBox.height / 2,
  );
  assert.equal(await chooser.count(), 0);

  // In the editor the add is one local history step on top of the unsaved edits: one
  // undo removes only the block and keeps those edits, one redo brings the same block back.
  const consoleRoot = page.locator(".cw-stage-console");
  const stageUndo = consoleRoot.getByRole("button", { name: L.undo, exact: true });
  const stageRedo = consoleRoot.getByRole("button", { name: L.redo, exact: true });
  await stageUndo.click();
  await blocks.nth(2).waitFor({ state: "detached" });
  assert.deepEqual(
    (await blockStates()).map((block) => block.id),
    [firstId, secondId],
    "one undo removes the added block and nothing else",
  );
  assert.equal(await durationInput.inputValue(), "5", "the undo keeps the duration edit");
  assert.equal(await inspectorCamera(), L.renamedCamera, "the undo keeps the rename");
  await stageRedo.click();
  await blocks.nth(2).waitFor();
  assert.deepEqual(
    (await blockStates()).map((block) => block.id),
    [firstId, secondId, thirdId],
    "redo restores the same block",
  );
  // The undone step removed the selected block, so its selection went with it. The
  // block that redo brings back is not selected again without the user's action, and
  // nothing else is selected in its place.
  assert.deepEqual(
    (await blockStates()).map((block) => block.selected),
    ["false", "false", "false"],
    "a block restored by redo is not selected again",
  );
  assert.equal(
    director(await state(), itemId).document.revision,
    third.revision,
    "a local undo and redo write nothing",
  );

  // The same add is one step in the project's history: undo removes exactly that
  // block and keeps the edits saved before it; redo restores identity, order and times.
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });
  const toolbarUndo = page
    .locator(".cw-undo-controls")
    .getByRole("button", { name: L.undo, exact: true });
  const toolbarRedo = page
    .locator(".cw-undo-controls")
    .getByRole("button", { name: L.redo, exact: true });
  await toolbarUndo.click();
  const undone = await persisted(2, "history undo removes the appended block");
  assert.deepEqual(storedIds(undone), [firstId, secondId]);
  assert.equal(
    undone.data.cameras[1].name,
    L.renamedCamera,
    "history undo keeps the edits saved before the add",
  );
  assert.equal(undone.data.duration, 5);
  await toolbarRedo.click();
  const redone = await persisted(3, "history redo restores the appended block");
  assert.deepEqual(storedIds(redone), [firstId, secondId, thirdId]);
  assert.deepEqual(storedBlocks(redone), storedBlocks(third));

  // Reopening shows the saved Storyboard exactly as it is stored.
  await reopenEditor();
  await blocks.nth(2).waitFor();
  const shown = (id, name, start, end) => ({
    id,
    name,
    selected: "false",
    label: text(L.storyboardBlock, { name, start, end }),
  });
  assert.deepEqual(await blockStates(), [
    shown(firstId, L.defaultCamera, "0.00", "2.00"),
    shown(secondId, L.defaultCamera, "2.00", "4.00"),
    shown(thirdId, L.renamedCamera, "4.00", "5.00"),
  ]);
  assert.equal(await add.isEnabled(), false, "the reopened track is still full");
  assert.equal(
    director(await state(), itemId).document.revision,
    redone.revision,
    "reopening writes nothing",
  );

  // A stage file whose Storyboard has a gap is refused with the localized reason and
  // leaves the draft as it is.
  const importInput = page.locator(
    'input[type="file"][accept^="application/json"]',
  );
  for (const [shots, reason] of [
    // A gap before the first block, then a gap between two blocks.
    [[["gap-a", firstCamera.id, 1, 1], ["gap-b", secondCamera.id, 2, 1]], L.reasonLeadingGap],
    [[["gap-a", firstCamera.id, 0, 1], ["gap-b", secondCamera.id, 2, 1]], L.reasonInternalGap],
  ]) {
    const gapped = {
      format: "opendirector-local-stage",
      version: 2,
      ...redone.data,
      shots: shots.map(([id, cameraId, start, duration]) => ({
        id,
        cameraId,
        start,
        duration,
      })),
    };
    await importInput.setInputFiles({
      name: "gapped.stage.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(gapped)),
    });
    await page.locator(".cw-stage-error").filter({ hasText: reason }).waitFor();
    assert.deepEqual(
      (await blockStates()).map((block) => block.id),
      [firstId, secondId, thirdId],
      "a refused import leaves the draft as it is",
    );
    assert.equal(await durationInput.inputValue(), "5");
  }
  assert.equal(
    director(await state(), itemId).document.revision,
    redone.revision,
    "a refused import writes nothing",
  );
  // The draft is still the saved one, so the editor closes without asking to apply.
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });

  // The same inputs through the Agent tool store the same blocks as the UI.
  assert.ok(browserSession, "the page holds the project's session");
  const source = director(await state(), itemId).document;
  const agentDocumentId = crypto.randomUUID();
  const agentItemId = crypto.randomUUID();
  const agentDocument = {
    ...payloadOf(source),
    id: agentDocumentId,
    revision: 1,
    inputConnections: [],
    data: { ...source.data, shots: [] },
  };
  assert.equal(
    (await send("editor.create", { document: agentDocument })).status,
    "applied",
  );
  // A second Director Stage on the canvas, bound to that document.
  assert.equal(
    (
      await send("canvas.show", {
        item: {
          id: agentItemId,
          projectId,
          kind: "external",
          title: "Agent stage",
          position: { x: 1040, y: 262 },
          width: 340,
          height: 180,
          zIndex: 0,
          locked: false,
          parentId: null,
          binding: {
            role: "editor",
            objectRef: {
              objectType: "editor_document",
              id: agentDocumentId,
              kind: "director",
            },
          },
        },
      })
    ).status,
    "applied",
  );
  // The same cameras, in the order the three choices made through the timeline.
  for (const [blockId, cameraId] of [
    ["ui-first", firstCamera.id],
    ["ui-second", firstCamera.id],
    ["ui-third", secondCamera.id],
  ]) {
    const current = (await state()).editorDocuments.find(
      (document) => document.id === agentDocumentId,
    );
    const receipt = await agentCommand(
      "director.storyboard.append",
      { documentId: agentDocumentId, cameraId, blockId },
      [version(current)],
    );
    assert.equal(receipt.status, "applied", JSON.stringify(receipt));
    const [result] = receipt.directorStoryboard;
    assert.equal(result.documentId, agentDocumentId);
    assert.equal(result.version, current.revision + 1);
    assert.deepEqual(result.affectedBlockIds, [blockId]);
    assert.deepEqual(result.removedBlockIds, []);
    if (blockId === "ui-third") {
      assert.equal(uiAppend.version, third.revision);
      assert.equal(uiAppend.appendLimitReason, "storyboard_tail");
      assert.equal(result.appendLimitReason, uiAppend.appendLimitReason);
      const timing = ({ cameraId, order, start, duration }) => [cameraId, order, start, duration];
      assert.deepEqual(result.blocks.map(timing), uiAppend.blocks.map(timing));
    }
    assert.deepEqual(
      receipt.changed.map((change) => [
        change.objectType,
        change.id,
        change.revision,
      ]),
      [["editor_document", agentDocumentId, current.revision + 1]],
      "the receipt names the stored revision",
    );
  }
  const agentStored = (await state()).editorDocuments.find(
    (document) => document.id === agentDocumentId,
  );
  assert.deepEqual(storedIds(agentStored), ["ui-first", "ui-second", "ui-third"]);
  assert.deepEqual(
    storedBlocks(agentStored),
    storedBlocks(source),
    "the same inputs store the same blocks",
  );
  // No time is left here either; the rejection carries the stable code.
  const exhausted = await agentCommand(
    "director.storyboard.append",
    {
      documentId: agentDocumentId,
      cameraId: firstCamera.id,
      blockId: "ui-fourth",
    },
    [version(agentStored)],
  );
  assert.equal(exhausted.status, "rejected");
  assert.deepEqual(
    exhausted.issues.map((issue) => issue.code),
    ["storyboard_exhausted"],
  );
  const clamped = await agentCommand(
    "director.duration.set",
    { documentId: agentDocumentId, duration: 3 },
    [version(agentStored)],
  );
  assert.equal(clamped.status, "noop");
  assert.deepEqual(clamped.directorDurations, [{
    documentId: agentDocumentId,
    requestedDuration: 3,
    appliedDuration: 5,
    clampReason: "storyboard_end",
  }]);
  const stale = await agentCommand(
    "director.storyboard.delete",
    { documentId: agentDocumentId, blockId: "ui-first" },
    [{ ...version(agentStored), revision: agentStored.revision - 1 }],
  );
  assert.equal(stale.status, "rejected");
  assert.deepEqual(stale.issues.map(({ code }) => code), ["revision_conflict"]);
  // The Storyboard query reports each stored document as it is.
  const storyboardOf = async (document) =>
    call(`/api/creation/projects/${projectId}/queries`, {
      queryId: crypto.randomUUID(),
      projectId,
      type: "director.storyboard.get",
      objectId: document.id,
    });
  for (const document of [source, agentStored]) {
    const queried = document === source
      ? await storyboardOf(document)
      : await agentTool("query", { type: "director.storyboard.get", objectId: document.id });
    assert.deepEqual(queried, {
      documentId: document.id,
      version: document.revision,
      storyboardEnd: 5,
      canAppend: false,
      cannotAppendReason: "storyboard_exhausted",
      blocks: document.data.shots.map((shot, order) => ({
        id: shot.id,
        cameraId: shot.cameraId,
        order,
        start: shot.start,
        duration: shot.duration,
      })),
    });
  }

  // A Director Stage whose stored Storyboard is not continuous is refused when it is
  // opened, with the reason, while the canvas stays usable. No write accepts such a
  // document any more, so the isolated fixture stores it as an older build did.
  await call("/api/creation-test-legacy-storyboard", {
    projectId,
    documentId: agentDocumentId,
    itemId: agentItemId,
    shots: [
      { id: "old-a", cameraId: firstCamera.id, start: 1, duration: 1 },
      { id: "old-b", cameraId: secondCamera.id, start: 4, duration: 0.5 },
    ],
  });
  const legacy = (await state()).editorDocuments.find(
    (document) => document.id === agentDocumentId,
  );
  assert.deepEqual(
    storedBlocks(legacy),
    [
      [firstCamera.id, 1, 1],
      [secondCamera.id, 4, 0.5],
    ],
    "the gaps are stored as they were written",
  );
  assert.deepEqual(await storyboardOf(legacy), {
    documentId: agentDocumentId,
    version: legacy.revision,
    storyboardEnd: 4.5,
    canAppend: false,
    cannotAppendReason: "storyboard_leading_gap",
    blocks: [
      { id: "old-a", cameraId: firstCamera.id, order: 0, start: 1, duration: 1 },
      { id: "old-b", cameraId: secondCamera.id, order: 1, start: 4, duration: 0.5 },
    ],
  });
  const refused = await send(
    "director.storyboard.append",
    { documentId: agentDocumentId, cameraId: firstCamera.id, blockId: "old-c" },
    [version(legacy)],
  );
  assert.equal(refused.status, "rejected");
  assert.deepEqual(
    refused.issues.map((issue) => issue.code),
    ["storyboard_leading_gap"],
  );

  await page.reload();
  await page.getByText(L.saved, { exact: true }).waitFor();
  await page.locator(`.react-flow__node[data-id="${agentItemId}"]`).click();
  await page.getByRole("button", { name: L.openStage, exact: true }).click();
  await page.getByRole("status").filter({ hasText: L.reasonLeadingGap }).waitFor();
  assert.equal(await apply.count(), 0, "the editor never mounts");
  assert.equal(
    director(await state(), agentItemId).document.revision,
    legacy.revision,
    "the refusal writes nothing",
  );
  assert.equal(await addStage.count(), 1, "the canvas keeps its creation entry");
  // Edit the continuous stage beside it, then read the result back from the API.
  await reopenEditor();
  const readEditedStage = (snapshot) => director(snapshot, itemId).document;
  await playheadSlider.fill("1.5");
  await page.getByRole("button", { name: L.recordKeyframe, exact: true }).click();
  await apply.click();
  await apply.waitFor({ state: "detached" });
  const startingStage = readEditedStage(await until(
    (snapshot) => readEditedStage(snapshot).data.cameras.some(
      ({ keyframes }) => keyframes.some(({ time }) => time === 1.5),
    ),
    "camera keyframe persisted before Storyboard editing",
  ));
  await reopenEditor();
  const startingIds = storedIds(startingStage);
  assert.deepEqual(startingIds, [firstId, secondId, thirdId]);
  const [firstShot, secondShot, lastShot] = startingStage.data.shots;
  const shape = (document) =>
    document.data.shots.map(({ id, cameraId, start, duration }) => [
      id, cameraId, start, duration,
    ]);
  const storedWithoutShots = ({ data: { shots, ...data } }) => data;
  const assertOnlyShotsChanged = (document) =>
    assert.deepEqual(storedWithoutShots(document), storedWithoutShots(startingStage));
  const gestureCommands = [];
  const observeMoves = (request) => {
    if (!request.url().endsWith("/commands") || request.method() !== "POST") return;
    const command = request.postDataJSON();
    const operations = command.type === "creation.batch" ? command.payload.operations : [command];
    if (operations.some(({ payload }) =>
      payload.documentId === documentId || payload.document?.id === documentId
    )) gestureCommands.push(command.type);
  };
  page.on("request", observeMoves);
  const expectSavedShape = async (expected, label) => {
    const snapshot = await until(
      (snapshot) => JSON.stringify(shape(readEditedStage(snapshot))) === JSON.stringify(expected),
      label,
    );
    const document = readEditedStage(snapshot);
    assertOnlyShotsChanged(document);
    return document;
  };

  await playheadSlider.fill("1");
  const activeBlock = () => shotsRow.locator('[data-block-id][aria-current="time"]');
  assert.equal(await activeBlock().getAttribute("data-block-id"), firstId);
  /** Where every block's box is, in the order the track shows them. */
  const blockBoxes = () =>
    blocks.evaluateAll((elements) =>
      elements.map((element) => {
        const { x, y, width, height } = element.getBoundingClientRect();
        return { x, y, width, height };
      }),
    );
  /** A page expression: each block's id, left edge and length as they are laid out. */
  const trackBoxesSource = `(() =>
    [...document.querySelectorAll('[data-testid="director-stage-storyboard-block"]')].map(
      (element) => {
        const { x, width } = element.getBoundingClientRect();
        return {
          id: element.dataset.blockId,
          x,
          width,
          // The lift of the block's box: whether it is carried.
          lift: getComputedStyle(element.parentElement).opacity,
        };
      },
    ))()`;
  const trackBoxes = () => page.evaluate(trackBoxesSource);
  /** How the box of each block is shown: how see-through, how far it is moved from its
   * place, and its shadow. A block at rest is `["1", "none", "none"]`. */
  const boxLooks = () =>
    blocks.evaluateAll((elements) =>
      elements.map((element) => {
        const style = getComputedStyle(element.parentElement);
        return [style.opacity, style.transform, style.boxShadow];
      }),
    );
  /** Lets `count` frames pass. */
  const passFrames = (count) =>
    page.evaluate(
      (count) =>
        new Promise((resolve) => {
          const tick = () => (count -= 1) > 0 ? requestAnimationFrame(tick) : resolve();
          requestAnimationFrame(tick);
        }),
      count,
    );
  /** Lets a few frames pass for the boxes to reach a place, then returns them. */
  const settledBoxes = async (ready) => {
    for (let frame = 0; frame < 30 && !ready(await blockBoxes()); frame += 1)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(resolve)));
    return blockBoxes();
  };
  const within = (actual, expected, what) =>
    assert.ok(
      Math.abs(actual - expected) <= 1,
      `${what}: ${actual} against ${expected}`,
    );
  /** One second of the main timeline, in pixels. */
  const unit = (await blocks.first().boundingBox()).width / 2;
  const from = await center(blocks.first());
  const to = await center(blocks.last());
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await moveInFrames(from.x + 2, from.y);
  await page.mouse.up();
  assert.deepEqual(gestureCommands, [], "a move below the threshold only selects");
  assert.equal(await blocks.first().getAttribute("aria-pressed"), "true");

  // Past the threshold the pressed block alone follows the pointer, sideways only, with
  // the point it was pressed at kept under the pointer. Nothing else moves: not the
  // other blocks, not the playhead, not the block the playhead outlines.
  const restingBoxes = await blockBoxes();
  /** The lift of the first block's box: how see-through it is, and its shadow. */
  const liftOf = () =>
    blocks.first().evaluate((element) => {
      const style = getComputedStyle(element.parentElement);
      return { opacity: Number(style.opacity), shadow: style.boxShadow };
    });
  const restingLift = await liftOf();
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await moveInFrames(from.x + 40, from.y + 12);
  let dragBoxes = await settledBoxes(
    (shown) => Math.abs(shown[0].x - (restingBoxes[0].x + 40)) <= 1,
  );
  within(dragBoxes[0].x, restingBoxes[0].x + 40, "the dragged block follows the pointer");
  within(dragBoxes[0].y, restingBoxes[0].y, "the dragged block keeps its row");
  assert.deepEqual(
    dragBoxes.slice(1),
    restingBoxes.slice(1),
    "the other blocks do not move",
  );
  // A release would keep the order here, so the track says nothing about a place.
  assert.equal(
    await markers.count(),
    0,
    "no line while the carried block is still within its own place",
  );
  await moveInFrames(from.x + unit * 1.4, from.y);
  dragBoxes = await settledBoxes(
    (shown) => Math.abs(shown[0].x - (restingBoxes[0].x + unit * 1.4)) <= 1,
  );
  within(
    dragBoxes[0].x,
    restingBoxes[0].x + unit * 1.4,
    "the dragged block keeps following the pointer",
  );
  assert.deepEqual(
    dragBoxes.slice(1),
    restingBoxes.slice(1),
    "the other blocks still do not move",
  );
  // The carried block's centre is still short of the next block's centre: a release
  // would keep the order, and there is still no line.
  assert.equal(
    await markers.count(),
    0,
    "no line while the carried block's centre is short of the next block's centre",
  );
  assert.equal(
    await page.evaluate(() => String(window.getSelection())),
    "",
    "carrying a block selects no text",
  );
  // Its centre past the centre of the next block, a release would change the order: it
  // would be let in after that block and before the last one, and one line stands in
  // that gap, at the left edge of the block that would then follow it.
  const between = to.x - unit * 1.25;
  await moveInFrames(between, to.y);
  await markers.first().waitFor({ state: "attached" });
  assert.equal(
    await markers.count(),
    1,
    "one line once a release would change the order",
  );
  // Where the blocks lay four seconds out themselves, one second being the width of a
  // block at rest over its stored length.
  const pixelsPerSecond = restingBoxes[1].width / secondShot.duration;
  const markerTrack = await surface.boundingBox();
  const lineCentre = async () => {
    const box = await markers.boundingBox();
    assert.ok(box, "the line is shown");
    return box.x + box.width / 2;
  };
  /** Where `seconds` of the main timeline is laid out, as the line is kept inside the
   * track: a line at the very end of a track that the Storyboard fills stands just inside
   * its right edge, so that neither of its chevrons is cut off. */
  const laidOutAt = (seconds) =>
    Math.min(markerTrack.x + seconds * pixelsPerSecond, markerTrack.x + markerTrack.width - 4);
  within(
    await lineCentre(),
    laidOutAt(4),
    "the line stands in the gap the carried block would be let into",
  );
  /** The one line, waited for until it stands where `seconds` of the main timeline is
   * laid out: it is drawn in a frame of its own, like the block it belongs to. */
  const lineAt = async (seconds, label) => {
    const expected = laidOutAt(seconds);
    let centre;
    for (let frame = 0; frame < 30; frame++) {
      await markers.first().waitFor({ state: "attached" });
      centre = await lineCentre();
      if (Math.abs(centre - expected) <= 1) break;
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(resolve)));
    }
    assert.equal(await markers.count(), 1, `exactly one line: ${label}`);
    within(centre, expected, label);
    return centre;
  };
  /** One computed style of the line, or of one of its two ends. */
  const markerStyle = (property, which) =>
    markers.evaluate(
      (element, [property, which]) => getComputedStyle(element, which)[property],
      [property, which],
    );
  assert.equal(await markerStyle("width"), "3px", "the line is 3px thick");
  /** A CSS colour as the page paints it, `rgb(…)`, whatever way it was written. */
  const painted = (colour) =>
    page.evaluate((colour) => {
      const context = document.createElement("canvas").getContext("2d");
      context.fillStyle = colour;
      context.fillRect(0, 0, 1, 1);
      const [red, green, blue] = context.getImageData(0, 0, 1, 1).data;
      return `rgb(${red}, ${green}, ${blue})`;
    }, colour);
  const accent = await markers.evaluate((element) =>
    getComputedStyle(element).getPropertyValue("--stage-accent"));
  assert.equal(await painted(accent), "rgb(255, 255, 255)", "the accent colour is white");
  assert.equal(
    await markerStyle("backgroundColor"),
    await painted(accent),
    "the line is drawn in the accent colour",
  );
  // Through the whole track: the blocks leave a margin above and below them, and the
  // line runs on through both, as tall as the surface the blocks are laid out in.
  within(
    await markers.evaluate((element) => element.getBoundingClientRect().height),
    markerTrack.height,
    "the line is as tall as the track",
  );
  // A small chevron at either end of the line, each pointing to the line's centre.
  assert.deepEqual(
    await Promise.all(
      ["::before", "::after"].map((which) => markerStyle("content", which)),
    ),
    ['""', '""'],
    "each end of the line has a chevron",
  );
  /** How one end of the line is drawn, read from its computed style: how big its box
   * is; the colours it paints; where its box stands against the line's, as its top and
   * bottom edges and its centre against the line's; and which way the corner its two
   * painted sides share points once turned, as a unit vector. */
  const lineEnd = (which) =>
    markers.evaluate((element, which) => {
      const line = getComputedStyle(element);
      const style = getComputedStyle(element, which);
      const sides = ["Top", "Right", "Bottom", "Left"];
      const widths = sides.map((side) => parseFloat(style[`border${side}Width`]));
      // With its borders: what the chevron takes up in the line.
      const box = {
        width: parseFloat(style.width) + widths[1] + widths[3],
        height: parseFloat(style.height) + widths[0] + widths[2],
        left: parseFloat(style.left),
        top: parseFloat(style.top),
      };
      const matrix = new DOMMatrix(
        style.transform === "none" ? undefined : style.transform,
      );
      const corner = [
        (widths[1] > 0 ? 1 : 0) - (widths[3] > 0 ? 1 : 0),
        (widths[2] > 0 ? 1 : 0) - (widths[0] > 0 ? 1 : 0),
      ];
      const angle = Math.atan2(matrix.b, matrix.a);
      return {
        size: [box.width, box.height],
        colours: [
          ...sides
            .filter((side, index) => widths[index] > 0)
            .map((side) => style[`border${side}Color`]),
          ...(style.backgroundColor === "rgba(0, 0, 0, 0)"
            ? []
            : [style.backgroundColor]),
        ],
        // In the line's own pixels, from its left and top edges.
        centre: box.left + matrix.e + box.width / 2 - parseFloat(line.width) / 2,
        top: box.top + matrix.f,
        bottom: box.top + matrix.f + box.height - parseFloat(line.height),
        turned: [
          corner[0] * Math.cos(angle) - corner[1] * Math.sin(angle),
          corner[0] * Math.sin(angle) + corner[1] * Math.cos(angle),
        ],
      };
    }, which);
  for (const which of ["::before", "::after"]) {
    const { size } = await lineEnd(which);
    assert.ok(
      size.every((side) => side > 0 && side <= 10),
      `${which} is a small chevron: ${size.join(" × ")}`,
    );
  }
  for (const which of ["::before", "::after"]) {
    const { colours } = await lineEnd(which);
    assert.ok(colours.length > 0, `${which} paints something`);
    assert.deepEqual(
      [...new Set(colours)],
      [await painted(accent)],
      `${which} is drawn in the colour of the line`,
    );
  }
  // One chevron at either end of the line, each centred on it.
  const [topEnd, bottomEnd] = await Promise.all(
    ["::before", "::after"].map(lineEnd),
  );
  within(topEnd.top, 0, "the first chevron stands at the top end of the line");
  within(bottomEnd.bottom, 0, "the second chevron stands at the bottom end of the line");
  for (const [which, end] of [["::before", topEnd], ["::after", bottomEnd]])
    within(end.centre, 0, `${which} is centred on the line`);
  // Each chevron is a corner turned to point at the line's centre: down from the top
  // end, up from the bottom one.
  within(topEnd.turned[0], 0, "the chevron at the top end points straight down the line");
  assert.ok(topEnd.turned[1] > 0.7, "the chevron at the top end points to the line's centre");
  within(bottomEnd.turned[0], 0, "the chevron at the bottom end points straight up the line");
  assert.ok(
    bottomEnd.turned[1] < -0.7,
    "the chevron at the bottom end points to the line's centre",
  );
  // The line is a hint and takes no pointer of its own.
  assert.equal(await markerStyle("pointerEvents"), "none", "the line takes no pointer");
  // It is over every block: above the blocks at rest, above the block under the playhead,
  // which is lifted over its neighbours, and above the carried block, which is lifted
  // above all the others. `auto` is no lift at all, which counts as zero.
  const levels = await surface.evaluate((element) => {
    const level = (node) => {
      const value = getComputedStyle(node).zIndex;
      return value === "auto" ? 0 : Number(value);
    };
    return {
      line: level(element.querySelector('[data-testid="director-stage-storyboard-insert-marker"]')),
      blocks: [...element.querySelectorAll(".cw-stage-storyboard-block")].map(level),
      shells: [...element.querySelectorAll(".cw-stage-storyboard-block-shell")].map(level),
    };
  });
  assert.ok(
    [...levels.blocks, ...levels.shells].every((level) => levels.line > level),
    `the line is above every block: ${JSON.stringify(levels)}`,
  );
  // So where it stands on the second block, halfway up the lane, that block's fill gives
  // way to the line's white. The carried block is out of the way by then.
  await settledBoxes(
    (shown) => Math.abs(shown[0].x - (restingBoxes[0].x + between - from.x)) <= 1,
  );
  const lineX = Math.floor(await lineCentre());
  const [[under]] = await pixels({
    x: lineX,
    y: Math.floor(restingBoxes[1].y + restingBoxes[1].height / 2),
    width: 1,
    height: 1,
  });
  assert.deepEqual(under, [255, 255, 255], "the line is painted over the block it stands on");
  // It is drawn in the Storyboard row, which the timeline stacks below the lane that
  // draws the playhead. The row is a stacking context of its own, so nothing in it,
  // however high, reaches over the playhead.
  const stacked = await page.evaluate(() => {
    const row = document.querySelector('.cw-stage-track-row[data-track-kind="shots"]');
    const lane = document.querySelector(".cw-stage-track-playhead-lane");
    return {
      sameTimeline: row.parentElement === lane.parentElement,
      row: Number(getComputedStyle(row).zIndex),
      lane: Number(getComputedStyle(lane).zIndex),
    };
  });
  assert.equal(
    await shotsRow.getByTestId("director-stage-storyboard-insert-marker").count(),
    1,
    "the line is drawn in the Storyboard row",
  );
  assert.equal(stacked.sameTimeline, true, "the row and the playhead lane share a timeline");
  assert.ok(
    stacked.row < stacked.lane,
    `the Storyboard row is stacked below the playhead lane: ${JSON.stringify(stacked)}`,
  );
  // Flat against the right edge of the track, with its centre still short of the last
  // block's centre (4.2 s against 4.5 s), the block is let in last all the same: the
  // pointer cannot take it further than the edge of the window, so the edge is where it
  // is put. The line stands at the end of the last block, which here is the end of the
  // track, kept just inside it.
  const rightEdge = markerTrack.x + markerTrack.width;
  await moveInFrames(from.x + unit * 3.2, to.y);
  await settledBoxes((shown) => Math.abs(shown[0].x + shown[0].width - rightEdge) <= 1);
  within(
    (await blockBoxes())[0].x + (await blockBoxes())[0].width,
    rightEdge,
    "the carried block is flat against the right edge of the track",
  );
  await lineAt(
    5,
    "flat against the right edge, the block is let in last although its centre is short of the last block's centre",
  );
  // Past the centre of the last block too, in the same drag, the track does not show the
  // new order until the block is let go.
  await moveInFrames(to.x + 8, to.y);
  assert.deepEqual(
    (await blockBoxes()).slice(1),
    restingBoxes.slice(1),
    "the other blocks do not give way",
  );
  assert.equal(
    await activeBlock().getAttribute("data-block-id"),
    firstId,
    "the outline stays on the block under the playhead",
  );
  assert.equal(await playhead(), "1", "the playhead does not move while a block is dragged");
  assert.deepEqual(readEditedStage(await state()), startingStage);
  // Last of the three, the block is let in where the line already stood when it came to
  // the edge of the track.
  await lineAt(5, "carried past a second block, the line stands at the end of the Storyboard");
  // The block stays inside the track. Carried past the track's edge, on either side, it
  // stops with its own edge at the track's edge while the pointer goes on without it.
  // The track ends at the window's edge, so a pointer past its right edge is one that
  // has left the window; that the page receives it where it is is checked itself.
  await page.evaluate(() => {
    window.__storyboardPointerX = null;
    window.addEventListener(
      "pointermove",
      (event) => { window.__storyboardPointerX = event.clientX; },
      true,
    );
  });
  const trackBox = await surface.boundingBox();
  const trackRight = trackBox.x + trackBox.width;
  const stoppedAt = async (edge, what) => {
    dragBoxes = await settledBoxes((shown) => Math.abs(shown[0].x - edge) <= 1);
    within(dragBoxes[0].x, edge, what);
  };
  await stoppedAt(
    trackRight - restingBoxes[0].width,
    "the dragged block stays inside the right edge of the track",
  );
  await moveInFrames(trackRight + 200, to.y);
  assert.equal(
    await page.evaluate(() => window.__storyboardPointerX),
    trackRight + 200,
    "the page receives the pointer past the window's edge",
  );
  await stoppedAt(
    trackRight - restingBoxes[0].width,
    "the dragged block stops at the right edge of the track",
  );
  // The pointer goes on past the track, and where the block would land goes with it:
  // still last, so the line stays where it was.
  await lineAt(5, "the line stays at the last place while the pointer is past the track");
  await moveInFrames(trackBox.x - 200, to.y);
  await stoppedAt(trackBox.x, "the dragged block stops at the left edge of the track");
  assert.equal(await activeBlock().getAttribute("data-block-id"), firstId);
  assert.equal(await playhead(), "1");
  // Carried back to where it starts, a release would keep the order: no line.
  assert.equal(
    await markers.count(),
    0,
    "no line once the block is carried back into its own place",
  );
  await moveInFrames(to.x + 8, to.y);
  await stoppedAt(
    trackRight - restingBoxes[0].width,
    "the dragged block follows the pointer back",
  );
  await lineAt(5, "carried out of its own place again, the line is back");
  // Carried, the block is lifted: over the blocks it passes, with a shadow under it
  // and a little see-through, and otherwise the block it was.
  within(dragBoxes[0].width, restingBoxes[0].width, "the dragged block keeps its width");
  within(dragBoxes[0].height, restingBoxes[0].height, "the dragged block keeps its height");
  const lifted = await liftOf();
  assert.ok(
    Math.abs(lifted.opacity - 0.9) <= 0.01,
    `the dragged block is a little see-through: ${lifted.opacity}`,
  );
  assert.notEqual(lifted.shadow, "none", "the dragged block has a shadow under it");
  assert.notEqual(
    lifted.shadow,
    restingLift.shadow,
    "the shadow is the drag's, not one the block has at rest",
  );
  assert.equal(
    await page.evaluate(
      ([x, y]) =>
        document
          .elementsFromPoint(x, y)
          .map((element) => element.closest("[data-block-id]")?.dataset.blockId)
          .find(Boolean) ?? null,
      [trackBox.x + trackBox.width * 0.9, to.y],
    ),
    firstId,
    "the dragged block is over the blocks it passes",
  );
  /** How the first block itself is painted: its outline, its shadow, its fill, its
   * edge and the colour of its name. */
  const paintOfFirst = () =>
    blocks.first().evaluate((element) => {
      const style = getComputedStyle(element);
      return [
        style.outlineStyle,
        style.outlineWidth,
        style.outlineColor,
        style.outlineOffset,
        style.boxShadow,
        style.backgroundColor,
        style.borderColor,
        style.color,
      ];
    });
  /** Whether the first block shows the ring keyboard focus gives a stage button: an
   * outline, or a shadow, in the focus colour the page names. */
  const keyboardRing = async () => {
    const { focus, outline, shadow } = await blocks.first().evaluate((element) => {
      const style = getComputedStyle(element);
      return {
        focus: style.getPropertyValue("--stage-focus").trim(),
        outline: [style.outlineStyle, style.outlineColor],
        shadow: style.boxShadow,
      };
    });
    const colour = await painted(focus);
    return {
      shown:
        (outline[0] !== "none" && outline[1] === colour) || shadow.includes(colour),
    };
  };
  const carriedPaint = await paintOfFirst();
  assert.equal(
    await blocks.first().evaluate((element) => element.matches(":focus-visible")),
    false,
    "this carry is an ordinary one: the block is not in keyboard focus",
  );
  await shootTimeline("carried");
  await page.keyboard.press("Escape");
  assert.deepEqual(await liftOf(), restingLift, "Escape lets the dragged block down");
  assert.deepEqual(
    await blockBoxes(),
    restingBoxes,
    "Escape puts the dragged block back at once",
  );
  assert.equal(await markers.count(), 0, "Escape takes the line away");
  await page.mouse.up();
  assert.deepEqual((await blockStates()).map(({ id }) => id), startingIds);
  assert.equal(await activeBlock().getAttribute("data-block-id"), firstId);
  assert.deepEqual(gestureCommands, [], "Escape writes nothing");

  // That Escape was a key press, and from it the block that had the press is in
  // keyboard focus. Pressed and carried again, it is the block it was a moment ago,
  // selected and under the playhead, and it is painted as it was then: lifted over the
  // others, with no ring and no fill of keyboard focus. A keyboard user is never in a
  // drag, so no focus is hidden from anyone. Once the drag is over the ring is back.
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await moveInFrames(from.x + 40, from.y);
  await settledBoxes(
    (shown) => Math.abs(shown[0].x - (restingBoxes[0].x + 40)) <= 1,
  );
  assert.equal(
    await blocks.first().evaluate((element) => element.matches(":focus-visible")),
    true,
    "after the Escape the block pressed again is in keyboard focus",
  );
  assert.equal(
    (await keyboardRing()).shown,
    false,
    "a carried block shows no ring of keyboard focus",
  );
  assert.deepEqual(
    await paintOfFirst(),
    carriedPaint,
    "carried with keyboard focus, the block is painted as it was without it",
  );
  await shootTimeline("carried-with-keyboard-focus");
  await page.keyboard.press("Escape");
  await page.mouse.up();
  assert.deepEqual(await blockBoxes(), restingBoxes, "the second Escape puts the block back at once");
  assert.equal((await keyboardRing()).shown, true, "once the drag is over, the ring of keyboard focus is back");
  assert.deepEqual(gestureCommands, [], "a drag cancelled twice writes nothing");

  assert.equal(await resizeHandle(0, "left").count(), 0, "time zero has no resize handle");
  const beforeCancel = await resizeHandle(0, "right").boundingBox();
  const internal = await center(resizeHandle(0, "right"));
  await page.mouse.move(internal.x, internal.y);
  await page.mouse.down();
  await moveInFrames(internal.x - 20, internal.y);
  assert.ok((await resizeHandle(0, "right").boundingBox()).x < beforeCancel.x);
  assert.equal(await markers.count(), 0, "a resize shows no line");
  assert.equal(
    await cursorOf(surface),
    "ew-resize",
    "a boundary being resized keeps its cursor from the surface",
  );
  await page.evaluate(() => {
    document.querySelector('[data-testid="director-stage-storyboard-resize-handle"][data-edge="right"]')
      .dispatchEvent(new PointerEvent("pointercancel", {
        bubbles: true, pointerId: 1, pointerType: "mouse", isPrimary: true,
      }));
  });
  await page.mouse.up();
  assert.deepEqual(await resizeHandle(0, "right").boundingBox(), beforeCancel);
  assert.deepEqual(gestureCommands, [], "pointer cancellation writes nothing");
  assert.deepEqual(readEditedStage(await state()), startingStage);

  const fullEnd = await center(resizeHandle(2, "right"));
  const trackStart = (await blocks.first().boundingBox()).x;
  for (const [handle, offset] of [
    [internal, trackStart - internal.x - 20],
    [fullEnd, 32],
  ]) {
    await page.mouse.move(handle.x, handle.y);
    await page.mouse.down();
    await moveInFrames(handle.x + offset, handle.y);
    await page.mouse.up();
  }
  assert.deepEqual(gestureCommands, [], "zero length and timeline overflow write nothing");
  assert.deepEqual(readEditedStage(await state()), startingStage);

  // The shared command saves these cuts even if a different stage edit is pending.
  await blocks.last().click();
  const draftCameraName = "Unsaved camera name";
  await cameraNameInput.fill(draftCameraName);
  await cameraNameInput.press("Tab");
  await blocks.last().getByText(draftCameraName, { exact: true }).waitFor();
  // The press is on the block's thumbnail. The picture is part of the block: it is
  // dragged with the block, and is not a picture for the browser to drag away.
  const shotPicture = blocks.first().locator(".cw-stage-storyboard-block-thumbnail img");
  await blocks.first().and(page.locator('[data-thumbnail-state="ready"]')).waitFor();
  await shotPicture.waitFor();
  const picturePoint = await center(shotPicture);
  assert.equal(
    await page.evaluate(
      ([x, y]) => document.elementFromPoint(x, y)?.tagName,
      [picturePoint.x, picturePoint.y],
    ),
    "IMG",
    "the press lands on the picture",
  );
  await page.mouse.move(picturePoint.x, picturePoint.y);
  await page.mouse.down();
  /** How long the block waits before it follows: from the first pointer move after the
   * press, read in the page, to the first frame at whose start the block's box has left
   * its place. */
  const followLag = page.evaluate(
    (blockId) =>
      new Promise((resolve, reject) => {
        const shell = document.querySelector(
          `[data-testid="director-stage-storyboard-block"][data-block-id="${blockId}"]`,
        ).parentElement;
        const origin = shell.getBoundingClientRect().left;
        const deadline = performance.now() + 5000;
        let started = null;
        let moved = null;
        const onMove = () => {
          window.removeEventListener("pointermove", onMove, true);
          started = performance.now();
        };
        window.addEventListener("pointermove", onMove, true);
        const tick = () => {
          if (shell.getBoundingClientRect().left !== origin) moved ??= performance.now();
          if (moved !== null) return resolve(moved - started);
          if (performance.now() > deadline)
            return reject(new Error("the block never began to follow the pointer"));
          requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
      }),
    firstId,
  );
  await page.mouse.move(to.x + 8, to.y);
  const firstDragFeedbackMs = await followLag;
  assert.equal(
    await activeBlock().getAttribute("data-block-id"),
    firstId,
    "the outline does not follow the drag",
  );
  assert.deepEqual(readEditedStage(await state()), startingStage);
  assert.deepEqual(gestureCommands, [], "drag feedback writes nothing");
  // Flat against the right edge of the track, its centre still short of the last block's
  // centre (4.2 s against 4.5 s), the block would be saved last all the same; and out of
  // the track, up here, it would still land there.
  const flushX = picturePoint.x + unit * 3.2;
  await moveInFrames(flushX, to.y);
  await settledBoxes((shown) => Math.abs(shown[0].x + shown[0].width - rightEdge) <= 1);
  await lineAt(
    5,
    "flat against the right edge, the block would be saved last although its centre is short of the last block's centre",
  );
  await moveInFrames(flushX, 2);
  await lineAt(5, "the line stays while the pointer is above the track");
  const reordered = [
    [secondId, secondShot.cameraId, 0, 2],
    [thirdId, lastShot.cameraId, 2, 1],
    [firstId, firstShot.cameraId, 3, 2],
  ];
  // The reply to the reorder is held back a few frames, and the track is written down
  // frame by frame from before the release until the reply has landed, so that every
  // state it passes through is seen: the release sets the new order at once, with the
  // carried block let down in the same frame and the playhead at the block's new start,
  // and the reply moves nothing.
  const reorderReply = await holdReplies("director.storyboard.reorder");
  await page.evaluate(`(() => {
    window.__storyboardTrackFrames = [];
    // The playhead's time, read in the same frames: one entry per frame of the track.
    window.__storyboardPlayheadFrames = [];
    const tick = () => {
      window.__storyboardTrackFrames.push(${trackBoxesSource});
      window.__storyboardPlayheadFrames.push(
        document.querySelector(".cw-stage-playhead-slider")?.value ?? null,
      );
      if (window.__storyboardTrackFrames.length < 600) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  })()`);
  await passFrames(4);
  await page.mouse.up();
  await reorderReply.reached;
  assert.equal(await markers.count(), 0, "the release takes the line away");
  await passFrames(4);
  reorderReply.release();
  await reorderReply.released;
  await page.unroute("**/commands");
  await expectSavedShape(
    reordered,
    "an outside release saves the reorder begun on a thumbnail",
  );
  // Both are read together: the track is written down until long after.
  const [trackFrames, playheadFrames] = await page.evaluate(() => [
    window.__storyboardTrackFrames,
    window.__storyboardPlayheadFrames,
  ]);
  const idsOf = (frame) => frame.map(({ id }) => id);
  const newOrderFrom = trackFrames.findIndex(
    (frame) => JSON.stringify(idsOf(frame)) === JSON.stringify([secondId, thirdId, firstId]),
  );
  assert.ok(
    newOrderFrom >= 4,
    `the track is written down on both sides of the release: ${trackFrames.length} frames, the new order from frame ${newOrderFrom}`,
  );
  // Before the release: the old order, with the carried block where it was carried to.
  const carriedX = trackRight - restingBoxes[0].width;
  for (const frame of trackFrames.slice(0, newOrderFrom)) {
    within(frame[0].x, carriedX, "before the release the block is where it was carried");
    assert.equal(frame[0].lift, "0.9", "before the release the block is carried");
  }
  // After it: the new order, at rest, the same in every frame from the first one.
  const total = startingStage.data.duration;
  const placed = reordered.map(([id, , start, duration]) => ({
    id,
    x: trackBox.x + (start / total) * trackBox.width,
    width: (duration / total) * trackBox.width,
  }));
  for (const [index, { id, x, width }] of placed.entries()) {
    within(trackFrames[newOrderFrom][index].x, x, `block ${id} stands at its new start at once`);
    within(trackFrames[newOrderFrom][index].width, width, `block ${id} keeps its length`);
    assert.equal(
      trackFrames[newOrderFrom][index].lift,
      "1",
      `block ${id} is let down in the frame of the release`,
    );
  }
  for (const [number, frame] of trackFrames.slice(newOrderFrom).entries())
    assert.deepEqual(
      frame,
      trackFrames[newOrderFrom],
      `frame ${newOrderFrom + number} after the release differs from the first`,
    );
  // The playhead goes with the dragged block, and once: it keeps its time to the end
  // of the drag, and from the first frame of the new order it stands where that block
  // now starts, through the wait for the reply and after it.
  assert.equal(playheadFrames.length, trackFrames.length, "the playhead is read in the frames of the track");
  assert.deepEqual(
    [...new Set(playheadFrames.slice(0, newOrderFrom))],
    ["1"],
    "the playhead keeps its time until the release",
  );
  assert.deepEqual(
    [...new Set(playheadFrames.slice(newOrderFrom))],
    ["3"],
    "from the frame of the release on, the playhead is at the dragged block's new start",
  );
  assert.deepEqual(
    await boxLooks(),
    Array.from({ length: 3 }, () => ["1", "none", "none"]),
    "after the release no block is carried",
  );
  assert.deepEqual(
    await blocks.evaluateAll((elements) =>
      elements.map((element) => getComputedStyle(element.parentElement).transitionDuration),
    ),
    ["0s", "0s", "0s"],
    "no block travels to its place",
  );
  assert.deepEqual(await trackBoxes(), trackFrames.at(-1), "the reply moves no block");
  assert.deepEqual(gestureCommands, ["director.storyboard.reorder"]);
  await blocks.last().and(page.locator('[aria-pressed="true"]')).waitFor();
  assert.equal(await blocks.last().getAttribute("data-block-id"), firstId);
  assert.deepEqual(
    (await blockStates()).map(({ selected }) => selected),
    ["false", "false", "true"],
    "only the block that was dragged is selected",
  );
  assert.equal((await blockStates())[1].name, draftCameraName, "the unsaved camera name stays in the editor");
  // The dragged block is last now, and starts three seconds in: the playhead went to
  // it, so the outline is on it there, where the block that is first now used to be.
  assert.equal(
    await playhead(),
    "3",
    "a release that changes the order takes the playhead to where the dragged block starts",
  );
  assert.equal(
    await activeBlock().getAttribute("data-block-id"),
    firstId,
    "the block under the playhead is the one that was dragged, at its new start",
  );

  // The last block is carried past the threshold and brought back to where the order
  // would not change. Let go there, it goes back to its own place at once, and nothing
  // comes of the drag: no write, the playhead and the selection as they were, and undo
  // still waiting on the reorder.
  const docked = await blockBoxes();
  const savedAfterReorder = readEditedStage(await state());
  const lastHome = await center(blocks.last());
  const shortCarry = lastHome.x - 60;
  const restLook = Array.from({ length: 3 }, () => ["1", "none", "none"]);
  const carryLast = async () => {
    await page.mouse.move(lastHome.x, lastHome.y);
    await page.mouse.down();
    await moveInFrames(shortCarry, lastHome.y);
    dragBoxes = await settledBoxes(
      (shown) => Math.abs(shown[2].x - (docked[2].x - 60)) <= 1,
    );
    within(dragBoxes[2].x, docked[2].x - 60, "the last block is carried");
    assert.equal(
      await deleteBlock.count(),
      0,
      "no delete button is in the track while a block is carried",
    );
    assert.equal(
      await markers.count(),
      0,
      "no line while a release would keep the order",
    );
  };
  await carryLast();
  await moveInFrames(lastHome.x, lastHome.y);
  await page.mouse.up();
  assert.deepEqual(
    await blockBoxes(),
    docked,
    "a release that keeps the order puts the block back at once",
  );
  assert.deepEqual(await boxLooks(), restLook, "the block is let down");
  assert.equal(await deleteBlock.count(), 3);
  // From here on the playhead stands where the reorder took it, three seconds in. No
  // way of ending a drag below, and no resize, is to move it.
  assert.equal(await playhead(), "3", "a release that keeps the order moves no playhead");
  assert.deepEqual(
    (await blockStates()).map(({ selected }) => selected),
    ["false", "false", "true"],
    "a release that keeps the order changes no selection",
  );
  assert.equal(await stageUndo.isEnabled(), true, "undo still has the reorder to take back");

  // A pointer the browser cancels and a window that loses its focus end the drag the
  // same way: the block is back at once and let down, and nothing is written.
  for (const [how, end] of [
    [
      "a cancelled pointer",
      () =>
        blocks.last().dispatchEvent("pointercancel", {
          pointerId: 1,
          pointerType: "mouse",
          isPrimary: true,
        }),
    ],
    [
      "a window that loses its focus",
      () => page.evaluate(() => window.dispatchEvent(new Event("blur"))),
    ],
  ]) {
    await carryLast();
    await end();
    assert.deepEqual(await blockBoxes(), docked, `${how} puts the block back at once`);
    assert.deepEqual(await boxLooks(), restLook, `${how} lets the block down`);
    await page.mouse.up();
  }
  assert.equal(await playhead(), "3", "a cancelled pointer and a lost focus move no playhead");
  assert.deepEqual(
    gestureCommands,
    ["director.storyboard.reorder"],
    "a release that keeps the order, a cancelled pointer and a lost focus write nothing",
  );
  assert.deepEqual(readEditedStage(await state()), savedAfterReorder);

  // The Storyboard is [second, 2 s] [third, 1 s] [first, 2 s]. Wherever the line stands
  // is the gap the carried block would be let into, whichever way it is carried: before
  // the block that would then follow it, at the end of the last block when it would be
  // last, at the start of the track when it would be first. Both ways are read in the
  // drag itself and then cancelled: nothing moves or is written.
  // Carried left. Past the centre of the one-second block, the last block would be let in
  // before it, on the boundary the second and third blocks make already. Past the centre
  // of the second block too, it would come first of all: the line jumps to the start of
  // the track, in the same drag.
  await page.mouse.move(lastHome.x, lastHome.y);
  await page.mouse.down();
  await moveInFrames(lastHome.x - unit * 2.25, lastHome.y);
  const onTheBoundary = await lineAt(
    2,
    "carried left, the line stands where the block would be let in",
  );
  within(
    onTheBoundary,
    (docked[0].x + docked[0].width + docked[1].x) / 2,
    "carried left, the line is on the boundary the second and third blocks make",
  );
  await moveInFrames(lastHome.x - unit * 3.5, lastHome.y);
  await lineAt(
    0,
    "carried left past a second block, the line jumps to the start of the track",
  );
  await page.keyboard.press("Escape");
  await page.mouse.up();
  assert.deepEqual(await blockBoxes(), docked, "Escape puts the last block back at once");
  assert.equal(await markers.count(), 0, "Escape takes the line away");
  // Carried right. The one-second block, past the centre of the two-second block after
  // it, would be let in after that block: last of all. The line stands at the right edge
  // of that block (3–5 s) as it lies now, the end of the Storyboard and of the track,
  // and not in the middle of it, where four seconds is.
  const middleHome = await center(blocks.nth(1));
  await page.mouse.move(middleHome.x, middleHome.y);
  await page.mouse.down();
  await moveInFrames(middleHome.x + unit * 1.75, middleHome.y);
  const atTheEnd = await lineAt(
    5,
    "carried right past a block, the line stands at the end of the Storyboard, where the block would be let in after the last one",
  );
  assert.ok(
    atTheEnd > docked[2].x + docked[2].width - 6 && atTheEnd <= docked[2].x + docked[2].width,
    `carried right, the line is at the right edge of the block it passed, kept just inside it: ${atTheEnd} against ${docked[2].x + docked[2].width}`,
  );
  assert.ok(
    atTheEnd > docked[2].x + docked[2].width / 2 + 1,
    `carried right, the line is not in the middle of the block it passed: ${atTheEnd} against ${docked[2].x + docked[2].width / 2}`,
  );
  await page.keyboard.press("Escape");
  await page.mouse.up();
  assert.deepEqual(await blockBoxes(), docked, "Escape puts the one-second block back at once");
  assert.deepEqual(await boxLooks(), restLook, "neither cancelled drag leaves a block carried");
  assert.equal(await markers.count(), 0, "neither cancelled drag leaves a line");
  assert.equal(await playhead(), "3", "a cancelled drag moves no playhead");
  assert.deepEqual(
    (await blockStates()).map(({ selected }) => selected),
    ["false", "false", "true"],
    "a cancelled drag changes no selection",
  );
  assert.deepEqual(
    gestureCommands,
    ["director.storyboard.reorder"],
    "the two cancelled drags write nothing",
  );
  assert.deepEqual(readEditedStage(await state()), savedAfterReorder);

  await resizeHandle(1, "left").waitFor();
  const leftEdge = await center(resizeHandle(1, "left"));
  await page.mouse.move(leftEdge.x, leftEdge.y);
  await page.mouse.down();
  await moveInFrames(leftEdge.x - unit / 2, leftEdge.y);
  assert.deepEqual(gestureCommands, ["director.storyboard.reorder"]);
  await page.mouse.up();
  const closeToShape = (document, expected) => {
    const actual = shape(document);
    return actual.length === expected.length && actual.every(
      ([id, cameraId, start, duration], index) => {
        const [expectedId, expectedCamera, expectedStart, expectedDuration] = expected[index];
        return id === expectedId && cameraId === expectedCamera &&
          Math.abs(start - expectedStart) < 0.01 &&
          Math.abs(duration - expectedDuration) < 0.01;
      },
    );
  };
  const expectNearSavedShape = async (expected, label) => {
    const snapshot = await until(
      (snapshot) => closeToShape(readEditedStage(snapshot), expected),
      label,
    );
    const document = readEditedStage(snapshot);
    assertOnlyShotsChanged(document);
    return document;
  };
  const resized = [
    [secondId, secondShot.cameraId, 0, 1.5],
    [thirdId, lastShot.cameraId, 1.5, 1],
    [firstId, firstShot.cameraId, 2.5, 2],
  ];
  const insideSaved = await expectNearSavedShape(resized, "left handle ripples the blocks to its right");

  await resizeHandle(2, "right").waitFor();
  const beforeTerminal = await blockStates();
  const endEdge = await center(resizeHandle(2, "right"));
  await page.mouse.move(endEdge.x, endEdge.y);
  await page.mouse.down();
  await moveInFrames(endEdge.x + unit / 4, endEdge.y);
  await page.mouse.up();
  const extended = [...resized.slice(0, 2), [firstId, firstShot.cameraId, 2.5, 2.25]];
  const endSaved = await expectNearSavedShape(extended, "last edge extends the Storyboard");
  assert.deepEqual(gestureCommands, [
    "director.storyboard.reorder", "director.storyboard.resize", "director.storyboard.resize",
  ]);
  await resizeHandle(2, "right").waitFor();
  assert.equal(await playhead(), "3", "a resize moves no playhead");
  const afterTerminal = await blockStates();
  await stageUndo.click();
  assert.deepEqual(await blockStates(), beforeTerminal);
  // While a block is carried, the controls that would change the Storyboard wait for
  // it: undo and redo, which each have a step to take here, by their buttons and by
  // their keys, and every block's delete button. All are back when the drag is over.
  assert.equal(await deleteBlock.count(), 3, "a block at rest has its delete button");
  assert.equal(await stageUndo.isEnabled(), true);
  assert.equal(await stageRedo.isEnabled(), true);
  const carried = await center(blocks.last());
  await page.mouse.move(carried.x, carried.y);
  await page.mouse.down();
  await moveInFrames(carried.x - 60, carried.y);
  assert.equal(await stageUndo.isDisabled(), true, "undo waits while a block is carried");
  assert.equal(await stageRedo.isDisabled(), true, "redo waits while a block is carried");
  assert.equal(
    await deleteBlock.count(),
    0,
    "no delete button is in the track while a block is carried",
  );
  await page.keyboard.press("Control+z");
  await page.keyboard.press("Control+Shift+z");
  assert.deepEqual(
    await blockStates(),
    beforeTerminal,
    "the undo and redo keys do nothing while a block is carried",
  );
  await page.keyboard.press("Escape");
  await page.mouse.up();
  assert.equal(await stageUndo.isEnabled(), true, "undo is back once the drag is over");
  assert.equal(await stageRedo.isEnabled(), true, "redo is back once the drag is over");
  assert.equal(await deleteBlock.count(), 3);
  // Flat against the left edge of the track, with its centre still to the right of the
  // first block's centre (0.9 s against 0.75 s), the two-second block is let in first
  // all the same, and the line stands at the start of the track.
  const wideHome = await center(blocks.last());
  await page.mouse.move(wideHome.x, wideHome.y);
  await page.mouse.down();
  await moveInFrames(wideHome.x - unit * 2.6, wideHome.y);
  await settledBoxes((shown) => Math.abs(shown[2].x - markerTrack.x) <= 1);
  within(
    (await blockBoxes())[2].x,
    markerTrack.x,
    "the two-second block is flat against the left edge of the track",
  );
  await lineAt(
    0,
    "flat against the left edge, the block is let in first although its centre is to the right of the first block's centre",
  );
  await page.keyboard.press("Escape");
  await page.mouse.up();
  assert.deepEqual(await blockStates(), beforeTerminal, "that Escape puts the block back");
  await stageRedo.click();
  assert.deepEqual(await blockStates(), afterTerminal);
  assert.equal(gestureCommands.length, 3, "local undo and redo stay in the draft");
  page.off("request", observeMoves);

  // A save the server refuses takes the order and the playhead back together. While the
  // editor is open, the same document is changed through the HTTP command endpoint, as
  // an Agent would change it. The editor still holds the version from before that
  // change, so the reorder the next drag ends in is refused as a conflict instead of
  // overwriting it. The one-second block is carried to the end of the track.
  const beforeRefusedReorder = director(await state(), itemId).document;
  assert.equal(
    (
      await send(
        "director.apply",
        {
          document: {
            ...payloadOf(beforeRefusedReorder),
            data: { ...beforeRefusedReorder.data, duration: 8 },
          },
        },
        [version(beforeRefusedReorder)],
      )
    ).status,
    "applied",
  );
  const orderBefore = [secondId, thirdId, firstId];
  await playheadSlider.fill("1");
  assert.equal(
    await activeBlock().getAttribute("data-block-id"),
    secondId,
    "the playhead is on the first block before the drag",
  );
  gestureCommands.length = 0;
  page.on("request", observeMoves);
  // The refused reply is held back, so the track is seen as the release left it: the
  // new order and the playhead at the dragged block's new start, before the server
  // has answered.
  const refusalReply = await holdReplies("director.storyboard.reorder");
  const oneSecondHome = await center(blocks.nth(1));
  const endHome = await center(blocks.last());
  await page.mouse.move(oneSecondHome.x, oneSecondHome.y);
  await page.mouse.down();
  await moveInFrames(endHome.x + 8, endHome.y);
  // Let go here and the one-second block is last: the line stands where the last block
  // ends, at the lengths the server stored for them, and not at the end of the track,
  // which lies a quarter of a second further right. The lengths came from drags of the
  // handles, so they are read and not assumed.
  const endOfStoryboard = endSaved.data.shots.reduce(
    (sum, { duration }) => sum + duration,
    0,
  );
  await lineAt(
    endOfStoryboard,
    "carried to the end, the line stands at the end of the last block, not at the end of the track",
  );
  assert.equal(await playhead(), "1", "the playhead keeps its time while the block is carried");
  await page.mouse.up();
  await refusalReply.reached;
  assert.deepEqual(
    (await blockStates()).map(({ id }) => id),
    [secondId, firstId, thirdId],
    "the release shows the new order while the save is in flight",
  );
  // The playhead went with the dragged block: its line stands on the block's new left
  // edge, and the outline is on the block there. The slider shows the time only to
  // the frame, so where the playhead is read from the line it draws.
  const playheadLineX = () =>
    timeline.locator(".cw-stage-track-playhead").evaluate((element) => {
      const { x, width } = element.getBoundingClientRect();
      return x + width / 2;
    });
  within(
    await playheadLineX(),
    (await blockBoxes())[2].x,
    "while the save is in flight, the playhead line stands where the dragged block now starts",
  );
  assert.equal(
    await activeBlock().getAttribute("data-block-id"),
    thirdId,
    "the outline is on the dragged block at its new start",
  );
  refusalReply.release();
  await refusalReply.released;
  await page.unroute("**/commands");
  await page.locator(".cw-stage-error").filter({ hasText: L.revisionConflict }).waitFor();
  page.off("request", observeMoves);
  assert.deepEqual(
    (await blockStates()).map(({ id }) => id),
    orderBefore,
    "the refused save puts the blocks back in the order they had",
  );
  assert.equal(
    await playhead(),
    "1",
    "the refused save puts the playhead back where it stood",
  );
  assert.equal(
    await activeBlock().getAttribute("data-block-id"),
    secondId,
    "the refused save puts the outline back on the block under that time",
  );
  assert.deepEqual(
    gestureCommands,
    ["director.storyboard.reorder"],
    "the refused save was attempted once",
  );
  assert.equal(await add.isEnabled(), true, "`+` is usable again after the refusal");
  const afterRefusal = director(await state(), itemId).document;
  assert.equal(afterRefusal.data.duration, 8, "the change made outside the editor stays");
  assert.deepEqual(shape(afterRefusal), shape(endSaved), "the refused save writes nothing");

  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await page.getByRole("button", { name: L.discardClose, exact: true }).click();
  await apply.waitFor({ state: "detached" });
  // The change made outside the editor is the project's latest step, so it is the first
  // one undo takes back. The Storyboard edits follow it, one step each. What is waited
  // for is the change itself, the main duration: the Storyboard it left as it was.
  await toolbarUndo.click();
  const takenBack = readEditedStage(await until(
    (snapshot) => readEditedStage(snapshot).data.duration === endSaved.data.duration,
    "a single undo takes back the change made outside the editor",
  ));
  assert.deepEqual(shape(takenBack), shape(endSaved), "that undo leaves the Storyboard as it was");
  assertOnlyShotsChanged(takenBack);
  await toolbarUndo.click();
  await expectSavedShape(shape(insideSaved), "a single undo restores the terminal resize");
  await toolbarUndo.click();
  await expectSavedShape(reordered, "a single undo restores all rippled positions");
  await toolbarUndo.click();
  await expectSavedShape(shape(startingStage), "a single undo restores the original order");
  await toolbarRedo.click();
  await expectSavedShape(reordered, "a single redo reapplies the reorder");
  await toolbarRedo.click();
  await expectSavedShape(shape(insideSaved), "a single redo reapplies the ripple");
  await toolbarRedo.click();
  await expectSavedShape(shape(endSaved), "a single redo reapplies the terminal resize");
  await reopenEditor();
  assert.deepEqual((await blockStates()).map(({ id }) => id), storedIds(endSaved));

  // The shared duration command changes the scale before the next resize.
  gestureCommands.length = 0;
  page.on("request", observeMoves);
  await durationInput.fill("6");
  await durationInput.press("Tab");
  // The duration command is asynchronous. Wait for block geometry to reflect
  // the acknowledged six-second scale before measuring pixels per second.
  await page.waitForFunction(() => {
    const block = document.querySelectorAll('[data-testid="director-stage-storyboard-block"]')[1];
    return block && Math.abs(parseFloat(block.parentElement.style.width) - 100 / 6) < 0.001;
  });

  // A drag that was cancelled is over: the block is back, let down, and nothing is
  // written. Until the mouse is let go, though, the press is still the track's own.
  // The main timeline is now longer than the Storyboard, so the lane has an empty
  // stretch after its last block: there the pointer is over the lane itself, whose
  // click moves the playhead. Above it lies the ruler, under the playhead's slider.
  // After each way of cancelling a drag the pointer goes to the empty stretch, and
  // then to the ruler, and is let go: the playhead, the block under it, the selection
  // and the stored document stay as they were, and nothing is written.
  const laneBox = await surface.boundingBox();
  const laneResting = await blockBoxes();
  const laneEmptyFrom = laneResting.at(-1).x + laneResting.at(-1).width;
  assert.ok(
    laneBox.x + laneBox.width - laneEmptyFrom > 40,
    `the lane has an empty stretch after its last block: ${laneBox.x + laneBox.width - laneEmptyFrom}px`,
  );
  const emptyLane = {
    x: (laneEmptyFrom + laneBox.x + laneBox.width) / 2,
    y: laneResting[0].y + laneResting[0].height / 2,
  };
  const rulerBox = await timeline.locator(".cw-stage-track-ruler-scale").boundingBox();
  const onRuler = { x: emptyLane.x, y: rulerBox.y + rulerBox.height / 2 };
  // Where the pointer is let go is what it is called here: the lane itself, under no
  // block; and the ruler, where the pointer meets the playhead's own slider.
  for (const [where, point, owner] of [
    ["the empty lane", emptyLane, ".cw-stage-track-lane"],
    ["the ruler", onRuler, ".cw-stage-playhead-slider"],
  ])
    assert.equal(
      await page.evaluate(
        ([x, y, owner]) =>
          !!document.elementFromPoint(x, y)?.closest(owner) &&
          !document.elementFromPoint(x, y)?.closest('[data-testid="director-stage-storyboard-block"]'),
        [point.x, point.y, owner],
      ),
      true,
      `where the pointer is let go is ${where}, and no block`,
    );
  const beforeCancelledRelease = readEditedStage(await state());
  await playheadSlider.fill("1");
  /** What letting go could change, as it is now. */
  const afterLettingGo = async () => ({
    playhead: await playhead(),
    under: (await activeBlock().count())
      ? await activeBlock().getAttribute("data-block-id")
      : null,
    selected: (await blockStates()).map(({ selected }) => selected),
    sent: [...gestureCommands],
  });
  const beforeLettingGo = await afterLettingGo();
  const carriedHome = await center(blocks.first());
  // Carried past the one-second block after it: there letting go would change the
  // order, and the line stands where the block after that one begins, in the gap the
  // carried block would be let into.
  const carriedBy = laneBox.width * 0.25;
  const cancelledWays = [
    ["Escape", () => page.keyboard.press("Escape")],
    [
      "a cancelled pointer",
      () =>
        blocks.first().dispatchEvent("pointercancel", {
          pointerId: 1,
          pointerType: "mouse",
          isPrimary: true,
        }),
    ],
    [
      "a window that loses its focus",
      () => page.evaluate(() => window.dispatchEvent(new Event("blur"))),
    ],
  ];
  const afterCancelled = [];
  for (const [how, cancel] of cancelledWays) {
    for (const [where, point] of [
      ["the empty lane", emptyLane],
      ["the ruler", onRuler],
    ]) {
      await page.mouse.move(carriedHome.x, carriedHome.y);
      await page.mouse.down();
      await moveInFrames(carriedHome.x + carriedBy, carriedHome.y);
      const carried = await settledBoxes(
        (shown) => Math.abs(shown[0].x - (laneResting[0].x + carriedBy)) <= 1,
      );
      within(carried[0].x, laneResting[0].x + carriedBy, `${how}: the block is carried`);
      const line = await markers.boundingBox();
      assert.ok(line, `${how}: a line says where the carried block would be let in`);
      within(
        line.x + line.width / 2,
        laneBox.x + (beforeCancelledRelease.data.shots[2].start / beforeCancelledRelease.data.duration) * laneBox.width,
        `${how}: letting go here would change the order`,
      );
      await cancel();
      assert.deepEqual(await blockBoxes(), laneResting, `${how} puts the carried block back at once`);
      assert.deepEqual(await boxLooks(), restLook, `${how} lets the block down`);
      assert.equal(await markers.count(), 0, `${how} takes the line away`);
      await moveInFrames(point.x, point.y);
      await page.mouse.up();
      afterCancelled.push([how, where, await afterLettingGo()]);
      // The next drag starts from the same playhead, so each release is read on its own.
      await playheadSlider.fill("1");
    }
  }
  assert.deepEqual(
    afterCancelled,
    cancelledWays.flatMap(([how]) =>
      ["the empty lane", "the ruler"].map((where) => [how, where, beforeLettingGo])),
    "after a cancelled drag, letting go on the empty lane or on the ruler moves no playhead, selects nothing and writes nothing",
  );
  assert.deepEqual(
    readEditedStage(await state()),
    beforeCancelledRelease,
    "a cancelled drag, let go on the lane or on the ruler, writes nothing",
  );

  const longerUnit = (await blocks.nth(1).boundingBox()).width;
  const expectedTerminalDuration = endSaved.data.shots[2].duration + 0.5;
  const longerEnd = await center(resizeHandle(2, "right"));
  await page.mouse.move(longerEnd.x, longerEnd.y);
  await page.mouse.down();
  await moveInFrames(longerEnd.x + longerUnit / 2, longerEnd.y);
  await page.mouse.up();
  const longerSaved = await until(
    (snapshot) => {
      const { data } = readEditedStage(snapshot);
      return data.duration === 6 && Math.abs(data.shots[2].duration - expectedTerminalDuration) < 0.01;
    },
    "terminal resize uses the acknowledged timeline duration",
  );
  assert.deepEqual(gestureCommands, ["director.duration.set", "director.storyboard.resize"]);
  assert.deepEqual(
    storedWithoutShots(readEditedStage(longerSaved)),
    { ...storedWithoutShots(startingStage), duration: 6 },
  );
  page.off("request", observeMoves);
  await resizeHandle(2, "right").waitFor();
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });
  await toolbarUndo.click();
  await until((snapshot) => {
    const document = readEditedStage(snapshot);
    return document.data.duration === 6 && JSON.stringify(shape(document)) === JSON.stringify(shape(endSaved));
  }, "one undo restores the cut independently of the main duration");
  await toolbarUndo.click();
  const restored = await until((snapshot) => {
    const document = readEditedStage(snapshot);
    return document.data.duration === endSaved.data.duration &&
      JSON.stringify(shape(document)) === JSON.stringify(shape(endSaved));
  }, "a second undo restores the prior main duration");
  assertOnlyShotsChanged(readEditedStage(restored));

  // ─── The preview source ───
  // A third Director Stage, stored through the HTTP command endpoint the way an Agent
  // stores one. Its two cameras are told apart by what they look at: one faces a green
  // marker; the other stands beside it and faces a magenta marker behind the first
  // camera's back. Each camera sees one marker and none of the other.
  const ON_MARKER = "cam-on-marker";
  const AWAY = "storyboard";
  const cameraOption = (id) => `camera:${id}`;
  const previewDocumentId = crypto.randomUUID();
  const previewItemId = crypto.randomUUID();
  const rig = (id, name, position, target) => ({
    id,
    name,
    aspectRatio: "16:9",
    channels: source.data.cameras[0].channels,
    keyframes: [],
    pose: { position, target, fov: 45 },
  });
  const markerBox = (id, name, color, x, z) => ({
    id,
    kind: "box",
    name,
    color,
    visible: true,
    locked: false,
    opacity: 1,
    position: { x, y: 0, z },
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 2, y: 2, z: 2 },
    keyframes: [],
    motionClips: [],
  });
  assert.equal(
    (
      await send("editor.create", {
        document: {
          ...payloadOf(source),
          id: previewDocumentId,
          revision: 1,
          inputConnections: [],
          data: {
            ...source.data,
            duration: 6,
            cameraSource: "camera",
            activeCameraId: ON_MARKER,
            shots: [],
            cameras: [
              rig(ON_MARKER, L.onMarker, { x: 0, y: 1, z: 5 }, { x: 0, y: 1, z: 0 }),
              rig(AWAY, L.away, { x: 4, y: 1, z: 5 }, { x: 8, y: 1, z: 5 }),
            ],
            objects: [
              markerBox("green", "Green marker", "#00ff00", 0, 0),
              {
                ...markerBox("magenta", "Magenta marker", "#ff00ff", 8, 5),
                keyframes: [4, 6].map((time) => ({
                  id: `magenta-at-${time}`,
                  time,
                  value: {
                    position: { x: 8, y: 0, z: 5 },
                    rotation: { x: 0, y: 0, z: 0 },
                    scale: { x: 2, y: time === 4 ? 2 : 1, z: 2 },
                  },
                })),
              },
            ],
            // The first apply of a stage pins a poster still, so the document this one
            // is built from holds one. This stage starts without any still.
            stills: [],
          },
        },
      })
    ).status,
    "applied",
  );
  assert.equal(
    (
      await send("canvas.show", {
        item: {
          id: previewItemId,
          projectId,
          kind: "external",
          title: "Preview stage",
          position: { x: 1700, y: 262 },
          width: 340,
          height: 180,
          zIndex: 0,
          locked: false,
          parentId: null,
          binding: {
            role: "editor",
            objectRef: {
              objectType: "editor_document",
              id: previewDocumentId,
              kind: "director",
            },
          },
        },
      })
    ).status,
    "applied",
  );
  await page.reload();
  await page.getByText(L.saved, { exact: true }).waitFor();
  const previewNode = page.locator(
    `.react-flow__node[data-id="${previewItemId}"]`,
  );
  const previewDocument = async () =>
    director(await state(), previewItemId).document;
  /** The persisted preview stage, once the timeline also shows `count` blocks. */
  const storedPreview = async (count, label) => {
    const document = director(
      await until(
        (snapshot) =>
          (director(snapshot, previewItemId).document?.data.shots ?? []).length ===
          count,
        label,
      ),
      previewItemId,
    ).document;
    await blocks.nth(count - 1).waitFor();
    return document;
  };
  const openPreview = async () => {
    const collapse = page.getByRole("button", {
      name: L.collapseAssistant,
      exact: true,
    });
    if (await collapse.isVisible()) await collapse.click();
    await previewNode.click();
    await page.getByRole("button", { name: L.openStage, exact: true }).click();
    await apply.waitFor();
    await dynamicPreview.click();
    await timeline.waitFor();
  };
  const previewSource = page.getByRole("combobox", {
    name: L.previewSource,
    exact: true,
  });
  const editCamera = page.getByRole("combobox", {
    name: L.editCamera,
    exact: true,
  });
  const scene = page.locator(".cw-stage-scene canvas").first();
  /** What the selectors show. The inspector can hold two, and they agree. */
  const shownSource = async () => {
    const values = await previewSource.evaluateAll((elements) =>
      elements.map((element) => element.value),
    );
    assert.ok(
      values.length === 1 || values.length === 2,
      `one or two selectors, not ${values.length}`,
    );
    assert.equal(new Set(values).size, 1, `the selectors agree: ${values}`);
    return values[0];
  };
  const previewOptions = () =>
    previewSource.first().evaluate((select) =>
      [...select.options].map((option) => ({
        value: option.value,
        label: option.textContent,
        disabled: option.disabled,
      })),
    );
  /** Let the viewport draw what the latest state asks for before it is read. */
  const settle = () =>
    page.evaluate(
      () =>
        new Promise((resolve) =>
          requestAnimationFrame(() =>
            requestAnimationFrame(() => requestAnimationFrame(resolve)),
          ),
        ),
    );
  /** Of a canvas or an image, the pixels between two shares of its width that are each
   * marker's colour. The stage itself is grey and dark, so it has none of either. */
  const markerPixels = (locator, fromX = 0, toX = 1) =>
    locator.evaluate(
      (element, { fromX, toX }) =>
        new Promise((resolve, reject) => {
          const image = new Image();
          image.onload = () => {
            const copy = document.createElement("canvas");
            copy.width = image.naturalWidth;
            copy.height = image.naturalHeight;
            const context = copy.getContext("2d");
            context.drawImage(image, 0, 0);
            const { data } = context.getImageData(0, 0, copy.width, copy.height);
            const left = Math.floor(copy.width * fromX);
            const right = Math.ceil(copy.width * toX);
            let green = 0;
            let magenta = 0;
            for (let y = 0; y < copy.height; y += 1)
              for (let x = left; x < right; x += 1) {
                const offset = (y * copy.width + x) * 4;
                const red = data[offset];
                const g = data[offset + 1];
                const b = data[offset + 2];
                if (g - Math.max(red, b) > 40) green += 1;
                if (Math.min(red, b) - g > 40) magenta += 1;
              }
            resolve({ pixels: (right - left) * copy.height, green, magenta });
          };
          image.onerror = () => reject(new Error("the picture did not decode"));
          image.src = element.toDataURL ? element.toDataURL() : element.src;
        }),
      { fromX, toX },
    );
  /** Which camera made a picture. A camera is recognized only when its marker fills
   * more than 5% of the picture and the other marker is absent from it. */
  const cameraOf = (counts, what) => {
    if (counts.green / counts.pixels > 0.05 && counts.magenta / counts.pixels < 0.001)
      return ON_MARKER;
    if (counts.magenta / counts.pixels > 0.05 && counts.green / counts.pixels < 0.001)
      return AWAY;
    return `${what} shows neither marker on its own (green ${counts.green}, magenta ${counts.magenta} of ${counts.pixels} pixels)`;
  };
  const pipCanvas = page.locator(".cw-stage-pipcanvas");
  /** The picture the preview source shows. The viewfinder fills the viewport with
   * it; otherwise the camera-preview frame holds it. The viewport itself is the
   * director's own view and shows no camera, so it is read only in the viewfinder. */
  const viewportShows = async () => {
    await settle();
    if (await page.locator(".cw-stage-console.is-viewfinder").count())
      return cameraOf(await markerPixels(scene), "the viewfinder");
    assert.equal(
      await pipCanvas.isVisible(),
      true,
      "the camera preview is open where the preview source is to be read",
    );
    return cameraOf(await markerPixels(pipCanvas), "the camera preview");
  };
  const scrub = async (value) => {
    await playheadSlider.fill(value);
    assert.equal(await playhead(), value);
  };
  const scrubLane = timeline
    .locator('.cw-stage-track-row:not([data-track-kind="shots"]) .cw-stage-track-lane')
    .first();
  /** Click a lane that holds no block, so the click only moves the playhead. */
  const clickLane = async (fraction) => {
    const bounds = await scrubLane.boundingBox();
    await page.mouse.click(
      bounds.x + bounds.width * fraction,
      bounds.y + bounds.height / 2,
    );
  };

  await openPreview();

  // 1. Storyboard comes first, then every camera in stored order, each by its current
  //    name. The selector opens on the source the document stores.
  assert.deepEqual(
    (await previewOptions()).map((option) => [option.value, option.label]),
    [
      ["storyboard", L.previewStoryboard],
      [cameraOption(ON_MARKER), L.onMarker],
      [cameraOption(AWAY), L.away],
    ],
  );
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal(await viewportShows(), ON_MARKER);

  // 2. With no block the Storyboard cannot be previewed. Its option is disabled, the
  //    selector names the reason where a pointer and assistive technology read it, and
  //    a disabled option is never the selected one.
  assert.equal((await previewOptions())[0].disabled, true);
  assert.equal(
    await previewSource.first().getAttribute("title"),
    L.storyboardEmpty,
  );
  const emptyReasonId = await previewSource
    .first()
    .getAttribute("aria-describedby");
  assert.ok(emptyReasonId, "the selector points at the reason");
  assert.equal(
    (await page.locator(`[id="${emptyReasonId}"]`).textContent()).trim(),
    L.storyboardEmpty,
  );
  assert.equal(await shownSource(), cameraOption(ON_MARKER));

  // The export dialog owns its own source, but with no block it opens on the camera the
  // preview shows, which here is not the one the document stores as active.
  await previewSource.first().selectOption(cameraOption(AWAY));
  assert.equal(await shownSource(), cameraOption(AWAY));
  assert.equal(await viewportShows(), AWAY);
  await page.getByRole("button", { name: L.renderMp4, exact: true }).click();
  const exportDialog = page.locator(".cw-stage-export");
  // The dialog's select is named by its wrapping label, which also holds the option text.
  const exportSource = exportDialog.getByLabel(L.exportSourceLabel);
  await exportSource.waitFor();
  assert.equal(
    await exportSource.inputValue(),
    AWAY,
    "the dialog opens on the camera being previewed",
  );
  await exportDialog.getByRole("button", { name: L.exportCancel }).last().click();
  await exportDialog.waitFor({ state: "detached" });

  // The first add makes the Storyboard previewable and chooses nothing: the preview
  // stays on the camera it was on, and so does the picture.
  await previewSource.first().selectOption(cameraOption(ON_MARKER));
  await openChooser();
  await chooser.getByRole("button", { name: L.onMarker, exact: true }).click();
  const previewFirst = await storedPreview(1, "first preview block persisted");
  assert.deepEqual(storedBlocks(previewFirst), [[ON_MARKER, 0, 2]]);
  assert.equal((await previewOptions())[0].disabled, false);
  assert.equal(
    await previewSource.first().getAttribute("aria-describedby"),
    null,
    "nothing is refused once a block exists",
  );
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal(await viewportShows(), ON_MARKER);
  await openChooser();
  await chooser.getByRole("button", { name: L.away, exact: true }).click();
  const previewTwo = await storedPreview(2, "second preview block persisted");
  // Two blocks of two seconds: the Storyboard ends at four seconds of a six-second timeline.
  assert.deepEqual(storedBlocks(previewTwo), [
    [ON_MARKER, 0, 2],
    [AWAY, 2, 2],
  ]);
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal(await viewportShows(), ON_MARKER);

  // Renaming a camera renames its option: the name is read from the camera, not copied
  // into the option. The camera is picked through its block, which selects it without
  // writing anything, and the rename is undone again.
  await blocks.nth(1).click();
  assert.equal(await editCamera.inputValue(), AWAY);
  await cameraNameInput.fill(L.renamedAway);
  assert.equal((await previewOptions())[2].label, L.renamedAway);
  assert.equal(await shownSource(), cameraOption(ON_MARKER), "a rename chooses no source");
  await stageUndo.click();
  assert.equal((await previewOptions())[2].label, L.away);
  assert.equal(
    (await previewDocument()).revision,
    previewTwo.revision,
    "a block click, a rename and its undo leave the stored document alone",
  );
  // Choosing a camera to edit is not a document edit: neither selector moves.
  await editCamera.selectOption(ON_MARKER);
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal((await previewDocument()).revision, previewTwo.revision);

  // 3. With the Storyboard as the preview, scrubbing shows each block's camera.
  const sliderMax = await playheadSlider.getAttribute("max");
  await previewSource.first().selectOption("storyboard");
  assert.equal(await shownSource(), "storyboard");
  assert.equal(
    (await previewDocument()).revision,
    previewTwo.revision,
    "switching the preview source is not an edit",
  );
  await scrub("1");
  assert.equal(await viewportShows(), ON_MARKER);
  await scrub("3");
  assert.equal(await viewportShows(), AWAY);
  // Past the Storyboard's end the preview stays on the final block's camera. The
  // viewport is the director's own view of the live scene and holds no picture, so
  // the held frame is read from the preview surfaces alone.
  await scrub("4");
  assert.equal(await viewportShows(), AWAY);
  await scrub("6");
  assert.equal(await viewportShows(), AWAY);
  const assertHeld = async (read, surface) => {
    await scrub("4");
    const endpoint = await read();
    assert.equal(cameraOf(endpoint, surface), AWAY);
    await scrub("6");
    assert.deepEqual(await read(), endpoint, `${surface} holds the exact endpoint frame`);
  };
  const tailPipToggle = page.getByRole("button", { name: L.cameraPreview, exact: true });
  if ((await tailPipToggle.getAttribute("aria-expanded")) === "false") await tailPipToggle.click();
  await assertHeld(async () => {
    await settle();
    return markerPixels(pipCanvas);
  }, "picture-in-picture");
  const tailViewfinder = page.getByRole("button", { name: L.viewfinder, exact: true });
  await assertHeld(async () => {
    await tailViewfinder.click();
    await settle();
    const frame = await markerPixels(scene);
    await tailViewfinder.click();
    return frame;
  }, "viewfinder");
  // The marker has shrunk at the live playhead. Click its upper edge as held in
  // the viewfinder, outside the object that a live-frame raycast would see.
  await tailViewfinder.click();
  await settle();
  const markerPoint = await scene.evaluate((canvas) => {
    const copy = document.createElement("canvas");
    copy.width = canvas.width;
    copy.height = canvas.height;
    const context = copy.getContext("2d");
    context.drawImage(canvas, 0, 0);
    const { data } = context.getImageData(0, 0, copy.width, copy.height);
    for (let y = 0; y < copy.height; y++) {
      let left = copy.width;
      let right = 0;
      for (let x = 0; x < copy.width; x++) {
        const i = (y * copy.width + x) * 4;
        if (Math.min(data[i], data[i + 2]) - data[i + 1] > 40) {
          left = Math.min(left, x);
          right = x;
        }
      }
      if (right - left > copy.width * 0.06) {
        const rect = canvas.getBoundingClientRect();
        return {
          x: rect.left + ((left + right) / 2 / copy.width) * rect.width,
          y: rect.top + ((y + 6) / copy.height) * rect.height,
        };
      }
    }
    return null;
  });
  assert.ok(markerPoint, "the held viewfinder shows a selectable marker");
  await page.mouse.click(markerPoint.x, markerPoint.y);
  await tailViewfinder.click();
  assert.equal(
    await page.locator(".cw-stage-right-tree").getByRole("button", {
      name: "Magenta marker", exact: true,
    }).getAttribute("aria-selected"),
    "true",
    "viewfinder selection uses the held scene and camera",
  );
  // A camera selection keeps the object's green transform handle out of pixel checks.
  await blocks.nth(0).click();
  await previewSource.first().selectOption(cameraOption(ON_MARKER));
  await page.getByRole("tab", { name: L.camerasTab, exact: true }).click();
  await page.getByRole("button", { name: text(L.splitPreview, { name: L.onMarker }), exact: true }).click();
  await page.locator(".cw-stage-split-tabs")
    .getByRole("tab", { name: L.exportSourceStoryboard, exact: true }).click();
  await assertHeld(async () => {
    await settle();
    return markerPixels(scene, 0.55, 1);
  }, "split Storyboard tab");
  await page.getByRole("button", { name: L.splitExit, exact: true }).click();
  await tailPipToggle.click();
  await previewSource.first().selectOption("storyboard");
  await assertHeld(async () => {
    await page.getByRole("button", { name: L.screenshot, exact: true }).click();
    await page.getByRole("button", { name: L.shotMaterials, exact: true }).click();
    const image = page.locator(".cw-stage-drawer-list img").first();
    await image.waitFor();
    const result = await markerPixels(image);
    await page.locator(".cw-stage-drawer-toolbar").getByRole("checkbox").check();
    await page.getByRole("button", { name: L.deleteSelectedStills, exact: true }).click();
    await page.getByText(L.stillEmpty, { exact: true }).waitFor();
    await page.getByRole("button", { name: L.closeDrawer, exact: true }).click();
    return result;
  }, "captured still");
  // The camera preview was closed for the still. The preview source is read in the
  // preview from here on, so it opens again.
  await tailPipToggle.click();
  // The main timeline is not the preview's to change.
  assert.equal(await playheadSlider.getAttribute("max"), sliderMax);
  assert.equal(await durationInput.inputValue(), "6");
  assert.equal(sliderMax, "6");

  // 4. Pinned to one camera, the preview ignores the Storyboard: not the block under the
  //    playhead, not a block the user selects, not the playhead, not a block being added.
  await previewSource.first().selectOption(cameraOption(ON_MARKER));
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal(
    await viewportShows(),
    ON_MARKER,
    "the block under the playhead names the other camera",
  );
  await blocks.nth(1).click();
  assert.equal(await editCamera.inputValue(), AWAY);
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal(await viewportShows(), ON_MARKER);
  for (const at of ["0.5", "1", "2", "3", "4", "5.5"]) {
    await scrub(at);
    assert.equal(await shownSource(), cameraOption(ON_MARKER), `the selector at ${at} s`);
    assert.equal(await viewportShows(), ON_MARKER, `the picture at ${at} s`);
  }
  await openChooser();
  await chooser.getByRole("button", { name: L.onMarker, exact: true }).click();
  const previewThree = await storedPreview(3, "third preview block persisted");
  assert.deepEqual(storedBlocks(previewThree), [
    [ON_MARKER, 0, 2],
    [AWAY, 2, 2],
    [ON_MARKER, 4, 2],
  ]);
  assert.equal(await shownSource(), cameraOption(ON_MARKER), "an added block chooses no source");
  assert.equal(await viewportShows(), ON_MARKER);
  assert.equal(await add.isEnabled(), false, "the track is now full");

  // 5. Moving or playing the playhead changes neither the selected block, nor the
  //    selected camera in the scene tree and the inspector, nor what has focus.
  await previewSource.first().selectOption("storyboard");
  await blocks.nth(0).click();
  const selection = async () => ({
    blocks: (await blockStates()).map((block) => block.selected),
    // The selected row's name: its text without the decorative icon, which is
    // hidden from assistive technology.
    tree: await page
      .locator(".cw-stage-right-tree [aria-selected]")
      .evaluateAll((elements) =>
        elements
          .filter((element) => element.getAttribute("aria-selected") === "true")
          .map((element) => {
            const named = element.cloneNode(true);
            named
              .querySelectorAll('[aria-hidden="true"]')
              .forEach((icon) => icon.remove());
            return named.textContent.trim();
          }),
      ),
    inspector: await inspectorCamera(),
    editCamera: await editCamera.inputValue(),
  });
  const focused = () =>
    page.evaluate(() =>
      document.activeElement?.getAttribute("aria-label"),
    );
  const kept = { blocks: ["true", "false", "false"], tree: [L.onMarker], inspector: L.onMarker, editCamera: ON_MARKER };
  assert.deepEqual(await selection(), kept, "the starting point: block one and its camera");
  // By pointer: clicks on a lane that holds no block move the playhead across every
  // block and back.
  for (const fraction of [0.95, 0.5, 0.05, 0.7]) {
    await clickLane(fraction);
    assert.deepEqual(await selection(), kept, `after a lane click at ${fraction}`);
  }
  // By playback: the playhead advances on its own while an inspector input has focus.
  await scrub("0");
  await page.getByRole("button", { name: L.playAction, exact: true }).click();
  await cameraNameInput.click();
  assert.equal(await focused(), L.cameraName);
  await page.waitForFunction(
    () =>
      Number(document.querySelector(".cw-stage-playhead-slider")?.value) > 4.3,
    null,
    { polling: 50 },
  );
  assert.deepEqual(await selection(), kept, "while the playhead crosses two cuts");
  assert.equal(
    await focused(),
    L.cameraName,
    "the inspector input keeps focus while the playhead moves",
  );
  // Playback runs to the main duration and stops there, whatever the preview source.
  await page.waitForFunction(
    () => document.querySelector(".cw-stage-playhead-slider")?.value === "6",
    null,
    { polling: 50 },
  );
  await settle();
  assert.equal(await playhead(), "6");
  assert.deepEqual(await selection(), kept, "when playback ends");
  assert.equal(await focused(), L.cameraName);

  // 6. None of that was an edit. The stored document is what the last add left, the
  //    local history holds nothing on top of that add, and the draft is still the saved
  //    document: the editor closes without asking to apply anything.
  const settled = JSON.stringify(await previewDocument());
  assert.equal(settled, JSON.stringify(previewThree));
  await stageUndo.click();
  await blocks.nth(2).waitFor({ state: "detached" });
  assert.deepEqual(
    (await blockStates()).map((block) => block.id),
    storedIds(previewTwo),
    "one undo removes exactly the last added block",
  );
  await stageRedo.click();
  await blocks.nth(2).waitFor();
  assert.equal(
    JSON.stringify(await previewDocument()),
    settled,
    "an undo and a redo inside the editor write nothing",
  );
  await page.getByRole("button", { name: L.shotMaterials, exact: true }).click();
  assert.equal(
    (await page.locator(".cw-stage-drawer-count").textContent()).trim(),
    "0",
    "no still was captured",
  );
  await page.getByRole("button", { name: L.closeDrawer, exact: true }).click();
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });
  assert.equal(
    JSON.stringify(await previewDocument()),
    settled,
    "the stored document is unchanged from the last add on",
  );

  // ─── Every camera surface follows the preview source; a tree row only selects ───
  await openPreview();

  // ─── A camera row in the scene tree selects and nothing more ───
  // Clicking a camera's row, or its viewpoint's, selects it: the inspector follows
  // and the tree marks the row. It neither moves the preview nor writes the stored
  // active camera, while the preview shows a camera and while it shows the
  // Storyboard. Preview and selection are two states; the preview is chosen in its
  // own selector alone.
  const treeCameraRow = (name) =>
    page
      .locator(".cw-stage-right-tree")
      .getByRole("button", { name, exact: true });
  /** The viewpoint row under a camera's row in the scene tree. */
  const viewpointRowOf = (cameraName) =>
    page
      .locator('.cw-stage-right-tree div[role="group"]')
      .filter({ has: page.getByRole("button", { name: cameraName, exact: true }) })
      .last()
      .locator(".cw-stage-camera-tree-row-child button");
  /** The camera each marked row belongs to, and whether it is the camera's own row
   * or its viewpoint's. The rows' icons are decoration and are left out. */
  const markedCameraRows = () =>
    page
      .locator(
        ".cw-stage-right-tree .cw-stage-camera-tree-row, .cw-stage-right-tree .cw-stage-camera-tree-row-child",
      )
      .evaluateAll((rows) =>
        rows.flatMap((row) => {
          const button = row.querySelector("button");
          if (button?.getAttribute("aria-selected") !== "true") return [];
          const name = (element) =>
            element.textContent.replace(/[◉⊙]/g, "").trim();
          const viewpoint = row.classList.contains(
            "cw-stage-camera-tree-row-child",
          );
          const camera = viewpoint
            ? name(row.parentElement.querySelector(".cw-stage-camera-tree-row button"))
            : name(button);
          return [viewpoint ? `${camera} viewpoint` : camera];
        }),
      );
  assert.equal(
    await stageUndo.isEnabled(),
    false,
    "the reopened editor holds no local history",
  );
  const revisionBefore = (await previewDocument()).revision;
  // (a) The preview shows one camera. Clicking the other camera selects it and
  // leaves the preview where it is.
  await previewSource.first().selectOption(cameraOption(ON_MARKER));
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal(await viewportShows(), ON_MARKER);
  await treeCameraRow(L.away).click();
  assert.deepEqual(
    await markedCameraRows(),
    [L.away],
    "the scene tree: the clicked camera is the row selected",
  );
  assert.equal(await editCamera.inputValue(), AWAY, "the scene tree: the inspector follows the selection");
  assert.equal(
    await shownSource(),
    cameraOption(ON_MARKER),
    "the scene tree: the selector stays on the previewed camera",
  );
  assert.equal(
    await viewportShows(),
    ON_MARKER,
    "the scene tree: the picture stays on the previewed camera",
  );
  // The camera's viewpoint is selected the same way, and nothing else moves.
  await viewpointRowOf(L.away).click();
  assert.deepEqual(
    await markedCameraRows(),
    [`${L.away} viewpoint`],
    "the scene tree: a viewpoint click marks the viewpoint row alone",
  );
  assert.equal(await editCamera.inputValue(), AWAY, "the scene tree: the viewpoint's camera stays the one edited");
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal(await viewportShows(), ON_MARKER);
  assert.equal(
    await stageUndo.isEnabled(),
    false,
    "the scene tree: a selection writes no history",
  );
  assert.equal(
    (await previewDocument()).revision,
    revisionBefore,
    "the scene tree: a selection leaves the stored document alone",
  );

  // (b) The preview is the Storyboard. The same click selects, and leaves picture
  // and selector alone.
  await previewSource.first().selectOption("storyboard");
  await scrub("1");
  assert.equal(await shownSource(), "storyboard");
  assert.equal(await viewportShows(), ON_MARKER, "the block under the playhead");
  await treeCameraRow(L.onMarker).click();
  assert.deepEqual(
    await markedCameraRows(),
    [L.onMarker],
    "the scene tree under the Storyboard: the clicked camera is the row selected",
  );
  assert.equal(await editCamera.inputValue(), ON_MARKER);
  assert.equal(
    await shownSource(),
    "storyboard",
    "the scene tree: the selector stays on the Storyboard",
  );
  assert.equal(
    await viewportShows(),
    ON_MARKER,
    "the scene tree: the picture stays on the Storyboard",
  );
  assert.equal(
    await stageUndo.isEnabled(),
    false,
    "the scene tree: no camera was written and there is nothing to undo",
  );
  assert.equal(
    (await previewDocument()).revision,
    revisionBefore,
    "the scene tree: the stored active camera is not written",
  );
  const viewfinderButton = page.getByRole("button", {
    name: L.viewfinder,
    exact: true,
  });
  const previewToggleButton = page.getByRole("button", {
    name: L.cameraPreview,
    exact: true,
  });
  // The viewfinder and the camera preview show the preview source's camera. The
  // viewfinder is a mode of its own without the timeline, so the playhead is set
  // before each look through it.
  await previewSource.first().selectOption("storyboard");
  for (const [at, camera] of [["1", ON_MARKER], ["3", AWAY]]) {
    await scrub(at);
    await viewfinderButton.click();
    assert.equal(await viewportShows(), camera, `the viewfinder at ${at} s`);
    await viewfinderButton.click();
  }
  // The preview toggle collapses and expands the preview in place.
  assert.equal(await previewToggleButton.getAttribute("aria-expanded"), "true");
  await scrub("1");
  assert.equal(
    cameraOf(await markerPixels(page.locator(".cw-stage-pipcanvas")), "the camera preview"),
    ON_MARKER,
  );
  await scrub("3");
  assert.equal(
    cameraOf(await markerPixels(page.locator(".cw-stage-pipcanvas")), "the camera preview"),
    AWAY,
  );
  await previewToggleButton.click();
  // The split view's Storyboard tab samples the Storyboard itself. The left pane is
  // the director's own view and carries no camera, so only the pane is read.
  await previewSource.first().selectOption(cameraOption(ON_MARKER));
  await page.getByRole("tab", { name: L.camerasTab, exact: true }).click();
  await page
    .getByRole("button", { name: text(L.splitPreview, { name: L.onMarker }), exact: true })
    .click();
  const splitTabs = page.locator(".cw-stage-split-tabs");
  await splitTabs.getByRole("tab", { name: L.exportSourceStoryboard, exact: true }).click();
  for (const [at, right] of [["1", ON_MARKER], ["3", AWAY]]) {
    await scrub(at);
    await settle();
    assert.equal(
      cameraOf(await markerPixels(scene, 0.55, 1), "the split pane"),
      right,
      `the Storyboard tab shows the block's camera at ${at} s`,
    );
  }
  await page.getByRole("button", { name: L.splitExit, exact: true }).click();

  // Dragging the viewport turns the director's own view of the stage. It is no
  // camera's pose: every camera keeps its pose, the previewed one included, and
  // nothing is written, so there is nothing to undo. Each camera's pose is read
  // back from the inspector.
  const poseOf = async (cameraId) => {
    await editCamera.selectOption(cameraId);
    const labels = [
      ...["X", "Y", "Z"].map((axis) => `${L.cameraShort} ${axis}`),
      ...["X", "Y", "Z"].map((axis) => `${L.target} ${axis}`),
      L.focal,
    ];
    return Object.fromEntries(
      await Promise.all(
        labels.map(async (label) => [
          label,
          await page.getByLabel(label, { exact: true }).inputValue(),
        ]),
      ),
    );
  };
  await blocks.nth(1).click();
  await previewSource.first().selectOption(cameraOption(AWAY));
  await scrub("0");
  const posesBefore = {
    [ON_MARKER]: await poseOf(ON_MARKER),
    [AWAY]: await poseOf(AWAY),
  };
  const directorReadout = page.locator(".cw-stage-viewreadout");
  const viewBefore = await directorReadout.textContent();
  const sceneBox = await scene.boundingBox();
  await page.mouse.move(sceneBox.x + 700, sceneBox.y + 400);
  await page.mouse.down();
  await page.mouse.move(sceneBox.x + 800, sceneBox.y + 460, { steps: 12 });
  await page.mouse.up();
  await settle();
  assert.notEqual(
    await directorReadout.textContent(),
    viewBefore,
    "the drag turned the director's view",
  );
  assert.deepEqual(
    await poseOf(AWAY),
    posesBefore[AWAY],
    "turning the director's view leaves the previewed camera alone",
  );
  assert.deepEqual(
    await poseOf(ON_MARKER),
    posesBefore[ON_MARKER],
    "turning the director's view leaves every other camera alone",
  );
  assert.equal(
    await stageUndo.isEnabled(),
    false,
    "turning the director's view writes no history",
  );
  assert.equal(
    (await previewDocument()).revision,
    revisionBefore,
    "turning the director's view leaves the stored document alone",
  );

  // A field of view committed from the viewfinder lands on the camera the preview
  // shows and on no other.
  await viewfinderButton.click();
  const viewfinderFov = page.getByLabel(L.viewfinderFov, { exact: true });
  assert.equal(
    await viewfinderFov.inputValue(),
    "45",
    "the viewfinder opens on the preview camera's field of view",
  );
  await viewfinderFov.focus();
  await viewfinderFov.press("ArrowRight");
  // The viewfinder hides the inspector, so the pose is read after leaving it.
  await viewfinderButton.click();
  assert.notEqual(
    (await poseOf(AWAY))[L.focal],
    posesBefore[AWAY][L.focal],
    "the viewfinder's field of view is committed to the camera the preview shows",
  );
  assert.deepEqual(await poseOf(ON_MARKER), posesBefore[ON_MARKER]);
  await stageUndo.click();
  assert.deepEqual(await poseOf(AWAY), posesBefore[AWAY], "one undo restores the field of view");

  // A still is captured through the preview source as well.
  await previewSource.first().selectOption("storyboard");
  await scrub("3");
  await page.getByRole("button", { name: L.screenshot, exact: true }).click();
  await page.getByRole("button", { name: L.shotMaterials, exact: true }).click();
  const stillImage = page.locator(".cw-stage-drawer-list img").first();
  await stillImage.waitFor();
  assert.equal(
    cameraOf(await markerPixels(stillImage), "the captured still"),
    AWAY,
  );
  await page.locator(".cw-stage-drawer-toolbar").getByRole("checkbox").check();
  await page.getByRole("button", { name: L.deleteSelectedStills, exact: true }).click();
  await page.getByText(L.stillEmpty, { exact: true }).waitFor();
  await page.getByRole("button", { name: L.closeDrawer, exact: true }).click();

  // A project-history undo while the editor is open, which is how an Agent would undo,
  // changes the stored document and does not reach the open draft: the editor still
  // shows the block that was removed and the selection the user made.
  await previewSource.first().selectOption("storyboard");
  await blocks.nth(0).click();
  const historyResponse = await fetch(
    `${api}/api/creation/projects/${projectId}/history`,
    { headers: { ...headers, "X-OpenDirector-Session": browserSession } },
  );
  assert.ok(historyResponse.ok, `history: ${historyResponse.status}`);
  const lastApplied = (await historyResponse.json()).find(
    (entry) => entry.state === "applied",
  );
  assert.ok(lastApplied, "the project history holds an applied command");
  assert.equal(
    (
      await send("history.undo", { targetCommandId: lastApplied.commandId }, [
        version(await previewDocument()),
      ])
    ).status,
    "applied",
  );
  const undonePreview = await until(
    (snapshot) =>
      (director(snapshot, previewItemId).document?.data.shots ?? []).length === 2,
    "the stored project lost the third block",
  );
  // That the third block is the one that went proves the undone command was its add.
  assert.deepEqual(
    storedBlocks(director(undonePreview, previewItemId).document),
    storedBlocks(previewTwo),
  );
  assert.deepEqual(
    (await blockStates()).map((block) => [block.id, block.selected]),
    storedIds(previewThree).map((id, index) => [id, index === 0 ? "true" : "false"]),
    "the open editor still holds the draft it opened with, selection included",
  );
  assert.equal(await editCamera.inputValue(), ON_MARKER);
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });

  // ─── Block presentation ───
  // The same stage, read again from the project: two blocks. The page is reloaded
  // first, because a change that arrives from outside while the editor is open
  // reaches the canvas only after it has been notified and has read the project.
  // Idle time is held from the start, so the blocks are seen before any thumbnail is made.
  await page.addInitScript(() => {
    window.__storyboardHoldIdle = true;
  });
  await page.reload();
  await page.getByText(L.saved, { exact: true }).waitFor();
  await openPreview();
  assert.deepEqual(
    (await blockStates()).map((block) => block.id),
    storedIds(previewTwo),
  );

  // The Storyboard row is taller than an ordinary track row, so a thumbnail is
  //    recognizable in it. One constant sizes the row and the surface together: the
  //    surface still holds every row without scrolling, the playhead lane and the
  //    grid lines span all of them, every other row keeps its height, and `+` stays
  //    centered where the chooser anchors to it.
  const height = (locator) =>
    locator.evaluate((element) => element.getBoundingClientRect().height);
  const ordinaryHeight = await height(
    timeline
      .locator('.cw-stage-track-row[data-track-kind="camera-channel"]')
      .first(),
  );
  const storyboardHeight = await height(shotsRow);
  assert.ok(
    ordinaryHeight > 0 && storyboardHeight >= 28,
    `room for a 24px thumbnail inside a block: the Storyboard row is ${storyboardHeight}px, an ordinary row ${ordinaryHeight}px`,
  );
  const laidOut = await timeline.evaluate((surface) => {
    const box = (element) => element.getBoundingClientRect();
    const rows = [...surface.querySelectorAll(".cw-stage-track-row")];
    return {
      scrolling: surface.scrollHeight > surface.clientHeight,
      bottom: box(surface).bottom,
      top: box(surface).top,
      lastRow: box(rows.at(-1)).bottom,
      lane: box(surface.querySelector(".cw-stage-track-playhead-lane")),
      grid: box(surface.querySelector(".cw-stage-track-grid")),
      rulerBottom: box(surface.querySelector(".cw-stage-track-ruler")).bottom,
      others: rows
        .filter((row) => row.dataset.trackKind !== "shots")
        .map((row) => box(row).height),
    };
  });
  assert.equal(laidOut.scrolling, false, "the surface holds every row without scrolling");
  assert.ok(
    Math.abs(laidOut.lastRow - laidOut.bottom) <= 1,
    `the last row ends at the surface's bottom: ${laidOut.lastRow} vs ${laidOut.bottom}`,
  );
  for (const [what, band, top] of [
    ["the playhead lane", laidOut.lane, laidOut.top],
    ["the grid lines", laidOut.grid, laidOut.rulerBottom],
  ])
    assert.ok(
      Math.abs(band.top - top) <= 1 && Math.abs(band.bottom - laidOut.bottom) <= 1,
      `${what} span every row: ${band.top}-${band.bottom} vs ${top}-${laidOut.bottom}`,
    );
  assert.ok(
    laidOut.others.length > 0 &&
      laidOut.others.every((row) => Math.abs(row - ordinaryHeight) <= 0.5),
    `every other row keeps its height: ${laidOut.others}`,
  );
  const anchored = await shotsRow.evaluate((row) => {
    const center = (element) => {
      const box = element.getBoundingClientRect();
      return box.top + box.height / 2;
    };
    return {
      label: center(row.querySelector(".cw-stage-track-label")),
      add: center(row.querySelector(".cw-stage-storyboard-add")),
    };
  });
  assert.ok(
    Math.abs(anchored.label - anchored.add) <= 1,
    "`+` stays centered in the Storyboard label",
  );

  // 9. A block's thumbnail is made in idle time, after the editor has drawn and
  //    never on the way. While idle callbacks are held back, every block waits: it
  //    names its state and shows no picture.
  const thumbnailStates = () =>
    blocks.evaluateAll((elements) =>
      elements.map((element) => ({
        state: element.dataset.thumbnailState,
        image: element.querySelector("img")?.getAttribute("src") ?? null,
      })),
    );
  const waiting = await thumbnailStates();
  assert.deepEqual(
    waiting.map((thumbnail) => thumbnail.state),
    ["pending", "pending"],
    "no thumbnail is made without idle time",
  );
  assert.deepEqual(
    waiting.map((thumbnail) => thumbnail.image),
    [null, null],
    "a waiting block shows no picture",
  );

  // ─── Selected fill and playhead outline ───
  /** An element's box as plain numbers. */
  const rect = (locator) =>
    locator.evaluate((element) => {
      const { x, y, width, height } = element.getBoundingClientRect();
      return { x, y, width, height };
    });
  /** An element's computed background colour as [red, green, blue]. */
  const background = (locator) =>
    locator
      .evaluate((element) => getComputedStyle(element).backgroundColor)
      .then((value) => value.match(/[\d.]+/g).slice(0, 3).map(Number));
  const apart = (one, other) =>
    Math.hypot(one[0] - other[0], one[1] - other[1], one[2] - other[2]);
  /** Park the pointer away from the timeline and let what it left behind settle. */
  const pointerAway = async () => {
    await page.mouse.move(40, 40);
    await settle();
  };

  // 7. A selected block carries a fill of its own, inside its box. It is shown
  //    without a hover, it moves no edge, and the blocks that are not selected keep
  //    the ordinary fill. The playhead is on the second block, so the first block
  //    is the selected one and nothing else.
  await scrub("3");
  await pointerAway();
  const ordinary = await background(blocks.nth(0));
  const boxes = await Promise.all([0, 1].map((index) => rect(blocks.nth(index))));
  await blocks.nth(0).click();
  await pointerAway();
  assert.deepEqual(
    (await blockStates()).map((block) => block.selected),
    ["true", "false"],
  );
  const filled = await background(blocks.nth(0));
  assert.ok(
    apart(filled, ordinary) >= 60,
    `the selected fill stands out from the ordinary one: ${filled} against ${ordinary}`,
  );
  assert.deepEqual(
    await rect(blocks.nth(0)),
    boxes[0],
    "the selected fill changes no geometry",
  );
  assert.deepEqual(
    await background(blocks.nth(1)),
    ordinary,
    "a block that is not selected keeps the ordinary fill",
  );

  /** The outline the browser reports for a block, or null when it has none. */
  const outline = (locator) =>
    locator.evaluate((element) => {
      const style = getComputedStyle(element);
      if (style.outlineStyle === "none" || style.outlineWidth === "0px")
        return null;
      return {
        style: style.outlineStyle,
        width: parseFloat(style.outlineWidth),
        colour: style.outlineColor.match(/[\d.]+/g).slice(0, 3).map(Number),
      };
    });
  const assertWhiteRing = (ring, what) => {
    assert.equal(ring?.style, "solid", `${what}: it is a solid outline`);
    assert.ok(ring.width >= 2, `${what}: the ring is ${ring.width}px wide`);
    assert.ok(
      ring.colour.every((channel) => channel >= 250),
      `${what}: the ring is white, not ${ring.colour}`,
    );
  };

  // The playhead sits on the second block, which is not selected, so its white
  // outline is alone: the first block has its fill alone. The outline is a ring
  // outside the box, so it adds no fill and moves no edge.
  assertWhiteRing(await outline(blocks.nth(1)), "the block under the playhead");
  assert.equal(await blocks.nth(1).getAttribute("aria-current"), "time");
  assert.deepEqual(
    await outline(blocks.nth(0)),
    null,
    "a block away from the playhead has no outline",
  );
  assert.equal(await blocks.nth(0).getAttribute("aria-current"), null);
  assert.deepEqual(
    await rect(blocks.nth(1)),
    boxes[1],
    "the outline moves no edge",
  );
  assert.deepEqual(
    await background(blocks.nth(1)),
    ordinary,
    "an outline alone adds no fill",
  );

  // Both on one block, each still its own. Selecting this block unselects the
  // other, as one selection does, so that one is ordinary again.
  await blocks.nth(1).click();
  await pointerAway();
  assertWhiteRing(
    await outline(blocks.nth(1)),
    "the selected block under the playhead",
  );
  assert.ok(
    apart(await background(blocks.nth(1)), ordinary) >= 60,
    "the fill shows under the outline",
  );
  assert.deepEqual(
    await outline(blocks.nth(0)),
    null,
    "the other block carries no outline",
  );
  assert.deepEqual(
    await background(blocks.nth(0)),
    ordinary,
    "the block that lost the selection is ordinary again",
  );

  // The ring is painted over the block beside it, so a neighbour cannot cover it.
  // At the height of the lane, the column just right of the first block's edge
  // belongs to the second block: it is white while the first block is under the
  // playhead, and the second block's fill otherwise.
  const edge = boxes[0].x + boxes[0].width;
  const laneHeight = Math.floor(boxes[0].y + boxes[0].height / 2);
  const overTheNeighbour = async () => {
    const [strip] = await pixels({
      x: Math.floor(edge) - 4,
      y: laneHeight,
      width: 8,
      height: 1,
    });
    return strip[5];
  };
  await scrub("1");
  const ringColumn = await overTheNeighbour();
  assert.ok(
    ringColumn.every((channel) => channel >= 240),
    `the ring is painted over the next block: ${ringColumn}`,
  );
  await scrub("3");
  const fillColumn = await overTheNeighbour();
  assert.ok(
    apart(fillColumn, ringColumn) >= 100,
    `without the playhead the same column is the next block's fill: ${fillColumn}`,
  );

  // The body on either side of a shared resize boundary selects its own block
  // without moving the playhead.
  await scrub("1");
  const edges = await Promise.all(
    [0, 1].map(async (index) => {
      const { x, width } = await rect(blocks.nth(index));
      return index === 0 ? x + width - 12 : x + 12;
    }),
  );
  for (const [index, at] of [[0, edges[0]], [1, edges[1]]]) {
    await page.mouse.click(at, laneHeight);
    assert.deepEqual(
      (await blockStates()).map((block) => block.selected),
      index === 0 ? ["true", "false"] : ["false", "true"],
      `a click inside the edge selects block ${index + 1}`,
    );
    assert.equal(
      await playhead(),
      "1",
      `the click inside block ${index + 1} moves no playhead`,
    );
  }
  await pointerAway();

  // 8. Exactly at a shared boundary the block on its right has the outline. Exactly
  //    at the Storyboard's endpoint the last block still has it; beyond it no block
  //    does. The playhead picks no block on the way.
  const [onMarkerBlock, awayBlock] = storedIds(previewTwo);
  const playheadBlocks = () =>
    blocks.evaluateAll((elements) =>
      elements
        .filter((element) => element.getAttribute("aria-current") === "time")
        .map((element) => element.dataset.blockId),
    );
  for (const [at, under] of [
    ["2", [awayBlock]],
    ["4", [awayBlock]],
    ["5", []],
    ["1", [onMarkerBlock]],
  ]) {
    await scrub(at);
    assert.deepEqual(
      await playheadBlocks(),
      under,
      `the blocks under the playhead at ${at} s`,
    );
    assert.deepEqual(
      (await blockStates()).map((block) => block.selected),
      ["false", "true"],
      `the playhead at ${at} s changes no selection`,
    );
  }

  // Keyboard focus keeps a ring of its own, outside the one the playhead draws.
  await add.focus();
  await page.keyboard.press("Tab");
  assert.equal(
    await page.evaluate(() => document.activeElement?.dataset.blockId),
    onMarkerBlock,
    "Tab from `+` reaches the first block",
  );
  assertWhiteRing(
    await outline(blocks.nth(0)),
    "the block under the playhead, holding keyboard focus",
  );
  const focusRing = await blocks.nth(0).evaluate((element) => {
    const { boxShadow, outlineOffset } = getComputedStyle(element);
    return { boxShadow, outlineOffset };
  });
  assert.notEqual(focusRing.boxShadow, "none", "keyboard focus is still shown");
  assert.equal(focusRing.outlineOffset, "0px", "the playhead's ring stays on the edge");
  await page.evaluate(() => document.activeElement?.blur());

  // Idle time is let in. Each block then shows a real picture of its own camera at
  // the block's start, inside its box and at least 24px high. The cameras look at
  // different markers, so the two pictures differ. A block's box does not move when
  // its picture arrives.
  const waitingBoxes = await Promise.all(
    [0, 1].map((index) => rect(blocks.nth(index))),
  );
  await page.evaluate(() => window.__storyboardReleaseIdle());
  await page.waitForFunction(
    () =>
      [
        ...document.querySelectorAll(
          '[data-testid="director-stage-storyboard-block"]',
        ),
      ].every(
        (element) =>
          element.dataset.thumbnailState === "ready" &&
          element.querySelector("img")?.naturalWidth > 0,
      ),
    null,
    { polling: 50 },
  );
  assert.deepEqual(
    await Promise.all([0, 1].map((index) => rect(blocks.nth(index)))),
    waitingBoxes,
    "a block's box does not move when its picture arrives",
  );
  const picture = (index) =>
    blocks
      .nth(index)
      .locator("img")
      .evaluate((element) => {
        const { x, y, width, height } = element.getBoundingClientRect();
        return {
          naturalWidth: element.naturalWidth,
          naturalHeight: element.naturalHeight,
          box: { x, y, width, height },
          alt: element.alt,
          src: element.src,
        };
      });
  const pictures = [await picture(0), await picture(1)];
  for (const [index, { naturalWidth, box, alt }] of pictures.entries()) {
    assert.ok(naturalWidth > 0, `block ${index + 1} shows a real image`);
    assert.ok(
      box.height >= 24,
      `block ${index + 1}'s thumbnail is ${box.height}px high`,
    );
    const block = waitingBoxes[index];
    assert.ok(
      box.x >= block.x &&
        box.y >= block.y &&
        box.x + box.width <= block.x + block.width &&
        box.y + box.height <= block.y + block.height,
      `block ${index + 1}'s thumbnail lies inside its box: ${JSON.stringify(box)} in ${JSON.stringify(block)}`,
    );
    assert.equal(alt, "", "the picture is decoration; the block names its camera");
  }
  assert.notEqual(pictures[0].src, pictures[1].src, "two cameras, two pictures");
  assert.equal(
    cameraOf(await markerPixels(blocks.nth(0).locator("img")), "the first block's thumbnail"),
    ON_MARKER,
  );
  assert.equal(
    cameraOf(await markerPixels(blocks.nth(1).locator("img")), "the second block's thumbnail"),
    AWAY,
  );
  assert.deepEqual(
    (await blockStates()).map((block) => block.name),
    [L.onMarker, L.away],
    "the picture replaces nothing: the block still shows its camera's name",
  );

  // ─── What a picture follows and what it keeps ───
  const pictureSources = () =>
    blocks.evaluateAll((elements) =>
      elements.map(
        (element) => element.querySelector("img")?.getAttribute("src") ?? null,
      ),
    );
  /** Waits until every block holds a picture made for what it shows now. */
  const picturesSettled = () =>
    page.waitForFunction(
      () => {
        const elements = [
          ...document.querySelectorAll(
            '[data-testid="director-stage-storyboard-block"]',
          ),
        ];
        return (
          elements.length > 0 &&
          elements.every((element) => element.dataset.thumbnailState === "ready")
        );
      },
      null,
      { polling: 50 },
    );
  /** The share of a picture that is each marker's colour. */
  const markerShares = async (locator) => {
    const { pixels, green, magenta } = await markerPixels(locator);
    return { green: green / pixels, magenta: magenta / pixels };
  };
  const originals = await pictureSources();

  // A picture is of the camera and the scene at the block's start, and of nothing
  // else. The playhead, the selection and the preview source are not part of it.
  for (const at of ["0", "2.5", "4", "5.5"]) await scrub(at);
  await blocks.nth(0).click();
  for (const source of ["storyboard", cameraOption(AWAY), cameraOption(ON_MARKER)])
    await previewSource.first().selectOption(source);
  assert.deepEqual(
    await pictureSources(),
    originals,
    "the playhead, the selection and the preview source leave every picture as it was",
  );

  // Nor is a camera's name. Renaming a camera renames its block and no picture.
  await blocks.nth(1).click();
  await cameraNameInput.fill(L.renamedAway);
  assert.deepEqual(
    (await blockStates()).map((block) => block.name),
    [L.onMarker, L.renamedAway],
    "the block shows the camera's new name",
  );
  assert.deepEqual(
    await pictureSources(),
    originals,
    "a rename changes no picture",
  );
  await stageUndo.click();
  assert.equal((await blockStates())[1].name, L.away);

  // The camera is. Turn the second camera away from the marker it looks at: its
  // block waits for a new picture and then shows one without that marker, while the
  // first camera's block keeps the very image it had.
  const awayTarget = page.getByLabel(`${L.target} X`, { exact: true });
  await page.evaluate(() => {
    window.__storyboardHoldIdle = true;
  });
  await awayTarget.fill("-4");
  await awayTarget.press("Enter");
  await settle();
  assert.deepEqual(
    await thumbnailStates(),
    [
      { state: "ready", image: originals[0] },
      { state: "pending", image: null },
    ],
    "the block of the camera that changed waits; the other keeps its image",
  );
  await page.evaluate(() => window.__storyboardReleaseIdle());
  await picturesSettled();
  const turned = await pictureSources();
  assert.notEqual(
    turned[1],
    originals[1],
    "the camera that turned gives its block a new picture",
  );
  assert.equal(turned[0], originals[0], "the other block keeps its image");
  assert.ok(
    (await markerShares(blocks.nth(1).locator("img"))).magenta < 0.05,
    "the marker it looked at has left the second camera's picture",
  );
  await stageUndo.click();
  await picturesSettled();
  assert.deepEqual(
    await pictureSources(),
    originals,
    "one undo puts the picture back, as the same image",
  );

  // An animation change reaches it the same way. A keyframe is recorded on the
  // second camera at its block's start, and the same field now edits that keyframe.
  await previewSource.first().selectOption(cameraOption(AWAY));
  await scrub("2");
  await page
    .getByRole("button", { name: L.recordKeyframe, exact: true })
    .click();
  await picturesSettled();
  assert.deepEqual(
    await pictureSources(),
    originals,
    "a keyframe that moves nothing changes no picture",
  );
  await awayTarget.fill("-4");
  await awayTarget.press("Enter");
  await picturesSettled();
  assert.notEqual(
    (await pictureSources())[1],
    originals[1],
    "an edited keyframe gives the block a new picture",
  );
  assert.equal(
    (await pictureSources())[0],
    originals[0],
    "a keyframe of another camera changes no picture of it",
  );
  await stageUndo.click();
  await stageUndo.click();
  await picturesSettled();
  assert.deepEqual(
    await pictureSources(),
    originals,
    "undoing the keyframe and the record puts every picture back",
  );

  // Scene content at the block's start is part of its picture. The first camera's
  // marker is moved out of its view. Made at two seconds, the edit writes a keyframe
  // there and keeps the opening pose, so the block that starts at zero keeps its
  // picture; made at zero, the same edit changes that block's picture and no other.
  const greenRow = page
    .locator(".cw-stage-right-tree")
    .getByRole("button", { name: "Green marker", exact: true });
  await greenRow.click();
  const positionX = page.getByLabel(`${L.position} X`, { exact: true });
  // The playhead is still at two seconds, from the keyframe above.
  await positionX.fill("6");
  await positionX.press("Enter");
  await picturesSettled();
  assert.deepEqual(
    await pictureSources(),
    originals,
    "a change made after a block's start leaves its picture as it was",
  );
  await stageUndo.click();
  await picturesSettled();
  await scrub("0");
  await positionX.fill("6");
  await positionX.press("Enter");
  await picturesSettled();
  assert.notEqual(
    (await pictureSources())[0],
    originals[0],
    "the block whose camera saw the marker gets a new picture",
  );
  assert.equal(
    (await pictureSources())[1],
    originals[1],
    "the block of a camera that does not see it keeps its image",
  );
  assert.ok(
    (await markerShares(blocks.nth(0).locator("img"))).green < 0.05,
    "the marker has left the first camera's picture",
  );
  await stageUndo.click();
  await picturesSettled();
  assert.deepEqual(
    await pictureSources(),
    originals,
    "one undo puts the picture back, as the same image",
  );

  // A picture is of the scene, not of what the viewport marks in it. The marker is
  // still selected: it glows and the gizmo stands on it. The track is closed and
  // opened again, so every picture is made anew, and comes out the identical image.
  const shotsToggle = timeline
    .locator(".cw-stage-track-group-toggle")
    .first();
  await page.evaluate(() => {
    window.__storyboardHoldIdle = true;
  });
  await shotsToggle.click();
  await blocks.first().waitFor({ state: "detached" });
  await shotsToggle.click();
  await blocks.first().waitFor();
  assert.deepEqual(
    await thumbnailStates(),
    [
      { state: "pending", image: null },
      { state: "pending", image: null },
    ],
    "a track shown again makes its pictures again",
  );
  await page.evaluate(() => window.__storyboardReleaseIdle());
  await picturesSettled();
  assert.deepEqual(
    await pictureSources(),
    originals,
    "a selected object leaves no mark on the pictures",
  );

  // ─── Narrow blocks ───
  // 10. A fourth Director Stage, stored through the HTTP command endpoint. Its main
  //     timeline is twelve seconds, so a block of less than a second is a few dozen
  //     pixels wide: one block of ordinary width, one narrow, one very narrow. Both
  //     narrow blocks show a camera whose name neither could hold.
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });
  const NARROW = "cam-long-name";
  const LONG_NAME = "A camera whose name no narrow block could show";
  const narrowDocumentId = crypto.randomUUID();
  const narrowItemId = crypto.randomUUID();
  const markerStage = await previewDocument();
  const narrowShots = [
    { id: "wide", cameraId: ON_MARKER, start: 0, duration: 4 },
    { id: "narrow", cameraId: NARROW, start: 4, duration: 0.7 },
    { id: "short", cameraId: NARROW, start: 4.7, duration: 0.3 },
  ];
  const createdNarrow = await send("editor.create", {
    document: {
      ...payloadOf(markerStage),
      id: narrowDocumentId,
      revision: 1,
      inputConnections: [],
      data: {
        ...markerStage.data,
        duration: 12,
        // Centred in the first camera's view at one second and at three, and out
        // of it at two. Every block starts where the marker is centred.
        objects: markerStage.data.objects.map((object) =>
          object.id === "green"
            ? {
                ...object,
                keyframes: [1, 2, 3].map((time, index) => ({
                  id: `green-at-${time}`,
                  time,
                  value: {
                    position: { x: index === 1 ? 6 : 0, y: 0, z: 0 },
                    rotation: object.rotation,
                    scale: object.scale,
                  },
                })),
              }
            : object,
        ),
        shots: narrowShots,
        cameras: [
          ...markerStage.data.cameras,
          { ...markerStage.data.cameras[0], id: NARROW, name: LONG_NAME },
        ],
      },
    },
  });
  assert.equal(createdNarrow.status, "applied", JSON.stringify(createdNarrow));
  const shownNarrow = await send("canvas.show", {
    item: {
      id: narrowItemId,
      projectId,
      kind: "external",
      title: "Narrow stage",
      position: { x: 2040, y: 262 },
      width: 340,
      height: 180,
      zIndex: 0,
      locked: false,
      parentId: null,
      binding: {
        role: "editor",
        objectRef: {
          objectType: "editor_document",
          id: narrowDocumentId,
          kind: "director",
        },
      },
    },
  });
  assert.equal(shownNarrow.status, "applied", JSON.stringify(shownNarrow));
  const narrowNode = page.locator(
    `.react-flow__node[data-id="${narrowItemId}"]`,
  );
  // The canvas is notified of a change made while no editor is open and reads the
  // project by itself; nothing has to be reloaded.
  await narrowNode.waitFor();
  await narrowNode.click();
  await page.getByRole("button", { name: L.openStage, exact: true }).click();
  await apply.waitFor();
  await dynamicPreview.click();
  await timeline.waitFor();
  await blocks.nth(2).waitFor();
  await picturesSettled();
  await pointerAway();
  // Pictures for a visual check, when a directory is named for them. Nothing is
  // selected and the playhead is on the first block: the outline is alone. Past the
  // Storyboard's end no block has it, and the track is seen as it is. The first block
  // selected there shows the fill alone; back under the playhead, both together.
  await shootTimeline("outline-alone");
  if (screenshotDir) {
    await scrub("6");
    await shootTimeline("ordinary-and-narrow");
    await blocks.nth(0).click();
    await pointerAway();
    await shootTimeline("fill-alone");
    await scrub("1");
    await shootTimeline("both");
    await shootWindow("window");
    await scrub("0");
  }
  assert.deepEqual(
    (await blockStates()).map((block) => block.label),
    [
      text(L.storyboardBlock, { name: L.onMarker, start: "0.00", end: "4.00" }),
      text(L.storyboardBlock, { name: LONG_NAME, start: "4.00", end: "4.70" }),
      text(L.storyboardBlock, { name: LONG_NAME, start: "4.70", end: "5.00" }),
    ],
    "every block still names its camera and its times in full",
  );

  const narrowImagesBeforeRename = await pictureSources();
  await blocks.nth(1).click();
  await cameraNameInput.fill(L.renamedCamera);
  assert.deepEqual(
    (await blockStates()).map((block) => block.label),
    [
      text(L.storyboardBlock, { name: L.onMarker, start: "0.00", end: "4.00" }),
      text(L.storyboardBlock, { name: L.renamedCamera, start: "4.00", end: "4.70" }),
      text(L.storyboardBlock, { name: L.renamedCamera, start: "4.70", end: "5.00" }),
    ],
    "one rename updates every block using the camera",
  );
  assert.equal(await blocks.nth(1).getAttribute("title"), L.renamedCamera);
  assert.equal(await blocks.nth(2).getAttribute("title"), L.renamedCamera);
  assert.deepEqual(await pictureSources(), narrowImagesBeforeRename);
  await stageUndo.click();

  // Real widths, and what each block gives up at its own width: the name first,
  // then the picture. The block itself stays whole at every width.
  const narrowBoxes = await Promise.all(
    [0, 1, 2].map((index) => rect(blocks.nth(index))),
  );
  const widths = narrowBoxes.map((box) => box.width);
  assert.ok(widths[0] >= 140, `an ordinary block is ${widths[0]}px wide`);
  assert.ok(
    widths[1] >= 70 && widths[1] <= 128,
    `a narrow block is ${widths[1]}px wide`,
  );
  assert.ok(widths[2] < 64, `a very narrow block is ${widths[2]}px wide`);
  /** Whether a block's child is laid out, and how big its box is. */
  const childBox = (locator) =>
    locator.evaluate((element) => {
      const { width, height } = element.getBoundingClientRect();
      return {
        shown: getComputedStyle(element).display !== "none" && width > 0,
        width,
        height,
      };
    });
  const pictureBox = (index) =>
    childBox(blocks.nth(index).locator(".cw-stage-storyboard-block-thumbnail"));
  const nameBox = (index) =>
    childBox(blocks.nth(index).locator(".cw-stage-storyboard-block-name"));
  assert.ok(
    (await pictureBox(0)).shown && (await nameBox(0)).shown,
    "an ordinary block shows its picture and its name",
  );
  const narrowPicture = await pictureBox(1);
  assert.equal(
    (await nameBox(1)).shown,
    false,
    "a narrow block hides its name",
  );
  assert.ok(
    narrowPicture.shown && narrowPicture.height >= 24,
    `a narrow block keeps its picture, ${narrowPicture.height}px high`,
  );
  assert.ok(
    narrowPicture.width <= widths[1],
    "and the picture lies inside the narrow block",
  );
  assert.ok(
    (await markerShares(blocks.nth(1).locator("img"))).green > 0.05,
    "and it is a picture of the camera's view",
  );
  assert.equal(
    (await pictureBox(2)).shown,
    false,
    "a very narrow block hides its picture too",
  );
  assert.equal(
    (await nameBox(2)).shown,
    false,
    "and its name",
  );
  assert.deepEqual(
    await Promise.all(
      [0, 1, 2].map((index) => blocks.nth(index).getAttribute("title")),
    ),
    [L.onMarker, LONG_NAME, LONG_NAME],
    "a block names its camera in full in `title`, whatever it can show",
  );

  // A narrow block still leaves a body target that selects it and its camera
  // without moving the playhead.
  const narrowLaneHeight = Math.floor(
    narrowBoxes[2].y + narrowBoxes[2].height / 2,
  );
  for (const [index, fromLeft] of [
    [1, widths[1] / 2],
    [2, widths[2] / 2],
  ]) {
    await page.mouse.click(narrowBoxes[index].x + fromLeft, narrowLaneHeight);
    assert.deepEqual(
      (await blockStates()).map((block) => block.selected),
      index === 1 ? ["false", "true", "false"] : ["false", "false", "true"],
      `a click on block ${index + 1} selects it`,
    );
    assert.equal(await editCamera.inputValue(), NARROW, "and its camera");
    assert.equal(
      await playhead(),
      "0",
      `the click on block ${index + 1} moves no playhead`,
    );
  }
  await pointerAway();

  // ─── Pictures made while the playhead runs ───
  // 11. Every picture is made with the green marker centred, because every block
  //     starts there. While the playhead crosses the second in which the marker is
  //     out of view, pictures are made again: a fourth block on the second camera is
  //     added, and the scene is changed so that every picture waits. The preview must
  //     show the marker where the playhead has it, never where a picture does, and a
  //     click on a block must still be answered at once.
  await page.evaluate(() => {
    window.__storyboardHoldIdle = true;
  });
  await openChooser();
  await chooser.getByRole("button", { name: L.away, exact: true }).click();
  await blocks.nth(3).waitFor();
  await page
    .locator(".cw-stage-right-tree")
    .getByRole("button", { name: "Magenta marker", exact: true })
    .click();
  const magentaX = page.getByLabel(`${L.position} X`, { exact: true });
  await magentaX.fill("7");
  await magentaX.press("Enter");
  await settle();
  assert.deepEqual(
    (await thumbnailStates()).map((thumbnail) => thumbnail.state),
    ["pending", "pending", "pending", "pending"],
    "every picture waits while idle time is held",
  );
  await scrub("0");
  // The preview source is read in the camera preview, so it has to be open.
  assert.equal(
    await pipCanvas.isVisible(),
    true,
    "the camera preview is open while the playhead runs",
  );
  await page.getByRole("button", { name: L.playAction, exact: true }).click();
  // The camera preview is watched from this side for as long as the playhead needs
  // to cross the gap: the share of the middle of its picture that is each marker's
  // colour, on every frame and between frames. The viewport itself is the director's
  // view; it is watched only where a picture is drawn into its corner.
  const watching = page.evaluate(async (ms) => {
    const canvas = document.querySelector(".cw-stage-scene canvas");
    const preview = document.querySelector(".cw-stage-pipcanvas");
    if (!(canvas instanceof HTMLCanvasElement) || !(preview instanceof HTMLCanvasElement))
      throw new Error("the viewport and the camera preview canvases are not both on the page");
    const copy = document.createElement("canvas");
    copy.width = 32;
    copy.height = 18;
    const context = copy.getContext("2d", { willReadFrequently: true });
    const sample = () => {
      context.drawImage(preview, 0, 0, 32, 18);
      const { data } = context.getImageData(0, 0, 32, 18);
      let green = 0;
      let magenta = 0;
      for (let y = 4; y < 14; y += 1)
        for (let x = 8; x < 24; x += 1) {
          const offset = (y * 32 + x) * 4;
          const red = data[offset];
          const g = data[offset + 1];
          const b = data[offset + 2];
          if (g - Math.max(red, b) > 40) green += 1;
          if (Math.min(red, b) - g > 40) magenta += 1;
        }
      context.drawImage(canvas, 0, canvas.height - 72, 128, 72, 0, 0, 32, 18);
      const corner = context.getImageData(8, 4, 16, 10).data;
      let cornerMarker = 0;
      for (let offset = 0; offset < corner.length; offset += 4) {
        const [r, g, b] = corner.subarray(offset, offset + 3);
        if (g - Math.max(r, b) > 40 || Math.min(r, b) - g > 40) cornerMarker += 1;
      }
      return { green: green / 160, magenta: magenta / 160, cornerMarker };
    };
    const samples = [];
    const statesSeen = new Set();
    // How many pictures became ready together. Mutations made in one task are
    // delivered together, so this counts the pictures one task made. It goes on
    // past the window: how many pictures fit in it is the machine's speed, while
    // one picture per task is the rule.
    const readyPerTask = [];
    const observer = new MutationObserver((records) => {
      const ready = records.filter(
        (record) =>
          record.target.dataset.thumbnailState === "ready" &&
          record.oldValue !== "ready",
      ).length;
      if (ready) readyPerTask.push(ready);
    });
    for (const element of document.querySelectorAll(
      '[data-testid="director-stage-storyboard-block"]',
    ))
      observer.observe(element, {
        attributes: true,
        attributeOldValue: true,
        attributeFilter: ["data-thumbnail-state"],
      });
    // The journey reads the count, and stops it, once every picture is ready.
    window.__storyboardPictureTasks = {
      count: () => readyPerTask.slice(),
      stop: () => observer.disconnect(),
    };
    let stop = false;
    const look = () => {
      for (const element of document.querySelectorAll(
        '[data-testid="director-stage-storyboard-block"]',
      ))
        statesSeen.add(element.dataset.thumbnailState);
    };
    const frame = () => {
      if (stop) return;
      samples.push(sample());
      look();
      requestAnimationFrame(frame);
    };
    const tick = () => {
      if (stop) return;
      samples.push(sample());
      setTimeout(tick, 0);
    };
    requestAnimationFrame(frame);
    setTimeout(tick, 0);
    await new Promise((done) => setTimeout(done, ms));
    stop = true;
    return {
      samples,
      statesSeen: [...statesSeen],
      readyPerTask: readyPerTask.slice(),
    };
  }, 3600);
  await page.evaluate(() => window.__storyboardReleaseIdle());
  // Eight clicks on the timeline, each timed from here: from sending the click to the
  // page having handled it, which includes any wait for the main thread.
  const clickBoxes = await Promise.all(
    [0, 1].map((index) => blocks.nth(index).boundingBox()),
  );
  const answeredIn = [];
  for (let round = 0; round < 8; round += 1) {
    const box = clickBoxes[round % 2];
    const started = performance.now();
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
    answeredIn.push(Math.round(performance.now() - started));
  }
  const { samples, statesSeen, readyPerTask } = await watching;
  await page.getByRole("button", { name: L.pause, exact: true }).click();
  await picturesSettled();
  await pointerAway();
  // The canvas can trail the transport by a frame, so the samples are judged against
  // each other, not against the playhead's time. Out of the view the marker is gone
  // for a while. A frame left posed for a picture would show it at rest: in that
  // while, or for a single frame on its way.
  const green = samples.map((sample) => sample.green);
  const shares = (list) => [...new Set(list.map((share) => share.toFixed(2)))];
  assert.ok(
    samples.every((sample) => sample.magenta < 0.02),
    "the camera preview never shows the other camera's marker",
  );
  assert.ok(
    samples.every((sample) => sample.cornerMarker < 4),
    "no thumbnail marker leaks into the viewport's bottom-left corner",
  );
  assert.ok(
    green.slice(0, 3).every((share) => share > 0.5),
    `the camera preview opens on the marker in view: ${shares(green.slice(0, 6))}`,
  );
  assert.ok(
    green.slice(-3).every((share) => share > 0.5),
    `and closes on it back in view: ${shares(green.slice(-6))}`,
  );
  const firstGone = green.indexOf(0);
  const lastGone = green.lastIndexOf(0);
  assert.ok(
    firstGone >= 0 && lastGone - firstGone >= 3,
    `the marker was watched out of view: ${lastGone - firstGone + 1} samples of ${samples.length}`,
  );
  assert.deepEqual(
    [...new Set(green.slice(firstGone, lastGone + 1))],
    [0],
    "while the marker is out of view, no frame brings it back",
  );
  // A frame left posed for a picture shows the marker at rest. On its way back the
  // marker covers a share that rises above its share at rest before it settles, so
  // the samples are not asked to rise or fall evenly. What does not happen on its
  // own is one sample at the share at rest with both its neighbours well below it.
  const atRest = (share) => Math.abs(share - green.at(-1)) <= 0.03;
  const spike = green.findIndex(
    (share, index) =>
      index > 0 &&
      index < green.length - 1 &&
      atRest(share) &&
      green[index - 1] <= share - 0.15 &&
      green[index + 1] <= share - 0.15,
  );
  assert.equal(
    spike,
    -1,
    `one frame shows the marker at rest between frames that do not: sample ${spike} of ${green.length}, ${shares(green.slice(Math.max(0, spike - 3), spike + 4))}`,
  );
  assert.ok(statesSeen.includes("pending"), "pictures waited while the playhead ran");
  assert.deepEqual(
    (await thumbnailStates()).map((thumbnail) => thumbnail.state),
    ["ready", "ready", "ready", "ready"],
    "and were all made by the end of it",
  );
  assert.equal(answeredIn.length, 8, "every click was sent");
  const slowestClick = Math.max(...answeredIn);
  // A picture costs the main thread little; how long a click waits is mostly a frame.
  // The line says only that the page never stood still.
  assert.ok(
    slowestClick < 1000,
    `the slowest of eight clicks took ${slowestClick} ms: ${answeredIn.join(", ")} ms`,
  );
  // How many pictures fit in the window is the machine's speed. That pictures are
  // made in it, while the playhead runs, is what the window is for.
  assert.ok(
    readyPerTask.length >= 1,
    `pictures became ready while the playhead ran: ${readyPerTask.length} tasks`,
  );
  // Every picture was made by now, so every task that made one has been counted.
  const pictureTasks = await page.evaluate(() => {
    const { count, stop } = window.__storyboardPictureTasks;
    stop();
    return count();
  });
  assert.ok(
    pictureTasks.length >= 4,
    `pictures were made in ${pictureTasks.length} tasks`,
  );
  assert.deepEqual(
    [...new Set(pictureTasks)],
    [1],
    "a task makes at most one picture",
  );

  // ─── What a load puts into the scene ───
  // 12. A fifth Director Stage, stored through the HTTP command endpoint, holds an
  //     imported model: a real GLB, registered as a project asset the way the stage's
  //     own import registers one. It is a red square that fills the view of the camera
  //     that faces it; the other camera faces away. The document cannot say whether
  //     the model has loaded, nor whether a background image's texture has arrived. A
  //     picture made before either lands would stand until the document changed. The
  //     viewport counts each landing, and every picture is made again.
  await stageUndo.click();
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });

  // Run the load captures at 2× so the pixel check also covers the source crop
  // on a high-density display.
  const highDensity = await page.context().newCDPSession(page);
  await highDensity.send("Emulation.setDeviceMetricsOverride", {
    ...page.viewportSize(),
    deviceScaleFactor: 2,
    mobile: false,
  });

  const MODEL = "panel";
  const MODEL_NAME = "Panel";
  const MODEL_VIEW = "cam-on-model";
  const modelDocumentId = crypto.randomUUID();
  const modelItemId = crypto.randomUUID();
  const modelUpload = crypto.randomUUID();
  const upload = await fetch(
    `${api}/api/creation/projects/${projectId}/uploads/${modelUpload}`,
    {
      method: "PUT",
      headers: {
        ...headers,
        "X-OpenDirector-Session": browserSession,
        "Content-Type": "application/octet-stream",
        "X-Asset-Name": encodeURIComponent("panel.glb"),
        "X-Asset-Kind": "file",
      },
      body: makePanelGlb(),
    },
  );
  assert.ok(upload.ok, `the model's upload: ${upload.status}`);
  assert.equal(
    (
      await send("asset.import", {
        uploadHandle: modelUpload,
        name: "panel.glb",
        expectedKind: "file",
      })
    ).status,
    "applied",
  );
  const modelAsset = (await state()).assets.find(
    (asset) => asset.name === "panel.glb",
  );
  assert.ok(modelAsset, "the model is registered as a project asset");
  assert.equal(
    (
      await send("editor.create", {
        document: {
          ...payloadOf(markerStage),
          id: modelDocumentId,
          revision: 1,
          inputConnections: [],
          data: {
            ...markerStage.data,
            duration: 6,
            // The stage's own stored camera must be one of its cameras.
            activeCameraId: MODEL_VIEW,
            cameras: [
              rig(MODEL_VIEW, L.onModel, { x: 0, y: 1, z: 5 }, { x: 0, y: 1, z: 0 }),
              rig(AWAY, L.away, { x: 4, y: 1, z: 5 }, { x: 8, y: 1, z: 5 }),
            ],
            shots: [
              { id: "model", cameraId: MODEL_VIEW, start: 0, duration: 2 },
              { id: "away", cameraId: AWAY, start: 2, duration: 2 },
            ],
            objects: [
              {
                id: MODEL,
                kind: "gltf",
                name: MODEL_NAME,
                // The placeholder's own colour: a plain grey, neither of the two below.
                color: "#808080",
                visible: true,
                locked: false,
                opacity: 1,
                position: { x: 0, y: 1, z: 0 },
                rotation: { x: 0, y: 0, z: 0 },
                scale: { x: 1, y: 1, z: 1 },
                keyframes: [],
                motionClips: [],
                asset: {
                  assetId: modelAsset.id,
                  revision: modelAsset.revision,
                  fingerprint: modelAsset.fingerprint,
                  kind: modelAsset.kind,
                },
                role: "scene",
                format: "glb",
                animationNames: [],
                hasAnimation: false,
              },
            ],
            stills: [],
          },
        },
      })
    ).status,
    "applied",
  );
  assert.equal(
    (
      await send("canvas.show", {
        item: {
          id: modelItemId,
          projectId,
          kind: "external",
          title: "Model stage",
          position: { x: 2380, y: 262 },
          width: 340,
          height: 180,
          zIndex: 0,
          locked: false,
          parentId: null,
          binding: {
            role: "editor",
            objectRef: {
              objectType: "editor_document",
              id: modelDocumentId,
              kind: "director",
            },
          },
        },
      })
    ).status,
    "applied",
  );
  const modelNode = page.locator(
    `.react-flow__node[data-id="${modelItemId}"]`,
  );
  const openModel = async () => {
    await modelNode.click();
    await page.getByRole("button", { name: L.openStage, exact: true }).click();
    await apply.waitFor();
    await dynamicPreview.click();
    await timeline.waitFor();
    await blocks.nth(1).waitFor();
    await page.waitForFunction(() => {
      const canvas = document.querySelector(".cw-stage-scene canvas");
      return canvas?.width > canvas?.clientWidth * 1.9;
    });
  };
  /** The share of a picture that is the model's red and the share that is the
   * background image's orange. The two are told apart by their green, of which the red
   * has almost none. A grey of the stage leads with neither. */
  const modelShares = (locator) =>
    locator.evaluate(
      (element) =>
        new Promise((resolve, reject) => {
          const image = new Image();
          image.onload = () => {
            const copy = document.createElement("canvas");
            copy.width = image.naturalWidth;
            copy.height = image.naturalHeight;
            const context = copy.getContext("2d");
            context.drawImage(image, 0, 0);
            const { data } = context.getImageData(0, 0, copy.width, copy.height);
            const found = { pixels: copy.width * copy.height, red: 0, orange: 0 };
            for (let offset = 0; offset < data.length; offset += 4) {
              const [red, green, blue] = [
                data[offset],
                data[offset + 1],
                data[offset + 2],
              ];
              if (
                red > 120 &&
                green < 90 &&
                blue < 90 &&
                red - Math.max(green, blue) > 60
              )
                found.red += 1;
              if (
                red > 150 &&
                green > 80 &&
                green < 200 &&
                blue < 80 &&
                red - green > 60 &&
                green - blue > 50
              )
                found.orange += 1;
            }
            resolve({
              red: found.red / found.pixels,
              orange: found.orange / found.pixels,
            });
          };
          image.onerror = () => reject(new Error("the picture did not decode"));
          image.src = element.src;
        }),
    );
  const bothShares = () =>
    Promise.all([0, 1].map((index) => modelShares(blocks.nth(index).locator("img"))));
  const thumbnailStatesList = () =>
    blocks.evaluateAll((elements) =>
      elements.map((element) => element.dataset.thumbnailState),
    );
  /** Waits until block `index` is ready with a picture other than `before`. */
  const pictureChanged = (index, before) =>
    page.waitForFunction(
      ({ index, before }) => {
        const element = document.querySelectorAll(
          '[data-testid="director-stage-storyboard-block"]',
        )[index];
        return (
          element?.dataset.thumbnailState === "ready" &&
          (element.querySelector("img")?.getAttribute("src") ?? null) !== before
        );
      },
      { index, before },
      { polling: 50 },
    );
  const modelDocument = JSON.stringify(director(await state(), modelItemId).document);

  // The model's read is held from before the editor opens. Each block then shows the
  // model's placeholder and settles ready: a picture is not kept waiting for a model.
  await page.evaluate(() => {
    window.__storyboardHoldModel = true;
  });
  await openModel();
  await picturesSettled();
  assert.ok(
    (await page.evaluate(() => window.__storyboardModelReads)) >= 1,
    "the model's read is held",
  );
  const placeholderPictures = await pictureSources();
  const placeholderShares = await bothShares();
  assert.deepEqual(
    placeholderShares.map((share) => share.red < 0.01),
    [true, true],
    `a picture made of the placeholder shows no model: ${JSON.stringify(placeholderShares)}`,
  );
  // The editor is open and contentAnswers while the model is outstanding.
  await blocks.nth(1).click();
  assert.deepEqual(
    (await blockStates()).map((block) => block.selected),
    ["false", "true"],
    "a block is selected while the model's read is held",
  );
  await pointerAway();

  // The read is let in: the model loads, and the picture is made again and now shows
  // it. The camera facing away gets a new picture too, and it still shows no model.
  await page.evaluate(() => window.__storyboardReleaseModel());
  await pictureChanged(0, placeholderPictures[0]);
  await picturesSettled();
  const loadedShares = await bothShares();
  assert.ok(
    loadedShares[0].red > 0.15,
    `the block's new picture shows the loaded model: ${JSON.stringify(loadedShares[0])}`,
  );
  assert.ok(
    loadedShares[1].red < 0.01,
    `the camera facing away still shows none: ${JSON.stringify(loadedShares[1])}`,
  );

  // A background image is a texture the scene loads after the document names it. Its
  // request is held back, as the append's reply was held: the blocks settle ready on
  // the plain background colour, and are made again when the texture arrives.
  const contentRoute = /\/assets\/[0-9a-f-]{36}\/content$/;
  let contentAnswer = "pass";
  const heldContent = [];
  let reportContentHeld;
  const contentRequestHeld = () =>
    new Promise((resolve) => {
      reportContentHeld = resolve;
    });
  await page.route(contentRoute, (route) => {
    // Only the background's request is ever held; the model's is not asked for again.
    if (contentAnswer === "pass" || route.request().url().includes(modelAsset.id))
      return route.continue();
    if (contentAnswer === "fail") return route.abort("failed");
    return new Promise((done) => {
      reportContentHeld?.();
      heldContent.push({ route, done });
    });
  });
  /** Answers every held request as `next` says, and returns once each is contentAnswered. */
  const contentAnswerContent = async (next) => {
    contentAnswer = next;
    for (const { route, done } of heldContent.splice(0)) {
      await (next === "fail" ? route.abort("failed") : route.continue());
      done();
    }
  };
  const ORANGE = "orange.png";
  await page.getByRole("tab", { name: L.backgroundTab, exact: true }).click();
  const orangeHeld = contentRequestHeld();
  contentAnswer = "hold";
  await page
    .getByLabel(L.backgroundAdd, { exact: true })
    .setInputFiles({
      name: ORANGE,
      mimeType: "image/png",
      buffer: makePng(8, 8, [255, 128, 0]),
    });
  await orangeHeld;
  await page
    .getByText(text(L.backgroundImported, { name: ORANGE }), { exact: true })
    .waitFor();
  await picturesSettled();
  const flatShares = await bothShares();
  assert.deepEqual(
    flatShares.map((share) => share.orange < 0.01),
    [true, true],
    `while the image's request is held, the pictures show the plain colour: ${JSON.stringify(flatShares)}`,
  );
  const flatPictures = await pictureSources();
  await contentAnswerContent("pass");
  await Promise.all(
    [0, 1].map((index) => pictureChanged(index, flatPictures[index])),
  );
  await picturesSettled();
  const textureShares = await bothShares();
  assert.deepEqual(
    textureShares.map((share) => share.orange > 0.2),
    [true, true],
    `once the texture arrives, every new picture shows it: ${JSON.stringify(textureShares)}`,
  );
  assert.equal(
    await page.getByLabel(L.backgroundAsset, { exact: true }).inputValue(),
    (await state()).assets.find((asset) => asset.name === ORANGE).id,
    "and the stage names the image as its background",
  );

  // A background that cannot be loaded is the other way a load lands. The second
  // image's request is held and then refused. The pictures made meanwhile are made
  // again once the refusal is known, with nothing left waiting.
  const BLUE = "missing.png";
  const blueHeld = contentRequestHeld();
  contentAnswer = "hold";
  await page
    .getByLabel(L.backgroundAdd, { exact: true })
    .setInputFiles({
      name: BLUE,
      mimeType: "image/png",
      buffer: makePng(8, 8, [0, 128, 255]),
    });
  await blueHeld;
  // The held request can be the Background tab's own preview of the new asset,
  // asked for as soon as the asset is in the project and before the stage names
  // it as its background. Until the stage has, every block still shows the
  // picture it made for the orange texture, ready, and a wait for settled
  // pictures returns on those at once. The import's notice comes with the edit.
  await page
    .getByText(text(L.backgroundImported, { name: BLUE }), { exact: true })
    .waitFor();
  await picturesSettled();
  const beforeRefusal = await pictureSources();
  await page.evaluate(() => {
    window.__storyboardHoldIdle = true;
  });
  await contentAnswerContent("fail");
  await page.waitForFunction(
    () =>
      [
        ...document.querySelectorAll(
          '[data-testid="director-stage-storyboard-block"]',
        ),
      ].every((element) => element.dataset.thumbnailState === "pending"),
    null,
    { polling: 50 },
  );
  // The refusal is reported where the stage reports a load that could not be made.
  await page.getByRole("tab", { name: L.objectsTab, exact: true }).click();
  await page.getByText(L.backgroundUnavailable, { exact: true }).waitFor();
  await page.evaluate(() => window.__storyboardReleaseIdle());
  await picturesSettled();
  const refusedShares = await bothShares();
  assert.deepEqual(
    refusedShares.map((share) => share.orange < 0.01),
    [true, true],
    `the pictures made after the refusal show the plain colour: ${JSON.stringify(refusedShares)}`,
  );
  assert.deepEqual(
    await thumbnailStatesList(),
    ["ready", "ready"],
    "no block is left pending",
  );
  assert.deepEqual(
    await pictureSources(),
    beforeRefusal,
    "and each is the same picture that was made while the request was held",
  );
  contentAnswer = "pass";
  await page.unroute(contentRoute);
  assert.equal(
    JSON.stringify(director(await state(), modelItemId).document),
    modelDocument,
    "none of that reached the stored document",
  );
  // The two backgrounds were the only edits: undone, the editor closes without asking
  // to apply anything.
  await stageUndo.click();
  await stageUndo.click();
  assert.equal(
    await page.getByLabel(L.backgroundAsset, { exact: true }).inputValue(),
    "",
    "two undos take the stage back to no background image",
  );
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });

  // The model's load can fail too. Opened again with the read made to fail, the
  // placeholder's picture is made as before; once the failure is known every picture
  // is made again and settles ready, and the failure is reported and writes nothing.
  await page.evaluate(() => {
    window.__storyboardHoldModel = true;
    window.__storyboardFailModel = true;
  });
  await openModel();
  await picturesSettled();
  assert.ok(
    (await page.evaluate(() => window.__storyboardModelReads)) >= 2,
    "the model's read is held again",
  );
  assert.deepEqual(
    await pictureSources(),
    placeholderPictures,
    "the placeholder gives the same pictures it did before",
  );
  await page.evaluate(() => {
    window.__storyboardHoldIdle = true;
  });
  await page.evaluate(() => window.__storyboardReleaseModel());
  await page
    .getByRole("alert")
    .filter({ hasText: text(L.modelLoadFailed, { name: MODEL_NAME }) })
    .waitFor();
  await page.waitForFunction(
    () =>
      [
        ...document.querySelectorAll(
          '[data-testid="director-stage-storyboard-block"]',
        ),
      ].every((element) => element.dataset.thumbnailState === "pending"),
    null,
    { polling: 50 },
  );
  await page.evaluate(() => window.__storyboardReleaseIdle());
  await picturesSettled();
  assert.deepEqual(
    await thumbnailStatesList(),
    ["ready", "ready"],
    "after the failed load no block is left pending",
  );
  assert.deepEqual(
    await pictureSources(),
    placeholderPictures,
    "and each shows the placeholder, as the scene still does",
  );
  assert.equal(
    JSON.stringify(director(await state(), modelItemId).document),
    modelDocument,
    "a failed load writes nothing either",
  );
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });

  // Deleting a block uses its own pointer target and ripples the rest of the track.
  await openPreview();
  await openChooser();
  await chooser.getByRole("button", { name: L.away, exact: true }).click();
  const repeating = await storedPreview(3, "repeated camera block persisted");
  const [head, middle, tail] = repeating.data.shots;
  const blockById = (id) => blocks.and(shotsRow.locator(`[data-block-id="${id}"]`));
  const trash = (id) =>
    shotsRow
      .getByTestId("director-stage-storyboard-delete-block")
      .and(shotsRow.locator(`[data-block-id="${id}"]`));
  const removeBlock = async (index, block) => {
    await blocks.nth(index).hover();
    assert.equal(await trash(block.id).getAttribute("aria-label"), L.deleteBlock);
    await trash(block.id).click();
    await blockById(block.id).waitFor({ state: "detached" });
  };
  await blocks.nth(1).click();
  await previewSource.first().selectOption("storyboard");
  await scrub("3");
  const beforeDeleteTime = await playhead();
  await previewSource.first().hover();
  assert.deepEqual(await trash(middle.id).evaluate((element) => {
    const { opacity, pointerEvents } = getComputedStyle(element);
    return [opacity, pointerEvents];
  }), ["0", "none"], "trash is hidden and cannot intercept pointers off hover");
  await blocks.nth(1).hover();
  const trashBounds = await trash(middle.id).boundingBox();
  assert.ok(trashBounds && trashBounds.width <= 22 && trashBounds.height <= 22);
  await removeBlock(1, middle);
  const rippled = await storedPreview(2, "middle deletion persisted");
  assert.deepEqual(rippled.data.shots, [head, { ...tail, start: 2 }]);
  assert.deepEqual((await blockStates()).map((block) => block.selected), ["false", "false"]);
  assert.equal(await playhead(), beforeDeleteTime);
  assert.equal(await blocks.nth(1).getAttribute("aria-current"), "time");
  assert.equal(await shownSource(), "storyboard");
  await stageUndo.click();
  assert.deepEqual((await blockStates()).map((block) => block.id), storedIds(repeating));

  await blocks.nth(2).click();
  await previewSource.first().selectOption("storyboard");
  await deleteCamera.click();
  await blockById(tail.id).waitFor({ state: "detached" });
  const cascaded = await storedPreview(1, "camera cascade persisted");
  assert.deepEqual(cascaded.data.cameras.map((camera) => camera.id), [ON_MARKER]);
  assert.deepEqual(cascaded.data.shots, [head]);
  assert.equal((await blockStates())[0].selected, "false");
  assert.equal(await shownSource(), "storyboard");
  assert.equal(await deleteCamera.isEnabled(), false, "the last camera is protected");
  await stageUndo.click();
  assert.deepEqual((await blockStates()).map((block) => block.id), storedIds(repeating));
  assert.deepEqual((await previewOptions()).map((option) => option.value), [
    "storyboard", cameraOption(ON_MARKER), cameraOption(AWAY),
  ]);
  assert.equal(await shownSource(), "storyboard");

  let exportedMp4;
  if (verifyMp4) {
    // Reload the exact document edited above. Change only transient presentation
    // before exporting, and check the authoritative revision accepted for rendering.
    await apply.click();
    await apply.waitFor({ state: "detached" });
    await page.reload();
    await page.getByText(L.saved, { exact: true }).waitFor();
    await openPreview();
    assert.deepEqual((await blockStates()).map(({ id }) => id), storedIds(repeating));
    const beforeExport = await previewDocument();
    const existingAssets = new Set((await state()).assets.map(({ id }) => id));
    await blocks.first().click();
    await blocks.last().hover();
    await scrub("3");
    await previewSource.first().selectOption(cameraOption(ON_MARKER));
    assert.deepEqual(await previewDocument(), beforeExport);
    await page.getByRole("button", { name: L.renderMp4, exact: true }).click();
    const dialog = page.getByRole("dialog", { name: L.exportVideo });
    await dialog.getByLabel(L.exportSourceLabel).selectOption({ label: L.exportSourceStoryboard });
    await dialog.getByLabel(L.exportFps).selectOption("24");
    assert.ok((await dialog.innerText()).includes(L.exportNote));
    await dialog.getByRole("button", { name: L.exportConfirm, exact: true }).click();
    const downloadButton = page.getByRole("button", { name: L.downloadMp4, exact: true });
    await downloadButton.waitFor({ timeout: 180000 });
    const downloaded = page.waitForEvent("download");
    await downloadButton.click();
    const evidenceDir = await mkdtemp(join(tmpdir(), "director-storyboard-acceptance-"));
    try {
      const mp4 = join(evidenceDir, "storyboard.mp4");
      await (await downloaded).saveAs(mp4);
      const { duration, stream, colors } = probeMp4(mp4);
      assert.equal(stream.codec_name, "h264");
      assert.equal(duration, 6);
      assert.equal(stream.r_frame_rate, "24/1");
      assert.equal(Number(stream.nb_read_frames), 144);
      assert.equal(colors.length, 144);
      for (const index of [0, 47, 48, 95, 96, 143]) {
        const [red, green, blue] = colors[index];
        assert.ok(index < 48 ? green > red && green > blue : red > green && blue > green,
          `wrong camera at frame ${index}: ${colors[index]}`);
      }
      exportedMp4 = { duration, frameRate: stream.r_frame_rate, frames: colors.length };
    } finally {
      await rm(evidenceDir, { recursive: true, force: true });
    }
    await page.getByRole("button", { name: L.publishMp4, exact: true }).click();
    const publishedVideo = (snapshot) => snapshot.assets.find(
      (asset) => !existingAssets.has(asset.id) &&
        asset.kind === "video" && asset.provenance.source === "rendered",
    );
    const published = await until(publishedVideo, "Storyboard MP4 published");
    const { provenance } = publishedVideo(published);
    assert.equal(provenance.directorRender.sourceEditorId, previewDocumentId);
    assert.equal(provenance.directorRender.sourceEditorRevision, beforeExport.revision);
    assert.equal(provenance.directorRender.plan.cameraSource, "storyboard");
    assert.equal(provenance.directorRender.plan.durationSeconds, 6);
    assert.equal(provenance.directorRender.plan.frameRate, 24);
    assert.deepEqual(
      published.editorDocuments.find(({ id }) => id === provenance.editorDocumentId).data.shots,
      beforeExport.data.shots,
    );
    assert.deepEqual(await previewDocument(), beforeExport);
  }

  await previewSource.first().selectOption(cameraOption(AWAY));
  await blocks.nth(2).click();
  await deleteCamera.click();
  await blockById(tail.id).waitFor({ state: "detached" });
  await storedPreview(1, "concrete preview camera deleted");
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  await previewSource.first().selectOption("storyboard");
  await removeBlock(0, head);
  const emptyStage = director(
    await until(
      (snapshot) => director(snapshot, previewItemId).document?.data.shots.length === 0,
      "last block deletion persisted",
    ),
    previewItemId,
  ).document;
  await blocks.first().waitFor({ state: "detached" });
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  assert.equal((await previewOptions())[0].disabled, true);
  assert.deepEqual(emptyStage.data.cameras.map((camera) => camera.id), [ON_MARKER]);
  await stageUndo.click();
  assert.deepEqual((await blockStates()).map((block) => block.id), [head.id]);
  assert.equal(await shownSource(), "storyboard");
  await stageRedo.click();
  await blocks.first().waitFor({ state: "detached" });
  await openChooser();
  await chooser.getByRole("button", { name: L.onMarker, exact: true }).click();
  const appendedAfterFallback = await storedPreview(1, "append after preview fallback");
  assert.equal(await shownSource(), cameraOption(ON_MARKER));
  await removeBlock(0, appendedAfterFallback.data.shots[0]);
  await blocks.first().waitFor({ state: "detached" });
  await page.getByRole("button", { name: L.closeEditor, exact: true }).click();
  await apply.waitFor({ state: "detached" });
  await page.reload();
  await page.getByText(L.saved, { exact: true }).waitFor();
  await openPreview();
  assert.equal(await blocks.count(), 0);
  assert.equal((await previewOptions())[0].disabled, true);
  assert.equal(await shownSource(), cameraOption(ON_MARKER));

  assert.deepEqual(errors, []);
  await highDensity.detach();
  console.log(
    JSON.stringify({
      passed: true,
      projectId,
      itemId,
      documentId,
      agentDocumentId,
      exportedMp4,
      firstDragFeedbackMs,
      playback: {
        samples: samples.length,
        slowestClickMs: slowestClick,
        clickMs: answeredIn,
        readyPerTask,
      },
      // The shares of each picture that are the model's red and the background
      // image's orange, block by block, at every state of the loads.
      loads: {
        placeholder: placeholderShares,
        loaded: loadedShares,
        backgroundHeld: flatShares,
        texture: textureShares,
        textureRefused: refusedShares,
      },
      checks: [
    "chooser geometry, list, search and every way it closes",
    "first add through the shared command without Apply edits",
    "the same camera again is a new block identity",
    "a command in flight disables `+` and names why",
    "two-second default and the tail fill",
    "disabled `+` names its reason",
    "new block selected, playhead at its start, camera selected, preview source untouched",
    "ordinary block click selects block and camera only",
    "a conflicting add is refused with its reason and writes nothing",
    "a dirty draft is committed before the add",
    "one local undo step and one project history step, with redo",
    "save and reopen",
    "stage JSON with gaps is refused and leaves the draft",
    "the same inputs through the HTTP command endpoint and the Storyboard query",
        "a stored discontinuous track is refused on open while the canvas stays usable",
        "preview source: Storyboard first, then the cameras; a rename renames its option",
        "an empty Storyboard cannot be previewed and the selector names why",
        "Storyboard preview and still capture hold the last sampled camera and scene while the editing viewport advances",
        "a pinned preview ignores block selection, the playhead and an added block",
        "moving or playing the playhead changes no selection and takes no focus",
        "the preview source, selection and the playhead never dirty the draft or the stored document",
        "viewfinder, camera preview, split Storyboard tab and still capture follow the preview source",
        "dragging the viewport turns only the director's view: no camera's pose changes and nothing is written; a field of view committed from the viewfinder lands on the camera the preview shows",
        "camera deletion stays refused against the preview",
        "a scene-tree camera row selects that camera only: it moves neither the preview nor the stored active camera, and leaves nothing to undo",
        "a project-history undo while the editor is open does not reach the open draft",
        "the Storyboard row is taller than an ordinary row, and one constant keeps the surface, the playhead lane, the grid and `+` aligned with it",
        "a selected block carries a fill of its own without a hover and without moving an edge, while other blocks keep the ordinary fill",
        "the block under the playhead carries a white outline, alone and on a selected block, painted over the block beside it, and keyboard focus keeps its own ring",
        "a body click beside either side of a shared boundary selects its own block and moves no playhead",
        "a block waits for idle time before its thumbnail is made, then shows a real picture of its own camera at the block's start, inside its box, without moving it",
        "a picture stays the identical image through the playhead, the selection, the preview source and a camera rename",
        "a picture is made again after its camera's pose, an edited keyframe of it, or scene content at the block's start changes; other cameras' blocks keep their image; undo restores the same image",
        "a picture made while an object is selected is the identical image: the viewport's marks are not in it",
        "narrow blocks give up the name first and the picture after, at their measured widths; each keeps a selectable body and names its camera in full in `title`",
        "while the playhead runs and pictures are made again, the camera preview shows the marker where the playhead has it, never where a picture does, no picture reaches the viewport's corner, and every click is answered",
        "a picture made of an imported model's placeholder settles ready without the model, and is made again when the model's load lands: it then shows the loaded model, read from the picture itself",
        "a picture made before a background image's texture arrives settles ready on the plain colour, and is made again when the texture arrives and shows it",
        "a background that cannot be loaded and a model whose load fails each make every picture again; each settles ready, nothing stays pending, and the failure writes nothing",
        "at a shared boundary the block on the right has the outline, at the endpoint the last block, beyond it none, and the playhead picks no block",
        "an editable block body offers a grab and a read-only block keeps the pointer; a boundary handle keeps its resize cursor",
        "from the press on the pointer is a closed hand, in the block and in the surface that owns the pointer, outside the track too; a boundary being resized keeps its cursor from the surface",
        "past the threshold the pressed block alone follows the pointer 1:1 and sideways only; the other blocks, the playhead and the block under it stay, and nothing is written and no text is selected",
        "a carried block is lifted over the others, with a shadow and a little see-through, at its own size, and stops inside either edge of the track",
        "where a release would change the order, one line stands in the gap the carried block would be let into: 3px thick, in the accent colour, through the whole track, with a chevron at either end pointing to the line's centre, over every block and under the playhead, and taking no pointer; it jumps from gap to gap as the block is carried past its neighbours, stands before the block that would follow it, at the end of the last block when it would be last and at the start of the track when it would be first, kept just inside the track, and is gone while the order would hold, on Escape and after the release; flat against either edge of the track a block is let in last or first although its centre has not passed its neighbour's; a resize has no line",
        "a drag from a thumbnail carries the block and an outside release saves the reorder; from the first frame after the release every block is where the new order puts it, none is carried, and the reply moves nothing",
        "a release that changes the order takes the playhead with the dragged block, once and in the frame of the release, to where the block now starts, and the outline is on it there; a save the server refuses puts the order and the playhead back together, names the reason and attempts one write",
        "while a block is carried `+`, the main duration, camera deletion, undo and redo wait, and no delete button is in the track",
        "Escape, a cancelled pointer and a lost focus put the carried block back at once; a release that keeps the order puts it back too; none of them writes or moves the playhead",
        "after each of those cancellations, letting go on an empty stretch of the lane or on the ruler moves no playhead, selects nothing and writes nothing",
        "a block carried while it is in keyboard focus, as after an Escape, is painted as it is carried without it: no ring and no fill of keyboard focus; once the drag is over the ring is back",
        "resize cancellation and zero-length and overflowing resizes write nothing; persisted ripple timing, and one-step undo and redo",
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
