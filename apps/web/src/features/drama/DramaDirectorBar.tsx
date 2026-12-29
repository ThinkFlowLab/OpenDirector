import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { errorMessage } from "../../backend/api.ts";
import type { ModelConfig } from "../../backend/rules.ts";
import type { ProjectSnapshot } from "../../contracts/generated.ts";
import { useT } from "../../i18n/I18nProvider.tsx";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import type {
  PipelineCachePolicy,
  PipelineControlAction,
  PipelineExecution,
} from "../canvas/workspace/useWorkspaceGeneration.ts";
import type { CanvasNode } from "../providers/model.ts";
import { modelAvailabilityTier } from "../providers/modelResolution.ts";
import {
  bindStoryboardWorkflowModels,
  expandStoryboardShots,
  querySelectionPipelinePlan,
  renderStoryboardFinalCut,
  syncStoryboardTimeline,
  unpackStoryboardClip,
} from "./dramaApi.ts";
import type { DramaPipelinePlanResult } from "./dramaTypes.ts";
import {
  detectUnrecoverablePipelineFailure,
  discoverDramaWorkflows,
  projectDramaDirectorBarAnchor,
  resolveMultiDramaDirectorBarLayout,
  type DramaDirectorBarAnchorProjection,
  type DramaDiscoveredWorkflow,
  type DramaRoughCutRef,
} from "./dramaWorkflowDiscovery.ts";
import "./drama-director-bar.css";

const COLLAPSED_PREF_KEY = "opendirector.drama.directorBar.collapsed";

function readCollapsedPreference(): boolean {
  try {
    return localStorage.getItem(COLLAPSED_PREF_KEY) === "true";
  } catch {
    return false;
  }
}

function writeCollapsedPreference(collapsed: boolean): void {
  try {
    localStorage.setItem(COLLAPSED_PREF_KEY, collapsed ? "true" : "false");
  } catch {
    return;
  }
}

export interface DramaAutopilotLaunchRequest {
  workflowId: string;
  nonce: number;
  initialGenerationItemIds?: readonly string[];
}

export interface DramaDirectorBarProps {
  projectId: string;
  projectInstallVersion?: number;
  snapshot: ProjectSnapshot | null | undefined;
  snapshotVersion?: number;
  liveNodes: readonly CanvasNode[];
  selectedNodeIds: readonly string[];
  models?: readonly ModelConfig[];
  readOnly?: boolean;
  viewport?: { x: number; y: number; zoom: number } | null;
  regionSize?: { width: number; height: number } | null;
  viewportMoving?: boolean;
  autopilotRequest?: DramaAutopilotLaunchRequest | null;
  activePipeline?: PipelineExecution | null;
  pipelineControlBusy?: boolean;
  onRunSelectionPipeline: (
    itemIds: readonly string[],
    cachePolicy?: PipelineCachePolicy,
    onAccepted?: (executionId: string) => void,
  ) => Promise<void>;
  onControlPipeline?: (
    executionId: string,
    action: PipelineControlAction,
  ) => Promise<boolean>;
  onOpenPipelineDrawer?: () => void;
  onSelectAndFocus: (nodeIds: readonly string[]) => void;
  onFocusItems?: (nodeIds: readonly string[]) => void;
  onPersistCanvas: () => Promise<boolean>;
  onRefreshCanvasFromBackend: (
    focusItemId?: string,
    minEventCursor?: number,
  ) => Promise<void>;
  onOpenTimelineEditor: (timeline: DramaRoughCutRef) => Promise<void>;
  onNotify: (message: string, options?: { error?: boolean }) => void;
}

interface DramaDirectorBarCardProps extends DramaDirectorBarProps {
  activeWorkflow: DramaDiscoveredWorkflow;
  resolvedProjection?: DramaDirectorBarAnchorProjection | null;
  onMeasureBarSize?: (
    workflowId: string,
    size: { width: number; height: number; collapsed: boolean },
  ) => void;
}

