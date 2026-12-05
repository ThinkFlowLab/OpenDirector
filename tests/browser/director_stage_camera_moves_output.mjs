/** Production-only camera movement journey, decoded MP4 landmarks and raw latency.
 * No in-page source imports, paid providers or background renderer. */
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import * as THREE from "three";
import * as os from "node:os";
import { makePanelGlb, probeMp4 } from "./director_stage_fixture.mjs";
import {
  parseLocalStageValue,
  sampleStageCamera,
  sampleStageCameraUp,
} from "../../src/canvas/stageDocument.ts";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);
const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
const zh = locale === "zh-CN";
const L = zh
  ? {
      open: "进入导演台",
      cameras: "机位",
      dynamic: "动态",
      spiral: "螺旋上升",
      dialog: "相机运镜",
      next: "下一步",
      cancel: "取消",
      apply: "应用运镜",
      edits: "应用编辑",
      path: "运动路径",
      composition: "起始构图",
      timing: "时间与预览",
      duration: "时长（秒）",
      start: "开始（秒）",
      time: "预览时间（秒）",
      convert: "将已保存运镜转换为关键帧",
      render: "合成预演 MP4",
      exportDialog: "导出视频",
      source: "机位来源",
      fps: "帧率",
      export: "导出",
      download: "下载预演 MP4",
      publish: "将预演视频加入画布",
      saved: "已保存到本机",
    }
  : {
      open: "Open director stage",
      cameras: "Cameras",
      dynamic: "Dynamic",
      spiral: "Spiral rise",
      dialog: "Camera movement",
      next: "Next",
      cancel: "Cancel",
      apply: "Apply movement",
      edits: "Apply edits",
      path: "Movement path",
      composition: "Starting composition",
      timing: "Timing and preview",
      duration: "Duration (s)",
      start: "Start (s)",
      time: "Preview time (s)",
      convert: "Convert saved movement to keyframes",
      render: "Render preview MP4",
      exportDialog: "Export video",
      source: "Camera source",
      fps: "Frame rate",
      export: "Export",
      download: "Download preview MP4",
      publish: "Add preview video to canvas",
      saved: "Saved on this device",
    };
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8065";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5265";
const out =
  process.env.CREATION_SCREENSHOTS ??
  `/tmp/opendirector-camera15-output-${locale}`;
