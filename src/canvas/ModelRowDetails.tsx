import { useEffect, useState, type ReactNode } from "react";
import {
  availabilityDelay,
  availabilityReason,
  currentAvailability,
  type ModelAvailability,
} from "../backend/availability.ts";
import type { ModelConfigInput } from "../backend/models.ts";
import { useT, type Translate } from "../i18n/I18nProvider";
import { availabilityNotice } from "./availabilityPresentation";
import { useDraftAvailability } from "./DraftAvailabilityCheck";
import { ModelAvailabilityCard } from "./ModelAvailabilityCard";

function rowOutcome(
  value: ModelAvailability,
  notice: string | null,
  t: Translate,
) {
  if (notice === "observation_expired" || notice === "stale_declaration")
    return t("availability.rowExpired");
  if (notice) return availabilityReason(notice);
  const states = new Set(value.operations.map((item) => item.status));
  if (states.size === 1 && states.has("available"))
    return t("availability.rowOutcome.passed");
  if (states.has("unavailable"))
    return t("availability.rowOutcome.unsupported");
  return t("availability.rowOutcome.unknown");
}

function elapsed(ms: number) {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function ModelRowDetails({
  modelId,
  connection,
  configId,
  children,
}: {
  modelId: string;
  connection: ModelConfigInput;
  configId?: string;
  children: ReactNode;
}) {
  const t = useT();
  const draft = useDraftAvailability({ connection, configId, modelId });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const delay = draft.value ? availabilityDelay(draft.value) : null;
    if (delay === null) return;
    const timer = setTimeout(
      () => setTick((previous) => previous + 1),
      Math.max(1, delay + 1),
    );
    return () => clearTimeout(timer);
  }, [draft.value, tick]);
  const current = draft.value ? currentAvailability(draft.value) : null;
  const notice = availabilityNotice(current);
  const showTest = connection.kind !== "agent";
  return (
    <>
      {showTest && (
        <button
          type="button"
          className="cw-settings-button cw-settings-button-quiet cw-model-row-test"
          disabled={draft.checking}
          aria-busy={draft.checking || undefined}
          onClick={draft.check}
        >
          {draft.checking
            ? t("availability.checking")
            : draft.error
              ? t("availability.reason.query_failed")
              : current
                ? `${rowOutcome(current, notice, t)}${
                    draft.durationMs === undefined
                      ? ""
                      : ` · ${elapsed(draft.durationMs)}`
                  }`
                : t("availability.rowTest")}
        </button>
      )}
      <details className="cw-model-row-details">
        <summary>{t("models.service.capabilityDetails")}</summary>
        <ModelAvailabilityCard
          value={draft.value}
          checking={draft.checking}
          error={draft.error}
          actions={false}
        />
        {children}
      </details>
    </>
  );
}
