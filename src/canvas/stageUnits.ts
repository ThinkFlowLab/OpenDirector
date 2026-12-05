/** The value as shown with its unit and as read aloud: a degree sign closes
 * up to the number, and every other unit stands a space after it. */
export function stageValueWithUnit(value: string, unit?: string): string {
  if (!unit) return value;
  return unit === "°" ? `${value}${unit}` : `${value} ${unit}`;
}