function DramaDirectorBarCard({
  activeWorkflow,
  resolvedProjection = null,
  onMeasureBarSize,
  projectId,
  projectInstallVersion = 0,
  snapshot,
  snapshotVersion,
  liveNodes,
  models,
  readOnly = false,
  viewport = null,
  regionSize: explicitRegionSize = null,
  viewportMoving = false,
  autopilotRequest = null,
  activePipeline,
  pipelineControlBusy = false,
  onRunSelectionPipeline,
  onControlPipeline,
  onOpenPipelineDrawer,
  onSelectAndFocus,
  onFocusItems,
  onPersistCanvas,
  onRefreshCanvasFromBackend,
  onOpenTimelineEditor,
  onNotify,
}: DramaDirectorBarCardProps) {
  const t = useT();
  const [barElement, setBarElement] = useState<HTMLElement | null>(null);
  const [measuredRegion, setMeasuredRegion] = useState<{
    width: number;
    height: number;
  } | null>(null);
  const [collapsed, setCollapsed] = useState(readCollapsedPreference);
  const [menuOpen, setMenuOpen] = useState(false);
  const [syncingTimeline, setSyncingTimeline] = useState(false);
  const [renderingCut, setRenderingCut] = useState(false);
  const [unpackingClip, setUnpackingClip] = useState(false);
  const [stageRunning, setStageRunning] = useState(false);
  const [autopilotRun, setAutopilotRun] = useState<{
    executionId: string;
    resumedFrom?: PipelineExecution;
  } | null>(null);
  const [pendingStageKey, setPendingStageKey] = useState<
    "s1" | "s2" | "s3" | "s4" | "autopilot" | null
  >(null);
  const [compiledPlans, setCompiledPlans] = useState<
    Readonly<Record<string, DramaPipelinePlanResult>>
  >({});

  const mountedRef = useRef(true);
  const activeProjectRef = useRef({ projectId, projectInstallVersion });
  activeProjectRef.current = { projectId, projectInstallVersion };
  const opSeqRef = useRef(0);
  const syncAbortRef = useRef<AbortController | null>(null);
  const renderAbortRef = useRef<AbortController | null>(null);
  const handledAutopilotNonceRef = useRef<number>(0);
  const finalizedExecutionIdRef = useRef<string | null>(null);
  const circuitBrokenExecIdsRef = useRef<Set<string>>(new Set());
  const userMovedViewportRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      syncAbortRef.current?.abort();
      renderAbortRef.current?.abort();
    };
  }, []);

  useLayoutEffect(() => {
    if (!barElement || typeof ResizeObserver === "undefined") return;
    const host =
      typeof barElement.closest === "function"
        ? barElement.closest(".cw-canvas-region")
        : null;
    if (!host) return;
    const measure = () => {
      const rect = host.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setMeasuredRegion((cur) =>
          cur && cur.width === rect.width && cur.height === rect.height
            ? cur
            : { width: rect.width, height: rect.height },
        );
      }
      if (onMeasureBarSize) {
        const unscaledW = barElement.offsetWidth;
        const unscaledH = barElement.offsetHeight;
        if (unscaledW > 0 && unscaledH > 0) {
          onMeasureBarSize(activeWorkflow.workflowId, {
            width: unscaledW,
            height: unscaledH,
            collapsed,
          });
        }
      }
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    observer.observe(barElement);
    return () => observer.disconnect();
  }, [activeWorkflow.workflowId, barElement, collapsed, onMeasureBarSize]);

  useEffect(() => {
    opSeqRef.current += 1;
    syncAbortRef.current?.abort();
    syncAbortRef.current = null;
    renderAbortRef.current?.abort();
    renderAbortRef.current = null;
    setSyncingTimeline(false);
    setRenderingCut(false);
    setUnpackingClip(false);
    setStageRunning(false);
    setAutopilotRun(null);
    setPendingStageKey(null);
    setMenuOpen(false);
    setCompiledPlans({});
    circuitBrokenExecIdsRef.current.clear();
    userMovedViewportRef.current = false;
  }, [projectId, projectInstallVersion]);

  useEffect(() => {
    if (viewportMoving && (autopilotRun || renderingCut)) {
      userMovedViewportRef.current = true;
    }
  }, [viewportMoving, autopilotRun, renderingCut]);

  useEffect(() => {
    if (!autopilotRun && !renderingCut) return;
    if (
      typeof document === "undefined" ||
      typeof document.addEventListener !== "function"
    ) {
      return;
    }
    const markUserInteraction = (event: Event) => {
      const target = event.target as { closest?: (sel: string) => unknown } | null;
      if (target && typeof target.closest === "function") {
        if (target.closest(".cw-drama-director-bar")) return;
      }
      userMovedViewportRef.current = true;
    };
    document.addEventListener("wheel", markUserInteraction, { passive: true });
    return () => {
      document.removeEventListener("wheel", markUserInteraction);
    };
  }, [autopilotRun, renderingCut]);

  const pipelineMatchesWorkflow = useMemo(
    () =>
      Boolean(
        activePipeline?.steps.length &&
          (!autopilotRun || autopilotRun.executionId === activePipeline.executionId) &&
          activePipeline.steps.every((step) =>
            activeWorkflow.allWorkflowItemIds.has(step.itemId),
          ),
      ),
    [activePipeline, activeWorkflow.allWorkflowItemIds, autopilotRun],
  );

  const pipelineStats = useMemo(() => {
    if (!activePipeline || !pipelineMatchesWorkflow) return null;
    const total = activePipeline.steps.length;
    const cached = activePipeline.steps.filter((s) => s.status === "cached").length;
    const succeeded = activePipeline.steps.filter(
      (s) => s.status === "succeeded",
    ).length;
    const failed = activePipeline.steps.filter((s) => s.status === "failed").length;
    return {
      total,
      cached,
      done: succeeded + cached,
      failed,
    };
  }, [activePipeline, pipelineMatchesWorkflow]);

  const unrecoverableFailure = useMemo(
    () =>
      pipelineMatchesWorkflow
        ? detectUnrecoverablePipelineFailure(activePipeline, snapshot)
        : null,
    [activePipeline, pipelineMatchesWorkflow, snapshot],
  );

  useEffect(() => {
    if (
      !activePipeline ||
      !pipelineMatchesWorkflow ||
      !unrecoverableFailure ||
      readOnly
    ) {
      return;
    }
    const isActivelyRunning = ["queued", "running"].includes(
      activePipeline.status,
    );
    if (!isActivelyRunning) return;
    if (circuitBrokenExecIdsRef.current.has(activePipeline.executionId)) {
      return;
    }
    circuitBrokenExecIdsRef.current.add(activePipeline.executionId);
    setAutopilotRun(null);
    if (onControlPipeline) {
      void onControlPipeline(activePipeline.executionId, "pause");
    }
    onNotify(
      t("drama.bar.circuitBreakerPausedNotice", {
        reason: unrecoverableFailure.message,
      }),
      { error: true },
    );
  }, [
    activePipeline,
    onControlPipeline,
    onNotify,
    pipelineMatchesWorkflow,
    readOnly,
    t,
    unrecoverableFailure,
  ]);

  const stageScopesKey = JSON.stringify({
    wf: activeWorkflow.workflowId,
    ver: snapshotVersion ?? 0,
    s1: activeWorkflow.stage1PendingAnchorIds,
    s2: activeWorkflow.stage2PendingFrameIds,
    s3s: activeWorkflow.stage3SelectedPendingIds,
    s3a: activeWorkflow.stage3AllPendingIds,
    s4: activeWorkflow.stage4PartialRerunScopeIds,
  });

  useEffect(() => {
    if (collapsed) return;
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const controller = new AbortController();
    const scopes: Array<[string, readonly string[]]> = [
      ["s1", activeWorkflow.stage1PendingAnchorIds],
      ["s2", activeWorkflow.stage2PendingFrameIds],
      ["s3s", activeWorkflow.stage3SelectedPendingIds],
      ["s3a", activeWorkflow.stage3AllPendingIds],
      ["s4", activeWorkflow.stage4PartialRerunScopeIds],
    ];
    const timer = window.setTimeout(() => {
      void (async () => {
        const nextPlans: Record<string, DramaPipelinePlanResult> = {};
        await Promise.all(
          scopes.map(async ([key, ids]) => {
            if (!ids.length) return;
            const res = await querySelectionPipelinePlan(
              capturedProjectId,
              ids,
              "reuse",
              controller.signal,
            ).catch(() => null);
            if (res) nextPlans[key] = res;
          }),
        );
        if (
          !controller.signal.aborted &&
          mountedRef.current &&
          activeProjectRef.current.projectId === capturedProjectId &&
          activeProjectRef.current.projectInstallVersion ===
            capturedInstallVersion
        ) {
          setCompiledPlans(nextPlans);
        }
      })();
    }, 150);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [
    stageScopesKey,
    collapsed,
    projectId,
    projectInstallVersion,
    activeWorkflow,
  ]);

  const isSameProjectContext = useCallback(
    (capturedPid: string, capturedVer: number, capturedSeq?: number) =>
      mountedRef.current &&
      activeProjectRef.current.projectId === capturedPid &&
      activeProjectRef.current.projectInstallVersion === capturedVer &&
      (capturedSeq === undefined || opSeqRef.current === capturedSeq),
    [],
  );

  const ensureTargetModelsBound = useCallback(
    async (
      capturedPid: string,
      capturedVer: number,
      seq: number,
      targetItemIds: readonly string[],
    ): Promise<boolean> => {
      if (!snapshot || targetItemIds.length === 0) {
        return true;
      }
      const targetSet = new Set(targetItemIds);
      const specsById = new Map(
        snapshot.generationSpecs.map((spec) => [spec.id, spec]),
      );
      const modelsById =
        models && models.length > 0
          ? new Map(models.map((m) => [m.id, m]))
          : null;
      const hasHealthyAlternative = (kind: "image" | "video"): boolean =>
        Boolean(
          models?.some(
            (m) =>
              m.kind === kind &&
              m.connectionType !== "harness" &&
              modelAvailabilityTier(m) < 2,
          ),
        );
      let needsBind = false;
      for (const item of snapshot.canvasItems) {
        if (!targetSet.has(item.id) || item.binding.role !== "generation") {
          continue;
        }
        const spec = specsById.get(item.binding.objectRef.id);
        if (!spec || (spec.kind !== "image" && spec.kind !== "video")) continue;
        const boundModel =
          spec.modelConfigId && modelsById
            ? modelsById.get(spec.modelConfigId)
            : null;
        if (
          !spec.modelConfigId ||
          (modelsById !== null && !boundModel) ||
          (boundModel !== null &&
            boundModel !== undefined &&
            modelAvailabilityTier(boundModel) >= 2 &&
            hasHealthyAlternative(spec.kind))
        ) {
          needsBind = true;
          break;
        }
      }
      if (!needsBind) return true;
      const bound = await bindStoryboardWorkflowModels(capturedPid, {
        workflowId: activeWorkflow.workflowId,
        itemIds: [...targetItemIds],
      });
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return false;
      if (bound.missingModelKinds?.includes("image")) {
        onNotify(t("drama.bar.missingImageModelNotice"), { error: true });
        return false;
      }
      if (bound.missingModelKinds?.includes("video")) {
        onNotify(t("drama.bar.missingVideoModelNotice"), { error: true });
        return false;
      }
      if (bound.updatedSpecCount > 0) {
        await onRefreshCanvasFromBackend(undefined, bound.eventCursor);
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return false;
      }
      return true;
    },
    [
      activeWorkflow.workflowId,
      isSameProjectContext,
      models,
      onNotify,
      onRefreshCanvasFromBackend,
      snapshot,
      t,
    ],
  );

  const handleRunStagePipeline = useCallback(
    async (
      authorizedIds: readonly string[],
      stageKey: "s1" | "s2" | "s3" | "s4" = "s1",
    ) => {
      const distinct = [...new Set(authorizedIds)];
      if (readOnly || stageRunning || !distinct.length) return;
      const capturedPid = projectId;
      const capturedVer = projectInstallVersion;
      const seq = ++opSeqRef.current;
      setStageRunning(true);
      setPendingStageKey(stageKey);
      try {
        const saved = await onPersistCanvas().catch(() => false);
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (!saved) {
          onNotify(t("drama.director.saveFailedNotice"), { error: true });
          return;
        }
        const boundOk = await ensureTargetModelsBound(
          capturedPid,
          capturedVer,
          seq,
          distinct,
        );
        if (!boundOk || !isSameProjectContext(capturedPid, capturedVer, seq)) {
          return;
        }
        const planCheck = await querySelectionPipelinePlan(
          capturedPid,
          distinct,
          "reuse",
        ).catch(() => null);
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (planCheck) {
          if (planCheck.issues.length > 0) {
            onNotify(planCheck.issues[0]!.message, { error: true });
            return;
          }
          const authorizedSet = new Set(distinct);
          const runnableIds = planCheck.steps
            .filter((st) => st.kind === "generation" && !st.cached)
            .map((st) => st.itemId);
          const verifiedIds = distinct.filter((id) => authorizedSet.has(id));
          if (runnableIds.length === 0 && planCheck.plannedNewJobs === 0) {
            await onRunSelectionPipeline(verifiedIds, "reuse");
            return;
          }
        }
        await onRunSelectionPipeline(distinct, "reuse");
      } catch (err) {
        if (isSameProjectContext(capturedPid, capturedVer, seq)) {
          onNotify(errorMessage(err), { error: true });
        }
      } finally {
        if (mountedRef.current) {
          setStageRunning(false);
          setPendingStageKey(null);
        }
      }
    },
    [
      ensureTargetModelsBound,
      isSameProjectContext,
      onNotify,
      onPersistCanvas,
      onRunSelectionPipeline,
      projectId,
      projectInstallVersion,
      readOnly,
      stageRunning,
      t,
    ],
  );

  const handleSyncTimeline = useCallback(async () => {
    if (readOnly || syncingTimeline) return;
    const capturedPid = projectId;
    const capturedVer = projectInstallVersion;
    const seq = ++opSeqRef.current;
    syncAbortRef.current?.abort();
    const controller = new AbortController();
    syncAbortRef.current = controller;
    setSyncingTimeline(true);
    setMenuOpen(false);
    try {
      const saved = await onPersistCanvas().catch(() => false);
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      if (!saved) {
        onNotify(t("drama.director.saveFailedNotice"), { error: true });
        return;
      }
      const response = await syncStoryboardTimeline(
        capturedPid,
        {
          workflowId: activeWorkflow.workflowId,
          timelineItemId: activeWorkflow.roughCutTimeline?.itemId ?? null,
          aspectRatio: activeWorkflow.aspectRatio,
        },
        controller.signal,
      );
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      await onRefreshCanvasFromBackend(
        response.timelineItemId,
        response.eventCursor,
      );
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      if (
        response.readbackVerification &&
        !response.readbackVerification.passed
      ) {
        onNotify(
          t("drama.bar.readbackFailToast", {
            count: response.readbackVerification.discrepancies.length,
            summary:
              response.readbackVerification.discrepancies[0]?.message ??
              response.readbackVerification.summary,
          }),
          { error: true },
        );
        return;
      }
      const sec = Math.round(response.durationSeconds * 10) / 10;
      if (response.status === "noop") {
        onNotify(t("drama.director.syncNoopToast", { seconds: sec }));
      } else {
        onNotify(
          t("drama.director.syncToast", {
            visual: response.visualClipCount,
            video: response.videoClipCount,
            animatic: response.animaticImageClipCount,
            audio: response.audioClipCount,
            subtitles: response.subtitleOverlayCount,
            seconds: sec,
          }),
        );
      }
    } catch (err) {
      if (
        !controller.signal.aborted &&
        isSameProjectContext(capturedPid, capturedVer, seq)
      ) {
        onNotify(errorMessage(err), { error: true });
      }
    } finally {
      if (mountedRef.current) {
        setSyncingTimeline(false);
      }
    }
  }, [
    activeWorkflow,
    isSameProjectContext,
    onNotify,
    onPersistCanvas,
    onRefreshCanvasFromBackend,
    projectId,
    projectInstallVersion,
    readOnly,
    syncingTimeline,
    t,
  ]);

  const handleOpenRoughCut = useCallback(
    async (roughCut: DramaRoughCutRef) => {
      const capturedPid = projectId;
      const capturedVer = projectInstallVersion;
      if (!readOnly) {
        const saved = await onPersistCanvas().catch(() => false);
        if (!isSameProjectContext(capturedPid, capturedVer)) return;
        if (!saved) {
          onNotify(t("drama.director.saveFailedNotice"), { error: true });
          return;
        }
      }
      if (!isSameProjectContext(capturedPid, capturedVer)) return;
      await onOpenTimelineEditor(roughCut);
    },
    [
      isSameProjectContext,
      onNotify,
      onOpenTimelineEditor,
      onPersistCanvas,
      projectId,
      projectInstallVersion,
      readOnly,
      t,
    ],
  );

  const handleRenderFinalCut = useCallback(
    async (options: { gentleFocus?: boolean } = {}) => {
      if (readOnly || renderingCut) return;
      const capturedPid = projectId;
      const capturedVer = projectInstallVersion;
      const seq = ++opSeqRef.current;
      renderAbortRef.current?.abort();
      const controller = new AbortController();
      renderAbortRef.current = controller;
      setRenderingCut(true);
      setMenuOpen(false);
      try {
        const saved = await onPersistCanvas().catch(() => false);
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (!saved) {
          onNotify(t("drama.director.saveFailedNotice"), { error: true });
          return;
        }
        const response = await renderStoryboardFinalCut(
          capturedPid,
          {
            workflowId: activeWorkflow.workflowId,
            timelineItemId: activeWorkflow.roughCutTimeline?.itemId ?? null,
            aspectRatio: activeWorkflow.aspectRatio,
          },
          controller.signal,
        );
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        await onRefreshCanvasFromBackend(
          options.gentleFocus ? response.finalCutItemId : undefined,
          response.eventCursor,
        );
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (
          response.readbackVerification &&
          !response.readbackVerification.passed
        ) {
          onNotify(
            t("drama.bar.readbackFailToast", {
              count: response.readbackVerification.discrepancies.length,
              summary:
                response.readbackVerification.discrepancies[0]?.message ??
                response.readbackVerification.summary,
            }),
            { error: true },
          );
          return;
        }
        const sec = Math.round(response.durationSeconds * 10) / 10;
        onNotify(t("drama.bar.finalCutReadyToast", { seconds: sec }));
      } catch (err) {
        if (
          !controller.signal.aborted &&
          isSameProjectContext(capturedPid, capturedVer, seq)
        ) {
          onNotify(errorMessage(err), { error: true });
        }
      } finally {
        if (mountedRef.current) {
          setRenderingCut(false);
        }
      }
    },
    [
      activeWorkflow,
      isSameProjectContext,
      onNotify,
      onPersistCanvas,
      onRefreshCanvasFromBackend,
      projectId,
      projectInstallVersion,
      readOnly,
      renderingCut,
      t,
    ],
  );

  const handleStartDirectFilmAutopilot = useCallback(
    async (overrideInitialIds?: readonly string[]) => {
      if (readOnly || stageRunning || renderingCut) return;
      const capturedPid = projectId;
      const capturedVer = projectInstallVersion;
      const seq = ++opSeqRef.current;
      userMovedViewportRef.current = false;
      setStageRunning(true);
      setPendingStageKey("autopilot");
      try {
        const saved = await onPersistCanvas().catch(() => false);
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (!saved) {
          onNotify(t("drama.director.saveFailedNotice"), { error: true });
          return;
        }

        let expandedIds: string[] = [];
        let createdNewVideos = 0;
        const needsExpandOrOutputNodes =
          (activeWorkflow.unexpandedShotKeys?.length ?? 0) > 0 ||
          !activeWorkflow.roughCutTimeline ||
          !activeWorkflow.finalCutVideo;
        if (needsExpandOrOutputNodes) {
          const expanded = await expandStoryboardShots(capturedPid, {
            workflowId: activeWorkflow.workflowId,
            prepareOutputNodes: true,
          });
          if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
          expandedIds = expanded.allGenerationItemIds ?? expanded.targetItemIds;
          createdNewVideos = expanded.createdVideoCount ?? 0;
          if (expanded.status !== "noop") {
            await onRefreshCanvasFromBackend(undefined, expanded.eventCursor);
            if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
          }
        }

        const targetIds = [
          ...new Set(
            expandedIds.length > 0
              ? expandedIds
              : overrideInitialIds && overrideInitialIds.length > 0
                ? overrideInitialIds
                : activeWorkflow.allPendingGenerationIds,
          ),
        ];

        const bound = await bindStoryboardWorkflowModels(capturedPid, {
          workflowId: activeWorkflow.workflowId,
          ...(targetIds.length > 0 ? { itemIds: targetIds } : {}),
        });
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (bound.missingModelKinds?.includes("image")) {
          onNotify(t("drama.bar.missingImageModelNotice"), { error: true });
          return;
        }
        if (bound.missingModelKinds?.includes("video")) {
          onNotify(t("drama.bar.missingVideoModelNotice"), { error: true });
          return;
        }
        if (bound.updatedSpecCount > 0) {
          await onRefreshCanvasFromBackend(undefined, bound.eventCursor);
          if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        }

        if (
          targetIds.length === 0 ||
          (activeWorkflow.allPendingGenerationIds.length === 0 &&
            createdNewVideos === 0)
        ) {
          await handleRenderFinalCut({ gentleFocus: true });
          return;
        }

        const planCheck = await querySelectionPipelinePlan(
          capturedPid,
          targetIds,
          "reuse",
        ).catch(() => null);
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (planCheck && planCheck.issues.length > 0) {
          onNotify(planCheck.issues[0]!.message, { error: true });
          return;
        }
        if (
          planCheck &&
          planCheck.plannedNewJobs === 0 &&
          planCheck.steps.every((st) => st.kind !== "generation" || st.cached)
        ) {
          await handleRenderFinalCut({ gentleFocus: true });
          return;
        }

        await onRunSelectionPipeline(targetIds, "reuse", (executionId) => {
          if (isSameProjectContext(capturedPid, capturedVer, seq)) {
            setAutopilotRun({ executionId });
          }
        });
      } catch (err) {
        if (isSameProjectContext(capturedPid, capturedVer, seq)) {
          onNotify(errorMessage(err), { error: true });
        }
      } finally {
        if (mountedRef.current) {
          setStageRunning(false);
          setPendingStageKey(null);
        }
      }
    },
    [
      activeWorkflow,
      handleRenderFinalCut,
      isSameProjectContext,
      onNotify,
      onPersistCanvas,
      onRefreshCanvasFromBackend,
      onRunSelectionPipeline,
      projectId,
      projectInstallVersion,
      readOnly,
      renderingCut,
      stageRunning,
      t,
    ],
  );

  useEffect(() => {
    if (
      !autopilotRequest ||
      readOnly ||
      autopilotRequest.nonce === handledAutopilotNonceRef.current ||
      autopilotRequest.workflowId !== activeWorkflow.workflowId
    ) {
      return;
    }
    handledAutopilotNonceRef.current = autopilotRequest.nonce;
    if (collapsed) {
      setCollapsed(false);
      writeCollapsedPreference(false);
    }
    void handleStartDirectFilmAutopilot(
      autopilotRequest.initialGenerationItemIds,
    );
  }, [
    autopilotRequest,
    activeWorkflow.workflowId,
    collapsed,
    handleStartDirectFilmAutopilot,
    readOnly,
  ]);

  useEffect(() => {
    if (
      !activePipeline ||
      !pipelineMatchesWorkflow ||
      !autopilotRun ||
      autopilotRun.resumedFrom === activePipeline
    ) {
      return;
    }
    if (activePipeline.status === "succeeded") {
      if (finalizedExecutionIdRef.current === activePipeline.executionId) {
        return;
      }
      finalizedExecutionIdRef.current = activePipeline.executionId;
      setAutopilotRun(null);
      const shouldFocus = !userMovedViewportRef.current;
      void handleRenderFinalCut({ gentleFocus: shouldFocus });
    } else if (
      activePipeline.status === "cancelled" ||
      activePipeline.status === "failed" ||
      activePipeline.status === "paused"
    ) {
      setAutopilotRun(null);
    }
  }, [
    activePipeline,
    autopilotRun,
    handleRenderFinalCut,
    pipelineMatchesWorkflow,
  ]);

  const effectiveRegionSize = explicitRegionSize ?? measuredRegion;
  const fallbackProjection = projectDramaDirectorBarAnchor(
    activeWorkflow.worldBounds,
    viewport,
    effectiveRegionSize,
  );
  const anchorProjection = resolvedProjection ?? fallbackProjection;
  if (activeWorkflow.worldBounds && !anchorProjection.visible) {
    return null;
  }

  const pipelineRunning =
    stageRunning ||
    Boolean(
      activePipeline &&
        pipelineMatchesWorkflow &&
        ["queued", "running", "pausing"].includes(activePipeline.status),
    );
  const pipelinePaused =
    Boolean(pipelineMatchesWorkflow && activePipeline?.status === "paused") ||
    Boolean(
      pipelineMatchesWorkflow &&
        activePipeline?.status === "failed" &&
        unrecoverableFailure !== null,
    );
  const pipelineFailed =
    Boolean(pipelineMatchesWorkflow && activePipeline?.status === "failed") &&
    !pipelinePaused;
  const hasFailedPipelineSteps = Boolean(
    pipelineMatchesWorkflow &&
      activePipeline?.steps.some(
        (s) =>
          s.status === "failed" ||
          s.status === "skipped" ||
          s.status === "cancelled",
      ),
  );

  const countForStage = (key: string, fallbackIds: readonly string[]) => {
    if (fallbackIds.length === 0) return 0;
    const plan = compiledPlans[key];
    if (!plan) return fallbackIds.length;
    if (plan.plannedNewJobs === 0 && plan.issues.length > 0) {
      return fallbackIds.length;
    }
    return plan.plannedNewJobs;
  };

  const stage3SelectedCount = countForStage(
    "s3s",
    activeWorkflow.stage3SelectedPendingIds,
  );
  const stage4RunCount = countForStage(
    "s4",
    activeWorkflow.stage4PartialRerunScopeIds,
  );

  const unexpandedAllKeys = activeWorkflow.unexpandedShotKeys ?? [];
  const unexpandedSelectedKeys =
    activeWorkflow.selectedUnexpandedShotKeys ?? [];
  const selectedPackedClips = activeWorkflow.selectedPackedClips ?? [];
  const totalSelectedPackedSubShots = selectedPackedClips.reduce(
    (sum, entry) =>
      sum +
      Math.max(
        2,
        entry.subShotNumbers.length || entry.subShotKeys.length || 2,
      ),
    0,
  );
  const staleShotCount = activeWorkflow.staleShotCount ?? 0;
  const staleShotItemIds = activeWorkflow.staleShotItemIds ?? [];

  const handleUnpackSelectedClips = async () => {
    if (
      readOnly ||
      unpackingClip ||
      stageRunning ||
      renderingCut ||
      selectedPackedClips.length === 0
    ) {
      return;
    }
    const capturedPid = projectId;
    const capturedVer = projectInstallVersion;
    const seq = ++opSeqRef.current;
    setUnpackingClip(true);
    try {
      const saved = await onPersistCanvas().catch(() => false);
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      if (!saved) {
        onNotify(t("drama.director.saveFailedNotice"), { error: true });
        return;
      }
      let totalUnpacked = 0;
      let focusFirstId: string | undefined;
      let latestCursor: number | undefined;
      for (const packed of selectedPackedClips) {
        const res = await unpackStoryboardClip(capturedPid, {
          workflowId: activeWorkflow.workflowId,
          clipItemId: packed.clipItemId,
        });
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        totalUnpacked += res.unpackedCount;
        if (!focusFirstId && res.createdItemIds.length > 0) {
          focusFirstId = res.createdItemIds[0];
        }
        latestCursor = res.eventCursor;
      }
      await onRefreshCanvasFromBackend(focusFirstId, latestCursor);
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      if (totalUnpacked > 0) {
        onNotify(t("drama.bar.unpackedClipToast", { count: totalUnpacked }));
      }
    } catch (err) {
      if (isSameProjectContext(capturedPid, capturedVer, seq)) {
        onNotify(errorMessage(err), { error: true });
      }
    } finally {
      if (mountedRef.current) {
        setUnpackingClip(false);
      }
    }
  };

  const handleRunStage3WithProgressiveExpand = async (
    existingTargetIds: readonly string[],
    shotKeysToExpand: readonly string[],
  ) => {
    if (readOnly || stageRunning) return;
    const normalizationShotKeys: string[] = [];
    if (snapshot && existingTargetIds.length > 0) {
      const targetSet = new Set(existingTargetIds);
      const specsById = new Map(
        snapshot.generationSpecs.map((spec) => [spec.id, spec]),
      );
      const liveById = new Map(liveNodes.map((node) => [node.id, node]));
      for (const item of snapshot.canvasItems) {
        if (!targetSet.has(item.id) || item.binding.role !== "generation") {
          continue;
        }
        const spec = specsById.get(item.binding.objectRef.id);
        if (!spec || spec.kind !== "video") continue;
        const shotTag = item.tags.find((tg) => tg.startsWith("drama-shot:"));
        const shotKey = shotTag ? shotTag.slice("drama-shot:".length) : "";
        if (!shotKey) continue;
        const hasFrameRef = snapshot.references.some(
          (ref) =>
            ref.active &&
            ref.targetSpecId === spec.id &&
            (ref.role === "first_frame" || ref.role === "last_frame"),
        );
        const liveMode = liveById.get(item.id)?.data.settings?.videoMode;
        const needsModelBind = !spec.modelConfigId;
        const needsFramelessNormalize =
          hasFrameRef &&
          (liveMode === "reference" ||
            spec.parameters.videoMode === "reference");
        if (needsModelBind || needsFramelessNormalize) {
          normalizationShotKeys.push(shotKey);
        }
      }
    }
    const keysToExpand = [
      ...new Set([...shotKeysToExpand, ...normalizationShotKeys]),
    ];
    if (keysToExpand.length === 0) {
      await handleRunStagePipeline(existingTargetIds, "s3");
      return;
    }
    const capturedPid = projectId;
    const capturedVer = projectInstallVersion;
    const seq = ++opSeqRef.current;
    setStageRunning(true);
    setPendingStageKey("s3");
    try {
      const saved = await onPersistCanvas().catch(() => false);
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      if (!saved) {
        onNotify(t("drama.director.saveFailedNotice"), { error: true });
        return;
      }
      const expanded = await expandStoryboardShots(capturedPid, {
        workflowId: activeWorkflow.workflowId,
        shotKeys: keysToExpand,
      });
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      await onRefreshCanvasFromBackend(
        expanded.createdVideoItemIds[0] ?? expanded.targetItemIds[0],
        expanded.eventCursor,
      );
      if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
      const mergedTargets = [
        ...new Set([...existingTargetIds, ...expanded.targetItemIds]),
      ];
      if (mergedTargets.length > 0) {
        const planCheck = await querySelectionPipelinePlan(
          capturedPid,
          mergedTargets,
          "reuse",
        ).catch(() => null);
        if (!isSameProjectContext(capturedPid, capturedVer, seq)) return;
        if (planCheck && planCheck.issues.length > 0) {
          onNotify(planCheck.issues[0]!.message, { error: true });
          return;
        }
        await onRunSelectionPipeline(mergedTargets, "reuse");
      }
    } catch (err) {
      if (isSameProjectContext(capturedPid, capturedVer, seq)) {
        onNotify(errorMessage(err), { error: true });
      }
    } finally {
      if (mountedRef.current) {
        setStageRunning(false);
        setPendingStageKey(null);
      }
    }
  };

  const isDirectVideo =
    activeWorkflow.firstFramesTotal === 0 &&
    (activeWorkflow.videosTotal > 0 || unexpandedAllKeys.length > 0);
  const step1Pending = activeWorkflow.stage1PendingAnchorIds.length > 0;
  const step2Pending =
    !isDirectVideo && activeWorkflow.stage2PendingFrameIds.length > 0;
  const step3Pending =
    activeWorkflow.stage3AllPendingIds.length > 0 ||
    unexpandedAllKeys.length > 0;
  const hasPartialRerun =
    activeWorkflow.modifiedNodeIds.length > 0 &&
    activeWorkflow.stage4PartialRerunScopeIds.length > 0;
  const hasSubsetSelection =
    activeWorkflow.selectedShotKeys.length > 0 &&
    activeWorkflow.selectedShotKeys.length < activeWorkflow.shots.length &&
    (activeWorkflow.stage3SelectedPendingIds.length > 0 ||
      unexpandedSelectedKeys.length > 0);

  const recommendedPrimary: "s1" | "s2" | "s3" | "s4" | "timeline" =
    hasPartialRerun
      ? "s4"
      : step1Pending
        ? "s1"
        : step2Pending
          ? "s2"
          : step3Pending
            ? "s3"
            : "timeline";

  const isPipelineActivelyRunning = Boolean(
    activePipeline &&
      pipelineMatchesWorkflow &&
      ["queued", "running", "pausing"].includes(activePipeline.status),
  );
  const activeUnfinishedStepIds = new Set(
    isPipelineActivelyRunning && activePipeline
      ? activePipeline.steps
          .filter(
            (s) =>
              s.status !== "succeeded" &&
              s.status !== "cached" &&
              s.status !== "skipped",
          )
          .map((s) => s.itemId)
      : [],
  );
  const completedPipelineStepIds = new Set(
    isPipelineActivelyRunning && activePipeline
      ? activePipeline.steps
          .filter((s) => s.status === "succeeded" || s.status === "cached")
          .map((s) => s.itemId)
      : [],
  );
  const anchorItemSet = new Set(activeWorkflow.anchorFocusItemIds);
  const frameItemIds = activeWorkflow.shots
    .map((sh) => sh.imageItemId)
    .filter((id): id is string => Boolean(id));
  const videoItemIds = activeWorkflow.shots
    .map((sh) => sh.videoItemId)
    .filter((id): id is string => Boolean(id));

  const s1Running =
    pendingStageKey === "s1" ||
    (activeUnfinishedStepIds.size > 0 &&
      activeWorkflow.anchorFocusItemIds.some((id) =>
        activeUnfinishedStepIds.has(id),
      ));
  const s2Running =
    !isDirectVideo &&
    !s1Running &&
    (pendingStageKey === "s2" ||
      (activeUnfinishedStepIds.size > 0 &&
        frameItemIds.some((id) => activeUnfinishedStepIds.has(id))));
  const s3Running =
    !s1Running &&
    !s2Running &&
    (pendingStageKey === "s3" ||
      (activeUnfinishedStepIds.size > 0 &&
        activeWorkflow.shots.some(
          (sh) =>
            (sh.videoItemId && activeUnfinishedStepIds.has(sh.videoItemId)) ||
            (sh.audioItemId && activeUnfinishedStepIds.has(sh.audioItemId)),
        )));

  const waveDoneFor = (
    stageKey: "s1" | "s2" | "s3",
    snapshotReady: number,
    waveTotal: number,
  ): number => {
    if (!isPipelineActivelyRunning || waveTotal <= 0) {
      return Math.min(waveTotal, snapshotReady);
    }
    let stepDone = 0;
    if (stageKey === "s1") {
      for (const id of anchorItemSet) {
        if (completedPipelineStepIds.has(id)) stepDone += 1;
      }
    } else if (stageKey === "s2") {
      for (const id of frameItemIds) {
        if (completedPipelineStepIds.has(id)) stepDone += 1;
      }
    } else {
      for (const id of videoItemIds) {
        if (completedPipelineStepIds.has(id)) stepDone += 1;
      }
    }
    return Math.min(waveTotal, Math.max(snapshotReady, stepDone));
  };

  const renderStageLabel = (
    stageKey: "s1" | "s2" | "s3",
    isRunningThis: boolean,
    isPending: boolean,
    ready: number,
    total: number,
  ) => {
    const effectiveReady = isRunningThis
      ? waveDoneFor(stageKey, ready, total)
      : ready;
    if (!isRunningThis && !isPending && total > 0) {
      return t(
        stageKey === "s1"
          ? "drama.bar.doneStep1"
          : stageKey === "s2"
            ? "drama.bar.doneStep2"
            : "drama.bar.doneStep3",
        { ready: effectiveReady, total },
      );
    }
    if ((isRunningThis || recommendedPrimary === stageKey) && isPending) {
      return t(
        stageKey === "s1"
          ? "drama.bar.runStep1"
          : stageKey === "s2"
            ? "drama.bar.runStep2"
            : isDirectVideo
              ? "drama.bar.runStep2Video"
              : "drama.bar.runStep3",
        { ready: effectiveReady, total },
      );
    }
    return t(
      stageKey === "s1"
        ? "drama.bar.step1"
        : stageKey === "s2"
          ? "drama.bar.step2"
          : isDirectVideo
            ? "drama.bar.step2Video"
            : "drama.bar.step3",
      { ready: effectiveReady, total },
    );
  };

  const toggleCollapsed = () => {
    const next = !collapsed;
    setCollapsed(next);
    setMenuOpen(false);
    writeCollapsedPreference(next);
  };

  const hasFinalCutMedia = Boolean(activeWorkflow.finalCutVideo?.hasMedia);
  const anyWavePending = step1Pending || step2Pending || step3Pending;

  const anchorStyle = activeWorkflow.worldBounds
    ? {
        left: `${Math.round(anchorProjection.screenCenterX * 100) / 100}px`,
        top: `${Math.round(anchorProjection.screenAnchorBottomY * 100) / 100}px`,
        transformOrigin: "0 0",
        transform: `scale(${anchorProjection.visualScale}) translate(-50%, -100%)`,
      }
    : undefined;

  return (
    <section
      ref={setBarElement}
      className={`cw-drama-director-bar is-world-anchored${collapsed ? " is-collapsed" : ""}`}
      data-testid="drama-director-bar"
      data-workflow-id={activeWorkflow.workflowId}
      data-visual-scale={anchorProjection.visualScale}
      style={anchorStyle}
      aria-label={t("drama.director.aria")}
    >
      <div className="cw-drama-director-row">

        <button
          type="button"
          className="cw-drama-director-brand"
          data-testid="drama-focus-batch-btn"
          aria-label={t("drama.bar.focusBatchTitle", {
            title: activeWorkflow.title,
          })}
          onClick={() =>
            (onFocusItems ?? onSelectAndFocus)([
              ...activeWorkflow.allWorkflowItemIds,
            ])
          }
        >
          <CanvasIcon name="clapperboard" size={14} />
          <span className="cw-drama-director-title">
            {activeWorkflow.title}
          </span>
        </button>

        {collapsed ? (
          <button
            type="button"
            className="cw-drama-director-icon-btn"
            aria-expanded={false}
            aria-label={t("drama.director.expand")}
            onClick={toggleCollapsed}
          >
            <CanvasIcon name="chevronDown" size={13} />
          </button>
        ) : (
          <>
            <span className="cw-drama-director-sep" aria-hidden="true" />

            {renderingCut ? (
              <div
                className="cw-drama-pipeline-inline is-running"
                data-testid="drama-rendering-cut-status"
                role="status"
              >
                <span>{t("drama.bar.renderingCutStatus")}</span>
              </div>
            ) : pipelineRunning &&
              activePipeline &&
              pipelineMatchesWorkflow &&
              pipelineStats ? (
              <div
                className="cw-drama-pipeline-inline is-running"
                data-testid="drama-autopilot-running-status"
                role="status"
              >
                <span>
                  {t("drama.bar.autopilotRunningStatus", {
                    done: pipelineStats.done,
                    total: pipelineStats.total,
                  })}
                </span>
                {onControlPipeline && (
                  <button
                    type="button"
                    data-testid="drama-pause-autopilot-btn"
                    className="cw-drama-inline-ctrl-btn"
                    disabled={pipelineControlBusy}
                    onClick={() =>
                      void onControlPipeline(
                        activePipeline.executionId,
                        "pause",
                      )
                    }
                  >
                    {t("drama.bar.pauseCta")}
                  </button>
                )}
              </div>
            ) : (pipelinePaused || pipelineFailed) &&
              activePipeline &&
              pipelineMatchesWorkflow &&
              onControlPipeline ? (
              <>
                {pipelinePaused && (
                  <span
                    className="cw-drama-pipeline-inline is-paused"
                    data-testid="drama-paused-status-pill"
                    role="status"
                  >
                    {unrecoverableFailure?.kind === "quota"
                      ? t("drama.bar.pausedQuotaStatus")
                      : t("drama.bar.pausedStatus")}
                  </span>
                )}
                <button
                  type="button"
                  data-testid="drama-resume-autopilot-btn"
                  className="cw-drama-stage-btn is-primary"
                  disabled={readOnly || pipelineControlBusy || renderingCut}
                  onClick={() => {
                    userMovedViewportRef.current = false;
                    void onControlPipeline(
                      activePipeline.executionId,
                      activePipeline.status === "paused" &&
                        !hasFailedPipelineSteps
                        ? "resume"
                        : "retry",
                    ).then((accepted) => {
                      if (accepted && isSameProjectContext(projectId, projectInstallVersion)) {
                        setAutopilotRun({
                          executionId: activePipeline.executionId,
                          resumedFrom: activePipeline,
                        });
                      }
                    });
                  }}
                >
                  {t("drama.bar.resumeBreakpointCta")}
                </button>
              </>
            ) : anyWavePending ? (
              <button
                type="button"
                data-testid="drama-direct-film-btn"
                className="cw-drama-stage-btn is-primary"
                disabled={readOnly || pipelineRunning || renderingCut}
                onClick={() => void handleStartDirectFilmAutopilot()}
              >
                {pendingStageKey === "autopilot"
                  ? t("drama.bar.startingStage")
                  : t("drama.bar.directFilmCta")}
              </button>
            ) : null}

            <div
              className="cw-drama-director-steps"
              data-wave-mode={isDirectVideo ? "3-wave" : "4-wave"}
            >
              <button
                type="button"
                data-testid="drama-stage-1"
                data-wave="1"
                className={`cw-drama-stage-btn${!anyWavePending && recommendedPrimary === "s1" ? " is-primary" : ""}${s1Running ? " is-running" : ""}${!step1Pending && activeWorkflow.anchorsTotal > 0 ? " is-done" : ""}`}
                disabled={
                  readOnly || pipelineRunning || renderingCut || !step1Pending
                }
                onClick={() =>
                  void handleRunStagePipeline(
                    activeWorkflow.stage1PendingAnchorIds,
                    "s1",
                  )
                }
              >
                {renderStageLabel(
                  "s1",
                  s1Running,
                  step1Pending,
                  activeWorkflow.anchorsReady,
                  activeWorkflow.anchorsTotal,
                )}
              </button>

              {!isDirectVideo && (
                <>
                  <span className="cw-drama-director-arrow" aria-hidden="true">
                    →
                  </span>

                  <button
                    type="button"
                    data-testid="drama-stage-2"
                    data-wave="2"
                    className={`cw-drama-stage-btn${s2Running ? " is-running" : ""}${!step2Pending && activeWorkflow.firstFramesTotal > 0 ? " is-done" : ""}`}
                    disabled={
                      readOnly ||
                      pipelineRunning ||
                      renderingCut ||
                      !step2Pending
                    }
                    onClick={() =>
                      void handleRunStagePipeline(
                        activeWorkflow.stage2PendingFrameIds,
                        "s2",
                      )
                    }
                  >
                    {renderStageLabel(
                      "s2",
                      s2Running,
                      step2Pending,
                      activeWorkflow.firstFramesReady,
                      activeWorkflow.firstFramesTotal,
                    )}
                  </button>
                </>
              )}

              <span className="cw-drama-director-arrow" aria-hidden="true">
                →
              </span>

              <button
                type="button"
                data-testid="drama-stage-3"
                data-wave={isDirectVideo ? "2" : "3"}
                className={`cw-drama-stage-btn${s3Running ? " is-running" : ""}${!step3Pending && activeWorkflow.videosTotal > 0 ? " is-done" : ""}`}
                disabled={
                  readOnly || pipelineRunning || renderingCut || !step3Pending
                }
                onClick={() =>
                  void handleRunStage3WithProgressiveExpand(
                    activeWorkflow.stage3AllPendingIds,
                    unexpandedAllKeys,
                  )
                }
              >
                {renderStageLabel(
                  "s3",
                  s3Running,
                  step3Pending,
                  activeWorkflow.videosReady,
                  activeWorkflow.videosTotal,
                )}
              </button>

              <span className="cw-drama-director-arrow" aria-hidden="true">
                →
              </span>

              <button
                type="button"
                data-testid={
                  hasFinalCutMedia ? "drama-update-final-cut" : "drama-wave-4"
                }
                data-wave={isDirectVideo ? "3" : "4"}
                className={`cw-drama-stage-btn${!anyWavePending && !hasFinalCutMedia && !hasPartialRerun && activeWorkflow.hasSyncableVisual ? " is-primary" : ""}${renderingCut ? " is-running" : ""}${hasFinalCutMedia ? " is-done" : ""}`}
                disabled={
                  readOnly ||
                  pipelineRunning ||
                  renderingCut ||
                  (!activeWorkflow.hasSyncableVisual && !hasFinalCutMedia)
                }
                onClick={() =>
                  void handleRenderFinalCut({ gentleFocus: true })
                }
              >
                {renderingCut
                  ? t(
                      isDirectVideo
                        ? "drama.bar.wave3Rendering"
                        : "drama.bar.wave4Rendering",
                    )
                  : hasFinalCutMedia
                    ? t("drama.bar.wave4Ready")
                    : activeWorkflow.hasSyncableVisual
                      ? t(
                          isDirectVideo
                            ? "drama.bar.wave3Pending"
                            : "drama.bar.wave4Pending",
                        )
                      : t(
                          isDirectVideo
                            ? "drama.bar.wave3Idle"
                            : "drama.bar.wave4Idle",
                        )}
              </button>

              {hasFinalCutMedia && activeWorkflow.finalCutVideo && (
                <button
                  type="button"
                  data-testid="drama-locate-final-cut"
                  className="cw-drama-stage-btn"
                  onClick={() =>
                    onSelectAndFocus([activeWorkflow.finalCutVideo!.itemId])
                  }
                >
                  <CanvasIcon name="video" size={11} />
                  {t("drama.bar.locateFinalCut")}
                </button>
              )}

              {selectedPackedClips.length > 0 && (
                <>
                  <span
                    className="cw-drama-pipeline-inline"
                    data-testid="drama-packed-subshots-pill"
                    title={selectedPackedClips
                      .flatMap((c) => c.subShotNumbers)
                      .join(", ")}
                  >
                    {t("drama.bar.packedClipPill", {
                      count: totalSelectedPackedSubShots,
                    })}
                  </span>
                  <button
                    type="button"
                    data-testid="drama-unpack-clip-btn"
                    className="cw-drama-stage-btn"
                    disabled={
                      readOnly ||
                      unpackingClip ||
                      pipelineRunning ||
                      renderingCut
                    }
                    onClick={() => void handleUnpackSelectedClips()}
                  >
                    <CanvasIcon name="trim" size={11} />
                    {unpackingClip
                      ? t("drama.bar.unpackingClipStatus")
                      : t("drama.bar.unpackClipCta")}
                  </button>
                </>
              )}

              {hasSubsetSelection && (
                <button
                  type="button"
                  data-testid="drama-stage-3-selected"
                  className="cw-drama-stage-btn"
                  disabled={readOnly || pipelineRunning || renderingCut}
                  onClick={() =>
                    void handleRunStage3WithProgressiveExpand(
                      activeWorkflow.stage3SelectedPendingIds,
                      unexpandedSelectedKeys,
                    )
                  }
                >
                  <CanvasIcon name="video" size={11} />
                  {t("drama.bar.selectedPill", {
                    count: Math.max(
                      stage3SelectedCount,
                      unexpandedSelectedKeys.length,
                    ),
                  })}
                </button>
              )}

              {staleShotCount > 0 && (
                <button
                  type="button"
                  data-testid="drama-stale-pill"
                  className="cw-drama-stage-btn"
                  onClick={() => onSelectAndFocus(staleShotItemIds)}
                >
                  <CanvasIcon name="subject" size={11} />
                  {t("drama.bar.stalePill", { count: staleShotCount })}
                </button>
              )}

              {hasPartialRerun && (
                <button
                  type="button"
                  data-testid="drama-stage-4"
                  className={`cw-drama-stage-btn${recommendedPrimary === "s4" ? " is-primary" : ""}`}
                  disabled={readOnly || pipelineRunning || renderingCut}
                  onClick={() =>
                    void handleRunStagePipeline(
                      activeWorkflow.stage4PartialRerunScopeIds,
                      "s4",
                    )
                  }
                >
                  <CanvasIcon name="sparkle" size={11} />
                  {t("drama.bar.rerunPill", { count: stage4RunCount })}
                </button>
              )}
            </div>

            <div className="cw-drama-director-more-wrap">
              <button
                type="button"
                className="cw-drama-director-icon-btn"
                data-testid="drama-director-more-btn"
                aria-expanded={menuOpen}
                aria-label={t("drama.bar.moreAria")}
                onClick={() => setMenuOpen((v) => !v)}
              >
                <svg
                  width="15"
                  height="15"
                  viewBox="0 0 24 24"
                  fill="currentColor"
                  aria-hidden="true"
                >
                  <circle cx="5" cy="12" r="2" />
                  <circle cx="12" cy="12" r="2" />
                  <circle cx="19" cy="12" r="2" />
                </svg>
              </button>

              {menuOpen && (
                <div
                  className="cw-drama-director-menu"
                  data-testid="drama-director-more-menu"
                  role="menu"
                >
                  {activeWorkflow.roughCutTimeline ? (
                    <>
                      <button
                        type="button"
                        role="menuitem"
                        className="cw-drama-director-menu-item"
                        data-testid="drama-open-timeline"
                        onClick={() => {
                          setMenuOpen(false);
                          void handleOpenRoughCut(
                            activeWorkflow.roughCutTimeline!,
                          );
                        }}
                      >
                        <CanvasIcon name="timeline" size={13} />
                        <span>{t("drama.bar.openRoughCut")}</span>
                      </button>

                      <button
                        type="button"
                        role="menuitem"
                        className="cw-drama-director-menu-item"
                        data-testid="drama-refresh-timeline"
                        disabled={readOnly || syncingTimeline}
                        onClick={() => void handleSyncTimeline()}
                      >
                        <CanvasIcon name="timeline" size={13} />
                        <span>
                          {syncingTimeline
                            ? t("drama.director.stage2.syncing")
                            : t("drama.director.stage4.refreshTimeline")}
                        </span>
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      role="menuitem"
                      className="cw-drama-director-menu-item"
                      data-testid="drama-sync-animatic"
                      disabled={readOnly || syncingTimeline || renderingCut}
                      onClick={() => void handleSyncTimeline()}
                    >
                      <CanvasIcon name="timeline" size={13} />
                      <span>
                        {syncingTimeline
                          ? t("drama.director.stage2.syncing")
                          : t("drama.bar.buildRoughCut")}
                      </span>
                    </button>
                  )}

                  <button
                    type="button"
                    role="menuitem"
                    className="cw-drama-director-menu-item"
                    disabled={activeWorkflow.anchorFocusItemIds.length === 0}
                    onClick={() => {
                      setMenuOpen(false);
                      onSelectAndFocus(activeWorkflow.anchorFocusItemIds);
                    }}
                  >
                    <CanvasIcon name="subject" size={13} />
                    <span>
                      {t("drama.director.stage1.focus", {
                        count: activeWorkflow.anchorFocusItemIds.length,
                      })}
                    </span>
                  </button>

                  {onOpenPipelineDrawer && (
                    <button
                      type="button"
                      role="menuitem"
                      className="cw-drama-director-menu-item"
                      onClick={() => {
                        setMenuOpen(false);
                        onOpenPipelineDrawer();
                      }}
                    >
                      <CanvasIcon name="sparkle" size={13} />
                      <span>{t("drama.director.stage3.details")}</span>
                    </button>
                  )}

                  <button
                    type="button"
                    role="menuitem"
                    className="cw-drama-director-menu-item"
                    onClick={toggleCollapsed}
                  >
                    <CanvasIcon name="collapse" size={13} />
                    <span>{t("drama.director.collapse")}</span>
                  </button>

                  <div
                    className="cw-drama-director-menu-note"
                    data-testid="drama-director-boundary-pill"
                  >
                    {t("drama.bar.boundaryPill")}
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}

export function DramaDirectorBar(props: DramaDirectorBarProps) {
  const {
    snapshot,
    snapshotVersion,
    liveNodes,
    selectedNodeIds,
    viewport = null,
    regionSize = null,
  } = props;
  const [measuredBars, setMeasuredBars] = useState<
    Readonly<Record<string, { width: number; height: number; collapsed: boolean }>>
  >({});

  const handleMeasureBarSize = useCallback(
    (
      workflowId: string,
      size: { width: number; height: number; collapsed: boolean },
    ) => {
      setMeasuredBars((prev) => {
        const cur = prev[workflowId];
        if (
          cur &&
          Math.abs(cur.width - size.width) < 1 &&
          Math.abs(cur.height - size.height) < 1 &&
          cur.collapsed === size.collapsed
        ) {
          return prev;
        }
        return { ...prev, [workflowId]: size };
      });
    },
    [],
  );

  const workflows = useMemo(
    () => discoverDramaWorkflows(snapshot, liveNodes, selectedNodeIds),
    [snapshot, snapshotVersion, liveNodes, selectedNodeIds],
  );
  const orderedWorkflows = useMemo(
    () => [...workflows].reverse(),
    [workflows],
  );
  const multiLayout = useMemo(
    () =>
      resolveMultiDramaDirectorBarLayout(
        orderedWorkflows.map((wf) => ({
          workflowId: wf.workflowId,
          worldBounds: wf.worldBounds,
          unscaledWidthPx: measuredBars[wf.workflowId]?.width,
          unscaledHeightPx: measuredBars[wf.workflowId]?.height,
          collapsed: measuredBars[wf.workflowId]?.collapsed,
        })),
        viewport,
        regionSize,
      ),
    [measuredBars, orderedWorkflows, regionSize, viewport],
  );

  if (orderedWorkflows.length === 0) return null;

  return (
    <>
      {orderedWorkflows.map((wf) => (
        <DramaDirectorBarCard
          key={wf.workflowId}
          {...props}
          activeWorkflow={wf}
          resolvedProjection={multiLayout[wf.workflowId] ?? null}
          onMeasureBarSize={handleMeasureBarSize}
        />
      ))}
    </>
  );
}
