export function stageValueWithUnit(value: string, unit?: string): string {
  if (!unit) return value;
  return unit === "°" ? `${value}${unit}` : `${value} ${unit}`;
}
