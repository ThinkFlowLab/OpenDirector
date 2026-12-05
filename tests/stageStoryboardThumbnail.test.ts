import assert from "node:assert/strict";
import test from "node:test";
import {
  createLocalStage,
  STAGE_RATIOS,
  type LocalStageDocument,
  type StageShot,
} from "../src/canvas/stageDocument.ts";
import {
  StageStoryboardThumbnailCache,
  prepareStageStoryboardThumbnailKeys,
  stageStoryboardThumbnailSize,
} from "../src/canvas/stageStoryboardThumbnail.ts";

/** A stage with two cameras, one block for each, and one subject between them. */
function storyboardStage(): LocalStageDocument {
  const [first] = createLocalStage().cameras;
  return {
    ...createLocalStage(),
    cameras: [
      first!,
      { ...first!, id: "camera-2", name: "Second", pose: { ...first!.pose, fov: 30 } },
    ],
    shots: [
      { id: "a", cameraId: "camera-1", start: 0, duration: 2 },
      { id: "b", cameraId: "camera-2", start: 2, duration: 2 },
    ],
    objects: [
      {
        id: "box",
        kind: "box",
        name: "Box",
        color: "#ff0000",
        visible: true,
        locked: false,
        opacity: 1,
        position: { x: 1, y: 0, z: 0 },
        rotation: { x: 0, y: 0, z: 0 },
        scale: { x: 1, y: 1, z: 1 },
        keyframes: [],
        motionClips: [],
      },
    ],
  };
}
const blockOf = (stage: LocalStageDocument, id: string): StageShot =>
  stage.shots.find((shot) => shot.id === id)!;
/** A block's key in a stage whose scene content stands as it was when it opened. */
const thumbnailKey = (stage: LocalStageDocument, block: StageShot): string =>
  prepareStageStoryboardThumbnailKeys(stage, 0)(block);

test("a thumbnail key is its own block's: other blocks leave it alone", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  const key = thumbnailKey(stage, block);
  const other = blockOf(stage, "b");
  const tail: StageShot = { id: "c", cameraId: "camera-2", start: 4, duration: 1 };
  for (const shots of [
    [block],
    [...stage.shots, tail],
    [block, { ...other, cameraId: "camera-1", start: 4 }],
  ])
    assert.equal(
      thumbnailKey({ ...stage, shots }, block),
      key,
      `shots: ${JSON.stringify(shots)}`,
    );
  assert.notEqual(
    thumbnailKey(stage, { ...block, id: "another" }),
    key,
  );
});

test("the camera a block shows is part of its key", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  assert.notEqual(
    thumbnailKey(stage, { ...block, cameraId: "camera-2" }),
    thumbnailKey(stage, block),
  );
});

const withCamera = (
  stage: LocalStageDocument,
  id: string,
  patch: Partial<LocalStageDocument["cameras"][number]>,
): LocalStageDocument => ({
  ...stage,
  cameras: stage.cameras.map((camera) =>
    camera.id === id ? { ...camera, ...patch } : camera,
  ),
});

test("the camera a block shows carries its revision: a pose or an animation change is a new key, another camera's change is not", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  const key = thumbnailKey(stage, block);
  const [camera] = stage.cameras;
  const frame = (time: number, target: { x: number; y: number; z: number }) => ({
    id: `at-${time}`,
    time,
    value: target,
  });
  const changes: [string, Partial<LocalStageDocument["cameras"][number]>][] = [
    ["pose", { pose: { ...camera!.pose, fov: 20 } }],
    [
      "an animation channel",
      {
        channels: {
          ...camera!.channels!,
          target: [
            frame(0, { x: 0, y: 1, z: 0 }),
            frame(2, { x: 3, y: 1, z: 0 }),
          ],
        },
      },
    ],
  ];
  for (const [what, patch] of changes)
    assert.notEqual(
      thumbnailKey(withCamera(stage, "camera-1", patch), block),
      key,
      what,
    );
  assert.equal(
    thumbnailKey(
      withCamera(stage, "camera-2", {
        pose: { ...camera!.pose, fov: 75 },
        keyframes: [{ id: "legacy", time: 1, value: camera!.pose }],
      }),
      block,
    ),
    key,
    "another camera's change",
  );
});

