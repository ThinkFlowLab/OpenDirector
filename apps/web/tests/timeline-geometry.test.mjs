import test from 'node:test';
import assert from 'node:assert/strict';
import {timelinePreviewPlacement} from '../src/workbench/timelineGeometry.ts';
const bounds={x:16,y:16,width:1568,height:968};
test('preview picture, captions and controls share the canvas scale',()=>{
  const anchor={x:600,y:650,width:760,height:150};
  const full=timelinePreviewPlacement(anchor,bounds,1,16/9);
  const half=timelinePreviewPlacement(anchor,bounds,.5,16/9);
  assert.equal(full.width,640);assert.equal(half.width,640);
  assert.equal(full.width*full.scale,half.width*half.scale*2);
  assert.equal(full.height/full.width,9/16);
  assert.equal(full.top+full.height*full.scale,anchor.y-10);
});
test('actual scaled bounds avoid edges and assistant, with placement below a high node',()=>{
  for(const zoom of [.2,.5,1,1.5,2])for(const ratio of [9/16,1,16/9]){
    const limited={x:16,y:16,width:980,height:968};
    const p=timelinePreviewPlacement({x:900,y:50,width:760,height:200},limited,zoom,ratio);
    assert.ok(p.left>=limited.x&&p.top>=limited.y);
    assert.ok(p.left+p.width*p.scale<=limited.x+limited.width+1e-8);
    assert.ok(p.top+p.height*p.scale<=limited.y+limited.height+1e-8);
    assert.ok(p.top>=250);
    assert.equal(p.scale,zoom);
  }
});

test('a many-track node filling the canvas still has a usable bounded preview',()=>{
  const p=timelinePreviewPlacement({x:400,y:10,width:760,height:1400},bounds,1,16/9);
  assert.equal(p.width,640);assert.ok(p.top>=bounds.y);
  assert.ok(p.top+p.height<=bounds.y+bounds.height);
});
test('a node taller than the viewport still has a usable bounded preview',()=>{
  const p=timelinePreviewPlacement({x:400,y:20,width:760,height:1100},bounds,1,16/9);
  assert.equal(p.width,640);
  assert.ok(p.top>=bounds.y&&p.top+p.height<=bounds.y+bounds.height);
});
