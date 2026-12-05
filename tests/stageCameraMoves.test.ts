import test from "node:test";
import assert from "node:assert/strict";
import {
  createLocalStage,
  sampleStageCamera,
  parseLocalStageValue,
} from "../src/canvas/stageDocument.ts";

test("a persisted push-in samples the complete path and holds its endpoint without changing lens animation", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.pose = {
    position: { x: 0, y: 0, z: 10 },
    target: { x: 0, y: 0, z: 0 },
    fov: 45,
  };
  camera.moveClips = [
    {
      id: "move-1",
      name: "",
      presetId: "push-in",
      algorithmVersion: 1,
      start: 1,
      duration: 2,
      startingPose: structuredClone(camera.pose),
      parameters: { distance: 4 },
      easing: { kind: "linear" },
    },
  ];
  const reopened = parseLocalStageValue(stage);
  assert.equal(reopened.cameras[0]!.moveClips?.[0]?.id, "move-1");
  assert.equal(sampleStageCamera(reopened, camera.id, 0).position.z, 10);
  assert.equal(sampleStageCamera(reopened, camera.id, 1).position.z, 10);
  assert.equal(sampleStageCamera(reopened, camera.id, 2).position.z, 8);
  assert.equal(sampleStageCamera(reopened, camera.id, 3).position.z, 6);
  assert.equal(sampleStageCamera(reopened, camera.id, 6).position.z, 6);
});

test("pull-out preserves independent lens keys and static baseline keys; ownership rejects direct position animation", async () => {
  const { editStageCameraAt } = await import("../src/canvas/stageDocument.ts");
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.pose = {
    position: { x: 0, y: 0, z: 10 },
    target: { x: 0, y: 0, z: 0 },
    fov: 45,
  };
  camera.channels!.position = [
    { id: "static", time: 0, value: { x: 0, y: 0, z: 10 } },
  ];
  camera.channels!.focalLength = [
    { id: "wide", time: 0, value: 45 },
    { id: "tight", time: 6, value: 30 },
  ];
  camera.moveClips = [
    {
      id: "pull-1",
      name: "",
      presetId: "pull-out",
      algorithmVersion: 1,
      start: 1,
      duration: 2,
      startingPose: camera.pose,
      parameters: { distance: 4 },
      easing: { kind: "linear" },
    },
  ];
  const parsed = parseLocalStageValue(stage);
  assert.equal(sampleStageCamera(parsed, camera.id, 2).position.z, 12);
  assert.equal(sampleStageCamera(parsed, camera.id, 6).position.z, 14);
  assert.equal(sampleStageCamera(parsed, camera.id, 2).fov, 40);
  const lensEdit = editStageCameraAt(parsed, camera.id, 2, { fov: 35 });
  assert.equal(sampleStageCamera(lensEdit, camera.id, 2).fov, 35);
  assert.throws(() =>
    editStageCameraAt(parsed, camera.id, 2, {
      position: { x: 1, y: 0, z: 12 },
    }),
  );
});

test("same-camera overlaps, crossing the target and unknown algorithms reject without dropping recipes", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.moveClips = [
    {
      id: "move-1",
      name: "",
      presetId: "push-in",
      algorithmVersion: 1,
      start: 1,
      duration: 2,
      startingPose: camera.pose,
      parameters: { distance: 1 },
      easing: { kind: "linear" },
    },
  ];
  const unsupported = structuredClone(stage);
  unsupported.cameras[0]!.moveClips![0]!.algorithmVersion = 2 as 1;
  assert.throws(() => parseLocalStageValue(unsupported));
  const crossing = structuredClone(stage);
  crossing.cameras[0]!.moveClips![0]!.parameters.distance = 100;
  assert.throws(() => parseLocalStageValue(crossing));
  camera.moveClips.push({
    ...structuredClone(camera.moveClips[0]!),
    id: "overlap",
    start: 2,
  });
  assert.throws(() => parseLocalStageValue(stage));
});

test("a constant channel is the effective baseline even when it differs from the stored base pose", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.channels!.position = [
    { id: "static", time: 0, value: { x: 0, y: 0, z: 10 } },
    { id: "same", time: 5, value: { x: 0, y: 0, z: 10 } },
  ];
  camera.channels!.target = [
    { id: "target", time: 0, value: { x: 0, y: 0, z: 0 } },
  ];
  camera.moveClips = [
    {
      id: "move",
      name: "",
      presetId: "push-in",
      algorithmVersion: 1,
      start: 1,
      duration: 2,
      startingPose: {
        position: { x: 0, y: 0, z: 10 },
        target: { x: 0, y: 0, z: 0 },
        fov: 45,
      },
      parameters: { distance: 4 },
      easing: { kind: "linear" },
    },
  ];
  const parsed = parseLocalStageValue(stage);
  assert.equal(sampleStageCamera(parsed, camera.id, 0).position.z, 10);
  assert.equal(sampleStageCamera(parsed, camera.id, 3).position.z, 6);
});

test("recipe-only changes create a single undoable history step and keep the same identity on redo", async () => {
  const { sameLocalStage } = await import("../src/canvas/stageDocument.ts");
  const { createStageHistory, commitStageHistory, navigateStageHistory } =
    await import("../src/canvas/stageHistory.ts");
  const initial = createLocalStage();
  const next = structuredClone(initial);
  const camera = next.cameras[0]!;
  camera.moveClips = [
    {
      id: "move",
      name: "",
      presetId: "push-in",
      algorithmVersion: 1,
      start: 1,
      duration: 2,
      startingPose: camera.pose,
      parameters: { distance: 1 },
      easing: { kind: "linear" },
    },
  ];
  assert.equal(sameLocalStage(initial, next), false);
  const applied = commitStageHistory(createStageHistory(initial), next);
  assert.equal(applied.past.length, 1);
  const changed = structuredClone(next);
  changed.cameras[0]!.moveClips![0]!.parameters.distance = 2;
  assert.equal(sameLocalStage(next, changed), false);
  const retimed = structuredClone(next);
  retimed.cameras[0]!.moveClips![0]!.start = 2;
  assert.equal(sameLocalStage(next, retimed), false);
  assert.equal(
    navigateStageHistory(navigateStageHistory(applied, "undo"), "redo").present
      .cameras[0]!.moveClips![0]!.id,
    "move",
  );
});

test("frontend recipe defaults match the shared write contract", () => {
  const stage = createLocalStage();
  const camera = stage.cameras[0]!;
  camera.moveClips = [
    {
      id: "defaults",
      presetId: "push-in",
      start: 0,
      duration: 2,
      startingPose: camera.pose,
    } as never,
  ];
  const clip = parseLocalStageValue(stage).cameras[0]!.moveClips![0]!;
  assert.equal(clip.algorithmVersion, 1);
  assert.equal(clip.name, "");
  assert.equal(clip.parameters.distance, 1);
  assert.deepEqual(clip.easing, { kind: "linear" });
});

test("retiming snaps only the edited endpoint and remaps the complete path", async () => {
  const { retimeCameraMove, sampleCameraMove } =
    await import("../src/canvas/stageCameraMoves.ts");
  const stage = createLocalStage();
  const clip = {
    id: "timing",
    name: "",
    presetId: "push-in" as const,
    algorithmVersion: 1 as const,
    start: 1.1,
    duration: 2,
    startingPose: stage.cameras[0]!.pose,
    parameters: { distance: 1 },
    easing: { kind: "linear" as const },
  };
  const moved = retimeCameraMove(clip, "move", 2.22, 30);
  assert.equal(moved.start, 2.233333333);
  assert.equal(moved.duration, 2);
  const left = retimeCameraMove(clip, "left", 0.75, 30, false);
  assert.deepEqual([left.start, left.duration], [0.75, 2.35]);
  const right = retimeCameraMove(clip, "right", 4.22, 30);
  assert.deepEqual([right.start, right.duration], [1.1, 3.133333333]);
  assert.deepEqual(sampleCameraMove(right, 1), sampleCameraMove(clip, 1));
  assert.deepEqual(sampleCameraMove(left, 0), sampleCameraMove(clip, 0));
  assert.equal(clip.duration, 2);
});

test("lateral translation preserves a captured fixed target and parallel sightlines translate both endpoints", () => {
  for (const viewingPolicy of ["fixed-target", "parallel-sightline"] as const) {
    const stage = createLocalStage();
    const camera = stage.cameras[0]!;
    camera.pose = { position: {x: 0,y: 2,z: 10}, target: {x: 0,y: 2,z: 0}, fov: 45 };
    camera.moveClips = [{id: "truck",name: "",presetId: "lateral",algorithmVersion: 1,start: 1,duration: 2,
      startingPose: structuredClone(camera.pose),parameters: {distance: 4,direction: "right",viewingPolicy},easing: {kind: "linear"}}];
    const reopened = parseLocalStageValue(stage);
    for (const [time,x] of [[1,0],[2,2],[3,4],[6,4]]) {
      const pose = sampleStageCamera(reopened,camera.id,time!);
      assert.deepEqual(pose.position, {x,y: 2,z: 10});
      assert.deepEqual(pose.target, {x: viewingPolicy === "fixed-target" ? 0 : x,y: 2,z: 0});
    }
  }
});

