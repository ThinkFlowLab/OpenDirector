import { currentAsset, visibleItems } from "../../backend/creationClient.ts";
import type {
  CanvasItem,
  GenerationSpec,
  ProjectSnapshot,
} from "../../contracts/generated.ts";
import { boundsOfNodes } from "../canvas/geometry.ts";
import { zhCircuitBreakerKeywords } from "../../i18n/messages/zh-CN/drama.ts";
import type { CanvasNode } from "../providers/model.ts";
import type { DramaAspectRatio } from "./dramaTypes.ts";

export type DramaNodeState = "ready" | "pending" | "modified";

export interface DramaWorldBounds {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
  width: number;
  height: number;
  centerX: number;
}

export interface DramaDirectorBarAnchorProjection {
  visible: boolean;
  screenCenterX: number;
  screenAnchorBottomY: number;
  visualScale: number;
}

export interface UnrecoverablePipelineFailureInfo {
  kind: "quota" | "authentication" | "geo_restricted";
  code: string;
  message: string;
  itemId?: string;
}

const WORLD_CLUSTER_TITLE_HEADROOM = 36;
const SCREEN_CLUSTER_TOP_GAP_PX = 14;
const MIN_DIRECTOR_BAR_ZOOM = 0.15;

export function projectDramaDirectorBarAnchor(
  worldBounds: DramaWorldBounds | null | undefined,
  viewport: { x: number; y: number; zoom: number } | null | undefined,
  regionSize?: { width: number; height: number } | null,
): DramaDirectorBarAnchorProjection {
  if (!worldBounds) {
    return {
      visible: false,
      screenCenterX: 0,
      screenAnchorBottomY: 0,
      visualScale: 1,
    };
  }
  const vp = viewport ?? { x: 0, y: 0, zoom: 1 };
  const zoom = Number.isFinite(vp.zoom) && vp.zoom > 0 ? vp.zoom : 1;
  if (zoom < MIN_DIRECTOR_BAR_ZOOM) {
    return {
      visible: false,
      screenCenterX: 0,
      screenAnchorBottomY: 0,
      visualScale: 0.88,
    };
  }

  const screenLeft = worldBounds.minX * zoom + vp.x;
  const screenRight = worldBounds.maxX * zoom + vp.x;
  const screenTop = (worldBounds.minY - WORLD_CLUSTER_TITLE_HEADROOM) * zoom + vp.y;
  const screenBottom = worldBounds.maxY * zoom + vp.y;
  const screenCenterX = worldBounds.centerX * zoom + vp.x;
  const screenAnchorBottomY = screenTop - SCREEN_CLUSTER_TOP_GAP_PX;

  const rawScale = 0.78 + zoom * 0.24;
  const visualScale = Math.max(0.88, Math.min(1.04, Math.round(rawScale * 1000) / 1000));

  if (
    regionSize &&
    regionSize.width > 0 &&
    regionSize.height > 0 &&
    (screenRight < -40 ||
      screenLeft > regionSize.width + 40 ||
      screenBottom < -20 ||
      screenAnchorBottomY - 64 > regionSize.height + 20)
  ) {
    return {
      visible: false,
      screenCenterX,
      screenAnchorBottomY,
      visualScale,
    };
  }

  return {
    visible: true,
    screenCenterX,
    screenAnchorBottomY,
    visualScale,
  };
}

export interface MultiDramaDirectorBarLayoutEntry {
  workflowId: string;
  worldBounds: DramaWorldBounds | null | undefined;
  unscaledWidthPx?: number;
  unscaledHeightPx?: number;
  collapsed?: boolean;
}

const DEFAULT_EXPANDED_BAR_WIDTH_PX = 720;
const DEFAULT_COLLAPSED_BAR_WIDTH_PX = 220;
const DEFAULT_BAR_HEIGHT_PX = 48;
const MULTI_BAR_MIN_SCALE = 0.72;
const MULTI_BAR_H_GAP_PX = 16;
const MULTI_BAR_V_GAP_PX = 12;
const MULTI_BAR_MAX_X_NUDGE_PX = 72;
const MULTI_BAR_TOP_SAFE_Y_PX = 52;

