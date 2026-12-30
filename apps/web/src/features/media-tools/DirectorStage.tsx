import { StageTreeResizer } from "./StageLayoutResizer";
import { useStageCameras } from "./useStageCameras";
import { StageDialog, StageShell } from "./StageShell";
import { useStageEdits } from "./useStageEdits";
import { useStageViewport } from "./useStageViewport";
import { useStagePlacement } from "./useStagePlacement";
import { StageAssetRail, StageCameraShelf } from "./StageAssetRail";
import { StageStillDrawer } from "./StageStillDrawer";
import { StageTopBar, StageDraftTools, StageOutputTools, StageSaveAlert, StageCloseDialog } from "./StageTopBar";
import { StageViewTools } from "./StageViewTools";
import { useStageFiles } from "./useStageFiles";
import { stageTimelineActions, useStageTimeline } from "./useStageTimeline";
import { StageExportForm, StageVideoResult } from "./StageExportForm";
import { stageOutputAvailability, useStageExport } from "./useStageExport";
import { useStageStills } from "./useStageStills";
import { type DirectorStageProps, useStageHost } from "./useStageHost";
import { useMovementPreview, useStageMovement } from "./useStageMovement";
import { StageCameraMonitor } from "./StageCameraMonitor";
import { StageSceneTree } from "./StageSceneTree";
import { stageObjectActions, useStageShortcuts } from "./useStageObjectTools";
import { useStoryboardSession } from "./useStoryboardSession";
import { useStagePlayback } from "./useStagePlayback";
import { materializeStageThumbnails } from "./stageObjectAssets";
import { useStageSession } from "./useStageSession";
import { useStageLayout } from "./useStageLayout";
import { StageEnvironmentControls } from "./StageEnvironmentControls";
import { StageCameraInspector } from "./StageCameraInspector";
import { StageObjectInspector } from "./StageObjectInspector";
import { StageInspector } from "./DirectorStageChrome";
import { useId, useMemo, useRef } from "react";
import {
  stageOutputSize, resolveStagePreviewSource,
} from "./stageDocument";
import "./director-stage.css";
import { stageEnvironmentActions } from "./stageEnvironment.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { StagePreviewSourceSelect } from "./StagePreviewSourceSelect.tsx";
import { previewAspectOf } from "./stageThreeScene.ts";

export type { DirectorStageProps } from "./useStageHost";

