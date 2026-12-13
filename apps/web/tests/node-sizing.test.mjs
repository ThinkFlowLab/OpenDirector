import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/nodeSizing.ts'),formats:['es']}}});
const chunk=(Array.isArray(result)?result[0]:result).output.find(item=>item.type==='chunk');
const {mediaDisplaySize,generationSizePreview}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));

test('absolute display facts preserve rotation and pixel shape at the fixed scale',()=>{
  assert.deepEqual(mediaDisplaySize({width:1920,height:1080}),{width:768,height:432});
  assert.deepEqual(mediaDisplaySize({width:1920,height:1080,displayAspectRatio:{numerator:9,denominator:16}}),{width:432,height:768});
  assert.deepEqual(mediaDisplaySize({width:720,height:576,displaySize:{width:576,height:768}}),{width:230.4,height:307.20000000000005});
});

test('draft projection uses adapter presets only and never reshapes existing results',()=>{
  const state={nodes:[{id:'image',kind:'image',currentResultVersionId:null}]};
  const draft={base:{nodeId:'image'},status:'dirty',values:{modelBinding:{modelConfigId:'model',capabilityKey:'adapter'},parameters:{aspect_ratio:'16:9',area:'2K'}}};
  const catalog={items:[{modelConfigId:'model',capabilities:[{key:'adapter',defaults:{},outputSizing:{parameterKeys:['aspect_ratio','area'],presets:[{selection:['16:9','2K'],width:2720,height:1536,basis:'estimated'}]}}]}]};
  const size=generationSizePreview(state,draft,catalog);
  assert.equal(size.width,1088);assert.ok(Math.abs(size.height-614.4)<1e-8);
  state.nodes[0].currentResultVersionId='actual';assert.equal(generationSizePreview(state,draft,catalog),null);
  state.nodes[0].currentResultVersionId=null;draft.status='conflict';assert.equal(generationSizePreview(state,draft,catalog),null);
});
