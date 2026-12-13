/** Offline parity oracle using the production GSAP evaluator; never renders. */
import {build} from 'vite';
import {resolve} from 'node:path';
let input='';for await(const chunk of process.stdin)input+=chunk;
const output=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:resolve('apps/web/src/motion/renderer.ts'),formats:['es']}}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(v=>v.type==='chunk');
const {createMotionEvaluator,motionProbeFrames}=await import('data:text/javascript;base64,'+Buffer.from(chunk.code).toString('base64'));
const result=JSON.parse(input).map(({program,frames})=>{
 const evaluator=createMotionEvaluator(program);
 try{return {probes:motionProbeFrames(program),frames:frames.map(f=>evaluator.at(f).map(v=>({id:v.layer.id,active:v.active,localTicks:v.localTicks,opacity:v.opacity,matrix:v.matrix})))}}
 finally{evaluator.dispose()}
});
process.stdout.write(JSON.stringify(result));
