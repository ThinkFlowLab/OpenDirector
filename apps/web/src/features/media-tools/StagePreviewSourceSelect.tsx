import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { LocalStageDocument, StagePreviewSource } from "./stageConsoleDocument.ts";

const cameraOptionValue = (id: string) => `camera:${id}`;

export function StagePreviewSourceSelect({
  value,
  cameras,
  onSelect,
}: {
  value: StagePreviewSource;
  cameras: LocalStageDocument["cameras"];
  onSelect: (source: StagePreviewSource) => void;
}) {
  const { t } = useI18n();
  return (
    <select
      aria-label={t("editors.stage.ui.sourceAria")}
      value={cameraOptionValue(value.kind === "camera" ? value.cameraId : cameras[0]?.id ?? "")}
      onChange={(event) => onSelect({ kind: "camera", cameraId: cameras[event.currentTarget.selectedIndex]!.id })}
    >
      {cameras.map((camera) => (
        <option key={camera.id} value={cameraOptionValue(camera.id)}>{camera.name}</option>
      ))}
    </select>
  );
}