test("elevation reaches measured endpoints, duration scales speed, easing changes progress, and unowned channels remain editable", async () => {
  const {editStageCameraAt, sampleStageCameraUp} = await import("../src/canvas/stageDocument.ts");
  for (const presetId of ["rise", "descend"] as const) {
    for (const viewingPolicy of ["fixed-target","parallel-sightline"] as const) {
      const stage=createLocalStage(), camera=stage.cameras[0]!;
      camera.pose={position:{x:0,y:2,z:10},target:{x:0,y:2,z:0},fov:45};
      camera.channels!.up=[{id:"up",time:0,value:{x:0,y:1,z:0}},{id:"bank",time:6,value:{x:.6,y:1,z:0}}];
      camera.moveClips=[{id:"elevate",name:"",presetId,algorithmVersion:1,start:1,duration:4,startingPose:structuredClone(camera.pose),parameters:{distance:4,viewingPolicy},easing:{kind:"linear"}}];
      const parsed=parseLocalStageValue(stage), sign=presetId === "rise" ? 1 : -1;
      assert.deepEqual(sampleStageCamera(parsed,camera.id,1).position,{x:0,y:2,z:10});
      assert.deepEqual(sampleStageCamera(parsed,camera.id,3).position,{x:0,y:2+sign*2,z:10});
      assert.deepEqual(sampleStageCamera(parsed,camera.id,5).position,{x:0,y:2+sign*4,z:10});
      assert.equal(sampleStageCamera(parsed,camera.id,3).target.y,viewingPolicy === "fixed-target" ? 2 : 2+sign*2);
      assert.deepEqual(sampleStageCameraUp(parsed,camera.id,3),{x:.3,y:1,z:0});
      const lens=editStageCameraAt(parsed,camera.id,3,{fov:35});
      assert.equal(sampleStageCamera(lens,camera.id,3).fov,35);
      const faster=structuredClone(parsed); faster.cameras[0]!.moveClips![0]!.duration=2;
      assert.equal(sampleStageCamera(faster,camera.id,2).position.y,2+sign*2);
      assert.equal(sampleStageCamera(faster,camera.id,3).position.y,2+sign*4);
      const eased=structuredClone(parsed); eased.cameras[0]!.moveClips![0]!.easing={kind:"bezier",controlPoints:[0.42,0,0.58,1]};
      const quarter=Math.abs(sampleStageCamera(eased,camera.id,2).position.y-2);
      assert.ok(quarter>.51 && quarter<.53,"independent cubic ease-in/out quarter sample is approximately 0.129162 × 4 m");
    }
  }
});

test("translation admission rejects ambiguous lateral axes, missing policies and target crossings inside the path", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:0},target:{x:0,y:1,z:0},fov:45};
  camera.moveClips=[{id:"cross",name:"",presetId:"rise",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:2,viewingPolicy:"fixed-target"},easing:{kind:"linear"}}];
  assert.throws(()=>parseLocalStageValue(stage));
  camera.moveClips[0]!.parameters.viewingPolicy="parallel-sightline";
  camera.channels!.up=[{id:"up",time:0,value:{x:1,y:0,z:0}}];
  assert.equal(sampleStageCamera(parseLocalStageValue(stage),camera.id,3).target.y,3);
  camera.moveClips[0]!.presetId="lateral";camera.moveClips[0]!.parameters.direction="right";
  assert.throws(()=>parseLocalStageValue(stage));
  camera.moveClips[0]!.presetId="rise";delete camera.moveClips[0]!.parameters.viewingPolicy;
  assert.throws(()=>parseLocalStageValue(stage));
});

test("lateral direction uses the opening horizontal sightline, including diagonal and elevated compositions", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:3,y:7,z:4},target:{x:0,y:2,z:0},fov:45};
  camera.moveClips=[{id:"diagonal",name:"",presetId:"lateral",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:5,direction:"left",viewingPolicy:"parallel-sightline"},easing:{kind:"linear"}}];
  const parsed=parseLocalStageValue(stage);
  assert.deepEqual(sampleStageCamera(parsed,camera.id,2).position,{x:1,y:7,z:5.5});
  assert.deepEqual(sampleStageCamera(parsed,camera.id,3).position,{x:-1,y:7,z:7});
  assert.deepEqual(sampleStageCamera(parsed,camera.id,3).target,{x:-4,y:2,z:3});
});

test("orbit and half arc follow a world Y circle with a rotating sightline, preserving the opening pose", () => {
  for (const presetId of ["orbit", "half-arc"] as const) {
    const stage=createLocalStage(), camera=stage.cameras[0]!;
    camera.pose={position:{x:2,y:3,z:12},target:{x:3,y:1,z:2},fov:45};
    camera.moveClips=[{id:"arc",name:"",presetId,algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,center:{x:2,y:0,z:2},orbitDirection:"clockwise",sweep:180},easing:{kind:"linear"}}];
    const parsed=parseLocalStageValue(stage);
    const start=sampleStageCamera(parsed,camera.id,1),mid=sampleStageCamera(parsed,camera.id,2),end=sampleStageCamera(parsed,camera.id,3);
    assert.deepEqual(start,camera.pose);
    assert.ok(Math.abs(mid.position.x-12)<1e-10 && Math.abs(mid.position.z-2)<1e-10);
    assert.ok(Math.abs(mid.target.x-2)<1e-10 && Math.abs(mid.target.z-1)<1e-10);
    assert.ok(Math.abs(end.position.x-2)<1e-10 && Math.abs(end.position.z+8)<1e-10);
    assert.equal(mid.position.y,3);assert.equal(mid.target.y,1);
    assert.deepEqual(sampleStageCamera(parsed,camera.id,6),end);
  }
});

test("orbit recipes validate radius and angles, reverse direction and preserve independent channels and history", async () => {
  const {sameLocalStage,sampleStageCameraUp,editStageCameraAt}=await import("../src/canvas/stageDocument.ts");
  const {prepareStageStoryboardThumbnailKeys}=await import("../src/canvas/stageStoryboardThumbnail.ts");
  const {createStageHistory,commitStageHistory,navigateStageHistory}=await import("../src/canvas/stageHistory.ts");
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:2,z:10},target:{x:0,y:1,z:0},fov:45};
  camera.channels!.up=[{id:"up",time:0,value:{x:0,y:1,z:0}},{id:"bank",time:6,value:{x:.6,y:1,z:0}}];
  camera.channels!.focalLength=[{id:"wide",time:0,value:45},{id:"tight",time:6,value:30}];
  camera.moveClips=[{id:"arc",name:"",presetId:"orbit",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,center:{x:0,y:1,z:0},orbitDirection:"counterclockwise",sweep:180},easing:{kind:"linear"}}];
  const parsed=parseLocalStageValue(stage),mid=sampleStageCamera(parsed,camera.id,2);
  assert.ok(Math.abs(mid.position.x+10)<1e-10 && Math.abs(mid.position.z)<1e-10);
  assert.deepEqual(mid.target,camera.pose.target);assert.equal(mid.fov,40);
  assert.ok(Math.abs(sampleStageCameraUp(parsed,camera.id,2).x-.2)<1e-10);
  assert.equal(sampleStageCamera(editStageCameraAt(parsed,camera.id,2,{fov:35}),camera.id,2).fov,35);
  assert.throws(()=>editStageCameraAt(parsed,camera.id,2,{target:{x:1,y:1,z:0}}));
  const block={id:"shot",cameraId:camera.id,start:2,duration:1};
  for (const change of [{sweep:90},{center:{x:1,y:1,z:0}},{orbitDirection:"clockwise" as const}]) {
    const edited=structuredClone(parsed);Object.assign(edited.cameras[0]!.moveClips![0]!.parameters,change);
    assert.equal(sameLocalStage(parsed,edited),false);
    assert.notEqual(prepareStageStoryboardThumbnailKeys(parsed,0)(block),prepareStageStoryboardThumbnailKeys(edited,0)(block));
    const history=commitStageHistory(createStageHistory(parsed),edited);
    assert.ok(sameLocalStage(navigateStageHistory(history,"undo").present,parsed));
    assert.ok(sameLocalStage(navigateStageHistory(navigateStageHistory(history,"undo"),"redo").present,edited));
  }
  for (const change of [{sweep:0},{sweep:361},{sweep:NaN},{center:{x:0,y:0,z:10}},{center:undefined},{orbitDirection:undefined}]) {
    const invalid=structuredClone(parsed);Object.assign(invalid.cameras[0]!.moveClips![0]!.parameters,change);
    assert.throws(()=>parseLocalStageValue(invalid));
  }
  const half=structuredClone(parsed);half.cameras[0]!.moveClips![0]!.presetId="half-arc";half.cameras[0]!.moveClips![0]!.parameters.sweep=90;
  assert.throws(()=>parseLocalStageValue(half));
  const full=structuredClone(parsed);full.cameras[0]!.moveClips![0]!.parameters.sweep=360;
  assert.ok(Math.abs(sampleStageCamera(parseLocalStageValue(full),camera.id,2).position.z+10)<1e-10,"full-circle midpoint cannot be an endpoint interpolation");
});

test("orbit admission rejects finite centers whose derived circular bounds overflow", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.moveClips=[{id:"overflow",name:"",presetId:"orbit",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:1,center:{x:-1e308,y:0,z:-1e308},orbitDirection:"clockwise",sweep:360},easing:{kind:"linear"}}];
  assert.throws(()=>parseLocalStageValue(stage));
});

