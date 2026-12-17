import test from "node:test";
import assert from "node:assert/strict";
import {
  createLocalStage,
  sampleStageCamera,
  parseLocalStageValue,
} from "../../../apps/web/src/features/media-tools/stageDocument.ts";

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
  const { editStageCameraAt } = await import("../../../apps/web/src/features/media-tools/stageDocument.ts");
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

    },
  ];
  const parsed = parseLocalStageValue(stage);
  assert.equal(sampleStageCamera(parsed, camera.id, 2).position.z, 12);
  assert.equal(sampleStageCamera(parsed, camera.id, 6).position.z, 14);
  assert.ok(Math.abs(sampleStageCamera(parsed, camera.id, 2).fov - 38.625792325805655) < 1e-9);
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

    },
  ];
  const parsed = parseLocalStageValue(stage);
  assert.equal(sampleStageCamera(parsed, camera.id, 0).position.z, 10);
  assert.equal(sampleStageCamera(parsed, camera.id, 3).position.z, 6);
});

test("recipe-only changes create a single undoable history step and keep the same identity on redo", async () => {
  const { sameLocalStage } = await import("../../../apps/web/src/features/media-tools/stageDocument.ts");
  const { createStageHistory, commitStageHistory, navigateStageHistory } =
    await import("../../../apps/web/src/features/media-tools/stageHistory.ts");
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
  assert.equal("easing" in clip, false);
});

test("retiming snaps the edited endpoint and retains uniform speed", async () => {
  const { retimeCameraMove, sampleCameraMove } =
    await import("../../../apps/web/src/features/media-tools/stageCameraMoves.ts");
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

  };
  const moved = retimeCameraMove(clip, "move", 2.22, 30);
  assert.equal(moved.start, 2.233333333);
  assert.equal(moved.duration, 2);
  const left = retimeCameraMove(clip, "left", 0.75, 30, false);
  assert.deepEqual([left.start, left.duration], [0.75, 2.35]);
  const right = retimeCameraMove(clip, "right", 4.22, 30);
  assert.deepEqual([right.start, right.duration], [1.1, 3.133333333]);
  assert.equal(right.parameters.distance/right.duration,clip.parameters.distance/clip.duration);
  assert.deepEqual(sampleCameraMove(left, 0), sampleCameraMove(clip, 0));
  assert.equal(clip.duration, 2);
});

test("lateral translation preserves a captured fixed target and parallel sightlines translate both endpoints", () => {
  for (const viewingPolicy of ["fixed-target", "parallel-sightline"] as const) {
    const stage = createLocalStage();
    const camera = stage.cameras[0]!;
    camera.pose = { position: {x: 0,y: 2,z: 10}, target: {x: 0,y: 2,z: 0}, fov: 45 };
    camera.moveClips = [{id: "truck",name: "",presetId: "lateral",algorithmVersion: 1,start: 1,duration: 2,
      startingPose: structuredClone(camera.pose),parameters: {distance: 4,direction: "right",viewingPolicy}}];
    const reopened = parseLocalStageValue(stage);
    for (const [time,x] of [[1,0],[2,2],[3,4],[6,4]]) {
      const pose = sampleStageCamera(reopened,camera.id,time!);
      assert.deepEqual(pose.position, {x,y: 2,z: 10});
      assert.deepEqual(pose.target, {x: viewingPolicy === "fixed-target" ? 0 : x,y: 2,z: 0});
    }
  }
});

