import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { DirectorDurationResult } from "../../contracts/generated.ts";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";
import {
  parseLocalStageValue,
  sampleStagePreview,
  type StagePreviewSource,
  type LocalStageDocument,
  type StageShot,
} from "./stageDocument.ts";

import {
  assertStageStoryboard,
  normalizeStoryboardTime,
  stageStoryboardIssue,
  storyboardBlockEnd,
  STORYBOARD_TIME_TOLERANCE,
  type StageStoryboardIssue,
  type StageStoryboardSource,
} from "./stageStoryboardRules.ts";

export type StageStoryboardEdit =
  | { type: "reorder"; blockIds: string[] }
  | { type: "resize"; blockId: string; duration: number }
  | { type: "delete"; blockId: string };

export type StageCutEdit = StageStoryboardEdit
  | { type: "deleteCamera"; cameraId: string }
  | { type: "setDuration"; duration: number };

export type StageCutReceipt = Pick<LocalStageDocument, "shots" | "activeCameraId" | "cameraSource"> & {
  durationChange?: DirectorDurationResult;
};

export function packStageStoryboard(
  shots: readonly StageShot[],
  blockIds: readonly string[],
): StageShot[] {
  const stored = new Map(shots.map((shot) => [shot.id, shot]));
  let start = 0;
  return blockIds.flatMap((blockId) => {
    const shot = stored.get(blockId);
    if (!shot) return [];
    const placed = { ...shot, start };
    start = normalizeStoryboardTime(start + normalizeStoryboardTime(shot.duration));
    return [placed];
  });
}

export function sameStageStoryboard(
  left: readonly StageShot[],
  right: readonly StageShot[],
): boolean {
  return left.length === right.length && left.every((shot, index) => {
    const other = right[index];
    return shot.id === other.id && shot.cameraId === other.cameraId &&
      shot.start === other.start && shot.duration === other.duration;
  });
}

const DEFAULT_BLOCK_SECONDS = 2;

export {
  normalizeStoryboardTime, stageStoryboardIssue, stageStoryboardIssueMessageKey,
  assertStageStoryboard, STAGE_STORYBOARD_ISSUES,
} from "./stageStoryboardRules.ts";
export type { StageStoryboardIssue } from "./stageStoryboardRules.ts";

export interface StageStoryboardBlock {
  readonly id: string;
  readonly cameraId: string;
  readonly order: number;
  readonly start: number;
  readonly duration: number;
}

export interface StageStoryboardView {
  readonly blocks: readonly StageStoryboardBlock[];
  readonly end: number;
  readonly canAppend: boolean;
  readonly cannotAppendReason: StageStoryboardIssue | null;
}

function hasUsableTime(stage: StageStoryboardSource, start: number): boolean {
  const remaining = stage.duration - start;
  const span = normalizeStoryboardTime(remaining);
  if (remaining <= 0 || span <= 0) return false;
  const capped = Math.min(DEFAULT_BLOCK_SECONDS, span);
  if (capped - remaining <= STORYBOARD_TIME_TOLERANCE) return true;
  return normalizeStoryboardTime(capped - 0.001) > 0;
}

export function readStageStoryboard(
  stage: StageStoryboardSource,
): StageStoryboardView {
  const issue = stageStoryboardIssue(stage);
  const last = stage.shots.at(-1);
  const end = last ? storyboardBlockEnd(last) : 0;
  const cannotAppendReason =
    issue ?? (hasUsableTime(stage, end) ? null : "storyboard_exhausted");
  return {
    blocks: stage.shots.map((shot, order) => ({
      id: shot.id,
      cameraId: shot.cameraId,
      order,
      start: shot.start,
      duration: shot.duration,
    })),
    end,
    canAppend: cannotAppendReason === null,
    cannotAppendReason,
  };
}

export function mergeStageStoryboardBlock(
  stage: LocalStageDocument,
  block: StageShot,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  const shots = [...stage.shots, { ...block }];
  assertStageStoryboard({ ...stage, shots }, t);
  return parseLocalStageValue({ ...stage, shots }, t);
}


export function stageExportPlan(
  stage: LocalStageDocument,
  source: StagePreviewSource,
  t: Translate = defaultTranslate,
) {
  const frozen = parseLocalStageValue(stage, t);
  const storyboard = source.kind === "storyboard";
  if (storyboard) {
    if (!frozen.shots.length)
      throw new Error(t("editors.stage.error.exportStoryboardEmpty"));
    assertStageStoryboard(frozen, t);
  } else if (!frozen.cameras.some((camera) => camera.id === source.cameraId)) {
    throw new Error(t("editors.stage.error.cameraMissing"));
  }
  return {
    duration: storyboard ? readStageStoryboard(frozen).end : frozen.duration,
    sampleAt: (at: number) => sampleStagePreview(frozen, source, at, t),
  };
}
