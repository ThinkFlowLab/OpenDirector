/** Bounded local Performance entries; no network telemetry or project writes. */
export function interactionTime(stamp:number|undefined){const now=performance.now();return stamp!==undefined&&stamp>=0&&stamp<=now?stamp:now}
export function timelineMeasure(name:string,start:number,detail?:Record<string,unknown>){
  const key='opendirector.timeline.'+name;
  if(performance.getEntriesByName(key).length>=32)performance.clearMeasures(key);
  performance.measure(key,{start,end:performance.now(),detail});
}
let paintObserver:PerformanceObserver|null=null;
let paintDeadline:ReturnType<typeof setTimeout>|null=null;
/** Native Event Timing can reveal presentation delay that DOM/rAF measurements miss. */
export function watchClosePaint(start:number,pending:boolean){
  paintObserver?.disconnect();if(paintDeadline!==null)clearTimeout(paintDeadline);
  if(!PerformanceObserver.supportedEntryTypes?.includes('event'))return;
  const stop=()=>{paintObserver?.disconnect();paintObserver=null;if(paintDeadline!==null)clearTimeout(paintDeadline);paintDeadline=null};
  paintObserver=new PerformanceObserver(list=>{for(const entry of list.getEntries()){
    if(!['click','keydown'].includes(entry.name)||Math.abs(entry.startTime-start)>8)continue;
    const key='opendirector.timeline.close.event-paint';if(performance.getEntriesByName(key).length>=32)performance.clearMeasures(key);
    performance.measure(key,{start:entry.startTime,end:entry.startTime+entry.duration,detail:{pending,event:entry.name}});stop();break;
  }});
  try{paintObserver.observe({type:'event',buffered:true,durationThreshold:16} as PerformanceObserverInit);paintDeadline=setTimeout(stop,5000)}catch{stop()}
}