test("elevation reaches measured endpoints, duration sets uniform progress, and unowned channels remain editable", async () => {
  const {editStageCameraAt} = await import("../../../apps/web/src/features/media-tools/stageDocument.ts");
  for (const presetId of ["rise", "descend"] as const) {
    for (const viewingPolicy of ["fixed-target","parallel-sightline"] as const) {
      const stage=createLocalStage(), camera=stage.cameras[0]!;
      camera.pose={position:{x:0,y:2,z:10},target:{x:0,y:2,z:0},fov:45};
      camera.channels!.roll=[{id:"up",time:0,value:0},{id:"bank",time:6,value:Math.atan2(.6,1)}];
      camera.moveClips=[{id:"elevate",name:"",presetId,algorithmVersion:1,start:1,duration:4,startingPose:structuredClone(camera.pose),parameters:{distance:4,viewingPolicy}}];
      const parsed=parseLocalStageValue(stage), sign=presetId === "rise" ? 1 : -1;
      assert.deepEqual(sampleStageCamera(parsed,camera.id,1).position,{x:0,y:2,z:10});
      assert.deepEqual(sampleStageCamera(parsed,camera.id,3).position,{x:0,y:2+sign*2,z:10});
      assert.deepEqual(sampleStageCamera(parsed,camera.id,5).position,{x:0,y:2+sign*4,z:10});
      assert.equal(sampleStageCamera(parsed,camera.id,3).target.y,viewingPolicy === "fixed-target" ? 2 : 2+sign*2);
      assert.ok(Math.abs((sampleStageCamera(parsed,camera.id,3).roll ?? 0)-Math.atan2(.6,1)/2)<1e-9);
      const lens=editStageCameraAt(parsed,camera.id,3,{fov:35});
      assert.equal(sampleStageCamera(lens,camera.id,3).fov,35);
      const faster=structuredClone(parsed); faster.cameras[0]!.moveClips![0]!.duration=2;
      assert.equal(sampleStageCamera(faster,camera.id,2).position.y,2+sign*2);
      assert.equal(sampleStageCamera(faster,camera.id,3).position.y,2+sign*4);

    }
  }
});

test("translation admission rejects ambiguous lateral axes, missing policies and target crossings inside the path", () => {
  const crossing=createLocalStage(),crossCamera=crossing.cameras[0]!;
  crossCamera.pose={position:{x:0,y:1,z:2},target:{x:0,y:1,z:0},fov:45};
  crossCamera.moveClips=[{id:"cross",name:"",presetId:"push-in",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(crossCamera.pose),parameters:{distance:3}}];
  assert.throws(()=>parseLocalStageValue(crossing));
  const ambiguous=createLocalStage(),latCamera=ambiguous.cameras[0]!;
  latCamera.pose={position:{x:0,y:0,z:0},target:{x:0,y:1,z:0},fov:45};
  latCamera.moveClips=[{id:"lat",name:"",presetId:"lateral",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(latCamera.pose),parameters:{distance:2,direction:"right",viewingPolicy:"parallel-sightline"}}];
  assert.throws(()=>parseLocalStageValue(ambiguous));
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:2},target:{x:0,y:1,z:0},fov:45};
  camera.moveClips=[{id:"rise",name:"",presetId:"rise",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:2,viewingPolicy:"parallel-sightline"}}];
  assert.equal(sampleStageCamera(parseLocalStageValue(stage),camera.id,3).target.y,3);
  delete camera.moveClips[0]!.parameters.viewingPolicy;
  assert.throws(()=>parseLocalStageValue(stage));
});

test("lateral direction uses the opening horizontal sightline, including diagonal and elevated compositions", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:3,y:7,z:4},target:{x:0,y:2,z:0},fov:45};
  camera.moveClips=[{id:"diagonal",name:"",presetId:"lateral",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:5,direction:"left",viewingPolicy:"parallel-sightline"}}];
  const parsed=parseLocalStageValue(stage);
  assert.deepEqual(sampleStageCamera(parsed,camera.id,2).position,{x:1,y:7,z:5.5});
  assert.deepEqual(sampleStageCamera(parsed,camera.id,3).position,{x:-1,y:7,z:7});
  assert.deepEqual(sampleStageCamera(parsed,camera.id,3).target,{x:-4,y:2,z:3});
});

