import assert from "node:assert/strict";
import test from "node:test";
import {
  createDirectorStageViewState,
  stageViewActions,
} from "../../../apps/web/src/features/media-tools/directorStageViewState.ts";

const CAMERA_1 = { kind: "camera", cameraId: "camera-1" } as const;

function applyView(
  state: ReturnType<typeof createDirectorStageViewState>,
  ...steps: ((view: ReturnType<typeof stageViewActions>) => void)[]
) {
  const view = stageViewActions((change) => {
    state = change(state);
  });
  for (const step of steps) step(view);
  return state;
}

test("initial view state contains only ephemeral stage-session concerns", () => {
  const state = createDirectorStageViewState("person", CAMERA_1);

  assert.deepEqual(state.selection, { kind: "object", objectId: "person" });
  assert.equal(state.interactionMode.kind, "edit");
  assert.equal(state.cameraPreview, true);
  assert.equal(state.cameraEndpoint, "camera");
  assert.equal(state.previewMode, "static");
  assert.equal(state.helpOpen, false);
  assert.deepEqual(state.layout, {
    leftWidth: 184,
    rightWidth: 153,
    timelineHeight: 176,
  });
  assert.equal("objects" in state, false);
  assert.equal("cameras" in state, false);
  assert.equal("duration" in state, false);
});

test("viewfinder remains an exclusive interaction mode", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  const viewfinder = applyView(initial, (view) => view.toggleViewfinder());

  assert.deepEqual(viewfinder.interactionMode, { kind: "viewfinder" });
  assert.equal(viewfinder.cameraPreview, true);
  const collapsed = applyView(initial, (view) => view.toggleCameraPreview());
  assert.equal(collapsed.cameraPreview, false);
  assert.equal(
    applyView(
      collapsed,
      (view) => view.toggleViewfinder(),
      (view) => view.toggleViewfinder(),
    ).cameraPreview,
    false,
  );
  assert.equal(viewfinder.viewFlags.aspectMask, true);
  assert.deepEqual(applyView(viewfinder, (view) => view.toggleViewfinder()).interactionMode, { kind: "edit" });
});

test("placement is a cancellable two-step interaction mode", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  const armed = applyView(initial, (view) => view.setPendingKind("person", null));

  assert.deepEqual(armed.interactionMode, {
    kind: "placement",
    objectKind: "person",
    sourceObjectId: null,
  });
  const cancelled = applyView(armed, (view) => view.setPendingKind(null));
  assert.deepEqual(cancelled.interactionMode, { kind: "edit" });
  assert.deepEqual(
    applyView(initial, (view) => view.setPendingKind(null)),
    initial,
  );
});

test("placement can retain the preview object's source identity", () => {
  const armed = applyView(createDirectorStageViewState(null, CAMERA_1), (view) =>
    view.setPendingKind("gltf", "imported-character"),
  );

  assert.deepEqual(armed.interactionMode, {
    kind: "placement",
    objectKind: "gltf",
    sourceObjectId: "imported-character",
  });
});
test("camera presets arm an exclusive target-object placement mode", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  const armed = applyView(initial, (view) => view.setPendingCameraPreset("frontMedium"));

  assert.deepEqual(armed.interactionMode, {
    kind: "cameraPreset",
    preset: "frontMedium",
  });
  assert.deepEqual(applyView(armed, (view) => view.setPendingCameraPreset(null)).interactionMode, { kind: "edit" });
  assert.equal(
    applyView(initial, (view) => view.setPendingCameraPreset(null)),
    initial,
  );
  assert.deepEqual(applyView(armed, (view) => view.setPendingKind("person", null)).interactionMode, {
    kind: "placement",
    objectKind: "person",
    sourceObjectId: null,
  });
  assert.deepEqual(applyView(armed, (view) => view.toggleViewfinder()).interactionMode, { kind: "viewfinder" });
  assert.deepEqual(applyView(armed, (view) => view.setPendingCameraPreset("sideTrack")).interactionMode, {
    kind: "cameraPreset",
    preset: "sideTrack",
  });
  assert.deepEqual(applyView(armed, (view) => view.setPendingCameraPreset("frontMedium")).interactionMode, {
    kind: "edit",
  });
});
test("view flags, panels and gizmo mode update independently", () => {
  const state = applyView(
    createDirectorStageViewState(null, CAMERA_1),
    (view) => view.setViewFlag("motionPaths"),
    (view) => view.setViewFlag("ground", false),
    (view) => view.toggleViewMenu(),
    (view) => view.setLeftTab("cameras"),
    (view) => view.toggleTreeGroup("characters"),
    (view) => view.toggleHelp(),
    (view) => view.setGizmo("select"),
  );

  assert.equal(state.viewFlags.motionPaths, true);
  assert.equal(state.viewFlags.ground, false);
  assert.equal(state.viewMenuOpen, true);
  assert.equal(state.leftTab, "cameras");
  assert.equal(state.treeGroups.characters, false);
  assert.equal(state.helpOpen, true);
  assert.equal(state.activeGizmo, "select");
});