test("renaming a camera keeps the key: the block reads the name itself", () => {
  const stage = storyboardStage();
  for (const id of ["a", "b"]) {
    const block = blockOf(stage, id);
    assert.equal(
      thumbnailKey(
        withCamera(stage, block.cameraId, { name: "Renamed" }),
        block,
      ),
      thumbnailKey(stage, block),
      `block ${id}`,
    );
  }
});

test("a block's start is part of its key, compared after millisecond normalization", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "b");
  const key = thumbnailKey(stage, block);
  assert.notEqual(
    thumbnailKey(stage, { ...block, start: 2.5 }),
    key,
  );
  // The same start written with sub-millisecond noise pictures the same frame.
  for (const start of [2, 2.0004, 1.9996])
    assert.equal(
      thumbnailKey(stage, { ...block, start }),
      key,
      `start ${start}`,
    );
});

type Subject = LocalStageDocument["objects"][number];
const withObject = (
  stage: LocalStageDocument,
  id: string,
  patch: Partial<Subject>,
): LocalStageDocument => ({
  ...stage,
  objects: stage.objects.map((object) =>
    object.id === id ? { ...object, ...patch } : object,
  ),
});

test("a subject's keyframes are part of the key: the picture follows the scene at the block's start", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  const key = thumbnailKey(stage, block);
  const [box] = stage.objects;
  const rest = { position: box!.position, rotation: box!.rotation, scale: box!.scale };
  assert.notEqual(
    thumbnailKey(
      withObject(stage, "box", {
        keyframes: [
          { id: "k0", time: 0, value: rest },
          { id: "k3", time: 3, value: { ...rest, position: { x: 4, y: 2, z: 0 } } },
        ],
      }),
      block,
    ),
    key,
  );
});

test("a subject's motion clips are part of the key", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  assert.notEqual(
    thumbnailKey(
      withObject(stage, "box", {
        motionClips: [
          {
            id: "walk",
            start: 0,
            duration: 2,
            motion: { preset: "walk", speed: 1, amount: 1 },
          },
        ],
      }),
      block,
    ),
    thumbnailKey(stage, block),
  );
});

test("a subject's visibility is part of the key", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  assert.notEqual(
    thumbnailKey(withObject(stage, "box", { visible: false }), block),
    thumbnailKey(stage, block),
  );
});

test("a subject's opacity is part of the key", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  assert.notEqual(
    thumbnailKey(withObject(stage, "box", { opacity: 0.4 }), block),
    thumbnailKey(stage, block),
  );
});

test("a subject's placement is part of the key", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  const [box] = stage.objects;
  for (const [what, patch] of [
    ["position", { position: { x: 5, y: 0, z: 0 } }],
    ["rotation", { rotation: { x: 0, y: 1, z: 0 } }],
    ["scale", { scale: { x: 2, y: 2, z: 2 } }],
  ] as const)
    assert.notEqual(
      thumbnailKey(
        withObject(stage, "box", { ...box!, ...patch }),
        block,
      ),
      thumbnailKey(stage, block),
      what,
    );
});

test("the environment and the background are part of the key", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  const key = thumbnailKey(stage, block);
  for (const [what, changed] of [
    ["the background", { ...stage, background: "#ffffff" }],
    [
      "the exposure",
      {
        ...stage,
        environment: { ...stage.environment, exposure: 1.5 },
      },
    ],
    [
      "the ground",
      {
        ...stage,
        environment: { ...stage.environment, groundVisible: false },
      },
    ],
  ] as const)
    assert.notEqual(
      thumbnailKey(changed, block),
      key,
      what,
    );
});