export function resolveMultiDramaDirectorBarLayout(
  entries: readonly MultiDramaDirectorBarLayoutEntry[],
  viewport: { x: number; y: number; zoom: number } | null | undefined,
  regionSize?: { width: number; height: number } | null,
): Record<string, DramaDirectorBarAnchorProjection> {
  const out: Record<string, DramaDirectorBarAnchorProjection> = {};
  if (entries.length === 0) return out;

  interface WorkingBar {
    workflowId: string;
    baseCenterX: number;
    centerX: number;
    bottomY: number;
    scale: number;
    unscaledW: number;
    unscaledH: number;
  }

  const visibleBars: WorkingBar[] = [];
  for (const entry of entries) {
    const base = projectDramaDirectorBarAnchor(
      entry.worldBounds,
      viewport,
      regionSize,
    );
    out[entry.workflowId] = base;
    if (!base.visible || !entry.worldBounds) continue;
    const fallbackW = entry.collapsed
      ? DEFAULT_COLLAPSED_BAR_WIDTH_PX
      : DEFAULT_EXPANDED_BAR_WIDTH_PX;
    const unscaledW =
      entry.unscaledWidthPx && entry.unscaledWidthPx > 40
        ? entry.unscaledWidthPx
        : fallbackW;
    const unscaledH =
      entry.unscaledHeightPx && entry.unscaledHeightPx > 20
        ? entry.unscaledHeightPx
        : DEFAULT_BAR_HEIGHT_PX;
    visibleBars.push({
      workflowId: entry.workflowId,
      baseCenterX: base.screenCenterX,
      centerX: base.screenCenterX,
      bottomY: base.screenAnchorBottomY,
      scale: base.visualScale,
      unscaledW,
      unscaledH,
    });
  }

  if (visibleBars.length <= 1) {
    return out;
  }

  visibleBars.sort(
    (a, b) =>
      a.baseCenterX - b.baseCenterX ||
      a.bottomY - b.bottomY ||
      a.workflowId.localeCompare(b.workflowId),
  );

  for (let i = 0; i < visibleBars.length; i++) {
    for (let j = i + 1; j < visibleBars.length; j++) {
      const a = visibleBars[i]!;
      const b = visibleBars[j]!;
      const maxH = Math.max(a.unscaledH * a.scale, b.unscaledH * b.scale);
      if (Math.abs(a.bottomY - b.bottomY) >= maxH + MULTI_BAR_V_GAP_PX) {
        continue;
      }
      const dx = Math.abs(b.centerX - a.centerX);
      const pairUnscaledHalfSum = (a.unscaledW + b.unscaledW) / 2;
      const currentHalfSum = (a.unscaledW * a.scale + b.unscaledW * b.scale) / 2;
      if (dx < currentHalfSum + MULTI_BAR_H_GAP_PX && pairUnscaledHalfSum > 0) {
        const fitScale = Math.max(
          MULTI_BAR_MIN_SCALE,
          Math.round(((dx - MULTI_BAR_H_GAP_PX) / pairUnscaledHalfSum) * 1000) /
            1000,
        );
        a.scale = Math.min(a.scale, fitScale);
        b.scale = Math.min(b.scale, fitScale);
      }
    }
  }

  for (let pass = 0; pass < 4; pass++) {
    let anyOverlap = false;
    for (let i = 0; i < visibleBars.length; i++) {
      for (let j = i + 1; j < visibleBars.length; j++) {
        const a = visibleBars[i]!;
        const b = visibleBars[j]!;
        const wA = a.unscaledW * a.scale;
        const hA = a.unscaledH * a.scale;
        const wB = b.unscaledW * b.scale;
        const hB = b.unscaledH * b.scale;

        let reqX = (wA + wB) / 2 + MULTI_BAR_H_GAP_PX;
        let dx = b.centerX - a.centerX;
        const topA = a.bottomY - hA;
        const topB = b.bottomY - hB;
        const overlapsY =
          a.bottomY > topB - MULTI_BAR_V_GAP_PX &&
          b.bottomY > topA - MULTI_BAR_V_GAP_PX;
        const overlapsX = Math.abs(dx) < reqX;

        if (!overlapsX || !overlapsY) continue;
        anyOverlap = true;

        const deficitX = reqX - Math.abs(dx);
        const roomLeftA = Math.max(
          0,
          MULTI_BAR_MAX_X_NUDGE_PX - (a.baseCenterX - a.centerX),
        );
        const roomRightB = Math.max(
          0,
          MULTI_BAR_MAX_X_NUDGE_PX - (b.centerX - b.baseCenterX),
        );
        if (deficitX <= roomLeftA + roomRightB + 0.5) {
          const shiftA = Math.min(roomLeftA, deficitX / 2);
          const shiftB = Math.min(roomRightB, deficitX - shiftA);
          const remA = Math.min(roomLeftA - shiftA, deficitX - shiftA - shiftB);
          a.centerX -= shiftA + remA;
          b.centerX += shiftB;
          dx = b.centerX - a.centerX;
        }

        if (Math.abs(dx) < reqX - 0.5) {
          const candidateAboveBottom = a.bottomY - hA - MULTI_BAR_V_GAP_PX;
          if (candidateAboveBottom - hB >= MULTI_BAR_TOP_SAFE_Y_PX) {
            b.bottomY = candidateAboveBottom;
          } else {
            b.bottomY = a.bottomY + hB + MULTI_BAR_V_GAP_PX;
          }
        }
      }
    }
    if (!anyOverlap) break;
  }

  for (const bar of visibleBars) {
    out[bar.workflowId] = {
      visible: true,
      screenCenterX: Math.round(bar.centerX * 100) / 100,
      screenAnchorBottomY: Math.round(bar.bottomY * 100) / 100,
      visualScale: bar.scale,
    };
  }
  return out;
}

function classifyUnrecoverableIssue(
  codeRaw: string | null | undefined,
  messageRaw: string | null | undefined,
  httpStatus?: number | null,
  categoryRaw?: string | null,
): "quota" | "authentication" | "geo_restricted" | null {
  const code = (codeRaw ?? "").trim().toLowerCase();
  const cat = (categoryRaw ?? "").trim().toLowerCase();
  const msg = (messageRaw ?? "").trim();
  const msgLow = msg.toLowerCase();

  if (
    httpStatus === 402 ||
    cat === "quota" ||
    code === "quota" ||
    code === "402" ||
    code === "insufficient_quota" ||
    code === "insufficient_balance" ||
    code === "billing_hard_limit" ||
    zhCircuitBreakerKeywords.quota.some((kw) => msg.includes(kw)) ||
    msgLow.includes("http 402") ||
    msgLow.includes("status 402") ||
    msgLow.includes("payment required") ||
    msgLow.includes("insufficient credits") ||
    msgLow.includes("insufficient quota") ||
    msgLow.includes("insufficient_quota") ||
    msgLow.includes("insufficient balance") ||
    msgLow.includes("quota exceeded") ||
    msgLow.includes("more credits")
  ) {
    return "quota";
  }

  if (
    httpStatus === 401 ||
    cat === "authentication" ||
    code === "authentication" ||
    code === "authentication_failed" ||
    code === "401" ||
    code === "invalid_api_key" ||
    code === "unauthorized" ||
    zhCircuitBreakerKeywords.auth.some((kw) => msg.includes(kw)) ||
    msgLow.includes("http 401") ||
    msgLow.includes("status 401") ||
    msgLow.includes("authentication failed") ||
    msgLow.includes("invalid api key")
  ) {
    return "authentication";
  }

  if (
    code === "geo_restricted" ||
    code === "region_restricted" ||
    zhCircuitBreakerKeywords.geo.some((kw) => msg.includes(kw)) ||
    msgLow.includes("not available in your region") ||
    msgLow.includes("geo restriction") ||
    msgLow.includes("geo_restricted") ||
    msgLow.includes("region restricted") ||
    msgLow.includes("region_restricted")
  ) {
    return "geo_restricted";
  }

  return null;
}

