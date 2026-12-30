import assert from "node:assert/strict";
import test from "node:test";
import {
  createLocalStage,
  STAGE_RATIOS,
  type LocalStageDocument,
  type StageShot,
} from "../../../apps/web/src/features/media-tools/stageDocument.ts";
import {
  StageStoryboardThumbnailCache,
  prepareStageStoryboardThumbnailKeys,
  stageStoryboardThumbnailSize,
} from "../../../apps/web/src/features/media-tools/stageStoryboardThumbnail.ts";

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
const thumbnailKey = (stage: LocalStageDocument, block: StageShot) =>
  prepareStageStoryboardThumbnailKeys(stage, 0)(block);

test("thumbnail identity depends on this block, its camera and its millisecond start", () => {
  const stage = storyboardStage();
  const a = stage.shots[0]!;
  const b = stage.shots[1]!;
  const key = thumbnailKey(stage, a);
  const tail = { id: "c", cameraId: "camera-2", start: 4, duration: 1 };
  for (const shots of [[a], [...stage.shots, tail], [a, { ...b, cameraId: a.cameraId, start: 4 }]]) {
    assert.equal(thumbnailKey({ ...stage, shots }, a), key, JSON.stringify(shots));
  }
  assert.notEqual(thumbnailKey(stage, { ...a, id: "another" }), key);
  assert.notEqual(thumbnailKey(stage, { ...a, cameraId: b.cameraId }), key);
  const second = thumbnailKey(stage, b);
  assert.notEqual(thumbnailKey(stage, { ...b, start: 2.5 }), second);
  for (const start of [2, 2.0004, 1.9996]) {
    assert.equal(thumbnailKey(stage, { ...b, start }), second, `start ${start}`);
  }
});

test("only pictures using the edited camera are invalidated", () => {
  const stage = storyboardStage();
  const camera = stage.cameras[0]!;
  const target = [
    { id: "k0", time: 0, value: { x: 0, y: 1, z: 0 } },
    { id: "k2", time: 2, value: { x: 3, y: 1, z: 0 } },
  ];
  for (const patch of [
    { pose: { ...camera.pose, fov: 20 } },
    { channels: { ...camera.channels!, target } },
    { keyframes: [{ id: "legacy", time: 1, value: camera.pose }] },
  ]) {
    const cameras = [{ ...camera, ...patch }, stage.cameras[1]!];
    for (const shot of stage.shots) {
      const changed = thumbnailKey({ ...stage, cameras }, shot) !== thumbnailKey(stage, shot);
      assert.equal(changed, shot.cameraId === camera.id, `${shot.id} ${Object.keys(patch)}`);
    }
  }
});

test("scene changes invalidate pictures across cameras", () => {
  const stage = storyboardStage();
  const box = stage.objects[0]!;
  const { position, rotation, scale } = box;
  const rest = { position, rotation, scale };
  const changes: Record<string, Partial<LocalStageDocument["objects"][number]>> = {
    hidden: { visible: false },
    opacity: { opacity: 0.4 },
    position: { position: { x: 5, y: 0, z: 0 } },
    rotation: { rotation: { x: 0, y: 1, z: 0 } },
    scale: { scale: { x: 2, y: 2, z: 2 } },
    animation: { keyframes: [
      { id: "k0", time: 0, value: rest },
      { id: "k3", time: 3, value: { ...rest, position: { x: 4, y: 2, z: 0 } } },
    ] },
    motion: { motionClips: [
      { id: "walk", start: 0, duration: 2, motion: { preset: "walk", speed: 1, amount: 1 } },
    ] },
  };
  const scene: Record<string, Partial<LocalStageDocument>> = {
    background: { background: "#ffffff" },
    exposure: { environment: { ...stage.environment, exposure: 1.5 } },
    ground: { environment: { ...stage.environment, groundVisible: false } },
    frame: { aspectRatio: "9:16" },
    lights: { lights: stage.lights.map(light =>
      light.id === "key" ? { ...light, intensity: light.intensity + 2 } : light) },
  };
  for (const shot of stage.shots) {
    const key = thumbnailKey(stage, shot);
    for (const [name, patch] of Object.entries(changes)) {
      const objects = [{ ...box, ...patch }];
      assert.notEqual(thumbnailKey({ ...stage, objects }, shot), key, name);
    }
    for (const [name, patch] of Object.entries(scene)) {
      assert.notEqual(thumbnailKey({ ...stage, ...patch }, shot), key, name);
    }
    assert.notEqual(prepareStageStoryboardThumbnailKeys(stage, 1)(shot), key, "asset load");
  }
});

test("labels, preview selection and local asset URLs leave pictures reusable", () => {
  const stage = storyboardStage();
  const changes: Record<string, Partial<LocalStageDocument>> = {
    rename: { cameras: stage.cameras.map(camera => ({ ...camera, name: "Renamed" })) },
    camera: { cameraSource: "camera", activeCameraId: "camera-2" },
    storyboard: { cameraSource: "storyboard", activeCameraId: "camera-1" },
    metadata: { objects: [{
      ...stage.objects[0]!, name: "Renamed", locked: true,
      thumbnailCapture: "data:image/png;base64,AAAA",
      thumbnailSource: "/api/creation/media/thumb",
      source: "/api/creation/media/model",
    }] },
  };
  for (const shot of stage.shots) {
    const key = thumbnailKey(stage, shot);
    for (const [name, patch] of Object.entries(changes)) {
      assert.equal(thumbnailKey({ ...stage, ...patch }, shot), key, name);
    }
  }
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
  cache.want("a", "key-2");
  assert.equal(cache.state("a"), "pending");
  assert.equal(cache.image("a"), null);
  assert.deepEqual(cache.pending(), [{ blockId: "a", key: "key-2" }]);
});

test("a result that arrives after its key was left is discarded: the newer picture is never overwritten", () => {
  const cache = new StageStoryboardThumbnailCache();
  cache.want("a", "key-1");
  cache.want("a", "key-2");
  assert.equal(cache.store("a", "key-1", "data:image/png;base64,old"), false);
  assert.equal(cache.state("a"), "pending", "the old result leaves the block waiting");
  assert.equal(cache.store("a", "key-2", "data:image/png;base64,new"), true);
  assert.equal(cache.image("a"), "data:image/png;base64,new");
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
  assert.deepEqual(stageStoryboardThumbnailSize("16:9"), { width: 128, height: 72 });
  const portrait = stageStoryboardThumbnailSize("9:16");
  assert.ok(portrait.width < portrait.height, JSON.stringify(portrait));
});


test("reconnected camera recipes invalidate effective thumbnail inputs and reject an old in-flight picture", () => {
  const stage=storyboardStage(),camera=stage.cameras[0]!;
  camera.moveClips=[{id:'stable-clip',name:'Push',presetId:'push-in',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1}}];
  const block={...stage.shots[0]!,start:2},original=thumbnailKey(stage,block);
  const cache=new StageStoryboardThumbnailCache();
  cache.want(block.id,original);assert.equal(cache.store(block.id,original,'old-frame'),true);
  for(const change of [
    (value:any)=>{value.parameters.distance=2;},
    (value:any)=>{value.algorithmVersion=2;},
    (value:any)=>{value.start=.5;},
    (value:any)=>{value.duration=3;},
    (value:any)=>{value.startingPose.position.x+=1;},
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