test("orbit rejects a finite center that collapses camera and target together at its midpoint", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:"collapse",name:"",presetId:"orbit",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:1,center:{x:1e18,y:0,z:0},orbitDirection:"clockwise",sweep:180},easing:{kind:"linear"}}];
  // At90°, both coordinates round to(1e18,0,1e18), losing the10m viewing vector.
  const midpoint=sampleStageCamera(stage,camera.id,2);
  assert.deepEqual(midpoint.position,midpoint.target);
  assert.throws(()=>parseLocalStageValue(stage));
});

test("spiral rise rotates and elevates the captured camera and target with independent measured height", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:2,y:3,z:12},target:{x:3,y:1,z:2},fov:45};
  camera.moveClips=[{id:"spiral",name:"",presetId:"spiral-rise",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,center:{x:2,y:0,z:2},orbitDirection:"clockwise",sweep:180,height:4},easing:{kind:"linear"}}];
  const parsed=parseLocalStageValue(stage);
  assert.deepEqual(sampleStageCamera(parsed,camera.id,1),camera.pose);
  const mid=sampleStageCamera(parsed,camera.id,2),end=sampleStageCamera(parsed,camera.id,3);
  assert.ok(Math.abs(mid.position.x-12)<1e-10 && Math.abs(mid.position.z-2)<1e-10);
  assert.ok(Math.abs(mid.target.x-2)<1e-10 && Math.abs(mid.target.z-1)<1e-10);
  assert.equal(mid.position.y,5);assert.equal(mid.target.y,3);
  assert.equal(end.position.y,7);assert.equal(end.target.y,5);
  assert.deepEqual(sampleStageCamera(parsed,camera.id,6),end);
});

test("spiral height edits invalidate history and thumbnails; easing and either stretch retain the complete path", async () => {
  const {sameLocalStage}=await import("../src/canvas/stageDocument.ts");
  const {retimeCameraMove}=await import("../src/canvas/stageCameraMoves.ts");
  const {prepareStageStoryboardThumbnailKeys}=await import("../src/canvas/stageStoryboardThumbnail.ts");
  const {createStageHistory,commitStageHistory,navigateStageHistory}=await import("../src/canvas/stageHistory.ts");
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:3,z:10},target:{x:0,y:1,z:0},fov:45};
  camera.channels!.focalLength=[{id:"a",time:0,value:45},{id:"b",time:6,value:30}];
  camera.channels!.up=[{id:"u",time:0,value:{x:0,y:1,z:0}},{id:"v",time:6,value:{x:.6,y:1,z:0}}];
  camera.moveClips=[{id:"s",name:"",presetId:"spiral-rise",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:1,center:{x:0,y:0,z:0},orbitDirection:"counterclockwise",sweep:180,height:4},easing:{kind:"bezier",controlPoints:[1/3,0,2/3,0]}}];
  const parsed=parseLocalStageValue(stage),mid=sampleStageCamera(parsed,camera.id,2);
  // x(t)=t, y(t)=t^3: halfway in time is 1/8 path progress (22.5 degrees and .5m).
  assert.ok(Math.abs(mid.position.x+3.82683432365)<1e-4);assert.ok(Math.abs(mid.position.y-3.5)<1e-4);
  assert.equal(mid.fov,40);
  for(const [edge,time] of [["left",0],["right",5]] as const){
    const stretched=structuredClone(parsed);stretched.cameras[0]!.moveClips![0]=retimeCameraMove(camera.moveClips[0]!,edge,time,24,false);
    const clip=stretched.cameras[0]!.moveClips![0]!;
    const sample=sampleStageCamera(parseLocalStageValue(stretched),camera.id,clip.start+clip.duration/2);
    assert.deepEqual(sample.position,mid.position);assert.deepEqual(sample.target,mid.target);
    assert.ok(Math.abs(sampleStageCamera(stretched,camera.id,clip.start+clip.duration).position.y-7)<1e-4);
  }
  const edited=structuredClone(parsed);edited.cameras[0]!.moveClips![0]!.parameters.height=6;
  assert.equal(sameLocalStage(parsed,edited),false);
  const shot={id:"shot",cameraId:camera.id,start:2,duration:1};
  assert.notEqual(prepareStageStoryboardThumbnailKeys(parsed,0)(shot),prepareStageStoryboardThumbnailKeys(edited,0)(shot));
  const history=commitStageHistory(createStageHistory(parsed),edited);
  assert.ok(sameLocalStage(navigateStageHistory(history,"undo").present,parsed));
  assert.ok(sameLocalStage(navigateStageHistory(navigateStageHistory(history,"undo"),"redo").present,edited));
  for(const height of [undefined,0,-1,10001,NaN,Infinity]){
    const invalid=structuredClone(parsed);invalid.cameras[0]!.moveClips![0]!.parameters.height=height;
    assert.throws(()=>parseLocalStageValue(invalid));
  }
  for(const y of [-1e308,1e308]){
    const invalid=structuredClone(parsed);invalid.cameras[0]!.pose.position.y=y;invalid.cameras[0]!.pose.target.y=y;invalid.cameras[0]!.moveClips![0]!.startingPose=structuredClone(invalid.cameras[0]!.pose);
    assert.throws(()=>parseLocalStageValue(invalid));
  }
});


test("spiral admission proves orientation over the entire yaw and independent up animation", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:2,z:10},target:{x:0,y:1,z:0},fov:45};
  camera.moveClips=[{id:"s",name:"",presetId:"spiral-rise",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:1,center:{x:0,y:0,z:0},orbitDirection:"clockwise",sweep:360,height:4},easing:{kind:"linear"}}];
  camera.channels!.up=[{id:"u",time:0,value:{x:0,y:1,z:0}},{id:"v",time:6,value:{x:.6,y:1,z:0}}];
  assert.doesNotThrow(()=>parseLocalStageValue(stage));
  for(const up of [{x:0,y:0,z:0},{x:0,y:.1,z:1}]){
    const invalid=structuredClone(stage);invalid.cameras[0]!.channels!.up=[{id:"bad",time:0,value:up}];
    assert.throws(()=>parseLocalStageValue(invalid));
  }
  camera.channels!.up[1]!.value={x:0,y:-1,z:0};
  assert.throws(()=>parseLocalStageValue(stage));
});


test("spiral accepts safe horizontal static up and rejects an interior collinearity with valid endpoints", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:2,z:10},target:{x:0,y:1,z:0},fov:45};
  camera.channels!.up=[{id:"horizontal",time:0,value:{x:1,y:0,z:0}}];
  camera.moveClips=[{id:"s",name:"",presetId:"spiral-rise",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:1,center:{x:0,y:0,z:0},orbitDirection:"clockwise",sweep:180,height:4},easing:{kind:"linear"}}];
  assert.doesNotThrow(()=>parseLocalStageValue(stage));
  // A horizontal sightline meets horizontal X up at90 degrees, while endpoints face +/-Z.
  camera.pose.target.y=2;camera.moveClips[0]!.startingPose=structuredClone(camera.pose);
  assert.throws(()=>parseLocalStageValue(stage));
});

test("pan and tilt rotate sightline through known angles while leaving position and lens independent", async () => {
  const { editStageCameraAt } = await import("../src/canvas/stageDocument.ts");
  for (const [presetId, parameters, middle, end] of [
    ["pan-left", { angle:90 }, {x:-Math.SQRT1_2*10,y:0,z:10-Math.SQRT1_2*10}, {x:-10,y:0,z:10}],
    ["pan-right", { angle:90 }, {x:Math.SQRT1_2*10,y:0,z:10-Math.SQRT1_2*10}, {x:10,y:0,z:10}],
    ["tilt", { angle:60, tiltDirection:"up" }, {x:0,y:5,z:10-Math.sqrt(75)}, {x:0,y:Math.sqrt(75),z:5}],
    ["tilt", { angle:60, tiltDirection:"down" }, {x:0,y:-5,z:10-Math.sqrt(75)}, {x:0,y:-Math.sqrt(75),z:5}],
  ] as const) {
    const stage=createLocalStage(), camera=stage.cameras[0]!;
    camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
    camera.channels!.position=[{id:"start",time:1,value:{...camera.pose.position}}];
    camera.moveClips=[{id:"angular",name:"",presetId,algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,...parameters},easing:{kind:"linear"}}];
    const parsed=parseLocalStageValue(stage);
    for (const [time,target] of [[1,camera.pose.target],[2,middle],[3,end],[5,end]] as const) {
      const sample=sampleStageCamera(parsed,camera.id,time);
      assert.deepEqual(sample.position,{x:0,y:0,z:10});
      for (const axis of ["x","y","z"] as const) assert.ok(Math.abs(sample.target[axis]-target[axis])<1e-6);
    }
    const edited=editStageCameraAt(parsed,camera.id,2,{position:{x:3,y:2,z:12},fov:35});
    const sample=sampleStageCamera(edited,camera.id,2);
    assert.deepEqual(sample.position,{x:3,y:2,z:12});
    assert.equal(sample.fov,35);
    for (const axis of ["x","y","z"] as const) assert.ok(Math.abs(sample.target[axis]-middle[axis]-({x:3,y:2,z:2})[axis])<1e-6);
    assert.throws(()=>editStageCameraAt(parsed,camera.id,2,{target:{x:4,y:0,z:0}}));
  }
});


