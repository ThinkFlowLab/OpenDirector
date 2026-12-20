import {
  createLocalStage,
  type LocalStageDocument,
} from "../../../apps/web/src/features/media-tools/stageDocument.ts";

export function stageWithPerson(): LocalStageDocument {
  return {
    ...createLocalStage(),
    objects: [
      {
        id: "person",
        kind: "person",
        name: "默认人物",
        color: "#a09af9",
        position: { x: 0, y: 0, z: 0 },
        rotation: { x: 0, y: 0, z: 0 },
        scale: { x: 1, y: 1, z: 1 },
        visible: true,
        locked: false,
        opacity: 1,
        keyframes: [],
        motionClips: [],
      },
    ],
  };
}
