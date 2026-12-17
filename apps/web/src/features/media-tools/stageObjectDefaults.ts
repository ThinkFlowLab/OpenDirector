import type { StageObject } from "./stageConsoleDocument.ts";

export function defaultStageObjectColor(kind: StageObject["kind"]): string {
  if (kind === "person") return "#d0d0d0";
  if (kind === "gltf") return "#b8c5ff";
  return kind === "box" ? "#c4c4c4" : "#b8b8b8";
}

/** Each new object receives its own editable vectors and animation collections. */
export function stageObjectDefaults(): Pick<
  StageObject,
  | "rotation"
  | "scale"
  | "visible"
  | "locked"
  | "opacity"
  | "keyframes"
  | "motionClips"
> {
  return {
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
    visible: true,
    locked: false,
    opacity: 1,
    keyframes: [],
    motionClips: [],
  };
}
