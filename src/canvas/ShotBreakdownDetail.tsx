import { useState } from "react";
import type { BreakdownShot, ShotEdit } from "../contracts/generated.ts";
import { useT } from "../i18n/I18nProvider.tsx";
import { CanvasIcon } from "./CanvasIcon";
import {
  formatShotSeconds, removeShotDraftCut, shotDraftSegments, splitShotDraft,
  updateShotDraftSegment, validShotEdit,
} from "./shotDraft.ts";

interface Props {
  shots: readonly BreakdownShot[];
  index: number;
  durationPts: number;
  timeScale: number | null;
  busy: boolean;
  playheadPts: number | null;
  readPlayhead: () => number | null;
  onSeek: (pts: number) => void;
  onEdit: (edit: ShotEdit) => void;
}

export function ShotBreakdownDetail({
  shots, index, durationPts, timeScale, busy, playheadPts, readPlayhead, onSeek, onEdit,
}: Props) {
  const t = useT();
  const shot = shots[index]!;
  const { edit, measured, frameSuggestion } = shot;
  const number = index + 1;
  const segments = shotDraftSegments(edit);
  const [selection, setSelection] = useState(0);
  const part = Math.min(selection, segments.length - 1);
  const segment = segments[part]!;
  const previous = shots[index - 1];
  const joinsPrevious = part === 0 && !!edit.joinPrevious;
  const nextJoins = part === segments.length - 1 && !!shots[index + 1]?.edit.joinPrevious;
  const canJoin = previous && validShotEdit(edit, durationPts) &&
    validShotEdit(previous.edit, durationPts) && previous.edit.endPts === edit.startPts;
  const canSeek = playheadPts !== null;
  const canSeekSegment = canSeek && validShotEdit(edit, durationPts);
  const canSplit = canSeekSegment && segments.some((s) => s.startPts < playheadPts && playheadPts < s.endPts);
  const seconds = (pts: number) => formatShotSeconds(pts, timeScale);
  const measuredPoints = [
    { field: "start", target: "measuredStart", pts: measured.startPts },
    { field: "end", target: "measuredEnd", pts: measured.endPts },
    { field: "representative", target: "representative", pts: measured.representativePts },
  ] as const;

  let first = index, last = index;
  let joinedStart = segment.startPts, joinedEnd = segment.endPts;
  if (joinsPrevious) {
    while (first > 0 && shots[first]!.edit.joinPrevious) {
      const left = shots[--first]!.edit;
      joinedStart = left.cuts?.at(-1)?.startPts ?? left.startPts;
      if (left.cuts?.length) break;
    }
  }
  if (nextJoins) {
    while (shots[last + 1]?.edit.joinPrevious) {
      const right = shots[++last]!.edit;
      joinedEnd = right.cuts?.[0]?.startPts ?? right.endPts;
      if (right.cuts?.length) break;
    }
  }

  const splitAtPlayhead = () => {
    const pts = readPlayhead();
    if (pts === null) return;
    const updated = splitShotDraft(edit, pts);
    if (updated === edit) return;
    onEdit(updated);
    setSelection(shotDraftSegments(updated).findIndex((s) => s.startPts === pts));
  };
  const removeCut = () => {
    if (part === 0 || (segment.description && !window.confirm(t("editors.shotBreakdown.edit.removeCutConfirm")))) return;
    onEdit(removeShotDraftCut(edit, part));
    setSelection(part - 1);
  };

  return (
    <section className="cw-shot-breakdown-detail" aria-label={t("editors.shotBreakdown.detailAria", { number })}>
      <div className="cw-shot-breakdown-detail-head">
        <h3>{t("editors.shotBreakdown.shotNumber", { number })}</h3>
        <span>{t("editors.shotBreakdown.detailHint")}</span>
      </div>
      <div className="cw-shot-breakdown-columns">
        <div className="cw-shot-breakdown-block">
          <h4>
            <span className="cw-shot-breakdown-badge is-detected">{t("editors.shotBreakdown.badge.detected")}</span>
            {t("editors.shotBreakdown.measured.title")}
          </h4>
          <dl>
            {measuredPoints.map(({ field, pts }) => (
              <div key={field}>
                <dt>{t(`editors.shotBreakdown.measured.${field}`)}</dt>
                <dd>{seconds(pts)} · PTS {pts}</dd>
              </div>
            ))}
          </dl>
          <div className="cw-domain-row">
            {measuredPoints.map(({ target, pts }) => (
              <button key={target} type="button" disabled={!canSeek}
                aria-label={t(`editors.shotBreakdown.locate.${target}Aria`)} onClick={() => onSeek(pts)}>
                <CanvasIcon name={target === "representative" ? "image" : "clock"} size={14} />
                {t(`editors.shotBreakdown.locate.${target}`)}
              </button>
            ))}
          </div>
        </div>
        <div className={`cw-shot-breakdown-block ${frameSuggestion ? "is-model" : "is-muted"}`}>
          {frameSuggestion ? (
            <>
              <h4>
                <span className="cw-shot-breakdown-badge is-model">{t("editors.shotBreakdown.badge.model")}</span>
                {t("editors.shotBreakdown.suggestion.title", { model: frameSuggestion.modelId })}
              </h4>
              <p className="cw-domain-note">{t("editors.shotBreakdown.suggestion.note")}</p>
              <dl>
                {(["subject", "scene", "framing"] as const).map((field) => (
                  <div key={field}>
                    <dt>{t(`editors.shotBreakdown.suggestion.${field}`)}</dt>
                    <dd>{frameSuggestion[field]}</dd>
                  </div>
                ))}
              </dl>
            </>
          ) : (
            <>
              <h4>{t("editors.shotBreakdown.suggestion.titleEmpty")}</h4>
              <p className="cw-domain-note">{t("editors.shotBreakdown.suggestion.empty")}</p>
            </>
          )}
        </div>
        <div className="cw-shot-breakdown-block is-draft">
          <h4>
            <span className="cw-shot-breakdown-badge is-draft">{t("editors.shotBreakdown.badge.draft")}</span>
            {t("editors.shotBreakdown.edit.title")}
          </h4>
          {segments.length > 1 && (
            <label className="cw-domain-field">
              <span>{t("editors.shotBreakdown.edit.segment")}</span>
              <select value={part} onChange={(event) => setSelection(Number(event.target.value))}>
                {segments.map((s, i) => (
                  <option key={i} value={i}>{t("editors.shotBreakdown.edit.segmentRange", {
                    number: i + 1, start: seconds(s.startPts), end: seconds(s.endPts),
                  })}</option>
                ))}
              </select>
            </label>
          )}
          {first !== last && (
            <p className="cw-domain-note">{t("editors.shotBreakdown.edit.joinedRange", {
              first: first + 1, last: last + 1, start: seconds(joinedStart), end: seconds(joinedEnd),
            })}</p>
          )}
          <div className="cw-domain-row">
            <button type="button" disabled={busy || !canSplit} onClick={splitAtPlayhead}>
              {t("editors.shotBreakdown.edit.split")}
            </button>
            {part > 0 && (
              <button type="button" disabled={busy} onClick={removeCut}>{t("editors.shotBreakdown.edit.removeCut")}</button>
            )}
            {part === 0 && previous && (
              <>
                <button type="button" disabled={busy || (!joinsPrevious && !canJoin)}
                  onClick={() => onEdit({ ...edit, joinPrevious: !joinsPrevious })}>
                  {t(joinsPrevious ? "editors.shotBreakdown.edit.restoreCut" : "editors.shotBreakdown.edit.joinPrevious")}
                </button>
                {!joinsPrevious && !canJoin && <small>{t("editors.shotBreakdown.edit.joinHint")}</small>}
              </>
            )}
          </div>
          {!canSplit && <p className="cw-domain-note">{t("editors.shotBreakdown.edit.splitHint")}</p>}
          {(["start", "end"] as const).map((edge) => {
            const field = edge === "start" ? "startPts" : "endPts";
            return (
              <label className="cw-domain-field" key={edge}>
                <span>{t(`editors.shotBreakdown.edit.${edge}`)}</span>
                <input type="number" step={1} disabled={busy || (edge === "start" ? joinsPrevious : nextJoins)}
                  aria-label={t(`editors.shotBreakdown.edit.${edge}Aria`, { number })}
                  value={Number.isFinite(segment[field]) ? segment[field] : ""}
                  onChange={(event) => onEdit(updateShotDraftSegment(edit, part, { [field]: event.currentTarget.valueAsNumber }))} />
                <small>{seconds(segment[field])}</small>
              </label>
            );
          })}
          <label className="cw-domain-field">
            <span>{t("editors.shotBreakdown.edit.description")}</span>
            <textarea disabled={busy} maxLength={2000} rows={3}
              aria-label={t("editors.shotBreakdown.edit.descriptionAria", { number })}
              value={segment.description}
              onChange={(event) => onEdit(updateShotDraftSegment(edit, part, { description: event.currentTarget.value }))} />
          </label>
          <div className="cw-domain-row">
            {(["editStart", "editEnd"] as const).map((target) => (
              <button type="button" key={target} disabled={!canSeekSegment}
                aria-label={t(`editors.shotBreakdown.locate.${target}Aria`)}
                onClick={() => onSeek(target === "editStart" ? segment.startPts : segment.endPts)}>
                <CanvasIcon name="clock" size={14} />
                {t(`editors.shotBreakdown.locate.${target}`)}
              </button>
            ))}
            {segments.length === 1 && (
              <button type="button" aria-label={t("editors.shotBreakdown.edit.resetAria")}
                disabled={busy || joinsPrevious || nextJoins}
                onClick={() => onEdit({ ...edit, startPts: measured.startPts, endPts: measured.endPts })}>
                <CanvasIcon name="rotate" size={14} />
                {t("editors.shotBreakdown.edit.reset")}
              </button>
            )}
          </div>
        </div>
      </div>
      <div className="cw-domain-field cw-shot-breakdown-duration">
        <span>{t("editors.shotBreakdown.durationLabel")}</span>
        <output aria-label={t("editors.shotBreakdown.durationAria")}>PTS {durationPts} · {seconds(durationPts)}</output>
      </div>
    </section>
  );
}
