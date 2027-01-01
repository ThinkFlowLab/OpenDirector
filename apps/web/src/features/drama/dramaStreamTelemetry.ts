import {
  isGenerationModel,
  isMusicModel,
  type ModelConfig,
} from "../../backend/rules.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import { modelAvailabilityTier } from "../providers/modelResolution.ts";
import type {
  DramaAnchoredSegmentPreview,
  DramaAssetKind,
  DramaDraftStreamEvent,
  DramaStreamAssetPreview,
  DramaStreamL3SegmentPreview,
  DramaStreamLivePreview,
  DramaStreamShotPreview,
  DramaStyleSpec,
  DramaUserChangedModelFields,
} from "./dramaTypes.ts";

export type WizardStep = 1 | 2 | 3;
export type AssetFilter = "all" | DramaAssetKind;

export type BreakdownLiveStage =
  | "connecting"
  | "anchored"
  | "thinking"
  | "initializing"
  | "extracting_assets"
  | "planning_l3"
  | "staging_shots"
  | "repairing"
  | "verifying"
  | "complete";

export interface BreakdownLiveStreamState {
  mode: "connecting" | "streaming" | "fallback_indeterminate";
  stage: BreakdownLiveStage;
  attempt: number;
  modelName: string | null;
  totalSegments: number;
  charCount: number;
  segments: DramaAnchoredSegmentPreview[];
  coveredSegmentIndex: number;
  activeSegmentId: string | null;
  receivedChars: number;
  receivedTokens: number;
  latestAssets: DramaStreamAssetPreview[];
  latestL3Segments: DramaStreamL3SegmentPreview[];
  l4CompletedSegments: number;
  l4TotalSegments: number;
  latestShots: DramaStreamShotPreview[];
  streamingPreview: DramaStreamLivePreview | null;
  verifyingStats: {
    assetsClosed?: number;
    shotsCount?: number;
    locatorsMapped?: number;
    timingWarningsCount?: number;
  } | null;
  repairIssueCount: number;
}

export const STANDARD_TTS_VOICES = [
  "alloy",
  "ash",
  "ballad",
  "coral",
  "echo",
  "fable",
  "nova",
  "onyx",
  "sage",
  "shimmer",
] as const;

export function createInitialBreakdownStreamState(
  modelName: string | null,
): BreakdownLiveStreamState {
  return {
    mode: "connecting",
    stage: "connecting",
    attempt: 1,
    modelName,
    totalSegments: 0,
    charCount: 0,
    segments: [],
    coveredSegmentIndex: 0,
    activeSegmentId: null,
    receivedChars: 0,
    receivedTokens: 0,
    latestAssets: [],
    latestL3Segments: [],
    l4CompletedSegments: 0,
    l4TotalSegments: 0,
    latestShots: [],
    streamingPreview: null,
    verifyingStats: null,
    repairIssueCount: 0,
  };
}

