export function resolveCurrentModel(
  selected: readonly string[],
  current: string | undefined,
): string | undefined {
  return current && selected.includes(current) ? current : selected[0];
}
