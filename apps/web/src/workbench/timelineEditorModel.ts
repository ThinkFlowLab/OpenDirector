import type {ProjectAsset,ProjectTimelineData,ProjectSubtitleData} from '@opendirector/contracts';
export const TRACK_CONTROLS_WIDTH=180;
export const TICKS=35280000,FRAME=TICKS/30;
export const audioTrackName=(index:number)=>`音频${index+1}`;
export function timelineTracks(data:ProjectTimelineData,sub:ProjectSubtitleData){
  return [{id:data.visualTrack.id,name:'画面',kind:'visual'},
    ...(data.motionTrack.clips.length?[{id:data.motionTrack.id,name:'动效',kind:'motion'}]:[]),
    ...data.audioTracks.map((t,index)=>({id:t.id,name:audioTrackName(index),kind:'audio'})),
    ...(sub.cues.length?[{id:'subtitle',name:'字幕',kind:'text'}]:[])];
}
/** Timeline bounds and asset metadata can use different tick rates. */
export function timelineWaveformRange(asset:ProjectAsset,sourceIn:number,sourceOut:number){
  const duration='duration' in asset.metadata?asset.metadata.duration:undefined;
  if(!duration||duration.ticks<=0||duration.ticksPerSecond<=0)return undefined;
  const total=duration.ticks/duration.ticksPerSecond*TICKS;
  return {start:Math.max(0,Math.min(1,sourceIn/total)),end:Math.max(0,Math.min(1,sourceOut/total))};
}
export function timelineRows(data:ProjectTimelineData,sub:ProjectSubtitleData){
  let at=0;
  const visual=data.visualTrack.clips.map((clip,index)=>{const start=at;at+=clip.kind==='video'?Math.ceil((clip.sourceOut-clip.sourceIn)/FRAME)*FRAME:clip.durationFrames*FRAME;return {id:clip.id,clip,kind:clip.kind,start,end:at,trackId:data.visualTrack.id,index}});
  const audio=data.audioTracks.flatMap(track=>track.clips.map((clip,index)=>({id:clip.id,clip,kind:'audio' as const,start:clip.start,end:clip.start+clip.sourceOut-clip.sourceIn,trackId:track.id,index})));
  const motion=data.motionTrack.clips.map((clip,index)=>({id:clip.id,clip,kind:'motion' as const,start:clip.start,end:clip.start+clip.sourceOut-clip.sourceIn,trackId:data.motionTrack.id,index}));
  const cues=sub.cues.map((clip,index)=>({id:clip.id,clip,kind:'text' as const,start:clip.start,end:clip.end,trackId:'subtitle',index}));
  return [...visual,...motion,...audio,...cues];
}
export type TimelineRow=ReturnType<typeof timelineRows>[number];
export function snapTick(value:number,points:number[],pixelsPerSecond:number,enabled:boolean,quantum=FRAME){
  const rounded=Math.max(0,Math.round(value/quantum)*quantum);
  if(!enabled)return rounded;
  const closest=points.reduce((best,p)=>Math.abs(value-p)<Math.abs(value-best)?p:best,Infinity);
  return Math.abs(value-closest)/TICKS*pixelsPerSecond<=8?Math.max(0,Math.round(closest/quantum)*quantum):rounded;
}
export function canCut(row:TimelineRow|undefined,position:number,split=false){
  if(!row||split&&!['video','audio','motion'].includes(row.kind))return false;
  const q=row.kind==='audio'?TICKS/48000:FRAME;
  return position-row.start>=q&&row.end-position>=q&&(position-row.start)%q===0;
}

