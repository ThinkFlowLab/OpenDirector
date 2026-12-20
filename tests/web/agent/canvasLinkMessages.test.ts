import assert from "node:assert/strict";
import test from "node:test";
import { translate } from "../../../apps/web/src/i18n/messages.ts";
import { zhCN } from "../../../apps/web/src/i18n/messages/zh-CN/index.ts";
import { enUS } from "../../../apps/web/src/i18n/messages/en-US/index.ts";
import { arEG } from "../../../apps/web/src/i18n/messages/ar-EG/index.ts";

const keys = [
  "assistant.reply.canvasLink.materialize",
  "assistant.reply.canvasLink.ambiguous",
  "assistant.reply.canvasLink.missing",
  "assistant.reply.canvasLink.unavailable",
  "assistant.reply.canvasLink.crossProject",
  "assistant.reply.canvasLink.hiddenHint",
  "assistant.reply.canvasLink.reveal",
  "assistant.reply.canvasLink.showOnCanvas",
  "assistant.reply.canvasLink.actions",
  "assistant.reply.canvasLink.openProject",
  "assistant.reply.canvasLink.hiddenCandidate",
] as const;

test("canvas link messages exist in all catalogs", () => {
  for (const key of keys) {
    assert.ok(key in zhCN, `missing zh-CN key ${key}`);
    assert.ok(key in enUS, `missing en-US key ${key}`);
    assert.ok(key in arEG, `missing ar-EG key ${key}`);
  }
});

test("canvas link messages resolve in all locales without leaking another language", () => {
  for (const key of keys) {
    const zh = translate("zh-CN", key);
    const en = translate("en-US", key);
    const ar = translate("ar-EG", key);
    assert.ok(zh.length > 0 && en.length > 0 && ar.length > 0);
    assert.match(zh, /[㐀-鿿]/, `${key} should be Chinese`);
    assert.doesNotMatch(en, /[㐀-鿿]/, `${key} must not contain Chinese`);
    assert.match(ar, /[؀-ۿ]/, `${key} should be Arabic`);
    assert.doesNotMatch(ar, /[㐀-鿿]/, `${key} must not contain Chinese`);
    assert.notEqual(zh, en);
    assert.notEqual(ar, en);
  }
});

test("canvas link outcome copy states the condition without promising an action", () => {
  assert.equal(translate("en-US", "assistant.reply.canvasLink.materialize"),
    "This item is not on the canvas yet.");
  assert.equal(translate("zh-CN", "assistant.reply.canvasLink.materialize"),
    "该对象尚未放置在画布中。");
  assert.equal(translate("ar-EG", "assistant.reply.canvasLink.materialize"),
    "هذا العنصر ليس على اللوحة بعد.");
  assert.doesNotMatch(translate("en-US", "assistant.reply.canvasLink.ambiguous"), /choose/i);
  assert.doesNotMatch(translate("zh-CN", "assistant.reply.canvasLink.ambiguous"), /请选择/);
  assert.doesNotMatch(translate("ar-EG", "assistant.reply.canvasLink.ambiguous"), /اختر/);
});
