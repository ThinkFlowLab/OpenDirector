import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import { errorMessage } from "../../backend/api.ts";
import { assetReference, creationClient } from "../../backend/creationClient.ts";
import {
  isGenerationModel,
  isMusicModel,
  modelLabel,
  type ModelConfig,
} from "../../backend/rules.ts";
import { listVoices, type VoiceRecord } from "../../backend/voices.ts";
import { useI18n, useT } from "../../i18n/I18nProvider.tsx";
import { hasMessage } from "../../i18n/messages.ts";
import type { MessageKey } from "../../i18n/types.ts";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import { EditorModeSwitchContext } from "../canvas/workspace/WorkspaceModeSwitch.tsx";
import { useReferenceUploads } from "../library/useReferenceUploads.tsx";
import { SEED_AUDIO_VOICE_PRESETS } from "../media-tools/audioTask.ts";
import type { CanvasNode, Point } from "../providers/model.ts";
import {
  modelAvailabilityTier,
  resolveDefaultModelConfigId,
  type PreferredModels,
} from "../providers/modelResolution.ts";
import type { SettingsModelKind } from "../providers/ModelServiceForm.tsx";
import {
  clearLocalWorkingDraft,
  clearPendingPlaceOperation,
  computeLocalTimingWarnings,
  computeQuickDramaScriptStats,
  expandStoryboardShots,
  extractScriptFileText,
  formatDramaTimecodeMmSs,
  isPreviewExpiredError,
  isUncertainWriteError,
  isValidUuid,
  nextPatchShotNumber,
  placeStoryboard,
  previewStoryboard,
  queryCommandReceipt,
  readLocalWorkingDraft,
  readPendingPlaceOperation,
  rebreakStoryboardSegment,
  sanitizeStoryboardForBackend,
  ScriptFileFormatError,
  streamStoryboardFromScript,
  syncStoryboardTimeline,
  withDerivedDramaTimecodes,
  writeLocalWorkingDraft,
  writePendingPlaceOperation,
} from "./dramaApi.ts";
import { DramaAssetRegistryStep } from "./DramaAssetRegistryStep.tsx";
import { DramaBreakdownStage } from "./DramaBreakdownStage.tsx";
import { DramaDirectorScriptStep } from "./DramaDirectorScriptStep.tsx";
import {
  applyTrimProposalToStoryboard,
  autoOptimizeStoryboardTiming,
  computeShotTightenFloorMs,
  computeSpokenDialogueFloorSec,
  computeTightenableSlackSec,
  countConflictingShots,
  createDefaultDramaStyle,
  DEFAULT_SHOT_DURATION_MS,
  DEFAULT_TARGET_EPISODE_DURATION_SEC,
  editDramaShots,
  extendConflictingShots,
  inferDramaTitleFromScript,
  omitShotDirectionAsset,
  partitionStoryboardAssets,
  presetPromptFor,
  renumberDramaShot,
  resolveCleanDramaBatchTitle,
  resolveMaxVideoClipDurationMs,
  storyboardMaxClipMs,
  tightenAllStoryboardSlack,
  totalStoryboardDurationMs,
  totalStoryboardShots,
  trimMergeTargetMs,
} from "./dramaPresets.ts";
import { DramaScriptInputStep } from "./DramaScriptInputStep.tsx";
import {
  applyDramaStreamEvent,
  computePhysicalBreakdownProgress,
  createInitialBreakdownStreamState,
  deriveBreakdownVfxPresentation,
  removeExtractedScriptBlock,
  sanitizeRestoredDramaStyleModelIds,
  STANDARD_TTS_VOICES,
  type AssetFilter,
  type BreakdownLiveStage,
  type BreakdownLiveStreamState,
  type WizardStep,
} from "./dramaStreamTelemetry.ts";
import type {
  DramaArtifactReadbackReport,
  DramaAssetKind,
  DramaAssetSpec,
  DramaBreakdownMeta,
  DramaDraftStreamEvent,
  DramaL3Segment,
  DramaL5GateChecklist,
  DramaL5GateIssue,
  DramaParseMode,
  DramaPendingPlaceOperation,
  DramaPlaceMode,
  DramaScene,
  DramaScriptAttachment,
  DramaShot,
  DramaStoryboard,
  DramaStoryboardBlastRadius,
  DramaStoryboardPreviewResponse,
  DramaStoryboardTrimProposal,
  DramaStyleSpec,
  DramaUserChangedModelFields,
} from "./dramaTypes.ts";
import { discoverDramaWorkflows } from "./dramaWorkflowDiscovery.ts";
import "./short-drama-studio.css";

export {
  computePhysicalBreakdownProgress,
  sanitizeRestoredDramaStyleModelIds,
};
export type { BreakdownLiveStage, BreakdownLiveStreamState };

export interface ShortDramaStudioModalProps {
  projectId: string;
  projectInstallVersion?: number;
  projectTitle: string;
  readOnly?: boolean;
  canvasNodes: readonly CanvasNode[];
  lockedNodeIds?: ReadonlySet<string>;
  models: readonly ModelConfig[];
  preferredModels?: PreferredModels;
  getPlacementOrigin?: () => Point;
  onOpenModelSettings?: (kind: SettingsModelKind) => void;
  onBackendPlaced?: (
    createdItemIds: readonly string[],
    workflowId?: string,
    minEventCursor?: number,
  ) => Promise<void>;
  onRunSelectionPipeline?: (
    itemIds: readonly string[],
    cachePolicy?: "reuse" | "force_from_node" | "force_all",
  ) => Promise<void>;
  onLaunchDirectFilmAutopilot?: (
    workflowId: string,
    initialGenerationItemIds?: readonly string[],
  ) => void;
  onNotify?: (message: string) => void;
  onClose: () => void;
  testShowStepTabs?: boolean;
}

