export const stageNumberStep = 0.01;
export const stagePositionMin = -20;
export const stagePositionMax = 20;
export const formatStageNumber = (value: number) => {
  const rounded = Number(value.toFixed(2));
  return Object.is(rounded, -0) ? "0" : String(rounded);
};

export function stageValueWithUnit(value: string, unit?: string): string {
  if (!unit) return value;
  return unit === "°" ? `${value}${unit}` : `${value} ${unit}`;
}
