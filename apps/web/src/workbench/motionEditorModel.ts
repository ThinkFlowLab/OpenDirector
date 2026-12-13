import type {MotionBundle,MotionCompiledProgram,MotionEditCommand} from '@opendirector/contracts';
import {createMotionEvaluator,motionLayerOrder,transformPoint,type Matrix,type MotionLayer} from '../motion/renderer';
export type MotionOperation=MotionEditCommand['payload']['operation'];
export const TICKS=35280000,FRAME=TICKS/30;
export function projectMotion(bundle:MotionBundle,operation:MotionOperation):MotionBundle{
  const next=structuredClone(bundle);if(!('layerId' in operation))return next;
  const layer=next.scene.layers.find(l=>l.id===operation.layerId);if(!layer)return next;
  if(operation.key==='transform')layer.pose={...operation.pose};
  if(operation.key==='move')layer.start=operation.start;
  if(operation.key==='trim')Object.assign(layer,{start:operation.start,sourceIn:operation.sourceIn,sourceOut:operation.sourceOut});
  return next;
}
export function projectProgram(program:MotionCompiledProgram,operation:MotionOperation):MotionCompiledProgram{
  const bundle=projectMotion({formatVersion:1,rendererVersion:'motion-2d-v1',source:'',scene:program.scene,resources:program.resources},operation);
  return {...program,scene:bundle.scene};
}
export function inverse(m:Matrix):Matrix{
  const d=m[0]*m[3]-m[1]*m[2];if(Math.abs(d)<1e-12)throw Error('当前图层变换无法编辑。');
  return [m[3]/d,-m[1]/d,-m[2]/d,m[0]/d,(m[2]*m[5]-m[3]*m[4])/d,(m[1]*m[4]-m[0]*m[5])/d];
}
export function evaluateFrame(program:MotionCompiledProgram,frame:number){const evaluator=createMotionEvaluator(program);try{return evaluator.at(frame)}finally{evaluator.dispose()}}
export function layerCorners(matrix:Matrix,layer:MotionLayer){return [[0,0],[layer.width,0],[layer.width,layer.height],[0,layer.height]].map(([x,y])=>transformPoint(matrix,x,y))}
export function hitLayer(program:MotionCompiledProgram,frame:number,x:number,y:number,focusLayerId?:string|null){
  const evaluated=new Map(evaluateFrame(program,frame).map(item=>[item.layer.id,item]));
  return motionLayerOrder(program.scene.layers,focusLayerId).slice().reverse().map(layer=>evaluated.get(layer.id)!).find(item=>{
    if(!item.active||item.opacity<=0||!program.calls.some(c=>c.args[0]===item.layer.id&&!['background','tween','link'].includes(c.op)))return false;
    const [a,b]=transformPoint(inverse(item.matrix),x,y);
    return a>=0&&b>=0&&a<=item.layer.width&&b<=item.layer.height;
  })?.layer.id??null;
}
/** Convert scene-space drag through the animated parent's matrix; preserve local animation offsets. */
export function translatePose(program:MotionCompiledProgram,frame:number,id:string,dx:number,dy:number){
  const items=evaluateFrame(program,frame),item=items.find(i=>i.layer.id===id)!;
  const parent=items.find(i=>i.layer.id===item.layer.parentId);
  const matrix=parent?inverse(parent.matrix):[1,0,0,1,0,0] as Matrix;
  return {...item.layer.pose,x:item.layer.pose.x+matrix[0]*dx+matrix[2]*dy,y:item.layer.pose.y+matrix[1]*dx+matrix[3]*dy};
}
export function motionRows(bundle:MotionBundle,collapsed:ReadonlySet<string>=new Set()){
  const layers=bundle.scene.layers,rows:{layer:MotionLayer;depth:number;group:boolean;start:number;end:number;parentStart:number;parentIn:number}[]=[];
  function visit(parentId:string|null,depth:number,parentStart:number,parentIn:number,parentEnd:number,parentVisibleStart=parentStart){
    for(const layer of layers.filter(l=>l.parentId===parentId).slice().reverse()){
      const start=parentStart+layer.start-parentIn,end=start+layer.sourceOut-layer.sourceIn;
      const group=layers.some(l=>l.parentId===layer.id);
      rows.push({layer,depth,group,start:Math.max(start,parentVisibleStart),end:Math.min(end,parentEnd),parentStart,parentIn});
      if(!collapsed.has(layer.id))visit(layer.id,depth+1,start,layer.sourceIn,Math.min(end,parentEnd),Math.max(start,parentVisibleStart));
    }
  }
  visit(null,0,0,0,bundle.scene.duration);return rows;
}
/** Effective scene start includes every ancestor's source trim and visible interval. */
export function motionLayerStartFrame(bundle:MotionBundle,id:string){
  const row=motionRows(bundle).find(row=>row.layer.id===id);
  if(!row)return null;
  const frame=Math.ceil(row.start/FRAME);
  return frame*FRAME<row.end?frame:null;
}
export function timeOperation(bundle:MotionBundle,id:string,side:'move'|'left'|'right',delta:number):MotionOperation{
  const l=bundle.scene.layers.find(l=>l.id===id)!;
  const parent=bundle.scene.layers.find(p=>p.id===l.parentId);
  const limit=parent?parent.sourceDuration:bundle.scene.duration;
  const low=0;
  const rounded=Math.round(delta/FRAME)*FRAME;
  if(side==='move')return {key:'move',layerId:id,start:Math.max(low,Math.min(limit-(l.sourceOut-l.sourceIn),l.start+rounded))};
  if(side==='left'){
    const shift=Math.max(-l.sourceIn,low-l.start,Math.min(l.sourceOut-l.sourceIn-FRAME,rounded));
    return {key:'trim',layerId:id,start:l.start+shift,sourceIn:l.sourceIn+shift,sourceOut:l.sourceOut};
  }
  const shift=Math.max(FRAME-(l.sourceOut-l.sourceIn),Math.min(l.sourceDuration-l.sourceOut,limit-(l.start+l.sourceOut-l.sourceIn),rounded));
  return {key:'trim',layerId:id,start:l.start,sourceIn:l.sourceIn,sourceOut:l.sourceOut+shift};
}
export function validateMotionOperation(bundle:MotionBundle,operation:MotionOperation){
  const next=projectMotion(bundle,operation);
  for(const l of next.scene.layers){
    const p=next.scene.layers.find(p=>p.id===l.parentId);
    if(l.start<0||l.start%FRAME||l.sourceIn<0||l.sourceIn%FRAME||l.sourceOut%FRAME||l.sourceOut-l.sourceIn<FRAME||l.sourceOut>l.sourceDuration||
      l.start+l.sourceOut-l.sourceIn>(p?p.sourceDuration:next.scene.duration))throw Error('时间须按帧对齐，区间至少一帧且不能超出源或所属分镜。');
    if(!Number.isFinite(l.pose.x)||!Number.isFinite(l.pose.y)||Math.abs(l.pose.x)>1000000||Math.abs(l.pose.y)>1000000||!Number.isFinite(l.pose.scale)||l.pose.scale<.01||l.pose.scale>100||!Number.isFinite(l.pose.rotation)||Math.abs(l.pose.rotation)>36000)throw Error('图层变换超出支持范围。');
  }
  return next;
}
