import {
  LAYOUT_LIMITS, LAYOUT_KEYS, clampLayoutSize, type DirectorStageLayout,
  type DirectorStageResizeTarget,
} from "./directorStageLayout.ts";
export { LAYOUT_LIMITS } from "./directorStageLayout.ts";

export type { DirectorStageLayout, DirectorStageResizeTarget } from "./directorStageLayout.ts";
import type {
  LocalStageDocument, StageCameraEndpointKind, StageObject,
  StagePreviewSource,
} from "./stageDocument.ts";
import type { DirectorStageCameraPreset } from "./stageCameraPresets.ts";

export type { DirectorStageCameraPreset };
export type DirectorStageTreeGroup = "characters" | "objects" | "cameras";
export type DirectorStageLeftTab = DirectorStageTreeGroup | "background";
export type DirectorStageViewFlag = keyof DirectorStageViewFlags;
export type DirectorStageGizmo = "select" | "translate" | "rotate" | "scale";

export type DirectorStageSelection =
  | { kind: "object"; objectId: string }
  | { kind: "camera"; cameraId: string }
  | null;

export type DirectorStagePreviewMode = "static" | "dynamic";

export type DirectorStageInteractionMode =
  | { kind: "edit" }
  | { kind: "viewfinder" }
  | {
      kind: "placement";
      objectKind: StageObject["kind"];
      sourceObjectId: string | null;
    }
  | { kind: "cameraPreset"; preset: DirectorStageCameraPreset };

export type DirectorStageViewFlags = typeof DEFAULT_VIEW_FLAGS;
interface View {
  selection: DirectorStageSelection;
  selectedStoryboardBlockId: string | null;
  previewSource: StagePreviewSource;
  cameraEndpoint: StageCameraEndpointKind;
  interactionMode: DirectorStageInteractionMode;
  cameraPreview: boolean;
  previewMode: DirectorStagePreviewMode;
  viewFlags: DirectorStageViewFlags;
  viewMenuOpen: boolean;
  leftTab: DirectorStageLeftTab;
  treeGroups: Record<DirectorStageTreeGroup, boolean>;
  helpOpen: boolean;
  activeGizmo: DirectorStageGizmo;
  layout: DirectorStageLayout;
}

const DEFAULT_VIEW_FLAGS = {
  ground: true, grid: true, motionPaths: false, objectNames: true, heightGuides: false,
  aspectMask: false, viewIndicator: true,
};

export function createDirectorStageViewState(
  selectedObjectId: string | null,
  previewSource: StagePreviewSource,
): View {
  return {
    selection: selectedObjectId ? { kind: "object", objectId: selectedObjectId } : null,
    selectedStoryboardBlockId: null,
    previewSource,
    cameraEndpoint: "camera",
    interactionMode: { kind: "edit" },
    cameraPreview: true,
    previewMode: "static",
    viewFlags: { ...DEFAULT_VIEW_FLAGS },
    viewMenuOpen: false,
    leftTab: "characters",
    treeGroups: { characters: true, objects: true, cameras: true },
    helpOpen: false,
    activeGizmo: "translate",
    layout: {
      leftWidth: LAYOUT_LIMITS.left.fallback,
      rightWidth: LAYOUT_LIMITS.right.fallback,
      timelineHeight: LAYOUT_LIMITS.timeline.fallback,
    },
  };
}


function cameraSelection(
  cameraId: string | null,
  cameraEndpoint: StageCameraEndpointKind = "camera",
): Partial<View> {
  return { selection: cameraId ? { kind: "camera", cameraId } : null, cameraEndpoint, activeGizmo: "translate" };
}

