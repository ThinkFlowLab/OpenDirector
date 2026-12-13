import {useEffect,useRef,useState} from 'react';
import type {MotionCompiledProgram} from '@opendirector/contracts';
import {createMotionPainter,motionStructureKey} from './renderer';
import {loadMotionResources} from './resources';
import type {MotionPreviewSource} from './previewSource';

/** Shared preview/editor surface. Pose-only projections retain decoded resources. */
export function MotionSurface({projectId,program,frame,onReady,onFailure,maxDimension,focusLayerId,source}:{projectId?:string;source?:MotionPreviewSource;program:MotionCompiledProgram;frame:number;maxDimension?:number;focusLayerId?:string|null;
  onReady?:()=>void;onFailure?:(error:unknown)=>void}){
  const canvas=useRef<HTMLCanvasElement>(null),painter=useRef<ReturnType<typeof createMotionPainter>|null>(null);
  const latest=useRef({frame,onReady,onFailure});latest.current={frame,onReady,onFailure};
  const [resources,setResources]=useState<{key:string;value:Awaited<ReturnType<typeof loadMotionResources>>}|null>(null);
  const resourceKey=JSON.stringify([source?.key,projectId,program.resources,program.fontFingerprint,program.calls.some(call=>call.op==='viewport')]);
  const scale=maxDimension?Math.min(1,maxDimension/Math.max(program.scene.width,program.scene.height)):1;
  const width=Math.max(1,Math.round(program.scene.width*scale)),height=Math.max(1,Math.round(program.scene.height*scale));
  const structureKey=motionStructureKey(program);
  useEffect(()=>{
    const abort=new AbortController();let owned:Awaited<ReturnType<typeof loadMotionResources>>|null=null;
    void loadMotionResources(projectId??'',program,abort.signal,undefined,source?.readResource).then(value=>{
      if(abort.signal.aborted){value.dispose();return}
      owned=value;setResources({key:resourceKey,value});
    }).catch(error=>{if(!abort.signal.aborted)latest.current.onFailure?.(error)});
    return()=>{abort.abort();owned?.dispose()};
  },[resourceKey]);
  useEffect(()=>{
    if(!resources||resources.key!==resourceKey)return;
    let owned:ReturnType<typeof createMotionPainter>|null=null;
    try{owned=createMotionPainter(canvas.current!,program,resources.value.images);painter.current=owned}
    catch(error){latest.current.onFailure?.(error)}
    return()=>{owned?.dispose();if(painter.current===owned)painter.current=null};
  },[program.calls,structureKey,resources,resourceKey,width,height]);
  useEffect(()=>{
    if(!resources||resources.key!==resourceKey||!painter.current)return;
    try{painter.current.updateScene(program.scene);painter.current.draw(frame,{focusLayerId});latest.current.onReady?.()}
    catch(error){latest.current.onFailure?.(error)}
  },[program,frame,resources,resourceKey,width,height,focusLayerId]);
  return <canvas ref={canvas} width={width} height={height} aria-label="动效画面" data-motion-frame={frame}
    data-motion-focus={focusLayerId??undefined}
    style={{display:'block',width:'100%',height:'100%',objectFit:'contain',aspectRatio:`${program.scene.width}/${program.scene.height}`}}/>;
}
