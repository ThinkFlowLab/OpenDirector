import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { launchBrowser } from "../engine.mjs";
import { executable, pythonExecutable, sourcePythonPath } from "../host.mjs";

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
  const text = await response.text();
  assert.ok(response.ok, `${response.status}: ${text}`);
  return JSON.parse(text);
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
      tracks: [{ id: "visual", kind: "visual", title: "Visual", clips: [] }],
    },
  },
};
const importedTimeline = {
  fps: 20,
  width: 128,
  height: 96,
  importedAssets: [],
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

const settingsLabels = {
  "ar-EG": { settings: "الإعدادات", general: "عام", saved: "محفوظ على هذا الجهاز" },
  "en-US": { settings: "Settings", general: "General", saved: "Saved on this device" },
  "zh-CN": { settings: "设置", general: "通用", saved: "已保存到本机" },
};

async function switchLocaleViaSettings(page, target) {
  const current = await page.locator("html").getAttribute("lang");
  await page
    .getByRole("button", { name: settingsLabels[current].settings, exact: true })
    .click();
  const dialog = page.locator("#settings-dialog");
  await dialog
    .getByRole("button", { name: settingsLabels[current].general, exact: true })
    .click();
  await dialog.locator("#settings-language").selectOption(target);
  await dialog.locator(".cw-settings-close").click();
  await dialog.waitFor({ state: "hidden" });
  await page
    .getByText(settingsLabels[target].saved, { exact: true })
    .waitFor({ timeout: 15000 });
  assert.equal(await page.locator("html").getAttribute("lang"), target);
  assert.equal(
    await page.locator("html").getAttribute("dir"),
    target === "ar-EG" ? "rtl" : "ltr",
    "switching locale flips document direction without a reload",
  );
  assert.equal(
    await page.evaluate(() => localStorage.getItem("opendirector.locale.v1")),
    target,
    "the settings UI persists the chosen locale",
  );
}

async function assertLocaleSurvivesReload(page, target) {
  await page.reload();
  await page
    .getByText(settingsLabels[target].saved, { exact: true })
    .waitFor({ timeout: 15000 });
  assert.equal(await page.locator("html").getAttribute("lang"), target);
  assert.equal(
    await page.locator("html").getAttribute("dir"),
    target === "ar-EG" ? "rtl" : "ltr",
  );
  assert.equal(
    await page.evaluate(() => localStorage.getItem("opendirector.locale.v1")),
    target,
    "the chosen locale survives a reload",
  );
}

const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "ar-EG" });
  await page.addInitScript(() => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    if (!sessionStorage.getItem("opendirector.test.localeSeeded")) {
      localStorage.setItem("opendirector.locale.v1", "ar-EG");
      sessionStorage.setItem("opendirector.test.localeSeeded", "1");
    }
  });
  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
  await page
    .getByText("محفوظ على هذا الجهاز", { exact: true })
    .waitFor({ timeout: 15000 });
  assert.equal(await page.locator("html").getAttribute("lang"), "ar-EG");
  assert.equal(await page.locator("html").getAttribute("dir"), "rtl");

  const item = page.locator(`.react-flow__node[data-id="${itemId}"]`);
  await item.getByRole("button", { name: "فتح الخط الزمني", exact: true }).click();
  const dialog = page.locator(".cw-timeline-dialog");
  await dialog.waitFor({ timeout: 15000 });
  await page.getByLabel("استيراد JSON للخط الزمني", { exact: true }).setInputFiles({
    name: "arabic-rtl.timeline.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify({
        format: "opendirector-editable-timeline",
        version: 1,
        timeUnit: "seconds",
        timeline: importedTimeline,
      }),
    ),
  });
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
  const anchor = await viewport.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const clips = [...element.querySelectorAll(".cw-timeline-clip")];
    const index = clips.findIndex((clip) => {
      const clipRect = clip.getBoundingClientRect();
      return (
        clipRect.left <= x &&
        x <= clipRect.right &&
        clipRect.bottom > rect.top &&
        clipRect.top < rect.bottom
      );
    });
    if (index < 0) return null;
    const clipRect = clips[index].getBoundingClientRect();
    return {
      x: clipRect.left + clipRect.width / 2,
      y: clipRect.top + clipRect.height / 2,
      center: clipRect.left + clipRect.width / 2,
      index,
    };
  });
  assert.ok(anchor, "a clip sits under the viewport center after scrolling");
  await page.mouse.move(anchor.x, anchor.y);
  await page.keyboard.down("Control");
  try {
    await page.mouse.wheel(0, -60);
  } finally {
    await page.keyboard.up("Control");
  }
  await viewport.evaluate(
    (element, previous) =>
      new Promise((resolve, reject) => {
        const deadline = Date.now() + 10000;
        let stable = 0;
        let lastLeft = element.scrollLeft;
        const check = () => {
          if (
            element.scrollWidth !== previous.scrollWidth &&
            element.scrollLeft !== previous.scrollLeft
          ) {
            stable = element.scrollLeft === lastLeft ? stable + 1 : 0;
            lastLeft = element.scrollLeft;
            if (stable >= 3) {
              resolve();
              return;
            }
          }
          if (Date.now() > deadline)
            reject(new Error("zoom did not change the timeline scale"));
          else requestAnimationFrame(check);
        };
        check();
      }),
    scrolled,
  );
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
  const settleZoom = (previousWidth) =>
    viewport.evaluate(
      (element, previous) =>
        new Promise((resolve, reject) => {
          const deadline = Date.now() + 10000;
          let stable = 0;
          let lastLeft = element.scrollLeft;
          let lastWidth = element.scrollWidth;
          const check = () => {
            if (element.scrollWidth !== previous) {
              stable =
                element.scrollLeft === lastLeft &&
                element.scrollWidth === lastWidth
                  ? stable + 1
                  : 0;
              lastLeft = element.scrollLeft;
              lastWidth = element.scrollWidth;
              if (stable >= 3) {
                resolve({
                  scrollWidth: element.scrollWidth,
                  scrollLeft: element.scrollLeft,
                });
                return;
              }
            }
            if (Date.now() > deadline)
              reject(new Error("zoom did not settle"));
            else requestAnimationFrame(check);
          };
          check();
        }),
      previousWidth,
    );
  const fireWheel = (deltaY, clientX) =>
    viewport.evaluate(
      (element, args) => {
        element.dispatchEvent(
          new WheelEvent("wheel", {
            deltaY: args.deltaY,
            ctrlKey: true,
            clientX: args.clientX,
            bubbles: true,
            cancelable: true,
          }),
        );
      },
      { deltaY, clientX },
    );
  await fireWheel(-10000, after.center);
  const atCap = await settleZoom(after.scrollWidth);
  const capAnchor = await viewport.evaluate((element, index) => {
    const clip = element.querySelectorAll(".cw-timeline-clip")[index];
    const clipRect = clip.getBoundingClientRect();
    return { center: clipRect.left + clipRect.width / 2 };
  }, anchor.index);
  await viewport.evaluate((element, clientX) => {
    const fire = (deltaY) =>
      element.dispatchEvent(
        new WheelEvent("wheel", {
          deltaY,
          ctrlKey: true,
          clientX,
          bubbles: true,
          cancelable: true,
        }),
      );
    fire(69.31);
    fire(-10000);
  }, capAnchor.center);
  await viewport.evaluate(
    (element) =>
      new Promise((resolve) => {
        let frames = 0;
        const step = () =>
          ++frames >= 10 ? resolve() : requestAnimationFrame(step);
        requestAnimationFrame(step);
      }),
  );
  const reversed = await viewport.evaluate((element, index) => {
    const clip = element.querySelectorAll(".cw-timeline-clip")[index];
    const clipRect = clip.getBoundingClientRect();
    return {
      center: clipRect.left + clipRect.width / 2,
      scrollWidth: element.scrollWidth,
      scrollLeft: element.scrollLeft,
    };
  }, anchor.index);
  assert.equal(
    reversed.scrollWidth,
    atCap.scrollWidth,
    "same-tick reverse zoom returns to the committed scale",
  );
  assert.ok(
    Math.abs(reversed.center - capAnchor.center) <= 3,
    `same-tick reverse zoom keeps the anchor clip in place (${capAnchor.center} -> ${reversed.center})`,
  );
  await dialog.getByRole("button", { name: "إغلاق المحرر", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });

  await switchLocaleViaSettings(page, "en-US");
  await assertLocaleSurvivesReload(page, "en-US");
  await switchLocaleViaSettings(page, "zh-CN");
  await assertLocaleSurvivesReload(page, "zh-CN");
  await switchLocaleViaSettings(page, "ar-EG");
  await assertLocaleSurvivesReload(page, "ar-EG");

  const folderLocation = (current) => ({
    source: "default", nextSource: "default", current, next: current,
    custom: false, restartRequired: false, change: null,
    disk: { freeBytes: 50_000_000_000, totalBytes: 100_000_000_000 },
  });
  await page.route("**/settings/folders", (route) =>
    route.fulfill({
      json: {
        OPENDIRECTOR_ROOT: folderLocation("/fixture/projects"),
        HF_HOME: folderLocation("/fixture/models"),
        COMFY_RUNTIME_ROOT: folderLocation("/fixture/comfy"),
      },
    }));
  await page
    .getByRole("button", { name: settingsLabels["ar-EG"].settings, exact: true })
    .click();
  const folderDialog = page.locator("#settings-dialog");
  await folderDialog
    .getByRole("button", { name: settingsLabels["ar-EG"].general, exact: true })
    .click();
  await folderDialog.getByRole("group", { name: "مجلد بيانات المشاريع" }).waitFor();
  await folderDialog.getByRole("group", { name: "مجلد النماذج المحلية" }).waitFor();
  await folderDialog.getByText(/50 GB.*متاحة من.*100 GB/).first().waitFor();
  await folderDialog.getByText(/50.*مستخدمة/).first().waitFor();
  await folderDialog.getByText("الافتراضي", { exact: true }).first().waitFor();
  await folderDialog.locator(".cw-settings-close").click();
  await folderDialog.waitFor({ state: "hidden" });
  await page.unroute("**/settings/folders");
  await page.route("**/settings/folders", (route) =>
    route.fulfill({
      json: {
        OPENDIRECTOR_ROOT: { ...folderLocation("/fixture/projects"), disk: null },
        HF_HOME: { ...folderLocation("/fixture/models"), disk: null },
      },
    }));
  await page
    .getByRole("button", { name: settingsLabels["ar-EG"].settings, exact: true })
    .click();
  await folderDialog
    .getByRole("button", { name: settingsLabels["ar-EG"].general, exact: true })
    .click();
  await folderDialog.getByText("مساحة القرص غير متاحة").first().waitFor();
  await folderDialog.locator(".cw-settings-close").click();
  await folderDialog.waitFor({ state: "hidden" });
  await page.unroute("**/settings/folders");

  const welcomeSession = crypto.randomUUID();
  const welcomeCall = async (path, body) => {
    const response = await fetch(`${api}${path}`, {
      headers: {
        "X-OpenDirector-Request": "1",
        "Content-Type": "application/json",
        "X-OpenDirector-Session": welcomeSession,
      },
      ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
    });
    const text = await response.text();
    assert.ok(response.ok, `${response.status}: ${text}`);
    return JSON.parse(text);
  };
  const savedModels = await welcomeCall("/api/model-configs/batch", {
    kind: "agent", url: "http://arabic-search.test/v1", apiKey: "fixture",
    connectionType: "self_hosted", protocol: "openai", authMode: "bearer",
    modelIds: ["arabic-search-alpha", "arabic-search-beta"],
  });
  const welcomeProjectId = crypto.randomUUID();
  const welcomeProject = await welcomeCall(
    `/api/creation/projects/${welcomeProjectId}/commands`,
    {
      commandId: crypto.randomUUID(),
      projectId: welcomeProjectId,
      type: "project.create",
      payload: { name: `Arabic first-run ${welcomeProjectId}` },
    },
  );
  assert.equal(welcomeProject.status, "applied", "welcome project created");
  try {
    const welcomeContext = await browser.newContext({ locale: "ar-EG" });
    const welcomePage = await welcomeContext.newPage();
    welcomePage.setDefaultTimeout(15000);
    await welcomePage.addInitScript(() => {
      localStorage.setItem("opendirector.locale.v1", "ar-EG");
    });
    const codex = {
      id: "codex", label: "Codex", group: "harness", modelSource: "settings",
      modelOverride: true, available: true, status: "ready",
    };
    const dshMissing = {
      ...codex, id: "deepseek", label: "DeepSeek Harness",
      available: false, status: "not_installed",
    };
    await welcomePage.route(/\/assistant\/runtimes\?probe=false$/, (route) =>
      route.fulfill({ json: [codex, dshMissing] }));
    await welcomePage.route(/\/assistant\/runtimes\/codex\/status$/, (route) =>
      route.fulfill({ json: codex }));
    await welcomePage.route("**/assistant/runtimes/deepseek/status", (route) =>
      route.fulfill({ json: dshMissing }));
    await welcomePage.route("**/assistant/runtimes/default/status", (route) =>
      route.fulfill({ json: { ...codex, id: "default", label: "Default", group: "default", modelSource: "settings", modelOverride: false } }));
    await welcomePage.route(/\/api\/model-configs(\?.*)?$/, async (route) => {
      const response = await route.fetch();
      if (!response.ok()) {
        await route.fulfill({ response });
        return;
      }
      const configs = await response.json();
      await route.fulfill({
        status: response.status(),
        json: Array.isArray(configs)
          ? configs.filter(
              (item) =>
                typeof item?.modelId === "string" &&
                item.modelId.startsWith("arabic-search-"),
            )
          : configs,
      });
    });
    await welcomePage.goto(`${base}/ai-tool/ai-canvas/${welcomeProjectId}?setup=welcome&from=onboarding`);
    const welcome = welcomePage.locator("dialog.cw-welcome");
    await welcome.getByRole("heading", { name: "مرحبًا بك في OpenDirector" }).waitFor();
    assert.equal(await welcomePage.locator("html").getAttribute("lang"), "ar-EG");
    assert.equal(await welcomePage.locator("html").getAttribute("dir"), "rtl");
    await welcome.getByRole("button", { name: "ابدأ الآن", exact: true }).click();
    await welcome.getByRole("heading", { name: "وصّل نموذج لغة" }).waitFor();
    await welcome.getByRole("button", { name: "استخدم بيئة مساعد موجودة", exact: true }).click();
    await welcome.getByRole("heading", { name: "اختر بيئة مساعد موجودة" }).waitFor();
    await welcome.getByText("لم يُعثر على أمر dsh", { exact: true }).waitFor();
    await welcome.getByText(/في DeepSeek Harness Desktop، اختر Apps/).waitFor();
    await welcome.getByText("مثبّت بالفعل لكنه ما زال مفقودًا؟", { exact: true }).waitFor();
    await welcome.getByRole("button", { name: "تحقق مرة أخرى", exact: true }).waitFor();
    await welcome.getByRole("button", { name: /^Codex/ }).click();
    await welcome.getByText("اختر نموذج اللغة لاستخدامه مع ⁨Codex⁩.").waitFor();
    const modelSearch = welcome.getByRole("searchbox", { name: "ابحث في نماذج اللغة" });
    await modelSearch.waitFor();
    const modelOptions = welcome.locator(".cw-welcome-model-list .cw-welcome-option");
    const expectOptionCount = async (expected) => {
      const deadline = Date.now() + 10000;
      while ((await modelOptions.count()) !== expected) {
        assert.ok(Date.now() < deadline, `model list settles at ${expected} options`);
        await welcomePage.waitForTimeout(50);
      }
    };
    await expectOptionCount(2);
    await modelSearch.fill("zzz");
    await welcome.getByText("لا توجد نماذج لغة مطابقة لبحثك.").waitFor();
    await expectOptionCount(0);
    await modelSearch.fill("alpha");
    await expectOptionCount(1);
    await welcome.getByRole("button", { name: /^arabic-search-alpha/ }).click();
    await welcome.getByRole("heading", { name: "اختر طريقة الإنشاء" }).waitFor();
    await welcome.getByRole("button", { name: "رجوع", exact: true }).click();
    await modelSearch.waitFor();
    await welcome.getByRole("button", { name: "رجوع", exact: true }).click();
    await welcome.getByRole("heading", { name: "اختر بيئة مساعد موجودة" }).waitFor();
    await welcome.getByRole("button", { name: "متابعة", exact: true }).click();
    await welcome.getByRole("heading", { name: "اختر طريقة الإنشاء" }).waitFor();
    await welcome.getByRole("button", { name: "أنشئ على اللوحة" }).click();
    await welcome.getByText("اختر توليد صورة أو صنع فيديو لإعداد نموذج. يمكنك اختيار عدة مهام للبدء معًا.").waitFor();
    const imageTask = welcome.getByRole("checkbox", { name: "توليد صورة" });
    await imageTask.check();
    await welcome.getByText(/تستخدم المحادثة/).waitFor();
    const imageSetup = welcome.getByRole("region", { name: /إعداد.*نموذج نص إلى صورة/ });
    await imageSetup.getByText(/حساب مزوّد الصور/).waitFor();
    await imageSetup.getByRole("button", { name: "إعداد نموذج صور محلي", exact: true }).click();
    const localImages = welcomePage.getByRole("dialog", { name: "نماذج الصور المحلية", exact: true });
    await localImages.getByText(/لا يتضمن تثبيت سطح المكتب/).waitFor();
    await localImages.getByRole("button", { name: "عودة إلى إعداد الصور", exact: true }).click();
    await localImages.waitFor({ state: "hidden" });
    assert.ok(await imageTask.isChecked(), "image task stays selected after local setup");
    const speechTask = welcome.getByRole("checkbox", { name: "إنشاء تعليق صوتي" });
    await speechTask.check();
    const speechSetup = welcome.getByRole("region", { name: /إعداد.*نموذج نص إلى كلام/ });
    await speechSetup.getByText(/حساب مزوّد الكلام/).waitFor();
    await welcomeContext.close();

    const cliProjectId = crypto.randomUUID();
    const cliProject = await welcomeCall(
      `/api/creation/projects/${cliProjectId}/commands`,
      {
        commandId: crypto.randomUUID(),
        projectId: cliProjectId,
        type: "project.create",
        payload: { name: `Arabic CLI first-run ${cliProjectId}` },
      },
    );
    assert.equal(cliProject.status, "applied", "cli welcome project created");
    const cliContext = await browser.newContext({ locale: "ar-EG" });
    const cliPage = await cliContext.newPage();
    cliPage.setDefaultTimeout(15000);
    await cliPage.addInitScript(() => {
      localStorage.setItem("opendirector.locale.v1", "ar-EG");
    });
    const cliCodex = {
      id: "codex", label: "Codex", group: "harness", modelSource: "cli",
      modelOverride: true, available: true, status: "ready",
    };
    await cliPage.route(/\/assistant\/runtimes\?probe=false$/, (route) =>
      route.fulfill({ json: [cliCodex] }));
    await cliPage.route(/\/assistant\/runtimes\/codex\/status$/, (route) =>
      route.fulfill({ json: cliCodex }));
    await cliPage.goto(`${base}/ai-tool/ai-canvas/${cliProjectId}?setup=welcome&from=onboarding`);
    const cliWelcome = cliPage.locator("dialog.cw-welcome");
    await cliWelcome.getByRole("heading", { name: "مرحبًا بك في OpenDirector" }).waitFor();
    assert.equal(await cliPage.locator("html").getAttribute("dir"), "rtl");
    await cliWelcome.getByRole("button", { name: "ابدأ الآن", exact: true }).click();
    await cliWelcome.getByRole("heading", { name: "وصّل نموذج لغة" }).waitFor();
    await cliWelcome.getByRole("button", { name: "استخدم بيئة مساعد موجودة", exact: true }).click();
    await cliWelcome.getByRole("heading", { name: "اختر بيئة مساعد موجودة" }).waitFor();
    await cliWelcome.getByText("قابل للاختيار · يستخدم الإعدادات الحالية").waitFor();
    await cliWelcome.getByRole("button", { name: /^Codex/ }).click();
    await cliWelcome.getByRole("heading", { name: "اختر طريقة الإنشاء" }).waitFor();
    assert.equal(
      await cliWelcome.getByText(/اختر نموذج اللغة لاستخدامه/).count(),
      0,
      "cli path shows no model-choice step",
    );
    await cliContext.close();
  } finally {
    for (const model of savedModels) {
      const removed = await fetch(`${api}/api/model-configs/${model.id}`, {
        method: "DELETE",
        headers: { "X-OpenDirector-Request": "1", "X-OpenDirector-Session": welcomeSession },
      });
      assert.ok(removed.ok, `model cleanup: ${removed.status}`);
    }
    const welcomeReleased = await fetch(
      `${api}/api/creation/sessions/${welcomeSession}`,
      { method: "DELETE", headers: { "X-OpenDirector-Request": "1" } },
    );
    assert.ok(welcomeReleased.ok, await welcomeReleased.text());
  }
  console.log("Arabic RTL browser checks passed");
} finally {
  await browser.close();
  await rm(evidence, { recursive: true, force: true });
}
