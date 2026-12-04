/**
 * Isolated UI regression: one shortcut registry drives the tooltips, the help
 * dialog and the handlers; the app-wide keys fire from a focused text field and
 * stay out of open dialogs.
 *
 * The fixture is a plain project; nothing here generates media.
 */
import assert from "node:assert/strict";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? "playwright-core");
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";

async function call(path, body) {
  const response = await fetch(api + path, {
    headers: {
      "X-OpenDirector-Request": "1",
      "Content-Type": "application/json",
    },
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
  payload: { name: `Shortcuts ${projectId.slice(0, 8)}` },
});

const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
  args: ["--no-sandbox"],
});
try {
  const page = await browser.newPage({
    locale: "zh-CN",
    viewport: { width: 1500, height: 1000 },
  });
  await page.addInitScript(() => {
    if (!new URLSearchParams(location.search).has("setup")) {
      localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    }
  });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));

  await page.goto(`${base}/ai-tool/ai-canvas/${projectId}`);
  await page.getByText("已保存到本机", { exact: true }).waitFor();

  // 1. Hovering a control names the same keys the handler listens for.
  const settingsButton = page.getByRole("button", { name: "设置", exact: true });
  await settingsButton.hover();
  const tooltip = page.getByRole("tooltip");
  await tooltip.waitFor();
  assert.equal(await tooltip.locator("span").innerText(), "设置");
  assert.equal(await tooltip.locator("kbd").innerText(), "Ctrl+,");
  await page.mouse.move(5, 500);
  await tooltip.waitFor({ state: "hidden" });
  assert.equal(
    await settingsButton.getAttribute("aria-keyshortcuts"),
    "Control+, Meta+,",
  );

  // 2. The same key opens the settings dialog, and Escape closes it.
  await page.keyboard.press("Control+Comma");
  const settingsDialog = page.locator("dialog[open], [role=dialog]").first();
  await settingsDialog.waitFor();
  await page.keyboard.press("Escape");
  await settingsDialog.waitFor({ state: "hidden" });

  // 3. A shortcut cannot fire through an open dialog.
  await page.keyboard.press("Control+Comma");
  await settingsDialog.waitFor();
  await page.keyboard.press("Control+k");
  await page.waitForTimeout(300);
  assert.equal(await page.locator(".cw-project-dropdown").count(), 0);
  await page.keyboard.press("Escape");
  await settingsDialog.waitFor({ state: "hidden" });

  // 4. Control+K opens the project menu with the search field focused; typed
  //    text reaches that field, and the app-wide key does not close the menu.
  await page.keyboard.press("Control+k");
  const dropdown = page.locator(".cw-project-dropdown");
  await dropdown.waitFor();
  const search = dropdown.getByRole("searchbox");
  await search.waitFor();
  assert.equal(
    await page.evaluate(() => document.activeElement?.getAttribute("type")),
    "search",
  );
  await page.keyboard.type("Short");
  assert.equal(await search.inputValue(), "Short");
  await page.keyboard.press("Control+k");
  await page.waitForTimeout(300);
  assert.ok(await dropdown.isVisible());
  assert.equal(await search.inputValue(), "Short");
  await page.keyboard.press("Escape");
  await dropdown.waitFor({ state: "hidden" });

  // 5. The project menu advertises the new-project key on its own row.
  await page.keyboard.press("Control+k");
  const create = page.getByRole("menuitem", { name: /新建画布项目/ });
  await create.waitFor();
  assert.equal(await create.locator("kbd").innerText(), "Ctrl+N");
  assert.equal(
    await create.getAttribute("aria-keyshortcuts"),
    "Control+N Meta+N",
  );
  await page.keyboard.press("Escape");
  await dropdown.waitFor({ state: "hidden" });

  // 6. The help dialog lists the app-wide rows from the same registry.
  await page.getByRole("button", { name: "使用帮助", exact: true }).click();
  const help = page.locator(".cw-help");
  await help.waitFor();
  const helpRows = await help.locator("dl > div").evaluateAll((rows) =>
    rows.map((row) => [
      row.querySelector("dt")?.textContent?.trim() ?? "",
      row.querySelector("dd")?.textContent?.trim() ?? "",
    ]),
  );
  const findRow = (label) => helpRows.find(([name]) => name === label)?.[1];
  assert.equal(findRow("新建画布项目"), "Ctrl+N");
  assert.equal(findRow("切换项目"), "Ctrl+K");
  assert.equal(findRow("设置"), "Ctrl+,");
  assert.equal(findRow("与 AI 对话"), "Ctrl+J");
  assert.equal(findRow("全选画布"), "Ctrl+A");
  assert.equal(findRow("撤销"), "Ctrl+Z");
  assert.equal(findRow("重做"), "Ctrl+Shift+Z");
  // Gestures keep their prose rows; nothing is listed twice.
  assert.equal(findRow("平移画布"), "滚动 / 空格＋拖动");
  assert.equal(new Set(helpRows.map(([name]) => name)).size, helpRows.length);

  // 7. English shows the same keys with English labels.
  await page.keyboard.press("Escape");
  await help.waitFor({ state: "hidden" });
  await page.evaluate(() => localStorage.setItem("opendirector.locale.v1", "en-US"));
  await page.reload();
  await page.getByText("Saved on this device", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Help", exact: true }).click();
  const englishHelp = page.locator(".cw-help");
  await englishHelp.waitFor();
  const englishRows = await englishHelp.locator("dl > div").evaluateAll((rows) =>
    rows.map((row) => [
      row.querySelector("dt")?.textContent?.trim() ?? "",
      row.querySelector("dd")?.textContent?.trim() ?? "",
    ]),
  );
  const findEnglishRow = (label) =>
    englishRows.find(([name]) => name === label)?.[1];
  assert.equal(findEnglishRow("New canvas project"), "Ctrl+N");
  assert.equal(findEnglishRow("Switch project"), "Ctrl+K");
  assert.equal(findEnglishRow("Settings"), "Ctrl+,");
  assert.equal(findEnglishRow("Chat with AI"), "Ctrl+J");
  assert.equal(findEnglishRow("Undo"), "Ctrl+Z");
  assert.equal(findEnglishRow("Pan canvas"), "Scroll / Space + drag");
  await page.keyboard.press("Escape");
  await englishHelp.waitFor({ state: "hidden" });

  // 8. The app opens with the assistant composer focused; the new-project key
  //    still fires from that text field and creates the project.
  const composer = page
    .locator("#canvas-assistant .cw-chat-reference-editor[contenteditable=true]")
    .first();
  await composer.waitFor();
  const appShortcut = (key) =>
    page.evaluate((pressed) => {
      const event = new KeyboardEvent("keydown", {
        key: pressed,
        ctrlKey: true,
        bubbles: true,
        cancelable: true,
      });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    }, key);
  await composer.evaluate((element) => element.focus());
  assert.equal(
    await page.evaluate(() =>
      document.activeElement?.classList.contains("cw-chat-reference-editor"),
    ),
    true,
  );
  const projectCount = async () => (await call("/api/creation/projects")).projects.length;
  const projectsBefore = await projectCount();
  assert.equal(await appShortcut("n"), true);
  const nameEditor = page.locator(".cw-project-name-editor input");
  await nameEditor.waitFor();
  assert.equal(await projectCount(), projectsBefore + 1);
  await nameEditor.press("Enter");
  await page.locator(".cw-save-status i.saved").waitFor();

  // 9. The assistant key toggles the panel from the same focused composer.
  const assistant = page.locator("#canvas-assistant");
  await composer.waitFor();
  await composer.evaluate((element) => element.focus());
  assert.equal(await appShortcut("j"), true);
  await assistant.waitFor({ state: "hidden" });
  assert.equal(await appShortcut("j"), true);
  await assistant.waitFor({ state: "visible" });

  assert.deepEqual(errors, []);

  const desktopContext = await browser.newContext({
    locale: "zh-CN",
    viewport: { width: 1500, height: 1000 },
  });
  const desktopPage = await desktopContext.newPage();
  const desktopErrors = [];
  desktopPage.on("pageerror", (error) => desktopErrors.push(error.message));
  await desktopPage.addInitScript(() => {
    window.opendirectorDesktop = {
      setLocale() {},
      registerSession() {},
      setExporting() {},
    };
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    localStorage.setItem("opendirector.desktop.sidebar.v1", "closed");
    const mark = () => {
      document.documentElement.dataset.desktopChrome = "";
      document.documentElement.dataset.desktopPlatform = "win32";
    };
    if (document.documentElement) mark();
    else document.addEventListener("readystatechange", mark, { once: true });
  });
  desktopPage.setDefaultTimeout(15000);
  await desktopPage.goto(`${base}/ai-tool/ai-canvas/${projectId}`);
  await desktopPage.getByText("已保存到本机", { exact: true }).waitFor();
  assert.equal(
    await desktopPage.evaluate(() => {
      const event = new KeyboardEvent("keydown", {
        key: "k",
        ctrlKey: true,
        bubbles: true,
        cancelable: true,
      });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    }),
    true,
  );
  await desktopPage.waitForFunction(
    () => document.activeElement === document.querySelector(".od-sidebar-search"),
    null,
    { timeout: 15000 },
  );
  assert.equal(await desktopPage.locator(".cw-project-dropdown").count(), 0);
  await desktopPage.keyboard.type("Short");
  assert.equal(
    await desktopPage.locator(".od-sidebar-search").inputValue(),
    "Short",
  );
  assert.deepEqual(desktopErrors, []);
  await desktopContext.close();
} finally {
  await browser.close();
}
