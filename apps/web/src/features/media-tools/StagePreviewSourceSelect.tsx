import { useId } from "react";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { LocalStageDocument, StagePreviewSource } from "./stageDocument.ts";

const STAGE_PREVIEW_STORYBOARD = "storyboard";
const cameraOptionValue = (id: string) => `camera:${id}`;

export interface StagePreviewSourceSelectProps {
  value: StagePreviewSource;
  cameras: LocalStageDocument["cameras"];
  storyboardReason: string | null;
  onSelect: (source: StagePreviewSource) => void;
}

export function StagePreviewSourceSelect({
  value,
  cameras,
  storyboardReason,
  onSelect,
}: StagePreviewSourceSelectProps) {
  const { t } = useI18n();
  const reasonId = useId();
  const sourceAt = (index: number): StagePreviewSource =>
    index === 0
      ? { kind: "storyboard" }
      : { kind: "camera", cameraId: cameras[index - 1]!.id };
  return (
    <>
      <select
        aria-label={t("editors.stage.ui.sourceAria")}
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
