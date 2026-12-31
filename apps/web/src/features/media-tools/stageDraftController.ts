import {
  resolveStagePreviewSource, sameLocalStage, storedStagePreviewSource, type LocalStageDocument,
  type StagePreviewSource,
} from "./stageConsoleDocument.ts";
import {
  commitStageHistory, navigateStageHistory, type StageHistory,
} from "./stageConsoleHistory.ts";

type HistoryTransition = "delete" | "undo" | "redo";
export type StageMutation = (stage: LocalStageDocument) => LocalStageDocument;

export interface StageDraftPresentation {
  kind: "install" | "cancel" | "preview";
  present: LocalStageDocument;
}

export interface StageDraftEffects {
  previewSourceChanged: (source: StagePreviewSource) => void;
  present: (change: StageDraftPresentation) => void;
}

export interface StageDraftController {
  readonly history: StageHistory;
  readonly stage: LocalStageDocument;
  readonly gestureActive: boolean;
  readonly previewSource: StagePreviewSource;
  navigate: (direction: "undo" | "redo", effects: StageDraftEffects) => void;
  edit: (operation: StageMutation, effects: StageDraftEffects) => boolean;
  beginValueDrag: () => void;
  previewValueEdit: (operation: StageMutation, effects: StageDraftEffects) => void;
  commitValueEdit: (operation: StageMutation, effects: StageDraftEffects) => void;
  cancelValueDrag: (effects: StageDraftEffects) => void;
  choosePreviewSource: (source: StagePreviewSource, effects: StageDraftEffects) => void;
}

export function createStageDraftController(
  initialHistory: StageHistory,
): StageDraftController {
  let history = initialHistory;
  let stage = initialHistory.present;
  let valueDragBase: StageHistory | null = null;
  let previewSource = storedStagePreviewSource(stage);
  let previewChoiceRevision = 0;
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
    navigate(direction, effects) {
      installHistory(navigateStageHistory(history, direction), direction, effects);
    },
    edit(operation, effects) {
      const next = operation(stage);
      const deleted = next.cameras.length < stage.cameras.length;
      installHistory(commitStageHistory(history, next), deleted ? "delete" : undefined, effects);
      return true;
    },
    beginValueDrag() {
      valueDragBase ??= history;
    },
    previewValueEdit(operation, effects) {
      if (!valueDragBase) {
        controller.edit(operation, effects);
        return;
      }
      const present = operation(stage);
      if (sameLocalStage(stage, present)) return;
      stage = present;
      effects.present({ kind: "preview", present });
    },
    commitValueEdit(operation, effects) {
      const base = valueDragBase;
      if (!base) {
        controller.edit(operation, effects);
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
