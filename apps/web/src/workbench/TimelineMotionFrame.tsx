import {memo,useEffect,useRef} from 'react';
import type {CanvasTimelinePlan} from '@opendirector/contracts';
import {readMotionAsset} from '../client/motion';
import {loadMotionResources} from '../motion/resources';
import {createMotionPainter} from '../motion/renderer';
import {FRAME} from './timelineEditorModel';
import {motionPlacement} from './timelineMotionGeometry';

type Motion=CanvasTimelinePlan['motion'][number];
export interface MotionFrameEntry {ready:boolean;error?:string;show:(row:Motion,tick:number,output:CanvasTimelinePlan['output'])=>void;hide:()=>void}
/** A bounded preloaded drawing surface, driven exclusively by the main timeline clock. */
export const TimelineMotionFrame=memo(function TimelineMotionFrame({projectId,row,register,wake}:{projectId:string;row:Motion;register:(id:string,entry:MotionFrameEntry|null)=>void;wake:()=>void}){
  const canvas=useRef<HTMLCanvasElement>(null);
  useEffect(()=>{
    const abort=new AbortController(),el=canvas.current!;let painter:ReturnType<typeof createMotionPainter>|null=null,resources:Awaited<ReturnType<typeof loadMotionResources>>|null=null;
    const entry:MotionFrameEntry={ready:false,hide:()=>{el.style.visibility='hidden'},show:(clip,tick,output)=>{
      const frame=Math.floor((clip.sourceIn+tick-clip.start)/FRAME),box=motionPlacement(clip.width,clip.height,clip.transform);
      painter!.draw(frame);el.dataset.motionFrame=String(frame);el.dataset.motionClip=clip.clipId;
      Object.assign(el.style,{left:`${box.x/output.width*100}%`,top:`${box.y/output.height*100}%`,width:`${box.width/output.width*100}%`,height:`${box.height/output.height*100}%`,visibility:'visible'});
    }};
    register(row.assetId,entry);
    void (async()=>{
      const program=await readMotionAsset({id:row.assetId,projectId,kind:'motion',fingerprint:row.fingerprint},abort.signal);
      if(program.scene.width!==row.width||program.scene.height!==row.height)throw Error('固定分镜尺寸与时间线计划不符。');
      const loaded=await loadMotionResources(projectId,program,abort.signal);
      if(abort.signal.aborted){loaded.dispose();return}resources=loaded;
      // Preview resolution may be reduced; the stored logical frame is unchanged.
      const scale=Math.min(1,960/Math.max(row.width,row.height));el.width=Math.max(1,Math.round(row.width*scale));el.height=Math.max(1,Math.round(row.height*scale));
      painter=createMotionPainter(el,program,loaded.images);entry.ready=true;wake();
    })().catch(e=>{if(!abort.signal.aborted){entry.error=e instanceof Error?e.message:'动效资源无法读取。';wake()}});
    return()=>{abort.abort();painter?.dispose();resources?.dispose();el.width=el.height=0;register(row.assetId,null)};
  },[projectId,row.assetId,row.fingerprint,register,wake]);
  return <canvas ref={canvas} className="timeline-motion-frame" aria-label="时间线动效画面" data-motion-asset={row.assetId} style={{position:'absolute',visibility:'hidden',pointerEvents:'none'}}/>;
});
