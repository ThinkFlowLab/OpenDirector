import assert from "node:assert/strict";
import test from "node:test";
import { getActiveLocale, setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";
import { assistantFailureText, codexFailure, codexSetupHint } from "../../../apps/web/src/features/assistant/assistantFailure.ts";
import { defaultTranslate as tNow } from "../../../apps/web/src/features/assistant/assistantTranslate.ts";

const original = getActiveLocale();

function inLocale<T>(locale: typeof original, run: () => T): T {
  setActiveLocale(locale);
  try { return run(); } finally { setActiveLocale(original); }
}

test("translates a stored failure code in the language shown now", () => {
  const message = { error: "Claude Code 登录已过期…", errorCode: "agent_cli_login" };
  const chinese = inLocale("zh-CN", () => assistantFailureText(message, tNow));
  const english = inLocale("en-US", () => assistantFailureText(message, tNow));
  assert.equal(chinese, inLocale("zh-CN", () => tNow("assistant.failure.login")));
  assert.equal(english, inLocale("en-US", () => tNow("assistant.failure.login")));
  assert.notEqual(chinese, english);
});

test("keeps the stored reason for a code the interface does not translate", () => {
  assert.equal(assistantFailureText({ error: "Agent 执行失败，请检查后端日志。", errorCode: "operation_rejected" }, tNow),
    "Agent 执行失败，请检查后端日志。");
});

test("a turn without a stored failure has nothing to say", () => {
  assert.equal(assistantFailureText({}, tNow), "");
});

test("Codex recovery uses the failed turn's runtime and code, never the raw diagnostic", () => {
  const cases = [
    ["agent_cli_login", /codex login/, /codex login/],
    ["agent_cli_configuration", /config\.toml/, /config\.toml/],
    ["agent_cli_model", /所选模型/, /selected model/],
    ["agent_cli_turn_failed", /本轮轨迹/, /trace/],
  ] as const;
  for (const [errorCode, zh, en] of cases) {
    const message = { runtime: "codex", errorCode, error: "private diagnostic" } as const;
    const chinese = inLocale("zh-CN", () => assistantFailureText(message, tNow));
    const english = inLocale("en-US", () => assistantFailureText(message, tNow));
    assert.match(chinese, zh);
    assert.match(english, en);
    assert.doesNotMatch(chinese + english, /private diagnostic/);
    if (errorCode === "agent_cli_turn_failed") assert.doesNotMatch(chinese + english, /登录|sign in|login/i);
    assert.equal(codexFailure({ ...message, runtime: "claude" }), undefined);
  }
  assert.equal(codexFailure({ runtime: "codex", errorCode: "agent_cli_cleanup_failed" }), undefined);
  assert.equal(codexFailure({ runtime: "codex", errorCode: "operation_rejected",
    error: "codex 运行失败，请检查登录、模型或原生轨迹。" }), "assistant.codex.failed");
  assert.equal(codexFailure({ runtime: "codex", errorCode: "operation_rejected",
    error: "Unrelated error" }), undefined);
  assert.equal(codexSetupHint("ready"), undefined);
  assert.equal(codexSetupHint("checking"), undefined);
  assert.equal(codexSetupHint("needs_configuration"), "assistant.codex.configuration");
  assert.equal(codexSetupHint("unknown"), "assistant.codex.unknown");
});
