import assert from "node:assert/strict";
import test from "node:test";
import {
  createLocalStage,
  editStageCameraAt,
  editStageObjectAt,
  parseLocalStageValue,
  sampleStage,
  sampleStageCamera,
  transitionProgress,
  type LocalStageDocument,
} from "../src/canvas/stageDocument.ts";
import {
  addStageTimelineKeyframeAt,
  editStageCameraChannelAt,
  editStageObjectMotionAt,
  editStageObjectTransformChannelAt,
  groupStageTimelineTracks,
  projectStageTimeline,
  removeStageTimelineKeyframe,
  snapStageTimelineTime,
  stageFrameToTime,
  stageTimelineIntervals,
  stageTimelineIntervalTransition,
  stageTimelineRuler,
  stageTimeToFrame,
  setStageTimelineIntervalTransition,
} from "../src/canvas/stageTimeline.ts";

/** Stages start empty; these timeline behaviors seed one subject. */
function stageWithPerson(): LocalStageDocument {
  return {
    ...createLocalStage(),
    objects: [
      {
        id: "person",
        kind: "person",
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

function stage(): LocalStageDocument {
  let value = stageWithPerson();
  const object = value.objects[0]!;
  value = editStageCameraAt(value, value.activeCameraId, 2, {
    position: { x: 8, y: 3.5, z: 7 },
  });
  value = editStageObjectAt(value, object.id, 4, {
    position: { x: 3, y: 0, z: 0 },
  });
  return {
    ...value,
    shots: [
      { id: "opening", cameraId: value.activeCameraId, start: 0, duration: 2 },
      { id: "close", cameraId: value.activeCameraId, start: 2, duration: 4 },
    ],
    cameraSource: "storyboard",
  };
}

test("projects shots, independent camera channels, and object transform/motion tracks", () => {
  const value = stage();
  const projection = projectStageTimeline(value);
  assert.deepEqual(projection.tracks[0]!.points.map((item) => item.time), [0, 2, 2, 6]);
  assert.deepEqual(projection.tracks[0]!.label, { kind: "shots" });
  assert.deepEqual(
    projection.tracks.find((track) => track.id === "camera:camera-1:position")!.points.map((item) => item.time),
    [0, 2],
  );
  assert.deepEqual(
    projection.tracks.filter((track) => track.sourceId === value.objects[0]!.id).map((track) => track.channel),
    ["position", "rotation", "scale", "motion"],
  );
});

test("projects each storyboard block as one identity-bearing interval", () => {
  const value = stage();
  const cameraId = value.activeCameraId;
  const projection = projectStageTimeline({
    ...value,
    shots: [
      { id: "z-opening", cameraId, start: 0, duration: 2 },
      { id: "a-return", cameraId, start: 2, duration: 4 },
    ],
  });

  assert.deepEqual(
    stageTimelineIntervals(projection.tracks[0]!).map((interval) => ({
      id: interval.id,
      cameraId: interval.cameraId,
      start: interval.start.time,
      duration: interval.duration,
    })),
    [
      { id: "z-opening", cameraId, start: 0, duration: 2 },
      { id: "a-return", cameraId, start: 2, duration: 4 },
    ],
  );
});

test("orders storyboard intervals by their timeline position", () => {
  const value = stage();
  const projection = projectStageTimeline({
    ...value,
    shots: [...value.shots].reverse(),
  });

  assert.deepEqual(
    stageTimelineIntervals(projection.tracks[0]!).map((interval) => interval.id),
    ["opening", "close"],
  );
});

test("groups timeline tracks by the sources currently present in the stage", () => {
  const value = stage();
  const projection = projectStageTimeline(value);
  const groups = groupStageTimelineTracks(projection);

  assert.deepEqual(groups.map((group) => group.kind), ["shots", "camera", "object"]);
  assert.equal(groups[1]!.label.kind, "source");
  assert.equal(groups[1]!.label.name, value.cameras[0]!.name);
  assert.equal(groups[2]!.label.kind, "source");
  assert.equal(groups[2]!.label.name, value.objects[0]!.name);
  assert.deepEqual(
    groups[2]!.tracks.map((track) => track.channel),
    ["position", "rotation", "scale", "motion"],
  );

  const withoutObject = projectStageTimeline({ ...value, objects: [] });
  assert.equal(
    groupStageTimelineTracks(withoutObject).some((group) => group.kind === "object"),
    false,
  );
});

test("projects intervals between adjacent keyframes and motion boundaries", () => {
  const value = stage();
  const camera = editStageCameraChannelAt(value, value.activeCameraId, "position", 4, {
    x: 10,
    y: 3.5,
    z: 7,
  });
  const cameraPosition = projectStageTimeline(camera).tracks.find(
    (track) => track.id === `camera:${value.activeCameraId}:position`,
  )!;
  assert.deepEqual(
    stageTimelineIntervals(cameraPosition).map((interval) => [interval.start.time, interval.end.time]),
    [[0, 2], [2, 4]],
  );
  const objectPosition = projectStageTimeline(value).tracks.find(
    (track) => track.id === `object:${value.objects[0]!.id}:position`,
  )!;
  assert.deepEqual(
    stageTimelineIntervals(objectPosition).map((interval) => [interval.start.time, interval.end.time]),
    [[0, 4]],
  );

  const objectId = value.objects[0]!.id;
  const withMotion = editStageObjectMotionAt(value, objectId, 1, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  const withSecondMotion = editStageObjectMotionAt(withMotion, objectId, 4, {
    preset: "run",
    speed: 1,
    amount: 1,
  });
  const motion = projectStageTimeline(withSecondMotion).tracks.find(
    (track) => track.id === `object:${objectId}:motion`,
  )!;
  assert.deepEqual(
    stageTimelineIntervals(motion).map((interval) => [interval.start.time, interval.end.time]),
    [[1, 3], [4, 6]],
  );
});

test("persists and samples outgoing camera and object interpolation per property", () => {
  const value = stage();
  const cameraTrack = projectStageTimeline(value).tracks.find(
    (track) => track.id === `camera:${value.activeCameraId}:position`,
  )!;
  const cameraInterval = stageTimelineIntervals(cameraTrack)[0]!;
  const cameraTarget = {
    kind: "camera" as const,
    sourceId: value.activeCameraId,
    channel: "position" as const,
    startPointId: cameraInterval.start.id,
    endPointId: cameraInterval.end.id,
  };
  const easing = {
    kind: "bezier" as const,
    controlPoints: [0.8, 0, 1, 1] as [number, number, number, number],
  };
  const curvedCamera = setStageTimelineIntervalTransition(value, cameraTarget, easing);
  assert.deepEqual(stageTimelineIntervalTransition(curvedCamera, cameraTarget), easing);
  assert.ok(sampleStageCamera(curvedCamera, value.activeCameraId, 1).position.x < 6.5);
  assert.deepEqual(
    stageTimelineIntervalTransition(parseLocalStageValue(structuredClone(curvedCamera)), cameraTarget),
    easing,
  );

  const objectTrack = projectStageTimeline(value).tracks.find(
    (track) => track.id === `object:${value.objects[0]!.id}:position`,
  )!;
  const objectInterval = stageTimelineIntervals(objectTrack)[0]!;
  const objectTarget = {
    kind: "object" as const,
    sourceId: value.objects[0]!.id,
    channel: "position" as const,
    startPointId: objectInterval.start.id,
    endPointId: objectInterval.end.id,
  };
  const curvedObject = setStageTimelineIntervalTransition(value, objectTarget, easing);
  const midpoint = sampleStage(curvedObject, 2).objects[0]!;
  assert.ok(midpoint.position.x < 1.5);
  assert.equal(midpoint.rotation.x, 0);
  assert.equal(midpoint.scale.x, 1);
  assert.deepEqual(stageTimelineIntervalTransition(curvedObject, objectTarget), easing);
  assert.deepEqual(
    stageTimelineIntervalTransition(
      setStageTimelineIntervalTransition(curvedObject, objectTarget, { kind: "linear" }),
      objectTarget,
    ),
    { kind: "linear" },
  );
  assert.ok(transitionProgress(easing, 0.5) < 0.5);
});

test("creates major and minor ruler ticks across the stage duration", () => {
  const ruler = stageTimelineRuler(6);
  assert.equal(ruler.majorStep, 0.5);
  assert.equal(ruler.minorStep, 0.1);
  assert.equal(ruler.ticks[0]!.time, 0);
  assert.equal(ruler.ticks.at(-1)!.time, 6);
  assert.equal(ruler.ticks.filter((tick) => tick.kind === "major").length, 13);
  assert.equal(ruler.ticks.filter((tick) => tick.kind === "minor").length, 48);

  const empty = stageTimelineRuler(Number.NaN);
  assert.deepEqual(empty.ticks, [{ time: 0, kind: "major" }]);
});

test("maps frame and time at the document boundaries", () => {
  const value = stage();
  assert.equal(stageFrameToTime(value, -3), 0);
  assert.equal(stageFrameToTime(value, 999), 6);
  assert.equal(stageTimeToFrame(value, -1), 0);
  assert.equal(stageTimeToFrame(value, 6), 180);
  assert.equal(stageTimeToFrame(value, 1.01), 30);
  const fractional = { ...value, duration: 6.01 };
  assert.equal(stageFrameToTime(fractional, 181), 6);
  assert.equal(stageFrameToTime(value, Number.NaN), 0);
});

test("snaps to frames, keyframes, and shot boundaries without leaving the stage", () => {
  const value = stage();
  assert.equal(snapStageTimelineTime(value, 1.99), 2);
  assert.equal(snapStageTimelineTime(value, 3.999), 4);
  assert.equal(snapStageTimelineTime(value, -4), 0);
  assert.equal(snapStageTimelineTime(value, 6.1), 6);
  assert.equal(snapStageTimelineTime(value, 1.99, { includeShotBoundaries: false }), 2);
});

test("empty tracks remain explicit and empty documents still snap to frames", () => {
  const value = { ...createLocalStage(), objects: [], shots: [] };
  const projection = projectStageTimeline(value);
  assert.equal(projection.tracks[0]!.points.length, 0);
  assert.equal(projection.tracks.some((track) => track.kind === "object-channel"), false);
  assert.equal(snapStageTimelineTime(value, 1.01), 1);
});

test("editing a camera or object channel preserves unrelated channels and replaces one keyframe", () => {
  const value = stage();
  const cameraId = value.activeCameraId;
  const objectId = value.objects[0]!.id;
  const camera = editStageCameraChannelAt(value, cameraId, "position", 2, { x: 12, y: 3.5, z: 7 });
  const cameraAtSameTime = editStageCameraChannelAt(camera, cameraId, "position", 2, { x: 13, y: 3.5, z: 7 });
  const cameraChannels = cameraAtSameTime.cameras[0]!.channels!;
  assert.equal(cameraChannels.position.length, 2);
  assert.equal(cameraChannels.position.find((frame) => frame.time === 2)!.value.x, 13);
  assert.deepEqual(cameraChannels.target, value.cameras[0]!.channels!.target);
  assert.deepEqual(cameraChannels.focalLength, value.cameras[0]!.channels!.focalLength);

  const object = editStageObjectTransformChannelAt(value, objectId, "position", 4, { x: 9, y: 0, z: 0 });
  assert.deepEqual(object.objects[0]!.keyframes[0]!.value.rotation, value.objects[0]!.keyframes[0]!.value.rotation);
  assert.deepEqual(object.objects[0]!.keyframes[0]!.value.scale, value.objects[0]!.keyframes[0]!.value.scale);
});

test("adding a timeline keyframe samples only the requested channel", () => {
  const value = stage();
  const cameraId = value.activeCameraId;
  const objectId = value.objects[0]!.id;
  const camera = addStageTimelineKeyframeAt(value, {
    kind: "camera",
    sourceId: cameraId,
    channel: "target",
  }, 1);
  const cameraChannels = camera.cameras[0]!.channels!;
  assert.equal(cameraChannels.target.some((frame) => frame.time === 1), true);
  assert.deepEqual(cameraChannels.position, value.cameras[0]!.channels!.position);
  assert.deepEqual(cameraChannels.focalLength, value.cameras[0]!.channels!.focalLength);

  const withMotion = editStageObjectAt(value, objectId, 4, {
    position: { x: 3, y: 0, z: 0 },
  });
  const object = addStageTimelineKeyframeAt(withMotion, {
    kind: "object",
    sourceId: objectId,
    channel: "position",
  }, 3);
  const objectKeyframe = object.objects[0]!.keyframes.find((frame) => frame.time === 3)!;
  assert.equal(objectKeyframe.value.position.x, 2.25);
  assert.deepEqual(objectKeyframe.value.rotation, withMotion.objects[0]!.keyframes[0]!.value.rotation);
  assert.equal(
    projectStageTimeline(object).tracks
      .find((track) => track.id === `object:${objectId}:position`)!
      .points.some((point) => point.time === 3),
    true,
  );
});

test("deleting one projected channel point preserves sibling channels", () => {
  const value = stage();
  const camera = value.cameras[0]!;
  const positionPoint = camera.channels!.position.find((frame) => frame.time === 2)!;
  const afterCamera = removeStageTimelineKeyframe(value, {
    kind: "camera",
    sourceId: camera.id,
    channel: "position",
    pointId: positionPoint.id,
  });
  assert.equal(afterCamera.cameras[0]!.channels!.position.some((frame) => frame.id === positionPoint.id), false);
  assert.deepEqual(afterCamera.cameras[0]!.channels!.target, camera.channels!.target);

  const object = value.objects[0]!;
  const objectPoint = object.keyframes.find((frame) => frame.time === 4)!;
  const afterObject = removeStageTimelineKeyframe(value, {
    kind: "object",
    sourceId: object.id,
    channel: "position",
    pointId: objectPoint.id,
  });
  const remaining = afterObject.objects[0]!.keyframes.find((frame) => frame.id === objectPoint.id)!;
  assert.deepEqual(remaining.value.position, object.position);
  assert.deepEqual(remaining.value.rotation, objectPoint.value.rotation);
  assert.deepEqual(remaining.value.scale, objectPoint.value.scale);
  assert.deepEqual(
    projectStageTimeline(afterObject).tracks.find((track) => track.id === `object:${object.id}:position`)!.points.map((point) => point.time),
    [0],
  );
});

test("motion editing updates the active clip without creating a duplicate", () => {
  const value = stage();
  const objectId = value.objects[0]!.id;
  const motion = { preset: "walk" as const, speed: 2, amount: 0.5 };
  const first = editStageObjectMotionAt(value, objectId, 1, motion);
  const second = editStageObjectMotionAt(first, objectId, 1.5, { ...motion, speed: 3 });
  assert.equal(second.objects[0]!.motionClips.length, 1);
  assert.equal(second.objects[0]!.motionClips[0]!.motion.speed, 3);
});

test("motion insertion stops before the next clip and ignores the document end", () => {
  const value = stage();
  const objectId = value.objects[0]!.id;
  const withLaterClip = {
    ...value,
    objects: value.objects.map((object) => object.id !== objectId ? object : {
      ...object,
      motionClips: [{
        id: "later",
        start: 3,
        duration: 1,
        motion: { preset: "run" as const, speed: 1, amount: 1 },
      }],
    }),
  };
  const inserted = editStageObjectMotionAt(withLaterClip, objectId, 1, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  assert.equal(inserted.objects[0]!.motionClips.find((clip) => clip.id !== "later")!.duration, 2);
  assert.equal(editStageObjectMotionAt(value, objectId, value.duration, {
    preset: "walk",
    speed: 1,
    amount: 1,
  }), value);
});
