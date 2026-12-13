const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {stripTypeScriptTypes}=require('node:module');
const source=fs.readFileSync(path.resolve(__dirname,'../../../apps/harmony/entry/src/main/ets/services/MotionFrameState.ets'),'utf8');
const code=stripTypeScriptTypes(source,{mode:'transform'}).replace(/^export /gm,'');
const decode=vm.runInNewContext(code+';motionFrameStateJson');
test('native ArkWeb string envelope preserves the ready identity and metrics',()=>{
  const state={phase:'ready',jobId:'job',executionId:'execution',fingerprint:'sha256:fixed',metrics:{pngMilliseconds:1.5}};
  const json=JSON.stringify(state);
  assert.deepEqual(JSON.parse(decode(JSON.stringify(json))),state);
  assert.deepEqual(JSON.parse(decode(json)),state);
});
test('native quoting preserves error diagnostics with Chinese and quotes',()=>{
  const state={phase:'error',error:'图层 "标题" 无法绘制',diagnostic:{code:'MOTION_RESOURCE_FAILED',resourceId:'logo'}};
  assert.deepEqual(JSON.parse(decode(JSON.stringify(JSON.stringify(state)))),state);
});
test('non-object, repeated envelope and oversized state fail instead of waiting forever',()=>{
  for(const value of ['', 'null','[]','1',JSON.stringify('null'),JSON.stringify(JSON.stringify('{}')),'x'.repeat(65537)]){
    assert.throws(()=>decode(value));
  }
});
