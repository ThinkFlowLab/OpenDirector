const test=require('node:test'),assert=require('node:assert/strict');
require('../stage/python/project-page/creative-input.js');const C=globalThis.OpenDirectorCreativeInput.CreativeInput;
test('restore copies only skill and reference labels, never pastes instructions',()=>{
 const c=Object.create(C.prototype);c.render=()=>{};
 const parts=[{type:'text',text:'正文'},{type:'skill',skillId:'s',version:2,label:'规范'},{type:'reference',nodeId:'n',kind:'text',label:'剧本'}];
 c.restore(parts);assert.equal(c.parts.length,2);c.parts[0].version=3;assert.equal(parts[1].version,2);
});
test('export roundtrip must preserve normalized document fingerprint',async()=>{
 const c=Object.create(C.prototype);Object.assign(c,{exported:{filename:'规范.zip',contentBase64:'AA',skill:{fingerprint:'a'}},p:{api:async()=>({documentFingerprint:'b'})}});
 await assert.rejects(()=>c.checkExport(),/指纹不符/);
});
test('another operation cannot replace a retained pending skill request',async()=>{
 const c=Object.create(C.prototype);c.pending={operationId:'old'};
 await assert.rejects(()=>c.mutate({operationId:'new'}),/原请求/);assert.deepEqual(c.pending,{operationId:'old'});
});
test('skill detail requires the exact selected identity and version',async()=>{
 const c=Object.create(C.prototype);c.p={api:async()=>({skill:{skillId:'wrong',version:1}})};
 await assert.rejects(()=>c.detail({skillId:'s',version:1}),/身份不符/);
});
test('late reference response cannot populate a different project selector',async()=>{
 const c=Object.create(C.prototype);c.p={pid:'old',api:async()=>{c.p.pid='new';return {state:{nodes:[]}}}};c.el=()=>assert.fail('must not touch selector');
 await c.references();assert.equal(c.nodes,undefined);
});
test('wrong context profile identity is rejected before changing display',async()=>{
 const c=Object.create(C.prototype);c.p={pid:'p',sid:'s',api:async()=>({projectId:'other',sessionId:'s'})};
 await assert.rejects(()=>c.profile(),/身份不符/);
});
