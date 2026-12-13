import type {CanvasTimelinePlan} from '@opendirector/contracts';

/** Rendering still uses the full formal fingerprint. Only transport resets use this identity. */
export function timelineTransportIdentity(plan:CanvasTimelinePlan){
  return JSON.stringify({version:plan.version,ticksPerSecond:plan.ticksPerSecond,duration:plan.duration,output:plan.output,
    visual:plan.visual,subtitles:plan.subtitles,
    motion:plan.motion.map(m=>[m.clipId,m.assetId,m.fingerprint,m.start,m.end,m.sourceIn,m.sourceOut,m.available]),
    audio:plan.audio.map(a=>[a.clipId,a.assetId,a.start,a.end,a.sourceIn,a.sourceOut,a.available,a.native]).sort((a,b)=>String(a[0]).localeCompare(String(b[0])))});
}

export const AUDIO_JOIN={timeoutMs:30000,maxSeeks:3,seekIntervalMs:200,fadeSeconds:.02} as const;

/** Touch automation only when the requested gain changes, so frames do not restart a fade. */
export function automateTimelineGain(param:AudioParam,now:number,target:number,previous:number|undefined,immediate=false){
  if(previous===target)return target;
  const value=param.value;param.cancelScheduledValues(now);param.setValueAtTime(value,now);
  if(immediate)param.setValueAtTime(target,now);else param.linearRampToValueAtTime(target,now+AUDIO_JOIN.fadeSeconds);
  return target;
}
