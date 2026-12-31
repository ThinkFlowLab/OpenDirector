import type { DirectorStageSelection, DirectorStageTreeGroup } from "./directorStageViewState";
import { useState } from "react";
import { isCharacter, isProp } from "./stageAssetCatalog";
import { StagePanelHeading, StagePanelSearch } from "./DirectorStageChrome";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import type { LocalStageDocument, StageCameraEndpointKind } from "./stageConsoleDocument";
import { useI18n } from "../../i18n/I18nProvider.tsx";

type Props = {
  treeGroups: Record<DirectorStageTreeGroup, boolean>;
  toggleTreeGroup: (group: DirectorStageTreeGroup) => void;
  stage: Pick<LocalStageDocument, "objects" | "cameras">;
  selection: DirectorStageSelection;
  setSelected: (objectId: string | null) => void;
  focusObject: (id: string) => void;
  cameraEndpoint: StageCameraEndpointKind;
  selectCameraEndpoint: (cameraId: string, endpoint: StageCameraEndpointKind) => void;
};
export function StageSceneTree({
  treeGroups, toggleTreeGroup, stage, selection, setSelected,
  focusObject, cameraEndpoint, selectCameraEndpoint,
}: Props) {
  const { t } = useI18n();
  const [treeQuery, setTreeQuery] = useState("");
  const treeNeedle = treeQuery.trim().toLocaleLowerCase();
  const matchesTreeQuery = (name: string) => !treeNeedle || name.toLocaleLowerCase().includes(treeNeedle);
  const treeHeading = (group: DirectorStageTreeGroup, count: number) => (
    <button
      className="cw-stage-tree-head" aria-expanded={treeGroups[group]}
      onClick={() => toggleTreeGroup(group)}
    >
      <span className="cw-stage-tree-chevron" data-expanded={treeGroups[group]} aria-hidden="true" />
      <CanvasIcon
        name={group === "cameras" ? "camera" : group === "characters" ? "subject" : "rail-stage"}
        size={16}
      />
      {t(
        group === "cameras"
          ? "editors.stage.ui.tabCameras"
          : group === "characters"
            ? "editors.stage.ui.tabCharacters"
            : "editors.stage.ui.tabObjects",
      )}
      {` (${count})`}
    </button>
  );
  return (
    <section className="cw-stage-right-tree-panel cw-stage-right-tree">
      <StagePanelHeading icon={<CanvasIcon name="layers" />}>
        {t("editors.stage.ui.objectTreeTitle")}
      </StagePanelHeading>
      <StagePanelSearch
        className="cw-stage-tree-search" label={t("editors.stage.ui.objectSearchAria")}
        placeholder={t("editors.stage.ui.objectSearchPlaceholder")} value={treeQuery}
        onChange={setTreeQuery}
      />
      <div className="cw-stage-tree-scroll">
        <div className="cw-stage-tree" role="tree">
          {(
            [
              ["characters", stage.objects.filter(isCharacter)],
              ["objects", stage.objects.filter(isProp)],
            ] as const
          ).map(([group, items]) => (
            <div key={group} role="group">
              {treeHeading(group, items.length)}
              {treeGroups[group] &&
                items.filter((item) => matchesTreeQuery(item.name))
                  .map((item) => (
                    <div className="cw-stage-tree-row" key={item.id} role="treeitem">
                      <button
                        aria-selected={selection?.kind === "object" && selection.objectId === item.id}
                        onClick={() => setSelected(item.id)}
                      >
                        <CanvasIcon
                          name={isCharacter(item) ? "subject" : "rail-stage"} size={15}
                          style={{ color: item.color }}
                        />
                        {item.name}
                      </button>
                      <button
                        className="cw-stage-row-action"
                        aria-label={t("editors.stage.ui.focusObject", { name: item.name })}
                        title={t("editors.stage.ui.focusObject", { name: item.name })}
                        onClick={() => focusObject(item.id)}
                      >
                        <CanvasIcon name="preview" size={15} />
                      </button>
                    </div>
                  ))}
            </div>
          ))}
          <div role="group">
            {treeHeading("cameras", stage.cameras.length)}
            {treeGroups.cameras &&
              stage.cameras.filter((rig) => matchesTreeQuery(rig.name))
                .map((rig) => (
                  <div key={rig.id} role="group">
                    {(["camera", "viewpoint"] as const).map((endpoint) => {
                      const body = endpoint === "camera";
                      return (
                        <div
                          key={endpoint}
                          role="treeitem"
                          className={
                            body
                              ? "cw-stage-tree-row cw-stage-camera-tree-row"
                              : "cw-stage-tree-row cw-stage-tree-row-child cw-stage-camera-tree-row-child"
                          }
                        >
                          <button
                            aria-selected={
                              selection?.kind === "camera" &&
                              selection.cameraId === rig.id &&
                              cameraEndpoint === endpoint
                            }
                            onClick={() => selectCameraEndpoint(rig.id, endpoint)}
                          >
                            <span className="cw-stage-tree-icon" aria-hidden="true">
                              <CanvasIcon name={body ? "camera" : "cursor"} size={15} />
                            </span>
                            {body ? rig.name : t("editors.stage.ui.viewpoint")}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                ))}
          </div>
        </div>
      </div>
    </section>
  );
}
