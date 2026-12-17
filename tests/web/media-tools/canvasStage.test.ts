import assert from "node:assert/strict";
import test from "node:test";
import {
  projectStageTimeline,
  removeStageTimelineKeyframe,
  stageTimelineKeyframeTarget,
} from "../../../apps/web/src/features/media-tools/stageTimeline.ts";
import {
  createLocalStage,
  defaultStageCamera,
  parseLocalStageValue,
  parseImportedStageValue,
  sameLocalStage,
  sampleStage,
  sampleStagePreview,
  sampleStageEditingViewport,
  sampleStageCamera,
  sampleStageCameraEndpoint,
  stageCameraEndpointId,
  editStageObjectAt,
  editStageObjectPlacement,
  editStageCameraAt,
  editStageCameraEndpointAt,
  stageWithCamera,
  captureStagePreviewFrame,
  stageOutputSize,
  stageStoryboardBlockAt,
  stagePreviewCameraId,
  resolveStagePreviewSource,
  storedStagePreviewSource,
  STAGE_FPS,
  STAGE_RATIOS,
  type LocalStageDocument,
  type StageCameraChannels,
  type StageCameraRig,
  type StageShot,
} from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import { readFileSync } from "node:fs";
import type { Translate } from "../../../apps/web/src/i18n/I18nProvider.tsx";
import type { MessageDescriptor, MessageKey, MessageParams } from "../../../apps/web/src/i18n/types.ts";
import { translate, translateDescriptor } from "../../../apps/web/src/i18n/messages.ts";
import {
  STAGE_STORYBOARD_ISSUES,
  assertStageStoryboard,
  stageExportPlan,
  mergeStageStoryboardBlock,
  normalizeStoryboardTime,
  packStageStoryboard,
  readStageStoryboard,
  stageStoryboardIssue,
  stageStoryboardIssueMessageKey,
  type StageStoryboardIssue,
} from "../../../apps/web/src/features/media-tools/stageStoryboard.ts";
import {
  sampleJointPose,
  selectStageAnimation,
  STAGE_ANIMATION_HINTS,
  STAGE_MOTIONS,
} from "../../../apps/web/src/features/media-tools/stageMotion.ts";
import {
  createStageHistory,
  commitStageHistory,
  navigateStageHistory,
} from "../../../apps/web/src/features/media-tools/stageHistory.ts";
import {
  groundObject,
  groundedPositionY,
} from "../../../apps/web/src/features/media-tools/stageGrounding.ts";
import * as THREE from "three";

function animatedStage(): LocalStageDocument {
  const stage = stageWithPerson();
  const camera = stage.cameras[0]!;
  delete camera.channels;
  camera.keyframes = [
    { id: "a", time: 0, value: camera.pose },
    { id: "b", time: 6, value: { ...camera.pose, position: { x: 11, y: 3.5, z: 7 } } },
  ];
  const person = stage.objects[0]!;
  const { position, rotation, scale } = person;
  person.keyframes = [
    { id: "a", time: 0, value: { position, rotation, scale } },
    { id: "b", time: 6, value: { position: { x: 6, y: 6, z: 0 }, rotation, scale } },
  ];
  person.motionClips = [
    { id: "walk", start: 0, duration: 6, motion: { preset: "walk", speed: 1.5, amount: 0.8 } },
  ];
  return stage;
}

/** Stages start empty; the object-edit behaviors below seed one subject. */
function stageWithPerson(): LocalStageDocument {
  return {
    ...createLocalStage(),
    objects: [
      {
        id: "person",
        kind: "person" as const,
        name: "默认人物",
        color: "#a09af9",
        position: { x: 0, y: 0, z: 0 },
        rotation: { x: 0, y: 0, z: 0 },
        scale: { x: 1, y: 1, z: 1 },
        visible: true,
        locked: false,
        opacity: 1,
        keyframes: [],
        motionClips: [],
      },
    ],
  };
}

test("grounding uses the rendered object's bottom instead of its origin", () => {
  const object = new THREE.Group();
  const mesh = new THREE.Mesh(
    new THREE.BoxGeometry(1, 1, 1),
    new THREE.MeshBasicMaterial(),
  );
  mesh.position.y = 0.6;
  object.add(mesh);
  object.position.y = 0;

  assert.ok(Math.abs(groundedPositionY(object, 0) + 0.1) < 1e-6);

  object.position.y = groundedPositionY(object, 0);
  groundObject(object, 0);
  const bounds = new THREE.Box3().setFromObject(object);
  assert.ok(Math.abs(bounds.min.y) < 1e-6);

  object.position.y = 0;
  object.scale.y = 2;
  assert.ok(Math.abs(groundedPositionY(object, 0) + 0.2) < 1e-6);
  groundObject(object, 0);
  const scaledBounds = new THREE.Box3().setFromObject(object);
  assert.ok(Math.abs(scaledBounds.min.y) < 1e-6);

  object.traverse((child) => {
    if (child instanceof THREE.Mesh) {
      child.geometry.dispose();
      child.material.dispose();
    }
  });
});

test("stage import and canvas reads reject unsupported versions without rewriting the document", () => {
  const document = {
    format: "opendirector-local-stage", version: 1, background: "#151923", grid: true,
    duration: 6, camera: defaultStageCamera(), objects: [], keyframes: [],
  };
  const original = structuredClone(document);
  for (const parse of [parseImportedStageValue, parseLocalStageValue]) {
    assert.throws(() => parse(document), /版本|version/i);
    assert.throws(() => parse({ ...createLocalStage(), version: 3 }), /版本|version/i);
  }
  assert.deepEqual(document, original);
});

test("V2 round-trips independent camera, object and motion sampling", () => {
  const raw = animatedStage(),
    stage = parseLocalStageValue(raw),
    pose = sampleStage(stage, 3);
  assert.equal(stage.version, 2);
  assert.equal(stage.fps, 30);
  assert.deepEqual(pose.objects[0]!.position, { x: 3, y: 3, z: 0 });
  assert.equal(pose.camera.position.x, 8);
  assert.equal(pose.objects[0]!.motion?.preset, "walk");
  assert.equal(pose.objects[0]!.motionTime, 3);
  assert.equal(sampleStage(stage, 100).objects[0]!.position.x, 6);
  assert.deepEqual(
    parseLocalStageValue(JSON.parse(JSON.stringify(stage))),
    stage,
  );
  stage.objects[0]!.keyframes[0]!.value.position.x = 99;
  assert.equal(raw.objects[0]!.position.x, 0);
  assert.equal(sameLocalStage(stage, parseLocalStageValue(raw)), false);
});

test("stage FPS defaults, round-trips, and participates in sameLocalStage without changing sampling", () => {
  const stage = createLocalStage();
  assert.deepEqual(STAGE_FPS, [24, 25, 30, 50, 60]);
  assert.equal(stage.fps, 30);
  const legacyV2 = JSON.parse(JSON.stringify(stage));
  delete legacyV2.fps;
  assert.equal(parseLocalStageValue(legacyV2).fps, 30);
  const explicit = parseLocalStageValue({ ...stage, fps: 60 });
  assert.equal(explicit.fps, 60);
  assert.deepEqual(parseLocalStageValue(JSON.parse(JSON.stringify(explicit))), explicit);
  assert.equal(sameLocalStage(stage, explicit), false);
  assert.deepEqual(sampleStage(stage, 3), sampleStage(explicit, 3));
});

test("stage FPS parser rejects values outside the export contract", () => {
  const stage = createLocalStage();
  for (const fps of [0, 23, 29, 61, true, 24.5]) {
    assert.throws(() => parseLocalStageValue({ ...stage, fps }), /无效|invalid/i);
  }
});

