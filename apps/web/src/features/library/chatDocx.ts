import { tNow } from "../../i18n/messages.ts";
import { crc32 } from "./zipArchive.ts";

export const DOCX_MAX_BYTES = 8 * 1024 * 1024;
export const DOCX_TEXT_MAX_BYTES = 65536;
const CONTENT_TYPES_MAX_BYTES = 256 * 1024;
const DOCUMENT_XML_MAX_BYTES = 4 * 1024 * 1024;
const DOCX_MAIN =
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml";
const WORD_NS =
  "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const TYPES_NS =
  "http://schemas.openxmlformats.org/package/2006/content-types";

export function isDocxName(name: string): boolean {
  return /\.docx$/i.test(name);
}

type XmlToken =
  | { type: "text"; value: string }
  | {
      type: "open";
      name: string;
      attrs: Record<string, string>;
      selfClosing: boolean;
    }
  | { type: "close"; name: string };

type XmlEvent =
  | {
      type: "open";
      name: string;
      local: string;
      ns: string;
      attrs: Record<string, string>;
      selfClosing: boolean;
    }
  | { type: "close"; name: string; local: string; ns: string }
  | {
      type: "text";
      value: string;
      parent: { local: string; ns: string } | null;
    };

const XML_ENTITIES: Record<string, string> = {
  lt: "<",
  gt: ">",
  amp: "&",
  quot: '"',
  apos: "'",
};