export function applyDramaStreamEvent(
  prev: BreakdownLiveStreamState | null,
  ev: DramaDraftStreamEvent,
): BreakdownLiveStreamState {
  const base: BreakdownLiveStreamState = prev ?? {
    ...createInitialBreakdownStreamState(null),
    mode: "streaming",
  };
  switch (ev.type) {
    case "anchoring_done":
      return {
        ...base,
        mode: "streaming",
        stage: "anchored",
        modelName: ev.modelName ?? base.modelName,
        totalSegments: ev.totalSegments,
        charCount: ev.charCount,
        segments: ev.segments,
        coveredSegmentIndex: 0,
        activeSegmentId: ev.segments[0]?.id ?? null,
      };
    case "l2_assets_ready":
      return {
        ...base,
        mode: "streaming",
        attempt: ev.attempt,
        latestAssets: ev.assets.length > 0 ? ev.assets : base.latestAssets,
      };
    case "l3_segments_ready":
      return {
        ...base,
        mode: "streaming",
        attempt: ev.attempt,
        latestL3Segments: ev.segments,
        l4TotalSegments: ev.segments.length,
      };
    case "l4_segment_progress":
      return {
        ...base,
        mode: "streaming",
        stage: "staging_shots",
        attempt: ev.attempt,
        l4CompletedSegments: ev.completedSegments,
        l4TotalSegments: ev.totalL3Segments || base.l4TotalSegments,
      };
    case "llm_delta":
      return {
        ...base,
        mode: "streaming",
        stage: ev.currentPhase,
        attempt: ev.attempt,
        totalSegments: ev.totalSegments || base.totalSegments,
        receivedChars: ev.receivedChars,
        receivedTokens: ev.receivedTokens,
        coveredSegmentIndex: Math.max(
          ev.attempt === base.attempt ? base.coveredSegmentIndex : 0,
          ev.coveredSegmentIndex,
        ),
        activeSegmentId: ev.activeSegmentId ?? base.activeSegmentId,
        latestAssets: ev.latestAssets,
        latestL3Segments: ev.latestL3Segments ?? base.latestL3Segments,
        l4TotalSegments: ev.latestL3Segments?.length || base.l4TotalSegments,
        latestShots: ev.latestShots,
        streamingPreview: ev.streamingPreview ?? null,
      };
    case "l5_gate_report":
      return {
        ...base,
        mode: "streaming",
        stage: "verifying",
        streamingPreview: null,
      };
    case "repairing":
      return {
        ...base,
        mode: "streaming",
        stage: "repairing",
        attempt: ev.attempt,
        repairIssueCount: ev.issueCount,
        streamingPreview: null,
      };
    case "verifying":
      return {
        ...base,
        mode: "streaming",
        stage: "verifying",
        attempt: ev.attempt,
        receivedChars: ev.receivedChars || base.receivedChars,
        receivedTokens: ev.receivedTokens || base.receivedTokens,
        coveredSegmentIndex: base.totalSegments || base.coveredSegmentIndex,
        streamingPreview: null,
        verifyingStats: {
          assetsClosed: ev.assetsClosed,
          shotsCount: ev.shotsCount,
          locatorsMapped: ev.locatorsMapped,
          timingWarningsCount: ev.timingWarningsCount,
        },
      };
    case "complete":
      return {
        ...base,
        mode: "streaming",
        stage: "complete",
        coveredSegmentIndex: base.totalSegments,
        streamingPreview: null,
      };
    default:
      return base;
  }
}

export function computePhysicalBreakdownProgress(
  stream: BreakdownLiveStreamState | null,
  completing: boolean,
): number | null {
  if (completing || stream?.stage === "complete") return 100;
  if (
    !stream ||
    stream.mode === "connecting" ||
    stream.mode === "fallback_indeterminate"
  ) {
    return null;
  }
  switch (stream.stage) {
    case "anchored":
      return 8;
    case "thinking":
    case "initializing":
      return Math.min(11, 8 + Math.floor(stream.receivedTokens / 12));
    case "extracting_assets":
      return Math.min(
        25,
        11 +
          stream.latestAssets.length * 3 +
          Math.min(2, Math.floor(stream.receivedTokens / 45)),
      );
    case "planning_l3":
      return Math.min(
        30,
        22 +
          stream.latestL3Segments.length * 2 +
          Math.min(2, Math.floor(stream.receivedTokens / 80)),
      );
    case "staging_shots": {
      const total = Math.max(1, stream.totalSegments);
      const segRatio = Math.min(1, stream.coveredSegmentIndex / total);
      const shotAdvance = Math.min(
        10,
        stream.latestShots.length * 1.5 +
          Math.min(3, stream.receivedTokens / 160),
      );
      return Math.min(90, Math.round(25 + 55 * segRatio + shotAdvance));
    }
    case "repairing":
      return 91;
    case "verifying":
      return stream.verifyingStats?.assetsClosed !== undefined ? 97 : 93;
    default:
      return null;
  }
}

