import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import type { StageObject } from "./stageDocument";
import type { DirectorStageLeftTab } from "./directorStageViewState";

import type { MessageKey } from "../../i18n/types.ts";
export const isCharacter = (item: Pick<StageObject, "kind" | "role">) =>
  item.kind === "person" || (item.kind === "gltf" && item.role === "character");
export const isProp = (item: Pick<StageObject, "kind" | "role">) => !isCharacter(item);

export const titles: Record<StageObject["kind"], MessageKey> = {
  person: "editors.stage.ui.objectPerson",
  simplePerson: "editors.stage.ui.objectSimplePerson",
  box: "editors.stage.ui.objectBox",
  sphere: "editors.stage.ui.objectSphere",
  cylinder: "editors.stage.ui.objectCylinder",
  cone: "editors.stage.ui.objectCone",
  pyramid: "editors.stage.ui.objectPyramid",
  torus: "editors.stage.ui.objectTorus",
  plane: "editors.stage.ui.objectPlane",
  capsule: "editors.stage.ui.objectCapsule",
  disk: "editors.stage.ui.objectDisk",
  arc: "editors.stage.ui.objectArc",
  halfCylinder: "editors.stage.ui.objectHalfCylinder",
  gltf: "editors.stage.ui.objectGltf",
};
export function StageAssetTabIcon({ tab }: { tab: DirectorStageLeftTab }) {
  return (
    <CanvasIcon
      name={
        {
          characters: "subject",
          objects: "product",
          cameras: "camera",
          background: "image",
        }[tab]
      }
    />
  );
}

export type StageBackgroundFilter = "all" | "panoramic" | "flat";
