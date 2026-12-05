import test from "node:test";
import assert from "node:assert/strict";
import type { ChatMessage } from "../src/backend/chat.ts";
import { assistantReplyFailure, isAuthenticationFailure } from "../src/canvas/assistantReplyFailure.ts";
import { setActiveLocale } from "../src/i18n/messages.ts";
import { defaultTranslate } from "../src/canvas/assistantTranslate.ts";

function message(overrides: Partial<ChatMessage>): ChatMessage {
  return {
    id: "reply",
    role: "assistant",
    text: "",
    status: "interrupted",
    ...overrides,
  };
}

test("authentication failure shows a bilingual reason instead of the empty placeholder", () => {
  const failed = message({ status: "failed", errorCode: "authentication_failed", error: "server text" });
  setActiveLocale("en-US");
  assert.equal(
    assistantReplyFailure(failed, defaultTranslate),
    "Claude Code is not signed in. Run claude auth login in a terminal, then try again.",
  );
  assert.equal(isAuthenticationFailure(failed), true);
  setActiveLocale("zh-CN");
  assert.equal(
    assistantReplyFailure(failed, defaultTranslate),
    "助手未登录：请在终端执行 claude auth login 后重试。",
  );
});

test("an empty completed reply still uses the empty placeholder", () => {
  setActiveLocale("en-US");
  assert.equal(assistantReplyFailure(message({ status: "complete" }), defaultTranslate), null);
  assert.equal(isAuthenticationFailure(message({ status: "interrupted" })), false);
});
