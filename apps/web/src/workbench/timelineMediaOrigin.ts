import {sessionFetch} from '../client/local';

// The source timeline starts at its first presented video frame, which need not be PTS zero.
const origins=new Map<string,Promise<number>>();
export function resetTimelineMediaOrigin(pid:string,aid:string){origins.delete(pid+':'+aid)}
export function timelineMediaOrigin(pid:string,aid:string){
  const key=pid+':'+aid;let task=origins.get(key);
  if(!task){task=sessionFetch(`/api/v1/projects/${pid}/assets/${aid}/video-frames`).then(async r=>{
    if(!r.ok)throw Object.assign(new Error(`视频时钟读取失败（HTTP ${r.status}）。`),{httpStatus:r.status});
    const v=await r.json(),offset=v.sourceOffsetTicks/v.ticksPerSecond;
    if(!Number.isFinite(offset)||!Number.isFinite(v.ticksPerSecond)||v.ticksPerSecond<=0)throw new Error('视频时钟数据无效。');return offset;
  }).catch(e=>{if(origins.get(key)===task)origins.delete(key);throw e});if(origins.size>64)origins.delete(origins.keys().next().value!);origins.set(key,task)}
  return task;
}
