import type { ResultFeedbackReason, TurnResultFeedback } from "../../contracts/generated.ts";
import { RESULT_FEEDBACK_CODES } from "./resultFeedback.ts";

export async function readTurnFeedback(response: Pick<Response, "ok" | "json">): Promise<TurnResultFeedback | null> {
  if (!response.ok) return null;
  try {
    const body: unknown = await response.json();
    if (!body || typeof body !== "object") return null;
    const value = body as Partial<TurnResultFeedback>;
    if (typeof value.turnId !== "string" || !Array.isArray(value.results)) return null;
    const validReason = (reason: unknown) => {
      if (reason == null) return true;
      if (typeof reason !== "object") return false;
      const { code, detail } = reason as Partial<ResultFeedbackReason>;
      return RESULT_FEEDBACK_CODES.includes(code as ResultFeedbackReason["code"])
        && (detail == null || typeof detail === "string");
    };
    const decision = (row: unknown) => {
      if (!row || typeof row !== "object") return false;
      const entry = row as {
        decision?: unknown; resultId?: unknown; jobId?: unknown;
        specId?: unknown; reason?: unknown;
      };
      return (entry.decision === "adopted" || entry.decision === "rejected")
        && typeof entry.resultId === "string" && typeof entry.jobId === "string"
        && typeof entry.specId === "string" && validReason(entry.reason);
    };
    if (value.summary != null && !decision(value.summary)) return null;
    if (!value.results.every(decision)) return null;
    return body as TurnResultFeedback;
  } catch {
    return null;
  }
}
