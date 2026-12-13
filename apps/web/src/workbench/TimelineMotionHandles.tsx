import {useRef,useSyncExternalStore,type PointerEvent} from 'react';
import type {CanvasTimelinePlan,CommandsTimelineOperation,ProjectAsset,ProjectTimelineMotionTransform} from '@opendirector/contracts';
import type {TimelinePosition} from './timelinePlayback';
import type {TimelineRow} from './timelineEditorModel';
import {motionGesture} from './timelineMotionGeometry';

export function TimelineMotionHandles({row,asset,output,position,blocked,pause,preview,commit}:{row:TimelineRow|undefined;asset?:ProjectAsset;output:CanvasTimelinePlan['output'];position:TimelinePosition;blocked:boolean;pause:()=>void;preview:(op:CommandsTimelineOperation|null)=>void;commit:(op:CommandsTimelineOperation)=>void}){
  const tick=useSyncExternalStore(position.subscribe,position.getSnapshot),drag=useRef<{x:number;y:number;ratioX:number;ratioY:number;pose:ProjectTimelineMotionTransform;corner?:readonly [number,number];op:CommandsTimelineOperation|null} |null>(null);
  if(blocked||row?.kind!=='motion'||!('transform' in row.clip)||asset?.kind!=='motion'||tick<row.start||tick>=row.end)return null;
  const clip=row.clip,meta=asset.metadata;
  function begin(e:PointerEvent<HTMLDivElement>){if(e.button!==0)return;e.preventDefault();e.stopPropagation();pause();
    const screen=e.currentTarget.closest('.timeline-screen')!.getBoundingClientRect(),corner=(e.target as HTMLElement).dataset.corner?.split(',').map(Number) as [number,number]|undefined;
    drag.current={x:e.clientX,y:e.clientY,ratioX:output.width/screen.width,ratioY:output.height/screen.height,pose:{...clip.transform},corner,op:null};e.currentTarget.setPointerCapture(e.pointerId);
  }
  function move(e:PointerEvent<HTMLDivElement>){const d=drag.current;if(!d)return;d.op={key:'transform',clipId:clip.id,transform:motionGesture(d.pose,meta.width,meta.height,(e.clientX-d.x)*d.ratioX,(e.clientY-d.y)*d.ratioY,d.corner)};preview(d.op)}
  function finish(e:PointerEvent<HTMLDivElement>,cancel=false){const d=drag.current;drag.current=null;if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId);preview(null);if(d?.op&&!cancel)commit(d.op)}
  return <div className="timeline-motion-handles" aria-label="动效整体变换" style={{left:`${clip.transform.x/output.width*100}%`,top:`${clip.transform.y/output.height*100}%`,width:`${meta.width*clip.transform.scale/output.width*100}%`,height:`${meta.height*clip.transform.scale/output.height*100}%`}}
    onPointerDown={begin} onPointerMove={move} onPointerUp={e=>finish(e)} onPointerCancel={e=>finish(e,true)} onLostPointerCapture={e=>{if(drag.current)finish(e,true)}}>
    {([[-1,-1],[1,-1],[-1,1],[1,1]] as const).map(c=><i key={c.join(',')} data-corner={c.join(',')} style={{left:c[0]<0?0:'100%',top:c[1]<0?0:'100%',cursor:c[0]===c[1]?'nwse-resize':'nesw-resize'}}/>)}
  </div>;
}