test("opening panels keeps the current object selected", () => {
  const state = applyView(
    createDirectorStageViewState(null, CAMERA_1),
    (view) => view.setSelected("object-1"),
    (view) => view.setViewMenu(true),
    (view) => view.setHelpOpen(true),
  );

  assert.deepEqual(state.selection, { kind: "object", objectId: "object-1" });
  assert.equal(state.cameraPreview, true);
  assert.equal(state.viewMenuOpen, true);

  assert.equal(state.helpOpen, true);
});

test("preview mode is ephemeral and preserves the current selection", () => {
  const initial = createDirectorStageViewState("object-1", CAMERA_1);
  const dynamic = applyView(initial, (view) => view.setPreviewMode("dynamic"));

  assert.equal(dynamic.previewMode, "dynamic");
  assert.deepEqual(dynamic.selection, { kind: "object", objectId: "object-1" });
});

test("object and camera selection are mutually exclusive", () => {
  const initial = createDirectorStageViewState("object-1", CAMERA_1);
  const camera = applyView(initial, (view) => view.setSelectedCamera("camera-1"));

  assert.deepEqual(camera.selection, { kind: "camera", cameraId: "camera-1" });
  assert.deepEqual(applyView(camera, (view) => view.setGizmo("rotate")).selection, camera.selection);
  assert.deepEqual(applyView(camera, (view) => view.setSelected("object-2")).selection, {
    kind: "object",
    objectId: "object-2",
  });
  assert.equal(applyView(camera, (view) => view.setSelectedCamera(null)).selection, null);
});

test("a Storyboard block is selected on its own, apart from the camera it references", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  assert.equal(initial.selectedStoryboardBlockId, null);

  const selected = applyView(
    initial,
    (view) => view.selectStoryboardBlock("block-a", "camera-1"),
  );
  assert.equal(selected.selectedStoryboardBlockId, "block-a");
  assert.deepEqual(selected.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(selected.cameraPreview, initial.cameraPreview);
  assert.equal(selected.previewMode, "static");

  for (const action of [
    (view) => view.setSelectedCamera("camera-2"),
    (view) => view.setSelected("person"),
    (view) => view.setPreviewMode("dynamic"),
  ] satisfies Parameters<typeof applyView>[1][]) {
    assert.equal(applyView(selected, action).selectedStoryboardBlockId, "block-a");
  }
  assert.equal(
    applyView(selected, (view) => view.selectStoryboardBlock("block-b", "camera-1")).selectedStoryboardBlockId,
    "block-b",
  );
  const restored = applyView(selected, view => view.restoreSelection({ shots: [], cameras: [] }));
  assert.equal(restored.selectedStoryboardBlockId, null);
});

