import assert from "node:assert/strict";
import test from "node:test";
import { normalizeModelDiscovery } from "../../../apps/web/src/backend/models.ts";

test("normalizeModelDiscovery defaults missing uncertain and unsupported arrays", () => {
  assert.deepEqual(normalizeModelDiscovery({ models: ["gpt-4o", "claude-sonnet"] }), {
    models: ["gpt-4o", "claude-sonnet"],
    uncertain: [],
    unsupported: [],
  });
});

test("normalizeModelDiscovery preserves explicit uncertain and unsupported lists", () => {
  assert.deepEqual(
    normalizeModelDiscovery({
      models: ["model-a", "model-b"],
      uncertain: ["model-b"],
      unsupported: ["embed-1"],
    }),
    {
      models: ["model-a", "model-b"],
      uncertain: ["model-b"],
      unsupported: ["embed-1"],
    },
  );
});
