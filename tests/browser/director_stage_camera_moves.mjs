/** Minimal durable push/pull flow. No model service; real shared renderer and storage. */
import assert from "node:assert/strict";
import {pythonExecutable} from "./host.mjs";
import {execFileSync} from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);
const locale = process.env.DIRECTOR_STAGE_LOCALE ?? "en-US";
const L =
  locale === "zh-CN"
    ? {
        open: "进入导演台",
        cameras: "机位",
        target: "目标相机",
        push: "推近",
        pull: "拉远",
        dialog: "相机运镜",
        start: "开始（秒）",
        position: "起始位置",
        lookAt: "起始目标",
        fov: "起始视野（度）",
        pick: "捕获对象位置",
        resample: "重新采样起始构图",
        review: "检查构图替换",
        replace: "替换构图",
        play: "播放预览",
        pause: "暂停预览",
        close: "关闭运镜预览",
        undo: "撤销",
        playhead: "舞台播放位置",
        next: "下一步",
        back: "上一步",
        composition: "起始构图",
        distance: "移动距离（米）",
        apply: "应用运镜",
        cancel: "取消",
        dynamic: "动态",
        delete: "删除运镜",
        time: "预览时间（秒）",
        preview: "导演预览来源",
        saved: "已应用",
        applyEdits: "应用编辑",
      }
    : {
        open: "Open director stage",
        cameras: "Cameras",
        target: "Destination camera",
        push: "Push in",
        pull: "Pull out",
        dialog: "Camera movement",
        start: "Start (s)",
        position: "Starting position",
        lookAt: "Starting target",
        fov: "Starting field of view (deg)",
        pick: "Capture object position",
        resample: "Resample starting composition",
        review: "Review composition replacement",
        replace: "Replace composition",
        play: "Play preview",
        pause: "Pause preview",
        close: "Close movement preview",
        undo: "Undo",
        playhead: "Stage playhead",
        next: "Next",
        back: "Back",
        composition: "Starting composition",
        distance: "Travel distance (m)",
        apply: "Apply movement",
        cancel: "Cancel",
        dynamic: "Dynamic",
        delete: "Delete movement",
        time: "Preview time (s)",
        preview: "Director preview source",
        saved: "applied",
        applyEdits: "Apply edits",
      };
const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8051";
const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5251";
const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};
async function call(path, body) {
  const response = await fetch(api + path, {
    headers,
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, await response.clone().text());
  return response.json();
}
assert.equal((await call("/api/creation-test-health")).isolated, true);
const pid = crypto.randomUUID(),
  did = crypto.randomUUID(),
  itemId = crypto.randomUUID();
async function command(type, payload) {
  const receipt = await call(`/api/creation/projects/${pid}/commands`, {
    commandId: crypto.randomUUID(),
    projectId: pid,
    type,
    payload,
  });
  assert.equal(receipt.status, "applied", JSON.stringify(receipt));
  return receipt;
}
await command("project.create", {
  name: `Movement ${locale} ${pid.slice(0, 8)}`,
});
const pose = process.env.DIRECTOR_STAGE_GEOMETRY_ROLLED_INVALID === "1" ? {position:{x:5,y:3.5,z:7},target:{x:5,y:3.5,z:6.5},fov:45,roll:Math.PI/6} : process.env.DIRECTOR_STAGE_ORIENTATION_ONLY === "1" ? {position:{x:0,y:2,z:10},target:{x:0,y:2,z:0},fov:45} : process.env.DIRECTOR_STAGE_DOLLY_ONLY === "1" ? {position:{x:0,y:2,z:10},target:{x:0,y:2,z:0},fov:45} : process.env.DIRECTOR_STAGE_ROLL_ONLY === "1" ? {position:{x:0,y:2,z:10},target:{x:0,y:2,z:0},fov:45,roll:Math.PI/6} : {
  position: { x: 5, y: 3.5, z: 7 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};
const setupSession = crypto.randomUUID();
headers["X-OpenDirector-Session"] = setupSession;
await call(`/api/creation/projects/${pid}/open`, {});
await command("creation.batch", {
  operations: [
    {
      type: "editor.create",
      payload: {
        document: {
          id: did,
          projectId: pid,
          kind: "director",
          inputConnections: [],
          data: {
            background: "#151923",
            duration: 6,
            fps: 30,
            aspectRatio: "16:9",
            activeCameraId: "camera-1",
            cameraSource: "camera",
            shots: [],
            cameras: [
              {
                id: "camera-1",
                name: "A",
                aspectRatio: "4:3",
                pose,
                ...(process.env.DIRECTOR_STAGE_REPLACEMENT_ONLY === "1" ? {channels:{position:[{id:"before",time:0,value:{...pose.position,x:9}},{id:"bound",time:.5,value:pose.position,transition:{kind:"bezier",controlPoints:[.2,.7,.6,.9]}},{id:"after",time:5,value:{...pose.position,x:3}}],target:[],up:[],focalLength:[]}} : {}),
                ...(process.env.DIRECTOR_STAGE_ORIENTATION_ONLY === "1" ? {channels:{position:[],target:[],focalLength:[],up:[{id:"horizontal-up",time:0,value:{x:1,y:0,z:0}}]}} : {}),
                keyframes: [],
              },
              {
                id: "camera-2",
                name: "B",
                pose,
                keyframes: [],
                channels: {
                  position: [],
                  target: [],
                  up: [],
                  focalLength: [
                    { id: "wide", time: 0, value: 45 },
                    { id: "tight", time: 4, value: 65 },
                  ],
                },
              },
            ],
            objects: [
              ...(process.env.DIRECTOR_STAGE_DOLLY_ONLY === "1" ? [
                {id:"anchor-plane",kind:"box",name:"Anchor plane",color:"#00ff00",position:{x:0,y:2,z:0},rotation:{x:0,y:0,z:0},scale:{x:1,y:2,z:.02},keyframes:[],motionClips:[]},
                {id:"background-plane",kind:"box",name:"Background at another depth",color:"#ff00ff",position:{x:3,y:2,z:-10},rotation:{x:0,y:0,z:0},scale:{x:2,y:3,z:.02},keyframes:[],motionClips:[]}
              ] : []),
              ...(process.env.DIRECTOR_STAGE_ROLL_ONLY === "1" ? [{id:"horizontal",kind:"box",name:"Horizontal reference",color:"#00ff00",position:{x:0,y:2,z:0},rotation:{x:0,y:0,z:0},scale:{x:5,y:.06,z:.06},keyframes:[],motionClips:[]}] : []),
              {
                id: "person",
                kind: "person",
                name: "Performer",
                color: "#7ee7f0",
                position: { x: -1.2, y: 0, z: 0 },
                rotation: { x: 0, y: 0, z: 0 },
                scale: { x: 1, y: 1, z: 1 },
                keyframes: [],
                motionClips: [
                  {
                    id: "wave",
                    start: 0,
                    duration: 6,
                    motion: { preset: "wave", speed: 1, amount: 1 },
                  },
                ],
              },
              {
                id: "box",
                kind: "box",
                name: "Cube",
                color: "#ea9650",
                position: { x: 0, y: 1, z: 0 },
                rotation: { x: 0, y: 0, z: 0 },
                scale: { x: 1, y: 1, z: 1 },
                keyframes: [0, 4].map((time) => ({
                  id: `box-${time}`,
                  time,
                  value: {
                    position: { x: time, y: 1, z: 0 },
                    rotation: { x: 0, y: 0, z: 0 },
                    scale: { x: 1, y: 1, z: 1 },
                  },
                })),
                motionClips: [],
              },
            ],
          },
        },
      },
    },
    {
      type: "canvas.show",
      payload: {
        item: {
          id: itemId,
          projectId: pid,
          kind: "external",
          title: "Stage",
          binding: { role: "editor", objectRef: { id: did, kind: "director" } },
        },
      },
    },
  ],
});
await fetch(`${api}/api/creation/sessions/${setupSession}`, {
  method: "DELETE",
  headers,
});
delete headers["X-OpenDirector-Session"];
const state = () => call(`/api/creation/projects/${pid}`);
const doc = (s) => s.editorDocuments.find((d) => d.id === did);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.CHROMIUM_PATH
    ? { executablePath: process.env.CHROMIUM_PATH }
    : {}),
  args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
});
const page = await browser.newPage({
  locale,
  viewport: { width: 1700, height: 1100 },
  deviceScaleFactor: process.env.DIRECTOR_STAGE_GEOMETRY_PERF === "1" ? 1 : 2,
});
page.setDefaultTimeout(20000);
await page.addInitScript(({value,refreshOnly}) => {
  if(refreshOnly) {
    const native=window.setTimeout,timers=new Set();
    const probe=window.__angularPreload={native,timers,due:null};
    window.setTimeout=function(callback,delay,...args){
      if(typeof callback !== 'function' || ![450,900].includes(Number(delay)) || !(new Error().stack??'').includes('useWorkspaceDocument.ts')) return native.call(window,callback,delay,...args);
      const timer=native.call(window,()=>{timers.delete(timer);probe.due=()=>callback.apply(window,args);},delay);timers.add(timer);return timer;
    };
  }
  localStorage.setItem("opendirector.locale.v1", value);
  localStorage.setItem("opendirector.modelSetup.v1", "dismissed");
}, {value:locale,refreshOnly:process.env.DIRECTOR_STAGE_REFRESH_ONLY === "1"});
let browserSession;
page.on("request", request => {browserSession=request.headers()["x-opendirector-session"] ?? browserSession;});
const errors = [];
const commandTrace=[];
page.on("response",async response=>{if(response.url().endsWith("/commands")){try{commandTrace.push({request:response.request().postDataJSON(),receipt:await response.json()});}catch{}}});
page.on("pageerror", (e) => errors.push(e.message));
const out =
  process.env.CREATION_SCREENSHOTS ??
  `output/playwright/camera-moves/${locale}`;
mkdirSync(out, { recursive: true });
async function until(predicate) {
  for (let n = 0; n < 200; n++) {
    const value = await state();
    if (predicate(value)) return value;
    await page.waitForTimeout(50);
  }
  throw new Error("Stored state did not settle");
}
async function open() {
  await page.getByRole("button", { name: L.open, exact: true }).click();
  await page.getByRole("tab", { name: L.cameras, exact: true }).click();
}
const dialog = page.getByRole("dialog", {name:L.dialog,exact:true});
  const sample = async (document, at) =>
    page.evaluate(
      async ({ stage, at }) => {
        const { sampleStageCamera } =
          await import("/src/canvas/stageDocument.ts");
        return sampleStageCamera(stage, "camera-1", at);
      },
      { stage: document.data, at },
    );
async function orientationJourney() {
  const before = doc(await state());
  await page.getByRole("button", {name:L.dynamic,exact:true}).click();
  await page.getByLabel(L.target,{exact:true}).selectOption("camera-1");
  await page.getByRole("button", {name:L.push,exact:true}).click();
  await dialog.getByRole("button", {name:L.next,exact:true}).click();
  await dialog.getByRole("combobox",{name:locale === "zh-CN" ? "运动路径" : "Movement path",exact:true}).selectOption("half-arc");
  await dialog.getByRole("button", {name:L.next,exact:true}).click();
  // The endpoints face +/-Z but the midpoint meets horizontal X up.
  await dialog.getByText(locale === "zh-CN" ? "共线" : "noncollinear", {exact:false}).first().waitFor();
  assert.ok(await dialog.getByRole("button", {name:L.apply,exact:true}).isDisabled());
  assert.deepEqual(doc(await state()),before);
  await page.screenshot({path:`${out}/orientation-rejected.png`});
  await dialog.getByRole("button", {name:L.cancel,exact:true}).click();
  assert.deepEqual(doc(await state()),before,"invalid preview and cancel write nothing");
  await page.getByRole("button", {name:L.push,exact:true}).click();
  // A nonzero viewing elevation is provably separated from horizontal up.
  await dialog.getByLabel(`${L.lookAt} Y`, {exact:true}).fill("1");
  await dialog.getByRole("button", {name:L.next,exact:true}).click();
  await dialog.getByRole("combobox",{name:locale === "zh-CN" ? "运动路径" : "Movement path",exact:true}).selectOption("half-arc");
  await dialog.getByRole("button", {name:L.next,exact:true}).click();
  assert.ok(await dialog.getByRole("button", {name:L.apply,exact:true}).isEnabled());
  const frames=[];
  for(const at of [0,1.5,3]) {
    await dialog.getByLabel(L.time,{exact:true}).fill(String(at));
    await page.waitForTimeout(300);
    frames.push(await dialog.locator('img[data-move-view]').evaluateAll(imgs=>imgs.map(img=>({view:img.dataset.moveView,src:img.src}))));
  }
  assert.equal(frames[1].length,2);
  assert.notEqual(frames[0][1].src,frames[1][1].src);
  assert.deepEqual(doc(await state()),before,"valid draft preview writes nothing");
  await page.screenshot({path:`${out}/orientation-valid-preview.png`});
  await dialog.getByRole("button", {name:L.apply,exact:true}).click();
  await dialog.waitFor({state:"detached"});
  const saved=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.presetId==="half-arc"));
  assert.equal(saved.revision,before.revision+1);
  assert.equal(saved.data.cameras[0].moveClips[0].startingPose.target.y,1);
  assert.deepEqual(saved.data.cameras[0].channels.up,before.data.cameras[0].channels.up);
  await page.reload();await open();
  await page.getByRole("button", {name:L.dynamic,exact:true}).click();
  await page.locator(`[data-camera-move-id="${saved.data.cameras[0].moveClips[0].id}"]`).waitFor();
  assert.deepEqual(doc(await state()),saved,"reopen preserves the admitted recipe and up");
  writeFileSync(`${out}/orientation-evidence.json`,JSON.stringify({locale,before,saved,frameCounts:frames.map(f=>f.length)},null,2));
}

