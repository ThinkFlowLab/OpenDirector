import type { Asset } from "../../contracts/generated.ts";
import {
  InspectorColorProperty, InspectorCompoundProperty, InspectorPropertyList, InspectorPropertyRow,
  InspectorSection, InspectorToggleProperty,
} from "../canvas/inspector/InspectorPrimitives";
import type { LocalStageDocument } from "./stageConsoleDocument";
import { StageDragNumber } from "./StageDragNumber.tsx";
import { STAGE_ENVIRONMENT_PRESETS, type stageEnvironmentActions } from "./stageEnvironment.ts";
import { assetReference } from "../../backend/creationClient.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { stageNumberStep, stagePositionMin, stagePositionMax, formatStageNumber } from "./stageUnits.ts";

type EnvironmentView = Pick<LocalStageDocument, "environment" | "grid" | "lights" | "background">;
type StageEnvironmentSelectValue = (typeof STAGE_ENVIRONMENT_PRESETS)[number]["preset"] | "custom";

function currentEnvironmentPreset(stage: EnvironmentView): StageEnvironmentSelectValue {
  const preset = STAGE_ENVIRONMENT_PRESETS.find(
    (candidate) =>
      stage.background === candidate.background &&
      stage.environment.groundColor === candidate.groundColor &&
      stage.environment.groundVisible === candidate.groundVisible &&
      stage.environment.exposure === candidate.exposure &&
      stage.lights.every((light) => {
        const expected = candidate.lights[light.id];
        return (
          light.color === expected.color &&
          light.intensity === expected.intensity &&
          light.castShadow === expected.castShadow &&
          light.position.x === expected.position.x &&
          light.position.y === expected.position.y &&
          light.position.z === expected.position.z
        );
      }),
  );
  return preset?.preset ?? "custom";
}

export function StageEnvironmentControls({ stage, backgroundAssets, actions }: {
  stage: EnvironmentView;
  backgroundAssets: readonly Asset[];
  actions: ReturnType<typeof stageEnvironmentActions>;
}) {
  const { t } = useI18n();
  const activePreset = currentEnvironmentPreset(stage);
  return (
    <>
      <InspectorPropertyList>
        <InspectorPropertyRow label={t("editors.stage.ui.environmentPreset")}>
          <select
            aria-label={t("editors.stage.ui.environmentPreset")}
            value={activePreset}
            onChange={(event) => {
              const preset = STAGE_ENVIRONMENT_PRESETS.find(
                (candidate) => candidate.preset === event.target.value,
              );
              if (preset) actions.applyEnvironmentPreset(preset.preset);
            }}
          >
            <option value="custom" disabled>
              {t("editors.stage.ui.environmentPreset.custom")}
            </option>
            {STAGE_ENVIRONMENT_PRESETS.map((preset) => (
              <option key={preset.preset} value={preset.preset}>
                {t(`editors.stage.ui.environmentPreset.${preset.preset}` as never)}
              </option>
            ))}
          </select>
        </InspectorPropertyRow>
        <InspectorColorProperty
          label={t("editors.stage.ui.background")} value={stage.background} onChange={actions.background}
        />
        <InspectorPropertyRow label={t("editors.stage.ui.backgroundAsset")}>
          <select
            aria-label={t("editors.stage.ui.backgroundAsset")}
            value={stage.environment.backgroundAsset?.assetId ?? ""}
            onChange={(event) => {
              const selected = backgroundAssets.find((asset) => asset.id === event.target.value);
              actions.chooseBackground(selected ? assetReference(selected) : null);
            }}
          >
            <option value="">{t("editors.stage.ui.backgroundAssetFallback")}</option>
            {backgroundAssets.map((asset) => (
              <option key={asset.id} value={asset.id}>
                {asset.name}
              </option>
            ))}
          </select>
        </InspectorPropertyRow>
        <InspectorColorProperty
          label={t("editors.stage.ui.groundColor")} value={stage.environment.groundColor}
          onChange={actions.groundColor}
        />
        <InspectorToggleProperty
          label={t("editors.stage.ui.groundVisible")} checked={stage.environment.groundVisible}
          onChange={actions.groundVisible}
        />
        <StageDragNumber
          label={t("editors.stage.ui.exposure")} ariaLabel={t("editors.stage.ui.exposure")}
          value={stage.environment.exposure} min={0} max={4}
          step={stageNumberStep} formatValue={formatStageNumber} {...actions.exposure}
        />
      </InspectorPropertyList>
      {stage.lights.map((light) => {
        const roleLabel = t(`editors.stage.ui.light.${light.id}` as never);
        const control = actions.forLight(light.id);
        return (
          <InspectorSection key={light.id} title={roleLabel} defaultExpanded={false}>
            <InspectorPropertyList>
              <InspectorColorProperty
                label={t("editors.stage.ui.lightColor", { role: roleLabel })} value={light.color}
                onChange={control.color}
              />
              <StageDragNumber
                label={t("editors.stage.ui.lightIntensity", { role: roleLabel })}
                ariaLabel={t("editors.stage.ui.lightIntensity", { role: roleLabel })}
                value={light.intensity} min={0} max={10}
                step={0.1} formatValue={formatStageNumber} {...control.intensity}
              />
              <InspectorCompoundProperty label={t("editors.stage.ui.lightPosition", { role: roleLabel })}>
                <div className="cw-stage-vector">
                  {(["x", "y", "z"] as const).map((axis) => (
                    <StageDragNumber
                      key={axis}
                      label={axis.toUpperCase()}
                      ariaLabel={t("editors.stage.ui.lightPositionAxis", {
                        role: roleLabel,
                        axis: axis.toUpperCase(),
                      })}
                      value={light.position[axis]}
                      min={stagePositionMin}
                      max={stagePositionMax}
                      step={stageNumberStep}
                      formatValue={formatStageNumber}
                      unit={t("editors.stage.ui.unit.metres")}
                      valueAlign="start"
                      {...control.position(axis)}
                    />
                  ))}
                </div>
              </InspectorCompoundProperty>
              <InspectorToggleProperty
                label={t("editors.stage.ui.lightCastShadow", { role: roleLabel })}
                checked={light.castShadow} disabled={light.id === "hemisphere"} onChange={control.shadow}
              />
            </InspectorPropertyList>
          </InspectorSection>
        );
      })}
      <InspectorPropertyList>
        <InspectorToggleProperty
          label={t("editors.stage.ui.grid")} checked={stage.grid} onChange={actions.grid}
        />
      </InspectorPropertyList>
    </>
  );
}
