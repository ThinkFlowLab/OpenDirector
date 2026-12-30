import type { StageMutation } from "./stageDraftController.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { LocalStageDocument, StageSample } from "./stageDocument.ts";
import type { StageEnvironmentDescriptor } from "./stageEnvironment.ts";
import type {
  DirectorStageCameraPreset, DirectorStageViewFlags,
} from "./directorStageViewState.ts";

export type StageEdit = (operation: StageMutation) => boolean;
export interface StageGesture<T> {
  onDragStart: () => void;
  onDragCancel: () => void;
  onPreview: (value: T) => void;
  onCommit: (value: T) => void;
}

export interface StageValueEdits {
  edit: StageEdit;
  bindValue: <T>(change: (current: LocalStageDocument, value: T) => LocalStageDocument) => StageGesture<T>;
}

export interface StageViewportLiveInputs {
  readonly suspended: boolean;
  readonly selectedId: string | null;
  readonly placing: boolean;
  readonly flags: DirectorStageViewFlags;
  readonly translate: Translate;
  readonly rendering: boolean;
  readonly cameraPreview: boolean;
  readonly viewfinder: boolean;
  readonly time: number;
  readonly previewStage: LocalStageDocument;
  readonly editingSample: StageSample;
  readonly environment: StageEnvironmentDescriptor;
  readonly commands: {
    readonly edit: StageEdit;
    readonly place: (x: number, z: number) => void;
    readonly placeCamera: (preset: DirectorStageCameraPreset, objectId: string) => void;
  };
}
