import type { ContractIssue } from "../../contracts/generated.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { defaultTranslate } from "../assistant/assistantTranslate.ts";
import type { StageShot } from "./stageDocument.ts";

export const STORYBOARD_TIME_TOLERANCE = 1e-8;

/**
 * Seconds rounded to milliseconds: half toward positive infinity, which is what
 * `Math.round` does. The Python service reproduces this exact rule on the same double
 * `value * 1000`, because its own `round` would send 1000.5 down where this sends it up.
 */
export function normalizeStoryboardTime(value: number): number {
  const scaled = value * 1000;
  return Number.isFinite(scaled) ? Math.round(scaled) / 1000 : value;
}

export function storyboardBlockEnd(shot: Pick<StageShot, "start" | "duration">): number {
  return normalizeStoryboardTime(
    normalizeStoryboardTime(shot.start) + normalizeStoryboardTime(shot.duration),
  );
}

/**
 * Stable reasons a Storyboard is not continuous or cannot take another block. They are
 * business values shared with the backend catalog and are never translated; only the text
 * {@link stageStoryboardIssueMessageKey} selects changes with the interface language.
 */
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

/**
 * What the Storyboard rules read. A local stage satisfies it, and so does the Director
 * Stage document a command carries, so one validator serves both write boundaries.
 */
export interface StageStoryboardSource {
  readonly duration: number;
  readonly shots: readonly StageShot[];
  readonly cameras: readonly { readonly id: string }[];
}

/**
 * The generated contract is the source of truth. A backend code without an entry here, or
 * an entry the backend does not know, makes this type `never`.
 */
type BackendStoryboardIssue = Extract<ContractIssue["code"], `storyboard_${string}`>;
export type StoryboardIssuesMatchTheBackend = [
  Exclude<BackendStoryboardIssue, StageStoryboardIssue>,
  Exclude<StageStoryboardIssue, BackendStoryboardIssue>,
] extends [never, never]
  ? true
  : never;

/**
 * Keeps the promise above: the build fails on this line when the two lists disagree.
 * `never` accepts no value, so one code that either side has alone is a compile error.
 */
export const STORYBOARD_ISSUES_MATCH_BACKEND: StoryboardIssuesMatchTheBackend = true;

/**
 * The first continuity violation of a stage's Storyboard, or null when it is continuous.
 *
 * Blocks are read in stored order and never changed: the first starts at zero, each later
 * one starts where the previous one ends, every duration is positive, every camera exists
 * and every identity is used once. Times are judged after normalization, so float noise is
 * neither a gap nor an overlap and a duration that rounds to nothing is not positive.
 */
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

/** The catalog entry that explains one stable reason. */
export function stageStoryboardIssueMessageKey(
  issue: StageStoryboardIssue,
): MessageKey {
  return ISSUE_MESSAGE_KEYS[issue];
}

/**
 * Reject a discontinuous Storyboard at a frontend write boundary, with the localized
 * reason. The backend validates the same rule again when the document is saved.
 */
export function assertStageStoryboard(
  stage: StageStoryboardSource,
  t: Translate = defaultTranslate,
): void {
  const issue = stageStoryboardIssue(stage);
  if (issue !== null) {
    throw new Error(t(stageStoryboardIssueMessageKey(issue)));
  }
}
