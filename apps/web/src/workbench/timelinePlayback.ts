import type {CanvasTimelinePlan} from '@opendirector/contracts';
export const TICKS=35280000,FRAME=TICKS/30;
export function timelineAt(plan:CanvasTimelinePlan,tick:number){
  const time=Math.max(0,Math.min(plan.duration,tick));
  const visual=plan.visual.find(c=>c.start<=time&&time<c.end);
  return {time,visual:visual?.available?visual:null,
    motion:plan.motion.find(c=>c.available&&c.start<=time&&time<c.end)??null,
    audio:plan.audio.filter(c=>c.available&&!c.muted&&c.volume>0&&c.start<=time&&time<c.end),
    subtitles:plan.subtitles.filter(c=>c.available&&c.start<=time&&time<c.end)};
}
export function mediaTime(clip:{sourceIn:number;start:number},tick:number,offset=0){return (clip.sourceIn+tick-clip.start)/TICKS+offset}
/** Small drift converges without a seek; the existing 70ms hard correction boundary remains. */
export function playbackRateForDrift(seconds:number){if(Math.abs(seconds)>.07)return null;return Math.abs(seconds)<=.02?1:1+Math.max(-.025,Math.min(.025,seconds*.5))}
export function timelineFrame(tick:number,duration:number){return Math.max(0,Math.min(duration,Math.round(tick/FRAME)*FRAME))}
/** Visit a clip boundary before advancing past it, even after a delayed animation frame. */
export function playbackBoundary(plan:CanvasTimelinePlan,from:number,to:number){
  return Math.min(to,...plan.visual.filter(c=>c.start>from&&c.start<=to).map(c=>c.start),
    ...plan.audio.filter(c=>c.start>from&&c.start<=to).map(c=>c.start),...plan.motion.flatMap(c=>[c.start,c.end]).filter(t=>t>from&&t<=to));
}
/** A seek in flight must complete before replacing its destination. Callers retain the latest target. */
export function prepareMedia(element:HTMLMediaElement,target:number,tolerance=.07){
  if(element.readyState<1||element.seeking)return false;
  if(Math.abs(element.currentTime-target)>tolerance){element.currentTime=target;return false}
  return element.readyState>=2;
}
/** Playback consumers subscribe separately; the editor's document tree does not follow every tick. */
export class TimelinePosition {
  private value=0;
  private listeners=new Set<()=>void>();
  getSnapshot=()=>this.value;
  subscribe=(listener:()=>void)=>{this.listeners.add(listener);return()=>{this.listeners.delete(listener)}};
  set=(tick:number)=>{const next=Math.max(0,Math.round(tick/FRAME)*FRAME);if(next===this.value)return;this.value=next;for(const listener of this.listeners)listener()};
}
/** One coalesced frame on demand. Paused, settled media schedules no background work. */
export class TimelineFrames {
  private pending:number|null=null;
  private active=false;
  private generation=0;
  private run:(now:number)=>void;
  private request:(callback:FrameRequestCallback)=>number;
  private cancel:(id:number)=>void;
  constructor(run:(now:number)=>void,request:(callback:FrameRequestCallback)=>number=callback=>requestAnimationFrame(callback),cancel:(id:number)=>void=id=>cancelAnimationFrame(id)){
    this.run=run;this.request=request;this.cancel=cancel;
  }
  start(){this.active=true;this.wake()}
  wake=()=>{if(!this.active||this.pending!==null)return;const generation=this.generation;
    this.pending=this.request(now=>{if(!this.active||generation!==this.generation)return;this.pending=null;this.run(now)});
  };
  stop(){this.active=false;this.generation++;if(this.pending!==null)this.cancel(this.pending);this.pending=null}
}
/** A wall-clock origin avoids accumulated timeupdate and requestAnimationFrame drift. */
export class TimelineClock {
  private anchor=0;private position=0;playing=false;
  duration:number;private now:()=>number;
  constructor(duration:number,now:()=>number=()=>performance.now()){this.duration=duration;this.now=now}
  current(){return Math.max(0,Math.min(this.duration,this.position+(this.playing?(this.now()-this.anchor)*TICKS/1000:0)))}
  play(){const current=this.current();this.position=current>=this.duration?0:current;this.anchor=this.now();this.playing=true}
  pause(){this.position=this.current();this.playing=false}
  seek(tick:number){this.position=Math.max(0,Math.min(this.duration,tick));this.anchor=this.now()}
}