test("adjacent angular moves join relative sightlines across independent animated positions and later edits",()=>{
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.channels!.position=[{id:"a",time:0,value:{x:0,y:0,z:10}},{id:"start",time:1,value:{x:0,y:0,z:10}},{id:"b",time:6,value:{x:6,y:0,z:10}}];
  camera.moveClips=[{id:"left",name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,angle:90},easing:{kind:"linear"}}];
  const first=parseLocalStageValue(stage);
  const boundary=sampleStageCamera(first,camera.id,3);
  first.cameras[0]!.moveClips!.push({id:"right",name:"",presetId:"pan-right",algorithmVersion:1,start:3,duration:2,startingPose:boundary,parameters:{distance:1,angle:90},easing:{kind:"linear"}});
  const joined=parseLocalStageValue(first);
  assert.deepEqual(sampleStageCamera(joined,camera.id,3),boundary);
  assert.ok(Math.abs(sampleStageCamera(joined,camera.id,5).target.x-4.8)<1e-6);
  joined.cameras[0]!.channels!.position[2]!.value.x=12;
  const edited=parseLocalStageValue(joined);
  assert.ok(Math.abs(sampleStageCamera(edited,camera.id,3).target.x+5.2)<1e-6);
});

test("angular admission rejects full-path orientation singularities and unrepresentable target offsets",()=>{
  for(const change of ["zero","vertical","interior","animated-zero","overflow","tilt-crossing"]){
    const stage=createLocalStage(),camera=stage.cameras[0]!;
    camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
    if(change === "zero") camera.pose.target={...camera.pose.position};
    if(change === "vertical") camera.pose.target={x:0,y:10,z:10};
    if(change === "interior") camera.channels!.up=[{id:"up",time:0,value:{x:-1,y:0,z:0}}];
    if(change === "animated-zero") camera.channels!.up=[{id:"a",time:0,value:{x:0,y:1,z:0}},{id:"b",time:6,value:{x:0,y:-1,z:0}}];
    if(change === "overflow") camera.channels!.position=[{id:"huge",time:0,value:{x:1e308,y:0,z:10}}];
    if(change === "tilt-crossing") camera.pose.target={x:0,y:10,z:0};
    camera.moveClips=[{id:"bad",name:"",presetId:change === "tilt-crossing" ? "tilt" : "pan-left",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,angle:change === "tilt-crossing" ? 80 : 180,tiltDirection:"up"},easing:{kind:"linear"}}];
    assert.throws(()=>parseLocalStageValue(stage),change);
  }
});

test("target-only moves preserve earlier position holds, angle history and thumbnail invalidation",async()=>{
  const {createStageHistory,commitStageHistory,navigateStageHistory}=await import("../src/canvas/stageHistory.ts");
  const {prepareStageStoryboardThumbnailKeys}=await import("../src/canvas/stageStoryboardThumbnail.ts");
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:"push",name:"",presetId:"push-in",algorithmVersion:1,start:0,duration:1,startingPose:structuredClone(camera.pose),parameters:{distance:2},easing:{kind:"linear"}}, {id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:{position:{x:0,y:0,z:8},target:{x:0,y:0,z:0},fov:45},parameters:{distance:1,angle:90},easing:{kind:"linear"}}];
  const parsed=parseLocalStageValue(stage);
  assert.deepEqual(sampleStageCamera(parsed,camera.id,2).position,{x:0,y:0,z:8});
  assert.ok(Math.abs(sampleStageCamera(parsed,camera.id,3).target.x+8)<1e-6);
  const edited=structuredClone(parsed);edited.cameras[0]!.moveClips![1]!.parameters.angle=60;
  const history=commitStageHistory(createStageHistory(parsed),edited);
  assert.equal(navigateStageHistory(history,"undo").present.cameras[0]!.moveClips![1]!.parameters.angle,90);
  assert.equal(navigateStageHistory(navigateStageHistory(history,"undo"),"redo").present.cameras[0]!.moveClips![1]!.parameters.angle,60);
  const shot={id:"shot",cameraId:camera.id,start:1,duration:2};
  assert.notEqual(prepareStageStoryboardThumbnailKeys(parsed,0)(shot),prepareStageStoryboardThumbnailKeys(edited,0)(shot));
});

test("a target-only move preserves a static position-key baseline when joining the next positional move",()=>{
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.channels!.position=[{id:"static",time:0,value:{x:5,y:0,z:10}}];
  camera.moveClips=[{id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:{...camera.pose,position:{x:5,y:0,z:10}},parameters:{distance:1,angle:90},easing:{kind:"linear"}}];
  const parsed=parseLocalStageValue(stage),boundary=sampleStageCamera(parsed,camera.id,3);
  parsed.cameras[0]!.moveClips!.push({id:"push",name:"",presetId:"push-in",algorithmVersion:1,start:3,duration:1,startingPose:boundary,parameters:{distance:1},easing:{kind:"linear"}});
  assert.deepEqual(sampleStageCamera(parseLocalStageValue(parsed),camera.id,3),boundary);
});


test("positive-start pan rejects a stale reference position and position curves that change its opening target",()=>{
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:{...camera.pose,position:{x:1,y:0,z:10}},parameters:{distance:1,angle:30},easing:{kind:"linear"}}];
  assert.throws(()=>parseLocalStageValue(stage));
  camera.moveClips[0]!.startingPose=structuredClone(camera.pose);
  camera.channels!.position=[{id:"a",time:0,value:{x:0,y:0,z:10}},{id:"b",time:4,value:{x:4,y:0,z:10}}];
  assert.throws(()=>parseLocalStageValue(stage));
  camera.moveClips[0]!.start=0;
  assert.doesNotThrow(()=>parseLocalStageValue(stage));
});

test("angular admission rejects finite independent position keys whose interpolation subtraction overflows",()=>{
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:0},target:{x:0,y:0,z:-1e307},fov:45};
  camera.channels!.position=[{id:"a",time:0,value:{x:-1e308,y:0,z:0}},{id:"b",time:4,value:{x:1e308,y:0,z:0}}];
  camera.moveClips=[{id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:0,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,angle:30},easing:{kind:"linear"}}];
  assert.throws(()=>parseLocalStageValue(stage));
});

test("roll owns up only, adds to static roll, and follows independently animated sightlines", async () => {
  const { sampleStageCameraUp } = await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage(), camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45,roll:Math.PI/6};
  camera.moveClips=[{id:'roll',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,angle:90,baselineUp:{x:0,y:1,z:0}},easing:{kind:'linear'}}];
  camera.channels!.position=[{id:'a',time:0,value:{x:0,y:0,z:10}},{id:'b',time:6,value:{x:6,y:0,z:10}}];
  camera.channels!.target=[{id:'a',time:0,value:{x:0,y:0,z:0}},{id:'b',time:6,value:{x:6,y:0,z:0}}];
  const parsed=parseLocalStageValue(stage);
  assert.deepEqual(sampleStageCamera(parsed,camera.id,2).position,{x:2,y:0,z:10});
  assert.deepEqual(sampleStageCamera(parsed,camera.id,2).target,{x:2,y:0,z:0});
  const mid=sampleStageCameraUp(parsed,camera.id,2), end=sampleStageCameraUp(parsed,camera.id,3);
  assert.ok(Math.abs(mid.x+Math.SQRT1_2)<1e-9 && Math.abs(mid.y-Math.SQRT1_2)<1e-9);
  assert.ok(Math.abs(end.x+1)<1e-9 && Math.abs(end.y)<1e-9);
  assert.deepEqual(sampleStageCameraUp(parsed,camera.id,6),end);
  assert.equal(sampleStageCamera(parsed,camera.id,2).roll,Math.PI/6);
});

test('roll admission enforces up ownership and continuous captured up while rejecting interior singularities', async()=>{
  const {sampleStageCameraUp}=await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:2,startingPose:c.pose,parameters:{distance:1,angle:90,baselineUp:{x:0,y:1,z:0}},easing:{kind:'linear'}}];
  const first=parseLocalStageValue(stage);
  const next=structuredClone(c.moveClips[0]!);next.id='r2';next.start=3;next.parameters.baselineUp=sampleStageCameraUp(first,c.id,3);next.parameters.angle=-90;
  c.moveClips.push(next);
  assert.ok(Math.abs(sampleStageCameraUp(parseLocalStageValue(stage),c.id,5).y-1)<1e-9);
  const bad=structuredClone(stage);bad.cameras[0]!.moveClips![1]!.parameters.baselineUp={x:0,y:1,z:0};
  assert.throws(()=>parseLocalStageValue(bad));
  for(const target of [{x:0,y:0,z:20},{x:0,y:10,z:10}]){
    const bad=structuredClone(first);bad.cameras[0]!.channels!.target=[{id:'a',time:0,value:{x:0,y:0,z:0}},{id:'b',time:6,value:target}];assert.throws(()=>parseLocalStageValue(bad));
  }
  const animated=structuredClone(first);animated.cameras[0]!.channels!.up=[{id:'a',time:0,value:{x:0,y:1,z:0}},{id:'b',time:6,value:{x:1,y:1,z:0}}];assert.throws(()=>parseLocalStageValue(animated));
});

