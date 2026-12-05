/**
 * The continuous Director Stage Storyboard: a read model and one explicit validator.
 *
 * The append rule lives in the backend application service. The UI sends
 * `director.storyboard.append` and merges the block the server acknowledged; nothing here
 * builds a block to persist. This module only projects what a stage already stores, for
 * presentation and for prechecks the backend validates again.
 *
 * Every time is judged after millisecond normalization with the rule the Python service
 * uses, so both sides reach the same verdict on the same input. The stored parser
 * (`parseLocalStageValue`) deliberately stays lenient: a stage saved before the continuity
 * rule still loads, and only a frontend write boundary calls {@link assertStageStoryboard}.
 */
import type { Translate } from "../i18n/I18nProvider.tsx";
import type { DirectorDurationResult } from "../contracts/generated.ts";
import { defaultTranslate } from "./assistantTranslate.ts";
import {
  parseLocalStageValue,
  sampleStagePreview,
  sampleStageCameraUp,
  stageStoryboardBlockAt,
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

/**
 * The Storyboard laid out in a given order: its blocks in the order their ids are
 * listed, the first from zero and each later one where the one before it ends. A
 * block keeps everything it is handed but its start, its camera and its length.
 *
 * A drag to another place reads it for the line that says where the block would
 * start from, the track for the order it shows once the block is let go, and the
 * parent for where the playhead then goes: all three come from here, so none can
 * stand for a start the others do not. The server computes the times it stores
 * its own way when it accepts the command.
 */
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

/** Mirrors the backend default. Only the precheck reads it; the server computes the block. */
const DEFAULT_BLOCK_SECONDS = 2;

export {
  normalizeStoryboardTime, stageStoryboardIssue, stageStoryboardIssueMessageKey,
  assertStageStoryboard, STAGE_STORYBOARD_ISSUES,
} from "./stageStoryboardRules.ts";
export type { StageStoryboardIssue } from "./stageStoryboardRules.ts";

export interface StageStoryboardBlock {
  readonly id: string;
  readonly cameraId: string;
  /** Position in the stored Storyboard, starting at zero. */
  readonly order: number;
  /** As stored, in seconds. */
  readonly start: number;
  /** As stored, in seconds. */
  readonly duration: number;
}

export interface StageStoryboardView {
  /** The stored blocks in stored order, reported as stored. */
  readonly blocks: readonly StageStoryboardBlock[];
  /** End of the last block in millisecond-normalized seconds; zero when there is none. */
  readonly end: number;
  readonly canAppend: boolean;
  /** Why no block can be appended; null when one can. */
  readonly cannotAppendReason: StageStoryboardIssue | null;
}

/**
 * Whether positive main-timeline time remains after `start` for another block.
 *
 * The remainder is normalized first because the block is stored in milliseconds. When
 * rounding it up would run past a main duration that itself has sub-millisecond precision,
 * a millisecond is given back; if nothing positive remains there is no usable time.
 */
function hasUsableTime(stage: StageStoryboardSource, start: number): boolean {
  const remaining = stage.duration - start;
  const span = normalizeStoryboardTime(remaining);
  if (remaining <= 0 || span <= 0) return false;
  const capped = Math.min(DEFAULT_BLOCK_SECONDS, span);
  if (capped - remaining <= STORYBOARD_TIME_TOLERANCE) return true;
  return normalizeStoryboardTime(capped - 0.001) > 0;
}

/**
 * The Storyboard of a stage for presentation and prechecks. Nothing is sorted, compacted,
 * repaired or normalized in what it reports: the blocks are the stored blocks.
 */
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

/**
 * Put a block the server already stored at the end of the latest draft.
 *
 * Nothing about the block is computed here: its identity, camera, start and duration
 * are the server's, read from its immutable command receipt. The draft is judged
 * as it is now, because the user may have kept editing while the command was in
 * flight. When the result would not be a continuous Storyboard, nothing is merged and
 * the error carries the localized reason.
 */
export function mergeStageStoryboardBlock(
  stage: LocalStageDocument,
  block: StageShot,
  t: Translate = defaultTranslate,
): LocalStageDocument {
  const shots = [...stage.shots, { ...block }];
  // The stable reason first: the stored parser would only say the interval is invalid.
  assertStageStoryboard({ ...stage, shots }, t);
  return parseLocalStageValue({ ...stage, shots }, t);
}


/** Freeze the scene and camera source for one export at absolute stage time. */
export function stageExportPlan(
  stage: LocalStageDocument,
  source: string,
  t: Translate = defaultTranslate,
) {
  const frozen = parseLocalStageValue(stage, t);
  const storyboard = source === "storyboard";
  if (storyboard) {
    if (!frozen.shots.length)
      throw new Error(t("editors.stage.error.exportStoryboardEmpty"));
    assertStageStoryboard(frozen, t);
  } else if (!frozen.cameras.some((camera) => camera.id === source)) {
    throw new Error(t("editors.stage.error.cameraMissing"));
  }
  return {
    duration: storyboard ? readStageStoryboard(frozen).end : frozen.duration,
    upAt: (at: number) => {
      const id=storyboard?stageStoryboardBlockAt(frozen,at)?.cameraId:source;
      return id?sampleStageCameraUp(frozen,id,at):{x:0,y:1,z:0};
    },
    sampleAt: (at: number) => sampleStagePreview(frozen,
      storyboard ? { kind: "storyboard" } : { kind: "camera", cameraId: source }, at, t),
  };
}
