import { useEffect, useRef, useState } from "react";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import { stageValueWithUnit } from "./stageUnits.ts";

export function StageDragNumber({
  label,
  value,
  ariaLabel,
  step,
  min,
  max,
  formatValue = (next) => String(next),
  unit,
  valueAlign = "end",
  onDragStart,
  onDragCancel,
  onPreview,
  onCommit,
}: {
  label: string;
  value: number;
  ariaLabel: string;
  step: number;
  min?: number;
  max?: number;
  formatValue?: (value: number) => string;
  /** The value's unit, already translated. It is shown after the number and
   * read with it. */
  unit?: string;
  /** Where the number sits in its box. The three-across rows start it after
   * the axis letter, so values line up as a column and one too long to show
   * keeps its sign and leading digits. */
  valueAlign?: "start" | "end";
  onDragStart?: () => void;
  onDragCancel?: () => void;
  onPreview?: (value: number) => void;
  onCommit: (value: number) => void;
}) {
  const { t } = useI18n();
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(value);
  const draftRef = useRef(value);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startValue: number;
    changed: boolean;
  } | null>(null);

  useEffect(() => {
    if (dragRef.current) return;
    draftRef.current = value;
    setDraft(value);
  }, [value]);

  const clamp = (next: number): number => {
    if (!Number.isFinite(next)) return draftRef.current;
    if (min !== undefined) next = Math.max(min, next);
    if (max !== undefined) next = Math.min(max, next);
    return next;
  };
  const snap = (next: number): number => {
    const snapped = Math.round(clamp(next) / step) * step;
    return clamp(Number(snapped.toFixed(2)));
  };
  const setDraftValue = (next: number) => {
    draftRef.current = next;
    setDraft(next);
  };
  const emitPreview = (next: number) => {
    setDraftValue(next);
    (onPreview ?? onCommit)(next);
  };
  const finishDrag = (
    event: React.PointerEvent<HTMLDivElement>,
    commit: boolean,
  ) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId))
      event.currentTarget.releasePointerCapture(event.pointerId);
    dragRef.current = null;
    if (commit && drag.changed) onCommit(draftRef.current);
    else onDragCancel?.();
  };
  const handlePointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    // The input is intentionally part of the drag surface. Preventing the
    // browser's native input/text drag keeps it from rendering a second,
    // differently sized drag ghost on top of the real value row.
    event.preventDefault();
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startValue: draftRef.current,
      changed: false,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    onDragStart?.();
    // A press anywhere on the row puts the caret in the number, on the axis
    // letter and the unit as much as on the number itself, so typing
    // follows a click wherever it landed.
    const input = inputRef.current;
    if (input) input.focus({ preventScroll: true });
    else event.currentTarget.focus({ preventScroll: true });
  };
  const handlePointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const next = snap(
      drag.startValue + ((event.clientX - drag.startX) * step) / 8,
    );
    if (next === draftRef.current) return;
    event.preventDefault();
    drag.changed = true;
    emitPreview(next);
  };
  const handleInputChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const next = snap(Number(event.target.value));
    if (!Number.isFinite(next)) return;
    setDraftValue(next);
    onCommit(next);
  };
  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.target !== event.currentTarget) return;
    const direction =
      event.key === "ArrowRight" || event.key === "ArrowUp"
        ? 1
        : event.key === "ArrowLeft" || event.key === "ArrowDown"
          ? -1
          : 0;
    if (!direction && event.key !== "Home" && event.key !== "End") return;
    event.preventDefault();
    const next =
      event.key === "Home"
        ? (min ?? draftRef.current)
        : event.key === "End"
          ? (max ?? draftRef.current)
          : draftRef.current + direction * step * (event.shiftKey ? 10 : 1);
    const normalized = snap(next);
    setDraftValue(normalized);
    onCommit(normalized);
  };

  return (
    <div
      className="cw-stage-drag-value"
      data-stage-drag-value={ariaLabel}
      data-value-align={valueAlign}
      {...(unit ? { "data-has-unit": "" } : {})}
      draggable={false}
      role="slider"
      tabIndex={0}
      aria-label={t("editors.stage.ui.sliderAria", { name: ariaLabel })}
      aria-valuenow={draft}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuetext={stageValueWithUnit(formatValue(draft), unit)}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={(event) => finishDrag(event, true)}
      onPointerCancel={(event) => finishDrag(event, false)}
      onKeyDown={handleKeyDown}
    >
      <span className="cw-stage-drag-value-label" title={ariaLabel}>
        {label}
      </span>
      <span className="cw-stage-drag-value-number">
        <input
          ref={inputRef}
          aria-label={ariaLabel}
          type="number"
          inputMode="decimal"
          draggable={false}
          step={step}
          min={min}
          max={max}
          value={formatValue(draft)}
          onChange={handleInputChange}
          onDragStart={(event) => event.preventDefault()}
        />
      </span>
      {unit ? (
        // The row's slider text reads the unit; this text is for the eye only.
        <span className="cw-stage-unit" aria-hidden="true">
          {unit}
        </span>
      ) : null}
    </div>
  );
}
