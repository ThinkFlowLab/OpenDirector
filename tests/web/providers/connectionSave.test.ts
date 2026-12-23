import assert from "node:assert/strict";
import test from "node:test";
import {
  connectionSaveAttempt,
  connectionSaveDraft,
} from "../../../apps/web/src/features/providers/connectionSave.ts";

const entries = [
  { kind: "agent" as const, protocol: "openai" as const, modelIds: ["chat-a"] },
  { kind: "image" as const, protocol: "openai" as const, modelIds: ["image-a"] },
];

function draft(
  connectionType: "api" | "self_hosted",
  selfHostedOptIn: boolean,
) {
  return connectionSaveDraft({
    url: "https://models.example/v1",
    apiKey: "",
    connectionType,
    selfHostedOptIn,
    authMode: "none",
    proxyMode: "direct",
    capabilityAutoCheck: true,
    providerId: null,
    entries,
  });
}

test("a connection saved as Self-hosted carries the choice the user made", () => {
  const saved = draft("self_hosted", true);
  assert.equal(saved.connectionType, "self_hosted");
  assert.equal(saved.selfHostedOptIn, true);
  assert.equal(saved.url, "https://models.example/v1");
  assert.equal(saved.apiKey, "");
  assert.equal(saved.authMode, "none");
  assert.equal(saved.proxyMode, "direct");
  assert.equal(saved.capabilityAutoCheck, true);
  assert.equal(saved.providerId, null);
  assert.deepEqual(saved.entries, entries);
});

test("a connection that never chose Self-hosted keeps the standard budget", () => {
  assert.equal(draft("self_hosted", false).selfHostedOptIn, false);
  assert.equal(draft("api", false).selfHostedOptIn, false);
});

test("a connection saved as Provider API never carries the choice", () => {
  assert.equal(draft("api", true).selfHostedOptIn, false);
});

test("an unchanged draft reuses its request and a changed choice starts a new one", () => {
  const first = connectionSaveAttempt(draft("api", false));
  assert.equal(first.request.selfHostedOptIn, false);
  assert.equal(first.request.providerId, undefined);
  assert.equal(first.request.previousRequestId, undefined);
  assert.ok(first.request.requestId);

  const replay = connectionSaveAttempt(draft("api", false), first);
  assert.equal(replay.request, first.request);

  const chosen = connectionSaveAttempt(draft("self_hosted", true), first);
  assert.equal(chosen.request.selfHostedOptIn, true);
  assert.equal(chosen.request.connectionType, "self_hosted");
  assert.notEqual(chosen.request.requestId, first.request.requestId);
  assert.equal(chosen.request.previousRequestId, first.request.requestId);
});
