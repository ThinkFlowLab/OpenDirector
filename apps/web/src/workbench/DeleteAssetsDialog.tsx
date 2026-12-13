import {useEffect,useRef,useState} from 'react';
import type {CoreProject,FilesAssetDeleteImpact} from '@opendirector/contracts';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {assetQuery,recoverAssetFiles} from '../client/assets';
import {Dialog} from '../ui/Dialog';
import {useNotifications} from '../notifications/Notifications';

export function DeleteAssetsDialog({source,assetIds,view,controller,onClose,onApplied}:{source:CoreProject;assetIds:string[];view:WorkspaceView;controller:WorkspaceController;onClose:()=>void;onApplied:()=>void}){
  const [impact,setImpact]=useState<FilesAssetDeleteImpact|null>(null),[reading,setReading]=useState(false),[error,setError]=useState('');
  const alive=useRef(true),request=useRef(0),submitting=useRef(false),center=useNotifications();
  const busy=view.saving||reading;
  async function load(){
    const generation=++request.current;setReading(true);setError('');setImpact(null);
    try{const value=await assetQuery(source.id,'assets.delete_preview',{assetIds});if(alive.current&&generation===request.current)setImpact(value.impact)}
    catch(e){if(alive.current&&generation===request.current)setError(e instanceof Error?e.message:'删除影响暂不可用。')}
    finally{if(alive.current&&generation===request.current)setReading(false)}
  }
  useEffect(()=>{alive.current=true;void load();return ()=>{alive.current=false;++request.current}},[source.id,assetIds.join(',')]);
  async function submit(){
    if(!impact?.allowed||busy||view.pending||submitting.current)return;
    submitting.current=true;
    const command={contractVersion:1 as const,projectId:source.id,operationId:crypto.randomUUID(),command:'assets.delete' as const,
      expectedVersions:impact.expectedVersions,payload:{assetIds:impact.assetIds,impactFingerprint:impact.impactFingerprint}};
    try{
      const receipt=await controller.deleteAssets(command);
      if(!receipt){if(alive.current){setImpact(null);setError(controller.getState().pending?'结果待核对，请核对原操作，勿重复删除。':controller.getState().error||'本次未删除，请重新检查。')}return}
      onApplied();
      // The immutable receipt means logical deletion succeeded. File cleanup is
      // observed independently so an I/O issue cannot be reported as rollback.
      try{
        const checked=await assetQuery(source.id,'assets.delete_preview',{assetIds});
        if(checked.impact.items.some(item=>item.cleanupPending))center.notify({key:'asset-cleanup:'+command.operationId,level:'warning',persistent:true,
          message:'素材已删除，部分文件清理待完成。',actions:[{label:'重试文件清理',run:async()=>{
            try{const report=await recoverAssetFiles(source.id);const value=await assetQuery(source.id,'assets.delete_preview',{assetIds});
              if(value.impact.items.some(item=>item.cleanupPending)||report.items.some(item=>item.status==='issue'))throw new Error('部分文件仍待清理，请稍后重试或查看诊断。');
              center.dismissKey('asset-cleanup:'+command.operationId);center.notify({key:'asset-cleanup-done',level:'success',message:'素材文件已清理。'});
            }catch(e){center.notify({key:'asset-cleanup-error',level:'error',message:e instanceof Error?e.message:'清理尚未完成。'})}
          }}]});
      }catch{center.notify({key:'asset-cleanup-observation',level:'warning',message:'素材已删除，文件清理状态暂未核实，可刷新或重开后核对。'})}
    }finally{submitting.current=false}
  }
  return <Dialog title="删除素材" className="asset-delete-dialog" onClose={onClose} busy={busy}>
    <div className="asset-delete-body">
      <p>画布：{source.name}</p>
      {reading&&<p role="status">正在检查删除影响…</p>}
      {error&&<p role="alert" className="library-error">{error}</p>}
      {impact&&<>
        <p>删除 {impact.items.filter(item=>!item.deletion).length} 个素材文件？</p>
        <p>影响 {impact.currentNodeCount} 个当前使用节点、{impact.resultVersionCount} 个结果版本（含当前版本）。</p>
        <p>节点与历史记录保留，被删内容显示“素材已删除”。文件删除不支持撤销。</p>
        {!impact.allowed&&<ul className="asset-delete-reasons">{impact.items.flatMap(item=>item.reasons.map((reason,index)=><li key={item.asset.id+':'+index}>{item.asset.name}：{reason.message}</li>))}</ul>}
      </>}
      {view.pending?.command==='assets.delete'&&!view.saving&&<p role="status">删除结果待核对，请通过画布顶部提示核对原请求。</p>}
    </div>
    <div className="dialog-footer"><button type="button" className="secondary-button" disabled={busy} onClick={onClose}>取消</button>
      <button type="button" className="secondary-button" disabled={busy||!!view.pending} onClick={()=>void load()}>重新检查</button>
      <button type="button" className="danger-button" disabled={!impact?.allowed||busy||!!view.pending} onClick={()=>void submit()}>确认删除</button></div>
  </Dialog>;
}
