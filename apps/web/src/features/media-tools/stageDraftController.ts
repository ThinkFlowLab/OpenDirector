import {
  CreationEditSupersededError,
  CreationPriorOperationResolvedError,
} from "../../backend/creationClient.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { StageStillItem } from "../providers/model.ts";
import type { CameraMoveClip } from "./stageCameraMoves.ts";
import {
  createStageCommittedBaseline,
  type StageCommittedBaseline,
} from "./stageCommittedBaseline.ts";
import {
  resolveStagePreviewSource,
  sameLocalStage,
  storedStagePreviewSource,
  type LocalStageDocument,
  type StagePreviewSource,
  type StageShot,
} from "./stageDocument.ts";
import {
  commitStageHistory,
  navigateStageHistory,
  type StageHistory,
} from "./stageHistory.ts";
import {
  completeStageMovementDelivery,
  type StageMovementDelivery,
} from "./stageMovementDelivery.ts";
import {
  mergeStageStoryboardBlock,
  sameStageStoryboard,
  type StageCutEdit,
  type StageCutReceipt,
} from "./stageStoryboard.ts";

type HistoryTransition = "delete" | "undo" | "redo";
type StageEdit = (stage: LocalStageDocument) => LocalStageDocument;
const MAX_STAGE_CONVERSIONS = 20;

export type StageDraftPresentation =
  | { kind: "install" | "cancel"; history: StageHistory }
  | { kind: "preview"; present: LocalStageDocument };

export interface StageDraftEffects {
  durationChanged: () => void;
  previewSourceChanged: (source: StagePreviewSource) => void;
  present: (change: StageDraftPresentation) => void;
}

export interface StageDraftConflictEffects {
  conflict: () => void;
  conflictError: () => Error;
}

export interface StageDraftMovementEffects extends StageDraftEffects, StageDraftConflictEffects {
  closeMovement: () => void;
  movementNotice: (notice: "saved" | "converted") => void;
}

export interface StageConversionEntry {
  before: LocalStageDocument;
  after: LocalStageDocument;
  commandId: string;
  cameraId: string;
  clip: CameraMoveClip;
}

export interface StageDraftNavigation {
  direction: "undo" | "redo";
  basis: StageHistory;
  next: StageHistory;
  conversion?: StageConversionEntry;
}

interface MovementReceipt {
  stage: LocalStageDocument;
  before: LocalStageDocument;
  commandId?: string;
}

export type StageDraftMovementDelivery =
  | { kind: "saved"; stage: LocalStageDocument; stills: StageStillItem[]; basis?: LocalStageDocument; afterClose?: () => void }
  | { kind: "reviewed"; applied: MovementReceipt; stills: StageStillItem[]; basis: LocalStageDocument }
  | { kind: "converted"; applied: MovementReceipt; stills: StageStillItem[]; basis: LocalStageDocument; cameraId: string; clip: CameraMoveClip }
  | { kind: "navigation"; applied: MovementReceipt; stills: StageStillItem[]; plan: StageDraftNavigation };

export interface StageStoryboardEditBasis {
  saved: LocalStageDocument;
  starting: LocalStageDocument;
  deleting: boolean;
  needsDraft: boolean;
}

export interface StageDraftController {
  readonly history: StageHistory;
  readonly stage: LocalStageDocument;
  readonly gestureActive: boolean;
  readonly previewSource: StagePreviewSource;
  readonly committed: StageCommittedBaseline;
  /** Acknowledge the rendered presentation at its existing render-time boundary. */
  renderStage: (stage: LocalStageDocument) => void;
  renderPreviewSource: (source: StagePreviewSource) => void;
  installHistory: (next: StageHistory, transition: HistoryTransition | undefined, effects: StageDraftEffects) => void;
  edit: (operation: StageEdit, capturedConversionBusy: boolean, effects: StageDraftEffects) => void;
  beginValueDrag: (appending: boolean) => void;
  previewValueEdit: (operation: StageEdit, appending: boolean, capturedConversionBusy: boolean, effects: StageDraftEffects) => void;
  commitValueEdit: (operation: StageEdit, capturedConversionBusy: boolean, effects: StageDraftEffects) => void;
  cancelValueDrag: (effects: StageDraftEffects) => void;
  choosePreviewSource: (source: StagePreviewSource, effects: StageDraftEffects) => void;
  observeMovementDelivery: <T>(perform: () => T | Promise<T>, effects: StageDraftConflictEffects) => Promise<T>;
  planNavigation: (direction: "undo" | "redo") => StageDraftNavigation;
  acceptMovement: (delivery: StageDraftMovementDelivery, effects: StageDraftMovementEffects) => void;
  appendStoryboardBlock: (block: StageShot, t: Translate, effects: StageDraftEffects) => void;
  prepareStoryboardEdit: (operation: StageCutEdit, renderedDirty: boolean) => StageStoryboardEditBasis;
  /** True means the original Storyboard-match branch ran, including a history no-op. */
  acceptStoryboardEdit: (capture: StageStoryboardEditBasis, operation: StageCutEdit, before: readonly StageShot[], receipt: StageCutReceipt, stills: StageStillItem[], effects: StageDraftEffects) => boolean;
}

