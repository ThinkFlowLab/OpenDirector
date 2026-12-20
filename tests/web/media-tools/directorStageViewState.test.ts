import assert from "node:assert/strict";
import test from "node:test";
import {
  createDirectorStageViewState,
  directorStageViewReducer,
} from "../../../apps/web/src/features/media-tools/directorStageViewState.ts";

const CAMERA_1 = { kind: "camera", cameraId: "camera-1" } as const;

function reduce(
  state: ReturnType<typeof createDirectorStageViewState>,
  ...actions: Parameters<typeof directorStageViewReducer>[1][]
) {
  return actions.reduce(directorStageViewReducer, state);
}

test("initial view state contains only ephemeral stage-session concerns", () => {
  const state = createDirectorStageViewState("person", CAMERA_1);

  assert.deepEqual(state.selection, { kind: "object", objectId: "person" });
  assert.equal(state.interactionMode.kind, "edit");
  assert.equal(state.cameraPreview, true);
  assert.equal(state.cameraEndpoint, "camera");
  assert.equal(state.previewMode, "static");
  assert.equal(state.drawerOpen, false);
  assert.equal(state.helpOpen, false);
  assert.deepEqual(state.selectedStillIds, new Set<string>());
  assert.equal(state.lastExportFps, null);
  assert.deepEqual(state.exportDialog, {
    kind: "closed",
    source: CAMERA_1,
    clarity: 1280,
    fps: 30,
  });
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
  const viewfinder = reduce(initial, { type: "toggleViewfinder" });

  assert.deepEqual(viewfinder.interactionMode, { kind: "viewfinder" });
  assert.equal(viewfinder.cameraPreview, true);
  const collapsed = reduce(initial, { type: "toggleCameraPreview" });
  assert.equal(collapsed.cameraPreview, false);
  assert.equal(
    reduce(collapsed, { type: "toggleViewfinder" }, { type: "toggleViewfinder" }).cameraPreview,
    false,
  );
  assert.equal(viewfinder.viewFlags.aspectMask, true);
  assert.deepEqual(
    reduce(viewfinder, { type: "toggleViewfinder" }).interactionMode,
    { kind: "edit" },
  );
});

test("placement is a cancellable two-step interaction mode", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  const armed = reduce(initial, {
    type: "armPlacement",
    objectKind: "person",
    sourceObjectId: null,
  });

  assert.deepEqual(armed.interactionMode, {
    kind: "placement",
    objectKind: "person",
    sourceObjectId: null,
  });
  const cancelled = reduce(armed, { type: "cancelPlacement" });
  assert.deepEqual(cancelled.interactionMode, { kind: "edit" });
  assert.deepEqual(
    reduce(initial, { type: "cancelPlacement" }),
    initial,
  );
});