test("orbit and half arc follow a world Y circle with a rotating sightline, preserving the opening pose", () => {
  for (const presetId of ["orbit", "half-arc"] as const) {
    const stage=createLocalStage(), camera=stage.cameras[0]!;
    camera.pose={position:{x:2,y:3,z:12},target:{x:3,y:1,z:2},fov:45};
    camera.moveClips=[{id:"arc",name:"",presetId,algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,center:{x:2,y:0,z:2},orbitDirection:"clockwise",sweep:180}}];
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
  const {sameLocalStage,editStageCameraAt}=await import("../../../apps/web/src/features/media-tools/stageDocument.ts");
  const {prepareStageStoryboardThumbnailKeys}=await import("../../../apps/web/src/features/media-tools/stageStoryboardThumbnail.ts");
  const {createStageHistory,commitStageHistory,navigateStageHistory}=await import("../../../apps/web/src/features/media-tools/stageHistory.ts");
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:2,z:10},target:{x:0,y:1,z:0},fov:45};
  camera.channels!.roll=[{id:"up",time:0,value:0},{id:"bank",time:6,value:Math.atan2(.6,1)}];
  camera.channels!.focalLength=[{id:"wide",time:0,value:45},{id:"tight",time:6,value:30}];
  camera.moveClips=[{id:"arc",name:"",presetId:"orbit",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,center:{x:0,y:1,z:0},orbitDirection:"counterclockwise",sweep:180}}];
  const parsed=parseLocalStageValue(stage),mid=sampleStageCamera(parsed,camera.id,2);
  assert.ok(Math.abs(mid.position.x+10)<1e-10 && Math.abs(mid.position.z)<1e-10);
  assert.deepEqual(mid.target,camera.pose.target);assert.ok(Math.abs(mid.fov-38.625792325805655)<1e-9);
  assert.ok(Math.abs((sampleStageCamera(parsed,camera.id,2).roll ?? 0)-Math.atan2(.6,1)/3)<1e-9);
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
  camera.moveClips=[{id:"overflow",name:"",presetId:"orbit",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:1,center:{x:-1e308,y:0,z:-1e308},orbitDirection:"clockwise",sweep:360}}];
  assert.throws(()=>parseLocalStageValue(stage));
});

test("orbit rejects a finite center that collapses camera and target together at its midpoint", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:"collapse",name:"",presetId:"orbit",algorithmVersion:1,start:1,duration:2,startingPose:camera.pose,parameters:{distance:1,center:{x:1e18,y:0,z:0},orbitDirection:"clockwise",sweep:180}}];
  // At90°, both coordinates round to(1e18,0,1e18), losing the10m viewing vector.
  const midpoint=sampleStageCamera(stage,camera.id,2);
  assert.deepEqual(midpoint.position,midpoint.target);
  assert.throws(()=>parseLocalStageValue(stage));
});

test("angular admission rejects full-path orientation singularities and unrepresentable target offsets",()=>{
  for(const change of ["zero","vertical","overflow","tilt-crossing"]){
    const stage=createLocalStage(),camera=stage.cameras[0]!;
    camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
    if(change === "zero") camera.pose.target={...camera.pose.position};
    if(change === "vertical") camera.pose.target={x:0,y:10,z:10};
    if(change === "overflow") camera.channels!.position=[{id:"huge",time:0,value:{x:1e308,y:0,z:10}}];
    if(change === "tilt-crossing") camera.pose.target={x:0,y:10,z:0};
    camera.moveClips=[{id:"bad",name:"",presetId:change === "tilt-crossing" ? "tilt" : "pan-left",algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,angle:change === "tilt-crossing" ? 80 : 180,tiltDirection:"up"}}];
    assert.throws(()=>parseLocalStageValue(stage),change);
  }
});

