import {
  InspectorColorProperty, InspectorPropertyList, InspectorPropertyRow, InspectorSection,
} from "../canvas/inspector/InspectorPrimitives";
import type { StageMotionClip, StageSampleObject } from "./stageConsoleDocument";
import type { stageObjectActions } from "./useStageObjectTools";
import { StageDragNumber } from "./StageDragNumber.tsx";
import { STAGE_MOTIONS } from "./stageMotion";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { stageNumberStep, formatStageNumber } from "./stageUnits";
import { VectorFields } from "./StageVectorFields";

type Props = {
  object: StageSampleObject;
  duration: number;
  fps: number;
  actions: ReturnType<typeof stageObjectActions>;
  removeObject: () => void;
};

export function StageObjectInspector({ object, duration, fps, actions, removeObject }: Props) {
  const { t } = useI18n();
  const stageMotionSpeedMin = 0.1;
  const stageMotionSpeedMax = 4;
  const motionFields = (clip: StageMotionClip, index: number) => {
    const following = object.motionClips[index + 1];
    const maxStart = Math.max(0, (following?.start ?? duration) - clip.duration);
    const maxDuration = following ? following.start - clip.start : Math.max(1 / fps, duration - clip.start);
    const field = (
      label: MessageKey,
      aria: MessageKey,
      value: number,
      min: number,
      max: number,
      property: Parameters<typeof actions.clipNumber>[1],
    ) => (
      <StageDragNumber
        label={t(label)} ariaLabel={t(aria, { number: index + 1 })} value={value}
        min={min} max={max} step={stageNumberStep}
        formatValue={formatStageNumber} {...actions.clipNumber(clip.id, property)}
      />
    );
    return (
      <>
        {field(
          "editors.stage.ui.startSeconds",
          "editors.stage.ui.motionStartAria",
          clip.start,
          0,
          maxStart,
          "start",
        )}
        {field(
          "editors.stage.ui.durationSeconds",
          "editors.stage.ui.motionDurationAria",
          clip.duration,
          0.1,
          maxDuration,
          "duration",
        )}
        {field(
          "editors.stage.ui.speed",
          "editors.stage.ui.motionSpeedAria",
          clip.motion.speed,
          stageMotionSpeedMin,
          stageMotionSpeedMax,
          "speed",
        )}
        {field(
          "editors.stage.ui.amplitude",
          "editors.stage.ui.motionAmplitudeAria",
          clip.motion.amount,
          0,
          1,
          "amount",
        )}
      </>
    );
  };
  return (
    <section className="cw-stage-inspector-section">
      <InspectorSection title={t("editors.stage.ui.transform")}>
        {object.kind !== "person" && object.kind !== "gltf" && object.motionClips.length > 0 && (
          <div role="alert">
            <p>{t("editors.stage.error.jointMotionPerson")}</p>
            <button type="button" disabled={object.locked} onClick={actions.clearMotion}>
              {t("editors.stage.ui.removeUnsupportedClips")}
            </button>
          </div>
        )}
        <div className="cw-stage-object-state">
          <button
            type="button" disabled={object.locked} aria-pressed={object.visible}
            onClick={() => actions.updateProperties({ visible: !object.visible })}
          >
            {t(object.visible ? "editors.stage.ui.hideObject" : "editors.stage.ui.showObject")}
          </button>
          <button type="button" disabled={!actions.canToggleLock} onClick={actions.toggleLock}>
            {t(
              !object.locked
                ? "editors.stage.ui.lockObject"
                : actions.savedLock
                  ? "editors.stage.ui.unlockApply"
                  : "editors.stage.ui.unlockObject",
            )}
          </button>
        </div>
        {!object.locked && (
          <StageDragNumber
            label={t("editors.stage.ui.opacity")} ariaLabel={t("editors.stage.ui.opacity")}
            value={object.opacity * 100} min={0} max={100}
            step={1} unit="%" {...actions.opacity}
          />
        )}
        <InspectorPropertyList>
          <InspectorPropertyRow label={t("editors.stage.ui.name")}>
            <input
              value={object.name}
              onChange={(event) => actions.updateProperties({ name: event.target.value })}
            />
          </InspectorPropertyRow>
          {object.kind !== "gltf" && (
            <InspectorColorProperty
              label={t("editors.stage.ui.material")} value={object.color}
              onChange={(color) => actions.updateProperties({ color })}
            />
          )}
        </InspectorPropertyList>
        {object.kind === "gltf" && (
          <p className="cw-domain-note" role="status">
            {object.role === "character"
              ? t("editors.stage.ui.assetCharacter")
              : t("editors.stage.ui.assetScene")}
            {" · "}
            {object.hasAnimation
              ? t("editors.stage.ui.assetImported", {
                  name: object.name,
                  animationCount: object.animationNames?.length ?? 0,
                })
              : t("editors.stage.ui.assetImportedStatic", { name: object.name })}
          </p>
        )}
        {(object.kind === "person" ||
          (object.kind === "gltf" && object.role === "character" && object.hasAnimation)) && (
          <InspectorSection title={t("editors.stage.ui.motionClips")}>
            <div className="cw-stage-clips">
              <button disabled={object.locked} onClick={actions.addMotion}>
                {t("editors.stage.ui.addMotion")}
              </button>
              <p className="cw-domain-note">{t("editors.stage.ui.motionHint")}</p>
              {object.motionClips.map((clip, index) => (
                <InspectorSection key={clip.id} title={t("editors.stage.ui.motion", { number: index + 1 })}>
                  <div className="cw-stage-clip">
                    <label>
                      {t("editors.stage.ui.motion", { number: index + 1 })}
                      <select
                        aria-label={t("editors.stage.ui.motionAria", { number: index + 1 })}
                        value={clip.motion.preset}
                        onChange={(event) =>
                          actions.setMotionPreset(clip.id, event.target.value as keyof typeof STAGE_MOTIONS)
                        }
                      >
                        {Object.entries(STAGE_MOTIONS).map(([id, label]) => (
                          <option key={id} value={id}>
                            {t(label)}
                          </option>
                        ))}
                      </select>
                    </label>
                    {motionFields(clip, index)}
                    <button onClick={() => actions.locate(clip.start)}>{t("editors.stage.ui.locate")}</button>
                    <button onClick={() => actions.removeClip(clip.id)}>
                      {t("editors.stage.ui.deleteMotion", { number: index + 1 })}
                    </button>
                  </div>
                </InspectorSection>
              ))}
            </div>
          </InspectorSection>
        )}
        {(["position", "rotation", "scale"] as const).map((field) => (
          <VectorFields
            key={field}
            label={t(`editors.stage.ui.${field}`)}
            value={object[field]}
            unit={
              field === "scale"
                ? undefined
                : t(field === "rotation" ? "editors.stage.ui.unit.degrees" : "editors.stage.ui.unit.metres")
            }
            field={field}
            gesture={actions.vector(field)}
          />
        ))}
        <button onClick={removeObject}>{t("editors.stage.ui.deleteObject")}</button>
      </InspectorSection>
    </section>
  );
}
