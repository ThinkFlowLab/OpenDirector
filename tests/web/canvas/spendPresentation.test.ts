import assert from "node:assert/strict";
import test from "node:test";
import type { PriceLine, SpendQuote } from "../../../apps/web/src/contracts/generated.ts";
import { generationOutput, money, pendingGenerationReviews, uniformOutputPrice, usageDetails } from "../../../apps/web/src/features/canvas/spendPresentation.ts";
import { translate } from "../../../apps/web/src/i18n/messages.ts";

test("workshop segments open their own pending cost decision even with another request first", () => {
  const reviews = pendingGenerationReviews([
    {id: "other", specId: "earlier", status: "pending"},
    {id: "cancelled", specId: "clip", status: "cancelled"},
    {id: "current", specId: "clip", status: "pending"},
    {id: "done", specId: "finished", status: "accepted"},
    {id: "tool", status: "pending"},
  ]);
  assert.equal(reviews.get("clip"), "current");
  assert.equal(reviews.get("earlier"), "other");
  assert.equal(reviews.size, 2);
  assert.equal(pendingGenerationReviews().size, 0);
});

test("transcription has a readable name on quotes and cost history", () => {
  assert.equal(translate("zh-CN", "spend.operation.audio.transcribe"), "语音转录");
  assert.equal(translate("en-US", "spend.operation.audio.transcribe"), "Speech transcription");
});

test("history shows provider characters once, independently of the billed quantity", () => {
  const [line] = quote(["speech"], 1).lines;
  const price = {unit: "input_character", currency: "USD", rate: "0.01"} as const;
  const providerUsage = {unit: price.unit, quantity: "7"};
  const old = {line: {...line, price}, usage: "7", usageSource: "provider" as const};
  const reported = "Provider reported 7 input characters";
  assert.deepEqual(usageDetails(old, "en-US"), [reported]);
  assert.deepEqual(usageDetails({...old, providerUsage}, "en-US"), [reported]);
  assert.deepEqual(usageDetails({...old, usage: "1"}, "en-US"), ["Provider reported 1 input character"]);
  const unpriced = {line, usage: null, usageSource: null, providerUsage};
  assert.deepEqual(usageDetails(unpriced, "zh-CN"), ["服务报告 7 个输入字符"]);
  const perRequest = {line: {...line, price: {...price, unit: "request" as const}}, usage: "1",
    usageSource: "execution" as const, providerUsage};
  assert.deepEqual(usageDetails(perRequest, "en-US"), ["Confirmed request units 1 request", reported]);
});

function quote(operations: string[], count: number, candidates?: number): SpendQuote {
  const lines: PriceLine[] = operations.map(operation => ({
    operation, modelConfigId: "model", modelId: "model", source: "unknown",
    sourceVersion: null, price: null, quantity: null, amount: null,
  }));
  return {inputFingerprint: "0".repeat(64), count, candidates, lines};
}

test("the requested output determines the action even when reference music uses two calls", () => {
  assert.equal(generationOutput(quote(["image"], 3)), "image");
  assert.equal(generationOutput(quote(["score", "music"], 1)), "music");
  assert.equal(generationOutput(quote(["video", "video"], 1, 2)), "video");
  assert.equal(generationOutput(quote(["image", "video"], 1, 2)), "tasks");
  assert.equal(generationOutput(quote(["image"], 1, 2)), "tasks");
});

test("monetary labels preserve exact decimal rates and the project currency in both locales", () => {
  assert.equal(money("1.2", "USD", "zh-CN"), "1.20 美元");
  assert.equal(money("2.4", "CNY", "zh-CN"), "2.40 人民币");
  assert.match(money("0.000000000000000000000001", "USD", "en-US"), /^USD\s0\.000000000000000000000001$/);
  assert.match(money("999999999999.999999999999", "CNY", "en-US"), /^CNY\s999,999,999,999\.999999999999$/);
});

test("the unit-price shortcut preserves upper bounds and multi-call price details", () => {
  const original = quote(["image"], 3);
  const line: PriceLine = {...original.lines[0], amount: "0.40", price: {currency: "USD", rate: "0.40", unit: "request"}};
  assert.deepEqual(uniformOutputPrice({...original, lines: [line]}), {amount: "0.40", currency: "USD", model: "model"});
  assert.equal(uniformOutputPrice({...original, lines: [{...line, quantityBasis: "maximum"}]}), undefined);
  assert.equal(uniformOutputPrice({...original, lines: [line, line]}), undefined);
});