export function stageViewActions(update: (change: (state: View) => View) => void) {
  const set = (patch: Partial<View>) => update((state) => ({ ...state, ...patch }));
  const toggle = (key: "cameraPreview" | "helpOpen" | "viewMenuOpen") => () =>
    update((state) => ({ ...state, [key]: !state[key] }));
  const cancel = (kind: "placement" | "cameraPreset") =>
    update((state) =>
      state.interactionMode.kind === kind ? { ...state, interactionMode: { kind: "edit" } } : state,
    );
  return {
    setSelected: (objectId: string | null) => set({ selection: objectId ? { kind: "object", objectId } : null }),
    setSelectedCamera: (id: string | null) => set(cameraSelection(id)),
    selectCameraEndpoint: (id: string, endpoint: StageCameraEndpointKind) => set(cameraSelection(id, endpoint)),
    selectStoryboardBlock: (selectedStoryboardBlockId: string, cameraId: string) =>
      set({ selectedStoryboardBlockId, ...cameraSelection(cameraId) }),
    setPreviewSourceView: (previewSource: StagePreviewSource) => set({ previewSource }),
    restoreSelection: ({ shots, cameras }: Pick<LocalStageDocument, "shots" | "cameras">) =>
      update((state) => {
        const { selection, selectedStoryboardBlockId } = state;
        const next =
          selectedStoryboardBlockId !== null && !shots.some((shot) => shot.id === selectedStoryboardBlockId)
            ? { ...state, selectedStoryboardBlockId: null }
            : state;
        if (selection?.kind !== "camera" || cameras.some((camera) => camera.id === selection.cameraId)) return next;
        return { ...next, ...cameraSelection(cameras[0]?.id ?? null) };
      }),
    setPreviewMode: (previewMode: DirectorStagePreviewMode) => set({ previewMode }),
    setPendingKind: (objectKind: StageObject["kind"] | null, sourceObjectId: string | null = null) =>
      objectKind
        ? set({ interactionMode: { kind: "placement", objectKind, sourceObjectId } })
        : cancel("placement"),
    setPendingCameraPreset: (preset: DirectorStageCameraPreset | null) => {
      if (!preset) return cancel("cameraPreset");
      update((state) => {
        const mode = state.interactionMode;
        const armed = mode.kind === "cameraPreset" && mode.preset === preset;
        return { ...state, interactionMode: armed ? { kind: "edit" } : { kind: "cameraPreset", preset } };
      });
    },
    toggleViewfinder: () =>
      update((state) =>
        state.interactionMode.kind === "viewfinder"
          ? { ...state, interactionMode: { kind: "edit" } }
          : {
              ...state,
              interactionMode: { kind: "viewfinder" },
              viewFlags: { ...state.viewFlags, aspectMask: true },
            },
      ),
    setGizmo: (gizmo: DirectorStageGizmo) =>
      update((state) => ({
        ...state,
        activeGizmo: state.selection?.kind === "camera" ? "translate" : gizmo,
      })),
    setLeftTab: (leftTab: DirectorStageLeftTab) =>
      set(leftTab === "background" ? { leftTab, selection: null } : { leftTab }),
    setViewMenu: (viewMenuOpen: boolean) => set({ viewMenuOpen }),
    setHelpOpen: (helpOpen: boolean) => set({ helpOpen }),
    toggleCameraPreview: toggle("cameraPreview"),
    toggleViewMenu: toggle("viewMenuOpen"),
    toggleHelp: toggle("helpOpen"),
    setViewFlag: (key: DirectorStageViewFlag, value?: boolean) =>
      update((state) => ({
        ...state,
        viewFlags: { ...state.viewFlags, [key]: value ?? !state.viewFlags[key] },
      })),
    toggleTreeGroup: (key: DirectorStageTreeGroup) =>
      update((state) => ({ ...state, treeGroups: { ...state.treeGroups, [key]: !state.treeGroups[key] } })),
    setLayoutSizeView: (target: DirectorStageResizeTarget, value: number) =>
      update((state) => ({
        ...state,
        layout: { ...state.layout, [LAYOUT_KEYS[target]]: clampLayoutSize(target, value) },
      })),
  };
}
