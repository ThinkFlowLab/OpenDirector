import assert from "node:assert/strict";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};
async function call(path, body) {
  const response = await fetch(api + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, `${response.status}: ${await response.clone().text()}`);
  return response.json();
}

assert.equal((await call("/api/creation-test-health")).isolated, true);
const projectId = crypto.randomUUID();
await call(`/api/creation/projects/${projectId}/commands`, {
  projectId,
  commandId: crypto.randomUUID(),
  type: "project.create",
  payload: { name: `Folder picker ${projectId.slice(0, 8)}` },
});

const deepPaths = {
  OPENDIRECTOR_ROOT:
    "C:\\Users\\Fixture User\\Documents\\OpenDirector\\Projects\\2026\\December\\Client Delivery\\Final Cut\\Sequence 001\\Project Data",
  HF_HOME:
    "C:\\Users\\Fixture User\\Models\\Caches\\Hugging Face\\hub\\models--organization--very-long-model-name\\snapshots\\1234567890abcdef\\Weights",
};
const driveG = "G:\\";
const driveD = "D:\\";
const labels = {
  "zh-CN": {
    settings: "设置",
    general: "通用",
    groups: {
      OPENDIRECTOR_ROOT: "工程数据目录",
      HF_HOME: "本地模型目录",
    },
    choose: "选择文件夹",
    switchDrive: "切换磁盘",
    select: "选择此文件夹",
    cancel: "取消",
  },
  "en-US": {
    settings: "Settings",
    general: "General",
    groups: {
      OPENDIRECTOR_ROOT: "Project data folder",
      HF_HOME: "Local models folder",
    },
    choose: "Choose folder",
    switchDrive: "Switch drive",
    select: "Select this folder",
    cancel: "Cancel",
  },
};

function pathTrail(path) {
  const match = /^([A-Za-z]:)\\(.*)$/.exec(path);
  assert.ok(match, `expected a Windows absolute path: ${path}`);
  const [, root, rest] = match;
  const trail = [{ kind: "drive", name: root, path: `${root}\\` }];
  let current = `${root}\\`;
  for (const part of rest.split("\\").filter(Boolean)) {
    current = current.endsWith("\\") ? current + part : `${current}\\${part}`;
    trail.push({ kind: "folder", name: part, path: current });
  }
  return trail;
}

function listingFor(path) {
  const places = [
    { kind: "home", path: "C:\\Users\\Fixture User" },
    { kind: "drive", name: "C:", path: "C:\\" },
    { kind: "drive", name: "D:", path: driveD },
    { kind: "drive", name: "G:", path: driveG },
  ];
  const children = path === driveG
    ? [{ name: "Projects", path: "G:\\Projects" }]
    : path === driveD
      ? [{ name: "Media", path: "D:\\Media" }]
      : [{ name: "Child folder", path: `${path}\\Child folder` }];
  return { path, places, trail: pathTrail(path), children };
}

function location(current, next, custom = false) {
  return {
    disk: { freeBytes: 80 * 2 ** 30, totalBytes: 120 * 2 ** 30 },
    source: custom ? "user" : "default",
    nextSource: custom ? "user" : "default",
    current,
    next,
    custom,
    restartRequired: current !== next || custom,
    change: current !== next ? "folder" : null,
  };
}

function createFixtureState() {
  const state = {
    OPENDIRECTOR_ROOT: location(deepPaths.OPENDIRECTOR_ROOT, deepPaths.OPENDIRECTOR_ROOT),
    HF_HOME: location(deepPaths.HF_HOME, deepPaths.HF_HOME),
  };
  const snapshot = () => JSON.parse(JSON.stringify(state));
  const puts = [];
  return { state, snapshot, puts };
}

