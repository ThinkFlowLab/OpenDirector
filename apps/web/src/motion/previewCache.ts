import type {MotionCompiledProgram,ProjectAsset} from '@opendirector/contracts';
import {projectMotionSource,type MotionPreviewSource} from './previewSource';
import {createMotionEvaluator,createMotionPainter,motionProbeFrames} from './renderer';
import {loadMotionResources} from './resources';

export interface MotionPoster {url:string;frame:number;program:MotionCompiledProgram}
interface Entry {key:string;users:number;abort:AbortController;pending:boolean;bytes:number;value?:MotionPoster;task:Promise<MotionPoster>}
const entries=new Map<string,Entry>(),maximumEntries=24,maximumBytes=16*1024*1024;
type Work={signal:AbortSignal;run:()=>void;cancel:()=>void};
const queue:Work[]=[];let running=0;
function drain(){while(running<2&&queue.length){const work=queue.shift()!;work.signal.removeEventListener('abort',work.cancel);if(!work.signal.aborted){running++;work.run()}}}
function queued<T>(signal:AbortSignal,read:()=>Promise<T>):Promise<T>{
  return new Promise((resolve,reject)=>{
    const work:Work={signal,run:()=>{void read().then(resolve,reject).finally(()=>{running--;drain()})},cancel:()=>{
      const index=queue.indexOf(work);if(index>=0)queue.splice(index,1);reject(signal.reason);
    }};
    if(signal.aborted){reject(signal.reason);return}
    signal.addEventListener('abort',work.cancel,{once:true});queue.push(work);drain();
  });
}
function remove(entry:Entry){if(entries.get(entry.key)!==entry)return;entries.delete(entry.key);entry.abort.abort();if(entry.value)URL.revokeObjectURL(entry.value.url)}
function trim(){
  let bytes=[...entries.values()].reduce((sum,e)=>sum+e.bytes,0);
  for(const entry of entries.values()){
    if(entries.size<=maximumEntries&&bytes<=maximumBytes)break;
    if(!entry.users&&!entry.pending){bytes-=entry.bytes;remove(entry)}
  }
}
/** Prefer the midpoint; use a bounded representative frame if the midpoint is empty. */
export function motionPosterFrame(program:MotionCompiledProgram){
  const count=Math.round(program.scene.duration/program.scene.ticksPerSecond*program.scene.frameRate.numerator);
  const evaluator=createMotionEvaluator(program);
  try{
    const frames=[Math.floor((count-1)/2),...motionProbeFrames(program,12)];
    return frames.find(frame=>evaluator.at(frame).some(layer=>layer.active&&layer.opacity>.05&&
      program.calls.some(call=>call.args[0]===layer.layer.id&&call.op!=='tween')))??0;
  }finally{evaluator.dispose()}
}
async function build(source:MotionPreviewSource,signal:AbortSignal):Promise<MotionPoster>{
  const program=await source.readProgram(signal);signal.throwIfAborted();
  const resources=await loadMotionResources(source.projectId??'',program,signal,undefined,source.readResource),canvas=document.createElement('canvas');
  let painter:ReturnType<typeof createMotionPainter>|undefined;
  try{
    const scale=Math.min(1,512/Math.max(program.scene.width,program.scene.height));
    canvas.width=Math.max(1,Math.round(program.scene.width*scale));canvas.height=Math.max(1,Math.round(program.scene.height*scale));
    painter=createMotionPainter(canvas,program,resources.images);const frame=motionPosterFrame(program);painter.draw(frame);
    const blob=await new Promise<Blob>((resolve,reject)=>canvas.toBlob(value=>value?resolve(value):reject(Error('动效封面无法绘制。')),'image/png'));
    signal.throwIfAborted();return {url:URL.createObjectURL(blob),frame,program};
  }finally{painter?.dispose();resources.dispose();canvas.width=canvas.height=0}
}
/** Reference-counted cover work: the last detached owner cancels loading and releases late images. */
export function acquireMotionPoster(asset:ProjectAsset,dependencies=''){return acquireMotionSourcePoster(projectMotionSource(asset),dependencies)}
export function acquireMotionSourcePoster(source:MotionPreviewSource,dependencies=''){
  const key=[source.key,'motion-2d-v1','512',dependencies].join('|');
  let entry=entries.get(key);
  if(!entry){
    const abort=new AbortController();
    entry={key,users:0,abort,pending:true,bytes:0,task:null!};const own=entry;
    entry.task=queued(abort.signal,()=>build(source,abort.signal)).then(value=>{
      if(abort.signal.aborted){URL.revokeObjectURL(value.url);abort.signal.throwIfAborted()}
      own.value=value;own.bytes=JSON.stringify(value.program).length*2+512*512*4;return value;
    }).catch(error=>{remove(own);throw error}).finally(()=>{own.pending=false;trim()});
    entries.set(key,entry);
  }else{entries.delete(key);entries.set(key,entry)}
  entry.users++;let released=false;const own=entry;
  return {task:entry.task,release(){if(released)return;released=true;own.users--;if(!own.users&&own.pending)remove(own);trim()}};
}
