import assert from "node:assert/strict";
import test from "node:test";
import { uploadReferenceFile } from "../../../apps/web/src/backend/referenceUploads.ts";
import type { ReferenceAsset } from "../../../apps/web/src/features/assistant/chatReferenceContent.ts";
import {
  contentText,
  referenceIds,
  referencePart,
  type ReferenceContent,
} from "../../../apps/web/src/features/assistant/chatReferenceContent.ts";
import { turnRequest } from "../../../apps/web/src/features/assistant/chatTurnRequest.ts";
import {
  CHAT_REFERENCE_RULES,
  referenceInsertion,
} from "../../../apps/web/src/features/assistant/chatReferenceInsertion.ts";
import { editContent } from "../../../apps/web/src/features/assistant/chatReferenceDOM.ts";
import {
  DOCX_MAX_BYTES,
  assertChatDocx,
  isDocxName,
} from "../../../apps/web/src/features/library/chatDocx.ts";
import { createZip } from "../../../apps/web/src/features/library/zipArchive.ts";
import {
  classifyImportFile,
} from "../../../apps/web/src/features/media-tools/editorMedia.ts";
import { uploadIssue } from "../../../apps/web/src/features/library/uploadPolicy.ts";
import { assetDisplayName } from "../../../apps/web/src/features/library/assetNames.ts";
import { assistantToolText } from "../../../apps/web/src/features/assistant/assistantToolText.ts";
import { setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";

const DOCX_MIME =
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const encoder = new TextEncoder();

function contentTypes(mainType = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml") {
  return `<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/word/document.xml" ContentType="${mainType}"/></Types>`;
}

function documentXml(body: string, prefix = "") {
  return (
    prefix +
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    `<w:body>${body}</w:body></w:document>`
  );
}

async function docxFile(
  name: string,
  body: string,
  options: {
    prefix?: string;
    contentTypes?: string;
    omitDocument?: boolean;
    rawDocument?: string;
  } = {},
) {
  const entries = [
    {
      path: "[Content_Types].xml",
      data: encoder.encode(options.contentTypes ?? contentTypes()),
      compress: true,
    },
  ];
  if (!options.omitDocument)
    entries.push({
      path: "word/document.xml",
      data: encoder.encode(options.rawDocument ?? documentXml(body, options.prefix)),
      compress: true,
    });
  const blob = await createZip(entries);
  return new File([await blob.arrayBuffer()], name, {
    type: DOCX_MIME,
  });
}

test("chat documents recognize .docx case-insensitively as file assets without opening other files", () => {
  assert.equal(isDocxName("留灯.DOCX"), true);
  assert.equal(isDocxName("留灯.docx"), true);
  assert.equal(isDocxName("留灯.doc"), false);
  assert.equal(isDocxName("留灯.docx.bak"), false);
  assert.deepEqual(
    classifyImportFile({ name: "留灯.DOCX", type: DOCX_MIME }),
    { kind: "file", mimeType: DOCX_MIME },
  );
  assert.ok(uploadIssue("file", "reference"));
  assert.ok(uploadIssue("file", "timeline"));
});

test("chat DOCX validation rejects corrupt, spoofed, empty, oversized and over-limit documents in both languages", async () => {
  await assertChatDocx(
    await docxFile(
      "留灯.DOCX",
      '<w:p><w:r><w:t>第二场</w:t></w:r></w:p><w:p><w:r><w:t>老林：爸，回家吧。</w:t></w:r></w:p><w:p><w:r><w:t>Intro</w:t><w:br/><w:t>At dawn</w:t></w:r></w:p>',
    ),
  );
  await assertChatDocx(
    await docxFile(
      "链接.docx",
      '<w:p><w:hyperlink><w:r><w:t>第二场 老林</w:t></w:r></w:hyperlink></w:p>',
    ),
  );
  await assertChatDocx(
    await docxFile("默认命名空间.docx", "", {
      rawDocument:
        '<document xmlns="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><body><p><r><t>第二场内容</t></r></p></body></document>',
    }),
  );

  const invalidCases = [
    new File(["not a zip"], "损坏.docx", { type: DOCX_MIME }),
    await createZip([{ path: "readme.txt", data: encoder.encode("spoof") }]).then(
      (blob) => new File([blob], "伪装.docx", { type: DOCX_MIME }),
    ),
    await docxFile("缺正文.docx", "", { omitDocument: true }),
    await docxFile("缺类型.docx", "<w:p><w:r><w:t>正文</w:t></w:r></w:p>", {
      contentTypes: contentTypes("application/pdf"),
    }),
    await docxFile("DTD.docx", '<w:p><w:r><w:t>&test;</w:t></w:r></w:p>', {
      prefix: '<!DOCTYPE foo [<!ENTITY test "hi">]>',
    }),
  ];
  for (const locale of ["zh-CN", "en-US"] as const) {
    setActiveLocale(locale);
    for (const file of invalidCases) {
      await assert.rejects(assertChatDocx(file), (error: Error) => {
        assert.match(error.message, locale === "zh-CN" ? /无法解析此 DOCX 文件/ : /Cannot parse this DOCX file/);
        assert.match(error.message, locale === "zh-CN" ? /另存为未加密的副本后重试/ : /save an unencrypted copy before trying again/);
        return true;
      });
    }
    await assert.rejects(
      assertChatDocx(await docxFile("空文档.docx", "<w:p><w:r><w:drawing/></w:r></w:p>")),
      new RegExp(locale === "zh-CN" ? "未找到可读的正文段落|没有可读取的正文段落" : "No readable body paragraphs"),
    );
    await assert.rejects(
      assertChatDocx(await docxFile("large.docx", `<w:p><w:r><w:t>${"汉".repeat(21846)}</w:t></w:r></w:p>`)),
      new RegExp(locale === "zh-CN" ? "64 KiB" : "64 KiB"),
    );
    await assert.rejects(
      assertChatDocx(new File([new Uint8Array(DOCX_MAX_BYTES + 1)], "huge.docx")),
      new RegExp(locale === "zh-CN" ? "8 MiB.*拆分" : "8 MiB.*split"),
    );
  }
  setActiveLocale("zh-CN");
});

test("chat upload accepts DOCX as a file asset but generation and non-DOCX files stay rejected", async () => {
  const originalFetch = globalThis.fetch;
  let fetchCalls = 0;
  globalThis.fetch = async () => {
    fetchCalls++;
    throw new Error("network must not be reached");
  };
  try {
    const doc = await docxFile("留灯.docx", "<w:p><w:r><w:t>第二场 老林</w:t></w:r></w:p>");
    await assert.rejects(
      uploadReferenceFile("project", doc, new AbortController().signal, async () => {
        throw new Error("unexpected choice");
      }),
      /不支持/,
    );
    await assert.rejects(
      uploadReferenceFile(
        "project",
        new File(["legacy"], "留灯.doc", { type: "application/msword" }),
        new AbortController().signal,
        async () => {
          throw new Error("unexpected choice");
        },
        { allowDocx: true },
      ),
      /不支持/,
    );
    await assert.rejects(
      uploadReferenceFile(
        "project",
        new File(["not docx"], "损坏.DOCX", { type: DOCX_MIME }),
        new AbortController().signal,
        async () => {
          throw new Error("unexpected choice");
        },
        { allowDocx: true },
      ),
      /无法解析此 DOCX 文件/,
    );
    await assert.rejects(
      uploadReferenceFile(
        "project",
        new File([new Uint8Array(DOCX_MAX_BYTES + 1)], "huge.docx"),
        new AbortController().signal,
        async () => {
          throw new Error("unexpected choice");
        },
        { allowDocx: true },
      ),
      /8 MiB/,
    );
    assert.equal(fetchCalls, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("chat DOCX upload registers file kind and same-name different content gets distinct assets and fingerprints", async () => {
  const originalFetch = globalThis.fetch;
  const projectId = `docx-${crypto.randomUUID()}`;
  const assets: Array<{
    id: string;
    projectId: string;
    kind: string;
    name: string;
    revision: number;
    fingerprint: string;
    path: string;
    metadata: { size: number; mimeType: string };
    provenance: { source: string };
  }> = [];
  const pending = new Map<string, { name: string; kind: string; bytes: Uint8Array }>();
  const contents = new Map<string, Uint8Array>();
  let cursor = 0;
  let uploads = 0;
  const sha = async (bytes: Uint8Array) => {
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    return (
      "sha256:" +
      [...new Uint8Array(digest)]
        .map((byte) => byte.toString(16).padStart(2, "0"))
        .join("")
    );
  };
  const snapshot = () => ({
    project: { id: projectId, revision: 1 },
    eventCursor: cursor,
    assets,
    canvasItems: [],
    editorDocuments: [],
    generationSpecs: [],
    jobs: [],
    results: [],
    references: [],
  });
  const catalog = () =>
    assets.map((asset) => ({
      id: asset.id,
      name: asset.name,
      kind: asset.kind,
      type: asset.metadata.mimeType,
      size: asset.metadata.size,
      fingerprint: asset.fingerprint,
      available: true,
      fileAvailable: true,
    }));
  globalThis.fetch = async (input, init) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    if (url.pathname.endsWith("/reference-catalog") && method === "GET")
      return Response.json(catalog());
    if (url.pathname.includes("/uploads/") && method === "PUT") {
      uploads++;
      const handle = url.pathname.split("/").at(-1)!;
      const bytes = new Uint8Array(await (init!.body as Blob).arrayBuffer());
      pending.set(handle, {
        name: decodeURIComponent(new Headers(init?.headers).get("X-Asset-Name")!),
        kind: new Headers(init?.headers).get("X-Asset-Kind")!,
        bytes,
      });
      return new Response(null, { status: 204 });
    }
    if (url.pathname.endsWith("/commands") && method === "POST") {
      const body = JSON.parse(String(init?.body));
      assert.equal(body.type, "asset.import");
      const staged = pending.get(body.payload.uploadHandle)!;
      assert.equal(body.payload.expectedKind, staged.kind);
      const id = `asset-${assets.length + 1}`;
      const fingerprint = await sha(staged.bytes);
      const asset = {
        id,
        projectId,
        kind: staged.kind,
        name: staged.name,
        revision: 1,
        fingerprint,
        path: `assets/${id}`,
        metadata: {
          size: staged.bytes.byteLength,
          mimeType:
            staged.kind === "file"
              ? "application/octet-stream"
              : "text/plain",
        },
        provenance: { source: "upload" },
      };
      assets.push(asset);
      contents.set(id, staged.bytes);
      cursor++;
      return Response.json({
        status: "applied",
        commandId: body.commandId,
        changed: [{ objectType: "asset", id, revision: 1 }],
        eventCursor: cursor,
        issues: [],
        jobIds: [],
      });
    }
    if (url.pathname.endsWith("/canvas") && method === "GET")
      return Response.json({ snapshot: snapshot(), edges: [] });
    const contentMatch = /\/assets\/([^/]+)\/content$/.exec(url.pathname);
    if (contentMatch && method === "GET") {
      const bytes = contents.get(contentMatch[1]!);
      if (!bytes) return new Response(null, { status: 404 });
      return new Response(bytes as BodyInit);
    }
    throw new Error(`${method} ${url.pathname}`);
  };
  try {
    const first = await docxFile(
      "留灯.docx",
      "<w:p><w:r><w:t>第二场 老林：爸，回家吧。</w:t></w:r></w:p>",
    );
    const second = await docxFile(
      "留灯.docx",
      "<w:p><w:r><w:t>第二场 老林：灯还亮着。</w:t></w:r></w:p>",
    );
    const a = await uploadReferenceFile(
      projectId,
      first,
      new AbortController().signal,
      async () => {
        throw new Error("no equal-content choice expected");
      },
      { allowDocx: true },
    );
    const b = await uploadReferenceFile(
      projectId,
      second,
      new AbortController().signal,
      async () => {
        throw new Error("no equal-content choice expected");
      },
      { allowDocx: true },
    );
    assert.equal(a.name, "留灯.docx");
    assert.equal(b.name, "留灯.docx");
    assert.equal(a.kind, "file");
    assert.equal(b.kind, "file");
    assert.equal(assetDisplayName(a.name), "留灯.docx");
    assert.notEqual(a.id, b.id);
    assert.notEqual(a.fingerprint, b.fingerprint);
    assert.equal(uploads, 2);
    assert.equal(assets.length, 2);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("chat reference rules allow DOCX file assets, enforce 8 MiB, and keep generation rules rejecting file", () => {
  const docx: ReferenceAsset = {
    id: "docx-asset",
    name: "留灯.docx",
    kind: "file",
    type: "application/octet-stream",
    size: 1200,
    fingerprint: "sha256:script",
    available: true,
  };
  const inserted = referenceInsertion([], { start: 0, end: 0 }, [docx], [], CHAT_REFERENCE_RULES);
  assert.deepEqual(referenceIds(inserted.content), ["docx-asset"]);
  assert.match(contentText(inserted.content), /留灯\.docx/);
  assert.throws(
    () =>
      referenceInsertion(
        [],
        { start: 0, end: 0 },
        [docx],
        [],
        {
          allowedKinds: ["text", "image", "video", "audio", "subject"],
          maxImages: 64,
          imageBytes: 32 * 1024 * 1024,
        },
      ),
    /类型不支持引用/,
  );
  assert.throws(
    () =>
      referenceInsertion(
        [],
        { start: 0, end: 0 },
        [{ ...docx, size: DOCX_MAX_BYTES + 1 }],
        [],
        CHAT_REFERENCE_RULES,
      ),
    /8 MiB/,
  );
  const image: ReferenceAsset = {
    id: "image",
    name: "story.png",
    kind: "image",
    type: "image/png",
    size: 10,
    fingerprint: "sha256:image",
    available: true,
  };
  assert.deepEqual(
    referenceIds(
      referenceInsertion([], { start: 0, end: 0 }, [image], [], CHAT_REFERENCE_RULES).content,
    ),
    ["image"],
  );
});

test("removing a DOCX chip before send removes it from the turn reference list", () => {
  const docx: ReferenceAsset = {
    id: "docx-asset",
    name: "留灯.docx",
    kind: "file",
    type: "application/octet-stream",
    size: 1200,
    fingerprint: "sha256:script",
    available: true,
  };
  const inserted = referenceInsertion(
    [{ type: "text", text: "摘出第二场老林的对白" }],
    { start: 0, end: 0 },
    [docx],
    [],
    CHAT_REFERENCE_RULES,
  );
  assert.deepEqual(referenceIds(inserted.content), ["docx-asset"]);
  const removed: ReferenceContent = editContent(inserted.content, { start: 0, end: 1 }, []);
  assert.deepEqual(referenceIds(removed), []);
  assert.equal(removed.some((part) => part.type === "reference"), false);
  const assets = referenceIds(removed).map((id) => ({
    id,
    name: docx.name,
    type: docx.type!,
    size: docx.size,
    fingerprint: docx.fingerprint,
  }));
  const request = turnRequest(
    {
      conversationId: "conversation",
      messages: [],
      draft: "摘出第二场老林的对白",
      draftContent: removed,
      assets,
      thinking: "auto",
      modelSelections: {},
      skills: [],
    },
    { id: "turn", editing: null },
  );
  assert.deepEqual(request.assets, []);
  assert.deepEqual(
    request.content?.filter((part) => part.type === "reference") ?? [],
    [],
  );
  const kept = referenceInsertion(
    removed,
    { start: 0, end: 0 },
    [docx],
    [],
    CHAT_REFERENCE_RULES,
  );
  assert.deepEqual(referenceIds(kept.content), ["docx-asset"]);
  assert.equal(referencePart(docx).type, "reference");
});

test("agent DOCX read error codes show concrete Chinese and English guidance", () => {
  setActiveLocale("zh-CN");
  assert.match(
    assistantToolText("Cannot parse this file.", undefined, "docx_invalid"),
    /无法解析此 DOCX 文件.*另存为未加密的副本后重试/,
  );
  assert.match(
    assistantToolText("The DOCX file or its internal XML exceeds the read limit.", undefined, "docx_size_limit"),
    /8 MiB.*拆分/,
  );
  setActiveLocale("en-US");
  assert.match(
    assistantToolText("无法解析此文件。", undefined, "docx_invalid"),
    /Cannot parse this DOCX file.*unencrypted copy/,
  );
  assert.match(
    assistantToolText("文档正文超过 65,536 字节。", undefined, "docx_text_limit"),
    /64 KiB.*Split the script by scene/,
  );
  assert.match(
    assistantToolText("未找到可读的正文段落。", undefined, "docx_empty"),
    /No readable body paragraphs.*Convert text/,
  );
  setActiveLocale("zh-CN");
});
