import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {build} from 'vite';

const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/motion/renderer.ts'),formats:['es']}}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(item=>item.type==='chunk');
const {createMotionEvaluator,transformPoint,motionProbeFrames,motionReviewFrames,motionStructureKey,motionLayerOrder}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const fixtures=JSON.parse(readFileSync(new URL('../../../packages/contracts/examples/motion.example.json',import.meta.url),'utf8'));
const program=fixtures.valid.find(entry=>entry.schema==='CompiledProgram').value;
const ticks=program.scene.ticksPerSecond/30;

test('edit projections reuse compiled animation while matching a freshly built evaluator',()=>{
  const original=structuredClone(program),reused=createMotionEvaluator(original),key=motionStructureKey(original);
  try{
    for(let step=0;step<12;step++){
      const projected=structuredClone(original),layer=projected.scene.layers[0];
      layer.pose.x+=step*3;layer.pose.rotation+=step;layer.pose.scale*=1+step/20;
      layer.start+=step*ticks;layer.sourceOut-=step*ticks;
      assert.equal(motionStructureKey(projected),key);
      reused.updateScene(projected.scene);
      const fresh=createMotionEvaluator(projected);
      try{for(const frame of [0,60,90,179,90,0])assert.deepEqual(reused.at(frame),fresh.at(frame))}
      finally{fresh.dispose()}
    }
    const changed=structuredClone(original.scene);changed.layers[0].width++;
    assert.throws(()=>reused.updateScene(changed),error=>error.code==='MOTION_STRUCTURE_CHANGED');
    assert.deepEqual(original,program);
  }finally{reused.dispose()}
  assert.throws(()=>reused.updateScene(original.scene),error=>error.code==='MOTION_DISPOSED');
});

test('layer-local animation and half-open boundaries reproduce after arbitrary seeks',()=>{
  const evaluator=createMotionEvaluator(program);
  try{
    assert.equal(evaluator.at(59)[0].active,false);
    const before=evaluator.at(0);
    assert.equal(evaluator.at(60)[0].opacity,0);
    assert.equal(evaluator.at(75)[0].opacity,.5);
    const middle=evaluator.at(75);
    assert.equal(evaluator.at(179)[0].active,true);
    assert.equal(evaluator.at(180)[0].active,false);
    evaluator.at(120);assert.deepEqual(evaluator.at(75),middle);
    assert.deepEqual(evaluator.at(0),before);
    assert.equal(evaluator.at(60)[0].opacity,0);
    assert.throws(()=>evaluator.at(240),error=>error.code==='MOTION_FRAME_RANGE');
    assert.throws(()=>evaluator.at(1.5),error=>error.code==='MOTION_FRAME_RANGE');
  }finally{evaluator.dispose()}
  assert.throws(()=>evaluator.at(75),error=>error.code==='MOTION_DISPOSED');
});

test('group cropping maps parent local time and composes rotation and scaling',()=>{
  const p=structuredClone(program),card=p.scene.layers[0];
  const group={...structuredClone(card),id:'group',label:'组',parentId:null,width:200,height:100,
    start:30*ticks,sourceIn:60*ticks,sourceOut:180*ticks,sourceDuration:240*ticks,
    pose:{x:100,y:50,scale:2,rotation:90}};
  card.parentId='group';card.pose={x:0,y:0,scale:1,rotation:0};
  p.scene.layers=[card,group]; // Parent need not precede its children in draw order.
  const evaluator=createMotionEvaluator(p);
  try{
    const at=evaluator.at(45);assert.equal(at[0].localTicks,15*ticks);assert.equal(at[0].opacity,.5);
    const centre=transformPoint(at[1].matrix,100,50);
    assert.ok(Math.abs(centre[0]-300)<1e-9&&Math.abs(centre[1]-150)<1e-9);
    const corner=transformPoint(at[0].matrix,0,0);
    assert.ok(Math.abs(corner[0]-400)<1e-9&&Math.abs(corner[1]+50)<1e-9);
    assert.equal(evaluator.at(29)[0].active,false);
    assert.equal(evaluator.at(150)[0].active,false);
    const saved=evaluator.at(45);evaluator.at(149);assert.deepEqual(evaluator.at(45),saved);
  }finally{evaluator.dispose()}
});

test('representative frame budget retains first and final valid frames',()=>{
  const frames=motionProbeFrames(program);
  for(const boundary of [0,59,60,89,90,179,180,239])assert.ok(frames.includes(boundary));
  const bounded=motionProbeFrames(program,3);
  assert.equal(bounded.length,3);assert.equal(bounded[0],0);assert.equal(bounded.at(-1),239);
});

test('same property supports ordered segments, gaps and explicit boundary jumps independent of seek history',()=>{
  const p=structuredClone(program);
  p.calls=p.calls.filter(call=>call.op!=='tween');
  // Deliberately give source calls out of chronological order.
  p.calls.push({op:'tween',args:['card','opacity',.8,.2,60,90,'linear']},
    {op:'tween',args:['card','opacity',0,1,0,30,'linear']});
  const evaluator=createMotionEvaluator(p);
  try{
    const expected=new Map([[0,0],[15,.5],[30,1],[45,1],[60,.8],[75,.5],[90,.2]]);
    for(const [local,value] of expected){
      evaluator.at(239);const at=evaluator.at(local+60);
      assert.ok(Math.abs(at[0].opacity-value)<1e-9,`${local}: ${at[0].opacity}`);
      evaluator.at(0);assert.deepEqual(evaluator.at(local+60),at);
    }
  }finally{evaluator.dispose()}
});


test('dense animation boundaries retain all seven visual review anchors within the probe budget',()=>{
  const p=structuredClone(program);p.calls=p.calls.filter(c=>c.op!=='tween');
  for(let i=0;i<240;i+=4)p.calls.push({op:'tween',args:['card','opacity',0,1,i,i+1,'linear']});
  const frames=motionProbeFrames(p),anchors=motionReviewFrames(240);
  assert.equal(anchors.length,7);assert.ok(frames.length<=24);
  for(const frame of anchors)assert.ok(frames.includes(frame),String(frame));
});

test('temporary focus raises a complete subtree in its original draw order and is absent by default',()=>{
  const base=program.scene.layers[0],make=(id,parentId=null)=>({...structuredClone(base),id,parentId});
  const layers=[make('child','group'),make('other'),make('group'),make('nested','child'),make('cover')],before=structuredClone(layers);
  assert.deepEqual(motionLayerOrder(layers,'group').map(l=>l.id),['other','cover','child','group','nested']);
  assert.deepEqual(motionLayerOrder(layers,'child').map(l=>l.id),['other','group','cover','child','nested']);
  assert.equal(motionLayerOrder(layers),layers);assert.equal(motionLayerOrder(layers,'missing'),layers);assert.deepEqual(layers,before);
});
