import type { ReactNode } from "react";
import type { ModelConfigInput } from "../backend/models.ts";
import { useT } from "../i18n/I18nProvider";
import { useDraftAvailability } from "./DraftAvailabilityCheck";
import { ModelAvailabilityCard } from "./ModelAvailabilityCard";

/** One model row of the service form.
 *
 * The check action sits on the model line: it offers the check until the
 * service answers, then reports the result. Everything else — chips, input
 * rules, the per-kind parameters — stays folded behind one summary, so a list
 * of selected models keeps one line per model until the row is opened.
 */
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
  // Chat rows already carry the picker's own connection test.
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
          {t(
            draft.checking
              ? "availability.checking"
              : draft.error
                ? "availability.reason.query_failed"
                : draft.value
                  ? "availability.rowTested"
                  : "availability.rowTest",
          )}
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