test("placement can retain the preview object's source identity", () => {
  const armed = reduce(createDirectorStageViewState(null, CAMERA_1), {
    type: "armPlacement",
    objectKind: "gltf",
    sourceObjectId: "imported-character",
  });

  assert.deepEqual(armed.interactionMode, {
    kind: "placement",
    objectKind: "gltf",
    sourceObjectId: "imported-character",
  });
});
test("camera presets arm an exclusive target-object placement mode", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  const armed = reduce(initial, {
    type: "armCameraPreset",
    preset: "frontMedium",
  });

  assert.deepEqual(armed.interactionMode, {
    kind: "cameraPreset",
    preset: "frontMedium",
  });
  assert.deepEqual(
    reduce(armed, { type: "cancelCameraPreset" }).interactionMode,
    { kind: "edit" },
  );
  assert.equal(reduce(initial, { type: "cancelCameraPreset" }), initial);
  assert.deepEqual(
    reduce(
      armed,
      { type: "armPlacement", objectKind: "person", sourceObjectId: null },
    ).interactionMode,
    { kind: "placement", objectKind: "person", sourceObjectId: null },
  );
  assert.deepEqual(
    reduce(armed, { type: "toggleViewfinder" }).interactionMode,
    { kind: "viewfinder" },
  );
  assert.deepEqual(
    reduce(armed, { type: "armCameraPreset", preset: "sideTrack" })
      .interactionMode,
    { kind: "cameraPreset", preset: "sideTrack" },
  );
  assert.deepEqual(
    reduce(armed, { type: "armCameraPreset", preset: "frontMedium" })
      .interactionMode,
    { kind: "edit" },
  );
});
test("view flags, focus, panels, drawer selection, export, and gizmo mode reduce explicitly", () => {
  const state = reduce(
    createDirectorStageViewState(null, CAMERA_1),
    { type: "focusSurface", surface: "drawer" },
    { type: "toggleViewFlag", flag: "motionPaths" },
    { type: "setViewFlag", flag: "ground", enabled: false },
    { type: "toggleViewMenu" },
    { type: "setLeftTab", tab: "cameras" },
    { type: "setAssetRole", role: "scene" },
    { type: "toggleTreeGroup", group: "characters" },
    { type: "toggleHelp" },
    { type: "toggleDrawer" },
    { type: "toggleStillSelection", stillId: "still-1" },
    { type: "toggleStillSelection", stillId: "still-2" },
    { type: "setPreviewStill", stillId: "still-1" },
    { type: "setGizmo", gizmo: "select" },
    { type: "openExport", source: { kind: "camera", cameraId: "camera-1" }, clarity: 1920, fps: 60 },
    { type: "setExportSource", source: { kind: "storyboard" } },
    { type: "setExportClarity", clarity: 1280 },
    { type: "setExportFps", fps: 30 },
  );

  assert.equal(state.focusedSurface, "drawer");
  assert.equal(state.viewFlags.motionPaths, true);
  assert.equal(state.viewFlags.ground, false);
  assert.equal(state.viewMenuOpen, true);
  assert.equal(state.leftTab, "cameras");
  assert.equal(state.assetRole, "scene");
  assert.equal(state.treeGroups.characters, false);
  assert.equal(state.helpOpen, true);
  assert.equal(state.drawerOpen, true);
  assert.deepEqual(state.selectedStillIds, new Set(["still-1", "still-2"]));
  assert.equal(state.previewStillId, "still-1");
  assert.equal(state.activeGizmo, "select");
  assert.deepEqual(state.exportDialog, {
    kind: "open",
    source: { kind: "storyboard" },
    clarity: 1280,
    fps: 30,
  });
  assert.equal(state.lastExportFps, 30);

  const cleared = reduce(state, { type: "clearStillSelection" });
  assert.deepEqual(cleared.selectedStillIds, new Set<string>());
  assert.equal(cleared.previewStillId, null);
  assert.deepEqual(
    reduce(cleared, { type: "closeExport" }).exportDialog,
    {
      kind: "closed",
      source: { kind: "storyboard" },
      clarity: 1280,
      fps: 30,
    },
  );
  const reopened = reduce(
    reduce(cleared, { type: "closeExport" }),
    { type: "openExport", source: { kind: "camera", cameraId: "camera-2" }, clarity: 1920, fps: 60 },
  );
  assert.deepEqual(reopened.exportDialog, {
    kind: "open",
    source: { kind: "camera", cameraId: "camera-2" },
    clarity: 1920,
    fps: 30,
  });
  assert.equal(reopened.lastExportFps, 30);
});

test("explicit setters cover the remaining session boundaries", () => {
  const state = reduce(
    createDirectorStageViewState(null, CAMERA_1),
    { type: "selectObject", objectId: "object-1" },
    { type: "focusSurface", surface: "inspector" },
    { type: "setCameraPreview", enabled: true },
    { type: "setViewMenu", open: true },
    { type: "setTreeGroup", group: "objects", expanded: false },
    { type: "setHelp", open: true },
    { type: "setDrawer", open: true },
    { type: "setPreviewStill", stillId: "still-1" },
  );

  assert.deepEqual(state.selection, { kind: "object", objectId: "object-1" });
  assert.equal(state.focusedSurface, "inspector");
  assert.equal(state.cameraPreview, true);
  assert.equal(state.viewMenuOpen, true);
  assert.equal(state.treeGroups.objects, false);
  assert.equal(state.helpOpen, true);
  assert.equal(state.drawerOpen, true);
  assert.equal(state.previewStillId, "still-1");
});

