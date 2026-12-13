import {gsap} from 'gsap';
import type {MotionCompiledProgram,MotionSpatialCamera,MotionSpatialObject} from '@opendirector/contracts';

export type SpatialValue=number|number[];
export type SpatialState={camera:MotionSpatialCamera;objects:Map<string,MotionSpatialObject & {progress?:number;brightness?:number;size?:number}>};
export function spatialDefinitions(program:MotionCompiledProgram){
  const views=new Map<string,{camera:MotionSpatialCamera;objects:Map<string,MotionSpatialObject>}>();
  for(const c of program.calls)if(c.op==='viewport')views.set(c.args[0] as string,{camera:structuredClone(c.args[1]) as MotionSpatialCamera,objects:new Map()});
  for(const c of program.calls)if(c.op==='object')views.get(c.args[0] as string)!.objects.set(c.args[1] as string,structuredClone(c.args[2]) as MotionSpatialObject);
  return views;
}

/** All properties are reconstructed from the source frame, including gaps. */
export function createSpatialEvaluator(program:MotionCompiledProgram){
  const views=spatialDefinitions(program);
  const segments=program.calls.filter(c=>c.op==='spatial').map(c=>{
    const [layer,target,property,from,to,start,end,ease]=c.args;
    return {layer:String(layer),target:String(target),property:String(property),from:from as SpatialValue,to:to as SpatialValue,
      start:Number(start),end:Number(end),ease:gsap.parseEase(String(ease))};
  }).sort((a,b)=>a.start-b.start);
  return (id:string,frame:number):SpatialState=>{
    const definition=views.get(id)!;
    const state:SpatialState={camera:structuredClone(definition.camera),objects:new Map([...definition.objects].map(([key,value])=>[key,structuredClone(value)]))};
    const seen=new Set<string>();
    for(const s of segments){
      if(s.layer!==id)continue;
      const key=s.target+'/'+s.property;
      if(frame<s.start&&seen.has(key))continue;
      const t=frame<s.start?0:s.ease(Math.min(1,(frame-s.start)/(s.end-s.start)));
      const value=Array.isArray(s.from)?s.from.map((v,i)=>v+((s.to as number[])[i]-v)*t):s.from+((s.to as number)-s.from)*t;
      const target=s.target==='camera'?state.camera:state.objects.get(s.target)!;
      const owner=s.target!=='camera'&&['position','rotation','scale'].includes(s.property)?(target as MotionSpatialObject).pose:target;
      (owner as unknown as Record<string,SpatialValue>)[s.property]=value;seen.add(key);
    }
    return state;
  };
}

/** Stable per-index samples; no state carries over between target frames. */
export function distributionPoint(type:string,size:readonly number[],index:number,count:number,seed:number):[number,number,number]{
  let state=(seed^Math.imul(index+1,0x9e3779b1))>>>0;
  const random=()=>{state=(Math.imul(state,1664525)+1013904223)>>>0;return state/4294967296};
  let x=0,y=0,z=0;
  if(type==='grid'){
    const columns=Math.ceil(Math.sqrt(count*size[0]/size[1])),rows=Math.ceil(count/columns);
    x=columns>1?index%columns/(columns-1)-.5:0;y=rows>1?Math.floor(index/columns)/(rows-1)-.5:0;z=(random()-.5)*.15;
  }else if(type==='ring'){
    const angle=index/count*Math.PI*2;x=Math.cos(angle)*.5;y=Math.sin(angle)*.5;z=(random()-.5)*.1;
  }else if(type==='sphere'){
    const azimuth=random()*Math.PI*2,cosine=random()*2-1,radius=Math.cbrt(random())*.5;
    x=Math.sqrt(1-cosine*cosine)*Math.cos(azimuth)*radius;y=cosine*radius;z=Math.sqrt(1-cosine*cosine)*Math.sin(azimuth)*radius;
  }else{x=random()-.5;y=random()-.5;z=random()-.5}
  return [x*size[0],y*size[1],z*size[2]];
}