test("target-only moves preserve earlier position holds, angle history and thumbnail invalidation",async()=>{
  const {createStageHistory,commitStageHistory,navigateStageHistory}=await import("../../../apps/web/src/features/media-tools/stageHistory.ts");
  const {prepareStageStoryboardThumbnailKeys}=await import("../../../apps/web/src/features/media-tools/stageStoryboardThumbnail.ts");
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:"push",name:"",presetId:"push-in",algorithmVersion:1,start:0,duration:1,startingPose:structuredClone(camera.pose),parameters:{distance:2}}, {id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:{position:{x:0,y:0,z:8},target:{x:0,y:0,z:0},fov:45},parameters:{distance:1,angle:90}}];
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
  camera.moveClips=[{id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:{...camera.pose,position:{x:5,y:0,z:10}},parameters:{distance:1,angle:90}}];
  const parsed=parseLocalStageValue(stage),boundary=sampleStageCamera(parsed,camera.id,3);
  parsed.cameras[0]!.moveClips!.push({id:"push",name:"",presetId:"push-in",algorithmVersion:1,start:3,duration:1,startingPose:boundary,parameters:{distance:1}});
  assert.deepEqual(sampleStageCamera(parseLocalStageValue(parsed),camera.id,3),boundary);
});


test("positive-start pan rejects a stale reference position and position curves that change its opening target",()=>{
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.moveClips=[{id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:{...camera.pose,position:{x:1,y:0,z:10}},parameters:{distance:1,angle:30}}];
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
  camera.moveClips=[{id:"pan",name:"",presetId:"pan-left",algorithmVersion:1,start:0,duration:2,startingPose:structuredClone(camera.pose),parameters:{distance:1,angle:30}}];
  assert.throws(()=>parseLocalStageValue(stage));
});

test("a roll movement adds its angle to the rig bank, holds its endpoint and stays editable",async()=>{
  const {editStageCameraAt}=await import('../../../apps/web/src/features/media-tools/stageDocument.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45,roll:Math.PI/6};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{distance:1,angle:90}}];
  const parsed=parseLocalStageValue(stage);
  assert.ok(Math.abs((sampleStageCamera(parsed,c.id,1).roll ?? 0)-Math.PI/6)<1e-9);
  assert.ok(Math.abs((sampleStageCamera(parsed,c.id,2).roll ?? 0)-(Math.PI/6+Math.PI/4))<1e-9);
  assert.ok(Math.abs((sampleStageCamera(parsed,c.id,3).roll ?? 0)-(Math.PI/6+Math.PI/2))<1e-9);
  assert.ok(Math.abs((sampleStageCamera(parsed,c.id,6).roll ?? 0)-(Math.PI/6+Math.PI/2))<1e-9);
  assert.throws(()=>editStageCameraAt(parsed,c.id,2,{roll:0}));
});

test("a roll movement must open on the bank the preceding state already has",()=>{
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45,roll:0.2};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{distance:1,angle:90}}];
  const first=parseLocalStageValue(stage);
  const next={...structuredClone(c.moveClips[0]!),id:'r2',start:3,duration:1,parameters:{distance:1,angle:-90},startingPose:{...c.pose,roll:sampleStageCamera(first,c.id,3).roll}};
  c.moveClips.push(next);
  assert.ok(Math.abs((sampleStageCamera(parseLocalStageValue(stage),c.id,4).roll ?? 0)-0.2)<1e-9);
  const bad=structuredClone(stage);bad.cameras[0]!.moveClips![1]!.startingPose.roll=0.9;
  assert.throws(()=>parseLocalStageValue(bad));
});