async function lifecycleJourney() {
  const agent=async(tool,input)=>{
    const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:'POST',headers:{...headers,'X-OpenDirector-Session':browserSession},body:JSON.stringify({projectId:pid,tool,input})});
    assert.ok(response.ok,await response.clone().text());return response.json();
  };
  const write=async(type,payload)=>{
    const current=doc(await state());
    return agent('execute_command',{type,expectedVersions:[{objectType:'editor_document',id:did,revision:current.revision}],payload});
  };
  const assertRestored=async(before,after)=>{
    for (const field of ['duration','shots','activeCameraId','cameraSource']) assert.deepEqual(after.data[field],before.data[field]);
    const effective=await page.evaluate(async({before,after})=>{
      const {parseLocalStageValue,sampleStageCamera}=await import('/src/canvas/stageDocument.ts');
      return [before,after].map(raw=>{const stage=parseLocalStageValue({format:"opendirector-local-stage",version:2,...raw});return stage.cameras.map(camera=>({id:camera.id,name:camera.name,pose:camera.pose,channels:camera.channels,moveClips:camera.moveClips,samples:[0,1,2,3,4,5,6].map(at=>sampleStageCamera(stage,camera.id,at))}));});
    },{before:before.data,after:after.data});
    assert.deepEqual(effective[1],effective[0]);
  };
  const visibility=locale==='zh-CN'?{all:'在分镜中全部可见',partial:'在分镜中部分可见',never:'在分镜中从未可见'}:{all:'Fully visible in Storyboard',partial:'Partly visible in Storyboard',never:'Never visible in Storyboard'};
  const original=doc(await state());
  const move={id:'absolute-move',name:'Absolute',presetId:'push-in',algorithmVersion:1,start:1,duration:4,startingPose:{...pose,roll:0},parameters:{distance:4},easing:{kind:'linear'}};
  const setup=structuredClone(original);setup.data.cameras[0].moveClips=[move];
  setup.data.cameras[1].pose.position.x=12;
  setup.data.shots=[{id:'a1',cameraId:'camera-1',start:0,duration:2},{id:'b1',cameraId:'camera-2',start:2,duration:2},{id:'a2',cameraId:'camera-1',start:4,duration:2}];
  assert.equal((await write('editor.save',{document:setup})).status,'applied');
  if(process.env.DIRECTOR_STAGE_LIFECYCLE_DELETE_ONLY==='1') {
    await page.reload();await open();
    const beforeDelete=doc(await state());
    await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'A',exact:true}).click();
    await page.getByRole('button',{name:locale==='zh-CN'?'删除当前机位':'Delete current camera',exact:true}).click();
    const deleted=doc(await until(s=>doc(s).data.cameras.length===1));
    await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
    await page.getByRole('button',{name:L.applyEdits,exact:true}).click();
    await page.locator('.cw-stage-console').waitFor({state:'detached'});
    const restored=doc(await until(s=>doc(s).revision>deleted.revision&&doc(s).data.cameras.length===2));
    await assertRestored(beforeDelete,restored);
    writeFileSync(`${out}/delete-evidence.json`,JSON.stringify({beforeDelete,deleted,restored,commandTrace},null,2));return;
  }
  await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  const interval=()=>page.locator('[data-camera-move-id="absolute-move"]');
  await interval().waitFor();assert.equal(await interval().getAttribute('data-storyboard-visibility'),'partial');
  assert.match(await interval().getAttribute('aria-label'),new RegExp(visibility.partial));
  await interval().click();await dialog.getByRole('button',{name:L.next,exact:true}).click();await dialog.getByRole('button',{name:L.next,exact:true}).click();
  assert.equal(await dialog.getByTestId('camera-move-storyboard-visibility').innerText(),visibility.partial);
  await page.screenshot({path:`${out}/visibility-partial.png`});
  await dialog.getByRole('button',{name:L.cancel,exact:true}).click();
  await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'A',exact:true}).click();
  const cameraName=page.getByLabel(locale==='zh-CN'?'机位名称':'Camera name',{exact:true});
  await cameraName.fill('Renamed A');await cameraName.press('Tab');
  await page.getByRole('button',{name:L.applyEdits,exact:true}).click();
    await page.locator('.cw-stage-console').waitFor({state:'detached'});
  const renamed=doc(await until(s=>doc(s).data.cameras[0].name==='Renamed A'));
  assert.deepEqual(renamed.data.cameras[0].moveClips,[move]);
  await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  assert.match(await page.locator('[data-track-group-kind="camera"][data-source-id="camera-1"]').innerText(),/Renamed A/);
  // The cut track ends at six seconds, so temporarily shorten it explicitly
  // before requesting a four-second stage; the movement still ends at five.
  assert.equal((await write('director.storyboard.resize',{documentId:did,blockId:'a2',duration:.5})).status,'applied');
  await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  const before=doc(await state());
  const duration=page.getByLabel(locale==='zh-CN'?'舞台总时长':'Stage duration',{exact:true});
  await duration.fill('4');await duration.press('Tab');
  await page.getByText('camera-1/absolute-move',{exact:false}).first().waitFor();
  assert.deepEqual(doc(await state()),before);
  await page.screenshot({path:`${out}/duration-rejected.png`});
  const samples=await page.evaluate(async stage=>{
    const {sampleStageCamera,sampleStagePreview}=await import('/src/canvas/stageDocument.ts');
    return {offCamera:sampleStageCamera(stage,'camera-1',3),storyboard:sampleStagePreview(stage,{kind:'storyboard'},3),pinned:sampleStagePreview(stage,{kind:'camera',cameraId:'camera-1'},3),returnCut:sampleStagePreview(stage,{kind:'storyboard'},4)};
  },before.data);
  assert.equal(samples.storyboard.cameraId,'camera-2');assert.equal(samples.pinned.cameraId,'camera-1');
  const midway=await page.evaluate(async move=>{const{sampleCameraMove}=await import('/src/canvas/stageCameraMoves.ts');return sampleCameraMove(move,.5);},move);
  for (const field of ['position','target','fov']) {
    assert.deepEqual(samples.offCamera[field],midway[field]);
    assert.deepEqual(samples.pinned.camera[field],midway[field]);
  }
  // Change only cuts through the same Agent business boundary; movement keeps
  // its absolute identity and the UI recalculates both remaining categories.
  const coverages=[];
  for(const kind of ['all','never']){
    const next=doc(await state());next.data.shots=[{id:`${kind}-cut`,cameraId:kind==='all'?'camera-1':'camera-2',start:0,duration:6}];
    assert.equal((await write('editor.save',{document:next})).status,'applied');
    await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
    await interval().waitFor();assert.equal(await interval().getAttribute('data-storyboard-visibility'),kind);
    assert.match(await interval().getAttribute('aria-label'),new RegExp(visibility[kind]));
    assert.deepEqual(doc(await state()).data.cameras[0].moveClips,[move]);
    await page.screenshot({path:`${out}/visibility-${kind}.png`});coverages.push(kind);
  }
  // Restore repeated-camera cuts, then delete the named camera through UI.
  const next=doc(await state());next.data.shots=setup.data.shots;
  assert.equal((await write('editor.save',{document:next})).status,'applied');
  await page.reload();await open();
  const beforeDelete=doc(await state());
  await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'Renamed A',exact:true}).click();
  await page.getByRole('button',{name:locale==='zh-CN'?'删除当前机位':'Delete current camera',exact:true}).click();
  const deleted=doc(await until(s=>doc(s).data.cameras.length===1));
  assert.deepEqual(deleted.data.cameras.map(c=>c.id),['camera-2']);
  assert.deepEqual(deleted.data.shots.map(s=>s.id),['b1']);
  await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
  await page.getByRole('button',{name:L.applyEdits,exact:true}).click();
    await page.locator('.cw-stage-console').waitFor({state:'detached'});
  const restored=doc(await until(s=>doc(s).revision>deleted.revision&&doc(s).data.cameras.length===2));
  await assertRestored(beforeDelete,restored);
  await page.reload();await open();
  assert.deepEqual(doc(await state()).data,restored.data);
  writeFileSync(`${out}/lifecycle-evidence.json`,JSON.stringify({locale,projectId:pid,original,renamed,before,samples,coverages,beforeDelete,deleted,restored},null,2));
}

async function translationJourney() {
  const translations = [];
  const policyLabel = locale === "zh-CN" ? "视线策略" : "Viewing policy";
  const directionLabel = locale === "zh-CN" ? "横移方向" : "Lateral direction";
  const pathLabel = locale === "zh-CN" ? "运动路径" : "Movement path";
  for (const [presetId, title] of [["lateral", locale === "zh-CN" ? "横移" : "Lateral"], ["rise", locale === "zh-CN" ? "上升" : "Rise"], ["descend", locale === "zh-CN" ? "下降" : "Descend"]]) {
    for (const policy of ["fixed-target", "parallel-sightline"]) {
      await page.getByLabel(L.target, {exact:true}).selectOption("camera-1");
      await page.getByRole("button", {name:title,exact:true}).click();
      await dialog.getByRole("button", {name:L.next,exact:true}).click();
      assert.equal(await dialog.getByRole("combobox",{name:pathLabel,exact:true}).inputValue(),presetId);
      await dialog.getByLabel(policyLabel,{exact:true}).selectOption(policy);
      if (presetId === "lateral") await dialog.getByLabel(directionLabel,{exact:true}).selectOption("left");
      await dialog.getByRole("button", {name:"2 m",exact:true}).click();
      assert.equal(await dialog.getByLabel(L.distance,{exact:true}).inputValue(),"2");
      await page.screenshot({path:`${out}/${presetId}-${policy}-controls.png`});
      await dialog.getByRole("button", {name:L.next,exact:true}).click();
      await dialog.getByLabel(L.start,{exact:true}).fill("1");
      const originalState = await state();
      const previewFrames=[];
      for (const at of [1,2,3]) {
        await dialog.getByLabel(L.time,{exact:true}).fill(String(at));
        await page.waitForTimeout(120);
        const images = await dialog.locator('img[data-move-view]').evaluateAll(imgs => imgs.map(img => ({view:img.dataset.moveView,src:img.src})));
        assert.equal(images.length,2);
        previewFrames.push(images);
      }
      assert.notEqual(previewFrames[0][1].src,previewFrames[2][1].src,"camera preview renders actual translation");
      assert.deepEqual(await state(),originalState,"translation preview is temporary");
      await page.screenshot({path:`${out}/${presetId}-${policy}-preview.png`});
      await dialog.getByRole("button",{name:L.apply,exact:true}).click();
      await dialog.waitFor({state:"detached"});
      const persisted=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.presetId===presetId));
      const recipe=persisted.data.cameras[0].moveClips[0];
      assert.deepEqual(recipe.parameters,{distance:2,viewingPolicy:policy,...(presetId === "lateral" ? {direction:"left"} : {})});
      const poses=await Promise.all([1,2,3,6].map(at=>sample(persisted,at)));
      assert.deepEqual(poses[0].position,recipe.startingPose.position);
      const delta={x:poses[2].position.x-poses[0].position.x,y:poses[2].position.y-poses[0].position.y,z:poses[2].position.z-poses[0].position.z};
      assert.ok(Math.abs(Math.hypot(delta.x,delta.y,delta.z)-2)<1e-8);
      for (const axis of ["x","y","z"]) {
        assert.ok(Math.abs(poses[1].position[axis]-poses[0].position[axis]-delta[axis]/2)<1e-8);
        assert.ok(Math.abs(poses[2].target[axis]-poses[0].target[axis]-(policy === "fixed-target" ? 0 : delta[axis]))<1e-8);
      }
      if (presetId === "rise") assert.equal(delta.y,2);
      if (presetId === "descend") assert.equal(delta.y,-2);
      if (presetId === "lateral") {assert.equal(delta.y,0);assert.ok(delta.x<0);}
      assert.deepEqual(poses[3],poses[2],"endpoint hold uses the same translation");
      await page.reload();await open();
      await page.getByRole("button",{name:L.dynamic,exact:true}).click();
      await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
      await dialog.getByRole("button",{name:L.next,exact:true}).click();
      assert.equal(await dialog.getByLabel(policyLabel,{exact:true}).inputValue(),policy);
      assert.equal(await dialog.getByLabel(L.distance,{exact:true}).inputValue(),"2");
      // Editing one parameter preserves the policy, direction, identity and captured pose.
      await dialog.getByLabel(L.distance,{exact:true}).fill("1");
      await dialog.getByRole("button",{name:L.next,exact:true}).click();
      await dialog.getByRole("button",{name:L.apply,exact:true}).click();
      await dialog.waitFor({state:"detached"});
      const edited=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.distance===1)).data.cameras[0].moveClips[0];
      assert.equal(edited.id,recipe.id);assert.equal(edited.parameters.viewingPolicy,policy);
      assert.deepEqual(edited.startingPose,recipe.startingPose);
      translations.push({recipe,poses,edited});
      await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
      await dialog.getByRole("button",{name:L.delete,exact:true}).click();
      await dialog.waitFor({state:"detached"});
      await until(s=>!doc(s).data.cameras[0].moveClips?.length);
    }
  }
  writeFileSync(`${out}/translation-evidence.json`,JSON.stringify(translations,null,2));
}
async function orbitJourney(spiralOnly=false) {
  const evidence=[];
  const centerLabel=locale === "zh-CN" ? "固定世界中心（米）" : "Fixed world center (m)";
  const sweepLabel=locale === "zh-CN" ? "扫角（度）" : "Sweep (°)";
  const directionLabel=locale === "zh-CN" ? "环绕方向" : "Orbit direction";
  for (const [presetId,title] of (spiralOnly ? [["spiral-rise", locale === "zh-CN" ? "螺旋上升" : "Spiral rise"]] : [["orbit",locale === "zh-CN" ? "环绕" : "Orbit"],["half-arc",locale === "zh-CN" ? "半弧" : "Half arc"]])) {
    await page.getByLabel(L.target,{exact:true}).selectOption("camera-1");
    await page.getByRole("button",{name:title,exact:true}).click();
    await dialog.getByRole("button",{name:L.next,exact:true}).click();
    assert.equal(await dialog.getByLabel(`${centerLabel} X`,{exact:true}).inputValue(),"0");
    assert.equal(await dialog.getByLabel(`${centerLabel} Y`,{exact:true}).inputValue(),"1");
    assert.equal(await dialog.getByLabel(`${centerLabel} Z`,{exact:true}).inputValue(),"0");
    // Off-target center makes rigid sightline rotation distinguishable from forced center aiming.
    await dialog.getByLabel(`${centerLabel} X`,{exact:true}).fill("1");
    if (presetId === "spiral-rise") await dialog.getByLabel(locale === "zh-CN" ? "高度变化（米）" : "Height change (m)",{exact:true}).fill("4");
    if (presetId !== "half-arc") await dialog.getByLabel(sweepLabel,{exact:true}).fill("180");
    else assert.ok(await dialog.getByLabel(sweepLabel,{exact:true}).isDisabled());
    await page.screenshot({path:`${out}/${presetId}-controls.png`});
    await dialog.getByRole("button",{name:L.next,exact:true}).click();
    await dialog.getByLabel(L.start,{exact:true}).fill("1");
    const before=await state(),frames=[];
    for (const at of [1,2,3]) {
      await dialog.getByLabel(L.time,{exact:true}).fill(String(at));
      await page.waitForTimeout(160);
      frames.push(await dialog.locator('img[data-move-view]').evaluateAll(imgs=>imgs.map(img=>({view:img.dataset.moveView,src:img.src}))));
      await page.screenshot({path:`${out}/${presetId}-preview-${at}.png`});
    }
    assert.equal(frames[1].length,2);
    assert.notEqual(frames[0][1].src,frames[1][1].src);
    assert.notEqual(frames[1][1].src,frames[2][1].src);
    assert.deepEqual(await state(),before);
    await dialog.getByRole("button",{name:L.apply,exact:true}).click();
    await dialog.waitFor({state:"detached"});
    const persisted=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.presetId===presetId));
    const recipe=persisted.data.cameras[0].moveClips[0];
    assert.deepEqual(recipe.parameters.center,{x:1,y:1,z:0});
    assert.equal(recipe.parameters.sweep,180);
    const poses=await Promise.all([1,2,3,6].map(at=>sample(persisted,at)));
    // Worked world-Y quarter turn: start(5,3.5,7), center(1,1,0) -> (8,3.5,-4).
    for (const [at,x,z,tx,tz] of [[0,5,7,0,0],[1,8,-4,1,1],[2,-3,-7,2,0]]) {
      assert.ok(Math.abs(poses[at].position.x-x)<1e-8 && Math.abs(poses[at].position.z-z)<1e-8,JSON.stringify(poses));
      assert.ok(Math.abs(poses[at].target.x-tx)<1e-8 && Math.abs(poses[at].target.z-tz)<1e-8);
    }
    if (spiralOnly) {
      assert.equal(recipe.parameters.height,4);
      assert.deepEqual(poses.slice(0,3).map(p=>p.position.y),[3.5,5.5,7.5]);
      assert.deepEqual(poses.slice(0,3).map(p=>p.target.y),[1,3,5]);
    }
    assert.deepEqual(poses[3],poses[2]);
    await page.reload();await open();
    await page.getByRole("button",{name:L.dynamic,exact:true}).click();
    await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
    await dialog.getByRole("button",{name:L.next,exact:true}).click();
    assert.equal(await dialog.getByLabel(`${centerLabel} X`,{exact:true}).inputValue(),"1");
    assert.equal(await dialog.getByLabel(sweepLabel,{exact:true}).inputValue(),"180");
    if (spiralOnly) {
      const height=dialog.getByLabel(locale === "zh-CN" ? "高度变化（米）" : "Height change (m)",{exact:true});
      assert.equal(await height.inputValue(),"4");await height.fill("6");
    }
    await dialog.getByLabel(directionLabel,{exact:true}).selectOption("counterclockwise");
    await dialog.getByRole("button",{name:L.next,exact:true}).click();
    await dialog.getByRole("button",{name:L.apply,exact:true}).click();
    await dialog.waitFor({state:"detached"});
    const edited=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.orbitDirection==="counterclockwise"));
    const editRecipe=edited.data.cameras[0].moveClips[0];
    assert.equal(editRecipe.id,recipe.id);assert.deepEqual(editRecipe.startingPose,recipe.startingPose);
    const reversed=await sample(edited,2);
    assert.ok(Math.abs(reversed.position.x+6)<1e-8 && Math.abs(reversed.position.z-4)<1e-8);
    if (spiralOnly) {assert.equal(editRecipe.parameters.height,6);assert.equal(reversed.position.y,6.5);assert.equal(reversed.target.y,4);}
    const result={recipe,poses,edited:editRecipe,reversed};
    evidence.push(result);
    await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
    await dialog.getByRole("button",{name:L.delete,exact:true}).click();
    await dialog.waitFor({state:"detached"});
    await until(s=>!doc(s).data.cameras[0].moveClips?.length);
    // Identical business recipe through the real Agent tool, then reopen it in the UI.
    const current=doc(await state());
    const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:"POST",headers:{...headers,"X-OpenDirector-Session":browserSession},body:JSON.stringify({projectId:pid,tool:"execute_command",input:{type:"director.cameraMove.put",payload:{documentId:did,cameraId:"camera-1",clip:recipe},expectedVersions:[{objectType:"editor_document",id:did,revision:current.revision}]}})});
    assert.ok(response.ok,await response.clone().text());
    const receipt=await response.json();assert.equal(receipt.status,"applied",JSON.stringify(receipt));
    const agentDoc=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.id===recipe.id));
    const agentPoses=await Promise.all([1,2,3,6].map(at=>sample(agentDoc,at)));
    assert.deepEqual(agentPoses,poses);
    result.agent={recipe:agentDoc.data.cameras[0].moveClips[0],poses:agentPoses,receipt};
    await page.reload();await open();await page.getByRole("button",{name:L.dynamic,exact:true}).click();
    await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
    await dialog.getByRole("button",{name:L.next,exact:true}).click();
    assert.equal(await dialog.getByLabel(`${centerLabel} X`,{exact:true}).inputValue(),"1");
    await dialog.getByLabel(L.time,{exact:true}).fill("2");
    await page.waitForTimeout(160);
    await page.screenshot({path:`${out}/${presetId}-agent-midpoint.png`});
    await dialog.getByRole("button",{name:L.delete,exact:true}).click();
    await dialog.waitFor({state:"detached"});await until(s=>!doc(s).data.cameras[0].moveClips?.length);
  }
  writeFileSync(`${out}/orbit-evidence.json`,JSON.stringify(evidence,null,2));
}
async function retainDueAutosaveUntilAgentRefresh(clipId) {
  await page.evaluate(async({pid,itemId,clipId})=>{
    const {workspaceProjection}=await import('/src/backend/workspace.ts');
    const projection=workspaceProjection(pid),preload=window.__angularPreload,native=preload?.native??window.setTimeout;
    const descriptor=Object.getOwnPropertyDescriptor(projection,'baseline');
    let baseline=descriptor.value,due,invoked=0,restored=false;
    const timers=preload?.timers??new Set(),getDue=()=>preload?.due??due;
    if(!preload) window.setTimeout=function(callback,delay,...args){
      if(typeof callback !== 'function' || ![450,900].includes(Number(delay)) || !(new Error().stack??'').includes('useWorkspaceDocument.ts')) return native.call(window,callback,delay,...args);
      const timer=native.call(window,()=>{timers.delete(timer);due=()=>callback.apply(window,args);},delay);timers.add(timer);return timer;
    };
    const restore=()=>{if(restored)return;restored=true;window.setTimeout=native;for(const timer of timers)clearTimeout(timer);Object.defineProperty(projection,'baseline',{...descriptor,value:baseline});};
    Object.defineProperty(projection,'baseline',{configurable:true,enumerable:descriptor.enumerable,get:()=>baseline,set:next=>{
      baseline=next;
      if(!getDue() || !next.nodes.find(n=>n.id===itemId)?.data.localStage?.cameras[0].moveClips?.some(c=>c.id===clipId))return;
      const callback=getDue();due=undefined;if(preload)preload.due=null;restore();queueMicrotask(()=>{invoked++;callback();});
    }});
    window.__angularAutosave={ready:()=>!!getDue(),report:()=>({invoked,restored}),details:()=>({due:!!getDue(),baselineClips:baseline.nodes.find(n=>n.id===itemId)?.data.localStage?.cameras[0].moveClips,nodeIds:baseline.nodes.map(n=>n.id),itemId,snapshotClips:projection.client.snapshot.editorDocuments.find(d=>d.kind==="director")?.data.cameras[0].moveClips}),restore};
  },{pid,itemId,clipId});
}

