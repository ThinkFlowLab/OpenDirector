import type {
  StageAssetRole,
  StageCameraEndpointKind,
  StageObject,
  StagePreviewSource,
} from "./stageDocument.ts";

export type DirectorStageLeftTab =
  | "characters"
  | "objects"
  | "cameras"
  | "background";

export type DirectorStageTreeGroup = "characters" | "objects" | "cameras";

export type DirectorStageViewFlag =
  | "ground"
  | "grid"
  | "motionPaths"
  | "objectNames"
  | "heightGuides"
  | "aspectMask"
  | "viewIndicator";

export type DirectorStageGizmo = "select" | "translate" | "rotate" | "scale";

export type DirectorStageCameraPreset =
  | "frontMedium"
  | "frontClose"
  | "frontWide"
  | "sideTrack"
  | "sideClose"
  | "backMedium"
  | "overheadWide"
  | "highAngle"
  | "lowAngle"
  | "lowWide"
  | "overShoulder"
  | "bird"
  | "dutch";

export type DirectorStageSelection =
  | { kind: "object"; objectId: string }
  | { kind: "camera"; cameraId: string }
  | null;

export type DirectorStagePreviewMode = "static" | "dynamic";

export type DirectorStageResizeTarget = "left" | "right" | "timeline";

export interface DirectorStageLayout {
  leftWidth: number;
  rightWidth: number;
  timelineHeight: number;
}

export type DirectorStageFocusedSurface =
  | "console"
  | "viewport"
  | "library"
  | "tree"
  | "inspector"
  | "timeline"
  | "drawer"
  | "dialog";

/** Mutually exclusive interaction modes. Display options live separately so
 * camera preview and split view can retain their current independent behavior. */
export type DirectorStageInteractionMode =
  | { kind: "edit" }
  | { kind: "viewfinder" }
  | {
      kind: "placement";
      objectKind: StageObject["kind"];
      sourceObjectId: string | null;
    }
  | { kind: "cameraPreset"; preset: DirectorStageCameraPreset };

export interface DirectorStageViewFlags {
  ground: boolean;
  grid: boolean;
  motionPaths: boolean;
  objectNames: boolean;
  heightGuides: boolean;
  aspectMask: boolean;
  viewIndicator: boolean;
}

export type DirectorStageSplitView =
  | { kind: "closed"; ratio: number }
  | { kind: "open"; ratio: number; cameraId: string | null };

export type DirectorStageExportDialog =
  | {
      kind: "closed";
      source: string;
      clarity: number;
      fps: number;
    }
  | {
      kind: "open";
      source: string;
      clarity: number;
      fps: number;
    };

export interface DirectorStageViewState {
  selection: DirectorStageSelection;
  /** The explicitly selected Storyboard block. View state only: it is never saved with the
   * stage, and it is neither the block under the playhead nor the camera preview source. */
  selectedStoryboardBlockId: string | null;
  /** What the camera surfaces show. View state only: switching it is not an edit, and it
   * names a camera by identity without holding anything of the camera or the stage. */
  previewSource: StagePreviewSource;
  /** Which end of the selected camera is being edited: its body or its viewpoint. It
   * qualifies a camera selection and is read only while the selection is a camera. */
  cameraEndpoint: StageCameraEndpointKind;
  focusedSurface: DirectorStageFocusedSurface;
  interactionMode: DirectorStageInteractionMode;
  cameraPreview: boolean;
  /** Ephemeral sampling preference; never part of LocalStageDocument. */
  previewMode: DirectorStagePreviewMode;
  splitView: DirectorStageSplitView;
  viewFlags: DirectorStageViewFlags;
  viewMenuOpen: boolean;
  leftTab: DirectorStageLeftTab;
  assetRole: StageAssetRole;
  treeGroups: Record<DirectorStageTreeGroup, boolean>;
  helpOpen: boolean;
  drawerOpen: boolean;
  selectedStillIds: ReadonlySet<string>;
  previewStillId: string | null;
  lastExportFps: number | null;
  exportDialog: DirectorStageExportDialog;
  activeGizmo: DirectorStageGizmo;
  layout: DirectorStageLayout;
}