export function detectUnrecoverablePipelineFailure(
  execution:
    | {
        status?: string;
        issue?: { code?: string | null; message?: string | null; itemId?: string | null } | null;
        steps?: ReadonlyArray<{
          itemId: string;
          status: string;
          jobId?: string | null;
          issue?: { code?: string | null; message?: string | null } | null;
        }>;
      }
    | null
    | undefined,
  snapshot?: ProjectSnapshot | null,
): UnrecoverablePipelineFailureInfo | null {
  if (!execution) return null;

  if (execution.issue) {
    const topKind = classifyUnrecoverableIssue(
      execution.issue.code,
      execution.issue.message,
    );
    if (topKind) {
      return {
        kind: topKind,
        code: execution.issue.code ?? topKind,
        message: execution.issue.message ?? topKind,
        ...(execution.issue.itemId ? { itemId: execution.issue.itemId } : {}),
      };
    }
  }

  const jobsById = snapshot?.jobs
    ? new Map(snapshot.jobs.map((j) => [j.id, j]))
    : null;

  for (const step of execution.steps ?? []) {
    if (step.status !== "failed") continue;
    const stepKind = classifyUnrecoverableIssue(
      step.issue?.code,
      step.issue?.message,
    );
    if (stepKind) {
      return {
        kind: stepKind,
        code: step.issue?.code ?? stepKind,
        message: step.issue?.message ?? stepKind,
        itemId: step.itemId,
      };
    }
    const job = step.jobId && jobsById ? jobsById.get(step.jobId) : undefined;
    const details = job?.errorDetails;
    if (details) {
      const jobKind = classifyUnrecoverableIssue(
        details.providerCode,
        details.message,
        details.httpStatus,
        details.category,
      );
      if (jobKind) {
        return {
          kind: jobKind,
          code: details.providerCode ?? details.category ?? jobKind,
          message: details.message,
          itemId: step.itemId,
        };
      }
    }
  }

  return null;
}

function computeSnapshotWorldBounds(
  workflowItemIds: ReadonlySet<string>,
  itemById: ReadonlyMap<string, CanvasItem>,
  liveNodes: readonly CanvasNode[],
): DramaWorldBounds | null {
  const matchingLiveNodes = liveNodes.filter((n) => workflowItemIds.has(n.id));
  if (matchingLiveNodes.length > 0) {
    const rect = boundsOfNodes(matchingLiveNodes, liveNodes);
    if (rect && rect.width > 0 && rect.height > 0) {
      return {
        minX: rect.x,
        minY: rect.y,
        maxX: rect.x + rect.width,
        maxY: rect.y + rect.height,
        width: rect.width,
        height: rect.height,
        centerX: rect.x + rect.width / 2,
      };
    }
  }

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let count = 0;

  for (const id of workflowItemIds) {
    const item = itemById.get(id);
    if (!item) continue;
    let absX = item.position.x;
    let absY = item.position.y;
    let parentId = item.parentId;
    const seen = new Set<string>([item.id]);
    while (parentId && !seen.has(parentId)) {
      seen.add(parentId);
      const parent = itemById.get(parentId);
      if (!parent) break;
      absX += parent.position.x;
      absY += parent.position.y;
      parentId = parent.parentId;
    }
    minX = Math.min(minX, absX);
    minY = Math.min(minY, absY);
    maxX = Math.max(maxX, absX + item.width);
    maxY = Math.max(maxY, absY + item.height);
    count += 1;
  }

  if (count === 0 || !Number.isFinite(minX)) return null;
  return {
    minX,
    minY,
    maxX,
    maxY,
    width: Math.max(1, maxX - minX),
    height: Math.max(1, maxY - minY),
    centerX: (minX + maxX) / 2,
  };
}

export interface DramaDiscoveredShot {
  shotKey: string;
  order: number;
  durationMs: number;
  sceneGroupId: string | null;
  textItemId: string | null;
  imageItemId: string | null;
  videoItemId: string | null;
  audioItemId: string | null;
  imageState: DramaNodeState | null;
  videoState: DramaNodeState | null;
  audioState: DramaNodeState | null;
  imageHasMedia: boolean;
  videoHasMedia: boolean;
  audioHasMedia: boolean;
  isPackedMultiShot?: boolean;
  subShotKeys?: string[];
  subShotNumbers?: string[];
}

export interface DramaSelectedPackedClip {
  shotKey: string;
  clipItemId: string;
  subShotKeys: string[];
  subShotNumbers: string[];
}

export interface DramaRoughCutRef {
  itemId: string;
  editorId: string;
  revision: number;
  title: string;
}

export interface DramaFinalCutRef {
  itemId: string;
  assetId: string | null;
  title: string;
  hasMedia: boolean;
  isPlaceholder: boolean;
}

