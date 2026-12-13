import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
  lib:{entry:resolve(import.meta.dirname,'../src/workbench/generationModel.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const model=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
const fixture=JSON.parse(await readFile(resolve(import.meta.dirname,'../../../packages/contracts/examples/complete-project.example.json'),'utf8'));
const spec=fixture.generationSpecs[0],node=fixture.nodes.find(n=>n.id===spec.ownerNodeId);
const config=()=>structuredClone({contractVersion:1,projectId:fixture.project.id,changeCursor:4,nodeId:node.id,node,spec,
  references:fixture.references.filter(r=>r.targetSpecId===spec.id),expectedVersions:[{objectType:'node',id:node.id,revision:node.revision},
    {objectType:'generation_spec',id:spec.id,revision:spec.revision}],operations:[{key:'generation.save',available:true,reason:null}],
  modelAvailability:{available:false,reason:'model_unavailable'}});

test('motion editor bindings support generation configuration without opening other editor kinds',()=>{
  assert.equal(model.supportsGenerationConfig({kind:'motion',binding:{role:'editor',generationSpecId:'spec'}}),true);
  assert.equal(model.supportsGenerationConfig({kind:'timeline',binding:{role:'editor',documentId:'document'}}),false);
  assert.equal(model.supportsGenerationConfig({kind:'motion',binding:{role:'editor',generationSpecId:null}}),false);
  assert.equal(model.supportsGenerationConfig({kind:'image',binding:{role:'material'}}),false);
  assert.equal(model.supportsGenerationConfig({kind:'text',binding:{role:'text'}}),true);
});

test('motion drafts detect configuration upgrades even when identity and revision are retained',()=>{
  const before=config(),after=config();before.node.kind=after.node.kind='motion';
  assert.equal(model.sameBaseline(before,after),true);
  after.spec.parameterSchemaKey='motion.parameters.v1';after.spec.parameters={ratio:'16:9',duration:8};
  assert.equal(model.sameBaseline(before,after),false);
  assert.equal(model.rebaseGenerationValues(model.newGenerationDraft(before),after).parameterSchemaKey,'motion.parameters.v1');
});

test('conflict resolution keeps an explicit local model choice and its parameters together',()=>{
  const base=config(),draft=model.newGenerationDraft(base),next=config();
  draft.values.modelBinding={modelConfigId:'10000000-0000-4000-8000-000000000099',modelId:'chosen',capabilityKey:'openai.text.deepseek'};
  draft.values.parameterSchemaKey=null;draft.values.parameters={};draft.values.promptParts=[{type:'text',text:'本机提示词'}];
  next.spec.promptParts=[{type:'text',text:'其他入口修改'}];
  const retained=model.rebaseGenerationValues(draft,next);
  assert.deepEqual(retained.modelBinding,draft.values.modelBinding);assert.deepEqual(retained.parameters,{});
  assert.equal(retained.parameterSchemaKey,null);assert.deepEqual(retained.promptParts,draft.values.promptParts);
  assert.deepEqual(model.rebaseGenerationValues(draft,next,true),model.generationValues(next));
});

test('prompt-only conflict resolution reads the externally changed model without restoring stale defaults',()=>{
  const base=config(),draft=model.newGenerationDraft(base),next=config();
  draft.values.promptParts=[{type:'text',text:'保留提示词'}];
  next.spec.modelBinding={modelConfigId:'10000000-0000-4000-8000-000000000099',modelId:'external',capabilityKey:'external'};
  next.spec.parameters={};next.spec.parameterSchemaKey=null;
  const values=model.rebaseGenerationValues(draft,next);
  assert.deepEqual(values.modelBinding,next.spec.modelBinding);assert.deepEqual(values.promptParts,draft.values.promptParts);
});

test('prompt insertion, range replacement and chip deletion preserve text and repeated identities',()=>{
  const parts=[{type:'text',text:'前 后'}],reference={type:'reference',referenceId:fixture.references[0].id};
  const inserted=model.splicePrompt(parts,2,2,[reference]);
  assert.deepEqual(inserted,[{type:'text',text:'前 '},reference,{type:'text',text:'后'}]);
  assert.equal(model.promptLength(inserted),4);
  assert.deepEqual(model.splicePrompt(inserted,2,3,[]),[{type:'text',text:'前 后'}]);
  assert.deepEqual(model.splicePrompt(inserted,1,4,[reference,reference]),[{type:'text',text:'前'},reference,reference]);
  assert.deepEqual(parts,[{type:'text',text:'前 后'}]);
});

test('reference insertion survives saved JSON member ordering but rejects changed token values or order',()=>{
  const reference={type:'reference',referenceId:fixture.references[0].id};
  const library={type:'motion_library',libraryId:fixture.nodes[0].id,version:1};
  const before=[reference,library,{type:'text',text:' @'}];
  const intent=model.promptMention(before,{start:4,end:4});
  const saved=[{referenceId:reference.referenceId,type:'reference'},
    {version:1,libraryId:library.libraryId,type:'motion_library'},{text:' @',type:'text'}];
  assert.equal(model.promptSnapshot(before),model.promptSnapshot(saved));
  const inserted=model.applyPromptReference(saved,'new-reference',intent);
  assert.ok(inserted);assert.deepEqual(inserted.caret,{start:4,end:4});
  assert.equal(model.applyPromptReference([saved[1],saved[0],saved[2]],'new-reference',intent),null);
  assert.equal(model.applyPromptReference([saved[0],{...saved[1],version:2},saved[2]],'new-reference',intent),null);
  assert.equal(model.applyPromptReference([{...saved[0],referenceId:'different'},saved[1],saved[2]],'new-reference',intent),null);
});

test('character deletion treats references and Unicode graphemes as indivisible units',()=>{
  const reference={type:'reference',referenceId:fixture.references[0].id};
  const parts=[{type:'text',text:'中👩‍👩‍👧‍👦e\u0301'},reference];
  const before=model.promptLength(parts)-1;
  assert.deepEqual(model.promptCharacterDeletion(parts,{start:before,end:before},true),{start:before-2,end:before});
  assert.deepEqual(model.promptCharacterDeletion(parts,{start:1,end:1},false),{start:1,end:12});
  assert.deepEqual(model.promptCharacterDeletion(parts,{start:before,end:before},false),{start:before,end:before+1});
  assert.deepEqual(model.promptCharacterDeletion(parts,{start:0,end:before},true),{start:0,end:before});
  assert.deepEqual(model.promptCharacterDeletion(parts,{start:0,end:0},true),{start:0,end:0});
});

test('reference removal cleans every corresponding chip without erasing ordinary text',()=>{
  const value=config(),ref=value.references[0],parts=[{type:'text',text:'保留 @普通文字 '},{type:'reference',referenceId:ref.id},
    {type:'text',text:' 中间 '},{type:'reference',referenceId:ref.id}];
  value.references=[];
  assert.deepEqual(model.cleanPrompt(parts,value),[{type:'text',text:'保留 @普通文字  中间 '}]);
  const retained=model.retainPrompt([{type:'text',text:'前'},{type:'reference',referenceId:ref.id},{type:'text',text:'后'}],new Set(),{start:2,end:2});
  assert.deepEqual(retained,{promptParts:[{type:'text',text:'前后'}],caret:{start:1,end:1}});
});

test('visible mention triggers use ordinary text and one logical unit for reference chips',()=>{
  const reference={type:'reference',referenceId:fixture.references[0].id};
  const parts=[{type:'text',text:'前@'},reference,{type:'text',text:'@后'}];
  assert.equal(model.promptMention(parts,{start:0,end:0}),null);
  assert.equal(model.promptMention(parts,{start:1,end:2}),null);
  assert.equal(model.promptMention(parts,{start:3,end:3}),null);
  assert.deepEqual(model.promptMention(parts,{start:4,end:4}),model.promptInsertion(parts,{start:3,end:4},'mention'));
  const intent=model.promptMention(parts,{start:2,end:2});
  assert.equal(intent.start,1);assert.equal(intent.end,2);
  const result=model.applyPromptReference(parts,reference.referenceId,intent);
  assert.deepEqual(result.promptParts,[{type:'text',text:'前'},reference,reference,{type:'text',text:'@后'}]);
  assert.deepEqual(result.caret,{start:2,end:2});
  assert.equal(model.applyPromptReference([{type:'text',text:'另一份@草稿'}],reference.referenceId,intent),null);
  assert.equal(model.applyPromptReference(parts,reference.referenceId,{...intent,start:0,end:1}),null);
  const button=model.promptInsertion([{type:'text',text:'@后'}],{start:1,end:1});
  assert.deepEqual(model.applyPromptReference([{type:'text',text:'@后'}],reference.referenceId,button).promptParts,
    [{type:'text',text:'@'},reference,{type:'text',text:'后'}]);
});

test('mention caret and text survive draft reload without a second insertion continuation',()=>{
  const data=new Map(),storage={getItem:key=>data.get(key)??null,setItem:(key,value)=>data.set(key,value),removeItem:key=>data.delete(key)};
  const value=config(),draft=model.newGenerationDraft(value),store=new model.GenerationDraftStore('/mention',value.projectId,storage);
  draft.values.promptParts=[{type:'text',text:'前@后'}];draft.caret={start:2,end:2};draft.status='dirty';
  store.write(node.id,draft);
  const restored=store.read(node.id),intent=model.promptMention(restored.values.promptParts,restored.caret);
  assert.deepEqual(restored.values.promptParts,[{type:'text',text:'前@后'}]);
  assert.deepEqual(model.applyPromptReference(restored.values.promptParts,fixture.references[0].id,intent).caret,{start:2,end:2});
  assert.equal('referenceInsertions' in restored,false);
  assert.equal(value.spec.promptParts.some(part=>part.type==='text'&&part.text==='前@后'),false);
});

test('backend JSON object key ordering does not create a false unsaved state',()=>{
  const value=config(),draft=model.newGenerationDraft(value);
  value.spec.promptParts=[{text:'已保存',type:'text'}];draft.values.promptParts=[{type:'text',text:'已保存'}];
  assert.equal(model.draftDirty(draft),false);
  draft.values.parameters={nested:{b:true,a:1}};value.spec.parameters={nested:{a:1,b:true}};
  assert.equal(model.draftDirty(draft),false);
  draft.values.parameters.nested.b=1;assert.equal(model.draftDirty(draft),true);
});

test('only exact confirmed own revisions bridge a dirty baseline; unrelated external writes do not',()=>{
  const base=config(),next=config(),revision=base.spec.revision+1;
  next.spec.revision=revision;next.expectedVersions[1].revision=revision;
  const command={projectId:base.projectId,expectedVersions:base.expectedVersions};
  const receipt={outcome:'applied',changes:[{objectType:'generation_spec',id:base.spec.id,revision,action:'updated'}]};
  assert.equal(model.receiptBridges(base,next,command,receipt),true);
  const external=structuredClone(next);external.spec.revision++;external.expectedVersions[1].revision++;
  assert.equal(model.receiptBridges(base,external,command,receipt),false);
  const stale=structuredClone(command);stale.expectedVersions[0].revision--;
  assert.equal(model.receiptBridges(base,next,stale,receipt),false);
  assert.equal(base.spec.revision,revision-1);
});

test('device drafts survive project/root switches and preserve original unknown operation',()=>{
  const data=new Map(),storage={getItem:key=>data.get(key)??null,setItem:(key,value)=>data.set(key,value),removeItem:key=>data.delete(key)};
  const value=config(),draft=model.newGenerationDraft(value),store=new model.GenerationDraftStore('/one',value.projectId,storage);
  draft.values.promptParts=[{type:'text',text:'未保存正文'}];draft.status='dirty';store.write(node.id,draft);
  assert.equal(new model.GenerationDraftStore('/two',value.projectId,storage).read(node.id),null);
  assert.equal(store.read(node.id).values.promptParts[0].text,'未保存正文');
  draft.submitted={contractVersion:1,projectId:value.projectId,operationId:'10000000-0000-4000-8000-000000000111',command:'generation.save',
    expectedVersions:value.expectedVersions,payload:{nodeId:node.id,specId:spec.id,...draft.values}};
  draft.status='saving';store.write(node.id,draft);
  const restored=store.read(node.id);assert.equal(restored.status,'unknown');assert.deepEqual(restored.submitted,draft.submitted);
  const [key,raw]=[...data][0],crossed=JSON.parse(raw);crossed.base.nodeId='10000000-0000-4000-8000-000000000112';storage.setItem(key,JSON.stringify(crossed));
  assert.throws(()=>store.read(node.id),/不匹配/);assert.ok(storage.getItem(key));
});

test('floating panel follows world movement and zoom; expanded center uses the entire canvas viewport',()=>{
  const node={x:650,y:150,width:300,height:332},canvas={x:10,y:20,width:1800,height:1200};
  for(const zoom of [.5,1]){
    const normal=model.generationPlacement(node,{x:5,y:6,zoom},canvas,false);
    assert.equal(normal.scale,zoom);assert.equal(normal.width,720);
    assert.equal(normal.left,10+5+(800-360)*zoom);
    assert.equal(normal.top,20+6+500*zoom);
    const expanded=model.generationPlacement(node,{x:9999,y:-9999,zoom},canvas,true);
    assert.equal(expanded.left+expanded.width*zoom/2,910);
    assert.equal(expanded.top+expanded.height*zoom/2,620);
  }
});

test('normal panel keeps its node anchor and size outside the viewport; expanded panel still fits',()=>{
  const canvas={x:4,y:8,width:320,height:240};
  for(const zoom of [.1,.5,1,2,4]){
    const node={x:99999,y:-99999,width:300,height:332},viewport={x:0,y:0,zoom};
    const normal=model.generationPlacement(node,viewport,canvas,false);
    assert.equal(normal.width,720);assert.equal(normal.height,280);
    assert.equal(normal.left,4+(99999+150-360)*zoom);
    assert.equal(normal.top,8+(-99999+332+18)*zoom);
    const result=model.generationPlacement(node,viewport,canvas,true);
    assert.ok(result.left>=20&&result.top>=24);
    assert.ok(result.left+result.width*zoom<=308+1e-6);
    assert.ok(result.top+result.height*zoom<=232+1e-6);
  }
});

test('only expanded centering depends on the assistant-visible region',()=>{
  const node={x:650,y:150,width:300,height:332},canvas={x:10,y:20,width:1800,height:1200};
  const visible={...canvas,width:1100},viewport={x:5,y:6,zoom:1};
  assert.deepEqual(model.generationPlacement(node,viewport,canvas,false,visible),model.generationPlacement(node,viewport,canvas,false));
  const result=model.generationPlacement(node,viewport,canvas,true,visible);
  assert.equal(result.left+result.width/2,560);assert.equal(result.top+result.height/2,620);
});

test('reference picker floats above the composer, aligned left and using the same canvas scale',()=>{
  const canvas={x:10,y:20,width:1600,height:1000};
  for(const scale of [.5,1]){
    const panel={x:300,y:600,width:640*scale,height:250*scale};
    const result=model.referencePickerPlacement(panel,canvas,scale);
    assert.equal(result.side,'above');assert.equal(result.left,panel.x);
    assert.equal(result.width,460);assert.equal(result.height,420);assert.equal(result.scale,scale);
    assert.equal(result.top+result.height*scale,panel.y-12*scale);
  }
  const shortened=model.referencePickerPlacement({x:300,y:300,width:640,height:250},canvas,1);
  assert.equal(shortened.side,'above');assert.ok(shortened.height<420&&shortened.height>=170);
});

test('reference picker moves to an available side and fits the viewport when no adjacent space remains',()=>{
  const canvas={x:0,y:0,width:1600,height:1000};
  assert.equal(model.referencePickerPlacement({x:180,y:25,width:640,height:250},canvas,1).side,'right');
  assert.equal(model.referencePickerPlacement({x:800,y:25,width:640,height:250},canvas,1).side,'left');
  for(const scale of [.1,.5,1,2,4]){
    const bounds={x:0,y:0,width:320,height:240};
    const result=model.referencePickerPlacement({x:16,y:16,width:288,height:208},bounds,scale);
    assert.ok(result.left>=16&&result.top>=16);
    assert.ok(result.left+result.width*scale<=304+1e-6);
    assert.ok(result.top+result.height*scale<=224+1e-6);
  }
});

test('result adoption rebases unchanged input while changed config, lock and self reference still conflict',()=>{
  const base=config();base.references=[];base.node.binding={role:'empty',generationSpecId:base.spec.id};
  const next=structuredClone(base);next.changeCursor++;next.node.revision++;
  next.node.currentResultVersionId='10000000-0000-4000-8000-000000000099';next.node.selectionRevision++;
  next.node.updatedAt='2026-11-17T12:00:00Z';next.node.binding.role='generation';
  assert.equal(model.resultOnlyBaselineChange(base,next),true);
  for(const mutate of [v=>v.spec.revision++,v=>v.spec.promptParts=[{type:'text',text:'并发修改'}],
    v=>v.node.locked=true,v=>v.node.title='重命名',v=>v.node.binding={role:'asset',generationSpecId:base.spec.id},
    v=>v.references=[{...fixture.references[0],sourceNodeId:base.nodeId}]]){
    const changed=structuredClone(next);mutate(changed);assert.equal(model.resultOnlyBaselineChange(base,changed),false);
  }
  const older=structuredClone(next);older.changeCursor=base.changeCursor-1;
  assert.equal(model.resultOnlyBaselineChange(base,older),false);
});