export function sanitizeRestoredDramaStyleModelIds(params: {
  cachedStyle: DramaStyleSpec | undefined;
  initialStyle: DramaStyleSpec;
  hasCachedScenes: boolean;
  userChangedModelFields?: DramaUserChangedModelFields;
  serviceModels: readonly ModelConfig[];
  catalogLoaded?: boolean;
}): {
  style: DramaStyleSpec | undefined;
  restoredUserChangedFields: DramaUserChangedModelFields;
} {
  const {
    cachedStyle,
    initialStyle,
    hasCachedScenes,
    userChangedModelFields,
    serviceModels,
    catalogLoaded,
  } = params;
  if (!cachedStyle) {
    return { style: undefined, restoredUserChangedFields: {} };
  }
  const isCatalogReady = catalogLoaded ?? serviceModels.length > 0;
  if (!isCatalogReady) {
    return {
      style: {
        ...cachedStyle,
        aspectRatio: hasCachedScenes
          ? cachedStyle.aspectRatio
          : initialStyle.aspectRatio,
      },
      restoredUserChangedFields: { ...(userChangedModelFields ?? {}) },
    };
  }
  const restoredUserChangedFields: DramaUserChangedModelFields = {};
  const resolveRestoredField = (
    field: keyof DramaUserChangedModelFields,
    kind: "image" | "video" | "audio",
    filter?: (model: ModelConfig) => boolean,
  ): string | null | undefined => {
    const cachedId = cachedStyle[field] ?? null;
    const explicitUserChoice = Boolean(userChangedModelFields?.[field]);
    const cachedModel = cachedId
      ? serviceModels.find(
          (m) =>
            m.id === cachedId &&
            m.kind === kind &&
            isGenerationModel(m) &&
            (!filter || filter(m)),
        )
      : undefined;
    if (explicitUserChoice && cachedModel) {
      restoredUserChangedFields[field] = true;
      return cachedId;
    }
    if (
      hasCachedScenes &&
      userChangedModelFields !== undefined &&
      cachedModel &&
      modelAvailabilityTier(cachedModel) < 2
    ) {
      const initialId = initialStyle[field];
      const initialModel = initialId
        ? serviceModels.find((m) => m.id === initialId)
        : undefined;
      if (
        !initialModel ||
        modelAvailabilityTier(cachedModel) <=
          modelAvailabilityTier(initialModel)
      ) {
        return cachedId;
      }
    }
    return initialStyle[field];
  };

  return {
    style: {
      ...cachedStyle,
      aspectRatio: hasCachedScenes
        ? cachedStyle.aspectRatio
        : initialStyle.aspectRatio,
      imageModelConfigId: resolveRestoredField("imageModelConfigId", "image"),
      videoModelConfigId: resolveRestoredField("videoModelConfigId", "video"),
      speechModelConfigId: resolveRestoredField(
        "speechModelConfigId",
        "audio",
        (m) => !isMusicModel(m),
      ),
    },
    restoredUserChangedFields,
  };
}

