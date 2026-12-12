import assert from "node:assert/strict";
import test from "node:test";
import { canvasLinkAction, canvasLinkHintKey } from "../../../apps/web/src/features/assistant/assistantCanvasLink.ts";
import { canvasLabel } from "../../../apps/web/src/features/assistant/assistantCanvasLink.ts";
import type { ChatCanvasLinkCandidate } from "../../../apps/web/src/backend/chat.ts";
import type { ChatCanvasLink } from "../../../apps/web/src/backend/chat.ts";

const id = "11111111-1111-4111-8111-111111111111";
const other = "22222222-2222-4222-8222-222222222222";

function link(overrides: Partial<ChatCanvasLink>): ChatCanvasLink {
  return {
    target: "notes.md",
    status: "focused",
    nodeId: null,
    assetId: null,
    projectId: null,
    kind: null,
    action: null,
    candidates: null,
    ...overrides,
  };
}

test("a visible target navigates without asking for a reveal", () => {
  assert.deepEqual(canvasLinkAction(link({ status: "focused", nodeId: id })), {
    kind: "focus",
    nodeId: id,
  });
  assert.equal(canvasLinkHintKey(canvasLinkAction(link({ status: "focused", nodeId: id }))), null);
});

test("a hidden target asks for an explicit reveal instead of navigating", () => {
  const action = canvasLinkAction(link({ status: "hidden", nodeId: id, action: "reveal" }));
  assert.deepEqual(action, { kind: "reveal", nodeId: id });
  assert.equal(canvasLinkHintKey(action), "assistant.reply.canvasLink.hiddenHint");
});

test("an unplaced asset asks for an explicit materialize", () => {
  const action = canvasLinkAction(link({ status: "materialize", assetId: id, action: "materialize" }));
  assert.deepEqual(action, { kind: "materialize", assetId: id });
});

test("ambiguous links offer every candidate instead of a bare hint", () => {
  const candidates = [
    { nodeId: id, assetId: null, kind: "text", title: "Scene 1", hidden: false },
    { nodeId: other, assetId: null, kind: "text", title: "Scene 2", hidden: true },
  ];
  assert.deepEqual(canvasLinkAction(link({ status: "ambiguous", candidates })), {
    kind: "choose",
    candidates,
  });
});

test("a link without a usable identity reports a translated notice", () => {
  const projectId = "33333333-3333-4333-8333-333333333333";
  assert.deepEqual(canvasLinkAction(link({ status: "cross-project", nodeId: id, projectId })), {
    kind: "open-project",
    projectId,
    nodeId: id,
  });
  assert.deepEqual(canvasLinkAction(link({ status: "cross-project", projectId })), {
    kind: "open-project",
    projectId,
  });
  assert.deepEqual(canvasLinkAction(link({ status: "focused", nodeId: null })), {
    kind: "notice",
    hintKey: "assistant.reply.canvasLink.missing",
  });
  assert.deepEqual(canvasLinkAction(link({ status: "ambiguous", candidates: [] })), {
    kind: "notice",
    hintKey: "assistant.reply.canvasLink.ambiguous",
  });
  for (const status of ["missing", "external"] as const) {
    assert.deepEqual(canvasLinkAction(link({ status })), {
      kind: "notice",
      hintKey: "assistant.reply.canvasLink.missing",
    });
  }
});

test("duplicate and hidden candidates stay distinguishable", () => {
  const candidates = [
    { nodeId: "a", kind: "text", title: "Same title" },
    { nodeId: "b", kind: "text", title: "Same title", hidden: true },
    { nodeId: "c", kind: "text", title: "Unique" },
  ] as ChatCanvasLinkCandidate[];
  assert.deepEqual(
    candidates.map((candidate, index) => canvasLabel(candidate, index, candidates, "hidden")),
    ["Same title · #1", "Same title · #2 · hidden", "Unique"],
  );
});
