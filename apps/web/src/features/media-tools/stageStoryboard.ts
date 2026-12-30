import type { StageDraftController, StageDraftEffects } from "./stageDraftController.ts";
import type { StageStillItem } from "../providers/model.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { DirectorDurationResult } from "../../contracts/generated.ts";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";
import {
  parseLocalStageValue, sampleStagePreview, type StagePreviewSource, type LocalStageDocument,
  type StageShot,
} from "./stageDocument.ts";
import {
  assertStageStoryboard, normalizeStoryboardTime, sameStageStoryboard, stageStoryboardIssue, storyboardBlockEnd,
  STORYBOARD_TIME_TOLERANCE, type StageStoryboardIssue, type StageStoryboardSource,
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

const DEFAULT_BLOCK_SECONDS = 2;

export {
  normalizeStoryboardTime, stageStoryboardIssue, stageStoryboardIssueMessageKey,
  assertStageStoryboard, STAGE_STORYBOARD_ISSUES, sameStageStoryboard,
} from "./stageStoryboardRules.ts";

export type { StageStoryboardIssue } from "./stageStoryboardRules.ts";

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
) {
  const issue = stageStoryboardIssue(stage);
  const last = stage.shots.at(-1);
  const end = last ? storyboardBlockEnd(last) : 0;
  const cannotAppendReason =
    issue ?? (hasUsableTime(stage, end) ? null : "storyboard_exhausted");
  return {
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
    stage: frozen,
    source,
    duration: storyboard ? storyboardBlockEnd(frozen.shots.at(-1)!) : frozen.duration,
    sampleAt: (at: number) => sampleStagePreview(frozen, source, at, t),
  };
}

type StoryboardDraft = Pick<StageDraftController, "stage" | "commit" | "committed">;

export function appendStoryboardBlock(draft: StoryboardDraft, block: StageShot, t: Translate, effects: StageDraftEffects) {
  const next = mergeStageStoryboardBlock(draft.stage, block, t);
  draft.commit(next, effects);
  draft.committed.acknowledge(mergeStageStoryboardBlock(draft.committed.stage, block, t));
}

export function prepareStoryboardEdit(draft: StoryboardDraft, operation: StageCutEdit, dirty: boolean) {
  const saved = draft.committed.stage;
  const starting = draft.stage;
  const deleting = operation.type === "deleteCamera" || operation.type === "delete";
  const needsDraft = deleting || operation.type === "setDuration"
    ? dirty
    : starting.duration !== saved.duration || !sameStageStoryboard(starting.shots, saved.shots);
  const basis = needsDraft ? starting : saved;
  const cameraId = operation.type === "deleteCamera" ? operation.cameraId : null;
  const accept = (receipt: StageCutReceipt, stills: StageStillItem[], effects: StageDraftEffects) => {
    const applyReceipt = (value: LocalStageDocument): LocalStageDocument => ({
      ...value,
      shots: receipt.shots,
      duration: receipt.durationChange?.appliedDuration ?? value.duration,
      ...(cameraId ? { cameras: value.cameras.filter(camera => camera.id !== cameraId) } : {}),
      activeCameraId: value.activeCameraId === basis.activeCameraId || value.activeCameraId === cameraId
        ? receipt.activeCameraId : value.activeCameraId,
      cameraSource: value.cameraSource === basis.cameraSource || !receipt.shots.length
        ? receipt.cameraSource : value.cameraSource,
    });
    draft.committed.acknowledge(applyReceipt(basis), needsDraft ? stills : undefined);
    if (!sameStageStoryboard(draft.stage.shots, starting.shots)) return false;
    draft.commit(applyReceipt(draft.stage), effects, { deleted: deleting });
    return true;
  };
  return { submitted: needsDraft ? starting : undefined, accept };
}