async function refreshJourney() {
  const clipId=crypto.randomUUID();
  await page.getByRole("button",{name:L.open,exact:true}).waitFor();
  await retainDueAutosaveUntilAgentRefresh(clipId);
  await page.waitForFunction(()=>window.__angularAutosave.ready());
  const current=doc(await state());
  const clip={id:clipId,name:"",presetId:"pan-left",algorithmVersion:1,start:1,duration:2,startingPose:current.data.cameras[0].pose,parameters:{distance:1,angle:30},easing:{kind:"linear"}};
  const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:"POST",headers:{...headers,"X-OpenDirector-Session":browserSession},body:JSON.stringify({projectId:pid,tool:"execute_command",input:{type:"director.cameraMove.put",payload:{documentId:did,cameraId:"camera-1",clip},expectedVersions:[{objectType:"editor_document",id:did,revision:current.revision}]}})});
  assert.ok(response.ok,await response.clone().text());const receipt=await response.json();assert.equal(receipt.status,"applied",JSON.stringify(receipt));
  await page.evaluate(async pid=>{const {creationClient}=await import("/src/backend/creationClient.ts");await creationClient(pid).refresh();},pid);
  await page.waitForFunction(()=>window.__angularAutosave.report().invoked===1);
  await page.waitForTimeout(1000);
  const stored=doc(await state()),timing=await page.evaluate(()=>window.__angularAutosave.report());
  assert.deepEqual(timing,{invoked:1,restored:true});
  assert.equal(stored.revision,current.revision+1,"expired autosave must not create another business write");
  assert.equal(stored.data.cameras[0].moveClips?.[0]?.id,clip.id,"expired autosave must preserve Agent recipe");
  writeFileSync(`${out}/refresh-evidence.json`,JSON.stringify({locale,projectId:pid,clip,receipt,stored,timing},null,2));
  console.log(JSON.stringify({locale,projectId:pid,status:"passed",scope:"refresh"}));
}

async function angularJourney() {
  const evidence=[],angleLabel=locale === "zh-CN" ? "视线转角（度）" : "Viewing angle (°)";
  for(const [presetId,title] of [["pan-left",locale === "zh-CN" ? "向左摇摄" : "Pan left"],["pan-right",locale === "zh-CN" ? "向右摇摄" : "Pan right"],["tilt",locale === "zh-CN" ? "俯仰" : "Tilt"]]) {
    await page.getByLabel(L.target,{exact:true}).selectOption("camera-1");
    await page.getByRole("button",{name:title,exact:true}).click();
    // A horizontal ten-metre sightline provides independent worked angle samples.
    for(const [field,value] of [[`${L.position} X`,0],[`${L.position} Y`,1],[`${L.position} Z`,10],[`${L.lookAt} X`,0],[`${L.lookAt} Y`,1],[`${L.lookAt} Z`,0]]) await dialog.getByLabel(field,{exact:true}).fill(String(value));
    await dialog.getByRole("button",{name:L.next,exact:true}).click();
    assert.equal(await dialog.getByLabel(angleLabel,{exact:true}).inputValue(),"30");
    assert.equal(await dialog.getByLabel(L.distance,{exact:true}).count(),0);
    if(presetId === "tilt") await dialog.getByLabel(locale === "zh-CN" ? "俯仰方向" : "Tilt direction",{exact:true}).selectOption("up");
    await page.screenshot({path:`${out}/${presetId}-controls.png`});
    await dialog.getByRole("button",{name:L.next,exact:true}).click();
    await dialog.getByLabel(L.start,{exact:true}).fill("1");
    const before=await state(),frames=[];
    for(const at of [1,2,3]) {
      await dialog.getByLabel(L.time,{exact:true}).fill(String(at));await page.waitForTimeout(180);
      frames.push(await dialog.locator('img[data-move-view]').evaluateAll(imgs=>imgs.map(img=>({view:img.dataset.moveView,src:img.src}))));
      await page.screenshot({path:`${out}/${presetId}-preview-${at}.png`});
    }
    assert.deepEqual(await state(),before,"temporary rendered previews do not save");
    assert.equal(frames[1].length,2);assert.notEqual(frames[0][1].src,frames[1][1].src);assert.notEqual(frames[1][1].src,frames[2][1].src);
    await dialog.getByRole("button",{name:L.apply,exact:true}).click();await dialog.waitFor({state:"detached"});
    const persisted=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.presetId===presetId)),recipe=persisted.data.cameras[0].moveClips[0];
    assert.equal(recipe.parameters.angle,30);
    const poses=await Promise.all([1,2,3,6].map(at=>sample(persisted,at)));
    const targets=presetId === "tilt" ? [[0,1,0],[0,3.5881904510252074,.3407417371093171],[0,6,1.3397459621556127]] : [[0,1,0],[(presetId === "pan-left" ? -1 : 1)*2.5881904510252074,1,.3407417371093171],[(presetId === "pan-left" ? -1 : 1)*5,1,1.3397459621556127]];
    for(let i=0;i<3;i++) {assert.deepEqual(poses[i].position,{x:0,y:1,z:10});for(const [j,axis] of ["x","y","z"].entries())assert.ok(Math.abs(poses[i].target[axis]-targets[i][j])<1e-6,JSON.stringify(poses));}
    assert.deepEqual(poses[3],poses[2]);
    await page.reload();await open();await page.getByRole("button",{name:L.dynamic,exact:true}).click();
    await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();await dialog.getByRole("button",{name:L.next,exact:true}).click();
    assert.equal(await dialog.getByLabel(angleLabel,{exact:true}).inputValue(),"30");await dialog.getByLabel(angleLabel,{exact:true}).fill("40");
    await dialog.getByRole("button",{name:L.next,exact:true}).click();await dialog.getByRole("button",{name:L.apply,exact:true}).click();await dialog.waitFor({state:"detached"});
    const edited=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.angle===40));
    assert.equal(edited.data.cameras[0].moveClips[0].id,recipe.id);
    assert.deepEqual(edited.data.cameras[0].moveClips[0].startingPose,recipe.startingPose);
    if(presetId === "pan-left") await retainDueAutosaveUntilAgentRefresh(recipe.id);
    await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();await dialog.getByRole("button",{name:L.delete,exact:true}).click();await dialog.waitFor({state:"detached"});await until(s=>!doc(s).data.cameras[0].moveClips?.length);
    if(presetId === "pan-left") await page.waitForFunction(()=>window.__angularAutosave.ready());
    const current=doc(await state());
    const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:"POST",headers:{...headers,"X-OpenDirector-Session":browserSession},body:JSON.stringify({projectId:pid,tool:"execute_command",input:{type:"director.cameraMove.put",payload:{documentId:did,cameraId:"camera-1",clip:recipe},expectedVersions:[{objectType:"editor_document",id:did,revision:current.revision}]}})});
    assert.ok(response.ok,await response.clone().text());const receipt=await response.json();assert.equal(receipt.status,"applied",JSON.stringify(receipt));
    if(presetId === "pan-left") {
      // Read the real authoritative Agent update through the public client;
      // the controlled regression does not depend on event-stream latency.
      await page.evaluate(async pid=>{const {creationClient}=await import('/src/backend/creationClient.ts');await creationClient(pid).refresh();},pid);
      await page.waitForFunction(()=>window.__angularAutosave.report().invoked===1);
      assert.deepEqual(await page.evaluate(()=>window.__angularAutosave.report()),{invoked:1,restored:true});
      // The real due closure executes after the Agent baseline advances; it must
      // not rewrite its pre-Agent document using the newly advanced versions.
      await page.waitForTimeout(1200);
      assert.equal(doc(await state()).data.cameras[0].moveClips?.[0]?.id,recipe.id,"expired autosave must preserve Agent recipe");
    }
    const agentDoc=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.id===recipe.id));
    const agentPoses=await Promise.all([1,2,3,6].map(at=>sample(agentDoc,at)));assert.deepEqual(agentPoses,poses);
    evidence.push({recipe,poses,edited:edited.data.cameras[0].moveClips[0],agent:{recipe:agentDoc.data.cameras[0].moveClips[0],poses:agentPoses,receipt}});
    await page.reload();await open();await page.getByRole("button",{name:L.dynamic,exact:true}).click();await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
    await dialog.getByRole("button",{name:L.next,exact:true}).click();assert.equal(await dialog.getByLabel(angleLabel,{exact:true}).inputValue(),"30");
    await dialog.getByLabel(L.time,{exact:true}).fill("2");await page.waitForTimeout(180);await page.screenshot({path:`${out}/${presetId}-agent-midpoint.png`});
    await dialog.getByRole("button",{name:L.delete,exact:true}).click();await dialog.waitFor({state:"detached"});await until(s=>!doc(s).data.cameras[0].moveClips?.length);
  }
  writeFileSync(`${out}/angular-evidence.json`,JSON.stringify(evidence,null,2));
}

