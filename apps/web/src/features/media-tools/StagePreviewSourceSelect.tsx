import { useId } from "react";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { LocalStageDocument, StagePreviewSource } from "./stageDocument.ts";

/** The option value of the Storyboard: a stable business value, never translated. */
const STAGE_PREVIEW_STORYBOARD = "storyboard";
const cameraOptionValue = (id: string) => `camera:${id}`;

export interface StagePreviewSourceSelectProps {
  /** What the selector shows: the source as it resolves for the stage as it is now, so
   * a disabled option is never the selected one. */
  value: StagePreviewSource;
  /** Every existing camera in stored order. Each is one option, named as it is now. */
  cameras: LocalStageDocument["cameras"];
  /** Why the Storyboard cannot be previewed; null while it can. */
  storyboardReason: string | null;
  onSelect: (source: StagePreviewSource) => void;
}

/**
 * The camera-preview source selector: the Storyboard first, then every camera.
 *
 * It is the preview source only; the export dialog owns export. A choice here is a
 * view-state change and writes nothing. The Storyboard option is disabled while the
 * Storyboard has no block, and the selector names the reason where a pointer and
 * assistive technology read it.
 */
export function StagePreviewSourceSelect({
  value,
  cameras,
  storyboardReason,
  onSelect,
}: StagePreviewSourceSelectProps) {
  const { t } = useI18n();
  const reasonId = useId();
  // Keep camera option values in their own namespace because camera IDs are free text.
  const sourceAt = (index: number): StagePreviewSource =>
    index === 0
      ? { kind: "storyboard" }
      : { kind: "camera", cameraId: cameras[index - 1]!.id };
  return (
    <>
      <select
        aria-label={t("editors.stage.ui.sourceAria")}
        // An option cannot carry a description that assistive technology relies on, so
        // the selector itself names why the Storyboard cannot be chosen.
        aria-describedby={storyboardReason ? reasonId : undefined}
        title={storyboardReason ?? undefined}
        value={value.kind === "storyboard" ? STAGE_PREVIEW_STORYBOARD : cameraOptionValue(value.cameraId)}
        onChange={(event) => onSelect(sourceAt(event.target.selectedIndex))}
      >
        <option value={STAGE_PREVIEW_STORYBOARD} disabled={storyboardReason !== null}>
          {t("editors.stage.ui.storyboardCut")}
        </option>
        {cameras.map((camera) => (
          <option key={camera.id} value={cameraOptionValue(camera.id)}>
            {camera.name}
          </option>
        ))}
      </select>
      {storyboardReason && (
        <span id={reasonId} className="cw-stage-visually-hidden">
          {storyboardReason}
        </span>
      )}
    </>
  );
}
