import { json, request } from "./api.ts";
import { creationClient, creationPath } from "./creationClient.ts";
import type { SpendPolicy, SpendQuote, SpendRequest } from "../contracts/generated.ts";

export interface QuoteView {
  quote: SpendQuote;
  fingerprint: string;
  currency: SpendPolicy["currency"];
  amount: string | null;
  projectAfter: string | null;
  subtotals: Record<string, string>;
}

export interface PendingSpend {
  request: SpendRequest;
  fingerprint: string;
  reason: "ready" | "stale" | "stale_inputs" | "upstream_confirmation" | "confirmation" | "unknown_confirmation" | "unpriced" | "prior_unknown" | "over_cap";
  amount: string | null;
  shortfall: string | null;
  suggestedCap: string | null;
  subtotals: Record<string, string>;
}

export interface SpendStatus {
  policy: SpendPolicy;
  held: string;
  settled: string;
  settledBatch?: { kind: string; count: number };
  available: string | null;
  unknown: number;
  legacy: number;
  since: string | null;
  projectRevision: number;
  pending: PendingSpend[];
  workflows: { id: string; items: string[]; state: "waiting" | "running" | "cancelled" | "completed" | "incomplete"; completed: number; failed: number; skipped: number; total: number }[];
  turn?: { callCount: number; settled: string; held: string; unknown: number };
}

export function quoteHeaders(projectId: string): Record<string, string> {
  const { activeHarness, activeHarnessModel } = creationClient(projectId);
  if (activeHarness !== "codex" && activeHarness !== "claude") return {};
  const headers: Record<string, string> = { "X-OpenDirector-Harness": activeHarness };
  if (activeHarnessModel) headers["X-OpenDirector-Harness-Model"] = activeHarnessModel;
  return headers;
}

export function spendQuery<T>(projectId: string, type: "spend.status" | "generation.quote" | "generation.groupQuote" | "pipeline.plan", fields = {}, signal?: AbortSignal) {
  return request<T>(creationPath(projectId) + "/queries", {
    ...json("POST", { type, projectId, queryId: crypto.randomUUID(), ...fields },
      type === "spend.status" ? {} : quoteHeaders(projectId)), signal,
  });
}