async function dollyJourney() {
  const title=locale==='zh-CN'?'滑动变焦':'Dolly zoom',anchor=locale==='zh-CN'?'固定构图锚点（米）':'Fixed framing anchor (m)';
  await page.getByLabel(L.target,{exact:true}).selectOption('camera-1');
  await page.getByRole('button',{name:title,exact:true}).click();
  await dialog.getByRole('button',{name:L.next,exact:true}).click();
  for(const [axis,value] of [['X','0'],['Y','2'],['Z','0']]) assert.equal(await dialog.getByLabel(`${anchor} ${axis}`,{exact:true}).inputValue(),value);
  assert.ok((await dialog.textContent()).includes(locale==='zh-CN'?'控制位置、目标和垂直视场角':'Owns position, target and vertical FOV'));
  const distance=dialog.getByLabel(L.distance,{exact:true});assert.equal(await distance.getAttribute('min'),'-10000');await distance.fill('5');
  await page.screenshot({path:`${out}/dolly-controls.png`});
  await dialog.getByRole('button',{name:L.next,exact:true}).click();await dialog.getByLabel(L.start,{exact:true}).fill('1');
  assert.ok((await dialog.locator('[data-dolly-lens]').textContent()).includes('79.28'));
  const before=await state(),frames=[];
  const dimensions=(data,width,height,channels=4)=>{
    const bounds=(match)=>{let count=0,minX=width,minY=height,maxX=-1,maxY=-1;for(let y=0;y<height;y++)for(let x=0;x<width;x++){const i=(y*width+x)*channels;if(match(data[i],data[i+1],data[i+2])){count++;minX=Math.min(minX,x);maxX=Math.max(maxX,x);minY=Math.min(minY,y);maxY=Math.max(maxY,y);}}return {count,width:maxX-minX+1,height:maxY-minY+1};};
    return {anchor:bounds((r,g,b)=>g>80 && g>r*1.8 && g>b*1.8),background:bounds((r,g,b)=>r>60 && b>60 && r>g*1.7 && b>g*1.7)};
  };
  for(const at of [1,2,3]) {
    await dialog.getByLabel(L.time,{exact:true}).fill(String(at));await page.waitForTimeout(200);
    const image=await dialog.locator('img[data-move-view="camera"]').evaluate(async img=>{await img.decode();const c=document.createElement('canvas');c.width=img.naturalWidth;c.height=img.naturalHeight;const ctx=c.getContext('2d');ctx.drawImage(img,0,0);return {width:c.width,height:c.height,data:Array.from(ctx.getImageData(0,0,c.width,c.height).data)};});
    const measured=dimensions(image.data,image.width,image.height);assert.ok(measured.anchor.count>40 && measured.background.count>40,JSON.stringify(measured));frames.push({at,...measured});
    await page.screenshot({path:`${out}/dolly-preview-${at}.png`});
  }
  for(const frame of frames) assert.ok(Math.abs(frame.anchor.height-frames[0].anchor.height)<=2,JSON.stringify(frames));
  assert.ok(frames[2].background.height<frames[0].background.height*.75,JSON.stringify(frames));
  assert.deepEqual(await state(),before,'temporary coupled previews write nothing');
  await dialog.getByRole('button',{name:L.apply,exact:true}).click();await dialog.waitFor({state:'detached'});
  let persisted=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.presetId==='dolly-zoom'));
  const recipe=persisted.data.cameras[0].moveClips[0];assert.deepEqual(recipe.parameters.anchor,{x:0,y:2,z:0});assert.equal(recipe.parameters.distance,5);
  const samples=await page.evaluate(async stage=>{const {sampleStageCamera,sampleStageCameraUp}=await import('/src/canvas/stageDocument.ts');return [0,1,2,3,6].map(at=>({at,pose:sampleStageCamera(stage,'camera-1',at),up:sampleStageCameraUp(stage,'camera-1',at)}));},persisted.data);
  assert.equal(samples[2].pose.position.z,7.5);assert.ok(Math.abs(samples[3].pose.fov-79.27854447551226)<1e-8);assert.deepEqual(samples[3].pose,samples[4].pose);
  await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();await dialog.getByRole('button',{name:L.next,exact:true}).click();
  assert.equal(await dialog.getByLabel(`${anchor} Y`,{exact:true}).inputValue(),'2');assert.equal(await dialog.getByLabel(L.distance,{exact:true}).inputValue(),'5');
  await dialog.getByLabel(L.distance,{exact:true}).fill('-2');await dialog.getByRole('button',{name:L.next,exact:true}).click();await dialog.getByRole('button',{name:L.apply,exact:true}).click();await dialog.waitFor({state:'detached'});
  await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.distance===-2);
  await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();await page.getByRole('button',{name:L.applyEdits,exact:true}).click();
  persisted=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.distance===5));
  await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:'POST',headers:{...headers,'X-OpenDirector-Session':browserSession},body:JSON.stringify({projectId:pid,tool:'execute_command',input:{type:'director.cameraMove.put',payload:{documentId:did,cameraId:'camera-1',clip:{...recipe,name:'Agent dolly zoom'}},expectedVersions:[{objectType:'editor_document',id:did,revision:persisted.revision}]}})});
  assert.ok(response.ok,await response.clone().text());const receipt=await response.json();assert.equal(receipt.status,'applied',JSON.stringify(receipt));
  const queryResponse=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:'POST',headers:{...headers,'X-OpenDirector-Session':browserSession},body:JSON.stringify({projectId:pid,tool:'query',input:{type:'director.cameraMove.preview',objectId:did,cameraId:'camera-1',clip:recipe}})});
  assert.ok(queryResponse.ok,await queryResponse.clone().text());const preview=await queryResponse.json();assert.ok(preview.canApply,JSON.stringify(preview));assert.equal(preview.coupledLens.startFov,45);assert.ok(Math.abs(preview.coupledLens.endFov-samples[3].pose.fov)<1e-8);assert.deepEqual(preview.controlledChannels,['position','target','focalLength']);assert.deepEqual(preview.preservedChannels,['up']);
  await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();await dialog.getByRole('button',{name:L.next,exact:true}).click();assert.equal(await dialog.getByLabel(L.distance,{exact:true}).inputValue(),'5');await dialog.getByRole('button',{name:L.cancel,exact:true}).click();
  await page.getByLabel(L.preview,{exact:true}).first().selectOption('camera:camera-1');
  for(const at of [1,3]){await page.getByLabel(L.playhead,{exact:true}).fill(String(at));await page.waitForTimeout(200);await page.screenshot({path:`${out}/dolly-live-${at}.png`});}
  let exported;
  if(locale==='en-US') {
    await page.getByRole('button',{name:'Render preview MP4',exact:true}).click();const exp=page.getByRole('dialog',{name:'Export video',exact:true});await exp.getByLabel('Camera source').selectOption('camera-1');await exp.getByLabel('Frame rate').selectOption('25');await exp.getByRole('button',{name:'Export',exact:true}).click();
    const button=page.getByRole('button',{name:'Download preview MP4',exact:true});await button.waitFor({timeout:180000});const download=page.waitForEvent('download');await button.click();const file=`${out}/dolly.mp4`;await(await download).saveAs(file);
    exported=[];for(const at of [1,2,3]) {const data=execFileSync('ffmpeg',['-v','error','-ss',String(at),'-i',file,'-frames:v','1','-vf','scale=320:180','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],{maxBuffer:1024*1024});exported.push({at,...dimensions(data,320,180,3)});}
    for(const frame of exported) assert.ok(Math.abs(frame.anchor.height-exported[0].anchor.height)<=3,JSON.stringify(exported));assert.ok(exported[2].background.height<exported[0].background.height*.75,JSON.stringify(exported));
  }
  writeFileSync(`${out}/dolly-evidence.json`,JSON.stringify({recipe,samples,frames,receipt,preview,exported},null,2));
}

async function rollJourney() {
  const title=locale === "zh-CN" ? "滚转" : "Roll",angle=locale === "zh-CN" ? "视线转角（度）" : "Viewing angle (°)";
  await page.getByLabel(L.target,{exact:true}).selectOption("camera-1");
  await page.getByRole("button",{name:title,exact:true}).click();
  await dialog.getByRole("button",{name:L.next,exact:true}).click();
  const input=dialog.getByLabel(angle,{exact:true});
  assert.equal(await input.getAttribute('min'),'-180');assert.equal(await input.getAttribute('max'),'180');
  assert.ok((await dialog.textContent()).includes(locale === 'zh-CN'?'仅控制上方向':'Owns up only'));
  await input.fill('60');await page.screenshot({path:`${out}/roll-controls.png`});
  await dialog.getByRole("button",{name:L.next,exact:true}).click();
  await dialog.getByLabel(L.start,{exact:true}).fill('1');
  const before=await state(),frames=[];
  for(const at of [1,2,3]) {
    await dialog.getByLabel(L.time,{exact:true}).fill(String(at));await page.waitForTimeout(200);
    const frame=await dialog.locator('img[data-move-view="camera"]').evaluate(async img=>{
      await img.decode();const c=document.createElement('canvas');c.width=img.naturalWidth;c.height=img.naturalHeight;
      const ctx=c.getContext('2d');ctx.drawImage(img,0,0);const data=ctx.getImageData(0,0,c.width,c.height).data,points=[];
      for(let y=0;y<c.height;y++)for(let x=0;x<c.width;x++){const i=(y*c.width+x)*4;if(data[i+1]>100 && data[i+1]>data[i]*1.8 && data[i+1]>data[i+2]*1.8)points.push([x,y]);}
      const mx=points.reduce((s,p)=>s+p[0],0)/points.length,my=points.reduce((s,p)=>s+p[1],0)/points.length;
      const xx=points.reduce((s,p)=>s+(p[0]-mx)**2,0),yy=points.reduce((s,p)=>s+(p[1]-my)**2,0),xy=points.reduce((s,p)=>s+(p[0]-mx)*(p[1]-my),0);
      return {pixels:points.length,inclination:Math.atan2(2*xy,xx-yy)*90/Math.PI,src:img.src};
    });
    assert.ok(frame.pixels>80,JSON.stringify(frame));
    const expected=30+(at-1)*30;
    assert.ok(Math.min(Math.abs(frame.inclination-expected),Math.abs(frame.inclination+180-expected))<2,JSON.stringify({at,expected,inclination:frame.inclination}));
    frames.push({at,pixels:frame.pixels,inclination:frame.inclination});
    await page.screenshot({path:`${out}/roll-preview-${at}.png`});
  }
  assert.deepEqual(await state(),before,'preview does not persist');
  await dialog.getByRole('button',{name:L.apply,exact:true}).click();await dialog.waitFor({state:'detached'});
  let persisted=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.presetId==='roll'));
  const recipe=persisted.data.cameras[0].moveClips[0];assert.deepEqual(recipe.parameters.baselineUp,{x:0,y:1,z:0});
  const samples=await page.evaluate(async stage=>{const {sampleStageCamera,sampleStageCameraUp}=await import('/src/canvas/stageDocument.ts');return [1,2,3,6].map(at=>({at,pose:sampleStageCamera(stage,'camera-1',at),up:sampleStageCameraUp(stage,'camera-1',at)}));},persisted.data);
  assert.ok(Math.abs(samples[1].up.x+.5)<1e-8 && Math.abs(samples[1].up.y-Math.sqrt(3)/2)<1e-8);
  assert.deepEqual(samples[2].up,samples[3].up);
  await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();await dialog.getByRole('button',{name:L.next,exact:true}).click();
  assert.equal(await dialog.getByLabel(angle,{exact:true}).inputValue(),'60');await dialog.getByLabel(angle,{exact:true}).fill('-30');
  await dialog.getByRole('button',{name:L.next,exact:true}).click();await dialog.getByRole('button',{name:L.apply,exact:true}).click();await dialog.waitFor({state:'detached'});
  await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.angle===-30);
  await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
  await page.getByRole('button',{name:L.applyEdits,exact:true}).click();
  persisted=doc(await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.angle===60));
  await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:'POST',headers:{...headers,'X-OpenDirector-Session':browserSession},body:JSON.stringify({projectId:pid,tool:'execute_command',input:{type:'director.cameraMove.put',payload:{documentId:did,cameraId:'camera-1',clip:{...recipe,name:'Agent roll'}},expectedVersions:[{objectType:'editor_document',id:did,revision:persisted.revision}]}})});
  assert.ok(response.ok,await response.clone().text());const receipt=await response.json();assert.equal(receipt.status,'applied',JSON.stringify(receipt));
  await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();await dialog.getByRole('button',{name:L.next,exact:true}).click();
  assert.equal(await dialog.getByLabel(angle,{exact:true}).inputValue(),'60');await dialog.getByRole('button',{name:L.cancel,exact:true}).click();
  await page.getByLabel(L.preview,{exact:true}).first().selectOption('camera:camera-1');
  for(const at of [2,3]) {await page.getByLabel(L.playhead,{exact:true}).fill(String(at));await page.waitForTimeout(200);await page.screenshot({path:`${out}/roll-live-${at}.png`});}
  let exported;
  if(locale==='en-US') {
    await page.getByRole('button',{name:'Render preview MP4',exact:true}).click();
    const exp=page.getByRole('dialog',{name:'Export video',exact:true});await exp.getByLabel('Camera source').selectOption('camera-1');
    await exp.getByLabel('Frame rate').selectOption('25');await exp.getByRole('button',{name:'Export',exact:true}).click();
    const button=page.getByRole('button',{name:'Download preview MP4',exact:true});await button.waitFor({timeout:180000});
    const download=page.waitForEvent('download');await button.click();const file=`${out}/roll.mp4`;await(await download).saveAs(file);
    exported=[];
    for(const at of [2,3]) {
      const data=execFileSync('ffmpeg',['-v','error','-ss',String(at),'-i',file,'-frames:v','1','-vf','scale=320:180','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],{maxBuffer:1024*1024});
      const points=[];for(let y=0;y<180;y++)for(let x=0;x<320;x++){const i=(y*320+x)*3;if(data[i+1]>100 && data[i+1]>data[i]*1.8 && data[i+1]>data[i+2]*1.8)points.push([x,y]);}
      const mx=points.reduce((s,p)=>s+p[0],0)/points.length,my=points.reduce((s,p)=>s+p[1],0)/points.length;
      const xx=points.reduce((s,p)=>s+(p[0]-mx)**2,0),yy=points.reduce((s,p)=>s+(p[1]-my)**2,0),xy=points.reduce((s,p)=>s+(p[0]-mx)*(p[1]-my),0);
      const inclination=Math.atan2(2*xy,xx-yy)*90/Math.PI,expected=30+(at-1)*30;
      assert.ok(points.length>30);assert.ok(Math.min(Math.abs(inclination-expected),Math.abs(inclination+180-expected))<3,JSON.stringify({at,inclination}));exported.push({at,pixels:points.length,inclination});
    }
  }
  writeFileSync(`${out}/roll-evidence.json`,JSON.stringify({recipe,samples,frames,receipt,exported},null,2));
}

async function seamJourney() {
  const alignName = name => locale==='zh-CN' ? `将 ${name} 对齐前序姿态` : `Align ${name} to preceding pose`;
  const agent=async(tool,input)=>{
    const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:'POST',headers:{...headers,'X-OpenDirector-Session':browserSession},body:JSON.stringify({projectId:pid,tool,input})});
    assert.ok(response.ok,await response.clone().text());return response.json();
  };
  const original=doc(await state());
  const first={id:'seam-first',name:'First',presetId:'push-in',algorithmVersion:1,start:.125,duration:1.375,startingPose:pose,parameters:{distance:1},easing:{kind:'bezier',controlPoints:[.2,.8,.6,.9]}};
  const joined=await page.evaluate(async clip=>{const {sampleCameraMove}=await import('/src/canvas/stageCameraMoves.ts');return sampleCameraMove(clip,1);},first);
  const second={...structuredClone(first),id:'seam-second',name:'Second',start:1.5,duration:1.125,startingPose:joined};
  const setup=structuredClone(original);setup.data.cameras[0].moveClips=[first,second];
  const accepted=await agent('execute_command',{type:'editor.save',expectedVersions:[{objectType:'editor_document',id:did,revision:original.revision}],payload:{document:setup}});
  assert.equal(accepted.status,'applied',JSON.stringify(accepted));
  // Reopen deliberately to read this saved fixture into the isolated editor.
  await page.reload();await open();await page.getByRole("button",{name:L.dynamic,exact:true}).click();
  const before=doc(await state());
  await page.locator('[data-camera-move-id="seam-first"]').click();
  await dialog.getByRole('button',{name:L.next,exact:true}).click();
  await dialog.getByLabel(L.distance,{exact:true}).fill('2');
  const region=dialog.getByRole('region',{name:locale==='zh-CN'?'相机接缝不连续':'Discontinuous camera joins'});
  await region.waitFor();
  assert.match(await region.innerText(),/Second/);
  assert.match(await region.innerText(),/1\.500000000/);
  await page.screenshot({path:`${out}/seam-disclosure.png`});
  assert.deepEqual(doc(await state()),before,'seam review does not write');
  await dialog.getByRole('button',{name:alignName('Second'),exact:true}).click();
  await dialog.getByRole('button',{name:L.next,exact:true}).click();
  await dialog.getByRole('button',{name:L.apply,exact:true}).click();
  await dialog.waitFor({state:'detached'});
  const saved=doc(await until(s=>doc(s).revision>before.revision));
  assert.equal(saved.revision,before.revision+1);
  const savedFirst=saved.data.cameras[0].moveClips.find(c=>c.id==='seam-first'),savedSecond=saved.data.cameras[0].moveClips.find(c=>c.id==='seam-second');
  assert.equal(savedFirst.parameters.distance,2);
  assert.equal(savedSecond.parameters.distance,1);
  assert.equal(savedSecond.start,1.5);
  assert.deepEqual(saved.data.cameras[0].channels,before.data.cameras[0].channels);
  const samples=await page.evaluate(async stage=>{const {sampleStageCamera}=await import('/src/canvas/stageDocument.ts');return [.125,1.5,2.625,6].map(time=>({time,pose:sampleStageCamera(stage,'camera-1',time)}));},saved.data);
  assert.deepEqual(samples[1].pose.position,savedSecond.startingPose.position);
  assert.deepEqual(samples[1].pose.target,savedSecond.startingPose.target);
  assert.equal(samples[1].pose.fov,savedSecond.startingPose.fov);
  assert.deepEqual(samples[2].pose,samples[3].pose);
  // Shared Agent query reports the same following seam and offers the same scoped recipe.
  const changed={...savedFirst,parameters:{distance:3}};
  const reviewed=await agent('query',{type:'director.cameraMove.preview',objectId:did,cameraId:'camera-1',clip:changed});
  assert.equal(reviewed.reason,'camera_move_seam');assert.equal(reviewed.seams[0].clipId,'seam-second');assert.equal(reviewed.seams[0].channel,'position');
  await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
  await page.getByRole('button',{name:L.applyEdits,exact:true}).click();
  const restored=doc(await until(s=>doc(s).revision>saved.revision));
  assert.deepEqual(restored.data.cameras[0].moveClips,before.data.cameras[0].moveClips);
  writeFileSync(`${out}/seam-evidence.json`,JSON.stringify({locale,projectId:pid,before,saved,restored,reviewed,samples},null,2));
  // Real WebGL readback through the application's shared camera posing function.
  const renderer=await page.evaluate(async()=>{
    const THREE=await import('/node_modules/.vite/deps/three.js');
    const {poseStagePreviewCamera}=await import('/src/canvas/stageStoryboardThumbnailRender.ts');
    const scene=new THREE.Scene();scene.background=new THREE.Color('#151923');
    const blocks=[[-1,1,0,0xe64b4b],[1.5,1.5,-2,0x43c37c],[0,.5,2,0x498cf0]];
    for(const [x,y,z,color] of blocks){const mesh=new THREE.Mesh(new THREE.BoxGeometry(1,y*2,1),new THREE.MeshBasicMaterial({color}));mesh.position.set(x,y,z);scene.add(mesh);}
    scene.add(new THREE.GridHelper(16,16,0xffffff,0x555555));
    const gl=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});gl.setSize(1920,1080);gl.setPixelRatio(1);
    const camera=new THREE.PerspectiveCamera(45,16/9,.05,1000);
    const pose={position:{x:5,y:3.5,z:7},target:{x:0,y:1,z:0},fov:45};
    const up={x:0,y:1,z:0},canvas=document.createElement('canvas');canvas.width=1920;canvas.height=1080;const ctx=canvas.getContext('2d',{willReadFrequently:true});
    const points=blocks.map(([x,y,z])=>new THREE.Vector3(x,y,z));
    const render=(p,u)=>{poseStagePreviewCamera(camera,p,u,16/9);gl.render(scene,camera);ctx.drawImage(gl.domElement,0,0);return {pixels:ctx.getImageData(0,0,1920,1080).data,landmarks:points.map(point=>{const v=point.clone().project(camera);return {x:(v.x+1)*960,y:(1-v.y)*540};}),image:canvas.toDataURL('image/png')};};
    const baseline=render(pose,up),comparisons=[];
    for(const channel of ['position','target','up','focalLength'])for(const axis of channel==='focalLength'?['fov']:['x','y','z']){
      const p=structuredClone(pose),u=structuredClone(up);
      if(channel==='focalLength')p.fov+=1e-6;else if(channel==='up')u[axis]+=1e-6;else p[channel][axis]+=1e-6;
      const next=render(p,u);let changed=0,maxChannel=0,squared=0;
      for(let i=0;i<next.pixels.length;i+=4){let differs=false;for(let c=0;c<3;c++){const delta=Math.abs(next.pixels[i+c]-baseline.pixels[i+c]);maxChannel=Math.max(maxChannel,delta);squared+=delta*delta;differs ||= delta>0;}changed+=Number(differs);}
      const maxLandmarkPx=Math.max(...next.landmarks.map((point,i)=>Math.hypot(point.x-baseline.landmarks[i].x,point.y-baseline.landmarks[i].y)));
      comparisons.push({channel,axis,changedPixels:changed,changedFraction:changed/(1920*1080),maxChannel,rmse:Math.sqrt(squared/(1920*1080*3)),maxLandmarkPx});
    }
    const discontinuous=render({...pose,position:{...pose.position,x:pose.position.x+.01}},up);
    const realDiscontinuityPx=Math.max(...discontinuous.landmarks.map((point,i)=>Math.hypot(point.x-baseline.landmarks[i].x,point.y-baseline.landmarks[i].y)));
    gl.dispose();return {width:1920,height:1080,pixelRatio:1,comparisons,realDiscontinuityPx,scene:baseline.image};
  });
  writeFileSync(`${out}/seam-renderer.png`,Buffer.from(renderer.scene.split(',')[1],'base64'));delete renderer.scene;
  writeFileSync(`${out}/seam-renderer.json`,JSON.stringify(renderer,null,2));
  for(const result of renderer.comparisons){assert.ok(result.maxLandmarkPx<.01,JSON.stringify(result));assert.ok(result.changedFraction<.001,JSON.stringify(result));assert.ok(result.rmse<1,JSON.stringify(result));}
  assert.ok(renderer.realDiscontinuityPx>.1,JSON.stringify(renderer));
}