export type DirectorStageViewAction =
  | { type: "selectObject"; objectId: string | null }
  | { type: "selectCamera"; cameraId: string | null }
  | { type: "selectStoryboardBlock"; blockId: string | null }
  | { type: "setPreviewSource"; source: StagePreviewSource }
  /** Selects a camera and the end of it being edited, body or viewpoint. */
  | {
      type: "selectCameraEndpoint";
      cameraId: string;
      endpoint: StageCameraEndpointKind;
    }
  | { type: "focusSurface"; surface: DirectorStageFocusedSurface }
  | { type: "toggleCameraPreview" }
  | { type: "setCameraPreview"; enabled: boolean }
  | { type: "setPreviewMode"; mode: DirectorStagePreviewMode }
  | { type: "toggleViewfinder" }
  | {
      type: "armPlacement";
      objectKind: StageObject["kind"];
      sourceObjectId: string | null;
    }
  | { type: "cancelPlacement" }
  | { type: "armCameraPreset"; preset: DirectorStageCameraPreset }
  | { type: "cancelCameraPreset" }
  | { type: "openSplit"; cameraId: string | null; ratio?: number }
  | { type: "closeSplit" }
  | { type: "setSplitRatio"; ratio: number }
  | { type: "setSplitCamera"; cameraId: string | null }
  | { type: "toggleViewFlag"; flag: DirectorStageViewFlag }
  | {
      type: "setViewFlag";
      flag: DirectorStageViewFlag;
      enabled: boolean;
    }
  | { type: "toggleViewMenu" }
  | { type: "setViewMenu"; open: boolean }
  | { type: "setLeftTab"; tab: DirectorStageLeftTab }
  | { type: "setAssetRole"; role: StageAssetRole }
  | { type: "toggleTreeGroup"; group: DirectorStageTreeGroup }
  | {
      type: "setTreeGroup";
      group: DirectorStageTreeGroup;
      expanded: boolean;
    }
  | { type: "toggleHelp" }
  | { type: "setHelp"; open: boolean }
  | { type: "toggleDrawer" }
  | { type: "setDrawer"; open: boolean }
  | { type: "toggleStillSelection"; stillId: string }
  | { type: "setStillSelection"; stillIds: readonly string[] }
  | { type: "clearStillSelection" }
  | { type: "setPreviewStill"; stillId: string | null }
  | {
      type: "openExport";
      source: string;
      clarity: number;
      fps: number;
    }
  | { type: "closeExport" }
  | { type: "setExportSource"; source: string }
  | { type: "setExportClarity"; clarity: number }
  | { type: "setExportFps"; fps: number }
  | { type: "setGizmo"; gizmo: DirectorStageGizmo }
  | {
      type: "setLayoutSize";
      target: DirectorStageResizeTarget;
      value: number;
    };

const DEFAULT_VIEW_FLAGS: DirectorStageViewFlags = {
  ground: true,
  grid: true,
  motionPaths: false,
  objectNames: true,
  heightGuides: false,
  aspectMask: false,
  viewIndicator: true,
};

const DEFAULT_TREE_GROUPS: Record<DirectorStageTreeGroup, boolean> = {
  characters: true,
  objects: true,
  cameras: true,
};

export const LAYOUT_LIMITS: Record<
  DirectorStageResizeTarget,
  { readonly min: number; readonly max: number; readonly fallback: number }
> = {
  left: { min: 180, max: 420, fallback: 196 },
  right: { min: 220, max: 460, fallback: 232 },
  timeline: { min: 140, max: 460, fallback: 176 },
};

const LAYOUT_KEYS: Record<
  DirectorStageResizeTarget,
  keyof DirectorStageLayout
> = {
  left: "leftWidth",
  right: "rightWidth",
  timeline: "timelineHeight",
};

function clampLayoutSize(
  target: DirectorStageResizeTarget,
  value: number,
  fallback = LAYOUT_LIMITS[target].fallback,
): number {
  const limits = LAYOUT_LIMITS[target];
  if (!Number.isFinite(value)) return fallback;
  return Math.min(limits.max, Math.max(limits.min, value));
}

/** The second parameter is the preview source the stage opens with, which the caller
 * reads from the stored document once. It is required on purpose: view state has no
 * sensible default for what a preview shows. */
