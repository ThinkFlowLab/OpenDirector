import {
  ApiError,
  headers as apiHeaders,
  json,
  request,
  responseError,
  sessionReady,
} from "../../backend/api.ts";
import { assetReference, creationPath } from "../../backend/creationClient.ts";
import type { Asset } from "../../contracts/generated.ts";
import { tNow } from "../../i18n/messages.ts";
import * as enDrama from "../../i18n/messages/en-US/drama.ts";
import * as enScreenplay from "../../i18n/messages/en-US/screenplay.ts";
import * as zhDrama from "../../i18n/messages/zh-CN/drama.ts";
import * as zhScreenplay from "../../i18n/messages/zh-CN/screenplay.ts";
import { isSoundSource, parseScreenplay } from "../canvas/screenplay.ts";
import { readZip } from "../library/zipArchive.ts";
import {
  DEFAULT_DRAMA_ASPECT_RATIO,
  DEFAULT_DRAMA_STYLE_PRESET,
  DEFAULT_SHOT_DURATION_MS,
  estimateDialogueDurationMs,
  estimateDialogueSeconds,
  recommendedShotDurationMs,
  storyboardMaxClipMs,
} from "./dramaPresets.ts";
import type {
  DramaAssetKind,
  DramaAssetReference,
  DramaAssetSpec,
  DramaBindModelsRequest,
  DramaBindModelsResponse,
  DramaDraftStreamEvent,
  DramaExpandShotsRequest,
  DramaExpandShotsResponse,
  DramaLocalWorkingDraft,
  DramaPendingPlaceOperation,
  DramaPipelinePlanResult,
  DramaRebreakSegmentRequest,
  DramaRebreakSegmentResponse,
  DramaScene,
  DramaScriptAttachment,
  DramaShot,
  DramaShotSource,
  DramaStoryboard,
  DramaStoryboardDiffRequest,
  DramaStoryboardDiffResponse,
  DramaStoryboardDraftRequest,
  DramaStoryboardDraftResponse,
  DramaStoryboardPlaceRequest,
  DramaStoryboardPlaceResponse,
  DramaStoryboardPreviewRequest,
  DramaStoryboardPreviewResponse,
  DramaStoryboardSyncTimelineRequest,
  DramaStoryboardSyncTimelineResponse,
  DramaStyleSpec,
  DramaTimingWarning,
  DramaUnpackClipRequest,
  DramaUnpackClipResponse,
  DramaVoiceSelection,
} from "./dramaTypes.ts";

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isValidUuid(value: string | null | undefined): value is string {
  return Boolean(value && UUID_RE.test(value.trim()));
}

export function dramaStoryboardPaths(projectId: string) {
  const base = `${creationPath(encodeURIComponent(projectId))}/storyboard`;
  return {
    draft: `${base}/draft`,
    draftStream: `${base}/draft/stream`,
    preview: `${base}/preview`,
    place: `${base}/place`,
    diff: `${base}/diff`,
    syncTimeline: `${base}/sync-timeline`,
    rebreakSegment: `${base}/rebreak-segment`,
    expandShots: `${base}/expand-shots`,
    unpackClip: `${base}/unpack-clip`,
    bindModels: `${base}/bind-models`,
    renderCut: `${base}/render-cut`,
  } as const;
}

export function formatDramaTimecodeMmSs(durationMs: number): string {
  const totalSeconds = Math.max(0, Math.round((durationMs || 0) / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export function computeCompileClipDurationMs(
  editDurationMs: number,
  minClipMs = 4000,
  maxClipMs = 15000,
): number {
  const rounded = Math.ceil(editDurationMs / 1000) * 1000;
  return Math.min(maxClipMs, Math.max(minClipMs, rounded));
}

export function withDerivedDramaTimecodes(
  storyboard: DramaStoryboard,
): DramaStoryboard {
  const l1 = storyboard.l1Constitution;
  const minMs = storyboard.style?.minClipDurationMs ?? (l1?.minClipDurationSec ?? 4) * 1000;
  const maxMs = storyboardMaxClipMs(storyboard);
  const epId = storyboard.episodeId?.trim() || "1";
  let runningMs = 0;
  const scenes = storyboard.scenes.map((scene, scIdx) => {
    const scId = scene.sceneId?.trim() || `${epId}-${scIdx + 1}`;
    const shots = scene.shots.map((shot) => {
      const dur = Math.max(500, Math.round(shot.durationMs || 4000));
      const startTimecode = formatDramaTimecodeMmSs(runningMs);
      const compileClipDurationMs = computeCompileClipDurationMs(
        dur,
        minMs,
        maxMs,
      );
      runningMs += dur;
      return {
        ...shot,
        durationMs: dur,
        sceneId: shot.sceneId?.trim() || scId,
        startTimecode,
        compileClipDurationMs,
      };
    });
    return {
      ...scene,
      sceneId: scene.sceneId ?? scId,
      shots,
    };
  });
  return {
    ...storyboard,
    scenes,
  };
}

export function nextPatchShotNumber(
  existingNumbers: readonly string[],
  anchorShotNumber: string | null | undefined,
  sceneId: string,
): string {
  const used = new Set(existingNumbers.map((s) => s.trim()));
  const baseRaw = (anchorShotNumber ?? "").trim();
  const base = baseRaw
    ? baseRaw.replace(/[a-z]+$/i, "")
    : `${sceneId || "1-1"}-01`;
  const alphabet = "abcdefghijklmnopqrstuvwxyz";
  for (let i = 0; i < alphabet.length; i++) {
    const cand = `${base}${alphabet[i]}`;
    if (!used.has(cand)) return cand;
  }
  let idx = 1;
  while (used.has(`${base}z${idx}`)) idx += 1;
  return `${base}z${idx}`;
}

export type ScriptFileErrorCode =
  | "legacy_doc"
  | "legacy_xls"
  | "unsupported_format"
  | "empty_file";

export class ScriptFileFormatError extends Error {
  readonly code: ScriptFileErrorCode;
  readonly fileName: string;

  constructor(code: ScriptFileErrorCode, fileName: string) {
    super(`${code}:${fileName}`);
    this.name = "ScriptFileFormatError";
    this.code = code;
    this.fileName = fileName;
  }
}

export type SupportedScriptFormat = DramaScriptAttachment["format"];

export function classifyScriptFileName(
  fileName: string,
):
  | { supported: true; format: SupportedScriptFormat }
  | {
      supported: false;
      code: "legacy_doc" | "legacy_xls" | "unsupported_format";
    } {
  const trimmed = fileName.trim();
  if (/\.doc$/i.test(trimmed)) {
    return { supported: false, code: "legacy_doc" };
  }
  if (/\.xls$/i.test(trimmed)) {
    return { supported: false, code: "legacy_xls" };
  }
  const match = /\.(txt|md|markdown|docx|xlsx|csv|tsv)$/i.exec(trimmed);
  if (!match) {
    return { supported: false, code: "unsupported_format" };
  }
  const ext = match[1]!.toLowerCase();
  return {
    supported: true,
    format: (ext === "markdown" ? "md" : ext) as SupportedScriptFormat,
  };
}

function decodeXmlEntities(raw: string): string {
  return raw
    .replace(/&#x([0-9a-f]+);/gi, (_, hex: string) =>
      String.fromCodePoint(Number.parseInt(hex, 16) || 32),
    )
    .replace(/&#(\d+);/g, (_, dec: string) =>
      String.fromCodePoint(Number.parseInt(dec, 10) || 32),
    )
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&");
}

function extractDocxXmlText(documentXml: string): string {
  const paragraphs: string[] = [];
  for (const pMatch of documentXml.matchAll(/<w:p\b[^>]*>([\s\S]*?)<\/w:p>/g)) {
    const inner = pMatch[1] ?? "";
    const parts: string[] = [];
    for (const token of inner.matchAll(
      /<w:t\b[^>]*>([\s\S]*?)<\/w:t>|<w:(tab|br|cr)\b[^>]*\/>/g,
    )) {
      if (token[2] === "tab") parts.push("\t");
      else if (token[2] === "br" || token[2] === "cr") parts.push("\n");
      else if (token[1] !== undefined) parts.push(decodeXmlEntities(token[1]));
    }
    const line = parts.join("").trimEnd();
    if (line.trim()) paragraphs.push(line);
  }
  return paragraphs.join("\n");
}

function parseSharedStringsXml(xml: string): string[] {
  const strings: string[] = [];
  for (const si of xml.matchAll(/<si\b[^>]*>([\s\S]*?)<\/si>/g)) {
    const chunks: string[] = [];
    for (const t of (si[1] ?? "").matchAll(/<t\b[^>]*>([\s\S]*?)<\/t>/g)) {
      chunks.push(decodeXmlEntities(t[1] ?? ""));
    }
    strings.push(chunks.join(""));
  }
  return strings;
}

function columnLettersToIndex(cellRef: string): number {
  const letters = /^[A-Z]+/i.exec(cellRef)?.[0]?.toUpperCase() ?? "";
  let index = 0;
  for (let i = 0; i < letters.length; i++) {
    index = index * 26 + (letters.charCodeAt(i) - 64);
  }
  return Math.max(0, index - 1);
}

function extractXlsxXmlText(files: Map<string, Uint8Array>): string {
  const decoder = new TextDecoder();
  const sharedBytes = files.get("xl/sharedStrings.xml");
  const shared = sharedBytes
    ? parseSharedStringsXml(decoder.decode(sharedBytes))
    : [];
  const sheetPaths = [...files.keys()]
    .filter((path) => /^xl\/worksheets\/sheet\d+\.xml$/i.test(path))
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));

  const lines: string[] = [];
  for (const path of sheetPaths) {
    const xml = decoder.decode(files.get(path)!);
    for (const rowMatch of xml.matchAll(/<row\b[^>]*>([\s\S]*?)<\/row>/g)) {
      const cells: string[] = [];
      for (const cellMatch of (rowMatch[1] ?? "").matchAll(
        /<c\b([^>]*)>([\s\S]*?)<\/c>/g,
      )) {
        const attrs = cellMatch[1] ?? "";
        const body = cellMatch[2] ?? "";
        const ref = /\br="([A-Z]+\d+)"/i.exec(attrs)?.[1];
        const type = /\bt="([^"]+)"/.exec(attrs)?.[1] ?? "";
        let value = "";
        if (type === "inlineStr") {
          const inlineParts: string[] = [];
          for (const t of body.matchAll(/<t\b[^>]*>([\s\S]*?)<\/t>/g)) {
            inlineParts.push(decodeXmlEntities(t[1] ?? ""));
          }
          value = inlineParts.join("");
        } else {
          const rawV = /<v\b[^>]*>([\s\S]*?)<\/v>/.exec(body)?.[1] ?? "";
          if (type === "s") {
            const idx = Number.parseInt(rawV, 10);
            value = Number.isFinite(idx) ? (shared[idx] ?? "") : "";
          } else {
            value = decodeXmlEntities(rawV);
          }
        }
        const cleaned = value.replace(/\r?\n/g, " ").trim();
        const colIndex = ref ? columnLettersToIndex(ref) : cells.length;
        while (cells.length < colIndex) cells.push("");
        cells[colIndex] = cleaned;
      }
      if (cells.some((cell) => cell.length > 0)) {
        lines.push(
          cells
            .map((cell) =>
              cell.includes(",") || cell.includes('"')
                ? `"${cell.replace(/"/g, '""')}"`
                : cell,
            )
            .join(","),
        );
      }
    }
  }
  return lines.join("\n");
}