async function conversionJourney() {
  const agent=async(tool,input)=>{
    const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:'POST',headers:{...headers,'X-OpenDirector-Session':browserSession},body:JSON.stringify({projectId:pid,tool,input})});
    assert.ok(response.ok,await response.clone().text());return response.json();
  };
  const execute=async(type,payload,before)=>{
    const receipt=await agent('execute_command',{type,payload,expectedVersions:[{objectType:'editor_document',id:did,revision:before.revision}]});
    assert.equal(receipt.status,'applied',JSON.stringify(receipt));return doc(await state());
  };
  let initial=doc(await state());
  const first={id:'convert-first',name:'First',presetId:'push-in',algorithmVersion:1,start:.5,duration:1,startingPose:pose,parameters:{distance:1},easing:{kind:'linear'}};
  const joined=await page.evaluate(async clip=>(await import('/src/canvas/stageCameraMoves.ts')).sampleCameraMove(clip,1),first);
  const second={...structuredClone(first),id:'convert-second',name:'Second',start:2,duration:1.5,startingPose:joined,easing:{kind:'bezier',controlPoints:[.42,0,.58,1]}};
  const setup=structuredClone(initial);setup.data.cameras[0].moveClips=[first,second];
  const before=await execute('editor.save',{document:setup},initial);
  await page.reload();await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  if(process.env.DIRECTOR_STAGE_RESPONSE_RECOVERY_ONLY==='1')await page.getByLabel(L.playhead,{exact:true}).fill('3.5');
  await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'A',exact:true}).click();
  if(process.env.DIRECTOR_STAGE_RESPONSE_RECOVERY_ONLY!=='1')await page.getByLabel(locale==='zh-CN'?'机位名称':'Camera name',{exact:true}).fill('A draft');
  await page.locator('[data-camera-move-id="convert-second"]').click();
  await dialog.getByRole('button',{name:L.next,exact:true}).click();await dialog.getByRole('button',{name:L.next,exact:true}).click();
  const convertName=locale==='zh-CN'?'将已保存运镜转换为关键帧':'Convert saved movement to keyframes';
  await page.screenshot({path:`${out}/conversion-controls.png`});
  if(process.env.DIRECTOR_STAGE_RESPONSE_RECOVERY_ONLY==='1'){
    const requests=[],receipts=[];
    await page.route('**/creation/projects/*/commands',async route=>{
      if(route.request().postDataJSON().type!=='director.cameraMove.convert')return route.continue();
      requests.push(route.request().postDataJSON());
      const response=await route.fetch();receipts.push(await response.json());
      if(requests.length===1)return route.abort('failed');
      await route.fulfill({response});
    });
    await page.route('**/creation/projects/*/receipts/*',route=>route.abort('failed'));
    await dialog.getByRole('button',{name:convertName,exact:true}).click();
    const hint=locale==='zh-CN'?'交付结果尚未确定':'Delivery is unresolved';
    await dialog.getByRole('alert').filter({hasText:hint}).waitFor();
    assert.equal(requests.length,1);
    assert.ok((await dialog.getByRole('alert').innerText()).includes(requests[0].commandId));
    const converted=doc(await state());assert.equal(converted.data.cameras[0].moveClips.length,1);
    await page.screenshot({path:`${out}/delivery-unresolved.png`});
    // The Agent commits after that exact operation, before its caller can
    // recover the reply. Its newer content must not masquerade as our result.
    const duration=dialog.getByLabel(locale==='zh-CN'?'时长（秒）':'Duration (s)',{exact:true});
    await duration.fill('1.8');await duration.focus();
    const contextBefore={playhead:await page.getByLabel(L.playhead,{exact:true}).inputValue(),selection:await page.locator('.cw-stage-camera-tree-row button[aria-selected="true"]').allTextContents(),source:await page.getByLabel(L.preview,{exact:true}).first().inputValue()};
    const changed=structuredClone(converted);changed.data.objects[0].name='Agent after lost response';
    const latest=await execute('editor.save',{document:changed},converted);
    await page.evaluate(async pid=>{const {creationClient}=await import('/src/backend/creationClient.ts');await creationClient(pid).refresh();await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));},pid);
    assert.equal(Number(await duration.inputValue()),1.8);
    assert.ok(await duration.evaluate(input=>input===document.activeElement),'Agent refresh preserves the current draft focus');
    assert.equal(await page.getByLabel(L.playhead,{exact:true}).inputValue(),contextBefore.playhead);
    assert.equal(Number(contextBefore.playhead),3.5);
    assert.deepEqual(await page.locator('.cw-stage-camera-tree-row button[aria-selected="true"]').allTextContents(),contextBefore.selection);
    assert.equal(await page.getByLabel(L.preview,{exact:true}).first().inputValue(),contextBefore.source);
    await dialog.getByRole('alert').filter({hasText:hint}).waitFor();
    await dialog.getByRole('button',{name:convertName,exact:true}).click();
    await dialog.getByRole('alert').filter({hasText:locale==='zh-CN'?'内容随后又发生变化':'content changed afterwards'}).waitFor();
    assert.deepEqual(requests[1],requests[0],'reconcile the original operation, clip and version');
    assert.deepEqual(receipts[1],receipts[0],'historical receipt remains stable after Agent changes');
    assert.deepEqual(doc(await state()),latest,'recovery does not write another conversion');
    await page.screenshot({path:`${out}/delivery-superseded.png`});
    writeFileSync(`${out}/response-recovery-evidence.json`,JSON.stringify({locale,projectId:pid,before,converted,latest,contextBefore,requests,receipts,errors},null,2));
    return;
  }
  await dialog.getByRole('button',{name:convertName,exact:true}).click();await dialog.waitFor({state:'detached'});
  const converted=doc(await until(s=>doc(s).revision>before.revision));
  assert.equal(converted.revision,before.revision+1);
  assert.equal(converted.data.cameras[0].name,'A draft');
  assert.deepEqual(converted.data.cameras[0].moveClips,[before.data.cameras[0].moveClips[0]]);
  assert.ok(converted.data.cameras[0].channels.position.some(k=>k.time===2 && k.manualBoundary));
  const difference=await page.evaluate(async({a,b})=>{const {sampleStageCamera}=await import('/src/canvas/stageDocument.ts');let max=0;for(const fps of [24,25,30,50,60])for(let i=0;i<=6*fps;i++){const x=sampleStageCamera(a,'camera-1',i/fps),y=sampleStageCamera(b,'camera-1',i/fps);for(const ch of ['position','target'])for(const axis of ['x','y','z'])max=Math.max(max,Math.abs(x[ch][axis]-y[ch][axis]));}return max;},{a:before.data,b:converted.data});
  assert.ok(difference<3e-5,difference);
  if(process.env.DIRECTOR_STAGE_RECOVERY_ONLY==='1'){
    // Commit undo at the real command boundary, then withhold its HTTP response
    // until a newer numeric drag has previewed but has not released its pointer.
    let release, accepted;
    const gate=new Promise(resolve=>{release=resolve;});
    const sent=new Promise(resolve=>{accepted=resolve;});
    await page.route('**/creation/projects/*/commands',async route=>{
      if(route.request().postDataJSON().type!=='history.undo')return route.continue();
      const response=await route.fetch();accepted();await gate;await route.fulfill({response});
    });
    await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
    await Promise.race([sent,new Promise((_,reject)=>setTimeout(()=>reject(new Error('Undo command was not accepted at the controlled boundary')),20000))]);
    console.log('recovery: undo response held');
    await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'B',exact:true}).click();
    const label=locale==='zh-CN'?'机位 X':'Camera X';
    const value=page.getByLabel(label,{exact:true}),start=Number(await value.inputValue());
    const row=page.locator(`[data-stage-drag-value="${label}"]`);
    await row.scrollIntoViewIfNeeded();const box=await row.boundingBox();
    await page.mouse.move(box.x+10,box.y+box.height/2);await page.mouse.down();
    await page.mouse.move(box.x+90,box.y+box.height/2,{steps:5});
    const preview=Number(await value.inputValue());assert.ok(preview>start);
    release();
    await page.waitForFunction(()=>document.querySelector('.cw-stage-error') || (!document.querySelector('.cw-stage-console button[aria-label="Undo"]')?.disabled && !document.querySelector('.cw-stage-console button[aria-label="撤销"]')?.disabled));
    const stored=doc(await state());
    assert.deepEqual(stored.data.cameras[0].moveClips,before.data.cameras[0].moveClips);
    assert.equal(await page.locator('[data-camera-move-id="convert-second"]').count(),0,'late undo must preserve the newer local drag instead of installing its old stage');
    await page.mouse.up();
    await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'A draft',exact:true}).click();
    await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'B',exact:true}).click();
    assert.equal(Number(await value.inputValue()),preview,'newer draft remains editable after response');
    await page.getByText(locale==='zh-CN'?'操作已应用到项目；本地草稿已保留。请先下载草稿的舞台 JSON。关闭会丢弃此本地草稿；重新打开导演台可查看已确认的工程。':'Operation applied to the project; your local draft was retained. Download its stage JSON before closing. Closing discards this local draft; reopen the Director Stage to inspect the confirmed project.',{exact:true}).waitFor();
    assert.ok(await page.getByRole('button',{name:L.applyEdits,exact:true}).isDisabled(),'conflicting draft cannot silently overwrite the confirmed project');
    await page.screenshot({path:`${out}/recovery-draft-retained.png`});
    const [download]=await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('button',{name:locale==='zh-CN'?'下载保留的草稿 JSON':'Download retained draft JSON',exact:true}).click(),
    ]);
    await download.saveAs(`${out}/retained-draft.stage.json`);
    const retained=JSON.parse(readFileSync(`${out}/retained-draft.stage.json`,'utf8'));
    assert.equal(retained.cameras[0].moveClips.some(clip=>clip.id==='convert-second'),false);
    const retainedX=await page.evaluate(async stage=>(await import('/src/canvas/stageDocument.ts')).sampleStageCamera(stage,'camera-2',0).position.x,retained);
    assert.equal(retainedX,preview,'download contains the actual newer local draft');
    await page.getByRole('button',{name:locale==='zh-CN'?'关闭以查看已确认工程':'Close to inspect confirmed project',exact:true}).click();
    assert.ok(await page.getByRole('button',{name:locale==='zh-CN'?'保存并关闭':'Save and close',exact:true}).isDisabled());
    await page.getByRole('button',{name:locale==='zh-CN'?'直接关闭':'Discard and close',exact:true}).click();
    await open();await page.getByRole('button',{name:L.dynamic,exact:true}).click();
    assert.equal(await page.locator('[data-camera-move-id="convert-second"]').count(),1,'explicit reopen reads confirmed project');
    assert.deepEqual(doc(await state()),stored,'download and inspection do not mutate project');
    writeFileSync(`${out}/recovery-evidence.json`,JSON.stringify({locale,projectId:pid,before,converted,stored,start,preview,retainedX,errors},null,2));
    return;
  }
  await page.getByLabel(L.preview,{exact:true}).first().selectOption('camera:camera-1');
  await page.getByLabel(L.playhead,{exact:true}).fill('3.5');
  await page.locator('.cw-stage-camera-tree-row').getByRole('button',{name:'A draft',exact:true}).click();
  const x=page.getByLabel(locale==='zh-CN'?'机位 X':'Camera X',{exact:true});await x.waitFor();
  const previous=Number(await x.inputValue());await x.fill(String(previous+.2));await x.press('Enter');
  await page.screenshot({path:`${out}/conversion-editable-keys.png`});
  const edited={localX:Number(await x.inputValue()),time:3.5};
  assert.ok(Math.abs(edited.localX-(previous+.2))<1e-6);
  await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
  assert.ok(Math.abs(Number(await x.inputValue())-previous)<1e-6);
  await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
  const undone=doc(await until(s=>doc(s).revision>converted.revision));
  assert.deepEqual(undone.data.cameras[0].moveClips,before.data.cameras[0].moveClips);
  await page.locator('.cw-stage-console').getByRole('button',{name:locale==='zh-CN'?'重做':'Redo',exact:true}).click();
  const redone=doc(await until(s=>doc(s).revision>undone.revision));
  assert.deepEqual(redone.data.cameras[0].channels,converted.data.cameras[0].channels);
  await page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true}).click();
  const restored=doc(await until(s=>doc(s).revision>redone.revision));
  await page.getByRole('button',{name:L.applyEdits,exact:true}).click();
  assert.deepEqual(restored.data.cameras[0].moveClips,before.data.cameras[0].moveClips);
  assert.deepEqual(restored.data.cameras[0].channels,before.data.cameras[0].channels);
  if(process.env.DIRECTOR_STAGE_CONVERSION_UI_ONLY==='1'){
    writeFileSync(`${out}/conversion-ui-evidence.json`,JSON.stringify({locale,projectId:pid,before,converted,edited,undone,redone,restored,difference},null,2));
    return;
  }
  // Equivalent real Agent capability, followed by every preset's frozen output samples.
  const fixtures=[],axial={position:{x:0,y:0,z:10},target:{x:0,y:0,z:0},fov:45,roll:.12};
  const families=[['push-in',{distance:2}],['pull-out',{distance:2}],['lateral',{distance:2,direction:'right',viewingPolicy:'parallel-sightline'}],['rise',{distance:2,viewingPolicy:'fixed-target'}],['descend',{distance:2,viewingPolicy:'parallel-sightline'}],['orbit',{center:{x:0,y:0,z:0},sweep:270,orbitDirection:'clockwise'}],['half-arc',{center:{x:0,y:0,z:0},sweep:180,orbitDirection:'counterclockwise'}],['spiral-rise',{center:{x:0,y:0,z:0},sweep:270,orbitDirection:'clockwise',height:3}],['pan-left',{angle:90}],['pan-right',{angle:90}],['tilt',{angle:45,tiltDirection:'up'}],['roll',{angle:150,baselineUp:{x:0,y:1,z:0}}],['dolly-zoom',{distance:5,anchor:{x:0,y:0,z:0}}]];
  for(const [presetId,parameters] of families){
    initial=doc(await state());const value=structuredClone(initial);
    value.data.cameras[0].pose=axial;value.data.cameras[0].channels={position:[],target:[],up:[],focalLength:[]};value.data.cameras[0].keyframes=[];
    value.data.cameras[0].moveClips=[];
    const reset=await execute('editor.save',{document:value},initial);
    value.revision=reset.revision;
    value.data.cameras[0].moveClips=[{...structuredClone(second),id:'bake',presetId,parameters,startingPose:axial,start:.375,duration:2.125}];
    const a=await execute('editor.save',{document:value},reset);
    const b=await execute('director.cameraMove.convert',{documentId:did,cameraId:'camera-1',clipId:'bake'},a);
    assert.ok(!b.data.cameras[0].moveClips?.length);fixtures.push({presetId,before:a.data,after:b.data});
  }
  const accuracy=await page.evaluate(async fixtures=>{
    const THREE=await import('/node_modules/.vite/deps/three.js');
    const {sampleStageCamera,sampleStageCameraUp}=await import('/src/canvas/stageDocument.ts');
    const {poseStagePreviewCamera}=await import('/src/canvas/stageStoryboardThumbnailRender.ts');
    const scene=new THREE.Scene();scene.background=new THREE.Color('#151923');
    const blocks=[[-1,1,0,0xe64b4b],[1.5,1.5,-2,0x43c37c],[0,.5,2,0x498cf0]],meshes=[];
    for(const [x,y,z,color] of blocks){const mesh=new THREE.Mesh(new THREE.BoxGeometry(1,y*2,1),new THREE.MeshBasicMaterial({color}));mesh.position.set(x,y,z);scene.add(mesh);meshes.push(mesh);}
    const gl=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});gl.setSize(1920,1080);gl.setPixelRatio(1);
    const cameras=[new THREE.PerspectiveCamera(),new THREE.PerspectiveCamera()];
    const canvas=document.createElement('canvas');canvas.width=1920;canvas.height=1080;const ctx=canvas.getContext('2d',{willReadFrequently:true});
    const render=c=>{gl.render(scene,c);ctx.drawImage(gl.domElement,0,0);return ctx.getImageData(0,0,1920,1080).data;};
    const results=[];let image;
    for(const f of fixtures){
      const times=[...new Set([0,.375,.90625,1.4375,2.5,6,...[24,25,30,50,60].flatMap(fps=>Array.from({length:6*fps+1},(_,i)=>i/fps))])].sort((a,b)=>a-b);
      const result={presetId:f.presetId,position:0,target:0,fov:0,up:0,orientationDegrees:0,maxLandmarkPx:0,changedFraction:0,rmse:0,frameCount:times.length};
      let worstTime=1.17;
      for(const time of times){
        const poses=[f.before,f.after].map(s=>sampleStageCamera(s,'camera-1',time)),ups=[f.before,f.after].map(s=>sampleStageCameraUp(s,'camera-1',time));
        for(let i=0;i<2;i++)poseStagePreviewCamera(cameras[i],poses[i],ups[i],16/9);
        for(const ch of ['position','target'])result[ch]=Math.max(result[ch],Math.hypot(...['x','y','z'].map(a=>poses[0][ch][a]-poses[1][ch][a])));
        result.fov=Math.max(result.fov,Math.abs(poses[0].fov-poses[1].fov));
        const ua=new THREE.Vector3(...Object.values(ups[0])).normalize(),ub=new THREE.Vector3(...Object.values(ups[1])).normalize();result.up=Math.max(result.up,ua.distanceTo(ub));
        result.orientationDegrees=Math.max(result.orientationDegrees,cameras[0].quaternion.angleTo(cameras[1].quaternion)*180/Math.PI);
        // Landmarks are fixed in world space for this sample, around the accepted view's target.
        const center=new THREE.Vector3(...Object.values(poses[0].target));
        for(let i=0;i<meshes.length;i++)meshes[i].position.copy(new THREE.Vector3(...blocks[i].slice(0,3)).applyQuaternion(cameras[0].quaternion).add(center));
        let shift=0;for(const m of meshes){const a=m.position.clone().project(cameras[0]),b=m.position.clone().project(cameras[1]);shift=Math.max(shift,Math.hypot((a.x-b.x)*960,(a.y-b.y)*540));}
        if(shift>result.maxLandmarkPx){result.maxLandmarkPx=shift;worstTime=time;}
      }
      for(const time of [worstTime,1.17]){
        const poses=[f.before,f.after].map(s=>sampleStageCamera(s,'camera-1',time));
        for(let i=0;i<2;i++)poseStagePreviewCamera(cameras[i],poses[i],sampleStageCameraUp(i?f.after:f.before,'camera-1',time),16/9);
        const center=new THREE.Vector3(...Object.values(poses[0].target));for(let i=0;i<meshes.length;i++)meshes[i].position.copy(new THREE.Vector3(...blocks[i].slice(0,3)).applyQuaternion(cameras[0].quaternion).add(center));
        const a=render(cameras[0]);if(f.presetId==='spiral-rise'&&time===1.17)image=canvas.toDataURL('image/png');const b=render(cameras[1]);let changed=0,squares=0;
        for(let i=0;i<a.length;i+=4){let different=false;for(let c=0;c<3;c++){const d=a[i+c]-b[i+c];squares+=d*d;different ||= d!==0;}changed+=Number(different);}
        result.changedFraction=Math.max(result.changedFraction,changed/(1920*1080));result.rmse=Math.max(result.rmse,Math.sqrt(squares/(1920*1080*3)));
      }
      results.push({...result,worstTime});
    }
    gl.dispose();return {width:1920,height:1080,pixelRatio:1,results,image};
  },fixtures);
  writeFileSync(`${out}/conversion-renderer.png`,Buffer.from(accuracy.image.split(',')[1],'base64'));delete accuracy.image;
  writeFileSync(`${out}/conversion-accuracy.json`,JSON.stringify(accuracy,null,2));
  writeFileSync(`${out}/conversion-evidence.json`,JSON.stringify({locale,projectId:pid,before,converted,edited,restored,difference,fixtures},null,2));
  for(const r of accuracy.results){assert.ok(r.position<3e-5 && r.target<3e-5 && r.fov<3e-5 && r.up<3e-7,JSON.stringify(r));assert.ok(r.orientationDegrees<.001 && r.maxLandmarkPx<.02 && r.changedFraction<.001 && r.rmse<1,JSON.stringify(r));}
}