test("object state defaults, migrates, round-trips, and locked objects stay unchanged", () => {
  const stage = stageWithPerson();
  const legacy = JSON.parse(JSON.stringify(stage));
  delete legacy.objects[0].visible;
  delete legacy.objects[0].locked;
  delete legacy.objects[0].opacity;
  const migrated = parseLocalStageValue(legacy);
  assert.equal(migrated.objects[0]!.visible, true);
  assert.equal(migrated.objects[0]!.locked, false);
  assert.equal(migrated.objects[0]!.opacity, 1);
  const explicit = parseLocalStageValue({
    ...stage,
    objects: [{ ...stage.objects[0]!, visible: false, locked: true, opacity: 0.35 }],
  });
  assert.deepEqual(parseLocalStageValue(JSON.parse(JSON.stringify(explicit))), explicit);
  assert.equal(sameLocalStage(stage, explicit), false);
  assert.deepEqual(sampleStage(stage, 3).objects[0]!.position, sampleStage(explicit, 3).objects[0]!.position);
  assert.deepEqual(editStageObjectAt(explicit, explicit.objects[0]!.id, 2, { name: "blocked" }), explicit);
  assert.deepEqual(editStageObjectPlacement(explicit, explicit.objects[0]!.id, {
    position: { x: 5, y: 0, z: 0 },
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
  }), explicit);
  assert.deepEqual(
    captureStagePreviewFrame(explicit, storedStagePreviewSource(explicit), 2).objects[0]!.keyframes,
    explicit.objects[0]!.keyframes,
  );
  for (const patch of [{ visible: 1 }, { locked: 0 }, { opacity: -0.1 }, { opacity: 1.1 }])
    assert.throws(() => parseLocalStageValue({ ...stage, objects: [{ ...stage.objects[0]!, ...patch }] }), /无效|invalid/i);
});
test("environment and lights default, migrate, round-trip, and reject invalid configuration", () => {
  const stage = createLocalStage();
  assert.deepEqual(stage.environment, { preset: "studio", groundColor: "#181818", groundVisible: true, exposure: 1, backgroundAsset: null });
  assert.deepEqual(stage.lights.map(({ id, intensity, position, castShadow }) => ({ id, intensity, position, castShadow })), [
    { id: "hemisphere", intensity: 2.4, position: { x: 0, y: 1, z: 0 }, castShadow: false },
    { id: "key", intensity: 3.5, position: { x: 5, y: 10, z: 6 }, castShadow: true },
    { id: "fill", intensity: 1.6, position: { x: -6, y: 5, z: -5 }, castShadow: false },
  ]);
  const legacy = JSON.parse(JSON.stringify(stage));
  delete legacy.environment;
  delete legacy.lights;
  const migrated = parseLocalStageValue(legacy);
  assert.deepEqual(migrated.environment, stage.environment);
  assert.deepEqual(migrated.lights, stage.lights);
  const explicit = parseLocalStageValue({
    ...stage,
    environment: { preset: "studio", groundColor: "#202020", groundVisible: false, exposure: 2.25, backgroundAsset: null },
    lights: stage.lights.map((light) => light.id === "key" ? { ...light, intensity: 4.2 } : light),
  });
  assert.deepEqual(parseLocalStageValue(JSON.parse(JSON.stringify(explicit))), explicit);
  const oldEnvironment = { ...explicit, environment: { preset: "studio", groundColor: "#202020", groundVisible: false } };
  assert.equal(parseLocalStageValue(oldEnvironment).environment.exposure, 1);
  assert.equal(sameLocalStage(stage, explicit), false);
  assert.deepEqual(sampleStage(stage, 3), sampleStage(explicit, 3));
  for (const invalid of [
    { environment: { ...stage.environment, preset: "sunset" } },
    { environment: { ...stage.environment, groundColor: "#fff" } },
    { environment: { ...stage.environment, exposure: -0.1 } },
    { environment: { ...stage.environment, exposure: 4.1 } },
    { environment: { ...stage.environment, backgroundAsset: {
      assetId: "00000000-0000-0000-0000-000000000001",
      revision: 1,
      fingerprint: `sha256:${"0".repeat(64)}`,
      kind: "file",
    } } },
    { lights: stage.lights.slice(0, 2) },
    { lights: stage.lights.map((light) => light.id === "key" ? { ...light, intensity: 11 } : light) },
    { lights: stage.lights.map((light) => light.id === "key" ? { ...light, color: "#fff" } : light) },
    { lights: stage.lights.map((light) => light.id === "key" ? { ...light, position: { x: 0, y: 0 } } : light) },
  ]) assert.throws(() => parseLocalStageValue({ ...stage, ...invalid }), /无效|invalid/i);
});
test("camera channels round-trip independently and a position edit does not touch target or focal length", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  const explicit = parseLocalStageValue({
    ...stage,
    cameras: [{
      ...camera,
      channels: {
        position: [{ id: "p", time: 2, value: { x: 8, y: 4, z: 6 } }],
        target: [{ id: "t", time: 2, value: { x: 1, y: 2, z: 0 } }],
        roll: [{ id: "u", time: 2, value: 0.4 }],
        focalLength: [{ id: "f", time: 2, value: 55 }],
      },
    }],
  });
  const roundTrip = parseLocalStageValue(JSON.parse(JSON.stringify(explicit)));
  assert.deepEqual(roundTrip.cameras[0]!.channels, explicit.cameras[0]!.channels);
  const edited = editStageCameraAt(explicit, "camera-1", 2, {
    position: { x: 10, y: 4, z: 6 },
  });
  const channels = edited.cameras[0]!.channels!;
  assert.equal(channels.position.at(-1)!.value.x, 10);
  assert.equal(edited.cameras[0]!.keyframes.at(-1)!.time, 2);
  assert.deepEqual(channels.target, explicit.cameras[0]!.channels!.target);
  assert.deepEqual(channels.roll, explicit.cameras[0]!.channels!.roll);
  assert.deepEqual(channels.focalLength, explicit.cameras[0]!.channels!.focalLength);
});

test("camera and viewpoint endpoints have stable identities and independent edits", () => {
  const stage = createLocalStage();
  const camera = sampleStageCameraEndpoint(stage, "camera-1", "camera", 0);
  const viewpoint = sampleStageCameraEndpoint(stage, "camera-1", "viewpoint", 0);
  assert.equal(stageCameraEndpointId("camera-1", "camera"), "camera-1:camera");
  assert.equal(stageCameraEndpointId("camera-1", "viewpoint"), "camera-1:viewpoint");
  assert.deepEqual(camera, {
    id: "camera-1:camera",
    cameraId: "camera-1",
    kind: "camera",
    position: stage.cameras[0]!.pose.position,
  });
  assert.deepEqual(viewpoint, {
    id: "camera-1:viewpoint",
    cameraId: "camera-1",
    kind: "viewpoint",
    position: stage.cameras[0]!.pose.target,
  });

  const movedCamera = editStageCameraEndpointAt(
    stage,
    "camera-1",
    "camera",
    0,
    { x: 8, y: 4, z: 6 },
  );
  assert.deepEqual(sampleStageCamera(movedCamera, "camera-1", 0), {
    ...stage.cameras[0]!.pose,
    position: { x: 8, y: 4, z: 6 },
  });
  assert.deepEqual(
    sampleStageCameraEndpoint(movedCamera, "camera-1", "viewpoint", 0).position,
    viewpoint.position,
  );

  const movedViewpoint = editStageCameraEndpointAt(
    stage,
    "camera-1",
    "viewpoint",
    0,
    { x: 1, y: 2, z: 0 },
  );
  assert.deepEqual(sampleStageCamera(movedViewpoint, "camera-1", 0), {
    ...stage.cameras[0]!.pose,
    target: { x: 1, y: 2, z: 0 },
  });
  assert.deepEqual(
    sampleStageCameraEndpoint(movedViewpoint, "camera-1", "camera", 0).position,
    camera.position,
  );
  assert.throws(
    () =>
      editStageCameraEndpointAt(
        stage,
        "camera-1",
        "viewpoint",
        0,
        camera.position,
      ),
    /摄像机|camera/i,
  );
});

test("camera channels reject malformed values and old keyframes keep their sampled result", () => {
  const legacy = parseLocalStageValue(animatedStage());
  assert.equal(legacy.cameras[0]!.aspectRatio, "16:9");
  assert.equal(legacy.cameras[0]!.channels!.position.length, 2);
  assert.equal(sampleStage(legacy, 3).camera.position.x, 8);
  const oldV2 = createLocalStage();
  delete (oldV2.cameras[0] as { channels?: StageCameraChannels }).channels;
  const migratedV2 = parseLocalStageValue(oldV2);
  assert.deepEqual(migratedV2.cameras[0]!.channels, {
    position: [],
    target: [],
    roll: [],
    focalLength: [],
  });
  assert.equal(migratedV2.cameras[0]!.aspectRatio, "16:9");
  assert.throws(() => parseLocalStageValue({
    ...createLocalStage(),
    cameras: [{
      ...createLocalStage().cameras[0]!,
      channels: {
        position: [{ id: "p", time: 2, value: { x: 1, y: 2, z: 3 } }],
        target: [],
        roll: [],
        focalLength: [{ id: "f", time: 2, value: 0 }],
      },
    }],
  }), /摄像机|camera/i);
});
test("stage import rejects duplicate frame times, invalid geometry motion and degenerate cameras", () => {
  const raw = animatedStage();
  const person = raw.objects[0]!;
  const camera = raw.cameras[0]!;
  assert.throws(() => parseImportedStageValue({
    ...raw,
    objects: [{ ...person, keyframes: [...person.keyframes, { ...person.keyframes[0], id: "duplicate-time" }] }],
  }), /不能重复|duplicate/i);
  assert.throws(() => parseImportedStageValue({
    ...raw,
    objects: [{ ...person, kind: "box" }],
  }), /只有人物|only people/i);
  assert.throws(() => parseImportedStageValue({
    ...raw,
    cameras: [{ ...camera, pose: { ...camera.pose, target: camera.pose.position } }],
  }), /摄像机|camera/i);
});

test("editing one axis at the playhead preserves the other sampled axes and untouched tracks", () => {
  const stage = parseLocalStageValue(animatedStage());
  const at = sampleStage(stage, 3);
  const edited = editStageObjectAt(stage, "person", 3, {
    position: { ...at.objects[0]!.position, y: 4 },
  });
  assert.deepEqual(sampleStage(edited, 3).objects[0]!.position, {
    x: 3,
    y: 4,
    z: 0,
  });
  assert.deepEqual(sampleStage(edited, 0).objects[0]!.position, {
    x: 0,
    y: 0,
    z: 0,
  });
  assert.deepEqual(sampleStage(edited, 6).objects[0]!.position, {
    x: 6,
    y: 6,
    z: 0,
  });
  assert.deepEqual(edited.cameras, stage.cameras);
  const camera = sampleStageCamera(edited, "camera-1", 3);
  const cameraEdit = editStageCameraAt(edited, "camera-1", 3, {
    position: { ...camera.position, y: 5 },
  });
  assert.deepEqual(sampleStage(cameraEdit, 3).camera.position, {
    x: 8,
    y: 5,
    z: 7,
  });
  assert.deepEqual(cameraEdit.objects, edited.objects);
});

test("a document-level object edit at an off-frame time lands on the frame grid", () => {
  const stage = { ...stageWithPerson(), fps: 24 as const };
  const id = stage.objects[0]!.id;
  const edited = editStageObjectAt(stage, id, 2.317, {
    position: { x: 3, y: 0, z: 0 },
  });
  const times = edited.objects[0]!.keyframes.map((frame) => frame.time);
  assert.equal(times.length, 2);
  assert.ok(times.some((time) => Math.abs(time - 56 / 24) < 1e-9));
});

