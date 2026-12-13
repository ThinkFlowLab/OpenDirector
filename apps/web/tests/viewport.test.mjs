import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/viewport.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(chunk=>chunk.type==='chunk');
const view=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,`${a} != ${b}`);

test('zoom keeps its world anchor fixed at both ordinary scales and zoom limits',()=>{
  const old={x:135,y:-47,zoom:.8},anchor={x:722,y:413};
  for(const target of [2,0,20]){
    const result=view.zoomAt(old,target,anchor);
    assert.ok(result.zoom>=.1&&result.zoom<=4);
    const before=view.canvasPoint(anchor,old),after=view.canvasPoint(anchor,result);
    close(before.x,after.x);close(before.y,after.y);
  }
});

test('fit uses the unobscured region and centers negative world coordinates',()=>{
  const region={x:390,y:84,width:600,height:720},bounds={x:-420,y:80,width:500,height:300};
  const result=view.fitBounds(bounds,region);
  close((bounds.x+bounds.width/2)*result.zoom+result.x,region.x+region.width/2);
  close((bounds.y+bounds.height/2)*result.zoom+result.y,region.y+region.height/2);
  assert.ok(bounds.width*result.zoom<=region.width-64);
  assert.ok(bounds.height*result.zoom<=region.height-64);
  assert.ok(Number.isFinite(view.fitBounds({x:0,y:0,width:0,height:0},region).zoom));
  const wide={x:-50000,y:-1000,width:100300,height:2300};
  const fitted=view.fitBounds(wide,region);
  assert.ok(fitted.zoom<view.MIN_ZOOM&&view.validViewport(fitted));
  assert.ok(wide.width*fitted.zoom<=region.width-64);
  close(view.zoomAt(fitted,fitted.zoom*.9,{x:600,y:400}).zoom,fitted.zoom);
});

test('view cache isolates project roots, preserves unknown versions and tolerates blocked storage',()=>{
  const previous=globalThis.localStorage;
  const values=new Map();
  globalThis.localStorage={getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value)};
  try {
    const a=view.viewportKey('/projects-a','id'),b=view.viewportKey('/projects-b','id');
    assert.notEqual(a,b);
    view.saveViewport(a,{x:42,y:-123,zoom:1.5});
    assert.deepEqual(view.loadViewport(a).viewport,{x:42,y:-123,zoom:1.5});
    assert.equal(view.loadViewport(b).found,false);
    values.set(a,JSON.stringify({version:999,viewport:{x:0,y:0,zoom:2}}));
    assert.equal(view.loadViewport(a).writable,false);
    assert.equal(JSON.parse(values.get(a)).version,999);
    for(const value of [{x:0,y:0,zoom:0},{x:Infinity,y:0,zoom:1},{x:'0',y:0,zoom:1}])assert.equal(view.validViewport(value),false);
    globalThis.localStorage={getItem:()=>{throw Error('blocked')},setItem:()=>{throw Error('blocked')}};
    assert.deepEqual(view.loadViewport(a).viewport,view.INITIAL_VIEWPORT);
    assert.doesNotThrow(()=>view.saveViewport(a,{x:0,y:0,zoom:1}));
  } finally {globalThis.localStorage=previous;}
});