function decodeEntities(value: string): string {
  return value.replace(
    /&(#x[0-9a-fA-F]+|#\d+|[A-Za-z][\w.-]*);/g,
    (_, entity: string) => {
      if (entity[0] === "#") {
        const code =
          entity[1]?.toLowerCase() === "x"
            ? Number.parseInt(entity.slice(2), 16)
            : Number.parseInt(entity.slice(1), 10);
        if (!Number.isFinite(code) || code <= 0 || code > 0x10ffff)
          throw new Error("Invalid XML character reference");
        return String.fromCodePoint(code);
      }
      const named = XML_ENTITIES[entity];
      if (named === undefined) throw new Error("Unsupported XML entity");
      return named;
    },
  );
}

function parseAttributes(source: string): Record<string, string> {
  const attrs: Record<string, string> = {};
  let rest = source;
  const pattern =
    /^\s*([A-Za-z_][\w.:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')/;
  while (rest.trim()) {
    const match = pattern.exec(rest);
    if (!match) throw new Error("Invalid XML attribute");
    attrs[match[1]!] = decodeEntities(match[2] ?? match[3] ?? "");
    rest = rest.slice(match[0].length);
  }
  return attrs;
}

function* xmlTokens(xml: string): Generator<XmlToken> {
  let index = 0;
  while (index < xml.length) {
    const open = xml.indexOf("<", index);
    if (open < 0) {
      if (index < xml.length)
        yield { type: "text", value: decodeEntities(xml.slice(index)) };
      return;
    }
    if (open > index)
      yield { type: "text", value: decodeEntities(xml.slice(index, open)) };
    if (xml.startsWith("<!--", open)) {
      const end = xml.indexOf("-->", open + 4);
      if (end < 0) throw new Error("Unterminated XML comment");
      index = end + 3;
      continue;
    }
    if (xml.startsWith("<![CDATA[", open)) {
      const end = xml.indexOf("]]>", open + 9);
      if (end < 0) throw new Error("Unterminated XML CDATA");
      yield { type: "text", value: xml.slice(open + 9, end) };
      index = end + 3;
      continue;
    }
    if (xml.startsWith("<?", open)) {
      const end = xml.indexOf("?>", open + 2);
      if (end < 0) throw new Error("Unterminated XML processing instruction");
      index = end + 2;
      continue;
    }
    if (xml.startsWith("<!", open)) throw new Error("Unsupported XML declaration");
    let end = open + 1;
    let quote = "";
    for (; end < xml.length; end++) {
      const char = xml[end]!;
      if (quote) {
        if (char === quote) quote = "";
      } else if (char === '"' || char === "'") {
        quote = char;
      } else if (char === ">") {
        break;
      }
    }
    if (end >= xml.length) throw new Error("Unterminated XML tag");
    const raw = xml.slice(open + 1, end).trim();
    index = end + 1;
    if (!raw) throw new Error("Empty XML tag");
    if (raw.startsWith("/")) {
      const name = raw.slice(1).trim();
      if (!/^[A-Za-z_][\w.:-]*$/.test(name))
        throw new Error("Invalid XML closing tag");
      yield { type: "close", name };
      continue;
    }
    const selfClosing = raw.endsWith("/");
    const body = selfClosing ? raw.slice(0, -1).trim() : raw;
    const match = /^([A-Za-z_][\w.:-]*)([\s\S]*)$/.exec(body);
    if (!match) throw new Error("Invalid XML opening tag");
    yield {
      type: "open",
      name: match[1]!,
      attrs: parseAttributes(match[2]!),
      selfClosing,
    };
  }
}

function splitName(name: string) {
  const colon = name.indexOf(":");
  return colon < 0
    ? { prefix: "", local: name }
    : { prefix: name.slice(0, colon), local: name.slice(colon + 1) };
}

function* xmlEvents(xml: string): Generator<XmlEvent> {
  interface Frame {
    name: string;
    local: string;
    ns: string;
    scope: Record<string, string>;
  }
  const stack: Frame[] = [];
  let scope: Record<string, string> = {};
  for (const token of xmlTokens(xml)) {
    if (token.type === "text") {
      const parent = stack.at(-1);
      yield {
        type: "text",
        value: token.value,
        parent: parent ? { local: parent.local, ns: parent.ns } : null,
      };
      continue;
    }
    if (token.type === "open") {
      const nextScope = { ...scope };
      for (const [key, value] of Object.entries(token.attrs)) {
        if (key === "xmlns") nextScope[""] = value;
        else if (key.startsWith("xmlns:")) nextScope[key.slice(6)] = value;
      }
      const parts = splitName(token.name);
      const ns = nextScope[parts.prefix] ?? "";
      yield {
        type: "open",
        name: token.name,
        local: parts.local,
        ns,
        attrs: token.attrs,
        selfClosing: token.selfClosing,
      };
      if (!token.selfClosing) {
        stack.push({ ...parts, name: token.name, ns, scope: nextScope });
        scope = nextScope;
      }
      continue;
    }
    const frame = stack.pop();
    if (!frame || frame.name !== token.name)
      throw new Error("Mismatched XML tag");
    yield { type: "close", name: frame.name, local: frame.local, ns: frame.ns };
    scope = stack.at(-1)?.scope ?? {};
  }
  if (stack.length) throw new Error("Unclosed XML element");
}

function decodeXml(bytes: Uint8Array): string {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    throw new Error("Invalid UTF-8 XML");
  }
}

function hasMainDocumentType(xml: string): boolean {
  let root: Extract<XmlEvent, { type: "open" }> | null = null;
  let found = false;
  for (const event of xmlEvents(xml)) {
    if (event.type !== "open") continue;
    if (!root) {
      root = event;
      if (event.ns !== TYPES_NS || event.local !== "Types") return false;
    }
    if (
      event.ns === TYPES_NS &&
      event.local === "Override" &&
      event.attrs.PartName === "/word/document.xml" &&
      event.attrs.ContentType === DOCX_MAIN
    )
      found = true;
  }
  return Boolean(root) && found;
}

function documentText(xml: string): { valid: boolean; text: string } {
  let rootValid = false;
  let bodySeen = false;
  let paragraph: string | null = null;
  const paragraphs: string[] = [];
  const stack: { local: string; ns: string }[] = [];

  const inRun = () => {
    const run = stack.at(-1);
    if (!run || run.ns !== WORD_NS || run.local !== "r") return false;
    const direct = stack.at(-2);
    if (direct?.ns === WORD_NS && direct.local === "p") return true;
    if (direct?.ns === WORD_NS && direct.local === "hyperlink") {
      const owner = stack.at(-3);
      return owner?.ns === WORD_NS && owner.local === "p";
    }
    return false;
  };

  for (const event of xmlEvents(xml)) {
    if (event.type === "open") {
      if (!rootValid) {
        if (event.ns !== WORD_NS || event.local !== "document")
          return { valid: false, text: "" };
        rootValid = true;
      } else if (stack.length === 0) {
        return { valid: false, text: "" };
      }
      if (
        event.ns === WORD_NS &&
        event.local === "body" &&
        stack.length === 1 &&
        stack[0]?.ns === WORD_NS &&
        stack[0]?.local === "document"
      )
        bodySeen = true;
      if (
        event.ns === WORD_NS &&
        event.local === "p" &&
        bodySeen &&
        stack.length === 2 &&
        stack[0]?.ns === WORD_NS &&
        stack[0]?.local === "document" &&
        stack[1]?.ns === WORD_NS &&
        stack[1]?.local === "body"
      ) {
        paragraph = "";
        if (event.selfClosing) {
          paragraphs.push(paragraph);
          paragraph = null;
        }
      }
      if (
        paragraph !== null &&
        event.ns === WORD_NS &&
        (event.local === "br" || event.local === "cr" || event.local === "tab") &&
        inRun()
      )
        paragraph += event.local === "tab" ? "\t" : "\n";
      if (!event.selfClosing) stack.push({ local: event.local, ns: event.ns });
      continue;
    }
    if (event.type === "close") {
      if (
        paragraph !== null &&
        event.ns === WORD_NS &&
        event.local === "p" &&
        stack.length === 3
      ) {
        paragraphs.push(paragraph);
        paragraph = null;
      }
      stack.pop();
      continue;
    }
    if (paragraph !== null && stack.length >= 5) {
      const tag = stack.at(-1)!;
      const run = stack.at(-2)!;
      if (
        tag.ns === WORD_NS &&
        tag.local === "t" &&
        run.ns === WORD_NS &&
        run.local === "r" &&
        inRunAt(stack)
      )
        paragraph += event.value;
    }
  }
  return { valid: rootValid && bodySeen, text: paragraphs.join("\n") };
}

function inRunAt(stack: { local: string; ns: string }[]): boolean {
  const run = stack.at(-2);
  if (!run || run.ns !== WORD_NS || run.local !== "r") return false;
  const direct = stack.at(-3);
  if (direct?.ns === WORD_NS && direct.local === "p") return true;
  if (direct?.ns === WORD_NS && direct.local === "hyperlink") {
    const owner = stack.at(-4);
    return owner?.ns === WORD_NS && owner.local === "p";
  }
  return false;
}

class DocxSizeError extends Error {}

function invalidDocx(): Error {
  return new Error(tNow("errors.upload.docxInvalid"));
}

function docxSizeError(): Error {
  return new DocxSizeError(tNow("errors.upload.docxSize"));
}

interface CentralEntry {
  flags: number;
  method: number;
  checksum: number;
  compressedSize: number;
  plainSize: number;
  localOffset: number;
}

const END_SIGNATURE = 0x06054b50;
const CENTRAL_SIGNATURE = 0x02014b50;
const LOCAL_SIGNATURE = 0x04034b50;
const MAX_ENTRY_BYTES = 0xffffffff;

function centralDirectory(bytes: Uint8Array): Map<string, CentralEntry> {
  if (bytes.length < 22) throw invalidDocx();
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let end = -1;
  for (
    let index = bytes.length - 22;
    index >= Math.max(0, bytes.length - 65557);
    index--
  )
    if (view.getUint32(index, true) === END_SIGNATURE) {
      end = index;
      break;
    }
  if (end < 0) throw invalidDocx();
  if (view.getUint16(end + 4, true) || view.getUint16(end + 6, true))
    throw invalidDocx();
  const count = view.getUint16(end + 10, true);
  const size = view.getUint32(end + 12, true);
  const start = view.getUint32(end + 16, true);
  if (start + size > bytes.length) throw invalidDocx();
  const entries = new Map<string, CentralEntry>();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let offset = start;
  for (let index = 0; index < count; index++) {
    if (
      offset + 46 > bytes.length ||
      view.getUint32(offset, true) !== CENTRAL_SIGNATURE
    )
      throw invalidDocx();
    const flags = view.getUint16(offset + 8, true);
    const method = view.getUint16(offset + 10, true);
    const checksum = view.getUint32(offset + 16, true);
    const compressedSize = view.getUint32(offset + 20, true);
    const plainSize = view.getUint32(offset + 24, true);
    const nameLength = view.getUint16(offset + 28, true);
    const extraLength = view.getUint16(offset + 30, true);
    const commentLength = view.getUint16(offset + 32, true);
    const localOffset = view.getUint32(offset + 42, true);
    if (
      offset + 46 + nameLength + extraLength + commentLength > bytes.length
    )
      throw invalidDocx();
    if (
      compressedSize === MAX_ENTRY_BYTES ||
      plainSize === MAX_ENTRY_BYTES
    )
      throw invalidDocx();
    let name: string;
    try {
      name = decoder.decode(
        bytes.subarray(offset + 46, offset + 46 + nameLength),
      );
    } catch {
      throw invalidDocx();
    }
    if (entries.has(name)) throw invalidDocx();
    entries.set(name, {
      flags,
      method,
      checksum,
      compressedSize,
      plainSize,
      localOffset,
    });
    offset += 46 + nameLength + extraLength + commentLength;
  }
  if (offset > start + size) throw invalidDocx();
  return entries;
}

async function inflateLimited(
  raw: Uint8Array,
  limit: number,
): Promise<Uint8Array> {
  if (typeof DecompressionStream === "undefined") throw invalidDocx();
  const reader = new Blob([raw as BlobPart])
    .stream()
    .pipeThrough(new DecompressionStream("deflate-raw"))
    .getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > limit) throw docxSizeError();
      chunks.push(value);
    }
  } catch (error) {
    if (error instanceof DocxSizeError) throw error;
    throw invalidDocx();
  } finally {
    reader.releaseLock();
  }
  const result = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return result;
}

