import type {
  CanvasDocument,
  CanvasNode,
  GenerationSettings,
} from "../providers/model.ts";
import { tNow } from "../../i18n/messages.ts";
import type { InputRules, ModelConfig } from "../../backend/rules.ts";
import { assetKind, type ReferenceAsset } from "../assistant/chatReferenceContent.ts";
import { RULE_FACTS } from "../../contracts/ruleFacts.generated.ts";

export function frameSelection(
  settings: GenerationSettings,
  field: "firstFrameNodeId" | "lastFrameNodeId",
  id: string | undefined,
  protocol?: ModelConfig["protocol"],
) {
  const other = field === "firstFrameNodeId" ? "lastFrameNodeId" : "firstFrameNodeId";
  return {
    [field]: id,
    ...(protocol === "runninghub" && id && id === settings[other] ? { [other]: undefined } : {}),
  };
}

export function effectiveResolution(settings: { resolution?: string }, rules?: InputRules) {
  return settings.resolution === "auto" ? rules?.videoCapabilities?.defaultResolution : settings.resolution;
}

export function frameRatios(
  settings: Pick<GenerationSettings, "videoMode"> &
    Partial<
      Pick<
        GenerationSettings,
        | "resolution"
        | "firstFrameNodeId"
        | "lastFrameNodeId"
        | "firstFrameReferenceId"
        | "lastFrameReferenceId"
      >
    >,
  rules?: InputRules,
  hasFrame = false,
) {
  if (
    settings.videoMode !== "first-last" ||
    !(
      settings.firstFrameNodeId ||
      settings.lastFrameNodeId ||
      settings.firstFrameReferenceId ||
      settings.lastFrameReferenceId ||
      hasFrame
    )
  )
    return undefined;
  const resolution = effectiveResolution(settings, rules);
  return resolution ? rules?.frameAspectRatiosByResolution?.[resolution] : undefined;
}

export function normalizeFrameRatio(settings: GenerationSettings, rules?: InputRules, hasFrame = false): GenerationSettings {
  const ratios = frameRatios(settings, rules, hasFrame);
  return ratios && settings.aspectRatio !== "auto" && !ratios.includes(settings.aspectRatio)
    ? { ...settings, aspectRatio: "auto" }
    : settings;
}

export function normalizeVideoFrameMode(
  settings: GenerationSettings,
  rules?: Pick<InputRules, "frameRoles">,
): GenerationSettings {
  if (
    settings.mode === "video" &&
    settings.videoMode === "first-last" &&
    rules?.frameRoles?.length === 0
  )
    return {
      ...settings,
      videoMode: "reference",
      firstFrameNodeId: undefined,
      lastFrameNodeId: undefined,
      firstFrameReferenceId: undefined,
      lastFrameReferenceId: undefined,
    };
  return settings;
}

export const FRAME_IMAGE_LIMIT = RULE_FACTS.frameImageLimit;
export const frameImageLimitMessage = () =>
  tNow("errors.connection.frameCapacity");

export function frameImageLimitIssue(
  settings: GenerationSettings,
  incoming: readonly CanvasNode[],
) {
  return settings.mode === "video" &&
    settings.videoMode === "first-last" &&
    new Set(
      incoming.filter((node) => node.type === "image").map((node) => node.id),
    ).size > FRAME_IMAGE_LIMIT
    ? frameImageLimitMessage()
    : null;
}

/**
 * What the canvas command layer needs to know about the selected model. The
 * document model has no access to the configured service catalog, so the
 * workspace supplies it. Without it, a configured service model is treated as
 * first-frame only: filling a slot the model rejects would block generation.
 */
export interface FrameCapabilities {
  rulesFor(settings: GenerationSettings): InputRules | undefined;
  supportsLastFrame(settings: GenerationSettings): boolean;
}

