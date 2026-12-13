import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/referenceGeometry.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const geometry=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const source={x:0,y:0,width:300,height:200};
test('adaptive routes touch the four content boundaries and keep business direction',()=>{
  for(const [target,expectedStart,expectedEnd] of [
    [{...source,x:600},{x:300,y:100},{x:600,y:100}],
    [{...source,x:-600},{x:0,y:100},{x:-300,y:100}],
    [{...source,y:500},{x:150,y:200},{x:150,y:500}],
    [{...source,y:-500},{x:150,y:0},{x:150,y:-300}],
  ]){
    const route=geometry.referencePath(source,target);
    assert.deepEqual(route.source,expectedStart);assert.deepEqual(route.target,expectedEnd);
  }
  const node={internals:{positionAbsolute:{x:-400,y:-200}},measured:{width:600,height:332},data:{record:{presentation:{width:300,height:300}}}};
  assert.deepEqual(geometry.bodyBounds(node),{x:-400,y:-168,width:600,height:300});
});
test('near-diagonal and overlapping layouts are stable while separated opposite edges use distinct lanes',()=>{
  const square={...source,height:300},prior={horizontal:true,direction:1};
  assert.equal(geometry.routeDirection(square,{...square,x:600,y:650},prior).horizontal,true);
  assert.equal(geometry.routeDirection(square,{...square,x:600,y:900},prior).horizontal,false);
  assert.deepEqual(geometry.routeDirection(square,{...square,x:-20,y:10},prior),prior);
  const right={...source,x:600};
  const forward=geometry.referencePath(source,right,{bidirectional:true}),reverse=geometry.referencePath(right,source,{bidirectional:true});
  assert.notEqual(forward.source.y,reverse.target.y);
  assert.notEqual(forward.target.y,reverse.source.y);
  assert.deepEqual(geometry.referencePath(source,source).target,{x:0,y:100});
});
test('continuous self arcs stay outside content after resizing and allow an offset top endpoint for controls',()=>{
  for(const [width,height] of [[180,120],[300,300],[600,180],[180,900],[4000,300],[300,4000]])for(const ratio of [.5,.75]){
    const bounds={x:-400,y:125,width,height},self=geometry.referencePath(bounds,bounds,{self:true,selfTargetRatio:ratio});
    assert.deepEqual(self.source,{x:bounds.x+width,y:bounds.y+height/2});
    assert.deepEqual(self.target,{x:bounds.x+width*ratio,y:bounds.y});
    const [sx,sy,cx1,cy1,cx2,cy2,tx,ty]=self.path.match(/-?\d+(?:\.\d+)?/g).map(Number);
    assert.equal(cy1,sy);assert.ok(cx1>sx&&cx2>tx&&cy2<ty);
    for(let i=0;i<=100;i++){
      const t=i/100,u=1-t,x=u**3*sx+3*u*u*t*cx1+3*u*t*t*cx2+t**3*tx,y=u**3*sy+3*u*u*t*cy1+3*u*t*t*cy2+t**3*ty;
      assert.ok(x>=bounds.x+width-1e-6||y<=bounds.y+1e-6,`${width}x${height}: arc entered content`);
    }
  }
  assert.deepEqual(geometry.referencePath(source,source,{self:true}).target,{x:150,y:0});
});
test('blank drops preserve the exact facing endpoint across sizes, directions and quadrants',()=>{
  for(const size of [{width:300,height:300},{width:600,height:120},{width:180,height:900}])
    for(const direction of ['upstream','downstream'])for(const point of [
      {x:500,y:100},{x:-200,y:100},{x:150,y:500},{x:150,y:-300},
      {x:500,y:600},{x:-300,y:-400},{x:500,y:-400},{x:-300,y:600},
      {x:450,y:250},{x:330,y:450},
    ]){
      const bounds=geometry.connectedBounds(source,point,size,direction);
      const preview=geometry.connectedReferencePath(source,bounds,direction);
      assert.deepEqual(direction==='upstream'?preview.source:preview.target,point);
      const final=direction==='upstream'?geometry.referencePath(bounds,source):geometry.referencePath(source,bounds);
      assert.equal(preview.path,final.path);
      assert.equal(bounds.width,size.width);assert.equal(bounds.height,size.height);
    }
});
test('port creation previews already include collision avoidance and the final adaptive curve',()=>{
  const point={x:325,y:100},occupied=[{x:400,y:-200,width:350,height:1000}];
  for(const direction of ['upstream','downstream']){
    const bounds=geometry.connectedBounds(source,point,undefined,direction,true,occupied);
    const preview=geometry.connectedReferencePath(source,bounds,direction);
    const final=direction==='upstream'?geometry.referencePath(bounds,source):geometry.referencePath(source,bounds);
    assert.equal(preview.path,final.path);
    if(direction==='downstream'){
      assert.ok(bounds.y>800);assert.equal(bounds.x,421);
      assert.equal(preview.route.horizontal,false);
    }else assert.equal(bounds.x,-71);
  }
});
