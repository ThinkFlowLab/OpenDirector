import type { ShotEdit } from "../contracts/generated.ts";

export type DraftSegment = { startPts: number; endPts: number; description: string };

export function shotDraftSegments(edit: ShotEdit): DraftSegment[] {
  const starts = [edit, ...(edit.cuts ?? [])];
  return starts.map((start, index) => ({
    startPts: start.startPts,
    endPts: starts[index + 1]?.startPts ?? edit.endPts,
    description: start.description ?? "",
  }));
}

export function validShotEdit(edit: ShotEdit, durationPts: number): boolean {
  return shotDraftSegments(edit).every(({ startPts, endPts }) =>
    Number.isSafeInteger(startPts) && Number.isSafeInteger(endPts) &&
    0 <= startPts && startPts < endPts && endPts <= durationPts
  );
}

export function splitShotDraft(edit: ShotEdit, pts: number): ShotEdit {
  const cuts = edit.cuts ?? [];
  if (!Number.isSafeInteger(pts) || !(edit.startPts < pts && pts < edit.endPts) ||
      cuts.some((cut) => cut.startPts === pts)) return edit;
  const insert = cuts.findIndex((cut) => cut.startPts > pts);
  const index = insert < 0 ? cuts.length : insert;
  return { ...edit, cuts: [...cuts.slice(0, index), { startPts: pts, description: "" }, ...cuts.slice(index)] };
}

export function removeShotDraftCut(edit: ShotEdit, segmentIndex: number): ShotEdit {
  const { cuts, ...rest } = edit;
  const cutIndex = segmentIndex - 1;
  if (!cuts?.[cutIndex]) return edit;
  const remaining = cuts.filter((_, index) => index !== cutIndex);
  return remaining.length ? { ...rest, cuts: remaining } : rest;
}

export function updateShotDraftSegment(edit: ShotEdit, index: number, patch: Partial<DraftSegment>): ShotEdit {
  const segments = shotDraftSegments(edit);
  const current = segments[index];
  if (!current) return edit;
  const updated = { ...current, ...patch };
  if (updated.startPts === current.startPts && updated.endPts === current.endPts &&
      updated.description === current.description) return edit;
  segments[index] = updated;
  if (index + 1 < segments.length) segments[index + 1].startPts = updated.endPts;
  const cuts = segments.slice(1).map(({ startPts, description }) => ({ startPts, description }));
  return {
    ...edit,
    startPts: segments[0].startPts,
    description: segments[0].description,
    endPts: segments[segments.length - 1].endPts,
    ...(cuts.length ? { cuts } : {}),
  };
}

export function formatShotSeconds(pts: number, scale: number | null): string {
  return scale !== null && Number.isFinite(pts * scale) ? (pts * scale).toFixed(3) + " s" : "—";
}
