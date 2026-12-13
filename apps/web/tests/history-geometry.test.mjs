import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/historyGeometry.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(chunk=>chunk.type==='chunk');
const {historyPlacement}=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));

test('history follows canvas zoom and translation from its frozen world anchor',()=>{
  const anchor={x:100,y:80,width:200,height:300},canvas={x:40,y:50,width:2000,height:1000},screen={width:2400,height:1400};
  for(const zoom of [.5,1,2]){
    const placement=historyPlacement(anchor,{x:30,y:20,zoom},canvas,screen,180);
    assert.equal(placement.left,40+30+310*zoom);assert.equal(placement.top,50+20+80*zoom);
    assert.equal(placement.width*placement.scale,390*zoom);assert.equal(placement.scale,zoom);
  }
});

test('history fits scaled bounds near either edge and in narrow windows',()=>{
  const canvas={x:10,y:10,width:300,height:220},screen={width:320,height:240};
  for(const zoom of [.1,.5,1,2,4])for(const direction of [-1,1]){
    const placement=historyPlacement({x:direction*10000,y:direction*10000,width:300,height:300},{x:0,y:0,zoom},canvas,screen);
    assert.ok(placement.width>0&&placement.maxHeight>0);
    assert.ok(placement.left>=26&&placement.top>=26);
    assert.ok(placement.left+placement.width*zoom<=294+1e-6);
    assert.ok(placement.top+placement.maxHeight*zoom<=214+1e-6);
  }
});

test('history flips to the left without covering the node when the right cannot fit',()=>{
  for(const zoom of [.5,1,2]){
    const canvas={x:0,y:0,width:1600,height:1000},screen={width:1600,height:1000};
    const anchor={x:1150/zoom,y:100/zoom,width:300/zoom,height:300/zoom};
    const placement=historyPlacement(anchor,{x:0,y:0,zoom},canvas,screen,180);
    assert.equal(placement.left+placement.width*zoom,1150-10*zoom);
    assert.equal(placement.top,100);
  }
});

test('editor export history keeps its explicit point inside the editor',()=>{
  const placement=historyPlacement({x:20,y:65},{x:0,y:0,zoom:1},
    {x:0,y:0,width:1600,height:1000},{width:1600,height:1000},180);
  assert.equal(placement.left,20);assert.equal(placement.top,65);
});

test('when neither side fits history uses the more spacious side and stays visible',()=>{
  const canvas={x:0,y:0,width:800,height:600},screen={width:800,height:600};
  const place=x=>historyPlacement({x,y:100,width:300,height:300},{x:0,y:0,zoom:1},canvas,screen,180);
  assert.equal(place(150).left,394);
  assert.equal(place(350).left,16);
});

test('editor history aligns below the button and inside a shrinking editor',async()=>{
 const {exportHistoryPlacement}=await import('../src/workbench/historyGeometry.ts');
 for(const width of [1500,1000,340]){
  const anchor={x:width-90,y:20,width:30,height:30};
  const result=exportHistoryPlacement(anchor,{x:0,y:0,width,height:900},{width:2000,height:900},300);
  assert.equal(result.top,58);assert.equal(result.scale,1);
  assert.ok(result.left>=8&&result.left+result.width<=width-8);
  if(width>400)assert.equal(result.left+result.width,anchor.x+anchor.width);
 }
});
test('editor history flips above its button when there is no room below',async()=>{
 const {exportHistoryPlacement}=await import('../src/workbench/historyGeometry.ts');
 const result=exportHistoryPlacement({x:750,y:600,width:30,height:30},{x:0,y:0,width:900,height:700},{width:900,height:700},300);
 assert.equal(result.top,292);assert.ok(result.top+300<600);
});