test('preview and frozen export camera orientation combines dynamic 45 and static 30 degrees',async()=>{
  const THREE=await import('three');
  const {sampleStageCameraUp}=await import('../src/canvas/stageDocument.ts');
  const {poseStagePreviewCamera}=await import('../src/canvas/stageStoryboardThumbnailRender.ts');
  const {stageExportPlan}=await import('../src/canvas/stageStoryboard.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45,roll:Math.PI/6};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:2,startingPose:c.pose,parameters:{distance:1,angle:90,baselineUp:{x:0,y:1,z:0}},easing:{kind:'linear'}}];
  const plan=stageExportPlan(stage,c.id);
  const view=new THREE.PerspectiveCamera();
  poseStagePreviewCamera(view,sampleStageCamera(stage,c.id,2),sampleStageCameraUp(stage,c.id,2),1);
  const up=new THREE.Vector3(0,1,0).applyQuaternion(view.quaternion);
  assert.ok(Math.abs(up.x+.9659258262890683)<1e-9 && Math.abs(up.y-.25881904510252074)<1e-9);
  c.moveClips[0]!.parameters.angle=10;
  c.moveClips[0]!.parameters.baselineUp!.x=1;
  c.moveClips[0]!.parameters.baselineUp!.y=0;
  const exported=new THREE.PerspectiveCamera();poseStagePreviewCamera(exported,plan.sampleAt(2).camera,plan.upAt(2),1);
  assert.ok(view.quaternion.angleTo(exported.quaternion)<1e-7,'export freezes and poses the accepted up alongside camera pose');
});

test('roll rejects finite independent view coordinates whose derived norm overflows',()=>{
  const stage=createLocalStage(),c=stage.cameras[0]!;c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.channels!.position=[{id:'huge',time:0,value:{x:1.5e308,y:1.5e308,z:1.5e308}}];
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:2,startingPose:c.pose,parameters:{distance:1,angle:90,baselineUp:{x:0,y:1,z:0}},easing:{kind:'linear'}}];
  assert.throws(()=>parseLocalStageValue(stage));
});

test('held roll follows later target-only movement without restoring stale position, target or FOV',async()=>{
  const {sampleStageCameraUp}=await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:1,startingPose:c.pose,parameters:{distance:1,angle:60,baselineUp:{x:0,y:1,z:0}},easing:{kind:'linear'}},{id:'p',name:'',presetId:'pan-left',algorithmVersion:1,start:2,duration:2,startingPose:c.pose,parameters:{distance:1,angle:30},easing:{kind:'linear'}}];
  const parsed=parseLocalStageValue(stage),pose=sampleStageCamera(parsed,c.id,4),up=sampleStageCameraUp(parsed,c.id,4);
  assert.ok(Math.abs(pose.target.x+5)<1e-9);
  for(const [actual,expected] of [[up.x,-.75],[up.y,.5],[up.z,.4330127018922193]])assert.ok(Math.abs(actual-expected)<1e-9);
  const manual=structuredClone(stage);manual.cameras[0]!.moveClips!.pop();manual.cameras[0]!.moveClips![0]!.parameters.angle=90;
  manual.cameras[0]!.channels!.target=[{id:'a',time:0,value:{x:0,y:0,z:0}},{id:'b',time:6,value:{x:6,y:0,z:0}}];
  const redirected=sampleStageCameraUp(parseLocalStageValue(manual),c.id,6);
  assert.ok(Math.abs(redirected.x+.8574929257125441)<1e-9 && Math.abs(redirected.z+.5144957554275265)<1e-9);
});

test('accepted export copies neighboring recipe center, starting pose and authored up vectors',async()=>{
  const {stageExportPlan}=await import('../src/canvas/stageStoryboard.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.channels!.up=[{id:'up',time:0,value:{x:0,y:2,z:0}}];
  c.moveClips=[{id:'orbit',name:'',presetId:'orbit',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{distance:1,center:{x:0,y:0,z:0},sweep:90,orbitDirection:'clockwise'},easing:{kind:'linear'}}];
  const plan=stageExportPlan(stage,c.id),before=plan.sampleAt(2),up=plan.upAt(2);
  c.moveClips[0]!.parameters.center!.x=3;
  c.moveClips[0]!.startingPose.position.z=20;c.moveClips[0]!.startingPose.target.x=2;
  c.channels!.up[0]!.value.z=1;c.pose.position.x=8;
  assert.deepEqual(plan.sampleAt(2),before);assert.deepEqual(plan.upAt(2),up);
});

test('dolly zoom preserves anchor scale with nonlinear FOV throughout its path and endpoint hold', () => {
  const stage=createLocalStage(), camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:90};
  camera.moveClips=[{id:'dolly',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{anchor:{x:0,y:0,z:0},distance:5},easing:{kind:'linear'}}];
  const reopened=parseLocalStageValue(stage);
  assert.equal(sampleStageCamera(reopened,camera.id,0).fov,90);
  assert.equal(sampleStageCamera(reopened,camera.id,2).position.z,7.5);
  assert.ok(Math.abs(sampleStageCamera(reopened,camera.id,2).fov-106.26020470831196)<1e-9);
  assert.ok(Math.abs(sampleStageCamera(reopened,camera.id,3).fov-126.86989764584402)<1e-9);
  assert.deepEqual(sampleStageCamera(reopened,camera.id,3),sampleStageCamera(reopened,camera.id,6));
  for(const at of [1,1.2,1.7,2,2.9,3]) {
    const pose=sampleStageCamera(reopened,camera.id,at);
    // Unit half-height at the anchor projects to 0.1 at every depth (90° opening at 10 m).
    assert.ok(Math.abs(1/(pose.position.z*Math.tan(pose.fov*Math.PI/360))-.1)<1e-12);
  }
});

test('dolly zoom owns scalar lens as well as vectors while preserving valid up and rejecting interior anchor crossings',async()=>{
  const {editStageCameraAt,sampleStageCameraUp}=await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:90};
  c.moveClips=[{id:'d',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{anchor:{x:0,y:0,z:0},distance:-5},easing:{kind:'linear'}}];
  const parsed=parseLocalStageValue(stage);
  assert.ok(Math.abs(sampleStageCamera(parsed,c.id,3).fov-67.38013505195957)<1e-9);
  assert.throws(()=>editStageCameraAt(parsed,c.id,2,{fov:70}));
  const independentlyEdited=structuredClone(parsed);independentlyEdited.cameras[0]!.channels!.up=[{id:'u',time:0,value:{x:.2,y:1,z:0}}];
  const upEdited=editStageCameraAt(parseLocalStageValue(independentlyEdited),c.id,2,{roll:.3});
  assert.equal(sampleStageCameraUp(upEdited,c.id,2).x,.2);
  assert.equal(upEdited.cameras[0]!.pose.fov,90,'editing up must not persist sampled coupled lens');
  for(const distance of [20,10,9.999999999,10000]) {
    const bad=structuredClone(stage);bad.cameras[0]!.moveClips![0]!.parameters.distance=distance;
    assert.throws(()=>parseLocalStageValue(bad),String(distance));
  }
  const animated=structuredClone(stage);animated.cameras[0]!.channels!.focalLength=[{id:'a',time:0,value:90},{id:'b',time:6,value:70}];
  assert.throws(()=>parseLocalStageValue(animated));
});

test('recipe collection preflight reports malformed later dolly before orientation proofs sample it',()=>{
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:0,duration:1,startingPose:c.pose,parameters:{distance:1,angle:30,baselineUp:{x:0,y:1,z:0}},easing:{kind:'linear'}},{id:'bad',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:2,duration:1,startingPose:c.pose,parameters:{distance:10},easing:{kind:'linear'}}];
  assert.throws(()=>parseLocalStageValue(stage),error=>error instanceof Error && !error.message.includes('undefined'));
});

test('shared recipe admission rejects independent up interpolation whose finite endpoints overflow during sampling',()=>{
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:90};
  c.channels!.up=[{id:'a',time:0,value:{x:1e308,y:1,z:0}},{id:'b',time:6,value:{x:-1e308,y:1,z:0}}];
  c.moveClips=[{id:'d',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{anchor:{x:0,y:0,z:0},distance:5},easing:{kind:'linear'}}];
  assert.throws(()=>parseLocalStageValue(stage));
});

test('shared camera posing preserves orientation for equivalent enormous and unit up vectors',async()=>{
  const THREE=await import('three');const {poseStagePreviewCamera}=await import('../src/canvas/stageStoryboardThumbnailRender.ts');
  const pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:90},huge=new THREE.PerspectiveCamera(),unit=new THREE.PerspectiveCamera();
  poseStagePreviewCamera(huge,pose,{x:1e308,y:1,z:0},1);
  poseStagePreviewCamera(unit,pose,{x:1,y:1e-308,z:0},1);
  assert.ok(Math.abs(huge.quaternion.length()-1)<1e-12,'camera orientation remains a unit quaternion');
  assert.ok(huge.quaternion.angleTo(unit.quaternion)<1e-7);
  assert.ok(Math.abs(new THREE.Vector3(0,1,0).applyQuaternion(huge.quaternion).x-1)<1e-12);
});

test('dolly zoom rejects finite but unrepresentable translation and effectively collinear huge up',()=>{
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:1e200},target:{x:0,y:0,z:0},fov:90};
  c.moveClips=[{id:'d',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{anchor:{x:0,y:0,z:0},distance:5},easing:{kind:'linear'}}];
  assert.throws(()=>parseLocalStageValue(stage),'requested metres must survive coordinate roundoff');
  c.pose.position.z=10;c.moveClips[0]!.startingPose=structuredClone(c.pose);c.channels!.up=[{id:'u',time:0,value:{x:0,y:1,z:1e308}}];
  assert.throws(()=>parseLocalStageValue(stage),'raw huge magnitude must not hide collinearity');
});

