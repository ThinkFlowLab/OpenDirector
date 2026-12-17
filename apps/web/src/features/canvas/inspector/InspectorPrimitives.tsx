import { useId, useState, type ChangeEvent, type ReactNode } from "react";
import "./inspector-primitives.css";

export function InspectorSection({
  title,
  children,
  defaultExpanded = true,
}: {
  title: string;
  children: ReactNode;
  defaultExpanded?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const contentId = useId();

  return (
    <section className="cw-inspector-section">
      <button
        type="button"
        className="cw-inspector-section-toggle"
        aria-expanded={expanded}
        aria-controls={contentId}
        onClick={() => setExpanded((current) => !current)}
      >
        <span
          className="cw-inspector-section-chevron"
          data-expanded={expanded}
          aria-hidden="true"
        />
        <span>{title}</span>
      </button>
      {expanded && (
        <div className="cw-inspector-section-content" id={contentId}>
          {children}
        </div>
      )}
    </section>
  );
}

export function InspectorPropertyList({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`cw-inspector-property-list ${className}`.trim()}>
      {children}
    </div>
  );
}

export function InspectorPropertyRow({
  label,
  children,
  className = "",
}: {
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <label className={`cw-inspector-property-row ${className}`.trim()}>
      <span className="cw-inspector-property-label" title={label}>
        {label}
      </span>
      <span className="cw-inspector-property-control">{children}</span>
    </label>
  );
}

export function InspectorColorProperty({
  label,
  value,
  onChange,
  disabled = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  const handleChange = (event: ChangeEvent<HTMLInputElement>) =>
    onChange(event.target.value);

  return (
    <InspectorPropertyRow label={label} className="is-color">
      <span className="cw-inspector-color-control">
        <input
          aria-label={label}
          type="color"
          value={value}
          disabled={disabled}
          onChange={handleChange}
        />
        <span className="cw-inspector-color-value" aria-hidden="true">
          {value.toUpperCase()}
        </span>
      </span>
    </InspectorPropertyRow>
  );
}

export function InspectorToggleProperty({
  label,
  checked,
  onChange,
  disabled = false,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <InspectorPropertyRow label={label} className="is-toggle">
      <input
        className="cw-inspector-toggle"
        aria-label={label}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
    </InspectorPropertyRow>
  );
}

export function InspectorCompoundProperty({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="cw-inspector-compound-property">
      <span className="cw-inspector-compound-label">{label}</span>
      {children}
    </div>
  );
}
