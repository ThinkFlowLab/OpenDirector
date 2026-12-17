import type * as THREE from "three";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type {
  DirectorStageCameraPreset,
  DirectorStageInteractionMode,
  DirectorStageViewFlags,
} from "./directorStageViewState.ts";
import type {
  LocalStageDocument,
  StageCameraEndpointKind,
  StageSample,
} from "./stageDocument.ts";
import type { StageDraftController } from "./stageDraftController.ts";
import type { StageEnvironmentDescriptor } from "./stageEnvironment.ts";
import type { StageStoryboardThumbnailShot } from "./StageStoryboardTrack.tsx";
import type { StageRuntime } from "./stageThreeScene.ts";

type ValueRef<T> = { current: T };

/** Values published during React render, read at each original runtime read point. */
export interface StageViewportLiveInputs {
  readonly movementPreviewOpen: boolean;
  readonly selectedId: string | null;
  readonly pendingPlacement: Extract<
    DirectorStageInteractionMode,
    { kind: "placement" }
  > | null;
  /** Viewport helpers never dirty the document or reach stills/MP4s. */
  readonly flags: DirectorStageViewFlags;
  /** The frame loop follows language changes between renders. */
  readonly translate: Translate;
  readonly renderProgress: number | null;
  readonly cameraPreview: boolean;
  readonly viewfinder: boolean;
  readonly time: number;
  readonly previewStage: LocalStageDocument;
  readonly editingSample: StageSample;
  readonly environment: StageEnvironmentDescriptor;
  readonly commands: {
    readonly edit: (
      operation: (stage: LocalStageDocument) => LocalStageDocument,
    ) => void;
    readonly place: (x: number, z: number) => void;
    readonly placeCamera: (
      preset: DirectorStageCameraPreset,
      objectId: string,
    ) => void;
  };
}

export interface StageViewportRuntimeHost {
  surfaces: {
    mount: ValueRef<HTMLDivElement | null>;
    pipFrameRef: ValueRef<HTMLDivElement | null>;
    actionBarRef: ValueRef<HTMLDivElement | null>;
  };
  bindings: {
    active: ValueRef<boolean>;
    runtime: ValueRef<StageRuntime | null>;
    exporting: ValueRef<AbortController | null>;
    ownedAssetUrls: ValueRef<Set<string>>;
    pendingCameraPresetRef: ValueRef<DirectorStageCameraPreset | null>;
    liveFovRef: ValueRef<number | null>;
    storyboardThumbnail: ValueRef<
      ((cameraId: string, start: number) => StageStoryboardThumbnailShot) | null
    >;
    viewHudRef: ValueRef<{ mode: HTMLElement; reset: HTMLElement } | null>;
  };
  readLive: () => StageViewportLiveInputs;
  draft: Pick<StageDraftController, "stage" | "previewSource">;
  editingSampleNow: () => StageSample;
  effects: {
    t: Translate;
    setError: (value: string) => void;
    setPlaying: (value: boolean) => void;
    setReady: (value: boolean) => void;
    setSelected: (objectId: string | null) => void;
    selectCameraEndpoint: (
      cameraId: string,
      endpoint: StageCameraEndpointKind,
    ) => void;
  };
}

/** GPU construction is the only substituted boundary in lifecycle tests. */
export type StageViewportRendererFactory = (
  options: THREE.WebGLRendererParameters,
) => THREE.WebGLRenderer;
