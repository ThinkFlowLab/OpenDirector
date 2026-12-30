import { useRef } from "react";

import { useI18n } from "../../i18n/I18nProvider.tsx";

type Props = {
  pipFrameRef: React.RefObject<HTMLDivElement | null>;
  rendering: boolean;
  cameraPreview: boolean;
  previewAspectRatio: number;
  previewSourceSelect: React.ReactElement;
  toggleCameraPreview: () => void;
};
export function StageCameraMonitor({
  pipFrameRef,
  rendering,
  cameraPreview,
  previewAspectRatio,
  previewSourceSelect,
  toggleCameraPreview,
}: Props) {
  const { t } = useI18n();
  const pipDrag = useRef<{
    pointerId: number;
    x: number;
    y: number;
  } | null>(null);
  return (
    <div
      ref={pipFrameRef}
      inert={rendering}
      className={`cw-stage-pipframe${cameraPreview ? "" : " is-collapsed"}`}
      style={{ "--stage-pip-aspect": String(previewAspectRatio) } as React.CSSProperties}
    >
      <div className="cw-stage-pip-controls">
        <button
          type="button"
          className="cw-stage-pip-drag"
          aria-label={t("editors.stage.ui.moveCameraPreview")}
          title={t("editors.stage.ui.moveCameraPreview")}
          disabled={rendering}
          onPointerDown={(event) => {
            const frame = pipFrameRef.current;
            if (!frame || event.button !== 0 || pipDrag.current) return;
            event.preventDefault();
            event.currentTarget.setPointerCapture(event.pointerId);
            pipDrag.current = {
              pointerId: event.pointerId,
              x: event.clientX - frame.offsetLeft,
              y: event.clientY - frame.offsetTop,
            };
          }}
          onPointerMove={(event) => {
            const drag = pipDrag.current;
            const frame = pipFrameRef.current;
            if (!frame || drag?.pointerId !== event.pointerId) return;
            frame.style.setProperty("--stage-pip-x", `${event.clientX - drag.x}px`);
            frame.style.setProperty("--stage-pip-y", `${event.clientY - drag.y}px`);
          }}
          onLostPointerCapture={(event) => {
            if (pipDrag.current?.pointerId === event.pointerId) pipDrag.current = null;
          }}
          onKeyDown={(event) => {
            const frame = pipFrameRef.current;
            if (!frame) return;
            const x = event.key === "ArrowLeft" ? -8 : event.key === "ArrowRight" ? 8 : 0;
            const y = event.key === "ArrowUp" ? -8 : event.key === "ArrowDown" ? 8 : 0;
            if (!x && !y) return;
            event.preventDefault();
            event.stopPropagation();
            frame.style.setProperty("--stage-pip-x", `${frame.offsetLeft + x}px`);
            frame.style.setProperty("--stage-pip-y", `${frame.offsetTop + y}px`);
          }}
        >
          <span aria-hidden="true" />
        </button>
        {!cameraPreview && <span className="cw-stage-pip-label">{t("editors.stage.ui.cameraPreview")}</span>}
        {cameraPreview && previewSourceSelect}
        <button
          type="button"
          className="cw-stage-pip-toggle"
          aria-label={t("editors.stage.ui.cameraPreview")}
          aria-expanded={cameraPreview}
          title={t(
            cameraPreview ? "editors.stage.ui.collapseCameraPreview" : "editors.stage.ui.expandCameraPreview",
          )}
          disabled={rendering}
          onClick={() => toggleCameraPreview()}
        >
          <span aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