test('preview and frozen export apply the same sampled roll',async()=>{
  const THREE=await import('three');
  const {poseStagePreviewCamera}=await import('../../../apps/web/src/features/media-tools/stageStoryboardThumbnailRender.ts');
  const {stageExportPlan}=await import('../../../apps/web/src/features/media-tools/stageStoryboard.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45,roll:Math.PI/6};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{distance:1,angle:45}}];
  const plan=stageExportPlan(stage,{kind:"camera",cameraId:c.id});
  const view=new THREE.PerspectiveCamera();
  poseStagePreviewCamera(view,sampleStageCamera(stage,c.id,2),1);
  const expected=new THREE.PerspectiveCamera();
  expected.position.set(0,0,10);
  expected.lookAt(0,0,0);
  expected.rotateZ(Math.PI/6+Math.PI/8);
  assert.ok(expected.quaternion.angleTo(view.quaternion)<1e-7);
  const exported=new THREE.PerspectiveCamera();
  poseStagePreviewCamera(exported,plan.sampleAt(2).camera,1);
  assert.ok(expected.quaternion.angleTo(exported.quaternion)<1e-7,'export freezes and poses the accepted roll alongside camera pose');
});

test('held roll keeps its last angle and ignores later target-only movement',()=>{
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:1,duration:1,startingPose:structuredClone(c.pose),parameters:{distance:1,angle:60}},{id:'p',name:'',presetId:'pan-left',algorithmVersion:1,start:2,duration:2,startingPose:c.pose,parameters:{distance:1,angle:30}}];
  const parsed=parseLocalStageValue(stage),pose=sampleStageCamera(parsed,c.id,4);
  assert.ok(Math.abs(pose.target.x+5)<1e-9);
  assert.ok(Math.abs((pose.roll ?? 0)-Math.PI/3)<1e-9);
});

test('accepted export copies neighboring recipe center, starting pose and authored roll',async()=>{
  const {stageExportPlan}=await import('../../../apps/web/src/features/media-tools/stageStoryboard.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  c.channels!.roll=[{id:'up',time:0,value:0.3}];
  c.moveClips=[{id:'orbit',name:'',presetId:'orbit',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{distance:1,center:{x:0,y:0,z:0},sweep:90,orbitDirection:'clockwise'}}];
  const plan=stageExportPlan(stage,{kind:"camera",cameraId:c.id}),before=plan.sampleAt(2);
  c.moveClips[0]!.parameters.center!.x=3;
  c.moveClips[0]!.startingPose.position.z=20;c.moveClips[0]!.startingPose.target.x=2;
  c.channels!.roll[0]!.value=1;c.pose.position.x=8;
  assert.deepEqual(plan.sampleAt(2),before);
});

test('dolly zoom preserves anchor scale with nonlinear FOV throughout its path and endpoint hold', () => {
  const stage=createLocalStage(), camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:90};
  camera.moveClips=[{id:'dolly',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(camera.pose),parameters:{anchor:{x:0,y:0,z:0},distance:5}}];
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
  const {editStageCameraAt}=await import('../../../apps/web/src/features/media-tools/stageDocument.ts');
  const stage=createLocalStage(),c=stage.cameras[0]!;
  c.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:90};
  c.moveClips=[{id:'d',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:1,duration:2,startingPose:structuredClone(c.pose),parameters:{anchor:{x:0,y:0,z:0},distance:-5}}];
  const parsed=parseLocalStageValue(stage);
  assert.ok(Math.abs(sampleStageCamera(parsed,c.id,3).fov-67.38013505195957)<1e-9);
  assert.throws(()=>editStageCameraAt(parsed,c.id,2,{fov:70}));
  const independentlyEdited=structuredClone(parsed);independentlyEdited.cameras[0]!.channels!.roll=[{id:'u',time:0,value:0.2}];
  const upEdited=editStageCameraAt(parseLocalStageValue(independentlyEdited),c.id,2,{roll:.3});
  assert.equal(sampleStageCamera(upEdited,c.id,2).roll,.3);
  assert.equal(upEdited.cameras[0]!.pose.fov,90,'editing roll must not persist sampled coupled lens');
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
  c.moveClips=[{id:'r',name:'',presetId:'roll',algorithmVersion:1,start:0,duration:1,startingPose:c.pose,parameters:{distance:1,angle:30}},{id:'bad',name:'',presetId:'dolly-zoom',algorithmVersion:1,start:2,duration:1,startingPose:c.pose,parameters:{distance:10}}];
  assert.throws(()=>parseLocalStageValue(stage),error=>error instanceof Error && !error.message.includes('undefined'));
});