test("a camera is edited through its body or its viewpoint, by translation only", () => {
  const subject = applyView(createDirectorStageViewState("object-1", CAMERA_1), (view) => view.setGizmo("rotate"));
  assert.equal(subject.activeGizmo, "rotate");

  const camera = applyView(subject, (view) => view.setSelectedCamera("camera-1"));
  assert.deepEqual(camera.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(camera.cameraEndpoint, "camera");
  assert.equal(camera.activeGizmo, "translate");
  for (const gizmo of ["select", "rotate", "scale"] as const)
    assert.equal(applyView(camera, (view) => view.setGizmo(gizmo)).activeGizmo, "translate", gizmo);

  const viewpoint = applyView(camera, (view) => view.selectCameraEndpoint("camera-1", "viewpoint"));
  assert.deepEqual(viewpoint.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(viewpoint.cameraEndpoint, "viewpoint");
  assert.equal(viewpoint.activeGizmo, "translate");
  for (const gizmo of ["select", "rotate", "scale"] as const)
    assert.equal(applyView(viewpoint, (view) => view.setGizmo(gizmo)).activeGizmo, "translate", gizmo);
  assert.equal(
    applyView(viewpoint, (view) => view.selectCameraEndpoint("camera-1", "camera")).cameraEndpoint,
    "camera",
  );

  assert.equal(
    applyView(viewpoint, (view) => view.selectCameraEndpoint("camera-2", "viewpoint")).cameraEndpoint,
    "viewpoint",
  );
  assert.equal(applyView(viewpoint, (view) => view.setSelectedCamera("camera-2")).cameraEndpoint, "camera");
  assert.equal(applyView(viewpoint, (view) => view.setSelectedCamera("camera-1")).cameraEndpoint, "camera");
});

test("selecting a camera or its end leaves the preview source as it was chosen", () => {
  const storyboard = { kind: "storyboard" } as const;
  const pinned = { kind: "camera", cameraId: "camera-2" } as const;
  for (const source of [storyboard, pinned]) {
    const initial = createDirectorStageViewState("person", source);
    const before = applyView(initial, (view) => view.selectStoryboardBlock("block-a", "camera-1"));
    const selected = applyView(
      before,
      (view) => view.setSelectedCamera("camera-1"),
      (view) => view.selectCameraEndpoint("camera-1", "viewpoint"),
    );
    assert.deepEqual(selected.selection, { kind: "camera", cameraId: "camera-1" });
    assert.equal(selected.cameraEndpoint, "viewpoint");
    assert.deepEqual(selected.previewSource, source);
    assert.equal(selected.selectedStoryboardBlockId, "block-a");
    assert.equal(selected.cameraPreview, initial.cameraPreview);
  }
  const switched = applyView(createDirectorStageViewState("person", pinned), (view) =>
    view.setPreviewSourceView(storyboard),
  );
  assert.deepEqual(switched.selection, { kind: "object", objectId: "person" });
  assert.equal(switched.cameraEndpoint, "camera");
  assert.equal(switched.activeGizmo, "translate");
});

test("the preview source is independent from the main selection", () => {
  const initial = createDirectorStageViewState("object-1", CAMERA_1);
  const preview = applyView(initial, (view) => view.setPreviewSourceView({ kind: "camera", cameraId: "camera-2" }));

  assert.deepEqual(preview.previewSource, { kind: "camera", cameraId: "camera-2" });
  assert.deepEqual(preview.selection, { kind: "object", objectId: "object-1" });
  assert.equal(preview.cameraPreview, true);
});

test("layout resizing clamps each surface without changing the others", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  const resized = applyView(
    initial,
    (view) => view.setLayoutSizeView("left", 999),
    (view) => view.setLayoutSizeView("right", 1),
    (view) => view.setLayoutSizeView("timeline", Number.NaN),
  );

  assert.deepEqual(resized.layout, {
    leftWidth: 420,
    rightWidth: 146,
    timelineHeight: 176,
  });
  assert.deepEqual(initial.layout, {
    leftWidth: 184,
    rightWidth: 153,
    timelineHeight: 176,
  });
});

test("the preview source is view state: choosing one changes that field and nothing else", () => {
  const pinned = { kind: "camera", cameraId: "camera-2" } as const;
  const initial = createDirectorStageViewState("person", pinned);
  assert.deepEqual(initial.previewSource, pinned);

  const storyboard = applyView(initial, (view) => view.setPreviewSourceView({ kind: "storyboard" }));
  assert.deepEqual(storyboard.previewSource, { kind: "storyboard" });
  const { previewSource, ...rest } = storyboard;
  const { previewSource: before, ...beforeRest } = initial;
  assert.deepEqual(rest, beforeRest);
});

test("selecting a block leaves the preview source as it was chosen", () => {
  const pinned = { kind: "camera", cameraId: "camera-2" } as const;
  const selected = applyView(
    createDirectorStageViewState("person", pinned),
    (view) => view.selectStoryboardBlock("block-a", "camera-1"),
  );
  assert.equal(selected.selectedStoryboardBlockId, "block-a");
  assert.deepEqual(selected.selection, { kind: "camera", cameraId: "camera-1" });
  assert.deepEqual(selected.previewSource, pinned);
  const switched = applyView(selected, (view) => view.setPreviewSourceView({ kind: "storyboard" }));
  assert.deepEqual(switched.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(switched.selectedStoryboardBlockId, "block-a");
});

test("no action of the preview puts a document into the view state", () => {
  const state = applyView(
    createDirectorStageViewState(null, CAMERA_1),
    (view) => view.setPreviewSourceView({ kind: "storyboard" }),
    (view) => view.selectStoryboardBlock("block-a", "camera-1"),
    (view) => view.setPreviewSourceView({ kind: "camera", cameraId: "camera-2" }),
  );
  for (const key of ["objects", "cameras", "shots", "duration", "activeCameraId", "cameraSource"])
    assert.equal(key in state, false, key);
  assert.deepEqual(Object.keys(state.previewSource).sort(), ["cameraId", "kind"]);
});