test('dolly zoom joins each owned channel independently and freezes anchor and coupled projection for export',async()=>{
  const {stageExportPlan}=await import('../src/canvas/stageStoryboard.ts');
  const {sampleStagePreview}=await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:90};
  const opening={id:'d',name:'',presetId:'dolly-zoom' as const,algorithmVersion:1 as const,start:1,duration:1,startingPose:structuredClone(c.pose),parameters:{anchor:{x:0,y:0,z:0},distance:5},easing:{kind:'linear' as const}};
  c.moveClips=[opening];const after=sampleStageCamera(stage,c.id,2);
  c.moveClips.push({...structuredClone(opening),id:'away',start:3,startingPose:after,parameters:{anchor:{x:0,y:0,z:0},distance:-5}});
  const parsed=parseLocalStageValue(stage),plan=stageExportPlan(parsed,c.id);
  assert.ok(Math.abs(sampleStageCamera(parsed,c.id,4).fov-90)<1e-10);
  assert.equal(sampleStageCamera(parsed,c.id,4).position.z,10);
  const preview=sampleStagePreview(parsed,{kind:'camera',cameraId:c.id},1.5),accepted=plan.sampleAt(1.5);
  assert.deepEqual(preview.camera,accepted.camera);
  parsed.cameras[0]!.moveClips![0]!.parameters.anchor!.x=10;
  parsed.cameras[0]!.moveClips![0]!.startingPose.fov=45;
  assert.deepEqual(plan.sampleAt(1.5).camera,accepted.camera,'accepted plan owns a copy of nested anchor and FOV');
  const stale=structuredClone(stage);stale.cameras[0]!.moveClips![1]!.startingPose.fov=90;
  assert.throws(()=>parseLocalStageValue(stale),'position joins cannot hide a stale FOV');
});

test("manual animation ending before a move remains admissible and sampled before its start", async () => {
  const { cameraMoveIssue } = await import("../src/canvas/stageCameraMoves.ts");
  const stage=createLocalStage(); const camera=stage.cameras[0]!;
  camera.channels!.position=[{id:"a",time:0,value:{x:9,y:3.5,z:7}},{id:"b",time:.5,value:{...camera.pose.position}}];
  const startingPose=sampleStageCamera(stage,camera.id,1);
  camera.moveClips=[{id:"reviewed",name:"",presetId:"push-in",algorithmVersion:1,start:1,duration:2,startingPose,parameters:{distance:1},easing:{kind:"linear"}}];
  assert.equal(cameraMoveIssue(camera,stage.duration,stage.fps),null);
  assert.equal(sampleStageCamera(stage,camera.id,0).position.x,9);
  assert.deepEqual(sampleStageCamera(stage,camera.id,1),startingPose);
});

test("replacement impact catches accumulated up drift while proportional up remains static", async () => {
  const { cameraMoveIssue } = await import("../src/canvas/stageCameraMoves.ts");
  const { sampleStageCameraUp } = await import("../src/canvas/stageDocument.ts");
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.channels!.up=Array.from({length:6},(_,i)=>({id:`up-${i}`,time:i,value:{x:i*.0000006,y:1,z:0}}));
  camera.moveClips=[{id:"roll-drift",name:"",presetId:"roll",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,angle:30,baselineUp:sampleStageCameraUp(stage,camera.id,1)},easing:{kind:"linear"}}];
  assert.equal(cameraMoveIssue(camera,stage.duration,stage.fps),"cameraMove.animation");
  camera.channels!.up=[{id:"a",time:0,value:{x:0,y:2,z:0}},{id:"b",time:5,value:{x:0,y:8,z:0}}];
  camera.moveClips[0]!.parameters.baselineUp={x:0,y:1,z:0};
  assert.equal(cameraMoveIssue(camera,stage.duration,stage.fps),null);
});

