import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';
const built=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/assistantLayout.ts'),formats:['es']}}});
const chunk=(Array.isArray(built)?built[0]:built).output.find(c=>c.type==='chunk');
const {assistantWidthBounds,assistantResizeIntent}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));

test('resizing has a neutral boundary zone before collapse or fullscreen',()=>{
  const {min,max}=assistantWidthBounds(1600);
  for(const value of [min-32,min,min+100,max,max+32])assert.equal(assistantResizeIntent(value,min,max),null);
  assert.equal(assistantResizeIntent(min-33,min,max),'collapse');
  assert.equal(assistantResizeIntent(max+33,min,max),'fullscreen');
});
test('gesture limits follow actual window space without growing beyond the desktop maximum',()=>{
  assert.deepEqual(assistantWidthBounds(1600),{mobile:false,available:1564,min:420,max:800});
  assert.equal(assistantWidthBounds(800).max,480);
  assert.deepEqual(assistantWidthBounds(360),{mobile:true,available:328,min:328,max:328});
  const {min,max}=assistantWidthBounds(800);
  assert.equal(assistantResizeIntent(513,min,max),'fullscreen');
  assert.equal(assistantResizeIntent(387,min,max),'collapse');
});