export function createDirectorStageViewState(
  selectedObjectId: string | null,
  previewSource: StagePreviewSource,
): DirectorStageViewState {
  return {
    selection: selectedObjectId
      ? { kind: "object", objectId: selectedObjectId }
      : null,
    selectedStoryboardBlockId: null,
    previewSource,
    cameraEndpoint: "camera",
    focusedSurface: "console",
    interactionMode: { kind: "edit" },
    cameraPreview: true,
    previewMode: "static",
    splitView: { kind: "closed", ratio: 0.5 },
    viewFlags: { ...DEFAULT_VIEW_FLAGS },
    viewMenuOpen: false,
    leftTab: "characters",
    assetRole: "character",
    treeGroups: { ...DEFAULT_TREE_GROUPS },
    helpOpen: false,
    drawerOpen: false,
    selectedStillIds: new Set<string>(),
    previewStillId: null,
    lastExportFps: null,
    exportDialog: { kind: "closed", source: "", clarity: 1280, fps: 30 },
    activeGizmo: "translate",
    layout: {
      leftWidth: LAYOUT_LIMITS.left.fallback,
      rightWidth: LAYOUT_LIMITS.right.fallback,
      timelineHeight: LAYOUT_LIMITS.timeline.fallback,
    },
  };
}

function clampSplitRatio(ratio: number, fallback: number): number {
  if (!Number.isFinite(ratio)) return fallback;
  return Math.min(0.8, Math.max(0.2, ratio));
}