const BREAKDOWN_SCENE_HEADING_RE =
  /^(?:#{1,3}\s*)?(?:\u7b2c\s*[0-9\u4e00-\u9fa5]+\s*\u573a|\u573a(?:\u6b21)?\s*[0-9\-\u4e00-\u9fa5]+|Scene\s+\d+|(?:INT|EXT)\.\s+)/i;

export function computeBreakdownSceneProgress(params: {
  displaySegments: readonly DramaAnchoredSegmentPreview[];
  liveL3Segments: readonly DramaStreamL3SegmentPreview[];
  liveShots: readonly DramaStreamShotPreview[];
  activeSegmentCursorIndex: number;
  coveredSegmentIndex: number;
  vfxCompleting: boolean;
  liveStage: string;
}): { current: number; total: number } {
  const {
    displaySegments,
    liveL3Segments,
    liveShots,
    activeSegmentCursorIndex,
    coveredSegmentIndex,
    vfxCompleting,
    liveStage,
  } = params;
  const headingIndices: number[] = [];
  displaySegments.forEach((seg, idx) => {
    if (
      seg.kind === "scene_heading" ||
      BREAKDOWN_SCENE_HEADING_RE.test(seg.preview.trim())
    ) {
      headingIndices.push(idx);
    }
  });
  if (headingIndices.length === 0) {
    const orderedScenes: string[] = [];
    for (const seg of liveL3Segments) {
      if (seg.sceneId && !orderedScenes.includes(seg.sceneId)) {
        orderedScenes.push(seg.sceneId);
      }
    }
    const total = Math.max(1, orderedScenes.length);
    if (
      vfxCompleting ||
      liveStage === "verifying" ||
      liveStage === "complete"
    ) {
      return { current: total, total };
    }
    const segSceneById = new Map(
      liveL3Segments.map((s) => [s.id, s.sceneId] as const),
    );
    let activeSceneId: string | null = null;
    for (let i = liveShots.length - 1; i >= 0; i--) {
      const sh = liveShots[i]!;
      const candidateSegIds = [
        ...(sh.segmentId ? [sh.segmentId] : []),
        ...(sh.segmentIds ?? []),
      ];
      for (const sid of candidateSegIds) {
        const mapped = segSceneById.get(sid);
        if (mapped) {
          activeSceneId = mapped;
          break;
        }
      }
      if (activeSceneId) break;
      const mNum = /^(\d+-\d+)-\d+/i.exec(sh.number);
      if (mNum && orderedScenes.includes(mNum[1]!)) {
        activeSceneId = mNum[1]!;
        break;
      }
    }
    if (!activeSceneId && activeSegmentCursorIndex >= 0) {
      const cursorSeg = displaySegments[activeSegmentCursorIndex];
      if (cursorSeg && segSceneById.has(cursorSeg.id)) {
        activeSceneId = segSceneById.get(cursorSeg.id) ?? null;
      }
    }
    const scenePos = activeSceneId ? orderedScenes.indexOf(activeSceneId) : -1;
    const cur = scenePos >= 0 ? scenePos + 1 : 1;
    return { current: Math.min(total, Math.max(1, cur)), total };
  }
  const cursor =
    activeSegmentCursorIndex >= 0
      ? activeSegmentCursorIndex
      : Math.max(0, coveredSegmentIndex - 1);
  let current = 1;
  for (let i = 0; i < headingIndices.length; i++) {
    if (cursor >= headingIndices[i]!) {
      current = i + 1;
    }
  }
  if (vfxCompleting || liveStage === "verifying" || liveStage === "complete") {
    current = headingIndices.length;
  }
  return {
    current: Math.min(headingIndices.length, Math.max(1, current)),
    total: headingIndices.length,
  };
}

export function removeExtractedScriptBlock(
  fullText: string,
  block?: string,
): string {
  const target = block?.trim();
  if (!target) return fullText;
  const idx = fullText.indexOf(target);
  if (idx === -1) return fullText;
  const before = fullText.slice(0, idx).trimEnd();
  const after = fullText.slice(idx + target.length).trimStart();
  if (before && after) return `${before}\n\n${after}`;
  return before || after;
}

export function deriveBreakdownVfxPresentation(params: {
  streamState: BreakdownLiveStreamState | null;
  showVfxStage: boolean;
  vfxCompleting: boolean;
  scriptPreviewLines: readonly string[];
  t: Translate;
}) {
  const { streamState, showVfxStage, vfxCompleting, scriptPreviewLines, t } =
    params;
  const liveStage = streamState?.stage ?? "connecting";
  const hasAnchored = Boolean(streamState && streamState.totalSegments > 0);
  const stage1Done = vfxCompleting || hasAnchored;
  const stage1Active = !stage1Done && showVfxStage;
  const stage2Done =
    vfxCompleting ||
    liveStage === "staging_shots" ||
    liveStage === "repairing" ||
    liveStage === "verifying" ||
    liveStage === "complete";
  const stage2Active =
    !stage2Done &&
    hasAnchored &&
    (liveStage === "anchored" ||
      liveStage === "thinking" ||
      liveStage === "initializing" ||
      liveStage === "extracting_assets" ||
      liveStage === "planning_l3");
  const stage3Done =
    vfxCompleting || liveStage === "verifying" || liveStage === "complete";
  const stage3Active =
    !stage3Done &&
    (liveStage === "staging_shots" || liveStage === "repairing");
  const stage4Done = vfxCompleting || liveStage === "complete";
  const stage4Active = !stage4Done && liveStage === "verifying";

  const vfxStages = [
    {
      id: 1,
      label: t("drama.vfx.stage1"),
      isDone: stage1Done,
      isActive: stage1Active,
    },
    {
      id: 2,
      label: t("drama.vfx.stage2"),
      isDone: stage2Done,
      isActive: stage2Active,
    },
    {
      id: 3,
      label: t("drama.vfx.stage3"),
      isDone: stage3Done,
      isActive: stage3Active,
    },
    {
      id: 4,
      label: t("drama.vfx.stage4"),
      isDone: stage4Done,
      isActive: stage4Active,
    },
  ];

  const activeVfxStageLabel = vfxCompleting
    ? t("drama.vfx.doneTag")
    : streamState?.mode === "fallback_indeterminate"
      ? t("drama.vfx.fallbackIndeterminate")
      : !hasAnchored
        ? t("drama.vfx.connecting")
        : liveStage === "thinking"
          ? t("drama.vfx.thinkingStatus")
          : liveStage === "repairing"
            ? t("drama.vfx.repairingStatus", {
                count: Math.max(1, streamState?.repairIssueCount ?? 1),
              })
            : (vfxStages.find((st) => st.isActive)?.label ??
              t("drama.vfx.stage4"));

  const liveAssets = streamState?.latestAssets ?? [];
  const liveL3Segments = streamState?.latestL3Segments ?? [];
  const liveShots = streamState?.latestShots ?? [];
  const displaySegments: DramaAnchoredSegmentPreview[] =
    streamState && streamState.segments.length > 0
      ? streamState.segments
      : scriptPreviewLines.map((ln, idx) => ({
          id: `preview_${idx + 1}`,
          locator: `L${String(idx + 1).padStart(2, "0")}`,
          kind: "pending",
          preview: ln,
        }));

  let activeSegmentCursorIndex = -1;
  if (
    streamState &&
    streamState.segments.length > 0 &&
    !vfxCompleting &&
    liveStage !== "verifying" &&
    liveStage !== "complete"
  ) {
    if (streamState.activeSegmentId) {
      const foundIdx = streamState.segments.findIndex(
        (s) => s.id === streamState.activeSegmentId,
      );
      activeSegmentCursorIndex = foundIdx >= 0 ? foundIdx : 0;
    } else if (streamState.coveredSegmentIndex > 0) {
      activeSegmentCursorIndex = Math.min(
        streamState.segments.length - 1,
        streamState.coveredSegmentIndex - 1,
      );
    } else {
      activeSegmentCursorIndex = 0;
    }
  }

  let liveTelemetryText = "";
  if (streamState) {
    if (streamState.mode === "fallback_indeterminate") {
      liveTelemetryText = t("drama.vfx.fallbackIndeterminate");
    } else if (streamState.totalSegments === 0) {
      liveTelemetryText = t("drama.vfx.connecting");
    } else if (liveStage === "repairing") {
      liveTelemetryText = t("drama.vfx.repairingStatus", {
        count: Math.max(1, streamState.repairIssueCount || 1),
      });
    } else if (
      (liveStage === "verifying" || liveStage === "complete") &&
      streamState.verifyingStats?.assetsClosed !== undefined
    ) {
      liveTelemetryText = t("drama.vfx.verifyingTelemetry", {
        assets: streamState.verifyingStats.assetsClosed,
        locators: streamState.verifyingStats.locatorsMapped ?? 0,
      });
    } else {
      const baseTelemetry = t("drama.vfx.telemetry", {
        covered: streamState.coveredSegmentIndex,
        total: streamState.totalSegments,
        assets: liveAssets.length,
        shots: liveShots.length,
        tokens: streamState.receivedTokens,
      });
      liveTelemetryText =
        streamState.l4TotalSegments > 0
          ? `${t("drama.vfx.l3Progress", {
              done: Math.min(
                streamState.l4TotalSegments,
                streamState.l4CompletedSegments,
              ),
              total: streamState.l4TotalSegments,
            })} · ${baseTelemetry}`
          : baseTelemetry;
    }
  }

  return {
    liveStage,
    hasAnchored,
    vfxStages,
    activeVfxStageLabel,
    liveAssets,
    liveL3Segments,
    liveShots,
    displaySegments,
    activeSegmentCursorIndex,
    liveTelemetryText,
  };
}