/** Owns draft transitions independently of React. Effects belong to the initiating
 * operation; render-captured admission flags stay distinct from the delivery lock. */
export function createStageDraftController(
  initialHistory: StageHistory,
  initialStills: StageStillItem[],
): StageDraftController {
  let history = initialHistory;
  let stage = initialHistory.present;
  let valueDragBase: StageHistory | null = null;
  let previewSource = storedStagePreviewSource(stage);
  let previewChoiceRevision = 0;
  let movementConflict = false;
  const committed = createStageCommittedBaseline(stage, initialStills);
  const conversions: StageConversionEntry[] = [];
  const previewFallbacks = new WeakMap<LocalStageDocument, {
    before: LocalStageDocument;
    previousSource: StagePreviewSource;
    fallback: StagePreviewSource;
    choiceRevision: number;
  }>();
  const installPreviewSource = (source: StagePreviewSource, effects: StageDraftEffects) => {
    previewSource = source;
    effects.previewSourceChanged(source);
  };
  const retainMovementDraft = (effects: StageDraftConflictEffects): never => {
    movementConflict = true;
    effects.conflict();
    throw effects.conflictError();
  };
  const checkDraft = (basis: LocalStageDocument, effects: StageDraftConflictEffects) => {
    if (!sameLocalStage(stage, basis)) retainMovementDraft(effects);
  };
  const completeMovement = (delivery: StageMovementDelivery, effects: StageDraftMovementEffects) =>
    completeStageMovementDelivery(delivery, {
      recordCommitted: (savedStage, savedStills) => {
        committed.recordStage(savedStage);
        committed.recordStills(savedStills);
      },
      installHistory: (next, transition) => controller.installHistory(next, transition, effects),
      closeDraft: effects.closeMovement,
      notify: effects.movementNotice,
    });
  const controller: StageDraftController = {
    get history() { return history; },
    get stage() { return stage; },
    get gestureActive() { return valueDragBase !== null; },
    get previewSource() { return previewSource; },
    committed,
    renderStage(value) { stage = value; },
    renderPreviewSource(source) { previewSource = source; },
    installHistory(next, transition, effects) {
      if (next === history) return;
      const before = history.present;
      if (before.duration !== next.present.duration) effects.durationChanged();
      const source = previewSource;
      const choiceRevision = previewChoiceRevision;
      if (transition === "undo") {
        const previous = previewFallbacks.get(before);
        if (previous?.before === next.present && previous.choiceRevision === choiceRevision &&
            previous.fallback === source) {
          installPreviewSource(previous.previousSource, effects);
        }
      } else if (transition === "delete" || transition === "redo") {
        const fallback = resolveStagePreviewSource(next.present, source);
        if (fallback !== source) {
          previewFallbacks.set(next.present, {
            before,
            previousSource: source,
            fallback,
            choiceRevision,
          });
          installPreviewSource(fallback, effects);
        }
      }
      history = next;
      stage = next.present;
      effects.present({ kind: "install", history: next });
    },
    edit(operation, capturedConversionBusy, effects) {
      if (capturedConversionBusy) return;
      controller.installHistory(commitStageHistory(history, operation(stage)), undefined, effects);
    },
    beginValueDrag(appending) {
      if (appending) return;
      valueDragBase ??= history;
    },
    previewValueEdit(operation, appending, capturedConversionBusy, effects) {
      if (appending) return;
      if (!valueDragBase) {
        controller.edit(operation, capturedConversionBusy, effects);
        return;
      }
      const present = operation(stage);
      if (sameLocalStage(stage, present)) return;
      stage = present;
      effects.present({ kind: "preview", present });
    },
    commitValueEdit(operation, capturedConversionBusy, effects) {
      const base = valueDragBase;
      if (!base) {
        controller.edit(operation, capturedConversionBusy, effects);
        return;
      }
      try {
        const present = operation(stage);
        valueDragBase = null;
        controller.installHistory(commitStageHistory(base, present), undefined, effects);
      } catch (reason) {
        valueDragBase = null;
        throw reason;
      }
    },
    cancelValueDrag(effects) {
      const base = valueDragBase;
      valueDragBase = null;
      if (!base || sameLocalStage(stage, base.present)) return;
      stage = base.present;
      effects.present({ kind: "cancel", history: base });
    },
    choosePreviewSource(source, effects) {
      previewChoiceRevision += 1;
      installPreviewSource(source, effects);
    },
    async observeMovementDelivery(perform, effects) {
      if (movementConflict) throw effects.conflictError();
      try { return await perform(); }
      catch (error) {
        if (error instanceof CreationEditSupersededError || error instanceof CreationPriorOperationResolvedError) {
          movementConflict = true;
          effects.conflict();
        }
        throw error;
      }
    },
    planNavigation(direction) {
      const basis = history;
      const next = navigateStageHistory(basis, direction);
      const conversion = conversions.find(entry => sameLocalStage(history.present, direction === "undo" ? entry.after : entry.before) && sameLocalStage(next.present, direction === "undo" ? entry.before : entry.after));
      return { direction, basis, next, conversion };
    },
    acceptMovement(delivery, effects) {
      if (delivery.kind === "navigation") {
        const { applied, plan, stills } = delivery;
        completeMovement({
          stage: applied.stage,
          stills,
          checkDraft: () => {
            if (history !== plan.basis ||
                !sameLocalStage(stage, plan.basis.present) ||
                !sameLocalStage(applied.before, plan.basis.present) ||
                !sameLocalStage(applied.stage, plan.next.present))
              retainMovementDraft(effects);
          },
          history: () => ({ ...plan.next, present: applied.stage }),
          completion: { kind: "history", direction: plan.direction },
        }, effects);
        return;
      }
      if (delivery.kind === "converted" && delivery.applied.commandId) {
        conversions.push({ before: delivery.applied.before, after: delivery.applied.stage, commandId: delivery.applied.commandId, cameraId: delivery.cameraId, clip: delivery.clip });
        if (conversions.length > MAX_STAGE_CONVERSIONS) conversions.shift();
      }
      const accepted = delivery.kind === "saved" ? delivery.stage : delivery.applied.stage;
      completeMovement({
        stage: accepted,
        stills: delivery.stills,
        checkDraft: delivery.basis ? () => checkDraft(delivery.basis!, effects) : undefined,
        history: () => commitStageHistory(delivery.kind === "saved" ? history : { ...history, present: delivery.applied.before }, accepted),
        completion: {
          kind: delivery.kind === "converted" ? "converted" : "saved",
          ...(delivery.kind === "saved" ? { afterClose: delivery.afterClose } : {}),
        },
      }, effects);
    },
    appendStoryboardBlock(block, t, effects) {
      controller.installHistory(commitStageHistory(history, mergeStageStoryboardBlock(stage, block, t)), undefined, effects);
      committed.recordStage(mergeStageStoryboardBlock(committed.stage, block, t));
    },
    prepareStoryboardEdit(operation, renderedDirty) {
      const saved = committed.stage;
      const starting = stage;
      const deleting = operation.type === "deleteCamera" || operation.type === "delete";
      const needsDraft = deleting || operation.type === "setDuration"
        ? renderedDirty
        : starting.duration !== saved.duration || !sameStageStoryboard(starting.shots, saved.shots);
      return { saved, starting, deleting, needsDraft };
    },
    acceptStoryboardEdit(capture, operation, before, receipt, stills, effects) {
      const cameraId = operation.type === "deleteCamera" ? operation.cameraId : null;
      const basis = capture.needsDraft ? capture.starting : capture.saved;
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
      committed.recordStage(applyReceipt(basis));
      if (capture.needsDraft) committed.recordStills(stills);
      const draft = stage;
      if (sameStageStoryboard(draft.shots, before)) {
        controller.installHistory(commitStageHistory(history, applyReceipt(draft)), capture.deleting ? "delete" : undefined, effects);
        return true;
      }
      return false;
    },
  };
  return controller;
}
