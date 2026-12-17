import assert from "node:assert/strict";
import test from "node:test";
import { setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";
import {
  createLocalStage,
  editStageCameraAt,
  editStageObjectAt,
  parseLocalStageValue,
  sampleStage,
  sampleStageCamera,
  transitionProgress,
  type LocalStageDocument,
} from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import {
  addStageTimelineKeyframeAt,
  recordStageCameraPathPoint,
  applyStageCameraPath,
  editStageObjectClipAt,
  editStageObjectMotionAt,
  groupStageTimelineTracks,
  projectStageTimeline,
  removeStageTimelineKeyframe,
  snapStageTimelineTime,
  stageTimelineTimeAtX,
  stageTimelineKeyframeTarget,
  stageFrameToTime,
  stageTimelineIntervals,
  stageTimelineIntervalTransition,
  stageTimelineRuler,
  stageTimeToFrame,
  setStageTimelineIntervalTransition,
} from "../../../apps/web/src/features/media-tools/stageTimeline.ts";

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

function stageWithClips(fps: LocalStageDocument["fps"] = 30): LocalStageDocument {
  const value = { ...stage(), fps };
  const objectId = value.objects[0]!.id;
  return {
    ...value,
    objects: value.objects.map((object) => object.id !== objectId ? object : {
      ...object,
      motionClips: [
        { id: "first", start: 0, duration: 1, motion: { preset: "walk" as const, speed: 1, amount: 1 } },
        { id: "second", start: 3, duration: 1, motion: { preset: "run" as const, speed: 1, amount: 1 } },
      ],
    }),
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
  const camera = editStageCameraAt(value, value.activeCameraId, 4, { position: {
    x: 10,
    y: 3.5,
    z: 7,
  } });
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
  const camera = editStageCameraAt(value, cameraId, 2, { position: { x: 12, y: 3.5, z: 7 } });
  const cameraAtSameTime = editStageCameraAt(camera, cameraId, 2, { position: { x: 13, y: 3.5, z: 7 } });
  const cameraChannels = cameraAtSameTime.cameras[0]!.channels!;
  assert.equal(cameraChannels.position.length, 2);
  assert.equal(cameraChannels.position.find((frame) => frame.time === 2)!.value.x, 13);
  assert.deepEqual(cameraChannels.target, value.cameras[0]!.channels!.target);
  assert.deepEqual(cameraChannels.focalLength, value.cameras[0]!.channels!.focalLength);

  const object = editStageObjectAt(value, objectId, 4, { position: { x: 9, y: 0, z: 0 } });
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

test("adding a camera keyframe at an off-frame time records it on the frame grid", () => {
  const value = { ...stage(), fps: 24 as const };
  const camera = addStageTimelineKeyframeAt(
    value,
    { kind: "camera", sourceId: value.activeCameraId, channel: "position" },
    2.317,
  );
  const times = camera.cameras[0]!.channels!.position.map((frame) => frame.time);
  assert.equal(times.length, 3);
  assert.ok(times.some((time) => Math.abs(time - 56 / 24) < 1e-9));
});

test("adding an object keyframe at an off-frame time records it on the frame grid", () => {
  const value = { ...stage(), fps: 24 as const };
  const objectId = value.objects[0]!.id;
  const object = addStageTimelineKeyframeAt(
    value,
    { kind: "object", sourceId: objectId, channel: "position" },
    2.317,
  );
  const times = object.objects[0]!.keyframes.map((frame) => frame.time);
  assert.equal(times.length, 3);
  assert.ok(times.some((time) => Math.abs(time - 56 / 24) < 1e-9));
});

test("editing a channel within half a frame of a key updates that key", () => {
  const value = stage();
  const edited = editStageCameraAt(value, value.activeCameraId, 2.01, { position: { x: 13, y: 3.5, z: 7 } });
  const frames = edited.cameras[0]!.channels!.position;
  assert.equal(frames.length, 2);
  const updated = frames.find((frame) => Math.abs(frame.time - 60 / 30) < 1e-9)!;
  assert.equal(updated.value.x, 13);
});

test("starting a motion clip at an off-frame time begins it on the frame grid", () => {
  const value = { ...stage(), fps: 24 as const };
  const objectId = value.objects[0]!.id;
  const edited = editStageObjectMotionAt(value, objectId, 1.317, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  const clip = edited.objects[0]!.motionClips[0]!;
  assert.ok(Math.abs(clip.start - 32 / 24) < 1e-9);
  assert.equal(clip.duration, 2);
});

test("recordings at the end of a non-grid timeline stay on the last frame", () => {
  const value = { ...stage(), fps: 24 as const, duration: 6.04 };
  const target = {
    kind: "camera",
    sourceId: value.activeCameraId,
    channel: "roll",
  } as const;
  const first = addStageTimelineKeyframeAt(value, target, 6.03);
  const second = addStageTimelineKeyframeAt(first, target, 6.02);
  const frames = second.cameras[0]!.channels!.roll;
  assert.equal(frames.length, 1);
  const [frame] = frames;
  assert.ok(Math.abs(frame.time - 144 / 24) < 1e-9);
  assert.ok(frame.time <= value.duration + 1e-9);
  assert.ok(Number.isFinite(frame.value));
});

test("deleting one projected channel point preserves sibling channels", () => {
  const value = editStageObjectAt(stage(), "person", 4, { rotation: { x: 1, y: 0, z: 0 } });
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

test("motion insertion with room after the playhead lasts two seconds", () => {
  const value = stage();
  const objectId = value.objects[0]!.id;
  const inserted = editStageObjectMotionAt(value, objectId, 1, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  const clip = inserted.objects[0]!.motionClips[0]!;
  assert.equal(clip.start, 1);
  assert.equal(clip.duration, 2);
  assert.equal(inserted.duration, value.duration);
});

test("motion insertion with less than one frame of room refuses with a specific message", () => {
  const value = stage();
  const objectId = value.objects[0]!.id;
  const withNextClip = {
    ...value,
    objects: value.objects.map((object) => object.id !== objectId ? object : {
      ...object,
      motionClips: [{
        id: "next",
        start: 1.02,
        duration: 1,
        motion: { preset: "run" as const, speed: 1, amount: 1 },
      }],
    }),
  };
  const insert = () => editStageObjectMotionAt(withNextClip, objectId, 1, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  try {
    setActiveLocale("zh-CN");
    assert.throws(insert, /不足一帧/);
    setActiveLocale("en-US");
    assert.throws(insert, /one frame/i);
  } finally {
    setActiveLocale("zh-CN");
  }
});

test("clip edits start on the frame grid and keep the end on it with a one-frame floor", () => {
  const value = stageWithClips(24);
  const objectId = value.objects[0]!.id;
  const moved = editStageObjectClipAt(value, objectId, "first", { start: 1.317 });
  const placed = moved.objects[0]!.motionClips.find((clip) => clip.id === "first")!;
  assert.equal(placed.start, 32 / 24);
  assert.equal(placed.duration, 1);
  assert.ok(Math.abs(placed.start + placed.duration - 56 / 24) < 1e-9);

  const narrowed = editStageObjectClipAt(moved, objectId, "first", { duration: 0.01 });
  const floored = narrowed.objects[0]!.motionClips.find((clip) => clip.id === "first")!;
  assert.equal(floored.start, 32 / 24);
  assert.equal(floored.duration, 1 / 24);
  assert.ok(Math.abs(floored.start + floored.duration - 33 / 24) < 1e-9);
});

test("moving a clip into its neighbour is rejected with the interval overlap message", () => {
  const value = stageWithClips();
  const objectId = value.objects[0]!.id;
  const move = () => editStageObjectClipAt(value, objectId, "second", { start: 0.5 });
  try {
    setActiveLocale("zh-CN");
    assert.throws(move, /动作片段区间不能重叠/);
    setActiveLocale("en-US");
    assert.throws(move, /Motion clip intervals cannot overlap/);
  } finally {
    setActiveLocale("zh-CN");
  }
});

test("moving a clip past the timeline end grows the duration instead of clipping the start", () => {
  const value = stageWithClips();
  const objectId = value.objects[0]!.id;
  const moved = editStageObjectClipAt(value, objectId, "second", { start: 6.5 });
  const clip = moved.objects[0]!.motionClips.find((item) => item.id === "second")!;
  assert.equal(clip.start, 6.5);
  assert.equal(clip.duration, 1);
  assert.equal(moved.duration, 7.5);
  assert.equal(value.duration, 6);
});

test("adding motion inside a clip cannot replace it", () => {
  const value = stage();
  const objectId = value.objects[0]!.id;
  const motion = { preset: "walk" as const, speed: 2, amount: 0.5 };
  const first = editStageObjectMotionAt(value, objectId, 1, motion);
  assert.throws(() => editStageObjectMotionAt(first, objectId, 1.5, { ...motion, speed: 3 }));
  assert.deepEqual(first.objects[0]!.motionClips[0]!.motion, motion);
});

test("motion insertion stops before the next clip and extends the document end", () => {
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
  const inserted = editStageObjectMotionAt(withLaterClip, objectId, 2.5, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  const clipped = inserted.objects[0]!.motionClips.find((clip) => clip.id !== "later")!;
  assert.equal(clipped.start, 2.5);
  assert.equal(clipped.duration, 0.5);
  assert.equal(clipped.start + clipped.duration, 3);
  assert.equal(inserted.duration, value.duration);

  const expanded = editStageObjectMotionAt(withLaterClip, objectId, 5, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  const extended = expanded.objects[0]!.motionClips.find((clip) => clip.id !== "later")!;
  assert.equal(extended.start, 5);
  assert.equal(extended.duration, 2);
  assert.equal(expanded.duration, 7);

  const atEnd = editStageObjectMotionAt(value, objectId, value.duration, {
    preset: "walk",
    speed: 1,
    amount: 1,
  });
  const endClip = atEnd.objects[0]!.motionClips[0]!;
  assert.equal(endClip.start, 6);
  assert.equal(endClip.duration, 2);
  assert.equal(atEnd.duration, 8);
});

test("timeline coordinate conversion leaves clamping and snapping to the caller", () => {
  const bounds = { left: 10, width: 100 };
  assert.equal(stageTimelineTimeAtX(10, bounds, 6), 0);
  assert.equal(stageTimelineTimeAtX(60, bounds, 6), 3);
  assert.equal(stageTimelineTimeAtX(110, bounds, 6), 6);
  assert.equal(stageTimelineTimeAtX(-40, bounds, 6), -3);
  assert.equal(stageTimelineTimeAtX(160, bounds, 6), 9);
  assert.equal(stageTimelineTimeAtX(11, { left: 10, width: 0 }, 6), 6);
});

test("timeline target policy accepts only editable camera and object channels", () => {
  const track = { id: "lane", sourceId: "source", label: { kind: "shots" }, points: [] } as const;
  const channels = ["position", "target", "roll", "focalLength", "rotation", "scale", "motion"] as const;
  for (const kind of ["camera-channel", "object-channel", "shots"] as const) {
    for (const channel of channels) {
      const target = stageTimelineKeyframeTarget({ ...track, kind, channel });
      const allowed = kind === "camera-channel" ? ["position", "target", "roll", "focalLength"].includes(channel)
        : kind === "object-channel" && ["position", "rotation", "scale"].includes(channel);
      assert.deepEqual(target, allowed ? { kind: kind === "camera-channel" ? "camera" : "object", sourceId: "source", channel } : undefined);
    }
  }
  assert.equal(stageTimelineKeyframeTarget({ ...track, kind: "camera-channel", channel: "position", sourceId: "" }), undefined);
  assert.equal(stageTimelineKeyframeTarget({ ...track, kind: "camera-channel" }), undefined);
});

test("each transform channel gets its own baseline and empty frames disappear", () => {
  const initial = stageWithPerson();
  const first = editStageObjectAt(initial, "person", 1, { position: { x: 1, y: 0, z: 0 } });
  const second = editStageObjectAt(first, "person", 2, { rotation: { x: 0, y: 1, z: 0 } });
  assert.equal(sampleStage(second, 0).objects[0]!.rotation.y, 0);
  assert.equal(sampleStage(second, 1).objects[0]!.rotation.y, .5);
  assert.equal(second.objects[0]!.keyframes[0]!.id, first.objects[0]!.keyframes[0]!.id);
  let cleared = second;
  for (const frame of second.objects[0]!.keyframes)
    for (const channel of frame.keyedChannels!)
      cleared = removeStageTimelineKeyframe(cleared, { kind: "object", sourceId: "person", pointId: frame.id, channel });
  assert.deepEqual(parseLocalStageValue(cleared).objects[0]!.keyframes, []);
});

test("a locked object's interval cannot be changed by an already-open editor", () => {
  const locked = stage();
  const object = locked.objects[0]!;
  object.locked = true;
  const [a, b] = object.keyframes;
  assert.equal(setStageTimelineIntervalTransition(locked, {
    kind: "object", sourceId: object.id, channel: "position", startPointId: a!.id, endPointId: b!.id,
  }, { kind: "bezier", controlPoints: [.5, 0, 1, 1] }), locked);
});

test("director view records explicit path points on the requested channels only", () => {
  const stage = createLocalStage(), rig = stage.cameras[0]!;
  const opening = recordStageCameraPathPoint(stage, rig.id, 0, rig.pose, "both");
  const view = { position: { x: 4, y: 2, z: 7 }, target: { x: 2, y: 1, z: 0 } };
  const moved = recordStageCameraPathPoint(opening, rig.id, 1, view, "position");
  const next = recordStageCameraPathPoint(moved, rig.id, 2, view, "target");
  const path = parseLocalStageValue(next).cameras[0]!.channels!;
  assert.deepEqual(path.position.map(k => k.time), [0, 1]);
  assert.deepEqual(path.target.map(k => k.time), [0, 2]);
  assert.deepEqual(path.focalLength, []);
  assert.deepEqual(path.roll, []);
  assert.deepEqual(sampleStageCamera(next, rig.id, 2).target, view.target);
  assert.deepEqual(sampleStageCamera(next, rig.id, 1).position, view.position);
  const edited = recordStageCameraPathPoint(next, rig.id, 1, rig.pose, "position");
  assert.equal(edited.cameras[0]!.channels!.position[1]!.id, path.position[1]!.id);
  assert.deepEqual(edited.cameras[0]!.channels!.target, path.target);
});

test("independent camera and aim paths persist as editable frame-aligned keys", () => {
  const stage = { ...createLocalStage(), fps: 24 as const };
  const id = stage.activeCameraId;
  const position = [{x:-4,y:2,z:6}, {x:0,y:3,z:7}, {x:4,y:2,z:6}];
  const target = [{x:-1,y:1,z:0}, {x:1,y:1,z:0}];
  const drawn = applyStageCameraPath(stage, id, 0, 3, { position, target });
  const reopened = parseLocalStageValue(JSON.parse(JSON.stringify(drawn)));
  const tracks = reopened.cameras[0]!.channels!;
  assert.deepEqual(tracks.position.map(key => key.time), [0, 1.5, 3]);
  assert.deepEqual(tracks.target.map(key => key.time), [0, 3]);
  assert.deepEqual(sampleStageCamera(reopened, id, 1.5).position, position[1]);
  const moved = applyStageCameraPath(reopened, id, 0, 3, { position: [position[0]!, {x:2,y:3,z:7}, position[2]!] });
  assert.deepEqual(moved.cameras[0]!.channels!.target, tracks.target);
  assert.equal(moved.cameras[0]!.channels!.position[1]!.id, tracks.position[1]!.id);
  assert.equal(sampleStageCamera(moved, id, 1.5).position.x, 2);
});

test("drawing refuses to collapse multiple control points onto one frame", () => {
  const stage = createLocalStage();
  const p = stage.cameras[0]!.pose.position;
  assert.throws(() => applyStageCameraPath(stage, stage.activeCameraId, 0, 1 / stage.fps, {
    position: [p, { ...p, x: 2 }, { ...p, x: 3 }],
  }));
});

test("drawing cannot cover an interval owned by a camera preset", () => {
  const stage = createLocalStage(), rig = stage.cameras[0]!;
  rig.moveClips = [{id:"m",name:"",presetId:"push-in",algorithmVersion:1,start:1,duration:1,
    startingPose: structuredClone(rig.pose), parameters:{distance:1}}];
  const p = rig.pose.position;
  assert.throws(() => applyStageCameraPath(stage, rig.id, 0, 3, { position: [p, p] }));
});

test("moving a drawn control point preserves the authored timing and key identities", () => {
  const stage = createLocalStage();
  const id = stage.activeCameraId;
  const p = stage.cameras[0]!.pose.position;
  const drawn = applyStageCameraPath(stage, id, 0, 3, { position: [p, { ...p, x: 1 }, { ...p, x: 4 }] });
  const keys = drawn.cameras[0]!.channels!.position;
  keys[1]!.time = 0.5;
  const points = keys.map(key => key.value);
  points[1] = { ...p, x: 2 };
  const edited = applyStageCameraPath(drawn, id, 0, 3, { position: points });
  assert.deepEqual(edited.cameras[0]!.channels!.position, keys.map((key, i) => ({ ...key, value: points[i] })));
  assert.equal(sampleStageCamera(edited, id, 0.5).position.x, 2);
});

test("recording a path at the playhead leaves the time before the first point unkeyed", () => {
  const stage = createLocalStage(), rig = stage.cameras[0]!;
  const view = { position: { x: 9, y: 2, z: 6 }, target: { x: 2, y: 1, z: 0 } };
  for (const mode of ["position", "target", "both"] as const) {
    const recorded = recordStageCameraPathPoint(stage, rig.id, 2, view, mode);
    const next = recordStageCameraPathPoint(recorded, rig.id, 4, rig.pose, mode);
    const reopened = parseLocalStageValue(JSON.parse(JSON.stringify(next)));
    const tracks = projectStageTimeline(reopened).tracks.filter(track => track.sourceId === rig.id);
    for (const channel of ["position", "target"] as const) {
      const times = tracks.find(track => track.channel === channel)!.points.map(point => point.time);
      assert.deepEqual(times, mode === channel || mode === "both" ? [2, 4] : []);
    }
    assert.deepEqual(sampleStageCamera(reopened, rig.id, 1), sampleStageCamera(reopened, rig.id, 2));
  }
});

test("drawing starts at the chosen frame and keeps any earlier explicit keys", () => {
  const stage = createLocalStage(), rig = stage.cameras[0]!;
  const position = [{ ...rig.pose.position, x: 6 }, { ...rig.pose.position, x: 8 }];
  const target = [{ ...rig.pose.target, x: 1 }, { ...rig.pose.target, x: 2 }];
  const drawn = applyStageCameraPath(stage, rig.id, 2, 4, { position, target });
  for (const track of projectStageTimeline(drawn).tracks.filter(track =>
    track.sourceId === rig.id && (track.channel === "position" || track.channel === "target"))) {
    assert.deepEqual(track.points.map(key => key.time), [2, 4]);
  }
  assert.deepEqual(sampleStageCamera(drawn, rig.id, 1).position, position[0]);
  const anchored = recordStageCameraPathPoint(stage, rig.id, 0, rig.pose, "position");
  const edited = applyStageCameraPath(anchored, rig.id, 2, 4, { position, target });
  const channels = edited.cameras[0]!.channels!;
  assert.deepEqual(channels.position.map(key => key.time), [0, 2, 4]);
  assert.deepEqual(channels.target.map(key => key.time), [2, 4]);
});
