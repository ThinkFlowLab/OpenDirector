import assert from "node:assert/strict";
import test from "node:test";
import { weightsLabel } from "../../../apps/web/src/backend/h3Weights.ts";
import { ApiError } from "../../../apps/web/src/backend/api.ts";
import { rejectedEntryCodes } from "../../../apps/web/src/backend/models.ts";
import { modelLabel } from "../../../apps/web/src/backend/rules.ts";
import { setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";

const pika = {
  partition: "ref2va" as const,
  lora: [{ name: "pika-4step", path: "/models/pika_h3_flex_turbo_4step_ref2va.safetensors", scale: 1 }],
  numInferenceSteps: 4,
  flowShift: 12,
  audioFlowShift: 3,
};

test("a connection whose every entry is refused keeps each entry's own reason", () => {
  const rejected = [{ kind: "video", code: "h3_partition_conflict", message: "一个服务地址只能声明一个 H3 分区" }];
  assert.deepEqual(rejectedEntryCodes(new ApiError("none saved", 400, "connection_entries_rejected", { rejected })),
    { video: "h3_partition_conflict" });
  assert.deepEqual(rejectedEntryCodes(new ApiError("none saved", 400, "connection_entries_rejected")), {});
  assert.equal(rejectedEntryCodes(new ApiError("down", 502, "operation_rejected")), null);
  assert.equal(rejectedEntryCodes(new Error("offline")), null);
});

test("model labels name the adapter and its steps in both languages", () => {
  setActiveLocale("en-US");
  assert.equal(modelLabel({ modelId: "MiniMaxAI/MiniMax-H3", videoWeights: pika }), "MiniMax-H3 · pika-4step · 4 steps");
  const lite = { modelId: "minimax-h3-lite", connectionType: "self_hosted" as const, videoWeights: pika };
  assert.equal(modelLabel(lite), "MiniMax H3 Lite · pika-4step · 4 steps");
  assert.equal(modelLabel({ modelId: lite.modelId }), "MiniMax H3 Lite");
  assert.equal(weightsLabel({ partition: "fl2va" }), "Server weights");
  assert.equal(modelLabel({ modelId: "MiniMaxAI/MiniMax-H3" }), "MiniMax-H3");
  setActiveLocale("zh-CN");
  assert.equal(modelLabel({ modelId: "MiniMaxAI/MiniMax-H3", videoWeights: pika }), "MiniMax-H3 · pika-4step · 4 步");
  assert.equal(modelLabel(lite), "MiniMax H3 轻量版 · pika-4step · 4 步");
  assert.equal(weightsLabel({ numInferenceSteps: 6 }), "服务端权重 · 6 步");
});
