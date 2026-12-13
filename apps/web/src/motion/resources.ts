import type {MotionCompiledProgram} from '@opendirector/contracts';
import {assetContentUrl,sessionFetch} from '../client/local';
import {MotionDiagnostic} from './renderer';
import {acquireSpatialSession} from './spatialSessions';

const fonts=new Map<string,{users:number;face:Promise<FontFace>;abort:AbortController}>();

/** Decode/font promises are not abortable themselves; release any late decoded image. */
function interruptible<T>(task:Promise<T>,signal:AbortSignal,onLate?:(value:T)=>void):Promise<T>{
  return new Promise((resolve,reject)=>{
    const stop=()=>{signal.removeEventListener('abort',stop);reject(signal.reason)};
    signal.addEventListener('abort',stop,{once:true});if(signal.aborted)stop();
    task.then(value=>{signal.removeEventListener('abort',stop);if(signal.aborted){onLate?.(value);reject(signal.reason)}else resolve(value)},
      error=>{signal.removeEventListener('abort',stop);reject(error)});
  });
}

/** Per-execution resource ownership. No model URL is accepted or fetched. */
export async function loadMotionResources(projectId:string,program:MotionCompiledProgram,parentSignal?:AbortSignal,
  limits={bytes:64*1024*1024,pixels:32*1024*1024,timeoutMs:15000},
  read?:(ref:MotionCompiledProgram['resources'][string],signal:AbortSignal)=>Promise<Response>,readFont?:()=>Promise<Uint8Array>){
  const controller=new AbortController(),images=new Map<string,CanvasImageSource>(),releases:Array<()=>void>=[];
  const abort=()=>controller.abort(parentSignal?.reason),timer=setTimeout(()=>controller.abort(new MotionDiagnostic('resource','MOTION_RESOURCE_TIMEOUT','动效资源准备超时。')),limits.timeoutMs);
  parentSignal?.addEventListener('abort',abort,{once:true});if(parentSignal?.aborted)abort();
  let disposed=false,totalBytes=0,totalPixels=0;
  const check=()=>controller.signal.throwIfAborted();
  function dispose(){if(disposed)return;disposed=true;controller.abort();for(const release of releases.splice(0))release();images.clear()}
  try{
    check();
    if(program.calls.some(call=>call.op==='viewport')){
      const release=await acquireSpatialSession(controller.signal);releases.push(release);check();
    }
    const cache=new Map<string,CanvasImageSource>();
    for(const [alias,ref] of Object.entries(program.resources)){
      check();const cached=cache.get(ref.assetId);if(cached){images.set(alias,cached);continue}
      try{
        const response=read?await read(ref,controller.signal):await sessionFetch(assetContentUrl(projectId,ref.assetId),{signal:controller.signal});
        if(!response.ok||!response.body)throw new Error('固定图片无法读取。');
        const reader=response.body.getReader(),parts:Uint8Array[]=[];
        try{while(true){const {done,value}=await reader.read();if(done)break;check();totalBytes+=value.byteLength;
          if(totalBytes>limits.bytes)throw new Error('动效资源超过本次加载预算。');parts.push(value)}}
        finally{await reader.cancel().catch(()=>{});reader.releaseLock()}
        const bytes=new Uint8Array(parts.reduce((sum,part)=>sum+part.byteLength,0));let at=0;
        for(const part of parts){bytes.set(part,at);at+=part.byteLength}
        const digest=await crypto.subtle.digest('SHA-256',bytes);check();
        const fingerprint='sha256:'+Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');
        if(fingerprint!==ref.fingerprint)throw new Error('固定图片指纹不匹配。');
        const blob=new Blob([bytes]);let image:CanvasImageSource,width:number,height:number;
        if(typeof createImageBitmap==='function'){
          const bitmap=await interruptible(createImageBitmap(blob),controller.signal,image=>image.close());releases.push(()=>bitmap.close());check();
          image=bitmap;width=bitmap.width;height=bitmap.height;
        }else{
          const element=new Image(),url=URL.createObjectURL(blob);
          releases.push(()=>{element.src='';URL.revokeObjectURL(url)});
          await new Promise<void>((resolve,reject)=>{
            const fail=()=>{clean();reject(controller.signal.reason??new Error('动效图片解码失败。'))};
            const clean=()=>{element.onload=null;element.onerror=null;controller.signal.removeEventListener('abort',fail)};
            element.onload=()=>{clean();resolve()};element.onerror=fail;
            controller.signal.addEventListener('abort',fail,{once:true});element.src=url;
          });check();image=element;width=element.naturalWidth;height=element.naturalHeight;
        }
        totalPixels+=width*height;if(!width||!height||totalPixels>limits.pixels)throw new Error('动效图片解码尺寸超过本次预算。');
        cache.set(ref.assetId,image);images.set(alias,image);
      }catch(error){check();throw new MotionDiagnostic('resource','MOTION_RESOURCE_FAILED',error instanceof Error?error.message:'动效资源无法加载。',{resourceId:alias})}
    }
    if(program.fontFingerprint){
      const fingerprint=program.fontFingerprint;
      let entry=fonts.get(fingerprint);
      if(!entry){
        const fontAbort=new AbortController(),fontTimer=setTimeout(()=>fontAbort.abort(),15000);
        const face=(async()=>{
          let raw:Uint8Array;
          if(readFont)raw=await readFont();
          else{
            const response=await sessionFetch('/api/v1/motion/font?fingerprint='+encodeURIComponent(fingerprint),{signal:fontAbort.signal});
            if(!response.ok)throw Error('固定动效字体不可用。');
            raw=new Uint8Array(await response.arrayBuffer());
          }
          if(raw.byteLength>32*1024*1024)throw Error('动效字体超过加载预算。');
          const digest=await crypto.subtle.digest('SHA-256',new Uint8Array(raw));
          if('sha256:'+Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('')!==fingerprint)throw Error('固定动效字体指纹不符。');
          return await new FontFace('OpenDirectorMotion',new Uint8Array(raw)).load();
        })().finally(()=>clearTimeout(fontTimer));
        entry={users:0,face,abort:fontAbort};fonts.set(fingerprint,entry);
      }
      const owned=entry;owned.users++;
      releases.push(()=>{owned.users--;if(!owned.users){owned.abort.abort();if(fonts.get(fingerprint)===owned)fonts.delete(fingerprint);void owned.face.then(face=>document.fonts.delete(face),()=>{})}});
      const face=await interruptible(owned.face,controller.signal);check();document.fonts.add(face);
    }
    if(typeof document!=='undefined'&&document.fonts){
      check();await interruptible(document.fonts.ready,controller.signal);check();
    }
    return {images,dispose};
  }catch(error){dispose();throw error}
  finally{clearTimeout(timer);parentSignal?.removeEventListener('abort',abort)}
}
