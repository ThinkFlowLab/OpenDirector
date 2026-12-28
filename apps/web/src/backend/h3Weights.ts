import type { VideoWeights } from "../contracts/generated.ts";
import { tNow } from "../i18n/messages.ts";

export function weightsLabel(weights: VideoWeights | null | undefined) {
  if (!weights) return "";
  const name = weights.lora?.[0]?.name ?? tNow("models.weights.label.base");
  const steps = weights.numInferenceSteps;
  return steps ? `${name} · ${tNow("models.weights.label.steps", { count: steps })}` : name;
}