test("the first edit away from zero anchors the opening pose; unchanged orbit commits create no undo step", () => {
  const stage = stageWithPerson(),
    id = stage.objects[0]!.id;
  const moved = editStageObjectAt(stage, id, 4, {
    position: { x: 4, y: 2, z: 0 },
  });
  assert.deepEqual(sampleStage(moved, 0).objects[0]!.position, {
    x: 0,
    y: 0,
    z: 0,
  });
  assert.deepEqual(sampleStage(moved, 2).objects[0]!.position, {
    x: 2,
    y: 1,
    z: 0,
  });
  const camera = sampleStage(stage, 0).camera;
  assert.equal(
    editStageCameraAt(stage, stage.activeCameraId, 3, camera),
    stage,
  );
  const history = createStageHistory(stage);
  assert.equal(
    commitStageHistory(
      history,
      editStageCameraAt(stage, stage.activeCameraId, 3, camera),
    ),
    history,
  );
  const renamed = editStageObjectAt(moved, id, 2, { name: "改名" });
  assert.deepEqual(renamed.objects[0]!.position, moved.objects[0]!.position);
  assert.deepEqual(renamed.objects[0]!.keyframes, moved.objects[0]!.keyframes);
});

test("an orbit end within renderer float noise commits no camera edit", () => {
  const stage = createLocalStage();
  // setCamera round-trips the pose through the renderer's spherical camera
  // math, so an unchanged camera can read back one ulp away; that must stay
  // a no-op instead of authoring an epsilon pose with a keyframe.
  const camera = sampleStage(stage, 0).camera;
  const drifted = {
    ...camera,
    position: {
      x: camera.position.x + 1e-15,
      y: camera.position.y,
      z: camera.position.z,
    },
  };
  const history = createStageHistory(stage);
  assert.equal(
    commitStageHistory(
      history,
      editStageCameraAt(stage, stage.activeCameraId, 3, drifted),
    ),
    history,
  );
  // A real camera move still commits and anchors the opening pose.
  const moved = editStageCameraAt(stage, stage.activeCameraId, 3, {
    ...camera,
    position: { x: 6, y: camera.position.y, z: camera.position.z },
  });
  assert.notEqual(moved, stage);
  assert.equal(moved.cameras[0]!.keyframes.length, 2);
});

test("placement dragging rewrites the base transform without authoring keyframes", () => {
  const stage = stageWithPerson(),
    id = stage.objects[0]!.id;
  const placed = editStageObjectPlacement(stage, id, {
    position: { x: 3, y: 1, z: -2 },
    rotation: { x: 0, y: 1.2, z: 0 },
    scale: { x: 2, y: 2, z: 2 },
  });
  // Unlike a playhead edit, no anchor frame appears at t=0.
  assert.deepEqual(placed.objects[0]!.keyframes, []);
  assert.deepEqual(placed.objects[0]!.position, { x: 3, y: 1, z: -2 });
  assert.deepEqual(placed.objects[0]!.rotation, { x: 0, y: 1.2, z: 0 });
  assert.deepEqual(placed.objects[0]!.scale, { x: 2, y: 2, z: 2 });
  for (const at of [0, 2, stage.duration])
    assert.deepEqual(sampleStage(placed, at).objects[0]!.position, {
      x: 3,
      y: 1,
      z: -2,
    });
  assert.equal(
    editStageObjectPlacement(stage, "missing", {
      position: { x: 1, y: 1, z: 1 },
      rotation: { x: 0, y: 0, z: 0 },
      scale: { x: 1, y: 1, z: 1 },
    }),
    stage,
  );
  assert.throws(
    () =>
      editStageObjectPlacement(stage, id, {
        position: { x: 1, y: 1, z: 1 },
        rotation: { x: 0, y: 0, z: 0 },
        scale: { x: 0, y: 1, z: 1 },
      }),
    /无效/,
  );
});

test("placement on keyframed subjects changes only their base transform", () => {
  const stage = parseLocalStageValue(animatedStage());
  stage.objects.push({
    id: "box",
    kind: "box",
    name: "木箱",
    color: "#80c9c0",
    position: { x: 2, y: 0, z: 0 },
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
    visible: true,
    locked: false,
    opacity: 1,
    keyframes: [],
    motionClips: [],
  });
  const parsed = parseLocalStageValue(stage);
  const placed = editStageObjectPlacement(parsed, "person", {
    position: { x: 9, y: 1, z: 2 },
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
  });
  assert.deepEqual(placed.objects[0]!.keyframes, parsed.objects[0]!.keyframes);
  assert.deepEqual(placed.objects[0]!.position, { x: 9, y: 1, z: 2 });
  // The keyframed track still owns sampling; the base write stays UI-gated.
  assert.deepEqual(sampleStage(placed, 3).objects[0]!.position, {
    x: 3,
    y: 3,
    z: 0,
  });
  const other = editStageObjectPlacement(placed, "box", {
    position: { x: -1, y: 0, z: 4 },
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
  });
  assert.deepEqual(other.objects[0]!.keyframes, parsed.objects[0]!.keyframes);
  assert.deepEqual(other.objects[1]!.keyframes, []);
  assert.deepEqual(other.objects[1]!.position, { x: -1, y: 0, z: 4 });
});

test("current-frame capture and removal affect every sampled track, while history restores deleted objects and clips", () => {
  const stage = parseLocalStageValue(animatedStage());
  let history = createStageHistory(stage);
  history = commitStageHistory(history, captureStagePreviewFrame(stage, storedStagePreviewSource(stage), 3));
  assert.equal(history.present.objects[0]!.keyframes.length, 3);
  history = commitStageHistory(history, { ...history.present, objects: [] });
  const restored = navigateStageHistory(history, "undo");
  assert.equal(restored.present.objects[0]!.motionClips.length, 1);
  assert.equal(restored.present.objects[0]!.keyframes.length, 3);
  assert.equal(
    navigateStageHistory(restored, "redo").present.objects.length,
    0,
  );
  let edited = restored.present;
  for (const track of projectStageTimeline(edited).tracks) {
    const target = stageTimelineKeyframeTarget(track);
    const point = track.points.find(key => key.time === 3);
    if (target && point) edited = removeStageTimelineKeyframe(edited, { ...target, pointId: point.id });
  }
  const branched = commitStageHistory(restored, edited);
  assert.equal(branched.future.length, 0);
  assert.equal(branched.present.objects[0]!.keyframes.length, 2);
  assert.equal(branched.present.cameras[0]!.keyframes.length, 2);
  assert.equal(
    commitStageHistory(branched, structuredClone(branched.present)),
    branched,
  );
});

test("consecutive action clips switch exactly at boundaries, restart phase and leave gaps idle", () => {
  const stage = stageWithPerson();
  stage.objects[0]!.motionClips = [
    {
      id: "walk",
      start: 0,
      duration: 2,
      motion: { preset: "walk", speed: 1, amount: 1 },
    },
    {
      id: "wave",
      start: 2,
      duration: 2,
      motion: { preset: "wave", speed: 2, amount: 0.5 },
    },
  ];
  const parsed = parseLocalStageValue(stage);
  assert.equal(sampleStage(parsed, 1.999).objects[0]!.motion?.preset, "walk");
  assert.equal(sampleStage(parsed, 2).objects[0]!.motion?.preset, "wave");
  assert.equal(sampleStage(parsed, 2).objects[0]!.motionTime, 0);
  const sample = sampleStage(parsed, 2.125).objects[0]!;
  assert.deepEqual(
    sampleJointPose(sample.motion, sample.motionTime),
    sampleJointPose({ preset: "wave", speed: 2, amount: 0.5 }, 0.125),
  );
  assert.equal(sampleStage(parsed, 4).objects[0]!.motion, undefined);
  assert.ok(Object.values(sampleJointPose(undefined, 0)).every((v) => v === 0));
  const changed = structuredClone(parsed);
  changed.objects[0]!.motionClips[1]!.motion.speed = 3;
  assert.equal(sameLocalStage(parsed, changed), false);
});

test("clips reject overlaps, invalid rates, negative times and non-character owners", () => {
  const stage = stageWithPerson();
  const clip = {
    id: "a",
    start: 0,
    duration: 2,
    motion: { preset: "walk", speed: 1, amount: 1 },
  };
  for (const clips of [
    [clip, { ...clip, id: "b", start: 1 }],
    [{ ...clip, start: -1 }],
    [{ ...clip, duration: 0 }],
    [{ ...clip, motion: { ...clip.motion, speed: 0 } }],
    [{ ...clip, motion: { ...clip.motion, preset: "missing" } }],
  ])
    assert.throws(() =>
      parseLocalStageValue({
        ...stage,
        objects: [{ ...stage.objects[0], motionClips: clips }],
      }),
    );
  const invalid = { ...stage, objects: [{ ...stage.objects[0], kind: "box", motionClips: [clip] }] };
  assert.throws(() => parseImportedStageValue(invalid), /只有人物/);
  const stored = parseLocalStageValue(invalid);
  assert.deepEqual(stored.objects[0]!.motionClips, [clip]);
  const repaired = editStageObjectAt(stored, stored.objects[0]!.id, 0, { motionClips: [] });
  assert.deepEqual(parseImportedStageValue(repaired).objects[0]!.motionClips, []);
});

