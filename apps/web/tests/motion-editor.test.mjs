import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {build} from 'vite';
const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/motionEditorModel.ts'),formats:['es']}}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(item=>item.type==='chunk');
const model=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const fixture=JSON.parse(readFileSync(new URL('../../../packages/contracts/examples/motion.example.json',import.meta.url),'utf8'));
const bundle=fixture.valid.find(row=>row.schema==='Bundle').value,program=fixture.valid.find(row=>row.schema==='CompiledProgram').value;
const {FRAME,TICKS,timeOperation,projectMotion,translatePose,evaluateFrame,layerCorners,hitLayer,motionRows,projectProgram,validateMotionOperation}=model;

test('motion interval movement and both trims retain timeline source semantics',()=>{
  const original=structuredClone(bundle),l=original.scene.layers[0];
  assert.equal(l.start,2*TICKS);assert.equal(l.sourceOut-l.sourceIn,4*TICKS);
  let op=timeOperation(original,l.id,'move',TICKS),next=projectMotion(original,op).scene.layers[0];
  assert.equal(next.start,3*TICKS);assert.equal(next.sourceIn,0);assert.equal(next.sourceOut,4*TICKS);
  op=timeOperation(original,l.id,'left',TICKS);next=projectMotion(original,op).scene.layers[0];
  assert.equal(next.start,3*TICKS);assert.equal(next.sourceIn,TICKS);assert.equal(next.sourceOut,4*TICKS);
  op=timeOperation(original,l.id,'right',-TICKS);next=projectMotion(original,op).scene.layers[0];
  assert.equal(next.start,2*TICKS);assert.equal(next.sourceIn,0);assert.equal(next.sourceOut,3*TICKS);
  for(const side of ['left','right']){const value=projectMotion(original,timeOperation(original,l.id,side,side==='left'?99*TICKS:-99*TICKS)).scene.layers[0];assert.equal(value.sourceOut-value.sourceIn,FRAME)}
  assert.deepEqual(original,bundle);assert.throws(()=>validateMotionOperation(original,{key:'trim',layerId:l.id,start:0,sourceIn:0,sourceOut:99*TICKS}));
});

test('translation in an animated rotated group preserves existing animation and source code',()=>{
  const p=structuredClone(program),layer=p.scene.layers[0],group={...structuredClone(layer),id:'group',label:'组',parentId:null,start:0,sourceIn:0,sourceOut:8*TICKS,sourceDuration:8*TICKS,pose:{x:300,y:100,scale:2,rotation:90}};
  layer.parentId='group';p.scene.layers.unshift(group);
  p.calls.push({op:'tween',args:[layer.id,'offsetX',0,100,0,120,'linear']});
  const before=evaluateFrame(p,90).find(row=>row.layer.id===layer.id),pose=translatePose(p,90,layer.id,40,20);
  const next=projectProgram(p,{key:'transform',layerId:layer.id,pose}),after=evaluateFrame(next,90).find(row=>row.layer.id===layer.id);
  assert.ok(Math.abs(after.matrix[4]-before.matrix[4]-40)<1e-7);assert.ok(Math.abs(after.matrix[5]-before.matrix[5]-20)<1e-7);
  assert.deepEqual(next.calls,p.calls);assert.ok(Math.abs(pose.x-layer.pose.x-10)<1e-7);assert.ok(Math.abs(pose.y-layer.pose.y+20)<1e-7);
  const point=layerCorners(after.matrix,after.layer).reduce((sum,p)=>[sum[0]+p[0]/4,sum[1]+p[1]/4],[0,0]);
  assert.equal(hitLayer(next,90,...point),layer.id);
});

test('nested group rows clip visible intervals but keep hidden layers selectable',()=>{
  const b=structuredClone(bundle),child=b.scene.layers[0],group={...structuredClone(child),id:'group',label:'组',start:3*TICKS,sourceIn:2*TICKS,sourceOut:4*TICKS,sourceDuration:8*TICKS,parentId:null};
  child.parentId='group';b.scene.layers.unshift(group);
  const rows=motionRows(b);assert.equal(rows[0].layer.id,'group');assert.equal(rows[1].depth,1);
  assert.equal(rows[1].start,3*TICKS);assert.equal(rows[1].end,5*TICKS);
  assert.equal(motionRows(b,new Set(['group'])).length,1);
});

test('selection seeks the first effective scene frame through cropped ancestors and rejects empty intervals',()=>{
  const b=structuredClone(bundle),child=b.scene.layers[0],group={...structuredClone(child),id:'group',parentId:null,start:3*TICKS,sourceIn:2*TICKS,sourceOut:4*TICKS,sourceDuration:8*TICKS};
  child.parentId='group';b.scene.layers.unshift(group);
  assert.equal(model.motionLayerStartFrame(b,child.id),90);
  assert.equal(model.motionLayerStartFrame(b,'group'),90);
  child.start=5*TICKS;assert.equal(model.motionLayerStartFrame(b,child.id),null);
  assert.equal(model.motionLayerStartFrame(b,'missing'),null);
});

test('hit testing follows temporary focus without mutating stored layer order or animation',()=>{
  const p=structuredClone(program),lower=p.scene.layers[0],upper={...structuredClone(lower),id:'cover'};
  p.scene.layers.push(upper);p.calls.push({op:'rect',args:['cover',0,0,100,60,0,'#0000ff']});
  const before=structuredClone(p);
  assert.equal(hitLayer(p,90,30,30),'cover');assert.equal(hitLayer(p,90,30,30,lower.id),lower.id);
  assert.equal(hitLayer(p,90,30,30), 'cover');assert.deepEqual(p,before);
  assert.equal(hitLayer(p,60,30,30,lower.id),'cover'); // A transparent entrance remains transparent.
});
