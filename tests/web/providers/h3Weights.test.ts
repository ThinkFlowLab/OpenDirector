import assert from "node:assert/strict";
import test from "node:test";
import {
  applyPrefill,
  choosePartition,
  fastH3Weights,
  h3WeightsDraft,
  h3WeightsFromDraft,
  partitionTasks,
  profileDraft,
  weightsForProfile,
  weightsLabel,
} from "../../../apps/web/src/backend/h3Weights.ts";
import { ApiError } from "../../../apps/web/src/backend/api.ts";
import { readH3WeightPreset, rejectedEntryCodes } from "../../../apps/web/src/backend/models.ts";
import { modelLabel } from "../../../apps/web/src/backend/rules.ts";
import { setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";

const pika = {
  partition: "ref2va" as const,
  lora: [{ name: "pika-4step", path: "/models/pika_h3_flex_turbo_4step_ref2va.safetensors", scale: 1 }],
  numInferenceSteps: 4,
  flowShift: 12,
  audioFlowShift: 3,
};

test("an empty draft declares no weights and a saved declaration round-trips", () => {
  assert.equal(h3WeightsFromDraft(h3WeightsDraft(null)), null);
  assert.deepEqual(h3WeightsFromDraft(h3WeightsDraft(pika)), pika);
  const merged = { ...h3WeightsDraft(pika), merged: true, tasks: ["ref2va" as const], sampler: "euler" as const };
  assert.deepEqual(h3WeightsFromDraft(merged), { ...pika, tasks: ["ref2va"], delivery: "server_merged", sampler: "euler" });
});

test("fixed six-step services keep their task and shifts without adding a request adapter", () => {
  for (const [partition, task] of [["fl2va", "t2va"], ["ref2va", "ref2va"]] as const) {
    const saved = { partition, tasks: [task], numInferenceSteps: 6, flowShift: 12, audioFlowShift: 3 };
    const draft = h3WeightsDraft(saved);
    assert.deepEqual(draft.lora, []);
    assert.equal(draft.sampler, "");
    assert.deepEqual(h3WeightsFromDraft(draft), saved);
  }
});

test("invalid numbers and half-filled adapters are reported, not saved", () => {
  setActiveLocale("en-US");
  for (const patch of [{ steps: "4.5" }, { steps: "0" }, { steps: "1001" }, { flowShift: "-6" }, { flowShift: "500" },
    { audioFlowShift: "x" }]) {
    assert.throws(() => h3WeightsFromDraft({ ...h3WeightsDraft(pika), ...patch }),
      /Steps must be a whole number from 1 to 1000; shifts must be above 0 and at most 100/);
  }
  assert.equal(h3WeightsFromDraft({ ...h3WeightsDraft(pika), flowShift: "100" })?.flowShift, 100);
  setActiveLocale("zh-CN");
  assert.throws(() => h3WeightsFromDraft({ ...h3WeightsDraft(pika), flowShift: "500" }), /流偏移须大于 0 且不超过 100/);
  setActiveLocale("en-US");
  assert.throws(() => h3WeightsFromDraft({ ...h3WeightsDraft(null), lora: [{ name: "", path: "/m/a.safetensors", scale: "1" }] }),
    /needs both a name and a server file path/);
  assert.throws(() => h3WeightsFromDraft({ ...h3WeightsDraft(pika), lora: [{ ...h3WeightsDraft(pika).lora[0], scale: "11" }] }),
    /scales 0–10/);
});

test("adapter names and paths the declaration would refuse for their length are reported, not sent", () => {
  setActiveLocale("en-US");
  const adapter = h3WeightsDraft(pika).lora[0];
  const draft = (changes: Partial<typeof adapter>) => ({ ...h3WeightsDraft(pika), lora: [{ ...adapter, ...changes }] });
  assert.throws(() => h3WeightsFromDraft(draft({ name: "n".repeat(201) })), /name can have at most 200 characters and its file path at most 4096/);
  assert.throws(() => h3WeightsFromDraft(draft({ path: `/${"p".repeat(4096)}` })), /at most 4096/);
  assert.equal(h3WeightsFromDraft(draft({ name: ` ${"n".repeat(200)} ` }))?.lora?.[0].name, "n".repeat(200));
  assert.equal(h3WeightsFromDraft(draft({ name: "镜".repeat(200), path: `/${"🎬".repeat(4095)}` }))?.lora?.[0].name.length, 200);
  setActiveLocale("zh-CN");
  assert.throws(() => h3WeightsFromDraft(draft({ name: "n".repeat(201) })), /LoRA 名称最多 200 个字符，文件路径最多 4096 个字符/);
  setActiveLocale("en-US");
});

test("a FastH3 connection keeps only the declared adapter", () => {
  assert.deepEqual(fastH3Weights(pika), { lora: pika.lora });
  assert.equal(fastH3Weights({ partition: "ref2va", numInferenceSteps: 4 }), null);
  assert.equal(fastH3Weights(null), null);
});

test("a preset prefill keeps the adapters and the delivery the user chose", () => {
  const draft = { ...h3WeightsDraft({ lora: pika.lora }), merged: true };
  const filled = applyPrefill(draft, { partition: "ref2va", numInferenceSteps: 4, flowShift: 12, audioFlowShift: 3 });
  assert.deepEqual(h3WeightsFromDraft(filled), { ...pika, delivery: "server_merged" });
});

test("the editor keeps only what the connection's profile can carry", () => {
  assert.deepEqual(weightsForProfile("vllm-omni-h3", pika), pika);
  assert.deepEqual(weightsForProfile("fasth3-omni", pika), { lora: pika.lora });
  assert.equal(weightsForProfile("fasth3-omni", { partition: "ref2va", numInferenceSteps: 4 }), null);
  assert.equal(weightsForProfile("standard-video", pika), null);
  assert.equal(weightsForProfile("vllm-omni-h3", null), null);
});

test("entering FastH3 retains the current LoRA edits and drops invalid hidden fields", () => {
  const current = h3WeightsDraft(pika);
  current.steps = "0";
  current.lora[0]!.path = "new.safetensors";
  assert.throws(() => h3WeightsFromDraft(current));
  const fast = profileDraft("fasth3-omni", current);
  assert.deepEqual(h3WeightsFromDraft(fast), { lora: [{ ...pika.lora[0], path: "new.safetensors" }] });
  assert.deepEqual(profileDraft("fasth3-omni", h3WeightsDraft(null)), h3WeightsDraft(null));
  assert.deepEqual(profileDraft("standard-video", current), h3WeightsDraft(null));
  assert.equal(profileDraft("vllm-omni-h3", current), current);
});

test("visible LoRA errors survive a profile switch until the edited row is valid", () => {
  const current = h3WeightsDraft({ numInferenceSteps: 6 });
  current.steps = "4.5";
  current.lora.push({ name: "style", path: "style.safetensors", scale: "-1" });
  const fast = profileDraft("fasth3-omni", current);
  assert.equal(fast.steps, "");
  assert.deepEqual(fast.lora, current.lora);
  assert.throws(() => h3WeightsFromDraft(fast));
  assert.deepEqual(h3WeightsFromDraft({ ...fast, lora: [{ ...fast.lora[0]!, scale: "2" }] }),
    { lora: [{ name: "style", path: "style.safetensors", scale: 2 }] });
});

test("each partition offers only the tasks it serves", () => {
  assert.deepEqual(partitionTasks(""), ["t2va", "fl2va", "ref2va"]);
  assert.deepEqual(partitionTasks("combined"), ["t2va", "fl2va", "ref2va"]);
  assert.deepEqual(partitionTasks("fl2va"), ["t2va", "fl2va"]);
  assert.deepEqual(partitionTasks("ref2va"), ["ref2va"]);
});

test("a prefill that sets a partition keeps the ticked tasks it serves and clears the others", () => {
  const draft = h3WeightsDraft({ partition: "fl2va", tasks: ["t2va"], lora: pika.lora });
  const filled = h3WeightsFromDraft(applyPrefill(draft, { partition: "ref2va", numInferenceSteps: 4 }));
  assert.deepEqual(filled, { partition: "ref2va", lora: pika.lora, numInferenceSteps: 4 });
  const same = h3WeightsFromDraft(applyPrefill(draft, { partition: "fl2va", numInferenceSteps: 4, flowShift: 6 }));
  assert.deepEqual(same, { partition: "fl2va", tasks: ["t2va"], lora: pika.lora, numInferenceSteps: 4, flowShift: 6 });
  const combined = h3WeightsDraft({ partition: "combined", tasks: ["t2va", "ref2va"], lora: pika.lora });
  assert.deepEqual(h3WeightsFromDraft(applyPrefill(combined, { partition: "fl2va" }))?.tasks, ["t2va"]);
  assert.deepEqual(h3WeightsFromDraft(applyPrefill(combined, { partition: "ref2va" }))?.tasks, ["ref2va"]);
  const kept = h3WeightsFromDraft(applyPrefill(draft, { numInferenceSteps: 4 }));
  assert.deepEqual(kept?.tasks, ["t2va"]);
  const listed = h3WeightsFromDraft(applyPrefill(draft, { partition: "fl2va", tasks: ["t2va", "fl2va"] }));
  assert.deepEqual(listed?.tasks, ["t2va", "fl2va"]);
});

test("choosing a partition drops the ticked tasks it does not serve", () => {
  const ticked = { ...h3WeightsDraft({ lora: pika.lora }), tasks: ["t2va" as const] };
  assert.deepEqual(h3WeightsFromDraft(choosePartition(ticked, "ref2va")), { partition: "ref2va", lora: pika.lora });
  assert.deepEqual(h3WeightsFromDraft(choosePartition(ticked, "fl2va"))?.tasks, ["t2va"]);
  const all = { ...ticked, partition: "combined" as const, tasks: ["t2va" as const, "fl2va" as const, "ref2va" as const] };
  assert.deepEqual(choosePartition(all, "fl2va").tasks, ["t2va", "fl2va"]);
  assert.deepEqual(choosePartition(all, "").tasks, all.tasks);
});

test("tasks outside the declared partition are reported in both languages, not saved", () => {
  const outside = { ...h3WeightsDraft(pika), tasks: ["t2va" as const] };
  setActiveLocale("en-US");
  assert.throws(() => h3WeightsFromDraft(outside), /^Error: The declared H3 tasks are outside the selected partition\. Change the partition or the tasks\.$/);
  setActiveLocale("zh-CN");
  assert.throws(() => h3WeightsFromDraft(outside), /^Error: H3 权重声明的任务不属于所选分区，请调整分区或任务。$/);
  setActiveLocale("en-US");
  assert.throws(() => applyPrefill(outside, { partition: "fl2va" }), /outside the selected partition/);
});

test("a prefill never lists a task the resulting partition does not serve", () => {
  const ref2va = h3WeightsDraft({ partition: "ref2va", lora: pika.lora });
  assert.deepEqual(h3WeightsFromDraft(applyPrefill(ref2va, { numInferenceSteps: 4, tasks: ["t2va"] })),
    { partition: "ref2va", lora: pika.lora, numInferenceSteps: 4 });
  assert.deepEqual(h3WeightsFromDraft(applyPrefill(ref2va, { numInferenceSteps: 4, flowShift: 6, audioFlowShift: 3,
    tasks: ["t2va", "fl2va"] })), { partition: "ref2va", lora: pika.lora, numInferenceSteps: 4, flowShift: 6, audioFlowShift: 3 });
  const ticked = h3WeightsDraft({ partition: "ref2va", tasks: ["ref2va"], lora: pika.lora });
  assert.deepEqual(h3WeightsFromDraft(applyPrefill(ticked, { tasks: ["t2va", "fl2va"] }))?.tasks, undefined);
  assert.deepEqual(h3WeightsFromDraft(applyPrefill(ticked, { tasks: ["ref2va"] }))?.tasks, ["ref2va"]);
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


test("the preset read sends only the fields that choose the profile, never the API key", async () => {
  const original = globalThis.fetch;
  const sent: { url: string; body: unknown }[] = [];
  globalThis.fetch = async (url, options) => {
    sent.push({ url: String(url), body: JSON.parse(options!.body as string) });
    return Response.json({ profile: "vllm-omni-h3", preset: null, prefill: {}, warnings: [] });
  };
  const connection = {
    kind: "video" as const, url: "http://gpu-box:8000/v1", modelId: "MiniMaxAI/MiniMax-H3", apiKey: "secret-token",
    nextLabsToken: "next-token", connectionType: "self_hosted" as const, protocol: "vllm_omni" as const,
    authMode: "bearer" as const, proxyMode: "direct" as const, videoAdapter: "minimax_h3" as const,
    videoCapabilities: null, capabilityAutoCheck: false, videoWeights: pika,
  };
  try {
    await readH3WeightPreset(connection);
    assert.equal(sent.length, 1);
    assert.match(sent[0].url, /\/model-configs\/h3-weights$/);
    assert.deepEqual(sent[0].body, {
      kind: "video", url: "http://gpu-box:8000/v1", modelId: "MiniMaxAI/MiniMax-H3", videoAdapter: "minimax_h3",
      protocol: "vllm_omni", connectionType: "self_hosted", videoWeights: pika,
    });
  } finally {
    globalThis.fetch = original;
  }
});

test("a connection whose every entry is refused keeps each entry's own reason", () => {
  const rejected = [{ kind: "video", code: "h3_partition_conflict", message: "一个服务地址只能声明一个 H3 分区" }];
  assert.deepEqual(rejectedEntryCodes(new ApiError("none saved", 400, "connection_entries_rejected", { rejected })),
    { video: "h3_partition_conflict" });
  assert.deepEqual(rejectedEntryCodes(new ApiError("none saved", 400, "connection_entries_rejected")), {});
  assert.equal(rejectedEntryCodes(new ApiError("down", 502, "operation_rejected")), null);
  assert.equal(rejectedEntryCodes(new Error("offline")), null);
});

test("a scale entered without an adapter and non-decimal fields cannot silently change a declaration", () => {
  const draft = h3WeightsDraft({ numInferenceSteps: 6 });
  const row = (scale: string) => ({ ...draft, lora: [{ name: "", path: "", scale }] });
  assert.deepEqual(h3WeightsFromDraft(row("1")), { numInferenceSteps: 6 });
  for (const scale of ["0.65", "0", "bad"]) assert.throws(() => h3WeightsFromDraft(row(scale)));
  for (const patch of [{ steps: "0x6" }, { flowShift: "0b10" }, { audioFlowShift: "0o3" }])
    assert.throws(() => h3WeightsFromDraft({ ...draft, ...patch }));
  const style = { name: "ink", path: "/models/ink.safetensors" };
  assert.throws(() => h3WeightsFromDraft({ ...draft, lora: [{ ...style, scale: "0x1" }] }));
  assert.equal(h3WeightsFromDraft({ ...draft, lora: [{ ...style, scale: ".5" }] })?.lora?.[0].scale, 0.5);
  assert.equal(h3WeightsFromDraft({ ...draft, flowShift: "1e-7" })?.flowShift, 1e-7);
});
