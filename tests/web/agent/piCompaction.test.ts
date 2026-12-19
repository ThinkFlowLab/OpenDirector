import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error -- plain JS extension loaded by Pi's jiti loader
import piCompactionExtension, { buildSummaryPrompt } from "../../../packages/core/src/opendirector/agent/pi_compaction.js";

type CompactionHandler = (event: any, ctx: any) => Promise<any>;

function captureHandler(): CompactionHandler {
  let handler: CompactionHandler | undefined;
  const register = piCompactionExtension as (pi: { on: (name: string, callback: CompactionHandler) => void }) => void;
  register({
    on(name, callback) {
      if (name === "session_before_compact") handler = callback;
    },
  });
  assert.equal(typeof handler, "function");
  return handler!;
}

function preparation(overrides = {}) {
  return {
    firstKeptEntryId: "entry-42",
    tokensBefore: 120000,
    isSplitTurn: false,
    previousSummary: "Previous checkpoint with old details.",
    messagesToSummarize: [
      { role: "user", content: [{ type: "text", text: "Create the opening scene" }] },
      {
        role: "assistant",
        content: [
          { type: "text", text: "Editing the script." },
          { type: "toolCall", name: "edit", arguments: { path: "/project/script.md" } },
        ],
      },
      {
        role: "toolResult",
        content: [{ type: "text", text: "updated" }],
      },
      {
        role: "assistant",
        content: [
          { type: "toolCall", name: "read", arguments: { path: "/project/notes.md" } },
          { type: "toolCall", name: "write", arguments: { path: "/project/script.md" } },
        ],
      },
    ],
    turnPrefixMessages: [],
    fileOps: {
      read: new Set(["/project/notes.md", "/project/script.md"]),
      edited: new Set(["/project/script.md"]),
      written: new Set(),
    },
    settings: { enabled: true, reserveTokens: 16384, keepRecentTokens: 20000 },
    ...overrides,
  };
}

function captureContext(response: any): { calls: any[]; ctx: any } {
  const calls: any[] = [];
  return {
    calls,
    ctx: {
      model: { id: "model-1", maxTokens: 32000 },
      modelRegistry: {
        async complete(model: any, context: any, options: any) {
          calls.push({ model, context, options });
          return response;
        },
      },
    },
  };
}

test("rewrites a bounded fresh summary and preserves file operations", async () => {
  const { calls, ctx } = captureContext({
    stopReason: "stop",
    content: [{ type: "text", text: "## Goal\nFinish the video." }],
    usage: { input: 100, output: 20 },
  });
  const handler = captureHandler();
  const result = await handler({
    preparation: preparation(),
    customInstructions: "Keep shot numbering",
    signal: new AbortController().signal,
  }, ctx);
  assert.equal(calls.length, 1);
  const [{ model, context, options }] = calls;
  assert.equal(model.id, "model-1");
  assert.equal(options.maxTokens, 4096);
  assert.equal(options.reasoning, "off");
  assert.equal(options.cacheRetention, "none");
  const prompt = context.messages[0].content[0].text;
  assert.match(prompt, /Previous checkpoint with old details/);
  assert.match(prompt, /Create the opening scene/);
  assert.match(prompt, /Rewrite and compress/);
  assert.match(prompt, /Do NOT preserve every detail/);
  assert.doesNotMatch(prompt, /PRESERVE all existing information/);
  assert.match(prompt, /Keep shot numbering/);
  assert.ok(result);
  assert.equal(result.compaction.firstKeptEntryId, "entry-42");
  assert.equal(result.compaction.tokensBefore, 120000);
  assert.deepEqual(result.compaction.usage, { input: 100, output: 20 });
  assert.deepEqual(result.compaction.details, {
    readFiles: ["/project/notes.md"],
    modifiedFiles: ["/project/script.md"],
  });
  assert.match(result.compaction.summary, /^## Goal\nFinish the video\./);
  assert.match(result.compaction.summary, /<read-files>\n\/project\/notes\.md\n<\/read-files>/);
  assert.match(result.compaction.summary, /<modified-files>\n\/project\/script\.md\n<\/modified-files>/);
});

test("explains a character budget derived from the output token limit", () => {
  assert.match(
    buildSummaryPrompt(preparation()),
    /under roughly 2048 tokens and at most 3072 characters/,
  );
});

test("clips oversized summaries and file lists to the derived character budget", async () => {
  const { ctx } = captureContext({
    stopReason: "stop",
    content: [{ type: "text", text: "旧".repeat(10000) }],
  });
  const withoutFiles = preparation({
    fileOps: { read: new Set(), edited: new Set(), written: new Set() },
  });
  const result = await captureHandler()(
    { preparation: withoutFiles, signal: new AbortController().signal },
    ctx,
  );
  assert.ok(result);
  assert.ok(result.compaction.summary.length <= 3072);
  assert.match(result.compaction.summary, /more characters truncated/);

  const manyFiles = preparation({
    fileOps: {
      read: new Set(Array.from({ length: 400 }, (_, index) => `/project/${"very-long-folder/".repeat(8)}read-${index}.md`)),
      edited: new Set(),
      written: new Set(),
    },
  });
  const shortSummary = captureContext({
    stopReason: "stop",
    content: [{ type: "text", text: "## Goal\nKeep going." }],
  });
  const bounded = await captureHandler()(
    { preparation: manyFiles, signal: new AbortController().signal },
    shortSummary.ctx,
  );
  assert.ok(bounded);
  assert.ok(bounded.compaction.summary.length <= 3072);
  assert.equal(bounded.compaction.details.readFiles.length, 400);
});

test("falls back to Pi compaction for missing model, errors, truncation, or empty text", async () => {
  const handler = captureHandler();
  const event = { preparation: preparation(), signal: new AbortController().signal };
  assert.equal(await handler(event, { model: null, modelRegistry: { complete() {} } }), undefined);
  for (const response of [
    undefined,
    { stopReason: "error", content: [{ type: "text", text: "partial" }] },
    { stopReason: "length", content: [{ type: "text", text: "truncated" }] },
    { stopReason: "aborted", content: [{ type: "text", text: "aborted" }] },
    { stopReason: "stop", content: [{ type: "text", text: "   " }] },
  ]) {
    const { ctx } = captureContext(response);
    assert.equal(await handler(event, ctx), undefined);
  }
  const throwing = {
    model: { id: "model-1", maxTokens: 4096 },
    modelRegistry: { async complete() { throw new Error("upstream failed"); } },
  };
  assert.equal(await handler(event, throwing), undefined);
});

test("uses the smaller model output limit when below the cap", async () => {
  const { calls, ctx } = captureContext({
    stopReason: "stop",
    content: [{ type: "text", text: "summary" }],
  });
  ctx.model = { id: "small", maxTokens: 512 };
  await captureHandler()({ preparation: preparation(), signal: new AbortController().signal }, ctx);
  assert.equal(calls[0].options.maxTokens, 512);
  assert.match(
    calls[0].context.messages[0].content[0].text,
    /under roughly 256 tokens and at most 384 characters/,
  );
});
