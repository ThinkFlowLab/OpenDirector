import assert from "node:assert/strict";
import test from "node:test";
import { readEvidence } from "../../../apps/web/src/features/assistant/turnEvidence.ts";

const empty = { turnId: "t", head: "h", coverage: "partial", gaps: [], operations: [], standaloneJobs: [] };
const ok = (data: unknown) => ({ ok: true, status: 200, json: async () => data });

test("empty evidence, unavailable history and invalid replies remain distinct", async () => {
  assert.deepEqual(await readEvidence(ok(empty), "t"), { state: "ready", data: empty });
  for (const status of [408, 409, 425, 429, 503]) {
    assert.deepEqual(await readEvidence(new Response("{}", { status }), "t"), { state: "unavailable", retryable: true });
  }
  for (const status of [400, 401, 403, 404]) {
    assert.deepEqual(await readEvidence(new Response("{}", { status }), "t"), { state: "unavailable", retryable: false });
  }
  assert.deepEqual(await readEvidence({ ok: true, status: 200, json: async () => { throw new TypeError("disconnected"); } }, "t"),
    { state: "unavailable", retryable: true });
  for (const response of [new Response("{"), ok([]), ok({ ...empty, turnId: "another" }),
    ok({ ...empty, operations: [{ commandId: "c" }] })]) {
    assert.deepEqual(await readEvidence(response, "t"), { state: "invalid" });
  }
});

test("a replay with an unselected result and an unknown submission retains both Jobs", async () => {
  const job = { jobId: "a", originTurnId: "original", status: "succeeded", phase: "complete",
    asset: null, adopted: false, remoteCancellation: "not_requested", failure: null, evidence: null, cancelRequested: false,
    results: [{ resultId: "r", assetId: "asset", revision: 1, kind: "text", selected: false }] };
  const operation = { commandId: "c", commandType: "generation.submit", receiptStatus: "accepted",
    callIds: ["call"], assetIds: [], missingJobIds: [], sources: ["tool"],
    jobs: [job, { ...job, jobId: "b", status: "interrupted", phase: "submit", evidence: "unknown",
      failure: {category: "submission_unknown", stage: "submit", reason: null, providerCode: null, httpStatus: null, providerStatus: null}, results: [] }] };
  const data = { ...empty, operations: [operation] };
  assert.deepEqual(await readEvidence(ok(data), "t"), { state: "ready", data });
  operation.jobs[0].status = "invalid";
  assert.deepEqual(await readEvidence(ok(data), "t"), { state: "invalid" });
});

test("head-only evidence requires a matching origin and cannot claim commands", async () => {
  const job = { jobId: "job", originTurnId: "t", status: "succeeded", phase: "complete",
    failure: null, evidence: null, cancelRequested: true, remoteCancellation: "unknown", adopted: true,
    asset: { assetId: "a", revision: 2, kind: "text" }, results: [] };
  const data = { ...empty, gaps: ["history"], standaloneJobs: [job] };
  assert.deepEqual(await readEvidence(ok(data), "t"), { state: "ready", data });
  for (const bad of [{ ...data, gaps: [] }, { ...data, standaloneJobs: [{ ...job, originTurnId: "other" }] },
    { ...data, standaloneJobs: [{ ...job, adopted: "yes" }] }, { ...data, standaloneJobs: undefined }]) {
    assert.deepEqual(await readEvidence(ok(bad), "t"), { state: "invalid" });
  }
});


test("cancelled and interrupted unconfirmed jobs keep the unknown hint without a failure", async () => {
  const job = { jobId: "job", originTurnId: "t", status: "cancelled", phase: "submit",
    failure: null, evidence: "unknown", cancelRequested: true, remoteCancellation: "unknown", adopted: false,
    asset: null, results: [] };
  const operation = { commandId: "c", commandType: "generation.submit", receiptStatus: "accepted",
    callIds: [], assetIds: [], missingJobIds: [], sources: ["job"],
    jobs: [job, { ...job, jobId: "interrupted", status: "interrupted", cancelRequested: false, remoteCancellation: "not_requested" }] };
  const data = { ...empty, operations: [operation] };
  assert.deepEqual(await readEvidence(ok(data), "t"), { state: "ready", data });
  const standalone = { ...empty, gaps: ["history"], standaloneJobs: [
    job, { ...job, jobId: "interrupted", status: "interrupted", cancelRequested: false, remoteCancellation: "not_requested" }] };
  assert.deepEqual(await readEvidence(ok(standalone), "t"), { state: "ready", data: standalone });
});
