// Real installed native SDK: separate write capabilities and a read-only token.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {createRequire} from 'node:module';
import {fileURLToPath,pathToFileURL} from 'node:url';
const [entry,root,outside]=process.argv.slice(2);
const {AclSandbox,workspaceWriteSid}=await import(pathToFileURL(createRequire(entry).resolve('@deepseek-ai/dsh-sandbox-windows-acl')));
const a=join(root,'a'),b=join(root,'b');
const sandbox=(work,mode='workspace-write')=>new AclSandbox({writableDirs:mode==='read-only'?[]:[work],tempDir:null,mode,
  ...(mode==='read-only'?{}:{writeSid:workspaceWriteSid(work)})});
const probe=fileURLToPath(new URL('./dsh-owner-probe.mjs',import.meta.url));
const execute=async(mode)=>{
 const box=sandbox(a,mode);
 await box.init();
 try{
  const value=await box.spawn({command:process.execPath,args:[probe,mode,b,outside],cwd:a}).wait();
  return {...value,stdout:value.stdout.toString(),stderr:value.stderr.toString()};
 }finally{box.dispose();}
};
// B has a standing Low label and its own capability, so MIC alone cannot
// explain the rejection from A. Both trees have ordinary owner projections.
const previous=sandbox(b);await previous.init();previous.dispose();
const written=await execute('workspace-write');
assert.equal(written.exitCode,0,JSON.stringify(written));
assert.equal(written.stderr,'');
assert.deepEqual(written.stdout.trim().split(/\r?\n/),['INSIDE_OK','SIBLING_DENIED','OUTSIDE_DENIED','DAC_DENIED']);
const readonly=await execute('read-only');
assert.equal(readonly.exitCode,0,JSON.stringify(readonly));assert.equal(readonly.stderr,'');
assert.deepEqual(readonly.stdout.trim().split(/\r?\n/),['READ_OK','READONLY_INSIDE_DENIED','READONLY_SIBLING_DENIED']);
assert.equal(readFileSync(join(a,'inside.txt'),'utf8'),'YES');
assert.equal(readFileSync(join(a,'nested/child.txt'),'utf8'),'CHILD');
assert.equal(readFileSync(join(b,'keep.txt'),'utf8'),'KEEP');
assert.equal(readFileSync(outside,'utf8'),'KEEP');
console.log(JSON.stringify({written,readonly,inside:'YES',nested:'CHILD',sibling:'KEEP',outside:'KEEP'}));