test("large finite retime inputs clamp consistently without numeric overflow", async () => {
  const {retimeCameraMove}=await import("../../../apps/web/src/features/media-tools/stageCameraMoves.ts");
  const clip={id:"large-time",name:"",presetId:"pull-out" as const,algorithmVersion:1 as const,start:1,duration:2,startingPose:{position:{x:0,y:1,z:4},target:{x:0,y:1,z:0},fov:50},parameters:{distance:1}};
  for(const snap of [true,false]){
    assert.equal(retimeCameraMove(clip,"move",1e308,30,snap,6).start,4);
    assert.equal(retimeCameraMove(clip,"right",1e308,30,snap,6).duration,5);
  }
});

test("lens channels interpolate in focal space instead of degrees", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.channels!.focalLength=[{id:"wide",time:0,value:30},{id:"tight",time:4,value:70}];
  const parsed=parseLocalStageValue(stage);
  const focal=(fov:number)=>12/Math.tan((fov*Math.PI)/360);
  const degrees=(value:number)=>2*Math.atan(12/value)*180/Math.PI;
  assert.ok(Math.abs(sampleStageCamera(parsed,camera.id,2).fov-degrees((focal(30)+focal(70))/2))<1e-12);
  assert.ok(sampleStageCamera(parsed,camera.id,1).fov<38.1);
  assert.equal(sampleStageCamera(parsed,camera.id,0).fov,30);
  assert.equal(sampleStageCamera(parsed,camera.id,4).fov,70);
  camera.channels!.focalLength=[{id:"bad",time:0,value:180}];
  assert.throws(()=>parseLocalStageValue(stage));
});

test("camera position keys travel one spatial curve at constant path speed", () => {
  const stage=createLocalStage(),camera=stage.cameras[0]!;
  camera.pose={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45};
  camera.channels!.target=[{id:"t",time:0,value:{x:0,y:0,z:0}}];
  camera.channels!.position=[
    {id:"a",time:0,value:{x:0,y:0,z:10}},
    {id:"b",time:2,value:{x:0,y:0,z:0}},
    {id:"c",time:4,value:{x:10,y:0,z:0}},
  ];
  const parsed=parseLocalStageValue(stage);
  const at=(time:number)=>sampleStageCamera(parsed,camera.id,time).position;
  assert.deepEqual(at(0),{x:0,y:0,z:10});
  assert.deepEqual(at(2),{x:0,y:0,z:0});
  assert.deepEqual(at(4),{x:10,y:0,z:0});
  assert.ok(at(1).z>0 && at(1).z<10 && at(1).z!==5);
  const times=Array.from({length:11},(_,index)=>index*0.2);
  const spacing=times.map(at).map((point,index,points)=>index?Math.hypot(point.x-points[index-1]!.x,point.y-points[index-1]!.y,point.z-points[index-1]!.z):0).slice(1);
  assert.ok(Math.max(...spacing)-Math.min(...spacing)<Math.max(...spacing)*0.01);
  camera.channels!.position=[
    {id:"a",time:0,value:{x:0,y:0,z:10}},
    {id:"b",time:2,value:{x:0,y:0,z:5}},
    {id:"c",time:4,value:{x:0,y:0,z:0}},
  ];
  const straight=parseLocalStageValue(stage);
  assert.equal(sampleStageCamera(straight,camera.id,1).position.z,7.5);
  assert.equal(sampleStageCamera(straight,camera.id,3).position.z,2.5);
});

test("a curved replacement discloses the incoming tangent while retaining its anchor", async () => {
  const { cameraMoveImpact } = await import("../../../apps/web/src/features/media-tools/stageCameraMoves.ts");
  const { readFileSync } = await import("node:fs");
  const { camera } = JSON.parse(readFileSync(new URL("../../fixtures/stage-pan.json", import.meta.url), "utf8"));
  camera.moveClips = [];
  const impact = cameraMoveImpact(camera, {
    id: "push", name: "Push", presetId: "push-in", start: 1.25, duration: .5, algorithmVersion: 1,
    parameters: { distance: 1 }, startingPose: camera.pose,
  }, 2);
  assert.equal(impact.channelRanges.position!.start, 1);
  assert.equal(impact.affectedRange.start, 0);
});