/** Optimistic projection of completed gestures, never a second persistence path. */
export function projectOperation(data:ProjectTimelineData,sub:ProjectSubtitleData,op:import('@opendirector/contracts').CommandsTimelineOperation){
  const d=structuredClone(data),s=structuredClone(sub),rows=timelineRows(d,s),row='clipId' in op?rows.find(r=>r.id===op.clipId):undefined;
  const settleTracks=(removeEmptied=false)=>{
    if(removeEmptied){const occupied=new Set(data.audioTracks.filter(t=>t.clips.length).map(t=>t.id));d.audioTracks=d.audioTracks.filter(t=>t.clips.length||!occupied.has(t.id))}
    d.audioTracks.forEach((t,index)=>{t.name=audioTrackName(index)});return {data:d,sub:s};
  };
  if(op.key==='source.remove'){
    const keep=(clip:{id:string;source?:{nodeId:string}})=>clip.source?.nodeId!==op.sourceNodeId;
    d.visualTrack.clips=d.visualTrack.clips.filter(keep);for(const track of d.audioTracks)track.clips=track.clips.filter(keep);s.cues=s.cues.filter(keep);
    d.motionTrack.clips=d.motionTrack.clips.filter(keep);
    return settleTracks(true);
  }
  if(op.key==='track.remove'){d.audioTracks=d.audioTracks.filter(t=>t.id!==op.trackId);return settleTracks()}
  if(op.key==='track.reorder'){
    const index=d.audioTracks.findIndex(t=>t.id===op.trackId);if(index>=0){const [track]=d.audioTracks.splice(index,1);d.audioTracks.splice(Math.min(op.index,d.audioTracks.length),0,track)}return settleTracks();
  }
  if(op.key==='remove'&&row){
    if(row.kind==='text')s.cues=s.cues.filter(c=>c.id!==row.id);
    else if(row.kind==='motion')d.motionTrack.clips=d.motionTrack.clips.filter(c=>c.id!==row.id);
    else if(row.kind==='audio'){const track=d.audioTracks.find(t=>t.id===row.trackId);if(track)track.clips=track.clips.filter(c=>c.id!==row.id)}
    else d.visualTrack.clips=d.visualTrack.clips.filter(c=>c.id!==row.id);
    return settleTracks(true);
  }
  if(op.key==='volume'&&op.trackId){const track=op.trackId===d.visualTrack.id?d.visualTrack:d.audioTracks.find(t=>t.id===op.trackId);if(track){track.volume=op.volume;track.muted=op.muted}return {data:d,sub:s}}
  if(op.key==='volume'&&row&&'volume' in row.clip){row.clip.volume=op.volume;row.clip.muted=op.muted;return {data:d,sub:s}}
  if(!row)return {data:d,sub:s};
  const clip=row.clip;
  if(op.key==='reorder'){
    const list=d.visualTrack.clips,index=list.findIndex(c=>c.id===row.id);if(index>=0){const [c]=list.splice(index,1);list.splice(op.index,0,c)}
  }else if(op.key==='move'){
    if(row.kind==='text'&&'text' in clip){clip.start=op.start;clip.end=op.start+row.end-row.start}
    else if(row.kind==='motion'&&'start' in clip)clip.start=op.start;
    else if(row.kind==='audio'){const clip=row.clip;const from=d.audioTracks.find(t=>t.id===row.trackId),to=d.audioTracks.find(t=>t.id===(op.trackId??row.trackId));if(from&&to){from.clips=from.clips.filter(c=>c.id!==row.id);clip.start=op.start;to.clips.push(clip)}}
  }else if(op.key==='duration'){
    if('kind' in clip&&clip.kind==='image')clip.durationFrames=op.duration/FRAME;
    else if('text' in clip)clip.end=clip.start+op.duration;
  }else if(op.key==='trim'&&'sourceIn' in clip){clip.sourceIn=op.sourceIn;clip.sourceOut=op.sourceOut;if('start' in clip&&op.start!==undefined)clip.start=op.start}
  else if(op.key==='transform'&&'transform' in clip)clip.transform=op.transform;
  else if(op.key==='subtitle.time'&&'text' in clip){clip.start=op.start;clip.end=op.end}
  else if(op.key==='subtitle.edit'&&'text' in clip)clip.text=op.text;
  return {data:d,sub:s};
}