test("preview mode is ephemeral and preserves the current selection", () => {
  const initial = createDirectorStageViewState("object-1", CAMERA_1);
  const dynamic = directorStageViewReducer(initial, {
    type: "setPreviewMode",
    mode: "dynamic",
  });

  assert.equal(dynamic.previewMode, "dynamic");
  assert.deepEqual(dynamic.selection, { kind: "object", objectId: "object-1" });
});

test("object and camera selection are mutually exclusive", () => {
  const initial = createDirectorStageViewState("object-1", CAMERA_1);
  const camera = directorStageViewReducer(initial, {
    type: "selectCamera",
    cameraId: "camera-1",
  });

  assert.deepEqual(camera.selection, { kind: "camera", cameraId: "camera-1" });
  assert.deepEqual(
    directorStageViewReducer(camera, {
      type: "setGizmo",
      gizmo: "rotate",
    }).selection,
    camera.selection,
  );
  assert.deepEqual(
    directorStageViewReducer(camera, {
      type: "selectObject",
      objectId: "object-2",
    }).selection,
    { kind: "object", objectId: "object-2" },
  );
  assert.equal(
    directorStageViewReducer(camera, {
      type: "selectCamera",
      cameraId: null,
    }).selection,
    null,
  );
});

test("a Storyboard block is selected on its own, apart from the camera it references", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  assert.equal(initial.selectedStoryboardBlockId, null);

  const selected = reduce(
    initial,
    { type: "selectCamera", cameraId: "camera-1" },
    { type: "selectStoryboardBlock", blockId: "block-a" },
  );
  assert.equal(selected.selectedStoryboardBlockId, "block-a");
  assert.deepEqual(selected.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(selected.cameraPreview, initial.cameraPreview);
  assert.equal(selected.previewMode, "static");

  for (const action of [
    { type: "selectCamera", cameraId: "camera-2" },
    { type: "selectObject", objectId: "person" },
    { type: "setPreviewMode", mode: "dynamic" },
  ] as const) {
    assert.equal(
      reduce(selected, action).selectedStoryboardBlockId,
      "block-a",
      action.type,
    );
  }
  assert.equal(
    reduce(selected, { type: "selectStoryboardBlock", blockId: "block-b" })
      .selectedStoryboardBlockId,
    "block-b",
  );
  assert.equal(
    reduce(selected, { type: "selectStoryboardBlock", blockId: null })
      .selectedStoryboardBlockId,
    null,
  );
});

