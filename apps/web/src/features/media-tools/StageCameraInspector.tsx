import { fovToFocal, focalToFov } from "./stageCameraSampling";
import * as THREE from "three";
import {
  InspectorPropertyList, InspectorPropertyRow, InspectorSection,
} from "../canvas/inspector/InspectorPrimitives";
import { STAGE_RATIOS, type LocalStageDocument, type StageCamera } from "./stageDocument";
import { StageDragNumber } from "./StageDragNumber.tsx";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { stageNumberStep, formatStageNumber } from "./stageUnits";
import { VectorFields } from "./StageVectorFields";
import { StagePathEditor } from "./StagePathEditor";
import { CanvasIcon } from "../canvas/CanvasIcon";
import type { useStageCameras } from "./useStageCameras";

const stageFovMin = 10;
const stageFovMax = 120;
const stageFocalMin = fovToFocal(stageFovMax);
const stageFocalMax = fovToFocal(stageFovMin);
type Props = NonNullable<ReturnType<typeof useStageCameras>["inspector"]>;

export function StageCameraInspector({ selectedCamera, stage, time, cameraValue, actions, path }: Props) {
  const { t } = useI18n();
  const cameraNumber = (
    label: string,
    value: number,
    min: number,
    max: number,
    unit: string,
    patch: (input: number) => Partial<StageCamera>,
  ) => (
    <StageDragNumber
      label={label} ariaLabel={label} value={value}
      min={min} max={max} step={stageNumberStep}
      formatValue={formatStageNumber} unit={unit} {...actions.number(patch)}
    />
  );
  return (
    <section className="cw-stage-inspector-section">
      <InspectorSection title={t("editors.stage.ui.cameraLabel") + " " + selectedCamera.name}>
        <InspectorPropertyList>
          <InspectorPropertyRow label={t("editors.stage.ui.editCamera")}>
            <select
              aria-label={t("editors.stage.ui.editCamera")} value={selectedCamera.id}
              onChange={(event) => actions.select(event.target.value)}
            >
              {stage.cameras.map((camera) => (
                <option value={camera.id} key={camera.id}>
                  {camera.name}
                </option>
              ))}
            </select>
          </InspectorPropertyRow>
          <InspectorPropertyRow label={t("editors.stage.ui.cameraNameAria")}>
            <input
              aria-label={t("editors.stage.ui.cameraNameAria")} value={selectedCamera.name}
              onChange={(event) => actions.rename(event.target.value)}
            />
          </InspectorPropertyRow>
        </InspectorPropertyList>
        <div className="cw-stage-camera-actions">
          <button
            disabled={!actions.canRemove}
            title={stage.cameras.length === 1 ? t("editors.stage.ui.keepCamera") : undefined}
            onClick={actions.remove}
          >
            {t("editors.stage.ui.deleteCamera")}
          </button>
        </div>
        <InspectorPropertyList>
          <InspectorPropertyRow label={t("editors.stage.ui.outputAspect")}>
            <select
              aria-label={t("editors.stage.ui.outputAspectAria")}
              value={stage.aspectRatio}
              onChange={(event) =>
                actions.setAspectRatio(event.target.value as LocalStageDocument["aspectRatio"])
              }
            >
              {STAGE_RATIOS.map((ratio) => (
                <option key={ratio} value={ratio}>
                  {ratio}
                </option>
              ))}
            </select>
          </InspectorPropertyRow>
        </InspectorPropertyList>
        {path && (
          <details className="cw-stage-record-path">
            <summary>
              <CanvasIcon name="chevronRight" size={12} />
              {t("editors.stage.ui.recordPath")}
            </summary>
            <StagePathEditor
              key={selectedCamera.id} stage={stage} camera={selectedCamera}
              time={time} disabled={path.disabled} record={actions.record}
              applyPath={actions.applyPath}
            />
          </details>
        )}
        {(["position", "target"] as const).map((field) => (
          <VectorFields
            key={field}
            label={t(field === "position" ? "editors.stage.ui.cameraShort" : "editors.stage.ui.target")}
            value={cameraValue[field]}
            unit={t("editors.stage.ui.unit.metres")}
            field={field}
            gesture={actions.vector(field)}
          />
        ))}
        <InspectorSection title={t("editors.stage.ui.focal")}>
          {cameraNumber(
            t("editors.stage.ui.focalLabel"),
            Number(fovToFocal(cameraValue.fov).toFixed(2)),
            stageFocalMin,
            stageFocalMax,
            t("editors.stage.ui.unit.millimetres"),
            (focal) => ({ fov: focalToFov(focal) }),
          )}
        </InspectorSection>
        <InspectorSection
          title={t("editors.stage.ui.verticalFov", { value: formatStageNumber(cameraValue.fov) })}
        >
          {cameraNumber(
            t("editors.stage.ui.verticalFovLabel"),
            cameraValue.fov,
            stageFovMin,
            stageFovMax,
            t("editors.stage.ui.unit.degrees"),
            (fov) => ({ fov }),
          )}
        </InspectorSection>
        <InspectorSection title={t("editors.stage.ui.rollLabel")}>
          {cameraNumber(
            t("editors.stage.ui.rollLabel"),
            THREE.MathUtils.radToDeg(cameraValue.roll ?? 0),
            -180,
            180,
            t("editors.stage.ui.unit.degrees"),
            (roll) => ({ roll: THREE.MathUtils.degToRad(roll) }),
          )}
        </InspectorSection>
        <button
          onClick={() => {
            actions.reset();
          }}
        >
          {t("editors.stage.ui.resetCamera")}
        </button>
      </InspectorSection>
    </section>
  );
}
