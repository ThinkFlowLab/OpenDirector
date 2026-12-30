import { useI18n } from "../../i18n/I18nProvider";
import { InspectorPropertyList, InspectorPropertyRow } from "../canvas/inspector/InspectorPrimitives";
import type { ComponentProps, ReactNode } from "react";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";

export function StageToolButton({ icon, label, ...button }: ComponentProps<"button"> & {
  icon: string;
  label: string;
}) {
  return (
    <button type="button" data-icon={icon} title={label} aria-label={label} {...button}>
      <CanvasIcon name={icon} />
      <span className="cw-stage-visually-hidden">{label}</span>
    </button>
  );
}

export function StagePanelHeading({ icon, children }: {
  icon: ReactNode;
  children: ReactNode;
}) {
  return (
    <header className="cw-stage-panel-heading">
      <span className="cw-stage-panel-icon" aria-hidden="true">{icon}</span>
      <h3>{children}</h3>
    </header>
  );
}

export function StagePanelSearch({ className, label, placeholder, value, onChange, type = "text" }: {
  className: string;
  type?: "text" | "search";
  label: string;
  placeholder: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className={`cw-stage-panel-search ${className}`}>
      <CanvasIcon name="search" />
      <span className="cw-stage-visually-hidden">{label}</span>
      <input
        type={type} aria-label={label} placeholder={placeholder}
        value={value} onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

export function StageInspector({ object, source, camera, environment }: {
  object: ReactNode;
  source: ReactNode;
  camera: ReactNode;
  environment: ReactNode;
}) {
  const { t } = useI18n();
  return (
    <section className="cw-stage-inspector">
      <StagePanelHeading icon={<CanvasIcon name="settings" />}>
        {t("editors.stage.ui.properties")}
      </StagePanelHeading>
      <div className="cw-stage-inspector-scroll">
        {object}
        <section className="cw-stage-inspector-section">
          <InspectorPropertyList>
            <InspectorPropertyRow label={t("editors.stage.ui.source")}>{source}</InspectorPropertyRow>
          </InspectorPropertyList>
        </section>
        {camera}
        {!object && !camera && (
          <section className="cw-stage-inspector-section" data-testid="director-stage-environment-inspector">
            {environment}
          </section>
        )}
      </div>
    </section>
  );
}
