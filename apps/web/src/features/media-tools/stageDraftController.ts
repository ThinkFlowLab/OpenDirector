import {
  resolveStagePreviewSource,
  sameLocalStage,
  storedStagePreviewSource,
  type LocalStageDocument,
  type StagePreviewSource,
} from "./stageConsoleDocument.ts";
import {
  commitStageHistory,
  type StageHistory,
} from "./stageConsoleHistory.ts";
type HistoryTransition = "delete" | "undo" | "redo";
type StageEdit = (stage: LocalStageDocument) => LocalStageDocument;
export type StageDraftPresentation =
  | { kind: "install" | "cancel"; history: StageHistory }
  | { kind: "preview"; present: LocalStageDocument };
export interface StageDraftEffects {
  durationChanged: () => void;
  previewSourceChanged: (source: StagePreviewSource) => void;
  present: (change: StageDraftPresentation) => void;
}
export interface StageDraftController {
  readonly history: StageHistory;
  readonly stage: LocalStageDocument;
  readonly gestureActive: boolean;
  readonly previewSource: StagePreviewSource;
  /** Acknowledge the rendered presentation at its existing render-time boundary. */
  renderStage: (stage: LocalStageDocument) => void;
  renderPreviewSource: (source: StagePreviewSource) => void;
  installHistory: (next: StageHistory, transition: HistoryTransition | undefined, effects: StageDraftEffects) => void;
  edit: (operation: StageEdit, effects: StageDraftEffects) => void;
  beginValueDrag: () => void;
  previewValueEdit: (operation: StageEdit, effects: StageDraftEffects) => void;
  commitValueEdit: (operation: StageEdit, effects: StageDraftEffects) => void;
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
  const controller: StageDraftController = {
    get history() { return history; },
    get stage() { return stage; },
    get gestureActive() { return valueDragBase !== null; },
    get previewSource() { return previewSource; },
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
    edit(operation, effects) {
      controller.installHistory(commitStageHistory(history, operation(stage)), undefined, effects);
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
  };
  return controller;
}