export function ShortDramaStudioModal({
  projectId,
  projectInstallVersion = 0,
  projectTitle,
  readOnly = false,
  canvasNodes,
  lockedNodeIds,
  models,
  preferredModels,
  onOpenModelSettings,
  onBackendPlaced,
  onRunSelectionPipeline,
  onLaunchDirectFilmAutopilot,
  onNotify,
  onClose,
  testShowStepTabs = false,
}: ShortDramaStudioModalProps) {
  const { locale } = useI18n();
  const t = useT();
  const initialTranslateRef = useRef(t);
  const formId = useId();
  const uploads = useReferenceUploads(projectId, { allowChatDocuments: true });

  const mountedRef = useRef(true);
  const activeProjectRef = useRef({ projectId, projectInstallVersion });
  activeProjectRef.current = { projectId, projectInstallVersion };
  const opSeqRef = useRef(0);
  const activeControllersRef = useRef<Set<AbortController>>(new Set());

  const createScopedController = useCallback(() => {
    const controller = new AbortController();
    activeControllersRef.current.add(controller);
    return controller;
  }, []);

  const releaseScopedController = useCallback((controller: AbortController) => {
    activeControllersRef.current.delete(controller);
  }, []);

  const abortAllActiveRequests = useCallback(() => {
    opSeqRef.current += 1;
    for (const ctrl of activeControllersRef.current) {
      ctrl.abort();
    }
    activeControllersRef.current.clear();
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortAllActiveRequests();
    };
  }, [projectId, projectInstallVersion, abortAllActiveRequests]);

  const isCurrentContext = useCallback(
    (
      capturedProjectId: string,
      capturedInstallVersion: number,
      capturedSeq?: number,
    ) =>
      mountedRef.current &&
      activeProjectRef.current.projectId === capturedProjectId &&
      activeProjectRef.current.projectInstallVersion ===
        capturedInstallVersion &&
      (capturedSeq === undefined || opSeqRef.current === capturedSeq),
    [],
  );

  const [step, setStep] = useState<WizardStep>(1);
  const [scriptText, setScriptText] = useState("");
  const [scriptEditedSinceUpload, setScriptEditedSinceUpload] = useState(false);
  const [analyzedScriptSig, setAnalyzedScriptSig] = useState<string | null>(
    null,
  );
  const [sourceAssetIds, setSourceAssetIds] = useState<string[]>([]);
  const [attachments, setAttachments] = useState<DramaScriptAttachment[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [importingFile, setImportingFile] = useState(false);
  const [uploadingRefKey, setUploadingRefKey] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [vfxCompleting, setVfxCompleting] = useState(false);
  const [streamState, setStreamState] =
    useState<BreakdownLiveStreamState | null>(null);
  const [vfxElapsedSec, setVfxElapsedSec] = useState(0);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [error, setError] = useState("");
  const [fileBanner, setFileBanner] = useState("");
  const [previewExpiredBanner, setPreviewExpiredBanner] = useState(false);
  const [previewState, setPreviewState] = useState<{
    key: string;
    response: DramaStoryboardPreviewResponse;
  } | null>(null);
  const [pendingPlaceState, setPendingPlaceState] =
    useState<DramaPendingPlaceOperation | null>(() =>
      readPendingPlaceOperation(projectId),
    );
  const [assetFilter, setAssetFilter] = useState<AssetFilter>("all");
  const [placeMode, setPlaceMode] = useState<DramaPlaceMode>(
    "progressive_workflow",
  );
  const [syncTimelineAfterPlace, setSyncTimelineAfterPlace] = useState(false);
  const [modelVoices, setModelVoices] = useState<VoiceRecord[]>([]);

  const [showL1Drawer, setShowL1Drawer] = useState(false);
  const [activeSceneTab, setActiveSceneTab] = useState<number | "all">("all");
  const [draftReadbackReport, setDraftReadbackReport] =
    useState<DramaArtifactReadbackReport | null>(null);
  const [draftL5Checklist, setDraftL5Checklist] =
    useState<DramaL5GateChecklist | null>(null);
  const [draftBlastRadius, setDraftBlastRadius] =
    useState<DramaStoryboardBlastRadius | null>(null);
  const [showL5Drawer, setShowL5Drawer] = useState(false);
  const [showAllTrimProposals, setShowAllTrimProposals] = useState(false);
  const [lastTightenedSec, setLastTightenedSec] = useState<number | null>(null);
  const [rebreakTargetSegId, setRebreakTargetSegId] = useState<string | null>(
    null,
  );
  const [rebreakNote, setRebreakNote] = useState("");
  const [rebreakingSegId, setRebreakingSegId] = useState<string | null>(null);

  const [showAdvanced, setShowAdvanced] = useState(false);
  const [showGateOptions, setShowGateOptions] = useState(false);
  const [showSecondaryAssets, setShowSecondaryAssets] = useState(false);
  const [expandedAssetKeys, setExpandedAssetKeys] = useState<Set<string>>(
    () => new Set(),
  );
  const [expandedShotIds, setExpandedShotIds] = useState<Set<string>>(
    () => new Set(),
  );

  const serviceModels = useMemo(
    () => models.filter((m) => isValidUuid(m.id)),
    [models],
  );

  const agentModels = useMemo(
    () =>
      serviceModels
        .filter((m) => m.kind === "agent" && m.connectionType !== "harness")
        .sort((a, b) => {
          const rankFast = (cfg: ModelConfig) =>
            /flash|chat|mini|haiku/i.test(cfg.modelId) ? 0 : 1;
          return (
            rankFast(a) - rankFast(b) ||
            a.modelId.localeCompare(b.modelId) ||
            a.id.localeCompare(b.id)
          );
        }),
    [serviceModels],
  );

  const [parseMode, setParseMode] = useState<DramaParseMode>(() =>
    agentModels.length > 0 ? "llm" : "rule",
  );
  const [llmModelConfigId, setLlmModelConfigId] = useState<string>(
    () => agentModels[0]?.id ?? "",
  );
  const [breakdownMeta, setBreakdownMeta] = useState<DramaBreakdownMeta | null>(
    null,
  );
  const breakdownControllerRef = useRef<AbortController | null>(null);
  const userToggledParseModeRef = useRef(false);

  useEffect(() => {
    if (agentModels.length > 0) {
      if (!userToggledParseModeRef.current && parseMode === "rule") {
        setParseMode("llm");
      }
      if (
        llmModelConfigId &&
        !agentModels.some((m) => m.id === llmModelConfigId)
      ) {
        setLlmModelConfigId(agentModels[0]?.id ?? "");
      } else if (!llmModelConfigId) {
        setLlmModelConfigId(agentModels[0]?.id ?? "");
      }
    }
  }, [agentModels, parseMode, llmModelConfigId]);

  const cancelBreakdown = useCallback(() => {
    opSeqRef.current += 1;
    if (breakdownControllerRef.current) {
      breakdownControllerRef.current.abort();
      releaseScopedController(breakdownControllerRef.current);
      breakdownControllerRef.current = null;
    }
    setAnalyzing(false);
    setVfxCompleting(false);
    setStreamState(null);
  }, [releaseScopedController]);

  useEffect(() => {
    if (!analyzing) return;
    const startedAt = Date.now();
    setVfxElapsedSec(0);
    if (
      typeof window === "undefined" ||
      typeof window.requestAnimationFrame !== "function"
    ) {
      return;
    }
    const timer = window.setInterval(() => {
      const elapsed = (Date.now() - startedAt) / 1000;
      setVfxElapsedSec(Math.round(elapsed * 10) / 10);
    }, 100);
    return () => window.clearInterval(timer);
  }, [analyzing]);

  const initialStyle = useMemo(() => {
    const base = createDefaultDramaStyle(initialTranslateRef.current);
    const pickDefaultId = (
      kind: "image" | "video" | "audio",
      filter?: (model: ModelConfig) => boolean,
    ): string | null => {
      const resolved = resolveDefaultModelConfigId(kind, serviceModels, {
        projectNodes: canvasNodes,
        preferredModels,
        filter,
      });
      return resolved && isValidUuid(resolved) ? resolved : null;
    };
    return {
      ...base,
      imageModelConfigId: pickDefaultId("image"),
      videoModelConfigId: pickDefaultId("video"),
      speechModelConfigId: pickDefaultId("audio", (m) => !isMusicModel(m)),
    };
  }, [canvasNodes, preferredModels, serviceModels]);

  const userChangedModelFieldsRef = useRef<DramaUserChangedModelFields>({});

  const [storyboard, setStoryboard] = useState<DramaStoryboard>(() => ({
    title: "",
    overview: "",
    scenes: [],
    style: initialStyle,
    assets: [],
  }));
  const userEditedTitleRef = useRef(false);
  const draftLoaded = useRef(false);

  useEffect(() => {
    const cached = readLocalWorkingDraft(projectId);
    if (cached?.storyboard) {
      const hasCachedScenes = (cached.storyboard.scenes?.length ?? 0) > 0;
      const rawCachedStyle = cached.storyboard.style;
      const baseCleanedStyle = rawCachedStyle
        ? rawCachedStyle.stylePreset === "urban-realistic" &&
          rawCachedStyle.stylePrompt ===
            presetPromptFor("urban-realistic", initialTranslateRef.current)
          ? {
              ...rawCachedStyle,
              stylePreset: "none" as const,
              stylePrompt: "",
            }
          : rawCachedStyle
        : undefined;
      const { style: cleanedCachedStyle, restoredUserChangedFields } =
        sanitizeRestoredDramaStyleModelIds({
          cachedStyle: baseCleanedStyle,
          initialStyle,
          hasCachedScenes,
          userChangedModelFields: cached.userChangedModelFields,
          serviceModels,
        });
      userChangedModelFieldsRef.current = restoredUserChangedFields;
      const cachedTitle = (cached.storyboard.title ?? "").trim();
      const cleanedCachedTitle =
        hasCachedScenes &&
        cachedTitle &&
        (cachedTitle !== (projectTitle || "").trim() ||
          (cached.scriptText ?? "").includes(cachedTitle))
          ? cachedTitle
          : "";
      setStoryboard((prev) => ({
        ...cached.storyboard,
        title: cleanedCachedTitle,
        style: cleanedCachedStyle ?? prev.style ?? initialStyle,
        assets: cached.storyboard.assets ?? prev.assets ?? [],
      }));
      if (cached.scriptText !== undefined) setScriptText(cached.scriptText);
      if (cached.attachments?.length) setAttachments(cached.attachments);
      if (cached.sourceAssetIds?.length) {
        setSourceAssetIds(cached.sourceAssetIds);
      }
      if (cached.breakdownMeta !== undefined) {
        setBreakdownMeta(cached.breakdownMeta);
      }
      if (cached.l5Checklist !== undefined) {
        setDraftL5Checklist(cached.l5Checklist);
        if (
          (cached.l5Checklist?.blockerCount ?? 0) > 0 ||
          cached.readbackVerification?.passed === false
        ) {
          setShowL5Drawer(true);
        }
      }
      if (cached.readbackVerification !== undefined) {
        setDraftReadbackReport(cached.readbackVerification);
      }
      if (cached.blastRadius !== undefined) {
        setDraftBlastRadius(cached.blastRadius);
      }
      if (cached.parseMode) {
        userToggledParseModeRef.current = true;
        setParseMode(cached.parseMode);
      }
      if (cached.llmModelConfigId !== undefined) {
        setLlmModelConfigId(cached.llmModelConfigId ?? "");
      }
      if (cached.storyboard.scenes.length > 0) {
        setAnalyzedScriptSig(
          JSON.stringify({
            text: (cached.scriptText ?? "").trim(),
            attachments: (cached.attachments ?? []).map(
              (a) =>
                `${a.name}:${a.assetId ?? ""}:${a.extractedText?.length ?? 0}`,
            ),
          }),
        );
      }
    }
    setPendingPlaceState(readPendingPlaceOperation(projectId));
    draftLoaded.current = true;
  }, [projectId, initialStyle]);

  useEffect(() => {
    if (!draftLoaded.current || readOnly) return;
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const timer = window.setTimeout(() => {
      if (!isCurrentContext(capturedProjectId, capturedInstallVersion)) return;
      const mergedSourceIds = [
        ...new Set([
          ...attachments
            .map((item) => item.assetId)
            .filter((id): id is string => isValidUuid(id)),
          ...sourceAssetIds.filter((id) => isValidUuid(id)),
        ]),
      ];
      writeLocalWorkingDraft(capturedProjectId, {
        storyboard,
        scriptText,
        attachments,
        sourceAssetIds: mergedSourceIds,
        breakdownMeta,
        l5Checklist: draftL5Checklist,
        readbackVerification: draftReadbackReport,
        blastRadius: draftBlastRadius,
        parseMode,
        llmModelConfigId: llmModelConfigId || null,
        userChangedModelFields: { ...userChangedModelFieldsRef.current },
        updatedAt: new Date().toISOString(),
      });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [
    projectId,
    projectInstallVersion,
    isCurrentContext,
    readOnly,
    storyboard,
    scriptText,
    attachments,
    sourceAssetIds,
    breakdownMeta,
    draftL5Checklist,
    draftReadbackReport,
    draftBlastRadius,
    parseMode,
    llmModelConfigId,
  ]);

  const style: DramaStyleSpec = storyboard.style ?? initialStyle;
  const assets: DramaAssetSpec[] = storyboard.assets ?? [];

  const imageModels = useMemo(
    () =>
      serviceModels.filter((m) => m.kind === "image" && isGenerationModel(m)),
    [serviceModels],
  );
  const videoModels = useMemo(
    () =>
      serviceModels.filter((m) => m.kind === "video" && isGenerationModel(m)),
    [serviceModels],
  );
  const activeVideoModel =
    videoModels.find((m) => m.id === style.videoModelConfigId) ?? videoModels[0];
  const modelMaxMs = activeVideoModel
    ? resolveMaxVideoClipDurationMs(activeVideoModel, style)
    : undefined;
  const maxClipMs = storyboardMaxClipMs(storyboard, modelMaxMs);
  const speechModels = useMemo(
    () =>
      serviceModels.filter(
        (m) => m.kind === "audio" && isGenerationModel(m) && !isMusicModel(m),
      ),
    [serviceModels],
  );

  const lastProjectResetKeyRef = useRef(
    `${projectId}:${projectInstallVersion}`,
  );
  useEffect(() => {
    const nextKey = `${projectId}:${projectInstallVersion}`;
    if (lastProjectResetKeyRef.current !== nextKey) {
      lastProjectResetKeyRef.current = nextKey;
      userChangedModelFieldsRef.current = {};
    }
  }, [projectId, projectInstallVersion]);

  useEffect(() => {
    setStoryboard((prev) => {
      const curStyle = prev.style ?? initialStyle;
      let nextImg = curStyle.imageModelConfigId ?? null;
      let nextVid = curStyle.videoModelConfigId ?? null;
      let nextAud = curStyle.speechModelConfigId ?? null;
      let changed = false;

      const curImgObj = nextImg
        ? imageModels.find((m) => m.id === nextImg)
        : undefined;
      const initImgObj = initialStyle.imageModelConfigId
        ? imageModels.find((m) => m.id === initialStyle.imageModelConfigId)
        : undefined;
      if (
        !userChangedModelFieldsRef.current.imageModelConfigId &&
        initialStyle.imageModelConfigId &&
        nextImg !== initialStyle.imageModelConfigId &&
        (!nextImg ||
          !curImgObj ||
          modelAvailabilityTier(curImgObj) >= 2 ||
          (initImgObj !== undefined &&
            modelAvailabilityTier(initImgObj) <
              modelAvailabilityTier(curImgObj)))
      ) {
        nextImg = initialStyle.imageModelConfigId;
        changed = true;
      }

      const curVidObj = nextVid
        ? videoModels.find((m) => m.id === nextVid)
        : undefined;
      const initVidObj = initialStyle.videoModelConfigId
        ? videoModels.find((m) => m.id === initialStyle.videoModelConfigId)
        : undefined;
      if (
        !userChangedModelFieldsRef.current.videoModelConfigId &&
        initialStyle.videoModelConfigId &&
        nextVid !== initialStyle.videoModelConfigId &&
        (!nextVid ||
          !curVidObj ||
          modelAvailabilityTier(curVidObj) >= 2 ||
          (initVidObj !== undefined &&
            modelAvailabilityTier(initVidObj) <
              modelAvailabilityTier(curVidObj)))
      ) {
        nextVid = initialStyle.videoModelConfigId;
        changed = true;
      }

      const curAudObj = nextAud
        ? speechModels.find((m) => m.id === nextAud)
        : undefined;
      const initAudObj = initialStyle.speechModelConfigId
        ? speechModels.find((m) => m.id === initialStyle.speechModelConfigId)
        : undefined;
      if (
        !userChangedModelFieldsRef.current.speechModelConfigId &&
        initialStyle.speechModelConfigId &&
        nextAud !== initialStyle.speechModelConfigId &&
        (!nextAud ||
          !curAudObj ||
          modelAvailabilityTier(curAudObj) >= 2 ||
          (initAudObj !== undefined &&
            modelAvailabilityTier(initAudObj) <
              modelAvailabilityTier(curAudObj)))
      ) {
        nextAud = initialStyle.speechModelConfigId;
        changed = true;
      }

      if (!changed) return prev;
      return {
        ...prev,
        style: {
          ...curStyle,
          imageModelConfigId: nextImg,
          videoModelConfigId: nextVid,
          speechModelConfigId: nextAud,
        },
      };
    });
  }, [imageModels, initialStyle, speechModels, videoModels]);

  const selectedSpeechModel = useMemo(
    () => speechModels.find((m) => m.id === style.speechModelConfigId),
    [speechModels, style.speechModelConfigId],
  );

  useEffect(() => {
    const configId = selectedSpeechModel?.id;
    const capabilities = selectedSpeechModel?.inputRules.voiceLibrary;
    if (!configId || !capabilities) {
      setModelVoices([]);
      return;
    }
    const controller = new AbortController();
    listVoices(configId, controller.signal, {
      connectionId: capabilities.connectionId,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setModelVoices(data.voices.filter((v) => v.compatible));
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setModelVoices([]);
      });
    return () => controller.abort();
  }, [selectedSpeechModel]);

  const canvasSubjects = useMemo(
    () =>
      canvasNodes.filter(
        (node) => node.type === "subject" && isValidUuid(node.id),
      ),
    [canvasNodes],
  );

  const projectImageAssets = useMemo(() => {
    const snapshot = creationClient(projectId).snapshot;
    return (snapshot?.assets ?? []).filter((asset) => asset.kind === "image");
  }, [projectId]);

  const quickScriptStats = useMemo(
    () => computeQuickDramaScriptStats(scriptText, storyboard.title),
    [scriptText, storyboard.title],
  );

  const scriptPreviewLines = useMemo(() => {
    const lines = scriptText
      .split(/\r?\n/)
      .map((ln) => ln.trim())
      .filter(Boolean)
      .slice(0, 6);
    if (lines.length > 0) return lines;
    if (attachments.length > 0) {
      return attachments.slice(0, 6).map((a) => `${a.name} (${a.format})`);
    }
    return [
      storyboard.title ||
        inferDramaTitleFromScript(scriptText, attachments[0]?.name) ||
        t("drama.defaultTitle"),
    ];
  }, [scriptText, attachments, storyboard.title, t]);

  const updateStyle = useCallback(
    (patch: Partial<DramaStyleSpec>) => {
      setPreviewExpiredBanner(false);
      setStoryboard((prev) => ({
        ...prev,
        style: {
          ...(prev.style ?? initialStyle),
          ...patch,
        },
      }));
    },
    [initialStyle],
  );

  const currentScriptSig = useMemo(
    () =>
      JSON.stringify({
        text: scriptText.trim(),
        attachments: attachments.map(
          (a) => `${a.name}:${a.assetId ?? ""}:${a.extractedText?.length ?? 0}`,
        ),
      }),
    [scriptText, attachments],
  );

  const isScriptModifiedSinceBreakdown = Boolean(
    storyboard.scenes.length > 0 &&
      analyzedScriptSig !== null &&
      analyzedScriptSig !== currentScriptSig,
  );

  useEffect(() => {
    if (isScriptModifiedSinceBreakdown) {
      setPreviewState(null);
    }
  }, [isScriptModifiedSinceBreakdown]);

  const formatScriptFileError = useCallback(
    (err: unknown, fallbackName?: string): string => {
      if (err instanceof ScriptFileFormatError) {
        if (err.code === "legacy_doc") {
          return t("drama.import.legacyDocError", { name: err.fileName });
        }
        if (err.code === "legacy_xls") {
          return t("drama.import.legacyXlsError", { name: err.fileName });
        }
        if (err.code === "empty_file") {
          return t("drama.import.emptyFileError", { name: err.fileName });
        }
        return t("drama.import.unsupportedFormatError", {
          name: err.fileName,
        });
      }
      const msg = errorMessage(err);
      return fallbackName ? `${fallbackName}: ${msg}` : msg;
    },
    [t],
  );

  const removeAttachment = useCallback((attId: string) => {
    setAttachments((prev) => {
      const target = prev.find((item) => item.id === attId);
      const remaining = prev.filter((item) => item.id !== attId);
      if (target) {
        if (target.extractedText) {
          setScriptText((curr) =>
            removeExtractedScriptBlock(curr, target.extractedText),
          );
        }
        if (
          target.assetId &&
          !remaining.some((item) => item.assetId === target.assetId)
        ) {
          setSourceAssetIds((ids) =>
            ids.filter((id) => id !== target.assetId),
          );
        }
      }
      return remaining;
    });
    setPreviewState(null);
  }, []);

  const handleScriptFiles = async (files: File[]) => {
    if (!files.length || readOnly) return;
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const controller = createScopedController();
    setError("");
    setFileBanner("");
    setImportingFile(true);
    try {
      const nextAttachments: DramaScriptAttachment[] = [];
      const extractedBlocks: string[] = [];
      const registeredIds: string[] = [];
      const failures: string[] = [];

      for (const file of files) {
        if (controller.signal.aborted) return;
        try {
          const extracted = await extractScriptFileText(file, {
            allowBackendOnlyBinary: true,
          });
          let registeredAssetId: string | null = null;
          try {
            const uploaded = await uploads.prepare([file], controller.signal);
            registeredAssetId = uploaded[0]?.id ?? null;
            if (registeredAssetId) registeredIds.push(registeredAssetId);
          } catch (uploadErr) {
            if (controller.signal.aborted) return;
            if (!extracted.text) throw uploadErr;
            failures.push(`${file.name} (${errorMessage(uploadErr)})`);
          }
          if (!extracted.text && !registeredAssetId) {
            throw new ScriptFileFormatError("empty_file", file.name);
          }
          nextAttachments.push({
            id: crypto.randomUUID(),
            name: file.name,
            format: extracted.format,
            assetId: registeredAssetId,
            extractedText: extracted.text,
          });
          if (extracted.text) extractedBlocks.push(extracted.text);
        } catch (fileErr) {
          if (controller.signal.aborted) return;
          failures.push(formatScriptFileError(fileErr, file.name));
        }
      }

      if (!isCurrentContext(capturedProjectId, capturedInstallVersion)) return;

      if (nextAttachments.length > 0) {
        const hadManualTextBefore = Boolean(
          scriptText.trim() && attachments.length === 0,
        );
        setAttachments((prev) => [...prev, ...nextAttachments]);
        if (registeredIds.length > 0) {
          setSourceAssetIds((prev) => [
            ...new Set([...prev, ...registeredIds]),
          ]);
        }
        if (extractedBlocks.length > 0) {
          setScriptText((prev) =>
            [prev.trim(), ...extractedBlocks].filter(Boolean).join("\n\n"),
          );
          if (!hadManualTextBefore) {
            setScriptEditedSinceUpload(false);
          }
        }
        if (!storyboard.title.trim() && nextAttachments[0]) {
          const baseTitle = nextAttachments[0].name
            .replace(/\.[^.]+$/, "")
            .trim();
          if (baseTitle) {
            setStoryboard((prev) => ({ ...prev, title: baseTitle }));
          }
        }
      }

      if (failures.length > 0) {
        setFileBanner(
          nextAttachments.length > 0
            ? t("drama.import.partialFailure", {
                details: failures.join("；"),
              })
            : failures.join(" "),
        );
      }
    } finally {
      releaseScopedController(controller);
      if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
        setImportingFile(false);
      }
    }
  };

  const effectiveParseMode: "llm" | "rule" =
    parseMode !== "rule" && agentModels.length > 0 ? "llm" : "rule";

  const selectedLlmModel = useMemo(
    () =>
      agentModels.find((m) => m.id === llmModelConfigId) ??
      agentModels[0] ??
      null,
    [agentModels, llmModelConfigId],
  );

  const runBreakdown = async (
    preserveEditedAssets: boolean,
  ): Promise<{
    ok: boolean;
    storyboard?: DramaStoryboard;
    l5Checklist?: DramaL5GateChecklist | null;
    sourceAssetIds?: string[];
  }> => {
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const capturedSeq = ++opSeqRef.current;
    if (breakdownControllerRef.current) {
      breakdownControllerRef.current.abort();
      releaseScopedController(breakdownControllerRef.current);
    }
    const controller = createScopedController();
    breakdownControllerRef.current = controller;
    setError("");
    setPreviewExpiredBanner(false);
    setStreamState(
      createInitialBreakdownStreamState(
        effectiveParseMode === "llm" && selectedLlmModel
          ? modelLabel(selectedLlmModel)
          : null,
      ),
    );
    setAnalyzing(true);
    try {
      const uploadedIds = attachments
        .map((item) => item.assetId)
        .filter((id): id is string => isValidUuid(id));
      const allAttachmentsUploaded =
        attachments.length > 0 && uploadedIds.length === attachments.length;
      const useUploadedAssets =
        allAttachmentsUploaded && !scriptEditedSinceUpload;
      const chosenLlmId =
        effectiveParseMode === "llm"
          ? isValidUuid(llmModelConfigId)
            ? llmModelConfigId
            : (selectedLlmModel?.id ?? null)
          : null;
      const explicitOrFileTitle =
        userEditedTitleRef.current && storyboard.title.trim()
          ? storyboard.title.trim()
          : inferDramaTitleFromScript(scriptText, attachments[0]?.name);
      const inferredTitle = explicitOrFileTitle || undefined;

      const handleStreamEvent = (ev: DramaDraftStreamEvent) => {
        if (
          controller.signal.aborted ||
          !isCurrentContext(
            capturedProjectId,
            capturedInstallVersion,
            capturedSeq,
          )
        ) {
          return;
        }
        setStreamState((prev) => applyDramaStreamEvent(prev, ev));
      };

      const { response, source } = await streamStoryboardFromScript(
        capturedProjectId,
        {
          ...(useUploadedAssets
            ? { assetIds: uploadedIds }
            : { text: scriptText }),
          title: inferredTitle,
          style,
          parseMode: effectiveParseMode,
          llmModelConfigId: chosenLlmId,
        },
        {
          existingAssets: preserveEditedAssets ? assets : undefined,
          onEvent: handleStreamEvent,
          onIndeterminateFallback: () => {
            if (
              !controller.signal.aborted &&
              isCurrentContext(
                capturedProjectId,
                capturedInstallVersion,
                capturedSeq,
              )
            ) {
              setStreamState((prev) =>
                prev ? { ...prev, mode: "fallback_indeterminate" } : null,
              );
            }
          },
        },
        controller.signal,
      );

      if (
        controller.signal.aborted ||
        !isCurrentContext(capturedProjectId, capturedInstallVersion, capturedSeq)
      ) {
        return { ok: false };
      }

      setBreakdownMeta(response.breakdownMeta ?? null);
      setDraftL5Checklist(response.l5Checklist ?? null);
      setDraftReadbackReport(response.readbackVerification ?? null);
      setDraftBlastRadius(response.blastRadius ?? null);
      setLastTightenedSec(null);
      setShowL5Drawer(
        Boolean(
          (response.l5Checklist?.blockerCount ?? 0) > 0 ||
            response.readbackVerification?.passed === false,
        ),
      );
      if (source === "backend") {
        await creationClient(capturedProjectId)
          .refresh()
          .catch(() => {});
      }
      if (
        !isCurrentContext(capturedProjectId, capturedInstallVersion, capturedSeq)
      ) {
        return { ok: false };
      }
      const resolvedSrcIds = response.sourceAssetIds?.length
        ? response.sourceAssetIds
        : response.sourceAssetId
          ? [response.sourceAssetId]
          : [];
      if (resolvedSrcIds.length > 0) {
        setSourceAssetIds(resolvedSrcIds);
      }

      const generated = response.storyboard;
      const previousByKey = new Map(assets.map((item) => [item.key, item]));
      const previousByName = new Map(
        assets.map((item) => [
          `${item.kind}:${item.name.trim().toLocaleLowerCase()}`,
          item,
        ]),
      );
      const mergedAssets = (generated.assets ?? []).map((item) => {
        const normName = item.name.trim().toLocaleLowerCase();
        const byKey = previousByKey.get(item.key);
        const match =
          (byKey &&
          byKey.kind === item.kind &&
          byKey.name.trim().toLocaleLowerCase() === normName
            ? byKey
            : undefined) ?? previousByName.get(`${item.kind}:${normName}`);
        if (!match) return item;
        return {
          ...item,
          description: item.anchor
            ? item.description
            : match.description || item.description,
          existingSubjectItemId:
            match.existingSubjectItemId ?? item.existingSubjectItemId ?? null,
          existingAsset: match.existingAsset ?? item.existingAsset ?? null,
          preset: match.preset ?? item.preset,
          defaultVoiceName:
            match.defaultVoiceName ?? item.defaultVoiceName ?? null,
          defaultVoiceSelection:
            match.defaultVoiceSelection ?? item.defaultVoiceSelection ?? null,
          voicePrompt: item.voicePrompt ?? match.voicePrompt ?? null,
        };
      });
      if (preserveEditedAssets) {
        for (const existing of assets) {
          if (
            existing.name.trim() &&
            !mergedAssets.some(
              (m) =>
                m.key === existing.key ||
                (m.kind === existing.kind &&
                  m.name.trim().toLocaleLowerCase() ===
                    existing.name.trim().toLocaleLowerCase()),
            )
          ) {
            mergedAssets.push(existing);
          }
        }
      }

      const resolvedBreakdownTitle = resolveCleanDramaBatchTitle({
        storyboardTitle: generated.title || inferredTitle || "",
        scriptText,
        attachmentName: attachments[0]?.name,
        hostProjectTitle: projectTitle,
        userEditedTitle: userEditedTitleRef.current,
        fallbackTitle: t("drama.defaultTitle"),
      });
      const nextStoryboard = withDerivedDramaTimecodes({
        ...generated,
        title: resolvedBreakdownTitle,
        overview: generated.overview,
        scenes: generated.scenes,
        style: {
          ...(generated.style ?? style),
          aspectRatio: style.aspectRatio,
          stylePreset: style.stylePreset,
          stylePrompt: style.stylePrompt,
          targetEpisodeDurationSec:
            style.targetEpisodeDurationSec ??
            generated.style?.targetEpisodeDurationSec ??
            DEFAULT_TARGET_EPISODE_DURATION_SEC,
          imageModelConfigId: style.imageModelConfigId,
          videoModelConfigId: style.videoModelConfigId,
          speechModelConfigId: style.speechModelConfigId,
        },
        assets: mergedAssets,
      });
      setStoryboard(nextStoryboard);
      const nextTotalShots = totalStoryboardShots(nextStoryboard);
      setActiveSceneTab(
        nextStoryboard.scenes.length > 1 && nextTotalShots > 28 ? 0 : "all",
      );
      setAnalyzedScriptSig(currentScriptSig);
      setPreviewState(null);

      const hasBrowserRaf =
        typeof window !== "undefined" &&
        typeof window.requestAnimationFrame === "function";
      const reducedMotion =
        hasBrowserRaf &&
        typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (hasBrowserRaf && !reducedMotion && effectiveParseMode === "llm") {
        setVfxCompleting(true);
        await new Promise((r) => window.setTimeout(r, 180));
        if (
          !isCurrentContext(
            capturedProjectId,
            capturedInstallVersion,
            capturedSeq,
          )
        ) {
          return { ok: false };
        }
      }
      return {
        ok: true,
        storyboard: nextStoryboard,
        l5Checklist: response.l5Checklist ?? null,
        sourceAssetIds: resolvedSrcIds,
      };
    } catch (err) {
      if (
        !controller.signal.aborted &&
        isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        setError(errorMessage(err));
      }
      return { ok: false };
    } finally {
      if (breakdownControllerRef.current === controller) {
        breakdownControllerRef.current = null;
      }
      releaseScopedController(controller);
      if (
        isCurrentContext(capturedProjectId, capturedInstallVersion, capturedSeq)
      ) {
        setAnalyzing(false);
        setVfxCompleting(false);
        setStreamState(null);
      }
    }
  };

  const hasScriptInput = Boolean(
    scriptText.trim() || attachments.some((item) => item.assetId),
  );

  const goToStep = async (target: WizardStep) => {
    setError("");
    setPreviewExpiredBanner(false);
    if (target > 1 && !hasScriptInput && !storyboard.scenes.length) {
      setError(t("drama.import.requiredHint"));
      return;
    }
    if (
      target >= 2 &&
      (isScriptModifiedSinceBreakdown ||
        (assets.length === 0 && storyboard.scenes.length === 0)) &&
      hasScriptInput
    ) {
      const res = await runBreakdown(assets.length > 0);
      if (!res.ok) return;
    } else if (
      target === 3 &&
      (storyboard.scenes.length === 0 || isScriptModifiedSinceBreakdown) &&
      hasScriptInput
    ) {
      const res = await runBreakdown(true);
      if (!res.ok) return;
    }
    setStep(target);
  };

  const ensureRegisteredSourceAssetId = useCallback(async (): Promise<
    string | null
  > => {
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const client = creationClient(capturedProjectId);
    const projectAssets = client.snapshot?.assets ?? [];
    const existingRegistered = [
      ...attachments
        .map((a) => a.assetId)
        .filter((id): id is string => Boolean(id)),
      ...sourceAssetIds,
    ].find(
      (id) =>
        isValidUuid(id) &&
        projectAssets.some(
          (a) => a.id === id && (a.kind === "text" || a.kind === "file"),
        ),
    );
    if (existingRegistered) return existingRegistered;

    const textToRegister =
      scriptText.trim() ||
      storyboard.scenes
        .flatMap((sc) => [sc.title, ...sc.shots.map((sh) => sh.text)])
        .join("\n");
    if (!textToRegister.trim()) return null;

    const written = await client.writeText(
      storyboard.title.trim() || "short-drama-script",
      textToRegister,
    );
    if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
      setSourceAssetIds((prev) => [...new Set([written.assetId, ...prev])]);
    }
    return written.assetId;
  }, [
    projectId,
    projectInstallVersion,
    isCurrentContext,
    sourceAssetIds,
    attachments,
    scriptText,
    storyboard,
  ]);

  const ensureRegisteredSourceAssetIdRef = useRef(ensureRegisteredSourceAssetId);
  ensureRegisteredSourceAssetIdRef.current = ensureRegisteredSourceAssetId;

  const preparedPayloadKey = useMemo(
    () => JSON.stringify({ storyboard, placeMode }),
    [storyboard, placeMode],
  );

  useEffect(() => {
    if (
      step !== 3 ||
      totalStoryboardShots(storyboard) === 0 ||
      isScriptModifiedSinceBreakdown
    ) {
      setPreviewLoading(false);
      return;
    }
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const controller = createScopedController();
    setPreviewLoading(true);
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const fallbackSourceId =
            await ensureRegisteredSourceAssetIdRef.current();
          if (
            controller.signal.aborted ||
            !isCurrentContext(capturedProjectId, capturedInstallVersion)
          ) {
            return;
          }
          const sanitized = sanitizeStoryboardForBackend(storyboard, {
            fallbackSourceAssetId: fallbackSourceId,
            projectAssets:
              creationClient(capturedProjectId).snapshot?.assets ?? [],
          });
          const response = await previewStoryboard(
            capturedProjectId,
            {
              storyboard: sanitized,
              mode: placeMode,
            },
            controller.signal,
          );
          if (
            !controller.signal.aborted &&
            isCurrentContext(capturedProjectId, capturedInstallVersion)
          ) {
            setPreviewState({ key: preparedPayloadKey, response });
          }
        } catch (err) {
          if (
            !controller.signal.aborted &&
            isCurrentContext(capturedProjectId, capturedInstallVersion)
          ) {
            setPreviewState(null);
            setError(errorMessage(err));
          }
        } finally {
          releaseScopedController(controller);
          if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
            setPreviewLoading(false);
          }
        }
      })();
    }, 220);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
      releaseScopedController(controller);
    };
  }, [
    step,
    storyboard,
    placeMode,
    projectId,
    projectInstallVersion,
    isCurrentContext,
    createScopedController,
    releaseScopedController,
    preparedPayloadKey,
    isScriptModifiedSinceBreakdown,
  ]);

  const toggleAssetSettings = (key: string) => {
    setExpandedAssetKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const toggleShotEditor = (shotUid: string) => {
    setExpandedShotIds((prev) => {
      const next = new Set(prev);
      if (next.has(shotUid)) next.delete(shotUid);
      else next.add(shotUid);
      return next;
    });
  };

  const addAsset = (kind: DramaAssetKind) => {
    const prefix =
      kind === "character" ? "char" : kind === "scene" ? "scene" : "prop";
    let idx = assets.filter((a) => a.kind === kind).length + 1;
    while (assets.some((a) => a.key === `${prefix}_${idx}`)) idx += 1;
    const key = `${prefix}_${idx}`;
    const next: DramaAssetSpec = {
      key,
      kind,
      name: "",
      description: "",
      existingSubjectItemId: null,
      existingAsset: null,
      preset: kind === "character" ? "three-view" : "none",
      defaultVoiceName: null,
    };
    setStoryboard((prev) => ({
      ...prev,
      assets: [...(prev.assets ?? []), next],
    }));
    if (assetFilter !== "all" && assetFilter !== kind) {
      setAssetFilter(kind);
    }
  };

  const updateAsset = (key: string, patch: Partial<DramaAssetSpec>) => {
    setPreviewExpiredBanner(false);
    setStoryboard((prev) => ({
      ...prev,
      assets: (prev.assets ?? []).map((item) =>
        item.key === key ? { ...item, ...patch } : item,
      ),
    }));
  };

  const removeAsset = (key: string) => {
    setPreviewExpiredBanner(false);
    setStoryboard((prev) => ({
      ...prev,
      assets: (prev.assets ?? []).filter((item) => item.key !== key),
      scenes: prev.scenes.map((scene) => ({
        ...scene,
        shots: scene.shots.map((shot) => ({
          ...shot,
          characterKeys: shot.characterKeys?.filter((k) => k !== key),
          propKeys: shot.propKeys?.filter((k) => k !== key),
          ...omitShotDirectionAsset(shot, key),
          sceneKey: shot.sceneKey === key ? null : shot.sceneKey,
          speakerKey: shot.speakerKey === key ? null : shot.speakerKey,
        })),
      })),
    }));
  };

  const resolveProjectImageAssetRef = (assetId: string) => {
    const found = creationClient(projectId).snapshot?.assets.find(
      (a) => a.id === assetId,
    );
    return found ? assetReference(found) : { assetId };
  };

  const handleUploadAssetRef = async (targetKey: string, file: File) => {
    if (!targetKey || readOnly) return;
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const controller = createScopedController();
    setUploadingRefKey(targetKey);
    setError("");
    try {
      const saved = await uploads.prepare([file], controller.signal);
      if (
        saved[0] &&
        isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        updateAsset(targetKey, {
          existingAsset: resolveProjectImageAssetRef(saved[0].id),
        });
      }
    } catch (err) {
      if (
        !(err instanceof DOMException && err.name === "AbortError") &&
        !controller.signal.aborted &&
        isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        setError(errorMessage(err));
      }
    } finally {
      releaseScopedController(controller);
      if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
        setUploadingRefKey(null);
      }
    }
  };

  const updateScene = (
    sceneIndex: number,
    updater: (scene: DramaScene) => DramaScene,
  ) => {
    setPreviewExpiredBanner(false);
    setStoryboard((prev) =>
      withDerivedDramaTimecodes({
        ...prev,
        scenes: prev.scenes.map((sc, idx) =>
          idx === sceneIndex ? updater(sc) : sc,
        ),
      }),
    );
  };

  const updateShot = (
    sceneIndex: number,
    shotIndex: number,
    patch: Partial<DramaShot>,
  ) => {
    const number = patch.number;
    if (number != null) {
      setPreviewExpiredBanner(false);
      setStoryboard((prev) =>
        renumberDramaShot(prev, sceneIndex, shotIndex, number),
      );
      return;
    }
    updateScene(sceneIndex, (scene) => ({
      ...scene,
      shots: editDramaShots(scene.shots, shotIndex, patch),
    }));
  };

  const primaryKnownSourceId =
    sourceAssetIds.find((id) => isValidUuid(id)) ??
    attachments
      .map((a) => a.assetId)
      .find((id): id is string => isValidUuid(id)) ??
    "local-script";

  const addScene = () => {
    const nextIdx = storyboard.scenes.length + 1;
    const epId = storyboard.episodeId?.trim() || "1";
    const scId = `${epId}-${nextIdx}`;
    const defaultSceneKey =
      assets.find((a) => a.kind === "scene")?.key ?? null;
    const shotKey = `s${String(nextIdx).padStart(2, "0")}_sh_${crypto.randomUUID().slice(0, 6)}`;
    const newScene: DramaScene = {
      sceneId: scId,
      title: t("drama.shots.sceneDefaultTitle", { index: nextIdx }),
      shots: [
        {
          number: `${scId}-01`,
          shotKey,
          sceneId: scId,
          durationMs: DEFAULT_SHOT_DURATION_MS,
          text: "",
          sources: [{ assetId: primaryKnownSourceId, locator: "L1" }],
          characterKeys: [],
          sceneKey: defaultSceneKey,
          propKeys: [],
          visualPrompt: "",
          motionPrompt: "",
          speakerKey: null,
          dialogue: null,
          soundCue: null,
        },
      ],
    };
    setPreviewExpiredBanner(false);
    setStoryboard((prev) =>
      withDerivedDramaTimecodes({
        ...prev,
        scenes: [...prev.scenes, newScene],
      }),
    );
    setActiveSceneTab("all");
    setExpandedShotIds((prev) => new Set([...prev, shotKey]));
  };

  const deleteScene = (sceneIndex: number) => {
    setPreviewExpiredBanner(false);
    setStoryboard((prev) =>
      withDerivedDramaTimecodes({
        ...prev,
        scenes: prev.scenes.filter((_, idx) => idx !== sceneIndex),
      }),
    );
    setActiveSceneTab("all");
  };

  const addShotToScene = (sceneIndex: number) => {
    const shotKey = `s${String(sceneIndex + 1).padStart(2, "0")}_sh_${crypto.randomUUID().slice(0, 6)}`;
    const allNums = storyboard.scenes.flatMap((sc) =>
      sc.shots.map((sh) => sh.number),
    );
    updateScene(sceneIndex, (scene) => {
      const epId = storyboard.episodeId?.trim() || "1";
      const scId = scene.sceneId?.trim() || `${epId}-${sceneIndex + 1}`;
      const lastShot = scene.shots.at(-1);
      const nextNum = storyboard.idsFrozen
        ? nextPatchShotNumber(allNums, lastShot?.number, scId)
        : `${scId}-${String(scene.shots.length + 1).padStart(2, "0")}`;
      const previousSceneKey =
        lastShot?.sceneKey ??
        assets.find((a) => a.kind === "scene")?.key ??
        null;
      return {
        ...scene,
        shots: [
          ...scene.shots,
          {
            number: nextNum,
            shotKey,
            sceneId: scId,
            segmentId: lastShot?.segmentId ?? null,
            durationMs: DEFAULT_SHOT_DURATION_MS,
            text: "",
            sources: [{ assetId: primaryKnownSourceId, locator: "L1" }],
            characterKeys: [],
            sceneKey: previousSceneKey,
            propKeys: [],
            visualPrompt: "",
            motionPrompt: "",
            speakerKey: null,
            dialogue: null,
            soundCue: null,
          },
        ],
      };
    });
    setExpandedShotIds((prev) => new Set([...prev, shotKey]));
  };

  const deleteShotFromScene = (sceneIndex: number, shotIndex: number) => {
    updateScene(sceneIndex, (scene) => ({
      ...scene,
      shots: editDramaShots(scene.shots, shotIndex, null),
    }));
  };

  const handleRegisterUnregisteredL2Asset = (issue: DramaL5GateIssue) => {
    if (readOnly) return;
    const rawName = String(
      issue.actionParams?.assetName ?? issue.assetKey ?? "",
    ).trim();
    if (!rawName) return;
    const shotIdsParam = Array.isArray(issue.actionParams?.shotIds)
      ? (issue.actionParams.shotIds as unknown[]).map((x) => String(x))
      : issue.shotId
        ? [issue.shotId]
        : [];
    const targetShotSet = new Set(shotIdsParam);

    let nextIdx = assets.filter((a) => a.kind === "character").length + 1;
    while (
      assets.some(
        (a) =>
          a.key === `char_${String(nextIdx).padStart(2, "0")}` ||
          a.key === `char_${nextIdx}`,
      )
    ) {
      nextIdx += 1;
    }
    const newKey = `char_${String(nextIdx).padStart(2, "0")}`;
    const desc = t("drama.template.charConsistency", { name: rawName });
    const newCard: DramaAssetSpec = {
      key: newKey,
      kind: "character",
      name: rawName,
      description: desc,
      anchor: desc,
      preset: "three-view",
      existingSubjectItemId: null,
      existingAsset: null,
      defaultVoiceName: null,
    };

    setPreviewExpiredBanner(false);
    setStoryboard((prev) =>
      withDerivedDramaTimecodes({
        ...prev,
        assets: [...(prev.assets ?? []), newCard],
        scenes: prev.scenes.map((sc) => ({
          ...sc,
          shots: sc.shots.map((sh) => {
            const mentionsUnreg =
              targetShotSet.has(sh.number) ||
              sh.dialogueSpec?.speakerRef?.includes(rawName) ||
              sh.subjectRefs?.some((r) => r.assetKey.includes(rawName)) ||
              sh.counterpartRefs?.some((r) => r.includes(rawName));
            if (!mentionsUnreg) return sh;
            const nextChars = [
              ...new Set([...(sh.characterKeys ?? []), newKey]),
            ];
            const nextSubjRefs = (sh.subjectRefs ?? []).map((sr) =>
              sr.assetKey.includes(rawName)
                ? { ...sr, assetKey: `@${newKey}` }
                : sr,
            );
            const nextCounterRefs = (sh.counterpartRefs ?? []).map((cr) =>
              cr.includes(rawName) ? `@${newKey}` : cr,
            );
            const isSpeaker = Boolean(
              sh.dialogueSpec?.speakerRef?.includes(rawName) ||
                sh.dialogueSpec?.speakerLabel === rawName,
            );
            const nextDialogueSpec = sh.dialogueSpec
              ? {
                  ...sh.dialogueSpec,
                  ...(isSpeaker ? { speakerRef: `@${newKey}` } : {}),
                }
              : sh.dialogueSpec;
            return {
              ...sh,
              characterKeys: nextChars,
              ...(nextSubjRefs.length > 0 ? { subjectRefs: nextSubjRefs } : {}),
              ...(nextCounterRefs.length > 0
                ? { counterpartRefs: nextCounterRefs }
                : {}),
              ...(nextDialogueSpec ? { dialogueSpec: nextDialogueSpec } : {}),
              ...(isSpeaker ? { speakerKey: newKey } : {}),
            };
          }),
        })),
      }),
    );

    setDraftL5Checklist((prev) => {
      if (!prev) return prev;
      const remaining = prev.items.filter((it) => it.id !== issue.id);
      const blockerCount = remaining.filter(
        (it) => it.severity === "blocker",
      ).length;
      if (blockerCount === 0) {
        setShowL5Drawer(false);
      }
      const warningCount = remaining.filter(
        (it) => it.severity === "warning",
      ).length;
      return {
        ...prev,
        passed: blockerCount === 0,
        blockerCount,
        warningCount,
        unregisteredCharacterNames: prev.unregisteredCharacterNames.filter(
          (n) => n !== rawName,
        ),
        items: remaining,
      };
    });

    onNotify?.(
      t("drama.l5.registeredToast", {
        name: rawName,
        count: Math.max(1, targetShotSet.size),
      }),
    );
  };

  const handleAdjustTargetDurationSec = (
    targetSec: number,
    notifyUser = false,
  ) => {
    if (readOnly) return;
    setPreviewExpiredBanner(false);
    const normalizedTarget = Math.max(0, Math.round(targetSec));
    setStoryboard((prev) => ({
      ...prev,
      style: {
        ...(prev.style ?? initialStyle),
        targetEpisodeDurationSec: normalizedTarget,
      },
      ...(prev.l1Constitution
        ? {
            l1Constitution: {
              ...prev.l1Constitution,
              targetEpisodeDurationSec: normalizedTarget,
            },
          }
        : {}),
    }));
    setDraftL5Checklist((prev) => {
      if (!prev) return prev;
      const actual =
        Math.round(totalStoryboardDurationMs(storyboard) / 100) / 10;
      const over =
        normalizedTarget > 0 && actual > normalizedTarget * 1.2 + 1e-6;
      const pct =
        over && normalizedTarget > 0
          ? Math.round(
              ((actual - normalizedTarget) / normalizedTarget) * 1000,
            ) / 10
          : 0;
      const excess = over
        ? Math.round((actual - normalizedTarget) * 10) / 10
        : 0;
      return {
        ...prev,
        targetDurationSec: normalizedTarget,
        actualDurationSec: actual,
        episodeOverBudget: over,
        overBudgetPct: pct,
        excessSec: excess,
        trimProposals: over ? prev.trimProposals : [],
      };
    });
    if (notifyUser) {
      onNotify?.(
        normalizedTarget <= 0
          ? t("drama.verify.adjustedTargetNaturalToast")
          : t("drama.verify.adjustedTargetToast", {
              seconds: normalizedTarget,
            }),
      );
    }
  };

  const handleAdoptTrimProposal = (proposal: DramaStoryboardTrimProposal) => {
    if (readOnly) return;
    setPreviewExpiredBanner(false);
    const beforeMs = totalStoryboardDurationMs(storyboard);
    const trimmed = applyTrimProposalToStoryboard(storyboard, proposal, modelMaxMs);
    if (trimmed === storyboard) return;
    const nextStoryboard = withDerivedDramaTimecodes(trimmed);
    const afterMs = totalStoryboardDurationMs(nextStoryboard);
    const updatedTotalSec = Math.round(afterMs / 100) / 10;
    const actualSavedSec = Math.max(
      0,
      Math.round((beforeMs - afterMs) / 100) / 10,
    );
    const reportedSavedSec =
      actualSavedSec > 0 ? actualSavedSec : proposal.savedSec;
    setStoryboard(nextStoryboard);
    if (actualSavedSec > 0) {
      setLastTightenedSec(
        (prev) => Math.round(((prev ?? 0) + actualSavedSec) * 10) / 10,
      );
    }
    const nextSlack = computeTightenableSlackSec(nextStoryboard);
    setDraftL5Checklist((prev) => {
      if (!prev) return prev;
      const target =
        style.targetEpisodeDurationSec ??
        prev.targetDurationSec ??
        DEFAULT_TARGET_EPISODE_DURATION_SEC;
      const over = target > 0 && updatedTotalSec > target * 1.2 + 1e-6;
      const pct =
        over && target > 0
          ? Math.round(((updatedTotalSec - target) / target) * 1000) / 10
          : 0;
      const excess = over
        ? Math.round((updatedTotalSec - target) * 10) / 10
        : 0;
      const remainingProposals = (prev.trimProposals ?? []).filter(
        (p) =>
          p.id !== proposal.id &&
          !p.shotNumbers.some((n) => proposal.shotNumbers.includes(n)),
      );
      return {
        ...prev,
        actualDurationSec: updatedTotalSec,
        totalTightenableSec: nextSlack.totalSavedSec,
        episodeOverBudget: over,
        overBudgetPct: pct,
        excessSec: excess,
        trimProposals: over ? remainingProposals : [],
      };
    });
    onNotify?.(
      t("drama.verify.adoptedTrimToast", {
        shots: proposal.shotNumbers.join(" / "),
        seconds: reportedSavedSec,
      }),
    );
  };

  const handleTightenAllSlack = () => {
    if (readOnly) return;
    const tightened = tightenAllStoryboardSlack(storyboard);
    if (tightened.updatedCount === 0 || tightened.savedSec <= 0) return;
    setPreviewExpiredBanner(false);
    const nextStoryboard = withDerivedDramaTimecodes(tightened.storyboard);
    const updatedTotalSec =
      Math.round(totalStoryboardDurationMs(nextStoryboard) / 100) / 10;
    setStoryboard(nextStoryboard);
    setLastTightenedSec(
      (prev) => Math.round(((prev ?? 0) + tightened.savedSec) * 10) / 10,
    );
    setDraftL5Checklist((prev) => {
      if (!prev) return prev;
      const target =
        style.targetEpisodeDurationSec ??
        prev.targetDurationSec ??
        DEFAULT_TARGET_EPISODE_DURATION_SEC;
      const over = target > 0 && updatedTotalSec > target * 1.2 + 1e-6;
      const pct =
        over && target > 0
          ? Math.round(((updatedTotalSec - target) / target) * 1000) / 10
          : 0;
      const excess = over
        ? Math.round((updatedTotalSec - target) * 10) / 10
        : 0;
      const remainingNonTighten = (prev.trimProposals ?? []).filter(
        (p) => p.action !== "tighten",
      );
      return {
        ...prev,
        actualDurationSec: updatedTotalSec,
        totalTightenableSec: 0,
        episodeOverBudget: over,
        overBudgetPct: pct,
        excessSec: excess,
        trimProposals: over ? remainingNonTighten : [],
      };
    });
    onNotify?.(
      t("drama.verify.tightenedAllToast", {
        count: tightened.updatedCount,
        seconds: tightened.savedSec,
      }),
    );
  };

  const handleApplyL5DurationSuggestion = (issue: DramaL5GateIssue) => {
    if (readOnly || !issue.shotId) return;
    const rawMs = Number(issue.actionParams?.recommendedDurationMs ?? 0);
    const rawSec = Number(issue.actionParams?.recommendedSec ?? 0);
    const recMs =
      Number.isFinite(rawMs) && rawMs > 0
        ? Math.round(rawMs)
        : Number.isFinite(rawSec) && rawSec > 0
          ? Math.round(rawSec * 1000)
          : 0;
    if (recMs <= 0) return;
    setPreviewExpiredBanner(false);
    setLastTightenedSec(null);
    setStoryboard((prev) =>
      withDerivedDramaTimecodes({
        ...prev,
        scenes: prev.scenes.map((sc) => ({
          ...sc,
          shots: sc.shots.map((sh) =>
            sh.number === issue.shotId ? { ...sh, durationMs: recMs } : sh,
          ),
        })),
      }),
    );
  };

  const handleRebreakSegment = async (segment: DramaL3Segment) => {
    if (readOnly || rebreakingSegId) return;
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const controller = createScopedController();
    setRebreakingSegId(segment.id);
    setError("");
    try {
      const fallbackSourceId = await ensureRegisteredSourceAssetId();
      if (
        controller.signal.aborted ||
        !isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        return;
      }
      const sanitized = sanitizeStoryboardForBackend(storyboard, {
        fallbackSourceAssetId: fallbackSourceId,
        projectAssets:
          creationClient(capturedProjectId).snapshot?.assets ?? [],
      });
      const chosenLlmId =
        effectiveParseMode === "llm"
          ? isValidUuid(llmModelConfigId)
            ? llmModelConfigId
            : (selectedLlmModel?.id ?? null)
          : null;
      const result = await rebreakStoryboardSegment(
        capturedProjectId,
        {
          storyboard: sanitized,
          segmentId: segment.id,
          directorNote: rebreakNote.trim() || null,
          parseMode: effectiveParseMode,
          llmModelConfigId: chosenLlmId,
        },
        controller.signal,
      );
      if (
        controller.signal.aborted ||
        !isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        return;
      }
      setStoryboard(withDerivedDramaTimecodes(result.storyboard));
      setDraftL5Checklist(result.l5Checklist);
      if (result.readbackVerification !== undefined) {
        setDraftReadbackReport(result.readbackVerification);
      }
      setDraftBlastRadius(result.blastRadius);
      setBreakdownMeta(result.breakdownMeta);
      setRebreakTargetSegId(null);
      setRebreakNote("");
      onNotify?.(t("drama.l3.rebreakToast", { segmentId: segment.id }));
    } catch (err) {
      if (
        !controller.signal.aborted &&
        isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        setError(errorMessage(err));
      }
    } finally {
      releaseScopedController(controller);
      if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
        setRebreakingSegId(null);
      }
    }
  };

  const handlePlaceOnCanvas = async (autoStartAnchors = false) => {
    if (readOnly || placing) return;
    const shotCount = totalStoryboardShots(storyboard);
    if (shotCount === 0) return;
    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const controller = createScopedController();
    setError("");
    setPlacing(true);
    try {
      const rawStoryboard: DramaStoryboard = {
        ...storyboard,
        title: resolveCleanDramaBatchTitle({
          storyboardTitle: storyboard.title,
          scriptText,
          attachmentName: attachments[0]?.name,
          hostProjectTitle: projectTitle,
          userEditedTitle: userEditedTitleRef.current,
          fallbackTitle: t("drama.defaultTitle"),
        }),
        style,
        assets,
      };

      const fallbackSourceId = await ensureRegisteredSourceAssetId();
      if (
        controller.signal.aborted ||
        !isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        return;
      }
      const sanitized = sanitizeStoryboardForBackend(rawStoryboard, {
        fallbackSourceAssetId: fallbackSourceId,
        projectAssets:
          creationClient(capturedProjectId).snapshot?.assets ?? [],
      });

      const activePreview =
        previewState?.key === preparedPayloadKey
          ? previewState.response
          : null;
      if (!activePreview) {
        setError(t("drama.gate.previewRequired"));
        return;
      }

      const storedPending = readPendingPlaceOperation(capturedProjectId);
      const reusePending =
        storedPending &&
        storedPending.confirmedVersion === activePreview.version &&
        storedPending.mode === placeMode &&
        storedPending.storyboardKey === preparedPayloadKey
          ? storedPending
          : null;
      const operationId = reusePending?.operationId ?? crypto.randomUUID();
      const pendingOp: DramaPendingPlaceOperation = {
        operationId,
        confirmedVersion: activePreview.version,
        mode: placeMode,
        storyboardKey: preparedPayloadKey,
        status: "submitting",
      };
      writePendingPlaceOperation(capturedProjectId, pendingOp);
      setPendingPlaceState(pendingOp);

      if (reusePending?.status === "uncertain") {
        await queryCommandReceipt(
          capturedProjectId,
          operationId,
          controller.signal,
        );
      }

      let receipt;
      try {
        receipt = await placeStoryboard(
          capturedProjectId,
          {
            confirmedVersion: activePreview.version,
            mode: placeMode,
            storyboard: sanitized,
            operationId,
          },
          controller.signal,
        );
      } catch (placeErr) {
        if (
          controller.signal.aborted ||
          !isCurrentContext(capturedProjectId, capturedInstallVersion)
        ) {
          return;
        }
        if (isPreviewExpiredError(placeErr)) {
          clearPendingPlaceOperation(capturedProjectId);
          setPendingPlaceState(null);
          const refreshedPreview = await previewStoryboard(
            capturedProjectId,
            {
              storyboard: sanitized,
              mode: placeMode,
            },
            controller.signal,
          );
          if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
            setPreviewState({
              key: preparedPayloadKey,
              response: refreshedPreview,
            });
            setPreviewExpiredBanner(true);
          }
          return;
        }
        if (isUncertainWriteError(placeErr)) {
          const uncertainOp: DramaPendingPlaceOperation = {
            ...pendingOp,
            status: "uncertain",
          };
          writePendingPlaceOperation(capturedProjectId, uncertainOp);
          setPendingPlaceState(uncertainOp);
          setError(errorMessage(placeErr));
          return;
        }
        clearPendingPlaceOperation(capturedProjectId);
        setPendingPlaceState(null);
        setError(errorMessage(placeErr));
        return;
      }

      clearPendingPlaceOperation(capturedProjectId);
      setPendingPlaceState(null);
      clearLocalWorkingDraft(capturedProjectId);
      if (
        receipt.readbackVerification &&
        !receipt.readbackVerification.passed &&
        isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        onNotify?.(
          t("drama.bar.readbackFailToast", {
            count: receipt.readbackVerification.discrepancies.length,
            summary:
              receipt.readbackVerification.discrepancies[0]?.message ??
              receipt.readbackVerification.summary,
          }),
        );
      }

      if (
        syncTimelineAfterPlace &&
        (placeMode === "workbench_workflow" ||
          placeMode === "progressive_workflow")
      ) {
        try {
          const syncRes = await syncStoryboardTimeline(
            capturedProjectId,
            {
              workflowId: receipt.workflowId,
              aspectRatio: sanitized.style?.aspectRatio,
              storyboard: sanitized,
            },
            controller.signal,
          );
          if (
            syncRes.readbackVerification &&
            !syncRes.readbackVerification.passed &&
            isCurrentContext(capturedProjectId, capturedInstallVersion)
          ) {
            onNotify?.(
              t("drama.bar.readbackFailToast", {
                count: syncRes.readbackVerification.discrepancies.length,
                summary:
                  syncRes.readbackVerification.discrepancies[0]?.message ??
                  syncRes.readbackVerification.summary,
              }),
            );
          }
        } catch (syncErr) {
          if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
            onNotify?.(
              t("drama.gate.placeSyncFailedToast", {
                error: errorMessage(syncErr),
              }),
            );
          }
        }
      }

      const changedCanvasItemIds =
        receipt.placedItemIds && receipt.placedItemIds.length > 0
          ? receipt.placedItemIds
          : (receipt.changed ?? [])
              .filter((entry) => entry.objectType === "canvas_item")
              .map((entry) => entry.id);
      let stage1RunIds: string[] = [];
      let expandedAllGenIds: string[] = [];
      let finalEventCursor = receipt.eventCursor ?? undefined;
      let allFocusCanvasIds = changedCanvasItemIds;
      const fullAutopilot =
        autoStartAnchors &&
        imageModels.length > 0 &&
        videoModels.length > 0 &&
        placeMode === "progressive_workflow";

      if (fullAutopilot && receipt.workflowId) {
        const expanded = await expandStoryboardShots(
          capturedProjectId,
          {
            workflowId: receipt.workflowId,
            storyboard: sanitized,
            prepareOutputNodes: true,
          },
          controller.signal,
        ).catch(() => null);
        if (expanded) {
          expandedAllGenIds = expanded.allGenerationItemIds ?? [];
          finalEventCursor = expanded.eventCursor ?? finalEventCursor;
          allFocusCanvasIds = [
            ...new Set([
              ...changedCanvasItemIds,
              ...expanded.createdVideoItemIds,
              ...(expanded.timelineItemId ? [expanded.timelineItemId] : []),
              ...(expanded.finalCutItemId ? [expanded.finalCutItemId] : []),
            ]),
          ];
        }
      }

      try {
        await onBackendPlaced?.(
          allFocusCanvasIds,
          receipt.workflowId,
          finalEventCursor,
        );
      } catch (refreshErr) {
        if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
          onNotify?.(errorMessage(refreshErr));
        }
      }

      if (!isCurrentContext(capturedProjectId, capturedInstallVersion)) return;
      onNotify?.(
        t("drama.gate.placedToast", {
          title: rawStoryboard.title,
          shots: shotCount,
        }),
      );
      if (
        autoStartAnchors &&
        (placeMode === "progressive_workflow" ||
          placeMode === "workbench_workflow")
      ) {
        if (
          fullAutopilot &&
          receipt.workflowId &&
          onLaunchDirectFilmAutopilot
        ) {
          onClose();
          onLaunchDirectFilmAutopilot(
            receipt.workflowId,
            expandedAllGenIds.length > 0 ? expandedAllGenIds : undefined,
          );
          return;
        }
        if (expandedAllGenIds.length > 0) {
          stage1RunIds = expandedAllGenIds;
        } else {
          const discovered = discoverDramaWorkflows(
            creationClient(capturedProjectId).snapshot,
          );
          const placedWf =
            (receipt.workflowId
              ? discovered.find((w) => w.workflowId === receipt.workflowId)
              : undefined) ?? discovered[discovered.length - 1];
          if (placedWf && placedWf.stage1PendingAnchorIds.length > 0) {
            stage1RunIds = [...placedWf.stage1PendingAnchorIds];
          } else {
            const fallbackAnchors = (receipt.assetPlacements ?? [])
              .map((a) => a.anchorImageItemId)
              .filter((id): id is string => Boolean(id));
            if (fallbackAnchors.length > 0) {
              stage1RunIds = [...new Set(fallbackAnchors)];
            } else if (placedWf && placedWf.stage2PendingFrameIds.length > 0) {
              stage1RunIds = [...placedWf.stage2PendingFrameIds];
            }
          }
        }
      }
      onClose();
      if (stage1RunIds.length > 0 && onRunSelectionPipeline) {
        void onRunSelectionPipeline(stage1RunIds, "reuse");
      }
    } catch (err) {
      if (
        !controller.signal.aborted &&
        isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        setError(errorMessage(err));
      }
    } finally {
      releaseScopedController(controller);
      if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
        setPlacing(false);
      }
    }
  };

  const handleDirectFilmFromStep1 = async () => {
    if (readOnly || placing || showVfxStage) return;
    if (!hasScriptInput && storyboard.scenes.length === 0) {
      setError(t("drama.import.requiredHint"));
      return;
    }
    setError("");
    setPreviewExpiredBanner(false);

    let workingSb = storyboard;
    let workingChecklist = draftL5Checklist;
    let knownSrcIds = sourceAssetIds;

    if (storyboard.scenes.length === 0 || isScriptModifiedSinceBreakdown) {
      const broken = await runBreakdown(assets.length > 0);
      if (!broken.ok || !broken.storyboard) return;
      workingSb = broken.storyboard;
      workingChecklist = broken.l5Checklist ?? null;
      if (broken.sourceAssetIds?.length) {
        knownSrcIds = broken.sourceAssetIds;
      }
    }

    const hasHardUnregisteredBlocker = Boolean(
      workingChecklist?.items.some(
        (it) =>
          it.severity === "blocker" && it.code === "l2_unregistered_asset_ref",
      ),
    );

    if (!hasHardUnregisteredBlocker) {
      const optimized = autoOptimizeStoryboardTiming(workingSb, {
        maxClipDurationMs: modelMaxMs,
        adaptTargetToNaturalFloor: true,
      });
      workingSb = withDerivedDramaTimecodes(optimized.storyboard);
      setStoryboard(workingSb);
      if (
        optimized.lengthenedCount > 0 ||
        optimized.splitShotCount > 0 ||
        optimized.tightenedCount > 0 ||
        optimized.adaptedToNaturalDuration
      ) {
        onNotify?.(
          t("drama.timing.autoOptimizedToast", {
            timecode: formatDramaTimecodeMmSs(optimized.totalDurationMs),
          }),
        );
      }
    } else {
      setStep(3);
      return;
    }

    const shotCount = totalStoryboardShots(workingSb);
    if (shotCount === 0) return;

    const capturedProjectId = projectId;
    const capturedInstallVersion = projectInstallVersion;
    const controller = createScopedController();
    setPlacing(true);
    try {
      const rawStoryboard: DramaStoryboard = {
        ...workingSb,
        title: resolveCleanDramaBatchTitle({
          storyboardTitle: workingSb.title,
          scriptText,
          attachmentName: attachments[0]?.name,
          hostProjectTitle: projectTitle,
          userEditedTitle: userEditedTitleRef.current,
          fallbackTitle: t("drama.defaultTitle"),
        }),
        style: workingSb.style ?? style,
      };

      const fallbackSourceId =
        knownSrcIds.find((id) => isValidUuid(id)) ??
        (await ensureRegisteredSourceAssetId());
      if (
        controller.signal.aborted ||
        !isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        return;
      }
      const sanitized = sanitizeStoryboardForBackend(rawStoryboard, {
        fallbackSourceAssetId: fallbackSourceId,
        projectAssets:
          creationClient(capturedProjectId).snapshot?.assets ?? [],
      });

      const previewRes = await previewStoryboard(
        capturedProjectId,
        {
          storyboard: sanitized,
          mode: "progressive_workflow",
        },
        controller.signal,
      );
      if (
        controller.signal.aborted ||
        !isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        return;
      }

      const receipt = await placeStoryboard(
        capturedProjectId,
        {
          confirmedVersion: previewRes.version,
          mode: "progressive_workflow",
          storyboard: sanitized,
          operationId: crypto.randomUUID(),
        },
        controller.signal,
      );
      if (
        controller.signal.aborted ||
        !isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        return;
      }

      clearPendingPlaceOperation(capturedProjectId);
      setPendingPlaceState(null);
      clearLocalWorkingDraft(capturedProjectId);

      const expanded = receipt.workflowId
        ? await expandStoryboardShots(
            capturedProjectId,
            {
              workflowId: receipt.workflowId,
              storyboard: sanitized,
              prepareOutputNodes: true,
            },
            controller.signal,
          ).catch(() => null)
        : null;

      const basePlacedIds =
        receipt.placedItemIds && receipt.placedItemIds.length > 0
          ? receipt.placedItemIds
          : (receipt.changed ?? [])
              .filter((entry) => entry.objectType === "canvas_item")
              .map((entry) => entry.id);
      const allFocusIds = [
        ...new Set([
          ...basePlacedIds,
          ...(expanded?.createdVideoItemIds ?? []),
          ...(expanded?.timelineItemId ? [expanded.timelineItemId] : []),
          ...(expanded?.finalCutItemId ? [expanded.finalCutItemId] : []),
        ]),
      ];

      await onBackendPlaced?.(
        allFocusIds,
        receipt.workflowId,
        expanded?.eventCursor ?? receipt.eventCursor ?? undefined,
      );
      if (!isCurrentContext(capturedProjectId, capturedInstallVersion)) return;

      const hasModelsForAutopilot =
        imageModels.length > 0 && videoModels.length > 0;
      if (!hasModelsForAutopilot) {
        onClose();
        onNotify?.(t("drama.step1.directFilmMissingModelsNotice"));
        return;
      }

      const allGenIds = expanded?.allGenerationItemIds ?? [];
      onClose();
      if (receipt.workflowId && onLaunchDirectFilmAutopilot) {
        onLaunchDirectFilmAutopilot(
          receipt.workflowId,
          allGenIds.length > 0 ? allGenIds : undefined,
        );
      } else if (onRunSelectionPipeline) {
        if (allGenIds.length > 0) {
          void onRunSelectionPipeline(allGenIds, "reuse");
        } else {
          const discovered = discoverDramaWorkflows(
            creationClient(capturedProjectId).snapshot,
          );
          const placedWf =
            (receipt.workflowId
              ? discovered.find((w) => w.workflowId === receipt.workflowId)
              : undefined) ?? discovered[discovered.length - 1];
          if (placedWf && placedWf.allPendingGenerationIds.length > 0) {
            void onRunSelectionPipeline(
              placedWf.allPendingGenerationIds,
              "reuse",
            );
          }
        }
      }
    } catch (err) {
      if (
        !controller.signal.aborted &&
        isCurrentContext(capturedProjectId, capturedInstallVersion)
      ) {
        setError(errorMessage(err));
      }
    } finally {
      releaseScopedController(controller);
      if (isCurrentContext(capturedProjectId, capturedInstallVersion)) {
        setPlacing(false);
      }
    }
  };

  const conflictCount = useMemo(
    () => countConflictingShots(storyboard),
    [storyboard],
  );
  const totalShots = useMemo(
    () => totalStoryboardShots(storyboard),
    [storyboard],
  );
  const totalDurationMs = useMemo(
    () => totalStoryboardDurationMs(storyboard),
    [storyboard],
  );
  const totalDurationSec = useMemo(
    () => Math.round(totalDurationMs / 100) / 10,
    [totalDurationMs],
  );
  const formattedTotalTimecode = useMemo(
    () => formatDramaTimecodeMmSs(totalDurationMs),
    [totalDurationMs],
  );

  const assetByKey = useMemo(
    () => new Map(assets.map((a) => [a.key, a])),
    [assets],
  );
  const characterAssets = useMemo(
    () => assets.filter((a) => a.kind === "character"),
    [assets],
  );
  const sceneAssets = useMemo(
    () => assets.filter((a) => a.kind === "scene"),
    [assets],
  );
  const propAssets = useMemo(
    () => assets.filter((a) => a.kind === "prop"),
    [assets],
  );
  const visibleAssets = useMemo(
    () =>
      assetFilter === "all"
        ? assets
        : assets.filter((a) => a.kind === assetFilter),
    [assets, assetFilter],
  );
  const currentPreview =
    previewState?.key === preparedPayloadKey ? previewState.response : null;
  const referencePreview =
    currentPreview?.progressivePlacement &&
    currentPreview.resolvedCapabilities?.videoModel.directReferenceVideo
      ? currentPreview.clipPlans
      : undefined;
  const draftReferences =
    !currentPreview &&
    (placeMode === "progressive_workflow" || style.progressivePlacement) &&
    activeVideoModel?.inputRules?.videoModes?.includes("reference") &&
    activeVideoModel.inputRules.maxImages > 1
      ? draftL5Checklist?.missingAnchors
      : undefined;
  const partitionedAssets = useMemo(
    () =>
      partitionStoryboardAssets(
        { assets, scenes: storyboard.scenes },
        { clipPlans: referencePreview, missingAnchors: draftReferences },
      ),
    [assets, storyboard.scenes, referencePreview, draftReferences],
  );

  const knownVoiceOptions = useMemo(() => {
    const seedOptions = SEED_AUDIO_VOICE_PRESETS.map((voiceId) => {
      const key = `generation.voice.seed.${voiceId}` as MessageKey;
      return {
        id: voiceId,
        label: hasMessage(key) ? t(key) : voiceId,
      };
    });
    return {
      modelVoices: modelVoices.map((v) => ({
        id: v.voiceId,
        label: v.name || v.voiceId,
      })),
      seedOptions,
      openAiOptions: STANDARD_TTS_VOICES.map((id) => ({ id, label: id })),
    };
  }, [modelVoices, t, locale]);

  const allKnownVoiceIds = useMemo(() => {
    const ids = new Set<string>();
    for (const v of knownVoiceOptions.modelVoices) ids.add(v.id);
    for (const v of knownVoiceOptions.seedOptions) ids.add(v.id);
    for (const v of knownVoiceOptions.openAiOptions) ids.add(v.id);
    return ids;
  }, [knownVoiceOptions]);

  const effectiveTimingWarnings = useMemo(
    () =>
      currentPreview?.timingWarnings ?? computeLocalTimingWarnings(storyboard),
    [currentPreview, storyboard],
  );
  const effectiveConflictCount = Math.max(
    conflictCount,
    effectiveTimingWarnings.length,
  );
  const effectiveL5Checklist =
    currentPreview?.l5Checklist ?? draftL5Checklist ?? null;
  const effectiveBlastRadius =
    currentPreview?.blastRadius ?? draftBlastRadius ?? null;
  const hasUnregisteredL2Blocker = Boolean(
    placeMode !== "text_only" &&
      effectiveL5Checklist &&
      effectiveL5Checklist.items.some(
        (it) =>
          it.severity === "blocker" && it.code === "l2_unregistered_asset_ref",
      ),
  );

  const hasMatchingUncertainPlace = Boolean(
    pendingPlaceState?.status === "uncertain" &&
      pendingPlaceState.storyboardKey === preparedPayloadKey,
  );
  const canConfirmPlace =
    !readOnly &&
    !placing &&
    totalShots > 0 &&
    !hasUnregisteredL2Blocker &&
    !isScriptModifiedSinceBreakdown &&
    !previewLoading &&
    Boolean(currentPreview);

  const isFullyQualityVerified = Boolean(
    breakdownMeta?.engine === "llm" &&
      breakdownMeta.harnessValidated &&
      effectiveL5Checklist?.qualityPassed !== false &&
      draftReadbackReport?.passed !== false,
  );

  const breakdownBadgeText = useMemo(() => {
    if (!breakdownMeta) return null;
    const modelDisplay =
      breakdownMeta.modelName ||
      (selectedLlmModel ? modelLabel(selectedLlmModel) : "LLM");
    if (breakdownMeta.engine === "llm") {
      if (
        !breakdownMeta.harnessValidated ||
        effectiveL5Checklist?.qualityPassed === false
      ) {
        return t("drama.llm.badgeNeedsReview", { model: modelDisplay });
      }
      if (breakdownMeta.repairAttempts > 0) {
        return t("drama.llm.badgeRepaired", {
          model: modelDisplay,
          count: breakdownMeta.repairAttempts,
        });
      }
      return t("drama.llm.badgeVerified", { model: modelDisplay });
    }
    if (breakdownMeta.engine === "rule_fallback") {
      return t("drama.llm.badgeRuleFallback", { model: modelDisplay });
    }
    return t("drama.llm.badgeRule");
  }, [breakdownMeta, effectiveL5Checklist?.qualityPassed, selectedLlmModel, t]);

  const rawTargetDurationSec =
    style.targetEpisodeDurationSec ??
    storyboard.l1Constitution?.targetEpisodeDurationSec ??
    effectiveL5Checklist?.targetDurationSec ??
    DEFAULT_TARGET_EPISODE_DURATION_SEC;
  const effectiveTargetDurationSec =
    typeof rawTargetDurationSec === "number" &&
    Number.isFinite(rawTargetDurationSec)
      ? Math.max(0, Math.round(rawTargetDurationSec))
      : DEFAULT_TARGET_EPISODE_DURATION_SEC;

  const effectiveActualDurationSec =
    totalShots > 0
      ? totalDurationSec
      : (effectiveL5Checklist?.actualDurationSec ?? totalDurationSec);

  const liveSpokenFloorSec = useMemo(
    () => computeSpokenDialogueFloorSec(storyboard),
    [storyboard],
  );
  const formattedSpokenFloorTimecode = useMemo(
    () => formatDramaTimecodeMmSs(Math.round(liveSpokenFloorSec * 1000)),
    [liveSpokenFloorSec],
  );
  const liveTightenable = useMemo(
    () => computeTightenableSlackSec(storyboard),
    [storyboard],
  );

  const isEpisodeOverBudget = Boolean(
    effectiveTargetDurationSec > 0 &&
      effectiveActualDurationSec > effectiveTargetDurationSec * 1.2 + 1e-6,
  );
  const effectiveOverBudgetPct =
    isEpisodeOverBudget && effectiveTargetDurationSec > 0
      ? Math.round(
          ((effectiveActualDurationSec - effectiveTargetDurationSec) /
            effectiveTargetDurationSec) *
            1000,
        ) / 10
      : 0;
  const effectiveExcessSec = isEpisodeOverBudget
    ? Math.round(
        (effectiveActualDurationSec - effectiveTargetDurationSec) * 10,
      ) / 10
    : 0;

  const effectiveTrimProposals = useMemo(() => {
    if (!isEpisodeOverBudget) return [];
    const shotMap = new Map<string, DramaShot>();
    const following = new Map<DramaShot, DramaShot>();
    for (const sc of storyboard.scenes) {
      for (const [index, sh] of sc.shots.entries()) {
        shotMap.set(sh.number, sh);
        const next = sc.shots[index + 1];
        if (next) following.set(sh, next);
      }
    }
    return (effectiveL5Checklist?.trimProposals ?? []).filter((proposal) => {
      const matched = proposal.shotNumbers
        .map((n) => shotMap.get(n))
        .filter((s): s is DramaShot => Boolean(s));
      if (matched.length !== proposal.shotNumbers.length) return false;
      if (proposal.action === "delete") {
        return matched.every((s) =>
          !s.dialogueSpec?.line?.trim() && !s.dialogue?.trim() && !s.propTransitions?.length,
        );
      }
      if (proposal.action === "merge") {
        const [a, b] = matched;
        if (matched.length !== 2 || following.get(a) !== b) return false;
        const targetMs = trimMergeTargetMs(a, b, proposal, maxClipMs);
        return targetMs != null && a.durationMs + b.durationMs - targetMs >= 1000;
      }
      return matched.some(
        (s) => s.durationMs - computeShotTightenFloorMs(s) >= 1000,
      );
    });
  }, [
    isEpisodeOverBudget,
    maxClipMs,
    storyboard.scenes,
    effectiveL5Checklist?.trimProposals,
  ]);

  const filteredL5Items = useMemo(() => {
    return (effectiveL5Checklist?.items ?? []).filter((item) => {
      if (item.code === "l2_state_transition_audit") return false;
      if (item.code === "l4_fast_cut_model_trim_notice") return false;
      if (
        !isEpisodeOverBudget &&
        (item.code === "l1_episode_duration_over_budget" ||
          item.code === "l5_episode_over_budget" ||
          item.code === "l3_segment_over_budget")
      ) {
        return false;
      }
      return true;
    });
  }, [effectiveL5Checklist?.items, isEpisodeOverBudget]);

  const liveBlockerCount = useMemo(
    () => filteredL5Items.filter((it) => it.severity === "blocker").length,
    [filteredL5Items],
  );
  const liveWarningCount = useMemo(
    () => filteredL5Items.filter((it) => it.severity === "warning").length,
    [filteredL5Items],
  );

  const liveLayer1SummaryText = useMemo(() => {
    if (draftReadbackReport && !draftReadbackReport.passed) {
      return draftReadbackReport.summary;
    }
    return t("drama.verify.liveReadbackSummary", {
      scenes: storyboard.scenes.length,
      shots: totalShots,
      timecode: formattedTotalTimecode,
      seconds: totalDurationSec,
      assets: assets.length,
    });
  }, [
    draftReadbackReport,
    storyboard.scenes.length,
    totalShots,
    formattedTotalTimecode,
    totalDurationSec,
    assets.length,
    t,
  ]);

  const showVfxStage = analyzing || vfxCompleting;
  const physicalProgressPct = useMemo(
    () => computePhysicalBreakdownProgress(streamState, vfxCompleting),
    [streamState, vfxCompleting],
  );

  const vfxPresentation = useMemo(
    () =>
      deriveBreakdownVfxPresentation({
        streamState,
        showVfxStage,
        vfxCompleting,
        scriptPreviewLines,
        t,
      }),
    [streamState, showVfxStage, vfxCompleting, scriptPreviewLines, t],
  );

  const steps: { num: WizardStep; label: string }[] = [
    { num: 1, label: t("drama.step3.1") },
    { num: 2, label: t("drama.step3.2") },
    { num: 3, label: t("drama.step3.3") },
  ];

  const stepperNav = (
    <nav className="cw-drama-stepper" aria-label={t("drama.step.aria")}>
      {steps.map((item) => (
        <button
          key={item.num}
          type="button"
          className={`cw-drama-step-btn${step === item.num ? " is-active" : ""}${step > item.num ? " is-done" : ""}`}
          aria-current={step === item.num ? "step" : undefined}
          disabled={showVfxStage || placing}
          onClick={() => void goToStep(item.num)}
        >
          <span className="cw-drama-step-num">
            {step > item.num ? (
              <CanvasIcon name="check" size={11} />
            ) : (
              item.num
            )}
          </span>
          <span>{item.label}</span>
        </button>
      ))}
    </nav>
  );

  const topbarEngineStatusLabel =
    streamState?.modelName ||
    (effectiveParseMode === "llm" && selectedLlmModel
      ? modelLabel(selectedLlmModel)
      : t("drama.step1.engineReadyRule"));

  const handleExitToCanvas = useCallback(() => {
    if (placing) return;
    if (analyzing || vfxCompleting) {
      cancelBreakdown();
    }
    onClose();
  }, [placing, analyzing, vfxCompleting, cancelBreakdown, onClose]);

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, []);

  return (
    <>
      {uploads.dialog}
      <EditorModeSwitchContext.Provider value={null}>
        <div className="cw-drama-fullpage-overlay">
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t("drama.modal.title")}
            tabIndex={-1}
            className="cw-domain-dialog cw-drama-dialog cw-drama-fullpage"
            onKeyDown={(event) => {
              event.stopPropagation();
              if (event.key === "Escape") {
                event.preventDefault();
                handleExitToCanvas();
              }
            }}
          >
            <header className="cw-drama-topbar">
              <div className="cw-drama-topbar-left">
                <button
                  type="button"
                  className="cw-drama-back-btn"
                  data-testid="drama-back-to-canvas"
                  disabled={placing}
                  onClick={handleExitToCanvas}
                >
                  <CanvasIcon name="arrowLeft" size={14} />
                  <span>{t("drama.nav.backToCanvas")}</span>
                </button>
                <span className="cw-drama-topbar-sep" aria-hidden="true" />
                <span className="cw-drama-topbar-title">
                  {storyboard.title.trim() || t("drama.modal.title")}
                </span>
              </div>

              <div className="cw-drama-topbar-center">
                {testShowStepTabs ? stepperNav : null}
              </div>

              <div className="cw-drama-topbar-right">
                <span className="cw-drama-topbar-model">
                  {topbarEngineStatusLabel}
                </span>
              </div>
            </header>

            {error && (
              <p className="cw-domain-error cw-drama-top-error" role="alert">
                {error}
              </p>
            )}

            <div className="cw-domain-body cw-drama-fullpage-body">
              {showVfxStage ? (
                <DramaBreakdownStage
                  analyzing={analyzing}
                  vfxCompleting={vfxCompleting}
                  vfxElapsedSec={vfxElapsedSec}
                  aspectRatio={style.aspectRatio}
                  modelDisplayLabel={topbarEngineStatusLabel}
                  liveStage={vfxPresentation.liveStage}
                  hasAnchored={vfxPresentation.hasAnchored}
                  coveredSegmentIndex={streamState?.coveredSegmentIndex ?? 0}
                  totalSegments={streamState?.totalSegments ?? 0}
                  receivedTokens={streamState?.receivedTokens ?? 0}
                  receivedChars={streamState?.receivedChars ?? 0}
                  displaySegments={vfxPresentation.displaySegments}
                  activeSegmentCursorIndex={
                    vfxPresentation.activeSegmentCursorIndex
                  }
                  liveAssets={vfxPresentation.liveAssets}
                  liveL3Segments={vfxPresentation.liveL3Segments}
                  l4CompletedSegments={streamState?.l4CompletedSegments ?? 0}
                  l4TotalSegments={streamState?.l4TotalSegments ?? 0}
                  liveShots={vfxPresentation.liveShots}
                  streamingPreview={streamState?.streamingPreview ?? null}
                  physicalProgressPct={physicalProgressPct}
                  activeVfxStageLabel={vfxPresentation.activeVfxStageLabel}
                  liveTelemetryText={vfxPresentation.liveTelemetryText}
                  vfxStages={vfxPresentation.vfxStages}
                  onCancel={cancelBreakdown}
                />
              ) : (
                <div className="cw-drama-pane">
                  {step === 1 && (
                    <DramaScriptInputStep
                      formId={formId}
                      readOnly={readOnly}
                      fileBanner={fileBanner}
                      isScriptModifiedSinceBreakdown={
                        isScriptModifiedSinceBreakdown
                      }
                      dragOver={dragOver}
                      importingFile={importingFile}
                      title={storyboard.title}
                      scriptText={scriptText}
                      attachments={attachments}
                      quickScriptStats={quickScriptStats}
                      style={style}
                      effectiveTargetDurationSec={effectiveTargetDurationSec}
                      showAdvanced={showAdvanced}
                      effectiveParseMode={effectiveParseMode}
                      agentModels={agentModels}
                      llmModelConfigId={llmModelConfigId}
                      imageModels={imageModels}
                      videoModels={videoModels}
                      speechModels={speechModels}
                      l1Constitution={storyboard.l1Constitution}
                      showL1Drawer={showL1Drawer}
                      onSetDragOver={setDragOver}
                      onScriptFiles={(files) => void handleScriptFiles(files)}
                      onChangeTitle={(nextTitle) => {
                        userEditedTitleRef.current = Boolean(nextTitle.trim());
                        setStoryboard((prev) => ({
                          ...prev,
                          title: nextTitle,
                        }));
                      }}
                      onFillSample={() => {
                        setFileBanner("");
                        setError("");
                        setStoryboard((prev) => ({
                          ...prev,
                          title: t("drama.import.sampleTitle"),
                          overview: t("drama.import.sampleOverview"),
                        }));
                        setScriptText(t("drama.import.sampleScript"));
                        setScriptEditedSinceUpload(true);
                      }}
                      onRemoveAttachment={removeAttachment}
                      onChangeScriptText={(nextText) => {
                        setScriptText(nextText);
                        setScriptEditedSinceUpload(true);
                      }}
                      onUpdateStyle={updateStyle}
                      onAdjustTargetDurationSec={handleAdjustTargetDurationSec}
                      onToggleAdvanced={() => setShowAdvanced((v) => !v)}
                      onSelectParseMode={(mode) => {
                        userToggledParseModeRef.current = true;
                        setParseMode(mode);
                      }}
                      onChangeLlmModelConfigId={setLlmModelConfigId}
                      onOpenModelSettings={onOpenModelSettings}
                      onChangeStyleModelField={(field, id) => {
                        userChangedModelFieldsRef.current[field] = true;
                        updateStyle({ [field]: id });
                      }}
                      onToggleL1Drawer={() => setShowL1Drawer((v) => !v)}
                      onChangeL1CompiledText={(compiledText) =>
                        setStoryboard((prev) => ({
                          ...prev,
                          l1Constitution: prev.l1Constitution
                            ? {
                                ...prev.l1Constitution,
                                compiledText,
                              }
                            : null,
                        }))
                      }
                    />
                  )}

                  {step === 2 && (
                    <DramaAssetRegistryStep
                      projectId={projectId}
                      readOnly={readOnly}
                      assets={assets}
                      characterAssets={characterAssets}
                      sceneAssets={sceneAssets}
                      propAssets={propAssets}
                      visibleAssets={visibleAssets}
                      partitionedAssets={partitionedAssets}
                      assetFilter={assetFilter}
                      showSecondaryAssets={showSecondaryAssets}
                      expandedAssetKeys={expandedAssetKeys}
                      uploadingRefKey={uploadingRefKey}
                      canvasSubjects={canvasSubjects}
                      lockedNodeIds={lockedNodeIds}
                      projectImageAssets={projectImageAssets}
                      modelVoices={modelVoices}
                      selectedSpeechModel={selectedSpeechModel}
                      knownVoiceOptions={knownVoiceOptions}
                      allKnownVoiceIds={allKnownVoiceIds}
                      breakdownBadgeText={breakdownBadgeText}
                      isFullyQualityVerified={isFullyQualityVerified}
                      breakdownMeta={breakdownMeta}
                      draftReadbackReport={draftReadbackReport}
                      effectiveL5Checklist={effectiveL5Checklist}
                      liveBlockerCount={liveBlockerCount}
                      liveWarningCount={liveWarningCount}
                      isEpisodeOverBudget={isEpisodeOverBudget}
                      effectiveTargetDurationSec={effectiveTargetDurationSec}
                      effectiveActualDurationSec={effectiveActualDurationSec}
                      onSetAssetFilter={setAssetFilter}
                      onToggleSecondaryAssets={() =>
                        setShowSecondaryAssets((v) => !v)
                      }
                      onToggleAssetSettings={toggleAssetSettings}
                      onAddAsset={addAsset}
                      onUpdateAsset={updateAsset}
                      onRemoveAsset={removeAsset}
                      onUploadAssetRef={(assetKey, file) =>
                        void handleUploadAssetRef(assetKey, file)
                      }
                      onResolveProjectImageAssetRef={
                        resolveProjectImageAssetRef
                      }
                    />
                  )}

                  {step === 3 && (
                    <DramaDirectorScriptStep
                      readOnly={readOnly}
                      showVfxStage={showVfxStage}
                      storyboard={storyboard}
                      style={style}
                      assets={assets}
                      assetByKey={assetByKey}
                      characterAssets={characterAssets}
                      sceneAssets={sceneAssets}
                      propAssets={propAssets}
                      activeSceneTab={activeSceneTab}
                      totalShots={totalShots}
                      formattedTotalTimecode={formattedTotalTimecode}
                      breakdownBadgeText={breakdownBadgeText}
                      isFullyQualityVerified={isFullyQualityVerified}
                      breakdownMeta={breakdownMeta}
                      selectedLlmModel={selectedLlmModel}
                      effectiveTargetDurationSec={effectiveTargetDurationSec}
                      effectiveActualDurationSec={effectiveActualDurationSec}
                      effectiveConflictCount={effectiveConflictCount}
                      hasScriptInput={hasScriptInput}
                      liveBlockerCount={liveBlockerCount}
                      liveWarningCount={liveWarningCount}
                      isEpisodeOverBudget={isEpisodeOverBudget}
                      effectiveOverBudgetPct={effectiveOverBudgetPct}
                      effectiveExcessSec={effectiveExcessSec}
                      liveSpokenFloorSec={liveSpokenFloorSec}
                      formattedSpokenFloorTimecode={
                        formattedSpokenFloorTimecode
                      }
                      lastTightenedSec={lastTightenedSec}
                      liveTightenableTotalSavedSec={
                        liveTightenable.totalSavedSec
                      }
                      showL5Drawer={showL5Drawer}
                      draftReadbackReport={draftReadbackReport}
                      liveLayer1SummaryText={liveLayer1SummaryText}
                      effectiveTrimProposals={effectiveTrimProposals}
                      showAllTrimProposals={showAllTrimProposals}
                      filteredL5Items={filteredL5Items}
                      effectiveBlastRadius={effectiveBlastRadius}
                      isScriptModifiedSinceBreakdown={
                        isScriptModifiedSinceBreakdown
                      }
                      hasMatchingUncertainPlace={hasMatchingUncertainPlace}
                      previewExpiredBanner={previewExpiredBanner}
                      clipPlans={currentPreview?.clipPlans ?? []}
                      anchorReconciliation={
                        currentPreview?.anchorReconciliation
                      }
                      rebreakTargetSegId={rebreakTargetSegId}
                      rebreakNote={rebreakNote}
                      rebreakingSegId={rebreakingSegId}
                      expandedShotIds={expandedShotIds}
                      effectiveL5Checklist={effectiveL5Checklist}
                      onSetActiveSceneTab={setActiveSceneTab}
                      onAdjustTargetDurationSec={handleAdjustTargetDurationSec}
                      onFixAllOverflows={() => {
                        setLastTightenedSec(null);
                        setStoryboard((prev) =>
                          withDerivedDramaTimecodes(
                            extendConflictingShots(prev).storyboard,
                          ),
                        );
                      }}
                      onReanalyzeScript={() => void runBreakdown(true)}
                      onAddScene={addScene}
                      onTightenAllSlack={handleTightenAllSlack}
                      onToggleL5Drawer={() => setShowL5Drawer((v) => !v)}
                      onToggleShowAllTrimProposals={() =>
                        setShowAllTrimProposals((v) => !v)
                      }
                      onAdoptTrimProposal={handleAdoptTrimProposal}
                      onRegisterUnregisteredL2Asset={
                        handleRegisterUnregisteredL2Asset
                      }
                      onApplyL5DurationSuggestion={
                        handleApplyL5DurationSuggestion
                      }
                      onUpdateScene={updateScene}
                      onDeleteScene={deleteScene}
                      onAddShotToScene={addShotToScene}
                      onDeleteShotFromScene={deleteShotFromScene}
                      onUpdateShot={updateShot}
                      onToggleShotEditor={toggleShotEditor}
                      onSetRebreakTargetSegId={setRebreakTargetSegId}
                      onSetRebreakNote={setRebreakNote}
                      onRebreakSegment={(seg) => void handleRebreakSegment(seg)}
                    />
                  )}
                </div>
              )}
            </div>

            {!showVfxStage && (
              <footer className="cw-drama-gate">
                {step === 3 && showGateOptions && (
                  <div className="cw-drama-gate-options-drawer">
                    <div
                      className="cw-workspace-mode-switch"
                      role="group"
                      aria-label={t("drama.gate.modeLabel")}
                    >
                      {(
                        [
                          "progressive_workflow",
                          "workbench_workflow",
                          "text_only",
                        ] as const
                      ).map((mode) => (
                        <button
                          key={mode}
                          type="button"
                          aria-pressed={placeMode === mode}
                          disabled={readOnly || placing}
                          onClick={() => {
                            setPreviewExpiredBanner(false);
                            setPlaceMode(mode);
                          }}
                        >
                          {t(`drama.gate.mode.${mode}` as MessageKey)}
                        </button>
                      ))}
                    </div>
                    {(placeMode === "progressive_workflow" ||
                      placeMode === "workbench_workflow") && (
                      <label className="cw-domain-checkbox">
                        <input
                          type="checkbox"
                          checked={syncTimelineAfterPlace}
                          disabled={readOnly || placing}
                          onChange={(event) =>
                            setSyncTimelineAfterPlace(event.target.checked)
                          }
                        />
                        <span>{t("drama.gate.syncTimeline")}</span>
                      </label>
                    )}
                  </div>
                )}

                <div className="cw-domain-footer cw-drama-footer-bar">
                  <div className="cw-drama-footer-left">
                    {step > 1 ? (
                      <button
                        type="button"
                        disabled={showVfxStage || placing}
                        onClick={() =>
                          setStep((prev) => Math.max(1, prev - 1) as WizardStep)
                        }
                      >
                        <CanvasIcon name="arrowLeft" size={13} />
                        {t("drama.nav.back")}
                      </button>
                    ) : (
                      <span className="cw-drama-footer-summary">
                        {effectiveParseMode === "llm" && selectedLlmModel
                          ? t("drama.step1.engineReadyAi", {
                              model: modelLabel(selectedLlmModel),
                            })
                          : t("drama.step1.engineReadyRule")}
                      </span>
                    )}

                    {step === 3 && (
                      <>
                        <span className="cw-drama-footer-summary">
                          {hasUnregisteredL2Blocker
                            ? t("drama.l5.blockerGateHint")
                            : t("drama.shotlist.footerStats", {
                                scenes: storyboard.scenes.length,
                                shots: totalShots,
                                seconds: totalDurationSec,
                              })}
                        </span>
                        <button
                          type="button"
                          className="cw-drama-advanced-toggle"
                          aria-expanded={showGateOptions}
                          onClick={() => setShowGateOptions((v) => !v)}
                        >
                          <span>{t("drama.shotlist.optionsToggle")}</span>
                          <span>{showGateOptions ? "▴" : "▾"}</span>
                        </button>
                      </>
                    )}
                  </div>

                  <div className="cw-drama-footer-right">
                    <button type="button" disabled={placing} onClick={onClose}>
                      {t("common.cancel")}
                    </button>
                    {step === 1 ? (
                      <button
                        type="button"
                        data-testid="drama-direct-film-cta"
                        className="cw-domain-primary"
                        disabled={
                          readOnly ||
                          placing ||
                          showVfxStage ||
                          (!hasScriptInput && storyboard.scenes.length === 0)
                        }
                        onClick={() => void handleDirectFilmFromStep1()}
                      >
                        <CanvasIcon name="play" size={13} />
                        {placing
                          ? t("drama.step1.directFilmRunning")
                          : t("drama.step1.directFilmCta")}
                      </button>
                    ) : step === 2 ? (
                      <button
                        type="button"
                        className="cw-domain-primary"
                        disabled={showVfxStage}
                        onClick={() => void goToStep(3)}
                      >
                        {t("drama.nav.next")}
                        <CanvasIcon name="arrowRight" size={13} />
                      </button>
                    ) : placeMode === "text_only" ? (
                      <button
                        type="button"
                        className="cw-domain-primary"
                        data-testid="drama-place-draft-only"
                        disabled={!canConfirmPlace}
                        onClick={() => void handlePlaceOnCanvas(false)}
                      >
                        <CanvasIcon name="clapperboard" size={14} />
                        {placing
                          ? t("drama.gate.placing")
                          : t("drama.shotlist.placeDraftOnlyCta")}
                      </button>
                    ) : (
                      <>
                        <button
                          type="button"
                          data-testid="drama-place-draft-only"
                          className={
                            imageModels.length > 0
                              ? undefined
                              : "cw-domain-primary"
                          }
                          disabled={!canConfirmPlace}
                          onClick={() => void handlePlaceOnCanvas(false)}
                        >
                          {placing
                            ? t("drama.gate.placing")
                            : t("drama.shotlist.placeDraftOnlyCta")}
                        </button>
                        <button
                          type="button"
                          data-testid="drama-place-and-generate"
                          className={
                            imageModels.length > 0
                              ? "cw-domain-primary"
                              : undefined
                          }
                          disabled={!canConfirmPlace || imageModels.length === 0}
                          title={
                            imageModels.length === 0
                              ? t(
                                  "drama.shotlist.placeAndGenerateNeedModelHint",
                                )
                              : undefined
                          }
                          onClick={() => void handlePlaceOnCanvas(true)}
                        >
                          <CanvasIcon name="play" size={13} />
                          {placing
                            ? t("drama.gate.placing")
                            : videoModels.length > 0
                              ? t("drama.shotlist.placeAndDirectFilmCta")
                              : t("drama.shotlist.placeAndGenerateCta")}
                        </button>
                      </>
                    )}
                  </div>
                </div>
              </footer>
            )}
          </div>
        </div>
      </EditorModeSwitchContext.Provider>
    </>
  );
}
