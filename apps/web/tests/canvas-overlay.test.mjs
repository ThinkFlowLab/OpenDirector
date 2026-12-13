import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/canvasOverlay.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const model=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));

test('visible canvas excludes navigation, window overflow and the open assistant without changing its origin',()=>{
  const surface={x:-20,y:80,width:1600,height:1000},window={x:0,y:0,width:1500,height:900};
  assert.deepEqual(model.visibleCanvasBounds(surface,window),{x:0,y:80,width:1500,height:820});
  assert.deepEqual(model.visibleCanvasBounds(surface,window,1050),{x:0,y:80,width:1050,height:820});
  assert.deepEqual(surface,{x:-20,y:80,width:1600,height:1000});
});

test('canvas clipping remains the same screen rectangle at every zoom, even when a panel is offscreen',()=>{
  const canvas={x:20,y:80,width:1000,height:700};
  for(const scale of [.1,.5,1,2,4])for(const left of [-1500,300,1400]){
    const panel={left,top:-200,width:720,height:280,scale};
    const insets=model.canvasOverlayClip(panel,canvas).match(/-?[\d.]+(?=px)/g).map(Number);
    const [top,right,bottom,start]=insets;
    const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-7);
    close(panel.left+start*scale,20);close(panel.top+top*scale,80);
    close(panel.left+(panel.width-right)*scale,1020);close(panel.top+(panel.height-bottom)*scale,780);
  }
});

test('temporary menus fit the visible canvas independently of the fixed panel position',()=>{
  const canvas={x:20,y:80,width:1000,height:700};
  for(const popup of [{x:-200,y:30,width:300,height:250},{x:950,y:700,width:300,height:250}]){
    const shift=model.canvasPopoverShift(popup,canvas);
    assert.ok(popup.x+shift.x>=36&&popup.x+shift.x+popup.width<=1004);
    assert.ok(popup.y+shift.y>=96&&popup.y+shift.y+popup.height<=764);
  }
  assert.deepEqual(model.canvasPopoverShift({x:100,y:200,width:300,height:250},canvas),{x:0,y:0});
});
