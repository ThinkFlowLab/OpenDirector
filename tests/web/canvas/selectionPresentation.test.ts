import assert from "node:assert/strict";
import test from "node:test";
import { CanvasPointerGesture } from "../../../apps/web/src/features/canvas/pointerGesture.ts";
import {
  createSelectionPresentationState,
  planSelectionPresentation,
  type SelectionChrome,
  type SelectionPresentationInput,
  type SelectionPresentationState,
} from "../../../apps/web/src/features/canvas/selectionPresentation.ts";
import type { Rect, Viewport } from "../../../apps/web/src/features/providers/model.ts";

const CHROME: SelectionChrome = {
  safe: { x: 80, y: 72, width: 1180, height: 650 },
  canvasOrigin: { x: 0, y: 0 },
  toolbar: { width: 320, height: 40 },
  composer: { width: 520, height: 140 },
};

const CHROME_NO_COMPOSER: SelectionChrome = {
  ...CHROME,
  composer: { width: 0, height: 0 },
};

const WORKSPACE_SIZE = { width: 1280, height: 800 };

function step(
  state: SelectionPresentationState,
  pointer: CanvasPointerGesture,
  overrides: Partial<SelectionPresentationInput> & { interacting?: boolean } = {},
) {
  const { interacting = false, ...rest } = overrides;
  return planSelectionPresentation(state, {
    bounds: { x: 200, y: -350, width: 260, height: 180 },
    nodeId: "node-1",
    panel: null,
    focusRequest: 0,
    blocked: interacting,
    suppressed: pointer.moved || pointer.cancelled,
    controlsKey: "controls:1",
    preserveViewportKey: "default",
    workspaceSize: WORKSPACE_SIZE,
    chrome: CHROME,
    obscured: false,
    measurementReady: true,
    currentViewport: { x: 0, y: 0, zoom: 1 },
    ...rest,
  });
}

test("normal click-to-select adjusts presentation after pointerup", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const offTopBounds: Rect = { x: 200, y: -350, width: 260, height: 180 };
  pointer.begin(1, 300, 300, true, false);
  const onDown = step(state, pointer, { interacting: true, bounds: offTopBounds });
  assert.equal(onDown.type, "stop");
  pointer.end(1, 300, 300);
  const onUp = step(state, pointer, { interacting: false, bounds: offTopBounds });
  assert.equal(onUp.type, "present");
  assert.ok(onUp.viewport.y > 400, "expected viewport to pan down to show node and toolbar");
  assert.equal(onUp.immediate, false);
});

test("Issue #514: releasing a drag and then clicking an ordinary control does not jump the viewport", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const draggedBounds: Rect = { x: 200, y: -350, width: 260, height: 180 };
  pointer.begin(1, 300, 300, true, false);
  assert.equal(
    step(state, pointer, {
      interacting: true,
      bounds: { x: 200, y: 200, width: 260, height: 180 },
    }).type,
    "stop",
  );
  pointer.move(1, 300, 100);
  state.origin = null; // userNavigation() on drag start
  pointer.end(1, 300, 100);
  assert.equal(pointer.moved, true);
  const onRelease = step(state, pointer, { interacting: false, bounds: draggedBounds });
  assert.equal(onRelease.type, "stop");
  pointer.begin(2, 50, 20, false, false);
  pointer.end(2, 50, 20);
  assert.equal(pointer.moved, false);

  const onNextClick = step(state, pointer, { interacting: false, bounds: draggedBounds });
  assert.equal(onNextClick.type, "noop");
});

test("Issue #514: post-drag composer mount and measurement settle across renders stay retired on next click", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const draggedBounds: Rect = { x: 200, y: -350, width: 260, height: 180 };

  pointer.begin(1, 300, 300, true, false);
  pointer.move(1, 300, 100);
  state.origin = null;
  pointer.end(1, 300, 100);
  assert.equal(
    step(state, pointer, {
      interacting: false,
      bounds: draggedBounds,
      controlsKey: "hasComposer:false",
      chrome: CHROME_NO_COMPOSER,
    }).type,
    "stop",
  );
  assert.equal(
    step(state, pointer, {
      interacting: false,
      bounds: draggedBounds,
      controlsKey: "hasComposer:true",
      chrome: CHROME_NO_COMPOSER,
      measurementReady: false,
    }).type,
    "stop",
  );
  assert.equal(
    step(state, pointer, {
      interacting: false,
      bounds: draggedBounds,
      controlsKey: "hasComposer:true",
      chrome: CHROME,
      measurementReady: true,
    }).type,
    "stop",
  );
  pointer.begin(2, 80, 30, false, false);
  pointer.end(2, 80, 30);
  assert.equal(
    step(state, pointer, {
      interacting: false,
      bounds: draggedBounds,
      controlsKey: "hasComposer:true",
      chrome: CHROME,
      measurementReady: true,
    }).type,
    "noop",
  );
});

test("dragging an already-selected node whose chrome changes does not jump on next click", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState("node-1", undefined, "default");
  const initialBounds: Rect = { x: 200, y: 200, width: 260, height: 180 };
  step(state, pointer, { interacting: false, bounds: initialBounds });
  pointer.begin(1, 250, 250, true, false);
  pointer.move(1, 250, 50);
  state.origin = null;
  pointer.end(1, 250, 50);

  const shrunkChrome: SelectionChrome = {
    ...CHROME,
    safe: { x: 80, y: 72, width: 820, height: 650 },
  };
  const draggedBounds: Rect = { x: 200, y: -320, width: 260, height: 180 };
  assert.equal(
    step(state, pointer, {
      interacting: false,
      bounds: draggedBounds,
      chrome: shrunkChrome,
    }).type,
    "stop",
  );
  pointer.begin(2, 40, 20, false, false);
  pointer.end(2, 40, 20);
  assert.equal(
    step(state, pointer, {
      interacting: false,
      bounds: draggedBounds,
      chrome: shrunkChrome,
    }).type,
    "noop",
  );
});

