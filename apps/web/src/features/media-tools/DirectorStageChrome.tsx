import type { ReactNode } from "react";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";

export function StagePanelHeading({
  icon,
  children,
}: {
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

export function StagePanelSearch({
  className,
  label,
  placeholder,
  value,
  onChange,
  type = "text",
}: {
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
        type={type}
        aria-label={label}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}
