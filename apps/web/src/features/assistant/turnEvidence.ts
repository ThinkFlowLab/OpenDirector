import type { TurnJobStatus } from "./traceJobs.ts";

const failures = ["input", "reference", "authentication", "permission", "quota", "rate_limit", "temporary",
  "submission_unknown", "local", "protocol", "provider"] as const;
const statuses = ["queued", "running", "succeeded", "failed", "cancelled", "interrupted"] as const;
const hints = ["unknown", "unsent", "local", "remote", "download", "review"] as const;
const receipts = ["accepted", "applied", "noop", "rejected", "missing", "conflict"] as const;
const sources = ["job", "plan", "tool", "asset"] as const;
const stages = ["prepare", "submit", "poll", "download", "check", "save", "adopt", "cancel"] as const;
const reasons = ["policy", "privacy", "sensitiveInput", "sensitiveOutput", "voiceNotFound", "downloadAddress",
  "notFoundTask", "notFoundEndpoint", "cancelled", "expired"] as const;
const cancellations = ["not_requested", "requested", "confirmed", "unknown"] as const;
const gaps = ["history", "plan", "conversation", "unverified", "conflict"] as const;

type Result = { kind: string; resultId: string; assetId: string; revision: number; selected: boolean };
export type EvidenceJob = {
  jobId: string; originTurnId: string | null; status: TurnJobStatus; phase: string;
  adopted: boolean; asset: Omit<Result, "resultId" | "selected"> | null;
  remoteCancellation: typeof cancellations[number];
  failure: { category: typeof failures[number]; stage: typeof stages[number]; reason: typeof reasons[number] | null;
    providerCode: string | null; providerStatus: "failed" | "cancelled" | "expired" | null; httpStatus: number | null } | null;
  evidence: typeof hints[number] | null; cancelRequested: boolean; results: Result[];
};
type Operation = {
  commandId: string; commandType: string | null; callIds: string[]; sources: typeof sources[number][];
  receiptStatus: typeof receipts[number]; assetIds: string[]; missingJobIds: string[]; jobs: EvidenceJob[];
};
export type TurnEvidence = {
  turnId: string; head: string; coverage: "partial"; gaps: typeof gaps[number][]; operations: Operation[]; standaloneJobs: EvidenceJob[];
};
export type EvidenceRead = { state: "ready"; data: TurnEvidence }
  | { state: "unavailable"; retryable: boolean } | { state: "invalid" };

function object(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
function id(value: unknown): value is string {
  return typeof value === "string" && value.length > 0;
}
function list(value: unknown, valid: (item: unknown) => boolean) {
  return Array.isArray(value) && value.every(valid);
}
function member(values: readonly string[], value: unknown) {
  return id(value) && values.includes(value);
}
function asset(value: unknown) {
  return object(value) && id(value.kind) && id(value.assetId)
    && typeof value.revision === "number" && Number.isSafeInteger(value.revision) && value.revision > 0;
}
function result(value: unknown) {
  return object(value) && asset(value) && id(value.resultId) && typeof value.selected === "boolean";
}
function failure(value: unknown) {
  return object(value) && member(failures, value.category) && member(stages, value.stage)
    && (value.reason === null || member(reasons, value.reason))
    && (value.providerCode === null || id(value.providerCode))
    && (value.providerStatus === null || member(["failed", "cancelled", "expired"], value.providerStatus))
    && (value.httpStatus === null || Number.isInteger(value.httpStatus));
}
function job(value: unknown) {
  return object(value) && id(value.jobId) && (value.originTurnId === null || id(value.originTurnId))
    && (value.failure === null || failure(value.failure)) && member(cancellations, value.remoteCancellation)
    && typeof value.adopted === "boolean" && (value.asset === null || asset(value.asset))
    && member(statuses, value.status) && id(value.phase) && typeof value.cancelRequested === "boolean"
    && (value.evidence === null || member(hints, value.evidence)) && list(value.results, result);
}
function operation(value: unknown) {
  return object(value) && id(value.commandId) && (value.commandType === null || id(value.commandType))
    && member(receipts, value.receiptStatus) && list(value.callIds, id) && list(value.assetIds, id)
    && list(value.sources, (s) => member(sources, s)) && list(value.missingJobIds, id) && list(value.jobs, job);
}

function valid(value: unknown, turn: string): value is TurnEvidence {
  return object(value) && value.turnId === turn && id(value.head) && value.coverage === "partial"
    && Array.isArray(value.gaps) && list(value.gaps, (g) => member(gaps, g))
    && Array.isArray(value.operations) && list(value.operations, operation)
    && Array.isArray(value.standaloneJobs) && list(value.standaloneJobs, job)
    && (value.gaps.includes("history")
      ? value.operations.length === 0 && value.standaloneJobs.every((j) => j.originTurnId === turn)
      : value.standaloneJobs.length === 0);
}

export async function readEvidence(response: Pick<Response, "ok" | "status" | "json">, turn: string): Promise<EvidenceRead> {
  if (!response.ok) return { state: "unavailable", retryable: [408, 409, 425, 429].includes(response.status)
    || response.status >= 500 };
  try {
    const data: unknown = await response.json();
    if (valid(data, turn)) return { state: "ready", data };
  } catch (error) {
    if (!(error instanceof SyntaxError)) return { state: "unavailable", retryable: true };
  }
  return { state: "invalid" };
}
