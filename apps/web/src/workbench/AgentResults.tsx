import {memo,useEffect,useRef,useState} from 'react';
import type {AssistantToolCall,ProjectAsset} from '@opendirector/contracts';
import type {WorkspaceView} from '../client/workspace';
import {Icon} from '../ui/Icon';
import {assetThumbnailUrl} from '../client/local';
import {MediaThumbnail} from './MediaThumbnail';
import {PreviewMedia} from './PreviewMedia';
import {nodeIcons} from './nodePresentation';
import {collectArtifacts,timelineArtifactStatus,motionArtifactStatus} from './agentArtifacts';
function Content({asset,nodeId,enabled}:{asset:ProjectAsset;nodeId:string;enabled:boolean}){
  const root=useRef<HTMLDivElement>(null),[visible,setVisible]=useState(false);
  useEffect(()=>{if(!root.current)return;const io=new IntersectionObserver(entries=>setVisible(entries.some(e=>e.isIntersecting)),{rootMargin:'30px'});io.observe(root.current);return()=>io.disconnect()},[]);
  return <div ref={root} className="agent-artifact-content">{enabled&&visible?<PreviewMedia asset={asset} nodeId={nodeId} id={`agent:${asset.id}:${nodeId}`} compact/>:asset.kind==='image'||asset.kind==='video'?<MediaThumbnail asset={asset}/>:<Icon name={asset.kind}/>}</div>;
}
export const AgentResults=memo(function AgentResults({calls,view,fullscreen,enabled,onLocate}:{calls:AssistantToolCall[];view:WorkspaceView;fullscreen:boolean;enabled:boolean;onLocate:(id:string)=>Promise<boolean>}){
  const artifacts=collectArtifacts(calls);if(!artifacts.length)return null;
  const created=artifacts.filter(a=>a.created).length;
  return <section className={`agent-results${fullscreen?' is-grid':''}`} aria-label="本轮画布成果"><p className="agent-results-summary">{created?`已新增 ${created} 个节点`:''}{created&&created<artifacts.length?'，':''}{created<artifacts.length?`已修改 ${artifacts.length-created} 个节点`:''}</p>
    <div className="agent-results-items">{artifacts.map(a=>{
      const node=view.snapshot?.nodes.find(n=>n.id===a.nodeId),result=view.snapshot?.resultVersions.find(r=>r.id===a.resultId),asset=view.snapshot?.assets.find(v=>v.id===(a.assetId??result?.asset.assetId));
      const deleted=asset&&view.snapshot?.assetDeletions.some(d=>d.assetId===asset.id),kind=asset?.kind??result?.asset.kind??node?.kind??'text';
      const status=!node?'节点已删除':deleted?'素材已删除':timelineArtifactStatus(a,view.snapshot)??motionArtifactStatus(a,view.snapshot)??(!a.resultId?'已创建，内容未保存':node.currentResultVersionId!==a.resultId?'当前节点已更新／该版本未采用':'');
      return <article key={a.nodeId} data-agent-result-node={a.nodeId} className="agent-artifact">
        <button type="button" className="agent-artifact-label" disabled={!node||!enabled} onClick={()=>void onLocate(a.nodeId)} aria-label={`定位节点：${a.title}`}>
          {!fullscreen&&asset?.kind==='image'&&!deleted?<img src={assetThumbnailUrl(asset.projectId,asset.id)} alt=""/>:<Icon name={nodeIcons[kind]??'node'}/>}<span>{a.title}</span><small>{a.created?'新增':'修改'}</small>
        </button>
        {fullscreen&&(asset&&!deleted?<Content key={asset.id} asset={asset} nodeId={a.nodeId} enabled={enabled}/>:<div className="agent-artifact-content"><span>{status||'内容暂不可用'}</span></div>)}
        {status&&<small className="agent-artifact-status">{status}</small>}
      </article>;
    })}</div>
  </section>;
});