export function DirectorStage(props: DirectorStageProps) {
  const {
    node, projectId, onPreviewCameraMove, isRegisteredAsset,
    backgroundAssets, resolveAssetUrl, onImportBackground, ...delivery
  } = props;
  const { t } = useI18n();
  const {
    stage, draft, viewState, view, effects, showPlacementHelp, cancelPlacement,
    error, setError, assetNotice, setAssetNotice, durationNotice, setDurationNotice,
  } = useStageSession(node.data, materializeStageThumbnails);
  const {
    closeActions, saving, saveError, movementConflict, retainDraft, onApply, onPrepareRender,
    onAppendStoryboard, onEditStoryboard, onApplyCameraMove,
  } = useStageHost(delivery, draft);
  const movement = useMovementPreview();
  const {
    selection, cameraEndpoint, cameraPreview, previewMode, viewFlags,
    viewMenuOpen: viewMenu, activeGizmo, layout: stageLayout,
    selected, selectedCameraId, viewfinder, pendingPlacement, pendingKind, pendingCameraPreset,
    leftTab, treeGroups, helpOpen,
  } = viewState;
  const {
    setSelected, setSelectedCamera, setPendingKind, setPendingCameraPreset, setViewMenu,
    setLeftTab, setHelpOpen, selectStoryboardBlock,
    setLayoutSizeView, setGizmo, setPreviewMode, toggleViewMenu, setViewFlag,
    toggleTreeGroup, toggleCameraPreview, toggleViewfinder, toggleHelp, selectCameraEndpoint,
  } = view;
  const { transport, pause, pauseAt, getTime, setTime, choosePreviewMode, canSelectStatic, pauseAndClamp } = useStagePlayback(
    draft,
    previewMode,
    setPreviewMode,
    movement.seekTo,
  );
  const { playing, time, setPlayhead } = transport;
  const consoleRef = useRef<HTMLDivElement>(null);
  const consoleId = useId();
  const isActive = (): boolean => viewport.isActive();
  const layoutResizer = useStageLayout(consoleRef, stageLayout, setLayoutSizeView);

  const previewSource = viewState.previewSource;
  const resolvedPreviewSource = useMemo(
    () => resolveStagePreviewSource(stage, previewSource),
    [stage, previewSource],
  );
  const outputSize = stageOutputSize(stage.aspectRatio);
  const { stills, saveStills, captureStill, stillSaving, drawerOpen, toggleDrawer, drawer } = useStageStills({
    capture: mode => viewport.captureStill(mode), draft, isActive,
    setAssetNotice, setError, onPrepareRender, title: node.data.title,
  });
  const {
    openExport, form: exportForm, result,
    cancelExport, rendering, renderProgress, invalidateRender,
  } = useStageExport({
    resolvedPreviewSource, prepareVideo: plan => viewport.prepareVideo(plan), draft, pause, setError,
    onPrepareRender, stills, isActive, title: node.data.title,
  });
  const storyboardSession = useStoryboardSession(stage, saving, rendering);
  const { previewStage } = storyboardSession;
  const previewAspectRatio = previewAspectOf(stage, resolvedPreviewSource);
  const viewport = useStageViewport({
    cancelExport, pendingCameraPreset, toggleViewfinder,
    draft, setError, pause, setSelected, selectCameraEndpoint, time, setAssetNotice,
    suspended: movement.open, placing: !!pendingPlacement, flags: viewFlags, cameraPreview,
    resolveAssetUrl, selected, selectedCameraId, cameraEndpoint,
    rendering, viewfinder, activeGizmo, previewStage,
    commands: {
      edit: operation => edit(operation),
      place: (x, z) => place(x, z),
      placeCamera: (preset, id) => addCameraForPreset(preset, id),
    },
  });
  const { ready, pipFrameRef, sceneRevision, object } = viewport;
  const edits = useStageEdits({
    effects, pauseAndClamp, pauseAt, setSelected, invalidateRender, setError,
    replay: step => replay(step),
    draft,
    rendering, blocked: storyboardSession.blocked,
    conflict: movementConflict,
    saving,
    locked: !!node.locked,
    isTransforming: viewport.isTransforming,
  });
  const { draftEffects, edit, choosePreviewSource, navigate, canApply, canReplaceDraft, canNavigate } = edits;
  const previewSourceSelect = (
    <StagePreviewSourceSelect
      value={resolvedPreviewSource}
      cameras={stage.cameras}
      storyboardReason={storyboardSession.emptyReason}
      onSelect={choosePreviewSource}
    />
  );
  const { timeline: storyboardTimeline, canDeleteCamera, deleteCamera } = storyboardSession.commands({
    draft, draftEffects, getTime, isActive, stills,
    onApply, onAppendStoryboard, onEditStoryboard, selectStoryboardBlock, setPlayhead,
    setTime, pauseAt, setDurationNotice, setError, photograph: viewport.photograph,
    sceneRevision, selectedBlockId: viewState.selectedStoryboardBlockId,
  });
  const { activateCamera, addCameraForPreset, shelf, inspector: cameraInspector } = useStageCameras({
    selectedCameraId, time, dynamic: previewMode === "dynamic", playing, stage, edits, getTime,
    getView: viewport.getView, presetPose: viewport.presetPose,
    canUseView: viewport.canUseView,
    canDeleteCamera, deleteCamera, setSelectedCamera, choosePreviewSource,
    pendingCameraPreset, setPendingCameraPreset,
  });
  const { place, duplicateObject, removeObject, insertModel } = useStagePlacement({
    setSelected, placementHeight: viewport.placementHeight,
    draft, placement: pendingPlacement, edit, setAssetNotice, setPendingKind,
    onPlaced: showPlacementHelp, selected, setError,
  });
  const { replay, startMovement, timeline: movementTimeline, movementEditor } =
    useStageMovement({
      draft, preview: movement, getTime, choosePreviewMode,
      getView: viewport.getView, capturePreview: viewport.capturePreview,
      onApply, stills, draftEffects, retainDraft, setAssetNotice, sceneRevision, onPreviewCameraMove,
      activateCamera, editable: canReplaceDraft, setError, onApplyCameraMove,
    });
  const environment = stageEnvironmentActions(edits);
  const files = useStageFiles({
    importModel: viewport.importModel, insertModel, replaceDraft: edits.replaceDraft,
    chooseBackground: environment.chooseBackground, draft, projectId, isRegisteredAsset, isActive,
    setAssetNotice, setError, onImportBackground, title: node.data.title,
  });
  const { dirty, requestClose, applyEdits, applyUnlock, confirmation } =
    closeActions(stills, saveStills, storyboardSession.writing);
  const objectActions = object && stageObjectActions(
    object.id, edits, draft, getTime,
    applyUnlock, pauseAt, viewport.objectPose,
  );
  useStageShortcuts(consoleRef, rendering || movement.open, navigate, setGizmo, objectActions?.move);
  const timelinePanel = useStageTimeline({
    stage, previewMode, movement: movementTimeline, transport,
    actions: stageTimelineActions(edit, draft, getTime),
    layoutResizer, ready, durationNotice, storyboard: storyboardTimeline,
  });
  return (
    <StageShell
      {...{
        consoleRef, consoleId, viewfinder, previewMode, outputSize,
        stageLayout, viewMenu, setViewMenu, requestClose, rendering,
      }}
      onEscape={storyboardSession.dismissChooser ?? cancelPlacement ?? requestClose}
    >
      <StageViewTools
        {...{
          ...viewport.tools, rendering, activeGizmo, setGizmo, object,
          dropSelectedToGround: () => objectActions?.move("ground"),
          viewMenu, toggleViewMenu, setViewMenu, viewFlags,
          setViewFlag, duplicateObject, removeObject, pendingKind,
        }}
      />
      <StageCameraMonitor
        {...{
          pipFrameRef, rendering, cameraPreview, previewAspectRatio, previewSourceSelect,
          toggleCameraPreview,
        }}
      />
      {drawerOpen && <StageStillDrawer {...drawer} rendering={rendering} aspectRatio={stage.aspectRatio} />}
      {renderProgress !== null && (
        <div className="cw-render-status" role="status">
          <progress value={renderProgress} max={1} />
          <span>
            {t("editors.stage.ui.renderProgress", { percent: Math.round(renderProgress * 100) })}
          </span>
          <button autoFocus onClick={cancelExport}>
            {t("editors.stage.ui.cancelRender")}
          </button>
        </div>
      )}
      <fieldset className="cw-stage-panels" disabled={rendering} inert={rendering}>
        <StageTopBar
          consoleId={consoleId} canApply={canApply} requestClose={requestClose}
          applyEdits={applyEdits} viewfinder={viewfinder}
          toggleViewfinder={viewport.toggleViewfinder} aspectMask={viewFlags.aspectMask}
          toggleAspectMask={() => setViewFlag("aspectMask")}
        >
          <StageDraftTools
            {...{ toggleHelp, canNavigate, canReplaceDraft, rendering, navigate, dirty }}
            importDraft={files.importDraft} downloadDraft={files.downloadDraft}
          />
          <StageOutputTools
            {...{
              previewMode, choosePreviewMode, openExport, stillSaving, captureStill,
              drawerOpen, toggleDrawer,
            }}
            canSelectStatic={canSelectStatic}
            {...stageOutputAvailability({ ready, canReplaceDraft, stillSaving })}
            stillCount={stills.length}
          />
        </StageTopBar>
        <StageSaveAlert
          conflict={movementConflict} error={saveError || error}
          downloadDraft={files.downloadDraft} requestClose={requestClose}
        />
        {result && <StageVideoResult {...result} locked={!!node.locked} />}
        <StageAssetRail
          {...{
            leftTab,
            objects: stage.objects,
            backgroundAssetId: stage.environment.backgroundAsset?.assetId,
            backgroundAssets,
            setLeftTab,
            ...files.assetTools,
            assetNotice,
            pendingPlacement,
            setPendingKind,
            cameraShelf: <StageCameraShelf {...shelf} startMovement={startMovement} />,
            chooseBackground: environment.chooseBackground,
            resolveAssetUrl,
          }}
        />
        {layoutResizer("left", "editors.stage.ui.leftPanelWidthAria")}
        <aside className="cw-stage-right">
          <StageSceneTree
            {...{
              treeGroups, toggleTreeGroup, stage, selection, setSelected,
              focusObject: viewport.focusObject, cameraEndpoint, selectCameraEndpoint,
            }}
          />
          <StageTreeResizer label={t("editors.stage.ui.objectTreeTitle")} />
          <StageInspector
            source={previewSourceSelect}
            object={object && objectActions && (
              <StageObjectInspector
                object={object} actions={objectActions} duration={stage.duration}
                fps={stage.fps} removeObject={removeObject}
              />
            )}
            camera={cameraInspector && <StageCameraInspector {...cameraInspector} />}
            environment={<StageEnvironmentControls stage={stage} backgroundAssets={backgroundAssets} actions={environment} />}
          />
        </aside>
        {layoutResizer("right", "editors.stage.ui.rightPanelWidthAria")}
        {timelinePanel}
        <input {...files.stageInput} />
        <input {...files.modelInput} />
        <input {...files.backgroundInput} />
      </fieldset>
      {helpOpen && (
        <StageDialog label={t("editors.stage.ui.helpTitle")} close={() => setHelpOpen(false)}>
          <section className="cw-stage-help">
            <header className="cw-stage-export-head">
              <h4>{t("editors.stage.ui.helpTitle")}</h4>
              <button
                type="button" aria-label={t("editors.stage.ui.closeHelp")}
                onClick={() => setHelpOpen(false)}
              >
                ×
              </button>
            </header>
            <h5>{t("editors.stage.ui.helpViewNav")}</h5>
            <ul>
              <li>{t("editors.stage.ui.helpOrbit")}</li>
              <li>{t("editors.stage.ui.helpPan")}</li>
              <li>{t("editors.stage.ui.helpZoom")}</li>
              <li>{t("editors.stage.ui.helpMove")}</li>
            </ul>
            <h5>{t("editors.stage.ui.helpEditor")}</h5>
            <ul>
              <li>{t("editors.stage.ui.helpEscape")}</li>
              <li>{t("editors.stage.ui.helpTab")}</li>
            </ul>
          </section>
        </StageDialog>
      )}
      {exportForm && (
        <StageDialog label={t("editors.stage.ui.exportVideo")} close={exportForm.closeExport}>
          <StageExportForm {...exportForm} stage={stage} storyboardEnd={storyboardSession.end} />
        </StageDialog>
      )}
      {movementEditor}
      {confirmation && <StageCloseDialog {...confirmation} />}
    </StageShell>
  );
}
export default DirectorStage;
