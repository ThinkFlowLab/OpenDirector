import type { StageGesture } from "./stageEditorTypes";
import * as THREE from "three";
import { InspectorSection } from "../canvas/inspector/InspectorPrimitives";
import type { Vector3Value } from "./stageConsoleDocument";
import { StageDragNumber } from "./StageDragNumber.tsx";
import { stagePositionMin, stagePositionMax, stageNumberStep, formatStageNumber } from "./stageUnits";

const axes = ["x", "y", "z"] as const;
const stageRotationMin = -180;
const stageRotationMax = 180;
const stageScaleMin = 0.01;
const stageScaleMax = 4;
export function VectorFields({ label, value, field, gesture, unit }: {
  label: string;
  value: Vector3Value;
  field: "position" | "target" | "rotation" | "scale";
  gesture: StageGesture<Vector3Value>;
  unit?: string;
}) {
  const rotation = field === "rotation";
  const rangeMin = rotation ? stageRotationMin : field === "scale" ? stageScaleMin : stagePositionMin;
  const rangeMax = rotation ? stageRotationMax : field === "scale" ? stageScaleMax : stagePositionMax;
  const display = (axis: keyof Vector3Value) =>
    Number((rotation ? THREE.MathUtils.radToDeg(value[axis]) : value[axis]).toFixed(2));
  return (
    <InspectorSection title={label}>
      <div className="cw-stage-vector">
        {axes.map((axis) => {
          const withAxis = (raw: number) => ({
            ...value,
            [axis]: rotation ? THREE.MathUtils.degToRad(raw) : raw,
          });
          return (
            <StageDragNumber
              key={axis} label={axis.toUpperCase()} value={display(axis)}
              ariaLabel={label + " " + axis.toUpperCase()} step={stageNumberStep}
              formatValue={formatStageNumber} min={rangeMin} max={rangeMax}
              unit={unit} valueAlign="start" onDragStart={gesture.onDragStart}
              onDragCancel={gesture.onDragCancel} onPreview={(next) => gesture.onPreview(withAxis(next))}
              onCommit={(next) => gesture.onCommit(withAxis(next))}
            />
          );
        })}
      </div>
    </InspectorSection>
  );
}