async function settleLayout(page) {
  await page.evaluate(() => new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

async function openPicker(page, groupLabel, labelsFor) {
  const settings = page.locator("#settings-dialog");
  const group = settings.getByRole("group", { name: groupLabel, exact: true });
  await group.getByRole("button", { name: labelsFor.choose, exact: true }).click();
  const picker = page.locator(".cw-folder-picker");
  await picker.waitFor();
  const switcher = picker.locator(".cw-picker-locations-button");
  await switcher.waitFor();
  await picker.locator(".cw-picker-path [aria-current='location']").waitFor();
  await page.waitForFunction(() => {
    const list = document.querySelector(".cw-folder-picker .cw-picker-list");
    return list && list.getAttribute("aria-busy") !== "true";
  });
  return { settings, group, picker, switcher };
}

async function assertStandaloneControl(page, picker, switcher, expectedPath, labelsFor) {
  const geometry = await picker.evaluate((dialog) => {
    const button = dialog.querySelector(".cw-picker-locations-button");
    const pathList = dialog.querySelector(".cw-picker-path ol");
    const current = dialog.querySelector(".cw-picker-path [aria-current='location']");
    const rect = (element) => {
      const box = element?.getBoundingClientRect();
      return box && { left: box.left, right: box.right, top: box.top, bottom: box.bottom, width: box.width, height: box.height };
    };
    return {
      inPath: Boolean(button.closest(".cw-picker-path")),
      inOl: Boolean(button.closest("ol")),
      hasIcon: Boolean(button.querySelector("svg")),
      text: button.textContent.trim(),
      pressed: button.getAttribute("aria-pressed"),
      button: rect(button),
      path: rect(pathList),
      dialog: rect(dialog),
      viewport: { width: window.innerWidth, height: window.innerHeight },
      currentTitle: current?.getAttribute("title"),
      pathOverflow: pathList && {
        scrollHeight: pathList.scrollHeight,
        clientHeight: pathList.clientHeight,
      },
    };
  });
  assert.equal(geometry.inPath, false, "drive switcher must sit outside .cw-picker-path");
  assert.equal(geometry.inOl, false, "drive switcher must sit outside the breadcrumb ol");
  assert.equal(geometry.hasIcon, true, "drive switcher must include an icon");
  assert.equal(geometry.text, labelsFor.switchDrive);
  assert.equal(geometry.pressed, "false");
  assert.equal(geometry.currentTitle, expectedPath);
  assert.ok(geometry.button && geometry.button.width > 84 && geometry.button.height >= 30);
  assert.ok(geometry.button.left >= geometry.dialog.left - 0.5);
  assert.ok(geometry.button.right <= geometry.dialog.right + 0.5);
  assert.ok(geometry.button.top >= geometry.dialog.top - 0.5);
  assert.ok(geometry.button.bottom <= geometry.dialog.bottom + 0.5);
  assert.ok(geometry.button.left >= -0.5 && geometry.button.right <= geometry.viewport.width + 0.5);
  assert.ok(geometry.button.top >= -0.5 && geometry.button.bottom <= geometry.viewport.height + 0.5);
  assert.ok(geometry.path && geometry.button.bottom <= geometry.path.top + 1,
    "drive switcher must stay above the wrapping/scrolling breadcrumb");
  assert.ok(geometry.path.bottom <= geometry.dialog.bottom + 0.5, "breadcrumb stays inside the picker");
  const order = await picker.evaluate((dialog) => {
    const focusable = [...dialog.querySelectorAll("button, input, select, textarea, [tabindex]")]
      .filter((element) => !element.disabled && element.tabIndex >= 0);
    const switcher = dialog.querySelector(".cw-picker-locations-button");
    const close = dialog.querySelector("header button");
    const breadcrumb = dialog.querySelector(".cw-picker-path button") ??
      dialog.querySelector(".cw-picker-list button");
    return {
      afterClose: focusable.indexOf(switcher) === focusable.indexOf(close) + 1,
      beforePath: breadcrumb ? focusable.indexOf(switcher) < focusable.indexOf(breadcrumb) : true,
    };
  });
  assert.equal(order.afterClose, true, "drive switcher follows the close button in focus order");
  assert.equal(order.beforePath, true, "drive switcher precedes breadcrumb and folder buttons in focus order");
  const before = geometry.button;
  if (geometry.pathOverflow) {
    await picker.locator(".cw-picker-path ol").evaluate((list) => { list.scrollTop = list.scrollHeight; });
    const after = await switcher.evaluate((button) => {
      const box = button.getBoundingClientRect();
      return { left: box.left, right: box.right, top: box.top, bottom: box.bottom };
    });
    assert.deepEqual(
      { left: after.left, right: after.right, top: after.top, bottom: after.bottom },
      { left: before.left, right: before.right, top: before.top, bottom: before.bottom },
      "scrolling a deep breadcrumb must not move the drive switcher",
    );
  }
  assert.equal(await switcher.isVisible(), true);
  await settleLayout(page);
}

async function focusInfo(page) {
  return page.evaluate(() => {
    const active = document.activeElement;
    return {
      text: active?.textContent?.trim() ?? "",
      className: typeof active?.className === "string" ? active.className : "",
      inPlaces: Boolean(active?.closest?.(".cw-picker-list")),
      isSwitcher: Boolean(active?.classList?.contains("cw-picker-locations-button")),
    };
  });
}

async function tabTo(page, predicate, description, max = 24) {
  for (let index = 0; index < max; index += 1) {
    const info = await focusInfo(page);
    if (predicate(info)) return info;
    await page.keyboard.press("Tab");
  }
  throw new Error(`Tab never reached ${description}: ${JSON.stringify(await focusInfo(page))}`);
}

async function switchPlacesWithKeyboard(page, picker, switcher, labelsFor, drivePath) {
  const driveName = drivePath.replace(/\\$/, "");
  await picker.locator("header button").focus();
  await page.keyboard.press("Tab");
  assert.equal((await focusInfo(page)).isSwitcher, true, "Tab from the close button reaches the drive switcher");
  await page.keyboard.press("Enter");
  await picker.getByRole("button", { name: driveName, exact: true }).waitFor();
  assert.equal(await switcher.getAttribute("aria-pressed"), "true");
  await page.keyboard.press("Tab");
  assert.equal((await focusInfo(page)).inPlaces, true, "Tab from the switcher enters the places list");
  await tabTo(page, (info) => info.text === driveName && info.inPlaces, `place ${driveName}`);
  await page.keyboard.press("Enter");
  await page.waitForFunction((path) => {
    const current = document.querySelector(".cw-folder-picker .cw-picker-path [aria-current='location']");
    const list = document.querySelector(".cw-folder-picker .cw-picker-list");
    return current?.getAttribute("title") === path && list?.getAttribute("aria-busy") !== "true";
  }, drivePath);
  assert.equal(await switcher.getAttribute("aria-pressed"), "false");
  assert.equal(await picker.locator(".cw-picker-path [aria-current='location']").getAttribute("title"), drivePath);
  assert.ok(await switcher.textContent().then((text) => text.trim() === labelsFor.switchDrive));
}

async function switchPlacesWithMouse(page, picker, switcher, drivePath) {
  const driveName = drivePath.replace(/\\$/, "");
  await switcher.click();
  const place = picker.getByRole("button", { name: driveName, exact: true });
  await place.waitFor();
  await place.click();
  await page.waitForFunction((path) => {
    const current = document.querySelector(".cw-folder-picker .cw-picker-path [aria-current='location']");
    const list = document.querySelector(".cw-folder-picker .cw-picker-list");
    return current?.getAttribute("title") === path && list?.getAttribute("aria-busy") !== "true";
  }, drivePath);
  assert.equal(await switcher.getAttribute("aria-pressed"), "false");
}

async function selectWithKeyboard(page, picker, labelsFor) {
  await picker.getByRole("button", { name: labelsFor.select, exact: true }).waitFor();
  await tabTo(page, (info) => info.text === labelsFor.select, "Select this folder button");
  const active = await page.evaluate(() => document.activeElement?.textContent?.trim());
  assert.equal(active, labelsFor.select);
  await page.keyboard.press("Enter");
}

const browser = await launchBrowser();
try {
  for (const locale of ["zh-CN", "en-US"]) {
    const text = labels[locale];
    const { state, snapshot, puts } = createFixtureState();
    const page = await browser.newPage({ locale, viewport: { width: 1000, height: 800 } });
    await page.addInitScript(({ locale }) => {
      localStorage.setItem("opendirector.locale.v1", locale);
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
      localStorage.setItem("opendirector.workspaceMode.v1", "canvas");
    }, { locale });
    page.setDefaultTimeout(15000);
    await page.route(/\/api\/settings\/folders(?:\?.*)?$/, async (route) => {
      if (route.request().method() === "GET") {
        await route.fulfill({ json: snapshot() });
        return;
      }
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON();
        puts.push(body);
        assert.ok(body.key === "OPENDIRECTOR_ROOT" || body.key === "HF_HOME");
        state[body.key] = location(state[body.key].current, body.path, true);
        await route.fulfill({ json: snapshot() });
        return;
      }
      await route.continue();
    });
    await page.route(/\/api\/settings\/folders\/browse$/, async (route) => {
      const body = route.request().postDataJSON();
      const path = body.path ?? state[body.key].next;
      await route.fulfill({ json: listingFor(path) });
    });

    await page.goto(`${base}/ai-tool/ai-canvas/${projectId}?creation=unified`);
    await page.getByRole("button", { name: text.settings, exact: true }).first().click();
    const settings = page.locator("#settings-dialog");
    await settings.waitFor();
    await settings.locator(".cw-settings-navigation")
      .getByRole("button", { name: text.general, exact: true }).click();
    await settings.getByRole("group", { name: text.groups.OPENDIRECTOR_ROOT, exact: true }).waitFor();

    for (const folderKey of ["OPENDIRECTOR_ROOT", "HF_HOME"]) {
      const groupLabel = text.groups[folderKey];
      const deepPath = deepPaths[folderKey];
      const stable = state[folderKey].next;

      // 360px narrow viewport: the deep breadcrumb wraps/scrolls, the switcher stays fixed.
      // Keyboard switches to G:, then Escape cancels without changing the saved folder.
      await page.setViewportSize({ width: 360, height: 640 });
      {
        const opened = await openPicker(page, groupLabel, text);
        await assertStandaloneControl(page, opened.picker, opened.switcher, deepPath, text);
        await switchPlacesWithKeyboard(page, opened.picker, opened.switcher, text, driveG);
        const putsBefore = puts.length;
        await page.keyboard.press("Escape");
        await opened.picker.waitFor({ state: "detached" });
        assert.equal(puts.length, putsBefore, `${folderKey}: Escape must not save a folder selection`);
        assert.equal(state[folderKey].next, stable);
        assert.equal(await opened.group.getByRole("status").count(), 0,
          `${folderKey}: cancelled selection keeps the original folder display`);
      }

      // 480px narrow viewport: mouse switches to D: and the Cancel button keeps the original value.
      await page.setViewportSize({ width: 480, height: 640 });
      {
        const opened = await openPicker(page, groupLabel, text);
        await assertStandaloneControl(page, opened.picker, opened.switcher, deepPath, text);
        await switchPlacesWithMouse(page, opened.picker, opened.switcher, driveD);
        assert.equal(await opened.picker.locator(".cw-picker-path [aria-current='location']").getAttribute("title"), driveD);
        const putsBefore = puts.length;
        await opened.picker.getByRole("button", { name: text.cancel, exact: true }).click();
        await opened.picker.waitFor({ state: "detached" });
        assert.equal(puts.length, putsBefore, `${folderKey}: Cancel must not save a folder selection`);
        assert.equal(state[folderKey].next, stable);
        assert.equal(await opened.group.getByRole("status").count(), 0,
          `${folderKey}: cancelled selection keeps the original folder display`);
      }

      // Mouse selection succeeds from the deep path.
      await page.setViewportSize({ width: 360, height: 640 });
      {
        const opened = await openPicker(page, groupLabel, text);
        await assertStandaloneControl(page, opened.picker, opened.switcher, deepPath, text);
        await switchPlacesWithMouse(page, opened.picker, opened.switcher, driveD);
        await opened.picker.getByRole("button", { name: text.select, exact: true }).click();
        await opened.picker.waitFor({ state: "detached" });
        assert.equal(puts.at(-1).key, folderKey);
        assert.equal(puts.at(-1).path, driveD);
        await opened.group.getByRole("status").filter({ hasText: driveD }).waitFor();
      }

      // Keyboard selection succeeds after the folder opens at the previously selected drive.
      {
        const opened = await openPicker(page, groupLabel, text);
        await assertStandaloneControl(page, opened.picker, opened.switcher, driveD, text);
        await switchPlacesWithKeyboard(page, opened.picker, opened.switcher, text, driveG);
        await selectWithKeyboard(page, opened.picker, text);
        await opened.picker.waitFor({ state: "detached" });
        assert.equal(puts.at(-1).key, folderKey);
        assert.equal(puts.at(-1).path, driveG);
        await opened.group.getByRole("status").filter({ hasText: driveG }).waitFor();
      }
    }

    assert.equal(await settings.locator(".cw-folder-picker").count(), 0);
    assert.ok(!(await settings.innerText()).includes("undefined"));
    await page.close();
    console.log(`PASS folder picker ${locale}: project and model folders, keyboard/mouse, cancel/Escape, 360/480px deep paths`);
  }
} finally {
  await browser.close();
}