mkdirSync(out, { recursive: true });
const pid = crypto.randomUUID(),
  did = crypto.randomUUID(),
  item = crypto.randomUUID(),
  setup = crypto.randomUUID();
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
  "Accept-Language": locale,
};
async function call(path, body, session = setup) {
  const r = await fetch(api + path, {
    headers: {
      ...headers,
      ...(session ? { "X-OpenDirector-Session": session } : {}),
    },
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(r.ok, await r.clone().text());
  return r.json();
}
async function send(type, payload, session = setup, expectedVersions = []) {
  const r = await call(
    `/api/creation/projects/${pid}/commands`,
    {
      projectId: pid,
      commandId: crypto.randomUUID(),
      type,
      payload,
      expectedVersions,
    },
    session,
  );
  assert.equal(r.status, "applied", JSON.stringify(r));
  return r;
}
const state = () => call(`/api/creation/projects/${pid}`, null, null),
  doc = (s) => s.editorDocuments.find((d) => d.id === did);
const v = (x, y, z) => ({ x, y, z }),
  pose = { position: v(0, 2, 10), target: v(0, 2, 0), fov: 45, roll: 0 };
const recipe = (id, presetId, parameters) => ({
  id,
  name: id,
  presetId,
  algorithmVersion: 1,
  start: 0,
  duration: 2.4,
  startingPose: structuredClone(pose),
  parameters,
  easing: { kind: "linear" },
});
const dolly = recipe("dolly", "dolly-zoom", {
    distance: 3,
    anchor: v(0, 2, 0),
  }),
  roll = recipe("roll", "roll", { angle: 70, baselineUp: v(0, 1, 0) });
const rig = (id, moves = []) => ({
  id,
  name: id,
  aspectRatio: "16:9",
  pose: structuredClone(pose),
  keyframes: [],
  moveClips: moves,
});
const object = (id, kind, color, position, scale) => ({
  id,
  name: id,
  kind,
  color,
  position,
  scale,
  rotation: v(0, 0, 0),
  visible: true,
  locked: false,
  opacity: 1,
  keyframes: [],
  motionClips: [],
});
assert.equal(
  (await call("/api/creation-test-health", null, null)).isolated,
  true,
);
await send(
  "project.create",
  { name: `Camera delivery ${locale} ${pid.slice(0, 8)}` },
  null,
);
await call(`/api/creation/projects/${pid}/open`, {});
const handle = crypto.randomUUID();
const upload = await fetch(
  `${api}/api/creation/projects/${pid}/uploads/${handle}`,
  {
    method: "PUT",
    headers: {
      ...headers,
      "X-OpenDirector-Session": setup,
      "Content-Type": "application/octet-stream",
      "X-Asset-Name": "registered-stage.glb",
      "X-Asset-Kind": "file",
    },
    body: makePanelGlb(1, [0.6, 0.15, 0.6]),
  },
);
assert.ok(upload.ok, await upload.text());
await send("asset.import", {
  uploadHandle: handle,
  name: "registered-stage.glb",
  expectedKind: "file",
});
const model = (await state()).assets.find(
  (a) => a.name === "registered-stage.glb",
);
const imported = {
  ...object("Registered model", "gltf", "#888888", v(3, 1, -2), v(1, 1, 1)),
  asset: {
    assetId: model.id,
    revision: model.revision,
    fingerprint: model.fingerprint,
    kind: model.kind,
  },
  role: "scene",
  format: "glb",
  animationNames: [],
  hasAnimation: false,
};
const performer = {
  ...object("Moving performer", "person", "#eac080", v(-0.8, 0, 0), v(1, 1, 1)),
  motionClips: [
    {
      id: "wave",
      start: 0,
      duration: 2.4,
      motion: { preset: "wave", amount: 1, speed: 1 },
    },
  ],
};
const mover = {
  ...object(
    "Moving blue sphere",
    "sphere",
    "#0000ff",
    v(0, 3, -2),
    v(0.3, 0.3, 0.3),
  ),
  keyframes: [0, 2.4].map((t) => ({
    id: `moving-${t}`,
    time: t,
    value: {
      position: v(t / 2.4 - 0.5, 3, -2),
      scale: v(0.3, 0.3, 0.3),
      rotation: v(0, 0, 0),
    },
  })),
};
await send("creation.batch", {
  operations: [
    {
      type: "editor.create",
      payload: {
        document: {
          id: did,
          projectId: pid,
          kind: "director",
          inputConnections: [],
          data: {
            background: "#151923",
            grid: false,
            duration: 2.4,
            fps: 25,
            aspectRatio: "16:9",
            activeCameraId: "spiral",
            cameraSource: "camera",
            cameras: [
              rig("spiral"),
              rig("dolly", [dolly]),
              rig("roll", [roll]),
            ],
            shots: [
              { id: "arc-cut", cameraId: "spiral", start: 0, duration: 0.8 },
              { id: "dolly-cut", cameraId: "dolly", start: 0.8, duration: 0.8 },
              { id: "roll-cut", cameraId: "roll", start: 1.6, duration: 0.8 },
            ],
            objects: [
              performer,
              mover,
              object(
                "red",
                "sphere",
                "#ff0000",
                v(-2, 2, 0),
                v(0.35, 0.35, 0.35),
              ),
              object(
                "green",
                "sphere",
                "#00ff00",
                v(2, 2, 0),
                v(0.35, 0.35, 0.35),
              ),
              imported,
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
          title: "Camera output",
          binding: { role: "editor", objectRef: { id: did, kind: "director" } },
        },
      },
    },
  ],
});
await fetch(`${api}/api/creation/sessions/${setup}`, {
  method: "DELETE",
  headers,
});
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.CHROMIUM_PATH,
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
const page = await browser.newPage({
  locale,
  viewport: { width: 1700, height: 1100 },
  deviceScaleFactor: 1,
});
page.setDefaultTimeout(20000);
const errors = [],
  requests = [],
  samples = [],
  commandTrace = [];
let session;
page.on("pageerror", (e) => errors.push(e.message));
page.on("request", (r) => {
  session = r.headers()["x-opendirector-session"] ?? session;
  if (/^\/(src|tests)\//.test(new URL(r.url()).pathname))
    requests.push(r.url());
});
page.on("response", async (response) => {
  if (new URL(response.url()).pathname.endsWith("/commands")) {
    try {
      commandTrace.push({
        request: response.request().postDataJSON(),
        receipt: await response.json(),
      });
    } catch {}
  }
});
await page.addInitScript((locale) => {
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
  localStorage.setItem("opendirector.locale.v1", locale);
  const original = VideoEncoder.isConfigSupported.bind(VideoEncoder);
  VideoEncoder.isConfigSupported = async (config) => {
    if (window.__holdCameraRender) {
      window.__cameraRenderGate = true;
      await new Promise((resolve) => (window.__releaseCameraRender = resolve));
      window.__holdCameraRender = false;
    }
    return original(config);
  };
}, locale);
const dialog = page.getByRole("dialog", { name: L.dialog, exact: true });
async function until(predicate) {
  for (let i = 0; i < 200; i++) {
    const s = await state();
    if (predicate(s)) return s;
    await page.waitForTimeout(50);
  }
  throw Error("Stored state did not settle");
}
async function open() {
  await page.getByRole("button", { name: L.open, exact: true }).click();
  await page.getByRole("tab", { name: L.cameras, exact: true }).click();
  await page.getByRole("button", { name: L.dynamic, exact: true }).click();
}
async function agent(type, payload) {
  const current = doc(await state());
  const r = await call(
    "/api/creation-test-agent-storyboard",
    {
      projectId: pid,
      tool: "execute_command",
      input: {
        type,
        payload,
        expectedVersions: [
          {
            objectType: "editor_document",
            id: did,
            revision: current.revision,
          },
        ],
      },
    },
    session,
  );
  assert.equal(r.status, "applied", JSON.stringify(r));
  return r;
}
async function apply() {
  await page.getByRole("button", { name: L.edits, exact: true }).click();
  await page.locator(".cw-stage-console").waitFor({ state: "detached" });
}
// Start at trusted browser pointer/input event; second rAF observes its painted
// state. Readiness also waits for both current dual-preview PNGs to decode.
async function measure(action, kind, { changed = false } = {}) {
  await page.evaluate(
    ({ kind, changed }) => {
      const images = () => [
        ...document.querySelectorAll(".cw-stage-move-previews img"),
      ];
      const old = images()
        .map((i) => i.src)
        .join();
      window.__latency = null;
      const start = (event) => {
        if (!event.isTrusted) return;
        removeEventListener(
          kind === "numeric" ? "input" : "pointerdown",
          start,
          true,
        );
        const began = performance.now();
        let feedback;
        const tick = () => {
          requestAnimationFrame(() => {
            const now = performance.now();
            const dialog = document.querySelector(
              '[role="dialog"].cw-stage-move-editor',
            );
            const imgs = dialog ? [...dialog.querySelectorAll("img")] : [];
            const control = dialog?.querySelector("input[type=range]");
            const valuePainted =
              kind === "open" ||
              Number(dialog?.querySelector("output")?.textContent) ===
                Number(control?.value);
            if (dialog && valuePainted) feedback ??= now;
            if (
              dialog &&
              feedback !== undefined &&
              dialog
                .querySelector(".cw-stage-move-previews")
                ?.getAttribute("aria-busy") !== "true" &&
              imgs.length >= 2 &&
              imgs.every((i) => i.complete && i.naturalWidth > 0) &&
              (!changed || imgs.map((i) => i.src).join() !== old) &&
              (!dialog
                .querySelector(".cw-stage-move-previews")
                ?.hasAttribute("data-preview-time") ||
                Number(
                  dialog.querySelector(".cw-stage-move-previews").dataset
                    .previewTime,
                ) === Number(control.value))
            ) {
              window.__latency = {
                feedbackMs: feedback - began,
                readyMs: now - began,
              };
            } else tick();
          });
        };
        requestAnimationFrame(tick);
      };
      addEventListener(
        kind === "numeric" ? "input" : "pointerdown",
        start,
        true,
      );
    },
    { kind, changed },
  );
  await action();
  await page.waitForFunction(() => window.__latency);
  const s = await page.evaluate(() => window.__latency);
  samples.push({ kind, ...s });
  return s;
}
// Public geometry and authoritative project seams. The production fixture's
// director framing is derived from its initial path, rather than the unrelated
// geometry-only fixture. Pointer placement is separate from the media oracle.
const positionLabel = zh ? "起始位置" : "Starting position";
const targetLabel = zh ? "起始目标" : "Starting target";
const playheadLabel = zh ? "舞台播放位置" : "Stage playhead";
const values = async (field) =>
  Object.fromEntries(
    await Promise.all(
      ["x", "y", "z"].map(async (axis) => [
        axis,
        Number(
          await dialog
            .getByLabel(
              `${field === "position" ? positionLabel : targetLabel} ${axis.toUpperCase()}`,
              { exact: true },
            )
            .inputValue(),
        ),
      ]),
    ),
  );
async function geometryDraft() {
  const before = doc(await state()),
    mainTime = await page
      .getByLabel(playheadLabel, { exact: true })
      .inputValue();
  const initial = {
    ...recipe("draft", "spiral-rise", {
      center: v(0, 2, 0),
      sweep: 90,
      orbitDirection: "clockwise",
      height: 1,
    }),
    duration: 2,
  };
  const fixture = parseLocalStageValue({
    format: "opendirector-local-stage",
    version: 2,
    ...before.data,
  });
  fixture.cameras[0].moveClips = [initial];
  const points = Array.from(
    { length: 33 },
    (_, i) => sampleStageCamera(fixture, "spiral", (2 * i) / 32).position,
  );
  const bounds = new THREE.Box3().setFromPoints(
    [
      ...points,
      ...fixture.objects.flatMap((o) => [
        o.position,
        ...o.keyframes.map((k) => k.value.position),
      ]),
      initial.startingPose.target,
    ].map((p) => new THREE.Vector3(p.x, p.y, p.z)),
  );
  const center = bounds.getCenter(new THREE.Vector3()),
    radius = Math.max(3, bounds.getSize(new THREE.Vector3()).length() * 0.9);
  const view = new THREE.PerspectiveCamera(45, 16 / 9, 0.05, 1000);
  view.position
    .copy(center)
    .add(new THREE.Vector3(radius, radius * 0.8, radius));
  view.lookAt(center);
  view.updateMatrixWorld();
  const surface = dialog.locator("[data-move-geometry] canvas");
  await surface.waitFor();
  const drag = async (field, pixels = 5) => {
    await surface.scrollIntoViewIfNeeded();
    const box = await surface.boundingBox(),
      before = await values(field);
    const project = (p) => {
      const a = new THREE.Vector3(p.x, p.y, p.z).project(view);
      return {
        x: box.x + ((a.x + 1) * box.width) / 2,
        y: box.y + ((1 - a.y) * box.height) / 2,
      };
    };
    const a = project(before),
      b = project({ ...before, x: before.x + 1 }),
      length = Math.hypot(b.x - a.x, b.y - a.y),
      dx = (b.x - a.x) / length,
      dy = (b.y - a.y) / length;
    const from = {
      x: a.x + dx * box.height * 0.09,
      y: a.y + dy * box.height * 0.09,
    };
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(from.x + dx * pixels, from.y + dy * pixels, {
      steps: 1,
    });
    await page.mouse.up();
    const after = await values(field);
    assert.ok(
      (after.x - before.x) * pixels > 0,
      JSON.stringify({ field, before, after, from, box }),
    );
    assert.ok(
      Math.abs(after.y - before.y) < 1e-8 &&
        Math.abs(after.z - before.z) < 1e-8,
    );
    return { before, after };
  };
  // Geometry has a different first-feedback condition from the preview slider:
  // a changed endpoint field after paint, then two NEW decoded preview images.
  for (let index = 0; index < 12; index++) {
    await page.evaluate((label) => {
      const input = document.querySelector(`input[aria-label="${label} X"]`),
        previous = input.value;
      const previews = document.querySelector(".cw-stage-move-previews");
      const old = [...previews.querySelectorAll("img")].map((i) => i.src);
      window.__geometryLatency = null;
      const start = (e) => {
        if (!e.isTrusted) return;
        removeEventListener("pointerdown", start, true);
        const began = performance.now();
        let feedback;
        const poll = () =>
          requestAnimationFrame(() =>
            requestAnimationFrame(() => {
              const now = performance.now();
              if (input.value !== previous) feedback ??= now;
              const images = [...previews.querySelectorAll("img")];
              if (
                feedback !== undefined &&
                previews.getAttribute("aria-busy") !== "true" &&
                images.length === 2 &&
                images.every(
                  (image, i) =>
                    image.complete &&
                    image.naturalWidth > 0 &&
                    image.src !== old[i],
                )
              )
                window.__geometryLatency = {
                  feedbackMs: feedback - began,
                  readyMs: now - began,
                };
              else poll();
            }),
          );
        poll();
      };
      addEventListener("pointerdown", start, true);
    }, positionLabel);
    const endpoints = await drag("position", index % 2 ? -3 : 3);
    await page.waitForFunction(() => window.__geometryLatency);
    samples.push({
      kind: "geometry",
      index,
      ...(await page.evaluate(() => window.__geometryLatency)),
      ...endpoints,
    });
  }
  await drag("position", 2);
  await dialog
    .getByRole("button", {
      name: zh ? "移动草稿目标" : "Move draft target",
      exact: true,
    })
    .click();
  const target = await drag("target", 3);
  const camera = await values("position");
  // Same schema-valid vertical sightline goes through UI and Agent admission.
  for (const axis of ["x", "y", "z"])
    await dialog
      .getByLabel(`${targetLabel} ${axis.toUpperCase()}`, { exact: true })
      .fill(String(axis === "y" ? camera.y + 1 : camera[axis]));
  await dialog.getByRole("alert").waitFor();
  const invalid = {
    ...initial,
    id: "invalid-orientation",
    startingPose: {
      ...pose,
      position: camera,
      target: { ...camera, y: camera.y + 1 },
    },
  };
  const response = await call(
    "/api/creation-test-agent-storyboard",
    {
      projectId: pid,
      tool: "query",
      input: {
        type: "director.cameraMove.preview",
        objectId: did,
        cameraId: "spiral",
        clip: invalid,
      },
    },
    session,
  );
  assert.equal(response.canApply, false, JSON.stringify(response));
  assert.equal(response.reason, "camera_move_geometry");
  assert.equal(
    /[\u3400-\u9fff]/.test(await dialog.getByRole("alert").innerText()),
    zh,
  );
  const rejected = await call(
    "/api/creation-test-agent-storyboard",
    {
      projectId: pid,
      tool: "execute_command",
      input: {
        type: "director.cameraMove.put",
        payload: { documentId: did, cameraId: "spiral", clip: invalid },
        expectedVersions: [
          { objectType: "editor_document", id: did, revision: before.revision },
        ],
      },
    },
    session,
  );
  assert.equal(rejected.status, "rejected");
  assert.equal(rejected.issues[0].code, "camera_move_geometry");
  assert.deepEqual(doc(await state()), before);
  for (const axis of ["x", "y", "z"])
    await dialog
      .getByLabel(`${targetLabel} ${axis.toUpperCase()}`, { exact: true })
      .fill(String(target.after[axis]));
  await dialog.getByLabel(`${targetLabel} Y`, { exact: true }).fill("2.05");
  await dialog.getByRole("alert").waitFor({ state: "detached" });
  const edited = {
    position: await values("position"),
    target: await values("target"),
  };
  assert.equal(
    await page.getByLabel(playheadLabel, { exact: true }).inputValue(),
    mainTime,
  );
  assert.deepEqual(doc(await state()), before);
  await page.screenshot({ path: `${out}/integrated-geometry.png` });
  await dialog.getByRole("button", { name: L.cancel, exact: true }).click();
  assert.deepEqual(
    doc(await state()),
    before,
    "cancel geometry writes nothing",
  );
  await page.getByRole("button", { name: L.spiral, exact: true }).click();
  for (const field of ["position", "target"])
    for (const axis of ["x", "y", "z"])
      await dialog
        .getByLabel(
          `${field === "position" ? positionLabel : targetLabel} ${axis.toUpperCase()}`,
          { exact: true },
        )
        .fill(String(edited[field][axis]));
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  const catalog = JSON.parse(
    readFileSync(
      new URL("../../src/contracts/cameraMovePresets.json", import.meta.url),
    ),
  );
  const sharedCatalog = await call(
    "/api/creation-test-agent-storyboard",
    {
      projectId: pid,
      tool: "query",
      input: { type: "director.cameraMove.presets" },
    },
    session,
  );
  assert.deepEqual(
    sharedCatalog,
    catalog,
    "UI artifact equals live Agent domain catalog",
  );
  const selector = dialog.getByRole("combobox", { name: L.path, exact: true });
  assert.deepEqual(
    await selector
      .locator("option")
      .evaluateAll((options) => options.map((o) => o.value)),
    catalog.map((p) => p.id),
  );
  assert.deepEqual(
    await selector.locator("option").allTextContents(),
    catalog.map((p) => p.names[locale]),
  );
  const contract = catalog.find((p) => p.id === "spiral-rise");
  for (const [key, label] of [
    ["height", zh ? "高度变化（米）" : "Height change (m)"],
    ["sweep", zh ? "扫角（度）" : "Sweep (°)"],
  ]) {
    const input = dialog.getByLabel(label, { exact: true });
    for (const attr of ["min", "max"])
      assert.equal(
        await input.getAttribute(attr),
        String(contract.parameters[key][attr]),
      );
    assert.equal(
      await input.inputValue(),
      String(contract.parameters[key].default),
    );
  }
  writeFileSync(
    `${out}/integrated-draft.json`,
    JSON.stringify(
      {
        before,
        edited,
        target,
        response,
        rejected,
        mainTime,
        catalog: contract,
      },
      null,
      2,
    ),
  );
  return edited;
}
async function diskReopen(expected) {
  const health = await call("/api/creation-test-health", null, null);
  const snapshot = JSON.parse(
    execFileSync(
      process.env.PYTHON ?? ".venv/bin/python",
      [
        "-c",
        `
import sys
from pathlib import Path
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.creation_projects import CreationProjects
print(CreationProjects(LocalProjects(Path(sys.argv[1]))).snapshot(sys.argv[2]).model_dump_json(by_alias=True))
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
  assert.deepEqual(
    doc(snapshot),
    expected,
    "fresh Python store reopens exact persisted document",
  );
  writeFileSync(
    `${out}/disk-reopened-${expected.revision}.json`,
    JSON.stringify(snapshot, null, 2),
  );
}
async function sameRecipeConflict(saved) {
  const clip = saved.data.cameras[0].moveClips[0];
  await page.locator(`[data-camera-move-id="${clip.id}"]`).click();
  await dialog.locator("[data-move-geometry] canvas").waitFor();
  await dialog
    .getByLabel(`${positionLabel} X`, { exact: true })
    .fill(String(clip.startingPose.position.x + 0.15));
  const preserved = await values("position");
  const changed = structuredClone(clip);
  changed.name = "Agent intervening recipe";
  changed.parameters.sweep = 75;
  const intervening = structuredClone(doc(await state()));
  intervening.data.cameras[0].moveClips[0] = changed;
  intervening.data.cameras[0].name = "Agent refreshed camera";
  const refreshed = page.waitForResponse(async (response) => {
    if (!new URL(response.url()).pathname.endsWith(`/projects/${pid}/canvas`))
      return false;
    try {
      return doc((await response.json()).snapshot).revision > saved.revision;
    } catch {
      return false;
    }
  });
  await agent("editor.save", { document: intervening });
  const projection = (await (await refreshed).json()).snapshot;
  // Observe the event-driven authoritative projection, then the open editor
  // deliberately retaining its mount-time basis; elapsed time is not evidence.
  const frozenCameraName = await page
    .locator(".cw-stage-camera-tree-row")
    .allTextContents();
  assert.ok(
    frozenCameraName.some((name) => name.includes(saved.data.cameras[0].name)),
    "open editor retains its original editing basis after observed projection refresh",
  );
  await page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.apply, exact: true }).click();
  await dialog.getByRole("alert").waitFor();
  const current = doc(await state());
  const rejection = commandTrace.findLast(
    (entry) => entry.receipt.status === "rejected",
  );
  assert.equal(rejection.receipt.issues[0].code, "revision_conflict");
  assert.equal(
    rejection.request.expectedVersions.find(
      (version) => version.objectType === "editor_document",
    ).revision,
    saved.revision,
    "stale draft retains original revision after project refresh",
  );
  assert.deepEqual(
    current.data.cameras[0].moveClips[0],
    changed,
    "stale draft never overwrites same recipe changed by Agent",
  );
  await dialog
    .getByRole("button", { name: zh ? "上一步" : "Back", exact: true })
    .click();
  await dialog
    .getByRole("button", { name: zh ? "上一步" : "Back", exact: true })
    .click();
  assert.deepEqual(
    await values("position"),
    preserved,
    "rejected draft retains numeric/geometry input",
  );
  await page.screenshot({ path: `${out}/same-recipe-conflict.png` });
  await dialog.getByRole("button", { name: L.cancel, exact: true }).click();
  await page
    .getByRole("button", {
      name: zh ? "关闭编辑器" : "Close editor",
      exact: true,
    })
    .click();
  await page.locator(".cw-stage-console").waitFor({ state: "detached" });
  await page.reload();
  await open();
  await page.locator(`[data-camera-move-id="${clip.id}"]`).click();
  assert.deepEqual(
    await values("position"),
    changed.startingPose.position,
    "explicit reopen reads confirmed recipe",
  );
  await dialog.getByRole("button", { name: L.cancel, exact: true }).click();
  writeFileSync(
    `${out}/same-recipe-conflict.json`,
    JSON.stringify(
      {
        saved,
        preserved,
        changed,
        current,
        projection,
        frozenCameraName,
        commandTrace,
      },
      null,
      2,
    ),
  );
}
function project(stage, cameraId, at, point) {
  const p = sampleStageCamera(stage, cameraId, at),
    up = sampleStageCameraUp(stage, cameraId, at);
  const camera = new THREE.PerspectiveCamera(p.fov, 16 / 9, 0.05, 1000);
  camera.position.set(p.position.x, p.position.y, p.position.z);
  camera.up.set(up.x, up.y, up.z).normalize();
  camera.lookAt(p.target.x, p.target.y, p.target.z);
  camera.rotateZ(p.roll ?? 0);
  camera.updateMatrixWorld();
  const s = new THREE.Vector3(point.x, point.y, point.z).project(camera);
  return { x: (s.x + 1) * 160, y: (1 - s.y) * 90 };
}
function decoded(path, stage, source) {
  const probe = probeMp4(path);
  assert.ok(Math.abs(probe.duration - 2.4) < 0.00002);
  assert.equal(probe.stream.r_frame_rate, "25/1");
  assert.equal(Number(probe.stream.nb_read_frames), 60);
  const rgb = execFileSync(
    "ffmpeg",
    [
      "-v",
      "error",
      "-i",
      path,
      "-vf",
      "scale=320:180",
      "-fps_mode",
      "passthrough",
      "-pix_fmt",
      "rgb24",
      "-f",
      "rawvideo",
      "-",
    ],
    { maxBuffer: 20 * 1024 * 1024 },
  );
  const observations = [];
  for (const frame of [0, 5, 10, 19, 20, 25, 30, 39, 40, 45, 50, 59]) {
    const at = frame / 25,
      cameraId =
        source === "storyboard"
          ? at < 0.8
            ? "spiral"
            : at < 1.6
              ? "dolly"
              : "roll"
          : "spiral";
    const pixels = rgb.subarray(
      frame * 320 * 180 * 3,
      (frame + 1) * 320 * 180 * 3,
    );
    for (const [color, point, channel] of [
      ["red", v(-2, 2.21, 0), 0],
      ["green", v(2, 2.21, 0), 1],
      ["blue", v(at / 2.4 - 0.5, 3.18, -2), 2],
      ["registered-magenta-model", v(3, 1, -2), 3],
    ]) {
      // The imported flat panel intentionally becomes edge-on during the
      // orbit. Its front-facing first frame proves registered model pixels;
      // the three spherical landmarks remain observable at every timestamp.
      if (channel === 3 && frame !== 0) continue;
      let x = 0,
        y = 0,
        count = 0;
      for (let i = 0; i < pixels.length; i += 3) {
        if (
          channel === 3
            ? pixels[i] > 65 &&
              pixels[i + 2] > 65 &&
              Math.min(pixels[i], pixels[i + 2]) > pixels[i + 1] * 1.6
            : pixels[i + channel] > 65 &&
              pixels[i + channel] > pixels[i + ((channel + 1) % 3)] * 2 &&
              pixels[i + channel] > pixels[i + ((channel + 2) % 3)] * 2
        ) {
          x += (i / 3) % 320;
          y += Math.floor(i / 3 / 320);
          count++;
        }
      }
      assert.ok(count > 3, `${source} ${at} ${color} marker visible`);
      const actual = { x: x / count, y: y / count },
        expected = project(stage, cameraId, at, point),
        error = Math.hypot(actual.x - expected.x, actual.y - expected.y);
      observations.push({
        frame,
        at,
        cameraId,
        color,
        count,
        actual,
        expected,
        error,
      });
      assert.ok(
        error < 3,
        `${source} frame${frame} ${color} displacement${error}`,
      );
    }
  }
  return { probe, observations };
}
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${pid}?creation=unified`);
  await page.getByText(L.saved, { exact: true }).waitFor();
  await page.locator(`.react-flow__node[data-id="${item}"]`).click();
  await open();
  await page
    .locator(".cw-stage-camera-tree-row")
    .getByRole("button", { name: "spiral", exact: true })
    .click();
  const before = doc(await state());
  for (let i = 0; i < 12; i++) {
    await measure(
      () => page.getByRole("button", { name: L.spiral, exact: true }).click(),
      "open",
    );
    await dialog.getByRole("button", { name: L.cancel, exact: true }).click();
    await dialog.waitFor({ state: "detached" });
    assert.equal(
      await page
        .getByRole("button", { name: L.spiral, exact: true })
        .evaluate((e) => e === document.activeElement),
      true,
    );
  }
  assert.deepEqual(
    doc(await state()),
    before,
    "cancelled wizards save no content",
  );
  await page.getByRole("button", { name: L.spiral, exact: true }).click();
  let integratedGeometry = null;
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  const duration = dialog.getByLabel(L.duration, { exact: true });
  await duration.fill("2.4");
  await duration.press("Tab");
  for (let i = 0; i < 12; i++) {
    await measure(
      async () => {
        const control = dialog.getByLabel(L.time, { exact: true });
        await control.focus();
        await control.press(i % 2 ? "ArrowLeft" : "ArrowRight");
      },
      "numeric",
      { changed: true },
    );
    assert.equal(
      await dialog
        .getByLabel(L.time, { exact: true })
        .evaluate((e) => e === document.activeElement),
      true,
    );
  }

  const slider = dialog.getByLabel(L.time, { exact: true });
  const sliderBox = await slider.boundingBox();
  assert.ok(sliderBox);
  for (let i = 0; i < 12; i++) {
    await measure(
      () =>
        page.mouse.click(
          sliderBox.x + sliderBox.width * (i % 2 ? 0.7 : 0.3),
          sliderBox.y + sliderBox.height / 2,
        ),
      "pointer",
      { changed: true },
    );
  }
  if (process.env.DIRECTOR_STAGE_PERF_ONLY !== "1") {
    await dialog
      .getByRole("button", { name: zh ? "上一步" : "Back", exact: true })
      .click();
    await dialog
      .getByRole("button", { name: zh ? "上一步" : "Back", exact: true })
      .click();
    integratedGeometry = await geometryDraft();
    await dialog.getByRole("button", { name: L.next, exact: true }).click();
    await dialog.getByLabel(L.duration, { exact: true }).fill("2.4");
  }
  await page.screenshot({ path: `${out}/wizard.png` });
  const metric = (kind) => {
    const raw = samples.filter((s) => s.kind === kind).slice(2),
      sorted = (key) => raw.map((s) => s[key]).sort((a, b) => a - b),
      p = (key, q) => sorted(key)[Math.ceil(raw.length * q) - 1];
    return {
      raw,
      feedbackP90: p("feedbackMs", 0.9),
      readyMedian: p("readyMs", 0.5),
      readyP90: p("readyMs", 0.9),
    };
  };
  const performanceEvidence = {
    measuredAt: new Date().toISOString(),
    projectId: pid,
    documentId: did,
    host: {
      platform: os.platform(),
      release: os.release(),
      cpu: os.cpus()[0].model,
      logicalCpus: os.cpus().length,
      load: os.loadavg(),
      freeMemory: os.freemem(),
    },
    locale,
    viewport: page.viewportSize(),
    dpr: 1,
    browser: browser.version(),
    samples,
    open: metric("open"),
    numeric: metric("numeric"),
    pointer: metric("pointer"),
    ...(integratedGeometry ? { geometry: metric("geometry") } : {}),
  };
  writeFileSync(
    `${out}/performance.json`,
    JSON.stringify(performanceEvidence, null, 2),
  );
  if (process.env.DIRECTOR_STAGE_PERF_ONLY === "1") {
    console.log(JSON.stringify(performanceEvidence));
    process.exitCode = 0;
  } else {
    const invalid = await call(
      `/api/creation/projects/${pid}/commands`,
      {
        projectId: pid,
        commandId: crypto.randomUUID(),
        type: "director.cameraMove.retime",
        payload: {
          documentId: did,
          cameraId: "dolly",
          clipId: "dolly",
          edge: "right",
          time: 3,
        },
        expectedVersions: [
          {
            objectType: "editor_document",
            id: did,
            revision: doc(await state()).revision,
          },
        ],
      },
      session,
    );
    assert.equal(invalid.status, "rejected");
    assert.equal(invalid.issues[0].code, "camera_move_timing");
    assert.equal(/[\u3400-\u9fff]/.test(invalid.issues[0].message), zh);
    writeFileSync(
      `${out}/backend-error.json`,
      JSON.stringify(invalid, null, 2),
    );
    const preview = dialog.locator(".cw-stage-move-previews");
    const playback = [];
    await dialog
      .getByRole("button", {
        name: zh ? "播放预览" : "Play preview",
        exact: true,
      })
      .click();
    for (let i = 0; i < 2; i++) {
      const prior = Number(await preview.getAttribute("data-preview-time"));
      await page.waitForFunction(
        (prior) =>
          Number(
            document
              .querySelector(".cw-stage-move-previews")
              ?.getAttribute("data-preview-time"),
          ) >
          prior + 0.05,
        prior,
      );
      playback.push({
        at: Number(await preview.getAttribute("data-preview-time")),
        images: await preview
          .locator("img")
          .evaluateAll((imgs) => imgs.map((img) => img.src)),
      });
    }
    await dialog
      .getByRole("button", {
        name: zh ? "暂停预览" : "Pause preview",
        exact: true,
      })
      .click();
    assert.notDeepEqual(playback[1].images, playback[0].images);
    writeFileSync(`${out}/playback.json`, JSON.stringify(playback, null, 2));
    await dialog.getByRole("button", { name: L.apply, exact: true }).click();
    await dialog.waitFor({ state: "detached" });
    await until((s) => doc(s).data.cameras[0].moveClips?.length === 1);
    assert.equal(
      commandTrace.filter(
        (e) =>
          e.request.type === "creation.batch" && e.receipt.status === "applied",
      ).length,
      1,
      "one logical Apply",
    );
    await apply();
    const saved = doc(await state());
    assert.deepEqual(
      saved.data.cameras[0].moveClips[0].startingPose.position,
      integratedGeometry.position,
    );
    assert.deepEqual(
      saved.data.cameras[0].moveClips[0].startingPose.target,
      integratedGeometry.target,
    );
    await diskReopen(saved);
    assert.equal(saved.data.cameras[0].moveClips[0].duration, 2.4);
    await page.reload();
    await open();
    await sameRecipeConflict(saved);
    const clip = saved.data.cameras[0].moveClips[0];
    await page.locator(`[data-camera-move-id="${clip.id}"]`).click();
    await dialog.getByRole("button", { name: L.next, exact: true }).click();
    await dialog.getByRole("button", { name: L.next, exact: true }).click();
    await dialog.getByLabel(L.duration, { exact: true }).fill("2.2");
    await dialog.getByRole("button", { name: L.apply, exact: true }).click();
    await dialog.waitFor({ state: "detached" });
    await until((s) => doc(s).data.cameras[0].moveClips[0].duration === 2.2);
    await apply();
    await open();
    // Reopen proves timing persisted. Restore full path length with shared Agent.
    const updated = doc(await state()).data.cameras[0].moveClips[0];
    await agent("director.cameraMove.retime", {
      documentId: did,
      cameraId: "spiral",
      clipId: updated.id,
      edge: "right",
      time: 2.4,
    });
    await page.reload();
    await open();
    const renders = [];
    for (const source of ["storyboard", "spiral"]) {
      let accepted = await state(),
        frozen = doc(accepted);
      let stage = parseLocalStageValue({
        format: "opendirector-local-stage",
        version: 2,
        ...frozen.data,
      });
      await page.evaluate(() => {
        window.__holdCameraRender = true;
        window.__cameraRenderGate = false;
      });
      await page.getByRole("button", { name: L.render, exact: true }).click();
      const exportDialog = page.getByRole("dialog", {
        name: L.exportDialog,
        exact: true,
      });
      await exportDialog.getByLabel(L.source).selectOption(source);
      await exportDialog.getByLabel(L.fps).selectOption("25");
      await exportDialog
        .getByRole("button", { name: L.export, exact: true })
        .click();
      await page.waitForFunction(() => window.__cameraRenderGate, {
        timeout: 30000,
      });
      accepted = await state();
      frozen = doc(accepted);
      stage = parseLocalStageValue({
        format: "opendirector-local-stage",
        version: 2,
        ...frozen.data,
      });
      const changed = structuredClone(frozen.data.cameras[0].moveClips[0]);
      changed.parameters.sweep = source === "storyboard" ? 120 : 90;
      changed.name = `Later ${source}`;
      await agent("director.cameraMove.put", {
        documentId: did,
        cameraId: "spiral",
        clip: changed,
      });
      await page.evaluate(() => window.__releaseCameraRender());
      const download = page.getByRole("button", {
        name: L.download,
        exact: true,
      });
      await download.waitFor({ timeout: 180000 });
      const pending = page.waitForEvent("download");
      await download.click();
      const path = `${out}/${source}.mp4`;
      await (await pending).saveAs(path);
      const motion = decoded(path, stage, source);
      await page.getByRole("button", { name: L.publish, exact: true }).click();
      const published = await until((s) =>
        s.assets.some(
          (a) =>
            a.provenance.directorRender?.acceptedProjectCursor ===
            accepted.eventCursor,
        ),
      );
      const asset = published.assets.find(
        (a) =>
          a.provenance.directorRender?.acceptedProjectCursor ===
          accepted.eventCursor,
      );
      const evidence = asset.provenance.directorRender;
      assert.equal(evidence.sourceEditorRevision, frozen.revision);
      const execution = published.editorDocuments.find(
        (d) => d.id === asset.provenance.editorDocumentId,
      );
      assert.deepEqual(execution.data, frozen.data);
      assert.notDeepEqual(
        doc(published).data.cameras[0].moveClips[0],
        frozen.data.cameras[0].moveClips[0],
      );
      renders.push({
        source,
        accepted,
        frozen,
        changed,
        evidence,
        asset,
        motion,
      });
      await page.screenshot({ path: `${out}/${source}-output.png` });
      await page.reload();
      await open();
    }
    // Finish the same project by converting the saved curved movement and
    // verifying its recipe disappears in favor of editable ordinary channels.
    const preconvert = doc(await state()),
      convertClip = preconvert.data.cameras[0].moveClips[0];
    await page.locator(`[data-camera-move-id="${convertClip.id}"]`).click();
    await dialog.getByRole("button", { name: L.convert, exact: true }).click();
    await dialog.waitFor({ state: "detached" });
    const converted = doc(
      await until((s) => !doc(s).data.cameras[0].moveClips?.length),
    );
    assert.ok(converted.data.cameras[0].channels.position.length > 2);
    await apply();
    await page.reload();
    await open();
    assert.deepEqual(doc(await state()).data, converted.data);
    await diskReopen(doc(await state()));
    const stages = [preconvert, converted].map((document) =>
      parseLocalStageValue({
        format: "opendirector-local-stage",
        version: 2,
        ...document.data,
      }),
    );
    const conversionSamples = [
      ...new Set([
        0,
        0.1234,
        2.4,
        ...Array.from({ length: 61 }, (_, frame) => frame / 25),
      ]),
    ].map((at) => ({
      at,
      poses: stages.map((stage) => sampleStageCamera(stage, "spiral", at)),
      ups: stages.map((stage) => sampleStageCameraUp(stage, "spiral", at)),
    }));
    for (const entry of conversionSamples) {
      for (const field of ["position", "target"])
        assert.ok(
          Math.hypot(
            ...["x", "y", "z"].map(
              (axis) =>
                entry.poses[0][field][axis] - entry.poses[1][field][axis],
            ),
          ) < 3e-5,
          `converted ${field} at ${entry.at}`,
        );
      assert.ok(Math.abs(entry.poses[0].fov - entry.poses[1].fov) < 3e-5);
      assert.ok(
        Math.hypot(
          ...["x", "y", "z"].map(
            (axis) => entry.ups[0][axis] - entry.ups[1][axis],
          ),
        ) < 3e-7,
      );
    }
    writeFileSync(
      `${out}/conversion-samples.json`,
      JSON.stringify(conversionSamples, null, 2),
    );
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, []);
    for (const m of [
      performanceEvidence.open,
      performanceEvidence.numeric,
      performanceEvidence.pointer,
      performanceEvidence.geometry,
    ]) {
      assert.ok(m.feedbackP90 <= 100, `feedback P90${m.feedbackP90}`);
      assert.ok(m.readyMedian <= 500, `readiness median${m.readyMedian}`);
      assert.ok(m.readyP90 <= 1000, `readiness P90${m.readyP90}`);
    }
    writeFileSync(
      `${out}/evidence.json`,
      JSON.stringify(
        {
          status: "passed",
          locale,
          projectId: pid,
          documentId: did,
          itemId: item,
          saved,
          preconvert,
          converted,
          renders,
          performanceEvidence,
          errors,
          sourceRequests: requests,
        },
        null,
        2,
      ),
    );
    console.log(
      JSON.stringify({
        status: "passed",
        locale,
        projectId: pid,
        performanceEvidence,
      }),
    );
  }
} catch (e) {
  writeFileSync(
    `${out}/failure.json`,
    JSON.stringify(
      {
        message: e.stack,
        errors,
        samples,
        requests,
        commandTrace,
        projectId: pid,
        session,
      },
      null,
      2,
    ),
  );
  await page.screenshot({ path: `${out}/failure.png` }).catch(() => {});
  throw e;
} finally {
  await browser.close();
}
