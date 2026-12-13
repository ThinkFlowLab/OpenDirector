import {createContext,useContext,useEffect,useMemo,useSyncExternalStore,type ReactNode} from 'react';
import type {WorkspaceController} from '../client/workspace';
import {TimelineExports} from '../client/timelineExports';
import {getJob} from '../client/jobs';
import {getOperation} from '../client/local';
import {downloadRenderFile} from '../client/renderDownloads';
import {useNotifications} from '../notifications/Notifications';
const Context=createContext<TimelineExports|null>(null);
export function TimelineExportsProvider({projectsRoot,controller,children}:{projectsRoot:string;controller:WorkspaceController;children:ReactNode}){
  const center=useNotifications();
  const exports=useMemo(()=>new TimelineExports({key:'opendirector:export-downloads:'+projectsRoot,storage:sessionStorage,
    operation:async(projectId,operationId)=>(await getOperation({contractVersion:1,projectId,query:'operation.get',payload:{operationId}})).receipt,
    job:async(projectId,jobId)=>(await getJob(projectId,jobId)).task.job,
    output:job=>{if(job.delivery?.target!=='download'||!job.delivery.file||job.outputs.length)throw Error('尚无可下载的临时 MP4。');return job.id},
    download:downloadRenderFile,notify:center.notify}),[projectsRoot,center]);
  useEffect(()=>{exports.start();const unsubscribe=controller.subscribeReceipts((receipt,command)=>{if(command.command==='timeline.render'&&command.payload.delivery==='download')exports.accept(command.operationId,receipt)});return()=>{unsubscribe();exports.stop()}},[exports,controller]);
  return <Context.Provider value={exports}>{children}</Context.Provider>;
}
export function useTimelineExports(projectId:string,nodeId:string){
  const exports=useContext(Context);if(!exports)throw Error('缺少导出下载服务');
  useSyncExternalStore(exports.subscribe,exports.getSnapshot);
  return {exports,busy:exports.busy(projectId,nodeId)};
}
