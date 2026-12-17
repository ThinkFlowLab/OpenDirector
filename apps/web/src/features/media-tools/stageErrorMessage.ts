/** Preserve each operation's fallback and evaluate it only for non-Error values. */
export function stageErrorMessage(
  reason: unknown,
  fallback: () => string,
): string {
  return reason instanceof Error ? reason.message : fallback();
}
