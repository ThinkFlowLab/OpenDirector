import type {ProjectProjectState,ProjectJob} from '@opendirector/contracts';
import {jobBucket,jobPhaseLabel} from '../client/jobs';

export interface GenerationActivity {jobId:string;label:string;moving:boolean}
const terminal=(job:ProjectJob)=>['succeeded','failed','cancelled'].includes(job.status);
/** One index from the existing synchronized state; no node queries, clock or estimated progress. */
export function generationActivities(state:ProjectProjectState){
  const kinds=new Map(state.nodes.map(n=>[n.id,n.kind]));
  const candidates=new Map<string,ProjectJob[]>();
  const generatedResults=new Set<string>();
  for(const job of state.jobs){
    const target=['motion_render','timeline_render'].includes(job.kind)?job.outputNodeId:job.kind==='generation'?job.targetNodeId:null;
    if(!target||job.projectId!==state.project.id||!['text','image','video','audio','motion'].includes(kinds.get(target)??''))continue;
    for(const output of job.outputs)generatedResults.add(output.resultVersionId);
    if(terminal(job))continue;
    const list=candidates.get(target)??[];list.push(job);candidates.set(target,list);
  }
  const activity=new Map<string,GenerationActivity>();
  for(const [id,list] of candidates){
    // A paused older run must not hide a newer active run, or stop its animation on completion.
    list.sort((a,b)=>Number(jobBucket(b)==='active')-Number(jobBucket(a)==='active')||b.acceptedAt.localeCompare(a.acceptedAt)||b.id.localeCompare(a.id));
    const job=list[0],moving=jobBucket(job)==='active'&&!job.cancelRequested;
    const label=job.submission.state==='unknown'?'等待核对提交结果':job.phase==='awaiting_reconciliation'?'等待核对远端状态':jobPhaseLabel(job);
    activity.set(id,{jobId:job.id,label,moving:moving&&job.phase!=='awaiting_reconciliation'});
  }
  return {activity,generatedResults};
}
export function sameActivity(a:GenerationActivity|undefined,b:GenerationActivity|undefined){
  return a===b||!!a&&!!b&&a.jobId===b.jobId&&a.label===b.label&&a.moving===b.moving;
}