export function directorStageViewReducer(
  state: DirectorStageViewState,
  action: DirectorStageViewAction,
): DirectorStageViewState {
  switch (action.type) {
    case "selectObject":
      return {
        ...state,
        selection: action.objectId
          ? { kind: "object", objectId: action.objectId }
          : null,
      };
    case "selectCamera":
      // A camera offers translation only, and is first edited through its body.
      return {
        ...state,
        selection: action.cameraId
          ? { kind: "camera", cameraId: action.cameraId }
          : null,
        cameraEndpoint: "camera",
        activeGizmo: "translate",
      };
    case "selectCameraEndpoint":
      // Selecting writes neither the document nor the preview source: the camera
      // stays as it is, and only the edited end and the gizmo follow.
      return {
        ...state,
        selection: { kind: "camera", cameraId: action.cameraId },
        cameraEndpoint: action.endpoint,
        activeGizmo: "translate",
      };
    case "selectStoryboardBlock":
      return { ...state, selectedStoryboardBlockId: action.blockId };
    case "setPreviewSource":
      return { ...state, previewSource: action.source };
    case "focusSurface":
      return { ...state, focusedSurface: action.surface };
    case "toggleCameraPreview":
      return { ...state, cameraPreview: !state.cameraPreview };
    case "setCameraPreview":
      return { ...state, cameraPreview: action.enabled };
    case "setPreviewMode":
      return { ...state, previewMode: action.mode };
    case "toggleViewfinder":
      if (state.interactionMode.kind === "viewfinder") {
        return {
          ...state,
          interactionMode: { kind: "edit" },
        };
      }
      return {
        ...state,
        interactionMode: { kind: "viewfinder" },
        viewFlags: { ...state.viewFlags, aspectMask: true },
      };
    case "armPlacement":
      return {
        ...state,
        interactionMode: {
          kind: "placement",
          objectKind: action.objectKind,
          sourceObjectId: action.sourceObjectId,
        },
      };
    case "cancelPlacement":
      if (state.interactionMode.kind !== "placement") return state;
      return { ...state, interactionMode: { kind: "edit" } };
    case "armCameraPreset":
      if (
        state.interactionMode.kind === "cameraPreset" &&
        state.interactionMode.preset === action.preset
      )
        return { ...state, interactionMode: { kind: "edit" } };
      return {
        ...state,
        interactionMode: { kind: "cameraPreset", preset: action.preset },
      };
    case "cancelCameraPreset":
      if (state.interactionMode.kind !== "cameraPreset") return state;
      return { ...state, interactionMode: { kind: "edit" } };
    case "openSplit":
      return {
        ...state,
        splitView: {
          kind: "open",
          cameraId: action.cameraId,
          ratio: clampSplitRatio(
            action.ratio ?? state.splitView.ratio,
            state.splitView.ratio,
          ),
        },
      };
    case "closeSplit":
      return {
        ...state,
        splitView: { kind: "closed", ratio: state.splitView.ratio },
      };
    case "setSplitRatio":
      return {
        ...state,
        splitView: {
          ...state.splitView,
          ratio: clampSplitRatio(action.ratio, state.splitView.ratio),
        },
      };
    case "setSplitCamera":
      if (state.splitView.kind === "closed") return state;
      return {
        ...state,
        splitView: { ...state.splitView, cameraId: action.cameraId },
      };
    case "toggleViewFlag":
      return {
        ...state,
        viewFlags: {
          ...state.viewFlags,
          [action.flag]: !state.viewFlags[action.flag],
        },
      };
    case "setViewFlag":
      return {
        ...state,
        viewFlags: { ...state.viewFlags, [action.flag]: action.enabled },
      };
    case "toggleViewMenu":
      return { ...state, viewMenuOpen: !state.viewMenuOpen };
    case "setViewMenu":
      return { ...state, viewMenuOpen: action.open };
    case "setLeftTab":
      return { ...state, leftTab: action.tab };
    case "setAssetRole":
      return { ...state, assetRole: action.role };
    case "toggleTreeGroup":
      return {
        ...state,
        treeGroups: {
          ...state.treeGroups,
          [action.group]: !state.treeGroups[action.group],
        },
      };
    case "setTreeGroup":
      return {
        ...state,
        treeGroups: { ...state.treeGroups, [action.group]: action.expanded },
      };
    case "toggleHelp":
      return { ...state, helpOpen: !state.helpOpen };
    case "setHelp":
      return { ...state, helpOpen: action.open };
    case "toggleDrawer":
      return { ...state, drawerOpen: !state.drawerOpen };
    case "setDrawer":
      return { ...state, drawerOpen: action.open };
    case "toggleStillSelection": {
      const selectedStillIds = new Set(state.selectedStillIds);
      if (selectedStillIds.has(action.stillId))
        selectedStillIds.delete(action.stillId);
      else selectedStillIds.add(action.stillId);
      return { ...state, selectedStillIds };
    }
    case "setStillSelection":
      return { ...state, selectedStillIds: new Set(action.stillIds) };
    case "clearStillSelection":
      return {
        ...state,
        selectedStillIds: new Set<string>(),
        previewStillId:
          state.previewStillId && state.selectedStillIds.has(state.previewStillId)
            ? null
            : state.previewStillId,
      };
    case "setPreviewStill":
      return { ...state, previewStillId: action.stillId };
    case "openExport": {
      // The dialog reopens at the frame rate the director last exported with.
      const fps = state.lastExportFps ?? action.fps;
      return {
        ...state,
        lastExportFps: fps,
        exportDialog: {
          kind: "open",
          source: action.source,
          clarity: action.clarity,
          fps,
        },
      };
    }
    case "closeExport":
      if (state.exportDialog.kind === "closed") return state;
      return {
        ...state,
        exportDialog: { ...state.exportDialog, kind: "closed" },
      };
    case "setExportSource":
      if (state.exportDialog.kind === "closed") return state;
      return {
        ...state,
        exportDialog: { ...state.exportDialog, source: action.source },
      };
    case "setExportClarity":
      if (state.exportDialog.kind === "closed") return state;
      return {
        ...state,
        exportDialog: { ...state.exportDialog, clarity: action.clarity },
      };
    case "setExportFps":
      if (state.exportDialog.kind === "closed") return state;
      return {
        ...state,
        lastExportFps: action.fps,
        exportDialog: { ...state.exportDialog, fps: action.fps },
      };
    case "setGizmo":
      // A selected camera is edited through its body or viewpoint by translation
      // only; the other modes stay available for subjects.
      if (state.selection?.kind === "camera" && action.gizmo !== "translate")
        return { ...state, activeGizmo: "translate" };
      return { ...state, activeGizmo: action.gizmo };
    case "setLayoutSize": {
      const key = LAYOUT_KEYS[action.target];
      return {
        ...state,
        layout: {
          ...state.layout,
          [key]: clampLayoutSize(action.target, action.value),
        },
      };
    }
    default: {
      const exhaustive: never = action;
      return exhaustive;
    }
  }
}
