import type { ContractIssue } from "../../contracts/generated.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";
import type { StageShot } from "./stageDocument.ts";

export const STORYBOARD_TIME_TOLERANCE = 1e-8;

export function normalizeStoryboardTime(value: number): number {
  const scaled = value * 1000;
  return Number.isFinite(scaled) ? Math.round(scaled) / 1000 : value;
}

export function storyboardBlockEnd(shot: Pick<StageShot, "start" | "duration">): number {
  return normalizeStoryboardTime(
    normalizeStoryboardTime(shot.start) + normalizeStoryboardTime(shot.duration),
  );
}

export const STAGE_STORYBOARD_ISSUES = [
  "storyboard_leading_gap",
  "storyboard_internal_gap",
  "storyboard_overlap",
  "storyboard_exceeds_duration",
  "storyboard_duration_invalid",
  "storyboard_camera_unknown",
  "storyboard_block_invalid",
  "storyboard_block_exists",
  "storyboard_exhausted",
  "storyboard_order_invalid",
  "storyboard_block_unknown",
] as const;

export type StageStoryboardIssue = (typeof STAGE_STORYBOARD_ISSUES)[number];

export interface StageStoryboardSource {
  readonly duration: number;
  readonly shots: readonly StageShot[];
  readonly cameras: readonly { readonly id: string }[];
}

type BackendStoryboardIssue = Extract<ContractIssue["code"], `storyboard_${string}`>;
export type StoryboardIssuesMatchTheBackend = [
  Exclude<BackendStoryboardIssue, StageStoryboardIssue>,
  Exclude<StageStoryboardIssue, BackendStoryboardIssue>,
] extends [never, never]
  ? true
  : never;

export const STORYBOARD_ISSUES_MATCH_BACKEND: StoryboardIssuesMatchTheBackend = true;

export function stageStoryboardIssue(
  stage: StageStoryboardSource,
): StageStoryboardIssue | null {
  const cameras = new Set(stage.cameras.map((camera) => camera.id));
  const identities = new Set<string>();
  let previousEnd = 0;
  for (const [index, shot] of stage.shots.entries()) {
    if (identities.has(shot.id)) return "storyboard_block_exists";
    identities.add(shot.id);
    if (!cameras.has(shot.cameraId)) return "storyboard_camera_unknown";
    const start = normalizeStoryboardTime(shot.start);
    const duration = normalizeStoryboardTime(shot.duration);
    if (duration <= 0) return "storyboard_duration_invalid";
    if (index === 0 && start !== 0) return "storyboard_leading_gap";
    if (start > previousEnd) return "storyboard_internal_gap";
    if (start < previousEnd) return "storyboard_overlap";
    const end = storyboardBlockEnd(shot);
    if (end - stage.duration > STORYBOARD_TIME_TOLERANCE) {
      return "storyboard_exceeds_duration";
    }
    previousEnd = end;
  }
  return null;
}

const ISSUE_MESSAGE_KEYS = {
  storyboard_leading_gap: "editors.stage.storyboard.reason.leadingGap",
  storyboard_internal_gap: "editors.stage.storyboard.reason.internalGap",
  storyboard_overlap: "editors.stage.storyboard.reason.overlap",
  storyboard_exceeds_duration: "editors.stage.storyboard.reason.exceedsDuration",
  storyboard_duration_invalid: "editors.stage.storyboard.reason.durationInvalid",
  storyboard_camera_unknown: "editors.stage.storyboard.reason.cameraUnknown",
  storyboard_block_invalid: "editors.stage.storyboard.reason.blockInvalid",
  storyboard_block_exists: "editors.stage.storyboard.reason.blockExists",
  storyboard_order_invalid: "editors.stage.storyboard.reason.orderInvalid",
  storyboard_block_unknown: "editors.stage.storyboard.reason.blockUnknown",
  storyboard_exhausted: "editors.stage.storyboard.reason.exhausted",
} as const satisfies Record<StageStoryboardIssue, MessageKey>;

export function stageStoryboardIssueMessageKey(
  issue: StageStoryboardIssue,
): MessageKey {
  return ISSUE_MESSAGE_KEYS[issue];
}

export function assertStageStoryboard(
  stage: StageStoryboardSource,
  t: Translate = defaultTranslate,
): void {
  const issue = stageStoryboardIssue(stage);
  if (issue !== null) {
    throw new Error(t(stageStoryboardIssueMessageKey(issue)));
  }
}
