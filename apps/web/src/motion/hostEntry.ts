/** Application-owned frame endpoint. Both native ArkWeb and desktop Chromium load this bundle. */
import type {MotionCompiledProgram} from '@opendirector/contracts';
import {createMotionPainter,MotionDiagnostic} from './renderer';
import {loadMotionResources} from './resources';

type Input={protocol:1;jobId:string;executionId:string;projectId:string;fingerprint:string;program:MotionCompiledProgram;
  width:number;height:number;resources:Record<string,string>;font?:string|null};
let parts:string[]=[],length=0,input:Input|null=null,generation=0,phase='empty',error='',frame=-1,pngFingerprint='';
let resources:Awaited<ReturnType<typeof loadMotionResources>>|null=null,painter:ReturnType<typeof createMotionPainter>|null=null;
let bytes:Uint8Array|null=null,abort=new AbortController();
let metrics={drawMilliseconds:0,pngMilliseconds:0,hashMilliseconds:0};
let diagnostic:{stage:string;code:string;message:string;layerId?:string;frame?:number;resourceId?:string}|null=null;
const canvas=document.createElement('canvas');document.body.append(canvas);
function finish(){generation++;abort.abort();abort=new AbortController();painter?.dispose();painter=null;resources?.dispose();resources=null;
  parts=[];length=0;input=null;bytes=null;frame=-1;phase='empty';error='';diagnostic=null;pngFingerprint='';canvas.width=1;canvas.height=1;return true}
function fail(e:unknown){error=e instanceof Error?e.message:String(e);
  diagnostic=e instanceof MotionDiagnostic?{stage:e.stage,code:e.code,message:error,...e.detail}:
    {stage:phase==='preparing'?'resource':'draw',code:'MOTION_HOST_FAILED',message:error};phase='error';bytes=null}
async function prepareInput(token:number){
  let owned:Awaited<ReturnType<typeof loadMotionResources>>|null=null;
  try{
    const value=JSON.parse(parts.join('')) as Input;parts=[];
    if(value.protocol!==1||value.program.rendererVersion!=='motion-2d-v1'||!Number.isInteger(value.width)||!Number.isInteger(value.height)
      ||value.width<16||value.height<16||value.width>4096||value.height>4096||value.width*value.height>8294400)
      throw Error('正式供帧输入或尺寸不支持。');
    input=value;canvas.width=value.width;canvas.height=value.height;
    const decode=(raw:string)=>Uint8Array.from(atob(raw),c=>c.charCodeAt(0));
    owned=await loadMotionResources(value.projectId,value.program,abort.signal,undefined,async ref=>{
      const raw=value.resources[ref.assetId];if(typeof raw!=='string')throw Error('固定资源未交付。');
      const binary=atob(raw),data=Uint8Array.from(binary,c=>c.charCodeAt(0));return new Response(data);
    },async()=>{if(!value.font)throw Error('固定字体未交付。');return decode(value.font)});
    if(token!==generation){owned.dispose();return}
    resources=owned;painter=createMotionPainter(canvas,value.program,owned.images);phase='ready';
  }catch(e){owned?.dispose();if(token===generation)fail(e)}
}
async function draw(n:number,token:number){
  try{
    const started=performance.now();
    painter!.draw(n);
    const painted=performance.now();
    const blob=await new Promise<Blob>((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('PNG 编码失败。')),'image/png'));
    const result=new Uint8Array(await blob.arrayBuffer());if(token!==generation)return;
    const encoded=performance.now();
    if(result.length>32*1024*1024)throw Error('单帧 PNG 超过传输预算。');
    const digest=await crypto.subtle.digest('SHA-256',result);if(token!==generation)return;
    metrics={drawMilliseconds:painted-started,pngMilliseconds:encoded-painted,hashMilliseconds:performance.now()-encoded};
    pngFingerprint='sha256:'+Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');bytes=result;phase='frame';
  }catch(e){if(token===generation)fail(e)}
}
const api={
  begin(){finish();phase='receiving';return true},
  append(part:string){if(phase!=='receiving'||typeof part!=='string'||part.length>262144||length+part.length>128*1024*1024)return false;
    length+=part.length;parts.push(part);return true},
  commit(){if(phase!=='receiving')return false;phase='preparing';void prepareInput(generation);return true},
  prepare(n:number){if(phase!=='ready'||!painter||!Number.isInteger(n))return false;frame=n;phase='drawing';void draw(n,generation);return true},
  state(){return JSON.stringify({phase,error,diagnostic,jobId:input?.jobId,executionId:input?.executionId,fingerprint:input?.fingerprint,frame,size:bytes?.length??0,pngFingerprint,metrics})},
  chunk(offset:number,count:number){if(phase!=='frame'||!bytes||!Number.isInteger(offset)||!Number.isInteger(count)||count<1||count>262144||offset<0||offset+count>bytes.length)return new ArrayBuffer(0);
    return bytes.slice(offset,offset+count).buffer},
  base64(){if(phase!=='frame'||!bytes)return '';let raw='';for(let i=0;i<bytes.length;i+=32768)raw+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(raw)},
  release(n:number){if(phase!=='frame'||n!==frame)return false;bytes=null;phase='ready';return true},finish,
};
(window as unknown as {opendirectorMotionFrames:typeof api}).opendirectorMotionFrames=api;
window.addEventListener('pagehide',finish);
