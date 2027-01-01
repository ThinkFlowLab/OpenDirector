import type { VideoWeights } from "../contracts/generated.ts";
import { RULE_FACTS } from "../contracts/ruleFacts.generated.ts";
import { tNow } from "../i18n/messages.ts";
import type { MessageKey } from "../i18n/types.ts";

export type H3Task = "t2va" | "fl2va" | "ref2va";
export type H3Partition = NonNullable<VideoWeights["partition"]>;
export type H3Sampler = NonNullable<VideoWeights["sampler"]>;
export const H3_TASKS: readonly H3Task[] = ["t2va", "fl2va", "ref2va"];
export const H3_PARTITIONS: readonly H3Partition[] = ["fl2va", "ref2va", "combined"];
export const H3_SAMPLERS: readonly H3Sampler[] = ["euler", "res_multistep", "heun", "dpmpp_2m"];

export interface H3LoraDraft {
  name: string;
  path: string;
  scale: string;
}

export interface H3WeightsDraft {
  partition: H3Partition | "";
  tasks: H3Task[];
  merged: boolean;
  lora: H3LoraDraft[];
  steps: string;
  flowShift: string;
  audioFlowShift: string;
  sampler: H3Sampler | "";
}

export interface H3WeightPreset {
  profile: string;
  preset: string | null;
  prefill: Partial<VideoWeights>;
  warnings: string[];
}

const text = (value: number | null | undefined) => (value == null ? "" : String(value));

export function h3WeightsDraft(weights: VideoWeights | null | undefined): H3WeightsDraft {
  return {
    partition: weights?.partition ?? "",
    tasks: [...(weights?.tasks ?? [])],
    merged: weights?.delivery === "server_merged",
    lora: (weights?.lora ?? []).map((item) => ({ name: item.name, path: item.path, scale: text(item.scale ?? 1) })),
    steps: text(weights?.numInferenceSteps),
    flowShift: text(weights?.flowShift),
    audioFlowShift: text(weights?.audioFlowShift),
    sampler: weights?.sampler ?? "",
  };
}

export const partitionTasks = (partition: H3WeightsDraft["partition"]): readonly H3Task[] =>
  RULE_FACTS.h3PartitionTasks[partition];

export const choosePartition = (draft: H3WeightsDraft, partition: H3WeightsDraft["partition"]): H3WeightsDraft =>
  ({ ...draft, partition, tasks: draft.tasks.filter((task) => partitionTasks(partition).includes(task)) });

const numberError = () => new Error(tNow("errors.h3Weights.number", {
  steps: RULE_FACTS.h3WeightStepsMax, shift: RULE_FACTS.h3WeightShiftMax, scale: RULE_FACTS.h3LoraScaleMax }));

function decimal(value: string) {
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim())) throw numberError();
  return Number(value);
}

function number(value: string, integer = false) {
  if (!value.trim()) return undefined;
  const parsed = decimal(value);
  const maximum = integer ? RULE_FACTS.h3WeightStepsMax : RULE_FACTS.h3WeightShiftMax;
  if (!Number.isFinite(parsed) || parsed <= 0 || parsed > maximum || (integer && !Number.isInteger(parsed)))
    throw numberError();
  return parsed;
}

export function h3WeightsFromDraft(draft: H3WeightsDraft): VideoWeights | null {
  const lora = draft.lora
    .filter((item) => item.name.trim() || item.path.trim() || (item.scale.trim() && item.scale.trim() !== "1"))
    .map((item) => {
      const scale = item.scale.trim() ? decimal(item.scale) : 1;
      if (!item.name.trim() || !item.path.trim()) throw new Error(tNow("errors.h3Weights.adapter"));
      if ([...item.name.trim()].length > RULE_FACTS.h3LoraNameMax || [...item.path.trim()].length > RULE_FACTS.h3LoraPathMax)
        throw new Error(tNow("errors.h3Weights.adapterLength", { name: RULE_FACTS.h3LoraNameMax, path: RULE_FACTS.h3LoraPathMax }));
      if (!Number.isFinite(scale) || scale < 0 || scale > RULE_FACTS.h3LoraScaleMax) throw numberError();
      return { name: item.name.trim(), path: item.path.trim(), scale };
    });
  if (draft.tasks.some((task) => !partitionTasks(draft.partition).includes(task)))
    throw new Error(tNow("errors.h3Weights.taskPartition"));
  const numInferenceSteps = number(draft.steps, true);
  const flowShift = number(draft.flowShift);
  const audioFlowShift = number(draft.audioFlowShift);
  const weights: VideoWeights = {
    ...(draft.partition ? { partition: draft.partition } : {}),
    ...(draft.tasks.length ? { tasks: H3_TASKS.filter((task) => draft.tasks.includes(task)) } : {}),
    ...(draft.merged ? { delivery: "server_merged" as const } : {}),
    ...(lora.length ? { lora } : {}),
    ...(numInferenceSteps !== undefined ? { numInferenceSteps } : {}),
    ...(flowShift !== undefined ? { flowShift } : {}),
    ...(audioFlowShift !== undefined ? { audioFlowShift } : {}),
    ...(draft.sampler ? { sampler: draft.sampler } : {}),
  };
  return Object.keys(weights).length ? weights : null;
}

export const fastH3Weights = (weights: VideoWeights | null | undefined): VideoWeights | null =>
  weights?.lora?.length ? { lora: weights.lora } : null;

export const H3_PROFILES: ReadonlySet<string> = new Set(["vllm-omni-h3", "fasth3-omni"]);

export function weightsForProfile(profile: string, weights: VideoWeights | null | undefined): VideoWeights | null {
  if (!weights || !H3_PROFILES.has(profile)) return null;
  return profile === "fasth3-omni" ? fastH3Weights(weights) : weights;
}

export function profileDraft(profile: string, current: H3WeightsDraft): H3WeightsDraft {
  if (!H3_PROFILES.has(profile)) return h3WeightsDraft(null);
  return profile === "fasth3-omni" ? { ...h3WeightsDraft(null), lora: current.lora } : current;
}

export function applyPrefill(draft: H3WeightsDraft, prefill: Partial<VideoWeights>): H3WeightsDraft {
  const current = h3WeightsFromDraft(draft);
  const served = partitionTasks(prefill.partition ?? draft.partition);
  const tasks = (prefill.tasks ?? current?.tasks)?.filter((task) => served.includes(task));
  const filled = h3WeightsDraft({ ...current, ...prefill, tasks: tasks?.length ? tasks : undefined });
  return { ...filled, merged: draft.merged };
}

export function weightsLabel(weights: VideoWeights | null | undefined) {
  if (!weights) return "";
  const name = weights.lora?.[0]?.name ?? tNow("models.weights.label.base");
  const steps = weights.numInferenceSteps;
  return steps ? `${name} · ${tNow("models.weights.label.steps", { count: steps })}` : name;
}

export const presetKey = (preset: string) => `models.weights.preset.${preset}` as MessageKey;
export const warningKey = (code: string) => `models.weights.warning.${code}` as MessageKey;