test("storyboard hard cuts use independent camera animation, hold the last frame, and share JSON/MP4 sample semantics", () => {
  let stage = createLocalStage();
  stage.cameras.push({
    id: "b",
    name: "反打",
    pose: { ...defaultStageCamera(), position: { x: -5, y: 3.5, z: 7 } },
    keyframes: [],
  });
  stage = editStageCameraAt(stage, "camera-1", 0, {
    position: { x: 1, y: 3.5, z: 7 },
  });
  stage = editStageCameraAt(stage, "camera-1", 6, {
    position: { x: 7, y: 3.5, z: 7 },
  });
  stage = editStageCameraAt(stage, "b", 0, {
    position: { x: -1, y: 3.5, z: 7 },
  });
  stage = editStageCameraAt(stage, "b", 6, {
    position: { x: -7, y: 3.5, z: 7 },
  });
  stage.cameraSource = "storyboard";
  stage.shots = [
    { id: "first", cameraId: "camera-1", start: 0, duration: 2 },
    { id: "reverse", cameraId: "b", start: 2, duration: 4 },
  ];
  const reloaded = parseLocalStageValue(JSON.parse(JSON.stringify(stage)));
  assert.equal(sampleStage(reloaded, 2 - 1 / 30).cameraId, "camera-1");
  assert.equal(sampleStage(reloaded, 2).cameraId, "b");
  assert.equal(sampleStage(reloaded, 2).camera.position.x, -3);
  assert.equal(sampleStage(reloaded, 6).camera.position.x, -7);
  assert.equal(
    sampleStage({ ...reloaded, cameraSource: "camera" }, 3).cameraId,
    "camera-1",
  );
  assert.equal(
    sampleStage({ ...reloaded, shots: [reloaded.shots[1]!] }, 1).cameraId,
    "camera-1",
  );
  for (const at of [0, 1 / 30, 1.99, 2, 3, 5.99])
    assert.deepEqual(sampleStage(reloaded, at), sampleStage(stage, at));
  assert.equal(sameLocalStage(stage, reloaded), true);
  assert.equal(
    sameLocalStage(stage, { ...reloaded, cameraSource: "camera" }),
    false,
  );
});

test("adding a camera makes it the active camera without changing the playback source", () => {
  const storyboard: LocalStageDocument = {
    ...createLocalStage(),
    cameraSource: "storyboard",
    shots: [{ id: "shot", cameraId: "camera-1", start: 0, duration: 2 }],
  };
  const camera: LocalStageDocument = {
    ...createLocalStage(),
    cameraSource: "camera",
  };
  for (const stage of [storyboard, camera]) {
    const next = stageWithCamera(stage, {
      id: "camera-2",
      name: "反打",
      pose: defaultStageCamera(),
      keyframes: [],
    });
    assert.equal(next.activeCameraId, "camera-2");
    assert.equal(next.cameraSource, stage.cameraSource);
  }
});

test("adding a camera appends the rig with its identity, pose and moves and still validates the document", () => {
  const stage = createLocalStage();
  const rig: StageCameraRig = {
    id: "camera-2",
    name: "反打",
    pose: {
      position: { x: -5, y: 0, z: 10 },
      target: { x: 0, y: 0, z: 0 },
      fov: 45,
    },
    keyframes: [],
    moveClips: [
      {
        id: "move-1",
        name: "",
        presetId: "push-in",
        algorithmVersion: 1,
        start: 1,
        duration: 2,
        startingPose: {
          position: { x: -5, y: 0, z: 10 },
          target: { x: 0, y: 0, z: 0 },
          fov: 45,
        },
        parameters: { distance: 4 },
      },
    ],
  };
  const next = stageWithCamera(stage, rig);
  const appended = next.cameras.at(-1)!;
  assert.equal(next.cameras.length, stage.cameras.length + 1);
  assert.equal(appended.id, rig.id);
  assert.equal(appended.name, rig.name);
  assert.deepEqual(appended.pose, rig.pose);
  assert.deepEqual(appended.moveClips, rig.moveClips);
  assert.throws(() => stageWithCamera(next, rig), /摄像机/);
});

test("camera and storyboard persistence rejects dangling IDs, duplicate camera IDs and overlapping cuts", () => {
  const stage = createLocalStage();
  const shot = {
    id: "a",
    cameraId: stage.activeCameraId,
    start: 0,
    duration: 2,
  };
  assert.throws(
    () => parseLocalStageValue({ ...stage, cameras: [] }),
    /摄像机/,
  );
  assert.throws(
    () =>
      parseLocalStageValue({
        ...stage,
        cameras: [stage.cameras[0], stage.cameras[0]],
      }),
    /摄像机/,
  );
  assert.throws(
    () => parseLocalStageValue({ ...stage, activeCameraId: "missing" }),
    /摄像机/,
  );
  assert.throws(
    () =>
      parseLocalStageValue({
        ...stage,
        shots: [{ ...shot, cameraId: "missing" }],
      }),
    /分镜/,
  );
  assert.throws(
    () =>
      parseLocalStageValue({
        ...stage,
        shots: [shot, { ...shot, id: "b", start: 1 }],
      }),
    /重叠/,
  );
  assert.throws(
    () => parseLocalStageValue({ ...stage, shots: [{ ...shot, start: 5 }] }),
    /时长/,
  );
});

test("supported preview and output frames have one exact aspect with even encoder dimensions", () => {
  for (const ratio of STAGE_RATIOS) {
    const { width, height } = stageOutputSize(ratio),
      [w, h] = ratio.split(":").map(Number);
    // Even encoder dimensions cannot express every ratio exactly
    // (2.39:1 lands on 1280x536); keep the aspect within one percent.
    assert.ok(Math.abs(width / height - w! / h!) < 0.01);
    assert.equal(width % 2, 0);
    assert.equal(height % 2, 0);
    assert.equal(Math.max(width, height), 1280);
    const narrowWidth = 270;
    assert.equal(
      narrowWidth / ((narrowWidth * height) / width),
      width / height,
    );
  }
  assert.throws(() =>
    parseLocalStageValue({ ...createLocalStage(), aspectRatio: "0:1" }),
  );
});

test("motion presets pick imported clips by contained name hints, clip order first", () => {
  assert.deepEqual(
    Object.keys(STAGE_ANIMATION_HINTS).sort(),
    Object.keys(STAGE_MOTIONS).sort(),
  );
  const clips = [
    { name: "mixamo.com" },
    { name: "Standing_Idle" },
    { name: "Walk Forward" },
  ];
  assert.equal(selectStageAnimation(clips, "walk")!.name, "Walk Forward");
  assert.equal(selectStageAnimation(clips, "idle")!.name, "Standing_Idle");
  assert.equal(selectStageAnimation([{ name: "WALK" }], "walk")!.name, "WALK");
  assert.equal(selectStageAnimation(clips, "run")!.name, "mixamo.com");
  assert.equal(selectStageAnimation([], "walk"), undefined);
  const ordered = [{ name: "Walking_slow" }, { name: "Walk_fast" }];
  assert.equal(
    selectStageAnimation(ordered, "walk")!.name,
    "Walking_slow",
  );
});

test("the production canvas boundary persists the full edited stage and its changes participate in canvas undo", async () => {
  const { createDocument, createNode } = await import("../../../apps/web/src/features/providers/model.ts");
  const { serializeDocument, parseDocument } =
    await import("../../../apps/web/src/features/canvas/storage.ts");
  const { createHistory, recordChange, undo, redo } =
    await import("../../../apps/web/src/features/canvas/history.ts");
  const node = createNode("external");
  const stage = parseLocalStageValue(animatedStage());
  stage.cameras.push({
    id: "second",
    name: "侧面",
    aspectRatio: "16:9",
    pose: { ...defaultStageCamera(), position: { x: -5, y: 4, z: 0 } },
    channels: { position: [], target: [], roll: [], focalLength: [] },
    keyframes: [],
  });
  stage.cameraSource = "storyboard";
  stage.aspectRatio = "9:16";
  stage.shots = [{ id: "cut", cameraId: "second", start: 2, duration: 4 }];
  const document = { ...createDocument(), nodes: [node] };
  const edited = {
    ...document,
    nodes: [{ ...node, data: { ...node.data, localStage: stage } }],
  };
  const encoded = serializeDocument(edited);
  assert.ok(encoded.ok);
  if (!encoded.ok) return;
  const decoded = parseDocument(encoded.value);
  assert.ok(decoded.ok);
  if (!decoded.ok) return;
  assert.deepEqual(decoded.value.nodes[0]!.data.localStage, stage);
  const history = recordChange(createHistory(document), decoded.value);
  assert.equal(history.past.length, 1);
  assert.deepEqual(undo(history).present, document);
  assert.deepEqual(redo(undo(history)).present, decoded.value);
  const unsupported = parseDocument({
    ...document,
    nodes: [{ ...node, data: { ...node.data, localStage: { ...stage, version: 1 } } }],
  });
  assert.equal(unsupported.ok, false);
  if (!unsupported.ok) assert.match(unsupported.error.message, /版本|version/i);
});

