import { useEffect, useState, type ReactNode } from "react";
import {
  availabilityDelay,
  availabilityReason,
  type ModelAvailability,
} from "../../backend/availability.ts";
import type { ModelConfigInput } from "../../backend/models.ts";
import { useT, type Translate } from "../../i18n/I18nProvider";
import type { MessageKey } from "../../i18n/types";
import {
  availabilityNotice,
  presentedAvailability,
} from "./availabilityPresentation";
import { useDraftAvailability } from "./useDraftAvailability";
import { CanvasIcon } from "../canvas/CanvasIcon";
import { ModelAvailabilityCard } from "./ModelAvailabilityCard";

type RowOutcome = "passed" | "unsupported" | "unknown" | "expired";

const UNSUPPORTED_REASONS = new Set([
  "operation_unsupported",
  "profile_unsupported",
  "output_unsupported",
  "route_disabled",
  "operation_disabled",
]);

const ROW_NOTICE_KEYS = {
  query_timeout: "availability.rowOutcome.queryTimeout",
  query_busy: "availability.rowOutcome.queryBusy",
  query_failed: "availability.rowOutcome.queryFailed",
  connection_failed: "availability.rowOutcome.connectionFailed",
  authentication_failed: "availability.rowOutcome.authenticationFailed",
  protocol_unavailable: "availability.rowOutcome.protocolUnavailable",
  invalid_response: "availability.rowOutcome.invalidResponse",
  observation_time_invalid: "availability.rowOutcome.invalidTime",
  unsupported_version: "availability.rowOutcome.unsupportedVersion",
  model_not_declared: "availability.rowOutcome.modelNotDeclared",
  route_not_declared: "availability.rowOutcome.routeNotDeclared",
  input_contract_unknown: "availability.rowOutcome.inputNotConfirmed",
  declaration_incomplete: "availability.rowOutcome.declarationIncomplete",
  required_inputs_missing: "availability.rowOutcome.inputsMissing",
  adapter_not_mapped: "availability.rowOutcome.savedConfiguration",
  execution_paused: "availability.rowOutcome.paused",
  not_checked: "availability.rowOutcome.notChecked",
} satisfies Record<string, MessageKey>;

function rowOutcome(
  value: ModelAvailability,
  notice: string | null,
  t: Translate,
): { kind: RowOutcome; text: string } {
  if (notice === "observation_expired" || notice === "stale_declaration")
    return { kind: "expired", text: t("availability.rowExpired") };
  if (notice)
    return {
      kind: UNSUPPORTED_REASONS.has(notice) ? "unsupported" : "unknown",
      text:
        ROW_NOTICE_KEYS[notice as keyof typeof ROW_NOTICE_KEYS] !== undefined
          ? t(ROW_NOTICE_KEYS[notice as keyof typeof ROW_NOTICE_KEYS])
          : availabilityReason(notice),
    };
  const states = new Set(value.operations.map((item) => item.status));
  if (states.size === 1 && states.has("available"))
    return { kind: "passed", text: t("availability.rowOutcome.passed") };
  if (states.has("unavailable"))
    return {
      kind: "unsupported",
      text: t("availability.rowOutcome.unsupported"),
    };
  return { kind: "unknown", text: t("availability.rowOutcome.unknown") };
}

const rowMark: Record<RowOutcome, string> = {
  passed: "✓",
  unsupported: "✕",
  unknown: "",
  expired: "",
};

function elapsed(ms: number) {
  return ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;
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
  const [open, setOpen] = useState(false);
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
  const presented = presentedAvailability(draft.value);
  const current = presented.value;
  const notice = presented.notice;
  const outcome = current ? rowOutcome(current, notice, t) : null;
  const duration =
    draft.durationMs === undefined ? "" : elapsed(draft.durationMs);
  const rowLabel = outcome
    ? outcome.kind === "expired"
      ? outcome.text
      : outcome.kind === "unknown"
        ? [outcome.text, duration].filter(Boolean).join(" · ")
        : `${rowMark[outcome.kind]}${duration}`
    : undefined;
  const rowTitle = outcome
    ? `${outcome.kind === "expired" && notice ? availabilityReason(notice) : outcome.text}${duration && ` · ${duration}`}`
    : undefined;
  const failureLabel = draft.error
    ? `${t("availability.reason.query_failed")}${duration && ` · ${duration}`}`
    : undefined;
  const showTest = connection.kind !== "agent";
  return (
    <>
      {showTest && (
        <button
          type="button"
          className="cw-settings-button cw-settings-button-quiet cw-model-row-test"
          disabled={draft.checking}
          aria-busy={draft.checking || undefined}
          aria-label={draft.checking ? t("availability.checking") : failureLabel ?? rowTitle}
          title={draft.checking ? t("availability.checking") : failureLabel ?? rowTitle}
          data-outcome={failureLabel ? "failed" : outcome?.kind}
          onClick={draft.check}
        >
          {draft.checking
            ? t("availability.checking")
            : failureLabel ?? rowLabel ?? t("availability.rowTest")}
        </button>
      )}
      <button
        type="button"
        className="cw-settings-button cw-settings-button-quiet cw-model-row-toggle"
        aria-expanded={open}
        aria-label={t(
          open
            ? "generation.picker.hideDetails"
            : "generation.picker.showDetails",
          { id: modelId },
        )}
        onClick={() => setOpen(!open)}
      >
        <CanvasIcon name={open ? "chevronDown" : "chevronRight"} size={14} />
      </button>
      {open && (
        <div className="cw-model-option-details">
          {showTest && (
            <ModelAvailabilityCard
              compact
              value={draft.value}
              checking={draft.checking}
              error={draft.error}
              actions={false}
            />
          )}
          {children}
        </div>
      )}
    </>
  );
}
