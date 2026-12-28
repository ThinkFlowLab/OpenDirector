import assert from "node:assert/strict";
import test from "node:test";
import { getActiveLocale, setActiveLocale } from "../src/i18n/messages.ts";
import { assistantFailureText } from "../src/canvas/assistantFailure.ts";
import { defaultTranslate as tNow } from "../src/canvas/assistantTranslate.ts";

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

test("model capacity failures remain actionable after switching languages", () => {
  const message = { error: "stored diagnostic: exitCode=-15", errorCode: "agent_cli_model_busy" };
  assert.equal(inLocale("zh-CN", () => assistantFailureText(message)),
    "所选模型当前繁忙，请换用其他模型或稍后重试。");
  assert.equal(inLocale("en-US", () => assistantFailureText(message)),
    "The selected model is busy. Choose another model or try again later.");
});

test("an unexplained exit does not diagnose login, quota, or model capacity", () => {
  for (const locale of ["zh-CN", "en-US"] as const) {
    const shown = inLocale(locale, () => assistantFailureText({ errorCode: "agent_cli_exit" }));
    assert.doesNotMatch(shown, /登录|额度|繁忙|sign.in|quota|busy/i);
    assert.match(shown, /原因未确定|cause is unknown/);
  }
});