test("Storyboard export uses absolute time for arbitrary cuts and stops at the last block", () => {
  const base = parseLocalStageValue({
    ...createLocalStage(),
    duration: 8,
    activeCameraId: "b",
    cameras: [
      {
        id: "camera-1",
        name: "Camera 1",
        pose: defaultStageCamera(),
        keyframes: [],
      },
      {
        id: "b",
        name: "Camera B",
        pose: defaultStageCamera(),
        keyframes: [],
      },
    ],
    shots: [
      { id: "first", cameraId: "camera-1", start: 0, duration: 1.667 },
      { id: "middle", cameraId: "b", start: 1.667, duration: 0.418 },
      { id: "last", cameraId: "camera-1", start: 2.085, duration: 1.116 },
    ],
  });
  const opening = editStageCameraAt(base, "camera-1", 0, { position: { x: 1, y: 3.5, z: 7 } });
  const stage = editStageCameraAt(opening, "camera-1", 4, { position: { x: 5, y: 3.5, z: 7 } });
  const plan = stageExportPlan(stage, { kind: "storyboard" });
  assert.equal(plan.duration, 3.201);
  for (const [fps, firstCut, secondCut] of [
    [24, 41, 51], [25, 42, 53], [30, 51, 63], [50, 84, 105], [60, 101, 126],
  ]) {
    const cameraAt = (frame: number) => plan.sampleAt(frame / fps).cameraId;
    assert.equal(cameraAt(firstCut - 1), "camera-1", `first cut at ${fps} fps`);
    assert.equal(cameraAt(firstCut), "b");
    assert.equal(cameraAt(secondCut - 1), "b");
    assert.equal(cameraAt(secondCut), "camera-1");
  }
  assert.equal(plan.sampleAt(1.667).cameraId, "b");
  assert.equal(plan.sampleAt(3.201).cameraId, "camera-1");
  assert.equal(plan.sampleAt(2.5).camera.position.x, 3.5,
    "the repeated camera keeps advancing through its original animation");
  assert.equal(plan.sampleAt(8).cameraId, "camera-1");
  assert.equal(stage.cameraSource, "camera");
  assert.deepEqual(stage.shots.map((shot) => shot.start), [0, 1.667, 2.085]);
  assert.throws(
    () => stageExportPlan({ ...stage, shots: [stage.shots[1]!] }, { kind: "storyboard" }),
    /start at 0|留空/,
  );
});

test("export plans pin one camera for the whole document and validate the source", () => {
  const stage = parseLocalStageValue({
    ...createLocalStage(),
    duration: 5,
    cameras: [
      {
        id: "camera-1",
        name: "Camera 1",
        pose: defaultStageCamera(),
        keyframes: [],
      },
      {
        id: "b",
        name: "Camera B",
        pose: defaultStageCamera(),
        keyframes: [],
      },
    ],
    cameraSource: "storyboard",
    shots: [{ id: "only", cameraId: "b", start: 0, duration: 5 }],
  });
  const plan = stageExportPlan(stage, { kind: "camera", cameraId: "camera-1" });
  assert.equal(plan.duration, 5);
  assert.equal(plan.sampleAt(4.2).cameraId, "camera-1");
  assert.throws(() => stageExportPlan(stage, { kind: "camera", cameraId: "nope" }), /camera|摄像机/);
  assert.throws(
    () =>
      stageExportPlan(parseLocalStageValue(createLocalStage()), { kind: "storyboard" }),
    /shot|分镜/,
  );
});

test("capturing a keyframe normalizes legacy unkeyed frames instead of dropping them", () => {
  const stage = parseLocalStageValue(animatedStage());
  const frames = stage.objects[0]!.keyframes;
  assert.ok(frames.length >= 2, "the document keeps unkeyed frames");
  assert.ok(frames.every((frame) => !frame.keyedChannels));
  const captured = captureStagePreviewFrame(stage, storedStagePreviewSource(stage), 3);
  const mixed = captured.objects[0]!.keyframes;
  assert.equal(mixed.length, frames.length + 1);
  assert.ok(
    mixed.every(
      (frame) =>
        frame.keyedChannels?.includes("position") &&
        frame.keyedChannels?.includes("rotation") &&
        frame.keyedChannels?.includes("scale"),
    ),
    "mixed legacy frames are stamped fully keyed",
  );
  // The legacy end frame must still drive sampling after the capture; a
  // dropped legacy frame would collapse the animation to the capture pose.
  assert.deepEqual(
    sampleStage(captured, 6).objects[0]!.position,
    sampleStage(stage, 6).objects[0]!.position,
  );
});

test("capturing a preview at an off-frame time records every key on the frame grid", () => {
  const stage = { ...stageWithPerson(), fps: 24 as const };
  const captured = captureStagePreviewFrame(stage, storedStagePreviewSource(stage), 2.317);
  const objectTimes = captured.objects[0]!.keyframes.map((frame) => frame.time);
  const channels = captured.cameras[0]!.channels!;
  const cameraTimes = [
    channels.position,
    channels.target,
    channels.roll,
    channels.focalLength,
  ].flatMap((frames) => frames.map((frame) => frame.time));
  assert.equal(objectTimes.length, 1);
  assert.equal(cameraTimes.length, 4);
  for (const time of [...objectTimes, ...cameraTimes]) {
    assert.ok(Math.abs(time - 56 / 24) < 1e-9);
  }
});

// --- Continuous Storyboard: the stored parser stays lenient; one explicit validator guards writes ---

const CAMERA = "camera-1";

function block(id: string, start: number, duration: number, cameraId = CAMERA): StageShot {
  return { id, cameraId, start, duration };
}

/** A stage as the domain layer holds it, bypassing the stored parser's own shot checks. */
function stageOf(shots: StageShot[], duration = 6): LocalStageDocument {
  return { ...createLocalStage(), duration, shots };
}

test("the stored stage parser keeps sparse shots exactly as they were stored", () => {
  // Written before the continuity rule. Reading neither compacts, fills or rewrites the
  // gaps, nor normalizes the sub-millisecond times; only a write decides about them.
  const shots = [block("a", 1, 1), block("b", 4, 0.000412)];
  const sparse = parseLocalStageValue({ ...createLocalStage(), duration: 4.000412, shots });
  assert.deepEqual(sparse.shots, shots);
  assert.equal(sparse.duration, 4.000412);
  assert.deepEqual(
    parseLocalStageValue(JSON.parse(JSON.stringify(sparse))).shots,
    shots,
    "a save and reopen round trip leaves the stored values alone",
  );
  // The continuity rule is a separate, explicit check that a write boundary calls.
  assert.equal(stageStoryboardIssue(sparse), "storyboard_leading_gap");
});

test("the storyboard read model lists stored blocks, the end and why no block can follow", () => {
  const two = [block("block-a", 0, 2), block("block-b", 2, 2)];
  assert.deepEqual(readStageStoryboard(stageOf([])), {
    blocks: [],
    end: 0,
    canAppend: true,
    cannotAppendReason: null,
  });
  assert.deepEqual(readStageStoryboard(stageOf(two, 5)), {
    blocks: [
      { id: "block-a", cameraId: CAMERA, order: 0, start: 0, duration: 2 },
      { id: "block-b", cameraId: CAMERA, order: 1, start: 2, duration: 2 },
    ],
    end: 4,
    canAppend: true,
    cannotAppendReason: null,
  });
  // The track reaches the main duration, so no positive time remains.
  assert.deepEqual(readStageStoryboard(stageOf([...two, block("block-c", 4, 1)], 5)), {
    blocks: [
      { id: "block-a", cameraId: CAMERA, order: 0, start: 0, duration: 2 },
      { id: "block-b", cameraId: CAMERA, order: 1, start: 2, duration: 2 },
      { id: "block-c", cameraId: CAMERA, order: 2, start: 4, duration: 1 },
    ],
    end: 5,
    canAppend: false,
    cannotAppendReason: "storyboard_exhausted",
  });
  // A stored track that is not continuous is reported as it is, with the stable reason.
  assert.deepEqual(readStageStoryboard(stageOf([block("a", 1, 1), block("b", 4, 0.000412)])), {
    blocks: [
      { id: "a", cameraId: CAMERA, order: 0, start: 1, duration: 1 },
      { id: "b", cameraId: CAMERA, order: 1, start: 4, duration: 0.000412 },
    ],
    end: 4,
    canAppend: false,
    cannotAppendReason: "storyboard_leading_gap",
  });
  assert.doesNotThrow(() => readStageStoryboard(stageOf(two)));
});

test("the strict storyboard validator names the violation and explains it through the catalog", () => {
  // Resolving a key to itself keeps the assertion independent of the interface language.
  const keys: Translate = ((key: string) => key) as Translate;
  const continuous = stageOf([block("a", 0, 2), block("b", 2, 1.5)]);
  assert.equal(stageStoryboardIssue(continuous), null);
  assert.doesNotThrow(() => assertStageStoryboard(continuous, keys));
  for (const [shots, duration, issue] of [
    // Zero start; stored order is the edit order.
    [[block("a", 0.5, 2)], 6, "storyboard_leading_gap"],
    [[block("b", 2, 1), block("a", 0, 2)], 6, "storyboard_leading_gap"],
    // No gaps.
    [[block("a", 0, 1), block("b", 2, 1)], 6, "storyboard_internal_gap"],
    // No overlap.
    [[block("a", 0, 2), block("b", 1, 1)], 6, "storyboard_overlap"],
    // The end stays within the main duration.
    [[block("a", 0, 3), block("b", 3, 3)], 5, "storyboard_exceeds_duration"],
    // Every block references an existing camera and owns its identity.
    [[block("a", 0, 1, "camera-9")], 6, "storyboard_camera_unknown"],
    [[block("a", 0, 1), block("a", 1, 1)], 6, "storyboard_block_exists"],
    // Times are judged after millisecond normalization: 0.6 ms does not start at zero.
    [[block("a", 0.0006, 2)], 6, "storyboard_leading_gap"],
  ] as const) {
    const stage = stageOf([...shots], duration);
    assert.equal(stageStoryboardIssue(stage), issue);
    assert.throws(() => assertStageStoryboard(stage, keys), {
      message: stageStoryboardIssueMessageKey(issue),
    });
  }
  // Sub-millisecond input that normalizes to a continuous track passes.
  assert.equal(
    stageStoryboardIssue(stageOf([block("a", 0.0004, 1.2346), block("b", 1.235, 1)])),
    null,
  );
});

