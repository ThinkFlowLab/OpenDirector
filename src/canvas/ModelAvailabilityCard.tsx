import { useEffect, useState } from "react";
import {
  availabilityDelay,
  availabilityProfile,
  availabilityReason,
  currentAvailability,
  type ModelAvailability,
} from "../backend/availability.ts";
import { useI18n } from "../i18n/I18nProvider";
import {
  availabilityCardDetails,
  availabilityNotice,
  availabilityRow,
} from "./availabilityPresentation.ts";

/** Observations do not edit the model's saved input rules or voice selection. */
export function ModelAvailabilityCard({
  value,
  onRefresh,
  checking = false,
  title,
  error,
  actions = true,
}: {
  value?: ModelAvailability | null;
  onRefresh?: () => void;
  checking?: boolean;
  title?: string;
  error?: string;
  /** The service form owns the single check entry on the row itself. */
  actions?: boolean;
}) {
  const { t, locale } = useI18n();
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const delay = value ? availabilityDelay(value) : null;
    if (delay === null) return;
    const timer = setTimeout(
      () => setTick((previous) => previous + 1),
      Math.max(1, delay + 1),
    );
    return () => clearTimeout(timer);
  }, [value, tick]);
  const current = value ? currentAvailability(value) : null;
  const notice = availabilityNotice(current);
  // Every shared notice keeps one readable sentence. Chips alone are not enough:
  // an expired observation greys them out and the row still reads "tested", so
  // the reason has to stay in words.
  const message = checking
    ? null
    : error || (notice ? availabilityReason(notice) : null);
  const details = availabilityCardDetails(current?.operations ?? []);
  const commonSource =
    details.length > 0 &&
    details.every((detail) => detail.source === details[0].source)
      ? details[0].source
      : null;
  return (
    <section
      className="cw-model-availability"
      aria-label={t("availability.title")}
    >
      <div className="cw-model-availability-heading">
        <div className="cw-model-availability-title">
          <strong>{title ?? t("availability.title")}</strong>
          {current?.operations.length ? (
            <span className="cw-availability-chips">
              {current.operations.map((item) => {
                const chip = availabilityRow(item, notice);
                return (
                  <span
                    key={`${item.operation}:${item.profile}:${item.path}`}
                    className="cw-availability-chip"
                    data-availability={chip.status}
                    data-stale={chip.muted || undefined}
                  >
                    <span className="cw-availability-op">
                      {availabilityProfile(item.profile)}
                    </span>
                    <span
                      className="cw-availability-state"
                      data-availability={chip.status}
                    >
                      {chip.text}
                    </span>
                  </span>
                );
              })}
            </span>
          ) : null}
        </div>
        {actions && onRefresh && (
          <button
            type="button"
            className="cw-settings-button"
            disabled={checking}
            onClick={onRefresh}
          >
            {t(
              checking
                ? "availability.checking"
                : error || notice?.includes("failed")
                  ? "availability.retry"
                  : !current || notice === "not_checked"
                    ? "availability.check"
                    : "availability.refresh",
            )}
          </button>
        )}
      </div>
      {message && <p role={error ? "alert" : "status"}>{message}</p>}
      {details.length > 0 && (
        <details
          className="cw-model-input-details"
          data-stale={
            notice === "observation_expired" ||
            notice === "query_failed" ||
            undefined
          }
        >
          <summary>
            <span>{t("availability.details")}</span>
            {commonSource && <small>{commonSource}</small>}
          </summary>
          <dl>
            {details.map((detail, index) => (
              <div key={`${detail.name}:${index}`}>
                <dt>{detail.label}</dt>
                <dd>
                  <span>{detail.text}</span>
                  {detail.scope && <small>{detail.scope}</small>}
                  {!commonSource && <small>{detail.source}</small>}
                </dd>
              </div>
            ))}
          </dl>
        </details>
      )}
      {current?.checkedAt != null && (
        <small>
          {t("availability.checkedAt", {
            time: new Date(current.checkedAt).toLocaleTimeString(locale),
          })}
        </small>
      )}
    </section>
  );
}
