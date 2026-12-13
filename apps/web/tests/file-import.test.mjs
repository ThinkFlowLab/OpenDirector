import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/fileImport.ts'),formats:['es']}}});
const chunk=(Array.isArray(result)?result[0]:result).output.find(item=>item.type==='chunk');
const {fileImportPolicy:policy,fileImportAccept:accept,validateImportFiles:validate}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));

test('file picker and validation use the shared contract whitelist and accept mixed types',()=>{
  const extensions=Object.values(policy.extensions).flat();
  assert.deepEqual(accept.split(','),extensions.map(ext=>'.'+ext));
  assert.deepEqual(validate(extensions.map(ext=>({name:'原文件.'+ext.toUpperCase(),size:20}))),[]);
  assert.deepEqual(validate([{name:'empty.txt',size:0}]),[]);
  assert.ok(!accept.includes('.pdf')&&!accept.includes('.gif')&&!accept.includes('.mov'));
});

test('unsupported names identify every failure rather than silently dropping files',()=>{
  const errors=validate([{name:'okay.png',size:5},{name:'document.pdf',size:20},{name:'archive.zip',size:20},{name:'no-extension',size:1}]);
  assert.equal(errors.length,3);
  assert.ok(errors.some(e=>e.includes('document.pdf'))&&errors.some(e=>e.includes('archive.zip'))&&errors.some(e=>e.includes('no-extension')));
});

test('file count, per-file and aggregate limits are checked before uploads',()=>{
  assert.deepEqual(validate(Array.from({length:200},(_,i)=>({name:i+'.txt',size:1}))),[]);
  assert.match(validate(Array.from({length:201},()=>({name:'one.txt',size:1})))[0],/200/);
  assert.deepEqual(validate([{name:'limit.mp4',size:policy.maxFileBytes}]),[]);
  assert.match(validate([{name:'large.mp4',size:policy.maxFileBytes+1}])[0],/large.mp4.*2 GiB/);
  assert.deepEqual(validate(Array.from({length:4},()=>({name:'limit.mp4',size:policy.maxFileBytes}))),[]);
  assert.match(validate(Array.from({length:5},()=>({name:'limit.mp4',size:policy.maxFileBytes})))[0],/8 GiB/);
});
