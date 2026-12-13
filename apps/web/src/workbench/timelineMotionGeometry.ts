import type {ProjectTimelineMotionTransform} from '@opendirector/contracts';
const clamp=(n:number,lo:number,hi:number)=>Math.max(lo,Math.min(hi,n));
/** Same nearest-pixel rule as the timeline executor; half values round upward. */
export function motionPlacement(width:number,height:number,pose:ProjectTimelineMotionTransform){
  return {x:Math.floor(pose.x+.5),y:Math.floor(pose.y+.5),width:Math.max(1,Math.floor(width*pose.scale+.5)),height:Math.max(1,Math.floor(height*pose.scale+.5))};
}
/** Inspector scale keeps top-left; corner gestures preserve the full scene center. */
export function motionGesture(pose:ProjectTimelineMotionTransform,width:number,height:number,dx:number,dy:number,corner?:readonly [number,number]){
  if(!corner)return {...pose,x:clamp(pose.x+dx,-1e6,1e6),y:clamp(pose.y+dy,-1e6,1e6)};
  const vx=corner[0]*width*pose.scale/2,vy=corner[1]*height*pose.scale/2;
  const factor=((vx+dx)*vx+(vy+dy)*vy)/(vx*vx+vy*vy),scale=clamp(pose.scale*factor,.01,100);
  return {x:clamp(pose.x+width*(pose.scale-scale)/2,-1e6,1e6),y:clamp(pose.y+height*(pose.scale-scale)/2,-1e6,1e6),scale};
}
