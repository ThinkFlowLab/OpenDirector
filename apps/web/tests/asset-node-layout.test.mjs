import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/assetNodeLayout.ts'),formats:['es']}}});
const chunk=(Array.isArray(result)?result[0]:result).output.find(item=>item.type==='chunk');
const {assetNodeLayout}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const asset=(id,kind,metadata={})=>({id,projectId:'project',name:id,kind,fingerprint:'sha256:'+id,metadata});
const sizes=new Map(['text','image','video','audio'].map(kind=>[kind,{width:300,height:300}]));

test('mixed media preserve selection order and fixed identities while keeping content frames apart',()=>{
  const assets=[asset('one','image',{width:1600,height:900}),asset('two','video',{width:1600,height:900,displayAspectRatio:{numerator:9,denominator:16}}),
    asset('three','text'),asset('four','audio')],before=structuredClone(assets);
  const region={x:88,y:84,width:1200,height:650},viewport={x:0,y:0,zoom:1};
  const items=assetNodeLayout(assets,sizes,viewport,region);
  assert.deepEqual(items.map(item=>item.asset.assetId),assets.map(a=>a.id));assert.deepEqual(assets,before);
  const dimensions=[[640,360],[360,640],[300,300],[300,300]];
  const boxes=items.map((item,i)=>({...item.position,width:dimensions[i][0],height:dimensions[i][1]}));
  for(let i=0;i<boxes.length;i++)for(let j=i+1;j<boxes.length;j++){
    const a=boxes[i],b=boxes[j];
    assert.ok(a.x+a.width<=b.x||b.x+b.width<=a.x||a.y+a.height+32<=b.y||b.y+b.height+32<=a.y);
  }
  assert.equal(items[0].asset.fingerprint,assets[0].fingerprint);
  assert.ok(items.every(item=>!('title' in item)),'layout leaves default names to the public transaction');
});

test('batch layout is centered in the current visible region across pan, extreme zoom and 200 selected assets',()=>{
  const assets=Array.from({length:200},(_,i)=>asset('text-'+i,'text'));
  for(const zoom of [.1,.5,1,4]){
    const viewport={x:-782,y:460,zoom},region={x:88,y:84,width:800,height:650};
    const items=assetNodeLayout(assets,sizes,viewport,region);
    assert.equal(items.length,200);
    const left=Math.min(...items.map(item=>item.position.x)),right=Math.max(...items.map(item=>item.position.x+300));
    const top=Math.min(...items.map(item=>item.position.y-32)),bottom=Math.max(...items.map(item=>item.position.y+300));
    assert.ok(Math.abs((left+right)/2*zoom+viewport.x-region.x-region.width/2)<1e-7);
    assert.ok(Math.abs((top+bottom)/2*zoom+viewport.y-region.y-region.height/2)<1e-7);
    assert.ok(items.every(item=>Number.isFinite(item.position.x)&&Number.isFinite(item.position.y)));
    const fitted=Math.max(.1,Math.min(4,(region.width-64)/(right-left),(region.height-64)/(bottom-top)));
    assert.ok((right-left)*fitted<=region.width&&(bottom-top)*fitted<=region.height);
  }
});

test('2K batch avoids existing world bounds without changing assets or old positions',()=>{
  const assets=[asset('a','image',{width:2560,height:1440}),asset('b','image',{width:1440,height:2560})];
  const occupied=[{x:-800,y:-800,width:1800,height:1200},{x:-800,y:500,width:1800,height:600}],before=structuredClone(occupied);
  const items=assetNodeLayout(assets,sizes,{x:0,y:0,zoom:.5},{x:0,y:0,width:1200,height:720},occupied);
  const dims=[[1024,576],[576,1024]];
  for(const [i,item] of items.entries())for(const old of occupied){
    const p=item.position;assert.ok(p.x+dims[i][0]<=old.x||old.x+old.width<=p.x||p.y+dims[i][1]<=old.y||old.y+old.height<=p.y-32);
  }
  assert.deepEqual(occupied,before);assert.deepEqual(items.map(i=>i.asset.assetId),['a','b']);
  assert.deepEqual(assetNodeLayout([],sizes,{x:0,y:0,zoom:1},{x:0,y:0,width:100,height:100},occupied),[]);
});