async function readEntry(
  bytes: Uint8Array,
  entry: CentralEntry,
  limit: number,
): Promise<Uint8Array> {
  if (entry.plainSize > limit) throw docxSizeError();
  if (entry.flags & 0x0001) throw invalidDocx();
  if (entry.method !== 0 && entry.method !== 8) throw invalidDocx();
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const local = entry.localOffset;
  if (
    local + 30 > bytes.length ||
    view.getUint32(local, true) !== LOCAL_SIGNATURE
  )
    throw invalidDocx();
  const start =
    local +
    30 +
    view.getUint16(local + 26, true) +
    view.getUint16(local + 28, true);
  if (start + entry.compressedSize > bytes.length) throw invalidDocx();
  const raw = bytes.subarray(start, start + entry.compressedSize);
  const data =
    entry.method === 0 ? raw : await inflateLimited(raw, limit);
  if (data.byteLength !== entry.plainSize || crc32(data) !== entry.checksum)
    throw invalidDocx();
  return data;
}

export async function assertChatDocx(
  file: Pick<File, "name" | "size" | "arrayBuffer">,
  signal?: AbortSignal,
): Promise<void> {
  if (file.size > DOCX_MAX_BYTES) throw docxSizeError();
  signal?.throwIfAborted();
  let bytes: Uint8Array;
  try {
    bytes = new Uint8Array(await file.arrayBuffer());
  } catch {
    throw invalidDocx();
  }
  signal?.throwIfAborted();
  const entries = centralDirectory(bytes);
  const typesEntry = entries.get("[Content_Types].xml");
  const documentEntry = entries.get("word/document.xml");
  if (!typesEntry || !documentEntry) throw invalidDocx();
  const types = await readEntry(bytes, typesEntry, CONTENT_TYPES_MAX_BYTES);
  const document = await readEntry(bytes, documentEntry, DOCUMENT_XML_MAX_BYTES);
  signal?.throwIfAborted();
  let text: string;
  try {
    if (!hasMainDocumentType(decodeXml(types))) throw invalidDocx();
    const parsed = documentText(decodeXml(document));
    if (!parsed.valid) throw invalidDocx();
    text = parsed.text;
  } catch {
    throw invalidDocx();
  }
  if (!text.trim()) throw new Error(tNow("errors.upload.docxEmpty"));
  if (new TextEncoder().encode(text).length > DOCX_TEXT_MAX_BYTES)
    throw new Error(tNow("errors.upload.docxTextLimit"));
}
