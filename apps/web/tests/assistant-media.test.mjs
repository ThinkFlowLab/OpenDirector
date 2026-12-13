import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
const out=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/assistantMedia.ts'),formats:['es']}}});
const chunk=(Array.isArray(out)?out[0]:out).output.find(c=>c.type==='chunk');
const m=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const cap=(status,adapter=true,model=status)=>({status,adapter,model,scope:status==='unsupported'?'none':'visual'});
test('reference notes distinguish supported, unknown and unimplemented media without promising sound understanding',()=>{
 const inputs={image:cap('verified'),video:cap('verified'),audio:cap('unsupported',false,'unknown')};
 assert.equal(m.referenceReadNote('image',true,inputs),'图片内容');
 assert.match(m.referenceReadNote('video',true,inputs),/视频画面.*不含声音理解/);
 assert.match(m.referenceReadNote('audio',true,inputs),/仅节点信息.*暂未接通/);
 assert.match(m.referenceReadNote('video',true,{...inputs,video:cap('unknown')}),/模型能力待确认/);
 assert.match(m.referenceInputScope('video',true,inputs),/真实视频.*不理解音轨/);
 assert.match(m.referenceInputScope('audio',true,inputs),/仅提供节点信息/);
});
test('empty references and absent model bindings do not advertise media delivery',()=>{
 const inputs={image:cap('verified'),video:cap('verified'),audio:cap('unsupported',false)};
 for(const kind of ['image','video','audio']){
   assert.match(m.referenceReadNote(kind,false,inputs),/尚未就绪/);
   assert.match(m.referenceInputScope(kind,false,inputs),/仅提供节点信息/);
   assert.match(m.referenceReadNote(kind,true),/选择模型/);
 }
 assert.match(m.referenceReadNote('timeline',true,inputs),/仅节点信息/);
 assert.equal(m.referenceReadNote('text',true,inputs),'文本内容');
 assert.equal(m.referenceReadNote('motion',true,inputs),'动效节点信息（暂不读取分镜内容）');
 assert.equal(m.referenceInputScope('motion',true,inputs),'动效参考仅提供节点信息，暂不读取分镜代码或渲染画面。');
 assert.match(m.referenceReadNote('motion',false,inputs),/尚未就绪.*节点信息/);
});