test('completed moves yield to later manual motion at a continuous authored anchor', () => {
  const stage = createLocalStage(); const c = stage.cameras[0]!;
  c.pose = {position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.moveClips = [{id:'first',name:'',presetId:'push-in',algorithmVersion:1,start:.25,duration:1.25,startingPose:structuredClone(c.pose),parameters:{distance:2},easing:{kind:'linear'}}];
  c.channels!.target = [{id:'anchor',time:2.25,value:{x:0,y:0,z:0}},{id:'later',time:4.25,value:{x:2,y:0,z:0}}];
  const parsed = parseLocalStageValue(stage);
  assert.equal(sampleStageCamera(parsed,c.id,1.5).position.z,8);
  assert.equal(sampleStageCamera(parsed,c.id,2).target.x,0);
  assert.equal(sampleStageCamera(parsed,c.id,2.25).target.x,0);
  assert.equal(sampleStageCamera(parsed,c.id,3.25).target.x,1);
  assert.equal(sampleStageCamera(parsed,c.id,4.25).target.x,2);
});

test('fractional adjacent moves give the right clip its exact shared boundary and final endpoint', async () => {
  const {sampleCameraMove} = await import('../src/canvas/stageCameraMoves.ts');
  const stage=createLocalStage(), c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  const first={id:'left',name:'Left',presetId:'push-in' as const,algorithmVersion:1 as const,start:.125,duration:1.375,startingPose:structuredClone(c.pose),parameters:{distance:2},easing:{kind:'bezier' as const,controlPoints:[.2,.8,.6,.9] as [number,number,number,number]}};
  const second={...first,id:'right',name:'Right',start:1.5,duration:1.125,startingPose:sampleCameraMove(first,1)};
  c.moveClips=[first,second];const parsed=parseLocalStageValue(stage);
  assert.deepEqual(sampleStageCamera(parsed,c.id,1.5),second.startingPose);
  assert.equal(sampleStageCamera(parsed,c.id,2.625).position.z,6);
  assert.equal(sampleStageCamera(parsed,c.id,6).position.z,6);
});

test('explicit recipe alignment reports affected channels without changing neighbors or stored timing', async () => {
  const {cameraMoveSeams,cameraMoveIssue,sampleCameraMove}=await import('../src/canvas/stageCameraMoves.ts');
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  const first={id:'first',name:'First',presetId:'push-in' as const,algorithmVersion:1 as const,start:.25,duration:1.25,startingPose:structuredClone(camera.pose),parameters:{distance:2},easing:{kind:'linear' as const}};
  const second={...structuredClone(first),id:'second',name:'Second',start:1.5,duration:1.5,startingPose:sampleCameraMove(first,1)};
  camera.moveClips=[first,second];
  first.parameters.distance=3;
  const before=structuredClone(camera);
  const seams=cameraMoveSeams(camera);
  assert.equal(seams.length,1);
  assert.deepEqual([seams[0]!.clipId,seams[0]!.time,seams[0]!.channel],['second',1.5,'position']);
  assert.deepEqual(seams[0]!.expected,{x:0,y:0,z:7});
  assert.deepEqual(camera,before);
  camera.moveClips[1]=seams[0]!.alignedClip!;
  assert.equal(cameraMoveIssue(camera,stage.duration,stage.fps),null);
  assert.deepEqual(camera.moveClips[0],before.moveClips![0]);
  assert.equal(camera.moveClips[1]!.start,1.5);
  assert.equal(sampleStageCamera(stage,camera.id,3).position.z,5);
});

test('seam tolerance accepts floating noise while real mismatches disclose the manual hold anchor', async () => {
  const {cameraMoveSeams,cameraMoveIssue}=await import('../src/canvas/stageCameraMoves.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.moveClips=[{id:'move',name:'',presetId:'push-in',algorithmVersion:1,start:.25,duration:1.25,startingPose:{...structuredClone(c.pose),position:{x:5e-7,y:0,z:10}},parameters:{distance:2},easing:{kind:'linear'}}];
  assert.equal(cameraMoveIssue(c,6,30),null);
  assert.equal(cameraMoveSeams(c).length,0);
  c.moveClips[0]!.startingPose.position.x=.01;
  assert.equal(cameraMoveIssue(c,6,30),'cameraMove.seam');
  c.moveClips[0]!.startingPose=structuredClone(c.pose);
  c.channels!.target=[{id:'resume',time:2.25,value:{x:.1,y:0,z:0}},{id:'later',time:4.25,value:{x:2,y:0,z:0}}];
  const details=cameraMoveSeams(c);
  assert.ok(details.some(d=>d.time===2.25 && d.channel==='target' && d.alignedClip===null));
  assert.equal(cameraMoveIssue(c,6,30),'cameraMove.animation');
});

test('later manual ownership never resurrects an older recipe hold on position, target, up or FOV', async () => {
  const {sampleCameraMove}=await import('../src/canvas/stageCameraMoves.ts');
  const {sampleStageCameraUp,editStageCameraAt}=await import('../src/canvas/stageDocument.ts');
  for (const channel of ['position','target','up','focalLength'] as const) {
    const stage=createLocalStage(),c=stage.cameras[0]!;
    c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
    const first={id:'a',name:'A',presetId:(channel==='up'?'roll':channel==='position' || channel==='focalLength'?'dolly-zoom':'push-in') as 'roll'|'dolly-zoom'|'push-in',algorithmVersion:1 as const,start:.25,duration:1.25,startingPose:structuredClone(c.pose),parameters:{distance:channel==='target' || channel==='up'?1:-2,anchor:{x:0,y:0,z:0},...(channel==='up'?{angle:0,baselineUp:{x:0,y:1,z:0}}:{})},easing:{kind:'linear' as const}};
    const second={...structuredClone(first),id:'b',name:'B',start:1.5,duration:1,startingPose:sampleCameraMove(first,1)};
    if(second.presetId==='dolly-zoom')second.parameters.distance=2;
    c.moveClips=[first,second];
    if(channel==='focalLength')c.channels!.focalLength=[{id:'anchor',time:3,value:45},{id:'later',time:5,value:55}];
    else c.channels![channel]=[{id:'anchor',time:3,value:channel==='position'?{x:0,y:0,z:10}:channel==='target'?{x:0,y:0,z:0}:{x:0,y:1,z:0}},{id:'later',time:5,value:channel==='position'?{x:2,y:0,z:10}:channel==='target'?{x:2,y:0,z:0}:{x:.2,y:1,z:0}}];
    const parsed=parseLocalStageValue(stage);
    if(channel==='up')assert.ok(Math.abs(sampleStageCameraUp(parsed,c.id,4).x-.1)<1e-12);
    else if(channel==='focalLength')assert.equal(sampleStageCamera(parsed,c.id,4).fov,50);
    else assert.equal(sampleStageCamera(parsed,c.id,4)[channel].x,1);
    if(channel==='target') {
      const edited=editStageCameraAt(parsed,c.id,4,{target:{x:1.5,y:0,z:0}});
      assert.equal(sampleStageCamera(edited,c.id,4).target.x,1.5);
    }
  }
});

test('continuous multi-segment manual suffix stays intact and a mismatching anchor still offers reviewed replacement', async () => {
  const {cameraMoveImpact,stageWithReplacement,cameraMoveIssue}=await import('../src/canvas/stageCameraMoves.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  const move={id:'move',name:'',presetId:'push-in' as const,algorithmVersion:1 as const,start:.25,duration:1.25,startingPose:structuredClone(c.pose),parameters:{distance:2},easing:{kind:'linear' as const}};
  c.moveClips=[move];
  c.channels!.target=[{id:'resume',time:2.25,value:{x:0,y:0,z:0}},{id:'middle',time:3.25,value:{x:1,y:0,z:0}},{id:'last',time:4.25,value:{x:3,y:0,z:0}}];
  assert.deepEqual(cameraMoveImpact(c,move,6).channels,[]);
  assert.equal(sampleStageCamera(parseLocalStageValue(stage),c.id,4.25).target.x,3);
  c.channels!.target[0]!.value.x=.1;
  const impact=cameraMoveImpact(c,move,6);
  assert.deepEqual(impact.channels,['target']);
  assert.deepEqual(impact.affectedRange,{start:0,end:6});
  const replaced=stageWithReplacement(stage,c.id,move,false);
  assert.equal(cameraMoveIssue(replaced.cameras[0]!,6,30),null);
});

test('slow authored up motion after a matching hold anchor is sampled rather than hidden by pairwise noise tolerance', async () => {
  const {sampleStageCameraUp}=await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.moveClips=[{id:'roll',name:'',presetId:'roll',algorithmVersion:1,start:.25,duration:1.25,startingPose:structuredClone(c.pose),parameters:{distance:1,angle:0,baselineUp:{x:0,y:1,z:0}},easing:{kind:'linear'}}];
  c.channels!.up=Array.from({length:21},(_,i)=>({id:`u${i}`,time:2+i*.1,value:{x:i*5e-7,y:1,z:0}}));
  const saved=parseLocalStageValue(stage);
  assert.ok(Math.abs(sampleStageCameraUp(saved,c.id,4).x-1e-5)<1e-12);
});

test('first angular move at zero reports the same absolute-target join as admission and offers an admissible alignment', async () => {
  const {cameraMoveSeams,cameraMoveIssue}=await import('../src/canvas/stageCameraMoves.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  const clip={id:'opening-pan',name:'Opening pan',presetId:'pan-right' as const,algorithmVersion:1 as const,start:0,duration:1,startingPose:{position:{x:1,y:0,z:10},target:{x:0,y:0,z:0},fov:45},parameters:{distance:1,angle:30},easing:{kind:'linear' as const}};
  c.moveClips=[clip];
  assert.equal(cameraMoveIssue(c,stage.duration,stage.fps),null);
  assert.deepEqual(cameraMoveSeams(c),[]);
  assert.equal(sampleStageCamera(parseLocalStageValue(stage),c.id,0).target.x,-1);
  c.moveClips=[{...structuredClone(clip),startingPose:{...structuredClone(clip.startingPose),target:{x:1,y:0,z:0}}}];
  assert.equal(cameraMoveIssue(c,stage.duration,stage.fps),'cameraMove.seam');
  const seams=cameraMoveSeams(c);
  assert.equal(seams.length,1);
  assert.deepEqual(seams[0]!.expected,{x:0,y:0,z:0});
  c.moveClips=[seams[0]!.alignedClip!];
  assert.equal(cameraMoveIssue(c,stage.duration,stage.fps),null);
  assert.equal(sampleStageCamera(parseLocalStageValue(stage),c.id,0).target.x,-1);
});

test('ordinary manual boundaries release earlier recipe holds without a pre-roll bridge', () => {
  const stage=createLocalStage(); const camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:'earlier',name:'',presetId:'push-in',algorithmVersion:1,start:1,duration:1,startingPose:structuredClone(camera.pose),parameters:{distance:2},easing:{kind:'linear'}}];
  camera.channels!.position=[{id:'baseline',time:0,value:{x:0,y:0,z:10}},{id:'converted-start',time:3,value:{x:0,y:0,z:8},manualBoundary:true,holdIncoming:true},{id:'edited',time:4,value:{x:2,y:0,z:7}},{id:'hold',time:6,value:{x:2,y:0,z:7}}];
  const parsed=parseLocalStageValue(stage);
  assert.equal(parsed.cameras[0]!.channels!.position[1]!.manualBoundary,true);
  assert.equal(sampleStageCamera(parsed,camera.id,.5).position.z,10);
  assert.equal(sampleStageCamera(parsed,camera.id,2.5).position.z,8);
  assert.deepEqual(sampleStageCamera(parsed,camera.id,4).position,{x:2,y:0,z:7});
});

test('release boundaries preserve incoming interpolation unless an incoming hold is explicit', () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.channels!.position=[{id:'left',time:0,value:{x:0,y:0,z:10},transition:{kind:'bezier',controlPoints:[.42,0,.58,1]}},{id:'right',time:1,value:{x:2,y:0,z:10},manualBoundary:true}];
  const parsed=parseLocalStageValue(stage);
  assert.ok(Math.abs(sampleStageCamera(parsed,camera.id,.5).position.x-1)<1e-10);
  assert.ok(sampleStageCamera(parsed,camera.id,.25).position.x<.3);
});

test('ordinary boundary metadata cannot bypass an active recipe or silently resurrect a removed hold boundary', () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:'earlier',name:'',presetId:'push-in',algorithmVersion:1,start:1,duration:1,startingPose:structuredClone(camera.pose),parameters:{distance:2},easing:{kind:'linear'}}];
  camera.channels!.position=[{id:'baseline',time:0,value:{x:0,y:0,z:10}},{id:'converted-start',time:3,value:{x:0,y:0,z:8},manualBoundary:true,holdIncoming:true},{id:'edited',time:4,value:{x:2,y:0,z:7}}];
  const parsed=parseLocalStageValue(stage);
  parsed.cameras[0]!.channels!.position=parsed.cameras[0]!.channels!.position.filter(k=>k.id!=='converted-start');
  assert.throws(()=>parseLocalStageValue(parsed));
  const active=structuredClone(stage);active.cameras[0]!.channels!.position.push({id:'mid',time:1.5,value:{x:0,y:0,z:10},manualBoundary:true,holdIncoming:true});
  assert.throws(()=>parseLocalStageValue(active));
  const hidden=structuredClone(stage);hidden.cameras[0]!.channels!.position=[{id:'base',time:0,value:{x:0,y:0,z:10}},{id:'step',time:1.5,value:{x:0,y:0,z:9},holdIncoming:true}];
  assert.throws(()=>parseLocalStageValue(hidden));
});

test("Storyboard movement visibility unions repeated camera blocks without counting overlaps twice", async () => {
  const { cameraMoveStoryboardVisibility } = await import("../src/canvas/stageCameraMoves.ts");
  const clip = { start: 1, duration: 4 };
  const block = (id: string, cameraId: string, start: number, duration: number) => ({ id, cameraId, start, duration });
  assert.deepEqual(cameraMoveStoryboardVisibility(clip, 'a', []), { visibility: 'never', visibleDuration: 0 });
  const repeated = [block('one', 'a', 0, 2), block('other', 'b', 2, 1), block('two', 'a', 3, 3)];
  assert.deepEqual(cameraMoveStoryboardVisibility(clip, 'a', repeated), { visibility: 'partial', visibleDuration: 3 });
  assert.deepEqual(cameraMoveStoryboardVisibility(clip, 'a', [block('one', 'a', 0, 3), block('bridge', 'a', 1.5, 2), block('two', 'a', 3, 3)]), { visibility: 'all', visibleDuration: 4 });
  assert.deepEqual(cameraMoveStoryboardVisibility(clip, 'a', [block('edge', 'a', 5, 1)]), { visibility: 'never', visibleDuration: 0 });
});

