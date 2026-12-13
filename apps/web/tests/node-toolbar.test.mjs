import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/nodeToolbarModel.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(chunk=>chunk.type==='chunk');
const model=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const node=(kind,role,currentResultVersionId=null)=>({kind,binding:{role},currentResultVersionId});

test('toolbar separates editing from file actions by role, including material records with deleted files',()=>{
  for(const [kind,editing] of [['image',['imageTransform']],['video',['trim','extractFrame']],['audio',['trim']]]){
    assert.deepEqual(model.nodeToolbarTools(node(kind,'empty')),{editing:[],files:['upload']});
    assert.deepEqual(model.nodeToolbarTools(node(kind,'material','result')),{editing,files:['replace','download']});
    assert.deepEqual(model.nodeToolbarTools(node(kind,'generation','result')),{editing,files:['download']});
  }
  assert.deepEqual(model.nodeToolbarTools(node('text','text')),{editing:[],files:['import']});
  assert.deepEqual(model.nodeToolbarTools(node('text','text','result')),{editing:[],files:['import','download']});
  assert.deepEqual(model.nodeToolbarTools(node('subject','editor','result')),{editing:[],files:[]});
});

test('toolbar stays centered above the title at every canvas scale and moving position',()=>{
  const canvas={x:40,y:20,width:1400,height:900},bounds={x:300,y:240,width:300,height:332};
  for(const zoom of [.1,.5,1,2,4]){
    const viewport={x:20-250*zoom,y:120-150*zoom,zoom};
    const p=model.nodeToolbarPlacement(bounds,viewport,canvas,320);
    assert.equal(p.scale,zoom);
    assert.equal(p.width,320);assert.equal(p.height,38);
    assert.ok(Math.abs(p.left+p.width*zoom/2-(canvas.x+viewport.x+(bounds.x+bounds.width/2)*zoom))<1e-8);
    assert.ok(p.top+p.height*zoom<=canvas.y+viewport.y+bounds.y*zoom);
  }
});

test('canvas edges never compress or displace the toolbar from its node',()=>{
  const canvas={x:0,y:0,width:900,height:600},viewport={x:0,y:0,zoom:1};
  for(const x of [-100,670]){
    const bounds={x,y:180,width:300,height:332},p=model.nodeToolbarPlacement(bounds,viewport,canvas,430);
    assert.equal(p.width,430);assert.equal(p.height,38);
    assert.equal(p.left+p.width/2,x+150);
    assert.ok(p.left<0||p.left+p.width>900);
  }
  const top=model.nodeToolbarPlacement({x:200,y:45,width:300,height:332},viewport,canvas,300);
  assert.equal(top.top,-1);assert.equal(top.top+top.height,45-8);
  const outside=model.nodeToolbarPlacement({x:-500,y:5,width:300,height:332},viewport,canvas,300);
  assert.equal(outside.width,300);assert.equal(outside.height,38);assert.ok(outside.left+outside.width<0);
});

test('resizing the visible canvas does not move the world-anchored toolbar',()=>{
  const node={x:250,y:240,width:300,height:332},viewport={x:0,y:0,zoom:1};
  const p=model.nodeToolbarPlacement(node,viewport,{x:0,y:0,width:900,height:600},310);
  assert.equal(p.left+p.width/2,400);
  assert.equal(p.top+p.height,232);
  assert.deepEqual(model.nodeToolbarPlacement(node,viewport,{x:0,y:0,width:100,height:50},310),p);
});
