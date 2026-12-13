import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/mediaEditGeometry.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const m=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
test('selection follows quarter rotation and reflection, four rotations restore all original content',()=>{
  const source={rotation:0,flipHorizontal:true,flipVertical:false,rectangle:{x:10,y:20,width:120,height:70}};
  let v=m.rotateSelection(source,300,200,1);
  assert.deepEqual(v.rectangle,{x:110,y:10,width:70,height:120});
  assert.equal(v.flipVertical,true);assert.equal(v.flipHorizontal,false);
  for(let i=0;i<3;i++)v=m.rotateSelection(v,300,200,1);
  assert.deepEqual(v,source);
  v=m.flipSelection(source,300,200,true);assert.equal(v.rectangle.x,170);
  assert.deepEqual(m.flipSelection(v,300,200,true),source);
});
test('crop movements cannot escape image or collapse, fixed ratio handles remain bounded',()=>{
  const r={x:20,y:10,width:160,height:90};
  assert.deepEqual(m.dragRectangle(r,'move',-1000,1000,300,200,null),{x:0,y:110,width:160,height:90});
  for(const handle of ['nw','n','ne','e','se','s','sw','w'])for(const d of [-500,500]){
    const v=m.dragRectangle(r,handle,d,d,300,200,16/9);
    assert.ok(v.x>=0&&v.y>=0&&v.x+v.width<=300&&v.y+v.height<=200&&v.width>0&&v.height>0,JSON.stringify(v));
    assert.ok(Math.abs(v.width-v.height*16/9)<2);
  }
});
