import type { StageValueEdits } from "./stageEditorTypes.ts";
import type {
  LocalStageDocument,
  StageLight,
  StageLightId,
  StageEnvironmentPreset,
  Vector3Value,
} from "./stageConsoleDocument.ts";
import type { AssetRef } from "../../contracts/generated.ts";

export const STAGE_GROUND_NAME = "stage-ground";
export const STAGE_GRID_NAME = "stage-grid";
export const STAGE_LIGHT_NAMES: Readonly<Record<StageLightId, string>> = {
  hemisphere: "stage-light-hemisphere",
  key: "stage-light-key",
  fill: "stage-light-fill",
};

interface StageEnvironmentPresetValues {
  readonly preset: StageEnvironmentPreset;
  readonly background: string;
  readonly groundColor: string;
  readonly groundVisible: boolean;
  readonly exposure: number;
  readonly lights: Readonly<Record<StageLightId, Omit<StageLight, "id">>>;
}

export const STAGE_ENVIRONMENT_PRESETS: readonly StageEnvironmentPresetValues[] = [
  {
    preset: "studio", background: "#0d0d0d", groundColor: "#181818", groundVisible: true, exposure: 1,
    lights: {
      hemisphere: { color: "#ffffff", intensity: 2.4, position: { x: 0, y: 1, z: 0 }, castShadow: false },
      key: { color: "#ffffff", intensity: 3.5, position: { x: 5, y: 10, z: 6 }, castShadow: true },
      fill: { color: "#ffffff", intensity: 1.6, position: { x: -6, y: 5, z: -5 }, castShadow: false },
    },
  },
  {
    preset: "warm-sunset", background: "#2a1b24", groundColor: "#33231f", groundVisible: true, exposure: 1.15,
    lights: {
      hemisphere: { color: "#ffd6b0", intensity: 2.8, position: { x: 0, y: 1, z: 0 }, castShadow: false },
      key: { color: "#ffb36b", intensity: 4, position: { x: 5, y: 10, z: 6 }, castShadow: true },
      fill: { color: "#8ab4ff", intensity: 1.2, position: { x: -6, y: 5, z: -5 }, castShadow: false },
    },
  },
  {
    preset: "moonlit", background: "#0b1426", groundColor: "#111827", groundVisible: true, exposure: 0.8,
    lights: {
      hemisphere: { color: "#9fb8ff", intensity: 1.8, position: { x: 0, y: 1, z: 0 }, castShadow: false },
      key: { color: "#b7d0ff", intensity: 2.4, position: { x: -4, y: 8, z: 4 }, castShadow: true },
      fill: { color: "#5570b8", intensity: 1, position: { x: 5, y: 4, z: -5 }, castShadow: false },
    },
  },
];

export interface StageEnvironmentDescriptor {
  readonly backgroundColor: string;
  readonly backgroundAsset: AssetRef | null;
  readonly exposure: number;
  readonly ground: {
    readonly color: string;
    readonly visible: boolean;
  };
  readonly lights: Readonly<Record<StageLightId, Readonly<StageLight>>>;
}

export function projectStageEnvironment(
  stage: Pick<LocalStageDocument, "background" | "environment" | "lights">,
): StageEnvironmentDescriptor {
  return {
    backgroundColor: stage.background,
    backgroundAsset: stage.environment.backgroundAsset,
    exposure: stage.environment.exposure,
    ground: {
      color: stage.environment.groundColor,
      visible: stage.environment.groundVisible,
    },
    lights: {
      hemisphere: findLight(stage.lights, "hemisphere"),
      key: findLight(stage.lights, "key"),
      fill: findLight(stage.lights, "fill"),
    },
  };
}

function findLight(lights: readonly StageLight[], id: StageLightId): StageLight {
  const light = lights.find((candidate) => candidate.id === id);
  if (!light) throw new Error(`Missing stage light role: ${id}`);
  return { ...light, position: { ...light.position } };
}

export function stageEnvironmentActions({ edit, bindValue }: StageValueEdits) {
  const applyEnvironmentPreset = (presetId: (typeof STAGE_ENVIRONMENT_PRESETS)[number]["preset"]) => {
    const preset = STAGE_ENVIRONMENT_PRESETS.find((candidate) => candidate.preset === presetId);
    if (!preset) return;
    edit((current) => ({
      ...current,
      background: preset.background,
      environment: {
        ...current.environment,
        preset: preset.preset,
        groundColor: preset.groundColor,
        groundVisible: preset.groundVisible,
        exposure: preset.exposure,
        backgroundAsset: current.environment.backgroundAsset,
      },
      lights: current.lights.map((light) => ({ ...light, ...preset.lights[light.id] })),
    }));
  };
  const patchEnvironment = (current: LocalStageDocument, patch: Partial<LocalStageDocument["environment"]>) => ({
    ...current,
    environment: { ...current.environment, ...patch },
  });
  const forLight = (id: StageLightId) => {
    const patchLight = (current: LocalStageDocument, patch: Partial<StageLight>) => ({
      ...current,
      lights: current.lights.map((light) => light.id === id ? { ...light, ...patch } : light),
    });
    return {
      color: (color: string) => edit((current) => patchLight(current, { color })),
      shadow: (castShadow: boolean) => edit((current) => patchLight(current, { castShadow })),
      intensity: bindValue<number>((current, intensity) => patchLight(current, { intensity })),
      position: (axis: keyof Vector3Value) => bindValue<number>((current, value) =>
        patchLight(current, { position: { ...findLight(current.lights, id).position, [axis]: value } })),
    };
  };
  return {
    applyEnvironmentPreset,
    forLight,
    exposure: bindValue<number>((current, exposure) => patchEnvironment(current, { exposure })),
    groundColor: (groundColor: string) => edit((current) => patchEnvironment(current, { groundColor })),
    groundVisible: (groundVisible: boolean) => edit((current) => patchEnvironment(current, { groundVisible })),
    chooseBackground: (backgroundAsset: AssetRef | null) => edit((current) => patchEnvironment(current, { backgroundAsset })),
    background: (background: string) => edit((current) => ({ ...current, background })),
    grid: (grid: boolean) => edit((current) => ({ ...current, grid })),
  };
}