test("every stable storyboard reason is explained in both interface languages", () => {
  // Stable codes are business values and stay untranslated; only the catalog text changes.
  assert.ok(STAGE_STORYBOARD_ISSUES.includes("storyboard_exhausted"));
  for (const issue of STAGE_STORYBOARD_ISSUES) {
    const key = stageStoryboardIssueMessageKey(issue);
    const zh = translate("zh-CN", key);
    const en = translate("en-US", key);
    assert.notEqual(zh, key, `${issue} has no zh-CN catalog entry`);
    assert.notEqual(en, key, `${issue} has no en-US catalog entry`);
    assert.ok(!/[A-Za-z]{2,}/.test(zh), `${issue}: ${zh}`);
    assert.ok(!/[\u3400-\u9fff]/.test(en), `${issue}: ${en}`);
  }
});

/** The `storyboard_*` issue codes the generated TypeScript contract publishes. */
function contractStoryboardIssueCodes(): string[] {
  const source = readFileSync(
    new URL("../../../apps/web/src/contracts/generated.ts", import.meta.url),
    "utf8",
  );
  const declaration = source.match(
    /^export interface ContractIssue\b[^{\n]*\{[\s\S]*?^\}/m,
  )?.[0];
  assert.ok(declaration, "generated.ts declares the ContractIssue interface");
  const codes = declaration.match(/\bcode: ([^;]+);/)?.[1];
  assert.ok(codes, "ContractIssue lists its issue codes");
  return [...codes.matchAll(/"([^"]+)"/g)]
    .map((match) => match[1]!)
    .filter((code) => code.startsWith("storyboard_"));
}

test("the frontend storyboard reasons are exactly the storyboard codes of the generated contract", () => {
  // The generated contract is the source of truth. A backend code the frontend
  // list lacks, or a list entry the backend does not know, fails here and the build.
  assert.deepEqual(
    [...STAGE_STORYBOARD_ISSUES].sort(),
    contractStoryboardIssueCodes().sort(),
  );
});

// --- Merging a block the server already stored into the latest draft ---

const keyOnly: Translate = ((key: string) => key) as Translate;

test("a block the server stored merges into the latest draft exactly as it was stored", () => {
  // The server computed the start and the duration; the draft only receives them.
  const draft = parseLocalStageValue({
    ...createLocalStage(),
    shots: [block("a", 0, 2), block("b", 2, 2)],
  });
  const stored = block("c", 4, 1.5);
  const merged = mergeStageStoryboardBlock(draft, stored);
  assert.deepEqual(merged.shots, [...draft.shots, stored]);
  // A repeated camera is another block, never a merge with the earlier one.
  assert.deepEqual(
    mergeStageStoryboardBlock(draft, block("again", 4, 1)).shots.map(
      (shot) => shot.id,
    ),
    ["a", "b", "again"],
  );
  // The draft that was handed in stays as it was.
  assert.deepEqual(draft.shots, [block("a", 0, 2), block("b", 2, 2)]);
  assert.equal(stageStoryboardIssue(merged), null);
});

test("a stored block merges onto the draft as it is now, not as it was when the command was sent", () => {
  // The user kept editing after the add was sent: the stage is longer and its
  // background changed. Those edits survive and the block still lands at the tail.
  const draft = stageOf([block("a", 0, 2)], 6);
  const latest = { ...draft, duration: 9, background: "#101010" };
  const merged = mergeStageStoryboardBlock(latest, block("b", 2, 2));
  assert.deepEqual(merged.shots, [block("a", 0, 2), block("b", 2, 2)]);
  assert.equal(merged.duration, 9);
  assert.equal(merged.background, "#101010");
  assert.deepEqual(draft.shots, [block("a", 0, 2)]);
});

test("a merge that would leave the draft invalid is refused with the reason and merges nothing", () => {
  const draft = stageOf([block("a", 0, 2)]);
  const refusals: [LocalStageDocument, StageShot, StageStoryboardIssue][] = [
    // The main timeline was shortened below the block's end while the command was in flight.
    [{ ...draft, duration: 3 }, block("b", 2, 2), "storyboard_exceeds_duration"],
    // The draft gained a block of the same identity, or a block over the same time.
    [
      { ...draft, shots: [...draft.shots, block("b", 2, 1)] },
      block("b", 3, 2),
      "storyboard_block_exists",
    ],
    [
      { ...draft, shots: [...draft.shots, block("c", 2, 1)] },
      block("b", 2, 2),
      "storyboard_overlap",
    ],
    // The referenced camera no longer exists in the draft.
    [draft, block("b", 2, 2, "camera-removed"), "storyboard_camera_unknown"],
  ];
  for (const [latest, stored, issue] of refusals) {
    const before = structuredClone(latest);
    assert.throws(
      () => mergeStageStoryboardBlock(latest, stored, keyOnly),
      { message: stageStoryboardIssueMessageKey(issue) },
      issue,
    );
    // A refused merge leaves the draft it was handed exactly as it was.
    assert.deepEqual(latest, before, issue);
  }
});

test("blocks laid out in another order start from zero, each where the one before it ends", () => {
  // A lasts two seconds, B one and C two. Carried behind C, B is let in third, four
  // seconds in; every block keeps its camera and its length.
  const shots = [block("a", 0, 2), block("b", 2, 1, "camera-2"), block("c", 3, 2)];
  const laid = packStageStoryboard(shots, ["a", "c", "b"]).map(
    ({ id, cameraId, start, duration }) => [id, cameraId, start, duration],
  );
  assert.deepEqual(laid, [
    ["a", CAMERA, 0, 2],
    ["c", CAMERA, 2, 2],
    ["b", "camera-2", 4, 1],
  ]);
});

test("the order the Storyboard already has leaves every block where it was", () => {
  // Let go where the order would not change: the blocks keep the starts they store.
  const shots = [block("a", 0, 2), block("b", 2, 1, "camera-2"), block("c", 3, 2)];
  assert.deepEqual(packStageStoryboard(shots, ["a", "b", "c"]), shots);
  // The Storyboard handed in is read, never rewritten.
  assert.deepEqual(shots.map(({ start }) => start), [0, 2, 3]);
});

test("storyboard times and verdicts match the Python service case for case", () => {
  // The same fixture drives tests/test_creation_director.py. Expected values follow from
  // the written rule (JavaScript Math.round semantics on value * 1000); they were not
  // recorded from either implementation.
  const fixture = JSON.parse(
    readFileSync(new URL("../../fixtures/director-storyboard.json", import.meta.url), "utf8"),
  ) as {
    times: { value: number; normalized: number }[];
    tracks: {
      name: string;
      duration: number;
      shots: [string, string, number, number][];
      issue: string | null;
      end: number;
      canAppend: boolean;
      cannotAppendReason: string | null;
    }[];
  };
  for (const { value, normalized } of fixture.times) {
    assert.equal(normalizeStoryboardTime(value), normalized, `normalize ${value}`);
  }
  for (const track of fixture.tracks) {
    const stage = stageOf(
      track.shots.map(([id, cameraId, start, duration]) => ({ id, cameraId, start, duration })),
      track.duration,
    );
    assert.equal(stageStoryboardIssue(stage), track.issue, track.name);
    assert.deepEqual(readStageStoryboard(stage), {
      blocks: track.shots.map(([id, cameraId, start, duration], order) => ({
        id,
        cameraId,
        order,
        start,
        duration,
      })),
      end: track.end,
      canAppend: track.canAppend,
      cannotAppendReason: track.cannotAppendReason,
    }, track.name);
  }
});

test("blocks laid out in another order match the Python service case for case", () => {
  // The same fixture drives tests/test_creation_director.py, where the shared command
  // is also made to store each case. Expected values follow from the written rule,
  // each start being the millisecond-normalized sum of the lengths before it; they
  // were not recorded from either implementation.
  const fixture = JSON.parse(
    readFileSync(new URL("../../fixtures/director-storyboard.json", import.meta.url), "utf8"),
  ) as {
    reorders: {
      name: string;
      duration: number;
      shots: [string, string, number, number][];
      order: string[];
      laid: [string, string, number, number][];
      end: number;
    }[];
  };
  for (const { name, duration, shots, order, laid, end } of fixture.reorders) {
    const packed = packStageStoryboard(
      shots.map(([id, cameraId, start, span]) => ({ id, cameraId, start, duration: span })),
      order,
    );
    // Every block keeps its identity, its camera and its length, and starts where the
    // one before it ends.
    assert.deepEqual(
      packed.map(({ id, cameraId, start, duration: span }) => [id, cameraId, start, span]),
      laid,
      name,
    );
    const stage = stageOf(packed, duration);
    assert.equal(stageStoryboardIssue(stage), null, `${name}: laid out, the track is continuous`);
    assert.equal(readStageStoryboard(stage).end, end, `${name}: where the last block ends`);
  }
});

// --- Preview source: which block owns a time, independent of what the stage stores ---

test("the block under a time: a shared boundary belongs to the block on its right", () => {
  const stage = stageOf([block("a", 0, 2), block("b", 2, 2)]);
  assert.equal(stageStoryboardBlockAt(stage, 0)?.id, "a");
  assert.equal(stageStoryboardBlockAt(stage, 1.5)?.id, "a");
  assert.equal(stageStoryboardBlockAt(stage, 2 - 1 / 30)?.id, "a");
  assert.equal(stageStoryboardBlockAt(stage, 2)?.id, "b");
  assert.equal(stageStoryboardBlockAt(stage, 3.5)?.id, "b");
});

test("the exact final Storyboard endpoint belongs to the last block", () => {
  const stage = stageOf([block("a", 0, 2), block("b", 2, 2)], 6);
  assert.equal(stageStoryboardBlockAt(stage, 4 - 1 / 30)?.id, "b");
  assert.equal(stageStoryboardBlockAt(stage, 4)?.id, "b");
});

test("no block owns a time before zero, after the Storyboard endpoint, or on an empty track", () => {
  const stage = stageOf([block("a", 0, 2), block("b", 2, 2)], 6);
  assert.equal(stageStoryboardBlockAt(stage, 4.001), null);
  assert.equal(
    stageStoryboardBlockAt(stage, 6),
    null,
    "the main duration is not the Storyboard endpoint",
  );
  assert.equal(stageStoryboardBlockAt(stage, -1), null);
  for (const at of [0, 2, 4, 6])
    assert.equal(stageStoryboardBlockAt(stageOf([]), at), null, `empty track at ${at}`);
});

test("a stored track that is not continuous answers with the block that contains the time", () => {
  // Written before the continuity rule. Reading it neither throws nor repairs the gaps.
  const shots = [block("a", 1, 1), block("b", 4, 0.5)];
  const sparse = parseLocalStageValue({ ...createLocalStage(), duration: 6, shots });
  assert.equal(stageStoryboardBlockAt(sparse, 0.5), null, "before the first block");
  assert.equal(stageStoryboardBlockAt(sparse, 1)?.id, "a");
  assert.equal(stageStoryboardBlockAt(sparse, 1.5)?.id, "a");
  assert.equal(stageStoryboardBlockAt(sparse, 2), null, "the gap between the blocks");
  assert.equal(stageStoryboardBlockAt(sparse, 3.9), null);
  assert.equal(stageStoryboardBlockAt(sparse, 4)?.id, "b");
  assert.equal(stageStoryboardBlockAt(sparse, 4.5)?.id, "b", "the final endpoint");
  assert.equal(stageStoryboardBlockAt(sparse, 5), null);
  assert.deepEqual(sparse.shots, shots, "nothing was repaired");
});

test("block ownership normalizes saved boundaries and keeps sample timestamps exact", () => {
  // Raw, the first block ends at 1.2346 and the next starts at 1.235; a millisecond track
  // has them meet at 1.235, so nothing falls between them.
  const stage = stageOf([block("a", 0, 1.2346), block("b", 1.235, 1)]);
  assert.equal(stageStoryboardBlockAt(stage, 1.2344)?.id, "a");
  assert.equal(
    stageStoryboardBlockAt(stage, 1.2349)?.id,
    "a",
    "1.2349 s is before the saved cut at 1.235",
  );
});

// --- What a preview shows: the camera follows the preview source, the scene follows the time ---

const WIDE = "wide";
const TIGHT = "tight";
const STORYBOARD = { kind: "storyboard" } as const;

/** Two cameras told apart by their field of view, and a two-block Storyboard over them. */
function previewStage(
  shots: StageShot[] = [block("a", 0, 2, WIDE), block("b", 2, 2, TIGHT)],
  duration = 6,
): LocalStageDocument {
  const rig = (id: string, name: string, fov: number) => ({
    id,
    name,
    aspectRatio: "16:9" as const,
    pose: { ...defaultStageCamera(), fov },
    keyframes: [],
  });
  return {
    ...stageOf(shots, duration),
    cameras: [rig(WIDE, "Wide", 70), rig(TIGHT, "Tight", 20)],
    activeCameraId: TIGHT,
    cameraSource: "camera",
  };
}

/** A person that walks from x = 0 to x = 6 over the six-second main timeline. */
function withWalker(stage: LocalStageDocument): LocalStageDocument {
  const pose = (x: number) => ({
    position: { x, y: 0, z: 0 },
    rotation: { x: 0, y: 0, z: 0 },
    scale: { x: 1, y: 1, z: 1 },
  });
  return {
    ...stage,
    objects: [
      {
        id: "walker",
        kind: "person",
        name: "Walker",
        color: "#a09af9",
        ...pose(0),
        visible: true,
        locked: false,
        opacity: 1,
        motionClips: [],
        keyframes: [
          { id: "k0", time: 0, value: pose(0) },
          { id: "k6", time: 6, value: pose(6) },
        ],
      },
    ],
  };
}

test("a Storyboard preview shows the camera of the block that owns the playhead", () => {
  const stage = previewStage();
  assert.equal(stagePreviewCameraId(stage, STORYBOARD, 0), WIDE);
  assert.equal(stagePreviewCameraId(stage, STORYBOARD, 1.5), WIDE);
  assert.equal(
    stagePreviewCameraId(stage, STORYBOARD, 2),
    TIGHT,
    "a shared boundary belongs to the block on its right",
  );
  assert.equal(stagePreviewCameraId(stage, STORYBOARD, 3.5), TIGHT);
});

test("after the Storyboard end a Storyboard preview stays on the last block's camera", () => {
  const stage = previewStage();
  assert.equal(stagePreviewCameraId(stage, STORYBOARD, 4), TIGHT, "the exact endpoint");
  assert.equal(stagePreviewCameraId(stage, STORYBOARD, 5.5), TIGHT, "beyond the endpoint");
  assert.equal(stagePreviewCameraId(stage, STORYBOARD, 6), TIGHT, "at the main duration");
});

test("after the Storyboard end the editing viewport continues to sample the live scene", () => {
  const tightening = editStageCameraAt(previewStage(), TIGHT, 0, { fov: 20 });
  const stage = withWalker(editStageCameraAt(tightening, TIGHT, 6, { fov: 50 }));
  const live = sampleStageEditingViewport(stage, STORYBOARD, 5.5);
  assert.equal(live.cameraId, TIGHT);
  assert.ok(Math.abs(live.camera.fov - 44.59747757296154) < 1e-9);
  assert.equal(live.objects[0]!.position.x, 5.5);
});

test("a preview pinned to a camera shows that camera at every time", () => {
  const stage = previewStage();
  const pinned = { kind: "camera", cameraId: WIDE } as const;
  for (const at of [0, 1.5, 2, 3.5, 4, 5.5, 6])
    assert.equal(stagePreviewCameraId(stage, pinned, at), WIDE, `at ${at}`);
  // A camera that no longer exists uses the selector fallback.
  assert.equal(
    stagePreviewCameraId(stage, { kind: "camera", cameraId: "removed" }, 1),
    WIDE,
  );
  // Nor does a block whose camera is gone.
  assert.equal(
    stagePreviewCameraId(previewStage([block("a", 0, 2, "removed")]), STORYBOARD, 1),
    null,
  );
});

test("a preview source that names nothing resolves to the first existing camera", () => {
  // A Storyboard with no blocks has no camera to show.
  assert.deepEqual(resolveStagePreviewSource(previewStage([]), STORYBOARD), {
    kind: "camera",
    cameraId: WIDE,
  });
  // Nor does a camera that no longer exists.
  assert.deepEqual(
    resolveStagePreviewSource(previewStage(), { kind: "camera", cameraId: "removed" }),
    { kind: "camera", cameraId: WIDE },
  );
  // A source that names a camera is kept exactly as it was chosen.
  assert.equal(resolveStagePreviewSource(previewStage(), STORYBOARD), STORYBOARD);
  assert.equal(
    resolveStagePreviewSource(previewStage(), { kind: "camera", cameraId: TIGHT })?.kind,
    "camera",
  );
});

test("the fallback is not sticky: a choice applies again by itself once it names something", () => {
  const choice = { kind: "camera", cameraId: TIGHT } as const;
  const wideOnly = { ...previewStage([]), cameras: previewStage().cameras.slice(0, 1) };
  // The chosen camera is gone, so the preview resolves to the first camera.
  assert.deepEqual(resolveStagePreviewSource(wideOnly, choice), {
    kind: "camera",
    cameraId: WIDE,
  });
  // An undo brings the camera back, and with it the choice: the same source, not a copy.
  assert.equal(resolveStagePreviewSource(previewStage([]), choice), choice);
  // The same when the Storyboard loses and regains its last block.
  assert.deepEqual(resolveStagePreviewSource(previewStage([]), STORYBOARD), {
    kind: "camera",
    cameraId: WIDE,
  });
  assert.equal(resolveStagePreviewSource(previewStage(), STORYBOARD), STORYBOARD);
  // A stage without a camera has nothing to resolve to, so nothing is invented.
  const noCameras = { ...previewStage([]), cameras: [] };
  assert.equal(resolveStagePreviewSource(noCameras, choice), choice);
  assert.equal(resolveStagePreviewSource(noCameras, STORYBOARD), STORYBOARD);
});

test("a Storyboard preview samples the camera of the block under the playhead", () => {
  const stage = previewStage();
  const at = (time: number) => sampleStagePreview(stage, STORYBOARD, time);
  assert.equal(at(1.5).cameraId, WIDE);
  assert.equal(at(3).cameraId, TIGHT);
  // With the pose that camera has at the playhead.
  assert.deepEqual(at(1.5).camera, sampleStageCamera(stage, WIDE, 1.5));
  assert.deepEqual(at(3).camera, sampleStageCamera(stage, TIGHT, 3));
  assert.equal(at(1.5).camera.fov, 70);
  assert.equal(at(3).camera.fov, 20);
});

test("after the Storyboard end the preview holds the last sampled camera and scene", () => {
  const tightening = editStageCameraAt(previewStage(), TIGHT, 0, { fov: 20 });
  const stage = withWalker(editStageCameraAt(tightening, TIGHT, 6, { fov: 50 }));
  const endpoint = sampleStagePreview(stage, STORYBOARD, 4);
  assert.equal(endpoint.cameraId, TIGHT);
  assert.ok(Math.abs(endpoint.camera.fov - 33.5241695856723) < 1e-9);
  assert.equal(endpoint.objects[0]!.position.x, 4);
  for (const at of [4.25, 5.5, 6])
    assert.deepEqual(sampleStagePreview(stage, STORYBOARD, at), endpoint);
});

test("a preview pinned to a camera ignores the Storyboard and shows the scene at the playhead", () => {
  const stage = withWalker(previewStage());
  const pinned = { kind: "camera", cameraId: WIDE } as const;
  // Under both blocks, at the Storyboard end and past it.
  for (const at of [1.5, 3, 4, 5.5]) {
    const sample = sampleStagePreview(stage, pinned, at);
    assert.equal(sample.cameraId, WIDE, `the camera at ${at}`);
    assert.deepEqual(sample.camera, sampleStageCamera(stage, WIDE, at));
    assert.equal(sample.objects[0]!.position.x, at, `the scene at ${at}`);
  }
});

test("the preview scene is the scene the stored sampler draws at the same time", () => {
  const stage = withWalker(previewStage());
  for (const source of [STORYBOARD, { kind: "camera", cameraId: WIDE } as const])
    for (const at of [0, 1.5, 3, 4])
      assert.deepEqual(
        sampleStagePreview(stage, source, at).objects,
        sampleStage(stage, at).objects,
        `${source.kind} at ${at}`,
      );
});

test("a preview source that names nothing shows the first existing camera", () => {
  assert.equal(
    sampleStagePreview(previewStage([]), STORYBOARD, 1).cameraId,
    WIDE,
    "a Storyboard with no blocks",
  );
  assert.equal(
    sampleStagePreview(previewStage(), { kind: "camera", cameraId: "removed" }, 3).cameraId,
    WIDE,
    "a camera that no longer exists",
  );
});

test("the preview never reads the source the stage stores", () => {
  const stage = withWalker(previewStage());
  const blind = {
    ...stage,
    get cameraSource(): never {
      throw new Error("read the stored cameraSource");
    },
    get activeCameraId(): never {
      throw new Error("read the stored activeCameraId");
    },
  };
  for (const source of [
    STORYBOARD,
    { kind: "camera", cameraId: WIDE } as const,
    { kind: "camera", cameraId: "removed" } as const,
  ])
    for (const at of [0, 1.5, 2, 3, 4, 5.5, 6])
      assert.doesNotThrow(() => sampleStagePreview(blind, source, at));
  // The stored sampler does read them, which shows the trap is live.
  assert.throws(() => sampleStage(blind, 1.5), /stored cameraSource/);
});

test("the preview a stage opens with is read from what the document stores", () => {
  // A stored camera source opens on the stored active camera.
  assert.deepEqual(storedStagePreviewSource(previewStage()), {
    kind: "camera",
    cameraId: TIGHT,
  });
  assert.deepEqual(
    storedStagePreviewSource({ ...previewStage(), activeCameraId: WIDE }),
    { kind: "camera", cameraId: WIDE },
  );
  // A stored Storyboard source opens on the Storyboard.
  assert.deepEqual(
    storedStagePreviewSource({ ...previewStage(), cameraSource: "storyboard" }),
    STORYBOARD,
  );
  // Reading it leaves the document as it is.
  const stage = previewStage();
  storedStagePreviewSource(stage);
  assert.equal(stage.cameraSource, "camera");
  assert.equal(stage.activeCameraId, TIGHT);
});

test("a captured frame keys the camera the preview shows, not the one the stage stores", () => {
  /** Times at which a camera's position channel holds a key. */
  const positionKeys = (stage: LocalStageDocument, cameraId: string) =>
    stage.cameras.find((camera) => camera.id === cameraId)!.channels!.position.map(
      (frame) => frame.time,
    );
  const stage = withWalker(previewStage());
  // Pinned to Wide while the stage's own source is Tight.
  const pinned = captureStagePreviewFrame(stage, { kind: "camera", cameraId: WIDE } as const, 3);
  assert.deepEqual(positionKeys(pinned, WIDE), [3]);
  assert.deepEqual(positionKeys(pinned, TIGHT), [], "the stored camera gains no key");
  // Under the Storyboard the keyed camera is the one of the block under the playhead.
  const cut = captureStagePreviewFrame(stage, STORYBOARD, 3);
  assert.deepEqual(positionKeys(cut, TIGHT), [3]);
  assert.deepEqual(positionKeys(cut, WIDE), []);
  // Naming another camera changes nothing the stage stores as its source.
  for (const captured of [pinned, cut]) {
    assert.equal(captured.cameraSource, "camera");
    assert.equal(captured.activeCameraId, TIGHT);
  }
  // The objects are captured as before, and so is the stored sampler's own camera. A
  // capture mints a key identity for each new key, so the keys are compared without them.
  const keys = (frames: unknown) =>
    JSON.stringify(frames, (key, value) => (key === "id" ? undefined : value));
  assert.equal(
    keys(pinned.objects[0]!.keyframes),
    keys(captureStagePreviewFrame(stage, storedStagePreviewSource(stage), 3).objects[0]!.keyframes),
  );
  const stored = captureStagePreviewFrame(stage, storedStagePreviewSource(stage), 3);
  assert.deepEqual(positionKeys(stored, TIGHT), [3]);
  assert.deepEqual(positionKeys(stored, WIDE), []);
});

test("import preserves the supplied block order and explains invalid Storyboards in both languages", () => {
  const inverted = [block("b", 2, 1), block("a", 0, 2)];
  assert.deepEqual(parseLocalStageValue(stageOf(inverted)).shots, inverted);
  const cases: [StageShot[], StageStoryboardIssue][] = [
    [inverted, "storyboard_leading_gap"],
    [[block("a", 0, 2), block("b", 1, 2)], "storyboard_overlap"],
    [[block("a", 0, 7)], "storyboard_exceeds_duration"],
    [[block("a", 0, 1), block("a", 1, 1)], "storyboard_block_exists"],
  ];
  for (const language of ["zh-CN", "en-US"] as const) {
    const t: Translate = (input: MessageKey | MessageDescriptor, values?: MessageParams) => typeof input === "string"
      ? translate(language, input, values) : translateDescriptor(language, input);
    for (const [shots, issue] of cases) {
      assert.throws(() => parseImportedStageValue(stageOf(shots), t), {
        message: t(stageStoryboardIssueMessageKey(issue)),
      });
    }
  }
});

test("a legacy sub-millisecond tail merges the acknowledged block at the effective cut", () => {
  const stage = stageOf([block("a", 0, 1.0004), block("b", 1.0004, 1.0004)]);
  assert.equal(readStageStoryboard(stage).end, 2);
  const next = mergeStageStoryboardBlock(stage, block("c", 2, 2));
  assert.deepEqual(next.shots, [...stage.shots, block("c", 2, 2)]);
  assert.equal(stageStoryboardBlockAt(next, 2)?.id, "c");
});

test("camera and storyboard export are distinct even for a camera named storyboard", () => {
  const stage = createLocalStage();
  stage.cameras.push({ ...structuredClone(stage.cameras[0]!), id: "storyboard" });
  const source = { kind: "camera", cameraId: "storyboard" } as const;
  assert.equal(stageExportPlan(stage, source).sampleAt(0).cameraId, "storyboard");
  stage.shots = [{ id: "cut", cameraId: "camera-1", start: 0, duration: 1 }];
  const pinned = stageExportPlan(stage, source);
  assert.equal(pinned.duration, stage.duration);
  assert.equal(pinned.sampleAt(1).cameraId, "storyboard");
  assert.equal(stageExportPlan(stage, { kind: "storyboard" }).sampleAt(0).cameraId, "camera-1");
});

test("an independent lens edit during a roll or its hold preserves the opening bank", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.pose.roll = Math.PI / 6;
  camera.moveClips = [{
    id: "roll", name: "Roll", presetId: "roll", start: 1, duration: 2,
    startingPose: structuredClone(camera.pose), algorithmVersion: 1,
    parameters: { distance: 1, angle: 90 },
  }];
  for (const time of [2, 4]) {
    const next = editStageCameraAt(stage, camera.id, time, { fov: 55 });
    assert.equal(sampleStageCamera(next, camera.id, time).fov, 55);
    assert.equal(sampleStageCamera(next, camera.id, 0).roll, Math.PI / 6);
    assert.equal(sampleStageCamera(next, camera.id, time).roll, sampleStageCamera(stage, camera.id, time).roll);
  }
});

