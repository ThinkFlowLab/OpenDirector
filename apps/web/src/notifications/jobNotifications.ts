import type {ProjectJob} from '@opendirector/contracts';
import {jobAlert} from '../client/jobs';
import type {NotificationCenter} from './store';

/** Stage/error facts drive alerts; ordinary revisions never redisplay a dismissed alert. */
export function updateJobNotifications(center:NotificationCenter,jobs:ProjectJob[],previous:Map<string,string>,initial=false){
  const current=new Set(jobs.map(job=>job.id));
  for(const id of previous.keys())if(!current.has(id)){center.dismissKey('job-state:'+id);previous.delete(id)}
  for(const job of jobs){
    const alert=jobAlert(job),signature=alert?JSON.stringify([job.checkpoint?.attempt??1,alert]):'',old=previous.get(job.id);
    previous.set(job.id,signature);
    // Remove notices created before the unified rule as well as current ones.
    center.dismissKey('job-interrupted:'+job.id);center.dismissKey('job-failure:'+job.id);
    if(!alert){center.dismissKey('job-state:'+job.id);continue}
    if(!initial&&signature!==old)center.notify({projectId:job.projectId,key:'job-state:'+job.id,...alert});
  }
}