async function replacementJourney() {
  const label=locale === "zh-CN" ? {review:"审查已有动画",approve:"替换已披露范围内的动画",adjust:"修改运镜范围",stale:"草稿或文档已变化"} : {review:"Review existing animation",approve:"Replace animation in the disclosed range",adjust:"Adjust movement range",stale:"The draft or document changed"};
  await page.getByRole("button",{name:L.dynamic,exact:true}).click();
  await page.getByLabel(L.playhead,{exact:true}).fill("1");
  await page.getByLabel(L.target,{exact:true}).selectOption("camera-1");
  await page.getByRole("button",{name:L.push,exact:true}).click();
  await dialog.getByRole("button",{name:L.next,exact:true}).click();
  await dialog.getByRole("button",{name:L.next,exact:true}).click();
  assert.equal(await dialog.getByLabel(L.start,{exact:true}).inputValue(),"1");
  assert.ok(await dialog.getByRole("button",{name:L.apply,exact:true}).isDisabled());
  const before=await state(), original=doc(before);
  await dialog.getByRole("button",{name:label.review,exact:true}).click();
  await dialog.locator('[data-replacement-review]').waitFor();
  assert.match(await dialog.locator('[data-replacement-review]').innerText(),/0.5–6/);
  assert.deepEqual(await state(),before,"review is side-effect free");
  await dialog.getByRole("button",{name:label.adjust,exact:true}).click();
  await dialog.getByLabel(L.start,{exact:true}).fill(".25");
  assert.equal(await dialog.getByLabel(label.approve,{exact:true}).count(),0,"range edit invalidates approval");
  await dialog.getByLabel(L.start,{exact:true}).fill("1");
  await dialog.getByRole("button",{name:label.review,exact:true}).click();
  await dialog.getByLabel(label.approve,{exact:true}).check();
  assert.ok(await dialog.getByRole("button",{name:L.apply,exact:true}).isEnabled());
  await page.screenshot({path:`${out}/replacement-reviewed.png`});
  await dialog.locator("[data-replacement-review]").screenshot({path:`${out}/replacement-disclosure.png`});
  // A public Agent edit advances the document while the wizard keeps its draft.
  const changed=structuredClone(original);changed.data.objects[0].name="Agent renamed performer";changed.data.cameras[0].name="Agent camera A";
  const agent=async(tool,input)=>{
    const response=await fetch(`${api}/api/creation-test-agent-storyboard`,{method:"POST",headers:{...headers,"X-OpenDirector-Session":browserSession},body:JSON.stringify({projectId:pid,tool,input})});
    assert.ok(response.ok,await response.clone().text());return response.json();
  };
  const rename=await agent("execute_command",{type:"editor.save",payload:{document:changed},expectedVersions:[{objectType:"editor_document",id:did,revision:original.revision}]});
  assert.equal(rename.status,"applied",JSON.stringify(rename));
  await page.evaluate(async pid=>{const {creationClient}=await import('/src/backend/creationClient.ts');await creationClient(pid).refresh();},pid);
  await dialog.getByRole("button",{name:L.apply,exact:true}).click();
  await dialog.getByText(label.stale,{exact:false}).waitFor();
  assert.equal(doc(await state()).revision,original.revision+1,"stale Apply writes nothing");
  await page.screenshot({path:`${out}/replacement-stale.png`});
  assert.equal(await dialog.getByLabel(L.start,{exact:true}).inputValue(),"1");
  assert.ok(await dialog.getByRole("button",{name:L.apply,exact:true}).isDisabled());
  await dialog.getByRole("button",{name:label.review,exact:true}).click();
  await dialog.getByLabel(label.approve,{exact:true}).check();
  const feedbackStart=Date.now();
  await dialog.getByRole("button",{name:L.apply,exact:true}).click();
  await dialog.waitFor({state:"detached"});
  const applyElapsedMs=Date.now()-feedbackStart;
  const saved=doc(await until(s=>doc(s).data.cameras[0].moveClips?.length));
  const recipe=saved.data.cameras[0].moveClips[0];
  assert.equal(saved.data.objects[0].name,"Agent renamed performer");
  assert.equal(saved.data.cameras[0].name,"Agent camera A");
  assert.equal(saved.data.cameras[0].channels.position.at(-1).time,1);
  const outside=await page.evaluate(async({before,after})=>{const {sampleStageCamera}=await import('/src/canvas/stageDocument.ts');return Array.from({length:100},(_,i)=>{const time=i/200;return {time,before:sampleStageCamera(before,"camera-1",time),after:sampleStageCamera(after,"camera-1",time)};});},{before:original.data,after:saved.data});
  for(const entry of outside)assert.deepEqual(entry.after,entry.before);
  await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
  await dialog.getByRole("button",{name:L.delete,exact:true}).click();await dialog.waitFor({state:"detached"});
  const deleted=doc(await until(s=>!doc(s).data.cameras[0].moveClips?.length));
  assert.deepEqual(deleted.data.cameras[0].channels,saved.data.cameras[0].channels,"delete does not restore replaced curve");
  // Undo deletion, then undo replacement as a single local edit and persist it.
  await page.locator('.cw-stage-console').getByRole("button",{name:L.undo,exact:true}).click();
  await page.locator('.cw-stage-console').getByRole("button",{name:L.undo,exact:true}).click();
  await page.getByRole("button",{name:L.applyEdits,exact:true}).click();
  const restored=doc(await until(s=>JSON.stringify(doc(s).data.cameras[0].channels.position)===JSON.stringify(original.data.cameras[0].channels.position)));
  assert.equal(restored.data.objects[0].name,"Agent renamed performer","undo preserves intervening Agent content");
  assert.equal(restored.data.cameras[0].name,"Agent camera A","undo preserves intervening Agent camera rename");
  const reviewed=await agent("query",{type:"director.cameraMove.preview",objectId:did,cameraId:"camera-1",clip:recipe});
  assert.deepEqual(reviewed.impact.channels,["position"]);assert.deepEqual(reviewed.impact.affectedRange,{start:.5,end:6});
  const accepted=await agent("execute_command",{type:"director.cameraMove.put",payload:{documentId:did,cameraId:"camera-1",clip:recipe,replacementReview:reviewed.replacement.review},expectedVersions:[{objectType:"editor_document",id:did,revision:restored.revision}]});
  assert.equal(accepted.status,"applied",JSON.stringify(accepted));
  const final=doc(await state());
  assert.deepEqual(final.data.cameras[0].channels,saved.data.cameras[0].channels);
  writeFileSync(`${out}/replacement-evidence.json`,JSON.stringify({locale,projectId:pid,original,saved,deleted,restored,reviewed,accepted,final,outside,applyElapsedMs},null,2));
}

