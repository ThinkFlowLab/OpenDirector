import assert from "node:assert/strict";
import { deflateRawSync } from "node:zlib";
import { launchBrowser } from "../engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:8019";
const DOCX_MIME =
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const headers = {
  "X-OpenDirector-Request": "1",
  "X-OpenDirector-Session": crypto.randomUUID(),
  "Content-Type": "application/json",
};
async function api(path, body) {
  const response = await fetch(base + "/api" + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, `${response.status} ${await response.clone().text()}`);
  return response.json();
}
async function until(read, matches, label) {
  const deadline = Date.now() + 15000;
  while (true) {
    const value = await read();
    if (matches(value)) return value;
    assert.ok(Date.now() < deadline, `${label}: ${JSON.stringify(value)}`);
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}
function crc32(buffer) {
  let value = 0xffffffff;
  for (const byte of buffer) {
    value ^= byte;
    for (let bit = 0; bit < 8; bit++)
      value = value & 1 ? 0xedb88320 ^ (value >>> 1) : value >>> 1;
  }
  return (value ^ 0xffffffff) >>> 0;
}
function zip(entries) {
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const entry of entries) {
    const name = entry.nameBytes
      ? Buffer.from(entry.nameBytes)
      : Buffer.from(entry.name, "utf8");
    const flags = entry.flags ?? (entry.nameBytes ? 0 : 0x0800);
    const data = Buffer.isBuffer(entry.data) ? entry.data : Buffer.from(entry.data, "utf8");
    const deflated = deflateRawSync(data);
    const compressed = deflated.length < data.length;
    const payload = compressed ? deflated : data;
    const method = compressed ? 8 : 0;
    const checksum = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(flags, 6);
    local.writeUInt16LE(method, 8);
    local.writeUInt32LE(checksum, 14);
    local.writeUInt32LE(payload.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(name.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(flags, 8);
    central.writeUInt16LE(method, 10);
    central.writeUInt32LE(checksum, 16);
    central.writeUInt32LE(payload.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(name.length, 28);
    central.writeUInt32LE(offset, 42);
    locals.push(local, name, payload);
    centrals.push(central, name);
    offset += local.length + name.length + payload.length;
  }
  const directory = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, directory, end]);
}
function docx(body, { encoding = "utf-8", contentTypes, extraEntries = [] } = {}) {
  const types = contentTypes ??
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>';
  const document =
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    `<w:body>${body}</w:body></w:document>`;
  const data = encoding === "utf-16"
    ? Buffer.concat([
        Buffer.from([0xff, 0xfe]),
        Buffer.from('<?xml version="1.0" encoding="UTF-16"?>' + document, "utf16le"),
      ])
    : document;
  return zip([
    { name: "[Content_Types].xml", data: types },
    { name: "word/document.xml", data },
    ...extraEntries,
  ]);
}

const health = await api("/creation-test-health");
assert.equal(health.isolated, true);
assert.equal(health.assistantFixture, true);
const projectId = crypto.randomUUID();
await api(`/creation/projects/${projectId}/commands`, {
  commandId: crypto.randomUUID(),
  projectId,
  type: "project.create",
  payload: { name: `Chat DOCX ${projectId.slice(0, 8)}` },
});
const good = docx(
  "<w:p><w:r><w:t>第二场</w:t></w:r></w:p>" +
    "<w:p><w:r><w:t>老林：爸，回家吧。</w:t></w:r></w:p>",
);
const decoy = docx(
  "<w:p><w:r><w:t>第二场</w:t></w:r></w:p>" +
    "<w:p><w:r><w:t>老林：灯还亮着。</w:t></w:r></w:p>",
);
const browser = await launchBrowser();
try {
  const page = await browser.newPage({ locale: "zh-CN", viewport: { width: 1440, height: 1000 } });
  await page.addInitScript((id) => {
    localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
    localStorage.setItem("opendirector.locale.v1", "zh-CN");
    localStorage.setItem("opendirector.lastUnifiedFilesystemProject", id);
  }, projectId);
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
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
          supportsSkills: true,
        },
      ],
    }),
  );
  await page.goto(base);
  await page.getByText("已保存到本机", { exact: true }).waitFor();
  const panel = page.getByRole("complementary", { name: "AI 对话", exact: true });
  if (!(await panel.isVisible()))
    await page.getByRole("button", { name: "与 AI 对话", exact: true }).click();
  const editor = panel.getByRole("textbox", { name: "消息内容", exact: true });
  await editor.waitFor();
  const fileInput = panel.getByLabel("选择对话参考文件", { exact: true });
  assert.match(await fileInput.getAttribute("accept"), /\.docx/);
  const chips = editor.locator("[data-reference]");
  const assistantPath = `/creation/projects/${projectId}/assistant`;
  const projectPath = `/creation/projects/${projectId}`;
  await until(
    () => api(assistantPath),
    (state) => !!state.modelSelections.agent,
    "Default agent model must be saved",
  );

  const alert = panel.locator(".cw-assistant-error");
  await fileInput.setInputFiles({
    name: "损坏.docx",
    mimeType: DOCX_MIME,
    buffer: Buffer.from("not a DOCX archive"),
  });
  await alert.waitFor();
  assert.match(await alert.innerText(), /无法解析此文件.*另存为未加密的副本后重试/);
  assert.equal(await chips.count(), 0);
  await alert.getByRole("button", { name: "关闭助手提示", exact: true }).click();
  const nestedTypes =
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
    '<Group><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Group></Types>';
  await fileInput.setInputFiles({
    name: "嵌套.docx",
    mimeType: DOCX_MIME,
    buffer: docx("<w:p><w:r><w:t>Nested override</w:t></w:r></w:p>", { contentTypes: nestedTypes }),
  });
  await alert.waitFor({ state: "visible" });
  assert.match(await alert.innerText(), /无法解析此文件.*另存为未加密的副本后重试/);
  assert.equal(await chips.count(), 0);
  await alert.getByRole("button", { name: "关闭助手提示", exact: true }).click();
  assert.equal(await chips.count(), 0, "rejected uploads leave no chat attachment chip");
  assert.deepEqual(
    await api(`/creation/projects/${projectId}/assets`),
    [],
    "rejected DOCX uploads leave no project assets",
  );

  await fileInput.setInputFiles({ name: "留灯.docx", mimeType: DOCX_MIME, buffer: good });
  await chips.first().waitFor();
  assert.match(await chips.first().innerText(), /留灯\.docx/);
  const selectedAsset = await until(
    () => api(assistantPath),
    (state) => state.assets.length === 1,
    "selected DOCX becomes the draft asset",
  ).then((state) => state.assets[0]);
  await editor.focus();
  await editor.press("End");
  await editor.press("Backspace");
  await until(() => chips.count(), (count) => count === 0, "selected DOCX chip is removable");
  await until(
    () => api(assistantPath),
    (state) => state.assets.length === 0,
    "removed DOCX leaves the draft reference list",
  );

  await fileInput.setInputFiles({ name: "留灯.docx", mimeType: DOCX_MIME, buffer: good });
  await chips.first().waitFor();
  await panel.evaluate(
    (element, { name, type, base64 }) => {
      const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
      const transfer = new DataTransfer();
      transfer.items.add(new File([bytes], name, { type }));
      element.dispatchEvent(
        new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: transfer }),
      );
    },
    { name: "留灯.docx", type: DOCX_MIME, base64: decoy.toString("base64") },
  );
  await until(() => chips.count(), (count) => count === 2, "drop inserts the second DOCX reference");
  const both = await until(
    () => api(assistantPath),
    (state) => state.assets.length === 2,
    "same-name scripts stay distinct in the draft",
  );
  assert.equal(both.assets[0].name, "留灯.docx");
  assert.equal(both.assets[1].name, "留灯.docx");
  assert.notEqual(both.assets[0].id, both.assets[1].id);
  assert.notEqual(both.assets[0].fingerprint, both.assets[1].fingerprint);
  assert.equal(selectedAsset.id, both.assets[0].id);
  await editor.focus();
  await editor.press("End");
  await editor.press("Backspace");
  await until(() => chips.count(), (count) => count === 1, "removing the decoy leaves one DOCX chip");
  await until(
    () => api(assistantPath),
    (state) => state.assets.length === 1 && state.assets[0].id === selectedAsset.id,
    "the removed decoy is absent from this turn's references",
  );

  await editor.focus();
  await editor.pressSequentially("读取本轮DOCX");
  assert.match(await editor.innerText(), /读取本轮DOCX/);
  await panel.getByRole("button", { name: "发送消息", exact: true }).click();
  const firstTurn = await until(
    () => api(assistantPath),
    (state) =>
      state.messages.length >= 2 &&
      state.messages.at(-1)?.status === "complete" &&
      !state.activeTurnId,
    "selected DOCX turn completes",
  );
  const sent = firstTurn.messages.find((message) => message.role === "user");
  assert.deepEqual(sent.assets.map((asset) => asset.id), [selectedAsset.id]);
  assert.deepEqual(sent.content.filter((part) => part.type === "reference").map((part) => part.assetId), [selectedAsset.id]);
  assert.ok(
    firstTurn.messages.at(-1).text.includes("老林：爸，回家吧。"),
    "the Agent read the selected script body",
  );
  assert.equal(firstTurn.messages.at(-1).text.includes("灯还亮着"), false);

  await panel.evaluate(
    (element, { name, type, base64 }) => {
      const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
      const transfer = new DataTransfer();
      transfer.items.add(new File([bytes], name, { type }));
      element.dispatchEvent(
        new DragEvent("drop", { bubbles: true, cancelable: true, dataTransfer: transfer }),
      );
    },
    { name: "留灯.docx", type: DOCX_MIME, base64: decoy.toString("base64") },
  );
  await chips.first().waitFor();
  const decoyDraft = await until(
    () => api(assistantPath),
    (state) => state.assets.length === 1,
    "dropped DOCX becomes the draft asset",
  );
  assert.equal(decoyDraft.assets[0].id, both.assets[1].id);
  await editor.click();
  await editor.pressSequentially("读取本轮DOCX");
  await panel.getByRole("button", { name: "发送消息", exact: true }).click();
  const secondTurn = await until(
    () => api(assistantPath),
    (state) =>
      state.messages.length >= 4 &&
      state.messages.at(-1)?.status === "complete" &&
      !state.activeTurnId,
    "dropped DOCX turn completes",
  );
  const dropped = secondTurn.messages.at(-1);
  assert.ok(dropped.text.includes("老林：灯还亮着。"), "the dropped script body is read");
  assert.equal(dropped.text.includes("回家吧"), false);

  const utf16 = docx(
    "<w:p><w:r><w:t>第二场</w:t></w:r></w:p>" +
      "<w:p><w:r><w:t>老林：UTF-16 正文可读。</w:t></w:r></w:p>",
    { encoding: "utf-16" },
  );
  await fileInput.setInputFiles({ name: "utf16剧本.docx", mimeType: DOCX_MIME, buffer: utf16 });
  await chips.first().waitFor();
  assert.match(await chips.first().innerText(), /utf16剧本\.docx/);
  const utf16Draft = await until(
    () => api(assistantPath),
    (state) => state.assets.length === 1,
    "UTF-16 DOCX becomes the draft asset",
  ).then((state) => state.assets[0]);
  await editor.click();
  await editor.pressSequentially("读取本轮DOCX");
  await panel.getByRole("button", { name: "发送消息", exact: true }).click();
  const thirdTurn = await until(
    () => api(assistantPath),
    (state) =>
      state.messages.length >= 6 &&
      state.messages.at(-1)?.status === "complete" &&
      !state.activeTurnId,
    "UTF-16 DOCX turn completes",
  );
  const utf16Sent = thirdTurn.messages.filter((message) => message.role === "user").at(-1);
  assert.deepEqual(utf16Sent.assets.map((asset) => asset.id), [utf16Draft.id]);
  assert.ok(
    thirdTurn.messages.at(-1).text.includes("老林：UTF-16 正文可读。"),
    "the UTF-16 document body is read",
  );

  const cp437ExtraEntryWithoutUtf8Flag = docx(
    "<w:p><w:r><w:t>第二场</w:t></w:r></w:p>" +
      "<w:p><w:r><w:t>老林：CP437 附加条目可读。</w:t></w:r></w:p>",
    {
      extraEntries: [
        {
          nameBytes: [0x63, 0x61, 0x66, 0x82, 0x2e, 0x74, 0x78, 0x74],
          flags: 0,
          data: "legacy attachment",
        },
      ],
    },
  );
  await fileInput.setInputFiles({ name: "legacy-cp437.docx", mimeType: DOCX_MIME, buffer: cp437ExtraEntryWithoutUtf8Flag });
  await chips.first().waitFor();
  assert.match(await chips.first().innerText(), /legacy-cp437\.docx/);
  const cp437ExtraEntryDraft = await until(
    () => api(assistantPath),
    (state) => state.assets.length === 1,
    "CP437 legacy-extra-entry DOCX becomes the draft asset",
  ).then((state) => state.assets[0]);
  await editor.click();
  await editor.pressSequentially("读取本轮DOCX");
  await panel.getByRole("button", { name: "发送消息", exact: true }).click();
  const fourthTurn = await until(
    () => api(assistantPath),
    (state) =>
      state.messages.length >= 8 &&
      state.messages.at(-1)?.status === "complete" &&
      !state.activeTurnId,
    "CP437 legacy-extra-entry DOCX turn completes",
  );
  const cp437ExtraEntrySent = fourthTurn.messages.filter((message) => message.role === "user").at(-1);
  assert.deepEqual(cp437ExtraEntrySent.assets.map((asset) => asset.id), [cp437ExtraEntryDraft.id]);
  assert.ok(
    fourthTurn.messages.at(-1).text.includes("老林：CP437 附加条目可读。"),
    "the document with a legacy CP437 extra entry is read",
  );

  const project = await api(projectPath);
  assert.equal(project.canvasItems.length, 0, "chat DOCX uploads do not create canvas items");
  assert.equal(project.editorDocuments.length, 0, "chat DOCX uploads do not create timelines");
  assert.equal(project.jobs.length, 0, "chat DOCX uploads do not create media tasks");
  assert.deepEqual(errors, []);
  console.log(
    JSON.stringify({
      selectedAndDroppedDocx: true,
      removableBeforeSend: true,
      sameNameDistinctFingerprints: true,
      turnReferencesUseSelectedAsset: true,
      canvasTimelineJobsUnchanged: true,
      corruptLocalizedRejected: true,
      nestedOverrideRejected: true,
      rejectedUploadsLeaveNoAsset: true,
      utf16Readable: true,
      cp437ExtraEntryReadable: true,
    }),
  );
} finally {
  await browser.close();
}