export async function extractScriptFileText(
  file: File,
  options: { allowBackendOnlyBinary?: boolean } = {},
): Promise<{ format: SupportedScriptFormat; text: string }> {
  const classification = classifyScriptFileName(file.name);
  if (!classification.supported) {
    throw new ScriptFileFormatError(classification.code, file.name);
  }
  const { format } = classification;
  if (
    format === "txt" ||
    format === "md" ||
    format === "csv" ||
    format === "tsv"
  ) {
    const text = (await file.text()).replace(/^\uFEFF/, "").trim();
    if (!text) throw new ScriptFileFormatError("empty_file", file.name);
    return { format, text };
  }
  try {
    const entries = await readZip(file);
    if (format === "docx") {
      const docBytes = entries.get("word/document.xml");
      const text = docBytes
        ? extractDocxXmlText(new TextDecoder().decode(docBytes)).trim()
        : "";
      if (!text && !options.allowBackendOnlyBinary) {
        throw new ScriptFileFormatError("empty_file", file.name);
      }
      return { format, text };
    }
    const text = extractXlsxXmlText(entries).trim();
    if (!text && !options.allowBackendOnlyBinary) {
      throw new ScriptFileFormatError("empty_file", file.name);
    }
    return { format, text };
  } catch (error) {
    if (error instanceof ScriptFileFormatError) throw error;
    if (options.allowBackendOnlyBinary) {
      return { format, text: "" };
    }
    throw new ScriptFileFormatError("empty_file", file.name);
  }
}

