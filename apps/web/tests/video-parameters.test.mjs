import {test} from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {build} from 'vite';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve(import.meta.dirname,'../src/workbench/videoParameters.ts'),formats:['es']}}});
const output=(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk');
const model=await import('data:text/javascript;base64,'+Buffer.from(output.code).toString('base64'));
test('adapter options normalize model/mode changes without discarding other selections',()=>{
  const schema={properties:{ratio:{enum:['adaptive']},resolution:{enum:['480P','768P']},duration:{minimum:5,maximum:15}}};
  const values={ratio:'16:9',resolution:'2K',duration:4,mode:'frames',aigc_watermark:false};
  const defaults={ratio:'adaptive',resolution:'768P',duration:5};
  assert.deepEqual(model.normalizeVideoParameters(values,schema,defaults),{...values,...defaults});
  assert.deepEqual(values,{ratio:'16:9',resolution:'2K',duration:4,mode:'frames',aigc_watermark:false});
  const valid={...values,ratio:'adaptive',resolution:'480P',duration:12};
  assert.deepEqual(model.normalizeVideoParameters(valid,schema,defaults),valid);
  assert.deepEqual(model.videoDurations(schema),Array.from({length:11},(_,i)=>String(i+5)));
});