test("drag-without-move (within 4px click slop) still adjusts presentation on release", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const bounds: Rect = { x: 200, y: -350, width: 260, height: 180 };

  pointer.begin(1, 300, 300, true, false);
  pointer.move(1, 302, 301); // distance ~2.24px <= 4px slop
  assert.equal(step(state, pointer, { interacting: true, bounds }).type, "stop");

  pointer.end(1, 302, 301);
  assert.equal(pointer.moved, false);

  const onUp = step(state, pointer, { interacting: false, bounds });
  assert.equal(onUp.type, "present");
});

test("selecting a different node after a drag adjusts presentation via click or keyboard", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const node1Dragged: Rect = { x: 200, y: -350, width: 260, height: 180 };
  const node2Offscreen: Rect = { x: 1800, y: 200, width: 260, height: 180 };
  pointer.begin(1, 300, 300, true, false);
  pointer.move(1, 300, 100);
  state.origin = null;
  pointer.end(1, 300, 100);
  assert.equal(step(state, pointer, { interacting: false, nodeId: "node-1", bounds: node1Dragged }).type, "stop");
  const onKeyboardSelect = step(state, pointer, {
    interacting: false,
    nodeId: "node-2",
    bounds: node2Offscreen,
  });
  assert.equal(onKeyboardSelect.type, "present");
  assert.ok(onKeyboardSelect.viewport.x < -500);
  pointer.begin(2, 400, 400, true, false);
  pointer.move(2, 400, 200);
  state.origin = null;
  pointer.end(2, 400, 200);
  assert.equal(step(state, pointer, { interacting: false, nodeId: "node-2", bounds: node1Dragged }).type, "stop");

  pointer.begin(3, 500, 500, true, false);
  assert.equal(step(state, pointer, { interacting: true, nodeId: "node-3", bounds: node2Offscreen }).type, "stop");
  pointer.end(3, 500, 500);
  const onClickSelect = step(state, pointer, {
    interacting: false,
    nodeId: "node-3",
    bounds: node2Offscreen,
  });
  assert.equal(onClickSelect.type, "present");
});

test("cancelled gesture does not jump on cancel or on the next ordinary click", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const bounds: Rect = { x: 200, y: -350, width: 260, height: 180 };

  pointer.begin(1, 300, 300, true, false);
  assert.equal(step(state, pointer, { interacting: true, bounds }).type, "stop");
  pointer.cancel();
  assert.equal(pointer.cancelled, true);
  assert.equal(step(state, pointer, { interacting: false, bounds }).type, "stop");
  pointer.begin(2, 50, 20, false, false);
  pointer.end(2, 50, 20);
  assert.equal(pointer.cancelled, false);
  assert.equal(step(state, pointer, { interacting: false, bounds }).type, "noop");
});

test("space-pan released before Space keyup retires post-pan layout without jumping on next click", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const bounds: Rect = { x: 200, y: -350, width: 260, height: 180 };
  pointer.begin(1, 300, 300, true, true);
  pointer.move(1, 100, 300);
  state.origin = null;
  pointer.end(1, 100, 300);
  assert.equal(step(state, pointer, { blocked: true, bounds }).type, "stop");
  assert.equal(step(state, pointer, { blocked: false, bounds }).type, "stop");
  pointer.begin(2, 50, 20, false, false);
  pointer.end(2, 50, 20);
  assert.equal(step(state, pointer, { blocked: false, bounds }).type, "noop");
});

test("multi-selection stops presentation without viewport oscillation", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const plan = step(state, pointer, {
    nodeId: undefined,
    bounds: null,
    blocked: true,
  });
  assert.equal(plan.type, "stop");
});

test("opening an action via toolbar click after a drag still adapts the viewport", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState(undefined, undefined, "default");
  const draggedBounds: Rect = { x: 200, y: -350, width: 260, height: 180 };
  pointer.begin(1, 300, 300, true, false);
  pointer.move(1, 300, 100);
  state.origin = null;
  pointer.end(1, 300, 100);
  assert.equal(step(state, pointer, { interacting: false, bounds: draggedBounds, controlsKey: "controls:normal" }).type, "stop");
  pointer.begin(2, 320, 90, false, false);
  pointer.end(2, 320, 90);
  const onAction = step(state, pointer, {
    interacting: false,
    bounds: draggedBounds,
    controlsKey: "controls:outpaint",
    preferredZoom: 1.5,
  });
  assert.equal(onAction.type, "present");
});

test("preserveViewportKey preserves viewport across assistant layout changes and previewSize resize is immediate", () => {
  const pointer = new CanvasPointerGesture();
  const state = createSelectionPresentationState("node-1", "16x9", "layout:1");
  const bounds: Rect = { x: 200, y: -350, width: 260, height: 180 };
  const view: Viewport = { x: 0, y: 0, zoom: 1 };
  const onAssistantToggle = step(state, pointer, {
    bounds,
    preserveViewportKey: "layout:2",
    previewSize: "16x9",
    currentViewport: view,
  });
  assert.equal(onAssistantToggle.type, "stop");
  const onResize = step(state, pointer, {
    bounds,
    preserveViewportKey: "layout:2",
    previewSize: "9x16",
    currentViewport: view,
  });
  assert.equal(onResize.type, "present");
  assert.equal(onResize.immediate, true);
});