export function stripCharacterAnnotations(raw: string): string {
  let cur = raw ?? "";
  let prev = "";
  while (cur !== prev) {
    prev = cur;
    cur = cur.replace(
      /[\uFF08(\u3010\[][^()\uFF08\uFF09\u3010\u3011[\]]*[\uFF09)\u3011\]]/gu,
      "",
    );
  }
  cur = cur
    .replace(/[\uFF08(\u3010\[][^()\uFF08\uFF09\u3010\u3011[\]]*$/gu, "")
    .replace(/^[^()\uFF08\uFF09\u3010\u3011[\]]*[\uFF09)\u3011\]]/gu, "");
  return cur.replace(/^[\s'"\u201C\u201D:\uFF1A]+|[\s'"\u201C\u201D:\uFF1A]+$/gu, "").trim();
}

export function isNonCharacterSpeakerLabel(raw: string): boolean {
  const cleaned = stripCharacterAnnotations(raw);
  if (!cleaned || cleaned.length > 32) return true;
  if (isSoundSource(cleaned)) return true;
  if (
    zhDrama.shotFramingLabels.test(cleaned) ||
    enDrama.shotFramingLabels.test(cleaned) ||
    zhDrama.nonCharacterSpeakerLabels.test(cleaned) ||
    enDrama.nonCharacterSpeakerLabels.test(cleaned)
  ) {
    return true;
  }
  return false;
}

function splitListValues(raw: string): string[] {
  const stripped = stripCharacterAnnotations(raw);
  return stripped
    .split(/[,;/|\uFF0C\u3001\uFF1B]+/)
    .map((item) => stripCharacterAnnotations(item))
    .filter(Boolean);
}

function normalizeNameKey(name: string): string {
  return stripCharacterAnnotations(name).toLocaleLowerCase();
}

function parseCsvRows(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let inQuotes = false;
  const normalized = text.replace(/\r\n?/g, "\n");
  for (let i = 0; i < normalized.length; i++) {
    const ch = normalized[i]!;
    if (inQuotes) {
      if (ch === '"') {
        if (normalized[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === "," || ch === "\t") {
      row.push(cell.trim());
      cell = "";
    } else if (ch === "\n") {
      row.push(cell.trim());
      if (row.some((c) => c.length > 0)) rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  row.push(cell.trim());
  if (row.some((c) => c.length > 0)) rows.push(row);
  return rows;
}

function extractLocationFromHeading(heading: string): string {
  const cleaned = heading
    .replace(/^#{1,6}\s*/, "")
    .replace(/[:\uFF1A·\-—–]+/g, " ")
    .trim();
  const parts = cleaned
    .split(/\s+/)
    .map((part) => part.trim())
    .filter(
      (part) =>
        part.length > 0 &&
        !zhDrama.sceneMetaTokens.test(part) &&
        !enDrama.sceneMetaTokens.test(part) &&
        !/^\d+(?:-\d+)?$/.test(part),
    );
  return parts.join(" ").trim();
}

interface AssetRegistry {
  list: DramaAssetSpec[];
  byKindAndName: Map<string, DramaAssetSpec>;
  counters: Record<DramaAssetKind, number>;
}

function createAssetRegistry(
  existing: readonly DramaAssetSpec[] = [],
): AssetRegistry {
  const list: DramaAssetSpec[] = [];
  const byKindAndName = new Map<string, DramaAssetSpec>();
  const counters: Record<DramaAssetKind, number> = {
    character: 0,
    scene: 0,
    prop: 0,
  };
  for (const item of existing) {
    const copy: DramaAssetSpec = { ...item };
    list.push(copy);
    if (copy.name.trim()) {
      byKindAndName.set(`${copy.kind}:${normalizeNameKey(copy.name)}`, copy);
    }
    const suffix = /_(\d+)/.exec(copy.key);
    if (suffix) {
      counters[copy.kind] = Math.max(
        counters[copy.kind],
        Number.parseInt(suffix[1]!, 10) || 0,
      );
    } else {
      counters[copy.kind] += 1;
    }
  }
  return { list, byKindAndName, counters };
}

function ensureAsset(
  registry: AssetRegistry,
  kind: DramaAssetKind,
  rawName: string,
  description = "",
): DramaAssetSpec | null {
  const name =
    kind === "character"
      ? stripCharacterAnnotations(rawName)
      : rawName.trim();
  if (!name) return null;
  if (kind === "character" && isNonCharacterSpeakerLabel(name)) {
    return null;
  }
  const mapKey = `${kind}:${normalizeNameKey(name)}`;
  let found = registry.byKindAndName.get(mapKey);
  if (!found && kind === "character") {
    const givenPrefix = name.split(/[\u00B7\u30FB]/u)[0]?.trim() ?? "";
    const hasDot = /[\u00B7\u30FB]/u.test(name);
    for (const candidate of registry.list) {
      if (candidate.kind !== "character") continue;
      const candHasDot = /[\u00B7\u30FB]/u.test(candidate.name);
      const candPrefix =
        candidate.name.split(/[\u00B7\u30FB]/u)[0]?.trim() ?? "";
      if (
        (!hasDot &&
          name.length >= 2 &&
          candHasDot &&
          candPrefix.toLocaleLowerCase() === name.toLocaleLowerCase()) ||
        (hasDot &&
          !candHasDot &&
          candidate.name.length >= 2 &&
          givenPrefix.toLocaleLowerCase() ===
            candidate.name.toLocaleLowerCase())
      ) {
        found = candidate;
        break;
      }
      const bareA = name.replace(/\u4EEC$/u, "");
      const bareB = candidate.name.replace(/\u4EEC$/u, "");
      if (
        bareA.length >= 2 &&
        bareB.length >= 2 &&
        (bareB.endsWith(bareA) || bareA.endsWith(bareB)) &&
        /^[\d\u4E00\u4E8C\u4E09\u56DB\u4E94\u516D\u4E03\u516B\u4E5D\u5341\u767E\u4E24\u51E0\u591A\u7FA4\u4F17]+/u.test(
          bareB.length > bareA.length ? bareB : bareA,
        )
      ) {
        found = candidate;
        break;
      }
    }
  }
  if (found) {
    if (!found.description && description.trim()) {
      found.description = description.trim();
    }
    registry.byKindAndName.set(mapKey, found);
    return found;
  }
  registry.counters[kind] += 1;
  const prefix =
    kind === "character" ? "char" : kind === "scene" ? "scene" : "prop";
  const created: DramaAssetSpec = {
    key: `${prefix}_${registry.counters[kind]}`,
    kind,
    name,
    description: description.trim(),
    existingSubjectItemId: null,
    existingAsset: null,
    preset: kind === "character" ? "three-view" : "none",
    defaultVoiceName: null,
  };
  registry.list.push(created);
  registry.byKindAndName.set(mapKey, created);
  return created;
}

const DIALOGUE_LINE_PATTERN =
  /^([^:\uFF1A(\uFF08)\uFF09\u3010\[<>#*\x60]{1,40}?)(\s*[\uFF08(][^()\uFF08\uFF09]{1,60}[\uFF09)])?\s*[:\uFF1A]\s*(.+)$/u;

const CJK_DETECT_RE = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/gu;
const LATIN_DETECT_RE = /[\p{Script=Latin}]+/gu;

export function inferCreationLocaleFromText(
  ...samples: Array<string | null | undefined>
): "zh-CN" | "en-US" {
  const joined = samples.filter(Boolean).join(" ");
  const cjk = joined.match(CJK_DETECT_RE)?.length ?? 0;
  const latin = joined.match(LATIN_DETECT_RE)?.length ?? 0;
  return cjk > 0 && cjk * 2 >= latin ? "zh-CN" : "en-US";
}

function formatCreationTemplate(
  tpl: string,
  params: Record<string, string | number>,
): string {
  return tpl.replace(/\{(\w+)\}/g, (_, k: string) =>
    String(params[k] ?? `{${k}}`),
  );
}

export function buildConsistentShotText(
  shot: Pick<
    DramaShot,
    "number" | "visualPrompt" | "dialogue" | "speakerKey" | "soundCue" | "text"
  >,
  assets: readonly DramaAssetSpec[],
  localeHint?: "zh-CN" | "en-US",
): string {
  const loc =
    localeHint ??
    inferCreationLocaleFromText(shot.visualPrompt, shot.dialogue, shot.text);
  const catalog = loc === "zh-CN" ? zhDrama.drama : enDrama.drama;
  const lines: string[] = [];
  const vis = shot.visualPrompt?.trim();
  if (vis) {
    lines.push(
      formatCreationTemplate(catalog["drama.template.visualPrefix"], {
        value: vis,
      }),
    );
  }
  const spoken = shot.dialogue?.trim();
  if (spoken) {
    const hasAttributedLines =
      spoken.includes("\n") &&
      spoken
        .split("\n")
        .filter((l) => l.trim())
        .every((l) => DIALOGUE_LINE_PATTERN.test(l.trim()));
    if (hasAttributedLines) {
      lines.push(spoken);
    } else {
      const speakerName = shot.speakerKey
        ? assets.find((a) => a.key === shot.speakerKey)?.name?.trim()
        : "";
      if (speakerName) {
        lines.push(
          `${speakerName}${catalog["drama.template.speakerSep"]}${spoken}`,
        );
      } else {
        lines.push(
          formatCreationTemplate(catalog["drama.template.dialoguePrefix"], {
            value: spoken,
          }),
        );
      }
    }
  }
  const sfx = shot.soundCue?.trim();
  if (sfx) {
    lines.push(
      formatCreationTemplate(catalog["drama.template.soundPrefix"], {
        value: sfx,
      }),
    );
  }
  if (lines.length > 0) return lines.join("\n");
  if (shot.dialogue === "") {
    return vis || shot.number || "01";
  }
  return shot.text?.trim() || shot.number || "01";
}

function tryBuildCsvStoryboard(
  scriptText: string,
  registry: AssetRegistry,
  defaultSourceAssetId: string,
  catalog: typeof zhDrama.drama | typeof enDrama.drama,
): DramaScene[] | null {
  const rows = parseCsvRows(scriptText);
  if (rows.length < 2 || rows[0]!.length < 2) return null;
  const header = rows[0]!;
  const matchCol = (key: keyof typeof zhDrama.csvHeaderKeywords) =>
    header.findIndex(
      (cell) =>
        zhDrama.csvHeaderKeywords[key].test(cell) ||
        enDrama.csvHeaderKeywords[key].test(cell),
    );

  const cols = {
    scene: matchCol("scene"),
    shot: matchCol("shot"),
    duration: matchCol("duration"),
    speaker: matchCol("speaker"),
    dialogue: matchCol("dialogue"),
    visual: matchCol("visual"),
    motion: matchCol("motion"),
    location: matchCol("location"),
    props: matchCol("props"),
    sound: matchCol("sound"),
  };
  const matchedCount = Object.values(cols).filter((idx) => idx >= 0).length;
  if (matchedCount < 2) return null;

  const sceneOrder: DramaScene[] = [];
  let globalShotCount = 0;

  for (let rowIndex = 1; rowIndex < rows.length; rowIndex++) {
    const row = rows[rowIndex]!;
    const get = (idx: number) => (idx >= 0 ? (row[idx] ?? "").trim() : "");
    const defaultScTitle = formatCreationTemplate(
      catalog["drama.template.defaultSceneTitle"],
      { index: Math.max(1, sceneOrder.length) },
    );
    const sceneTitle =
      get(cols.scene) || sceneOrder.at(-1)?.title || defaultScTitle;
    let scene = sceneOrder.at(-1);
    if (!scene || scene.title !== sceneTitle) {
      scene = { title: sceneTitle, shots: [] };
      sceneOrder.push(scene);
    }
    const locationName =
      get(cols.location) || extractLocationFromHeading(sceneTitle);
    const sceneAsset = locationName
      ? ensureAsset(
          registry,
          "scene",
          locationName,
          formatCreationTemplate(catalog["drama.template.sceneConsistency"], {
            name: locationName,
          }),
        )
      : null;

    const speakerRaw = get(cols.speaker);
    const dialogueRaw = get(cols.dialogue);
    const shotCharAssets: DramaAssetSpec[] = [];
    let speakerAsset: DramaAssetSpec | null = null;
    let dialogue: string | null = dialogueRaw || null;

    const speakerNames = splitListValues(speakerRaw).filter(
      (n) =>
        !isSoundSource(n) &&
        !zhDrama.shotFramingLabels.test(n) &&
        !enDrama.shotFramingLabels.test(n),
    );
    for (const spName of speakerNames) {
      const ca = ensureAsset(
        registry,
        "character",
        spName,
        formatCreationTemplate(catalog["drama.template.charConsistency"], {
          name: spName,
        }),
      );
      if (ca && !shotCharAssets.some((x) => x.key === ca.key)) {
        shotCharAssets.push(ca);
      }
    }
    if (speakerNames.length === 1) {
      speakerAsset = shotCharAssets[0] ?? null;
    } else if (speakerNames.length === 0 && dialogueRaw) {
      const dlgLines = dialogueRaw
        .split("\n")
        .map((l) => l.trim())
        .filter(Boolean);
      const parsedPairs: Array<{ asset: DramaAssetSpec; text: string }> = [];
      let allMatched = dlgLines.length > 0;
      for (const dln of dlgLines) {
        const m = DIALOGUE_LINE_PATTERN.exec(dln);
        const spCandidate = m?.[1]?.trim() ?? "";
        if (
          m &&
          spCandidate &&
          !isSoundSource(spCandidate) &&
          !zhDrama.shotFramingLabels.test(spCandidate) &&
          !enDrama.shotFramingLabels.test(spCandidate)
        ) {
          const ca = ensureAsset(
            registry,
            "character",
            spCandidate,
            formatCreationTemplate(catalog["drama.template.charConsistency"], {
              name: spCandidate,
            }),
          );
          if (ca) {
            if (!shotCharAssets.some((x) => x.key === ca.key)) {
              shotCharAssets.push(ca);
            }
            parsedPairs.push({ asset: ca, text: m[3]!.trim() });
          }
        } else {
          allMatched = false;
          break;
        }
      }
      if (allMatched && parsedPairs.length > 0) {
        const distinctKeys = [
          ...new Set(parsedPairs.map((p) => p.asset.key)),
        ];
        if (distinctKeys.length === 1) {
          speakerAsset = parsedPairs[0]!.asset;
          dialogue = parsedPairs.map((p) => p.text).join(" ");
        } else {
          speakerAsset = null;
          const sep = catalog["drama.template.speakerSep"];
          dialogue = parsedPairs
            .map((p) => `${p.asset.name}${sep}${p.text}`)
            .join("\n");
        }
      }
    }

    const propAssets = splitListValues(get(cols.props))
      .map((prop) =>
        ensureAsset(
          registry,
          "prop",
          prop,
          formatCreationTemplate(catalog["drama.template.propConsistency"], {
            name: prop,
          }),
        ),
      )
      .filter((item): item is DramaAssetSpec => item !== null);

    const visualPrompt = get(cols.visual) || null;
    const motionPrompt = get(cols.motion) || null;
    const soundCue = get(cols.sound) || null;

    const combinedHaystack = `${visualPrompt ?? ""} ${dialogue ?? ""}`;
    for (const knownProp of registry.list.filter((a) => a.kind === "prop")) {
      if (
        knownProp.name &&
        combinedHaystack.includes(knownProp.name) &&
        !propAssets.some((p) => p.key === knownProp.key)
      ) {
        propAssets.push(knownProp);
      }
    }

    const rawDuration = Number.parseFloat(get(cols.duration));
    const durationMs =
      Number.isFinite(rawDuration) && rawDuration > 0
        ? rawDuration > 120
          ? Math.round(rawDuration)
          : Math.round(rawDuration * 1000)
        : DEFAULT_SHOT_DURATION_MS;

    globalShotCount += 1;
    const shotIndex = scene.shots.length + 1;
    const sceneIndex = sceneOrder.length;
    const number = get(cols.shot) || `${sceneIndex}-${shotIndex}`;
    const shotDraft = {
      number,
      visualPrompt: visualPrompt ?? sceneTitle,
      dialogue,
      speakerKey: speakerAsset?.key ?? null,
      soundCue,
      text: "",
    };
    const textSummary = buildConsistentShotText(shotDraft, registry.list);

    const sources: DramaShotSource[] = [
      {
        assetId: defaultSourceAssetId,
        locator: `L${rowIndex + 1}`,
      },
    ];

    scene.shots.push({
      number,
      shotKey: `s${String(sceneIndex).padStart(2, "0")}_sh${String(globalShotCount).padStart(3, "0")}`,
      durationMs,
      text: textSummary,
      sources,
      characterKeys: shotCharAssets.map((c) => c.key),
      sceneKey: sceneAsset?.key ?? null,
      propKeys: propAssets.map((p) => p.key),
      visualPrompt: visualPrompt ?? textSummary,
      motionPrompt,
      speakerKey: speakerAsset?.key ?? null,
      dialogue,
      soundCue,
    });
  }

  return sceneOrder.filter((scene) => scene.shots.length > 0);
}

interface ParsedRawScene {
  heading: string;
  lines: string[];
}

function splitScriptIntoScenes(scriptText: string): ParsedRawScene[] {
  const normalized = scriptText.replace(/\r\n?/g, "\n").trim();
  if (!normalized) return [];

  const std = parseScreenplay(normalized);
  if (std.scenes.length > 0) {
    return std.scenes.map((scene) => ({
      heading: scene.heading,
      lines: normalized
        .slice(scene.start, scene.end)
        .split("\n")
        .slice(1),
    }));
  }

  const rawLines = normalized.split("\n");
  const scenes: ParsedRawScene[] = [];
  const orphanLines: string[] = [];

  for (const raw of rawLines) {
    const line = raw.trim();
    if (!line) continue;
    const headingMatch =
      zhScreenplay.sceneHeading.exec(line) ??
      enScreenplay.sceneHeading.exec(line) ??
      zhDrama.plainSceneHeading.exec(line) ??
      enDrama.plainSceneHeading.exec(line);
    if (headingMatch) {
      scenes.push({
        heading: line.replace(/^#{1,6}\s*/, "").trim(),
        lines: [],
      });
      continue;
    }
    const current = scenes.at(-1);
    if (current) current.lines.push(line);
    else orphanLines.push(line);
  }

  if (scenes.length === 0) {
    return [
      {
        heading: "Scene 1",
        lines: orphanLines,
      },
    ];
  }
  if (orphanLines.length > 0) {
    scenes[0]!.lines = [...orphanLines, ...scenes[0]!.lines];
  }
  return scenes;
}

export interface BuildLocalStoryboardInput {
  scriptText: string;
  title?: string;
  overview?: string;
  style?: DramaStyleSpec | null;
  existingAssets?: readonly DramaAssetSpec[];
  sourceAssetIds?: readonly string[];
  defaultTitle?: string;
}

export function buildLocalDramaStoryboard(
  input: BuildLocalStoryboardInput,
): DramaStoryboard {
  const registry = createAssetRegistry(input.existingAssets);
  const primarySourceId = input.sourceAssetIds?.[0] || "local-script";
  const text = input.scriptText.trim();
  const contentLocale = inferCreationLocaleFromText(input.title, text);
  const catalog = contentLocale === "zh-CN" ? zhDrama.drama : enDrama.drama;

  const derivedTitle =
    input.title?.trim() ||
    (() => {
      const firstTitleMatch = /^#\s+(.+)$/m.exec(text);
      return (
        firstTitleMatch?.[1]?.trim() ||
        input.defaultTitle ||
        catalog["drama.template.defaultDramaTitle"]
      );
    })();

  if (!text) {
    return {
      title: derivedTitle,
      overview: input.overview?.trim() || derivedTitle,
      scenes: [],
      style: input.style ?? null,
      assets: registry.list,
    };
  }

  const csvScenes = tryBuildCsvStoryboard(
    text,
    registry,
    primarySourceId,
    catalog,
  );
  if (csvScenes && csvScenes.length > 0) {
    const csvShotTotal = csvScenes.reduce((s, sc) => s + sc.shots.length, 0);
    const csvSec =
      Math.round(
        csvScenes.reduce(
          (s, sc) =>
            s + sc.shots.reduce((a, sh) => a + sh.durationMs, 0),
          0,
        ) / 100,
      ) / 10;
    const charCnt = registry.list.filter((a) => a.kind === "character").length;
    const scCnt = registry.list.filter((a) => a.kind === "scene").length;
    const prCnt = registry.list.filter((a) => a.kind === "prop").length;
    const csvOverview =
      input.overview?.trim() ||
      formatCreationTemplate(
        prCnt > 0
          ? catalog["drama.template.overviewWithProps"]
          : catalog["drama.template.overviewNoProps"],
        {
          scenes: csvScenes.length,
          shots: csvShotTotal,
          seconds: csvSec,
          chars: charCnt,
          sceneAssets: scCnt,
          props: prCnt,
        },
      );
    return {
      title: derivedTitle,
      overview: csvOverview,
      scenes: csvScenes,
      style: input.style ?? null,
      assets: registry.list,
    };
  }

  const rawScenes = splitScriptIntoScenes(text);
  const scenes: DramaScene[] = [];

  rawScenes.forEach((rawScene, sceneIdx) => {
    const sceneNumber = sceneIdx + 1;
    const locationName = extractLocationFromHeading(rawScene.heading);
    const sceneAsset = locationName
      ? ensureAsset(registry, "scene", locationName, rawScene.heading)
      : null;

    const sceneCastKeys = new Set<string>();
    const scenePropAssets: DramaAssetSpec[] = [];
    let activeSceneAsset = sceneAsset;

    interface BeatDraft {
      actions: string[];
      soundCues: string[];
      speakerAsset?: DramaAssetSpec | null;
      delivery?: string;
      dialogue?: string;
    }

    const beats: BeatDraft[] = [];
    let pendingActions: string[] = [];
    let pendingSounds: string[] = [];

    const flushPendingAsActionBeat = () => {
      if (!pendingActions.length && !pendingSounds.length) return;
      beats.push({
        actions: [...pendingActions],
        soundCues: [...pendingSounds],
      });
      pendingActions = [];
      pendingSounds = [];
    };

    for (const rawLine of rawScene.lines) {
      const line = rawLine.trim();
      if (!line || /^#\s+/.test(line)) continue;

      const castMatch =
        zhScreenplay.castLine.exec(line) ?? enScreenplay.castLine.exec(line);
      if (castMatch) {
        for (const name of splitListValues(castMatch[1] ?? "")) {
          if (isSoundSource(name)) continue;
          const charAsset = ensureAsset(registry, "character", name);
          if (charAsset) sceneCastKeys.add(charAsset.key);
        }
        continue;
      }

      const propMatch =
        zhDrama.propLine.exec(line) ?? enDrama.propLine.exec(line);
      if (propMatch) {
        for (const propName of splitListValues(propMatch[1] ?? "")) {
          const propAsset = ensureAsset(registry, "prop", propName);
          if (
            propAsset &&
            !scenePropAssets.some((item) => item.key === propAsset.key)
          ) {
            scenePropAssets.push(propAsset);
          }
        }
        continue;
      }

      const locMatch =
        zhDrama.locationLine.exec(line) ?? enDrama.locationLine.exec(line);
      if (locMatch && locMatch[1]?.trim()) {
        activeSceneAsset =
          ensureAsset(registry, "scene", locMatch[1].trim()) ??
          activeSceneAsset;
        continue;
      }

      if (/^[\u25B3\u25B2]/.test(line)) {
        const cleanAction = line.replace(/^[\u25B3\u25B2]\s*/, "").trim();
        if (cleanAction) {
          if (pendingActions.length >= 2) flushPendingAsActionBeat();
          pendingActions.push(cleanAction);
        }
        continue;
      }

      if (/^[\u3010\[]/.test(line)) {
        const cleanCue = line
          .replace(/^[\u3010\[]\s*/, "")
          .replace(/[\u3011\]]\s*$/, "")
          .trim();
        if (cleanCue) pendingSounds.push(cleanCue);
        continue;
      }

      const speechMatch = !/^https?:\/\//i.test(line)
        ? DIALOGUE_LINE_PATTERN.exec(line)
        : null;
      if (speechMatch) {
        const speakerName = speechMatch[1]!.trim();
        const delivery = (speechMatch[2] ?? "")
          .replace(/^[\s(\uFF08]+|[\s)\uFF09]+$/g, "")
          .trim();
        const spoken = speechMatch[3]!.trim();
        if (
          zhDrama.shotFramingLabels.test(speakerName) ||
          enDrama.shotFramingLabels.test(speakerName)
        ) {
          pendingActions.push(`${speakerName}: ${spoken}`);
          continue;
        }
        if (isSoundSource(speakerName)) {
          pendingSounds.push(`${speakerName}: ${spoken}`);
          continue;
        }
        const speakerAsset = ensureAsset(registry, "character", speakerName);
        if (speakerAsset) sceneCastKeys.add(speakerAsset.key);
        beats.push({
          actions: [...pendingActions],
          soundCues: [...pendingSounds],
          speakerAsset,
          delivery,
          dialogue: spoken,
        });
        pendingActions = [];
        pendingSounds = [];
        continue;
      }

      if (pendingActions.length >= 1) flushPendingAsActionBeat();
      pendingActions.push(line);
    }

    flushPendingAsActionBeat();

    const allCharacters = registry.list.filter((a) => a.kind === "character");
    const allProps = registry.list.filter((a) => a.kind === "prop");

    const shots: DramaShot[] = beats.map((beat, idx) => {
      const shotNumber = `${sceneNumber}-${idx + 1}`;
      const combinedSourceText = [
        ...beat.actions,
        beat.dialogue
          ? `${beat.speakerAsset?.name ?? ""}${beat.delivery ? ` (${beat.delivery})` : ""}: ${beat.dialogue}`
          : "",
        ...beat.soundCues,
      ]
        .filter(Boolean)
        .join(" ");

      const matchedChars = new Set<string>();
      if (beat.speakerAsset) matchedChars.add(beat.speakerAsset.key);
      for (const charAsset of allCharacters) {
        if (combinedSourceText.includes(charAsset.name)) {
          matchedChars.add(charAsset.key);
        }
      }
      if (matchedChars.size === 0 && sceneCastKeys.size > 0) {
        for (const key of sceneCastKeys) matchedChars.add(key);
      }

      const matchedProps = new Set<string>();
      for (const propAsset of allProps) {
        if (combinedSourceText.includes(propAsset.name)) {
          matchedProps.add(propAsset.key);
        }
      }
      if (
        matchedProps.size === 0 &&
        scenePropAssets.length === 1 &&
        idx === 0
      ) {
        matchedProps.add(scenePropAssets[0]!.key);
      }

      const visualParts = [
        activeSceneAsset?.name,
        beat.actions.join("; ") ||
          (beat.speakerAsset
            ? `${beat.speakerAsset.name}${beat.delivery ? `, ${beat.delivery}` : ""}`
            : rawScene.heading),
        input.style?.stylePrompt?.trim() || undefined,
      ].filter(Boolean);

      const motionPrompt =
        beat.actions[0] ||
        (beat.delivery
          ? `${beat.speakerAsset?.name ?? ""} (${beat.delivery})`.trim()
          : null);

      return {
        number: shotNumber,
        shotKey: `shot_${sceneNumber}_${idx + 1}`,
        durationMs: DEFAULT_SHOT_DURATION_MS,
        text: combinedSourceText || rawScene.heading,
        sources: [
          {
            assetId: primarySourceId,
            locator: `S${sceneNumber}L${idx + 1}`,
          },
        ],
        characterKeys: [...matchedChars],
        sceneKey: activeSceneAsset?.key ?? null,
        propKeys: [...matchedProps],
        visualPrompt: visualParts.join(", "),
        motionPrompt,
        speakerKey: beat.speakerAsset?.key ?? null,
        dialogue: beat.dialogue ?? null,
        soundCue: beat.soundCues.length ? beat.soundCues.join("; ") : null,
      };
    });

    if (shots.length > 0) {
      scenes.push({
        title: rawScene.heading,
        shots,
      });
    }
  });

  const totalShots = scenes.reduce((sum, s) => sum + s.shots.length, 0);
  const totalSec =
    Math.round(
      scenes.reduce(
        (sum, s) => sum + s.shots.reduce((a, sh) => a + sh.durationMs, 0),
        0,
      ) / 100,
    ) / 10;
  const charCount = registry.list.filter((a) => a.kind === "character").length;
  const sceneAssetCount = registry.list.filter((a) => a.kind === "scene").length;
  const propCount = registry.list.filter((a) => a.kind === "prop").length;
  const defaultOverview = formatCreationTemplate(
    propCount > 0
      ? catalog["drama.template.overviewWithProps"]
      : catalog["drama.template.overviewNoProps"],
    {
      scenes: scenes.length,
      shots: totalShots,
      seconds: totalSec,
      chars: charCount,
      sceneAssets: sceneAssetCount,
      props: propCount,
    },
  );
  return {
    title: derivedTitle,
    overview: input.overview?.trim() || defaultOverview,
    scenes,
    style: input.style ?? null,
    assets: registry.list,
  };
}

export function computeQuickDramaScriptStats(
  rawScript: string,
  fallbackTitle?: string,
): {
  scenes: number;
  characters: number;
  lines: number;
  seconds: number;
} | null {
  const trimmed = rawScript.trim();
  if (!trimmed) return null;
  const preview = buildLocalDramaStoryboard({
    scriptText: trimmed,
    title: fallbackTitle,
  });
  const chars = (preview.assets ?? []).filter((a) => a.kind === "character");
  let lines = 0;
  let totalSec = 0;
  for (const sc of preview.scenes) {
    for (const sh of sc.shots) {
      if (sh.dialogue) {
        lines += 1;
        totalSec += estimateDialogueSeconds(sh.dialogue);
      }
    }
  }
  return {
    scenes: preview.scenes.length,
    characters: chars.length,
    lines,
    seconds: Math.ceil(totalSec),
  };
}

export function computeLocalTimingWarnings(
  storyboard: DramaStoryboard,
): DramaTimingWarning[] {
  const warnings: DramaTimingWarning[] = [];
  let globalIdx = 0;
  storyboard.scenes.forEach((scene, scIdx) => {
    scene.shots.forEach((shot) => {
      globalIdx += 1;
      const dialogue = shot.dialogue?.trim();
      if (!dialogue) return;
      const estimatedMs = estimateDialogueDurationMs(dialogue);
      if (estimatedMs > shot.durationMs) {
        const recMs = Math.max(
          shot.durationMs + 500,
          recommendedShotDurationMs(shot),
        );
        warnings.push({
          shotIndex: globalIdx,
          sceneIndex: scIdx + 1,
          sceneTitle: scene.title,
          shotNumber: shot.number,
          shotKey: shot.shotKey || `shot_${globalIdx}`,
          speakerKey: shot.speakerKey ?? null,
          dialogue,
          durationMs: shot.durationMs,
          estimatedDurationMs: estimatedMs,
          recommendedDurationMs: recMs,
          overflowMs: estimatedMs - shot.durationMs,
        });
      }
    });
  });
  return warnings;
}

export function isOfflineFallbackError(
  error: unknown,
  options: { allowNetworkError?: boolean } = {},
): boolean {
  if (!(error instanceof ApiError)) return false;
  const allowNet = options.allowNetworkError ?? true;
  if (error.code === "network_error") return allowNet;
  if (error.status === 501) return true;
  if (error.status === 404 && error.code === "operation_rejected") return true;
  return false;
}

export function isUncertainWriteError(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.code === "network_error" ||
      error.status === 502 ||
      error.status === 503 ||
      error.status === 504)
  );
}

export function isPreviewExpiredError(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.code === "preview_expired" ||
      (error.status === 409 && error.code === "preview_expired"))
  );
}

export function sanitizeStyleForBackend(
  style: DramaStyleSpec | null | undefined,
): DramaStyleSpec {
  return {
    aspectRatio: style?.aspectRatio ?? DEFAULT_DRAMA_ASPECT_RATIO,
    stylePreset: (style?.stylePreset?.trim() || DEFAULT_DRAMA_STYLE_PRESET).slice(
      0,
      100,
    ),
    stylePrompt: (style?.stylePrompt ?? "").slice(0, 2000),
    imageModelConfigId: isValidUuid(style?.imageModelConfigId)
      ? style.imageModelConfigId.trim()
      : null,
    videoModelConfigId: isValidUuid(style?.videoModelConfigId)
      ? style.videoModelConfigId.trim()
      : null,
    speechModelConfigId: isValidUuid(style?.speechModelConfigId)
      ? style.speechModelConfigId.trim()
      : null,
    ...(style?.progressivePlacement ? { progressivePlacement: true } : {}),
    ...(style?.minClipDurationMs
      ? { minClipDurationMs: Math.round(style.minClipDurationMs) }
      : {}),
    ...(style?.maxClipDurationMs
      ? { maxClipDurationMs: Math.round(style.maxClipDurationMs) }
      : {}),
    ...(style?.maxReferenceImages != null
      ? { maxReferenceImages: Math.round(style.maxReferenceImages) }
      : {}),
    ...(style?.targetEpisodeDurationSec != null &&
    Number.isFinite(style.targetEpisodeDurationSec)
      ? {
          targetEpisodeDurationSec:
            style.targetEpisodeDurationSec <= 0
              ? 0
              : Math.max(
                  15,
                  Math.min(3600, Math.round(style.targetEpisodeDurationSec)),
                ),
        }
      : {}),
  };
}

export interface SanitizeStoryboardOptions {
  fallbackSourceAssetId?: string | null;
  projectAssets?: readonly Asset[];
}

export function sanitizeStoryboardForBackend(
  storyboard: DramaStoryboard,
  options: SanitizeStoryboardOptions = {},
): DramaStoryboard {
  const projectAssetMap = new Map(
    (options.projectAssets ?? []).map((asset) => [asset.id, asset]),
  );
  const fallbackSourceId = isValidUuid(options.fallbackSourceAssetId)
    ? options.fallbackSourceAssetId.trim()
    : null;
  const contentLocale = inferCreationLocaleFromText(
    storyboard.title,
    storyboard.overview,
    ...storyboard.scenes.slice(0, 2).map((s) => s.title),
    ...storyboard.scenes
      .slice(0, 2)
      .flatMap((s) => s.shots.slice(0, 2).map((sh) => sh.text)),
  );
  const catalog = contentLocale === "zh-CN" ? zhDrama.drama : enDrama.drama;

  const seenAssetKeys = new Set<string>();
  const normalizedAssets: DramaAssetSpec[] = [];
  for (const [idx, rawAsset] of (storyboard.assets ?? []).entries()) {
    const cleanKey = (rawAsset.key?.trim() || `asset_${idx + 1}`).slice(0, 100);
    if (seenAssetKeys.has(cleanKey)) continue;
    seenAssetKeys.add(cleanKey);

    const cleanName = (rawAsset.name?.trim() || cleanKey).slice(0, 255);
    let resolvedRef: DramaAssetReference | null = null;
    if (rawAsset.existingAsset && isValidUuid(rawAsset.existingAsset.assetId)) {
      const full = projectAssetMap.get(rawAsset.existingAsset.assetId);
      if (full && (full.kind === "image" || full.kind === "video")) {
        resolvedRef = assetReference(full);
      } else if (
        rawAsset.existingAsset.fingerprint &&
        rawAsset.existingAsset.revision &&
        rawAsset.existingAsset.kind
      ) {
        resolvedRef = {
          assetId: rawAsset.existingAsset.assetId,
          revision: rawAsset.existingAsset.revision,
          fingerprint: rawAsset.existingAsset.fingerprint,
          kind: rawAsset.existingAsset.kind,
        };
      }
    }

    let voiceSelection: DramaVoiceSelection | null = null;
    if (
      rawAsset.defaultVoiceSelection &&
      rawAsset.defaultVoiceSelection.connectionId &&
      rawAsset.defaultVoiceSelection.voiceId
    ) {
      voiceSelection = {
        connectionId: rawAsset.defaultVoiceSelection.connectionId,
        voiceId: rawAsset.defaultVoiceSelection.voiceId,
        name:
          rawAsset.defaultVoiceSelection.name ||
          rawAsset.defaultVoiceSelection.voiceId,
        source: rawAsset.defaultVoiceSelection.source,
        hasReferenceAudio: Boolean(
          rawAsset.defaultVoiceSelection.hasReferenceAudio,
        ),
        ...(rawAsset.defaultVoiceSelection.embeddingDim != null
          ? { embeddingDim: rawAsset.defaultVoiceSelection.embeddingDim }
          : {}),
        ...(rawAsset.defaultVoiceSelection.refText != null
          ? { refText: rawAsset.defaultVoiceSelection.refText }
          : {}),
      };
    }

    const effectiveVoiceName =
      voiceSelection?.voiceId ??
      (rawAsset.defaultVoiceName?.trim()
        ? rawAsset.defaultVoiceName.trim().slice(0, 200)
        : null);

    normalizedAssets.push({
      key: cleanKey,
      kind: rawAsset.kind,
      name: cleanName,
      description: (rawAsset.description ?? "").slice(0, 10000),
      existingSubjectItemId: isValidUuid(rawAsset.existingSubjectItemId)
        ? rawAsset.existingSubjectItemId.trim()
        : null,
      existingAsset: resolvedRef,
      preset:
        rawAsset.preset === "three-view" || rawAsset.preset === "four-view"
          ? rawAsset.preset
          : "none",
      defaultVoiceName: effectiveVoiceName,
      ...(voiceSelection ? { defaultVoiceSelection: voiceSelection } : {}),
      ...(rawAsset.voicePrompt?.trim()
        ? { voicePrompt: rawAsset.voicePrompt.trim().slice(0, 500) }
        : {}),
      ...(rawAsset.anchor?.trim()
        ? { anchor: rawAsset.anchor.trim().slice(0, 5000) }
        : {}),
      ...(rawAsset.baseOutfit?.trim()
        ? { baseOutfit: rawAsset.baseOutfit.trim().slice(0, 2000) }
        : {}),
      ...(rawAsset.stateOutfits && Object.keys(rawAsset.stateOutfits).length > 0
        ? { stateOutfits: rawAsset.stateOutfits }
        : {}),
      ...(rawAsset.externalizedTraits?.length
        ? {
            externalizedTraits: rawAsset.externalizedTraits
              .map((t) => t.trim().slice(0, 300))
              .filter(Boolean),
          }
        : {}),
      ...(rawAsset.voiceProfile?.trim()
        ? { voiceProfile: rawAsset.voiceProfile.trim().slice(0, 500) }
        : {}),
      ...(rawAsset.spatialTopology?.trim()
        ? { spatialTopology: rawAsset.spatialTopology.trim().slice(0, 2000) }
        : {}),
      ...(rawAsset.timeStates && Object.keys(rawAsset.timeStates).length > 0
        ? { timeStates: rawAsset.timeStates }
        : {}),
      ...(rawAsset.ownerRef?.trim()
        ? { ownerRef: rawAsset.ownerRef.trim().slice(0, 120) }
        : {}),
      ...(rawAsset.appearingScenes?.length
        ? {
            appearingScenes: rawAsset.appearingScenes
              .map((s) => s.trim().slice(0, 64))
              .filter(Boolean),
          }
        : {}),
      ...(rawAsset.stateVariants &&
      Object.keys(rawAsset.stateVariants).length > 0
        ? { stateVariants: rawAsset.stateVariants }
        : {}),
      ...(rawAsset.visualForbidden?.trim()
        ? { visualForbidden: rawAsset.visualForbidden.trim().slice(0, 2000) }
        : {}),
      ...(rawAsset.isPlotCritical != null
        ? { isPlotCritical: rawAsset.isPlotCritical === true }
        : {}),
      ...(rawAsset.isEnsemble != null
        ? { isEnsemble: rawAsset.isEnsemble === true }
        : {}),
      baseStateLabel: rawAsset.baseStateLabel,
      stateEffectiveShots: rawAsset.stateEffectiveShots,
      ...(rawAsset.revision && rawAsset.revision > 1
        ? { revision: Math.round(rawAsset.revision) }
        : {}),
    });
  }

  const validAssetKeys = new Set(normalizedAssets.map((a) => a.key));
  const seenShotKeys = new Set<string>();
  let globalShot = 0;

  const normalizedScenes: DramaScene[] = storyboard.scenes
    .map((scene, scIdx) => {
      const defaultScTitle = formatCreationTemplate(
        catalog["drama.template.defaultSceneTitle"],
        { index: scIdx + 1 },
      );
      const sceneTitle = (scene.title?.trim() || defaultScTitle).slice(0, 100);
      const shots: DramaShot[] = scene.shots.map((shot, shIdx) => {
        globalShot += 1;
        const number = (
          shot.number?.trim() || `${scIdx + 1}-${shIdx + 1}`
        ).slice(0, 100);
        const rawCleanedKey = (
          shot.shotKey?.trim() ||
          `s${String(scIdx + 1).padStart(2, "0")}_sh${String(globalShot).padStart(3, "0")}`
        )
          .replace(/[:\s]+/g, "_")
          .slice(0, 96);
        let shotKey = rawCleanedKey || `shot_${globalShot}`;
        if (seenShotKeys.has(shotKey)) {
          const suffix = `_${globalShot}`;
          shotKey = `${shotKey.slice(0, 96 - suffix.length)}${suffix}`;
        }
        seenShotKeys.add(shotKey);

        const validSources = (shot.sources ?? [])
          .filter((src) => isValidUuid(src.assetId))
          .map((src) => ({
            assetId: src.assetId.trim(),
            locator: (src.locator?.trim() || "L1").slice(0, 100),
          }));
        const sources =
          validSources.length > 0
            ? validSources
            : fallbackSourceId
              ? [{ assetId: fallbackSourceId, locator: `L${globalShot}` }]
              : (shot.sources ?? []).map((src) => ({
                  assetId: src.assetId,
                  locator: (src.locator?.trim() || "L1").slice(0, 100),
                }));

        const visualPrompt = shot.visualPrompt?.trim() || null;
        const motionPrompt = shot.motionPrompt?.trim() || null;
        const hasExplicitEmptyDialogue = shot.dialogue === "";
        const dialogue = shot.dialogue ?? null;
        const soundCue = shot.soundCue?.trim() || null;
        const overlayText = (shot.overlayText ?? shot.screenText)?.trim();

        const characterKeys = (shot.characterKeys ?? []).filter((k) =>
          validAssetKeys.has(k),
        );
        const propKeys = (shot.propKeys ?? []).filter((k) =>
          validAssetKeys.has(k),
        );
        const sceneKey =
          shot.sceneKey && validAssetKeys.has(shot.sceneKey)
            ? shot.sceneKey
            : null;
        const speakerKey =
          shot.speakerKey && validAssetKeys.has(shot.speakerKey)
            ? shot.speakerKey
            : null;

        const synthesizedText = hasExplicitEmptyDialogue
          ? buildConsistentShotText(
              {
                number,
                visualPrompt,
                dialogue: "",
                speakerKey,
                soundCue,
                text: "",
              },
              normalizedAssets,
              contentLocale,
            )
          : shot.text?.trim() ||
            buildConsistentShotText(
              {
                number,
                visualPrompt,
                dialogue,
                speakerKey,
                soundCue,
                text: "",
              },
              normalizedAssets,
              contentLocale,
            ) ||
            `${sceneTitle} · ${number}`;

        return {
          number,
          durationMs: Math.max(500, Math.round(shot.durationMs || 4000)),
          text: synthesizedText,
          sources,
          shotKey,
          ...(characterKeys.length > 0 ? { characterKeys } : {}),
          ...(sceneKey ? { sceneKey } : {}),
          ...(propKeys.length > 0 ? { propKeys } : {}),
          ...(visualPrompt ? { visualPrompt } : {}),
          ...(motionPrompt ? { motionPrompt } : {}),
          ...(speakerKey ? { speakerKey } : {}),
          ...(dialogue !== null ? { dialogue } : {}),
          ...(soundCue ? { soundCue } : {}),
          ...(shot.sceneId?.trim()
            ? { sceneId: shot.sceneId.trim().slice(0, 64) }
            : {}),
          ...(shot.segmentId?.trim()
            ? { segmentId: shot.segmentId.trim().slice(0, 80) }
            : {}),
          ...(shot.startTimecode?.trim()
            ? { startTimecode: shot.startTimecode.trim().slice(0, 16) }
            : {}),
          ...(shot.compileClipDurationMs && shot.compileClipDurationMs >= 1000
            ? {
                compileClipDurationMs: Math.round(shot.compileClipDurationMs),
              }
            : {}),
          ...(shot.shotSizeAndAngle?.trim()
            ? { shotSizeAndAngle: shot.shotSizeAndAngle.trim().slice(0, 200) }
            : {}),
          ...(shot.shotSize?.trim()
            ? { shotSize: shot.shotSize.trim().slice(0, 80) }
            : {}),
          ...(shot.cameraAngle?.trim()
            ? { cameraAngle: shot.cameraAngle.trim().slice(0, 160) }
            : {}),
          ...(shot.cameraMove?.trim()
            ? { cameraMove: shot.cameraMove.trim().slice(0, 300) }
            : {}),
          ...(shot.subjectRefs?.length
            ? {
                subjectRefs: shot.subjectRefs
                  .filter((r) => r.assetKey?.trim())
                  .map((r) => ({
                    assetKey: r.assetKey.trim().slice(0, 120),
                    ...(r.stateKey?.trim()
                      ? { stateKey: r.stateKey.trim().slice(0, 120) }
                      : {}),
                  })),
              }
            : {}),
          ...(shot.counterpartRefs?.length
            ? {
                counterpartRefs: shot.counterpartRefs
                  .map((r) => r.trim().slice(0, 120))
                  .filter(Boolean),
              }
            : {}),
          ...(shot.environmentRef?.assetKey?.trim()
            ? {
                environmentRef: {
                  assetKey: shot.environmentRef.assetKey.trim().slice(0, 120),
                  ...(shot.environmentRef.stateKey?.trim()
                    ? {
                        stateKey: shot.environmentRef.stateKey
                          .trim()
                          .slice(0, 120),
                      }
                    : {}),
                },
              }
            : {}),
          ...(shot.propStateRefs?.length
            ? {
                propStateRefs: shot.propStateRefs
                  .filter((r) => r.assetKey?.trim())
                  .map((r) => ({
                    assetKey: r.assetKey.trim().slice(0, 120),
                    ...(r.stateKey?.trim()
                      ? { stateKey: r.stateKey.trim().slice(0, 120) }
                      : {}),
                  })),
              }
            : {}),
          ...(shot.lighting?.trim()
            ? { lighting: shot.lighting.trim().slice(0, 500) }
            : {}),
          ...(shot.firstFrame?.trim()
            ? { firstFrame: shot.firstFrame.trim().slice(0, 10000) }
            : {}),
          ...(shot.actionAndLanding?.trim()
            ? {
                actionAndLanding: shot.actionAndLanding.trim().slice(0, 10000),
              }
            : {}),
          ...(shot.dialogueSpec &&
          (shot.dialogueSpec.line?.trim() || shot.dialogueSpec.speakerRef)
            ? {
                dialogueSpec: {
                  ...(shot.dialogueSpec.speakerRef?.trim()
                    ? {
                        speakerRef: shot.dialogueSpec.speakerRef
                          .trim()
                          .slice(0, 120),
                      }
                    : {}),
                  ...(shot.dialogueSpec.speakerLabel?.trim()
                    ? {
                        speakerLabel: shot.dialogueSpec.speakerLabel
                          .trim()
                          .slice(0, 80),
                      }
                    : {}),
                  ...(shot.dialogueSpec.emotionTone?.trim()
                    ? {
                        emotionTone: shot.dialogueSpec.emotionTone
                          .trim()
                          .slice(0, 120),
                      }
                    : {}),
                  deliveryMode: shot.dialogueSpec.deliveryMode ?? "on_screen",
                  isContinuation: Boolean(shot.dialogueSpec.isContinuation),
                  line: (shot.dialogueSpec.line ?? "").slice(0, 4000),
                  ...(shot.dialogueSpec.rawCell?.trim()
                    ? { rawCell: shot.dialogueSpec.rawCell.slice(0, 5000) }
                    : {}),
                },
              }
            : {}),
          ...(shot.soundAndEdit?.trim()
            ? { soundAndEdit: shot.soundAndEdit.trim().slice(0, 4000) }
            : {}),
          ...(shot.continuityFromPrev?.trim()
            ? {
                continuityFromPrev: shot.continuityFromPrev
                  .trim()
                  .slice(0, 1000),
              }
            : {}),
          ...(overlayText ? { overlayText: overlayText.slice(0, 1000) } : {}),
          ...(shot.overlayContinueFromPrev
            ? { overlayContinueFromPrev: true }
            : {}),
          beatGroupId: shot.beatGroupId,
          beatKind: shot.beatKind,
          dominantSubjectKey: shot.dominantSubjectKey,
          propTransitions: shot.propTransitions,
          blockingPosition: shot.blockingPosition,
          facingDirection: shot.facingDirection,
          shotProse: shot.shotProse,
          clipSceneBlocking: shot.clipSceneBlocking,
          clipAudioDirection: shot.clipAudioDirection,
          tensionIntensity: shot.tensionIntensity,
          segmentArchetype: shot.segmentArchetype,
          cameraMovementKind: shot.cameraMovementKind,
          ...(shot.foreshadowingTag
            ? {
                foreshadowingTag: {
                  role: shot.foreshadowingTag.role,
                  pairId: shot.foreshadowingTag.pairId.slice(0, 80),
                },
              }
            : {}),
          ...(shot.pinnedAssetRevisions &&
          Object.keys(shot.pinnedAssetRevisions).length > 0
            ? { pinnedAssetRevisions: shot.pinnedAssetRevisions }
            : {}),
        };
      });
      return {
        title: sceneTitle,
        shots,
        ...(scene.sceneId?.trim()
          ? { sceneId: scene.sceneId.trim().slice(0, 64) }
          : {}),
      };
    })
    .filter((scene) => scene.shots.length > 0);

  const cleanTitle = (
    storyboard.title?.trim() || catalog["drama.template.defaultDramaTitle"]
  ).slice(0, 100);
  const totalShots = normalizedScenes.reduce(
    (sum, sc) => sum + sc.shots.length,
    0,
  );
  const totalSec =
    Math.round(
      normalizedScenes.reduce(
        (sum, sc) => sum + sc.shots.reduce((a, sh) => a + sh.durationMs, 0),
        0,
      ) / 100,
    ) / 10;
  const charCnt = normalizedAssets.filter((a) => a.kind === "character").length;
  const scCnt = normalizedAssets.filter((a) => a.kind === "scene").length;
  const prCnt = normalizedAssets.filter((a) => a.kind === "prop").length;
  const cleanOverview =
    storyboard.overview?.trim() ||
    formatCreationTemplate(
      prCnt > 0
        ? catalog["drama.template.overviewWithProps"]
        : catalog["drama.template.overviewNoProps"],
      {
        scenes: normalizedScenes.length,
        shots: totalShots,
        seconds: totalSec,
        chars: charCnt,
        sceneAssets: scCnt,
        props: prCnt,
      },
    );

  return {
    title: cleanTitle,
    overview: cleanOverview,
    scenes: normalizedScenes,
    style: sanitizeStyleForBackend(storyboard.style),
    ...(normalizedAssets.length > 0 ? { assets: normalizedAssets } : {}),
    ...(storyboard.episodeId?.trim() && storyboard.episodeId.trim() !== "1"
      ? { episodeId: storyboard.episodeId.trim().slice(0, 32) }
      : {}),
    ...(storyboard.idsFrozen ? { idsFrozen: true } : {}),
    visualMotifPolarity: storyboard.visualMotifPolarity?.slice(0, 240),
    ...(storyboard.l1Constitution
      ? {
          l1Constitution: {
            ...storyboard.l1Constitution,
            compiledText: (storyboard.l1Constitution.compiledText ?? "").slice(
              0,
              300,
            ),
          },
        }
      : {}),
    ...(storyboard.l3Segments?.length
      ? {
          l3Segments: storyboard.l3Segments
            .filter((seg) => seg.id?.trim() && seg.event?.trim())
            .map((seg) => ({
              id: seg.id.trim().slice(0, 80),
              sceneId: (seg.sceneId?.trim() || "1-1").slice(0, 64),
              sceneTitle: (seg.sceneTitle?.trim() || cleanTitle).slice(0, 160),
              function: seg.function,
              segmentArchetype: seg.segmentArchetype,
              event: seg.event.trim().slice(0, 400),
              emotionCurve: (seg.emotionCurve?.trim() || "->").slice(0, 160),
              budgetSec: Math.max(1, Math.min(600, seg.budgetSec || 12)),
              ...(seg.sourceLocators?.length
                ? { sourceLocators: seg.sourceLocators }
                : {}),
              ...(seg.shotIds?.length ? { shotIds: seg.shotIds } : {}),
            })),
        }
      : {}),
    ...(storyboard.expectedBeatSources?.length
      ? {
          expectedBeatSources: storyboard.expectedBeatSources.map(
            ({ assetId, locator }) => ({ assetId, locator }),
          ),
        }
      : {}),
    ...(storyboard.expectedSpokenLines?.length
      ? {
          expectedSpokenLines: storyboard.expectedSpokenLines
            .filter((ln) => ln.segmentId?.trim() && ln.line?.trim())
            .map((ln) => ({
              segmentId: ln.segmentId.trim().slice(0, 64),
              ...(ln.locator?.trim()
                ? { locator: ln.locator.trim().slice(0, 100) }
                : {}),
              ...(ln.speaker?.trim()
                ? { speaker: ln.speaker.trim().slice(0, 120) }
                : {}),
              line: ln.line.trim().slice(0, 4000),
            })),
        }
      : {}),
  };
}

const localDraftKey = (projectId: string) =>
  `opendirector.drama.draft.v1:${projectId}`;

export function readLocalWorkingDraft(
  projectId: string,
): DramaLocalWorkingDraft | null {
  try {
    const raw = sessionStorage.getItem(localDraftKey(projectId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as DramaLocalWorkingDraft;
    if (
      parsed &&
      parsed.storyboard &&
      typeof parsed.storyboard.title === "string" &&
      Array.isArray(parsed.storyboard.scenes)
    ) {
      return parsed;
    }
    return null;
  } catch {
    return null;
  }
}

export function writeLocalWorkingDraft(
  projectId: string,
  draft: DramaLocalWorkingDraft,
): void {
  try {
    sessionStorage.setItem(localDraftKey(projectId), JSON.stringify(draft));
  } catch {
    return;
  }
}

export function clearLocalWorkingDraft(projectId: string): void {
  try {
    sessionStorage.removeItem(localDraftKey(projectId));
  } catch {
    return;
  }
}

function buildNormalizedDraftBody(
  payload: DramaStoryboardDraftRequest,
): {
  body: DramaStoryboardDraftRequest;
  validPrimaryId: string | undefined;
  validAssetIds: string[];
} {
  const validAssetIds = (payload.assetIds ?? []).filter((id) =>
    isValidUuid(id),
  );
  const validPrimaryId = isValidUuid(payload.assetId)
    ? payload.assetId.trim()
    : undefined;
  const body: DramaStoryboardDraftRequest = {
    ...(validPrimaryId ? { assetId: validPrimaryId } : {}),
    ...(validAssetIds.length > 0 ? { assetIds: validAssetIds } : {}),
    ...(payload.text != null ? { text: payload.text } : {}),
    ...(payload.title?.trim()
      ? { title: payload.title.trim().slice(0, 100) }
      : {}),
    ...(payload.style ? { style: sanitizeStyleForBackend(payload.style) } : {}),
    ...(payload.parseMode ? { parseMode: payload.parseMode } : {}),
    ...(isValidUuid(payload.llmModelConfigId)
      ? { llmModelConfigId: payload.llmModelConfigId.trim() }
      : {}),
    ...(isValidUuid(payload.operationId)
      ? { operationId: payload.operationId }
      : {}),
  };
  return { body, validPrimaryId, validAssetIds };
}

export async function draftStoryboardFromScript(
  projectId: string,
  payload: DramaStoryboardDraftRequest,
  options: { existingAssets?: readonly DramaAssetSpec[] } = {},
  signal?: AbortSignal,
): Promise<{
  response: DramaStoryboardDraftResponse;
  source: "backend" | "local";
}> {
  const paths = dramaStoryboardPaths(projectId);
  const { body, validPrimaryId, validAssetIds } =
    buildNormalizedDraftBody(payload);

  try {
    const response = await request<DramaStoryboardDraftResponse>(paths.draft, {
      ...json("POST", body),
      signal,
    });
    return { response, source: "backend" };
  } catch (error) {
    if (
      signal?.aborted ||
      payload.parseMode === "llm" ||
      !isOfflineFallbackError(error)
    ) {
      throw error;
    }
    const localStoryboard = buildLocalDramaStoryboard({
      scriptText: payload.text ?? "",
      title: payload.title ?? undefined,
      style: payload.style,
      existingAssets: options.existingAssets,
      sourceAssetIds: validAssetIds.length
        ? validAssetIds
        : validPrimaryId
          ? [validPrimaryId]
          : undefined,
    });
    const fallbackSourceId =
      validPrimaryId ?? validAssetIds[0] ?? "local-script";
    const localShotCount = localStoryboard.scenes.reduce(
      (sum, sc) => sum + sc.shots.length,
      0,
    );
    return {
      response: {
        projectId,
        sourceAssetId: fallbackSourceId,
        sourceAssetIds: validAssetIds.length
          ? validAssetIds
          : [fallbackSourceId],
        storyboard: localStoryboard,
        timingWarnings: computeLocalTimingWarnings(localStoryboard),
        readbackVerification: {
          passed: localShotCount > 0,
          stage: "draft",
          checkedCounts: {
            scenes: localStoryboard.scenes.length,
            shots: localShotCount,
            assets: localStoryboard.assets?.length ?? 0,
          },
          discrepancies: [],
          summary: formatCreationTemplate(
            (inferCreationLocaleFromText(localStoryboard.title) === "zh-CN"
              ? zhDrama.drama
              : enDrama.drama)["drama.verify.localDraftReadbackPass"],
            {
              scenes: localStoryboard.scenes.length,
              shots: localShotCount,
              assets: localStoryboard.assets?.length ?? 0,
            },
          ),
        },
        breakdownMeta: {
          engine: "rule",
          modelName: null,
          harnessValidated: true,
          repairAttempts: 0,
          notes: [],
        },
      },
      source: "local",
    };
  }
}

export async function streamStoryboardFromScript(
  projectId: string,
  payload: DramaStoryboardDraftRequest,
  options: {
    existingAssets?: readonly DramaAssetSpec[];
    onEvent?: (event: DramaDraftStreamEvent) => void;
    onIndeterminateFallback?: () => void;
  } = {},
  signal?: AbortSignal,
): Promise<{
  response: DramaStoryboardDraftResponse;
  source: "backend" | "local";
}> {
  const paths = dramaStoryboardPaths(projectId);
  const { body } = buildNormalizedDraftBody(payload);
  await sessionReady;

  let response: Response;
  try {
    response = await fetch(`/api${paths.draftStream}`, {
      method: "POST",
      headers: {
        ...apiHeaders,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
      signal,
    });
  } catch (failure) {
    if (signal?.aborted) throw failure;
    const netError = new ApiError(
      tNow("api.networkError"),
      null,
      "network_error",
    );
    if (payload.parseMode === "llm" || !isOfflineFallbackError(netError)) {
      throw netError;
    }
    options.onIndeterminateFallback?.();
    return draftStoryboardFromScript(projectId, payload, options, signal);
  }

  if (!response.ok) {
    const err = await responseError(response);
    if (
      (response.status === 404 && err.code === "operation_rejected") ||
      response.status === 501
    ) {
      options.onIndeterminateFallback?.();
      return draftStoryboardFromScript(projectId, payload, options, signal);
    }
    throw err;
  }

  const VALID_STREAM_TYPES = new Set([
    "anchoring_done",
    "l2_assets_ready",
    "l3_segments_ready",
    "l4_segment_progress",
    "llm_delta",
    "verifying",
    "l5_gate_report",
    "repairing",
    "complete",
    "error",
  ]);
  let sawValidStreamEvent = false;
  let completedResponse: DramaStoryboardDraftResponse | null = null;
  const handleLine = (rawLine: string) => {
    const trimmed = rawLine.trim();
    if (!trimmed) return;
    const clean = trimmed.startsWith("data:")
      ? trimmed.slice(5).trim()
      : trimmed;
    if (!clean) return;
    const parsed = JSON.parse(clean) as Record<string, unknown>;
    if (
      typeof parsed.type === "string" &&
      VALID_STREAM_TYPES.has(parsed.type)
    ) {
      sawValidStreamEvent = true;
      const event = parsed as unknown as DramaDraftStreamEvent;
      options.onEvent?.(event);
      if (event.type === "error") {
        throw new ApiError(
          event.detail || tNow("api.unknownError"),
          event.status ?? 502,
          event.code ?? "storyboard_llm_failed",
        );
      }
      if (event.type === "complete") {
        completedResponse = event.response;
      }
      return;
    }
    if (
      parsed &&
      typeof parsed === "object" &&
      "storyboard" in parsed &&
      "projectId" in parsed
    ) {
      completedResponse = parsed as unknown as DramaStoryboardDraftResponse;
    }
  };

  if (!response.body || typeof response.body.getReader !== "function") {
    const rawText = await response.text();
    for (const line of rawText.split(/\r?\n/)) {
      handleLine(line);
    }
  } else {
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    const onAbort = () => {
      void reader.cancel().catch(() => {});
    };
    signal?.addEventListener("abort", onAbort, { once: true });
    let pending = "";
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value) {
          pending += decoder.decode(value, { stream: true });
          let newlineIdx = pending.indexOf("\n");
          while (newlineIdx !== -1) {
            const line = pending.slice(0, newlineIdx);
            pending = pending.slice(newlineIdx + 1);
            handleLine(line);
            newlineIdx = pending.indexOf("\n");
          }
        }
      }
      pending += decoder.decode();
      if (pending.trim()) {
        for (const line of pending.split(/\r?\n/)) {
          handleLine(line);
        }
      }
    } finally {
      signal?.removeEventListener("abort", onAbort);
      reader.releaseLock();
    }
  }

  if (signal?.aborted) {
    throw signal.reason ?? new DOMException("Aborted", "AbortError");
  }
  if (!sawValidStreamEvent && !completedResponse) {
    options.onIndeterminateFallback?.();
    return draftStoryboardFromScript(projectId, payload, options, signal);
  }
  if (!completedResponse) {
    throw new ApiError(
      tNow("api.unknownError"),
      502,
      "storyboard_llm_failed",
    );
  }
  return { response: completedResponse, source: "backend" };
}

export async function previewStoryboard(
  projectId: string,
  payload: DramaStoryboardPreviewRequest,
  signal?: AbortSignal,
): Promise<DramaStoryboardPreviewResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const body: DramaStoryboardPreviewRequest = {
    storyboard: payload.storyboard,
    mode: payload.mode ?? "workbench_workflow",
    ...(payload.shot != null ? { shot: payload.shot } : {}),
    ...(payload.includeDraft != null
      ? { includeDraft: payload.includeDraft }
      : {}),
  };
  return request<DramaStoryboardPreviewResponse>(paths.preview, {
    ...json("POST", body),
    signal,
  });
}

export async function placeStoryboard(
  projectId: string,
  payload: DramaStoryboardPlaceRequest,
  signal?: AbortSignal,
): Promise<DramaStoryboardPlaceResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const body: DramaStoryboardPlaceRequest = {
    confirmedVersion: payload.confirmedVersion,
    mode: payload.mode,
    ...(payload.storyboard ? { storyboard: payload.storyboard } : {}),
    ...(payload.draft !== undefined ? { draft: payload.draft } : {}),
    operationId: isValidUuid(payload.operationId)
      ? payload.operationId
      : crypto.randomUUID(),
  };
  return request<DramaStoryboardPlaceResponse>(paths.place, {
    ...json("POST", body),
    signal,
  });
}

export async function diffStoryboard(
  projectId: string,
  payload: DramaStoryboardDiffRequest,
  signal?: AbortSignal,
): Promise<DramaStoryboardDiffResponse> {
  const paths = dramaStoryboardPaths(projectId);
  return request<DramaStoryboardDiffResponse>(paths.diff, {
    ...json("POST", payload),
    signal,
  });
}

const pendingPlaceKey = (projectId: string) =>
  `opendirector.drama.pendingPlace.v1:${projectId}`;

export function readPendingPlaceOperation(
  projectId: string,
): DramaPendingPlaceOperation | null {
  try {
    const raw = sessionStorage.getItem(pendingPlaceKey(projectId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as DramaPendingPlaceOperation;
    if (
      parsed &&
      isValidUuid(parsed.operationId) &&
      isValidUuid(parsed.confirmedVersion)
    ) {
      return parsed;
    }
    return null;
  } catch {
    return null;
  }
}

export function writePendingPlaceOperation(
  projectId: string,
  op: DramaPendingPlaceOperation,
): void {
  try {
    sessionStorage.setItem(pendingPlaceKey(projectId), JSON.stringify(op));
  } catch {
    return;
  }
}

export function clearPendingPlaceOperation(projectId: string): void {
  try {
    sessionStorage.removeItem(pendingPlaceKey(projectId));
  } catch {
    return;
  }
}

export async function queryCommandReceipt(
  projectId: string,
  operationId: string,
  signal?: AbortSignal,
): Promise<{
  commandId: string;
  status: "applied" | "accepted" | "rejected";
  eventCursor: number;
  changed?: Array<{ objectType: string; id: string; revision: number }>;
} | null> {
  if (!isValidUuid(projectId) || !isValidUuid(operationId)) return null;
  try {
    return await request(
      `${creationPath(encodeURIComponent(projectId))}/queries`,
      {
        ...json("POST", {
          type: "receipt.get",
          queryId: crypto.randomUUID(),
          projectId,
          objectId: operationId,
        }),
        signal,
      },
    );
  } catch {
    return null;
  }
}

export async function querySelectionPipelinePlan(
  projectId: string,
  itemIds: readonly string[],
  cachePolicy: "reuse" | "force_from_node" | "force_all" = "reuse",
  signal?: AbortSignal,
): Promise<DramaPipelinePlanResult | null> {
  const uniqueIds = [...new Set(itemIds.filter((id) => isValidUuid(id)))];
  if (!isValidUuid(projectId) || uniqueIds.length === 0) return null;
  return request<DramaPipelinePlanResult>(
    `${creationPath(encodeURIComponent(projectId))}/queries`,
    {
      ...json("POST", {
        type: "pipeline.plan",
        queryId: crypto.randomUUID(),
        projectId,
        scope: { kind: "selection", itemIds: uniqueIds },
        cachePolicy,
      }),
      signal,
    },
  );
}

export async function syncStoryboardTimeline(
  projectId: string,
  payload: DramaStoryboardSyncTimelineRequest,
  signal?: AbortSignal,
): Promise<DramaStoryboardSyncTimelineResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const body: DramaStoryboardSyncTimelineRequest = {
    ...(isValidUuid(payload.timelineItemId)
      ? { timelineItemId: payload.timelineItemId }
      : {}),
    ...(payload.workflowId?.trim()
      ? { workflowId: payload.workflowId.trim() }
      : {}),
    ...(payload.aspectRatio ? { aspectRatio: payload.aspectRatio } : {}),
    ...(payload.title?.trim()
      ? { title: payload.title.trim().slice(0, 255) }
      : {}),
    ...(payload.storyboard ? { storyboard: payload.storyboard } : {}),
    operationId: isValidUuid(payload.operationId)
      ? payload.operationId
      : crypto.randomUUID(),
  };
  return request<DramaStoryboardSyncTimelineResponse>(paths.syncTimeline, {
    ...json("POST", body),
    signal,
  });
}

export async function rebreakStoryboardSegment(
  projectId: string,
  payload: DramaRebreakSegmentRequest,
  signal?: AbortSignal,
): Promise<DramaRebreakSegmentResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const body: DramaRebreakSegmentRequest = {
    storyboard: payload.storyboard,
    segmentId: payload.segmentId.trim(),
    ...(payload.directorNote?.trim()
      ? { directorNote: payload.directorNote.trim().slice(0, 2000) }
      : {}),
    ...(payload.instruction?.trim()
      ? { instruction: payload.instruction.trim().slice(0, 2000) }
      : {}),
    ...(payload.parseMode ? { parseMode: payload.parseMode } : {}),
    ...(isValidUuid(payload.llmModelConfigId)
      ? { llmModelConfigId: payload.llmModelConfigId.trim() }
      : {}),
  };
  return request<DramaRebreakSegmentResponse>(paths.rebreakSegment, {
    ...json("POST", body),
    signal,
  });
}

export async function expandStoryboardShots(
  projectId: string,
  payload: DramaExpandShotsRequest,
  signal?: AbortSignal,
): Promise<DramaExpandShotsResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const body: DramaExpandShotsRequest = {
    ...(payload.workflowId?.trim()
      ? { workflowId: payload.workflowId.trim() }
      : {}),
    ...(payload.shotKeys?.length ? { shotKeys: payload.shotKeys } : {}),
    ...(payload.segmentId?.trim()
      ? { segmentId: payload.segmentId.trim() }
      : {}),
    ...(payload.storyboard ? { storyboard: payload.storyboard } : {}),
    ...(payload.prepareOutputNodes !== undefined
      ? { prepareOutputNodes: Boolean(payload.prepareOutputNodes) }
      : {}),
    operationId: isValidUuid(payload.operationId)
      ? payload.operationId
      : crypto.randomUUID(),
  };
  return request<DramaExpandShotsResponse>(paths.expandShots, {
    ...json("POST", body),
    signal,
  });
}

export async function bindStoryboardWorkflowModels(
  projectId: string,
  payload: DramaBindModelsRequest,
  signal?: AbortSignal,
): Promise<DramaBindModelsResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const validItemIds = (payload.itemIds ?? []).filter((id) => isValidUuid(id));
  const body: DramaBindModelsRequest = {
    ...(payload.workflowId?.trim()
      ? { workflowId: payload.workflowId.trim() }
      : {}),
    ...(validItemIds.length > 0 ? { itemIds: validItemIds } : {}),
    operationId: isValidUuid(payload.operationId)
      ? payload.operationId
      : crypto.randomUUID(),
  };
  return request<DramaBindModelsResponse>(paths.bindModels, {
    ...json("POST", body),
    signal,
  });
}

export async function renderStoryboardFinalCut(
  projectId: string,
  payload: import("./dramaTypes.ts").DramaRenderFinalCutRequest = {},
  signal?: AbortSignal,
): Promise<import("./dramaTypes.ts").DramaRenderFinalCutResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const body: import("./dramaTypes.ts").DramaRenderFinalCutRequest = {
    ...(isValidUuid(payload.timelineItemId)
      ? { timelineItemId: payload.timelineItemId }
      : {}),
    ...(payload.workflowId?.trim()
      ? { workflowId: payload.workflowId.trim() }
      : {}),
    ...(payload.aspectRatio ? { aspectRatio: payload.aspectRatio } : {}),
    ...(payload.title?.trim() ? { title: payload.title.trim() } : {}),
    ...(payload.storyboard ? { storyboard: payload.storyboard } : {}),
    operationId: isValidUuid(payload.operationId)
      ? payload.operationId
      : crypto.randomUUID(),
  };
  return request<import("./dramaTypes.ts").DramaRenderFinalCutResponse>(
    paths.renderCut,
    {
      ...json("POST", body),
      signal,
    },
  );
}

export async function unpackStoryboardClip(
  projectId: string,
  payload: DramaUnpackClipRequest,
  signal?: AbortSignal,
): Promise<DramaUnpackClipResponse> {
  const paths = dramaStoryboardPaths(projectId);
  const body: DramaUnpackClipRequest = {
    clipItemId: payload.clipItemId.trim(),
    ...(payload.workflowId?.trim()
      ? { workflowId: payload.workflowId.trim() }
      : {}),
    ...(payload.storyboard ? { storyboard: payload.storyboard } : {}),
    operationId: isValidUuid(payload.operationId)
      ? payload.operationId
      : crypto.randomUUID(),
  };
  return request<DramaUnpackClipResponse>(paths.unpackClip, {
    ...json("POST", body),
    signal,
  });
}
