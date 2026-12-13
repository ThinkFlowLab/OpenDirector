const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const html=fs.readFileSync(path.resolve(__dirname,'../../../tests/fixtures/harmony/stage/rawfile/probe/index.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
function page(){
 const elements=new Map(),calls=[];let poll,reply={running:false,result:{ok:true}};
 const element=id=>{if(!elements.has(id))elements.set(id,{disabled:true,checked:true,textContent:'',className:''});return elements.get(id)};
 const bridge={start:network=>{calls.push(['basic',network]);return 'started'},agentStart:()=>{calls.push(['agent']);return 'started'},cancel:()=>calls.push(['cancel']),read:()=>JSON.stringify(reply)};
 vm.runInNewContext(script,{document:{getElementById:element},navigator:{userAgent:'fixture',clipboard:{writeText:async()=>{}}},
  window:{addEventListener:()=>{}},OpenDirectorRuntime:bridge,setTimeout:fn=>fn(),setInterval:fn=>{poll=fn;return 1},clearInterval:()=>{}});
 return {element,calls,poll:()=>poll(),reply:value=>reply=value};
}
test('Agent button uses the fixed Agent check, not the public-network option',()=>{
 const p=page();p.element('agent-run').onclick();assert.deepEqual(p.calls,[['agent']]);
 assert.equal(p.element('run').disabled,true);assert.equal(p.element('agent-run').disabled,true);assert.equal(p.element('cancel').disabled,false);
});
test('ordinary foundation check remains independently available',()=>{
 const p=page();p.element('network').checked=false;p.element('run').onclick();assert.deepEqual(p.calls,[['basic',false]]);
});
test('completion restores both buttons and exposes the actual report',()=>{
 const p=page();p.element('agent-run').onclick();p.reply({running:false,result:{ok:true,output:'actual fixture result'}});p.poll();
 assert.equal(p.element('run').disabled,false);assert.equal(p.element('agent-run').disabled,false);
 assert.equal(p.element('copy').disabled,false);assert.match(p.element('output').textContent,/actual fixture result/);
});
test('stop is wired and failed checks remain visible',()=>{
 const p=page();p.element('agent-run').onclick();p.element('cancel').onclick();assert.deepEqual(p.calls,[['agent'],['cancel']]);
 p.reply({running:false,result:{ok:false,output:'dependency failed'}});p.poll();
 assert.equal(p.element('status').className,'fail');assert.match(p.element('output').textContent,/dependency failed/);
});
test('wheel script data stays inert while unsupported spread and symlinks are refused',()=>{
 const {checkWheelMember}=require('../../../apps/harmony/scripts/prepare-runtime.cjs');
 assert.doesNotThrow(()=>checkWheelMember({name:'fixture.data/scripts/example.py',attrs:0}));
 assert.throws(()=>checkWheelMember({name:'fixture.data/purelib/package.py',attrs:0}),/Unsupported wheel spread scheme/);
 assert.throws(()=>checkWheelMember({name:'fixture/link',attrs:0o120777<<16}),/Symlink wheel entry/);
});