test("the output aspect ratio is part of the key: it frames the picture", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  assert.equal(stage.aspectRatio, "16:9");
  assert.notEqual(
    thumbnailKey({ ...stage, aspectRatio: "9:16" }, block),
    thumbnailKey(stage, block),
  );
});

test("the lights are part of the key: they light what the camera sees", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  assert.notEqual(
    thumbnailKey(
      {
        ...stage,
        lights: stage.lights.map((light) =>
          light.id === "key" ? { ...light, intensity: light.intensity + 2 } : light,
        ),
      },
      block,
    ),
    thumbnailKey(stage, block),
  );
});

test("the revision of the scene's content is part of the key: a picture follows what a load puts into the scene, which the document does not say", () => {
  const stage = storyboardStage();
  for (const id of ["a", "b"]) {
    const block = blockOf(stage, id);
    const key = prepareStageStoryboardThumbnailKeys(stage, 3)(block);
    assert.equal(
      prepareStageStoryboardThumbnailKeys(stage, 3)(block),
      key,
      `block ${id}: the same revision is the same key`,
    );
    assert.notEqual(
      prepareStageStoryboardThumbnailKeys(stage, 4)(block),
      key,
      `block ${id}: another revision is another key`,
    );
  }
});

test("what the stage stores as its preview source is not part of the key", () => {
  const stage = storyboardStage();
  for (const id of ["a", "b"]) {
    const block = blockOf(stage, id);
    // The key takes a stage, a block and the scene's content revision, and
    // nothing else: no playhead, no selection and no hover reach it, and neither
    // does the stored source.
    for (const source of [
      { cameraSource: "camera" as const, activeCameraId: "camera-2" },
      { cameraSource: "storyboard" as const, activeCameraId: "camera-1" },
    ])
      assert.equal(
        thumbnailKey({ ...stage, ...source }, block),
        thumbnailKey(stage, block),
        `block ${id}, source ${JSON.stringify(source)}`,
      );
  }
});

test("a subject's name, lock, card thumbnail and browser URL are not part of the key", () => {
  const stage = storyboardStage();
  const block = blockOf(stage, "a");
  assert.equal(
    thumbnailKey(
      withObject(stage, "box", {
        name: "Renamed",
        locked: true,
        thumbnailCapture: "data:image/png;base64,AAAA",
        thumbnailSource: "/api/creation/media/thumb",
        source: "/api/creation/media/model",
      }),
      block,
    ),
    thumbnailKey(stage, block),
  );
});

test("a block with no picture for the key it shows is pending, and is one of the blocks still waiting", () => {
  const cache = new StageStoryboardThumbnailCache();
  cache.want("a", "key-1");
  assert.equal(cache.state("a"), "pending");
  assert.equal(cache.image("a"), null);
  assert.deepEqual(cache.pending(), [{ blockId: "a", key: "key-1" }]);
});

test("a picture is ready for the key it was made for, and for no other", () => {
  const cache = new StageStoryboardThumbnailCache();
  cache.want("a", "key-1");
  assert.equal(cache.store("a", "key-1", "data:image/png;base64,first"), true);
  assert.equal(cache.state("a"), "ready");
  assert.equal(cache.image("a"), "data:image/png;base64,first");
  assert.deepEqual(cache.pending(), []);
  // The block moved on to another key: the old picture is not what it shows.
  cache.want("a", "key-2");
  assert.equal(cache.state("a"), "pending");
  assert.equal(cache.image("a"), null);
  assert.deepEqual(cache.pending(), [{ blockId: "a", key: "key-2" }]);
});

test("a result that arrives after its key was left is discarded: the newer picture is never overwritten", () => {
  const cache = new StageStoryboardThumbnailCache();
  cache.want("a", "key-1");
  // The block moves on while the picture for key-1 is still being made.
  cache.want("a", "key-2");
  assert.equal(cache.store("a", "key-1", "data:image/png;base64,old"), false);
  assert.equal(cache.state("a"), "pending", "the old result leaves the block waiting");
  assert.equal(cache.store("a", "key-2", "data:image/png;base64,new"), true);
  assert.equal(cache.image("a"), "data:image/png;base64,new");
  // The same stale result arriving again, after the newer one is in place.
  cache.store("a", "key-1", "data:image/png;base64,old");
  assert.equal(cache.state("a"), "ready");
  assert.equal(cache.image("a"), "data:image/png;base64,new");
});

