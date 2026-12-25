export function composerEditorLocked(state: {
  readOnly: boolean;
  browsing: boolean;
  loaded: boolean;
  sending: boolean;
  started: boolean;
}): boolean {
  return (
    state.readOnly ||
    state.browsing ||
    !state.loaded ||
    (state.sending && !state.started)
  );
}

export function pendingConfirmStillValid(state: {
  aborted: boolean;
  open: boolean;
  isCurrentBatch: boolean;
  adaptLocked: boolean;
  sameStaged: boolean;
}): boolean {
  return (
    !state.aborted &&
    state.open &&
    state.isCurrentBatch &&
    !state.adaptLocked &&
    state.sameStaged
  );
}

export function confirmInsertCaret(
  click: { start: number; end: number },
  textLength: number,
): { start: number; end: number } {
  const limit = Math.max(0, textLength);
  const clamp = (position: number) => Math.max(0, Math.min(position, limit));
  return { start: clamp(click.start), end: clamp(click.end) };
}

export function confirmRestoreCaret(
  insertAt: number,
  insertedCount: number,
  liveCaret: { start: number; end: number } | null,
  fallback: { start: number; end: number },
): { start: number; end: number } {
  if (!liveCaret) return fallback;
  const map = (position: number) =>
    position < insertAt ? position : position + insertedCount;
  return { start: map(liveCaret.start), end: map(liveCaret.end) };
}

export function shouldRestoreEditorFocus(
  active: Element | null,
  editor: Element | null,
): boolean {
  if (!editor) return false;
  if (active === editor) return true;
  const doc = editor.ownerDocument;
  if (!active || active === doc.body) return true;
  return false;
}
