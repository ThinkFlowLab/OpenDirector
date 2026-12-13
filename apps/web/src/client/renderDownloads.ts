import {getJob} from './jobs';
import {sessionFetch} from './local';

export async function downloadRenderFile(projectId:string,jobId:string){
  const job=(await getJob(projectId,jobId)).task.job,file=job.delivery?.file;
  if(job.id!==jobId||job.projectId!==projectId||!['motion_render','timeline_render'].includes(job.kind)||job.status!=='succeeded'||!file||job.outputs.length)throw Error('没有可下载的临时 MP4。');
  if(Date.parse(file.expiresAt)<=Date.now())throw Error('临时视频已过期，请重新渲染。');
  const url=`/api/v1/projects/${projectId}/render-downloads/${jobId}/${file.token}`;
  const response=await sessionFetch(url,{method:'HEAD'});
  if(!response.ok)throw Error('临时文件不可用或已过期，请核对任务后重试。');
  const link=document.createElement('a');link.href=url;link.download='';document.body.append(link);link.click();link.remove();
}