test("a picture that could not be made is reported as failed, until the key changes", () => {
  const cache = new StageStoryboardThumbnailCache();
  cache.want("a", "key-1");
  assert.equal(cache.store("a", "key-1", null), true);
  assert.equal(cache.state("a"), "failed");
  assert.equal(cache.image("a"), null);
  assert.deepEqual(cache.pending(), [], "a failure is not waited for again");
  cache.want("a", "key-2");
  assert.equal(cache.state("a"), "pending");
});

test("a block that left the document is forgotten, and a late result for it is dropped", () => {
  const cache = new StageStoryboardThumbnailCache();
  for (const id of ["a", "b", "c"]) {
    cache.want(id, `key-${id}`);
    cache.store(id, `key-${id}`, `data:image/png;base64,${id}`);
  }
  cache.retain(["a", "c"]);
  assert.deepEqual(cache.pending(), []);
  assert.equal(cache.state("a"), "ready");
  assert.equal(cache.state("b"), "pending");
  assert.equal(cache.image("b"), null);
  assert.equal(cache.store("b", "key-b", "data:image/png;base64,b"), false);
});

test("a thumbnail is pictured in the stage's output frame: as wide as the output is", () => {
  for (const ratio of STAGE_RATIOS) {
    const [wide, tall] = ratio.split(":").map(Number) as [number, number];
    const size = stageStoryboardThumbnailSize(ratio);
    assert.ok(
      Math.abs(size.width / size.height - wide / tall) < 0.02,
      `${ratio}: ${size.width}x${size.height}`,
    );
    assert.ok(
      Number.isInteger(size.width) && Number.isInteger(size.height),
      `${ratio}: whole pixels, ${JSON.stringify(size)}`,
    );
  }
  // A known frame: sixteen to nine at this height.
  assert.deepEqual(stageStoryboardThumbnailSize("16:9"), { width: 128, height: 72 });
  // Portrait stays portrait: the picture is never stretched to fit a landscape box.
  const portrait = stageStoryboardThumbnailSize("9:16");
  assert.ok(portrait.width < portrait.height, JSON.stringify(portrait));
});


test("reconnected camera recipes invalidate effective thumbnail inputs and reject an old in-flight picture", () => {
  const stage=storyboardStage(),camera=stage.cameras[0]!;
  camera.moveClips=[{id:'stable-clip',name:'Push',presetId:'push-in',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1},easing:{kind:'linear'}}];
  const block={...stage.shots[0]!,start:2},original=thumbnailKey(stage,block);
  const cache=new StageStoryboardThumbnailCache();
  cache.want(block.id,original);assert.equal(cache.store(block.id,original,'old-frame'),true);
  for(const change of [
    (value:any)=>{value.parameters.distance=2;},
    (value:any)=>{value.algorithmVersion=2;},
    (value:any)=>{value.start=.5;},
    (value:any)=>{value.duration=3;},
    (value:any)=>{value.startingPose.position.x+=1;},
    (value:any)=>{value.easing={kind:'bezier',controlPoints:[.2,.3,.7,.8]};},
  ]){
    const refreshed=structuredClone(stage);change(refreshed.cameras[0]!.moveClips![0]);
    const key=thumbnailKey(refreshed,block);
    assert.notEqual(key,original);
    cache.want(block.id,key);
    assert.equal(cache.image(block.id),null);
    assert.equal(cache.store(block.id,original,'late-old-frame'),false);
    assert.equal(cache.store(block.id,key,'authoritative-frame'),true);
    assert.equal(cache.image(block.id),'authoritative-frame');
  }
});