export interface DramaDiscoveredWorkflow {
  workflowId: string;
  title: string;
  aspectRatio: DramaAspectRatio;
  sceneGroupIds: string[];
  shots: DramaDiscoveredShot[];
  anchorsTotal: number;
  anchorsReady: number;
  anchorFocusItemIds: string[];
  stage1PendingAnchorIds: string[];
  firstFramesTotal: number;
  firstFramesReady: number;
  stage2PendingFrameIds: string[];
  hasSyncableVisual: boolean;
  videosTotal: number;
  videosReady: number;
  audiosTotal: number;
  audiosReady: number;
  selectedShotKeys: string[];
  stage3SelectedPendingIds: string[];
  stage3AllPendingIds: string[];
  allPendingGenerationIds: string[];
  modifiedNodeIds: string[];
  stage4PartialRerunScopeIds: string[];
  stage4ExpectedRunCount: number;
  isProgressive?: boolean;
  unexpandedShotKeys?: string[];
  selectedUnexpandedShotKeys?: string[];
  selectedPackedClips?: DramaSelectedPackedClip[];
  staleShotCount?: number;
  staleShotItemIds?: string[];
  roughCutTimeline: DramaRoughCutRef | null;
  finalCutVideo: DramaFinalCutRef | null;
  worldBounds: DramaWorldBounds | null;
  allWorkflowItemIds: ReadonlySet<string>;
}

const VALID_RATIOS = new Set<DramaAspectRatio>([
  "9:16",
  "16:9",
  "1:1",
  "4:3",
  "3:4",
]);

export function parseDramaItemTags(
  tags: readonly string[] | undefined,
): Record<string, string> {
  const map: Record<string, string> = {};
  if (!tags) return map;
  for (const tag of tags) {
    const colon = tag.indexOf(":");
    if (colon > 0) {
      map[tag.slice(0, colon)] = tag.slice(colon + 1);
    }
  }
  return map;
}

function stripTimedSuffix(title: string): string {
  return title.replace(/\s*·\s*\d+(?:\.\d+)?\s*s$/i, "").trim() || title;
}