/** Read last-frame support from the configured model's input rules. */
export function modelFrameCapabilities(
  models: readonly Pick<ModelConfig, "id" | "inputRules">[],
): FrameCapabilities {
  const rulesFor = (settings: GenerationSettings) =>
    models.find((model) => model.id === settings.modelConfigId)?.inputRules;
  return {
    rulesFor,
    supportsLastFrame: (settings) => {
      if (!settings.modelConfigId) return true;
      return Boolean(rulesFor(settings)?.frameRoles?.includes("last_frame"));
    },
  };
}

function supportsLastFrame(
  settings: GenerationSettings,
  capabilities?: FrameCapabilities,
) {
  if (capabilities) return capabilities.supportsLastFrame(settings);
  return !settings.modelConfigId;
}

/** Connection/mode-change default only; rendering and manual clearing never
 * refill a slot. Keep explicit selections and the order of incoming edges. */
export function fillConnectedFrames(
  settings: GenerationSettings,
  incoming: readonly CanvasNode[],
  capabilities?: FrameCapabilities,
): GenerationSettings {
  const normalized = normalizeVideoFrameMode(
    settings,
    capabilities?.rulesFor(settings),
  );
  if (normalized !== settings) return normalized;
  if (
    settings.mode !== "video" ||
    settings.videoMode !== "first-last" ||
    frameImageLimitIssue(settings, incoming)
  )
    return settings;
  const images = incoming.filter(
    (node) =>
      node.type === "image" &&
      node.data.src &&
      node.data.assetState !== "missing",
  );
  let next = settings.frameSlotsInitialized
    ? settings
    : { ...settings, frameSlotsInitialized: true };
  for (const field of ["firstFrameNodeId", "lastFrameNodeId"] as const) {
    if (
      field === "lastFrameNodeId" &&
      !supportsLastFrame(settings, capabilities)
    )
      continue;
    if (next[field]) continue;
    if (
      next[
        field === "firstFrameNodeId"
          ? "firstFrameReferenceId"
          : "lastFrameReferenceId"
      ]
    )
      continue;
    const image = images.find(
      (node) =>
        node.id !== next.firstFrameNodeId && node.id !== next.lastFrameNodeId,
    );
    if (image) next = { ...next, [field]: image.id };
  }
  return normalizeFrameRatio(next, capabilities?.rulesFor(next));
}

/** Upgrade older local canvas documents once. Subsequent reloads must preserve
 * intentionally empty slots instead of assigning a frame the user cleared. */
export function initializeConnectedFrames(
  document: CanvasDocument,
): CanvasDocument {
  let changed = false;
  const nodes = document.nodes.map((node) => {
    const settings = node.data.settings;
    if (
      node.type !== "video" ||
      !settings ||
      settings.frameSlotsInitialized ||
      settings.videoMode !== "first-last"
    )
      return node;
    const sources = [
      ...new Set(
        document.edges
          .filter(
            (edge) =>
              edge.target === node.id && edge.intent !== "post_edit_result",
          )
          .map((edge) => edge.source),
      ),
    ];
    const incoming = sources.flatMap(
      (id) => document.nodes.find((item) => item.id === id) ?? [],
    );
    const initialized = fillConnectedFrames(settings, incoming);
    if (initialized === settings) return node;
    changed = true;
    return { ...node, data: { ...node.data, settings: initialized } };
  });
  return changed ? { ...document, nodes } : document;
}

export type FrameSlot = "first" | "last";
const SLOT_FIELDS = {
  first: ["firstFrameNodeId", "firstFrameReferenceId"],
  last: ["lastFrameNodeId", "lastFrameReferenceId"],
} as const;
export const PINNED_FRAME_PREFIX = "pinned:";

export interface PinnedFrameCandidate {
  referenceId: string;
  assetId: string;
  name: string;
}