test("a capture enriches the current draft without creating a user edit", () => {
  const stage = stageWithPerson();
  const history = createStageHistory(stage);
  const thumbnailCapture = "data:image/png;base64,AAAA";
  stage.objects[0]!.thumbnailCapture = thumbnailCapture;
  const next = commitStageHistory(history, stage);
  assert.equal(next.present.objects[0]!.thumbnailCapture, thumbnailCapture);
  assert.equal(next.past, history.past);
  assert.equal(next.future, history.future);
});

test("curved pan, independent lens and export agree with the service fixture", async () => {
  const { readFileSync } = await import("node:fs");
  const { camera, poses } = JSON.parse(readFileSync(new URL("../../fixtures/stage-pan.json", import.meta.url), "utf8"));
  const stage = parseLocalStageValue({ ...createLocalStage(), duration: 2, cameras: [camera] });
  const plan = stageExportPlan(stage, { kind: "camera", cameraId: camera.id });
  for (const { time, ...expected } of poses) {
    const pose = sampleStageCamera(stage, camera.id, time);
    assert.deepEqual(plan.sampleAt(time).camera, pose);
    for (const channel of ["position", "target"] as const)
      for (const axis of ["x", "y", "z"] as const)
        assert.ok(Math.abs(pose[channel][axis] - expected[channel][axis]) < 1e-9);
    assert.ok(Math.abs(pose.fov - expected.fov) < 1e-9);
  }
});
