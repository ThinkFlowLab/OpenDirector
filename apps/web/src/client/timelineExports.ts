import type {CommandsReceipt,ProjectJob} from '@opendirector/contracts';
import type {NotificationInput} from '../notifications/store';
export interface ExportDownloadIntent {projectId:string;nodeId:string;operationId:string;jobId:string|null;assetId:string|null;stage:'checking'|'rendering'|'claimed'|'attention'|'download_failed';error?:string}
interface Ports {
  kind?:'timeline_render'|'motion_render';
  output?:(job:ProjectJob)=>string;
  storage:Pick<Storage,'getItem'|'setItem'>;key:string;
  operation:(projectId:string,operationId:string)=>Promise<CommandsReceipt|null>;
  job:(projectId:string,jobId:string)=>Promise<ProjectJob>;
  download:(projectId:string,assetId:string)=>Promise<void>;
  notify:(input:NotificationInput)=>unknown;
}
/** Per-tab explicit export intentions only. Never observes agent/CLI renders for automatic download. */
export class TimelineExports {
  private storageError=false;
  private ports:Ports;private entries:ExportDownloadIntent[]=[];private revision=0;
  private submitting=new Set<string>();
  private listeners=new Set<()=>void>();private timer:ReturnType<typeof setTimeout>|null=null;private active=false;private working=false;
  constructor(ports:Ports){this.ports=ports;
    try{const raw=ports.storage.getItem(ports.key);if(raw){const items=JSON.parse(raw);if(!Array.isArray(items)||items.some(i=>!i||!['checking','rendering','claimed','attention','download_failed'].includes(i.stage)||![i.projectId,i.nodeId,i.operationId].every(v=>typeof v==='string'&&/^[a-f\d-]{36}$/i.test(v))||[i.jobId,i.assetId].some(v=>v!==null&&(typeof v!=='string'||!/^[a-f\d-]{36}$/i.test(v)))))throw Error();this.entries=items}}
    catch{this.storageError=true}
  }
  subscribe=(listener:()=>void)=>{this.listeners.add(listener);return()=>{this.listeners.delete(listener)}};
  getSnapshot=()=>this.revision;
  busy(projectId:string,nodeId:string){return this.entries.some(i=>i.projectId===projectId&&i.nodeId===nodeId&&i.stage!=='download_failed')}
  private changed(){this.ports.storage.setItem(this.ports.key,JSON.stringify(this.entries));this.revision++;for(const listener of this.listeners)listener()}
  register(projectId:string,nodeId:string,operationId:string){
    if(this.busy(projectId,nodeId))throw Error('该时间线已有导出正在处理，请先核对原任务。');
    const item:ExportDownloadIntent={projectId,nodeId,operationId,jobId:null,assetId:null,stage:'checking'};
    this.entries.push(item);this.submitting.add(operationId);try{this.changed()}catch(e){this.entries=this.entries.filter(i=>i!==item);this.submitting.delete(operationId);throw e}this.schedule();
  }
  accept(operationId:string,receipt:CommandsReceipt){const item=this.entries.find(i=>i.operationId===operationId);if(!item)return;this.submitting.delete(operationId);
    if(receipt.operationId!==item.operationId||receipt.projectId!==item.projectId)throw Error('导出回执身份不匹配。');
    if(receipt.outcome!=='accepted'||receipt.jobIds.length!==1){this.remove(item);this.notice(item,receipt.error?.message??'导出未被接受，未发起下载。','error');return}
    if(item.jobId){if(item.jobId!==receipt.jobIds[0])throw Error('导出任务身份已变化。');return}
    item.jobId=receipt.jobIds[0];item.stage='rendering';this.changed();this.schedule();
  }
  uncertain(operationId:string){this.submitting.delete(operationId);this.schedule()}
  reject(operationId:string,message:string){const item=this.entries.find(i=>i.operationId===operationId);if(item){this.remove(item);this.notice(item,message,'error')}}
  private remove(item:ExportDownloadIntent){this.entries=this.entries.filter(i=>i!==item);this.submitting.delete(item.operationId);this.changed()}
  private notice(item:ExportDownloadIntent,message:string,level:'success'|'error'|'warning',retry?:()=>Promise<unknown>){
    this.ports.notify({projectId:item.projectId,key:'timeline-export:'+item.operationId,message,level,persistent:!!retry,actions:retry?[{label:item.assetId?'重新下载':'核对原导出',run:retry}]:[]});
  }
  start(){this.active=true;if(this.storageError)this.ports.notify({key:'timeline-export-storage',level:'error',message:'导出下载记录无法读取，请从导出历史下载已有成片。'});for(const item of this.entries){if(item.stage==='attention'&&!item.assetId){item.stage=item.jobId?'rendering':'checking';this.changed()}else if(['claimed','download_failed','attention'].includes(item.stage))this.attention(item)}this.schedule()}
  stop(){this.active=false;if(this.timer!==null)clearTimeout(this.timer);this.timer=null}
  private schedule(){if(!this.active||this.working||this.timer!==null||!this.entries.some(i=>['checking','rendering'].includes(i.stage)&&!this.submitting.has(i.operationId)))return;this.timer=setTimeout(()=>{this.timer=null;void this.check()},1000)}
  private attention(item:ExportDownloadIntent){this.notice(item,item.assetId?'成片已保留，可重新发起文件下载；无需再次导出。':'导出结果需要核对，未重新提交渲染。'+(item.error?' '+item.error:''),'warning',async()=>{
    if(item.assetId){item.stage='download_failed';this.changed();await this.download(item);}else{item.stage=item.jobId?'rendering':'checking';this.changed();await this.check()}
  })}
  async check(){if(this.working)return;this.working=true;
    try{for(const item of [...this.entries]){
      if(!['checking','rendering'].includes(item.stage)||this.submitting.has(item.operationId))continue;
      try{
        if(!item.jobId){const receipt=await this.ports.operation(item.projectId,item.operationId);if(!this.active)return;if(!receipt){item.stage='attention';this.changed();this.attention(item);continue}this.accept(item.operationId,receipt);if(!this.entries.includes(item))continue}
        const job=await this.ports.job(item.projectId,item.jobId!);if(!this.active)return;
        if(job.id!==item.jobId||job.projectId!==item.projectId||job.operationId!==item.operationId||job.targetNodeId!==item.nodeId||job.kind!==(this.ports.kind??'timeline_render'))throw Error('导出任务身份不匹配。');
        if(job.status==='succeeded'){
          if(this.ports.output){item.assetId=this.ports.output(job);await this.download(item);continue}
          const output=job.outputs.find(o=>o.outputIndex===0&&o.asset.kind==='video'&&o.technicalCheck.status==='passed');
          if(!output)throw Error('导出任务尚无可下载的正式视频结果。');
          item.assetId=output.asset.assetId;await this.download(item);
        }else if(['failed','cancelled'].includes(job.status)){this.remove(item);this.notice(item,job.error?.message??'导出任务已结束，未发起下载。','error')}
        else if(job.status==='interrupted'){item.stage='attention';this.changed();this.attention(item)}
      }catch(e){if(!this.active)return;if(this.entries.includes(item)){item.error=e instanceof Error?e.message:'状态查询未完成。';item.stage='attention';this.changed();this.attention(item)}}
    }}finally{this.working=false;this.schedule()}
  }
  private async download(item:ExportDownloadIntent){if(item.stage==='claimed'||!item.assetId)return;
    // Persist the claim before invoking the browser. Refresh cannot repeat an uncertain download.
    item.stage='claimed';this.changed();
    try{await this.ports.download(item.projectId,item.assetId);this.remove(item);this.notice(item,'导出完成，已发起本地下载。','success')}
    catch(e){item.stage='download_failed';this.changed();this.notice(item,'成片已保存，下载未能发起：'+(e instanceof Error?e.message:'请重试。'),'warning',async()=>this.download(item))}
  }
}
