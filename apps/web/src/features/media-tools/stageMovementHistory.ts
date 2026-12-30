import type { StageStillItem } from "../providers/model.ts";
import type { CameraMoveClip } from "./stageCameraMoves.ts";
import { sameLocalStage, type LocalStageDocument } from "./stageDocument.ts";
import type { StageDraftController, StageDraftEffects, StageHistoryStep } from "./stageDraftController.ts";
import type { DirectorStageProps } from "./useStageHost.ts";

type MovementReceipt = Awaited<ReturnType<DirectorStageProps["onApplyCameraMove"]>>;
type MovementDelivery = { basis: LocalStageDocument; stills: StageStillItem[] } & (
  | { kind: "saved"; stage: LocalStageDocument; afterClose?: () => void }
  | { kind: "reviewed"; applied: MovementReceipt }
  | { kind: "converted"; applied: MovementReceipt; cameraId: string; clip: CameraMoveClip }
);
type MovementEffects = StageDraftEffects & {
  retainDraft: () => never;
  closeMovement: () => void;
  movementNotice: (notice: "saved" | "converted") => void;
};

export function createMovementHistory(
  draft: Pick<StageDraftController, "stage" | "commit" | "committed">,
) {
  const conversions: (Required<MovementReceipt> & { cameraId: string; clip: CameraMoveClip })[] = [];
  const accept = (delivery: MovementDelivery, effects: MovementEffects) => {
    const accepted = delivery.kind === "saved" ? delivery.stage : delivery.applied.stage;
    draft.committed.acknowledge(accepted, delivery.stills);
    if (delivery.kind === "converted" && delivery.applied.commandId) {
      conversions.push({
        ...delivery.applied, commandId: delivery.applied.commandId,
        cameraId: delivery.cameraId, clip: delivery.clip,
      });
      if (conversions.length > 20) conversions.shift();
    }
    if (!sameLocalStage(draft.stage, delivery.basis)) effects.retainDraft();
    draft.commit(accepted, effects, delivery.kind === "saved" ? undefined : { before: delivery.applied.before });
    effects.closeMovement();
    if (delivery.kind === "saved") delivery.afterClose?.();
    effects.movementNotice(delivery.kind === "converted" ? "converted" : "saved");
  };
  const replay = (
    step: StageHistoryStep,
    apply: DirectorStageProps["onApplyCameraMove"],
    stills: StageStillItem[],
    retainDraft: () => never,
  ) => {
    const { direction, from, to } = step;
    const before = direction === "undo" ? to : from;
    const after = direction === "undo" ? from : to;
    const conversion = conversions.find(entry =>
      sameLocalStage(entry.before, before) && sameLocalStage(entry.stage, after));
    if (!conversion) return;
    return apply({
      stage: from, cameraId: conversion.cameraId, clip: conversion.clip,
      applyStartingComposition: false, history: { direction, commandId: conversion.commandId },
    }).then(receipt => {
      draft.committed.acknowledge(receipt.stage, stills);
      if (!step.accept(receipt)) retainDraft();
    });
  };
  return { accept, replay };
}