test("a camera is edited through its body or its viewpoint, by translation only", () => {
  const subject = reduce(createDirectorStageViewState("object-1", CAMERA_1), {
    type: "setGizmo",
    gizmo: "rotate",
  });
  assert.equal(subject.activeGizmo, "rotate");

  const camera = reduce(subject, { type: "selectCamera", cameraId: "camera-1" });
  assert.deepEqual(camera.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(camera.cameraEndpoint, "camera");
  assert.equal(camera.activeGizmo, "translate");
  for (const gizmo of ["select", "rotate", "scale"] as const)
    assert.equal(
      reduce(camera, { type: "setGizmo", gizmo }).activeGizmo,
      "translate",
      gizmo,
    );

  const viewpoint = reduce(camera, {
    type: "selectCameraEndpoint",
    cameraId: "camera-1",
    endpoint: "viewpoint",
  });
  assert.deepEqual(viewpoint.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(viewpoint.cameraEndpoint, "viewpoint");
  assert.equal(viewpoint.activeGizmo, "translate");
  for (const gizmo of ["select", "rotate", "scale"] as const)
    assert.equal(
      reduce(viewpoint, { type: "setGizmo", gizmo }).activeGizmo,
      "translate",
      gizmo,
    );
  assert.equal(
    reduce(viewpoint, {
      type: "selectCameraEndpoint",
      cameraId: "camera-1",
      endpoint: "camera",
    }).cameraEndpoint,
    "camera",
  );

  assert.equal(
    reduce(viewpoint, {
      type: "selectCameraEndpoint",
      cameraId: "camera-2",
      endpoint: "viewpoint",
    }).cameraEndpoint,
    "viewpoint",
  );
  assert.equal(
    reduce(viewpoint, { type: "selectCamera", cameraId: "camera-2" }).cameraEndpoint,
    "camera",
  );
  assert.equal(
    reduce(viewpoint, { type: "selectCamera", cameraId: "camera-1" }).cameraEndpoint,
    "camera",
  );
});

test("selecting a camera or its end leaves the preview source as it was chosen", () => {
  const storyboard = { kind: "storyboard" } as const;
  const pinned = { kind: "camera", cameraId: "camera-2" } as const;
  for (const source of [storyboard, pinned]) {
    const initial = createDirectorStageViewState("person", source);
    const before = reduce(initial, { type: "selectStoryboardBlock", blockId: "block-a" });
    const selected = reduce(
      before,
      { type: "selectCamera", cameraId: "camera-1" },
      { type: "selectCameraEndpoint", cameraId: "camera-1", endpoint: "viewpoint" },
    );
    assert.deepEqual(selected.selection, { kind: "camera", cameraId: "camera-1" });
    assert.equal(selected.cameraEndpoint, "viewpoint");
    assert.deepEqual(selected.previewSource, source);
    assert.equal(selected.selectedStoryboardBlockId, "block-a");
    assert.equal(selected.cameraPreview, initial.cameraPreview);
  }
  const switched = reduce(
    createDirectorStageViewState("person", pinned),
    { type: "setPreviewSource", source: storyboard },
  );
  assert.deepEqual(switched.selection, { kind: "object", objectId: "person" });
  assert.equal(switched.cameraEndpoint, "camera");
  assert.equal(switched.activeGizmo, "translate");
});

test("the preview source is independent from the main selection", () => {
  const initial = createDirectorStageViewState("object-1", CAMERA_1);
  const preview = directorStageViewReducer(initial, {
    type: "setPreviewSource",
    source: { kind: "camera", cameraId: "camera-2" },
  });

  assert.deepEqual(preview.previewSource, { kind: "camera", cameraId: "camera-2" });
  assert.deepEqual(preview.selection, { kind: "object", objectId: "object-1" });
  assert.equal(preview.cameraPreview, true);
});

test("layout resizing clamps each surface without changing the others", () => {
  const initial = createDirectorStageViewState(null, CAMERA_1);
  const resized = reduce(
    initial,
    { type: "setLayoutSize", target: "left", value: 999 },
    { type: "setLayoutSize", target: "right", value: 1 },
    { type: "setLayoutSize", target: "timeline", value: Number.NaN },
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

  const storyboard = directorStageViewReducer(initial, {
    type: "setPreviewSource",
    source: { kind: "storyboard" },
  });
  assert.deepEqual(storyboard.previewSource, { kind: "storyboard" });
  const { previewSource, ...rest } = storyboard;
  const { previewSource: before, ...beforeRest } = initial;
  assert.deepEqual(rest, beforeRest);
});

test("selecting a block leaves the preview source as it was chosen", () => {
  const pinned = { kind: "camera", cameraId: "camera-2" } as const;
  const selected = reduce(
    createDirectorStageViewState("person", pinned),
    { type: "selectStoryboardBlock", blockId: "block-a" },
    { type: "selectCamera", cameraId: "camera-1" },
  );
  assert.equal(selected.selectedStoryboardBlockId, "block-a");
  assert.deepEqual(selected.selection, { kind: "camera", cameraId: "camera-1" });
  assert.deepEqual(selected.previewSource, pinned);
  const switched = reduce(selected, {
    type: "setPreviewSource",
    source: { kind: "storyboard" },
  });
  assert.deepEqual(switched.selection, { kind: "camera", cameraId: "camera-1" });
  assert.equal(switched.selectedStoryboardBlockId, "block-a");
});

test("no action of the preview puts a document into the view state", () => {
  const state = reduce(
    createDirectorStageViewState(null, CAMERA_1),
    { type: "setPreviewSource", source: { kind: "storyboard" } },
    { type: "selectStoryboardBlock", blockId: "block-a" },
    { type: "selectCamera", cameraId: "camera-1" },
    { type: "setPreviewSource", source: { kind: "camera", cameraId: "camera-2" } },
  );
  for (const key of [
    "objects",
    "cameras",
    "shots",
    "duration",
    "activeCameraId",
    "cameraSource",
  ])
    assert.equal(key in state, false, key);
  assert.deepEqual(Object.keys(state.previewSource).sort(), ["cameraId", "kind"]);
});