async function catalogJourney() {
  const catalog = JSON.parse(readFileSync(new URL('../../src/contracts/cameraMovePresets.json', import.meta.url)));
  await page.getByLabel(L.target, {exact:true}).selectOption('camera-1');
  await page.getByRole('button', {name:L.push, exact:true}).click();
  await dialog.getByRole('button', {name:L.next, exact:true}).click();
  const path = dialog.getByRole('combobox', {name:locale==='zh-CN'?'运动路径':'Movement path',exact:true});
  assert.deepEqual(await path.locator('option').evaluateAll(options=>options.map(o=>o.value)), catalog.map(p=>p.id));
  assert.deepEqual(await path.locator('option').allTextContents(), catalog.map(p=>p.names[locale]));
  for (const preset of catalog) {
    await path.selectOption(preset.id);
    for (const [key, contract] of Object.entries(preset.parameters)) {
      if (contract.type==='number') {
        const labels = {distance:L.distance, angle:locale==='zh-CN'?'视线转角（度）':'Viewing angle (°)', sweep:locale==='zh-CN'?'扫角（度）':'Sweep (°)', height:locale==='zh-CN'?'高度变化（米）':'Height change (m)'};
        const input = dialog.getByLabel(labels[key], {exact:true});
        assert.equal(await input.inputValue(), String(contract.default));
        assert.equal(await input.getAttribute('min'), String(contract.min));
        assert.equal(await input.getAttribute('max'), String(contract.max));
        assert.equal(await dialog.locator(`[data-camera-move-range="${key}"]`).count(), 1);
        const rangeText=await dialog.locator(`[data-camera-move-range="${key}"]`).innerText();
        assert.ok(rangeText.includes(`${contract.min}–${contract.max}`));
        assert.ok(rangeText.includes(contract.unit==='m' ? (locale==='zh-CN'?'米':'m') : (locale==='zh-CN'?'度':'°')));
      } else if (contract.enum) {
        const labels={direction:locale==='zh-CN'?'横移方向':'Lateral direction',tiltDirection:locale==='zh-CN'?'俯仰方向':'Tilt direction',orbitDirection:locale==='zh-CN'?'环绕方向':'Orbit direction',viewingPolicy:locale==='zh-CN'?'视线策略':'Viewing policy'};
        const select=dialog.getByLabel(labels[key], {exact:true});
        assert.equal(await select.inputValue(), contract.default);
        assert.deepEqual(await select.locator('option').evaluateAll(options=>options.map(o=>o.value)), contract.enum);
      }
    }
  }
  await path.selectOption('spiral-rise');
  await dialog.getByLabel(locale==='zh-CN'?'高度变化（米）':'Height change (m)',{exact:true}).fill('2.5');
  await dialog.getByRole('button',{name:L.next,exact:true}).click();
  await dialog.getByRole('button',{name:L.apply,exact:true}).click();
  await dialog.waitFor({state:'detached'});
  const saved=await until(s=>doc(s).data.cameras[0].moveClips?.[0]?.parameters.height===2.5);
  const clip=doc(saved).data.cameras[0].moveClips[0];
  await page.reload(); await open();
  await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  await page.locator(`[data-camera-move-id="${clip.id}"]`).click();
  await dialog.getByRole('button',{name:L.next,exact:true}).click();
  assert.equal(await dialog.getByLabel(locale==='zh-CN'?'高度变化（米）':'Height change (m)',{exact:true}).inputValue(),'2.5');
  assert.equal(await path.inputValue(),'spiral-rise');
  assert.deepEqual(errors,[]);
  await page.screenshot({path:`${out}/catalog-reopened.png`});
  writeFileSync(`${out}/catalog-evidence.json`,JSON.stringify({locale,projectId:pid,clip,catalogCount:catalog.length,errors},null,2));
}
async function geometryJourney() {
  await page.getByRole("button",{name:L.dynamic,exact:true}).click();
  await page.getByLabel(L.target,{exact:true}).selectOption("camera-1");
  await page.getByRole("button", {name:L.push,exact:true}).click();
  const surface = dialog.locator("[data-move-geometry] canvas");
  await surface.waitFor();
  const THREE = await import("three");
  // Fixed initial scene framing of this public fixture: bounds include the
  // captured camera path, subject placements/keys and the captured target.
  const radius = Math.hypot(6.2, 3.5, 7) * .9;
  const director = new THREE.PerspectiveCamera(45, 16/9, .05, 1000);
  director.position.set(1.9+radius, 1.75+radius*.8, 3.5+radius);
  director.lookAt(1.9,1.75,3.5); director.updateMatrixWorld();
  const values = async field => Object.fromEntries(await Promise.all(["x","y","z"].map(async axis => [axis, Number(await dialog.getByLabel(`${field === "position" ? L.position : L.lookAt} ${axis.toUpperCase()}`,{exact:true}).inputValue())])));
  const drag = async (field, {cancel, pixels=25, steps=5} = {}) => {
    await surface.scrollIntoViewIfNeeded();
    const box=await surface.boundingBox(), point=await values(field);
    const project=p=>{const v=new THREE.Vector3(p.x,p.y,p.z).project(director);return {x:box.x+(v.x+1)*box.width/2,y:box.y+(1-v.y)*box.height/2};};
    const origin=project(point), ahead=project({...point,x:point.x+1});
    const delta={x:ahead.x-origin.x,y:ahead.y-origin.y}, length=Math.hypot(delta.x,delta.y);
    const from={x:origin.x+delta.x/length*box.height*.09,y:origin.y+delta.y/length*box.height*.09};
    await page.mouse.move(from.x,from.y); await page.mouse.down();
    await page.mouse.move(from.x+delta.x/length*pixels,from.y+delta.y/length*pixels,{steps});
    if (cancel) {
      assert.notDeepEqual(await values(field),point,"gesture changed draft before cancellation");
      if(cancel === "pointercancel") await surface.dispatchEvent("pointercancel",{pointerId:1});
      else if(cancel === "focus") await dialog.getByRole('button',{name:L.next,exact:true}).focus();
      else await page.evaluate(()=>window.dispatchEvent(new Event("blur")));
    }
    const duringBox=await surface.boundingBox();
    await page.mouse.up();
    const after=await values(field);
    if(cancel) {assert.deepEqual(after,point,`${cancel} restores draft geometry`); return after;}
    assert.deepEqual(duringBox,box,'geometry surface stays fixed during the held gesture');
    assert.ok(after.x > point.x+.1, `real ${field} X handle drag: ${JSON.stringify({point,after,from,box,duringBox})}`);
    assert.ok(Math.abs(after.y-point.y)<1e-8 && Math.abs(after.z-point.z)<1e-8);
    return after;
  };
  if (process.env.DIRECTOR_STAGE_GEOMETRY_ROLLED_INVALID === "1") {
    const before=doc(await state());
    await dialog.getByRole('alert').waitFor();
    const first=await drag('position');
    const second=await drag('position');
    await dialog.getByRole('alert').waitFor({state:'detached'});
    assert.deepEqual(doc(await state()),before,'invalid rolled-source correction stays temporary');
    await page.screenshot({path:`${out}/rolled-source-corrected.png`});
    await dialog.getByRole('button',{name:L.cancel,exact:true}).click();
    assert.deepEqual(doc(await state()),before);
    assert.equal(before.data.cameras[0].pose.roll,Math.PI/6);
    writeFileSync(`${out}/rolled-source-evidence.json`,JSON.stringify({locale,projectId:pid,before,first,second,errors},null,2));
    console.log(JSON.stringify({locale,projectId:pid,status:'passed',scope:'rolled-initial-geometry'}));
    return;
  }
  if (process.env.DIRECTOR_STAGE_GEOMETRY_PERF === "1") {
    const samples=[];
    for (const kind of ["geometry-pointer","geometry-keyboard"]) {
      for(let index=0;index<12;index++) {
        await surface.scrollIntoViewIfNeeded();
        await surface.focus();
        await page.evaluate(({kind,label})=>{
          const input=document.querySelector(`input[aria-label="${label} X"]`);
          const previous=input.value;
          const previews=document.querySelector('.cw-stage-move-previews');
          const old=[...previews.querySelectorAll('img')].map(i=>i.src).join();
          window.__geometryLatency=null;
          const type=kind==='geometry-pointer'?'pointerdown':'keydown';
          const start=event=>{
            if(!event.isTrusted || (type==='keydown' && event.key!=='ArrowRight'))return;
            removeEventListener(type,start,true);
            const began=performance.now(); let feedback;
            const poll=()=>requestAnimationFrame(()=>requestAnimationFrame(()=>{
              const now=performance.now();
              if(input.value!==previous)feedback??=now;
              const images=[...previews.querySelectorAll('img')];
              if(feedback!==undefined && previews.getAttribute('aria-busy')!=='true' && images.length===2 && images.every(i=>i.complete&&i.naturalWidth>0) && images.map(i=>i.src).join()!==old)
                window.__geometryLatency={feedbackMs:feedback-began,readyMs:now-began};
              else poll();
            }));
            poll();
          };
          addEventListener(type,start,true);
        },{kind,label:L.position});
        if(kind==='geometry-pointer') await drag('position',{pixels:10,steps:1});
        else await surface.press('ArrowRight');
        await page.waitForFunction(()=>window.__geometryLatency);
        samples.push({kind,index,...await page.evaluate(()=>window.__geometryLatency)});
      }
    }
    const summary=Object.fromEntries(['geometry-pointer','geometry-keyboard'].map(kind=>{
      const raw=samples.filter(s=>s.kind===kind).slice(2);
      const q=(key,p)=>raw.map(s=>s[key]).sort((a,b)=>a-b)[Math.ceil(raw.length*p)-1];
      return [kind,{raw,feedbackP90:q('feedbackMs',.9),readyMedian:q('readyMs',.5),readyP90:q('readyMs',.9)}];
    }));
    const os=await import('node:os');
    const renderer=await surface.evaluate(canvas=>{
      const gl=canvas.getContext('webgl2'),extension=gl?.getExtension('WEBGL_debug_renderer_info');
      return extension ? gl.getParameter(extension.UNMASKED_RENDERER_WEBGL) : null;
    });
    writeFileSync(`${out}/geometry-performance.json`,JSON.stringify({measuredAt:new Date().toISOString(),projectId:pid,locale,browser:browser.version(),viewport:page.viewportSize(),dpr:await page.evaluate(()=>devicePixelRatio),host:{platform:os.platform(),release:os.release(),cpu:os.cpus()[0].model,logicalCpus:os.cpus().length,load:os.loadavg(),freeMemory:os.freemem()},renderer,samples,summary},null,2));
    for(const result of Object.values(summary)) {
      assert.ok(result.feedbackP90<=100,`geometry feedback P90 ${result.feedbackP90} ms`);
      assert.ok(result.readyMedian<=500,`geometry ready median ${result.readyMedian} ms`);
      assert.ok(result.readyP90<=1000,`geometry ready P90 ${result.readyP90} ms`);
    }
    console.log(JSON.stringify({locale,summary}));
    return;
  }
  console.log('Geometry: cancellations');
  await drag('position',{cancel:'pointercancel'});
  await drag('position',{cancel:'blur'});
  await drag('position',{cancel:'focus'});
  const unchanged = doc(await state());
  const editingContext=()=>page.evaluate(()=>({
    selected:[...document.querySelectorAll('.cw-stage-tree-row button[aria-selected="true"], .cw-stage-camera-tree-row button[aria-selected="true"]')].map(e=>e.textContent),
    director:document.querySelector('.cw-stage-viewreadout')?.textContent,
  }));
  const originalContext=await editingContext();
  const undo=page.locator('.cw-stage-console').getByRole('button',{name:L.undo,exact:true});
  const undoDisabled=await undo.isDisabled();
  const mainTime = await page.getByLabel(L.playhead,{exact:true}).inputValue();
  const initialCameraImage = await dialog.locator('[data-move-view="camera"]').getAttribute('src');
  const cameraAfter = await drag("position");
  const cameraLabel = locale === "zh-CN" ? "移动草稿相机" : "Move draft camera";
  const targetLabel = locale === "zh-CN" ? "移动草稿目标" : "Move draft target";
  await dialog.getByRole("button",{name:targetLabel,exact:true}).click();
  const targetAfter = await drag("target");
  await surface.focus();
  await surface.press("ArrowUp");
  await surface.press("Shift+PageDown");
  const keyboardTarget = await values("target");
  await dialog.getByRole('button',{name:locale==='zh-CN'?'适配场景':'Fit scene',exact:true}).click();
  await surface.waitFor();
  assert.deepEqual(await values('target'),keyboardTarget,'Fit scene changes only the view');
  assert.ok(Math.abs(keyboardTarget.y-targetAfter.y-.1)<1e-8);
  assert.ok(Math.abs(keyboardTarget.z-targetAfter.z+.01)<1e-8);
  await dialog.getByRole("button",{name:L.next,exact:true}).click();
  await dialog.getByRole("button",{name:L.back,exact:true}).click();
  assert.deepEqual(await values("target"), keyboardTarget);
  assert.deepEqual(await values("position"), cameraAfter);
  // Invalid geometry remains correctable through the mounted world-space control.
  for(const axis of ["x","y","z"]) await dialog.getByLabel(`${L.lookAt} ${axis.toUpperCase()}`,{exact:true}).fill(String(cameraAfter[axis]));
  await dialog.getByRole("alert").waitFor();
  await surface.waitFor();
  await surface.focus(); await surface.press("ArrowRight");
  for(const axis of ["x","y","z"]) await dialog.getByLabel(`${L.lookAt} ${axis.toUpperCase()}`,{exact:true}).fill(String(keyboardTarget[axis]));
  await dialog.getByRole("alert").waitFor({state:"detached"});
  await page.waitForFunction(image=>document.querySelector('[data-move-view="camera"]')?.src !== image,initialCameraImage);
  assert.deepEqual(doc(await state()), unchanged, "draft pointer and keyboard edits create no saved state or undo entry");
  assert.equal(await undo.isDisabled(),undoDisabled,'draft creates no local undo entry');
  assert.deepEqual(await editingContext(),originalContext,'draft preserves selection and director view');
  assert.equal(await page.getByLabel(L.playhead,{exact:true}).inputValue(),mainTime);
  await page.screenshot({path:`${out}/geometry-draft.png`});
  await dialog.getByRole("button",{name:L.next,exact:true}).click();
  await dialog.getByRole("button",{name:L.next,exact:true}).click();
  await dialog.getByRole("button",{name:L.play,exact:true}).click();
  await page.waitForFunction(()=>Number(document.querySelector('[data-preview-time]')?.getAttribute('data-preview-time'))>.2);
  await dialog.getByRole("button",{name:L.pause,exact:true}).click();
  assert.equal(await page.getByLabel(L.playhead,{exact:true}).inputValue(),mainTime);
  console.log("Geometry: apply");
  const beforeApply=commandTrace.length;
  let release, reached;
  const holding=new Promise(resolve=>{release=resolve;});
  const received=new Promise(resolve=>{reached=resolve;});
  await page.route('**/commands',async route=>{
    if(route.request().postDataJSON().type!=='creation.batch') return route.continue();
    const response=await route.fetch(); reached(); await holding; await route.fulfill({response});
  });
  await dialog.getByRole("button",{name:L.apply,exact:true}).click();
  await Promise.race([received,page.waitForTimeout(30000).then(()=>{throw new Error('Apply did not reach its project batch: '+JSON.stringify(commandTrace.slice(beforeApply)));})]);
  await page.getByLabel(L.playhead,{exact:true}).focus();
  release();
  await dialog.waitFor({state:"detached"});
  await page.unroute('**/commands');
  assert.equal(await page.getByLabel(L.playhead,{exact:true}).evaluate(element=>element===document.activeElement),true,'Apply preserves newer external focus');
  const saved=doc(await until(s=>doc(s).data.cameras[0].moveClips?.length===1));
  const recipe=saved.data.cameras[0].moveClips[0];
  assert.deepEqual(recipe.startingPose.position,cameraAfter);
  assert.deepEqual(recipe.startingPose.target,keyboardTarget);
  assert.equal(saved.data.cameras[0].id,"camera-1");
  assert.equal(await page.getByLabel(L.playhead,{exact:true}).inputValue(),mainTime);
  assert.deepEqual(await editingContext(),originalContext,'Apply preserves selection and director view');
  const applied=commandTrace.slice(beforeApply).filter(entry=>entry.receipt.status==='applied' && entry.request.type === 'creation.batch');
  assert.equal(applied.length,1,"one Apply receipt for the complete draft");
  console.log("Geometry: saved cancellation exits");
  for (const exit of ["cancel","Escape","close"]) {
    await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
    await dialog.locator('[data-move-geometry] canvas').waitFor();
    await dialog.getByRole('button',{name:cameraLabel,exact:true}).click();
    await surface.focus(); await surface.press('ArrowRight');
    if(exit==='Escape') await surface.press('Escape');
    else await dialog.getByRole('button',{name:exit==='close'?L.close:L.cancel,exact:true}).click();
    await dialog.waitFor({state:'detached'});
    assert.deepEqual(doc(await state()),saved,`${exit} leaves the formal recipe and undo state intact`);
  }
  const health=await call('/api/creation-test-health');
  const disk=JSON.parse(execFileSync(pythonExecutable(),['-c',`
import sys
from pathlib import Path
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector.infrastructure.creation_projects import CreationProjects
store = CreationProjects(LocalProjects(Path(sys.argv[1])))
print(store.snapshot(sys.argv[2]).model_dump_json(by_alias=True))
`,health.root,pid],{encoding:'utf8',env:{...process.env,PYTHONPATH:['packages/core/src','apps/api/src'].join(process.platform==='win32'?';':':')}}));
  assert.deepEqual(doc(disk),saved,'independent process reopens the saved draft recipe');
  console.log("Geometry: reload");
  await page.reload(); await open();
  await page.getByRole('button',{name:L.dynamic,exact:true}).click();
  await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
  await surface.waitFor();
  assert.deepEqual(await values('position'),cameraAfter);
  assert.deepEqual(await values('target'),keyboardTarget);
  await page.screenshot({path:`${out}/geometry-reopened.png`});
  await dialog.getByRole('button',{name:L.cancel,exact:true}).click();
  console.log('Geometry: repeated opens');
  for(let index=0;index<12;index++) {
    await page.locator(`[data-camera-move-id="${recipe.id}"]`).click();
    await surface.waitFor();
    await dialog.getByRole('button',{name:L.cancel,exact:true}).click();
  }
  assert.deepEqual(doc(await state()),saved,'repeated geometry opens keep project state unchanged');
  await page.getByLabel(L.target,{exact:true}).selectOption('camera-1');
  await page.getByRole('button',{name:L.push,exact:true}).click();
  await surface.waitFor();
  await dialog.getByRole('alert').waitFor();
  await surface.focus(); await surface.press('ArrowRight');
  await dialog.getByRole('button',{name:L.cancel,exact:true}).click();
  assert.deepEqual(doc(await state()),saved,'initially invalid overlapping draft stays editable without saving');
  let output;
  if(process.env.DIRECTOR_STAGE_GEOMETRY_OUTPUT === '1') {
    console.log('Geometry: output');
    await page.getByRole('button',{name:locale==='zh-CN'?'合成预演 MP4':'Render preview MP4',exact:true}).click();
    const exporter=page.getByRole('dialog',{name:locale==='zh-CN'?'导出视频':'Export video',exact:true});
    await exporter.getByLabel(locale==='zh-CN'?'机位来源':'Camera source').selectOption('camera-1');
    await exporter.getByLabel(locale==='zh-CN'?'帧率':'Frame rate').selectOption('24');
    await exporter.getByRole('button',{name:locale==='zh-CN'?'导出':'Export',exact:true}).click();
    const download=page.getByRole('button',{name:locale==='zh-CN'?'下载预演 MP4':'Download preview MP4',exact:true});
    await download.waitFor({timeout:180000});
    const pending=page.waitForEvent('download'); await download.click();
    const path=`${out}/draft-geometry.mp4`; await (await pending).saveAs(path);
    const {probeMp4}=await import('./director_stage_fixture.mjs');
    const probe=probeMp4(path); assert.equal(Number(probe.stream.nb_read_frames),144); assert.equal(probe.stream.r_frame_rate,'24/1');
    const rgb=execFileSync('ffmpeg',['-v','error','-i',path,'-vf','scale=320:180','-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','-'],{maxBuffer:32*1024*1024});
    const observations=[];
    for(const frame of [0,12,24,36,47,60,143]) {
      const at=frame/24,pixels=rgb.subarray(frame*320*180*3,(frame+1)*320*180*3);
      let x=0,y=0,count=0;
      for(let i=0;i<pixels.length;i+=3)if(pixels[i]>70 && pixels[i]>pixels[i+1]*1.25 && pixels[i+1]>pixels[i+2]*1.15){x+=(i/3)%320;y+=Math.floor(i/3/320);count++;}
      assert.ok(count>10,`output cube visible at ${at}`);
      const opening=recipe.startingPose;
      const start=new THREE.Vector3(opening.position.x,opening.position.y,opening.position.z);
      const target=new THREE.Vector3(opening.target.x,opening.target.y,opening.target.z);
      const position=start.clone().add(target.clone().sub(start).normalize().multiplyScalar(recipe.parameters.distance*Math.min(1,at/recipe.duration)));
      const camera=new THREE.PerspectiveCamera(opening.fov,16/9,.05,1000);camera.position.copy(position);camera.lookAt(target);camera.updateMatrixWorld();
      // The fixture is a unit cube placed by its ground contact (y=1);
      // its physical center is half a metre above that authored origin.
      const point=new THREE.Vector3(Math.min(at,4),1.5,0).project(camera);
      const expected={x:(point.x+1)*160,y:(1-point.y)*90},actual={x:x/count,y:y/count};
      const error=Math.hypot(expected.x-actual.x,expected.y-actual.y);
      observations.push({frame,at,expected,actual,count,error});
      writeFileSync(`${out}/geometry-output-landmarks.json`,JSON.stringify(observations,null,2));
      assert.ok(error<5,`draft output landmark displacement ${error}`);
    }
    execFileSync('ffmpeg',['-y','-v','error','-i',path,'-frames:v','1',`${out}/draft-output-first.png`]);
    output={path,probe,observations};
  }
  writeFileSync(`${out}/geometry-evidence.json`,JSON.stringify({locale,projectId:pid,recipe,unchanged,saved,disk,commandTrace,output,errors},null,2));
  console.log(JSON.stringify({locale,projectId:pid,status:'passed',scope:'geometry'}));
}
try {
  await page.goto(`${base}/ai-tool/ai-canvas/${pid}?creation=unified`);
  if(process.env.DIRECTOR_STAGE_REFRESH_ONLY !== "1") await open();
  if(process.env.DIRECTOR_STAGE_ORIENTATION_ONLY === "1") {
    await orientationJourney();assert.deepEqual(errors,[]);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,status:"passed",scope:"orientation",errors},null,2));console.log(JSON.stringify({locale,projectId:pid,status:"passed",scope:"orientation"}));
  } else if(process.env.DIRECTOR_STAGE_GEOMETRY_ONLY === "1") {
    await geometryJourney();
    assert.deepEqual(errors, []);
  } else if(process.env.DIRECTOR_STAGE_CATALOG_ONLY === "1") {
    await catalogJourney();
    console.log(JSON.stringify({locale,projectId:pid,scope:"catalog",status:"passed"}));
  } else if(process.env.DIRECTOR_STAGE_LIFECYCLE_ONLY === "1") {
    await lifecycleJourney();assert.deepEqual(errors,[]);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,status:"passed",scope:"storyboard-lifecycle",errors},null,2));console.log(JSON.stringify({locale,projectId:pid,status:"passed",scope:"storyboard-lifecycle"}));
  } else if(process.env.DIRECTOR_STAGE_CONVERSION_ONLY === "1" || process.env.DIRECTOR_STAGE_RECOVERY_ONLY === "1" || process.env.DIRECTOR_STAGE_RESPONSE_RECOVERY_ONLY === "1") {
    await conversionJourney();assert.deepEqual(errors,[]);
    const scope=process.env.DIRECTOR_STAGE_RECOVERY_ONLY==="1"?"recovery-draft":process.env.DIRECTOR_STAGE_RESPONSE_RECOVERY_ONLY==="1"?"recovery-response":process.env.DIRECTOR_STAGE_CONVERSION_UI_ONLY==="1"?"conversion-ui":"conversion";
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,status:"passed",scope,errors},null,2));console.log(JSON.stringify({locale,projectId:pid,status:"passed",scope}));
  } else if(process.env.DIRECTOR_STAGE_SEAMS_ONLY === "1") {
    await seamJourney();assert.deepEqual(errors,[]);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,status:'passed',scope:'seams',errors},null,2));console.log(JSON.stringify({locale,projectId:pid,status:'passed',scope:'seams'}));
  } else if(process.env.DIRECTOR_STAGE_REPLACEMENT_ONLY === "1") {
    await replacementJourney();assert.deepEqual(errors,[]);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,status:"passed",scope:"replacement",errors},null,2));
    console.log(JSON.stringify({locale,projectId:pid,status:"passed",scope:"replacement"}));
  } else if(process.env.DIRECTOR_STAGE_REFRESH_ONLY === "1") {
    await refreshJourney();
  } else if(process.env.DIRECTOR_STAGE_DOLLY_ONLY === "1") {
    await dollyJourney();assert.deepEqual(errors,[]);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,status:"passed",scope:"dolly-zoom",errors},null,2));console.log(JSON.stringify({locale,projectId:pid,status:"passed",scope:"dolly-zoom"}));
  } else if(process.env.DIRECTOR_STAGE_ROLL_ONLY === "1") {
    await rollJourney();assert.deepEqual(errors,[]);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,status:"passed",scope:"roll",errors},null,2));
    console.log(JSON.stringify({locale,projectId:pid,status:"passed",scope:"roll"}));
  } else if(process.env.DIRECTOR_STAGE_ANGULAR_ONLY === "1") {
    await angularJourney();assert.deepEqual(errors,[]);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,errors,status:"passed",scope:"angular"},null,2));
    console.log(JSON.stringify({locale,projectId:pid,output:out,status:"passed",scope:"angular"}));
  } else if (process.env.DIRECTOR_STAGE_ORBITS_ONLY === "1" || process.env.DIRECTOR_STAGE_SPIRAL_ONLY === "1") {
    await orbitJourney(process.env.DIRECTOR_STAGE_SPIRAL_ONLY === "1");
    assert.deepEqual(errors, []);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,errors,status:"passed",scope:"orbits"},null,2));
    console.log(JSON.stringify({locale,projectId:pid,output:out,status:"passed",scope:"orbits"}));
  } else if (process.env.DIRECTOR_STAGE_TRANSLATIONS_ONLY === "1") {
    await translationJourney();
    assert.deepEqual(errors, []);
    writeFileSync(`${out}/evidence.json`,JSON.stringify({locale,projectId:pid,errors,status:"passed",scope:"translations"},null,2));
    console.log(JSON.stringify({locale,projectId:pid,output:out,status:"passed",scope:"translations"}));
  } else {
  await page.getByRole("button", { name: L.push, exact: true }).waitFor();
  assert.ok(
    await page.getByRole("button", { name: L.push, exact: true }).isDisabled(),
    "no camera is guessed from preview source",
  );
  await page.getByLabel(L.target, { exact: true }).selectOption("camera-1");
  await page.getByRole("button", { name: L.dynamic, exact: true }).click();
  const playhead = page.getByRole("slider", { name: L.playhead, exact: true });
  await playhead.fill("1");
  const mainAt = await playhead.inputValue();
  const undo = page
    .locator(".cw-stage-console")
    .getByRole("button", { name: L.undo, exact: true });
  const undoBefore = await undo.isDisabled();
  const viewBefore = await page.locator(".cw-stage-viewinfo").innerText();
  const selectionBefore = await page
    .locator('.cw-stage-tree-row button[aria-selected="true"]')
    .allTextContents();
  const sourceBefore = await page
    .getByLabel(L.preview, { exact: true })
    .first()
    .inputValue();
  const assertContext = async () => {
    assert.equal(await playhead.inputValue(), mainAt);
    assert.equal(
      await page.locator(".cw-stage-viewinfo").innerText(),
      viewBefore,
    );
    assert.deepEqual(
      await page
        .locator('.cw-stage-tree-row button[aria-selected="true"]')
        .allTextContents(),
      selectionBefore,
    );
    assert.equal(
      await page.getByLabel(L.preview, { exact: true }).first().inputValue(),
      sourceBefore,
    );
  };
  const before = await state();
  await page.getByRole("button", { name: L.push, exact: true }).click();
  await dialog.waitFor();
  await dialog.focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("w");
  await page.keyboard.press("Shift+Tab");
  assert.ok(
    await dialog
      .getByRole("button", { name: L.next, exact: true })
      .evaluate((button) => button === document.activeElement),
    "reverse Tab stays in dialog",
  );
  await page.keyboard.press("Tab");
  assert.ok(
    await dialog
      .getByRole("button", { name: L.close, exact: true })
      .evaluate((button) => button === document.activeElement),
    "Tab wraps to first dialog action",
  );
  await dialog
    .getByRole("button", { name: L.composition, exact: true })
    .waitFor();
  assert.equal(
    await dialog.getByLabel(`${L.position} X`, { exact: true }).inputValue(),
    "5",
  );
  assert.equal(
    await dialog.getByLabel(L.fov, { exact: true }).inputValue(),
    "45",
  );
  await dialog.getByLabel(`${L.position} X`, { exact: true }).fill("6");
  await dialog.getByLabel(L.fov, { exact: true }).fill("60");
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByLabel(L.distance, { exact: true }).fill("2");
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByLabel(L.start, { exact: true }).fill("2");
  await dialog.getByRole("button", { name: L.back, exact: true }).click();
  assert.equal(
    await dialog.getByLabel(L.distance, { exact: true }).inputValue(),
    "2",
  );
  await dialog.getByRole("button", { name: L.back, exact: true }).click();
  assert.equal(
    await dialog.getByLabel(`${L.position} X`, { exact: true }).inputValue(),
    "6",
  );
  assert.equal(
    await dialog.getByLabel(L.fov, { exact: true }).inputValue(),
    "60",
  );
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.resample, exact: true }).click();
  const review = dialog.getByRole("region", { name: L.review, exact: true });
  assert.match(await review.textContent(), /6.00/);
  assert.match(await review.textContent(), /60.00/);
  assert.match(await review.textContent(), /45.00/);
  await review.getByRole("button", { name: L.replace, exact: true }).click();
  await dialog
    .getByRole("button", { name: L.composition, exact: true })
    .click();
  assert.equal(
    await dialog.getByLabel(`${L.position} X`, { exact: true }).inputValue(),
    "5",
  );
  assert.equal(
    await dialog.getByLabel(L.fov, { exact: true }).inputValue(),
    "45",
  );
  await dialog.getByLabel(L.pick, { exact: true }).selectOption("box");
  assert.equal(
    await dialog.getByLabel(`${L.lookAt} X`, { exact: true }).inputValue(),
    "2",
  );
  await dialog.getByLabel(L.time, { exact: true }).fill("3");
  assert.equal(
    await dialog.getByLabel(`${L.lookAt} X`, { exact: true }).inputValue(),
    "2",
    "object pick is a captured world point, not a live follow link",
  );
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelector(
        '.cw-stage-move-editor img[data-move-view="camera"]',
      )?.naturalWidth > 0,
  );
  const first = await dialog
    .locator('img[data-move-view="camera"]')
    .getAttribute("src");
  await dialog.getByLabel(L.time, { exact: true }).fill("4");
  await page.waitForFunction(
    (value) =>
      document
        .querySelector('.cw-stage-move-editor img[data-move-view="camera"]')
        ?.getAttribute("src") !== value,
    first,
  );
  for (const view of ["scene", "camera"]) {
    assert.ok(
      await dialog
        .locator(`img[data-move-view="${view}"]`)
        .evaluate((image) => image.naturalWidth > 0),
    );
  }
  const aspect = await dialog
    .locator('img[data-move-view="camera"]')
    .evaluate((image) => image.naturalWidth / image.naturalHeight);
  assert.ok(
    Math.abs(aspect - 4 / 3) < 0.01,
    "target camera output aspect is used",
  );
  await dialog.getByLabel(L.time, { exact: true }).fill("2");
  const priorAt = Number(await dialog.locator("output").textContent());
  await dialog.getByRole("button", { name: L.play, exact: true }).focus();
  await page.keyboard.press("Space");
  await page.waitForFunction(
    (time) =>
      Number(
        document.querySelector(".cw-stage-move-editor output")?.textContent,
      ) >
      time + 0.1,
    priorAt,
  );
  await dialog.getByRole("button", { name: L.pause, exact: true }).click();
  assert.equal(
    await playhead.inputValue(),
    mainAt,
    "preview clock never moves main playhead",
  );
  assert.deepEqual(
    doc(await state()),
    doc(before),
    "parameter scrubbing does not persist",
  );
  await dialog.getByRole("button", { name: L.cancel, exact: true }).click();
  assert.deepEqual(doc(await state()), doc(before));
  await assertContext();
  assert.equal(
    await undo.isDisabled(),
    undoBefore,
    "cancel creates no local undo entry",
  );
  assert.equal(await playhead.inputValue(), mainAt);
  assert.ok(
    await page
      .getByRole("button", { name: L.push, exact: true })
      .evaluate((button) => button === document.activeElement),
  );
  // Escape and explicit close have the same no-write contract.
  for (const close of ["escape", "close"]) {
    await page.getByRole("button", { name: L.push, exact: true }).click();
    await dialog.getByLabel(`${L.position} X`, { exact: true }).fill("8");
    if (close === "escape") await page.keyboard.press("Escape");
    else
      await dialog.getByRole("button", { name: L.close, exact: true }).click();
    await dialog.waitFor({ state: "detached" });
    assert.deepEqual(doc(await state()), doc(before));
    assert.equal(await undo.isDisabled(), undoBefore);
    await assertContext();
  }
  // Initialization samples the destination lens at the intended absolute time,
  // and does not offer a control that would overwrite existing lens animation.
  await page.getByLabel(L.target, { exact: true }).selectOption("camera-2");
  await page.getByRole("button", { name: L.push, exact: true }).click();
  assert.equal(
    await dialog.getByLabel(L.fov, { exact: true }).inputValue(),
    "50",
  );
  assert.ok(await dialog.getByLabel(L.fov, { exact: true }).isDisabled());
  await dialog.getByRole("button", { name: L.cancel, exact: true }).click();
  await page.getByLabel(L.target, { exact: true }).selectOption("camera-1");
  // Changing Director preview source cannot redirect the explicit destination.
  await page
    .getByLabel(L.preview, { exact: true })
    .first()
    .selectOption("camera:camera-2")
    .catch(async () => {
      const select = page.getByLabel(L.preview, { exact: true }).first();
      const value = await select
        .locator("option")
        .filter({ hasText: "B" })
        .getAttribute("value");
      await select.selectOption(value);
    });
  await page.getByRole("button", { name: L.push, exact: true }).click();
  await dialog.getByLabel(`${L.position} Z`, { exact: true }).fill("8");
  await dialog.getByLabel(L.fov, { exact: true }).fill("55");
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByLabel(L.distance, { exact: true }).fill("2");
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  // Beyond the movement endpoint the camera is stationary. Changes in BOTH
  // images here are actual scene/character animation, not camera movement.
  await dialog.getByLabel(L.time, { exact: true }).fill("3.25");
  const heldImages = await dialog
    .locator("img")
    .evaluateAll((images) => images.map((image) => image.src));
  await dialog.getByLabel(L.time, { exact: true }).fill("3.75");
  await page.waitForFunction(
    (previous) =>
      [...document.querySelectorAll(".cw-stage-move-editor img")].every(
        (image, index) => image.src !== previous[index],
      ),
    heldImages,
  );
  const laterImages = await dialog
    .locator("img")
    .evaluateAll((images) => images.map((image) => image.src));
  await dialog.getByLabel(L.time, { exact: true }).fill("3.25");
  await page.waitForFunction(
    (previous) =>
      [...document.querySelectorAll(".cw-stage-move-editor img")].every(
        (image, index) => image.src === previous[index],
      ),
    heldImages,
  );
  assert.notDeepEqual(heldImages, laterImages);
  assert.equal(await playhead.inputValue(), mainAt);
  await page.screenshot({ path: `${out}/preview.png` });
  for (const view of ["scene", "camera"]) {
    const source = await dialog
      .locator(`img[data-move-view="${view}"]`)
      .getAttribute("src");
    writeFileSync(
      `${out}/${view}.png`,
      Buffer.from(source.split(",")[1], "base64"),
    );
  }
  let releaseApply;
  let reachedApply;
  const applyGate = new Promise((resolve) => {
    releaseApply = resolve;
  });
  const applyReached = new Promise((resolve) => {
    reachedApply = resolve;
  });
  let heldApply = false;
  await page.route("**/commands", async (route) => {
    const body = route.request().postDataJSON();
    if (!heldApply && JSON.stringify(body).includes("director.apply")) {
      heldApply = true;
      reachedApply();
      await applyGate;
    }
    await route.continue();
  });
  await dialog.getByRole("button", { name: L.apply, exact: true }).click();
  let applyTimeout;
  await Promise.race([
    applyReached,
    new Promise((_, reject) => {
      applyTimeout = setTimeout(
        () => reject(new Error("Apply request was not observed")),
        20000,
      );
    }),
  ]);
  clearTimeout(applyTimeout);
  const newerFocus = page.getByLabel(L.preview, { exact: true }).first();
  await newerFocus.focus();
  releaseApply();
  await dialog.waitFor({ state: "detached" });
  await page.unroute("**/commands");
  assert.ok(
    await newerFocus.evaluate((control) => control === document.activeElement),
    "completion respects newer focus",
  );
  let saved = doc(
    await until((s) => doc(s).data.cameras[0].moveClips?.length === 1),
  );
  const clip = saved.data.cameras[0].moveClips[0];
  assert.equal(saved.data.cameras[1].moveClips?.length ?? 0, 0);
  assert.equal(saved.data.cameras.length, 2);
  assert.equal(saved.data.shots.length, 0);
  assert.equal(clip.parameters.distance, 2);
  assert.equal(clip.startingPose.position.z, 8);
  assert.equal(clip.startingPose.fov, 55);
  assert.equal(saved.data.cameras[0].pose.position.z, 8);
  assert.equal(saved.data.cameras[0].pose.fov, 55);
  assert.equal(
    saved.revision,
    doc(before).revision + 1,
    "one Apply is one logical document mutation",
  );
  await page.getByRole("button", { name: L.dynamic, exact: true }).click();
  const interval = page.locator(`[data-camera-move-id="${clip.id}"]`);
  await interval.waitFor();
  await interval.click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByLabel(L.distance, { exact: true }).fill("3");
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.apply, exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  saved = doc(
    await until(
      (s) => doc(s).data.cameras[0].moveClips?.[0]?.parameters.distance === 3,
    ),
  );
  assert.equal(saved.data.cameras[0].moveClips[0].id, clip.id);
  // Timing gestures operate on temporary interval presentation, then save once.
  const timingBase = structuredClone(saved);
  const baselineClip = timingBase.data.cameras[0].moveClips[0];
  const lane = interval.locator("..");
  const laneBox = await lane.boundingBox();
  const timingEvidence = [];
  const getClip = (s) => doc(s).data.cameras[0].moveClips?.[0];
  const endpointBefore = await sample(
    timingBase,
    baselineClip.start + baselineClip.duration,
  );
  async function drag(edge, delta, cancelKind, outside = false) {
    const storedBeforeDrag = await state();
    const box = await interval.boundingBox();
    const x =
      edge === "left"
        ? box.x + 3
        : edge === "right"
          ? box.x + box.width - 3
          : box.x + box.width / 2;
    const y = box.y + box.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + (delta * laneBox.width) / 6, y, { steps: 8 });
    assert.deepEqual(await state(), storedBeforeDrag, "pointer updates do not write");
    if (cancelKind === "Escape") await page.keyboard.press("Escape");
    if (cancelKind === "pointercancel")
      await lane.dispatchEvent("pointercancel", {
        pointerId: 1,
        isPrimary: true,
      });
    if (cancelKind === "blur")
      await page.evaluate(() => window.dispatchEvent(new Event("blur")));
    if (cancelKind)
      await page.mouse.move(
        outside ? 15 : laneBox.x + laneBox.width - 10,
        outside ? 15 : y,
      );
    await page.mouse.up();
  }
  for (const [edge, delta, expectedStart, expectedDuration] of [
    ["move", 0.5, 1.5, 2],
    ["left", -0.5, 1, 2.5],
    ["right", 0.5, 1, 3],
  ]) {
    const beforeTiming = doc(await state());
    await drag(edge, delta);
    saved = doc(
      await until((s) => doc(s).revision === beforeTiming.revision + 1),
    );
    const actual = getClip({ editorDocuments: [saved] });
    assert.ok(
      Math.abs(actual.start - expectedStart) < 0.034,
      JSON.stringify(actual),
    );
    assert.ok(
      Math.abs(actual.duration - expectedDuration) < 0.034,
      JSON.stringify(actual),
    );
    assert.deepEqual(
      await sample(saved, actual.start + actual.duration),
      endpointBefore,
    );
    assert.deepEqual(saved.data.shots, timingBase.data.shots);
    assert.equal(await playhead.inputValue(), mainAt);
    timingEvidence.push({ edge, clip: actual, revision: saved.revision });
  }
  // One undo restores exactly the previous interval, and creates no extra recipe.
  await undo.click();
  const prior = timingEvidence[1].clip;
  const undoLabel = await interval.getAttribute("aria-label");
  assert.ok(undoLabel.includes(prior.start.toFixed(3)) && undoLabel.includes((prior.start + prior.duration).toFixed(3)), undoLabel);
  const redo = page.locator('.cw-stage-console').getByRole('button', {name: locale === 'zh-CN' ? '重做' : 'Redo', exact: true});
  await redo.click();
  const redone = timingEvidence[2].clip;
  const redoLabel = await interval.getAttribute("aria-label");
  assert.ok(redoLabel.includes(redone.start.toFixed(3)) && redoLabel.includes((redone.start + redone.duration).toFixed(3)), redoLabel);
  await undo.click();
  await page.getByRole("button", {name: L.applyEdits, exact: true}).click();
  await until((s) => getClip(s)?.start === prior.start && getClip(s)?.duration === prior.duration);
  assert.deepEqual(getClip(await state()), prior);
  await open();
  await page.getByRole("button", {name: L.dynamic, exact: true}).click();
  await playhead.fill(mainAt);
  // Both endpoints have precise numeric alternatives using the same arithmetic.
  await interval.click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  const leftName =
    locale === "zh-CN"
      ? "伸缩开始，固定结束（秒）"
      : "Stretch start, keep end (s)";
  const rightName =
    locale === "zh-CN"
      ? "伸缩结束，固定开始（秒）"
      : "Stretch end, keep start (s)";
  await dialog.getByLabel(locale === "zh-CN" ? "按当前帧率吸附时间" : "Snap timing to current FPS", {exact: true}).uncheck();
  await dialog.getByLabel(leftName, { exact: true }).fill("0.517");
  await dialog.getByLabel(rightName, { exact: true }).fill("4.5");
  await page.screenshot({ path: `${out}/timing.png` });
  await dialog.getByRole("button", { name: L.apply, exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  saved = doc(
    await until((s) => getClip(s)?.start === 0.517 && getClip(s)?.duration === 3.983),
  );
  assert.deepEqual(await sample(saved, 4.5), endpointBefore);
  const noWrite = await state();
  // Travel away and back is a no-op, including an off-frame stored endpoint.
  const noOpBox = await interval.boundingBox();
  await page.mouse.move(noOpBox.x + noOpBox.width / 2, noOpBox.y + 8);
  await page.mouse.down();
  await page.mouse.move(noOpBox.x + noOpBox.width / 2 + 20, noOpBox.y + 8);
  await page.mouse.move(noOpBox.x + noOpBox.width / 2, noOpBox.y + 8);
  await page.mouse.up();
  for (const kind of ["Escape", "pointercancel", "blur"]) {
    for (const outside of [false, true]) {
      await drag(kind === "Escape" ? "left" : kind === "pointercancel" ? "right" : "move", 0.2, kind, outside);
      assert.equal(
        await playhead.inputValue(),
        mainAt,
        `${kind} release outside=${outside}`,
      );
      assert.deepEqual(await state(), noWrite);
      assert.equal(await dialog.count(), 0);
    }
  }
  assert.deepEqual(await state(), noWrite);
  writeFileSync(
    `${out}/timing-evidence.json`,
    JSON.stringify(
      { timingEvidence, savedRecipe: getClip(noWrite), endpointBefore },
      null,
      2,
    ),
  );
  await page.reload();
  await open();
  await page.getByRole("button", { name: L.dynamic, exact: true }).click();
  await page.locator(`[data-camera-move-id="${clip.id}"]`).click();
  await dialog.getByRole("button", { name: L.next, exact: true }).click();
  await dialog.getByLabel(L.distance, { exact: true }).waitFor();
  assert.equal(
    await dialog.getByLabel(L.distance, { exact: true }).inputValue(),
    "3",
  );
  await dialog.getByRole("button", { name: L.delete, exact: true }).click();
  await dialog.waitFor({ state: "detached" });
  await until((s) => !doc(s).data.cameras[0].moveClips?.length);
  await translationJourney();
  await orbitJourney();
  await orbitJourney(true);
  await angularJourney();
  assert.deepEqual(errors, []);
  writeFileSync(
    `${out}/evidence.json`,
    JSON.stringify(
      {
        locale,
        projectId: pid,
        clipId: clip.id,
        savedRecipe: saved.data.cameras[0].moveClips[0],
        errors,
      },
      null,
      2,
    ),
  );
  console.log(
    JSON.stringify({
      locale,
      projectId: pid,
      clipId: clip.id,
      output: out,
      status: "passed",
    }),
  );
  }
} catch (error) {
  writeFileSync(`${out}/failure-commands.json`,JSON.stringify(commandTrace,null,2));
  writeFileSync(`${out}/failure-timing.json`,JSON.stringify((await page.evaluate(()=>window.__angularAutosave?.details()).catch(error=>({diagnosticError:String(error)})))??null,null,2));
  writeFileSync(`${out}/failure.txt`, `${error.stack ?? error}\n${await page.locator("body").innerText().catch(() => "Page unavailable")}`);
  await page.screenshot({ path: `${out}/failure.png` }).catch(() => {});
  throw error;
} finally {
  await page.evaluate(()=>window.__angularAutosave?.restore()).catch(()=>{});
  await browser.close().catch(() => {});
}
