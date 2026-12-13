import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
async function moduleAt(entry){const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry,formats:['es']}}});return import('data:text/javascript;base64,'+Buffer.from((Array.isArray(output)?output[0]:output).output.find(x=>x.type==='chunk').code).toString('base64'))}
const prompt=await moduleAt('apps/web/src/workbench/generationModel.ts');
const {libraryMention}=await moduleAt('apps/web/src/workbench/MotionPromptEditor.tsx');
const assistant=await moduleAt('apps/web/src/workbench/assistantComposer.ts');
const token={type:'motion_library',libraryId:'3524146b-688f-5605-9f9d-31aa411b121f',version:1};

test('motion library identities survive normalization, reference cleanup, insertion and atomic deletion',()=>{
 const parts=[{type:'text',text:'参考'},token,{type:'text',text:' 创作'}];
 assert.deepEqual(prompt.normalizePrompt(parts),parts);
 assert.deepEqual(prompt.retainPrompt(parts,new Set(),{start:3,end:3}).promptParts,parts);
 assert.deepEqual(prompt.promptCharacterDeletion(parts,{start:3,end:3},true),{start:2,end:3});
 assert.equal(prompt.promptTokenKey(token),'library:'+token.libraryId+':1');
 assert.notEqual(prompt.promptTokenKey(token),prompt.promptTokenKey({...token,version:2}));
 const copied=prompt.normalizePrompt(parts);copied[1].version=2;assert.equal(token.version,1);
});
test('# library mentions respect text boundaries and do not capture URL fragments, paths or selections',()=>{
 for(const text of ['#','参考 #头像','第一行\n#节拍']){
  const parts=[{type:'text',text}],caret={start:text.length,end:text.length};const intent=libraryMention(parts,caret);
  assert.ok(intent);assert.equal(text.slice(intent.start,intent.end).startsWith('#'),true);assert.equal(intent.snapshot,prompt.promptSnapshot(parts));
 }
 for(const text of ['https://opendirector.test/#section','/a/b','16/9','word#topic'])assert.equal(libraryMention([{type:'text',text}],{start:text.length,end:text.length}),null);
 assert.equal(libraryMention([{type:'text',text:'#a'}],{start:0,end:2}),null);
});
test('library mentions share semantic snapshots across saved token member ordering',()=>{
 const before=[token,{type:'text',text:' #next'}],saved=[{version:1,libraryId:token.libraryId,type:'motion_library'},{text:' #next',type:'text'}];
 const intent=libraryMention(before,{start:7,end:7});assert.ok(intent);
 assert.equal(intent.snapshot,prompt.promptSnapshot(saved));
 assert.notEqual(intent.snapshot,prompt.promptSnapshot([{...token,version:2},saved[1]]));
});

test('assistant library tokens retain fixed identity alongside node and skill inputs',()=>{
 const library={...token,label:'节拍列表'},node={type:'reference',nodeId:'ace693dd-8296-4829-a8b9-16d110dd2ee6',kind:'motion',label:'分镜'},skill={type:'skill',skillId:'b2b72dfd-3eda-4560-8b43-b9f42aa9690c',version:2,label:'风格'};
 const parts=[{type:'text',text:'参考'},library,node,skill,library],resolved=assistant.resolveComposer(parts);
 assert.deepEqual(resolved.motionLibraries,[{libraryId:token.libraryId,version:1}]);assert.equal(resolved.references.length,1);assert.equal(resolved.skill.version,2);
 const registry=new Map(parts.filter(p=>p.type!=='text').map(p=>[assistant.partKey(p),p]));assert.deepEqual(assistant.fromDisplay(assistant.displayParts(parts),registry),parts);
 for(const text of ['#','添加 #节拍'])assert.ok(assistant.assistantMention([{type:'text',text}],{start:text.length,end:text.length}));
 for(const text of ['https://opendirector.test/#item','file#part'])assert.equal(assistant.assistantMention([{type:'text',text}],{start:text.length,end:text.length}),null);
 const draft=[library,{type:'text',text:' #'}],wire=assistant.displayParts(draft),intent=assistant.assistantMention(wire,{start:3,end:3});
 assert.deepEqual(assistant.insertAssistantToken(draft,library,intent).parts,[library,{type:'text',text:' '}]);
});
