import type {CanvasTimelinePlan} from '@opendirector/contracts';

type Visual=CanvasTimelinePlan['visual'][number];
type Audio=CanvasTimelinePlan['audio'][number];
type Interval={start:number;end:number};
type Branch<T>={value:T;order:number;maxEnd:number;left:Branch<T>|null;right:Branch<T>|null};
/** Queries visit overlapping intervals, rather than scanning every preceding long audio clip. */
class Intervals<T extends Interval>{
  private root:Branch<T>|null;
  constructor(values:readonly T[]){
    const sorted=values.map((value,order)=>({value,order})).sort((a,b)=>a.value.start-b.value.start||a.order-b.order);
    const build=(lo:number,hi:number):Branch<T>|null=>{if(lo>=hi)return null;const mid=(lo+hi)>>1,left=build(lo,mid),right=build(mid+1,hi),row=sorted[mid];return {...row,left,right,maxEnd:Math.max(row.value.end,left?.maxEnd??-Infinity,right?.maxEnd??-Infinity)}};
    this.root=build(0,sorted.length);
  }
  between(start:number,end:number){
    const found:Array<{value:T;order:number}>=[];
    const visit=(node:Branch<T>|null)=>{if(!node||node.maxEnd<=start)return;visit(node.left);if(node.value.start<=end&&node.value.end>start)found.push(node);if(node.value.start<=end)visit(node.right)};
    visit(this.root);return found.sort((a,b)=>a.order-b.order).map(r=>r.value);
  }
  at(tick:number){return this.between(tick,tick)}
}
function after(values:readonly number[],value:number){let lo=0,hi=values.length;while(lo<hi){const mid=(lo+hi)>>1;if(values[mid]<=value)lo=mid+1;else hi=mid}return lo}
export interface VideoRun extends Interval {key:string;assetId:string;sourceIn:number;sourceOut:number}
export const PREVIEW_BUDGET={lookAhead:6*35280000,images:12,videoSlots:2,audioSlots:8,imageSlots:2} as const;
export class TimelinePlaybackIndex {
  readonly plan:CanvasTimelinePlan;
  private visual:Intervals<Visual>;
  private audio:Intervals<Audio>;
  private subtitles:Intervals<CanvasTimelinePlan['subtitles'][number]>;
  private motion:Intervals<CanvasTimelinePlan['motion'][number]>;
  private videos:Intervals<VideoRun>;
  private videoClips=new Map<string,VideoRun>();
  private boundaries:number[];
  private nativeVideoKeys=new Set<string>();
  constructor(plan:CanvasTimelinePlan){
    this.plan=plan;
    this.visual=new Intervals(plan.visual);this.audio=new Intervals(plan.audio);this.subtitles=new Intervals(plan.subtitles);this.motion=new Intervals(plan.motion);
    this.boundaries=[...new Set([...plan.visual.map(v=>v.start),...plan.audio.map(a=>a.start),...plan.motion.flatMap(m=>[m.start,m.end])])].sort((a,b)=>a-b);
    const runs:VideoRun[]=[];let previous:Visual|undefined;
    for(const clip of plan.visual){
      if(clip.kind==='video'&&clip.available&&clip.assetId){
        let run=previous&&previous.kind==='video'&&previous.assetId===clip.assetId&&previous.end===clip.start&&previous.sourceOut===clip.sourceIn?this.videoClips.get(previous.clipId):undefined;
        if(run){run.end=clip.end;run.sourceOut=clip.sourceOut??0}else{run={key:`video:${clip.clipId}`,assetId:clip.assetId,start:clip.start,end:clip.end,sourceIn:clip.sourceIn??0,sourceOut:clip.sourceOut??0};runs.push(run)}
        this.videoClips.set(clip.clipId,run);
      }
      previous=clip;
    }
    this.videos=new Intervals(runs);
    for(const row of plan.audio)if(row.native&&row.available){const run=this.videoClips.get(row.clipId);if(run)this.nativeVideoKeys.add(run.key)}
  }
  at(tick:number){const time=Math.max(0,Math.min(this.plan.duration,tick)),visual=this.visual.at(time)[0],motion=this.motion.at(time)[0];return {time,visual:visual?.available?visual:null,motion:motion?.available?motion:null,audio:this.audio.at(time).filter(a=>a.available&&!a.muted&&a.volume>0),subtitles:this.subtitles.at(time).filter(s=>s.available)}}
  /** Scheduling is independent of audibility: muted participants keep their clock. */
  scheduledAudio(tick:number){return this.audio.at(tick).filter(a=>a.available)}
  boundary(from:number,to:number){return Math.min(to,this.boundaries[after(this.boundaries,from)]??Infinity)}
  videoFor(clip:Visual){return this.videoClips.get(clip.clipId)}
  hasNativeAudio(key:string){return this.nativeVideoKeys.has(key)}
  audioMediaKey(row:Audio){return row.native?this.videoClips.get(row.clipId)?.key??this.audioKey(row):this.audioKey(row)}
  audioKey(row:Audio){return row.native?`audio:${this.videoClips.get(row.clipId)?.key??row.clipId}`:`audio:${row.clipId}`}
  window(tick:number,picture:Visual|null){
    const end=tick+PREVIEW_BUDGET.lookAhead,visual=this.visual.between(tick,end).filter(v=>v.available);
    const imageIds=[...new Set([...(picture?.kind==='image'&&picture.assetId?[picture.assetId]:[]),...visual.filter(v=>v.kind==='image'&&v.assetId).map(v=>v.assetId!)])];
    const videoRuns=[...(picture?.kind==='video'&&this.videoFor(picture)?[this.videoFor(picture)!]:[]),...this.videos.between(tick,end)];
    const videos=[...new Map(videoRuns.map(r=>[r.key,r])).values()].slice(0,PREVIEW_BUDGET.videoSlots);
    const audio=this.audio.between(tick,end).filter(a=>a.available).sort((a,b)=>Number(b.start<=tick)-Number(a.start<=tick)||a.start-b.start);
    const soundMap=new Map<string,Audio>();for(const row of audio)if(!soundMap.has(this.audioKey(row)))soundMap.set(this.audioKey(row),row);
    const sounds=[...soundMap.values()].slice(0,PREVIEW_BUDGET.audioSlots);
    const motions=[...new Map(this.motion.between(tick,end).filter(m=>m.available).map(m=>[m.assetId,m])).values()].slice(0,2);
    return {pictures:imageIds.slice(0,PREVIEW_BUDGET.imageSlots),images:imageIds.slice(0,PREVIEW_BUDGET.images),videos,audio:sounds,motions};
  }
}