export function pinnedFrameCandidates(
  content: CanvasNode["data"]["promptContent"],
  assets: readonly ReferenceAsset[] = [],
): PinnedFrameCandidate[] {
  const seen = new Set<string>();
  return (content ?? []).flatMap((part) => {
    if (
      part.type !== "reference" ||
      part.binding !== "asset" ||
      !part.referenceId ||
      seen.has(part.referenceId)
    )
      return [];
    const asset =
      assets.find((item) => item.referenceId === part.referenceId) ??
      assets.find((item) => item.id === part.assetId);
    if (!asset || assetKind(asset) !== "image") return [];
    seen.add(part.referenceId);
    return [
      { referenceId: part.referenceId, assetId: part.assetId, name: part.name },
    ];
  });
}

export function frameSlotValue(settings: GenerationSettings, slot: FrameSlot) {
  const [node, reference] = SLOT_FIELDS[slot];
  return (
    settings[node] ??
    (settings[reference] ? PINNED_FRAME_PREFIX + settings[reference] : "")
  );
}

export function frameSlotPatch(
  slot: FrameSlot,
  value: string,
  settings?: Pick<
    GenerationSettings,
    | "firstFrameNodeId"
    | "lastFrameNodeId"
    | "firstFrameReferenceId"
    | "lastFrameReferenceId"
  >,
  protocol?: ModelConfig["protocol"],
): Partial<GenerationSettings> {
  const [node, reference] = SLOT_FIELDS[slot];
  const otherSlot: FrameSlot = slot === "first" ? "last" : "first";
  const [otherNode, otherReference] = SLOT_FIELDS[otherSlot];
  if (value.startsWith(PINNED_FRAME_PREFIX)) {
    const refId = value.slice(PINNED_FRAME_PREFIX.length);
    return {
      [node]: "",
      [reference]: refId,
      ...(settings && refId && settings[otherReference] === refId
        ? { [otherNode]: "", [otherReference]: "" }
        : {}),
    };
  }
  return {
    [node]: value,
    [reference]: "",
    ...(protocol === "runninghub" &&
    settings &&
    value &&
    settings[otherNode] === value
      ? { [otherNode]: "", [otherReference]: "" }
      : {}),
  };
}

export function swapFramePatch(
  settings: GenerationSettings,
): Partial<GenerationSettings> {
  return {
    firstFrameNodeId: settings.lastFrameNodeId ?? "",
    lastFrameNodeId: settings.firstFrameNodeId ?? "",
    firstFrameReferenceId: settings.lastFrameReferenceId ?? "",
    lastFrameReferenceId: settings.firstFrameReferenceId ?? "",
  };
}

const FRAME_SLOT_FIELDS = [
  "firstFrameNodeId",
  "lastFrameNodeId",
  "firstFrameReferenceId",
  "lastFrameReferenceId",
] as const;

export function clearEmptyFrameSlots(
  settings: GenerationSettings,
  patch?: Partial<GenerationSettings>,
): GenerationSettings {
  let next = settings;
  for (const key of FRAME_SLOT_FIELDS) {
    if ((patch ? Object.hasOwn(patch, key) : true) && !next[key]) {
      if (next === settings) next = { ...settings };
      delete next[key];
    }
  }
  return next;
}

export function fillPinnedFrames(
  settings: GenerationSettings,
  candidates: readonly PinnedFrameCandidate[],
  capabilities?: FrameCapabilities,
): GenerationSettings {
  if (settings.mode !== "video" || settings.videoMode !== "first-last")
    return settings;
  let next = settings;
  for (const slot of ["first", "last"] as const) {
    const [node, reference] = SLOT_FIELDS[slot];
    if (slot === "last" && !supportsLastFrame(settings, capabilities)) continue;
    if (next[node] || next[reference]) continue;
    const used = new Set([next.firstFrameReferenceId, next.lastFrameReferenceId]);
    const candidate = candidates.find((item) => !used.has(item.referenceId));
    if (candidate) next = { ...next, [reference]: candidate.referenceId };
  }
  return next;
}