test('Storyboard output selects the camera at absolute move time and cut edits leave recipes intact', async () => {
  const { sampleStagePreview, stagePreviewCameraId } = await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage();stage.duration=6;
  const a=stage.cameras[0]!;a.id='a';
  a.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  a.moveClips=[{id:'absolute',name:'',presetId:'push-in',algorithmVersion:1,start:1,duration:4,startingPose:structuredClone(a.pose),parameters:{distance:4},easing:{kind:'linear'}}];
  stage.cameras.push({...structuredClone(a),id:'b',moveClips:[],pose:{...structuredClone(a.pose),position:{x:10,y:0,z:10}}});
  stage.shots=[{id:'a1',cameraId:'a',start:0,duration:2},{id:'b1',cameraId:'b',start:2,duration:2},{id:'a2',cameraId:'a',start:4,duration:2}];
  const recipe=structuredClone(a.moveClips);
  assert.equal(stagePreviewCameraId(stage,{kind:'storyboard'},3),'b');
  assert.equal(stagePreviewCameraId(stage,{kind:'camera',cameraId:'a'},3),'a');
  assert.equal(sampleStageCamera(stage,'a',3).position.z,8,'movement runs while off camera');
  assert.equal(sampleStagePreview(stage,{kind:'storyboard'},4).camera.position.z,7,'returning cut uses elapsed absolute time');
  assert.equal(sampleStagePreview(stage,{kind:'camera',cameraId:'a'},3).camera.position.z,8);
  stage.shots=[{id:'b1',cameraId:'b',start:0,duration:3},{id:'a2',cameraId:'a',start:3,duration:1},{id:'a1',cameraId:'a',start:4,duration:2}];
  assert.deepEqual(a.moveClips,recipe);
  assert.equal(sampleStagePreview(stage,{kind:'storyboard'},3).camera.position.z,8);
  assert.equal(sampleStagePreview(stage,{kind:'camera',cameraId:'a'},5).camera.position.z,6);
});


test('legacy overlapping Storyboard coverage follows the same first owning block as output', async () => {
  const { cameraMoveStoryboardVisibility } = await import('../src/canvas/stageCameraMoves.ts');
  const { stageStoryboardBlockAt } = await import('../src/canvas/stageDocument.ts');
  const stage=createLocalStage();
  stage.shots=[{id:'front',cameraId:'b',start:2,duration:1},{id:'under',cameraId:'a',start:1,duration:4}];
  assert.equal(stageStoryboardBlockAt(stage,2.5)?.cameraId,'b');
  assert.deepEqual(cameraMoveStoryboardVisibility({start:1,duration:4},'a',stage.shots),{visibility:'partial',visibleDuration:3});
  assert.deepEqual(cameraMoveStoryboardVisibility({start:1,duration:4},'b',stage.shots),{visibility:'partial',visibleDuration:1});
});

test("orbit and half arc reject an interior up singularity before sampling or export", async () => {
  const { cameraMoveIssue } = await import("../src/canvas/stageCameraMoves.ts");
  const { stageExportPlan } = await import("../src/canvas/stageStoryboard.ts");
  for (const presetId of ["orbit", "half-arc"] as const) {
    const stage = createLocalStage(),
      camera = stage.cameras[0]!;
    camera.pose = {
      position: { x: 0, y: 2, z: 10 },
      target: { x: 0, y: 2, z: 0 },
      fov: 45,
    };
    camera.channels!.up = [{ id: "up", time: 0, value: { x: 1, y: 0, z: 0 } }];
    camera.moveClips = [
      {
        id: "arc",
        name: "",
        presetId,
        algorithmVersion: 1,
        start: 1,
        duration: 2,
        startingPose: structuredClone(camera.pose),
        parameters: {
          distance: 1,
          center: { x: 0, y: 0, z: 0 },
          orbitDirection: "clockwise",
          sweep: 180,
        },
        easing: { kind: "linear" },
      },
    ];
    assert.equal(
      cameraMoveIssue(camera, stage.duration, stage.fps),
      "cameraMove.geometry",
    );
    assert.throws(() => parseLocalStageValue(stage));
    assert.throws(() => stageExportPlan(stage, camera.id));
    // Adding vertical view separation keeps horizontal up valid throughout the arc.
    camera.pose.target.y = 1;
    camera.moveClips[0]!.startingPose = structuredClone(camera.pose);
    const parsed = parseLocalStageValue(stage);
    assert.equal(sampleStageCamera(parsed, camera.id, 2).target.y, 1);
  }
});

test("straight movement admission proves fixed-target paths and independent up through endpoint holds", async () => {
  const { cameraMoveIssue } = await import("../src/canvas/stageCameraMoves.ts");
  for (const [presetId, position, up, parameters] of [
    [
      "rise",
      { x: 0, y: -1, z: 1 },
      { x: 0, y: 0, z: 1 },
      { distance: 2, viewingPolicy: "fixed-target" },
    ],
    [
      "descend",
      { x: 0, y: 1, z: 1 },
      { x: 0, y: 0, z: 1 },
      { distance: 2, viewingPolicy: "fixed-target" },
    ],
    [
      "lateral",
      { x: 0, y: 0, z: 1 },
      { x: 1, y: 0, z: 1 },
      { distance: 2, viewingPolicy: "fixed-target", direction: "right" },
    ],
  ] as const) {
    const stage = createLocalStage(),
      camera = stage.cameras[0]!;
    camera.pose = {
      position: { ...position },
      target: { x: 0, y: 0, z: 0 },
      fov: 45,
    };
    camera.channels!.up = [{ id: "up", time: 0, value: { ...up } }];
    camera.moveClips = [
      {
        id: "line",
        name: "",
        presetId,
        algorithmVersion: 1,
        start: 1,
        duration: 2,
        startingPose: structuredClone(camera.pose),
        parameters: { ...parameters },
        easing: { kind: "linear" },
      },
    ];
    assert.equal(
      cameraMoveIssue(camera, stage.duration, stage.fps),
      "cameraMove.geometry",
    );
    assert.throws(() => parseLocalStageValue(stage));
    camera.channels!.up = [{ id: "up", time: 0, value: { x: 0, y: 1, z: 0 } }];
    assert.doesNotThrow(() => parseLocalStageValue(stage));
  }
  for (const presetId of [
    "push-in",
    "pull-out",
    "lateral",
    "rise",
    "descend",
  ] as const) {
    const stage = createLocalStage(),
      camera = stage.cameras[0]!;
    camera.pose = {
      position: { x: 0, y: 0, z: 10 },
      target: { x: 0, y: 0, z: 0 },
      fov: 45,
    };
    camera.moveClips = [
      {
        id: "line",
        name: "",
        presetId,
        algorithmVersion: 1,
        start: 1,
        duration: 2,
        startingPose: structuredClone(camera.pose),
        parameters: {
          distance: 1,
          viewingPolicy: "parallel-sightline",
          direction: "right",
        },
        easing: { kind: "linear" },
      },
    ];
    for (const times of [
      [1, 3],
      [4, 6],
    ]) {
      camera.channels!.up = [
        { id: "a", time: times[0]!, value: { x: 0, y: 1, z: 1 } },
        { id: "b", time: times[1]!, value: { x: 0, y: -1, z: 1 } },
      ];
      assert.throws(() => parseLocalStageValue(stage));
    }
    camera.channels!.up = [
      { id: "a", time: 0, value: { x: 0, y: 1, z: 0 } },
      { id: "b", time: 6, value: { x: 0.5, y: 1, z: 0 } },
    ];
    const parsed = parseLocalStageValue(stage);
    assert.equal(sampleStageCamera(parsed, camera.id, 6).target.z, 0);
  }
});

test("straight movement preserves equivalent positive up scales", () => {
  const stage = createLocalStage(),
    camera = stage.cameras[0]!;
  camera.pose = {
    position: { x: 0, y: 0, z: 10 },
    target: { x: 0, y: 0, z: 0 },
    fov: 45,
  };
  camera.moveClips = [
    {
      id: "line",
      name: "",
      presetId: "push-in",
      algorithmVersion: 1,
      start: 1,
      duration: 2,
      startingPose: structuredClone(camera.pose),
      parameters: { distance: 1 },
      easing: { kind: "linear" },
    },
  ];
  camera.channels!.up = [
    { id: "a", time: 0, value: { x: 0, y: 1, z: 0 } },
    { id: "b", time: 6, value: { x: 0, y: 1e308, z: 0 } },
  ];
  assert.doesNotThrow(() => parseLocalStageValue(stage));
});

test("orbit orientation uses relative up direction rather than animated vector magnitude", () => {
  for (const presetId of ["orbit", "half-arc", "spiral-rise"] as const) {
    const stage = createLocalStage(),
      camera = stage.cameras[0]!;
    camera.pose = {
      position: { x: 0, y: 0, z: 10 },
      target: { x: 0, y: 0, z: 0 },
      fov: 45,
    };
    camera.moveClips = [
      {
        id: "arc",
        name: "",
        presetId,
        algorithmVersion: 1,
        start: 1,
        duration: 2,
        startingPose: structuredClone(camera.pose),
        parameters: {
          distance: 1,
          center: { x: 0, y: 0, z: 0 },
          orbitDirection: "clockwise",
          sweep: 180,
          height: 1,
        },
        easing: { kind: "linear" },
      },
    ];
    camera.channels!.up = [
      { id: "a", time: 0, value: { x: 0, y: 1, z: 1e308 } },
      { id: "b", time: 6, value: { x: 0, y: 2, z: 1e308 } },
    ];
    assert.throws(() => parseLocalStageValue(stage));
  }
});