function sameParameters(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

function classifyGenerationItem(
  snapshot: ProjectSnapshot,
  item: CanvasItem,
  itemById: ReadonlyMap<string, CanvasItem>,
  specById: ReadonlyMap<string, GenerationSpec>,
  liveNodeById: ReadonlyMap<string, CanvasNode>,
): { state: DramaNodeState; hasMedia: boolean; runnable: boolean } {
  if (item.binding.role === "material") {
    const hasMedia = Boolean(currentAsset(snapshot, item));
    return {
      state: hasMedia ? "ready" : "pending",
      hasMedia,
      runnable: false,
    };
  }
  if (item.binding.role !== "generation") {
    return { state: "ready", hasMedia: false, runnable: false };
  }

  const spec = specById.get(item.binding.objectRef.id);
  const adoptedAsset = currentAsset(snapshot, item);
  const runnable = !item.locked && Boolean(spec);
  if (!spec || !adoptedAsset || !spec.currentResultId) {
    return { state: "pending", hasMedia: Boolean(adoptedAsset), runnable };
  }

  const liveNode = liveNodeById.get(item.id);
  if (
    liveNode &&
    typeof liveNode.data.prompt === "string" &&
    liveNode.data.prompt.trim() !== spec.prompt.trim()
  ) {
    return { state: "modified", hasMedia: true, runnable };
  }

  const result = snapshot.results.find((r) => r.id === spec.currentResultId);
  const job = result
    ? snapshot.jobs.find((j) => j.id === result.jobId)
    : undefined;
  if (!job || job.status !== "succeeded") {
    return { state: "ready", hasMedia: true, runnable };
  }

  const jobSpec = job.inputSnapshot?.spec;
  if (
    jobSpec &&
    (jobSpec.prompt !== spec.prompt ||
      !sameParameters(jobSpec.parameters, spec.parameters) ||
      job.inputSnapshot.model?.modelConfigId !== spec.modelConfigId)
  ) {
    return { state: "modified", hasMedia: true, runnable };
  }

  const activeFollowRefs = snapshot.references.filter(
    (ref) =>
      ref.active &&
      ref.targetSpecId === spec.id &&
      ref.binding === "follow_current",
  );
  const jobRefsById = new Map(
    (job.inputSnapshot?.references ?? []).map((jr) => [
      jr.referenceId,
      jr.asset.assetId,
    ]),
  );

  for (const ref of activeFollowRefs) {
    const recordedAssetId = jobRefsById.get(ref.id);
    if (!recordedAssetId) {
      return { state: "modified", hasMedia: true, runnable };
    }
    const sourceId = "id" in ref.source ? ref.source.id : undefined;
    const sourceItem = sourceId ? itemById.get(sourceId) : undefined;
    const currentUpstreamAssetId = sourceItem
      ? currentAsset(snapshot, sourceItem)?.id
      : undefined;
    if (currentUpstreamAssetId && currentUpstreamAssetId !== recordedAssetId) {
      return { state: "modified", hasMedia: true, runnable };
    }
  }

  return { state: "ready", hasMedia: true, runnable };
}

export function discoverDramaWorkflows(
  snapshot: ProjectSnapshot | null | undefined,
  liveNodes: readonly CanvasNode[] = [],
  selectedNodeIds: readonly string[] = [],
): DramaDiscoveredWorkflow[] {
  if (!snapshot?.canvasItems?.length) return [];

  const visible = visibleItems(snapshot);
  const itemById = new Map(snapshot.canvasItems.map((item) => [item.id, item]));
  const specById = new Map(
    snapshot.generationSpecs.map((spec) => [spec.id, spec]),
  );
  const liveNodeById = new Map(liveNodes.map((node) => [node.id, node]));
  const selectedSet = new Set(selectedNodeIds);

  const itemsByWorkflow = new Map<
    string,
    Array<{ item: CanvasItem; tags: Record<string, string> }>
  >();

  for (const item of snapshot.canvasItems) {
    if (!visible.has(item.id)) continue;
    const tags = parseDramaItemTags(item.tags);
    const wfId = tags.drama;
    if (!wfId || !tags["drama-role"]) continue;
    let bucket = itemsByWorkflow.get(wfId);
    if (!bucket) {
      bucket = [];
      itemsByWorkflow.set(wfId, bucket);
    }
    bucket.push({ item, tags });
  }

  const workflows: DramaDiscoveredWorkflow[] = [];

  for (const [workflowId, entries] of itemsByWorkflow) {
    const hasWorkbenchNodes = entries.some(({ tags }) =>
      [
        "shot-image",
        "shot-video",
        "shot-audio",
        "character-anchor",
        "subject",
        "scene",
        "prop",
      ].includes(tags["drama-role"] ?? ""),
    );
    if (!hasWorkbenchNodes) continue;

    const allWorkflowItemIds = new Set(entries.map((e) => e.item.id));
    let title = `Drama ${workflowId.slice(0, 6)}`;
    let aspectRatio: DramaAspectRatio = "9:16";
    const sceneGroupIds: string[] = [];
    let roughCutTimeline: DramaRoughCutRef | null = null;
    let finalCutPlaceholderItem: CanvasItem | null = null;

    const anchorGroups = new Map<
      string,
      {
        subjectItem?: CanvasItem;
        mediaItem?: CanvasItem;
      }
    >();
    const anchorFocusItemIds: string[] = [];
    const stage1PendingAnchorIds: string[] = [];
    const pendingAnchorSet = new Set<string>();
    const modifiedNodeIds: string[] = [];

    interface MutableShot {
      shotKey: string;
      order: number;
      durationMs: number;
      sceneGroupId: string | null;
      isProgressive: boolean;
      isPackedMultiShot: boolean;
      subShotKeys: string[];
      subShotNumbers: string[];
      pinnedRevs: Record<string, number>;
      textItem?: CanvasItem;
      imageItem?: CanvasItem;
      videoItem?: CanvasItem;
      audioItem?: CanvasItem;
    }
    const shotMap = new Map<string, MutableShot>();
    let workflowIsProgressive = false;
    const liveAssetRevisionByKey = new Map<string, number>();

    for (const { item, tags } of entries) {
      const rawAspect = tags["drama-aspect"] as DramaAspectRatio | undefined;
      if (rawAspect && VALID_RATIOS.has(rawAspect)) {
        aspectRatio = rawAspect;
      }
      if (tags["drama-progressive"] === "1" || tags["drama-mode"] === "progressive_workflow") {
        workflowIsProgressive = true;
      }
      if (tags["drama-title"] && title.startsWith("Drama ")) {
        title = tags["drama-title"].trim() || title;
      }
      const role = tags["drama-role"];
      if (role === "overview") {
        title = stripTimedSuffix(item.title);
      } else if (role === "scene-group") {
        sceneGroupIds.push(item.id);
      } else if (role === "final-cut-placeholder" && item.kind === "video") {
        finalCutPlaceholderItem = item;
      } else if (role === "rough-cut" && item.binding.role === "editor") {
        const targetEditorId = item.binding.objectRef.id;
        const tlDoc = snapshot.editorDocuments.find(
          (doc) => doc.id === targetEditorId && doc.kind === "timeline",
        );
        if (tlDoc) {
          roughCutTimeline = {
            itemId: item.id,
            editorId: tlDoc.id,
            revision: tlDoc.revision,
            title: item.title,
          };
        }
      } else if (
        role === "subject" ||
        role === "character-anchor" ||
        role === "scene" ||
        role === "prop"
      ) {
        anchorFocusItemIds.push(item.id);
        const assetKey = tags["drama-asset"] || item.id;
        let grp = anchorGroups.get(assetKey);
        if (!grp) {
          grp = {};
          anchorGroups.set(assetKey, grp);
        }
        if (role === "subject") {
          grp.subjectItem = item;
          if (item.binding.role === "editor") {
            const subjEditorId = item.binding.objectRef.id;
            const sDoc = snapshot.editorDocuments.find(
              (d) => d.id === subjEditorId && d.kind === "subject",
            );
            if (sDoc) {
              liveAssetRevisionByKey.set(assetKey, sDoc.revision);
            }
          }
        } else {
          grp.mediaItem = item;
          const linkedSubjDocId = tags["drama-subject-doc"];
          if (linkedSubjDocId) {
            const sDoc = snapshot.editorDocuments.find(
              (d) => d.id === linkedSubjDocId && d.kind === "subject",
            );
            if (sDoc) {
              liveAssetRevisionByKey.set(assetKey, sDoc.revision);
            }
          }
          const status = classifyGenerationItem(
            snapshot,
            item,
            itemById,
            specById,
            liveNodeById,
          );
          if (status.runnable && status.state !== "ready") {
            stage1PendingAnchorIds.push(item.id);
            pendingAnchorSet.add(item.id);
          }
          if (status.runnable && status.state === "modified") {
            modifiedNodeIds.push(item.id);
          }
        }
      } else if (
        role === "shot-text" ||
        role === "shot-image" ||
        role === "shot-video" ||
        role === "shot-audio"
      ) {
        const shotKey = tags["drama-shot"] || item.id;
        const parsedOrder = Number.parseFloat(tags["drama-order"] ?? "");
        const parsedDur = Number.parseInt(tags["drama-duration-ms"] ?? "", 10);
        let shot = shotMap.get(shotKey);
        if (!shot) {
          shot = {
            shotKey,
            order: Number.isFinite(parsedOrder) ? parsedOrder : 9999,
            durationMs: Number.isFinite(parsedDur) ? parsedDur : 4000,
            sceneGroupId: item.parentId ?? null,
            isProgressive: false,
            isPackedMultiShot: false,
            subShotKeys: [],
            subShotNumbers: [],
            pinnedRevs: {},
          };
          shotMap.set(shotKey, shot);
        }
        if (tags["drama-progressive"] === "1") {
          shot.isProgressive = true;
          workflowIsProgressive = true;
        }
        if (tags["drama-packed"] === "1") {
          shot.isPackedMultiShot = true;
        }
        const parsedSubKeys = (tags["drama-subshots"] ?? "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        if (parsedSubKeys.length > 0) {
          shot.subShotKeys = parsedSubKeys;
          if (parsedSubKeys.length > 1) shot.isPackedMultiShot = true;
        }
        const parsedSubNums = (tags["drama-subshot-nums"] ?? "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        if (parsedSubNums.length > 0) {
          shot.subShotNumbers = parsedSubNums;
          if (parsedSubNums.length > 1) shot.isPackedMultiShot = true;
        }
        for (const rawTag of item.tags ?? []) {
          if (!rawTag.startsWith("drama-pinned-rev:")) continue;
          const revPayload = rawTag.slice("drama-pinned-rev:".length);
          for (const pair of revPayload.split(",")) {
            const atIdx = pair.lastIndexOf("@");
            if (atIdx > 0) {
              const ak = pair.slice(0, atIdx).trim();
              const rv = Number.parseInt(pair.slice(atIdx + 1), 10);
              if (ak && Number.isFinite(rv) && rv >= 1) {
                shot.pinnedRevs[ak] = rv;
              }
            }
          }
        }
        if (Number.isFinite(parsedOrder)) shot.order = parsedOrder;
        if (Number.isFinite(parsedDur)) shot.durationMs = parsedDur;
        if (item.parentId) shot.sceneGroupId = item.parentId;
        if (role === "shot-text") shot.textItem = item;
        else if (role === "shot-image") shot.imageItem = item;
        else if (role === "shot-video") shot.videoItem = item;
        else if (role === "shot-audio") shot.audioItem = item;
      }
    }

    let anchorsReady = 0;
    for (const grp of anchorGroups.values()) {
      let ready = false;
      if (grp.mediaItem) {
        ready = Boolean(currentAsset(snapshot, grp.mediaItem));
      } else if (grp.subjectItem && grp.subjectItem.binding.role === "editor") {
        const subjEditorId = grp.subjectItem.binding.objectRef.id;
        const subjDoc = snapshot.editorDocuments.find(
          (
            d,
          ): d is Extract<
            ProjectSnapshot["editorDocuments"][number],
            { kind: "subject" }
          > => d.id === subjEditorId && d.kind === "subject",
        );
        ready = Boolean(subjDoc?.data.main?.assetId);
      }
      if (ready) anchorsReady += 1;
    }

    const orderedMutableShots = [...shotMap.values()].sort(
      (a, b) => a.order - b.order || a.shotKey.localeCompare(b.shotKey),
    );

    const shots: DramaDiscoveredShot[] = [];
    const stage2PendingFrameIds: string[] = [];
    const stage3SelectedPendingIds: string[] = [];
    const stage3AllPendingIds: string[] = [];
    const selectedShotKeys: string[] = [];
    const selectedModifiedNodeIds: string[] = [];
    const requiredUpstreamByNode = new Map<string, string[]>();
    const unexpandedShotKeys: string[] = [];
    const selectedUnexpandedShotKeys: string[] = [];
    const selectedPackedClips: DramaSelectedPackedClip[] = [];
    const staleShotItemIds: string[] = [];
    let staleShotCount = 0;

    let firstFramesTotal = 0;
    let firstFramesReady = 0;
    let videosTotal = 0;
    let videosReady = 0;
    let audiosTotal = 0;
    let audiosReady = 0;
    let hasSyncableVisual = false;

    const pushUnique = (list: string[], id: string) => {
      if (!list.includes(id)) list.push(id);
    };

    const unreadyUpstreamAnchorsFor = (genItem: CanvasItem): string[] => {
      if (genItem.binding.role !== "generation") return [];
      const specId = genItem.binding.objectRef.id;
      const out: string[] = [];
      for (const ref of snapshot.references) {
        if (
          ref.active &&
          ref.targetSpecId === specId &&
          ref.binding === "follow_current" &&
          "id" in ref.source &&
          pendingAnchorSet.has(ref.source.id)
        ) {
          pushUnique(out, ref.source.id);
        }
      }
      return out;
    };

    for (const rawShot of orderedMutableShots) {
      const imgStatus = rawShot.imageItem
        ? classifyGenerationItem(
            snapshot,
            rawShot.imageItem,
            itemById,
            specById,
            liveNodeById,
          )
        : null;
      const vidStatus = rawShot.videoItem
        ? classifyGenerationItem(
            snapshot,
            rawShot.videoItem,
            itemById,
            specById,
            liveNodeById,
          )
        : null;
      const audStatus = rawShot.audioItem
        ? classifyGenerationItem(
            snapshot,
            rawShot.audioItem,
            itemById,
            specById,
            liveNodeById,
          )
        : null;

      if (rawShot.imageItem && imgStatus) {
        firstFramesTotal += 1;
        if (imgStatus.hasMedia) {
          firstFramesReady += 1;
          hasSyncableVisual = true;
        }
        if (imgStatus.runnable) {
          const upAnchors = unreadyUpstreamAnchorsFor(rawShot.imageItem);
          if (upAnchors.length > 0) {
            requiredUpstreamByNode.set(rawShot.imageItem.id, upAnchors);
          }
          if (imgStatus.state !== "ready") {
            for (const upId of upAnchors) {
              pushUnique(stage2PendingFrameIds, upId);
            }
            pushUnique(stage2PendingFrameIds, rawShot.imageItem.id);
          }
          if (imgStatus.state === "modified") {
            pushUnique(modifiedNodeIds, rawShot.imageItem.id);
          }
        }
      }

      if (rawShot.videoItem && vidStatus) {
        videosTotal += 1;
        if (vidStatus.hasMedia) {
          videosReady += 1;
          hasSyncableVisual = true;
        }
        if (vidStatus.runnable) {
          const vidDeps: string[] = [];
          if (
            rawShot.imageItem &&
            imgStatus?.runnable &&
            (!imgStatus.hasMedia || imgStatus.state === "modified")
          ) {
            for (const upId of unreadyUpstreamAnchorsFor(rawShot.imageItem)) {
              pushUnique(vidDeps, upId);
            }
            pushUnique(vidDeps, rawShot.imageItem.id);
          } else if (!rawShot.imageItem) {
            for (const upId of unreadyUpstreamAnchorsFor(rawShot.videoItem)) {
              pushUnique(vidDeps, upId);
            }
          }
          if (vidDeps.length > 0) {
            requiredUpstreamByNode.set(rawShot.videoItem.id, vidDeps);
          }
          const invalidatedByModifiedFrame = Boolean(
            vidStatus.hasMedia && imgStatus?.state === "modified",
          );
          if (vidStatus.state === "modified" || invalidatedByModifiedFrame) {
            pushUnique(modifiedNodeIds, rawShot.videoItem.id);
          }
        }
      } else if ((rawShot.isProgressive || workflowIsProgressive) && rawShot.imageItem) {
        videosTotal += 1;
        unexpandedShotKeys.push(rawShot.shotKey);
      }

      if (Object.keys(rawShot.pinnedRevs).length > 0) {
        const isStale = Object.entries(rawShot.pinnedRevs).some(
          ([ak, pinnedRev]) =>
            (liveAssetRevisionByKey.get(ak) ?? pinnedRev) > pinnedRev,
        );
        if (isStale) {
          staleShotCount += 1;
          const focusId =
            rawShot.imageItem?.id ??
            rawShot.videoItem?.id ??
            rawShot.textItem?.id;
          if (focusId) pushUnique(staleShotItemIds, focusId);
        }
      }

      if (rawShot.audioItem && audStatus) {
        audiosTotal += 1;
        if (audStatus.hasMedia) audiosReady += 1;
        if (audStatus.runnable) {
          if (audStatus.state === "modified") {
            pushUnique(modifiedNodeIds, rawShot.audioItem.id);
          }
        }
      }

      const shotSelected = Boolean(
        (rawShot.sceneGroupId && selectedSet.has(rawShot.sceneGroupId)) ||
          (rawShot.textItem && selectedSet.has(rawShot.textItem.id)) ||
          (rawShot.imageItem && selectedSet.has(rawShot.imageItem.id)) ||
          (rawShot.videoItem && selectedSet.has(rawShot.videoItem.id)) ||
          (rawShot.audioItem && selectedSet.has(rawShot.audioItem.id)),
      );
      if (shotSelected) {
        selectedShotKeys.push(rawShot.shotKey);
        const packedClipTarget =
          rawShot.videoItem ?? rawShot.imageItem ?? rawShot.textItem ?? null;
        if (rawShot.isPackedMultiShot && packedClipTarget) {
          selectedPackedClips.push({
            shotKey: rawShot.shotKey,
            clipItemId: packedClipTarget.id,
            subShotKeys: rawShot.subShotKeys,
            subShotNumbers: rawShot.subShotNumbers,
          });
        }
        if (
          (rawShot.isProgressive || workflowIsProgressive) &&
          !rawShot.videoItem &&
          rawShot.imageItem
        ) {
          selectedUnexpandedShotKeys.push(rawShot.shotKey);
        }
        if (
          rawShot.imageItem &&
          modifiedNodeIds.includes(rawShot.imageItem.id)
        ) {
          pushUnique(selectedModifiedNodeIds, rawShot.imageItem.id);
        }
        if (
          rawShot.videoItem &&
          modifiedNodeIds.includes(rawShot.videoItem.id)
        ) {
          pushUnique(selectedModifiedNodeIds, rawShot.videoItem.id);
        }
        if (
          rawShot.audioItem &&
          modifiedNodeIds.includes(rawShot.audioItem.id)
        ) {
          pushUnique(selectedModifiedNodeIds, rawShot.audioItem.id);
        }
      }

      const videoNeedsRun = Boolean(
        rawShot.videoItem && vidStatus?.runnable && vidStatus.state !== "ready",
      );
      const audioNeedsRun = Boolean(
        rawShot.audioItem && audStatus?.runnable && audStatus.state !== "ready",
      );

      if (videoNeedsRun || audioNeedsRun) {
        if (
          videoNeedsRun &&
          rawShot.imageItem &&
          imgStatus?.runnable &&
          !imgStatus.hasMedia
        ) {
          for (const upId of unreadyUpstreamAnchorsFor(rawShot.imageItem)) {
            pushUnique(stage3AllPendingIds, upId);
            if (shotSelected) pushUnique(stage3SelectedPendingIds, upId);
          }
          pushUnique(stage3AllPendingIds, rawShot.imageItem.id);
          if (shotSelected) {
            pushUnique(stage3SelectedPendingIds, rawShot.imageItem.id);
          }
        } else if (videoNeedsRun && !rawShot.imageItem && rawShot.videoItem) {
          for (const upId of unreadyUpstreamAnchorsFor(rawShot.videoItem)) {
            pushUnique(stage3AllPendingIds, upId);
            if (shotSelected) pushUnique(stage3SelectedPendingIds, upId);
          }
        }
        if (videoNeedsRun && rawShot.videoItem) {
          pushUnique(stage3AllPendingIds, rawShot.videoItem.id);
          if (shotSelected) {
            pushUnique(stage3SelectedPendingIds, rawShot.videoItem.id);
          }
        }
        if (audioNeedsRun && rawShot.audioItem) {
          pushUnique(stage3AllPendingIds, rawShot.audioItem.id);
          if (shotSelected) {
            pushUnique(stage3SelectedPendingIds, rawShot.audioItem.id);
          }
        }
      }

      shots.push({
        shotKey: rawShot.shotKey,
        order: rawShot.order,
        durationMs: rawShot.durationMs,
        sceneGroupId: rawShot.sceneGroupId,
        textItemId: rawShot.textItem?.id ?? null,
        imageItemId: rawShot.imageItem?.id ?? null,
        videoItemId: rawShot.videoItem?.id ?? null,
        audioItemId: rawShot.audioItem?.id ?? null,
        imageState: imgStatus?.state ?? null,
        videoState: vidStatus?.state ?? null,
        audioState: audStatus?.state ?? null,
        imageHasMedia: imgStatus?.hasMedia ?? false,
        videoHasMedia: vidStatus?.hasMedia ?? false,
        audioHasMedia: audStatus?.hasMedia ?? false,
        isPackedMultiShot: rawShot.isPackedMultiShot,
        subShotKeys: rawShot.subShotKeys,
        subShotNumbers: rawShot.subShotNumbers,
      });
    }

    const stage4PartialRerunScopeIds: string[] = [];
    const targetModifiedBase =
      selectedModifiedNodeIds.length > 0
        ? selectedModifiedNodeIds
        : modifiedNodeIds;

    if (targetModifiedBase.length > 0) {
      for (const id of targetModifiedBase) {
        for (const depId of requiredUpstreamByNode.get(id) ?? []) {
          pushUnique(stage4PartialRerunScopeIds, depId);
        }
        pushUnique(stage4PartialRerunScopeIds, id);
      }
    } else if (stage3SelectedPendingIds.length > 0) {
      for (const id of stage3SelectedPendingIds) {
        pushUnique(stage4PartialRerunScopeIds, id);
      }
    }
    const stage4ExpectedRunCount = stage4PartialRerunScopeIds.length;

    let finalCutVideo: DramaFinalCutRef | null = null;
    if (roughCutTimeline) {
      const assetsById = new Map(snapshot.assets.map((a) => [a.id, a]));
      for (let i = snapshot.canvasItems.length - 1; i >= 0; i--) {
        const candidate = snapshot.canvasItems[i]!;
        if (
          !visible.has(candidate.id) ||
          candidate.kind !== "video" ||
          candidate.binding.role !== "material"
        ) {
          continue;
        }
        const asset = assetsById.get(candidate.binding.objectRef.assetId);
        if (
          asset?.provenance.source === "rendered" &&
          asset.provenance.editorDocumentId === roughCutTimeline.editorId &&
          (!asset.provenance.sourceItemId ||
            asset.provenance.sourceItemId === roughCutTimeline.itemId)
        ) {
          finalCutVideo = {
            itemId: candidate.id,
            assetId: asset.id,
            title: candidate.title,
            hasMedia: true,
            isPlaceholder: false,
          };
          allWorkflowItemIds.add(candidate.id);
          break;
        }
      }
    }
    if (!finalCutVideo && finalCutPlaceholderItem) {
      const matAsset = currentAsset(snapshot, finalCutPlaceholderItem);
      finalCutVideo = {
        itemId: finalCutPlaceholderItem.id,
        assetId: matAsset?.id ?? null,
        title: finalCutPlaceholderItem.title,
        hasMedia: Boolean(matAsset),
        isPlaceholder: !matAsset,
      };
    }

    if (finalCutVideo?.title) {
      const finalCutStem = finalCutVideo.title
        .replace(/\s*\u00b7\s*(?:\u6210\u7247|Final Cut)\s*$/i, "")
        .trim();
      if (finalCutStem && finalCutStem !== finalCutVideo.title.trim()) {
        title = finalCutStem;
      }
    }

    const allPendingGenerationIds: string[] = [];
    for (const id of stage1PendingAnchorIds) pushUnique(allPendingGenerationIds, id);
    for (const id of stage2PendingFrameIds) pushUnique(allPendingGenerationIds, id);
    for (const id of stage3AllPendingIds) pushUnique(allPendingGenerationIds, id);

    const worldBounds = computeSnapshotWorldBounds(
      allWorkflowItemIds,
      itemById,
      liveNodes,
    );

    workflows.push({
      workflowId,
      title,
      aspectRatio,
      sceneGroupIds,
      shots,
      anchorsTotal: anchorGroups.size,
      anchorsReady,
      anchorFocusItemIds,
      stage1PendingAnchorIds,
      firstFramesTotal,
      firstFramesReady,
      stage2PendingFrameIds,
      hasSyncableVisual: hasSyncableVisual || roughCutTimeline !== null,
      videosTotal,
      videosReady,
      audiosTotal,
      audiosReady,
      selectedShotKeys,
      stage3SelectedPendingIds,
      stage3AllPendingIds,
      allPendingGenerationIds,
      modifiedNodeIds,
      stage4PartialRerunScopeIds,
      stage4ExpectedRunCount,
      isProgressive: workflowIsProgressive,
      unexpandedShotKeys,
      selectedUnexpandedShotKeys,
      selectedPackedClips,
      staleShotCount,
      staleShotItemIds,
      roughCutTimeline,
      finalCutVideo,
      worldBounds,
      allWorkflowItemIds,
    });
  }

  return workflows;
}
