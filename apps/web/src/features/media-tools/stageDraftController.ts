import type { StageStillItem } from "../providers/model.ts";
import {
  resolveStagePreviewSource, sameLocalStage, storedStagePreviewSource, type LocalStageDocument,
  type StagePreviewSource,
} from "./stageDocument.ts";
import {
  createStageCommittedBaseline, commitStageHistory, navigateStageHistory, type StageHistory,
} from "./stageHistory.ts";

type HistoryTransition = "delete" | "undo" | "redo";
export type StageMutation = (stage: LocalStageDocument) => LocalStageDocument;

export interface StageDraftPresentation {
  kind: "install" | "cancel" | "preview";
  present: LocalStageDocument;
}

export interface StageDraftEffects {
  durationChanged: () => void;
  previewSourceChanged: (source: StagePreviewSource) => void;
  present: (change: StageDraftPresentation) => void;
}

export interface StageHistoryStep {
  direction: "undo" | "redo";
  from: LocalStageDocument;
  to: LocalStageDocument;
  accept: (receipt: { before: LocalStageDocument; stage: LocalStageDocument }) => boolean;
}

export type StageReplay = (step: StageHistoryStep) => Promise<void> | undefined;

export interface StageDraftController {
  readonly history: StageHistory;
  readonly stage: LocalStageDocument;
  readonly gestureActive: boolean;
  readonly previewSource: StagePreviewSource;
  readonly committed: ReturnType<typeof createStageCommittedBaseline>;
  commit: (value: LocalStageDocument, effects: StageDraftEffects, options?: {
    before?: LocalStageDocument;
    deleted?: boolean;
  }) => void;
  navigate: (direction: "undo" | "redo", effects: StageDraftEffects, replay: StageReplay) => Promise<void> | undefined;
  edit: (operation: StageMutation, historyBusy: boolean, effects: StageDraftEffects) => boolean;
  beginValueDrag: (gestureBlocked: boolean) => void;
  previewValueEdit: (operation: StageMutation, gestureBlocked: boolean, historyBusy: boolean, effects: StageDraftEffects) => void;
  commitValueEdit: (operation: StageMutation, historyBusy: boolean, effects: StageDraftEffects) => void;
  cancelValueDrag: (effects: StageDraftEffects) => void;
  choosePreviewSource: (source: StagePreviewSource, effects: StageDraftEffects) => void;
}

export function createStageDraftController(
  initialHistory: StageHistory,
  initialStills: StageStillItem[],
): StageDraftController {
  let history = initialHistory;
  let stage = initialHistory.present;
  let valueDragBase: StageHistory | null = null;
  let previewSource = storedStagePreviewSource(stage);
  let previewChoiceRevision = 0;
  const committed = createStageCommittedBaseline(stage, initialStills);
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
  function installHistory(next: StageHistory, transition: HistoryTransition | undefined, effects: StageDraftEffects) {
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
        previewFallbacks.set(next.present, { before, previousSource: source, fallback, choiceRevision });
        installPreviewSource(fallback, effects);
      }
    }
    history = next;
    stage = next.present;
    effects.present({ kind: "install", present: stage });
  }
  const controller: StageDraftController = {
    get history() { return history; },
    get stage() { return stage; },
    get gestureActive() { return valueDragBase !== null; },
    get previewSource() { return previewSource; },
    committed,
    navigate(direction, effects, replay) {
      const basis = history;
      const next = navigateStageHistory(basis, direction);
      if (next === basis) return;
      const pending = replay({
        direction, from: basis.present, to: next.present,
        accept(receipt) {
          if (history !== basis || !sameLocalStage(stage, basis.present) ||
              !sameLocalStage(receipt.before, basis.present) || !sameLocalStage(receipt.stage, next.present))
            return false;
          installHistory({ ...next, present: receipt.stage }, direction, effects);
          return true;
        },
      });
      if (!pending) installHistory(next, direction, effects);
      return pending;
    },
    commit(value, effects, options) {
      const base = options?.before ? { ...history, present: options.before } : history;
      installHistory(commitStageHistory(base, value), options?.deleted ? "delete" : undefined, effects);
    },
    edit(operation, historyBusy, effects) {
      if (historyBusy) return false;
      controller.commit(operation(stage), effects);
      return true;
    },
    beginValueDrag(gestureBlocked) {
      if (gestureBlocked) return;
      valueDragBase ??= history;
    },
    previewValueEdit(operation, gestureBlocked, historyBusy, effects) {
      if (gestureBlocked) return;
      if (!valueDragBase) {
        controller.edit(operation, historyBusy, effects);
        return;
      }
      const present = operation(stage);
      if (sameLocalStage(stage, present)) return;
      stage = present;
      effects.present({ kind: "preview", present });
    },
    commitValueEdit(operation, historyBusy, effects) {
      const base = valueDragBase;
      if (!base) {
        controller.edit(operation, historyBusy, effects);
        return;
      }
      let present: LocalStageDocument;
      try {
        present = operation(stage);
      } finally {
        valueDragBase = null;
      }
      installHistory(commitStageHistory(base, present), undefined, effects);
    },
    cancelValueDrag(effects) {
      const base = valueDragBase;
      valueDragBase = null;
      if (!base || sameLocalStage(stage, base.present)) return;
      stage = base.present;
      effects.present({ kind: "cancel", present: stage });
    },
    choosePreviewSource(source, effects) {
      previewChoiceRevision += 1;
      installPreviewSource(source, effects);
    },
  };
  return controller;
}
