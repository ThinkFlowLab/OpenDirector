import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { createZip, readZip } from "../../../apps/web/src/features/library/zipArchive.ts";
import { launchBrowser } from "../engine.mjs";

test("skill_manager", async () => {
  const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
  const evidenceDir = process.env.SKILL_MANAGER_EVIDENCE ?? "";
  const workDir = mkdtempSync(join(tmpdir(), "skill-manager-export-"));
  const headers = {
    "X-OpenDirector-Request": "1",
    "X-OpenDirector-Session": crypto.randomUUID(),
    "Content-Type": "application/json",
  };
  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  const sha256 = (text) => createHash("sha256").update(text).digest("hex");
  const managerName = "browser-manager-skill";
  const staleName = "browser-stale-skill";
  const freshUpdateName = "browser-fresh-update-skill";
  const projectTrustName = "readonly-project-skill";
  const workspaceTrustName = "readonly-workspace-skill";
  const shadowName = "shadow-layer-skill";
  const paginationCount = 51;
  const scriptSource = "print('helper')\n";
  const guideSource = "Guide\n";
  const labels = {
    "zh-CN": {
      panelToggle: "与 AI 对话",
      editor: "消息内容",
      rail: "画布创作工具",
      library: "资产库",
      closeLibrary: "关闭资产库",
      skillsTab: "技能",
      importSkill: "导入技能",
      sourceAll: "全部",
      sourceBuiltin: "内置",
      sourceUser: "用户库",
      sourceProject: "工程",
      sourceWorkspace: "工作区",
      loadMore: "加载更多",
      shadowBadge: "覆盖 工程",
      cursorStale: "列表已更新，正在重新加载。",
      importTitle: "导入技能包",
      selectedFile: (name) => `已选择文件：${name}`,
      preview: "预览",
      previewTitle: "导入预览",
      noMatches: "没有同名技能。",
      importAsNew: "导入为新技能",
      updateExisting: (version) => `更新现有技能 v${version}`,
      imported: (name) => `已导入技能 ${name}`,
      updated: (name) => `已更新技能 ${name}`,
      deleted: (name) => `已删除技能 ${name}`,
      exportDonePrefix: "已导出 ",
      trust: "确认脚本",
      trustDone: "已确认脚本",
      badgeConfirmed: "脚本已确认",
      badgeUnconfirmed: "脚本未确认",
      badgeReadOnly: "只读",
      detail: "技能详情",
      back: "返回列表",
      update: "更新",
      export: "导出",
      delete: "删除",
      deleteTitle: "删除技能？",
      confirmDelete: "确认删除",
      cancel: "取消",
      version: "版本",
      versionConflict: "技能版本已变化，已刷新，请确认后重试。",
      contractInvalid: "技能包契约无效，请检查 skill.json 与校验和。",
      pickerTrigger: "使用技能",
      refreshSkills: "刷新技能",
      send: "发送消息",
      staleText: "技能已失效",
      surfaceSelectable: "可选择",
      displayName: "浏览器管理器技能",
      displayDescription: "浏览器技能描述",
      sourceLabel: "用户库",
      chipName: "技能：browser-manager-skill",
      staleChipName: "技能：browser-stale-skill",
      pickerQuery: "浏览器管理",
      searchPlaceholder: "搜索",
      freshUpdateBody: "Fresh body v2",
      projectTrusted: "Project readonly body",
      workspaceTrusted: "Workspace readonly body",
    },
    "en-US": {
      panelToggle: "Chat with AI",
      editor: "Message content",
      rail: "Canvas creation tools",
      library: "Asset library",
      closeLibrary: "Close asset library",
      skillsTab: "Skills",
      importSkill: "Import skill",
      sourceAll: "All",
      sourceBuiltin: "Built-in",
      sourceUser: "User library",
      importTitle: "Import skill package",
      badgeConfirmed: "Scripts confirmed",
      badgeReadOnly: "Read-only",
      detail: "Skill details",
      update: "Update",
      export: "Export",
      delete: "Delete",
      trust: "Confirm scripts",
      back: "Back to list",
      pickerTrigger: "Use skills",
      sourceLabel: "User library",
      displayName: "Browser Manager Skill",
      displayDescription: "Browser skill description",
      chipName: "Skill: browser-manager-skill",
      pickerQuery: "Browser Manager",
    },
  };
  const screenshots = [];
  const videos = [];
  const shoot = async (page, name) => {
    if (!evidenceDir) return;
    mkdirSync(evidenceDir, { recursive: true });
    await page.screenshot({ path: join(evidenceDir, name) });
    screenshots.push(name);
    await page.waitForTimeout(400);
  };
  async function api(path, { method = "GET", body, pageHeaders } = {}) {
    return fetch(base + "/api" + path, {
      method,
      headers: pageHeaders ?? headers,
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    });
  }
  async function jsonApi(path, options = {}) {
    const response = await api(path, options);
    assert.ok(
      response.ok,
      `${options.method ?? "GET"} ${path}: ${response.status} ${await response.clone().text()}`,
    );
    return response.json();
  }
  async function until(read, matches, label, timeout = 25000) {
    const deadline = Date.now() + timeout;
    while (true) {
      const value = await read();
      if (matches(value)) return value;
      assert.ok(Date.now() < deadline, `${label}: ${JSON.stringify(value)}`);
      await new Promise((resolve) => setTimeout(resolve, 80));
    }
  }
  async function packageBytes({
    name,
    contractVersion,
    body,
    displayZh,
    displayEn,
    descriptionZh,
    descriptionEn,
    badChecksum = false,
  }) {
    const document = `---\nname: ${name}\ndescription: Browser fallback description\n---\n\n${body}`;
    const files = {
      "SKILL.md": document,
      "references/guide.md": guideSource,
      "scripts/helper.py": scriptSource,
    };
    const resources = Object.entries(files)
      .filter(([path]) => path !== "SKILL.md")
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([path, content]) => ({
        path,
        role: path === "scripts/helper.py" ? "script" : "reference",
        load: "turn",
        executable: path === "scripts/helper.py",
        size: encoder.encode(content).length,
        sha256: sha256(content),
      }));
    const checksums = {
      "SKILL.md": sha256(document),
      ...Object.fromEntries(resources.map((resource) => [resource.path, resource.sha256])),
    };
    if (badChecksum) checksums["SKILL.md"] = "0".repeat(64);
    const contract = {
      schemaVersion: 1,
      name,
      displayName: { "zh-CN": displayZh, "en-US": displayEn },
      description: { "zh-CN": descriptionZh, "en-US": descriptionEn },
      version: contractVersion,
      license: "MIT",
      compatibleRuntime: ["*"],
      dependencies: [],
      resources,
      entry: "SKILL.md",
      checksums,
      surface: "selectable",
      promptOptimization: null,
    };
    const entries = Object.entries(files).map(([path, content]) => ({
      path,
      data: encoder.encode(content),
    }));
    entries.push({ path: "skill.json", data: encoder.encode(JSON.stringify(contract, null, 2)) });
    const blob = await createZip(entries);
    return { bytes: new Uint8Array(await blob.arrayBuffer()), contract, files };
  }
  function simpleDoc(name, description, body) {
    return `---\nname: ${name}\ndescription: ${description}\n---\n\n${body}`;
  }
  function writeSimpleSkill(root, name, description, body) {
    const folder = join(root, name);
    mkdirSync(folder, { recursive: true });
    writeFileSync(join(folder, "SKILL.md"), simpleDoc(name, description, body));
    return folder;
  }
  async function writeReadonlyPackage(root, name, settings) {
    const pkg = await packageBytes({ name, ...settings });
    const folder = join(root, name);
    mkdirSync(folder, { recursive: true });
    for (const [path, content] of Object.entries(pkg.files)) {
      const target = join(folder, path);
      mkdirSync(dirname(target), { recursive: true });
      writeFileSync(target, content);
    }
    writeFileSync(join(folder, "skill.json"), JSON.stringify(pkg.contract, null, 2));
    return folder;
  }
  const health = await jsonApi("/creation-test-health");
  assert.equal(health.isolated, true);
  assert.equal(health.assistantFixture, true);
  const existing = await jsonApi("/library/skills?source=user&limit=200");
  for (const row of existing.items.filter((item) => [managerName, staleName].includes(item.name))) {
    await jsonApi(`/library/skills/${row.id}`, {
      method: "DELETE",
      body: { operationId: crypto.randomUUID(), expectedVersion: row.version },
    });
  }
  const projectId = crypto.randomUUID();
  await jsonApi(`/creation/projects/${projectId}/commands`, {
    method: "POST",
    body: {
      projectId,
      commandId: crypto.randomUUID(),
      type: "project.create",
      payload: { name: `Skill manager ${projectId.slice(0, 8)}` },
    },
  });
  const projectsRoot = join(health.root, "projects");
  const projectDirectory = readdirSync(projectsRoot)
    .map((entry) => join(projectsRoot, entry))
    .find((directory) => {
      try {
        return JSON.parse(readFileSync(join(directory, "project.json"), "utf8")).id === projectId;
      } catch {
        return false;
      }
    });
  assert.ok(projectDirectory, "isolated project directory resolved");
  const projectSkillsRoot = join(projectDirectory, ".opendirector", "skills");
  const workspaceSkillsRoot = join(health.root, ".opendirector", "skills");
  await writeReadonlyPackage(projectSkillsRoot, projectTrustName, {
    contractVersion: "1.0.0",
    body: "Project readonly body\n",
    displayZh: "工程只读技能",
    displayEn: "Project readonly skill",
    descriptionZh: "工程只读描述",
    descriptionEn: "Project readonly description",
  });
  await writeReadonlyPackage(workspaceSkillsRoot, workspaceTrustName, {
    contractVersion: "1.0.0",
    body: "Workspace readonly body\n",
    displayZh: "工作区只读技能",
    displayEn: "Workspace readonly skill",
    descriptionZh: "工作区只读描述",
    descriptionEn: "Workspace readonly description",
  });
  writeSimpleSkill(workspaceSkillsRoot, shadowName, "Workspace shadow", "Workspace shadow body\n");
  writeSimpleSkill(projectSkillsRoot, shadowName, "Project shadow", "Project shadow body\n");
  for (let index = 0; index < paginationCount; index += 1) {
    const suffix = String(index).padStart(2, "0");
    writeSimpleSkill(workspaceSkillsRoot, `zz-page-${suffix}`, "Pagination skill", "Pagination body\n");
  }
  const freshV1 = simpleDoc(freshUpdateName, "Fresh update", "Fresh body v1\n");
  const freshV2 = simpleDoc(freshUpdateName, "Fresh update", "Fresh body v2\n");
  const freshSeed = await jsonApi("/library/skills/import", {
    method: "POST",
    body: {
      content: freshV1,
      encoding: "utf8",
      format: "text",
      operationId: crypto.randomUUID(),
    },
  });
  assert.equal(freshSeed.item.version, 1);
  const setGate = (open) =>
    jsonApi("/creation-test-assistant-gate", { method: "POST", body: { open } });
  const v1 = await packageBytes({
    name: managerName,
    contractVersion: "1.0.0",
    body: "Body v1\n",
    displayZh: labels["zh-CN"].displayName,
    displayEn: labels["en-US"].displayName,
    descriptionZh: labels["zh-CN"].displayDescription,
    descriptionEn: labels["en-US"].displayDescription,
  });
  const v2 = await packageBytes({
    name: managerName,
    contractVersion: "1.1.0",
    body: "Body v2\n",
    displayZh: labels["zh-CN"].displayName,
    displayEn: labels["en-US"].displayName,
    descriptionZh: labels["zh-CN"].displayDescription,
    descriptionEn: labels["en-US"].displayDescription,
  });
  const v3 = await packageBytes({
    name: managerName,
    contractVersion: "1.1.1",
    body: "Body v3\n",
    displayZh: labels["zh-CN"].displayName,
    displayEn: labels["en-US"].displayName,
    descriptionZh: labels["zh-CN"].displayDescription,
    descriptionEn: labels["en-US"].displayDescription,
  });
  const badPackage = await packageBytes({
    name: "bad-checksum-skill",
    contractVersion: "1.0.0",
    body: "SECRET-UPLOAD-BODY\n",
    displayZh: "坏校验技能",
    displayEn: "Bad checksum skill",
    descriptionZh: "坏校验描述",
    descriptionEn: "Bad checksum description",
    badChecksum: true,
  });
  const browser = await launchBrowser();
  const pages = [];
  let gateClosed = false;
  let zhPage;
  let zhPanel;
  let zhEditor;
  let zhErrors;
  let zhHeaders;
  let zhLabel;
  let detail;
  let skillId;
  let expectedFingerprint = "";
  let turnId = "";
  try {
    async function openPage(locale, targetProjectId) {
      const label = labels[locale];
      const page = await browser.newPage({
        locale,
        viewport: { width: 1440, height: 1000 },
        ...(evidenceDir
          ? { recordVideo: { dir: join(evidenceDir, "raw"), size: { width: 1440, height: 1000 } } }
          : {}),
      });
      pages.push(page);
      page.setDefaultTimeout(20000);
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.addInitScript((selectedLocale) => {
        localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
        localStorage.setItem("opendirector.locale.v1", selectedLocale);
      }, locale);
      await page.route(/\/assistant\/runtimes(?:\?.*)?$/, (route) =>
        route.fulfill({
          json: [
            {
              id: "default",
              label: "Default",
              group: "default",
              modelSource: "settings",
              available: true,
              status: "ready",
              modelOverride: false,
              supportsAsk: true,
              supportsSkills: true,
            },
          ],
        }),
      );
      await page.goto(`${base}/ai-tool/ai-canvas/${targetProjectId}`);
      await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
      const panel = page.locator("#canvas-assistant");
      if (!(await panel.isVisible())) {
        await page.getByRole("button", { name: label.panelToggle, exact: true }).click();
      }
      const editor = panel.getByRole("textbox", { name: label.editor, exact: true });
      await editor.waitFor();
      const partition = await page.evaluate(
        () => localStorage.getItem("opendirector.clientPartition.v1") ?? "",
      );
      return {
        page,
        panel,
        editor,
        errors,
        label,
        pageHeaders: {
          ...headers,
          "X-OpenDirector-Client-Partition": partition,
          "Accept-Language": locale,
        },
      };
    }
    async function openLibrary(page, label) {
      const rail = page.getByRole("toolbar", { name: label.rail, exact: true });
      await rail.getByRole("button", { name: label.library, exact: true }).click();
      const dialog = page.getByRole("dialog", { name: label.library, exact: true });
      await dialog.waitFor();
      await dialog.getByRole("tab", { name: label.skillsTab, exact: true }).click();
      await dialog.getByRole("button", { name: label.importSkill, exact: true }).waitFor();
      return dialog;
    }
    async function closeLibrary(page, dialog, label) {
      await dialog.getByRole("button", { name: label.closeLibrary, exact: true }).click();
      await dialog.waitFor({ state: "hidden" });
    }
    async function closePage(page, videoName) {
      const video = page.video();
      await page.context().close();
      if (video && evidenceDir) {
        const rawPath = await video.path();
        const target = join(evidenceDir, videoName);
        renameSync(rawPath, target);
        videos.push(videoName);
      }
    }
    const zh = await openPage("zh-CN", projectId);
    zhPage = zh.page;
    zhPanel = zh.panel;
    zhEditor = zh.editor;
    zhErrors = zh.errors;
    zhHeaders = zh.pageHeaders;
    zhLabel = zh.label;
    const { page, panel, editor, label, pageHeaders } = zh;
    const conversationPath = `/creation/projects/${projectId}/assistant`;
    const library = await openLibrary(page, label);
    await library.getByRole("button", { name: label.importSkill, exact: true }).click();
    const importRegion = library.getByRole("region", {
      name: label.importTitle,
      exact: true,
    });
    await importRegion.locator('input[type="file"]').setInputFiles({
      name: "browser-manager-v1.zip",
      mimeType: "application/zip",
      buffer: Buffer.from(v1.bytes),
    });
    await importRegion
      .getByText(label.selectedFile("browser-manager-v1.zip"), { exact: true })
      .waitFor();
    await importRegion.getByRole("button", { name: label.preview, exact: true }).click();
    const preview = importRegion.getByRole("region", {
      name: label.previewTitle,
      exact: true,
    });
    await preview.waitFor();
    const previewText = await preview.textContent();
    assert.ok(previewText.includes(managerName));
    assert.ok(previewText.includes("1.0.0"));
    assert.ok(previewText.includes("references/guide.md"));
    assert.ok(previewText.includes("scripts/helper.py"));
    assert.ok(previewText.includes(label.noMatches));
    await shoot(page, "03-import-preview.png");
    await preview.getByRole("button", { name: label.importAsNew, exact: true }).click();
    await library
      .locator(".cw-lib-footer")
      .getByText(label.imported(managerName), { exact: true })
      .waitFor();
    const managerRow = library.locator(`.cw-skill-row[data-skill-name="${managerName}"]`);
    assert.equal(
      (await managerRow.locator("strong").textContent()).trim(),
      label.displayName,
    );
    assert.equal(
      (await managerRow.locator(".cw-skill-row-description").textContent()).trim(),
      label.displayDescription,
    );
    await managerRow.waitFor();
    await managerRow.getByText(label.badgeUnconfirmed, { exact: true }).waitFor();
    await shoot(page, "04-manager-untrusted.png");
    const listed = await jsonApi("/library/skills?source=user&limit=200");
    const skillRow = listed.items.find((item) => item.name === managerName);
    assert.ok(skillRow);
    skillId = skillRow.id;
    const preTrustCatalog = await jsonApi(
      `/creation/projects/${projectId}/assistant/skills?name=${managerName}`,
      { pageHeaders },
    );
    assert.equal(preTrustCatalog.name, managerName);
    assert.deepEqual(preTrustCatalog.scripts, []);
    assert.equal(preTrustCatalog.scriptTrust, "untrusted");
    const preTrustRead = await api(
      `/creation/projects/${projectId}/assistant/skills?name=${managerName}&path=${encodeURIComponent("scripts/helper.py")}`,
      { pageHeaders },
    );
    assert.equal(preTrustRead.status, 403);
    assert.equal((await preTrustRead.json()).code, "skill_script_untrusted");
    await managerRow.click();
    detail = library.locator(".cw-skill-detail");
    await detail.waitFor();
    assert.equal(await detail.getAttribute("aria-label"), label.detail);
    assert.ok((await detail.locator(".cw-skill-document").textContent()).includes("Body v1"));
    assert.ok((await detail.textContent()).includes(label.surfaceSelectable));
    await detail.getByText(label.badgeUnconfirmed, { exact: true }).waitFor();
    await detail.getByText("scripts/helper.py", { exact: true }).first().waitFor();
    await detail.getByRole("button", { name: label.trust, exact: true }).click();
    await library
      .locator(".cw-lib-footer")
      .getByText(label.trustDone, { exact: true })
      .waitFor();
    await detail.getByText(label.badgeConfirmed, { exact: true }).waitFor();
    await detail
      .getByRole("button", { name: label.trust, exact: true })
      .waitFor({ state: "detached" });
    await shoot(page, "05-manager-trusted.png");
    const trustedCatalog = await jsonApi(
      `/creation/projects/${projectId}/assistant/skills?name=${managerName}`,
      { pageHeaders },
    );
    assert.deepEqual(trustedCatalog.scripts, ["scripts/helper.py"]);
    assert.equal(trustedCatalog.scriptTrust, "confirmed");
    const trustedRead = await jsonApi(
      `/creation/projects/${projectId}/assistant/skills?name=${managerName}&path=${encodeURIComponent("scripts/helper.py")}`,
      { pageHeaders },
    );
    assert.equal(trustedRead.content, scriptSource);
    assert.equal(trustedRead.digest, `sha256:${sha256(scriptSource)}`);
    await detail.getByRole("button", { name: label.update, exact: true }).click();
    const updateRegion = library.getByRole("region", {
      name: label.importTitle,
      exact: true,
    });
    await updateRegion.locator('input[type="file"]').setInputFiles({
      name: "browser-manager-v3.zip",
      mimeType: "application/zip",
      buffer: Buffer.from(v3.bytes),
    });
    await updateRegion
      .getByText(label.selectedFile("browser-manager-v3.zip"), { exact: true })
      .waitFor();
    await updateRegion.getByRole("button", { name: label.preview, exact: true }).click();
    const updatePreview = updateRegion.getByRole("region", {
      name: label.previewTitle,
      exact: true,
    });
    await updatePreview.waitFor();
    await updatePreview
      .getByRole("button", { name: label.updateExisting(1), exact: true })
      .waitFor();
    const rawV2 = await jsonApi("/library/skills/import", {
      method: "POST",
      body: {
        content: Buffer.from(v2.bytes).toString("base64"),
        encoding: "base64",
        format: "zip",
        operationId: crypto.randomUUID(),
        skillId,
        expectedVersion: 1,
      },
    });
    assert.equal(rawV2.version, 2);
    await updatePreview
      .getByRole("button", { name: label.updateExisting(1), exact: true })
      .click();
    await updateRegion
      .getByRole("alert")
      .filter({ hasText: label.versionConflict })
      .waitFor();
    await updateRegion
      .getByRole("button", { name: label.updateExisting(2), exact: true })
      .waitFor();
    await shoot(page, "06-update-conflict.png");
    await updateRegion
      .getByRole("button", { name: label.updateExisting(2), exact: true })
      .click();
    await library
      .locator(".cw-lib-footer")
      .getByText(label.updated(managerName), { exact: true })
      .waitFor();
    detail = library.locator(".cw-skill-detail");
    await detail.waitFor();
    await detail.locator(".cw-skill-document").filter({ hasText: "Body v3" }).waitFor();
    const versionSelect = detail.getByRole("combobox", { name: label.version, exact: true });
    assert.equal(await versionSelect.inputValue(), "3");
    assert.deepEqual(await versionSelect.locator("option").allTextContents(), ["v3", "v2", "v1"]);
    const v3Detail = await jsonApi(`/library/skills/${skillId}`);
    assert.equal(v3Detail.version, 3);
    assert.equal(v3Detail.scriptTrust, "untrusted");
    assert.ok(v3Detail.document.includes("Body v3"));
    expectedFingerprint = v3Detail.documentFingerprint;
    await detail.getByText(label.badgeUnconfirmed, { exact: true }).waitFor();
    await versionSelect.selectOption("1");
    await detail.locator(".cw-skill-document").filter({ hasText: "Body v1" }).waitFor();
    await detail.getByRole("button", { name: label.trust, exact: true }).click();
    await library
      .locator(".cw-lib-footer")
      .getByText(label.trustDone, { exact: true })
      .waitFor();
    await detail.locator(".cw-skill-document").filter({ hasText: "Body v3" }).waitFor();
    await detail.getByText(label.badgeConfirmed, { exact: true }).waitFor();
    assert.equal(
      await detail.getByRole("combobox", { name: label.version, exact: true }).inputValue(),
      "3",
    );
    const v3Trusted = await jsonApi(`/library/skills/${skillId}`);
    assert.equal(v3Trusted.scriptTrust, "confirmed");
    assert.equal(v3Trusted.documentFingerprint, expectedFingerprint);
    await shoot(page, "07-manager-v3.png");
    await versionSelect.selectOption("1");
    await detail.locator(".cw-skill-document").filter({ hasText: "Body v1" }).waitFor();
    await versionSelect.selectOption("3");
    await detail.locator(".cw-skill-document").filter({ hasText: "Body v3" }).waitFor();
    const exportPath = evidenceDir
      ? join(evidenceDir, "browser-manager-export.zip")
      : join(workDir, "browser-manager-export.zip");
    const downloadPromise = page.waitForEvent("download");
    await detail.getByRole("button", { name: label.export, exact: true }).click();
    const download = await downloadPromise;
    await download.saveAs(exportPath);
    await library
      .locator(".cw-lib-footer")
      .getByText(label.exportDonePrefix, { exact: false })
      .waitFor();
    const exported = await readZip(readFileSync(exportPath));
    assert.deepEqual([...exported.keys()].sort(), [
      "SKILL.md",
      "references/guide.md",
      "scripts/helper.py",
      "skill.json",
    ]);
    assert.equal(JSON.parse(decoder.decode(exported.get("skill.json"))).version, "1.1.1");
    assert.ok(decoder.decode(exported.get("SKILL.md")).includes("Body v3"));
    assert.equal(decoder.decode(exported.get("scripts/helper.py")), scriptSource);
    assert.equal(decoder.decode(exported.get("references/guide.md")), guideSource);
    const enProjectId = crypto.randomUUID();
    await jsonApi(`/creation/projects/${enProjectId}/commands`, {
      method: "POST",
      body: {
        projectId: enProjectId,
        commandId: crypto.randomUUID(),
        type: "project.create",
        payload: { name: `Skill manager en ${enProjectId.slice(0, 8)}` },
      },
    });
    const en = await openPage("en-US", enProjectId);
    const enLibrary = await openLibrary(en.page, en.label);
    await enLibrary
      .getByRole("button", { name: en.label.sourceUser, exact: true })
      .click();
    const enRow = enLibrary.locator(`.cw-skill-row[data-skill-name="${managerName}"]`);
    await enRow.waitFor();
    await enRow.getByText(en.label.badgeConfirmed, { exact: true }).waitFor();
    await enRow.click();
    const enDetail = enLibrary.locator(".cw-skill-detail");
    await enDetail.waitFor();
    await enDetail
      .getByRole("heading", { name: en.label.displayName, exact: true })
      .waitFor();
    await enDetail.getByRole("button", { name: en.label.update, exact: true }).waitFor();
    await enDetail.getByRole("button", { name: en.label.export, exact: true }).waitFor();
    await enDetail.getByRole("button", { name: en.label.delete, exact: true }).waitFor();
    assert.equal(
      await enDetail.getByRole("button", { name: en.label.trust, exact: true }).count(),
      0,
    );
    await shoot(en.page, "11-en-manager-detail.png");
    await enDetail.getByRole("button", { name: en.label.back, exact: true }).click();
    await enLibrary
      .getByRole("button", { name: en.label.sourceBuiltin, exact: true })
      .click();
    const enBuiltinRow = enLibrary.locator(".cw-skill-row").first();
    await enBuiltinRow.waitFor();
    assert.equal(
      (await enLibrary
        .locator('.cw-skill-row[data-skill-name="character-replacement"] strong')
        .textContent()).trim(),
      "Character Replacement",
    );
    await enBuiltinRow.getByText(en.label.badgeReadOnly, { exact: true }).waitFor();
    await enBuiltinRow.click();
    const enBuiltinDetail = enLibrary.locator(".cw-skill-detail");
    await enBuiltinDetail.waitFor();
    await enBuiltinDetail
      .getByText(en.label.badgeReadOnly, { exact: true })
      .first()
      .waitFor();
    assert.equal(
      await enBuiltinDetail.getByRole("button", { name: en.label.update, exact: true }).count(),
      0,
    );
    assert.equal(
      await enBuiltinDetail.getByRole("button", { name: en.label.delete, exact: true }).count(),
      0,
    );
    assert.equal(
      await enBuiltinDetail.getByRole("button", { name: en.label.trust, exact: true }).count(),
      0,
    );
    await enBuiltinDetail.getByRole("button", { name: en.label.back, exact: true }).click();
    await closeLibrary(en.page, enLibrary, en.label);
    await en.panel.getByRole("button", { name: en.label.pickerTrigger, exact: true }).click();
    const enPicker = en.panel.getByRole("dialog", {
      name: en.label.pickerTrigger,
      exact: true,
    });
    await enPicker.waitFor();
    await enPicker.locator(".cw-skill-search input").fill(en.label.pickerQuery);
    const enOption = enPicker.getByRole("option").filter({ hasText: en.label.displayName });
    await enOption.waitFor();
    assert.equal(
      (await enOption.locator("strong").textContent()).trim(),
      en.label.displayName,
    );
    assert.equal(
      (await enOption.locator("small").textContent()).trim(),
      en.label.displayDescription,
    );
    assert.equal(
      (await enOption.locator(".cw-skill-title em").textContent()).trim(),
      en.label.sourceLabel,
    );
    await shoot(en.page, "12-en-picker.png");
    await enOption.click();
    await en.editor.getByLabel(en.label.chipName, { exact: true }).waitFor();
    assert.deepEqual(en.errors, []);
    await closePage(en.page, "skill-manager-en-US.webm");
    await detail.getByRole("button", { name: label.back, exact: true }).click();
    await library.locator(".cw-skill-list").waitFor();
    await library.getByRole("button", { name: label.importSkill, exact: true }).click();
    const freshRegion = library.getByRole("region", {
      name: label.importTitle,
      exact: true,
    });
    await freshRegion
      .getByRole("textbox", { name: label.importPlaceholder, exact: true })
      .fill(freshV2);
    await freshRegion.getByRole("button", { name: label.preview, exact: true }).click();
    const freshPreview = freshRegion.getByRole("region", {
      name: label.previewTitle,
      exact: true,
    });
    await freshPreview.getByText(freshUpdateName, { exact: false }).first().waitFor();
    await freshPreview
      .getByRole("button", { name: label.updateExisting(1), exact: true })
      .waitFor();
    await shoot(page, "18-fresh-same-name-update.png");
    await freshPreview
      .getByRole("button", { name: label.updateExisting(1), exact: true })
      .click();
    await library
      .locator(".cw-lib-footer")
      .getByText(label.updated(freshUpdateName), { exact: true })
      .waitFor();
    const freshDetail = library.locator(".cw-skill-detail");
    await freshDetail.waitFor();
    await freshDetail
      .locator(".cw-skill-document")
      .filter({ hasText: label.freshUpdateBody })
      .waitFor();
    const freshUpdated = await jsonApi("/library/skills?source=user&limit=200");
    const freshRow = freshUpdated.items.find((item) => item.name === freshUpdateName);
    assert.ok(freshRow);
    assert.equal(freshRow.id, freshSeed.skillId);
    assert.equal(freshRow.version, 2);
    await freshDetail.getByRole("button", { name: label.back, exact: true }).click();
    await library.locator(".cw-skill-list").waitFor();
    await library
      .getByRole("button", { name: label.sourceBuiltin, exact: true })
      .click();
    const builtinRow = library.locator(".cw-skill-row").first();
    await builtinRow.waitFor();
    assert.equal(
      (await library
        .locator('.cw-skill-row[data-skill-name="character-replacement"] strong')
        .textContent()).trim(),
      "人物替换",
    );
    const builtinName = await builtinRow.getAttribute("data-skill-name");
    assert.ok(builtinName);
    const builtinDisplayName = (await builtinRow.locator("strong").textContent()).trim();
    assert.ok(builtinDisplayName);
    await builtinRow.getByText(label.badgeReadOnly, { exact: true }).waitFor();
    await builtinRow.click();
    const builtinDetail = library.locator(".cw-skill-detail");
    await builtinDetail.waitFor();
    await builtinDetail
      .getByRole("heading", { name: builtinDisplayName, exact: true })
      .waitFor();
    await builtinDetail
      .getByText(label.badgeReadOnly, { exact: true })
      .first()
      .waitFor();
    assert.equal(
      await builtinDetail.getByRole("button", { name: label.update, exact: true }).count(),
      0,
    );
    assert.equal(
      await builtinDetail.getByRole("button", { name: label.delete, exact: true }).count(),
      0,
    );
    assert.equal(
      await builtinDetail.getByRole("button", { name: label.trust, exact: true }).count(),
      0,
    );
    await builtinDetail.getByRole("button", { name: label.export, exact: true }).waitFor();
    await shoot(page, "08-builtin-readonly.png");
    await builtinDetail.getByRole("button", { name: label.back, exact: true }).click();
    await library.locator(".cw-skill-list").waitFor();
    await library
      .getByRole("button", { name: label.sourceAll, exact: true })
      .click();
    await library.locator(`.cw-skill-row[data-skill-name="${managerName}"]`).waitFor();
    const librarySearch = library.locator(".cw-lib-search input");
    await librarySearch.fill(label.displayName);
    await until(
      () => library.locator(".cw-skill-row").count(),
      (value) => value === 1,
      "manager search narrows to one localized row",
    );
    const searchedRow = library.locator(`.cw-skill-row[data-skill-name="${managerName}"]`);
    await searchedRow.waitFor();
    await shoot(page, "19-manager-search.png");
    await librarySearch.fill("");
    await until(
      () => library.locator(".cw-skill-row").count(),
      (value) => value > 1,
      "clearing manager search restores rows",
    );
    await library
      .locator(`.cw-skill-row[data-skill-name="${shadowName}"]`)
      .getByText(label.shadowBadge, { exact: true })
      .waitFor();
    await library
      .getByRole("button", { name: label.sourceProject, exact: true })
      .click();
    const projectTrustRow = library.locator(
      `.cw-skill-row[data-skill-name="${projectTrustName}"]`,
    );
    await projectTrustRow.waitFor();
    const projectShadowRow = library.locator(
      `.cw-skill-row[data-skill-name="${shadowName}"]`,
    );
    await projectShadowRow.waitFor();
    assert.equal(
      await library
        .locator(`.cw-skill-row[data-skill-name="${workspaceTrustName}"]`)
        .count(),
      0,
    );
    await projectTrustRow.getByText(label.badgeReadOnly, { exact: true }).waitFor();
    await projectTrustRow.getByText(label.badgeUnconfirmed, { exact: true }).waitFor();
    await shoot(page, "20-project-filter-shadow.png");
    const projectSkillId = await projectTrustRow.getAttribute("data-skill-id");
    assert.ok(projectSkillId);
    await projectTrustRow.click();
    const projectDetail = library.locator(".cw-skill-detail");
    await projectDetail.waitFor();
    await projectDetail.getByText(label.badgeReadOnly, { exact: true }).first().waitFor();
    assert.equal(
      await projectDetail.getByRole("button", { name: label.update, exact: true }).count(),
      0,
    );
    assert.equal(
      await projectDetail.getByRole("button", { name: label.delete, exact: true }).count(),
      0,
    );
    await projectDetail.getByRole("button", { name: label.trust, exact: true }).click();
    await library
      .locator(".cw-lib-footer")
      .getByText(label.trustDone, { exact: true })
      .waitFor();
    await projectDetail.getByText(label.badgeConfirmed, { exact: true }).waitFor();
    const projectTrusted = await jsonApi(
      `/library/skills/${projectSkillId}?projectId=${projectId}`,
    );
    assert.equal(projectTrusted.scriptTrust, "confirmed");
    assert.equal(projectTrusted.readOnly, true);
    await shoot(page, "21-project-readonly-trusted.png");
    await projectDetail.getByRole("button", { name: label.back, exact: true }).click();
    await library
      .getByRole("button", { name: label.sourceWorkspace, exact: true })
      .click();
    const workspaceTrustRow = library.locator(
      `.cw-skill-row[data-skill-name="${workspaceTrustName}"]`,
    );
    await workspaceTrustRow.waitFor();
    const workspaceShadowRow = library.locator(
      `.cw-skill-row[data-skill-name="${shadowName}"]`,
    );
    await workspaceShadowRow.waitFor();
    assert.equal(
      await workspaceShadowRow.getByText(label.shadowBadge, { exact: true }).count(),
      0,
    );
    assert.equal(
      await library
        .locator(`.cw-skill-row[data-skill-name="${projectTrustName}"]`)
        .count(),
      0,
    );
    await shoot(page, "22-workspace-filter.png");
    const workspaceSkillId = await workspaceTrustRow.getAttribute("data-skill-id");
    assert.ok(workspaceSkillId);
    await workspaceTrustRow.click();
    const workspaceDetail = library.locator(".cw-skill-detail");
    await workspaceDetail.waitFor();
    await workspaceDetail.getByRole("button", { name: label.trust, exact: true }).click();
    await library
      .locator(".cw-lib-footer")
      .getByText(label.trustDone, { exact: true })
      .waitFor();
    await workspaceDetail.getByText(label.badgeConfirmed, { exact: true }).waitFor();
    const workspaceTrusted = await jsonApi(
      `/library/skills/${workspaceSkillId}?projectId=${projectId}`,
    );
    assert.equal(workspaceTrusted.scriptTrust, "confirmed");
    assert.equal(workspaceTrusted.readOnly, true);
    await shoot(page, "23-workspace-readonly-trusted.png");
    await workspaceDetail.getByRole("button", { name: label.back, exact: true }).click();
    await library.locator(".cw-skill-list").waitFor();
    await until(
      () => library.locator(".cw-skill-row").count(),
      (value) => value === 50,
      "workspace first page has 50 rows",
    );
    const loadMore = library.getByRole("button", { name: label.loadMore, exact: true });
    await loadMore.waitFor();
    writeFileSync(
      join(workspaceSkillsRoot, "zz-page-25", "SKILL.md"),
      simpleDoc("zz-page-25", "Pagination stale", "Pagination changed\n"),
    );
    const staleCursorResponse = page.waitForResponse(
      (response) =>
        response.url().includes("/library/skills") &&
        response.url().includes("cursor=") &&
        response.request().method() === "GET",
    );
    const resetPageResponse = page.waitForResponse(
      (response) =>
        response.url().includes("/library/skills") &&
        !response.url().includes("cursor=") &&
        response.request().method() === "GET",
    );
    await loadMore.click();
    const cursorConflictResponse = await staleCursorResponse;
    assert.equal(cursorConflictResponse.status(), 409);
    assert.equal((await cursorConflictResponse.json()).code, "skill_cursor_stale");
    assert.equal((await resetPageResponse).status(), 200);
    await library
      .locator(".cw-lib-footer")
      .getByText(label.cursorStale, { exact: true })
      .waitFor();
    await until(
      () => library.locator(".cw-skill-row").count(),
      (value) => value === 50,
      "stale cursor reload restores first page",
    );
    await loadMore.waitFor();
    const loadedMoreResponse = page.waitForResponse(
      (response) =>
        response.url().includes("/library/skills") &&
        response.url().includes("cursor=") &&
        response.request().method() === "GET",
    );
    await loadMore.click();
    assert.equal((await loadedMoreResponse).status(), 200);
    await until(
      () => library.locator(".cw-skill-row").count(),
      (value) => value === 53,
      "load more reaches all workspace rows",
    );
    await shoot(page, "24-cursor-stale-reload.png");
    for (let index = 0; index < paginationCount; index += 1) {
      const suffix = String(index).padStart(2, "0");
      rmSync(join(workspaceSkillsRoot, `zz-page-${suffix}`), { recursive: true, force: true });
    }
    await library
      .getByRole("button", { name: label.sourceAll, exact: true })
      .click();
    await library.locator(`.cw-skill-row[data-skill-name="${managerName}"]`).waitFor();
    await library.getByRole("button", { name: label.importSkill, exact: true }).click();
    const badRegion = library.getByRole("region", {
      name: label.importTitle,
      exact: true,
    });
    await badRegion.locator('input[type="file"]').setInputFiles({
      name: "bad-checksum.zip",
      mimeType: "application/zip",
      buffer: Buffer.from(badPackage.bytes),
    });
    await badRegion
      .getByText(label.selectedFile("bad-checksum.zip"), { exact: true })
      .waitFor();
    await badRegion.getByRole("button", { name: label.preview, exact: true }).click();
    await badRegion
      .getByRole("alert")
      .filter({ hasText: label.contractInvalid })
      .waitFor();
    assert.ok(!(await badRegion.textContent()).includes("SECRET-UPLOAD-BODY"));
    await shoot(page, "09-import-validation-error.png");
    await badRegion.getByRole("button", { name: label.cancel, exact: true }).click();
    await library.getByRole("button", { name: label.importSkill, exact: true }).waitFor();
    await closeLibrary(page, library, label);
    await editor.fill("使用导入的技能");
    await panel.getByRole("button", { name: label.pickerTrigger, exact: true }).click();
    const picker = panel.getByRole("dialog", {
      name: label.pickerTrigger,
      exact: true,
    });
    await picker.waitFor();
    await picker.locator(".cw-skill-search input").fill(label.pickerQuery);
    const option = picker.getByRole("option").filter({ hasText: label.displayName });
    await option.waitFor();
    assert.equal((await option.locator("strong").textContent()).trim(), label.displayName);
    assert.equal(
      (await option.locator("small").textContent()).trim(),
      label.displayDescription,
    );
    assert.equal(
      (await option.locator(".cw-skill-title em").textContent()).trim(),
      label.sourceLabel,
    );
    await shoot(page, "10-zh-picker.png");
    await option.click();
    await editor.getByLabel(label.chipName, { exact: true }).waitFor();
    await panel
      .getByRole("dialog", { name: label.pickerTrigger, exact: true })
      .waitFor({ state: "hidden" });
    await setGate(false);
    gateClosed = true;
    await panel.getByRole("button", { name: label.send, exact: true }).click();
    const accepted = await until(
      () => jsonApi(conversationPath, { pageHeaders }),
      (value) =>
        Boolean(value.activeTurnId) &&
        value.messages.some(
          (message) =>
            message.role === "user" && (message.skills ?? []).includes(managerName),
        ),
      "turn accepted with frozen skill snapshot",
    );
    turnId = accepted.activeTurnId;
    const userMessage = accepted.messages.find(
      (message) => message.role === "user" && (message.skills ?? []).includes(managerName),
    );
    assert.ok(userMessage.skillSnapshot);
    const snapshotSkill = userMessage.skillSnapshot.skills.find(
      (item) => item.name === managerName,
    );
    assert.ok(snapshotSkill);
    assert.equal(snapshotSkill.version, 3);
    assert.equal(snapshotSkill.documentFingerprint, expectedFingerprint);
    await panel.getByText("已收到创作要求。", { exact: false }).waitFor();
    const deleteLibrary = await openLibrary(page, label);
    await deleteLibrary
      .getByRole("button", { name: label.sourceUser, exact: true })
      .click();
    const deleteRow = deleteLibrary.locator(`.cw-skill-row[data-skill-name="${managerName}"]`);
    await deleteRow.waitFor();
    await deleteRow.click();
    const deleteDetail = deleteLibrary.locator(".cw-skill-detail");
    await deleteDetail.waitFor();
    await deleteDetail.locator(".cw-skill-document").filter({ hasText: "Body v3" }).waitFor();
    await deleteDetail
      .getByRole("combobox", { name: label.version, exact: true })
      .selectOption("1");
    await deleteDetail.locator(".cw-skill-document").filter({ hasText: "Body v1" }).waitFor();
    await deleteDetail.getByRole("button", { name: label.delete, exact: true }).click();
    const confirm = deleteDetail.getByRole("alertdialog", {
      name: label.deleteTitle,
      exact: true,
    });
    await confirm.waitFor();
    await shoot(page, "13-delete-confirm.png");
    await confirm.getByRole("button", { name: label.confirmDelete, exact: true }).click();
    await deleteLibrary
      .locator(".cw-lib-footer")
      .getByText(label.deleted(managerName), { exact: true })
      .waitFor();
    await deleteDetail.waitFor({ state: "hidden" });
    const remainingRows = await until(
      () => deleteLibrary.locator(`.cw-skill-row[data-skill-name="${managerName}"]`).count(),
      (value) => value === 0,
      "deleted manager skill removed from list",
    );
    assert.equal(remainingRows, 0);
    const afterDelete = await jsonApi("/library/skills?source=user&limit=200");
    assert.ok(!afterDelete.items.some((item) => item.name === managerName));
    await closeLibrary(page, deleteLibrary, label);
    await setGate(true);
    gateClosed = false;
    const completed = await until(
      () => jsonApi(conversationPath, { pageHeaders }),
      (value) =>
        value.activeTurnId === undefined &&
        value.messages.some(
          (message) =>
            message.role === "assistant" &&
            message.status === "complete" &&
            message.text.includes("这是隔离测试回复。"),
        ),
      "frozen turn completes after skill deletion",
    );
    await panel.getByText("这是隔离测试回复。", { exact: false }).waitFor();
    const completedUser = completed.messages.find((message) => message.id === userMessage.id);
    assert.ok(completedUser);
    assert.ok(completedUser.skillSnapshot);
    assert.equal(
      completedUser.skillSnapshot.skills.find((item) => item.name === managerName).version,
      3,
    );
    const audit = await jsonApi(`${conversationPath}/turns/${turnId}/audit`, { pageHeaders });
    assert.ok(audit.skills.selected.includes(managerName));
    assert.ok(audit.skills.snapshotDigest.startsWith("sha256:"));
    const resolved = audit.skills.resolved.find((item) => item.name === managerName);
    assert.ok(resolved);
    assert.equal(resolved.version, 3);
    assert.equal(resolved.documentFingerprint, expectedFingerprint);
    await shoot(page, "14-turn-completed-after-delete.png");
    await page.reload();
    await page.locator('.cw-workspace[aria-busy="false"]').waitFor();
    const reloadedPanel = page.locator("#canvas-assistant");
    if (!(await reloadedPanel.isVisible())) {
      await page.getByRole("button", { name: label.panelToggle, exact: true }).click();
    }
    const reloadedEditor = reloadedPanel.getByRole("textbox", {
      name: label.editor,
      exact: true,
    });
    await reloadedEditor.waitFor();
    await page.getByText("这是隔离测试回复。", { exact: false }).waitFor();
    await shoot(page, "15-reloaded-conversation.png");
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    const reloadedPicker = reloadedPanel.getByRole("dialog", {
      name: label.pickerTrigger,
      exact: true,
    });
    await reloadedPicker.waitFor();
    await reloadedPicker.locator(".cw-skill-search input").fill("browser-manager-skill");
    const goneCatalog = page.waitForResponse(
      (response) =>
        response.url().includes("/assistant/skills") &&
        response.request().method() === "GET",
    );
    await reloadedPicker
      .getByRole("button", { name: label.refreshSkills, exact: true })
      .click();
    await goneCatalog;
    await page.waitForTimeout(150);
    assert.equal(await reloadedPicker.getByRole("option").count(), 0);
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    await reloadedPicker.waitFor({ state: "hidden" });
    const catalogRows = await jsonApi(`${conversationPath}/skills`, { pageHeaders });
    assert.ok(catalogRows.some((row) => row.name === "screenplay"));
    assert.ok(!catalogRows.some((row) => row.name === "character-replacement-segment"));
    assert.ok(!catalogRows.some((row) => row.name === "science-explainer-script"));
    await page.getByRole("button", { name: "EN", exact: true }).click();
    await reloadedPanel
      .getByRole("button", { name: en.label.pickerTrigger, exact: true })
      .waitFor();
    await reloadedPanel
      .getByRole("button", { name: en.label.pickerTrigger, exact: true })
      .click();
    const inplaceEnPicker = reloadedPanel.getByRole("dialog", {
      name: en.label.pickerTrigger,
      exact: true,
    });
    await inplaceEnPicker.waitFor();
    const inplaceEnScreenplay = inplaceEnPicker
      .locator('[role="option"][data-skill-name="screenplay"]');
    await inplaceEnScreenplay.waitFor();
    assert.equal(
      (await inplaceEnScreenplay.locator("strong").textContent()).trim(),
      "Screenplay",
    );
    assert.match(
      (await inplaceEnScreenplay.locator("small").textContent()).trim(),
      /Preview a sourced text storyboard/,
    );
    await shoot(page, "16-inplace-en-picker.png");
    await inplaceEnPicker.locator(".cw-skill-search input").fill("character-replacement-segment");
    const hiddenMatches = await until(
      () => inplaceEnPicker.getByRole("option").count(),
      (value) => value === 0,
      "dependency stage skill hidden from picker",
    );
    assert.equal(hiddenMatches, 0);
    await reloadedPanel
      .getByRole("button", { name: en.label.pickerTrigger, exact: true })
      .click();
    await inplaceEnPicker.waitFor({ state: "hidden" });
    await page.getByRole("button", { name: "中文", exact: true }).click();
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .waitFor();
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    const inplaceZhPicker = reloadedPanel.getByRole("dialog", {
      name: label.pickerTrigger,
      exact: true,
    });
    await inplaceZhPicker.waitFor();
    const inplaceZhScreenplay = inplaceZhPicker
      .locator('[role="option"][data-skill-name="screenplay"]');
    await inplaceZhScreenplay.waitFor();
    assert.equal(
      (await inplaceZhScreenplay.locator("strong").textContent()).trim(),
      "剧本与文字分镜",
    );
    assert.match(
      (await inplaceZhScreenplay.locator("small").textContent()).trim(),
      /从 DOCX 剧本预览带出处的文字分镜/,
    );
    await shoot(page, "17-inplace-zh-picker.png");
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    await inplaceZhPicker.waitFor({ state: "hidden" });
    const staleDocument = `---\nname: ${staleName}\ndescription: Browser stale description\n---\n\nStale body\n`;
    const staleReceipt = await jsonApi("/library/skills/import", {
      method: "POST",
      body: {
        content: staleDocument,
        encoding: "utf8",
        format: "text",
        operationId: crypto.randomUUID(),
      },
    });
    assert.equal(staleReceipt.item.version, 1);
    await reloadedEditor.fill("使用已删除技能");
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    const stalePicker = reloadedPanel.getByRole("dialog", {
      name: label.pickerTrigger,
      exact: true,
    });
    await stalePicker.waitFor();
    await stalePicker.locator(".cw-skill-search input").fill(staleName);
    const staleCatalog = page.waitForResponse(
      (response) =>
        response.url().includes("/assistant/skills") &&
        response.request().method() === "GET",
    );
    await stalePicker.getByRole("button", { name: label.refreshSkills, exact: true }).click();
    await staleCatalog;
    const staleOption = stalePicker.getByRole("option").filter({ hasText: staleName });
    await staleOption.waitFor();
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    await stalePicker.waitFor({ state: "hidden" });
    await jsonApi(`/library/skills/${staleReceipt.skillId}`, {
      method: "DELETE",
      body: { operationId: crypto.randomUUID(), expectedVersion: 1 },
    });
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    const cachedPicker = reloadedPanel.getByRole("dialog", {
      name: label.pickerTrigger,
      exact: true,
    });
    await cachedPicker.waitFor();
    await cachedPicker.locator(".cw-skill-search input").fill(staleName);
    const cachedOption = cachedPicker.getByRole("option").filter({ hasText: staleName });
    await cachedOption.waitFor();
    await cachedOption.click();
    await reloadedEditor.getByLabel(label.staleChipName, { exact: true }).waitFor();
    const staleTurnResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith(`/projects/${projectId}/assistant/turns`) &&
        response.request().method() === "POST",
    );
    await reloadedPanel.getByRole("button", { name: label.send, exact: true }).click();
    const staleResponse = await staleTurnResponse;
    assert.equal(staleResponse.status(), 409);
    assert.equal((await staleResponse.json()).code, "skill_stale");
    await reloadedPanel
      .getByRole("alert")
      .filter({ hasText: label.staleText })
      .waitFor();
    await shoot(page, "16-stale-skill-error.png");
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    const freshPicker = reloadedPanel.getByRole("dialog", {
      name: label.pickerTrigger,
      exact: true,
    });
    await freshPicker.waitFor();
    await freshPicker.locator(".cw-skill-search input").fill(staleName);
    const freshCatalog = page.waitForResponse(
      (response) =>
        response.url().includes("/assistant/skills") &&
        response.request().method() === "GET",
    );
    await freshPicker.getByRole("button", { name: label.refreshSkills, exact: true }).click();
    await freshCatalog;
    await page.waitForTimeout(150);
    assert.equal(await freshPicker.getByRole("option").count(), 0);
    await reloadedPanel
      .getByRole("button", { name: label.pickerTrigger, exact: true })
      .click();
    await freshPicker.waitFor({ state: "hidden" });
    assert.deepEqual(zhErrors, []);
    await closePage(zhPage, "skill-manager-zh-CN.webm");
    zhPage = undefined;
    if (evidenceDir) {
      writeFileSync(
        join(evidenceDir, "browser-evidence.json"),
        JSON.stringify(
          {
            projectId,
            skillId,
            turnId,
            documentFingerprint: expectedFingerprint,
            exportPath,
            screenshots,
            videos,
          },
          null,
          2,
        ) + "\n",
      );
    }
  } finally {
    if (gateClosed) await setGate(true).catch(() => {});
    for (const page of pages) {
      if (!page.isClosed()) await page.context().close().catch(() => {});
    }
    await browser.close().catch(() => {});
    rmSync(workDir, { recursive: true, force: true });
  }
});
